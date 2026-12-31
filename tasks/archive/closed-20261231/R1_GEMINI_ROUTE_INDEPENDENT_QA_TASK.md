> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini Evaluation Route: Independent QA

> [!IMPORTANT]
> Read-only QA starts only after the Gemini implementation owner hands off its final diff and configuration audit. A dummy paid-transport test is contract evidence, not a cloud-live or C06 quality pass.

## Task brief

- **Task name:** R1-Gemini-Route independent cloud/ledger review.
- **Responsible role:** Independent QA / AI Engineer; not the implementation owner.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol.
- **Reasoning effort and reason:** High; paid-call accounting, rights, durable replay and cross-thread cancellation have safety and cost consequences.
- **Objective:** Find concrete P0-P2 defects in the distinct evaluation-only Gemini durable candidate route before any real paid image call.
- **Current status:** Independent CPU/code QA recheck completed after `R1_GEMINI_QA_FIX_TASK.md`: the three earlier findings are closed at the CPU contract/source level. Integrated CI and real cloud qualification remain open. Private FLUX HTTP admission is a separate finding.
- **What was already done:** A real Gemini adapter and shared SQLite call ledger existed before this slice. The prior C06 Gemini raw candidate failed source canvas; image-call usage remains 4/5. The owner is integrating a durable candidate executor without a real provider call.
- **Scope and affected files:** Read the owner's brief, final diff, `gemini_editor.py`, `gemini_call_ledger.py`, `gemini_correction_route.py`, `correction_production.py`, `candidate_coordinator.py`, reviewed authorization/rights, technical verifier, profile, tests and row-by-row audit. Run focused CPU tests only where needed to reproduce a finding. Do not edit runtime/configuration files.
- **Expected output:** Prioritized reproducible P0-P2 findings or an explicit bounded no-finding report; call out any unsupported/unrun cloud-live, naturalness or canvas claim separately. Return the four-part handoff.
- **Acceptance criteria:** Verify reviewed job/service/capability/config/source/support/bundle/asset hashes and cloud-transfer rights before ledger reserve and credential load; no cloud route under automatic production review; stable job/route/ordinal logical ID across retry/restart/concurrent submission; one claimed paid attempt remains charged on timeout/cancel/5xx/disconnect; settlement failure cannot become zero-call or safe advancement; explicit 429-only retry policy; request-owned cancellation and physical drain before resource release; correct guide versus native-mask diagnostics; unmodified raw candidate/provenance and failed canvas retention; SDK arguments and no ambient secret/proxy leak; existing SDXL-only behavior and bounded concurrency.
- **Constraints and security cautions:** Never open `.secrets`, use real credentials, make a paid/cloud call, access private images or start models/GPU. Use `.venv` and project-local temp/cache for any CPU repro. Do not alter the owner diff; send findings to PM.
- **What must not be repeated:** Earlier C06 paid calls, Qwen embedding v9, private FLUX QA, the previous baseline full CI or a false naturalness/canvas pass from test doubles.

### Configuration impact

None: this is a read-only review. Inspect the owner's `config.py` schema, dedicated three-route C06 profile and row-by-row audit for provider/model/endpoint/credential, soft-guide mode, cloud rights, image/reference/response limits, concurrency, deadline, ledger path/busy timeout, logical attempts/retries, output geometry, project-local cache/temp/output and lifecycle. Report missing/ignored values or absent override/failure tests rather than editing runtime.

## Completion report

### Independent recheck after owner fixes (2026-09-23)

- **Work completed:** Read the owner fix handoff and final Gemini code/tests. Independently reran `tests/unit/test_gemini_correction_route.py` plus `tests/unit/test_gemini_editor.py` in the project `.venv` with project-local temp: **59 passed in 4.29s**. A separate test-owned SDK fake exercised the previously untested sync-only close failure: `status=failed`, reason `gemini_client_cleanup_unverified`, raw candidate and provenance retained, both close methods attempted, one provider send and one charged ledger call. No real key, paid call, GPU/model or private image was used.
- **P1 rights expiry: closed for the application send boundary.** `GeminiCorrectionRouteExecutor.edit()` now supplies a `validate_dispatch` callback that checks cancellation, deadline and exact destination rights. `GeminiEditorAdapter.edit()` invokes it after ledger claim, SDK construction and input-block construction, immediately before `interactions.create()`. The delayed-claim test rejects expired rights with zero provider sends, one charged claimed attempt and no replay. The earlier route prechecks still stop already-invalid rights before secret/ledger setup. Network dispatch itself is not an atomic transaction with wall-clock expiry, which the owner correctly leaves as a live boundary limitation.
- **P2 report substitution: closed.** The final `ConcurrencyEvidence.binding.report_sha256` is compared with the configured digest in `gemini_editor_capabilities_from_settings()`. The A-to-B second-read test now rejects capability construction. The initial `_verified_evidence()` still binds the first read to the route's configured path/hash; the final comparison prevents a different second-read report from minting capacity.
- **P2 SDK close failure: closed.** `_close_client()` attempts both distinct async and sync close methods and raises `GeminiClientCleanupError` if either fails. `GeminiEditorAdapter.edit()` then returns a failed result, retaining validated raw candidate/provenance and the ledger charge. Owner tests cover async-only and both-close failures, cancellation during close and settlement; the independent sync-only fake above passed. No clean candidate is returned from a failed close.
- **Result and remaining work:** No P0-P2 defect remains confirmed in these three paths after the bounded recheck. The C06 paid call, hosted concurrency, real canvas/naturalness, stale SDXL/FLUX local reports, Linux/H200 and integrated CI remain separate open gates. The earlier findings below remain as the historical defect record; they are superseded by this recheck, not erased.

### Original independent review (historical, superseded by the recheck above)

- **Work completed:** Inspected the Gemini owner handoff, route/adapter/ledger/candidate/config/profile diff, destination-rights validation, technical diagnostics and focused tests. Re-ran `tests/unit/test_gemini_correction_route.py` and `tests/unit/test_gemini_editor.py` through the project `.venv` with project-local temp: **53 passed in 4.04s** after the concurrent FLUX profile edit stabilized. The first run had 5 transient profile validation failures from that in-progress shared FLUX edit; these were not attributed to Gemini. Ran two bounded test-owned reproductions described below. No real key, paid call, private image, model or GPU was used.
- **Result and evidence:** P1 and P2 findings below. Confirmed positive controls: the route is evaluation-only; wrong policy/rights are checked before initial adapter/ledger work; the logical call ID binds job/route/ordinal; the shared ledger has a five-image ceiling and durable attempt claims; cancellation is request-owned through the coordinator thread; the support union is diagnostic for both instruction-only and visual-hint modes; raw candidate JPEG/canvas/provenance stay visible. These CPU and source checks do not establish real cloud overlap, quality or canvas preservation.
- **Important changes and reasons:** Only this QA brief was changed. No owner runtime/configuration source was edited.
- **Problems, risks and remaining work:** At the original review, the findings below blocked the paid C06 call. The three-route profile retained stale local SDXL/FLUX evidence. Linux/H200, real cloud quality and hosted concurrency were unrun.

### P1: cloud rights can expire after the last check but before wire dispatch

`GeminiCorrectionRouteExecutor.edit()` in `src/image_correction/gemini_correction_route.py` calls `_revalidate()` immediately before `asyncio.run(run_call())`. `GeminiEditorAdapter.edit()` then loads the key, awaits ledger reservation and transport-attempt claim, constructs the SDK client, and finally calls `interactions.create()` without another rights/expiry check. The ledger may wait on its configured SQLite busy timeout, so a near-expiry authorization can be valid at the last route check and expired when image bytes are dispatched. A controlled test-owned delayed adapter reproduced three successful rights checks before expiry and a simulated wire dispatch **0.053 seconds after expiry**. This establishes the route call-order gap; it is not a real provider call.

Expected: validate the exact destination and current expiry again at the narrow pre-dispatch boundary inside the adapter call path, after asynchronous accounting/setup and before `interactions.create()`. Recheck before secret/reservation as well. If expiry is discovered after a reservation or claimed attempt, keep its conservative ledger charge/ambiguous state but do not transmit. Add a delayed-ledger/SDK-setup test that expires rights at each boundary and asserts zero provider sends. Never rerun an ambiguous claimed attempt.

### P2: Gemini concurrency evidence can be substituted between two reads

`_load_route_capabilities()` in `src/image_correction/correction_production.py` first calls `_verified_evidence()` and confirms the configured SHA-256 of report A. It then passes only the path to `gemini_editor_capabilities_from_settings()`, whose `load_gemini_concurrency_evidence()` in `src/image_correction/gemini_smoke.py` opens and validates the file again as report B. No final comparison requires `capabilities.concurrency_evidence.binding.report_sha256` to equal the configured hash or the initially verified bytes. A same-path replacement between reads can therefore mint a two-request capability from an unapproved but otherwise valid current report B. The report schema/current-runtime checks reduce the scope but do not preserve the configured evidence identity.

Expected: pass the same-open verified bytes to the report parser, or compare the final capability binding digest with the configured hash and fail closed on mismatch. Add a controlled file-swap or injected second-read test. No live concurrency report exists for this profile yet; prelive capacity remains one.

### P2: failed SDK close is hidden behind a successful edit result

`_close_client()` in `src/image_correction/gemini_editor.py` suppresses both `client.aio.aclose()` and `client.close()` exceptions. A test-owned fake SDK client configured to fail both close methods returned `EditorResultStatus.COMPLETED` and consumed one ledger slot while both close indicators stayed false (`status=completed, used=1, async_closed=False, sync_closed=False`). This proves cleanup is unverified while the durable route may present a successful candidate; it does not prove that the real SDK leaks sockets on every close error.

Expected: surface a typed cleanup/ambiguous outcome to the route and candidate coordinator while retaining the paid-call charge, raw response if available and any cleanup evidence. Keep the transport lease until both close attempts finish. Add a test for one close failure followed by successful fallback and another for both failures; neither should silently become a clean candidate.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No QA-side runtime value changes | Not applicable: read-only QA | Owner schema and row-by-row audit inspected | Three-route C06 example inspected | Original 53 tests and defect reproductions; owner corrective tests; independent 59-test rerun and sync-only close repro pass | Not applicable |

## Handoff

- **Current status:** Three Gemini QA findings are CPU/source-closed after independent recheck; integrated CI and live C06 gates remain open.
- **What was already done:** Historical defect reproductions, owner fixes and focused regressions, independent 59-test rerun and sync-only cleanup failure reproduction; separate FLUX HTTP QA remains in its own brief.
- **What the next agent must do:** PM reruns integrated Windows/Ubuntu gates after shared FLUX edits settle, requalifies stale local reports and only then evaluates whether the remaining bounded hosted call is warranted. Keep hosted quality and concurrency claims separate from CPU evidence.
- **What must not be repeated:** Do not spend the last Gemini call, open real secrets, use synthetic candidates as quality evidence, assume remote cancellation, conceal the old canvas failure or merge these findings with FLUX HTTP admission.
