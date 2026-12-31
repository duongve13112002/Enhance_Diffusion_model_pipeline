> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MULTIREF-SIZE task (decision 447)

Research: [docs/note/R3-multiref-size.md](../docs/note/R3-multiref-size.md). Requirements: R-261 (reference contract). Branch `r3-multiref-size-20261022`, base `20eb51fd`. Not committed. No GPU.

## Task brief

- **Goal:** every FLUX.2 Klein reference keeps its own size on the routes that choose it, with a required per-route profile value `reference_size_policy`.
- **Done check:** focused tests green; Ruff and mypy once; 3-8 mutants; audit rows below; no GPU step run.
- **Scope:** `config.py`, `reference_downscale.py`, `flux2_editor.py`, `runtime_pins.py`, `private_flux_evaluation.py`, `editor_service.py`, `openai_images_correction_route.py`, `flux2_private_http.py`, `images_edit_qualification.py`, `images_edit_served_evidence.py`, `flux2_smoke.py`, committed profiles, tests, docs. No new module (evidence hash scopes).
- **Run limit:** CPU only. No GPU, download, network or provider call.
- **Trivial:** no. Step 0 plan approved by the PM ("PM go", answers 1-5).

## Step 0 (approved)

- **Failure modes:** the hook misfires on the source path; a Diffusers change moves the hook points; mixed sizes admitted by one layer and refused by another; a profile silently defaulting; evidence hash scope misses a module.
- **Plan:** policy value in the binding, the listener, the backend config and `ReferenceCap`; instance hook on the pinned inpaint pipeline, bound to pinned file hashes; guard skipped only under `per_reference`; profiles state the value; tests per attack class.

## Research evidence

See the note. Added by this step: generation route pipeline proof (below), pinned file hashes.

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Pipeline behind the generation route | `flux2_image_backend.py:216-226` (`_load`, regular), `:181` (`reference_generate_batch`), `:439-447` (global edit), `flux2_editor.py:857-870, 904-913` | raw | Regular route loads `_load_pinned_weellm_pipeline(config, pipeline_name="Flux2KleinPipeline")` (safetensors: `load_safetensors_pipeline(..., pipeline_name=...)`); `pipeline_flux2_klein.py:762-811` loops per image. | code inspection |

## Configuration impact

| Setting | Schema | Profile source |
|---|---|---|
| `reference_size_policy` (`one_size` / `per_reference`) on the Images Edit binding | `OpenAIImagesEditBinding` (required key, null exactly when `reference_max_pixels` is null) | every committed profile with an `openai_images_routes` entry |
| same value on the managed listener | `LocalEditorSettings` (required key, null exactly when `max_pixels_per_reference` is null) | every committed profile with a `local_services` entry |
| same value in the worker | `Flux2BackendConfig` (required field, null exactly when references are off) | built from `LocalEditorSettings` in `editor_service.py` |
| same value in the cap | `ReferenceCap.size_policy` (required) | built from the binding |
| pinned pipeline file hashes | `runtime_pins.py` (artifact-bound) | none (not a user choice) |

## Steps

1. Policy plumbing: `config.py` (binding, listener, equality), `reference_downscale.py` (`ReferenceCap.size_policy`, guard only under `one_size`), `private_flux_evaluation.py`, `editor_service.py`, `openai_images_correction_route.py`, `flux2_private_http.py` (schema 0.6), `images_edit_qualification.py` (probes and required cases follow the policy); 19 YAML profiles state the value.
2. Hook: `flux2_editor.py` (`install_per_reference_hook`, `verify_per_reference_hook_points`, `_validate_reference_sizes`) bound to the LF-normalised SHA-256 of 3 Diffusers files in `runtime_pins.py`; installed only for `per_reference` on the native-mask pipeline. The generation route (`Flux2KleinPipeline`) never gets it.
3. Tests: new `test_flux2_per_reference_hook.py` (32) and `test_r3_multiref_size_policy.py` (18); about 30 existing test files updated for the required value.
4. Docs: `docs/editors.md`, `configs/README.md`, N032 pointer, note R3-multiref-size (GPU plan incl. the generation-route mixed run), index row, `implementation-notes.md` entry.

## Checks (each once)

- Focused slice (all affected files plus `test_evidence_hash_scopes`, `test_runtime_pins`, `test_images_edit_served_evidence`): 1152 passed, 5 skipped (Linux procfs, worktree has no own `.venv`, ignored diagnostic runs absent). `test_auto_reference_use_guard.py` alone: 75 passed (1000 s). Not the full suite (worktree rule).
- `ruff format` + `ruff check`: clean. `mypy src`: no issues in 395 source files. (`mypy src tests` has 8904 pre-existing test errors; CI runs plain `mypy`.)
- Mutants on a scratch copy (`.tmp/r3-multiref-size/mut`, focused tests, 2 workers, tracked files untouched): 8/8 killed. M1 cap guard inverted (downscale); M2 listener `one_size` check dropped (listener); M3 digest check removed (hook); M4 adapter `one_size` check swapped (hook, multireference); M5 hook installed for `one_size` (hook); M6 mismatch probe always on (qualification; the first run was a false kill from missing root requirement files in the copy, fixed and rerun: 1 real failure, 104 passed); M7 binding/listener equality dropped (policy); M8 non-multiple refusal dropped (hook).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `reference_size_policy` on the Images Edit binding | `editor.openai_images[_routes].*.reference_size_policy` | `OpenAIImagesEditBinding`: required key, `one_size`/`per_reference`, null iff cap null | r1-private = `per_reference`; linux-h200 and both vLLM-Omni examples = `one_size` (fix round 1, item 5); others null | override: `test_both_policies_are_accepted_when_listener_and_binding_agree`; refusal: `test_an_invalid_policy_*`, `test_a_missing_policy_key_is_refused_*`, `test_a_policy_without_a_cap_*` | the two literals are the schema of a configurable value: configurable |
| same value on the managed listener | `editor.local_services.*.reference_size_policy` | `LocalEditorSettings`; binding must equal listener | r1-private listener `per_reference` | override: same test; refusal: `test_a_binding_that_differs_from_its_listener_is_refused_both_ways`, missing key refused | configurable |
| worker/backend value | `Flux2BackendConfig.reference_size_policy` (from the listener) | required, null iff references off | built in `editor_service.py` | adapter policy matrix in `test_flux2_per_reference_hook.py` (override); backend config refusal test | configurable |
| cap policy | `ReferenceCap.size_policy` (from the binding) | required field | built per route | `test_reference_downscale.py` per-policy tests (override and `one_size` mixed refusal) | configurable |
| listener geometry check | `FluxReferenceListenerService(reference_size_policy)` | `FluxRouteError` when absent | r1-private | `test_flux_reference_listener.py` both policies, missing value refused; capability identity includes the policy | configurable |
| qualification probes and required cases | `EndpointProbe.listener_reference_size_policy` | unknown value raises | derived | `test_images_edit_qualification.py` both policies; unknown refused | configurable |
| HTTP report case policy | `HttpReferenceCase.reference_size_policy`, schema 0.6 | tampered or missing refused | derived | `test_flux2_private_http.py` tamper variants | protocol-bound |
| pinned Diffusers file digests (3) | `runtime_pins.DIFFUSERS_REFERENCE_HOOK_FILES` | hook refuses on any mismatch and leaves the pipeline untouched | not a user choice | digest mismatch refusal in `test_flux2_per_reference_hook.py` | artifact-bound (pin `e0118ade2f60`) |
| `_REFERENCE_CROP_ARGUMENT_COUNT = 2` | `flux2_editor.py` | six changed call shapes raise `unsupported_runtime` | not a user choice | hook call-shape tests | protocol-bound (pinned `preprocess` signature) |
| reference cap pixels, soft/hard limits, size multiple | existing profile values, unchanged | unchanged | unchanged | existing tests | configurable (no change) |
| model, path, device, dtype, workers, steps, guidance, seed, retries, deadlines, cache/temp/output paths, lifecycle | unchanged; the hook adds no process, file, cache or weight | n/a | n/a | n/a | no new value |
| Qwen routes | null cap and null policy; config refuses either | `config.py` Qwen refusal | `configs/dev.yaml` | `test_the_qwen_route_declares_no_cap_and_no_policy_and_refuses_both` | n/a |

No `defect` literal remains in the changed path.

## not_run

- GPU: every run of the note's plan (same-size parity, mixed portrait+landscape on the native-mask and on the generation route, VRAM, latency, numerics).
- Qwen live (upscaling a small reference is upstream behaviour, code inspection only); vLLM-Omni live and its source re-read (open item in the note); FLUX requalification (reports are stale by design, scope table in the note).
- Full suite and Windows+Ubuntu CI (PM runs them).
- Mutants beyond the 8 above; Hypothesis explore profile (no new grammar or parser).

## Fix round 1 (PM, from the Sonnet review: READY, 5 x P3)

| # | Finding | Fix | Evidence |
|---|---|---|---|
| 1 | flatten branch never ran (mutant M2 survived) | `test_prepare_image_latents_receives_one_entry_per_reference` now passes `[source, _ReferenceSet]` like the pinned call (`...inpaint.py:1136`) and asserts plain tensors in order | M2 `extend` -> `append` killed; new N1 (reversed order) killed |
| 2 | same-size id check compared a list with itself | two new tests run the real pinned `prepare_image_latents` with a labelled VAE stand-in (16x pooling, pixel-dependent): same-size 1, 2, 3 references hooked vs the unhooked batched upstream path, `torch.equal` on tokens and position ids; mixed sizes vs each reference through the unhooked path alone | pass; the stand-in replaces only the VAE forward |
| 3 | stale-evidence list too narrow | note "Requalification" now has a scope table (13 scopes, each computed by importing the hash sets, marked required or not for the 8 GB FLUX generation route) | `scopes.py` probe output; Qwen base/service/HTTP, Gemini reference and smoke, embedding smoke, SDXL service and capacity-one all stale, not required |
| 4 | served report gained a key at v7 | served v7 -> v8, capacity-one v4 -> v5, global edit v1 -> v2, TLS forms v8 -> v9 and v5 -> v6 (one above the normal schema, the R2 P4a convention); the reader refuses an older schema as not current and a report that lacks `reference_size_policy` or records another policy than its binding's | rows in `test_a_report_that_does_not_describe_the_current_route_is_refused` (v7, wrong policy, missing key); N2, N3, N4 killed |
| 5 | external vLLM-Omni moved to `per_reference` on a summary | `linux-h200.yaml`, both vLLM-Omni examples back to `one_size` with a comment; open item recorded in the note; docs and tests updated (`test_r3_multiref_size_policy`, `test_openai_images_production_and_geometry`) | profile test covers all three files |

Checks once on this round's bytes: hook and policy files 54 passed; served/TLS/route/global-edit/capacity-one/hash-scope slice 723 passed, 4 skipped; config/profile slice 749 passed, 37 skipped, 1 failed (the production-geometry test that read the vLLM-Omni example policy; fixed and rerun: 26 passed); `ruff format --check` and `ruff check` clean; `mypy src` clean (395 files). Mutants on a scratch copy, 5/5 killed: M2, N1 (flatten order), N2 (policy check dropped), N3 (schema reverted to v7), N4 (key presence not required).

## Handoff

- **Current status:** implemented and CPU-verified on branch `r3-multiref-size-20261022` (base `20eb51fd`, PM commit `50ca2801`); fix round 1 is uncommitted in the worktree. Awaiting the Gemini review.
- **What was already done:** steps 1-4 above, the checks and 8 mutants; fix round 1 (five P3 items above, five more mutants killed); the note and `implementation-notes.md` updated.
- **What the next agent must do:** the PM merges `r3-gen-ref-downscale-20261022` first, then this branch is rebased (both touch `config.py`; the generation profile there must carry `per_reference` for the FLUX generation route, and every YAML needs `reference_size_policy` next to its cap). Then schedule the single FLUX requalification with the note's GPU plan, including the mixed portrait+landscape run on the generation route and the H200 Qwen small-reference check.
- **What must not be repeated:** the full suite in this worktree; re-deriving the generation-route class proof (`flux2_image_backend.py:216-226`); the CRLF digest mistake (digests are LF-normalised); any site-packages edit or Diffusers re-pin.
