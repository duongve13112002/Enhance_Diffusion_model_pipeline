> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 Attempt 9: Sol delta review, round 1

**VERDICT: PASS for the assigned delta.** No P0/P1/P2 delta blocker found. All four PM-merged items are fixed in the exercised paths. One reproduced **unchanged P2 deadline residual** is recorded below; it also reproduces on f4864d3 and does not fail this attempt under the assignment's review-miss rule. This is CPU/source acceptance, not release or live-provider qualification.

Agent review under user delegation, requested fresh GPT-6.1 Sol / high effort, 2026-10-08. Candidate **91f1b8843cd8840c767081ff008fd895e51cdf85**, branch **r3-a3-20261007**, delta **f4864d3..91f1b88**. The intervening review-only commits do not expand runtime scope. Read both fix-1 reports and Attempt 9's handoff/research/audit. No coordination with the parallel Attempt 9 Claude reviewer. No existing tracked file changed; only this requested report was added. No commit or push.

## Scope, research and configuration impact

Executed plan: inspect the three changed runtime modules and relevant callers; check research/configuration evidence first; run only the authorized test selection; replay the former blockers through their now-tracked regressions; add real spawned-peer and clock siblings; execute three focused behavioral mutants; record all dimensions and attempt guarded cleanup. Read local/parent rules, startup indexes, task template and relevant lessons. Applied `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`; the assignment overrides their requests to edit other task/PM files. AGENTS.md and CLAUDE.md are byte-identical.

**Configuration impact:** this review changes no runtime configuration. Audited the JSON projection of `correction.store.handoff_max_attempts` and `handoff_retry_backoff_seconds`, optional `correction.references.mode`, existing request/lease deadlines and marker lifecycle. Production schema bounds, explicit profile values and factory wiring are unchanged. Decision **178b approves the bounded reservation retry**; decision **176a retains H-time authority and at most one invocation after a later revocation**. No additional approval is pending for that policy in this review.

| Question | Source/version and read form | Finding | Evidence class |
|---|---|---|---|
| D, publication observation and SQLite writer exclusion | `tasks/R3_A3_A8_DESIGN_RESEARCH_ASTRA.md` E11/E12/E20/E22, reused primary-source research; raw candidate store/API and peer source | Publication and later inspection have different failure phases. Only validated evidence for the requested reason establishes its D. BEGIN IMMEDIATE schedules are exercised with spawned project stores. | documented via recorded research / source-verified / experiment |
| Deadline and reentrant clocks | Same research E16; raw access layer and registry at candidate | Captured monotonic minimum is now sampled/coerced before the last local check at H. The separate absolute request-clock residual is reproduced below. | source-verified / experiment |
| Serialization and evidence identity | Attempt 9 research: installed Pydantic 2.13.5 wrap handler; raw existing serializers and `runtime_config_sha256` | Runtime digest uses JSON mode. Off projection omits inert retry keys; Python reconstruction preserves required fields; auto mode binds both values. | source-verified / experiment |
| Cancellation, resource ownership and accounting | Same research E13; raw unchanged admitted-work, release and Gemini paths; selected a8/fix1 tests | Proxy cancellation remains distinct from backing termination; provider accounting follows H; non-BUSY release refusal never retries. | source-verified / unit / mock_contract |
| Selected runtime and source evidence | Canonical read-only venv probe; author's `.tmp/a9/candidate-files.json` | CPython 3.12.10, SQLite 3.49.1, Pydantic 2.13.5, pip 25.0.1. All seven recorded candidate-file SHA-256 values match current bytes. | experiment |

No network research or external provider call: expressly prohibited. Existing primary-source records were reused; no new external API is introduced. Historical memory informed the checklist only; current source and executions determine this verdict.

## Per-item disposition

| PM-merged item | Disposition | Evidence |
|---|---|---|
| 1. Exact-reason D; explicit unknown inspection; monotone known D; public/locked/API mapping; recovery | **Fixed** | A9 unrelated-reason matrix (job_ended/rights_expired/rights_unverifiable), interrupted-D/read/missing-payload matrix, later-inspection and partial-order matrix all pass. Fix1 real-peer phase, publication reconciliation, post-D failure, first-interrupt and unknown-API tests pass. Independent siblings below confirm unknown with and without actual COMMIT, same-reason peer retry, genuine marker-write I/O failure after job_ended, unrelated partial evidence, and completed-D partial evidence. Outputs are actually unlinked on recovery; artifact rows remain. |
| 2. Check captured request/lease monotonic cap at H in sync/async helpers; expiry during validation; rollback | **Fixed for the assigned cap** | Tracked slow-validation/rollback tests pass in both helpers. Twelve independent exact-H cases cover request or lease as the earlier bound, one microsecond before / exactly at / one microsecond after the cap, in both helpers. Before permits one invocation; equality and after refuse with `retry deadline expired`, zero invocations. Forward lease-clock equality also refuses in both. The separate unchanged absolute-request-clock issue is R1. |
| 3. Omit retry fields when automatic references are off; unchanged golden module | **Fixed** | All 11 unchanged off-golden tests pass. A9 nine-profile absent/off/auto override matrix passes: off identities are invariant, auto identity changes with 7 / 0.123, Python round trips preserve both required values. No golden or profile was re-pinned. |
| 4. Kill the catch-any-refusal retry mutant | **Fixed** | Both tracked non-BUSY tests pass on the candidate. Reviewer M3 changes both catches to `AutoReferenceRevokedError`; both fail on the wrong `handoff_busy` outcome. Exact one-reservation and zero-send assertions remain in the tracked tests. |

## Blocking findings

**None in the delta.** No P0/P1 unchanged-code review miss identified. No unauthorized automatic-reference release after an earlier D/C, new data-loss result, or new provider-budget expenditure was reproduced.

## Residuals and non-blocking documentation

### R1 — P2, unchanged review miss: forward wall-clock jump past the request deadline at H

**Class:** final deadline validation omits the absolute request-clock bound. **Reproduced** on both candidate and f4864d3, sync and async; not an Attempt 9 blocker under the explicit unchanged-code P2 rule.

**Locations:** `src/image_correction/auto_reference_access.py:220` checks the aware lease deadline; `:392-405` validates and commits H; `:430-441` captures/checks the request deadline before H. The omission predates this delta; the new cap check at `:225` correctly closes rollback/elapsed-time expiry but does not add the absolute request comparison.

**Exact schedule:** real `prepared_at(root)` store and registry; update the test-owned durable `correction_jobs.deadline_at` to `now + 0.02 seconds`; freeze monotonic time at 100.0. Wrap the real `AutoReferenceUse.require_current()`: execute the original validator first; only when called by `hand_off`, move the injected registry aware clock to `now + 0.03 seconds`. Lease and rights expiry remain later. Dispatch a `ReferenceWireValue(first_image(prepared), "bytes")` to an append-only sync or async transport double.

**Observed:** dispatch returns and invokes transport once. The assertions expecting `AutoReferenceRevokedError` fail with `DID NOT RAISE`, for both helpers on both revisions. **Expected:** when treating the job's aware `deadline_at` as an absolute deadline (as `retry_delays` already does), H must refuse after that deadline even though monotonic elapsed time has not yet reached its captured cap. No bytes should reach the transport.

**Full path/root cause:** `_Release.retry_delays` captures the earlier request/lease aware deadline and a monotonic cap; its aware check happens before opening B. `hand_off` runs the durable validator, which does not enforce the ordinary job request deadline. After the forward jump, `_check_release` checks the later lease deadline plus the still-unexpired monotonic cap, finds live local authority, and sets `handed=True`. Reservation rollback completes, then the release helper invokes once. Rights/lease authority itself remains valid; this is a request-budget violation, not evidence of release after rights revocation.

**Minimal separate fix:** retain the bound aware request deadline on the release and compare it in the final local gate, before the last local allowlist; keep the existing monotonic cap and callback/coercion ordering. Add both helper regressions plus request-versus-lease controls. Do not turn 176a into socket-time authorization. If PM instead intends a purely elapsed request budget after capture, explicitly document that different clock contract.

**Sibling sweep:** rollback and exact monotonic request/lease boundaries pass (12 independent cases plus the tracked two); forward lease expiry refuses (2); forward request-only expiry fails (2 candidate and 2 base). Reproduction source and traces are in the small receipts listed below.

### N1 — P3: handoff policy wording is stale

Attempt 9's `Configuration audit`, checks and handoff still describe the retry policy as pending PM/user review. The current assignment explicitly supplies approved decision 178b. PM should correct those statements during acceptance documentation; no new policy approval or implementation attempt is required. Public unknown-outcome/retry guidance consolidation is likewise due at acceptance under decision 113. The task-local phase table accurately distinguishes unknown, absent and known D.

Known release limitations remain separate: SQLite 3.49.1 is not fixed-runtime durability qualification; Linux/CI and power-loss evidence remain unavailable here. The existing API 408 can occur while a non-abandonable purge continues, so it is not a not-committed assertion. These are not claimed fixed by this delta.

## Marker durability and authorization sweep

| Derivation/caller | Audit result |
|---|---|
| `_mark_auto_reference_purge`, initial/reconciliation reads (`correction_jobs.py:2095-2135`) | Both durability assignments use exact requested-reason membership. Partial-read observations use only validated reasons. No `bool(started or completed)` durability assignment remains. Same-reason success is nonwriting. |
| `_auto_reference_purge_reasons` (`:1734-1757`) | Artifact integrity, job, reason and media type precede recording a reason. Later ordinary read/parse failures carry a frozen set of already validated reasons. Failed payload fields never enter evidence; process interrupts are not converted by `Exception`. |
| Public and U-owning locked entry (`:1957-2009`), drain wrapper, API | Before a validated D: unknown stays unknown, observed absence stays absent. After the public helper establishes D, the outer drain wrapper converts a failing second helper/read/U/cleanup into incomplete. Direct locked entry preserves its own known/unknown classifier. ASGI mapping remains 409 absent, 409 incomplete, 503 unknown. |
| Aggregate state / targets / common drain (`:1723`, `:1759`, `:2011`) | These answer aggregate deletion questions, not whether THIS notice committed. Another rights completion can certify that the same closed set is already drained, only after the requested marker helper establishes its own D. job_ended preserves derived outputs; pending rights drains never downgrade to image-only cleanup. |
| `_auto_reference_purge_marked` and its SQL callers | Any-marker existence intentionally denies late images, derived outputs and result publication. It is a conservative refusal predicate, not a successful-revocation classifier. |
| Artifact reads, grant validators, retention/revocation/job-end callers | Malformed/missing/unreadable state refuses use. Retention follows durable outstanding rights reasons once storage is readable; real recovery unlinks derived bytes. Unknown does not assert a missing marker or successful deletion. |
| Release helpers and all affected consumer routes | U -> B -> fresh durable validation -> L -> clock/coercion -> final local allowlist -> one H; rollback before invocation. No SQL/provider call added under L. BUSY retries happen outside B/L and cannot reuse successful H. Both helpers share the new cap. |

## Configuration audit

No new setting, default, profile or endpoint is introduced. Existing production retry fields remain explicit and factory-wired (`correction_runtime.py:1522-1523`). Each changed behavior/value is classified below; model/resource/inference/directory categories are inventoried as unchanged.

| Value/behavior | Configuration path / source | Validation | Example/profile | Executed override/failure evidence | Literal class |
|---|---|---|---|---|---|
| Retry count and inert JSON omission | `correction.store.handoff_max_attempts`, CorrectionStoreSettings/Limits | Required strict int 1..100; existing default only on injectable store limits | All ten unchanged profiles: 3 | A9 profile 7 override; fix1 four-attempt observation/factory 7 and invalid-value tests | configurable |
| Retry backoff and inert JSON omission | `correction.store.handoff_retry_backoff_seconds` | Required finite StrictFloat, >0..60 | Same profiles: 0.05 | A9 0.123 override; fix1 0.012 observed/factory 0.123; zero/NaN/inf failures | configurable |
| Feature absent/off/auto | `correction.references.mode`, optional references block | Existing mode schema and auto prerequisites | Nine loadable profiles; pre-existing refusing SGLang example unchanged | A9 nine-profile mode matrix; unchanged off golden module | configurable |
| Serializer mode and serialized key names | `config.py:4809-4819`; `wrap`, `json`, `store`, retry key strings and None pop sentinel | Wrap handler; dict guards for shaped dumps; Python fields preserved | Parent CorrectionSettings controls JSON projection | A9 on/off JSON comparisons and required-field Python reconstruction | protocol-bound |
| Request and lease bound deadlines | Job `deadline_at`; existing reference TTL and expiry margin | Monotonic earlier-bound cap at final H; existing aware lease guard | Existing validated profiles | Tracked 20 ms validation expiry; independent request/lease before/equal/after boundaries; forward lease control; R1 is separate unchanged omission | configurable |
| Monotonic sampling/coercion and last local check | `auto_reference_access.py:222-230` | Sample and bool coercion before local recheck under B/L | Shared sync/async release path | A9 reentrant sample/comparison controls; A8 callback matrix; M2 killed | safety-bound |
| Exact-reason D / same-reason idempotence | Existing purge protocol, `correction_jobs.py:2090-2135` | Validated requested reason only, both observations | Public/locked/API | A9 unrelated-reason/partial matrix; I/O-failure sibling; M1 killed | safety-bound |
| Partial evidence, false/inspected sentinels, immutable observed set | Internal marker observation lifecycle | Only prior validated reasons; no absence inference on read failure | Both store entry points | Twelve tracked partial-order cases; 12 independent partial unrelated/completed cases; later-read tests | safety-bound |
| Unknown/absent/incomplete reason and error strings | Existing store/API protocol | Distinct typed errors, 409/503 mapping | Shared store/API | Initial/missing/malformed and reconciliation matrices; six publication-unknown/retry siblings | protocol-bound |
| BUSY-only retry and one invocation owner | Existing bounded policy / H contract | Only `AutoReferenceHandoffBusyError` catches; no generic refusal retry | Both helpers | Exact reservation-count tracked tests; M3 killed in both helpers | safety-bound |
| Ordinary writer timeout | `correction.store.busy_timeout_ms`, unchanged | Existing bounds; private B remains zero-wait | Existing profiles | Peer phase tests use 20 ms override; storage/store tests | configurable |
| Model family/variant/task/format; providers/paths/endpoints | Existing schemas, unchanged | No selection or protocol change | Existing profiles | Source/diff audit; no live claim | configurable |
| Device topology/dtype/RAM/VRAM; workers/concurrency/batch | Existing schemas, unchanged | No residency/resource change | Existing profiles | Source/diff audit; CPU peer and concurrency tests only | configurable |
| Geometry/steps/guidance/strength/seed; provider retries/budgets | Existing schemas, unchanged | No inference or quality policy change | Existing profiles | Source/diff audit; fix1 pre-H zero-cost Gemini ledger/double cases | configurable |
| Cache/temp/output; retention/lifecycle | Existing contained settings, unchanged | No production directory or lifecycle default added | Existing profiles | Artifact/recovery/store tests; owned fixture/cache relocation | configurable |
| Synthetic bytes, clock values, faults, parameter matrices and hang guards | Reviewer/author tests only | Causal peer acknowledgements; no inference/performance claim | None | Selected tests and recorded probes | test-only |

No unclassified delta literal or hidden material default identified. No new artifact-bound literal. N1 is documentation, not an unapproved runtime configuration. The unchanged SGLang profile's existing validation refusal is not a regression.

## Evidence and digest impact

The unchanged `test_auto_reference_off_golden.py` passed, including all nine profile digest pins. Auto-mode retry fields remain serialized and bound; overriding them changes identity. Python dumps remain startup reconstruction data; off-mode JSON is the evidence projection and intentionally omits inert fields. The author recorded nine baseline/current auto JSON dump equalities in `.tmp/a9/digests-base.json`, `digests-head.json` and `digests.json`; source manifest verified and A9 mode/override tests independently passed. No on-mode runtime-config invalidation is added by A9 itself. Earlier active-profile addition of retry fields still requires its recorded requalification.

Source-bound evidence that includes these runtime modules becomes stale under its normal hash scopes. `test_evidence_hash_scopes.py` passed; nothing here rebinds historical authorization, source evidence or live qualification. No change to model identity, reference ordering, immutable artifact bytes or digest algorithms.

## Commands, results and receipts

Aliases: `W=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3`, `S=W/.tmp/review-a9-sol`, `R=W/.tmp/review-a9-sol-receipts`, `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Every test invocation used `P -s -B S/runner.py`, setting `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH` plus matching `-o pythonpath`, `TEMP=TMP=S/env`, S-local pytest/Hypothesis caches and `CUDA_VISIBLE_DEVICES=-1`. Source was W/src, or the exact contained base/mutant src for that run. Controller and every pytest worker assert package origin and flags; real peers independently assert both. The early fixture hook relocated `project_tmp` to `<basetemp>/projectN/.tmp/tests/owned`, so no reviewer fixture escaped S. At most two workers; baseline/mutations sequential with `-n 0`. No install.

```powershell
& P -s -B S/runner.py -q -n 2 --basetemp=S/pytest-main --junitxml=S/main.xml `
  tests/unit/test_auto_reference_a9.py tests/unit/test_auto_reference_a8.py `
  tests/unit/test_auto_reference_a8_fix1.py tests/unit/test_auto_reference_a8_regressions.py `
  tests/unit/test_auto_reference_a8_storage.py tests/unit/test_auto_reference_off_golden.py `
  tests/unit/test_auto_reference_release_gate.py tests/unit/test_auto_reference_artifacts.py `
  tests/unit/test_correction_jobs.py tests/unit/test_evidence_hash_scopes.py
```

| Check | Actual result | Class / receipt |
|---|---|---|
| Main command above | **333 passed, 2 skipped**, 257.08 s | Windows CPU unit / mock_contract / real spawned store; `R/main.log`, `main.xml` |
| `-q -n 2 --basetemp=S/pytest-probes --junitxml=S/probes.xml S/test_review_probes.py` | **33 passed, 2 failed**, 34.72 s; both failures are R1 | Independent CPU/peer/clock probes; `R/probes.log`, `probes.xml`, `probes-source.txt` |
| `REVIEW_SOURCE=S/base/src`; `-q -n 0 --basetemp=S/pytest-base --junitxml=S/base.xml S/test_review_probes.py::test_forward_wall_request_jump_at_h` | **2 failed**, same R1 behavior on f4864d3, 10.92 s | Source-isolated base control; `git archive --format=zip f4864d3 src/image_correction` extracted only beneath S; `R/base.log`, `base.xml` |
| `-q -n 0 --basetemp=S/pytest-forward-lease --junitxml=S/forward-lease.xml S/test_review_probes.py::test_forward_wall_lease_jump_at_h_refuses` | **2 passed**, 7.47 s | Newly added sibling, no unchanged-test replay; `R/forward-lease.log`, XML |
| `P -s -B S/mutants.py` | **3/3 killed**; five intended behavioral failures, no collection/setup errors | Focused source-isolated runs; `R/mutants.json`, per-mutant logs/XML |
| Canonical interpreter/pip/origin; author seven-file manifest | Passed | Tool output; Python 3.12.10, pip 25.0.1 in canonical venv, user site disabled |
| `git diff --check f4864d3..91f1b88`; `git diff --quiet`; HEAD/branch; AGENTS/CLAUDE hashes | Passed; existing tracked content unchanged by this reviewer | Read-only Git/source checks; final report is sole reviewer-added task file |

Counts are per-run, not an additive full-suite claim. Main skips are native Linux fork inheritance and unavailable directory links. The former round-2 blockers are now tracked tests and ran in the main selection; old identical scratch probes were not redundantly rerun. Two preparatory guard errors (UTF-8 BOM in the author manifest; the archive's ancestor `src/` directory entry) were corrected before baseline/mutation execution; neither is product evidence or a mutant kill.

Final Git observation: another actor advanced HEAD to **74f6033bbf803e0bcca27cac2d6e22845f554266**, adding only `tasks/R3_A3_A9_REVIEW_CLAUDE.md`. Its contents were not read or incorporated; only the Git title/file inventory was observed at final verification. All seven candidate source/test hashes were rechecked and still match 91f1b88. This reviewer made no commit or push; this report remains the sole untracked addition from this review.

| Mutant | Deliberate defect | Focused test / wrong result | Outcome |
|---|---|---|---|
| M1-reason | Both exact-reason assignments replaced with any-marker truth | A9 `[job_ended-public]`: incomplete asserted for an unwritten requested marker, instead of not_committed | Killed, 1 failed, 8.50 s |
| M2-cap | Final `_check_release` called without captured cap | A9 slow-validation expiry, sync and async: transport succeeds after cap | Killed, 2 failed, 11.04 s |
| M3-refusal | Both BUSY catches replaced with catch-any-revoked | A9 non-BUSY cases: generic refusal retried/relabelled `handoff_busy` | Killed, 2 failed, 10.79 s |

## Coverage, including dimensions without findings

| Dimension | Coverage / result |
|---|---|
| Research gate | Required tables present; reused versioned primary-source evidence; candidate facts source/experiment verified. No finding. |
| Correctness and failure phases | Public/locked/API, first/second/partial/reconcile reads, wrong reasons, capacity/pre-D/post-D publication/cleanup and interrupts. All assigned defects fixed. |
| Edge cases | Missing and hash-valid malformed payloads, partial-order evidence, unknown with/without COMMIT then retry, exact deadline equality, both clock directions and helpers. R1 unchanged residual. |
| Authorization and concurrency | Real spawned SQLite B/D/H schedules, canceled/local scope and group predicates, process/storage identity, writer exclusion, one invocation and BUSY-only retry. No delta authorization finding. |
| Evidence and digest | Immutable metadata retained, actual outputs deleted, nine unchanged off pins, active override identity, evidence-scope tests. No delta finding. |
| Configuration and literal inventory | Row-by-row audit above; settings/factory/profiles read; non-default and invalid controls executed. No new ignored field/default/literal. |
| Lifecycle and cleanup | Release buffers cleared, peer context managers terminate/join, backing/cancel tests pass, no provider/server started. Reviewer process ownership query found zero remaining reviewer processes. Scratch removal denied below. |
| Tests and regression quality | All permitted modules executed once; three meaningful mutants killed; exact counts/errors preserved. No delta test gap in the merged list. |
| Documentation | Task-local phase table agrees with implementation; lean public-doc consolidation deferred to acceptance. N1 stale approval wording only. |
| Security/secrets/platform boundaries | No secrets, network, providers, models, downloads or GPU work. CPU doubles labeled. Native Windows only; Linux/fixed-SQLite qualification remains separate. |

## Cleanup and not_run

All reviewer commands completed; spawned peer contexts asserted process exit and joined reader threads. A read-only ownership query found **zero processes referencing review-a9-sol**. Other tasks/processes were not stopped or modified. No server was started.

Before deletion, a contained non-link traversal verified S's resolved absolute workspace containment, **zero reparse points** and **zero protected secret directories**, measuring **90,331,497 logical bytes (86.2 MiB), 4,093 files** before the small measurement receipt. Small cited receipts were copied to R: **124,794 bytes, 17 files**. No shared scratch, author scratch or concurrent reviewer tree was selected.

**Automatic approval review rejected** the single guarded native PowerShell `Remove-Item -LiteralPath <exact S> -Recurse -Force` request with **`blocked by policy`**, before execution. No deletion or alternative mechanism was attempted; **zero bytes reclaimed**. S remains for an authorized operator; `R/cleanup-measure.json` records the verified extent. This operational residual is not a runtime delta defect.

**not_run:** full repository suite; unauthorized additional modules; Linux/Ubuntu CI/native fork; unavailable link test; fixed-SQLite release qualification; power-loss and unsupported-filesystem durability; GPU/model/provider/network/cloud/live inference; visual quality/performance/fairness; ignored live-profile requalification; lint/mypy (author source-hash evidence reused, no new suspicion); redundant old probes now represented by tracked tests; unchanged historical mutants and the author's other three A9 mutants; independent Attempt 9 Claude results; commit/push. No `.secrets/` file was opened, searched, copied, hashed or staged.

## Handoff

- **Current status:** REVIEWING. **PASS for f4864d3..91f1b88**, no blocking delta finding. R1 is an unchanged P2 separate-task residual; N1 is acceptance documentation. Not release-qualified.
- **What was already done:** all four merged items dispositioned; allowed selection 333 passed/2 skipped; independent siblings 33 passed/2 R1 failures and forward-lease 2 passed; R1 confirmed on base; three mutants killed; seven author hashes verified; configuration/durability/digest/lifecycle sweeps complete; report and small receipts written; guarded cleanup denied.
- **What the next agent must do:** PM merge the independent reviews, record R1 without charging Attempt 9, correct policy-pending wording to approved 178b, consolidate public retry/unknown guidance at acceptance, and carry Linux/fixed-SQLite qualification separately. Remove owned S when policy permits; retain only needed small receipts. PM owns integration/publication.
- **What must not be repeated:** counting unrelated markers as this D; inferring absence from an unreadable inspection; discarding validated partial D; generic-refusal retry; extending the captured cap under wall rollback; off-golden re-pins; treating unchanged P2 R1 as a delta blocker; reopening approval for 178b; changing 176a to socket-time authority; broad suite/historical-mutant replays; treating harness errors as findings; deleting shared scratch by age; accessing secrets or committing/pushing this review.
