# Lessons Learned: collector entries archived 2026-10-15 (verbatim)

From `r3-e2e-collector-20261009` (R3-COLLECTOR-MERGE): the four dated entries that branch added to `tasks/LESSONS_LEARNED.md` after merge base `2fa8308d`. The batch-head file is at its 20000-character budget, so they are archived instead of unioned. Which prevention rules the live digest lacks: [R3_COLLECTOR_MERGE_TASK.md](../R3_COLLECTOR_MERGE_TASK.md).

### 2026-10-09: refusal evidence must carry the field that decided it

- **Symptom:** the metadata-only report named the decision site and matched word of a refusal, but not the field or text, so the unnarrowed sites could not be decided from it.
- **Root cause:** the field context was dropped where an exception crossed a loop (non-rights `extmetadata`) or a validator boundary (title scan inside the pydantic validator became `invalid_candidate`).
- **Prevention:** every refusal site that scans a keyed record attaches the key and a bounded text window; scan before building the model; one test per scan site asserting field and context in the report entry.
- **Evidence:** [Claude a1 review F-1](R3_COLLECTOR_YIELD_A1_REVIEW_CLAUDE.md), [a2 tests](../tests/unit/test_r3_e2e_yield_a2.py).

### 2026-10-09: close SQLite fixtures before Windows deletion

- **Symptom:** the R3-E2E budget preflight test passed its byte checks but failed unlink with WinError 32.
- **Root cause:** `with sqlite3.connect(...)` commits the transaction; it does not close the connection.
- **Prevention:** use `contextlib.closing` around the connection and an inner transaction context before deleting a test-owned ledger.
- **Evidence:** `tests/unit/test_r3_e2e_collector.py::test_budget_remaining_is_read_only`; initial run 163 passed, 1 failed. Runtime preflight already used `closing`.

### 2026-10-09: isolate the intended gate in a boundary double

- **Symptom:** the R3-E2E runtime-identity mutant survived despite an expected-refusal test.
- **Root cause:** the double returned 8x8 pixels for a valid 32x32 request; an unrelated geometry refusal satisfied the generic exception assertion.
- **Prevention:** make every untargeted boundary field valid before corrupting one field; inspect surviving-mutant paths and rerun only the corrected target.
- **Evidence:** R3_E2E_COLLECTOR_TASK.md M4; corrected 32x32 double kills identity removal with DID NOT RAISE.

### 2026-10-09: copied-fixture closure and mutant anchors

- **Symptom:** collector a2 copied baseline could not import tests.fixture_cleanup; an initial M5 mutant survived.
- **Root cause:** omitted shared fixture/package files; first textual match mutated the count loop rather than the URL lookup.
- **Prevention:** copy the explicit conftest dependency closure and package marker, assert copied import origin and require a passing baseline; anchor mutants by their full branch context, inspect every survivor before assigning evidence.
- **Evidence:** collector [Attempt 2](R3_E2E_COLLECTOR_TASK.md#attempt-2), mutant receipt and preserved initial M5 log. Corrected URL-lookup mutant kills the no-redownload assertion.
