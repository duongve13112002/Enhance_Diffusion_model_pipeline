> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8 fix round 1: Sol delta re-review

**VERDICT: FAIL.** Two reproduced P2 delta defects remain: an existing durable D can be reported as `not_committed` when its first inspection fails, and the newly introduced monotonic deadline cap is not checked at H after durable validation. The five original Sol phase/API probes now pass; the other merged fixes pass the selected tests and behavioral mutants. No P0/P1, unauthorized release after revocation, or data-loss finding is claimed.

Agent review under user delegation, requested fresh GPT-6.1 Sol / high effort, 2026-10-08. Candidate `f4864d36d14b2b86beaee18b48c960ab10bbe406`, delta **`0861f2b..f4864d3`**, branch `r3-a3-20261007`. Read both round-1 reports and the merged fix handoff. The parallel round-2 Claude review was neither read nor coordinated. Review only; existing tracked files, central PM records and runtime code were not edited. This new report is the requested output. No commit or push.

## Scope, plan, research and configuration impact

Plan executed: inspect the seven changed runtime modules and their callers; check the handoff research/audit first; replay durable phase/store/API probes; run the authorized CPU selection; add retry, marker-observation and validation siblings; replay at most three behavioral mutants; report and clean owned scratch. Applied `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`, honoring the assignment's prohibition on updating other task/PM files. Read local/parent rules, startup indexes, task template and relevant lessons. AGENTS/CLAUDE are byte-identical in this checkout.

**Configuration impact:** no configuration edit by this review. Audited the added `correction.store.handoff_max_attempts` and `handoff_retry_backoff_seconds` in `CorrectionStoreSettings`, `CorrectionStoreLimits`, runtime composition and all ten edited profiles. Audited existing request/lease deadlines, zero-wait SQLite B, ordinary writer timeout, Gemini accounting and ownership lifecycle. Models, endpoints, devices, inference geometry and directories are unchanged.

| Question | Source/version | Read form | Finding | Evidence class |
|---|---|---|---|---|
| SQLite B and durable outcome observation | `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E11/E12/E20/E22; candidate `correction_jobs.py` | Reused recorded primary-source research and raw project source | BEGIN IMMEDIATE excludes writers; marker publication and later observation are separate failure phases. Real spawned project stores exercise both. | documented via reused research / source-verified / experiment |
| Cancellation, completion and owner loop | Same research E13; installed CPython 3.12.10; candidate `admitted_threads.py` | Reused primary-source record and raw code | Async proxies are owner-loop-only; backing terminal state differs from proxy cancellation. The three behavioral pins detect deliberately broken implementations. | documented via reused research / source-verified / experiment |
| Retry clock/deadline arithmetic | Same research E16; candidate `auto_reference_access.py`; fix handoff research | Raw records/source | A monotonic cap is added before B; final local authority still uses an aware clock. The missing cap recheck at H is reproduced below. | source-verified / experiment |
| Provider accounting | Candidate `gemini_editor.py`, `gemini_call_ledger.py`; tracked fix1 tests | Raw source and labeled offline transport doubles | Reserve/claim follow H; pre-H BUSY/open refusal spends no role slot or ledger attempt. | source-verified / mock_contract |
| Runtime/configuration | Canonical read-only `.venv`, schemas, factory and edited YAML | Raw source and environment probe | Python 3.12.10, SQLite 3.49.1, pip 25.0.1; worktree and mutant origins asserted. Fixed-SQLite release qualification remains outside this review. | experiment / source-verified |

No fresh network research: expressly forbidden by this assignment; existing versioned primary-source evidence was reused. No provider integration/API was added. Historical memory informed the lifecycle/cleanup checklist only; candidate facts and verdict come from current source and execution.

## Per-item disposition

| PM-merged item | Disposition | Evidence |
|---|---|---|
| 1. Purge/revocation outcomes by phase; remove redundant writes; API mapping | **Not fully fixed: F1** | All eight tracked real-peer phase/API cases pass, including before-D, second, existing-marker retry and completion. Five original Sol probes pass verbatim with spawned crash-B peers. Pre-D stale/missing/capacity/unreadable tests, post-COMMIT/completion/lease failure controls, idempotent nonwriting check and first-interrupt controls pass. Initial marker-read failure after a genuine previously committed D is still classified as not committed. |
| 2. Typed reservation-open refusal, no provider failure/Gemini settlement | **Fixed in exercised paths** | Private open-failure and wrapped-open BUSY/cleanup-BUSY controls pass. Gemini real dummy ledger plus labeled SDK doubles reports zero role slots/attempts and zero client/provider invocation on BUSY/open refusal; the subsequent eligible call claims once. Source confirms settlement requires a claimed attempt. |
| 3. Configurable bounded retry before transport, deadline cap, all profiles, zero evidence/attempt cost | **Not fully fixed: F2** | Four sync/async peer retry controls honor four attempts/0.012 seconds; factory override observes seven/0.123; three/0.05 declared consistently in all ten profiles. Ten independent backoff schedules refuse after D, group close, admission revoke, forward aware-clock expiry or monotonic expiry. Cap checked before B is not checked again at H after validation. PM retry policy remains **PM decision pending user review**, not promoted to user approval. |
| 4. Behavioral tests kill MR1-MR3 | **Fixed** | All three baseline tests pass in the main selection. Fresh copied-source executions independently kill all three mutants for the intended behavior; no collection error is counted as a kill. |
| 5. Truthful off-loop cancel and wait(None) | **Fixed in exercised paths** | Pending cancel returns true; off-loop terminal backing with copy lag returns false; proxy mutation occurs only on owner loop; wait(None) remains pending until running backing work terminates. Existing thread/task timer and consumer lifetime suites pass. |

## Findings

### FIX1-SOL-F1 — P2 — durable phase lost on the first marker-inspection failure

**Class:** revocation outcome classified from incomplete observation instead of irreversible durable phase. **Reproduced**, including a genuine missing-file failure without injecting an outcome exception.

**Locations:** `src/image_correction/correction_jobs.py:2082-2084`, `:2099-2110`; public entry `:1949`, locked entry `:1994`; API mapping `src/image_correction/correction_jobs_api.py:1016-1017`.

**Root cause:** `_mark_auto_reference_purge` initializes `durable=False, inspected=False`. If its initial `_auto_reference_purge_reasons` fails, `inspected` never becomes true, reconciliation is skipped, and the newly added exception translator chooses `AutoReferencePurgeNotCommittedError`. A real D from an interrupted earlier purge is thereby lost. The unknown-state branch covers failed publication followed by failed observation, but not failed initial observation of an existing D. The public post-D wrapper starts only after this call returns; the locked entry likewise calls the marker helper outside its drain wrapper.

**Steps:** create real prepared automatic material; initialize the spawned store peer before contention; hold the real parent U; command peer `purge`; acknowledge `revoked_drain_incomplete`; release U and confirm durable state `started`. Then retry revocation under one of these sibling failures:

1. Temporarily fail `_auto_reference_purge_reasons` with a test-owned storage-read error; exercise public store, locked store and real in-memory ASGI API.
2. Select the genuine started-marker artifact row and unlink its payload inside the test-owned contained fixture; retry public store and API. No marker/grant/token is forged. Its durable marker row remains present.

**Observed:** all five assertions of the required outcome fail. Store returns `AutoReferencePurgeNotCommittedError(reason_code='not_committed')`; API returns HTTP 409 `{"error":"auto_reference_revocation_not_committed"}`. With the missing payload, a separate automatic-authority check explicitly refuses before the retry. No reopened authority or leaked reference bytes is observed.

**Expected:** an already durable revocation must not be reported as absent/not committed. Preserve known D and report `revoked_drain_incomplete`; when storage prevents recovering the phase, report the explicit honest unknown-observation outcome or a precise validation refusal, rather than assert `not_committed`. A malformed new marker with no validated D is a distinct existing pre-D control; it must not conceal the known-D retry schedule.

**Minimal class fix:** establish whether durable marker rows already exist independently of payload parsing when that can be observed; preserve established D through the entire entry point. Do not infer absence from failed inspection. When inspection itself cannot establish the phase, retain an explicit unknown state instead of the initialized false value. Keep the read-only idempotence and no-L marker path. Add tracked public/locked/API tests for unreadable existing D, including a real payload I/O failure.

**Scope/impact:** this is the merged item-1 class in newly changed exception translation, not a new unchanged-code P2 miss. The old initial read error did not pass through this new `not_committed` classifier. Operational clients receive a false revocation phase and misleading retry guidance; automatic use still fails closed. Completion contention and redundant-write schedules are fixed. Retention/job-end paths share the public helper by source tracing; no unauthorized retention suite was run.

### FIX1-SOL-F2 — P2 — monotonic retry cap checked before B, not at H

**Class:** deadline/cap observation precedes a potentially slow durable validation. **Reproduced** for both synchronous and asynchronous shared release helpers with labeled clock control and real store validation.

**Locations:** `src/image_correction/auto_reference_access.py:390-400`, `:425-435`, `:448-456`, `:467-475`.

**Root cause:** `retry_delays` captures the earlier request/lease deadline as a monotonic cap. `hand_off` compares it before opening B. Inside B it runs the complete fresh durable validator, then `_check_release` under L and commits `handed=True`; neither later step checks that cap. `_check_release` checks the aware lease clock. A wall-clock rollback during validation lets H and transport proceed after the cap the new policy promised would prevent such extension.

**Steps:** use genuine prepared authority with a real durable job deadline of `now + 0.02 seconds`; control monotonic time at `100.0`. Wrap the real `require_current()` so it first performs ordinary durable validation, then, only when called by `hand_off`, advances monotonic time to `100.03` and moves the injected aware registry clock back one second. Invoke the real sync or async shared release with a labeled append-only transport double.

**Observed:** both probes produce `CAP_AT_H ... deadline=100.02 now=100.03 sends=1 refusal=NoneType`; the dispatch returns normally. **Expected:** no H/transport after the captured monotonic request cap has expired. The tracked backoff-expiry test and ten sibling backoff schedules pass because expiry is observed before entering the next B, which does not cover expiry during validation.

**Minimal fix:** observe cap expiry again inside B immediately before H, and make that result part of the final decision under L. Preserve the D6 callback discipline: any clock call/comparison must precede the final local allowlist recheck; add no SQL or I/O under L. Keep sleeping outside B/L and refuse without invoking or consuming provider accounting. Add sync/async tracked cap-expiry-during-validation controls, including aware-clock rollback.

**Scope/limits:** cap state and its check are new in this delta. This finding is the request-cap requirement, not an egress-owner requirement: decision 176a still permits transport after an otherwise valid H and a later revocation. No SDK/socket deadline or clock-error bound is inferred. No unauthorized transport after durable D was reproduced.

## Coverage and regression audit

| Dimension | Outcome / limits |
|---|---|
| U -> B -> L and L leaf inside retries | No regression found. Fresh validation remains inside each successful B; final local check under L; no SQL door added under L. Backoff holds neither B nor L; local close on another thread acknowledges during backoff and peer D can commit. BUSY counter takes L only after failed reservation. |
| Authority at H / decision 176a | D/group/admission/clock changes during backoff refuse the next H in both helpers. Existing H-before-D schedule passes and is allowed. F2 concerns the new monotonic cap only. |
| Fresh/read-only validators, conditional readers, evidence scopes | A8 storage oracle, reader inventory, consumer lifetime and evidence-hash suites pass. No cached durable authority or writer hoist was introduced. |
| Outcomes, idempotence, recovery, interrupts, API | Original probes and tracked phase/recovery matrix pass. F1 is the remaining marker-read sibling. Unknown-publication 503 and first-interrupt preservation controls pass. |
| Gemini cost and provider separation | Real test ledger and labeled SDK doubles prove pre-H refusal costs zero; no actual provider/client request occurred. Reserve/claim/settle inspected, no mutex/permit acquisition added under L. |
| Cancellation/backing ownership | Tracked task/thread, consumer lifetime and the four fix1 cancel/wait controls pass. MR3 killed. No claim about unchanged users outside the requested test selection. |
| Configuration bounds/overrides/profiles | Zero, bool, NaN, infinity, over-limit values covered by tracked tests; independent negative, huge, fractional-count/string/type siblings all pass. All edited configs retain only the two new semantic values. Nine load; SGLang keeps the base's sole registered prompt-contract refusal. |
| Tests and mutations | 451 tracked passes; five original phase/API replay passes; three behavioral mutants killed; two P2 classes reproduced independently. Test-harness setup failures distinguished below. |
| Secrets, artifacts, services, Git | No real `.secrets` inspection, model/provider/network/GPU action, dependency change, commit or push. Fixture stores/peers only; process owners join peers. Existing tracked bytes unchanged. |
| Docs/research | Fix handoff research/configuration impact/audit are present; checked first. Central public-doc consolidation and fixed-SQLite/Linux release evidence remain PM integration gates, not additional delta findings. |

## Configuration audit

Each class below is singular; configurable inputs and invariant comparisons are separated. No artifact identity or platform deployment value was added by the delta.

| Operational value / behavior | Configuration path | Validation | Example/profile | Executed override / failure evidence | Literal class |
|---|---|---|---|---|---|
| Attempt count, injected default 3 | `correction.store.handoff_max_attempts`; settings/limits/factory | Strict integer 1..100; required in production settings | All ten edited YAMLs: 3 | Four-attempt retry test; factory seven override; invalid 0/bool/101, negative/huge/fractional/string rejected | configurable |
| Backoff, injected default 0.05 seconds | `correction.store.handoff_retry_backoff_seconds` | Finite strict float, >0 and <=60; required in production settings | All ten edited YAMLs: 0.05 | Actual 0.012 observed, factory 0.123; zero/NaN/inf/negative/huge/bool/string rejected | configurable |
| Parser ceilings 100 attempts / 60 seconds | Same two schema fields | Explicit maximum accepted resources; no selected policy hidden here | Same profiles | Above invalid/boundary matrix | protocol-bound |
| Existing ordinary writer timeout | `correction.store.busy_timeout_ms` | Existing positive bounded integer | Three edited comments distinguish B from ordinary writers | Real-peer phase tests use 20 ms; correction-store override tests pass | configurable |
| Existing request/lease deadlines | Durable job `deadline_at`, bound lease deadline and reference expiry/margin | Earlier request/lease deadline selected | Existing request/reference profiles | Tracked capped-backoff test; forward-clock/backoff probes; real 20 ms job deadline in F2 | configurable |
| Deadline min/zero comparisons and monotonic cap check placement | Internal shared gate | Backoff cap implemented; **final H cap incomplete, F2** | All automatic consumers | F2 fails in both release helpers | defect |
| B timeout=0 per attempt; rollback before invoke; retry only pre-reservation BUSY | Internal reservation protocol | No transport under B/L; successful H not reused; interrupts preserved | All correction stores | A8 storage/peer tests, wrapped-open vs cleanup-BUSY, retry schedules | safety-bound |
| `0xFF`, SQL statements, error/reason/API strings including new unknown code | SQLite and correction API protocols | BUSY low-byte detection; typed phase/API errors | Shared store/API | Peer/open controls and unknown-publication 503 test | protocol-bound |
| Durable/inspected false state and failed-first-inspection branch | Marker classifier | **False absence inference after real D, F1** | Shared purge entry points | Five initial-read/missing-payload reproductions | defect |
| Drain wrapping, first-interrupt precedence, nonwriting validated existing marker | Durable revocation lifecycle | Known successful D retained through later ordinary failure/cleanup | All correction stores | Phase/API/recovery, post-COMMIT, lease and interrupt tests; MR2 | safety-bound |
| Gemini reserve/claim/client/settlement ordering | Existing role/attempt budgets unchanged | Accounting follows H; settlement needs claimed attempt | Existing Gemini profiles | BUSY/open zero-cost ledger controls; consumer lifetime | safety-bound |
| Owner-loop proxy mutation; backing terminal notifications; terminal-only wait flag | Existing lifecycle contracts/timeouts | Proxy cancellation distinct from ownership termination | Shared admitted work/task consumers | Cancel/wait pins and terminal matrix; MR3 | safety-bound |
| Model/provider/path/device/dtype/resources/worker/batch/inference geometry | Existing validated profiles, unchanged | No selected model/cost/resource value changed | Edited profiles semantically equal to base after removing retry fields | Profile semantic comparison; route/service/load contract tests | configurable |
| Cache/temp/output and retention/lifecycle choices | Existing contained settings, unchanged | No production directory/residency default introduced | Existing correction profiles | Store/lifetime/profile suites | configurable |
| Fixture bytes, WAIT guards, clock controls, random phase seed, monkeypatch faults | Tests only | Causal peers/events; no live-provider claims | None | Selected tests, probes and mutants | test-only |

## Commands and results

Aliases: `W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`; `S=W/.tmp/review-a8fix1-sol`; `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Every pytest invocation used `P -s -B S/run.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH` and `-o pythonpath` pointing to this worktree source (or the exact copied mutant source), `TEMP=TMP=S/env`, S-local Hypothesis/pytest caches and `CUDA_VISIBLE_DEVICES=-1`. Plugin assertion ran in every pytest worker; spawned project peers independently assert their import origin and flags. No installs. At most two xdist workers; all mutation runs sequential with `-n 0`.

Main command:

```powershell
& P -s -B S/run.py -q -n 2 --basetemp=S/pytest-main --junitxml=S/main.xml tests/unit/test_auto_reference_a8.py tests/unit/test_auto_reference_a8_regressions.py tests/unit/test_auto_reference_a8_storage.py tests/unit/test_auto_reference_a8_fix1.py tests/unit/test_auto_reference_consumer_lifetime.py tests/unit/test_auto_reference_revocation.py tests/unit/test_auto_reference_reader_inventory.py tests/unit/test_correction_jobs.py tests/unit/test_auto_reference_config.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_route_profiles.py tests/unit/test_wp12_service_profiles.py tests/unit/test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load
```

| Check | Actual result | Evidence class / retained receipt |
|---|---|---|
| Main selection above | **451 passed, 2 skipped**, 282.55 s | Windows CPU unit/mock_contract/spawned-store; `S/main.xml` |
| Initial scratch probe collection, `-q -n 2 --basetemp=S/pytest-probes` with the two scratch probe files | Two collection errors: imported unit helpers require `tests/unit` on import path; corrected reviewer plugin before execution | Harness error, no product finding or mutant kill |
| `-q -n 2 --basetemp=S/pytest-probes2 --junitxml=S/probes.xml S/test_round1_replay.py S/test_review_probes.py` | **23 passed, 8 failed, 1 skipped**, 25.24 s. Five original Sol replays + ten authority/backoff + eight config siblings pass. Seven failures reproduce F1/F2; eighth was an incorrect reviewer assumption that the deliberately refusing SGLang profile loads. | `S/probes.log`, `S/probes.xml` |
| Refined follow-up: `-q -n 0 --basetemp=S/pytest-refined --junitxml=S/refined.xml S/test_review_probes.py -k 'all_edited or monotonic_cap_rechecked or real_missing'` | **1 passed, 4 expected behavioral failures**, 22 deselected, 12.21 s. Profile semantic audit corrected; missing-payload read refusal confirmed; F2 refined to 30 ms vs a real 20 ms cap with actual invocation counts. | `S/refined.log`, `S/refined.xml` |
| `P -s -B S/mutants.py` | **3/3 killed**, focused one-test `-n 0` executions | `S/mutants.json`, `S/MR1.log`, `S/MR2.log`, `S/MR3.log` |
| `git diff --check 0861f2b f4864d3`; `git diff --check`; `git diff --quiet`; HEAD/branch check | Clean diff; existing tracked content unchanged; candidate and branch unchanged | Read-only Git checks |

Counts overlap and are not added. Main skips: Linux fork inheritance and unavailable directory links. Scratch-probe skip is a redundant locked-entry/API matrix cell; API only calls the public entry. No setup error is counted as a defect reproduction. The corrected profile audit proves the SGLang refusal's single exact registered validation location, valid retry store settings, and equality to base apart from the retry fields.

| Mutant | Deliberate change | Behavioral kill | Result |
|---|---|---|---|
| MR1 | Move `require_current()` before B | `test_during_durable_validation_peer_cannot_commit_d`: peer now commits real D during validation and dispatch is revoked | Killed, 8.88 s |
| MR2 | Put started-marker `add_artifact` under L | `test_marker_io_never_blocks_local_close`: paused marker I/O blocks another thread's acknowledged close | Killed, 37.01 s |
| MR3 | Cancel result proxy directly off-loop | `test_off_loop_cancel_mutates_proxy_only_on_owner_loop`: foreign mutation/false return violates owner-loop and truthful-result assertion | Killed, 6.66 s |

Reproduction cores (scratch scripts remain because deletion was denied): F1 holds `store._auto_reference_lease('job-1')` while a genuine initialized peer executes `purge`, verifies `started`, then deletes only the contained started-marker payload before retrying store/API. F2 wraps the real `require_current`, advancing the controlled monotonic clock only after durable validation from 100.0 to 100.03, while the real job deadline is now+0.02 and the registry's aware clock moves back one second; both transport doubles append once. Complete executed failure traces are retained in the cited logs.

## Cleanup and not_run

**Cleanup blocked by tool policy.** After all reviewer test/mutation sessions completed, read-only traversal verified the absolute S root is inside this worktree and that the whole tree contains no reparse points/junctions. It measured **58,208,587 logical bytes (55.5 MiB)** before adding the small cleanup receipt. Automatic approval review rejected both the combined checked cleanup and the narrower explicit `Remove-Item -LiteralPath` deletion with the stated reason **`blocked by policy`**. No deletion occurred; **zero bytes reclaimed**. No escalation is available under approval policy `never`. Owned basetemps, copied mutant source, temp/cache trees, reproduction scripts and cited receipts remain in S for an authorized operator to remove. `S/cleanup.json` records the denial and retained extent.

The first main run's repository `project_tmp` fixture took precedence over the plugin fixture and used the existing shared `W/.tmp/tests` location for its callers. A later hook corrected relocation for subsequent runs. Those first-run shared fixture paths were not recorded per-directory, so no shared `.tmp/tests` tree was deleted by timestamp or guessed ownership; parallel-reviewer safety takes precedence. All actual basetemps and TEMP/TMP were under S throughout. These are reviewer cleanup limitations, not product evidence. The PM must consolidate any shared fixture cleanup after both reviewers finish.

**not_run:** full suite; Linux/Ubuntu CI and real fork execution; fixed-SQLite release qualification; GPU/model/provider/network/live inference; visual quality/performance/production fairness; power-loss durability; untouched historical migration/explicit-off comparisons and mutants; lint/mypy (author evidence reused, no new static suspicion); other reviewer findings; commit/push. Existing tracked phase probes were not broadly replayed outside the selected tests. No secret or real credential file was opened, searched, hashed, copied or staged.

## Handoff

- **Current status:** REVIEWING, **FAIL** on FIX1-SOL-F1 and FIX1-SOL-F2, both P2 delta findings. This is round 2, the last review of this attempt chain.
- **What was already done:** read and audited the exact delta; 451 selected tests pass; original five phase/API probes pass; all three behavioral mutants killed; seven sibling outcome/cap failures reproduced, with refined four-failure evidence; configuration/semantic audit completed. Cleanup was attempted and denied by policy; scratch remains as recorded. Existing tracked files, branch and candidate unchanged.
- **What the next agent must do:** PM merges this report with the independent Claude review and applies decision 112/130's accept-with-proven-fail-closed-residuals or redesign decision; do not begin a third fix/review round automatically. Resolve/record marker-observation classification and the final-H monotonic cap. Keep the retry policy pending user review and Linux/fixed-SQLite release gates separate. Consolidate public docs and shared test-fixture cleanup at acceptance/integration.
- **What must not be repeated:** asserting no durable D from failed first observation; checking a deadline only before a slow validator; adding SQL/I/O under L; changing 176a into SDK/socket-time authority; consuming Gemini reference-evidence budget before H; treating proxy cancellation as backing termination; counting collection failures as mutants or product findings; deleting shared reviewer scratch by age; broad suite/mutant replay, secrets access, commit or push.

Reviewer lessons: imported scratch probes need the repository unit-helper import path; a conftest fixture overrides a plugin fixture, so relocation must use an explicit early fixture-setup hook and record ownership before the first run. A configured example that deliberately refuses must retain its precise base refusal, rather than be silently made loadable. These are recorded here for PM consolidation because central task files are out of scope.
