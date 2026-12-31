> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-GEMINI Attempt 2: Delta Review

Reviewer: Gemini (effort high)  
Target: R3-GEN-GEMINI attempt 2 (commit delta from attempt 1 `65a7c8c` to HEAD; `notes/delta.diff`)  
Component: Optional cloud Gemini image generator (`src/image_correction/gemini_generator.py`, `src/image_correction/gemini_call_ledger.py`)  
Risk: Paid cloud calls and reference rights leaving the host machine  

---

## Verdict

**PASS**

Attempt 2 resolves all blocking findings (F1, F2, F3a, F3b, F3c) as complete bug classes and fixes all non-blocking observations (P3-1 through P3-4). The implementation enforces all non-negotiable invariants:
1. **Reference rights authorization (F1):** The optional `rights_checked` mode strictly requires both cloud transfer (`RightsAction.SEND_TO_CLOUD`) and model input (`RightsAction.USE_AS_EDITOR_INPUT`) grants. A reference missing either right is withheld and never sent to the provider.
2. **Time-of-check vs. time-of-use elimination (F2):** Sent reference rights are re-judged immediately before every provider attempt—including queued calls held behind the concurrency semaphore and HTTP 429 retries—against the current clock plus `request_timeout_seconds`. An expired reference halts the request with `gemini_reference_rights_expired` before network transmission.
3. **Atomic paid-call reservation and failure accounting (F3):** All $n$ provider slots are atomically reserved via `GeminiCallLedger.reserve_batch` under a `BEGIN IMMEDIATE` transaction prior to any dispatch. A failure on any call immediately signals a shared `_Dispatch.stop` event, preventing unstarted or queued calls from dispatching. `status` is truthfully reported as `"refused"` when zero transport attempts were claimed and `"failed"` once any attempt was initiated. The delivery record on failure captures all offered, sent, and withheld reference hashes and IDs without leaking payloads.
4. **Concurrency across jobs:** `reserve_batch` guarantees that racing jobs cannot overspend the configured total budget or interleave sequence allocations.
5. **Forbidden mode safety:** When `cloud_references` is configured as `"forbidden"` (the committed default), all references are withheld unconditionally; only prompt text is transmitted.
6. **Credential safety:** Credentials are accessed exclusively via `SecretLoader`, redacted in string representations and errors, and never logged. Debug SDK logging with reference data is rejected upfront.
7. **Zero regressions:** Changed lines preserve existing interface contracts, test doubles isolate the unit suite, and no live cloud calls are executed in tests.

---

## Findings Table

*Note: In accordance with review rules, only P0–P2 findings with a named wrong result block release. All previous findings F1–F3 and P3-1–P3-4 have been resolved and verified; 0 open defects remain.*

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings Checked | Status |
|---|---|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/gemini_generator.py:291-297` | Reference with `SEND_TO_CLOUD` but omitting `USE_AS_EDITOR_INPUT` in `rights_checked` mode. | **Observed:** Withheld with `model_input_rights_not_granted`.<br>**Expected:** Withheld; not sent as model input. | Require both `SEND_TO_CLOUD` and `USE_AS_EDITOR_INPUT` in `_withhold_reason`. | Reasoned and verified via unit and Hypothesis property tests (`test_rights_checked_sends_only_references_with_cloud_rights`). | Authorization allowlist gap. Siblings: `SEND_TO_CLOUD`, retention grant, expiry horizon verified. | **Fixed & Verified** |
| F2 | P2 | `src/image_correction/gemini_generator.py:393-398`, `426-430` | Reference expiring at $T_0 + 230\,\text{s}$ with `max_concurrent_requests=1`, $n=3$, `request_timeout_seconds=180`. | **Observed:** Call 3 detects expiry before dispatch, raises `gemini_reference_rights_expired`, status `failed`.<br>**Expected:** No reference bytes sent past valid rights horizon. | Re-evaluate `_rights_live` in `_one_call` after semaphore acquisition and before each attempt. | Reasoned and verified via `ClockedInteractions` moving-clock tests (`test_rights_are_judged_again_before_each_queued_call`, `test_rights_are_judged_again_before_a_retry`). | Time-of-check to time-of-use (TOCTOU). Siblings: queued calls, 429 retries, pre-first-send expiry verified. | **Fixed & Verified** |
| F3a | P2 | `src/image_correction/gemini_generator.py:332`, `426-427`, `480-486` | $n=4$ with transport script `[500 Internal, ok, ok, ok]`. | **Observed:** Exactly 1 provider call made; calls 2–4 stopped before dispatch.<br>**Expected:** No further paid calls dispatched once request doomed. | Shared `_Dispatch.stop` event set on first error in `_fail()`, checked prior to transport claim. | Reasoned and verified via `test_the_first_failure_stops_every_call_that_has_not_started`. | Partial failure handling in multi-call requests. Siblings: in-flight concurrent errors verified. | **Fixed & Verified** |
| F3b | P2 | `src/image_correction/gemini_generator.py:314-321`, `src/image_correction/gemini_call_ledger.py:826-880` | Two concurrent jobs with $n=2$ racing when remaining ledger budget is 2. | **Observed:** Winner reserves 2 slots; loser raises `cloud_budget_exhausted` with `status="refused"` and 0 calls sent.<br>**Expected:** Loser refused cleanly without spending or dispatching. | Atomic multi-row reservation in `reserve_batch` using `BEGIN IMMEDIATE`. | Reasoned and verified via `test_concurrent_jobs_cannot_overspend_the_total`, `test_ledger_batches_cannot_overspend_when_racing`. | Concurrency race condition on quota reservation. Siblings: duplicate job resubmissions verified. | **Fixed & Verified** |
| F3c | P2 | `src/image_correction/gemini_generator.py:341-347`, `360-364`, `649-656` | Failed or cancelled generation request in `rights_checked` mode after dispatching. | **Observed:** Error carries `record` with lineage (`sent` and `withheld` hashes) and dispatch counts; cancellation attaches note.<br>**Expected:** Complete audit record of reference egress retained on failure. | Attach `_record(lineage, reserved, dispatch)` to `GeminiGeneratorError` and `CancelledError.__notes__`. | Reasoned and verified via `test_the_first_failure_stops_every_call_that_has_not_started`, `test_cancellation_settles_the_ledger_and_never_resends`. | Loss of audit lineage on exceptional exit. Siblings: cancellation, provider errors, timeout errors verified. | **Fixed & Verified** |
| P3-1 | P3 | `src/image_correction/gemini_generator.py:331`, `496-501` | Prompt containing lone surrogate character (`"a cat \ud800"`). | **Observed:** Refused with `gemini_request_invalid` before ledger reservation or secret loading.<br>**Expected:** Refused cleanly upfront without encoding crashes. | Add `_is_utf8_encodable` check to request parameter validation. | Reasoned and verified via `test_invalid_requests_are_refused_before_any_work`. | Input validation gap. Siblings: prompt length, job ID regex, $n$ bounds verified. | **Fixed & Verified** |
| P3-2 | P3 | `src/image_correction/gemini_generator.py:194-242` | Invoking factory `GeminiGenerator.from_resolved()`. | **Observed:** Full coverage of constructor mappings, budget propagation, and refusal cases.<br>**Expected:** Production factory path thoroughly tested. | Add targeted tests for `from_resolved` covering successful initialization and all refusal branches. | Reasoned and verified via `test_from_resolved_builds_the_registered_generator_with_the_configured_budget`, `test_from_resolved_refuses_without_cloud_policy_other_kind_or_planner`. | Untested factory code path. | **Fixed & Verified** |
| P3-3 | P3 | `src/image_correction/gemini_generator.py:340-342`, `tests/unit/test_gemini_generator.py:874-891` | Reference image with byte size exactly equal to `max_reference_image_bytes`. | **Observed:** Accepted and sent to model.<br>**Expected:** Boundary condition `>=` vs `>` strictly enforced. | Add boundary test asserting acceptance at exact threshold. | Reasoned and verified via `test_a_reference_exactly_at_the_byte_limits_is_accepted`. | Off-by-one boundary specification. Siblings: total byte bound equality verified. | **Fixed & Verified** |
| P3-4 | P3 | `src/image_correction/gemini_generator.py:279-284`, `src/image_correction/gemini_call_ledger.py:715-719` | Operator lowers `max_calls_total` below durable usage already in ledger. | **Observed:** Ledger raises `GeminiBudgetExhaustedError`, mapped to `gemini_ledger_budget_below_usage`.<br>**Expected:** Clear budget status instead of generic ledger error. | Raise `GeminiBudgetExhaustedError` on durable usage > limit; map in `from_resolved`. | Reasoned and verified via `test_a_ceiling_below_the_durable_usage_is_a_precise_budget_error`, `test_a_lowered_ceiling_is_a_budget_error_in_the_ledger`. | Error classification and mapping. | **Fixed & Verified** |

---

## Coverage Table

| Dimension | Verification Evidence | Assessment |
|---|---|---|
| **Cloud policy & profile gating** | Constructor refuses when `allow_cloud is not True` (`cloud_not_allowed`, `test_refused_without_the_cloud_policy_or_an_enabled_entry`). Committed profiles (`dev.yaml`, `linux-h200.yaml`) do not register `gemini` (`test_committed_profiles_register_no_gemini_generator`). | Complete / PASS |
| **Forbidden reference policy** | `cloud_references: forbidden` withholds every reference (`cloud_references_forbidden`), sends text-only input blocks, and omits images (`test_forbidden_default_withholds_and_records_every_reference`, `test_forbidden_mode_ignores_reference_limits_because_nothing_is_sent`). | Complete / PASS |
| **Rights-checked reference policy** | References sent only when granting both `SEND_TO_CLOUD` and `USE_AS_EDITOR_INPUT`, plus `cloud_retention_allowed` when `require_cloud_retention=True`, and unexpired (`test_rights_checked_sends_only_references_with_cloud_rights`, Hypothesis property `test_partition_sends_only_references_that_pass_every_gate`). | Complete / PASS |
| **TOCTOU rights re-evaluation** | `_rights_live()` re-judges rights before every dispatch attempt in `_one_call()`. Queued calls and HTTP 429 retries exceeding expiry are rejected before transmission (`test_rights_are_judged_again_before_each_queued_call`, `test_rights_are_judged_again_before_a_retry`). | Complete / PASS |
| **Atomic quota reservation** | `GeminiCallLedger.reserve_batch()` executes inside `BEGIN IMMEDIATE`. All $n$ slots allocated contiguously or rolled back completely on exhaustion or collision (`test_ledger_batch_reserves_every_slot_or_none`, `test_ledger_batches_cannot_overspend_when_racing`). | Complete / PASS |
| **Early termination on failure** | `_Dispatch.stop` halts all subsequent dispatches upon first failure. Doomed calls do not expend transport attempts or budget (`test_the_first_failure_stops_every_call_that_has_not_started`). | Complete / PASS |
| **Status code accuracy** | Errors report `status="refused"` when 0 calls reached transport; report `status="failed"` once any call was dispatched (`test_budget_exhaustion_is_found_before_anything_is_sent`, `test_unusable_responses_fail_the_request_and_stay_charged`). | Complete / PASS |
| **Egress auditing on error** | `GeminiGeneratorError.record` and `CancelledError.__notes__` preserve `cloud_references` lineage (`sent` and `withheld` hashes and IDs), `reserved_calls`, and `dispatched_calls` (`test_cancellation_settles_the_ledger_and_never_resends`, `test_the_first_failure_stops_every_call_that_has_not_started`). | Complete / PASS |
| **Credential handling & privacy** | Loaded only via `SecretLoader`; exceptions chained with `from None`; `repr()` redacts ledger and secrets; dummy keys asserted absent from error payloads and logs (`test_credential_failure_is_redacted_and_spends_nothing`, `test_sdk_request_logging_refuses_reference_bytes`). | Complete / PASS |
| **Input bounds & validation** | UTF-8 encodability enforced; prompt characters bounded (65,536); job ID regex enforced; reference byte and count boundaries strictly checked (`test_invalid_requests_are_refused_before_any_work`, `test_reference_count_and_byte_bounds_refuse_before_any_call`). | Complete / PASS |
| **Production factory path** | `from_resolved()` verified for successful creation, budget limit propagation, missing cloud policy, unsupported generator kinds, and missing planner settings (`test_from_resolved_builds_the_registered_generator_with_the_configured_budget`, `test_from_resolved_refuses_without_cloud_policy_other_kind_or_planner`). | Complete / PASS |
| **Durable ceiling lowering** | Ledger instantiation with ceiling below historical usage raises `GeminiBudgetExhaustedError` and maps to `gemini_ledger_budget_below_usage` (`test_a_ceiling_below_the_durable_usage_is_a_precise_budget_error`). | Complete / PASS |
| **Test execution integrity** | No live Gemini API calls executed. No real credentials loaded. All tests utilize doubles (`FakeInteractions`, `FakeClientFactory`, `FakeSecretLoader`, `ClockedInteractions`). | Complete / PASS |

---

## Concurrency & Invariant Verification

### 1. Concurrency Analysis of `reserve_batch`
In `src/image_correction/gemini_call_ledger.py`:
- `reserve_batch` executes `_reserve_batch_sync` wrapped in `run_non_abandonable_thread`.
- A SQLite `BEGIN IMMEDIATE` transaction is opened, acquiring an exclusive reservation lock on the database file in WAL mode.
- Duplicate detection: Scans all candidate digests against existing rows for the role. If any digest is already present, it raises `GeminiCallAlreadyReservedError` and executes `ROLLBACK`.
- Budget check: Reads `SELECT COUNT(*) FROM gemini_call_reservations WHERE role = ?`. If `first + len(batch) - 1 > limit_for(role)`, it raises `GeminiBudgetExhaustedError` and executes `ROLLBACK`.
- Insertion: Inserts all rows with sequential `sequence_number = first + offset` in the same transaction.
- Atomic commit: Calls `_commit_write`, advancing the commit generation and logging the commit token.
- Result: Interleaved or racing jobs cannot write partial batches, collide on sequence numbers, or exceed the role limit.

### 2. Time-of-Check vs Time-of-Use on Rights
In `src/image_correction/gemini_generator.py`:
- Initial partitioning in `partition_references` verifies that rights extend past $T_{\text{start}} + \text{request\_timeout\_seconds}$.
- Inside `_one_call`, after waiting for concurrency admission on `async with self._semaphore:`, the generator calls `_rights_live(sent)`.
- `_rights_live` evaluates each sent reference against $T_{\text{current}} + \text{request\_timeout\_seconds}$.
- If any reference has expired during queue waiting or during a rate-limit backoff prior to retry, `gemini_reference_rights_expired` is raised.
- No network call is dispatched past valid rights, preventing unauthorized egress.

### 3. Fail-Closed Reservation Semantics
When a multi-candidate request ($n > 1$) suffers a failure on candidate $k$:
- Candidate $k$ records its error and sets `dispatch.stop`.
- Candidates $k+1 \dots n$ waiting on semaphore admission detect `dispatch.stop.is_set()` and exit immediately without claiming transport attempts.
- All $n$ reserved slots remain in the ledger table in state `'reserved'` or `'failed'` and count toward durable usage (`used_sync` counts all rows).
- Re-submitting the same `job_id` is rejected with `gemini_call_already_attempted` because slot digests exist in the ledger. Callers must issue a fresh request with a new `job_id`, consuming new budget allocations.

---

## Limitations and Unchecked Items

In accordance with user rules and environment constraints:
1. **Live Gemini calls (`not_run`):** No live cloud calls were made to the Gemini API. Test doubles (`FakeInteractions`) simulate the verified 2.23.0 SDK wire interface.
2. **GPU execution (`not_run`):** The Gemini generator is a hosted cloud client and does not require local accelerator hardware.
3. **External repository push / pull (`not_run`):** All operations were performed locally within the workspace.
4. **Full CI test suite (`not_run`):** Local verification was conducted across the targeted delta files and tests; canonical full-suite verification is delegated to CI.
