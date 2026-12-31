> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Residency cap 636 review (R-261)

Change: `git show 2637d2fe` on branch `r3-residency` (base `cfcc6546`). Plan, PM review, PM fold (D1-D6) and build report: [R3_RESIDENCY_636_TASK.md](R3_RESIDENCY_636_TASK.md). Reviewers: Gemini `resid-rev-1` (workspace `.tmp/agy-work/resid-rev/review.md`) and a fresh Sonnet (section below).

## Review (Sonnet)

Step 0 plan (read-only): (1) read `wp8_residency.py`, the call-site diffs and the D1-D6 text, and trace every exit path of reserve → launch → stop; (2) run `test_wp8_residency.py` once with `--hypothesis-profile=explore`, one independent probe (packing vs brute force, lock removal) and one focused `test_wp8_live.py -k` run; (3) write findings, the 10-row coverage table and the verdict here.

**Verdict: ACCEPT** (no P0-P2; four P3 test or doc gaps, listed for the PM to fold in at integration or leave).

**Checks run (once each, on the committed bytes `2637d2fe`).**
- `test_wp8_residency.py --hypothesis-profile=explore -n 2`: 48 passed.
- `test_wp8_live.py -k "residency or reservation or unverified"`: 6 passed.
- Probe `.tmp/resid636-rev2/probe.py` (scratch, removed): 1500 random topologies (up to 11 units, 6 GPUs, 3 domains, lease-free units), `co_residency_bound` equals brute force in all 1500 (0 mismatches); a 16-set ring takes 0.000 s (cost depends on units and GPUs, never on the cap).
- No mutant file was written; the lock-removal probe patched `ResidencyRegistry._lock` at run time on an in-memory instance, nothing on disk. Ruff, mypy and the named test sets were not rerun (the implementer's run stands; `not_run`, superseded).

### Findings (all P3, nonblocking)

**P3-1 `tests/unit/test_wp8_residency.py:194` (`test_concurrent_reservations_admit_exactly_the_cap`) cannot fail when the lock is removed. Evidence: reproduced.**
- Scenario: replace `ResidencyRegistry._lock` with a no-op context manager (8 threads, barrier, cap 3, 40 trials).
- Observed: default switch interval, at most 3 admitted in all 40 trials (the test would pass); with `sys.setswitchinterval(1e-6)` and 400 trials, 8 admitted and `RuntimeError: dictionary changed size during iteration`. With the lock, always 3.
- Expected: the test fails when check-and-reserve is not atomic. The implementer's 11 + 2 mutants do not include lock removal.
- Impact: the atomicity claim (D2/FC-2.2) is proven by reading, not by the test; a later refactor could drop the lock unnoticed.
- Minimal fix: make the window deterministic, e.g. `monkeypatch` `wp8_residency.co_residency_total` with a wrapper that sleeps 20 ms (or waits on a second barrier) before returning, so the no-lock variant admits all 8; keep the assertion.

**P3-2 Fourth heavy site has no at-cap test: `run_support_preview_phase` (`wp8_live.py:1130`). Evidence: reasoned (grep).**
- `hold_residue` is used by the plan, execute and candidate-review tests only (`test_wp8_live.py`); `test_support_preview_wp8.py` passes `unit_free_reservation(specs)` and never refuses. Mutants M6 (execute) and M8 (review) cover the other two sites; none targets support-preview.
- Scenario that survives: delete `_reserve` at `wp8_live.py:1130` and pass an empty reservation: no test fails, and a support-preview session would start with a residue on the same GPU and lease directory.
- Impact: acceptance item (3) "the four heavy sites reserve before any debit" is tested for three sites.
- Minimal fix: one test, copying `test_candidate_review_at_the_residency_cap_stops_before_the_job` for the preview phase (residue held, expect `residency_cap_exceeded`, empty launch log, no `job-begin`), plus one mutant that removes the preview `_reserve`.

**P3-3 Freeze and runtime do not share one builder for `support-preview` and `candidate-review`. Evidence: reasoned.**
- D5 asks both to build specs through the same function. `phase_owned_services` is used by plan, execute and candidate-review at run time and by the freeze for all four phases, but the preview runtime builds its specs in `_support_preview_specs` (`wp8_live.py:1259`).
- Safe direction: the freeze lists every managed SAM listener, the runtime lists it only when the plan has an `existing` region, so the freeze bound is a superset and the runtime can only be lower or equal (never an under-count).
- The parity test `test_fixture_routes_fit_the_example_cap_in_every_phase` asserts plan and execute only (`test_wp8_residency.py:605`).
- Impact: none today; a future change to `_support_preview_specs` could drift unnoticed. Minimal fix: add `support-preview` and `candidate-review` to that parity assertion (the latter exactly, the former as "runtime specs are a subset of the freeze list").

**P3-4 Doc nit: `docs/note/R3-config-effect-findings.md` row cites `wp8_contracts.py:468`; the field is at `wp8_contracts.py:490`. Evidence: reproduced (read).** The line number was already stale before this change; fix when the note is next edited.

### Observation (not a finding)

D5's "hash-checked bytes used for launch" holds for the harness's own parse (`resolved_for` checks `runtime_config_sha256` before `facts`, and `ProfileCache` parses once per phase process). The spawned `editor-serve`/`sam3-serve`/`correction-serve` child re-reads the same file via `--config` (`wp8_live_process.py:424-441`), and the launcher does not re-hash. That window predates this change and is not widened by it; the docs say "frozen, hash-checked runtime profile", which is accurate for the harness view. Residual only.

### Coverage table (10 checks)

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Exact bound, never under-counts; sessions add; cost independent of the cap | Clean | `_packing` (memo key `(index, used & later[index])` is a correct exact DP); probe 1500/1500 equals brute force; explore-profile properties pass; `co_residency_total` sums per session; 16-set ring 0.000 s; `10**9` test allocates < 256 KiB. Possible over-counts (attached vision, per-GPU editor split, budgeted `gpu_sharing` mode as lease-free) are all fail-closed. |
| 2 | D2 lifetime on every exit path; atomic check-and-reserve; nested/residue refuse at cap 1 same GPU and directory | Clean (atomicity test weak: P3-1) | `reserve` holds one lock over total and insert; `__exit__` releases pending only; `release_verified` only after tree and port proof (`wp8_live_runtime.py:1030-1032`); a failed stop keeps the token and the session in `_UNVERIFIED_SERVICE_SESSIONS`; pre-reserve exceptions (budget, resources, `register`) release pending; D6 tests at the same GPU and directory pass. |
| 3 | Four heavy sites reserve before debit, `job-begin`, port probe, launch; execute `not_run` | Clean in code; the preview site lacks a test (P3-2) | `_reserve` precedes `require_budget` in plan (`_plan_group`), preview, review, and execute (`_execute_row`, refusal closes `not_run` before `_execute_reserved`); `ServiceSession.start` calls `require` before `ports.free`. |
| 4 | Freeze and runtime share builder and hash-checked bytes (D5) | Clean; sharing is partial for preview and review (P3-3, safe direction) | `phase_owned_services` used by freeze and runtime for plan, execute, review; `production_route_facts` takes `resolved_for(profile)`. |
| 5 | D3 lease domain identity; Windows/Linux | Clean | `_domain` uses the same `project_paths.resolve(..., approved_directories={".tmp"})` as `gpu_lease.py:760`, then `normcase`; differently resolved paths stay separate (sum); `.TMP` case fails closed; the POSIX branch is `not_run` here (Windows host). |
| 6 | D4 preflight from route-owned units incl. managed vision; external adds none | Clean | `preflight_gpu_ids` → `route_residency_units`; test gives (0, 2, 3) managed and `()` external; `None` on load or classification failure, which `RunBinding` refuses for a local-GPU run (`gpu_preflight.py:544`). |
| 7 | Config: required, `StrictInt ge=1`, no ceiling/Literal; bool/float refused; obsolete refusal only for `quality_generations_per_row`; profiles | Clean | `wp8_contracts.py:490`, `parse_wp8_settings` loop now only the generation key; contracts tests cover 0, -1, True, 1.0, "1", None, missing, 1, 3, `10**9`; `wp8.example.yaml` is the only committed WP8 settings profile (grep of `local_http_timeout_seconds` under configs). |
| 8 | Tests: labelled doubles; Hypothesis vs brute force (explore); concurrency can fail; no network/GPU/service import/outside-root path | Clean except P3-1/P3-2 | Explore run 48 passed; AST import allowlist test; `tests/support/residency.py` is labelled test-only; fixtures live under the test root. |
| 9 | Docs match code | Clean except P3-4 | `docs/gpu-execution.md`, `configs/README.md` and the note match the code (units, D6 summing, refusal before debit, per-process scope, FC-1.6 residual). |
| 10 | Pre-existing failures predate the change | Clean (reasoned) | The `wp8_evaluation.py` diff is one hunk at `validate_route_profile` (~1010); the C2-revision, `PLACEMENT_REFINE` and fork plan-source code paths (`wp8_evaluation.py:2478-2500`) are not touched, so those failures cannot come from this diff. |

### Class sweep

Every caller of `owned_services` is in `wp8_live.py` (lines 863, 1141, 2045, 2356 = plan, preview, execute, review), each under `_reserve`; `ServiceSession(...)` is built only in `owned_services` (`wp8_live_runtime.py:1061`) and `ServiceSession.start`/`stop` have no other caller. Other `.start()` hits in `src/` and `scripts/` belong to unrelated components (threads, qualification and smoke harnesses, the service classes themselves), none reached from the WP8 harness. A launch that raises after the child exists (inside `launcher.launch`, before `_started.append`) is not tracked, as before; it is not a new path.

**Cleanup:** scratch `.tmp/resid636-rev2/` removed; no process left running.

**Current status:** review complete, ACCEPT.
**What was already done:** read of the diff and D1-D6, explore-profile run, brute-force and lock-removal probes, class sweep, scratch removed.
**What the next agent must do:** PM folds P3-1 to P3-3 as a small follow-up (one deterministic concurrency test, one preview-at-cap test with its mutant, two parity assertions) or accepts them as residual; P3-4 at the next note edit.
**What must not be repeated:** the explore run, the packing probe and the lock probe; the class sweep.

## PM integration (2026-11-22)

- Gemini `resid-rev-1`: ACCEPT, 0 P0-P2; P3 support-preview at-cap test missing (= Sonnet P3-2); `.TMP` case fails closed (intended, tested).
- Sonnet: ACCEPT, P3-1..P3-4. PM folds P3-1, P3-2, P3-3 and P3-4 into one test/doc-only follow-up on `r3-residency` before the merge (lifecycle code, cheap, closes the D2 atomicity proof by test). Residual, not built: the spawned child re-reads `--config` without a launcher re-hash (predates 636, not widened).

## Follow-up (test/doc only)

PM check (once, 02:3x): mypy on the two test files with `MYPYPATH=src` from the worktree: residency file only `import-not-found` for sibling test modules (path, pre-existing pattern); `test_support_preview_wp8.py` keeps its pre-existing unannotated style, and the new helper at line 17 follows it (legacy mypy-strict test debt, residual; not blocking). Accepted.

- P3-1: `test_concurrent_reservations_admit_exactly_the_cap` now patches `wp8_residency.co_residency_total` with a 20 ms slow wrapper. Scratch test (not committed) with `_lock` set to `contextlib.nullcontext()`: RED (8 admitted, expected 3). With the lock: GREEN.
- P3-2: `test_support_preview_at_the_residency_cap_stops_before_the_job` (`tests/unit/test_support_preview_wp8.py`): residue held, `residency_cap_exceeded`, empty launch log, no new `job-begin`, no debit, 1 reservation left. It forces `existing=True` through a labelled monkeypatch of `_support_preview_specs`, because the fixture plan has no `existing` region and the phase then reserves nothing. Mutant (scratch `src` copy, preview `_reserve` replaced by a unit-free reservation): KILLED.
- P3-3: `test_fixture_routes_fit_the_example_cap_in_every_phase` now covers all four phases. Candidate-review specs equal the freeze `phase_owned_services` list and every spec has a freeze unit. Support-preview runtime specs are a subset of the freeze list, and `existing=False` gives `()`.
- P3-4: `docs/note/R3-config-effect-findings.md` cite changed from `wp8_contracts.py:468` to `:490`.
- Checks: `test_wp8_residency.py` + `test_support_preview_wp8.py`: 53 passed (2 xdist workers, via test_slot). `ruff format --check`: "2 files already formatted"; `ruff check --fix` fixed 2 import-order findings, 0 remaining. mypy on the changed files: only import-path/untyped-module errors (`test_wp8_evaluation`, `test_wp8_live_runtime`, a `Launcher` subclass of Any, untyped legacy functions); none from the new lines.
- `not_run`: config_profiles, test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest_pins, changed_module_importers (no source change); the at-cap tests in `test_wp8_live.py` (unchanged).
- Scratch `.tmp/resid636fu/` removed.
