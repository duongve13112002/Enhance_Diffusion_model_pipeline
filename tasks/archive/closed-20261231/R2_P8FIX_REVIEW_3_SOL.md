> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX attempt 3: independent Sol review

- Reviewed branch: `r2-p8fix-20261007`; HEAD `f8fe922fb7b16329e593bcfb2069824fb5d138cf`.
- Delta: `6e63a6b..f8fe922`; read round-2 triage and attempt 3 invariant first. Attempt 1 is accepted evidence, not reopened.
- Role: fresh reviewer under user delegation. No runtime, test, configuration or other tracked file edited; this report is new and untracked.
- Result: two reproduced P2 defects in the new redesign. The supplied Opus READY verdict and its two P3s are not re-proven here.

## A3-S1 — P2: an older cleanup consumer deletes a newer owner

**Location:** `src/image_correction/sam3_service.py:519`, with record admission at lines 488-496.

**Bug class/root cause:** stale-consumer ownership deletion (ABA race). Multiple callers can consume the same completed `(phase, slot)` record. The unconditional key-based pop does not check that the map still contains the consumed operation.

**Reproduction:** scratch `public_retry_probe.py`, canonical Python, worktree imports, no child or GPU; real Python threads and Events, labelled adapter.

1. Adapter `close()` call 1 blocks on a test Event. Public `service.close(timeout_seconds=0.0)` fails closed and retains that operation. Release call 1; its owned `done` becomes set.
2. Start public close B with a 2 s budget. Pause B in the completed operation's `join`, after the real join returns and before its map removal. The pause only injects thread scheduling; it does not falsify completion.
3. Public close A consumes/removes the same old operation and succeeds.
4. Start public close C with a 0.2 s budget. Its new adapter `close()` call 2 blocks on another Event. Assert the replacement record is present and its owned `done` is false.
5. Resume B. Its line 519 removes C's replacement record. B returns success; C times out with `RuntimeError`; the pending operation is absent from `_adapter_cleanup`.
6. Release call 2 so it raises a specific `SystemExit` object. Its cleanup worker records that object, but the service no longer owns its record. Another public `close(timeout_seconds=2.0)` succeeds and never raises that interrupt.

**Observed:** `older=success`, `newer=RuntimeError`, replacement completion=false, replacement retained=false; after completion, recorded error=`SystemExit`, later retry=success, operation map empty.

**Expected:** B may consume only its own completed record. C's pending record must remain registered after timeout, and a later close must consume its completion/error and re-raise the exact interrupt.

**Why it matters:** violates ownership retention and failure/interrupt reporting; repeated lifecycle calls can report success while an owned operation is still running, then lose its eventual failure.

**Minimal fix:** under `_lifecycle_lock`, pop only if `self._adapter_cleanup.get(key) is attempt`. Add the overlapping public-close regression, including failure after timeout. Do not serialize all close calls with an unbounded lock.

**Sibling sweep:** all `close`, `unload`, `verify` phases share this removal site. Admission is already protected; completion consumption is not. Scheduler worker/Event deletion uses worker identity and does not reuse a phase/slot key in this way. WP8 session retention has no equivalent operation-generation map. Reproduced at the private boundary and again through public close; not a hypothesis-only finding.

## A3-S2 — P2: wrapped interrupts do not get interrupt precedence

**Location:** `src/image_correction/concurrency.py:71-79`, reached by SAM cleanup at `sam3_service.py:368` and `:541`.

**Bug class/root cause:** incomplete exception-graph inspection. `first_interrupt` searches direct exceptions and group members, but not exception causes/contexts. The production SAM leaf already wraps `BaseException` as `Sam3AdapterError` at `sam3_process.py:589-596`; that unchanged leaf is a concrete input to the newly added aggregator, not a requested leaf rewrite.

**Reproduction:** scratch `probes.py`, both interrupt types, actual `Sam3ProcessAdapter.unload/_stop` with a labelled process whose `poll()` reports exit and `wait(timeout)` raises the exact test-owned interrupt. No native child is created. Seed a service with that adapter and a successful sibling, then call `_unload_all(deadline=time.monotonic()+2.0)`.

**Observed:** for both `KeyboardInterrupt` and `SystemExit`, the outward exception is `RuntimeError`, not the original object. The original is still in its cause graph; the sibling is attempted and the failing slot retained. Graph preservation alone does not satisfy the invariant's outward interrupt precedence.

**Expected:** after attempting all owners, re-raise the exact original interrupt with other cleanup failures attached.

**Additional reproduced sibling form:** set `wrapper.__cause__ = first_keyboard_interrupt`, then call `raise_cleanup_failures([wrapper, later_system_exit], RuntimeError('cleanup failed'))`. It raises the later SystemExit. The same occurs with `wrapper.__context__`. This was run as `chain_sweep.py`.

**Minimal fix:** handle interrupt-bearing cleanup chains with cycle-safe exception traversal, or preserve interrupts at the leaf before aggregation. Preserve the wrapper/other failures as evidence without creating an unbounded traversal or losing original identity. Add real-leaf and wrapped-first/direct-later regressions.

**Sibling sweep:** direct interrupts and nested group-member interrupts have passing tracked regressions. Explicit cause and implicit context forms fail the own probes. All new WP8/SAM/scheduler aggregation call sites use this helper; the production wrapped path was reproduced for SAM. Inherited editor/registry/Qwen `errors[0]` aggregators remain the separately declared residuals. This is distinct from Opus's untested nested-group subgroup lines 92-93.

## Checks and coverage

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, CPython 3.12.10, pip 25.0.1. No install or canonical-environment write. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `CUDA_VISIBLE_DEVICES=-1`; TMP/TEMP and Hypothesis storage under `<worktree>/.tmp/sol-a3-review`. Package plus concurrency/SAM/WP8 origins asserted in parent and both pytest workers.

Executed through a scratch launcher calling `pytest.main`:

```text
PY .tmp/sol-a3-review/run_tests.py -q -p no:cacheprovider -p origin_guard -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src --basetemp=.tmp/sol-a3-review/pytest-delta --hypothesis-profile=ci tests/unit/test_multi_owner_cleanup.py tests/unit/test_concurrency.py tests/unit/test_sam3_service.py tests/unit/test_wp8_live_runtime.py
```

**176 passed, 0 skipped, 21.62 s**, unit/mock-contract and deterministic CPython fault injection. Default ci properties only. Own probes: `PY .tmp/sol-a3-review/probes.py`, `PY .tmp/sol-a3-review/public_retry_probe.py`, `PY .tmp/sol-a3-review/chain_sweep.py`; all exited 0 after asserting the defects and releasing/joining their test threads. Probe success means reproduced failure, not runtime correctness.

| Dimension | Coverage/result |
|---|---|
| Correctness and round-2 triage | Both named defects covered by passing tracked regressions; new A3-S1/A3-S2 violate the redesigned invariant |
| Scheduler ownership | Owned finally Event, pruning, snapshots, burst restart, retry and CPython interrupted join inspected/tested; no additional finding |
| SAM slot/GPU lease ownership | Dirty/lease state retained on failed unload/release; passing tracked coverage; asynchronous operation retention fails A3-S1 |
| WP8 child/session ownership | Stop/probe false/raised paths, strong session retention and later session stop covered; no new delta finding |
| Every-owner/shared deadline | Decreasing/zero budgets, polling clamp and blocked owner regressions pass; remaining owners admitted before waits |
| Interrupt identity/all failures | Direct/mixed/nested-group paths pass; real wrapped leaf and cause/context forms fail A3-S2; delayed lost failure fails A3-S1 |
| Hangs/lock order | External SAM teardown outside lifecycle lock; slot waits occur in retained workers; join/Event waits use remaining budget; no new caller deadlock reproduced; A3-S1 can orphan pending work |
| Edge/failure paths | Invalid timeout, constructor/start/wait/join/snapshot faults, timeout exhaustion and retry inspected/tested; known Opus start-failure P3 not re-proven |
| Attempt 1 | Runtime and test files unchanged from `172fbfd` by Git comparison; previously recorded regressions reused; extra attempt-1 test run not authorized/not_run |
| Configuration audit | All ten audit rows present with schema/profile/override or failure tests; no new setting/default; lifecycle and failure-precedence claims refuted by findings |
| Research/API evidence | Pre-code versioned/raw evidence present; installed CPython 3.12.10 sentinel acquisition and Event wait read; SAM leaf/project adapter contracts inspected |
| Security/secrets/platform | No secrets access, model/GPU/provider work, dependency install or foreign write; changes use platform-neutral threading; native Windows/Linux qualification not_run |
| Evidence identity | All three runtime SHA256 values match handoff; no immutable evidence rebound; historical qualification disposition remains PM scope |
| Tests/mutations | Only four authorized files run; 0 own mutants because new reproduction probes establish concrete defects; explore and Opus R2/R3 not_run |
| Docs/handoff/sibling sweep | Required research/audit/sibling/four-label handoff present; declared inherited aggregators confirmed; precommit HEAD/uncommitted wording is stale and needs PM integration update |
| Git/artifacts | Correct branch/HEAD; AGENTS/CLAUDE byte-identical; no tracked edit, commit or push; delta diff-check reports only the existing review-2 EOF blank-line warning |

Research evidence for this review: raw candidate project source at `f8fe922`; raw installed CPython 3.12.10 `Thread._wait_for_tstate_lock`/`Event.wait`; executed labelled native-boundary and scheduling probes. Configuration impact of reviewer changes: none, report and ignored scratch only.

Runtime hashes verified: concurrency `f5d9eb902d752afb340812615ee7218e22d40f2322b6867ae250200daa16a04b`; SAM `d7e4310bb9b314660476fc295e6c61436e838171af8279cb7d559b1e2f261ae2`; WP8 `2f12461f093d6484da35a1cdb25757991c1deee5e040024d6bdb74c88d31b66d`.

## Handoff

- **Current status:** REVIEWING; FAIL in scoped CPU/source acceptance.
- **What was already done:** requested delta review, handoff/audit checks, four-file test run, two reproduced bug classes and related sibling probes. No implementation change.
- **What the next agent must do:** PM triage A3-S1/A3-S2 before repairs; add the missing concurrency and wrapped-leaf regressions; update integration-era handoff wording and preserve historical evidence disposition.
- **What must not be repeated:** accepted attempt-1 review, full suite, explore properties, Opus R2/R3, known Opus P3 repros, unchanged mutant replay, secrets/provider/GPU work or evidence rebinding.
- **Cleanup:** automatic approval review rejected both the combined verification/deletion command and the safer explicit `Remove-Item -LiteralPath <absolute-worktree>/.tmp/sol-a3-review -Recurse -Force -ErrorAction Stop`; both reasons were only `blocked by policy`. No deletion executed or bypass attempted. A separate read-only traversal verified containment and no reparse points: **146 files, 154,948 bytes** remain in `.tmp/sol-a3-review`; **0 bytes reclaimed**. PM must remove this reviewer-owned tree. The test-owned threads were released/joined; no native child/server was started. Earlier implementer scratch was left alone; `.tmp/tests` was empty at final inspection.

Final Git verification: HEAD unchanged at `f8fe922`; `git diff --name-only` empty; the only non-ignored untracked file is this report. No commit or push.

VERDICT: FAIL
