> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX attempt 5: fresh cross-family delta review

- Reviewer assignment: GPT-6.1 Sol, high effort; implementer: Sonnet 5.5. Independent review, no implementation edits.
- Branch: `r2-p8fix-20261007`; reviewed HEAD: `4240626e4ab64f38a4adc33f3d6c3e2d0e6487df`; delta: `git diff 4a35ad8..4240626`.
- Read the task's PM attempt-4 triage, attempt-5 brief and handoff first, then the attempt-4 Sol report, applicable worktree/parent rules, onboarding indexes, relevant lessons, runtime callers and tests. The explicit report-only assignment overrides shared status/plan edits.
- Result: **no blocking finding or new concrete defect found in this delta**. A4-S1 and A4-S2 no longer reproduce through the authorized public-API regressions. No unchanged-code P0/P1 review miss identified. Decision 168's native-start fail-closed residual is accepted, not a finding.

## Finding dispositions and bug-class sweep

| Class / prior finding | Steps and observed result on this HEAD | Expected behavior / disposition |
|---|---|---|
| A4-S1: premature release of launched pre-ident work | `test_scheduler_pre_ident_start_wait_error_keeps_the_launched_worker_record` and `test_sam_pre_ident_start_wait_error_keeps_the_record_and_the_late_interrupt`, each with RuntimeError, MemoryError and OSError, invoke real CPython start with a gate before bootstrap sets ident. Public scheduler submit withdraws its request, counts one rejection, retains one worker, and close refuses while the gate is held. Public SAM close retains its operation; another close refuses; after release, a later close raises the exact late SystemExit. All six pass. | Fixed at `concurrency.py:378-381` and `sam3_service.py:496-500`. Negative identity observations cannot release ownership. Only the owned completion event permits removal. Reproduced test evidence, with both-site mutation confirmation below. |
| A4-S2: phase order replacing owner order | `test_sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure`, both interrupt types: owner 0's operation interrupt precedes owner 1's interrupt-bearing native start failure. Public close raises the exact owner-0 object and retains the later wrapper/interrupt in its graph. Both pass. | Fixed by buckets at `sam3_service.py:483-527`. The later-construction sibling also passes for both interrupt types. Production-collector property covers success, ordinary operation errors, direct interrupts, wrapped start interrupts and construction interrupts across up to four owners. |
| A3-S1: stale-consumer deletion of replacement ownership | `test_public_close_consumer_cannot_remove_a_newer_retained_operation` coordinates overlapping public closes; the stale consumer leaves the replacement record, whose late SystemExit is subsequently surfaced by identity. Lease replacement regression also passes. | Preserved identity check at `sam3_service.py:525`; no regression. |
| A3-S2 and O-P3-2: exact interrupt identity and complete nested failure evidence | Cause/context combinations, suppressed context, cycles, ordered properties, the real SAM leaf stop state machine with labelled process boundaries, and `test_nested_cleanup_aggregates_keep_every_failure_across_two_levels` all pass. | `_first_interrupt` / `raise_cleanup_failures` unchanged; group members and both links remain traversed, with cycle protection. First reachable interrupt in the supplied owner order retains exact identity, and other failures remain reachable. |

No new finding needs severity, minimal fix or a reproduction prescription. The table above records reproduced closure of the two previously blocking P2 classes rather than recharging them. The original scratch probes are superseded by tracked regressions and were not executed again.

## Coverage

| Dimension | Evidence and result |
|---|---|
| Completion allowlist / scheduler startup | Start no longer has an ownership deletion branch. `_run_worker` sets its own done event before removal; `_prune_workers_locked` requires that event. Native failure, interrupt after launch, pre-ident ordinary exceptions and partial two-worker ownership tests pass. |
| Submit withdrawal | Failure unwinds under the scheduler condition lock, cancels/removes only the submitting request and increments rejected once. Tracked tests confirm empty queue and no processing of the withdrawn item. The suite's deadline/cancellation accounting remains passing. |
| SAM startup / starting-call error ownership | Any start failure leaves the installed record. The error goes only into that starting call's bucket, not into persistent operation state. `test_sam_interrupt_while_start_waits_keeps_the_record_until_its_own_completion` proves a subsequent close reports unverified cleanup rather than replaying the original interrupt; completion then permits consumption. |
| Construction failure bucket | Reserved before constructor/lock/start work; outer catch appends at `sam3_service.py:502-503`, without skipping other owners. Public construction-order regressions and collector property pass. |
| Start failure bucket | Catch at `:496-500` appends to that owner's bucket and retains its attempt for bounded wait. Public A4-S2 and the phase-order mutant prove the ordering requirement. |
| Wait failure bucket | Catch at `:507-508` appends to the same bucket; a completed operation's error is still read after interrupted wait. `test_sam_interrupted_wait_attaches_completed_operation_failure_and_attempts_rest` passes. |
| Operation failure bucket | `_AdapterCleanup._run` stores BaseException before its own finally sets done. `:514-515` consumes it into the owner's bucket. Public interrupt-order tests and the generated production collector pass. |
| Join failure bucket | Catch at `:518-519` appends to the same bucket; completed-record removal remains identity checked in finally. Source-verified owner-order flow; no new dedicated SAM cross-owner join-fault case executed. Existing scheduler all-owner join/completion failure cases pass. |
| Complete flattening / precedence | Return at `:527` walks buckets in input owner order and preserves insertion order inside each owner. All five failure phases use their owner's bucket; no first-loop global append or start-failure continue remains. Wait/join cross-owner ordering additionally verified by source inspection, not claimed as generated-property coverage. |
| Worker restart notification | `test_worker_restart_failure_still_completes_ownership_and_notifies_waiters` passes: the real condition waiter receives notification when restart raises, with exact error and done signal. `_run_worker` notify remains in finally at `concurrency.py:407-410`. |
| Deadlines / bounded close | All owners start before completion waits; waits and joins use remaining shared deadline, clamped at zero. Native-start refusal and blocked-cleanup tests pass. No timeout renewal introduced. |
| Concurrency / locks / hangs | Lifecycle start lock is released before joins/waits; owned SAM operations retain slot exclusion and acquire lifecycle state in existing order. CPython acknowledges startup before entering the target, avoiding a target-lock dependency in normal start. Overlapping public close, batching, multiple slots, retained-operation retry and deadline tests pass. No new hang/deadlock observed in the authorized run; no stress or exhaustive scheduling claim. |
| Sibling lifecycle paths | Close, unload and verify share `_cleanup_operations`; their callers consume the flattened list. Scheduler has no alternative failed-start drop. Unchanged SAM/editor IPC start sites retain the recorded fail-closed residual; diagnostic-reader ident check is a join decision, not this delta's ownership-map deletion. Source sweep only; no extra test module run. |
| Correctness / edge and failure paths | 106 authorized tests pass, including invalid close budgets, expired/cancelled requests, partial startup, interrupted waits, unknown completion and exact failure identities. No new silent success or unbounded wait found. |
| Security / secrets / storage | Delta contains no credential, endpoint, path-policy or authorization change. No `.secrets/` access, install, model load, provider/GPU/network call or managed child launch. Only real test threads and pytest's two worker processes ran. Scratch stayed inside this worktree. |
| Evidence binding / identity | Three final source/test hashes match the attempt-5 handoff below. Copied mutants assert their own import origins inside pytest. Historical evidence was not modified or rebound; CPU results do not qualify live process/GPU/image behavior. |
| Configuration / literals | Row-by-row audit below; no new deployment value, default, ignored field or unclassified runtime literal found. |
| Research / external APIs | Attempt-5 research table exists and reuses installed CPython 3.12.10 evidence. Independently read raw installed start/bootstrap/join source: native launch precedes acknowledgement; ident is set in bootstrap; pre-start join raises; bounded join returns None. No new external API introduced. |
| Tests / mutation sensitivity | Authorized suite passes; three own changed-path mutants killed on focused tracked tests, by ownership or exact-identity assertions, not import/collection failures. |
| Docs / handoff / Git | Task has research, configuration audit, residuals and all four handoff labels. Its pre-commit HEAD/uncommitted wording is historical metadata; actual reviewed commit is recorded here. Shared docs remain PM integration work under lean-delivery policy. No tracked edit, commit or push by reviewer. |
| Unicode / negation / quantity / model and protocol semantics | No relevant semantic parsing, prompt, image, model capability or wire change; not applicable to this ownership/collection delta. |
| OS / quality / performance | Windows CPython CPU unit/mock-contract evidence only. Linux/native signals/process containment, live inference, visual quality, VRAM release and throughput not measured. Test duration is not a service performance qualification. |

## Configuration audit

Configuration impact: no new user-controlled setting or material default. Changed behavior is internal ownership retention and error collection, using existing validated deadlines and capacity. No profile, schema or dependency edit.

| Value / behavior | Configuration path and validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|
| Scheduler failed-start retention | Internal `_workers` / `_worker_done`; own done event gates release | Not a user setting | Native/interrupt/pre-ident retention tests; M1 | safety-bound |
| SAM failed-start retention and consumed-identity removal | Internal `_adapter_cleanup`; own done event plus `get(key) is attempt` | Not a user setting | Native/interrupt/pre-ident and concurrent replacement tests; M2 | safety-bound |
| Every owner's construction/start/wait/operation/join bucket | Internal collector; ordered bucket reservation and flattening | Not a user setting | Public start/construction order, interrupted wait, collector property; join path source review; M3 | safety-bound |
| Restart notify / withdrawn-request identity and rejection count | Existing internal condition/future state; no source change to these retained controls | Not a user setting | MC waiter test, startup withdrawal and deadline accounting tests | safety-bound |
| SAM `shutdown_timeout_seconds`; scheduler `close(timeout_seconds)` | Existing finite/nonnegative close validation; all waits share remaining budget | Existing SAM configuration/profiles unchanged | Non-default public-close bounds, blocked cleanup, shared-budget and invalid-timeout tests | configurable |
| Worker counts, queue/batch limits and window | Existing scheduler/SAM constructors; unchanged positive capacities and bounded window | Existing profiles unchanged | Two-worker ownership, overlap and batching tests | configurable |
| `SAM 3 adapter cleanup is unverified` | Existing fixed cleanup refusal text moved into a bucket; no new message/default | Existing error behavior | Retained-operation refusal assertions | safety-bound |
| Test-only kinds, error labels, gates and numeric bounds | Labelled fault injection and tiny fixtures; never deployment settings | Tests only | Six pre-ident cases, both interrupt orders, generated collector and waiter case | test-only |

Model family/variant/task/format, provider/endpoints, device/dtype/RAM/VRAM, inference geometry/steps/guidance/strength/seed, retries, caches/temp/output and artifact identities are unchanged. No new protocol-bound/artifact-bound literal or known defect literal is introduced by the runtime delta.

## Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|
| Installed CPython 3.12.10 `threading.py`, `Thread.start`, `_bootstrap_inner`, `join`; read through the canonical interpreter's `inspect.getsource` | Raw | Native launch precedes acknowledgement; ident and acknowledgement are set in the launched bootstrap; pre-start join raises and timed join returns None. This supports retaining uncertain starts and relying on the owned completion signal. CPU thread lifecycle; no device/dtype API. | source-verified |
| `concurrency.py` and `sam3_service.py` at `4240626`, callers and the three authorized test files | Raw | Only own completion permits record removal; SAM construction/start/wait/operation/join catches share one owner bucket and the return preserves input owner order. | source-verified; experiment for the executed cases listed above |

Reused the task's attempt-4/5 research tables for exception-chain semantics and prior evidence. No external fetch or new integration research was needed.

## Commands and results

Environment for every test/mutant run: canonical read-only `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; CPython 3.12.10, pip 25.0.1, pytest 9.1.1, pytest-xdist 3.8.0, Hypothesis 6.168.3. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<src under test>`, `SOL_REVIEW_SOURCE=<src under test>`. TMP/TEMP/Hypothesis storage were under `.tmp/sol-a5-review`. The scratch launcher added only its plugin directory to `sys.path`; the package path remained explicitly selected. Inside pytest, `origin_guard` asserted the ini path and package/concurrency/SAM service/SAM process origins in controller and workers.

```text
PY .tmp/sol-a5-review/run_tests.py -q -p no:cacheprovider -p origin_guard -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src --basetemp=.tmp/sol-a5-review/pytest-delta --hypothesis-profile=ci tests/unit/test_multi_owner_cleanup.py tests/unit/test_concurrency.py tests/unit/test_sam3_service.py
PY .tmp/sol-a5-review/mutations.py
```

`PY` is the canonical absolute interpreter above. The mutation driver used the same launcher/flags, `-n 0`, `-o pythonpath=<scratch>/<mutant>/src`, matching PYTHONPATH and origin assertion, separate `<scratch>/<mutant>-pytest` basetemps, and only `tests/unit/test_multi_owner_cleanup.py -k <selection>`.

| Check / selection | Actual result |
|---|---|
| Three authorized test files, one candidate run | **106 passed, 0 skipped, 9.43 s**, exit 0 |
| M1: restore scheduler Exception/ident-based drop; `-k scheduler_pre_ident_start_wait_error` | Killed: 3 failed, 68 deselected, 4.84 s; worker count wrongly 0 instead of 1 |
| M2: restore SAM ident-based drop/continue; `-k sam_pre_ident_start_wait_error` | Killed: 3 failed, 68 deselected, 4.41 s; required retained `('close', 0)` record missing |
| M3: collect start errors ahead of owner buckets; `-k sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure` | Killed: 2 failed, 69 deselected, 4.94 s; wrong exact interrupt in both orders |
| Interpreter/pip/package versions, no-user-site/bytecode flags | Confirmed canonical environment, user-site disabled |
| Raw installed `inspect.getsource(Thread.start/_bootstrap_inner/join)` | Research claims confirmed on CPython 3.12.10 |
| `git diff --check 4a35ad8..4240626` | Clean |
| SHA256 of concurrency / SAM service / test file | Matches implementer handoff: `c70c29b369cc6922e6f1679dffceca94f0f634ad2135b944dbe836645840fe6a` / `8b24a769bc92221f94c3c1624f3b54015e9ece4004bb6d5a52d7790c684617d8` / `0fe7c7bd2177b9e339e5385475b18a528c9304f8c787a98c5a79be97d727b593` |

`not_run`: full suite and all other test files; explore-profile repeat; original reviewer scratch probes now tracked; baseline rerun and author's remaining mutants; additional dedicated cross-owner SAM wait/join injections; ruff/format/flake8/mypy repeats (author results apply to the hash-matched bytes, no concrete static suspicion); Linux/native OS signals or process containment; GPU/models/provider/network/live service calls; hosted CI; historical evidence rebinding; staging/commit/push. Exactly three own mutants used.

Cleanup: removed `.tmp/sol-a5-review` (17,184,022 bytes, 667 files, 13 directories) and this run's `.tmp/tests/62dd5370dd8b-1b572789` (two empty directories). Resolved containment and every entry's absence of reparse points were checked first. Recursive deletion commands were policy-rejected; verified individual-entry deletion succeeded. No reviewer scratch remains. Other agents' existing scratch was left untouched; pytest processes exited and gated test threads settled.

## Handoff

- **Current status:** READY for this delta's scoped CPU/source review; PM retains integration and other required review gates.
- **What was already done:** confirmed A4-S1/A4-S2 closure, preserved A3-S1/A3-S2/O-P3-2 and retained startup/notification controls; audited all five bucket phases, locks, configuration, research and sibling sites; 106 tests pass; 3/3 own mutants killed; scratch deleted. Only this untracked report was added; branch and HEAD unchanged.
- **What the next agent must do:** PM combines independent reviews, retains the approved restart-required O-P3-1 residual, updates shared docs/status at acceptance, and performs the separately authorized integration checks. This review does not authorize or establish live lifecycle/quality acceptance.
- **What must not be repeated:** same-byte suite/static/mutant replays without a new question; full worktree suite; superseded scratch reproductions; secrets/provider/model/GPU access; historical evidence rebinding; treating fail-closed native-start retention as A4's false-success defect.

VERDICT: READY
