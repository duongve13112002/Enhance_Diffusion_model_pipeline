> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DINO-SERVICE attempt 1: independent review (Claude Opus 5.5)

Agent review under PM delegation, high-risk lane, single-pass first review (CLAUDE.md s13, decisions 112/130). Delta `eee5738..38ccc69` (27 files), worktree `.tmp/worktrees/r3-dino-service`. CPU only; no GPU, weight load, download or network. A parallel Gemini static review covers the same delta.

**Verdict: FAIL (2 x P2).** F1 and F2 are blocking with named wrong results; F3-F5 are P3 and non-blocking.

## Findings

### F1 P2: bf16/fp16 construction changes the global default dtype while a peer worker is preprocessing (silent preprocessing drift on the committed H200 profile)

- **Where:** `src/image_correction/dino_backend.py:40-47` (the lock only serializes constructions), `:290-300` (`from_pretrained(dtype=...)`), `:379-384` (the processor call is outside the lock); `src/image_correction/dino_service.py:171-180,244` (one dispatch round starts batches on several slots; each slot loads lazily, so slot 1 constructs while slot 0 encodes).
- **Mechanism:** Transformers 5.17.0 `modeling_utils.py:222-242,3733` uses `local_torch_dtype`, which calls the process-wide `torch.set_default_dtype(bf16)` during instantiation. The processor builds float tensors from the default dtype:
  - DINOv2/BiT: `image_processing_backends.py:310-311`. `torch.tensor(image_mean)` runs inside the `@lru_cache` method `_fuse_mean_std_and_rescale_factor`, so the bf16-rounded mean/std stay cached for the processor's whole load cycle.
  - DINOv3: `image_processing_dinov3_vit.py`. `rescale` is `uint8 * float`, which gives the default dtype, so the whole batch is preprocessed in bf16.
- **Steps (reproduced, CPU):** the probe runs the real `construct_dino_model` lock with a labelled loader double that holds the real `local_torch_dtype(torch.bfloat16)` context. Meanwhile a fresh real processor, built from the approved artifact `preprocessor_config.json` (dinov2-small, dinov3-vits16), processes a 300x400 random image. A second call after construction ends checks persistence. Both are compared with an isolated reference.
- **Observed:**

  | Family | During construction | After construction | Fraction of bf16 model-input elements that differ |
  |---|---|---|---|
  | DINOv2 | max abs diff 0.0100 | 0.0100 (persists for the cycle) | 69% |
  | DINOv3 | output dtype bfloat16, max abs diff 0.0239 | 0 | 86% (during the window) |

- **Expected:** worker outputs never depend on a peer's construction. N065 says the construction lock "protects Transformers temporary global default-dtype changes; per-device inference remains parallel".
- **Wrong outcome:** H200 uses bf16 with 2 workers, batch 16 and lazy per-slot loads. On that profile, identical inputs and an identical `identity_sha256` can give different embeddings depending on timing. The deviation is silent and is not caught by any check. It breaks the v2/v3 comparison and calibrated preservation thresholds (EV-03). fp32, single-worker and batch-1 configurations are unaffected, because batch 1 preloads every worker behind a barrier.
- **Bug class:** process-global state mutated by one worker while a peer computes.
- **Sibling sweep:**
  - `torch.set_num_threads` and `apply_precision` are reapplied with the same values: benign.
  - `set_per_process_memory_fraction` is per device: benign.
  - `dino_environment` and `tempfile.tempdir` are set at startup only.
  - cuBLAS clear, `empty_cache` and host trim run only at global drain.
  - The model forwards use explicit dtypes for arange/RoPE (`modeling_dinov3_vit.py:112-113,165`): not affected.
- **Minimal fix (any one):**
  1. Construct with `dtype=torch.float32` (a no-op under the default float32), then `.to(device, dtype=configured)`. The RAM budget already counts two weight copies.
  2. Use a process reader/writer lock: `_encode_sync` takes it shared, construction takes it exclusive.
  3. Apply the batch-1 barrier preload to every multi-worker configuration.

  Add a tracked regression test: a processor call during a real bf16 `local_torch_dtype` construction must equal the isolated reference, both during and after the window. Correct the N065 sentence.

### F2 P2: a pre-compute, request-derived refusal is latched as a permanent service fault

- **Where:** `dino_backend.py:364-375` (activation envelope refusal `resource_unavailable`), `dino_service.py:272-281` (every non-lease `DinoError` sets `self._fault`), `:97-98` (later `embed` refuses). `config.py` `validate_contract` never bounds `max_batch_size x envelope(max_patch_tokens)` against the budget.
- **Steps (reproduced, CPU):**
  1. Profile: the example profile with `cpu`, `float32`, native preprocessing, `patch_tokens`, `max_patch_tokens=4096`, `max_image_pixels=896*896`, `max_ram_bytes=1 GiB`, request/response bytes 4 MiB. It validates, with `admission_ram_bytes=223739904`.
  2. Real `DinoService`, real `TransformersDinoBackend._encode_sync`, and a labelled loader double (tiny random Dinov2Model, real BitImageProcessor).
  3. Request 1: four 896x896 images, each 64x64 = 4096 tokens, so every bound is met.
  4. Request 2: one 28x28 image.
- **Observed:**
  - Request 1: `resource_unavailable` (envelope 1.71 GB > 1 GiB).
  - Request 2: `resource_unavailable`.
  - `snapshot()["cleanup_error_code"]` stays `resource_unavailable` and `close()` raises it.
  - A fresh service serves request 2 normally, with patches of shape (4, 384).
- **Expected:** the configuration is refused at validation, or only the oversized batch is refused without a latch. Nothing unsafe has happened yet, because no tensor was allocated.
- **Wrong outcome:** one in-bounds request (or co-batched requests from several clients) disables the service until restart. `/health` reports 503 for every client. Native mode is the patch-token mode the N4 migration needs. For example, dev with giant + native + batch 4 gives 6.85 GB > the 6 GiB budget. The committed profiles use processor mode and are not affected.
- **Bug class:** request-content refusal escalated to a global fault.
- **Sibling sweep:**
  - `effective_geometry` codes inside `_encode_sync` cannot be reached, because admission runs the same validation.
  - The post-compute `peak_allocated_bytes > max_vram` check (`:401-404`) and CUDA OOM (`backend_failed`) latch the same way. This is reachable on GPU when the envelope underestimates. The PM should decide whether OOM is "unsafe".
  - `backend_contract_failed` from degenerate norms is practically unreachable.
- **Minimal fix:** in `validate_contract`, require `max_batch_size * envelope(max_patch_tokens or processor geometry) <= budget` (VRAM per worker, or RAM on CPU). Return pre-compute refusals as non-latching per-batch codes. Add a regression test that runs request 1 and then request 2.

### F3 P3: three configuration-consumption guards are untested (reviewer mutants survive)

The copied tree is under the worktree `.tmp`. Each mutant ran only the two DINO test files: baseline 220 passed, and every mutant also gave 220 passed.

- **R1:** `dino_capacity.py:35` `effective_devices != settings.device_ids` replaced with `False`. This is the only guard against a device that nvidia-smi does not list, with batch >= 2, which is the committed H200 shape. `test_discovery_reduces...` uses batch 1, so the batch-1 check fires first.
- **R2:** `dino_backend.py:272` `allow_tf32` replaced with `False`. The real-backend test stubs `apply_precision`.
- **R3:** `dino_backend.py:271` `cpu_threads` replaced with `1`.

The audit rows name `test_override_all_operational_settings`, but that test only checks that values are kept after validation. Current code is correct (reasoned).

**Fix:** add consumption tests for all three, and correct the audit test names.

### F4 P3: widening `ServiceProfileKind` offers `dino-serve` in the owned-service diagnostic, which selects the correction listener

- **Where:** `owned_service_diagnostics.py:166-174,271` (the `else` branch). `cli.py` has no `dino-serve`.
- **Reproduced:** `select_listener(load_service_settings("configs/dev.yaml", root, "dino"), "dino", None)` returns `settings.correction.service` (port 8070; DINO uses 8092). The standalone profile gives `ServiceBoundaryError`.
- **End result:** the diagnostic preflights the correction credentials, emits `child_started`, then the CLI rejects `dino-serve` and returns 2. The flow fails closed, but it reads the wrong service's identity.
- **Fix:** handle `dino` explicitly in `select_listener` (return `settings.dino.api`) or exclude it from the diagnostic choices.
- **Sibling sweep:** `config.py:5611-5625`. The loopback-test-security listener inventory omits `dino.api`, which is not used today. This is a note only.

### F5 P3 (documentation, costs no attempt)

- The N065 lock sentence is wrong (see F1).
- Audit "override" test names over-claim (see F3).

## Non-blocking notes

- **N1 (PM evidence-scope decision):** the `dino` block in dev/H200 changes `runtime_config_sha256`. Consumers are `correction_review_operator.py`, `reviewed_placement.py`, `wp8_live*.py` and `wp8_evaluation.py`. Existing authorizations, proposals and WP8 profile bindings tied to the old dev digest go stale and fail closed. Editing the dev `dino` block to compare v2 with v3 will stale correction evidence again. Consider keeping DINO only in its standalone profile, or excluding `dino` from the correction identity projection. The author disclosed this.
- **N2 (inherited helper):** `validate_managed_cuda_environment` accepts an unset `CUDA_DEVICE_ORDER`. The torch index can then differ from the nvidia-smi index that the discovery mapping uses.
- **N3:** `idle_timeout=0` with full copy-and-hash staging means every cold burst copies and hashes the whole safetensors (4.5 GB for giant). Measure latency against `request_timeout_seconds=120` during GPU qualification.
- **N4:** the fp16 drift record binds neither `pooling_mode` nor which output (pooled/patch) the drift was measured on.
- **N5:** `extract_features` slices before its `ndim` check, so an IndexError becomes `backend_failed`. Cosmetic.
- **N6:** `close()` re-raises latched compute codes even after successful cleanup.
- **N7:** the smoke script calls `nvidia-smi` directly with an unbounded capture, before its 64 KB check. It is not run.

## Coverage table

| Dimension | Result | How checked |
|---|---|---|
| Correctness (scheduler, bucketing, fair share, eligibility, results) | Clean apart from F2 | Full read of `dino_service.py`; delta tests |
| Edge and failure paths (cancel, deadline, load failure, lease contention, cleanup latch) | F2 | Read; reproduced latch probe; tests `test_cancel*`, `test_lease_contention*`, `test_cleanup_failure*` pass |
| Artifact identity | Clean | Computed sha256 of all 8 `.artifact-manifest.json` files: they equal the `dino_identity.py` pins and the catalog. Read all 8 config/processor JSON files against `validate_closure` (gated, silu, intermediate size, registers). Header-only probe of all 8 safetensors after the Transformers 5.17 `WeightRenaming` (`dinov3_vit: layer. -> model.layer.`): 0 missing / 0 unexpected / 0 mismatched, so the strict loading-info gate will not refuse real loads. No weights were read. |
| Preprocessing parity | F1 | Read installed BiT and DINOv3 processors and the torchvision backend; processor/native kwargs match the artifacts; DINOv2 intermediate bound matches `get_resize_output_image_size`; race probe |
| Output contract (dimension, CLS after norm, registers excluded, float32 L2, base64 LE f32 headers) | Clean | Read `extract_features`/route; tiny random real-model test passes |
| Configuration audit | F3 (P3) | Every `DinoSettings`/`DinoApiSettings` field traced to a consumer; literals classified; profiles in D/E/H; 3 mutants |
| Concurrency and topology (dynamic queue, per-device executor, batch-1 rule, effective-topology refusal) | F1; batch-1 rule correct | Config refuses 1 worker with batch 1; discovery refuses any reduction; batch-1 barrier preload; committed profiles use batch 4 and 16 |
| Lifecycle (load on demand, unload at global drain, cleanup order, lease release, ownership on cancel) | Clean | Read `_close_sync`/`_unload`/`await_owned`; release-sequence double test |
| Security (HTTPS plus key for remote bind, redaction, path containment, lazy heavy imports) | Clean apart from F4 | Shared `validate_service_listener`; fixed error codes; `ProjectPaths` containment; importing the server/smoke loads no torch/transformers/hf_hub (probe) |
| Evidence binding and stale hash scopes | N1 | Traced `runtime_config_sha256` consumers; golden pin change is disclosed |
| Tests against the pre-mortem catalogue | Clean (EV rows deferred by design) | 19 rows mapped; explore Hypothesis on the 3 property tests passes |
| Docs | F5 | Read N065, README, docs index, dependencies, implementation-notes lines |
| Nine baseline regressions | Inherited (confirmed) | The diff of dev/H200 only appends `dino`; `config.py` additions are additive. Each failing assertion (editor order, Qwen reference budget, WeeLLM provenance, missing worktree `.venv`, correction deadline fixture, WinError32 lease teardown) is unrelated. Author receipts `.tmp/dino-a1/pytest-baseline.txt` and `pytest-serial-baseline.txt` show the same failures on an eee5738 copy. Not rerun. |

## Tests and probes run (all through the slot limiter, canonical `.venv`, `ANTHROPIC_BASE_URL` removed, `-n` at most 2)

| Item | Class | Result |
|---|---|---|
| `pytest test_dino_service.py test_dino_artifacts_backend.py test_wp12_service_profiles.py test_auto_reference_off_golden.py -n 2` | unit / mock_contract | 266 passed, 16.6 s (torchvision present; no skips) |
| `pytest test_dino_service.py -k property --hypothesis-profile=explore` | unit (property) | 3 passed |
| Header key/shape probe after Transformers renaming, 8 artifacts | CPU metadata | All complete |
| Construction/processor dtype race probe | CPU, labelled loader double | F1 reproduced |
| Envelope latch probe | CPU, labelled loader double | F2 reproduced |
| Diagnostic listener probe | CPU | F4 reproduced |
| Reviewer mutants R1-R3 plus copy baseline | mutant | 3/3 survived (F3) |

**not_run:**

- Ruff/mypy: no concrete suspicion; the author and PM own them.
- Full suite and broad regressions: policy.
- Rerun of the nine baseline cases: confirmed by reading.
- Any GPU, real weight load, Linux or live HTTPS run: forbidden.
- Re-run of the author's 10 mutants: sampled through receipts only.

Scratch (`.tmp/review-claude-dino`) was deleted after the review.

## Handoff

- **Current status:** REVIEWING. Claude review FAIL (F1 P2, F2 P2).
- **What was already done:** delta tests are green; artifact identity and key coverage are verified from metadata; the batch-1 rule is verified; findings are reproduced with CPU probes.
- **What the next agent must do:**
  - Fix F1 and F2 as classes and add the two regression tests described.
  - Add the F3 consumption tests and fix `select_listener` for F4.
  - The PM corrects the docs/audit wording (F5) and decides N1.
- **What must not be repeated:** the key-coverage probe (complete for all 8 artifacts) and the baseline triage of the nine inherited cases.
