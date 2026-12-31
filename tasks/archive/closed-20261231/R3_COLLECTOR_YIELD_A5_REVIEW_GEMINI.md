> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review: R3-COLLECTOR-YIELD Attempt 5 (a5)

**Review Verdict:** **PASS**

---

## 1. Executive Summary

Attempt 5 addresses the failure mode observed in live collection run 2026-10-09 where image admission filled `max_total_bytes` (600,000,000 bytes) and the subsequent write of `collection-report.json` failed with `ToolError("total_byte_cap_exceeded")`, aborting without writing a report and leaving a stale, misleading report on disk.

The implementer introduced a configurable, strictly validated `report_reserve_bytes` setting, partitioned cap enforcement into a reserved limit (`max_total_bytes - report_reserve_bytes`) for images and manifests and a whole-cap limit (`max_total_bytes`) for startup and final report writes, implemented immediate loop termination on cap exhaustion, added a compact report fallback, audited and guarded all sibling end-of-run writes, deferred stale report removal until after all startup validation passes, and added 19 comprehensive tests with real assertions.

All primary checks pass. There are no blocking (P0-P2) issues.

---

## 2. Verification Checklist

### 2.1 Reserve Validation and Application
- **Validated Setting:** `CollectorConfig.report_reserve_bytes` is defined in [src/tool_config.py:122](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/tool_config.py#L122) as `StrictInt = Field(ge=1, le=100_000_000)`. In `CollectorConfig.consistency` ([src/tool_config.py:154-155](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/tool_config.py#L154-L155)), `self.report_reserve_bytes >= self.max_total_bytes` raises `ToolError("invalid_report_reserve")`. Example configuration declared in [configs/evaluation/r3-e2e-collector.example.yaml:9](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/configs/evaluation/r3-e2e-collector.example.yaml#L9) at `10000000`.
- **Application to Writes:** In [src/collect_references.py:2690-2703](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2690-L2703):
  - `before_write(extra)` enforces `check_cap(extra, config.max_total_bytes - config.report_reserve_bytes)`.
  - Applied during staging preflight ([src/collect_references.py:2881-2890](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2881-L2890)), `image.png` staging write ([src/collect_references.py:2896](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2896)), staging `manifest.json` write ([src/collect_references.py:2899-2902](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2899-L2902)), and manifest updates ([src/collect_references.py:2940-2943](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2940-L2943)).
- **Startup and Final Report Use Whole Cap:**
  - Startup check uses `report_write(0)` ([src/collect_references.py:2723](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2723)), checking `storage_bytes + 0 > config.max_total_bytes`.
  - Final report write uses `atomic_json(..., before_write=report_write)` ([src/collect_references.py:3055, 3070](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L3055)), checking against `config.max_total_bytes`.

### 2.2 Admission Termination on First Cap Rejection & Status Incomplete
- **First Rejection Stops Admission:** When `before_write` raises `ToolError("total_byte_cap_exceeded")` during candidate processing ([src/collect_references.py:2961-2969](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2961-L2969)):
  - `cap_reached = True` is set.
  - `concept["stop_reason"] = "total_byte_cap_exceeded"` is recorded.
  - The inner loop breaks.
  - The page loop breaks immediately ([src/collect_references.py:2786-2790](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2786-L2790)).
  - The query loop breaks immediately ([src/collect_references.py:2758-2759](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2758-L2759)).
  - The API loop breaks immediately ([src/collect_references.py:2752-2753](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2752-L2753)).
  - In the outer prompt loop, all remaining prompts encounter `if cap_reached: concept["stop_reason"] = "total_byte_cap_exceeded"; continue` ([src/collect_references.py:2747-2750](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2747-L2750)), completely suppressing searches and network calls.
- **Status is Incomplete:** In [src/collect_references.py:3004-3010](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L3004-L3010), `report["status"]` requires `not cap_reached`, so it evaluates to `"incomplete"`. `report["cap_reached"]` is set to `True`.

### 2.3 Compact Report Fallback
- **Compaction Mechanism:** In [src/collect_references.py:3056-3070](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L3056-L3070), if writing the full report fails with `ToolError("total_byte_cap_exceeded")`:
  - Aggregates all rejection reasons into `counts`.
  - Clears verbose `report["rejections"] = []`.
  - Stores sorted summary counts in `report["rejection_reasons"]`.
  - Clears `report["http_failures"] = []`.
  - Drops `report.pop("hard_cases", None)`.
  - Sets `report["report_compacted"] = True` and forces `report["status"] = "incomplete"`.
  - Retries write via `atomic_json(..., before_write=report_write)`.
- Verified in [src/test_r3_e2e_yield_a5.py:133-154](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L133-L154) (`test_compact_report_when_the_evidence_exceeds_the_reserve`).

### 2.4 Sibling Sweep Across End-of-Run Writes
- **Hard-case Selection:**
  - Startup check in [src/collect_references.py:2724-2725](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2724-L2725) ensures `selection_seed` is present if `hard_cases is not None` before touching storage or making network requests (tested in [src/test_r3_e2e_yield_a5.py:192-200](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L192-L200)).
  - End-of-run computation in [src/collect_references.py:3016-3027](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L3016-L3027) is wrapped in `try...except (ToolError, KeyError, IndexError, TypeError, ValueError) as error:`. Runtime failures record `report["hard_cases_failure"]` and set `report["status"] = "incomplete"`, preserving stored images and the report (tested in [src/test_r3_e2e_yield_a5.py:202-215](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L202-L215)).
- **Manifests:** Both staging manifests ([src/collect_references.py:2900](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2900)) and updated multi-prompt manifests ([src/collect_references.py:2940](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2940)) go through `store_json`, which enforces `before_write` (stopping short of the reserve).
- **Review Page & Review Records:** `collect_references.py` does not write a review page (that belongs to the downstream review tool), but any configured review files are added to `storage_directories` ([src/collect_references.py:2680-2682](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2680-L2682)) and tracked against `storage_bytes`.
- **Metadata-only Report:** Stored in `config.report_directory` outside quarantine; writes via `create_json` with `report_cap` ([src/collect_references.py:3046-3050](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L3046-L3050)).

### 2.5 Stale Report Handling
- **Deferred Unlink:** In [src/collect_references.py:2730-2734](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/collect_references.py#L2730-L2734), `project_path(root, output / "collection-report.json").unlink(missing_ok=True)` occurs strictly after:
  - lock acquisition,
  - `cached_assets` validation,
  - `overlapping_reference_storage` check,
  - `report_write(0)` cap check,
  - `selection_seed_required` check,
  - `duplicate_quarantined_approved_asset` check,
  - `cached_total_exceeds_limit` check.
- **Refused Starts Preserve Old Report:** A refused start aborts before line 2734, leaving the existing `collection-report.json` completely untouched. Tested in [src/test_r3_e2e_yield_a5.py:180-190](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L180-L190).
- **Crashes Leave No Report:** If the process crashes after startup validation passes, the old report is already unlinked, avoiding a stale report masquerading as current. Tested in [src/test_r3_e2e_yield_a5.py:156-178](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L156-L178).

### 2.6 Rerun at the Cap Reuses Stored Files with Zero Downloads
- **Reuse Verification:** When existing quarantine files are already inside the reserve, startup check `report_write(0)` passes against `max_total_bytes`. Satisfied concept counts skip search/download loops (`held() >= total_limit` or `count >= per_concept_limit`).
- Tested in [src/test_r3_e2e_yield_a5.py:114-131](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L114-L131) (`test_rerun_at_the_cap_reuses_files_and_writes_its_report`): confirms `client.downloads == 0`, `report["status"] == "complete"`, and `report["total_images"] == 2`.

### 2.7 Boundary & Off-by-One Checks
- **Cap Boundary:** `check_cap` tests `storage_bytes + extra > limit`.
  - Storing exactly up to `limit` is permitted (`<= limit`).
  - Storing strictly more than `limit` (`> limit`) raises `ToolError("total_byte_cap_exceeded")`.
- **Reserve Validation:** `self.report_reserve_bytes >= self.max_total_bytes` raises `ToolError("invalid_report_reserve")`.
  - If `report_reserve_bytes == max_total_bytes`, the limit for image admission would be `0`, admitting zero images. Rejecting equality is correct and tested in [src/test_r3_e2e_yield_a5.py:241-249](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py#L241-L249).
- **Bounds:** `Field(ge=1, le=100_000_000)` prevents 0, negative values, and excessive reserves.

### 2.8 Quality of Test Assertions
All 19 tests in [src/test_r3_e2e_yield_a5.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/collector-a5-review-g/src/test_r3_e2e_yield_a5.py) contain genuine, non-trivial assertions:
1. `test_cap_reached_still_writes_the_incomplete_report`: asserts saved file content, `cap_reached is True`, `status == "incomplete"`, `downloads == 3`, `len(searches) == 1`, stop reason, and stored bytes before/after report.
2. `test_reserve_is_a_setting_with_an_effect`: asserts changing reserve changes admitted count from 3 to 1 under the same cap.
3. `test_rerun_at_the_cap_reuses_files_and_writes_its_report`: asserts zero downloads on rerun and complete report status.
4. `test_compact_report_when_the_evidence_exceeds_the_reserve`: asserts `report_compacted is True`, empty `rejections` list, and `rejection_reasons` tally.
5. `test_stale_report_is_removed_when_the_run_dies_after_starting`: asserts report does not exist after mid-run crash, but does exist after handled failure.
6. `test_start_up_refusal_touches_nothing_and_keeps_the_valid_report`: asserts byte-for-byte exact report file retention on startup refusal.
7. `test_missing_selection_seed_fails_before_any_storage`: asserts refusal before any searches or storage.
8. `test_hard_case_failure_after_storage_is_reported`: asserts `hard_cases_failure` string recorded and report written.
9. `test_example_declares_the_reserve`: validates example YAML.
10. `test_reserve_is_required`: validates missing field rejection.
11. `test_reserve_refusals` (8 parametrized values): validates out-of-bounds/invalid types.
12. `test_reserve_must_leave_room_for_images`: asserts equality rejection vs valid configuration.

---

## 3. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| F-1 | P3 | `scripts/r3_e2e/collect_references.py:3153-3164` | Incomplete reporting in CLI driver | Run resulting in compacted report | **Observed:** `main()` aggregates `reasons` from `report["rejections"]` which was emptied during compaction, so stdout prints `"rejections": 0, "rejection_reasons": {}`. **Expected:** stdout prints aggregated reasons matching the on-disk report. Note: the report file on disk correctly holds `rejection_reasons`. | In `main()`, use `reasons = report.get("rejection_reasons") or dict(sorted(reasons.items()))`. Non-blocking. |
| F-2 | P3 | `notes/a5-handoff.md:58` | Attribution header in handoff notes | `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` | **Observed:** Attribution line in handoff note text. **Expected:** AGENTS.md rule 11 prohibits `Co-Authored-By:` trailers in commit messages. Since no commit was created, this is non-blocking, but PM must ensure it is not copied into git commits. | Omit trailer when PM prepares commit message. Non-blocking. |

*(Note: Per review instructions, only P0-P2 findings with a named wrong result block the review. No P0-P2 findings were identified.)*

---

## 4. Configuration Audit

| Value | Path | Validation | Example | Test Coverage | Literal Class |
|---|---|---|---|---|---|
| Report reserve | `collector.report_reserve_bytes` | `StrictInt` 1..100,000,000, `< max_total_bytes` | `r3-e2e-collector.example.yaml:9` (`10000000`) | `test_r3_e2e_yield_a5.py:84,105,223,228,235,241`, `test_r3_e2e_collector.py:524` (`OVERRIDES`) | `configurable` |
| 100,000,000 bound | `CollectorConfig.report_reserve_bytes` | Field bound `le=100_000_000` | N/A | `test_r3_e2e_yield_a5.py:235` | `safety-bound` |
| `total_byte_cap_exceeded` | Exception reason | N/A | N/A | `test_r3_e2e_yield_a5.py:84,180` | `protocol-bound` |
| `invalid_report_reserve` | Exception reason | N/A | N/A | `test_r3_e2e_yield_a5.py:241` | `protocol-bound` |

All literals introduced in the delta are strictly classified and accounted for.

---

## 5. Verification Methodology & Assumptions

### Verified:
1. Exact diff (`notes/a5.diff`) and modified sources (`src/collect_references.py`, `src/tool_config.py`, `src/test_r3_e2e_yield_a5.py`, `configs/evaluation/r3-e2e-collector.example.yaml`).
2. Logic trace of all admission loops, cap checks, startup checks, report compaction, and exception handling.
3. Strict containment of all writes within project roots and storage boundaries.
4. Completeness and validity of all test assertions.

### Assumptions & Limitations (Unverified by constraint):
1. *Assumption:* Test suite pass rate (6,321 passed, 1 skipped) and mutant results (9 killed, 0 survived) reported in `notes/a5-handoff.md` are taken as truthful implementer evidence, as command execution is prohibited by reviewer rules ("run no commands unless the task says so").
2. *Assumption:* Static verification confirms type annotations are sound; full project mypy run was not executed per reviewer rules and will be run by CI / PM.
