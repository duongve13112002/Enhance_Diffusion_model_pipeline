# R3-CI-FIX, attempt 1: make CI run 38386948404 green

- **Role / model:** implementer `opus-ci-fix`, Claude Opus 5.5, effort high (set by the brief).
- **Worktree / base:** `.tmp/worktrees/r3-ci-fix`, branch `r3-ci-fix-20261013` at `ac27f1fd`. No git writes; the PM commits.
- **Evidence input:** `.tmp/ci-logs/*-shard-{1,2}.txt` (run 38386948404 on `f13a2ad3`).
- **Requirements:** R3 CI hygiene; no new R-ID. **Research required before code:** answered below.
- **Configuration impact:** None. Test-only diff (7 files under `tests/unit/`); no source, profile, schema or default changed.

## Result

All 6 failure groups fixed in tests only; no validation rule or gate relaxed; every intended refusal stays reachable. Five are stale fixtures from today's merges (MASKFREE-ROUTES, COUNT-REMOVE, EDIT-BATCHING, METHOD-METRICS); one (`KeyError: 'cloud_generation'`) is a load-dependent timing flake in a shared helper, reproduced and fixed for its whole class.

## Research evidence

| Question | Source | Raw/summary | Finding | Class |
|---|---|---|---|---|
| Is `method_comparison._resolve` a reader? | `src/image_correction/method_comparison.py:391-397`, imports `:33-56` | raw | Project-path containment helper returning `Path`; module imports nothing from `auto_reference_access`. | source-verified |
| Which rule refuses the wp8 1000 s window? | `src/image_correction/config.py:6403-6425`, `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2` (`:6054`); `configs/dev.yaml:2087-2089, 2289-2296` | raw | support 300 + 2·2·270 + cleanup 20 = 1400 > 1000. | source-verified |
| Why does the A2 planner refusal not fire? | `config.py:7670-7678` `validate_count_removal` | raw | dev enables `automatic_count_removal`, which requires the planner's `observation_first_v1` audit; it fires before the enhancement check once the planner is `None`. | source-verified |
| What binds a FLUX route to the listener? | `config.py:3821-3850` (by `base_url`); dev routes via `yaml.safe_load` | experiment | `flux2-klein-images-edit` and `flux2-klein-global-images-edit` (added in `1b9cb7b5`) both use `http://127.0.0.1:8101/v1`. | source-verified |
| Why "cannot serve two model identities"? | `config.py:3786-3816` | raw | Identity = model, variant, provider, runtime id, `runtime_revision`, keyed per endpoint; relabelling one of two routes on one endpoint is refused. | source-verified |
| Where does dev name the WeeLLM pin? | line scan of `configs/dev.yaml` for `WEELLM_REVISION` | experiment | 5 route labels (lines 249, 309, 364, 429, 486) + 3 services (766, 901, 1100) = 8; line 309 is the global FLUX route. | experiment |
| When is `cloud_generation` written? | `generation_pipeline_runtime.py:798-836`, `generation_pipeline.py:1111-1112, 1496` | raw | Entry is registered at `_generate_hosted` start, before the provider call; no hosted call, no entry. The job deadline is set at submit from the injected clock. | source-verified |
| Pre-hook time and margin | timing probe on a scratch copy | experiment | Locally submit→`on_prepare` jump 0.06-0.11 s; jump→record 0.016 s; the fixed 4.3 s jump leaves 0.7 s **minus** pre-hook time. | experiment |

## Failures

| # | Test(s) | Root cause | Stale test or code? | Fix |
|---|---|---|---|---|
| 1 | `test_auto_reference_reader_inventory` (13) | METHOD-METRICS added `method_comparison._resolve` (path helper); the reference inventory counts every `_resolve` name (4 refs: `read_spec` 1, `_labels` 1, `load_run` 2). Name collision, not a producer reader. | Stale inventory | Added the 4 entries under a "Name collision, not a reader" comment, as for `generation_pipeline._resolve`. No new real reader appeared; the other inventory Counters were equal (the diff only reordered them). |
| 2 | `test_generation_pipeline_gemini_evidence::test_f1_the_job_deadline…[1-rights_checked]` (Ubuntu shard 2) | `time_travel(at="on_prepare", seconds=4.3)` jumps by a fixed amount, so the job window left (5 − 4.3 = 0.7 s) also pays for planning, retrieval, cold imports and runner load **before** the hook. A loaded runner can spend it all, the job deadline ends before dispatch, and no `cloud_generation` entry exists. That is correct code behaviour (no call reached the provider). Not a merge effect: no listed merge touched `generation_pipeline*.py`. | Flaky test helper (bug class: fixed clock jump vs. variable pre-hook work) | `time_travel` gains `leave=`: at `on_prepare` it jumps to exactly `leave` seconds before `context.deadline_monotonic`. All 4 `on_prepare` callers use `leave=0.7` (same nominal window): gemini F1 deadline, `dl03`, `dl01`, `cl06[timeout]`. `at="limits"` keeps `seconds=` (it runs right after submit). |
| 3 | `test_vlm_selection_a2::test_verification_needs_the_planner_profile_at_load` | COUNT-REMOVE made dev enable `automatic_count_removal`, whose planner-audit check fires first. | Stale fixture | Disable `automatic_count_removal` beside the already-disabled `automatic_add`; the asserted refusal is reached again. |
| 4 | `test_wp8_live_process::test_production_facts_preserve_the_configured_candidate_window` | EDIT-BATCHING: the shortest chain needs 1400 s; the test sets a 1000 s candidate window. | Stale fixture | Also set `edit_batching.pass_timeout_seconds = 170` (300 + 4·170 + 20 = 1000, exact boundary); the asserted 1000/1420 facts do not depend on it (`wp8_live_process.py:767`). |
| 5 | `test_flux_correction_prompt_budget::test_non_default_budget_and_route_listener_identity_mismatch` | MASKFREE-ROUTES added a second FLUX route on the listener; the test raised only one route to 384 tokens. | Stale fixture | Raise every route served by the listener's `base_url` (asserted to be 2); the mismatch case still changes one route and is refused. |
| 6a | `test_weellm_runtime_pin::test_tracked_profiles_name_only_the_current_runtime_pins` | The global FLUX route writes a fifth WeeLLM route label. | Stale count | `7 → 8`, with the comment updated. |
| 6b | `…::test_images_edit_profile_keeps_other_runtime_prefixes_and_the_pinned_label` (4) | Relabelling only one of two routes on one endpoint now trips the one-identity-per-endpoint rule. | Stale fixture | Relabel every route on the FLUX endpoint (asserted to be 2) and assert both keep the label. |

### Failure 2 reproduction (scratch copy, `.tmp/r3-ci-fix/scratch`)

- Leaving no time (`seconds=4.99`): all 4 gemini F1 cases fail with `KeyError: 'cloud_generation'` (the exact CI symptom).
- Simulated slow runner (`time.sleep(0.65)` inside the hook before the jump):
  - old helper: 5 failed (4 gemini F1 cases plus `dl03`);
  - new helper: 11 passed (gemini F1 cases plus `dl01`, `dl03` and the `cl06` cases).
- The scratch copy and probes have been deleted.

## Checks

Environment:
- canonical `.venv` (`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`);
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`;
- `image_correction` was imported from `.tmp/worktrees/r3-ci-fix/src/image_correction/__init__.py`;
- every pytest ran through `tools/agent-workflow/test_slot.py`, `-n 2` at most.

| Check | Result |
|---|---|
| The 6 CI failure modules (before the fixes) | Reproduced locally: 8 failed. The gemini F1 case passed (load-dependent). |
| Targeted reruns after each fix | All pass (`test_weellm_runtime_pin.py` 56 passed). |
| Class sweep: 196 modules from `rg -l "RuntimeSettings.model_validate\|load_runtime_settings\|resolve_runtime_settings" tests` that match `test_*.py`, plus the inventory and the two generation-deadline modules, `-n 2` | 14171 passed, 119 skipped, 196 failed, 43 errors (see note) |
| Rerun of exactly those 239 failed/errored node IDs, own basetemp, `-n 2` | **239 passed** |
| Rest of `tests/unit` (sweep files ignored), `-m "not serial_lifecycle" -n 2` | **15041 passed, 55 skipped, 0 failed** |
| Rest of `tests/unit`, `-m serial_lifecycle` (serial) | 555 passed, 30 skipped |
| `ruff check src tests scripts` | `All checks passed!` |
| `ruff format --check src tests scripts` (the CI form) | `857 files already formatted` |
| `ruff format --check` (bare, as briefed) | `69 files would be reformatted, 1809 files already formatted`. All 69 are pre-existing Markdown under `docs/` and `tasks/` (plus my now-deleted `.tmp` scratch); no `.py` file in the diff. Not in the CI gate. |
| `flake8 src tests` | exit 0, no output |
| `mypy` (win32) / `mypy --platform linux` | `Success: no issues found in 281 source files` (both) |

**Sweep note:**
- **Cause of the 239 failures (environment, not code):** I started the rest-of-suite run with the same `--basetemp` while the sweep was running. pytest reset the shared basetemp mid-run, which deleted the sweep's generated dummy key and TLS material (`ServedReportError: … TLS material is unavailable`, `SecretLoadError`, `CuratorPinError`, `FileNotFoundError`). With several pytest runs at once, Windows child processes also failed to start (exit `3221225794` = `0xC0000142`).
- **Evidence:** all 239 pass when rerun in isolation; none is in a module this diff touches; none is in the CI failure list.
- **Local-only profiles:** no ignored `*.local.yaml` profile exists in this worktree (`git status --ignored` shows only `.tmp/`), so no local-only failure applies. The wp8 tests write their profiles into `project_tmp`.
- **Proposed lesson for the PM:** give every concurrent pytest run its own `--basetemp`.

**Mutants:** the failure-2 counterfactual (old helper vs. new under a 0.65 s pre-hook delay) is the targeted mutant of the only behavioural test change: it was killed by 5 tests under the old helper and survived in none under the new one. For the five stale-fixture fixes, each original CI failure is the killing run of its fixture mutant. No further mutants were run (`not_run`: test-only data edits; the original CI failures already show each fixture change is needed).

`not_run`:
- Windows/Ubuntu CI: the PM pushes and runs it.
- `--hypothesis-profile=explore`: no grammar or parser change.

## Configuration audit

Configuration impact: None (test-only). No new or changed service, backend or setting.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `pass_timeout_seconds = 170.0` in the wp8 fixture | `correction.edit_batching.pass_timeout_seconds` | `config.py:6403-6425` | `configs/dev.yaml:2296` (270) | this test (a non-default override that fits the boundary) | test-only |
| `leave=0.7` job window | n/a (test clock) | n/a | n/a | the 4 deadline tests | test-only |
| `max_tokens = 384`, route count 2, pin count 8 | `editor.openai_images_routes.*`, dev profile | `config.py:3821-3850`, `3786-3816` | `configs/dev.yaml` | existing refusal cases in the same tests | test-only |

## Handoff

- **Current status:** done. Uncommitted test-only diff in 7 files plus this task file; nothing running; scratch `.tmp/r3-ci-fix/` deleted.
- **What was already done:** per-failure root cause and fix (Failures); the RuntimeSettings sweep and the full unit suite, with every test green after an isolated rerun (Checks); lint, format and mypy for both platforms.
- **What the next agent must do:** PM: review the diff, commit, push; the Ubuntu CI of that push is the canonical check. No docs change is needed (test fixtures only); optionally record the basetemp lesson.
- **What must not be repeated:** the local full-suite run; the root-cause analysis; the failure-2 reproduction.
