> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FLUX2-GEN a2: delta re-review (Claude)

- **Reviewer:** Claude Opus 5.5 (opus-qa-high), second high-risk reviewer. This is an agent review under user delegation, not a human review. I did not read `tasks/R3_FLUX2_GEN_A2_REVIEW_SOL.md`.
- **Candidate:** `110ccc0` against `bff4d5d`. The worktree HEAD is `6ea8091`, which only adds the Sol review file, and `git status` is clean. Delta-only per CLAUDE.md s13 rule 5.
- **Inputs:** the fix brief `.tmp/pm-input/r3-flux2-gen-a2-sol.md`, both a1 reviews, the a2 section of `tasks/R3_FLUX2_GEN_TASK.md`, and the full source/config/test/doc delta.
- **Verdict: PASS.** No P0-P2 finding. Each item A-F and each listed non-blocking item is fixed as a class. Already-qualified native SDXL, Qwen and FLUX projections and generation listener digests are byte-identical on every profile. There are two P3 test gaps (surviving reviewer mutants) and a few observations, listed below.

## Findings

| # | Sev | file:line | Probe | Observed vs expected | Bug class | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| R-1 | P3 (non-blocking) | `src/image_correction/editor_service.py:423-427` | Mutant R1: replace the condition with `if reference_admitted:`. Then run `test_flux2_generation.py` + `test_flux2_generation_a2.py -k "global or batch or slot"` and the probe `test_zz_review_probe.py` | Tracked tests: **45 passed** (mutant survives). Probe on the candidate: global batch sizes `[1, 1]`. Probe on the mutant: one batch `[2]`, and both requests fail with `incompatible_batch` | Test gap on a changed line: the isolation that keeps two concurrent global edits apart is not covered | Track the probe (two concurrent same-size global requests through `EditorManagedService.edit` give batch sizes all 1) | reproduced |
| R-2 | P3 (non-blocking) | `src/image_correction/config.py:2024-2029` | Mutant R3: remove `or self.images_edit is None`. Then run `test_flux2_generation.py`, `test_flux2_generation_a2.py` and `test_wp12_a2_profiles.py` | **206 passed** (mutant survives). The runtime still fails closed: `create_editor_app` calls `check_global_evidence()` at construction (`editor_service.py:1451`), which raises when `endpoint_config is None` (`:1435-1442`) | Test gap: no refusal test for a non-disabled global block without Images Edit | Add a `LocalEditorSettings` refusal case with `images_edit: null` and `flux_global_edit.mode: qualification` | reproduced (survival); runtime backstop reasoned |

No other finding. R2 (prompt boundary `>` to `>=`) was **killed**: 4 of 8 boundary cases failed.

## Per-item verification (objective 1)

| Item | Fix (file:line) | My check | Result |
|---|---|---|---|
| A: Qwen micro-batching | `editor_service.py:423-427`. Only `request.capabilities == self.global_capabilities` (or the inherited `reference_admitted`, which matches the pre-a1 `4b673bd` code) gets a unique key | Read the code path: Qwen services never set `global_capabilities` (`:305`, set only at `:1452-1456`). Native FLUX requests carry `service.capabilities`, which has a different `capability_id` (`flux2_operations.py:65`). The tracked test `test_compatible_concurrent_qwen_edits_form_one_batch_of_two` passed in my run | fixed (class) |
| B: package identity | `managed_service_server.py:598-600` adds the complete `safetensors_package` dump to the generation digest, so layout, snapshot, transformer, manifest path/hash and convention are all bound (`config.py:1723-1731`, no excluded field). Qwen safetensors generation is refused (`config.py:2031-2034`). The global projection already contains the package through `edit_evidence_projection` | Profile probe: every GGUF FLUX and Qwen generation digest is unchanged from base. Tracked 8-case test passed. Old record bytes are asserted unchanged, never rebound | fixed |
| C: operation blocks | `config.py:2013-2029` (managed FLUX needs non-null `FluxGenerationSettings` and `FluxGlobalEditSettings`; foreign blocks are refused on any other listener). `managed_service_server.py:285-300` (global is passed independently of generation). `editor_service.py:1385` (app refuses a global policy on non-FLUX), `:1401-1406` (deployment works with `images_generations=None`), `:1633` (the `global_edit_disabled` branch is FLUX-only) | All 21 profiles load with the same status on base and candidate (`external-sglang-qwen-image-2-1.example.yaml` fails identically on both; not in the delta). Tracked null/absent/foreign/legacy tests passed | fixed (class) |
| D: independent global inference | `flux2_operations.py:35-36` (required `guidance_scale` with ge=le=1.0 and `inference_steps` 1..100). `flux2_image_backend.py:207-208, 352-361` use the global policy. `managed_service_server.py:625-627` removes native guidance/steps from the global projection; the policy dump adds the global ones | Installed Diffusers signatures as cited by a1/a2 (`pipeline_flux2_klein.py:616-637`) take both arguments. Profile probe: the native `edit_evidence_projection` digests for dev, H200, the example and both R1 profiles are identical on base and candidate; only the global projection changed, and no global evidence exists (all `disabled`). `flux2_smoke._config_sha256` drops `global_edit_settings_json` (`flux2_smoke.py:1254`) | fixed |
| E: global prompt budget | `flux2_image_backend.py:209-212`, inside `_validate_request`. The parent reaches it through `EditorProcessAdapter.compatibility_key` → `Flux2KleinNativeMaskBackend.compatibility_key` → `_validate_request` (`editor_process.py:537-538`, `flux2_editor.py:328-329`). The worker reaches it through `prepare_edit` before `_load` (`:133-139`). `request_prompt_text` covers transport and compiled prompts (`local_editor.py:618-623`). `len()` semantics match native (`flux2_editor.py:382`) | Tracked 8-case table passed. My R2 boundary mutant was killed | fixed |
| F: CPU RAM budget | `editor_safetensors.py:886-890`. CPU uses `ram_budget_gb`; CUDA keeps `min(RAM, VRAM-reserve)`. `device` is `Literal["cpu","cuda"]` (`config.py:1838`) | Tracked 24-case table (both families, both layouts) passed. The four stale fixtures now set `device="cuda"` explicitly, with no hidden runtime default | fixed |
| Non-blocking | Surviving a1 mutants M2/M3 → `test_global_record_rechecked_per_request_native_discovery_survives`, `test_process_generation_rejects_missing_or_wrong_seed_receipt`. service-info 503 coupling → `editor_service.py:1501-1549` (global withheld, native stays). No-listener identity → `config.py:5609-5628`. Bare 32 → `GEOMETRY_MULTIPLE` (`config.py:2057`; constant `image_generation.py:46` is artifact-bound) | All passed in my run. The no-listener check refuses safetensors identities when no listener exists. That fails closed and is no looser than the pre-a1 Qwen-only check | fixed |

## Regression scope (objective 2)

- **Evidence-hash scopes.** The profile probe (`profiles-cand.txt` vs `profiles-base.txt`) shows that native `edit_evidence_projection` digests and generation listener digests are byte-identical for every SDXL, Qwen and FLUX listener in all 21 profiles. The only changes are the five FLUX global projections, and those bind no evidence. Native FLUX evidence (`flux2_private_http.py:663`, `images_edit_served_evidence.py:799`), Qwen evidence (`qwen21_qualification.py:2340`) and the smoke configuration hash are therefore unaffected by the configuration delta.
- **Implementation-hash scopes.** The changed runtime files appear in the implementation source lists of the Qwen, FLUX and served-evidence qualifiers (`qwen21_qualification.py:230-289`, `images_edit_served_evidence.py:155-210`, `flux2_private_http.py:156-223`). GPU requalification was already mandatory after a1 and remains so after integration. This is not a new a2 regression.
- **Golden fixtures touched.** In `test_flux2_generation.py:574-584` the inversion (native steps/guidance no longer change the global projection) is correct under D. `test_editor_safetensors.py` gains only the explicit `device="cuda"`.

## Configuration audit check (objective 3)

| Value | Path | Validation | Profiles (dev, linux-h200, native-mask example, r1-c06, r1-private-flux) | Override / missing / refusal test | Literal class | Verdict |
|---|---|---|---|---|---|---|
| Global guidance | `flux_global_edit.guidance_scale` | StrictFloat, ge=le=1.0 | 1.0 in all five (diff confirmed) | `test_global_inference_invalid_values_refused` (2.0, NaN); `test_global_policy_every_key_required`; actual call value asserted | artifact-bound singleton (distilled Klein) | complete |
| Global steps | `flux_global_edit.inference_steps` | StrictInt 1..100 (same bound as native, `config.py:1847`) | 4 in all five | override 7 reaches the pipeline call while native stays 11; refusal 0/True/101; missing key | configurable; parser range safety-bound | complete |
| Operation objects | `images_generations`, `flux_global_edit` | non-null and type-checked on managed FLUX; foreign blocks refused | explicit disabled objects | null/absent/foreign/legacy tests | protocol-bound | complete |
| Package binding | `safetensors_package.*` | full selection in generation digest | GGUF profiles unchanged | 8-case old-record refusal | configurable artifact binding | complete |
| Prompt budget / RAM budget / Qwen batching / evidence recheck / seed receipt / no-listener identity / divisor | as in the a2 audit rows | as stated | unchanged values | tracked tests passed | as classified | complete; R-1/R-2 are test gaps only |

No hidden default or unclassified literal found in the delta. The `object()` key and the error strings are classified correctly.

## Procedural deviation (objective 4)

The overlapping `lastfix` and `regression` commands used distinct basetemps (`commands.md`). They shared only the pytest cache directory, which stores last-failed node IDs and not results. CPU contention can delay barrier or batch-window tests but cannot make them pass falsely, and the regression run passed. I re-established the delta evidence independently on the same bytes under the slot limiter: 354 passed for the delta modules and 66 passed for the directly affected service/endpoint modules, including the Qwen barrier batch test. **Assessment: no effect on evidence.** The CLI test `test_qwen21_capacity_one::test_cli_selects_a_capacity_one_listener_by_its_local_services_key` fails because the worktree `.venv` is missing. That is a known environment prerequisite; it is recorded here, not fixed, and the PM runs it at integration.

## Coverage

| Dimension | Result | How |
|---|---|---|
| Research evidence table | present and accurate for the spot-checked rows | read a2 table; checked file:line for A/C/E/F roots |
| Correctness A-F | clean | code-path reading above; tracked tests |
| Edge/failure paths | clean | boundary mutant R2 killed; service-info catches `OSError` via `ValueError` (`flux2_operations.py:121-122`) |
| Security/secrets | clean | auth unchanged; evidence path containment unchanged; no `.secrets` access |
| Evidence/identity binding | clean | profile digest probe on base vs candidate; package binding |
| Configuration/literals | clean (R-2 test gap) | profiles diff; audit rows above |
| Concurrency | clean (R-1 test gap) | Qwen barrier test; isolation probe on candidate and mutant |
| Lifecycle/cleanup | clean, no lifecycle code delta | not re-tested beyond the delta modules |
| Windows/Linux neutrality | clean | no OS-specific code in the delta; Linux `not_run` |
| Docs | consistent | note and index match the code; a1 README/editors/configs README/implementation-notes contain no contradicted claim |

## Commands (canonical interpreter; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath` set to the tested `src`; TEMP/TMP in scratch; all through `.tmp/pm-scripts/test_slot.py`)

1. Import origin asserted: worktree `src/image_correction/__init__.py`.
2. `pytest -q -n 2 tests/unit/test_flux2_generation_a2.py tests/unit/test_flux2_generation.py tests/unit/test_editor_safetensors.py` → **354 passed** (unit/mock_contract).
3. `pytest -q -n 2 tests/unit/test_images_edit_endpoint.py tests/unit/test_editor_service.py tests/unit/test_managed_service_server.py` → **66 passed**.
4. `probe_profiles.py` on candidate and on `git archive bff4d5d` (src, configs, prompts, contracts) → the per-profile digests compared above.
5. Mutants on a copied tree (`mutate.py`, file hashes verified equal to the worktree after revert): R1 survived (45 passed); R2 killed (4 failed); R3 survived (206 passed, 19 profile skips). Probe `test_zz_review_probe.py` passed on the candidate and failed on R1.

Kept small reports: `.tmp/review-claude-a2/{delta-tests,affected-tests,profiles-cand,profiles-base,mutant-R1,mutant-R2,mutant-R3,probe-isolation-candidate,probe-isolation-R1}.txt`, plus `probe_profiles.py`, `mutate.py` and `test_zz_review_probe.py`.

## not_run

- Full suite, CI and Linux runs: forbidden in worktrees.
- The author's 785-test regression selection: not rerun (no redundant verification); the directly affected subset was run.
- Ruff and mypy: no concrete suspicion.
- Hypothesis `explore`: the delta adds no parser or grammar.
- GPU, live, model, network and provider work: not authorized.
- The CLI capacity-one test: environment prerequisite, PM at integration.
- Real `editor_process` child or HTTP listener tests: no lifecycle delta.

## Observations (non-blocking)

- In the probe, the in-process double shares one single-use core across both slots, so the second request fails (`lifecycle_reuse_unsupported`/`AttributeError`). That is a test-double artifact; production uses a fresh child per batch. Only the batch sizes are evidence.
- `external-sglang-qwen-image-2-1.example.yaml` fails `load_runtime_settings` on both base and candidate. This is pre-existing and outside the delta.

## Cleanup

I deleted the copied mutant tree, the base archive, the basetemps and the temp redirect: 60,489,579 bytes reclaimed, no links found. 35,540 bytes of cited reports remain. Nothing was left running.
