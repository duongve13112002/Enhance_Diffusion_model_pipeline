> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1, attempt 2: Sol review, round 1

**VERDICT: FAIL.** One reproduced P1: concurrent local revocation can finish during the route's final check and the SDK is still invoked. The original event-loop worker-hop schedules are fixed; absence of an asyncio yield does not serialize another thread's revocation.

Candidate `b4351d3b7d3df5fab539920eee9644b41671b085`, delta `d9deac7..b4351d3`, branch `r3-sqlite-driver-20261008`. Fresh independent Codex reviewer; user assignment GPT-6.1 Sol, high effort. No delegation or consultation with the concurrent attempt-2 Opus reviewer. Read both prior round-2 reports. All 17 author-frozen file hashes match [freeze.json](../.tmp/review-sqlite-a2-sol/freeze.json). No existing tracked file changed; no commit/push.

## Per-invariant disposition

| Invariant / prior item | Disposition | Evidence |
|---|---|---|
| 1: durable reads before final admission, off-loop | **PASS for changed paths** | Route preparation and reference witness are owned worker work. Final coordinator signal reads events only. Native diagnostic lock/heartbeat tests and both smoke off-loop inventories pass; no restored SOL-1 SQLite read found. |
| 1: final loop check immediately before SDK, no asyncio gap | **PASS for same-loop scheduling; FAIL for concurrent revocation (F1)** | Editor lines 343-356 finish preparation, inspect pending cancellation, call the synchronous guard, recheck cancellation, then enter SDK directly. Route token lock is released before its remaining controls and SDK entry. A different thread can complete revocation in this interval. |
| Original revocation, cancel-flag, deadline schedules | **Fixed** | Four real-route resume-gap modes, direct adapter modes and twelve randomized queue interleavings pass in the scoped suite. Independent equality probes refuse at exactly the candidate and support deadlines. |
| Cancellation / operation token | **PASS within tested admission boundary** | Pending Task.cancel with/without callback, cancellation during preparation, missing final signal, forged/cross-registry/wrong-authority/reused token, and revoked/expired tokens before admission refuse. SDK-entry cancellation is already after admission; owned settlement/clients still drain. |
| 2: whole-string risk-reason allowlist | **PASS** | Hypothesis `explore` suite; independent mixed-code-point oracle; controls, bidi, format, combining, surrogate, private/filler/separator forms; !, 1024/1025 and space/control boundaries. Config and evidence preserve accepted text verbatim. |
| 3: attribute import rule plus new forms | **PASS** | All fourteen tracked forms, literal-name aliases, keyword names, scripts scan and chokepoint tests pass. Computed arbitrary module names remain outside this static inventory, as documented. |
| 4: health/docs wording | **PASS** | Architecture/deployment describe setup refusal before app construction and conditional defensive 503. Note/index correctly separate Windows CPU/source evidence from pending review/live/platform gates. Dispatch claim needs F1 closure. |

## F1 — P1 — revocation and transport release are not serialized across threads

- **Class:** final authorization TOCTOU / incomplete revocation-release synchronization.
- **Locations:** `src/image_correction/reviewed_authorizations.py:637-648` (consume/check under lock, then release); `:623-627` (revocation uses that lock independently); `src/image_correction/gemini_correction_route.py:357-366` (post-admission controls); `src/image_correction/gemini_editor.py:350-356` (guard returns, pending-cancel check, SDK entry).
- **Full path:** the owned preparation worker mints an exact token; loop guard calls `admit_destination_dispatch`, which removes the token and sees no revocation; its mutex is released on return. Before the guard finishes cancellation/deadline checks, another thread calls `revoke_destination_dispatch` for the same authorization, adds the ID under the mutex and returns. Neither the rest of the route guard nor the adapter consults revocation again. The adapter invokes `client.aio.interactions.create`.
- **Steps:** run [test_review_probes.py](../.tmp/review-sqlite-a2-sol/test_review_probes.py), selection `-k thread_preemption`, using the environment/command below. The full route uses the tracked composition/assets harness, real editor and native ledger, labelled SDK double, and a real registry/token from the persisted-review fixture. The harness delegates token preparation/admission to that registry. A trace barrier pauses the actual `validate_dispatch` at **production line 359**, after admission returns; a separate thread completes real registry revocation; the barrier resumes. The normal cancellation callback is unchanged. No production function or source byte is mutated.
- **Observed:** `Production preemption line: [359]`; `REAL ROUTE ['admit', 'revocation-during-final', 'dispatch-invalid']`; **one SDK invocation**, result `completed`. Revocation has returned before invocation. [trace.txt](../.tmp/review-sqlite-a2-sol/trace.txt). Separate full-route signal-barrier and direct-adapter probes produce the same ordering, [probes-final.txt](../.tmp/review-sqlite-a2-sol/probes-final.txt).
- **Expected:** a revocation completing while final validation is still running must refuse that unreleased dispatch. The prior F1 contract specifically includes live revocation at the handoff; local thread safety is relevant because the API uses a threading mutex and imposes no loop/thread restriction. SDK invocation is the reviewed boundary; this probe makes no real network or paid-call claim.
- **Why it matters:** a revoked destination can still receive the candidate's source/reference request through paid cloud transport. Removing the worker hop closes same-loop interleavings, but Python thread preemption does not require an asyncio await or callback scheduling point.
- **Status:** **reproduced**, deterministic CPU/native/mock boundary evidence. The trace barrier forces a legal thread schedule; it does not introduce new production callback behavior.
- **Sibling sweep:** same-thread invalidation inside final callback and another-thread invalidation after consumption both precede SDK entry; a queued same-loop revocation remains after SDK entry (correct control). Revocation during off-loop durable preparation refuses; pre-admission revocation and expiry equality refuse; token identity/reuse and cancellation checks remain effective. Candidate/support deadline equality refuses. No second blocking class found.
- **Minimal fix:** serialize acknowledged local revocation with dispatch start through a common release owner/protocol, rather than releasing the registry mutex after a check-only token consumption. Loop-confined revocation with acknowledged ordering is another option only if every owning route/loop is covered. Preserve off-loop SQLite preparation and avoid holding a thread mutex across asynchronous network I/O. Track the real-registry production-line preemption schedule as a refusal regression. Another unlocked read alone leaves the same class.

## Research and configuration audit

Research gate checked before probes: attempt-2 brief has required questions, Configuration impact and Research evidence. Reused existing part-1 research; network research is outside this assignment.

| Source/version | Read | Finding | Evidence class |
|---|---|---|---|
| Attempt-2 task, note, prior Sol/Claude round-2 reports, author M2/M3/M5 logs | Raw | Intended invariants, old schedules, retained residuals; author mutants have substantive assertion failures | recorded evidence / source-verified |
| CPython 3.12.10 `asyncio.to_thread`, `wait_for`; project resources.py at candidate | Raw local source | Worker helper uses executor and owned drain; positive-timeout wait_for directly awaits its coroutine in this version | source-verified |
| google-genai 2.23.0 `AsyncGeminiNextGenInteractions.create`; installed API regression | Raw installed source/signature | Adapter enters the pinned SDK coroutine directly; SDK internals have their own awaits. No wire-level atomicity inferred | source-verified |
| Pydantic 2.13.5 StringConstraints and WeakKeyDictionary source in author local API report; changed config/registry | Raw | Field-local whitespace preservation; exact, weak, non-serializable token ownership | source-verified / reused recorded evidence |
| Real registry/editor/route probes | Executed | Mutex protects token check, not check-through-SDK release | experiment |

No configuration values changed by this review. Checked each changed audit row against source, profiles and tests; no new hidden deployment default or ignored field found.

| Operational value / configuration path | Validation | Example/profile | Override or failure evidence | Literal class / disposition |
|---|---|---|---|---|
| `knowledge.store.sqlite_accepted_risk` | Shared whole-string policy | Existing knowledge/dev/H200 profiles, null unchanged | mixed property, profile override, both-driver health/evidence serialization | configurable; pass |
| `requirement_planner.sqlite_accepted_risk` | Same shared policy and evidence binding | Existing planner profiles | mixed property, tracked policy override, smoke/reference tests | configurable; pass |
| `vlm_diagnostic.sqlite_accepted_risk` | Same policy | Existing diagnostic profile | config/diagnostic tests, mixed property | configurable; pass |
| `correction.store.sqlite_accepted_risk` | Shared schema; runtime migration remains part 2 | Existing correction profiles | profile/config tests, mixed property | configurable; schema pass |
| `SqliteSettings.sqlite_accepted_risk`, `SqliteRuntimeIdentity.accepted_risk` exact text | strip_whitespace=False; policy validated | Existing config/evidence schemas | spaces preserved, edge controls refused, both drivers | protocol-bound; pass |
| Reason alphabet / non-space requirement / 1024 bound | Every character U+0020..007E; bounded nonblank text | sqlite-driver note | explore oracle, mixed cases, !, 1024/1025 | safety-bound alphabet/minimum; protocol-bound bound; pass |
| Candidate `deadline_monotonic` | >= before/after admission | Existing candidate_policy timeout profiles | resume-gap deadline, independent exact equality | configurable; pass |
| `support_deadline_monotonic` | >= before/after admission | Existing support timeout profiles | support-gap, independent equality | configurable; pass |
| `dispatch_cancel_requested`, missing signal | In-memory coordinator events; None refuses | Internal contract, no operator default | store-forbidden signal test; missing signal; cancel schedules | safety-bound; pass |
| Pending task cancellation / owned operation | Task.cancelling checks; owned drains | Existing lifecycle | both pending-cancel cases, preparation cancellation, SDK-entry probe | safety-bound; pass at tested boundary |
| Exact token identity / config binding / single use | Exact registry, same authorization object; consumed once | Immutable reviewed authorization contract | forged, wrong-registry, wrong-object, reused; weak retention | safety-bound; pass |
| Destination expiry / revocation | Live registry state under mutex | Existing destination expiry; local revocation API | pre-admission/equality refuse; concurrent completed revocation sends | safety-bound; **F1** |
| Blocking preparation / witness lifecycle | Owned off-loop worker | Existing ledger/witness policy/paths | preparation failure/drain; reference/smoke off-loop tests | safety-bound; pass |
| Concurrency / retries / request timeout | Existing validated settings; hooks repeated on safe retries | Existing Gemini profiles | overlap/retry/timeout tests; re-admission refuses retry | configurable; unchanged/pass |
| Refusal labels / SDK parameters / import names | Existing result/API/static contracts | Existing schemas/reports | installed API, failure mapping, fourteen import forms | protocol-bound; pass |
| Synthetic images, clocks, seeded schedules, barrier hang guards | Tests only | Labelled doubles and reviewer scratch | tracked and independent probes | test-only |

Model family/variant/task/format, provider/endpoints/artifacts, devices/dtype/RAM/VRAM, worker/batch limits, geometry/steps/guidance/strength/seed, deployment retries, cache/temp/output settings, driver/minimum selections and manifests are unchanged. Public accepted-risk text remains bounded and printable; no credential content inspected.

## Call-site and dimension coverage

| Path / dimension | Checked / outcome |
|---|---|
| Editor → Interactions create (`gemini_editor.py:356`) | Preparation await ends before guard; final Task.cancelling check; no application await/thread hop/lock acquisition between guard return and SDK. F1 is concurrent state mutation before return, not another loop hop. |
| Correction route / registry | Durable assets/destination checks off-loop; final mutex is in-memory only, but ends too early for cross-thread release. Exact token/expiry/retry/error paths inspected/tested. **F1**. |
| Coordinator | New final signal reads only cancellation/deadline events. Existing unrelated coordinator store calls remain synchronous and outside this delta's provenance/final-dispatch repair; no general coordinator-I/O migration claimed. |
| Gemini smoke and `_TrackingInteractions.create` (`gemini_smoke.py:314`) | Both producers reach the editor gate; wrapper records start time then directly awaits SDK; identity reads are post-call provenance, off-loop. Cancellation and overlap/accounting tests pass. |
| Reference smoke (`gemini_reference_smoke.py:1781`) | Witness moved to preparation worker, not final guard; binding/open/row/identity reads off-loop. Editor provides final pending-cancel check. Paid cancellation evidence tests pass. |
| Diagnostic (`vlm_diagnostic.py:1284`) | Existing GenerateContent route uses reserve/claim then positive-timeout wait_for; post-settlement `_request_settings` is off-loop. No reviewed-destination token hook here. Native lock heartbeat and cancellation tests pass; retained N4 paid evidence-loss residual unchanged. |
| Planner / protocol probe siblings | Source sweep of flash-lite planner, minimal and multimodal GenerateContent entry points: no use of changed callback/token API. These retain their existing budget/deadline contracts; the correction-route revocation guarantee is not claimed for them. No changed-line regression found. |
| Correctness / failure paths | Scoped unit, native engine, refusal/retry/cancellation/preparation/settlement tests; **pass except F1**. |
| Authorization / security / storage | F1 proven; source/policy/capability preparation checks retained, no new secret/path/SQL defect found. Native SQLite origin and closure tests pass. |
| Evidence binding / hash scopes | Complete runtime identity, exact risk serialization, producer refusals and hash-scope suite pass. Synthetic cloud-shaped reports remain doubles. No live evidence rebound. |
| Lifecycle / concurrency / cleanup | Preparation drains, token weak cleanup/reuse refusal, overlapping calls, settlement and client cleanup pass. Reviewer revocation threads join; fake clients close; no service started. |
| Configuration / parsing / literals | Row audit above; explore properties pass. No new setting/default omission. |
| Platform / APIs | Verified canonical Windows environment, source origins (also spawned driver workers), pinned SDK regression. Linux/live/CI not_run. |
| Docs / tests / scope | Health wording and note/index accurate apart from unresolved dispatch guarantee. Frozen author manifest matches. No tracked implementation edit or publication. |

## Commands and results

Canonical executable: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; **CPython 3.12.10 / pip 25.0.1**. All tests: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src`; `TEMP`/`TMP=.tmp/review-sqlite-a2-sol/temp`; Hypothesis home under that review root; `-p no:cacheprovider`, at most `-n 2`. Import origin asserted before main and in reviewer probes. Existing fixture-owned project_tmp scopes use their own teardown. No installs/network/provider/GPU/model calls.

Main command: `python -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<absolute worktree src> --hypothesis-profile=explore --basetemp=.tmp/review-sqlite-a2-sol/pytest` followed by:

```text
tests/unit/test_sqlite_driver.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_correction_route.py tests/unit/test_candidate_coordinator.py tests/unit/test_reviewed_authorizations.py tests/unit/test_gemini_smoke.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_reference_cancellation.py tests/unit/test_vlm_diagnostic.py tests/unit/test_reference_retrieval.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py tests/unit/test_evidence_hash_scopes.py
```

Reviewer command: `python -m pytest -q -s -p tests.conftest -p no:cacheprovider -o pythonpath=<same source> --basetemp=.tmp/review-sqlite-a2-sol/<run> .tmp/review-sqlite-a2-sol/test_review_probes.py`, with the selections below. Observation probes assert the witnessed wrong result; their passing count does not mean F1 passes acceptance.

| Run / basetemp / selection | Actual result / report |
|---|---|
| Main / pytest | **1566 passed, 18 skipped**, 225.22 s; [tests.txt](../.tmp/review-sqlite-a2-sol/tests.txt). All skips are profiles without an editor. One inherited AnyIO deprecation warning. |
| First two probe collections / probe-temp, probe-temp-fixed | Collection failed: helper imports need tests/unit on sys.path; first repair used the wrong parent directory. Corrected reviewer harness only; no product finding inferred. probes.txt / probes-fixed.txt. |
| Corrected probes / probe-temp-final / all then-defined cases | **7 passed**, 2.77 s; [probes-final.txt](../.tmp/review-sqlite-a2-sol/probes-final.txt). Revocation schedules, queued-loop control, expiry equality, SDK-entry cancellation, full route. |
| Deadline equality / equality-temp / `-k deadline_equality` | **2 passed**, 2.48 s; [equality.txt](../.tmp/review-sqlite-a2-sol/equality.txt). |
| Production-line thread preemption / trace-temp / `-k thread_preemption` | **1 passed**, 2.48 s; [trace.txt](../.tmp/review-sqlite-a2-sol/trace.txt). F1 reproduced without changed cancellation callback. |
| Mutations | **0 new mutants** (optional maximum 3). Sampled author M2/M3/M5 raw failures: pending-cancel mutant makes a provider-double call (2 failures); any-character mutant accepts forbidden reasons (18); missing revocation check fails DID NOT RAISE (1). No redundant replay of unchanged mutants. |
| Static/Git | 17 frozen hashes match; `git diff --check` clean; tracked diff empty. An external documentation-only commit advanced HEAD to `a8884fb` during report writing, adding only the Claude attempt-2 report; `git diff --quiet b4351d3..HEAD -- src tests` exits 0. Tested runtime/test bytes are unchanged. This reviewer made no commit. No lint/type suspicion warranting repeated author static checks. |

## not_run, cleanup and handoff

- **not_run:** full suite (worktree restriction); Linux/hosted CI; dependency/wheel install/download; GPU/model/cloud/provider/network/live quality/performance; correction-job part 2/A3 all-writer qualification; unchanged author mutants and broad Ruff/mypy/Flake8 (no concrete suspicion). Unchanged planner/protocol sibling tests were source-swept, not added to the requested module selection. SDK-entry observations do not qualify real wire timing.
- **Cleanup:** deleted **173,987,048 bytes (165.93 MiB), 16,111 files** from owned disposable test/temp/cache trees; no errors. Retained small cited reports/probe source plus **636 protected entries** (ledgers/databases, evidence/link/private-root entries), without following links or entering private roots. [cleanup.json](../.tmp/review-sqlite-a2-sol/cleanup.json). Protected evidence was not deleted. No service remains; all reviewer threads/tasks finished.
- **Current status:** REVIEWING / **FAIL**, round 1 of attempt-2 chain. F1 is a wrong-authorization release and cannot be accepted as a fail-closed residual.
- **What was already done:** one-pass delta/caller/research/configuration review, requested scoped explore suite, old schedules, equality and concurrent-release probes, author mutant sampling, freeze verification and permitted cleanup. Only this new report is added.
- **What the next agent must do:** PM deduplicates with the independent attempt-2 Opus review, triages F1 and returns the entire proven class for one fix. Preserve confirmed preparation/Unicode/linter/docs fixes. One delta re-review round remains in this chain; retain part-2/platform/wheel/CI release gates and N4/N5 residuals.
- **What must not be repeated:** broad identical-byte testing, superseded schedule scripts or unchanged mutant replay; installs/network/provider/GPU/model calls; secrets access; runtime/PM-owned/profile edits; protected evidence cleanup; commit/push; treating passing observation probes as authorization or live qualification.
