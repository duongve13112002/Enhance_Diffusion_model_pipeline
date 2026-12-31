> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review: R3-HAIKU-USD-BUDGET Attempt 3 (Evidence Binding)

**Reviewer Model:** Independent Reviewer (Gemini family)  
**Attempt:** Attempt 3 (`sonnet-usd-a3`)  
**Verdict:** **ACCEPT**

---

## 1. Evaluation Against Checks

### 1.1 Scope Declarations vs Closure (`test_evidence_hash_scopes.py`)
- **Status: PASS**
- **Analysis:**
  - `claude_usd_budget.py` was declared in the four top scope lists:
    1. `src/image_correction/flux2_private_http.py` (`IMPLEMENTATION_FILES`)
    2. `src/image_correction/gemini_reference_smoke.py` (`IMPLEMENTATION_FILES`)
    3. `src/image_correction/images_edit_served_evidence.py` (`MICRO_BATCH_IMPLEMENTATION_FILES`)
    4. `src/image_correction/qwen21_qualification.py` (`HTTP_IMPLEMENTATION_FILES`)
  - The fifth top scope (`CAPACITY_ONE_IMPLEMENTATION_FILES`) derives directly from `MICRO_BATCH_IMPLEMENTATION_FILES` (`("images_edit_capacity_one_qualification.py", *MICRO_BATCH_IMPLEMENTATION_FILES)`), so it incorporates `claude_usd_budget.py` automatically.
  - In each case, `claude_call_ledger.py` was already present in the manifest and imports `claude_usd_budget.py`. The addition of `claude_usd_budget.py` completes the import closure computed from `TOP_SCOPE_ROOTS` and `__init__`.
  - No extraneous modules were added; no scope was widened beyond the exact closure; no required scope was omitted. Scopes that do not import Claude modules (`flux2_service_concurrency_smoke`, `editor_concurrency_smoke`, `embedding_live_smoke`) correctly remain untouched.

### 1.2 Golden Re-Pin & Stale Evidence Inventory
- **Status: PASS**
- **Analysis:**
  - In `tests/unit/test_auto_reference_off_golden.py`, the re-pinned SHA-256 digests for `configs/dev.yaml` (`d4ab34dc...`) and `configs/linux-h200.yaml` (`d1762709...`) are solely caused by the addition of the new `usd_budget` configuration block introduced in attempt 1. No other defaults, routes, or settings were modified.
  - The stale-evidence list in `tasks/R3_HAIKU_USD_BUDGET_TASK.md` is complete, accurate, and truthful:
    - Lists FLUX private HTTP qualification (`flux2_private_http.IMPLEMENTATION_FILES`).
    - Lists Gemini reference smoke and capability-evidence suffix (`gemini_reference_smoke.IMPLEMENTATION_FILES`).
    - Lists images-edit served micro-batch and capacity-one evidence (`images_edit_served_evidence`).
    - Lists Qwen-Image-2.1 base, service, and HTTP reports (because `qwen21_qualification.py` itself was touched and is included in `BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES`).
    - Lists all reports binding `runtime_config_sha256` of `dev.yaml` or `linux-h200.yaml`.
  - No existing reports under `runs/` were modified or relabelled. Unaffected scopes are clearly distinguished.

### 1.3 `loads_bounded` Usage and Fail-Closed Settle Charging
- **Status: PASS**
- **Analysis:**
  - `claude_call_ledger._settled_usage` now uses `loads_bounded(receipt_json, max_depth=MAX_STORED_JSON_DEPTH)` instead of bare `json.loads`.
  - Depth violations raise `JsonDepthError` (a subclass of `ValueError`), which is caught by `except ValueError: return None`.
  - When `_settled_usage` returns `None`, `ClaudeCallLedger._usd_spends()` falls back to `usd_budget.worst_case_cost(price, admitted)`, ensuring fail-closed spend accounting (the call is billed at the worst case rather than causing an unhandled crash or undercounting spend).
  - An inventory entry for `_settled_usage` was correctly added as `BOUNDED` in `tests/fixtures/r3_depth_inventory.json`.
  - Focused boundary tests in `tests/unit/test_claude_usd_budget.py` (`test_a_too_deep_receipt_is_missing_usage_not_a_crash`) verify that deep JSON (> `MAX_STORED_JSON_DEPTH`) returns `None` without crashing, while valid nested JSON at `MAX_STORED_JSON_DEPTH` parses successfully.

### 1.4 Regression & Delta Integrity Check
- **Status: PASS**
- **Analysis:**
  - Long line split at `tests/unit/test_claude_usd_budget.py:190-191` resolves flake8 compliance cleanly without behavioral change.
  - `tasks/LESSONS_LEARNED.md` was condensed by three phrases to accommodate the new hash-scope rule sentence, preserving all existing rules while remaining strictly within the character budget (19,998 of 20,000 characters).
  - No regressions introduced in any touched lines.

---

## 2. Findings Table

| ID | Severity | File:Line | Observed vs Expected | Minimal Fix | Evidence Type |
|---|---|---|---|---|---|
| F-01 | P3 | `tasks/R3_HAIKU_USD_BUDGET_TASK.md:104` | **Observed:** Change table row 1 states `"claude_usd_budget.py" declared after claude_settings.py in ... and qwen21_qualification (BASE_/SERVICE_/HTTP_ lists; the capacity-one list derives)`.<br>**Expected:** `"claude_usd_budget.py"` was only added to `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. `BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES` do not declare it (and should not, as they do not import Claude modules). | Update description in row 1 to specify `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` rather than claiming declaration across `BASE_/SERVICE_/HTTP_`. | reasoned |

*Note: P3 findings are non-blocking advisory records and do not impede acceptance.*

---

## 3. Verdict

**ACCEPT**

All P0–P2 acceptance criteria are met. Hash scopes strictly equal the import closure without widening, the profile golden re-pins are verified, `loads_bounded` fails closed to worst-case charge, and stale evidence is properly identified and documented.
