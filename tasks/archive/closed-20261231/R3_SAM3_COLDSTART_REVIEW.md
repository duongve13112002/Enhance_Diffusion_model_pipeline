> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SAM3-COLDSTART review (Sonnet, fresh; delta `7ce2c2af..d2f3e7fb`; decisions 112, 130, 423(4), 424)

## Result: READY

No P0-P2 finding. Three P3 notes, none blocking.

## Checks run (once, on these bytes)

- `tests/unit/test_sam3_service.py` + `tests/unit/test_sam3_process.py` via `test_slot`, `-n 2`, worktree `src` on `PYTHONPATH` (import origin asserted: worktree `src/image_correction/__init__.py`), `ANTHROPIC_*` cleared, no `step.ps1` powershell running: `75 passed in 24.28s`.
- Two own mutants on a scratch copy (`tests/unit/test_sam3_service.py` only), both killed, scratch removed:
  - `empty_means_counting` (`if self._counts_worker_loads or not self._adapters`): 1 failed (`test_a_service_that_does_not_count_worker_loads_stays_unmeasured`).
  - `isinstance_dropped` (counting branch trusts any adapter type): 1 failed (same test).
- Not run: ruff/mypy (the author ran them once; no suspicion), the wider cold-start files, any live/GPU run.

## Findings

| # | Sev | Where | Note |
| --- | --- | --- | --- |
| 1 | P3 | `sam3_service.py:430-440` | A counting service with a non-process adapter reads `(0, None)` forever, so every `POST /v1/segment` opens a ticket that can never record. Harmless (no phantom record, pinned by `test_a_service_that_does_not_count_worker_loads_stays_unmeasured`); unreachable through the settings factory. |
| 2 | P3 | `test_sam3_service.py` `test_the_first_sam3_request_records...` | Name says "a cold one after unload again", but the second half builds a fresh service and posts twice. Cold-after-unload is still exercised (non-warm adapter unloads between the two posts, total 2), so the assertion is valid; only the name is loose. |
| 3 | P3 | `test_sam3_process.py` new test | The real-producer test passes `counts_worker_loads=True` itself. The wiring "settings factory sets the flag" is pinned separately by `test_the_settings_factory_builds_a_counting_service_without_creating_an_adapter` (mutant `factory_flag_dropped`, author's run, killed). Together they cover the full path; no single test does. Acceptable. |

## Coverage table

| Dimension | Verdict | Evidence |
| --- | --- | --- |
| Reading truthful, no phantom/hidden load | clean | `(0, None)` is "no load yet", exactly what `startups_total == 0` means; real adapters read `startups_total` and `last_startup_seconds` unchanged. A non-process adapter under the flag adds no count. |
| Slot count = configured slots | clean | `range(self.config.worker_count)`; scope `_slowest` iff `worker_count > 1` (`combine_loads` `len(items) == 1`), same before and after the adapter appears; pool test pins both. |
| Race with concurrent first requests | clean | The adapter is installed under `_lifecycle_lock` (`:604-615`) and `load_reading` reads under the same lock, so a reading sees an adapter or `(0, None)`, never a half state. Two simultaneous first requests: both read 0, recorder gives one opener and one joiner (`ColdStartRecorder.open`, `_open is not None`); unchanged recorder rule. |
| Factory failure | clean | A raising factory leaves no adapter, slot stays `(0, None)`; request is non-2xx, so `close` records nothing. |
| close / unload still release | clean | `close()`/`_release_adapter` untouched; adapters stay in `_adapters` after release (as before), so later cold periods record. `loaded` path (`:415`) untouched, so a warm resident worker still opens no ticket. |
| Other callers unchanged | clean | Keyword-only, default `False`; only `sam3_service_from_settings` passes `True`. Injected factories (other tests, smoke) keep `None`/old list. |
| Ticket semantics vs services that already count | clean | Same as editor/qwen: reading non-`None` from the first admission, ticket closes on a 2xx with `loads_total` above the open value. Only `POST /v1/segment` can open a ticket: `/health` is a public signal path, `/v1/service-info` is keyed signal path (`service_signals.py:45-46`), so a `GET` never opens one (`is_signal_request`). |
| Tests fail without the change | clean | Mutants above plus author's four killed; the `None` reading before the first request is asserted in the settings-factory test and the default test. |
| Double masks the real producer? | clean | `CountingProcessAdapter` is labelled, skips `__init__`; the real `FixtureAdapter` test (real CPU child, real `create_sam3_app`, real front) proves `startups_total` to `signals.cold_start` (`seconds_last > 0`, scope, `load_seconds_last == snapshot().last_startup_seconds`, child reaped). Honestly labelled "wiring, not a SAM 3 load time". |
| Decision-315 literals | clean | `counts_worker_loads` states a fact about the factory, not a user choice (`artifact-bound`, no profile field); `"worker_spawn_to_ready"`, `0`, `None` `protocol-bound`; `0.25` `test-only`. No cap, no pinned route, no hidden default for a cost/quality choice. |
| Docs match code | clean | The comment and `load_reading` docstring describe the code exactly; the task file's wording matches. Acceptance-time docs (R-254/R-255, the ROUND4 D6 "does not count its loads" wording) are the PM's and unchanged here, as planned. |
| Lifecycle / cleanup | clean | The new real-process test ends with `service.close()` and `assert_reaped`; no process left; review scratch removed. |
| Security / secrets | clean | No credential touched; tests use `TEST_ONLY_` keys. |

## Not covered

Live SAM 3 re-measure (PM, after the window); the correction/jobs API and knowledge service sweep (the task's own follow-up line, `not_run`).
