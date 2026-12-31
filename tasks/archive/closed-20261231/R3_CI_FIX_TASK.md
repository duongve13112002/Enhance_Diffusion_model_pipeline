> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CI-FIX: CI run 41845749650 (revision 3acd1191), six red tests

Closed history: [attempt 1 of R3-CI-FIX (run 38386948404)](archive/R3_CI_FIX_TASK-attempt1.md).

- **Goal:** all failing CI tests green with root-cause fixes, no gate weakened. R-IDs: R-261.
- **Done check:** the listed test sets pass once through `test_slot.py` (`-n 2`); Ruff and mypy clean on changed files; mutants fail the new tests.
- **Scope:** `tests/unit/test_cloud_audit_features.py`, `tests/unit/test_claude_usd_budget.py`, `tests/unit/test_generation_keyword_gate_{nofamily,compounds,spaced_vi}.py`. No `src/` change planned.
- **Run limit:** CPU only, no GPU, no paid calls, no Git writes, no `.secrets/`, no `*.local.yaml`.
- **Trivial:** no.

## Step 0

### Research evidence (read-only; log `gh run view 41845749650 --log-failed`, saved in `.tmp/r3-ci-fix/failed.log`)

| # | Failure | Root cause (evidence) | Fix | Source / FLUX-hash / evidence-manifest impact |
|---|---|---|---|---|
| 1 | `test_no_lazy_given_test_imports` | `test_cloud_audit_features.py:347,379,443` import `tests.unit.test_auto_reference_synthesis` (defines `@given`) inside a function (source-verified, CI log line 1096ff). | Move the three imports (`CAT_ID, _decide, _keyword, LEDGER, UNCHANGED`) to module level. Import only the helper names, so no test function is collected twice. | Test only. |
| 1b | xdist `worker 'gw1' crashed` in `test_no_code_point_with_an_empty_skeleton_ends_a_letter_run` | **Not the lazy import.** The log shows `Timeout (0:10:00)!` with the stack in `nofamily.py:567`. `.github/workflows/cpu-ci.yml:172` runs Linux with `-o faulthandler_timeout=600 -o faulthandler_exit_on_timeout=true`, so a test longer than 600 s kills its worker. The test makes about 1.1 M `_tokens` calls plus about 137 k `denial_refusal` calls (probe on this machine: ~16 us and ~289 us per call, so about 60 s here). Windows CI needed 227 s. Ubuntu CI runs `--cov` (cpu-ci.yml:162), which slows pure-Python loops about 4.6x (the neighbouring `combining_mark[without]` test took 186 s on Ubuntu and 40 s on Windows). Result: above 600 s on Ubuntu (experiment + code inspection). | Split the sweep into 32 interleaved parametrized slices (`code % 32 == k`): same exhaustive coverage, about 20-30 s per slice on Ubuntu with coverage, balanced across the two workers. The `checked > 1000` assertion becomes a per-slice floor. | Test only. |
| 2 | `test_a_placement_replan_spends_fresh_calls...[claude\|gemini]` | Boundary equality in the test, not shared state. `audit_service.py:1024-1025` refuses a placement call when `elapsed + (1 + repairs) * request_timeout_seconds > budget`. The test passes `budget_seconds=60.0` (`test_cloud_audit_features.py:290`), `extra_call_budget=1`, and `LIMITS` has `max_schema_repairs=1`, `request_timeout_seconds=30.0` (`test_missing_object_placement.py:155-156`). So `worst == 60.0 == budget` and any `elapsed > 0` refuses; the refusal ends in `placement-replan-deadline-exceeded` (line 846, message "did not produce a validated plan"). Linux `time.monotonic` is nanosecond-resolution, so `elapsed > 0` always; the Windows tick (about 15.6 ms) makes `elapsed == 0` pass often locally, hence "intermittent". The test fails in 0.1 s, so it is not a slow-runner effect, and it passes in isolation here (2 passed, 12.95 s) for the same reason (source-verified; the CI Linux failure is derived, not re-run on Linux). | Budget with headroom: `budget_seconds=2 * LIMITS.request_timeout_seconds + 30.0`-style (derived from `PLACEMENT_LIMITS`, not a literal). The source rule (strict `>`, worst case must fit) is correct and stays. Add a sibling boundary test: a budget exactly equal to the worst case with a monkeypatched advancing clock is refused with `placement-replan-deadline-exceeded`, so the behaviour is pinned on both platforms. | Test only. `audit_service.py` unchanged. |
| 3 | `test_the_status_script_prints_amounts_only` (`'0.000000' == '1.000000'`) | Date dependence. `scripts/claude_usd_status.py:23` builds `ClaudeCallLedger(paths, settings)` with the default `clock=time.time` (`claude_call_ledger.py:237`). The test funds only `{"2026-10": 31.0}` and reserves at the fake clock 2026-10-01 (`test_claude_usd_budget.py:961-963`). On 2026-11-04 the real "now" is month 2026-11, so month-to-date is 0 (source-verified). | Test-only: monkeypatch `scripts.claude_usd_status.ClaudeCallLedger` to a factory that passes the test's `Clock(at(1, 9))`. Add a second assertion that a real-month "now" reports 0, so the month dependence is pinned on purpose. Sweep the other real-clock ledger builders for the same trap (`audit_provider_rig.py:126`, `claude_fixtures.py:203`, `route_a_doubles.py:185`, `test_claude_usd_all_calls.py:553`, `test_generation_verifier_select.py:1145`) and fix any that read a month-keyed credit. | Test only. A source `clock` parameter on `usd_report` would also work but is not needed. |
| 4a | `compounds::test_the_phrase_scan_is_linear_on_big_input` | The assertion is an absolute wall bound (`< 120`, line 686) over four scans of 110-150 k characters. The scans are linear (probe: x2.0 per doubling at 2.5 k-20 k units for all five inputs, so no code defect). On Ubuntu with coverage the elapsed time was over 118 s (heartbeat) against 31 s on Windows. It measures the runner, not the algorithm (experiment). | Replace the absolute bound with the shared CPU-time ratio check (`_scan_cost_ratio` / `SCAN_RATIO_LIMIT`), one per scan input at 1/4 and full size. Results stay asserted. This detects quadratic growth (16x) and is independent of runner speed. | Test only. |
| 4b | `spaced_vi::test_the_spaced_scan_is_linear_on_big_input` (8.1x vs limit 8.0) | The scan is linear (probe: x2.0 per doubling). The ratio uses best-of-two for the small input but a **single** run for the large one, so one noisy sample on a 2-core `-n 2` runner moved 4x to 8.1x (limit is the 4x/16x midpoint). Not super-linear code (experiment). | Best-of-3 on both sizes in `_scan_cost_ratio` and half the sizes, so the cost is about the same. Quadratic detection is unchanged (16x vs limit 8.0); the helper's own linear/quadratic test is extended. | Test only. |

### Unknowns and failure modes
- The Linux failure of #2 is derived from the code and the Windows-tick difference, not reproduced here. Mitigation: the sibling boundary test uses a monkeypatched clock that behaves like Linux.
- The sweep slices must keep full coverage (the interleave `code % 32` is complete by construction; a test asserts the union of slice bounds).
- Timing tests stay environment-sensitive; the ratio method cancels runner speed but not single-sample noise (hence best-of-3).

### Questions (with proposed answers)
1. Slice the 1.1 M-code-point sweep (proposed), or cut its range? Proposed: slice, so exhaustiveness is kept.
2. `usd_report` clock: test-side monkeypatch (proposed) or a source `clock` parameter? Proposed: test-side.

### Plan and finish checks
1. Edit the five test files as above (two task-file lines per step under `## Steps`).
2. Run once through `test_slot.py` (`-n 2`, basetemp under `.tmp/r3-ci-fix/`): the five files, the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the digest-pin suites, and every test importing a changed module (`test_call_limit_null.py` imports from `test_claude_usd_budget.py`; the keyword-gate suites import from `nofamily`).
3. Ruff + mypy once on the changed files.
4. Mutants (3-10), each on a scratch copy: revert the budget to `60.0` (#2 test must fail); make `usd_report` use the real clock (#3 must fail); quadratic `denial_refusal` wrapper (4a and 4b must fail); drop one slice (coverage-union test must fail); re-add a lazy import (#1 must fail).

## Configuration impact

None. Test-infrastructure fixes only; no profile, schema, default or runtime value changes. Retained literals in changed tests (slice count 32, sizes, ratio limit 8.0) are `test-only`.

## Steps

1. Moved the three lazy `test_auto_reference_synthesis` imports to module level; added `advancing_clock`, a worst-case-equals-budget refusal test, and headroom in the replan test (derived from `PLACEMENT_LIMITS`).
2. `test_claude_usd_budget.py`: pinned the script's ledger clock (`_script_ledger_at`), plus a test that a month without credit reads 0. Sweep of other real-clock ledger builders: `claude_fixtures.py:40` and `test_claude_usd_all_calls.py:406` derive their credit months from today; the rest of the hard-coded `2026-10` budgets use injected clocks. No other month trap found.
3. Keyword-gate timing: `_scan_cost_ratio` is best-of-3 on both sizes; sizes halved (3_125 / 1_250 units); `compounds` now uses the ratio check per scan instead of the 120 s wall bound; the empty-skeleton sweep is 32 slices via `_sweep_slice`, with a partition test.

## Results

- Test sets (once, `test_slot.py`, `-n 2`): the five changed files, `test_generation_keyword_gate_accent`, `test_no_lazy_given_test_imports`, `test_call_limit_null`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_auto_reference_off_golden`: 2056 passed (414 s). After the later `_sweep_slice` refactor and the ruff reformat, `nofamily` + `test_claude_usd_budget` + `test_call_limit_null` re-run once: 965 passed (118 s). Slowest changed test: 12 s locally; no sweep slice reached the top 12.
- Ruff check and format clean on the five files. mypy (CI checks `src/image_correction` only): my changed lines add no error; the remaining errors in these test files are older (`spaced_vi.py:99,502,543`, `compounds.py:159,160`, `usd_budget.py:788,946`).
- Mutants (scratch copy): M1 budget equals worst case, M2 status script on the wall clock, M3 quadratic `denial_refusal` (src, scratch only), M4 slice stride off by one, M5 lazy given import back, M6 `SCAN_RUNS = 1`, M7 clock does not advance: 7 of 7 killed.
- `not_run`: the full "configs sweep" (368 test files mention `configs/`). No `src/`, `configs/` or profile file changed, so it cannot be affected; running it is the CI shards' job. Linux itself was not run here (the CI failure of #2 is derived from the code and the clock-resolution difference, then pinned by M7).

## Follow-up (QA feedback 2): validator edge fixed, attempt-1 record archived

- **Fix:** `config.py` (placement worst case vs `correction.service.planning_timeout_seconds`) now refuses `>=` and says "must stay below the correction planning stage deadline"; the comment cites the runtime rule (`audit_service.py` `_place_missing_objects`). `configs/README.md` line 60 states the strict bound. No profile changes: the real profiles are far below the edge (`dev` 180 < 720, `linux-h200` 120 < 600).
- **Tests:** new `test_the_placement_worst_case_must_stay_strictly_below_the_planning_stage` (dev profile: worst case + 1 accepted, exactly worst case refused, below refused). The existing `test_placement_worst_case_must_fit_the_planning_stage_deadline` pinned the old edge ("widest call fills the stage exactly", 1 x 2 x 120 = 240 accepted); it now expects 240 refused and 241 accepted. This was the only failure of the sweep.
- **Source impact:** `config.py` is in the FLUX/evidence hash closure (`flux2_private_http.py:168`, `images_edit_served_evidence.py:236`, `qwen21_qualification.py:296`, the smokes), so those source digests change; any frozen manifest that lists `config.py` needs re-freezing by the PM.
- **Checks:** configs sweep (355 files from `rg -l "configs/" tests` plus the named suites, `-m "not serial_lifecycle"`, `-n 2`, once): 29357 passed, 89 skipped, 1 failed (the stale test above, fixed afterwards; `test_missing_object_placement.py` rerun whole: 3689 passed). Ruff check/format clean; `mypy` (CI config): `Success: no issues found in 456 source files`. Mutants on a scratch copy (A `>` again, B too lenient, C check removed, D too strict): 4 of 4 killed. `serial_lifecycle` tests not run (no lifecycle code touched).
- **Archive:** the attempt-1 record of `e5b64a34` (which my first Write overwrote at this path) is restored verbatim in `tasks/archive/R3_CI_FIX_TASK-attempt1.md` (byte-identical to the blob, `cmp`).
- **Configuration impact (updated):** one validated-profile rule tightened (`correction.service.planning_timeout_seconds` must exceed the placement worst case); no key, default or literal added. Override and refusal tests are the two above; committed profiles unchanged and accepted.

## Finding (fixed in the follow-up above; original note kept)

P3, `audit_service.py:1024-1025` + `config.py:12246-12251`: the config check allowed `max_placements * (1 + repairs) * request_timeout == correction.service.planning_timeout_seconds` (it refuses only `>`), but the runtime refuses a placement call once `elapsed + worst >= budget` with any elapsed time above zero. A profile at exact equality would pass validation and then always end in `placement-replan-deadline-exceeded` (and the same for a count-reading first plan). Real profiles are not at the edge: `dev.yaml` 2 x 90 = 180 against 720; `linux-h200.yaml` 2 x 60 = 120 against 600. The runtime rule itself (worst case must fit) is intended. A fix would be `>=` in the validator or a documented headroom; it needs a PM decision.

## Configuration audit

None: no operational value, profile or default changed. Retained literals in the changed tests (32 slices, 3 runs, size units, ratio limit 8.0, `+ 30.0` headroom, 0.001 s tick): `test-only`.
