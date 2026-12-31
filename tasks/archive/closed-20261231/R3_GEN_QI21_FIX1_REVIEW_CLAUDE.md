> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-QI21 fix round 1: delta re-review (Claude Opus 5.5)

This is an agent review done under user delegation (decision 112, step 5). It covers only the delta `6729dc1..6b63717` in worktree `.tmp/worktrees/r3-gen-qi21`. Gemini reviewed the same delta statically. This review owns the runtime probes.

## Verdict

**PASS with residuals.** Every listed finding is fixed, and all decisive checks pass:

- The Edit base digest is the same in all five generation states.
- A consistent qualified pair of reports can be produced.
- Concurrent qualified requests no longer stall the event loop.
- External profiles refuse only the fields they cannot map.

Two P2 class remainders were found in unchanged code (N1, N2). The first reviews missed both. By decision 112 step 5 they are residuals and do not fail the attempt. I recommend fixing both before the GPU qualification batch. There are also two P3 items (N3, N4).

## Per-finding status

| ID | Status | Evidence |
|---|---|---|
| C-F1 evidence cycle | **FIXED** (cycle and decisive checks). The class is PARTIAL; see N1. | `probe_f1` ran on real `configs/dev.yaml`. `generation_listener_digest` does not change when either `service.capability_evidence_sha256` or `concurrency_evidence_sha256` changes (G1: `False`, `False`). It does not change with Edit `inference_steps` either. `_base_config_sha256` now pops the only field that attempt 1 added (the base commit `415b9b7` had no `generation_settings_json`), so the Edit base payload has its pre-generation shape again. `test_edit_base_digest_independent_of_all_generation_states` and `test_generation_listener_digest_and_consistent_evidence_pair` pass. Generation evidence no longer binds any Edit evidence, so a consistent pair exists. |
| G-1 error envelope | **FIXED.** The class is PARTIAL; see N2. | The premise was false for the real SDK. Installed openai 3.13.0 `_client.py` `_make_status_error` already passes `body=body.get("error", body)`. The fix accepts both shapes and causes no regression. In `probe_g1`, real SDK `BadRequestError`, `RateLimitError` and `InternalServerError` objects, built through `_make_status_error_from_response`, map exactly: `invalid_prompt` 400 with param `prompt`, `overloaded` 429, `generation_disabled` 503, `out_of_memory` 507. The Edit mapper `_server_error_code` behaves the same as before for SDK errors, because the SDK sets `.code` from the same unwrapped body. |
| G-2 RGB/RGBA | **FIXED.** See P3 N3. | Verified in pinned Diffusers `pipeline_qwenimage21.py:841-842`: the VAE decodes and then calls `VaeImageProcessor.postprocess`. In `image_processor.py:128-149`, `numpy_to_pil` calls `Image.fromarray` without a channel slice, so 4 channels become RGBA. The fix flattens RGBA through the existing `flatten_rgba_over_white` and refuses other modes with `output_mode_unsupported`. The RGB, RGBA and L/CMYK tests pass. |
| C-F2 per-request stall | **FIXED** (reproduced) | `probe_f2` uses the REAL `implementation_digest` (179 files), not a double. Server, 2 concurrent qualified POSTs: per-request digest calls 0, maximum loop stall **16 ms** (the Windows timer tick). The attempt-1 stall was 5.59 s. Server, 4 concurrent: 2 got 200 and 2 got a 429 at capacity, stall 16 ms. Client, 4 concurrent: the digest runs once at construction and 0 times per request; stall 16 ms. Changing the evidence bytes still refuses (tracked test). |
| C-F3 guard tests | **FIXED** (mutants) | My R1 replay (server field allowlist, `if False:`) was **killed** by `test_qualified_server_refuses_each_unqualified_requested_field`. My R2 replay (managed receipt `validate_for` replaced by `pass`) was **killed** by `test_managed_client_rejects_each_mismatched_receipt`. The ATK-PRO-03 and ATK-EVI-01 handoff rows are corrected. |
| G-3 per-runtime fields | **FIXED** | `probe_g3` used the real `linux-h200.yaml` (full profile loads) and the SGLang example's `generation` block. The full SGLang profile is documented as noncomposable. With the checked-in `extension_map: {}` and fixed `[precision]`, the request is refused before transport with `runtime_field_unsupported` and param `num_inference_steps`, which is a precise refusal. When steps, seed and CFG are mapped, the client sends exactly `{guidance_scale, seed, num_inference_steps}` and never sends precision. Requesting `negative_prompt` is refused with param `negative_prompt`. A precision override is refused. No requested value is dropped silently. `server_fixed_fields` is bound by `deployment()`. |
| G-4 attack tests | **FIXED** | `test_8gb_admission_rejects_2048_resolution` and `test_logger_redacts_auth_header` exist and pass. |
| P3: C-F4 | **FIXED** for the profile and backend precision gate (tested). The N072 sentence "Disabled blocks do not constrain Edit" is still false for the HTTP and served scopes; see N1. | |
| P3: C-F5 smoke | **FIXED** | Seeds are `seed + sample * n`. Package versions are collected with safe lookup, including `httpx2`. A `smoke_failed` marker is written for any exception, and `BaseException` is re-raised. |
| P3: C-F6 | **FIXED** | There are effect tests for concurrency limits 1 and 3 and for the candidate byte boundary. The retained literals are classified. |
| P3: Opus notes | **FIXED** | The worker generation branch now redacts the prompt and the negative prompt, and a diagnostic launch is refused. The double-cancel leak is fixed by an await-free release plus an idle `Event`, and a tracked test covers it. |
| P3: Gemini | **FIXED** | Smoke metadata lookup. The managed client is refused when `editor.local` has no managed Qwen listener. |

## New findings

### N1 (P2, unchanged code, C-F1 class remainder, reproduced): Edit HTTP and served evidence still bind generation-only state

- **Bug class:** identity and binding; configuration for one operation leaks into the evidence of the other.
- **Code path:**
  - `qwen21_qualification.py:2310-2337`: `http_configuration_sha256` hashes `local.model_dump(mode="json")`, including `images_generations` and its `evidence_path`/`evidence_sha256`.
  - It is checked at serve time: `managed_service_server.py:270-274` calls `validate_qwen21_http_report`, which compares at `qwen21_qualification.py:2228`. This applies whenever `reference_evaluation_enabled` is on, as it is for dev `qwen-image`.
  - Sibling: `images_edit_served_evidence.py:785-791` compares the recorded and current `listener.model_dump`. That dump includes `images_generations`. It is reached through `external_openai_services.py:261-276` for `qwen-image-images-edit` and `qwen-image-base-images-edit`.
- **Steps:**
  1. `probe_f1` loads dev in five generation states, through temporary `configs/evaluation/*.local.yaml` files that were deleted again.
  2. It calls the real `http_configuration_sha256` with a binding double for the route id and the two report hashes.
- **Observed:**
  - H1: there are 5 distinct digests (absent `0070bdf3`, disabled `2cb17d72`, qualification `cb6f9594`, qualified-a `193d98e7`, qualified-b `b889e76b`).
  - H2: the listener dump carries the generation `mode` in every non-absent state.
- **Expected:** both Edit scopes are invariant across generation-only state, as the base digest now is.
- **Concrete wrong outcome:**
  - Moving dev `images_generations.mode` from `disabled` to `qualification`, which is needed for the generation probes, makes the Qwen HTTP report stale. The managed Qwen listener then refuses to start with "Qwen-Image route evidence is invalid".
  - Moving to `qualified` with sha G stales it again, and it also stales the served reports of the two Qwen Images Edit routes.
  - A consistent pair is still reachable, because G no longer binds E: qualify G first, then re-qualify Edit HTTP and served evidence. However, every generation evidence refresh takes a qualified Edit route offline and costs a GPU Edit re-qualification.
- **Minimal fix:**
  - Exclude `images_generations` from the `local` projection in `http_configuration_sha256`.
  - Exclude it from both the recorded and the compared listener dump in the served-report writer and validator.
  - Extend the five-state invariance test to both scopes.
- **Context:** the recorded r2-final Qwen HTTP report (`configuration_sha256 8ab1f79b...`) already fails to match this branch, both with and without the block, because of other R3 changes. The existing staleness therefore cannot be attributed to this delta. Re-qualification is already planned.

### N2 (P2, unchanged allowlist content, G-1 class remainder, reproduced): server generation codes collapse to `generation_transport_failed`

- **Bug class:** protocol and error boundary. The client allowlist is narrower than the codes the server emits.
- **Code path:**
  - The generation route returns `_service_failure` codes verbatim (`editor_service.py:1650-1680`).
  - Codes that are emitted but missing from `SERVER_ERROR_CODES` (`image_generation_client.py:445-475`) include:
    - `setup_required` (503), from the worker and parent allowlists.
    - Six `qwen_non_finite_*` codes (500), from `_finite_denoise_callback` in `generate_batch`.
    - `request_too_large` (413), `json_required` (415) and `invalid_json` (400), from `read_generation_json`.
  - Both `_bounded_async_transport:523-524` and the client mapper rewrite any unknown code to `generation_transport_failed`.
- **Steps:** `probe_g1` does two things:
  - An AST sweep of the `GenerationError` and `failure` literals plus the parent and service code sets, diffed against `SERVER_ERROR_CODES`.
  - Real openai 3.13.0 status errors fed through a transport double.
- **Observed:** `setup_required` 503, `qwen_non_finite_decode` 500 and `request_too_large` 413 each become `(generation_transport_failed, 502, None)`.
- **Expected:** every server error code survives the client boundary with its status.
- **Concrete wrong outcome:** a permanent setup fault, or a deterministic non-finite model failure, reaches the caller and the smoke script's `failure_code` as a retryable-looking transport failure. That misattributes the cause in qualification evidence.
- **Minimal fix:**
  - Add the missing codes, or import the server and finite code sets so the vocabulary has a single source.
  - Add a test that diffs the server-emitted vocabulary against `SERVER_ERROR_CODES`.

### N3 (P3, reasoned): `output_mode_unsupported` is dropped at the parent process hop

- **Code path:**
  - `editor_worker.py:337` emits the code.
  - The parent allowlist at `editor_process.py:806-827` does not contain it (confirmed by grep), so it raises `EditorWorkerProtocolError`.
  - That is a `RuntimeError`, so the service maps it to `runtime_failed` 500.
- **Outcome:** the precise code that the fix-round handoff claims for the worker, server and client vocabulary is lost on the real child path. The result still fails closed, and the pinned pipeline cannot produce such a mode.
- **Fix:** add the code to the parent set, plus a framing test.

### N4 (P3, mutant): listener inventory artifact fields are untested

My mutant R3 removed `"transformer_gguf_path"` from the `generation_listener_digest` inventory. It **SURVIVED** (231 passed: the fix-round file plus `test_image_generation.py`). Only a `base_url` change is asserted. Other inventory fields (quantization profile, manifest) would still catch most real artifact swaps. Fix: parametrize the listener test over the artifact, dtype and topology fields. An inventory sweep also showed that every excluded `LocalEditorSettings` field is Edit-only, FLUX-only or null for Qwen, so none is missing from the inventory.

## Shared-editor regression check

Eight Edit-side modules covering the changed shared functions were run: `test_qwen21_qualification`, `test_editor_worker`, `test_qwen21_editor`, `test_qwen_condition_size`, `test_sprint4_failure_contracts`, `test_openai_images_editor`, `test_evidence_hash_scopes` and `test_loopback_test_security`. Result: **487 passed, 5 skipped**. The 4 skips need the pinned Qwen tokenizer files, which are absent. The other skip needs Windows symlink privilege. There were no failures.

## Commands

Commands used the canonical `.venv` interpreter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=<wt>/src`. `ANTHROPIC_BASE_URL` was removed by name and TEMP/TMP pointed at the worktree `.tmp`. Pytest ran through `test_slot.py` with `-n 2`.

| Check | Result | Class |
|---|---|---|
| pytest `test_image_generation_fix_round.py test_image_generation.py test_auto_reference_off_golden.py` | 242 passed | unit / mock_contract |
| pytest 8 shared Edit modules (above) | 487 passed, 5 skipped | unit |
| `probe_f1` (C-F1 sweep, five states) | G1/G2 clean; H1 5/5 distinct, H2 dump carries generation | mock_contract |
| `probe_f1b` (recorded HTTP report vs branch) | no match with or without the block (pre-existing drift) | replay |
| `probe_f2` (real digest, heartbeat) | 16 ms maximum stall, 0 per-request digests | mock_contract |
| `probe_g1` (code sweep, real SDK errors) | 4 codes preserved; N2 gaps | mock_contract |
| `probe_g3` (real external profiles) | precise refusals; exact mapped extra_body | mock_contract |
| `probe_inv` (listener inventory sweep) | no missing shared field | unit |
| Reviewer mutants on a copied tree (origin asserted) | R1 killed, R2 killed, R3 survived (N4) | mutation |

## not_run

- 15 `test_editor_process.py` child-process failures (PM exclusion; no worktree `.venv`).
- Full suite, ruff and mypy (no concrete suspicion).
- Hypothesis explore (the grammar is unchanged in the delta).
- The author's 10 mutants (sampled through R1 and R2 only).
- A real child-process generation path, GPU, model load, external runtimes and network.
- `probe_base` (recorded base report vs branch): it could not run because the worktree has no `models/` artifacts and the recorded report fails the current package-identity schema.

## Handoff

- **Current status:** REVIEWING. Fix round 1 passes the delta re-review. N1 and N2 are P2 residuals in unchanged code (review misses); N3 and N4 are P3.
- **What was already done:**
  - All probes and mutants above.
  - Temporary `configs/evaluation/rv-claude-fix1-*.local.yaml` files were deleted after each load, and `git status` is clean.
  - Scratch `.tmp/rv-claude-fix1` (probes, copied tree, basetemps) was deleted at handoff.
- **What the next agent must do:**
  - PM: merge this with the Gemini delta review and decide on N1 and N2.
  - Recommended: fix N1 and N2 together with the PM's integration wording, before the GPU qualification batch. N1 decides whether generation qualification forces extra Edit HTTP and served re-qualifications.
  - Correct N072 "Disabled blocks do not constrain Edit" unless N1 is fixed.
- **What must not be repeated:**
  - Do not replay R1 or R2; both are now killed by tracked tests.
  - The C-F2 stall measurement is superseded by the tracked heartbeat test plus `probe_f2`.
  - Do not use the r2-final Qwen HTTP or base reports as a baseline; they are already stale on this branch for reasons outside this delta.
