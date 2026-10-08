# R3-E3 fix 8: Claude second review (round 1 of a new attempt chain)

Reviewer: Claude Sonnet 5.5 (agent review under user delegation, not human review). Delta: `b2e0ae5..af8d4f2` (Codex Sol), worktree `r3-a2-digest-v2`, branch `r3-a2-digest-v2-20261007`. Changed: `scripts/r3_e3_compare_embeddings.py` (+46/-8), `tests/unit/test_embedding_comparison.py`, task file. Reviewed independently of the parallel Sol review.

## Verdict: PASS

No P0, P1 or P2 finding. The fix 8 invariant holds for every path I could construct in the project-owned code: a registered tree is removed only when no launch was attempted or when `reap_tree` returned and `descendants_remaining == 0` was validated and recorded; otherwise nothing is deleted and every tree is reported. One reproduced P3 residual (and five non-blocking notes) concern the scope of what `reap_tree` can prove; none blocks.

## Findings (blocking, P0-P2)

None.

## Residual / non-blocking (P3 and notes)

| # | Sev | Class | Location | Steps | Observed vs expected | Status | Minimal fix |
|---|---|---|---|---|---|---|---|
| R1 | P3 (residual, unchanged code) | Process closure scope: `reap_tree` proves only the tracked snapshot tree | `scripts/r3_e3_compare_embeddings.py:484-514` (consumed at 1155-1164, 1346) | Labelled probe with plain `python -c` sleepers (no services), using `reap_tree` from the worktree, Windows psutil. S1: parent spawns grandchild G and exits at once. S2: parent -> intermediate I -> G, I exits, parent lingers. S4: parent spawns G 1.5 s after `reap_tree` took its one-time snapshot, then exits. S3 control: live chain parent -> I -> G. | S1, S2, S4: `reap_tree` returns `descendants_remaining: 0` while G is still alive (S1 and S2 show `grandchild_alive=True`; S4 `descendant_alive=True`). Fix 8 then records `processes_closed: true` and removes the TLS/token/temp trees. S3: terminated and `forced: True`, G dead (works). Expected for a closure claim: no live descendant. | reproduced (probe, labelled doubles). Not reachable from the shipped child in practice as far as I could establish: no embedding-service module under `src/image_correction` spawns processes (grep of `multiprocessing`, `Popen`, `ProcessPool`, `subprocess` found none in the embedding modules); native libraries (torch/CUDA helpers) were not audited. Consequence if reached: scratch removal and an overstated `processes_closed` field; no secret exposure. | Document in cleanup protocol that `processes_closed` means "tracked snapshot tree closed"; for a stronger claim use a Windows Job Object (kill-on-close) for the child or re-scan descendants (loop `children(recursive=True)` until stable) after the parent exits. Out of scope for fix 8 as delivered. |
| N1 | note | Diagnostic | `scripts/r3_e3_compare_embeddings.py:64-80, 1159` | `reap_missing_evidence` / `reap_nonzero_evidence` modes | The new message "owned process closure evidence missing" is not in `SAFE_FAILURE_MESSAGES`, so `failure.json` reason reads "exception message redacted; inspect traceback frame locations" (reason_type RuntimeError is still correct). Tests assert only the raised message and `reason_type`. | reasoned | Add the message to `SAFE_FAILURE_MESSAGES`. |
| N2 | note | Conservative retention | `...py:1166-1178, 1346` | Popen raising `FileNotFoundError`/`PermissionError` (definitive CreateProcess failure) | Treated as possibly started, so the dummy B3 CA/leaf keys and tokens under the three trees are retained (reported as `owned_process_closure_unconfirmed`, `process_started: false`). Safe, but a mistyped interpreter path now leaves key directories behind on every attempt, where fix 7 removed them. Material is generated disposable dummy material, project-local `.tmp`. | reasoned | Optionally treat `OSError` from Popen as "not started" (only non-OSError BaseException stays uncertain). Design choice; not required. |
| N3 | note | Reporting | `...py:1366-1369` | `cleanup.json` write fails after a retained branch (covered only with a reaper failure in `reap_secondary`) | The retained-tree inventory lives only in `cleanup.json`; if its write fails, failure.json carries only `cleanup_error_classes`. Nothing is deleted. | reasoned | Mirror `scratch_retained` into failure detail via the existing `e3_*` attribute channel. |
| N4 | note | Type laxness | `...py:1158` | `evidence.get("descendants_remaining") != 0` | `False` / `0.0` also pass. `reap_tree` is project-owned and always returns int 0. | reasoned | `is not 0`-style strict check, or `type(x) is int`. |
| N5 | note | Naming | `...py:1349` | Retained branch writes `scratch_removed_bytes: 0` | Zero is ambiguous with "removed an empty tree" without the neighbouring `scratch_retained`; the handoff documents the convention. | reasoned | Omit the counter in the retained branch, or add `scratch_removal_attempted: false`. |
| N6 | note | Disclosed | `...py:1090-1375` (ExitStack) | Profile/staged-input files (`configs/evaluation/r3-e3-*.local.yaml`) are still removed when closure is unconfirmed | These are file aliases, not the registered private trees; the child already loaded the profile. Disclosed in the handoff sibling table; no secret in them. | reasoned | None. |
| N7 | note | Author scratch | `.tmp/e3fix8/` | Handoff states the approval policy blocked its cleanup | Author scratch remains in the worktree `.tmp`; PM to remove when policy allows (I did not touch it). | - | PM cleanup. |

## Sibling sweep

| Form probed | Result |
|---|---|
| Any other recursive removal in the E3 script (`rmtree`, `unlink`, `.remove(`, `atexit`, `__del__`) | Single site, line 1347 (owned scratch); line 300 is the ownership-bound file adapter for staged inputs, unchanged. |
| Launch raised before `Popen` returns | `start_process` sets `process_start_attempted` first; failure leaves all trees retained (test mode `start`). |
| Interrupt between `Popen` return and `process_started`/`pid` assignment, or between `start()` and the `try` in `owned_process` | Reasoned: `processes_closed` stays false, trees retained (fail-safe); child may run unreaped (pre-existing). |
| `reap_tree` raising mid-way (RuntimeError, PermissionError, KeyboardInterrupt, remaining descendants through the real function with labelled psutil doubles) | Retained; payload bytes verified byte-identical by the tests. |
| Reaper succeeds but evidence malformed (missing key, nonzero) | Closure refused, retained. |
| Reaper success + resource-gate failure / child nonzero exit / inference failure | Closed true, removal proceeds, scratch gone (`child_exit`, `request`, `success`). |
| Pre-start failures (`configuration`, `doctor`, tree registration, `generate_material`) | `process_start_attempted` false, trees removed; keys do not leak. |
| Error precedence | `first = sys.exception()` is the error reaching the finalizer; finalizer errors are appended in order (tests: identity for RuntimeError/PermissionError/KeyboardInterrupt, ordered `OSError`,`ValueError` secondaries). The reaper error replaces an inference error in `owned_process.finally` (pre-existing, disclosed); the inference error stays in the `__context__` chain recorded by `failure_reason`. |
| Descendants outside the tracked tree | R1 (S1, S2, S4 reproduced). |
| Port/VRAM as closure proof | Not used for the gate; free-port/returned-VRAM with failed reaper still retains (reap_* modes). |

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Correctness of gate | Read `run_variant` 1019-1381, `reap_tree`, `owned_process`, `OwnedScratch.create/add_tree/remove` | OK |
| Failure and interrupt paths | Code trace of every `BaseException` handler; four reaper fault tests; old script (`b2e0ae5`) run against the four reaper tests | 4/4 fail on old code with `FileNotFoundError` (child bytes deleted), pass on new code |
| Lifecycle / cleanup | Only one recursive removal; sampler and profile stack independent; no leftover processes after my probes (CIM check) | OK, R1 residual |
| Evidence truthfulness (`cleanup.json`) | Traced `process_start_attempted`, `process_started`, `processes_closed`, `pid`, `exit_code`/`forced`/`descendants_remaining`, `scratch_removed_bytes`, `scratch_retained` in each branch | Truthful in every branch except the R1 scope caveat |
| First-error precedence | Traced finalizer and `append_cleanup_errors`; tests | OK |
| Configuration audit | Read the handoff table: no config/schema/profile change; new literals are state booleans and protocol field names, classified safety-bound or protocol-bound | Consistent with the diff; no hidden default |
| Secrets | Success path removes trees (keys gone); retained paths hold only generated dummy material; no `.secrets/` access by me | OK, N2 note |
| Tests | Read the added schedules; they assert byte-identical payloads, exact retained records, error identity, event order | Adequate; gap: no `Popen`-`KeyboardInterrupt` start schedule (diagnostic only) |
| Docs / handoff | Compared claims with code | Accurate; `git diff --check` clean |

## Commands and results

Environment: canonical `.venv` Python 3.12.10, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `-o pythonpath=<worktree>/src`, TEMP/TMP/basetemp under `<worktree>/.tmp/review-e3fix8-claude/`, `-n 2`. Import origin asserted: `image_correction` resolved to `<worktree>/src/image_correction/__init__.py`.

| Check | Result | Class |
|---|---|---|
| `pytest` on `test_embedding_comparison.py`, `test_embedding_comparison_child.py`, `test_e3_fix7.py`, `test_e3_fix6.py`, `test_e3_fix5.py`, `test_evidence_hash_scopes.py` | 558 passed, 51.6 s | unit / mock_contract |
| Four reaper regression modes against the `b2e0ae5` script (`E3_RUNNER_PATH`) | 4 failed (as intended, deleted child bytes) | unit / replay |
| Mutants (focused test only, `-n 0`) MA: set `process_start_attempted` after `Popen`; MB: reaper handler `except Exception`; MC: retained inventory lists first tree only | 3/3 killed (MA by `start`, MB by `reap_interrupt`, MC by `reap_runtime`) | unit |
| Orphan probes S1, S2, S3, S4 (labelled `python -c` sleepers, no services) | S1, S2, S4 gap reproduced; S3 control passes | unit (probe) |
| `git diff --check b2e0ae5..af8d4f2` | clean | static |

## not_run

Ruff/mypy/flake8 (author ran them once; no concrete suspicion), full suite, the author's 600-test run and old mutants and probes (superseded, per section 13), live E3, GPU, model, provider, network, POSIX/Ubuntu execution, Windows live run, `.secrets/` inspection. Windows job-object behaviour was not exercised beyond the psutil probes above.

## Scratch disposition

My tree `.tmp/review-e3fix8-claude/` (pytest basetemps, mutant copies, old-script copy, probe pid files) was scanned for reparse points and links (none) before removal, and removed without following links. Probe scripts lived in the session scratchpad outside the project. `.tmp/e3fix8/` belongs to the author and was not touched.

## Four-label handoff

- **Current status:** REVIEWING; verdict PASS for fix 8 round 1 (Claude); no blocking finding. Needs the parallel Sol review merged by the PM.
- **What was already done:** full-dimension single-pass review; 558 scoped tests passed; old script fails the four reaper regression modes; 3 own mutants killed; orphan/after-snapshot descendant gap reproduced on Windows psutil as a P3 residual; no leftover processes.
- **What the next agent must do:** PM merges with the Sol review, decides on R1 (accept as residual with a documented "tracked tree" scope, or a Job Object follow-up) and N1 (one-line `SAFE_FAILURE_MESSAGES` addition at integration); then the one authorized commit, Ubuntu CI after integration, and the separate Windows live run. Remove author scratch `.tmp/e3fix8/` when policy allows.
- **What must not be repeated:** the author's 600-test and mutant replays, resource-return-as-process-proof, deleting any scratch tree on an unconfirmed reap, rebinding earlier evidence, real-secret or live work in review.
