> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Delta Review: R3-COLLECTOR-YIELD Attempt 4

- **Review Target:** R3-COLLECTOR-YIELD Attempt 4 (Openverse page size and per-source HTTP failure handling).
- **Reviewed Sources and Notes:**
  - `notes/a4-brief.md`
  - `notes/task-file.md` (Attempt 4 section)
  - `notes/metadata-c-summary.md`
  - `src/a4-src.diff`
  - `src/a4-tests.diff`
  - `src/collect_references.py`
  - `src/tool_config.py`
- **Reviewer:** Independent Cross-Family Reviewer (Antigravity).
- **Date:** 2026-10-09.

---

## Verdict: PASS

No P0, P1, or P2 defects were identified. The implementation strictly satisfies all five review criteria:
1. Openverse page size (`openverse_page_size`, 1..20) and depth bounds (`OPENVERSE_ANONYMOUS_MAX_DEPTH`, 240) are validated separately from the Commons page size (`page_size`, 1..50), and search URLs correctly use their respective parameters (`page_size` for Openverse, `gsrlimit` for Commons).
2. `HttpFailureError` and recorded failure entries never carry query strings, URLs, response bodies, or User-Agents (operator email is protected).
3. HTTP 401/403 stops only the failing source for the run; other 4xx statuses skip only that query; failed image downloads skip only that specific file; nothing is admitted from a failed request; and licence admission logic is completely untouched.
4. All residuals documented by the author remain strictly fail-closed.
5. The test suite contains genuine assertions with no trivial mocks, 12 of 12 mutants are killed, and the configuration audit and retained-literal classifications are complete.

---

## Findings Table

| ID | Severity | File:Line | Bug Class | Exact Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned |
|---|---|---|---|---|---|---|---|
| *None* | N/A | N/A | N/A | N/A | No P0, P1, or P2 defects found. All acceptance criteria and safety invariants met. | N/A | Verified via static inspection of code, diffs, and test suites. |

*(Note: Per review instructions, only P0–P2 findings with a concrete wrong result block a release. No P0–P3 defects were found in the Attempt 4 diff.)*

---

## Detailed Review Notes

### 1. Openverse Page Size, Depth Bounds, and Request Parameter Separation
- **Configuration & Validation Separation:**
  - In `src/tool_config.py:33-35`, protocol bounds are declared as named constants: `COMMONS_MAX_PAGE_SIZE = 50`, `OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE = 20`, and `OPENVERSE_ANONYMOUS_MAX_DEPTH = 240`.
  - In `src/tool_config.py:115-118`, `CollectorConfig` defines distinct fields for each API: `page_size: StrictInt = Field(ge=1, le=COMMONS_MAX_PAGE_SIZE)` and `openverse_page_size: StrictInt = Field(ge=1, le=OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE)`. Both fields enforce strict integers and reject floats, strings, booleans, negatives, zero, and values exceeding their respective documented anonymous maximums.
  - In `configs/evaluation/r3-e2e-collector.example.yaml:10-11`, both settings are explicitly declared (`page_size: 50` and `openverse_page_size: 20`).
- **URL Parameter Usage:**
  - In `src/collect_references.py:2235`, Wikimedia search queries bind `"gsrlimit": self.config.page_size`.
  - In `src/collect_references.py:2249`, Openverse search queries bind `"page_size": self.config.openverse_page_size`.
  - In `src/collect_references.py:2741-2747`, the pagination loop explicitly checks anonymous depth before issuing the request:
    ```python
    if (
        api == "openverse"
        and page * config.openverse_page_size > OPENVERSE_ANONYMOUS_MAX_DEPTH
    ):
        break
    ```
    This prevents issuing queries exceeding Openverse's anonymous pagination depth (240 items, or 12 pages of 20).
- **Test Evidence:**
  - `tests/unit/test_r3_e2e_yield_a4.py:158-167` (`test_wikimedia_and_openverse_pages_carry_their_own_size`) verifies that Wikimedia requests carry `gsrlimit=31` and no `page_size`, while Openverse requests carry `page_size=7` and `page=2` and no `gsrlimit`.
  - `tests/unit/test_r3_e2e_yield_a4.py:188-228` verifies refusal of over-limit values (21 for Openverse, 51 for Commons) and confirms that Commons size does not constrain Openverse size.
  - `tests/unit/test_r3_e2e_yield_a4.py:242-264` (`test_openverse_is_never_asked_beyond_the_anonymous_depth` and property-based test `test_property_no_requested_page_exceeds_the_depth`) verify that depth clamping works across arbitrary page size and page limit permutations.

### 2. Failure Detail Privacy and Data Leakage Prevention
- **Exception Structure (`HttpFailureError`):**
  - In `src/collect_references.py:2040-2053`, `HttpFailureError` subclasses `ToolError(ValueError)` and only stores `self.source`, `self.status`, and `self.site`. Its `.detail()` method returns exactly `{"source": self.source, "status": self.status, "site": self.site}`.
  - No query string, full URL, request headers (User-Agent containing operator contact email), or response body are captured by the exception.
- **Reporting & Event Serialization:**
  - In `src/collect_references.py:2763-2768`, failure events in `report["http_failures"]` contain only `prompt_id`, `source`, `status`, `site`, `query_index` (integer offset 0..N), and `effect`. The query text is omitted.
  - In `src/collect_references.py:2495-2496`, rejection evidence adds `entry["http"] = error.detail()`, strictly recording `{source, status, site}`.
- **Test Evidence:**
  - `tests/unit/test_r3_e2e_yield_a4.py:271-291` (`test_a_permanent_status_names_source_status_and_site_only`) verifies that `str(error)`, `repr(error)`, `repr(error.args)`, and `json.dumps(error.detail())` never contain secret query tokens, operator emails (`USER_AGENT_EMAIL`), hostnames, schemes, or response payloads.
  - `tests/unit/test_r3_e2e_yield_a4.py:476-510` (`test_recorded_failures_never_contain_the_query_url_email_or_body`) checks that serialized report events and written `collection-report.json` never leak sensitive tokens or contact information.

### 3. Error Isolation and Admission Invariants
- **Source Access Refusal (401 / 403):**
  - In `src/collect_references.py:2057`, `SOURCE_REFUSAL_STATUSES = frozenset({401, 403})`.
  - In `src/collect_references.py:2758-2774`, when a search query receives 401 or 403, `effect` is set to `"source_access_refused"`. It records `report["source_stops"][api] = "source_access_refused"` and breaks out of the page loop. In the outer query loop (`src/collect_references.py:2735`), `if api in report["source_stops"]: break` terminates subsequent queries for that API only.
  - The other API in `("wikimedia", "openverse")` continues unaffected.
  - Admissions already gathered from Wikimedia or preceding queries are retained; `count` is preserved.
- **Query Refusal (Other 4xx / Unfollowed 3xx):**
  - Any permanent status outside `{401, 403}` (e.g., 400, 404, 410, 422, 451, or 3xx redirect) sets `effect = "query_refused"`.
  - `report["source_stops"]` is not set. The break exits only the current query's page loop. Subsequent queries in `row["reference_queries"]` execute normally.
- **Image Download Failures:**
  - In `src/collect_references.py:2824-2826`, image downloads call `client.get(candidate.download_url, image=True, source=api)`.
  - If a 4xx or 3xx occurs on image download, `HttpFailureError` is raised with `site="image"`.
  - Caught at `src/collect_references.py:2928-2933` (`except (KeyError, IndexError, TypeError, ValueError, OSError) as error:`), recording `rejection_evidence(...)`.
  - The candidate loop proceeds to the next record. Neither the API source nor the concept is aborted.
- **Admission Invariants:**
  - A failed search request raises an exception before reaching result unpacking; no records are parsed.
  - A failed image download raises an exception before image cleaning, decoding, and manifest staging; no file is written to quarantine or admitted cache.
  - Licence admission rules in `commons_candidate`, `openverse_candidate`, `license_identity`, `machine_identity`, and `_TemplateAudit` were not modified.
- **Test Evidence:**
  - `test_openverse_access_refusal_keeps_the_wikimedia_admissions` (`tests/unit/test_r3_e2e_yield_a4.py:325-354`)
  - `test_wikimedia_access_refusal_keeps_the_openverse_results` (`tests/unit/test_r3_e2e_yield_a4.py:356-369`)
  - `test_a_refused_query_skips_only_that_query` (`tests/unit/test_r3_e2e_yield_a4.py:371-402`)
  - `test_a_refused_query_does_not_stop_the_later_queries_of_the_other_source` (`tests/unit/test_r3_e2e_yield_a4.py:403-422`)
  - `test_an_image_status_skips_the_file_and_keeps_the_concept` (`tests/unit/test_r3_e2e_yield_a4.py:439-458`)
  - `test_an_image_redirect_is_a_skipped_file_with_its_status` (`tests/unit/test_r3_e2e_yield_a4.py:460-469`)

### 4. Residuals and Fail-Closed Behaviour
All residuals documented by the author in `notes/task-file.md:84-90` were examined:
1. *Stopped source keeps concept `incomplete` even when quota filled:* Pinned by `_a3_followup::test_filled_quota_does_not_hide_a_source_stop`. If a source is refused, `concept.get("source_stops")` is populated, ensuring `status` remains `"incomplete"` rather than falsely claiming `"complete"`. This is fail-closed.
2. *Transient and payload search errors still fail the concept:* Transient retry exhaustion (`retries_exhausted`), `payload_too_large`, `invalid_api_response`, `invalid_continuation`, and `request_queue_timeout` are not swallowed; they fail the concept (`status="failed"`). Pinned by `test_the_other_search_errors_still_fail_the_concept`. This is fail-closed.
3. *Openverse HTTP status ambiguity (401 vs 403):* Both 401 and 403 trigger `source_access_refused`. This is fail-closed.
4. *Openverse pagination depth limit (240):* Queries with `page * openverse_page_size > 240` terminate loop progression, avoiding unauthorized over-depth requests. This is fail-closed.
5. *Live metadata run c verification (`notes/metadata-c-summary.md`):* With `openverse_page_size: 20`, run c encountered 0 HTTP failures and 0 source stops. 9 concepts completed with 25 images each. The 3 thin concepts (e2e-042, e2e-044, e2e-047) were due to upstream metadata filtering (`pd` machine licences, incomplete category continuations), not HTTP failures.

### 5. Tests, Configuration Audit, and Retained Literal Classes
- **Assertions:** The tests in `tests/unit/test_r3_e2e_yield_a4.py` use concrete, non-tautological assertions on request parameters, returned status codes, report dictionaries, and file contents. Labelled doubles (`Transport`) cleanly track requests without external network access.
- **Mutants:** The author ran 12 focused mutants on the changed lines (M1–M12, `notes/task-file.md:72-75`), and all 12 were killed.
- **Audit Completeness:** The audit table (`notes/task-file.md:55-66`) accurately catalogs all new/modified parameters:
  - `collector.openverse_page_size` -> `configurable`
  - `collector.page_size` -> `configurable`
  - `COMMONS_MAX_PAGE_SIZE = 50` -> `protocol-bound`
  - `OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE = 20` -> `protocol-bound`
  - `OPENVERSE_ANONYMOUS_MAX_DEPTH = 240` -> `protocol-bound`
  - `SOURCE_REFUSAL_STATUSES = frozenset({401, 403})` -> `protocol-bound`
  No unclassified literals, hidden defaults, or unvalidated configurations exist in the changed path.

---

## Coverage Table

| Area / Component | Verification Status | Primary Source / Citation | Findings / Details |
|---|---|---|---|
| Openverse page size validation | Verified Clean | `tool_config.py:118`, `test_r3_e2e_yield_a4.py:200-204` | `StrictInt` bounded to 1..20 (`OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE`). Over-limit and malformed inputs rejected. |
| Commons page size validation | Verified Clean | `tool_config.py:116`, `test_r3_e2e_yield_a4.py:206-210` | `StrictInt` bounded to 1..50 (`COMMONS_MAX_PAGE_SIZE`). Over-limit inputs rejected. |
| Openverse anonymous depth guard | Verified Clean | `collect_references.py:2741-2747`, `test_r3_e2e_yield_a4.py:242-264` | Loop breaks when `page * openverse_page_size > 240`. Verified with unit & property tests. |
| URL search parameter separation | Verified Clean | `collect_references.py:2235, 2249`, `test_r3_e2e_yield_a4.py:158-167` | Commons uses `gsrlimit`; Openverse uses `page_size`. |
| Example profile update | Verified Clean | `configs/evaluation/r3-e2e-collector.example.yaml:10-11` | Both `page_size: 50` and `openverse_page_size: 20` declared. |
| Failure privacy (`HttpFailureError`) | Verified Clean | `collect_references.py:2040-2053`, `test_r3_e2e_yield_a4.py:271-291` | No URL, query text, response body, or User-Agent captured. |
| Failure privacy (Report serialization) | Verified Clean | `collect_references.py:2495-2496, 2763-2768`, `test_r3_e2e_yield_a4.py:476-510` | `http_failures` records only integer `query_index` and `{source, status, site, effect}`. |
| 401/403 source stop isolation | Verified Clean | `collect_references.py:2758-2774`, `test_r3_e2e_yield_a4.py:325-369` | Stops failing source for the run; other source continues. |
| Other 4xx query skip isolation | Verified Clean | `collect_references.py:2761, 2774`, `test_r3_e2e_yield_a4.py:371-422` | Skips only failing query; remaining queries execute. |
| Image download failure isolation | Verified Clean | `collect_references.py:2928-2933`, `test_r3_e2e_yield_a4.py:439-469` | Skips single file; records rejection; concept not aborted. |
| Failed request admission prevention | Verified Clean | `collect_references.py:2754-2774, 2928-2933` | Errors abort parsing/staging paths; 0 records admitted. |
| Licence admission logic stability | Verified Clean | `src/a4-src.diff`, `collect_references.py` | Admission functions completely unmodified. |
| Author residuals fail-closed | Verified Clean | `notes/task-file.md:84-90`, `collect_references.py:2955` | Source stops keep concepts incomplete; errors fail concepts. |
| Metadata-only mode HTTP failure handling | Verified Clean | `test_r3_e2e_yield_a4.py:511-532`, `notes/metadata-c-summary.md` | Handled identically in metadata-only mode; run c clean. |
| Configuration audit & literal classification | Verified Clean | `notes/task-file.md:55-66` | Complete 6-row table; all literals classified. |

---

## Not Run (Items Not Checked with Reasons)

| Item | Reason |
|---|---|
| Live HTTP API requests to Wikimedia Commons / Openverse | Worktree and agent environment is offline; live network calls are prohibited by brief and workspace rules. Verified via labelled double (`Transport`) and run c summary report (`notes/metadata-c-summary.md`). |
| Live command execution (`pytest`, `mypy`, `ruff`) | Workspace rules for this review task explicitly forbid running commands unless instructed. Verified via static code and diff analysis. |
| Full workspace repository suite | Scope restricted strictly to named Attempt 4 delta files per task instructions. |
| Paths outside assigned files list | Explicitly prohibited by prompt instructions. |

## PM triage
- PASS accepted. Live metadata run c with a4 code: 234 admitted, no HTTP failures. User decision 228: 234 is enough. Author risk 1 (stopped source keeps run incomplete) kept as honest status.
