> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DINO-SERVICE fix round 1: delta re-review (Claude Opus 5.5)

Agent review under PM delegation, high-risk lane, re-review of the delta only (CLAUDE.md s13 step 5). Delta `f0cad67..fc74be9` (17 files), worktree `.tmp/worktrees/r3-dino-service`. CPU only; no GPU, real weight load, download or network. A Gemini reviewer covers the same delta statically; this review owns the runtime probes.

**Verdict: FAIL (1 x P2 regression in changed lines).** Every listed finding is fixed. However, the C-F4 fix imports the DINO server into `owned_service_diagnostics.py`, which pulls the whole DINO stack into the served and capacity-one evidence hash scopes. The tracked `test_evidence_hash_scopes.py` goes from 15 to 19 failures. The 15 baseline failures come from a1's `config.py -> dino_identity` import, which both first reviews missed (residual R1).

## Per-finding status

| ID | Status | Evidence (reproduced unless stated) |
|---|---|---|
| C-F1 dtype race | FIXED | Probe `p_dtype_race.py` pauses a **real** `from_pretrained` inside the model `__init__`, with every Transformers init context active, on tiny random v2/v3 models saved locally. With the new fp32 build: peer default dtype stays fp32, the real processor output equals the isolated one exactly, the peer forward is equal, and `set_default_dtype` is only called with fp32. Control with a bf16 build reproduces the old drift: v2 processor output differs; v3 output dtype is bf16. Equivalence check: direct `from_pretrained(dtype=bf16/fp16)` vs fp32 build + `.to(dtype)` + RoPE restore gives 0 mismatches over all parameters and buffers (43 for v2, 42 for v3, including the non-persistent fp32 `inv_freq`) and a bit-identical forward. N065 sentence corrected. Tracked `test_peer_build_never_changes_preprocessing_dtype` passes. |
| C-F1 class sweep | Closed | Transformers 5.17 loader global setters (`modeling_utils.py`, `core_model_loading.py`, `initialization.py`): the only `torch.set_*` is `local_torch_dtype`. The other global patches observed during a real paused build are `torch.linspace` -> `_safe_linspace`, `PreTrainedModel.tie_weights` -> no-op, and `torch.nn.init.*` guards. They are benign for peers: linspace still defaults to CPU, and inference never ties or initializes weights. `apply_patches` is a no-op with no registered mapping. The meta-device `TorchFunctionMode` is thread-local: during the build, a peer's `torch.tensor` and `torch.zeros` are on CPU. |
| C-F2 latch + config check | FIXED | Probe `p_f2_f4.py`: the first review's F2 profile (CPU fp32, native, 4096 tokens, 896^2 px, 1 GiB) is now refused at validation. So is dev giant + native + batch 4. Tracked `test_precompute_refusal_does_not_fault_service` uses the real `_encode_sync` guard, processor and tiny forward: refusal, then `/health` 200, then a small request served, then a clean close. `test_compute_resource_failure_still_latches` keeps compute faults latched. Reviewer mutant RM3 (exempt every `DinoError` from the latch) is killed. |
| C-F3 consumption tests | FIXED | `test_missing_discovered_gpu_refused_with_microbatching` uses batch 2, so it reaches the `effective_devices != device_ids` guard. `test_load_consumes_precision_and_thread_configuration` asserts TF32 and threads at the consumer. Author mutants M5-M7 are killed (sampled from receipts, not rerun). Audit test names corrected. |
| C-F4 listener + loopback | FIXED in behaviour, with a regression (F1 below) | `select_listener(dino profile, "dino")` returns `dino.api` (port 8092); `configs/dev.yaml` now gives `ServiceBoundaryError`. The loopback validator lists `dino.api`, and all four bad siblings are refused (tracked). |
| G-F4 staging codes | FIXED | Six-row tracked test (before/after copy x two known codes plus unexpected); cleanup verified. |
| G-F5..F7 | Recorded as residuals | Task file, fix-round section "not_run, residuals": each has a reason and a PM question. Acceptable as non-code residuals. |
| N1 standalone profiles | FIXED | `git diff eee5738 fc74be9 -- configs/dev.yaml configs/linux-h200.yaml` is empty (byte-identical). Golden pins are back to pre-DINO values `a44f...` / `c3ef...`, and `test_auto_reference_off_golden.py` passes. Probe `p_profiles.py`: each moved `dino` block equals the f0cad67 dev/H200 block exactly. Both profiles load as `service_profile: dino`. No DINO doc, source or test still references dev/H200. |
| Batch-1 rule | Holds | Dev 8 GB: 1 worker, batch 4; batch 1 is refused with both field names. H200: 2 workers, batch 16; batch 1 is accepted only with 2 workers (barrier-preload design). Activation at max batch: dev 12.7 MB <= 6 GiB; H200 50.6 MB <= 64 GiB. |

## Findings

### F1 P2 (reproduced, regression in changed lines): DINO launcher import widens correction and editor evidence hash scopes and turns tracked tests red

- **Where:** `src/image_correction/owned_service_diagnostics.py:283-286`. The new `from .dino_server import main as dino_main` is inside `invoke()`.
- **Mechanism:**
  - `tests/unit/test_evidence_hash_scopes.py` requires every evidence manifest (`images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, the capacity-one scope, and others) to equal the static project-import closure "at every level". Function-level imports are included.
  - `owned_service_diagnostics.py` is in the served and capacity-one closures.
  - The new import therefore adds `dino_server`, `dino_service`, `dino_backend`, `dino_capacity`, `dino_environment`, `dino_artifacts` and `dino_identity` to both scopes.
- **Steps:**
  1. In the worktree, run through the slot limiter: `pytest -n 2 tests/unit/test_evidence_hash_scopes.py`, with PYTHONPATH set to the worktree `src`.
  2. Repeat on `git archive` copies of `eee5738` and `f0cad67`.
- **Observed:**
  - `eee5738`: 5/5 `top_scope` cases pass.
  - `f0cad67`: 15 failed. Each failure reports `missing: ['dino_identity.py']` (residual R1).
  - `fc74be9`: 19 failed. The served and capacity-one cases now report `missing: ['dino_artifacts.py', 'dino_backend.py', 'dino_capacity.py', 'dino_environment.py', 'dino_identity.py', 'dino_server.py', ...]`. Four new failures: `test_f4_scope_rejects_missing_proposal_or_authority[placement_authority.py|reviewed_placement.py - capacity-one|served]`.
- **Expected:** the correction and editor evidence scopes are unaffected by a service the correction runtime does not consume. This is the same intent as PM decision N1, applied to source hashes instead of the configuration hash.
- **Wrong outcome:**
  - The canonical CI suite fails.
  - Making it green by extending the manifests would bind served and capacity-one Images Edit evidence to the DINO server, service and backend source.
  - Every later DINO edit would then stale qualified correction and editor evidence.
  - The author's checks did not run this test, although it statically covers both changed modules.
- **Bug class:** evidence-scope coupling through a new import edge in a shared module. Sibling sweep:
  - `config.py:38 -> dino_identity` (a1, residual R1).
  - No other non-DINO module imports `dino_*` (grep).
  - `b3_cluster_smoke` and `test_wp12_service_profiles` pass.
- **Minimal fix (either):**
  1. Remove `dino` from the owned-service diagnostic: exclude it from the `choices` and from `select_listener`, and fail closed with `ServiceBoundaryError`. This is the first review's alternative fix.
  2. Give DINO its own diagnostic entry inside the DINO module tree, so that no module in a correction scope imports it.

  Then rerun `test_evidence_hash_scopes.py`. The import can be removed only together with residual R1, or the PM decides R1 separately.

## Residuals (unchanged code; non-blocking per step 5)

- **R1 (P2-class, review miss, logged):** a1 `config.py:38` imports `dino_identity`. This adds `dino_identity.py` to all five evidence closures and causes 15 tracked failures at `f0cad67`. Both first reviews, including this family's, missed it. It does not fail this attempt by itself. Options:
  - The PM accepts adding the data-only `dino_identity.py` to the five manifests. This is an evidence-scope decision: it re-hashes those scopes.
  - The DINO identity checks move out of the shared `config.py` import graph, for example through lazy validation in the DINO service module.

  Fix together with F1.

## Non-blocking notes

- **N-a (P3, test adequacy; reviewer mutants survive):** two parts of the new config-time activation check are untested.
  - RM1: `activation_budget = self.max_ram_bytes` on every device (ignores the VRAM budget on CUDA) survives. In `test_activation_budget_rejects_worst_case_batch`, batch 64 x 4096 tokens (about 27 GB) exceeds both the 8 GiB RAM and the 1 GiB VRAM budget, so the CUDA case does not discriminate which budget is used.
  - RM2: processor-mode tokens `(224 // P) ** 2` replaced with `1` survives. No test exercises the processor-mode branch.

  The current code is correct (reasoned). The audit rows for `max_ram_bytes / max_vram_bytes_per_worker` and `max_patch_tokens / preprocessing_mode` over-claim. Fix: add a CUDA case with RAM above the estimate and VRAM below it, and a processor-mode refusal case (for example giant, CPU, small RAM).
- **N-b:** the two new default-dtype guards (`precision_unsupported` at load and encode) are untested. They are defensive and currently unreachable in the standalone process.
- **N-c:** `construct_dino_model` documents "the load caller always constructs in fp32" but does not enforce it. Asserting `kwargs["dtype"] is torch.float32` inside it would make the invariant local.
- **N-d:** the config check uses `max_patch_tokens` even when `max_image_pixels` bounds tokens lower. This can over-refuse, but it fails closed.

## Coverage table (delta only)

| Dimension | Result | How checked |
|---|---|---|
| C-F1 correctness and class closure | Fixed | Real paused `from_pretrained` race probe (fp32 and bf16 control) on both families; construction equivalence over all parameters, buffers and forward; Transformers loader global-setter sweep |
| C-F2 latch and config | Fixed | Original reproduction profile refused; tracked recovery and still-latch tests; RM3 killed |
| C-F3, C-F4, G-F4 | Fixed | Tracked tests; listener probe; reading |
| G-F5..F7 | Recorded | Task residuals read |
| N1 profiles and hashes | Fixed | Byte diff vs `eee5738`; block equality probe; golden test |
| Batch-1 rule | Holds | Profile probe |
| Evidence binding (source scopes) | **F1** + R1 | `test_evidence_hash_scopes.py` on `eee5738`, `f0cad67` and `fc74be9` |
| Configuration audit rows | N-a | 3 reviewer mutants; row-by-row read of the fix-round audit delta |
| Lifecycle / cleanup | Clean | Recovery test closes cleanly; executors joined; no servers started |
| Security / secrets | Clean | Loopback listener inventory; no `.secrets` access |
| Docs | Clean | N065, notes index, implementation-notes lines match the code |

## Tests, probes and mutants (slot limiter, canonical `.venv`, `ANTHROPIC_BASE_URL` removed, user site and bytecode off)

| Item | Class | Result |
|---|---|---|
| `pytest -n 2` on test_dino_fix_round, test_dino_service, test_dino_artifacts_backend, test_auto_reference_off_golden, test_wp12_service_profiles, test_evidence_hash_scopes, test_b3_cluster_smoke, test_loopback_test_security (3 live-socket tests deselected) | unit / mock_contract | **666 passed, 19 failed (all test_evidence_hash_scopes, F1/R1), 3 skipped** (Linux-only ownership, POSIX symlink, WinError 1314) |
| `test_evidence_hash_scopes` on `git archive` copies of `eee5738` and `f0cad67` | unit | `eee5738` top_scope 5 passed; `f0cad67` 15 failed (2 errors are artifacts of the partial copy) |
| `p_dtype_race.py` (real `from_pretrained`, tiny random local weights) | CPU, labelled tiny models | C-F1 fixed; bf16 control reproduces the old drift |
| `p_profiles.py`, `p_f2_f4.py` | CPU config | N1, batch-1 rule, F2 validation and F4 listener confirmed |
| Copied-tree baseline (3 DINO test files) | mutant baseline | 247 passed |
| RM1 config budget always RAM | mutant | survived (N-a) |
| RM2 processor tokens -> 1 | mutant | survived (N-a) |
| RM3 latch exemption widened to all `DinoError` | mutant | killed (`test_compute_resource_failure_still_latches`) |

**not_run:**

- Ruff, format and mypy: no concrete suspicion; author and PM own them.
- Full suite: policy.
- The author's 10 mutants: sampled from receipts only.
- The 3 live loopback socket tests: deselected, as the author did.
- Any GPU, real weight load, CUDA `.to(device, dtype)` path, Linux run or live HTTPS: forbidden or unavailable. The CUDA cast equivalence is reasoned from the CPU result and the torch `Module.to` semantics.
- The first review's old race, latch and listener probes: superseded by the tracked tests plus the stronger real-loader probe above.

Scratch `.tmp/review-claude-dino-fix1` (probes, tiny models, copied trees, basetemps) was deleted after the review.

## Handoff

- **Current status:** REVIEWING. Claude delta re-review FAIL: F1 P2 regression; all listed findings fixed.
- **What was already done:** every listed finding was verified fixed with runtime evidence. The C-F1 class is closed against a real `from_pretrained`. N1 bytes and hashes are restored. The batch-1 rule is confirmed.
- **What the next agent must do:**
  - Fix F1 and residual R1 together: the evidence-scope import edges from `owned_service_diagnostics.py` and `config.py`.
  - Add the N-a test rows.
  - Run `tests/unit/test_evidence_hash_scopes.py` in addition to the DINO files.
- **What must not be repeated:** the C-F1 race and equivalence probes (closed), the N1 byte and hash checks, and RM1-RM3.
