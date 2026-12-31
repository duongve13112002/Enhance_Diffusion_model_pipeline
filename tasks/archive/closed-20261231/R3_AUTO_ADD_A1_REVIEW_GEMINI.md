> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-AUTO-ADD and R3-ADD-REVIEW-PAGE (Attempt 1)

**Reviewer Model Family:** Gemini (Independent First Reviewer)  
**Date:** 2026-10-11  
**Scope:** R-163, R-189, R-190, R-193, R-194, R-195; Decisions 202d, 215, 216, 264, 273  
**Target Branch / Commit:** `r3-autoadd-20261011` at `08bd7b62`  
**Verdict:** **RETURN** (blocked on 1 P2 finding; see findings below)

---

## Executive Summary

The implementation introduces automatic placement for `ADD` operations (`R-193`, `R-194`) in `review.mode: automatic`, bypassing the human F4 placement fork (`R-070`/`R-074`) by persisting an `AutomaticPlacementRecord` (actor `automatic-mode`, schema `correction-automatic-placement-v1`) and settling terminal candidate jobs as `completed_unverified` with reason `placement_final_count_required` (never `passed`). It also provides an offline static HTML review page (`R-163`) containing cryptographic digest bindings and data URIs without interactive forms, scripts, or write-backs.

The architecture cleanly decouples the automatic path from human attestation records:
1. `AutomaticPlacementRecord` is strictly validated and cannot be decoded by F4 attestation readers.
2. Authority resolution in `ReviewedExecutionRegistry` re-derives all proposal geometry and limit constraints from stored `PLANNING_EVIDENCE` and live settings.
3. Operator minting in `correction_review_operator.py` binds to the stored planning receipt rather than human lineage.
4. Jobs are restricted to a single candidate route (`ordered_service_ids[0]`).

However, the unquantified plural check relies on an English-only morphological suffix heuristic (`last.endswith("s")` and English irregular plurals). In multilingual environments—specifically Vietnamese prompts such as `"thêm những quả táo"`—the check fails to detect unquantified plurals. Because C2 defaults unquantified targets to `required_total = 1`, the system silently guesses a count of 1 and places a single object instead of terminating terminal (`automatic_add_count_unquantified`). This fails open, violating PM Decision 3 and CLAUDE.md / AGENTS.md Sections 1 and 10. This is classified as **P2** and blocks completion.

---

## Detailed Evaluation by Domain

### 1. Authorization and Authority Binding
- **Human Attestation Isolation:** `AutomaticPlacementRecord` uses dedicated schema literal `correction-automatic-placement-v1`, media type `application/vnd.image-correction.automatic-placement+json;version=1`, and domain tag `image-correction/automatic-placement/v1\0`. It is never written as `PlacementAttestationRecord`, `PlacementSourceAttestation`, or `PlacementFinalCountAttestation`. Attempting to decode it using F4 decoders fails closed (`test_automatic_record_is_not_decodable_as_a_human_attestation`).
- **Replay / Tamper Prevention:** `ReviewedExecutionRegistry._verified_automatic` re-derives `DerivedSelection` directly from the immutable `PLANNING_EVIDENCE` artifact and live `config_sha256`. If the record's fields, job ID, actor ID, or limits differ in any byte from the fresh derivation, `verify_stored_record` raises `AutomaticPlacementError(REASON_PROPOSAL_INVALID)` (`test_tampered_record_fails_closed`, `test_record_replayed_on_another_job_fails_closed`).
- **Receipt Re-derivation:** `_verify_automatic_placement_receipt` extracts `placement_receipt` from stored `PLANNING_EVIDENCE`, verifies that its request ID, source hash, original prompt hash, and plan hash match the stopped plan, and then executes `_verify_planner_receipt` (validating planner model identity and the on-disk response artifact hash under `output_dir/vlm`). Stale or mismatched stopped plan hashes are rejected (`test_a_receipt_for_another_stopped_plan_refuses_the_mint`).
- **Foreign / Human Minting Refusal:** `register_human_reviewed_plan` explicitly detects `CorrectionArtifactKind.AUTOMATIC_PLACEMENT` and aborts if `not automatic` (`test_a_person_cannot_register_a_plan_for_an_automatic_add`).

### 2. Outcomes and Job Lifecycle
- **Unverified Completion:** Candidate jobs are recognized via `candidate_coordinator._is_placement_job(job_id)`. `_requires_final_count` evaluates to `True`, ensuring gate G17 transitions the job to `completed_unverified` with `passed_automated_checks = False`. No automatic ADD job can transition to `COMPLETED` (`test_an_automatic_placement_job_runs_one_route_and_ends_unverified`).
- **Terminal Refusals:** Refusals during acceptor settlement raise `AutomaticRefusal("G02", ...)` and transition directly to `FAILED` with fine-grained reason codes (e.g., `automatic_add_count_mismatch`, `automatic_add_protected_overlap`), never resting in `NEEDS_REVIEW`.
- **Observer Isolation:** Terminal observer execution (`observe_terminal_job`) is wrapped in `try/except Exception` in `run_candidates`. Any filesystem or rendering failure is logged without mutating the job's terminal state (`test_a_failing_observer_never_changes_the_settled_job`).

### 3. Geometry and Protected Overlap
- **Coordinate Systems & Units:** Wire boxes are parsed on the canonical 0..1000 integer grid. Box area is computed as a normalized area fraction. Box aspect ratio is computed strictly in outward-rounded source pixels using canonical, EXIF-normalized `request.source_size` (`test_aspect_uses_pixels_not_normalized_units`, `test_portrait_and_landscape_sizes_are_not_swapped`).
- **Pairwise Disjointness:** Checked in outward-rounded pixel coordinates using `_rectangles_intersect`. Touching boxes (`x1 == x0`) do not intersect, but any 1-pixel overlap is rejected with `automatic_add_boxes_overlap` (`test_accepted_selections_are_pairwise_disjoint_in_pixels_property`).
- **Protected Mask Overlap:** Protected keep boxes from C2 (`decision.protected`) are outward-rounded into pixel bounds. Any pixel rectangle intersection between candidate placement and protected bounds raises `automatic_add_protected_overlap`. Because protected masks in the ADD pipeline are binary rasterizations of keep boxes generated at source size (`protected_mask_pngs`), outward-rounded rectangle intersection is mathematically equivalent to zero overlap with any non-zero mask pixel (`test_protected_overlap_of_any_pixel_is_refused`).

### 4. Counts, Ordinals, and Plurals
- **Cardinal Counts & Cap:** Quantified requests proposed by VLM must match `group.required_total - reply.visible_count` exactly (`REASON_COUNT_MISMATCH`) and must not exceed `limits.max_placements` (`REASON_COUNT_ABOVE_CAP`).
- **Ordinal Requests:** R-195 specifies that ordinal requests (e.g., "add a second mug") give exactly the requested number of placements. The implementer terminates ordinal requests at G02 (`automatic_add_count_unquantified` or `automatic_add_proposal_invalid`) via Assumption A7. This narrows R-195, but because it terminates terminal without guessing a count, it is an acceptable fail-closed residual.
- **Unquantified Plurals in Multilingual Contexts:** The lexicon in `_is_unquantified_plural` relies strictly on English word forms (`last.endswith("s")` and 9 English irregular plurals). In non-English prompts (such as Vietnamese prompts common in the repository, e.g., `"thêm những quả táo"`), `_is_unquantified_plural` evaluates to `False`. C2 defaults `required_total = 1`, and the pipeline proceeds to guess 1 instance and place it. This fails open and constitutes a blocking defect (Finding 1).

### 5. Review Page (R-163)
- **Security & XSS:** `_text()` applies `html.escape(..., quote=True)` to all user-controlled strings (job ID, prompt, reasons, candidate labels). `Content-Security-Policy` is strict (`default-src 'none'; img-src data:; style-src 'unsafe-inline'`). No `<script>`, `<form>`, `<link>`, or event handlers are emitted (`test_page_escapes_every_text_value`, `test_html_escaping_property`).
- **Path Confinement:** The run directory is verified via `resolved.project_paths.resolve(request.output_dir, approved_directories={"runs"})`. The output page path verifies `target.parent == run_dir` (`test_a_run_directory_outside_the_project_is_refused`, `test_a_page_name_that_leaves_the_run_directory_is_refused`).
- **Data Binding & Integrity:** Embedded images are inline base64 data URIs. Their digests must match `record.source_sha256` and the candidate artifact SHA-256 (`test_page_refuses_an_image_whose_digest_differs_from_the_bound_hash`).

### 6. Configuration & Audit
- **Zero Hidden Defaults:** `AutomaticAddSettings` enforces `require_explicit_profile`, requiring all 8 fields to be present in YAML configuration (`test_a_missing_value_is_refused_not_defaulted`).
- **Cross-Validation:** `RuntimeSettings.validate_placement_planning` validates that `automatic_add.max_placements <= placement_planning.max_added_instances` and area fraction bounds stay within `placement_planning` bounds.
- **`max_added_instances` Side Effects:** Raising `max_added_instances` from 2 to 3 across 4 profiles (`dev.yaml`, `linux-h200.yaml`, `correction.example.yaml`, `r3-gen-8gb.example.yaml`) allows both human F4 and automatic proposals to add up to 3 objects. This change is provisional under User Decision 273 and covered by regression tests.

---

## Findings

### Finding 1 (P2 - BLOCKING): English-only plural heuristic in `_is_unquantified_plural` fails open on Vietnamese / multilingual prompts
- **Severity:** P2
- **Location:** [automatic_placement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-review/src/image_correction/automatic_placement.py#L363-L386)
- **Concrete Input:** User prompt: `"thêm những quả táo vào đĩa"` (target: `"quả táo"` or `"những quả táo"`).
- **Observed vs Expected:**
  - *Observed:* `words = target.split()` has `last = "táo"`. `"táo"` does not end in `"s"` and is not in `_IRREGULAR_PLURALS`. `_is_unquantified_plural` returns `False`. C2's `_bind_group` finds no integer in `trusted_count`, so it defaults `required_total = 1`. The VLM proposes 1 apple box. The selection passes validation and places 1 apple, silently guessing a count of 1.
  - *Expected:* Per PM Decision 3 ("Unquantified plural ('add apples'): terminal per R-190 with a specific reason code; never guess a count") and CLAUDE.md / AGENTS.md Section 10 ("Do not build the core around clothing slots or exact keyword matching"), unquantified plural requests must terminate terminal with `automatic_add_count_unquantified`.
- **Impact:** Semantic failure-open in multilingual / Vietnamese operation. The system hallucinates a singular count for an unquantified plural request and executes the placement, violating the core invariant.
- **Minimal Fix:** Either:
  1. Expand plural detection to inspect common non-English plural markers (e.g., Vietnamese `"những"`, `"các"`, `"vài"`, `"mấy"`) in `ledger.requirements[index].text` or `group.target`, or
  2. Fail closed: in `derive_selection`, if `trusted_count` returns `None` and the text does not contain an explicit singular marker (e.g., `"a"`, `"an"`, `"one"`, `"1"`, `"một"`), treat the count as unestablished and raise `AutomaticPlacementError(REASON_COUNT_UNQUANTIFIED)`.
- **Bug Class:** Semantic parsing / Multilingual localization defect.
- **Siblings:** C2 `trusted_count` parser in `observation_audit.py`.

---

### Finding 2 (P3 - NON-BLOCKING): Potential unhandled `StopIteration` if `placement_regions` is empty
- **Location:** [automatic_placement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-review/src/image_correction/automatic_placement.py#L460-L464)
- **Concrete Input:** An assembled plan where `placement_regions` contains 0 regions (e.g. malformed regeneration output).
- **Observed vs Expected:**
  - *Observed:* `host_ids = {item.parent_region_id for item in placement_regions}` is an empty set. `len(host_ids) > 1` is `False`. The next line executes `host_region_id = next(iter(host_ids))`, which raises `StopIteration`. Because `accept_automatic_placement` catches `AutomaticPlacementError` and `ValueError`, an unhandled `StopIteration` escapes to the runtime.
  - *Expected:* Raise `AutomaticPlacementError(REASON_PROPOSAL_INVALID)` cleanly.
- **Impact:** If `placement_regions` is empty, unhandled exception escapes to `_settle_planning_outcome` instead of settling via `AutomaticRefusal`.
- **Minimal Fix:** Change `if len(data.edits) != 1 or len(host_ids) > 1:` to `if len(data.edits) != 1 or len(host_ids) != 1:`.
- **Bug Class:** Unhandled iterator exhaustion.
- **Siblings:** None.

---

### Finding 3 (P3 - NON-BLOCKING): Ordinal requests terminated terminal (R-195 scope narrowing)
- **Location:** [automatic_placement.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-review/src/image_correction/automatic_placement.py#L430-L438), [test_automatic_add_selection.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/autoadd-review/tests/unit/test_automatic_add_selection.py#L4322-L4343)
- **Concrete Input:** Prompt: `"add a second mug"`.
- **Observed vs Expected:**
  - *Observed:* C2 `trusted_count` does not extract ordinal quantities ("second", "third"), resulting in `REASON_COUNT_UNQUANTIFIED` or `REASON_PROPOSAL_INVALID`. The job ends terminal.
  - *Expected:* R-195 states: "counted, plural and ORDINAL requests (R-195, e.g. add a second mug) give exactly the requested number of non-overlapping placements capped by config".
- **Impact:** Ordinal requests cannot be placed automatically and must fail terminal.
- **Judgment:** As documented in Assumption A7 and task progress notes, this is an explicit, fail-closed residual narrowing of R-195. Because it fails closed (ends terminal without guessing), it does not introduce false passes, but PM must track it as an open R-195 requirement gap for Phase 2.
- **Bug Class:** Functional scope limitation / Incomplete requirement coverage.
- **Siblings:** None.

---

## Requirement and Gate Coverage Table

| Area / Requirement | Gate / File Check | Status | Verification Evidence / Notes |
|---|---|---|---|
| **R-193 Automatic ADD** | G02 acceptor, single job, no human attestation | **PASS** | `test_acceptance_stores_one_automatic_record_and_returns_a_bundle`, `test_the_automatic_selection_is_never_an_f4_publication`. Real mint chains to `CANDIDATE_QUEUED`. |
| **R-193 Terminal State** | G17 settles `completed_unverified` | **PASS** | `test_an_automatic_placement_job_runs_one_route_and_ends_unverified`. `passed_automated_checks = False`. |
| **R-194 Un-hosted Geometry** | Area fraction, pixel aspect, image bounds | **PASS** | `test_aspect_uses_pixels_not_normalized_units`, `test_area_fraction_override_changes_the_outcome`, `test_boxes_outside_the_image_or_degenerate_are_refused`. |
| **R-194 Zero Protected Overlap** | Zero shared pixel with keep boxes | **PASS** | `test_protected_overlap_of_any_pixel_is_refused`, `test_protected_edge_touch_is_allowed`. |
| **R-195 Counted Plurals** | Derived count equals `required - visible` | **PASS** | `test_counted_plural_request_derives_exactly_the_requested_number`, `test_count_binding_property`. |
| **R-195 Cap Enforcement** | `len(boxes) <= max_placements` | **PASS** | `test_count_cap_override_refuses_a_lower_cap`, `test_cap_below_the_requested_count_ends_acceptance_above_cap`. |
| **R-195 Ordinal Requests** | "add a second mug" placement | **PARTIAL (FAIL-CLOSED)** | Ends terminal with `automatic_add_count_unquantified`. Narrows R-195 per Assumption A7 (Finding 3). |
| **R-190 Unquantified Plural** | Never guess count on plural noun | **DEFECT (P2)** | English nouns terminate terminal, but Vietnamese/non-English unquantified plurals fail open and guess 1 (Finding 1). |
| **R-163 Offline Review Page** | Static HTML, CSP, data URIs, no write-back | **PASS** | `test_page_escapes_every_text_value`, `test_page_has_no_script_form_or_external_reference`, `test_page_shows_a_prominent_unverified_banner_and_the_status_request`. |
| **Receipt Binding** | Verified from stored `PLANNING_EVIDENCE` | **PASS** | `_verify_automatic_placement_receipt` binds request, source, prompt, stopped plan, and response artifact (`test_a_receipt_for_another_stopped_plan_refuses_the_mint`). |
| **Authority Isolation** | Replay & tamper fail-closed | **PASS** | `test_record_replayed_on_another_job_fails_closed`, `test_tampered_record_fails_closed`, `test_a_wrong_actor_cannot_resolve_the_automatic_record`. |
| **Configuration Audit** | All 8 fields explicit, no hidden defaults | **PASS** | `test_committed_profiles_declare_every_automatic_add_value`, `test_a_missing_value_is_refused_not_defaulted`. |
| **Evidence Scopes** | Hash-scoped manifests updated | **PASS** | `test_evidence_hash_scopes.py` green (closure equality). Stale report list exact. |

---

## Verdict and Required Action

**Verdict:** **RETURN**

**Blocking Item:**
- **Finding 1 (P2):** Address the multilingual / Vietnamese unquantified plural loophole in `_is_unquantified_plural` so that non-English plural requests cannot bypass the check and silently guess a count of 1.
