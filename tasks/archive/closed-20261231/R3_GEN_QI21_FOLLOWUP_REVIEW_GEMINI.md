> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Cross-Family Review: R3-GEN-QI21 Follow-Up (P2 Evidence-Scope and Error-Code Fixes)

Reviewer: Independent Cross-Family Reviewer
Target Delta: Follow-up delta by Codex Sol (`DELTA.diff`) addressing residuals N1–N4 from `FIX_BRIEF.md` and `PRIOR_REVIEW_CLAUDE.md`.
Scope: Static and differential code review of `DELTA.diff`, `src/`, and test specifications within this workspace. No commands executed; no external network or credentials accessed.

---

## 1. Per-Item Status Table

| Item ID | Severity | Description / Scope | Status | Whole Class Closed? | Source Evidence | Test Evidence |
|---|---|---|---|---|---|---|
| **N1** | P2 | Edit evidence digests and comparisons must exclude generation settings and be invariant across all 5 generation states (absent, disabled, qualification, qualified-a, qualified-b). | **FIXED** | **YES** | `src/image_correction/config.py:1747-1749`<br>`src/image_correction/flux2_private_http.py:650`<br>`src/image_correction/images_edit_qualification.py:3785`<br>`src/image_correction/images_edit_served_evidence.py:786,790`<br>`src/image_correction/qwen21_qualification.py:2325`<br>`src/image_correction/wp8_live_process.py:748` | `tests/unit/test_image_generation_followup.py:429-459`<br>`tests/unit/test_image_generation_followup.py:461-494`<br>`tests/unit/test_image_generation_followup.py:496-517`<br>`tests/unit/test_image_generation_followup.py:519-528` |
| **N2** | P2 | Single shared error-code list used by server and client with complete coverage and exact status preservation across boundaries. | **FIXED** | **YES** | `src/image_correction/image_generation.py:63-144`<br>`src/image_correction/image_generation_client.py:15,395,491`<br>`src/image_correction/editor_service.py:36,1600-1601,1685` | `tests/unit/test_image_generation_followup.py:530-585`<br>`tests/unit/test_image_generation_followup.py:588-624`<br>`tests/unit/test_image_generation_followup.py:626-655`<br>`tests/unit/test_image_generation_followup.py:847-855`<br>`tests/unit/test_image_generation_followup.py:858-892` |
| **N3** | P3 | Parent process allowlist in `editor_process.py` must include `output_mode_unsupported`. | **FIXED** | **YES** | `src/image_correction/editor_process.py:814`<br>`src/image_correction/editor_service.py:1685` | `tests/unit/test_image_generation_followup.py:657-689`<br>`tests/unit/test_image_generation_followup.py:847-855` |
| **N4** | P3 | Kill surviving mutant R3 by asserting `transformer_gguf_path` and all individual listener digest fields are strictly bound. | **FIXED** | **YES** | `src/image_correction/managed_service_server.py:513-599` (inventory under test) | `tests/unit/test_image_generation_followup.py:691-757`<br>`tests/unit/test_image_generation_followup.py:779-787`<br>`tests/unit/test_image_generation_followup.py:789-827` |

---

## 2. Detailed Per-Item Review

### N1: Isolation of Edit Evidence from Generation Settings (P2)
- **Problem in Prior Review**:
  - `qwen21_qualification.py:2310-2337`: `http_configuration_sha256` hashed `local.model_dump(mode="json")`, which incorporated `images_generations` (including `evidence_path` and `evidence_sha256`), causing 5 distinct digests across the 5 generation lifecycle states and invalidating Edit HTTP reports when generation state shifted.
  - Sibling: `flux2_private_http.py:647` similarly incorporated `local.model_dump(mode="json")`.
  - `images_edit_served_evidence.py:785-791`: `validate_served_report` compared `report.get("listener")` directly against `listener.model_dump(mode="json")`, coupling served Edit qualification to generation state.
  - Sentence from N072 ("Disabled blocks do not constrain Edit") was untrue for HTTP and served evidence scopes.
- **Source Fix**:
  - `src/image_correction/config.py:1747-1749`: Added `LocalEditorSettings.edit_evidence_projection()`, returning `self.model_dump(mode="json", exclude={"images_generations"})`.
  - `src/image_correction/qwen21_qualification.py:2325`: Replaced `local.model_dump(mode="json")` with `local.edit_evidence_projection()` in `http_configuration_sha256`.
  - `src/image_correction/flux2_private_http.py:650`: Replaced `local.model_dump(mode="json")` with `local.edit_evidence_projection()` in `configuration_sha256`.
  - `src/image_correction/images_edit_qualification.py:3785`: Qualified report writer stores `local.edit_evidence_projection()`.
  - `src/image_correction/images_edit_served_evidence.py:786, 790`: Validator projects current listener via `listener.edit_evidence_projection()` and strips `"images_generations"` from legacy full listener snapshots (`recorded_listener.pop("images_generations", None)`), ensuring backward compatibility with earlier snapshots while preventing generation configuration from constraining Edit evidence.
  - `src/image_correction/wp8_live_process.py:748`: Updated `production_route_facts` to record `listener.edit_evidence_projection()`.
- **Test Evidence**:
  - `tests/unit/test_image_generation_followup.py:429-459` (`test_edit_http_digest_generation_invariance`): Evaluates both `qwen21_qualification.http_configuration_sha256` and `flux2_private_http.configuration_sha256` across all 5 states (`None`, `disabled`, `qualification`, `sha-a`, `sha-b`). Asserts `len(set(digests)) == 1`. Additionally verifies that altering Edit `inference_steps` mutates the digest.
  - `tests/unit/test_image_generation_followup.py:461-494` (`test_edit_served_listener_generation_invariance`): Parametrized across all 5 recorded states and validates against all 5 current states (25 state pairs). Asserts validation passes, and asserts altering Edit `inference_steps` raises `ServedReportError`.
  - `tests/unit/test_image_generation_followup.py:496-517` (`test_edit_report_producers_use_edit_projection`): Uses AST inspection to freeze producer sites in `images_edit_qualification.py` and `wp8_live_process.py`, asserting `.edit_evidence_projection()` is used.
  - `tests/unit/test_image_generation_followup.py:519-528` (`test_edit_projection_preserves_all_shared_and_edit_fields`): Asserts that only `"images_generations"` is excluded, leaving all shared and Edit settings intact.
- **Evaluation**: N072 statement "Disabled blocks do not constrain Edit" is now strictly true. The whole class is **FIXED** and closed.

---

### N2: Shared Server/Client Error Code Vocabulary and Status Mapping (P2)
- **Problem in Prior Review**:
  - The client allowlist `SERVER_ERROR_CODES` in `image_generation_client.py` was incomplete. It lacked `setup_required` (503), the six finite stage codes `qwen_non_finite_*` (500), `request_too_large` (413), `json_required` (415), and `invalid_json` (400).
  - Consequently, server-emitted codes fell back to `(generation_transport_failed, 502, None)`, converting actionable setup and determinism failures into retryable-appearing transport failures.
- **Source Fix**:
  - `src/image_correction/image_generation.py:63-144`: Introduced single canonical `SERVER_ERROR_CODES` frozenset containing all 52 protocol error codes.
  - `src/image_correction/image_generation_client.py:15, 395, 491`: Removed duplicated local allowlist and imported `SERVER_ERROR_CODES` from `image_generation.py`. Both `_bounded_async_transport` and `AsyncImageGenerationClient.generate` map against this shared vocabulary.
  - `src/image_correction/editor_service.py:36, 1600-1601`: Imported `SERVER_ERROR_CODES`. In `create_editor_app:failure`, enforced a closed-fail guard: if an unallowlisted error code is emitted internally, it maps to `500, "runtime_failed", None`, preventing leaking arbitrary internal error strings.
  - `src/image_correction/editor_service.py:1685`: Mapped `"output_mode_unsupported": 502` explicitly in `_service_failure`.
- **Test Evidence**:
  - `tests/unit/test_image_generation_followup.py:530-585, 588-624` (`test_server_codes_preserve_exact_status`): Parametrized across all 54 `(code, status)` pairs (including multi-status codes `generation_binding_mismatch` and `invalid_output`). Uses `openai.DefaultAsyncHttpxClient` with `httpx2.MockTransport` through `_bounded_async_transport`, asserting that `GenerationError.code` and `GenerationError.status` are faithfully preserved without collapsing to `generation_transport_failed`.
  - `tests/unit/test_image_generation_followup.py:626-655` (`test_server_vocabulary_single_source_and_complete`): Asserts `SERVER_ERROR_CODES` in `image_generation_client` and `editor_service` are identical (`is`) to `image_generation.SERVER_ERROR_CODES`. AST sweeps `GenerationError` literal calls across 5 source modules, asserting `emitted <= SERVER_ERROR_CODES` and `QWEN21_FINITE_FAILURE_CODES <= SERVER_ERROR_CODES`.
  - `tests/unit/test_image_generation_followup.py:847-855` (`test_generation_service_worker_status`): Asserts `_service_failure` maps `setup_required` to 503, `output_mode_unsupported` to 502, and all six `qwen_non_finite_*` stages to 500.
  - `tests/unit/test_image_generation_followup.py:858-892` (`test_generation_server_refuses_unknown_error_vocabulary`): Asserts that raising an unallowlisted error code from service returns HTTP 500 `runtime_failed` without exposing internal prompt text.
- **Evaluation**: Single source of truth established and verified. The whole class is **FIXED** and closed.

---

### N3: Parent Process Allowlist for `output_mode_unsupported` (P3)
- **Problem in Prior Review**:
  - `editor_worker.py:337` emits `output_mode_unsupported` when an unhandled image format is decoded, but `editor_process.py:806-827` lacked this code in its allowlist.
  - As a result, the parent raised `EditorWorkerProtocolError`, losing the precise error code and collapsing to generic `runtime_failed` 500.
- **Source Fix**:
  - `src/image_correction/editor_process.py:814`: Added `"output_mode_unsupported"` to the allowlisted error codes in `EditorProcessAdapter`.
  - `src/image_correction/editor_service.py:1685`: Mapped `"output_mode_unsupported": 502` in `_service_failure`.
- **Test Evidence**:
  - `tests/unit/test_image_generation_followup.py:657-689` (`test_parent_preserves_output_mode_error_frame`): Feeds an encoded frame carrying `code="output_mode_unsupported"` through an in-memory `io.BytesIO` stdout double to `EditorProcessAdapter`, asserting it raises `LocalEditorError` with `code == "output_mode_unsupported"` and cleanly joins the IO thread.
  - `tests/unit/test_image_generation_followup.py:847-855` (`test_generation_service_worker_status`): Confirms `_service_failure` preserves `(502, "output_mode_unsupported")`.
- **Evaluation**: The error code is preserved across IPC and service layers. Item is **FIXED** and closed.

---

### N4: Generation Listener Field Inventory Coverage (P3)
- **Problem in Prior Review**:
  - Surviving mutant R3 from Claude Opus 5.5 review removed `"transformer_gguf_path"` from the listener inventory in `generation_listener_digest`, but all tests passed because only `base_url` changes were asserted.
- **Source Fix / Test Coverage**:
  - `tests/unit/test_image_generation_followup.py:691-757`: Explicitly enumerates all 65 top-level fields of `LocalEditorSettings` (`LISTENER_FIELDS`), including `"transformer_gguf_path"` (line 745), artifact repos/revisions/manifests, precision, quantization profiles, topology, and worker lifecycle timeouts.
  - `tests/unit/test_image_generation_followup.py:779-787` (`test_every_generation_listener_field_bound`): Parametrized across all 65 fields; modifies each individually on a copied DTO and asserts `generation_listener_digest(local) != generation_listener_digest(other)`.
  - `tests/unit/test_image_generation_followup.py:789-827` (`test_generation_listener_child_field_bound`): Parametrized across 23 child fields in `qwen_image` and `service`, verifying each child setting is bound into the digest.
- **Evaluation**: Mutant R3 and any omission of listener inventory fields are definitively killed. Item is **FIXED** and closed.

---

## 3. Changed Lines Regression Check (Edit Qualification & Served Evidence)

Every line touched in the delta was inspected for potential regressions against Edit qualification and served evidence:
1. **Scope Integrity**: `edit_evidence_projection()` excludes solely `{"images_generations"}` (`src/image_correction/config.py:1749`). All other fields of `LocalEditorSettings`—including backend, package identity, contracts, device, geometry limits, reference parameters, scheduler settings, and worker budgets—remain strictly bound.
2. **Digest Verification**:
   - `flux2_private_http.py:650` and `qwen21_qualification.py:2325` call `local.edit_evidence_projection()`. Any deviation in Edit settings (e.g., `inference_steps`) alters the hash and refuses mismatched reports.
   - `images_edit_qualification.py:3785` records `local.edit_evidence_projection()` in qualified evidence.
   - `images_edit_served_evidence.py:786,790` validates current `listener.edit_evidence_projection()` against recorded listener (stripping `"images_generations"` from legacy full dumps). Any discrepancy in Edit listener settings continues to raise `ServedReportError("it was recorded with other listener settings")`.
3. **No Hidden Mutations**: No default configurations, schema validation rules, or operational profile settings in `configs/` were modified.

---

## 4. Library API Citations & Verification Status

- **OpenAI Python SDK**:
  - **Version**: `openai 3.13.0` (pinned in project `.venv`, verified in installed package source `_client.py`).
  - **APIs used**: `openai.DefaultAsyncHttpxClient(transport=...)`, `openai.AsyncOpenAI(api_key=..., base_url=..., max_retries=0, http_client=...)`.
  - **Verification status**: Verified. `_make_status_error` unwraps `body.get("error", body)`, which matches the client mapper logic in `src/image_correction/image_generation_client.py:389-392`.
- **HTTP Transport**:
  - **APIs used**: `httpx2.MockTransport(handler)`, `httpx2.Response`, `httpx2.ByteStream`.
  - **Verification status**: Verified in test doubles; standard ASGI / MockTransport contract.

---

## 5. Review Findings

- **P0 Findings**: None.
- **P1 Findings**: None.
- **P2 Findings**: None.
- **P3 Findings**: None.

Total new findings: **0**

---

## 6. Conclusion and Final Verdict

All items N1, N2, N3, and N4 are completely fixed with rigorous source implementations and targeted tests. The Edit evidence digests and comparisons are invariant across generation states while strictly binding all Edit settings. The error-code protocol is unified with full status preservation. Surviving mutant R3 is eliminated.

**Final Verdict**: **PASS** (0 findings)
