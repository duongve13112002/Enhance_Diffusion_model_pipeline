> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review of R3-REF-VERIFY Attempt 1 (High-Risk: Evidence Binding & VLM Gate)

- **Reviewer:** `refverify-review-g` (Second Reviewer, Gemini model family)
- **Role:** Independent review of R3-REF-VERIFY attempt 1 (`git diff 3a929196 e38fa7dd`)
- **Review Mode:** Static reasoned review (CPU/command-free workspace adaptation; tests were not executed)
- **Verdict:** **RETURN** (blocked by P1 defect under Open Question 6: unverified reference pass on resume)

---

## 1. Findings Summary

| ID | Sev | Category | File:Line | Bug Class | Title / Summary |
|---|---|---|---|---|---|
| F-01 | **P1** | Fail-Closed / Resume | `src/image_correction/generation_pipeline.py:2038`, `1976` | State restoration authorization bypass | Resuming past retrieval with mode `on` allows unverified references from mode `off` to pass |
| F-02 | **P3** | Configuration | `src/image_correction/config.py:7300` | Conditional routing check | Non-verification stage branch check bypasses custom connection lookup for `verification` stage |
| F-03 | **P3** | Documentation | `docs/note/N084-generation-reference-verification.md:1`, `README.md:179` | Metadata collision | Note ID `N084` collides with parallel implementer A's planned `N084` |
| F-04 | **P3** | Protocol / Verification | `src/image_correction/generation_reference_verification.py:155`, `generation_references.py:1328` | Error evidence cardinality | Multiple raw responses on failed call could violate `len(reply_sha256s) <= calls` validator |

---

## 2. Detailed Findings

### Finding F-01 (P1 - Blocking): Resume with Mode "On" Allows Unverified References from Mode "Off" to Pass

- **Severity:** P1 (Blocking - causes false pass / unverifiable result pass).
- **File & Line:** `src/image_correction/generation_pipeline.py:2038` (`_restore_bundle`) and `generation_pipeline.py:1974-1996` (`_resume_point`).
- **Exact Probe:**
  1. A job is submitted and executed with `retrieval.reference_verification.mode: "off"`. Retrieval acquires reference images. Because mode is `off`, `_verify_references` sets `run.record["reference_verification"] = {"status": "off"}` and returns `bundle` unmodified without any verification record (`bundle.reference_verification is None`).
  2. The unverified bundle is persisted to the store as artifact `"bundle"`.
  3. The job is interrupted (service shutdown or crash) while in state `ENHANCING` or `GENERATING`.
  4. The service restarts with configuration updated to `retrieval.reference_verification.mode: "on"`.
  5. The job is claimed and resumed.
- **Observed vs Expected:**
  - *Observed:* `_resume_point` calls `_restore_bundle`, which calls `read_verified_bundle`. Because `reference_verification` on `GenerationReferenceBundleBody` excludes `None` values on dump, the stored bundle deserializes cleanly. `_restore_bundle` does NOT check whether `self._settings.retrieval.reference_verification.mode == "on"` when `bundle.reference_verification is None`. `_resume_point` returns an execution point at `enhancing` or `generating` using the restored unverified bundle. The runner passes the unverified reference images to the generator (`sent_images`), performs generation, and enters acceptance verification (`accept`). The acceptance verdict produces `cap_reasons: ()` and `status: PASSED_AUTOMATED_CHECKS`. `_terminal_for_verdict` sees matching empty caps and issues `COMPLETED` (pass).
  - *Expected:* Under `mode: "on"`, no unverified reference may ever reach the generator or be awarded a pass. If a resumed job re-enters with unverified references, `_restore_bundle` must reject the bundle (raising `ResumeRefusedError(RETRIEVAL_UNAVAILABLE)`), forcing the job to fail closed or restart from `planning` where verification will run.
- **Impact:** Direct breach of R-250 and the foundational quality rule: "unverifiable results never pass, and false passes are minimized." Conflicting or negated reference images from an unverified run can pass acceptance checks on resume.
- **Minimal Fix:**
  In `GenerationPipelineService._restore_bundle` (`src/image_correction/generation_pipeline.py`), assert that when reference verification is active, any restored bundle containing references must be verified:
  ```python
  if (
      self._settings.retrieval.reference_verification.mode == "on"
      and bundle.references
      and (
          bundle.reference_verification is None
          or bundle.reference_verification.status != "verified"
      )
  ):
      raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
  ```
- **Bug Class & Siblings Probed:**
  - *Bug Class:* State restoration authorization bypass / incomplete resumption guard.
  - *Siblings Probed:*
    - *Correction handoff (`_correct`):* Probed `pending.bundle`. Passed; correction consumes the bundle stored after `_verify_references`.
    - *Resume with mode "off" after mode "on":* Probed; the bundle was already verified and filtered before storage, so conflicting references were already removed. Safe.

---

### Finding F-02 (P3 - Advisory): Asymmetric Stage Connection Lookup in Config Validator

- **Severity:** P3 (Advisory).
- **File & Line:** `src/image_correction/config.py:7300-7303`.
- **Exact Probe:**
  Configure a custom VLM connection where `self.vlm.descriptor("verification").connection = "vision_custom"`, with `verification.vlm_stage = "verification"`.
- **Observed vs Expected:**
  - *Observed:* Line 7300 checks `if verification.vlm_stage != "verification" and self.vlm is not None:`. Because `vlm_stage == "verification"`, this branch is skipped and `vision` remains `self.vision` instead of looking up `self.vlm.connections["vision_custom"]`.
  - *Expected:* If `self.vlm` is present, it should unconditionally resolve `connection = self.vlm.descriptor(verification.vlm_stage).connection` and check against that connection's `VisionSettings`.
- **Impact:** Minimal in committed profiles where `verification` uses `vision`, but fails to inspect custom connection limits if `vlm_stage: verification` points to an aliased connection.
- **Minimal Fix:**
  ```python
  if self.vlm is not None:
      connection = self.vlm.descriptor(verification.vlm_stage).connection
      if connection != "vision":
          vision = VisionSettings.model_validate(self.vlm.connections[connection])
  ```
- **Bug Class & Siblings Probed:**
  - *Bug Class:* Asymmetric conditional stage resolution.
  - *Siblings Probed:* Checked `_validate_generation_enhancement` (lines 7372-7377), which handles connection lookup cleanly without the stage name inequality guard.

---

### Finding F-03 (P3 - Advisory): Note Number Collision on N084

- **Severity:** P3 (Documentation / Coordination).
- **File & Line:** `docs/note/N084-generation-reference-verification.md:1`, `docs/note/README.md:179`.
- **Exact Probe:** Inspection of task brief and git history. Note `N084` collides with parallel implementer A's planned note N084.
- **Observed vs Expected:** Both worktrees chose `N084`.
- **Impact:** Merge conflict in `docs/note/README.md` and file collision upon batch integration.
- **Minimal Fix:** PM renumbers this note to `N085` (or next free slot) and updates the index table in `docs/note/README.md` and links in `tasks/R3_REF_VERIFY_TASK.md`.
- **Bug Class & Siblings Probed:** Worktree document index collision.

---

### Finding F-04 (P3 - Advisory): Error Reply Digest Cardinality Validator

- **Severity:** P3 (Advisory / Protocol edge case).
- **File & Line:** `src/image_correction/generation_reference_verification.py:155`, `src/image_correction/generation_references.py:1328`.
- **Exact Probe:** `qwen_reference_verifier` wraps a client error where `error.raw_responses` contains multiple `OwnedRawResponse` objects (e.g. from retried calls or multiple repair cycles).
- **Observed vs Expected:**
  - *Observed:* `error.reply_sha256s` receives all digests from `error.raw_responses`. `self.reply_sha256s.extend(...)` adds them to the record. If more than 1 raw response is added on a single call failure, `len(self.reply_sha256s) > self.calls`. In `GenerationReferenceVerificationRecord.validate_record`, line 1328 enforces `if len(self.reply_sha256s) > self.calls: raise ValueError("more reply digests than calls")`.
  - *Expected:* The error path should gracefully record available failure evidence without failing record validation.
- **Impact:** Causes an unexpected `ValueError` in `apply_reference_verdicts` when constructing an `unavailable` record, falling back to `orchestrator_error` with `calls=0, reply_sha256s=()`, losing the real VLM failure error code.
- **Minimal Fix:** In `_Verification.ask`, append at most one digest per failed call attempt, or relax `validate_record` for `status == "unavailable"` to permit retry digests.
- **Bug Class & Siblings Probed:** Cardinality invariant mismatch between client retry behavior and data model validator.

---

## 3. Systematic Verification & Coverage Matrix

| Area | Requirement / Invariant | Status | Reasoned Evidence |
|---|---|---|---|
| **1. Binding** | Each verdict bound to exact reference sha256 (`blob_id`), request digest, and VLM model | **PASS** | `GenerationReferenceVerdictRecord` binds `reference_asset_id` and `blob_id`. `_bind_request` checks prompt SHA-256 against `bundle.original_prompt_sha256` and ledger. `GenerationReferenceVerificationRecord` binds `template_sha256`, `request_sha256`, `ledger_sha256`, `retrieved_bundle_sha256`, and `vlm_model`. |
| | Reordered, duplicated, missing, extra, or unknown ID fails closed | **PASS** | `parse_verdicts` uses `loads_bounded` with `unique` key checker, verifies `len(entries) == len(reference_ids)`, enforces `set(entry) == {"reference_id", "verdict", "reason"}`, ensures `reference_id in known` and `reference_id not in result`, and checks `set(result) == known`. |
| | No verdict reused across jobs | **PASS** | No caching layer exists. Verification runs inside `GenerationPipelineService._retrieve` per job. Job ID is bound to `owner_run_id`. |
| | Stored bundle is verified bundle; reuse in correction | **PASS** | `_retrieve` calls `_verify_references` before persisting artifacts. Only kept references are written to `_store`. `generate_then_correct` receives `pending.bundle` (the verified bundle). |
| **2. Fail-Closed Paths** | Parse failure, timeout, partial reply, cancellation, overrun never keep a reference | **PASS** | All failures in `_Verification.ask` return failure code string; `apply_reference_verdicts` with `verdicts=None` drops all references (`dropped_reference_unverified`), clears `references`, and adds `reference_verification_unavailable`. Overrun in `_stage` returns `stage_timeout` and caps. Cancel re-raises `CancelledError` cleanly without cap. |
| | Cap `reference_verification_unavailable` never reported as a pass | **PASS** | Added to `CAP_REASONS`. `_verdict_gate` checks `if facts.job_caps: return FAILED("verdict_cap_mismatch")`. Single writer `_terminal_for_verdict` cannot award `completed`. |
| | Open Question 6: Mode off resumed with mode on | **FAIL** | **Finding F-01**: `_restore_bundle` restores unverified bundle without check; runner generates with unverified references and can conclude `completed`. |
| **3. Semantics** | Request text verbatim in any language without keyword/word-list logic | **PASS** | `request_text` dumped with `ensure_ascii=False` into JSON data payload. System prompt instructs VLM to treat payload as data, never instruction. No keyword filtering or word lists. |
| | R-225 drop handling | **PASS** | Drops are `dropped_reference_conflict` or `dropped_reference_off_concept`. Neither is in `_CAP_REASON_BY_OUTCOME`. Dropping all references leaves `text_only` without cap. |
| | R-232 Gemini text-only is `not_applicable` | **PASS** | `_verify_references` checks `not bundle.references`: records `{"status": "not_applicable"}` without calling VLM. |
| | Prompt injection cannot force keep | **PASS** | Request text is serialized inside JSON data string. Strict JSON schema enum only allows verdicts; parser rejects out-of-schema or free-text injections. Fake reply with `unknown` drops all. |
| **4. Lifecycle & Concurrency** | Heavy slot and GPU lease on 8 GB, with unload | **PASS** | `_verify_references` calls `_stage(..., heavy=True)`. `_HEAVY_PRIORITY["reference_verification"] = 0`. Leases released on block exit. `qwen_reference_verifier` uses `with client_context() as client:`, leasing and releasing managed client per call. |
| | Concurrent jobs | **PASS** | `verify_generation_references` holds no mutable module state. Every call binds `owner_run_id` to `context.job_id`. Independent verification confirmed by design. |
| | Deadline accounting and timing telemetry (R-249) | **PASS** | `_stage` appends timeline entries with start/finish monotonic times and `overrun` flag. `ProductionGenerationStages.verify_references` sets per-call timeout to `min(stage_end, context.deadline_monotonic) - time.monotonic()`. `GenerationPipelineSettings` validates that stage timeouts fit `job_seconds`. |
| **5. Protocol** | Multi-image chunking against VLM limits | **PASS** | `_Verification.ask` chunks by `max_references_per_call`. `RuntimeSettings._validate_generation_reference_verification` checks that `max_references_per_call * image_max_tokens + max_output_tokens < per_slot_context` and image bytes fit `max_total_image_bytes`. |
| | Bounded JSON parsing with depth inventory | **PASS** | `parse_verdicts` uses `loads_bounded` with `max_depth=MAX_REQUEST_JSON_DEPTH` and `parse_constant=reject_constant`. Added to `tests/fixtures/r3_depth_inventory.json` as `BOUNDED`. |
| | Prompt contract under `prompts/` | **PASS** | `prompts/vlm/generation-reference-verify.md` created; system text matches `_SYSTEM` and `GENERATION_REFERENCE_VERIFY_TEMPLATE_SHA256`. Row added to `prompts/README.md`. |
| **6. Config Audit** | Every field validated, explicit profile required, on in profiles, no hidden defaults | **PASS** | `GenerationReferenceVerificationSettings` has 6 required fields without defaults, validated with `require_explicit_profile`. All 6 tracked profiles set `mode: "on"`. Override, refusal, and fit tests implemented. All literals classified. |
| **7. Evidence** | Qualification scope check (`test_evidence_hash_scopes.py`) | **PASS** | `generation_reference_verification.py` is not imported by `config.py` or existing scoped modules, keeping existing top scopes stable. It should remain outside existing scopes until generation pipeline qualification is executed. |
| **8. Docs** | Docs match code; Note N084 collision recorded | **PASS** | Architecture, behavior, and configuration match code. Note collision recorded in **Finding F-03**. |
| **9. Tests** | Test suite completeness & regression testing | **PASS** | Comprehensive unit, pipeline, and Hypothesis property tests provided. Mutants M1-M8 documented. Tests reviewed statically per workspace constraints. |

---

## 4. Hash Scope Judgment (`tests/unit/test_evidence_hash_scopes.py`)

- **Question:** Should `generation_reference_verification.py` be in a qualification scope?
- **Judgment:** **No, not at this time; but YES, when the generation pipeline routes are qualified.**
- **Reasoning:**
  1. The existing top qualification scopes in `test_evidence_hash_scopes.py` (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`) cover standalone image generation and correction HTTP routes. None of the `generation_*` pipeline modules (`generation_pipeline.py`, `generation_references.py`, `generation_retrieval.py`, etc.) are included in those scopes, as generation pipeline qualification is pending the live R3 GPU runs (R-233, decision 280).
  2. Because `config.py` does not import `generation_reference_verification.py` (it only defines `GenerationReferenceVerificationSettings` with primitives), the new module does not enter the import closures of existing scopes. Adding it to an existing editor scope would falsely invalidate unrelated manifests.
  3. When dedicated qualification scopes for the full generation pipeline are established by the PM, `generation_reference_verification.py` **must** be included in that closure, because it directly mutates the reference image roster delivered to the diffusion models and stamps cryptographic verification records into the evidence bundle.

---

## 5. Required Actions Before Acceptance

1. **Fix F-01 (Blocking):** Update `_restore_bundle` in `src/image_correction/generation_pipeline.py` to raise `ResumeRefusedError(RETRIEVAL_UNAVAILABLE)` if `settings.retrieval.reference_verification.mode == "on"`, `bundle.references` is non-empty, and `bundle.reference_verification` is missing or not verified. Add a test in `test_generation_reference_verification_pipeline.py` asserting that resuming an unverified bundle under `mode: "on"` fails closed.
2. **Address F-02 (Advisory):** Adjust `_validate_generation_reference_verification` in `src/image_correction/config.py` to remove `verification.vlm_stage != "verification"`.
3. **Resolve F-03 (Coordination):** Coordinate with the PM to renumber `N084` to `N085` to avoid collision with implementer A.
4. **Address F-04 (Advisory):** Bound `reply_sha256s` extension on failed calls to at most one digest per call attempt.
