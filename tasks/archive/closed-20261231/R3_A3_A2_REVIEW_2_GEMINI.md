> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Delta Re-Review: R3-A3 Attempt 2 (GPT-6 Astra)

- **Reviewer:** Gemini (Independent single-pass review, static source reasoning)
- **Subject:** R3-A3 Correction-side automatic reference retrieval, Attempt 2 delta against Attempt 1 on branch `r3-a3-20261007` (`diff.patch` and full post-change files under `files/`)
- **Key Inputs Reviewed:** `TASK_AND_REPORT.md`, `files/tasks__R3_A3_REVIEW_1.md`, `files/tasks__R3_A3_REVIEW_2.md`, `diff.patch`, and all modified modules under `files/`
- **Scope & Focus:** PM triage list (T1–T11, W1) at class level, user decisions 161e and 162b, evidence binding and retention lifecycle, fail-closed mechanics, configuration audit, tests/mutation coverage, and absence of regressions.

---

## 1. Class-Level Verification of PM Triage Items (T1–T11, W1)

### T1 (R1-F1, P2): AC7 Plan Synthesis for Present-Wrong and Absent Objects
- **Issue in Attempt 1:** Attempt 1 introduced named limit L1 ("no plan synthesis"), causing a present-wrong `mismatch` or absent object with no pre-existing text edit to end as `text_only` / `edit_unplanned` and cap at `NEEDS_REVIEW` without correcting anything.
- **Class-Level Resolution in Attempt 2:**
  - Implemented in [`auto_reference_synthesis.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py):
    - Present-wrong (`mismatch`): Synthesizes one `REPLACE` or `ATTRIBUTE` edit on an existing region of its `ENTITY` (`_synthesize_mismatch`), controlled by `correction.references.synthesize_mismatch_edits` and `mismatch_edit_operation`.
    - Absent object (`absent`): When `correction.references.synthesize_absent_add` is enabled, runs the real Qwen placement pipeline (`_synthesize_absent`) using [`observation_audit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py#L73-L87) primitives (`placement_groups`, `render_placement_prompt`, `validate_placement`, `finalize_placements`, `_append_placement_edit`) under `policy.placement_approval == "approved_scope"`.
    - Preserves receipt binding: Pre-freeze plan synthesis is fully reversible via [`AutoPlanSynthesis`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_evidence.py#L1425-L1470) and [`verify_plan_synthesis`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py#L1098-L1157). Reversing the record restores the exact base plan digest (`base_plan_sha256`), which matches the original Qwen audit receipt in [`correction_gate.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_gate.py#L735-L750).
  - Tested in [`test_auto_reference_synthesis.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_synthesis.py#L221-L277) (`test_a_mismatch_keyword_without_an_edit_gets_one_synthesized_replace_edit_t1`, `test_the_mismatch_operation_follows_configuration_t1`, etc.).
- **Verdict:** **Fixed at class level.**

---

### T2 (R1-F2, P2): AC2 Stated Attributes and Facet Closure
- **Issue in Attempt 1:** Limit L2 sent `facets=()` and rejected all stated facets, allowing semantically contradictory records above the score threshold to be audited only against themselves and pass identity verification.
- **Class-Level Resolution in Attempt 2:**
  - In [`auto_reference_keywords.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_keywords.py#L1951-L1987) (`_stated`): Trusted affirmative `ATTRIBUTE` dependents are extracted as normalized `stated_attributes` and parsed for explicit `name: value` / `name=value` matching `AUTO_FACET_NAMES`. Conflicting values for the same facet name reject the keyword as `query_unsupported`.
  - In [`auto_reference_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_client.py#L1190-L1204) (`_verify_binding`): Verifies that the frozen bundle returns exactly the requested `query_text` and `stated_facets`.
  - In [`auto_reference_audit.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_audit.py#L617-L657): Prompts upgraded to `v02` (`AUTO_REFERENCE_AUDIT_TEMPLATE_ID`, `AUTO_REFERENCE_IDENTITY_TEMPLATE_ID`). Prompt schemas require `reference_consistency` (`consistent`, `contradicts`, `unknown`). The VLM explicitly inspects whether the reference image complies with the keyword's stated attributes.
  - In [`auto_references.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_references.py#L4800-L4835): All participating images (including verifier projections and editor candidates) are audited (`audit_items`, `aggregate_reference_audit`). Contradictory references are refused (`reference_contradicts_prompt`), and unconfirmed or contradictory identities never pass (`finalize_result`).
- **Verdict:** **Fixed at class level.**

---

### T3 (R2-F1 / R1-F4, P3): Image-Naming Detection Replaced with Strict Allowlist
- **Issue in Attempt 1:** The `text_names_image` check used a denylist on English nouns, missed positional phrases ("on the right", "left panel"), non-English nouns ("ảnh 2", "Bild 2"), numeral variations, and split/glued words ("image Ⅻ", "im-age").
- **Class-Level Resolution in Attempt 2:**
  - Implemented in [`auto_reference_safety.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_safety.py#L2893-L2915) via [`free_text_is_safe`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_safety.py#L2893):
    1. Positive lexical allowlist: Evaluates [`positive_text_supported`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_negation.py#L2118-L2148) against `POSITIVE_WORDS | EDITOR_DENIAL_WORDS`. Any unknown natural-language word, script, or symbol immediately returns `False`.
    2. Numeral ban: `_has_numeral` rejects all Unicode numbers (`Nd`, `Nl`, `No`, `unicodedata.numeric`) and CJK ordinals.
    3. Structural & deixis checks: `_skeleton_refuses` and `_raw_refuses` reject spatial and relative deixis (`_DEIXIS`, `_RAW_DEIXIS`, `_CJK_DEIXIS`), glued spellings (`_glued_image_noun`), Roman numerals, and multilingual image nouns.
  - In [`auto_reference_synthesis.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py#L985-L1025): Reference-carrying instructions must match rigid system templates (`INSTRUCTION_TEMPLATES`); all variable text across requirements, edits, and region purposes must pass `free_text_is_safe`.
  - Tested across 70+ adversarial variations in [`test_auto_reference_safety.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_safety.py#L137-L203) (`T3_REFUSED`).
- **Verdict:** **Fixed at class level.**

---

### T4 (R1-F3, P3): Multilingual Negation Allowlist
- **Issue in Attempt 1:** Negative scope detection was bounded to English, Vietnamese, and CJK markers, allowing Latin-script negation in other languages (German, Spanish, French, Italian, Indonesian, Portuguese, Dutch) to pass as affirmative keywords.
- **Class-Level Resolution in Attempt 2:**
  - Implemented in new module [`auto_reference_negation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_negation.py):
    - Replaces open-ended token acceptance with closed affirmative vocabulary `POSITIVE_WORDS` (`POSITIVE_CONTENT_WORDS | ENGLISH_FUNCTION_WORDS`).
    - Dedicated foreign negation lexicon (`FOREIGN_NEGATORS`, `ACCENTED_NEGATORS`, `VIETNAMESE_EXCLUSIONS`, `FOREIGN_FUNCTION_WORDS`, `ELISIONS`).
    - [`clause_negation_proven`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_negation.py#L2239-L2286): Scans every clause holding a query span; if any token is unlisted, foreign, negated, or of unproven polarity, the clause is not proven and extraction excludes the requirement with `negation_scope_unproven` (capping the job).
  - Tested in [`test_auto_reference_negation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_negation.py#L30-L56) across 18 languages.
- **Verdict:** **Fixed at class level.**

---

### T5 (R2-F2, P3): Sub-Read-Timeout Cancellation
- **Issue in Attempt 1:** Cancellation polled only between response chunk iterations. A stalled connection or hung stream waited for the entire `read_timeout_seconds` before returning.
- **Class-Level Resolution in Attempt 2:**
  - Implemented in [`auto_reference_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_client.py#L1078-L1162):
    - `_pending_cancel_watcher`: Hooks httpcore 1.0.9 synchronous connection trace events (`connection.connect_tcp.complete`, `connection.start_tls.complete`) to acquire the active `network_stream` before headers return.
    - `_cancel_watcher`: Watches `cancelled()` while a response stream is active at configurable cadence `cancel_poll_interval_seconds`.
    - `_interrupt`: Immediately calls `raw.shutdown(socket.SHUT_RDWR)` on the underlying socket, unblocking any blocked `recv()` on Windows/Linux, and closes the response context.
    - All watcher threads are strictly joined on exit blocks.
  - Tested in [`test_auto_reference_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_client.py#L555-L570) and [`test_auto_reference_config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_config.py#L504-L510).
- **Verdict:** **Fixed at class level.**

---

### T6 (R2-F3 / R1-F5, P3): D17 Curator Reference Bundle Suppression
- **Issue in Attempt 1:** D17 gate condition was untested and did not recognize schema 0.6 curator `reference_bundle` as explicit references, allowing automatic retrieval to run alongside curator bundles.
- **Class-Level Resolution in Attempt 2:**
  - In [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_production.py#L8897-L8906): Explicitly detects `isinstance(stored_request, CorrectionRequestV06) and stored_request.reference_bundle is not None` and sets `curator_reference_bundle=True` on `CorrectionGateInvocation`.
  - In [`correction_gate.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_gate.py#L5249-L5253): Computes `explicit_references` including `invocation.curator_reference_bundle`, suppressing automatic retrieval.
  - In [`auto_reference_execution.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_execution.py#L1645-L1648): Execution-side fail-closed guard refuses if `evidence.reference_bindings or evidence.reference_images` is present when preparing automatic support.
  - Tested in [`test_auto_reference_stage.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_stage.py#L442-L452) (`test_curator_bundle_flag_prevents_all_automatic_retrieval_t6`).
- **Verdict:** **Fixed at class level.**

---

### T7 (R1-F6, P3): Forged Automatic Edit Binding to REMOVE Operation
- **Issue in Attempt 1:** No test forged a keyword bound to an existing `REMOVE` edit, leaving durable rebinding validation unproven.
- **Class-Level Resolution in Attempt 2:**
  - In [`auto_reference_synthesis.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py#L1206-L1208) (`verify_auto_plan`): Re-verifies all edit operations against allowed operations (`MISMATCH_OPERATIONS`, `ABSENT_OPERATIONS`, `ALWAYS_REFERENCE_OPERATIONS`). `REMOVE` is strictly forbidden.
  - Pinned and tested in [`test_auto_reference_execution.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_execution.py#L320-L325) (`test_forged_remove_binding_is_refused_on_durable_reload_t7`), raising `ReviewedAuthorizationError`.
- **Verdict:** **Fixed at class level.**

---

### T8 (R1-F7, P3): Off-Mode Base-Byte Anchoring
- **Issue in Attempt 1:** Off-mode tests compared HEAD against HEAD dumps rather than base commit bytes.
- **Class-Level Resolution in Attempt 2:**
  - Created [`test_auto_reference_off_golden.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_off_golden.py):
    - Directly pins the SHA-256 digests of all 9 loadable configuration profiles and 3 gate fixtures extracted from base commit `6eb159b`.
    - Asserts that HEAD produces byte-identical configuration and gate review bundle outputs under off mode.
- **Verdict:** **Fixed at class level.**

---

### T9 (R2-F4, P3): Raw VLM Reply Artifact Retention
- **Issue in Attempt 1:** Audit and identity judgements retained only reply SHA-256 digests. Raw reply text was not stored as job artifacts, preventing verification of unparseable or failed Qwen responses.
- **Class-Level Resolution in Attempt 2:**
  - Introduced `AUTO_REFERENCE_REPLY` artifact kind in [`correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs.py#L1372-L1375).
  - In [`auto_reference_artifacts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_artifacts.py#L213-L375): Defines [`StoredReply`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_artifacts.py#L270) (`stage`, `sha256`, `content`), canonical JSON encoding, and [`verify_stored_replies`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_artifacts.py#L376-L391).
  - Captured in [`auto_reference_audit.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_audit.py#L115-L135) and [`auto_reference_synthesis.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_synthesis.py#L825-L842) (`OwnedRawResponse` on both success and `QwenClientError` / `JudgeReplyError`).
  - Stored prior to evidence persistence in [`correction_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_runtime.py#L925-L929) and route execution in [`reviewed_authorizations.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__reviewed_authorizations.py#L6176-L6196).
  - Tested in [`test_auto_reference_artifacts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/tests__unit__test_auto_reference_artifacts.py#L146-L175).
- **Verdict:** **Fixed at class level.**

---

### T10 (R2-F5, P3): Endpoint Port 0 Rejection & Literal Classification
- **Issue in Attempt 1:** Port 0 was accepted in client URL validation, and the 16 KiB error-body bound was misclassified as `protocol-bound`.
- **Class-Level Resolution in Attempt 2:**
  - In [`config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__config.py#L5049-L5051): `validate_knowledge_client_url` explicitly rejects `port == 0` with `ValueError("knowledge client base_url port must be between 1 and 65535")`. Killed mutant M1.
  - In configuration audit table: Reclassified the 16 KiB error-body bound as `safety-bound`.
- **Verdict:** **Fixed at class level.**

---

### T11 (R2-N5, Decision 161e): Reference Image Retention and Purge
- *See detailed evaluation in Section 2 below.*
- **Verdict:** **Fixed at class level.**

---

### W1: Task Documentation Claims Corrected
- **Issue in Attempt 1:** D7, D8, and L4 claims regarding multilingual negation and image noun safety were inaccurate.
- **Resolution in Attempt 2:** Corrected in `tasks/R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md` and `TASK_AND_REPORT.md` (lines 482–488), clarifying that D7, D8, and L4 described superseded attempt-1 implementations and establishing the closed affirmative vocabulary invariants.
- **Verdict:** **Complete.**

---

## 2. Policy Decisions 161e and 162b Implementation & Verification

### Decision 161e: Automatic Reference Image Retention and Purge Lifecycle
- **Specification:**
  1. Purge automatic reference image bytes from the job store when the job ends or rights expire or are revoked, whichever comes first.
  2. Keep hash, record ID, and metadata.
  3. Reload after a purge fails closed and never reuses the purged image.
- **Implementation Inspection:**
  - **Terminal Job Transition Purge:** In [`correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs.py#L1137-L1141) (`CorrectionJobStore.transition`), transitioning to any terminal state invokes `_purge_auto_references_at_job_end(job_id)`.
  - **Physical Purge Integrity:** [`purge_auto_reference_images`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs.py#L1500-L1592) durably writes `AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE` before unlinking. It verifies that each target is a regular file within project root with matching SHA-256 and size; symlinks/junctions/tampered files are rejected and leave the purge marked "started" without writing the completed marker. Unlinks file bytes while preserving database rows, bundle JSON, metadata, and hashes.
  - **Late Write Rejection:** [`add_artifact`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs.py#L1322-L1332) refuses `AUTO_REFERENCE_IMAGE` writes if the job is terminal or has a purge marker.
  - **Read & Reload Fail-Closed:**
    - [`read_artifact`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs.py#L1439-L1443) raises `CorrectionJobStoreError("automatic reference images were purged")`.
    - [`auto_reference_material`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__reviewed_authorizations.py#L6143-L6164) checks `auto_reference_purge_state != "none"` and raises `ReviewedAuthorizationError("automatic reference images were purged")`.
    - When bundle rights have expired (`bundle.expires_at <= self._now()`), it immediately triggers `purge_and_report(self._store, job_id, reason="rights_expired")` and raises `ReviewedAuthorizationError("automatic reference rights have expired")`.
  - **Background & Recovery Sweeps:**
    - [`sweep_auto_reference_retention`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__auto_reference_artifacts.py#L460-L501) sweeps ended jobs, expired bundles, and incomplete purges using keyset pagination (`auto_reference_purge_targets`).
    - Periodic background worker `_maintain_auto_reference_retention` in [`correction_jobs_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__correction_jobs_api.py#L1066-L1085) runs every `retention_sweep_interval_seconds`.
  - **Revocation Delivery:** `POST /v1/correction/jobs/{job_id}/automatic-references/revoke` requires owner authentication and matching ETag, returning 204 only after full physical purge. In-process batch entry point `purge_revoked_references` sweeps by `record_ids`, `rights_policy_ids`, or `blob_ids`.
- **Verdict on 161e:** **Fully implemented, fail-closed, and comprehensively tested.**

---

### Decision 162b: Flag Matrix for ADD and REPLACE/ATTRIBUTE Synthesis
- **Specification:**
  1. `synthesize_absent_add` must be `false` in every tracked profile.
  2. Separate flag for `REPLACE`/`ATTRIBUTE` synthesis (`synthesize_mismatch_edits`, `mismatch_edit_operation`).
  3. No synthesis when flag is off.
- **Implementation Inspection:**
  - **Profile Settings Verified:** Checked all 10 tracked profiles and examples:
    - `configs/dev.yaml`: `synthesize_mismatch_edits: true`, `mismatch_edit_operation: replace`, `synthesize_absent_add: false`, `retention_sweep_interval_seconds: 1.0`
    - `configs/external-sglang-qwen-image-2-1.example.yaml`: same
    - `configs/external-vllm-omni-flux2-klein-9b.example.yaml`: same
    - `configs/external-vllm-omni-flux2-klein.example.yaml`: same
    - `configs/linux-h200.yaml`: same
    - `configs/r1-c06-three-route-evaluation.example.yaml`: same
    - `configs/r1-gemini-planner-e2e.example.yaml`: same
    - `configs/r1-private-flux-evaluation.example.yaml`: same
    - `configs/r1-white-mug-e2e.example.yaml`: same
    - `configs/services/correction.example.yaml`: same
    - Every profile explicitly sets `synthesize_absent_add: false`.
  - **Runtime & Stage Coupling:**
    - [`RuntimeSettings`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__config.py#L5684-L5693) validates that `synthesize_absent_add` requires enabled observation-first placement planning.
    - [`requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a2/files/src__image_correction__requirement_runtime.py#L332-L345) composes `placement_limits` and `placement_transport` only when `synthesize_absent_add` is True.
  - **Testing:** `test_both_switches_in_both_triggers` exhaustively covers all 4 flag combinations across `on_vlm_mismatch` and `always`.
- **Verdict on 162b:** **Fully implemented and tested.**

---

## 3. Comprehensive Multi-Dimensional Quality & Regression Audit

### 3.1 Correctness & Semantics
- **Evidence Binding & Linchpins:** The Qwen audit receipt binds the pre-synthesis audited plan. The review bundle verifies that reversing `plan_synthesis` restores this exact hash. Synthesized entity, region, and edit IDs follow deterministic namespaces (`entity_autoref_k*`, `edit_autoref_k*`), preventing collision.
- **Instruction Composition:** Reference-carrying edit instructions are generated solely from static system templates with validated subject nouns. Plan instructions carrying ambiguous image-naming tokens or deixis are refused before execution.
- **Candidate Summary:** Contains hash-bound evidence without leaking unrequested keys or breaking schema contracts.

### 3.2 Edge & Failure Paths
- **HTTP Streaming Cancellation:** Cancellation via socket shutdown wakes blocked reads immediately without buffering oversized streams.
- **Network Interruptions & Partial Downloads:** Memory buffering prevents partial blobs from being written to disk before SHA-256 and raster header verification.
- **Corrupted/Missing Blobs & Bundles:** Missing or tampered files trigger `AutoReferenceIntegrityError` or `AutoReferencePurgeError`, failing closed to `NEEDS_REVIEW`.
- **Incomplete Purge Recovery:** If a file cannot be unlinked (e.g. `PermissionError`), the purge marker remains "started". The job stays in `auto_reference_purge_targets` for retry, while artifact reads are immediately blocked.

### 3.3 Security, Platform & Secrets
- **Credential Protection:** Bearer keys are loaded only into memory by project Python and passed directly to headers; never logged, hashed in reports, or exposed in tracebacks.
- **Network Boundaries:** `validate_knowledge_client_url` enforces HTTPS for non-loopback endpoints, rejects hostless URLs, port 0, credentials, path/query/fragment components, and requires `allow_remote_endpoint: true` for remote targets.
- **Path Traversal & Links:** File operations normalize paths, assert project root containment, verify `stat.S_ISREG`, and refuse to traverse symbolic links or junctions during purge.

### 3.4 Fail-Closed Behaviour
- Every retrieval failure (`retrieval_unavailable`), audit omission (`audit_unsupported`), contradictory reference (`reference_contradicts_prompt`), unconfirmed identity (`auto_reference_identity_unconfirmed`), or unproven negation (`negation_scope_unproven`) caps the job result at `NEEDS_REVIEW` and never emits `PASSED`.

### 3.5 Configuration Audit
All 5 operational settings introduced or modified in Attempt 2 have been verified against the repository configuration files and tests:

| Setting Path | Type & Validation | Declared Profiles | Override / Failure Test | Literal Classification |
|---|---|---|---|---|
| `correction.references.synthesize_mismatch_edits` | `StrictBool` | Explicitly `true` in all 10 profiles | `test_both_switches_in_both_triggers` | `configurable` |
| `correction.references.synthesize_absent_add` | `StrictBool` (requires observation-first placement) | Explicitly `false` in all 10 profiles | `test_both_switches_in_both_triggers`, `test_add_synthesis_needs_enabled_observation_first_placement` | `configurable` |
| `correction.references.mismatch_edit_operation` | `Literal["replace", "attribute"]` | `"replace"` in all 10 profiles | `test_the_mismatch_operation_follows_configuration_t1` | `configurable` |
| `correction.references.retention_sweep_interval_seconds` | `StrictFloat` (0.0 < x <= 60.0) | `1.0` in all 10 profiles | `test_retention_interval_non_default_override`, `test_retention_interval_reaches_service_lifecycle` | `configurable` |
| `correction.references.knowledge.cancel_poll_interval_seconds` | `StrictFloat` (0.0 < x <= 1.0) | `0.05` in commented service example | `test_cancel_poll_override_reaches_both_connection_watchers` | `configurable` |

No undocumented material defaults or unclassified literals remain.

### 3.6 Tests and Mutation Coverage
- **Regression Suite:** Added 332 tests in Attempt 1 and an additional 260 tests in Attempt 2 (totaling 592 automatic-reference tests), including Property tests for reply roundtrips, negation admission, and numeral detection.
- **Mutation Analysis:** All 6 targeted mutants introduced for Attempt 2 changed lines were killed:
  - M1 (`config.py`: port 0 refusal removed) -> killed by `test_client_url_refusals`.
  - M2 (`auto_reference_synthesis.py`: synthesize regardless of flag) -> killed by `test_both_switches_in_both_triggers`.
  - M3 (`auto_reference_negation.py`: positive vocabulary gate removed) -> killed by unknown-word Hypothesis property.
  - M4 (`correction_jobs.py`: allow reads after purge start) -> killed by failed revocation retry test.
  - M5 (`auto_reference_artifacts.py`: stop after first purge page) -> killed by pagination regression test.
  - M6 (`auto_reference_artifacts.py`: disable reply content/digest binding) -> killed by reply roundtrip/tamper property.
- No surviving mutants on changed lines.

---

## 4. Non-Blocking Notes & Observations

1. **Note (N1 — Non-blocking, Conservative Scope):** In [`auto_reference_safety.py`](file:///D:/Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\review-a3-a2\files\src__image_correction__auto_reference_safety.py#L2900), `positive_text_supported` deliberately restricts language to a narrow vocabulary (`POSITIVE_WORDS`). Valid descriptive words outside this set (e.g. "cerulean scarf", "polka-dot mug") will fail `free_text_is_safe`, refusing automatic reference attachment and capping the job at `NEEDS_REVIEW` with `subject_unsupported`. This is a documented, reversible, fail-closed design decision (Limit L4) prioritizing prompt safety over recall until lexicon expansion in Sprint 4.
2. **Note (N2 — Non-blocking, Artifact Audit on Unreadable Bundle):** In [`auto_reference_artifacts.py`](file:///D:/Project_github\Enhance_Diffusion_model_pipeline\.tmp\agy-work\review-a3-a2\files\src__image_correction__auto_reference_artifacts.py#L488), if a stored bundle JSON is corrupted or fails parsing, `sweep_auto_reference_retention` classifies the purge reason as `rights_unverifiable` and purges the associated blobs. This is appropriate fail-closed behavior to avoid retaining image bytes whose rights cannot be proven.
3. **Note (N3 — Non-blocking, Sandbox Worktree Git Index Lock):** The implementer's final report noted that `git commit` inside the worktree encountered permission denial on `.git/worktrees/r3-a3/index.lock`. All source edits, tests, and configuration files are present in the worktree workspace and represented in `diff.patch`. Staging and committing can be executed cleanly outside the sandbox by the PM.
4. **Note (N4 — Non-blocking, Pre-existing SGLang Config Failure):** `configs/external-sglang-qwen-image-2-1.example.yaml` fails `RuntimeSettings` validation at base `6eb159b` ("Qwen Images Edit route requires its explicit prompt contract"). This is confirmed pre-existing and unrelated to the R3-A3 delta.

---

## 5. Coverage Table

| Dimension | Checked How | Finding / Result |
|---|---|---|
| **Research evidence table** | Inspected `TASK_AND_REPORT.md` (Q1–Q7 + Attempt 2 additions) | Complete; primary sources cited |
| **PM triage items (T1–T11, W1)** | Source review of all 12 triage points across affected modules | All 12 verified fixed at class level |
| **Decision 161e (Retention & Purge)** | Inspected `correction_jobs.py`, `auto_reference_artifacts.py`, `reviewed_authorizations.py` | Complete; purge on end/expiry/revoke, reload fails closed |
| **Decision 162b (Synthesis Flags)** | Inspected `config.py`, all 10 profiles, `auto_reference_synthesis.py` | Complete; `synthesize_absent_add: false` everywhere, separate mismatch switch |
| **AC1: Default off inertness** | Inspected `test_auto_reference_off_golden.py` and base-byte pins | Verified; byte-identical to base `6eb159b` |
| **AC2: Keywords and query** | Inspected `auto_reference_keywords.py`, stated facets, CJK/multilingual handling | Verified; positive allowlist, A2 facet closure |
| **AC3: Client contract** | Inspected `auto_reference_client.py` (HTTPS, digests, streaming limits, 410, cancellation) | Verified; socket interrupt watcher added |
| **AC4–6: Resolutions and audit** | Inspected `auto_reference_audit.py`, multi-image consistency, reply retention | Verified; `v02` templates, consistency questions added |
| **AC7: Trigger & Synthesis** | Inspected `auto_reference_synthesis.py` (present-wrong REPLACE/ATTRIBUTE, absent ADD) | Verified; reversible synthesis records |
| **AC8: Route Allocation** | Inspected `auto_references.py` (`allocate_references`, tie-breaking, caps) | Verified; no regressions |
| **AC9: Cloud boundary & Expiry** | Inspected destination filtering and rights horizon checks | Verified; cloud drops, expiry purges |
| **AC10: Identity verification** | Inspected candidate identity judgement and consistency checking | Verified; unconfirmed/contradictory caps at `NEEDS_REVIEW` |
| **AC11: Prompt safety** | Inspected `auto_reference_safety.py` (`free_text_is_safe`, deixis, numerals) | Verified; allowlist replaces denylist |
| **AC12: Evidence & Hash scopes** | Inspected candidate summary keys, hash tuples in 4 qualification modules | Verified; 3 new modules added to scopes |
| **AC13: Tests & Mutants** | Inspected test suites, ATK table, 6 killed mutants (M1–M6) | Verified; full mutant kill on changed lines |
| **AC14: Concurrency & Lifecycle** | Inspected watcher thread lifecycles, store locks, non-abandonable execution | Verified; threads joined, clean socket shutdown |
| **Security & Secrets** | Inspected `.secrets/` handling, token logging guards, URL validation | Clean; no leaks, port 0 rejected |
| **Fail-closed behaviour** | Inspected all error/refusal paths across stage, registry, and routes | Verified; all gaps cap at `NEEDS_REVIEW` |
| **Configuration audit** | Row-by-row inspection of 5 new settings + profile values + literal categories | Clean; all rows valid and override-tested |
| **Docs & Contracts** | Inspected task briefs, handoff, implementation notes, W1 corrections | Clean; accurate and synchronized |

---

## Verdict

READY

