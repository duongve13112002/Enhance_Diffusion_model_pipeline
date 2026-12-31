> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review of R3-REF-VERIFY Attempt 2 (`e38fa7dd..5916e2f2`)

- **Reviewer:** `refverify-rereview-g` (Second Reviewer, Gemini model family)
- **Review Mode:** Static reasoned review (command-free workspace adaptation; tests were not executed)
- **Target Delta:** `git diff e38fa7dd 5916e2f2`
- **Verdict:** **ACCEPT**

---

## 1. Findings Resolution Summary

| ID / Finding | Sev | Target Files | Status | Evidence / Resolution Summary |
|---|---|---|---|---|
| **Opus F1** (unverified references reach correction; cap bypass) | **P1** | `src/image_correction/generation_pipeline.py`<br>`src/image_correction/generation_correction.py`<br>`src/image_correction/generation_references.py` | **FIXED** | `_retrieve` now filters returned image bytes to `{r.blob_id: outcome.images[r.blob_id] for r in bundle.references}`. `_frozen_withheld` withholds stored service bundle whenever any member was not kept (`frozen_member_unverified`) or verification failed (`reference_verification_unavailable`), clearing handoff blobs to `{}` and setting echoed IDs to `(None, None)`. InProcess corrector refuses unkept members as defense in depth (`frozen_bundle_unverified`). `_correction_pass_is_bound` enforces decision 286a: refuses pass if `reference_verification_unavailable` is in `facts.job_caps`. |
| **Gemini F-01** (resume mode off -> on bypass) | **P1** | `src/image_correction/generation_pipeline.py`<br>`src/image_correction/generation_resume.py` | **FIXED** | Verified that real configuration digest change on mode switch refuses resume with `config_changed`. Added fail-closed defense-in-depth guard in `_restore_bundle` raising `ResumeRefusedError(REFERENCE_VERIFICATION_MISSING)` if mode != `off`, references exist, and verification record is absent or not `verified`. Added combined ledger digest binding check for caller-enhanced keywords, and foreign ledger/prompt refusal (`resume_retrieval_unavailable`). |
| **Opus F2** (stale priority pin) | **P2** | `tests/unit/test_r3_gen_enhance_deadline.py` | **FIXED** | Renamed `test_the_priority_table_ranks_only_the_managed_vlm_stages_ahead` and updated assertion to `_HEAVY_PRIORITY == {"enhancement": 0, "reference_verification": 0}`. |
| **Decision 286c** (`unknown` verdict handling) | Ref | `src/image_correction/generation_reference_verification.py`<br>`src/image_correction/generation_references.py`<br>`prompts/vlm/generation-reference-verify.md` | **FIXED** | Removed whole-verification failure on `unknown`; `unknown` is now an individual drop outcome (`dropped_reference_unknown`), removing only that reference without a cap (R-225). Strict schema validation remains: malformed JSON, duplicate/missing/extra IDs, or out-of-vocabulary tokens still fail closed (`unavailable`). |
| **F-04 / P3-a** (reply digest cardinality on error) | **P3** | `src/image_correction/generation_reference_verification.py` | **FIXED** | `received[-1:]` slice in `qwen_reference_verifier` and `_Verification.ask` bounds recorded digests to at most one per failed call attempt, preventing `len(reply_sha256s) > calls` validator failure. |
| **P3-b** (surviving ledger mutant) | **P3** | `src/image_correction/generation_reference_verification.py`<br>`tests/unit/test_generation_reference_verification.py` | **FIXED** | Added tests asserting that a ledger with the same prompt but altered requirements is rejected, and caller-enhanced bundles bind the combined ledger digest. |
| **P3-c** (note truthfulness) | **P3** | `docs/note/N085-generation-reference-verification.md` | **FIXED** | Updated note text to accurately document conditional correction reuse, withholding rules, resume refusals, and decision 286a terminal invariants. |
| **Gemini F-02** (config connection lookup) | **P3** | `tests/unit/test_generation_retrieval_config.py` | **CLOSED** | False positive in round 1: stage `verification` is not in `STAGE_TO_ROLE` and always uses primary `vision` connection. Verified `config.py` is byte-identical and pinned with `test_the_verification_stage_checks_the_primary_connection_and_audit_its_role`. |
| **N085 rename** (note collision) | **P3** | `docs/note/` | **FIXED** | N084 deleted; N085 created with index updated in `docs/note/README.md`. |

---

## 2. Retracing Round-1 Probes & Invariants

1. **Conflict Drop Probe (`drop_conflict` on R1):**
   - In `GenerationPipelineService._retrieve`, `bundle` receives `references = (R2, R3)` and `outcome[R1] = dropped_reference_conflict`.
   - Line 2610 returns `{item.blob_id: outcome.images[item.blob_id] for item in bundle.references}`, so `_Pending.images` contains only kept blobs `R2, R3`.
   - In `_correct`, `_frozen_withheld` inspects stored `service_bundle` members `(R1, R2, R3)`. Because `member_blob_ids <= kept` is false (`R1` missing from kept), `frozen_bundle_withheld` returns `FROZEN_MEMBER_UNVERIFIED`.
   - `handoff` is constructed with `service_bundle_bytes=None`, `reference_blobs={}`, `frozen_service_ids=(None, None)`, and `frozen_bundle_withheld="frozen_member_unverified"`.
   - `InProcessGenerationCorrector._frozen` sees `frozen_bundle_withheld is not None` and returns `FrozenBundleInput(retrieved=None, bundle_id=None, bundle_sha256=None, blobs={})`.
   - Expected echo matches `(None, None)`. The correction runs strictly text-only without any dropped reference.

2. **Timeout Drop Probe (`ReferenceVerifierError("timeout")`):**
   - `_verify_references` records cap `reference_verification_unavailable` and empty references `()`.
   - `_retrieve` returns empty images `{}`.
   - In `_correct`, `bundle.reference_verification.status == "unavailable"`, so `_frozen_withheld` returns `REFERENCE_VERIFICATION_UNAVAILABLE`. No blobs or service bytes reach the corrector.
   - **Decision 286a Terminal Barrier:** In `_correction_pass_is_bound`, line 813 explicitly requires `REFERENCE_VERIFICATION_UNAVAILABLE not in facts.job_caps`. Even if correction succeeds and claims `passed=True`, `_correction_pass_is_bound` returns `False`. In `_terminal_for_verdict`, `gate` returns `COMPLETED_UNVERIFIED` and cannot be converted to `COMPLETED`. The job terminates fail-closed as unverified.

3. **Unknown Verdict Probe (Decision 286c):**
   - A reply containing `unknown` for `R2` drops only `R2` as `dropped_reference_unknown` without adding any cap.
   - `R1` and `R3` remain verified. If all references receive `unknown`, the bundle transitions cleanly to `text_only` without cap.

---

## 3. Reader Sweep (Consumers of Retrieved Materials)

We verified every consumer of the retrieved reference materials downstream of the verification stage:
- **Image Generator (`_generate_images` / `_generate`):** Receives `sent_images = tuple(images[item.blob_id] for item in sent_records)` where `images` is the filtered mapping from `_retrieve`. Unkept references cannot reach the generator.
- **Acceptance Verifier (`stages.accept`):** Receives `references = items` constructed via `reference_items(sent_bundle, images, ...)`. Unkept references are omitted.
- **Prompt Composer (`_prepare_prompt`):** Receives `references = bundle.references` and filtered `images`.
- **Stored Artifacts (`"bundle"`, `"reference"`):** Artifact `"bundle"` stores the verified bundle. Artifact `"reference"` writes only `for item in bundle.references:`. Unkept reference blobs are never persisted as individual reference artifacts.
- **Resume Point (`_restore_bundle`):** Restores only references in stored `bundle.references` and validates prompt/ledger/verification records under mode `on`.
- **Stored `"service_bundle"` Artifact:** Stored raw for provenance, but read only by `_correct`, which gates access through `_frozen_withheld`.
- **Correction Handoff (`CorrectionHandoff`):** Passes `reference_blobs={}` and `service_bundle_bytes=None` whenever withheld.
- **Correction Adapter (`InProcessGenerationCorrector._frozen`):** Refuses unkept members with `frozen_bundle_unverified` as defense in depth.
- **Job Conclusion (`_terminal_for_verdict` / `_correction_pass_is_bound`):** Strictly rejects `reference_verification_unavailable` jobs from passing.
- **Job Telemetry (`run.record["retrieval"]["references"]`):** Records `len(bundle.references)` (verified kept count).

The reader sweep is complete and airtight.

---

## 4. Evaluation of Untested Defense-in-Depth Branches

In `GenerationPipelineService._frozen_withheld`:
- `except AutoReferenceClientError: return "frozen_bundle_unreadable"`
- `if service.bundle_id != bundle.service_bundle_id or service.bundle_sha256 != bundle.service_bundle_sha256: return "frozen_bundle_binding_mismatch"`

**Judgment:** Both branches return non-None withheld reason codes, causing `_correct` to withhold the service bundle (`service_bundle_bytes=None`, `reference_blobs={}`, `frozen_service_ids=(None, None)`). They fail completely closed. Because storage layer digest validation runs prior to retrieval, these branches are defense-in-depth safety nets. Their absence of dedicated tests is nonblocking.

---

## 5. Configuration & Literal Audit

- **Configuration Impact:** None. `config.py` and profile files are byte-identical to HEAD.
- **Literal Classification:**
  - Protocol-bound: `frozen_member_unverified`, `dropped_reference_unknown`, `resume_reference_verification_missing`, `frozen_bundle_unverified`, `frozen_bundle_unreadable`, `frozen_bundle_binding_mismatch`, metadata key `frozen_bundle_withheld`.
  - Safety-bound: `received[-1:]` (capping failure evidence cardinality).
  - Defects: None.

---

## 6. Verdict

**ACCEPT.** The attempt-2 delta (`e38fa7dd..5916e2f2`) completely and correctly resolves all P1, P2, and P3 findings from round 1, enforces decisions 286a-c, ensures fail-closed behavior across all downstream consumers, and introduces no regressions.
