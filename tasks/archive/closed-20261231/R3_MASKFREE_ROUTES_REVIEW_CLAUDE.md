> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MASKFREE-ROUTES review, attempts 1-2 (Claude Opus 5.5, `opus-maskfree-rev`, effort high)

Scope: `git diff 65e41963 1b9cb7b5` on `r3-maskfree-routes-20261013`, single pass (decision 112), first of two reviewers. Decisions in scope: 299c, 300, 301c.

**Verdict: RETURN** (F1, a P1 authorization-scope defect).

## Findings

| ID | Sev | Location | Finding | Evidence |
|---|---|---|---|---|
| F1 | P1, blocking | `src/image_correction/config.py:3403-3427` (`capacity_one_route_orderable`), `config.py` ~7929-7955 (`capacity_one_ordering_allowed`) and ~7976 (ban exception), `config.py` ~6267 (`editor_placed_mode`), `deterministic_composite.py:240-271` (`route_ineligibility`), task file GPU step 5 | The decision-300 exception is granted per profile, not per job. `editor_placed_mode` and `capacity_one_ordering_allowed` read the profile's first ordered route. `route_ineligibility` refuses only `editor_placed and not mask_free` (or pixel_exact), so a **non-editor-placed** job stays eligible on the mask-free capacity-one global route. In the GPU step 5 profile (`ordered_service_ids: [flux2-klein-global-images-edit]`), every correction job is dispatched to the capacity-one whole-image route and serialized by the client gate. That covers automatic REMOVE, REPLACE and attribute jobs, and reviewed jobs (`correction_review_operator.py:1126` sets `editor_placed=False` for those). No mask route is ordered for them at all. Decision 300 limits the route to "the primary of an editor-placed ADD job" and keeps the decision-56 ban "everywhere else". This is wrong-authorization scope: local edits gain whole-image edit permission on a route only approved for ADD. Exterior drift is also ungated there: the technical entry is `outside_support_mode: report`, and only the editor-placed path runs the VLM exterior check. Section 8 is also violated: non-ADD jobs are silently serialized. | **reproduced.** Probe `.tmp/rev/probe_f1.py` (loads `qualified_payload()` from `tests/unit/test_flux_global_route.py`) printed `route_chain ('flux2-klein-global-images-edit',)`, `editor_placed_mode True review.mode automatic`, `capacity_one_ordering_allowed True`, `preservation strategy native_only`, `non-editor-placed local job, mode semantic -> None`, `mode None -> None`. Expected: the non-editor-placed job is refused on this route, or a mask route serves it. |
| F2 | P3 | `tests/unit/test_auto_reference_off_golden.py` | The golden pins (dev `a42a1714…`, H200 `1219810d…`) conflict with `r3-batch-20261011` after the R3-TOKEN-CONFIG merge `247101a5` (dev `251ca295…`, H200 `1ac4a6dd…`). A trial `git merge-tree` conflicts in this file, so the PM must recompute both digests on the merged bytes, not pick either side. | reproduced (merge-tree conflict) |
| F3 | P3 | `tests/unit/test_flux_global_route.py:178-200` | The Hypothesis property restates the predicate's own conjunction, so it cannot catch a wrong specification such as F1. It does kill single-term mutants (mutant c). | reasoned |
| F4 | P3 | `openai_images_correction_route.py:480-487`, `test_flux_global_route.py:242` | No test drives the executor into an admission timeout. The test only constructs `ImagesEditAdmissionTimeoutError`, so the raise path at :485 (deadline expiry while not cancelled) is untested end to end. The gate's own thread tests cover deadline and cancel. | reasoned |

**Minimal fix for F1:** make the capacity-one global-projection route a per-job fact. In `route_ineligibility`, refuse a route that `binds_flux_global_projection` with capacity 1 unless `editor_placed` is set. The executor should also refuse a non-editor-placed authorization on that route. Non-ADD jobs then need a mask route ordered after it. That route sits behind the `primary_only` single-route chain, so either decision 300's chain rule is applied per job class (the PM or user decides), or GPU step 5 states that the profile serves ADD only and non-ADD jobs fail closed. Add a regression test: a non-editor-placed job under `qualified_payload()` is refused, not dispatched.

## Coverage

| Dimension | Result |
|---|---|
| Authorization and permission | **F1.** Otherwise clean: an editor-placed job never runs on a mask route (G34 `editor_placed_route_mask_bound` is kept), and a mask-free route never claims a mask. The executor raises "request gained a mask" on mask-NONE capabilities. No unqualified route is ordered: `mode == "qualified"`, binding and evidence are required. SDXL `deterministic_composite` stays refused across the chain. There is no silent fallback (`primary_only`, single-route chain). |
| Client admission | Clean. `_TransportGate` admits one request in flight. It is bounded by `context.deadline_monotonic`, a cancel returns `_cancelled_result`, a timeout raises the typed `ImagesEditAdmissionTimeoutError(TimeoutError)`, and the slot is released in `finally`. F4 is a test gap only. |
| Listener admission (301c) | Clean. The second `_EndpointAdmission` is acquired non-blocking after the evidence check and returns 429 `overloaded`. The `global_held` flag releases it in `finally` on every path. Native `/v1/edit` (mask required) and generation admission are unchanged. |
| Section 8 statement | Truthful for the listener and the client. False per job because of F1: non-ADD jobs are silently serialized. |
| Evidence | Clean. The driver passes only on a REJECTED (429) second request, `capacity_rejection_observed`, `completed_requests == 1` and no rounds. Queued or other outcomes fail closed. The served-kind/projection gate holds in both directions, and identity is compared on the projected capability. The file, runtime, listener, capacity and lease checks are not bypassed. Because `flux_global_edit` mode and evidence are excluded from the digests, the report and listener evidence survive the qualification→qualified switch. The driver is in its own hash scope. The depth inventory row is present. |
| Stale list | Justified. `editor_service.py` is in the qwen, flux and sdxl service scopes, so those are newly stale. The gemini-reference, flux-http, qwen-http, served and capacity-one entries carry over. The base scopes stay valid. |
| Configuration | Clean apart from F1's resolution scope. `placement_mode_by_route` (pattern, at most 64 entries) is resolved by `ordered_service_ids[0]` in all consumers (`correction_review_operator.py:2126`, `requirement_runtime.py:493`, `editor_placed_exterior.py:129`, `reviewed_authorizations.py:899`). An unknown mapped route is refused against `editor.services`. dev/H200 profiles, examples, `configs/README.md` and `docs/note/R3-auto-add.md` are consistent. Audit rows are present. Golden-pin merge: F2. |
| Tests | 140 passed across the 6 focused files. The explore-profile property passed. 3/3 mutants were killed. Gaps: F3, F4, and no per-job eligibility test (F1). |
| Secrets and lifecycle | Clean. No secrets or model files are in the diff. No server or worker was started by this review. |
| Docs | Consistent with the code, except the decision-300 scope claim, which F1 contradicts. |

## Commands (all through `tools/agent-workflow/test_slot.py`, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`, import origin asserted)

- `pytest -n 2` on `test_flux_global_route`, `test_flux_global_listener_admission`, `test_flux2_global_edit_listener_exercise`, `test_flux2_global_edit_qualification`, `test_placement_mode_by_route`, `test_images_edit_served_evidence`: **140 passed in 41.09s**.
- `pytest tests/unit/test_flux_global_route.py -k <property> --hypothesis-profile=explore`: **1 passed in 3.20s**.
- Probe `.tmp/rev/probe_f1.py`: output quoted under F1.

## Mutants (scratch copy `.tmp/rev/mut`: src, tests, configs, contracts, prompts, scripts, tasks, pyproject.toml; focused tests, `-n 2`)

| # | Mutation | Tests | Result |
|---|---|---|---|
| a | `openai_images_correction_route.py:213` `capacity_one_allowed = True` | `test_openai_images_correction_route.py`, `test_flux_global_route.py` | killed (`test_executor_refuses_identity_drift_and_changed_controls`), 1 failed / 43 passed |
| b | `editor_service.py:1922` `global_held = False` (global slot never released) | `test_flux_global_listener_admission.py` | killed (2 tests), 2 failed / 5 passed |
| c | `config.py:3425` drop `placement_fallback == "primary_only"` | `test_flux_global_route.py` | killed (property at :196), 1 failed / 13 passed |

## not_run

- GPU listener qualification and live step 5: no GPU is authorized for review.
- Full suite and CI: worktrees never run the full suite. Ubuntu CI on the push is canonical.
- Ruff, `ruff format --check`, mypy: the author and PM run these once, and I had no concrete suspicion, so I did not rerun them.
- Further mutants: the cap is 3.

## Disclosure

The F2 check ran `git merge-tree --write-tree r3-batch-20261011 HEAD`. That writes unreferenced tree and blob objects into the shared `.git` object store, which breaches the "never write to `.git`" rule. No ref, index or worktree file was changed, and `git gc`/`prune` removes the objects.

## Handoff labels

- **Current status:** review complete, verdict RETURN on F1.
- **What was already done:** a full single-pass review of the diff, 6 focused files, the explore-profile property, the F1 probe and 3 killed mutants.
- **What the next agent must do:** fix F1 per job with a regression test, or have the PM/user rule on the F1 scope. Recompute the golden pins after the merge (F2). F3 and F4 are optional.
- **What must not be repeated:** do not rerun the 140 focused tests, the explore property or mutants a-c on unchanged bytes. Re-review the F1 delta only.
