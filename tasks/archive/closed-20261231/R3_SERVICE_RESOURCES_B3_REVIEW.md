> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SERVICE-RESOURCES B3 review (Sonnet 5.5, fresh reviewer, single pass, decision 112)

Scope: worktree `r3-svcres-b3`, `git diff 23a8bbd8 b9f81091` (128 paths). Requirements R-254, R-255, R-261. Decisions 112, 130, 315, 371, 373, 413.
Platform: Windows, CPU only. All GPU behaviour (allocator caps against a real device, a real `llama-server` sizing check) is `not_run`.

**Verdict: RETURN.** Two P2 defects block (F1, F2). Three P3 items are nonblocking.

## Step 0 (read-only role)

- Unknowns: none blocking.
- Plan: read the diff of `config`, `resource_envelope`, `editor_service`, `sam3_adapter`, `local_editor`, `qwen_service`, `sam_count_dump`, `host_service_set`; rebuild the pre-B3 source from `git show 23a8bbd8` and compare WeeLLM arguments independently; run the 56 changed unit-test files once; one Hypothesis `explore` hunt; three mutants on a scratch copy; probes.
- Finish line: findings with evidence, sibling forms, coverage table, READY or RETURN.

## Findings index

| ID | Sev | Class | Where | One line |
|---|---|---|---|---|
| F1 | P2 | failure-path typing | `qwen_service.py:262-292` | a failing resource probe escapes `QwenServerSupervisor.start` as a non-`QwenServiceError` |
| F2 | P2 | tests red | `tests/unit/test_local_editor.py:361,421,525,602` vs `local_editor.py:596` | five SDXL unit tests fail at the committed tree |
| F3 | P3 | claim wording | B3 report, WeeLLM bit-identity | the h200 FLUX listener was refused by the old envelope |
| F4 | P3 | docs contradict code | `docs/editors.md:117`, `configs/README.md:183` | removed minimums, fractions and clamp are still described as current |
| F5 | P3 | stale-scope list | B3 U11 list | SDXL qualification hashes are stale and not listed |
| F6 | P3 | margin | SDXL 8 GB free check | 7 GiB against recorded free 7,240 MiB leaves 72 MiB |

## F1 (P2) A resource-probe failure in the VLM sizing check is not a `QwenServiceError`

- Bug class: failure-path exception typing (a new failure source added to a function whose callers map exactly one exception family).
- File:line: `src/image_correction/qwen_service.py:265` (`admit`) and `:284` (`verify`); callers `src/image_correction/vlm_gateway.py:297` (`except (QwenServiceError, httpx.HTTPError)`), `src/image_correction/qwen_requirement_provider.py:186` (`except QwenServiceError`), `src/image_correction/merged_vlm_service.py:364`.
- Input: a managed CUDA VLM profile whose `inventory_probe` raises `ResourceProbeError` (`nvidia-smi` missing, timed out or unparsable). `ResourceProbeError` derives from `RuntimeError`, not `QwenServiceError`. Only `QwenSizingError` is mapped to a reason in the `start()` except block (`:619`).
- Probe (`reproduced`, labelled test doubles, no process or GPU): `.tmp/b3-review/probe_f1.py`.
  - Probe fails before spawn: `ResourceProbeError`, `is QwenServiceError: False`, spawned 0, running False.
  - Probe fails after readiness: `ResourceProbeError`, `is QwenServiceError: False`, spawned 1, events `['terminate', 'wait:0.5']`, running False.
- Observed vs expected: the child is stopped correctly in both cases (no leak), but the exception type is raw. The gateway therefore answers with an unhandled error instead of `503 upstream_unavailable`, and the requirement provider raises a bare `RuntimeError` instead of `PlannerProviderError(PROVIDER_FAILURE)`. The startup telemetry reason also reads `vlm_budget_exceeded` for a probe failure after readiness, because `startup_reason` is set before `verify()`.
- Impact: a transient probe failure on a qualified route changes from a structured, fail-closed provider failure to an unstructured crash in the caller. No data loss; the failure is still fail-closed but unclassified.
- Minimal fix: wrap `ResourceProbeError` into `QwenSizingError("resource_limited")` in `admit()` and into `QwenSizingError("probe_failed")` (or the same reason) in `verify()`, so every caller and the telemetry see one family. Add a tracked test for both call sites.
- Sibling forms probed: `merged_vlm_service.py` and the gateway use the same family (same defect). SAM 3 and SDXL children do not call the inventory probe (not affected). The editor envelope raises `ResourceProbeError` at registry construction, which is a startup path with its own handling (not affected).

## F2 (P2) Five SDXL unit tests fail at the committed tree

- Bug class: test double not updated for a new code path.
- File:line: `tests/unit/test_local_editor.py:361,421,525,602` (`cuda=SimpleNamespace(OutOfMemoryError=..., empty_cache=...)`); the new call is `local_editor.py:596` (`cuda.memory_allocated(index)`), after `_cap_allocator` was added before the pipeline loader.
- Input: `pytest tests/unit/test_local_editor.py` from the worktree, run alone and inside the full changed-file run.
- Observed (`reproduced`, twice, deterministic): `5 failed, 10 passed`.
  - `test_sdxl_uses_exact_loader_options_and_one_real_list_batch`
  - `test_sdxl_source_size_preserves_landscape_and_portrait_geometry[16-8]` and `[8-16]`
  - `test_sdxl_rejects_decoded_mask_geometry_and_reports_oom`
  - `test_sdxl_rejects_a_prompt_the_text_encoder_would_truncate`
  - Cause: `AttributeError: 'types.SimpleNamespace' object has no attribute 'memory_allocated'`, converted to `LocalEditorError("setup_required", "SDXL runtime setup failed.")`.
  - The full changed-file run: `5 failed, 3906 passed, 12 skipped` in 778.67 s (only these five failed).
- Expected: green. The only change to this file is the `backend_config` helper (lines 269-271), which now gives every CUDA config a budget, so the cap path runs but the doubles lack `memory_allocated`, `get_device_properties` and `set_per_process_memory_fraction`.
- Impact: the Ubuntu CI of the push goes red. It also means the SDXL cap has no passing behavioural test in this file; the report's mutant M9 ("cap call removed") is credited to `test_local_editor`, which cannot have been green on the unmutated tree.
- Minimal fix: give the four `cuda` doubles `memory_allocated=lambda *_: 0`, `get_device_properties=lambda *_: SimpleNamespace(total_memory=8 << 30)` and `set_per_process_memory_fraction`, and add one assertion on the recorded fraction (`7 GiB / total`).
- Sibling forms probed: all other changed test files pass; no other double builds a CUDA SDXL config.

## F3 (P3) "Bit-identical for all 16 listeners" is true of the formula, not of an admitted old run for one route

- Evidence (`reproduced`, independent oracle, `.tmp/b3-review/oracle.py` and `compare.py`): the old code and the new code were run on the 16 committed WeeLLM listeners on two boards (8,546,942,976 B and 141 GB), comparing `float.hex` of the GiB values.
  - 15 of 16 listeners are identical on both boards.
  - `configs/linux-h200.yaml` FLUX: the old envelope refused it on both boards (`minimum_device_vram_gb: 80.0` above the requested 64.0). The new profile admits it (60 GiB budget plus 4 GiB reserve), so it is a new admission and not a preserved one.
  - A first oracle run was vacuous (both sides raised `AttributeError`); the final run wraps the listener correctly and counts REFUSED rows.
- Impact: wording only; the H200 value was never qualified under the old code.
- Minimal fix: say so in the B3 report and label the H200 FLUX budget as unmeasured.

## F4 (P3) Two live documents describe the removed clamps as current behaviour

- File:line: `docs/editors.md:117` ("upper capacity fractions", "values above the detected total-capacity fraction clamp down with structured evidence", "common smallest-device VRAM budget") and `configs/README.md:183` (`minimum_host_ram_gb`, `minimum_device_vram_gb`, `maximum_ram_fraction`, `maximum_vram_fraction`, "reduced and recorded in immutable lifecycle evidence"). `configs/README.md:244` and the code refuse those keys by name, so the two passages contradict the code and the same file.
- Impact: an operator following the paragraph writes a key that is refused. No wrong runtime result.
- Minimal fix: replace both paragraphs with the refuse-only text (per-GPU free >= budget + reserve; host RAM = RAM budget x workers; no clamp). `docs/note/N012` and `implementation-notes.md:1219-1223` already carry "superseded by B3" markers.

## F5 (P3) SDXL qualification evidence is stale and not listed in U11

- File:line: `src/image_correction/editor_smoke.py:1335-1352` (`_implementation_sha256` covers `editor_smoke.py`, `local_editor.py`, `resources.py`, `editor_contracts.py`; `_config_sha256` covers `asdict(SdxlBackendConfig)`). B3 changed the first three and added `vram_budget_bytes` and `vram_reserve_bytes` to `SdxlBackendConfig`.
- Probe (`reproduced`, `.tmp/b3-review/f5.py`): the bound `dev.yaml` report hash `531ee342…` is not current in either the rebuilt pre-B3 tree or the B3 tree, and the new implementation hash is `24c72935…`. The line-ending state of my rebuilt old tree is not controlled, so I do not claim the old tree was current.
- The B3 U11 list names the `flux-http`, `qwen-http`, `served`, `capacity-one`, `global-edit` and `gemini-reference` scopes but not the SDXL editor qualification and concurrency evidence (`runs/r3-gpu/.../sdxl-base`, `.../sdxl-service`). `SDXL capability evidence is stale for this configuration` will be raised at startup.
- Impact: list omission only; fail-closed behaviour.
- Minimal fix: add the SDXL qualification and concurrency scopes to the U11 list and to the GPU-round requalification list.

## F6 (P3) SDXL 8 GB parent free check has a 72 MiB margin

- The SDXL budget 7 GiB (old WeeLLM budget minus reserve, decision 413) with a reserve of 0 gives a required free of 7,168 MiB against the recorded free of 7,240 MiB. This is documented and tested (`test_the_sdxl_8gb_free_check_is_the_measured_seven_gib`; one byte less is refused). Pre-B3 the SDXL envelope checked 1 GiB. The behaviour change is real and truthful, but any desktop use of the GPU above 72 MiB now refuses SDXL on the 8 GB board.
- Nonblocking; the budget is labelled unmeasured and requalified in the GPU round. No fix required.

## Sibling forms probed (no further defects)

- WeeLLM arguments: `bytes / 2**30` exact for every integer budget (Hypothesis, explore profile); old versus new identical on 15 of 16 listeners on two boards (F3).
- Allocator cap order: SAM 3 `cap_worker_allocator` runs after `validate_device_dtype` and before `from_pretrained`; SDXL `_cap_allocator` runs before the pipeline loader, with no second free check (documented). `allocator_fraction` has no clamp and raises `AdmissionError` when budget + reserve exceeds the device total; both children map it to `resource_limited`.
- VLM sizing: `free >= budget + reserve` before spawn; `delta <= budget + reserve` after readiness; failure stops the child (`terminate`, `wait`) and reaps. Multi-GPU: `gpu_ids` is ascending unique by the shared `ResourceSettings` validator, so non-ascending `[1,0]` is refused at load; execution `[1,0]` equals the resource set after sorting; llama-server devices are `CUDA<id>` in ascending order. No committed profile used a non-ascending order, so no qualified route changed. `cap: none` is accepted and `cap: watcher` refused until B5. `--threads` comes from `resources.cpu_threads` (`None` keeps the llama.cpp default).
- Removed clamps: 85% fractions, GB floors, `ResourceAdjustment*` evidence and the `gpu_layers` ceiling are gone and refused by name with the replacement named. `context_size le=262144` is retained as artifact-bound and classified.
- SAM count dump refuses a GPU without a budget, naming `segmentation.resources`; mutant M3 below confirms the guard is tested.
- Budgets: every committed 8 GB profile loads and is admitted on the recorded board; H200 values are labelled unmeasured; evidence comments cite `docs/note/R3-phase-a0-measurements.md` and `runs/` figures.
- Golden pins: nine pins re-pinned; the old and new prefix comment matches the diff.

## Mutants (scratch copy, origin verified under `.tmp/b3-review/mut/src`)

| # | Mutant | Focused tests | Result |
|---|---|---|---|
| M1 | `verify`: `delta > budget + reserve` to `>=` | `test_b3_service_resources`, `test_qwen_service` | killed |
| M2 | `allocator_fraction`: `budget + reserve > base` to `>=` | `test_b3_service_resources`, `test_resource_admission`, `test_sam3_adapter` | killed |
| M3 | `sam_count_dump`: drop the `missing` GPU-budget refusal | `test_b3_service_resources`, `test_sam_count_dump` | killed |

## Checks run once

- 56 changed unit-test files, two workers, `test_slot`: `5 failed, 3906 passed, 12 skipped` (F2; all failures in `test_local_editor.py`, reproduced alone).
- `--hypothesis-profile=explore` on `test_b3_service_resources`, `test_resource_admission`, `test_resource_envelope`: 240 passed.
- Not run: ruff, mypy, flake8 (author's checks), any GPU or network behaviour, full suite (worktree rule).

## Coverage table

| Dimension | Result |
|---|---|
| Correctness (WeeLLM identity, byte mapping) | clean, with F3 wording |
| Allocator caps (SAM 3, SDXL) | clean in code; SDXL tests red (F2); GPU `not_run` |
| VLM sizing check | F1 (probe typing); admission and post-ready check clean |
| Behaviour changes (clamps, RAM per worker, SAM dump) | clean and truthfully refused; F6 notes the SDXL margin |
| Budgets and evidence labels | clean |
| Configuration audit (new keys, overrides, refusals, old keys by name) | clean; no clamp or hidden default found |
| Evidence and hash scopes | nine pins clean; F5 (SDXL scope unlisted) |
| Lifecycle and cleanup | clean: child stopped on every sizing failure, tests stop processes |
| Security and secrets | clean (no credential touched) |
| Docs | F4 |
| Tests | F2 red; new file kills all three reviewer mutants |

## READY or RETURN

**RETURN.** F1 and F2 are reproduced P2 defects with a concrete wrong outcome (unstructured crash on a probe failure; red CI). Re-review only the delta: the F1 wrapping with its two tests, the F2 doubles with the fraction assertion, and the F4 paragraphs. F3, F5 and F6 are residual or report edits.

## Delta review (fix round 1)

Reviewer: Sonnet 5.5, fresh, single pass, decision 112 step 4. Scope: `git diff b9f81091 HEAD` (20 paths). Platform Windows, CPU only; every GPU or real-driver behaviour is `not_run`.

**Verdict: READY.** No new finding at any severity.

| ID | Verdict | Evidence |
|---|---|---|
| F1 | fixed | `qwen_service.py:267-273` `_inventory` turns `ResourceProbeError` into `QwenSizingError("resource_limited")` (`QwenSizingError` derives from `QwenServiceError`, `:241`); `admit()` (`:278`) and `verify()` (`:297`) both call it, so the callers that catch the family (`vlm_gateway`, `qwen_requirement_provider`, `merged_vlm_service`) see one type. In `start()` the `except BaseException` block (`:631`) overwrites `startup_reason` from `error.reason`, so a probe failure after readiness reads `resource_limited`, not `vlm_budget_exceeded`; `_stop_locked` runs before the re-raise. New test `test_a_failing_resource_probe_is_a_sizing_error_and_stops_the_child[1,2]` asserts type, reason, spawn count 0 or 1, `running` false and events `["terminate", "wait:0.5"]`. |
| F2 | fixed | `tests/support/precision.py` `cuda_allocator_double` is a labelled test double with the three methods the cap calls (`memory_allocated`, `get_device_properties(...).total_memory`, `set_per_process_memory_fraction`) in the torch signatures. It is used in all four `test_local_editor.py` doubles and in the three files the author found (`test_r3a1_prompt_settings`, `test_images_edit_transport`, `test_editor_step_telemetry`). `test_sprint4_failure_contracts.py` payload now carries the two budget keys. New assertion `fractions == [(7 / 8, 0)]` pins the cap before the pipeline loads. |
| F3 | fixed | wording in `implementation-notes.md`, `configs/README.md` (editors bullet) and the task file; H200 FLUX named a new, unmeasured admission. |
| F4 | fixed | `docs/editors.md:117` and `configs/README.md:183` now describe refuse-only admission (RAM budget x workers, per-GPU budget + reserve, no minimum, fraction or clamp) and agree with the removed-keys bullet (`configs/README.md:244`). |
| F5 | fixed | SDXL qualification (`sdxl-base`) and concurrency (`sdxl-service`) scopes added to the U11 list and to `implementation-notes.md` (list edit only; fail-closed behaviour unchanged). |
| F6 | fixed | 72 MiB margin labelled in `dev.yaml` (value unchanged), `configs/README.md` and `implementation-notes.md`. |

**F1 class sweep (every B3 admission or probe path raises the domain error its callers catch): holds.**

- VLM `admit` and `verify`: typed (above). `discover_resource_inventory` raises only `ResourceProbeError` for runtime failures (`probe_nvidia_gpu_memory` wraps `OSError`, `SubprocessError` and `Exception`; host probe wraps `Exception`). The remaining `ValueError` and `TypeError` come from a non-positive or non-numeric timeout or a non-bool selector, which the profile validator already refuses (programming errors, not runtime states).
- SAM 3 RAM admission (`admit_worker_ram`): `ResourceProbeError` was already typed `setup_required`. SAM 3 cap (`sam3_adapter.py:152-190`): the query pair and the set-fraction plus `mem_get_info` pair are wrapped for `RuntimeError`, `ValueError` and `AssertionError` into `Sam3AdapterError("setup_required")` with fixed text (test asserts the driver text is absent). The `AdmissionError` branch still maps to `out_of_memory`. `torch.cuda.OutOfMemoryError` and `AcceleratorError` are `RuntimeError` subclasses, so they are covered. Loader order is unchanged (`validate_device_dtype`, RAM, cap, `from_pretrained`).
- SDXL `_cap_allocator`: any CUDA query error reaches the loader's `except Exception` and becomes `LocalEditorError("setup_required")` after `unload()`; an `AdmissionError` or a non-empty allocator is `resource_limited`. New test `test_sdxl_allocator_cap_failures_are_typed_editor_errors` covers all three and asserts the pipeline loader is never called.
- Count dump: a budget-less GPU is `DumpRunError` (existing test); CUDA failures arrive as `Sam3AdapterError` through the same loader.
- Editor envelope (`editor_service.py:1481`): startup path with its own handling (unchanged from round one).

**Shared double.** `cuda_allocator_double` is labelled as a test double, lives under `tests/support`, touches no device, and does not hide a real-path defect: the cap's three calls are exercised with the real torch names; the failure paths (query error, 4 GiB board, retained allocation) are covered by separate tests that override single members; the recorded fraction is asserted. It is never reported as GPU evidence.

**Mutants (scratch copy `.tmp/b3-drev/mut`, `image_correction.__file__` verified under the copy's `src`, focused test `test_a_failing_resource_probe_...`):**

| # | Mutant | Result |
|---|---|---|
| A | `verify` calls `self.inventory_probe(...)` directly (bypasses the wrapper) | killed (`[2]` fails with the raw `ResourceProbeError`) |
| B | `_inventory` catches `ValueError` instead of `ResourceProbeError` | killed (`[1]` and `[2]` fail) |

**Checks run once:** the seven changed test files (`test_b3_service_resources`, `test_sam3_adapter`, `test_local_editor`, `test_r3a1_prompt_settings`, `test_images_edit_transport`, `test_editor_step_telemetry`, `test_sprint4_failure_contracts`), `-n 2`, `test_slot`, worktree `src` on `pythonpath`, `ANTHROPIC_*` cleared: `337 passed in 19.42s`. A first launch of the same command produced no output and was killed at the 10-minute background limit (it waited in the slot queue; nothing had run, and no pytest process remained); the single rerun above is the evidence. The five F2 tests from round one are inside this run and pass.

**Not run:** ruff, mypy, flake8 (author's checks), Hypothesis `explore` (no grammar changed), any GPU, network or `llama-server` behaviour, the full suite (CI is canonical), requalification of the stale SDXL evidence (GPU round).

**Coverage (delta):** correctness of the wrappers, clean; failure-path typing across B3 paths, clean; lifecycle (child stopped on probe failure), clean; tests and double, clean; docs and wording, clean; configuration audit, unchanged (no new key, default or literal; reasons and codes reused).

## READY or RETURN (fix round 1)

**READY.** F1 and F2 (P2) are fixed and pinned by tests that two reviewer mutants kill; F3-F6 (P3) are fixed as described. No P0-P2 defect remains in the delta.
