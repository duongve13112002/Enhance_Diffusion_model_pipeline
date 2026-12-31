# R3-ALWAYS-IMAGE: an image is delivered unless the diffusion service is down

Purpose: the single owner of the always-image contract (R-261, decisions 375-378, 382, 384, 388, 402, 404, 411): labels, state-to-label map, headers, routes, reason tokens, the reference trim record, the edit-side behaviour and the open points. Other documents link here and do not restate it. Usage: [docs/generation-pipeline.md](../generation-pipeline.md), [contracts/README.md](../../contracts/README.md), [configs/README.md](../../configs/README.md), [task](../../tasks/R3_ALWAYS_IMAGE_TASK.md). Verification: code inspection and CPU tests with labelled model-backend doubles (batches B1-B6); no live GPU run, no paid call.

## Rule

A job that produced an image delivers it with exactly one label and its reason codes. Only `passed` means verified; every other label is an image delivered without a verified pass. A job has no image only when the diffusion or edit service is down or produced no candidate, the caller cancelled, or the request was refused before work (E11, E13).

| Label | Meaning |
|---|---|
| `passed` | Bound automatic pass. No reason code, no unmet id |
| `unverified` | Image delivered, nothing measured it as wrong (a cap, a skipped stage, a best-effort edit, an uncertified composite, a failure after a candidate existed). Reason codes say why |
| `not_met` | A measured requirement is violated. `unmet_requirement_ids` names them (never empty; an unavailable list falls to `unverified` + `unmet_list_unavailable`) |
| `not_edited` | The source is returned (nothing could be edited inside the allowed region, or SDXL has no user mask) |
| `awaiting_review` | A candidate is viewable and waits for a human |

`DeliverableLabel` (`deliverable_label.py`) refuses inconsistent combinations. One writer per flow computes the label (`generation_label_for`, `edit_label_for`); the headers are rendered from the stored record, never recomputed.

## Where a label lives

| Place | Generation | Edit (correction) |
|---|---|---|
| Record | `record.deliverable = {kind, candidate_index, sha256, label, reason_codes, unmet_requirement_ids}` (`kind` `generation` or `correction`; a job without a result also carries `state`), written in the same terminal write as the state | A `DELIVERABLE` artifact (`kind` `source`, `raw_candidate` or `composite_candidate`) written in the store transaction of the terminal or awaiting transition; `CorrectionJobReceipt.deliverable` (absent for older jobs) |
| Bytes | `GET /v1/generation/jobs/{id}/deliverable` | `GET /v1/correction/jobs/{id}/deliverable`; `GET /v1/correction/jobs/{id}/candidates/{ordinal}` for `awaiting_review` (owner only, 404 otherwise) |
| Headers | `X-Image-Status`, `X-Image-Sha256`, `X-Image-Reason-Codes` (comma-joined), `X-Image-Unmet-Requirements` (`not_met` only), `X-Image-Unmet-Truncated` (only when cut) | Same, plus `X-Image-Restoration-Skip-Reason` (only when an enabled restore step was skipped; header and stored record only, never in the receipt: [T58](T58-keep-unchanged.md)) |

A client tells `passed` by `X-Image-Status == passed`, equal to `deliverable.label`. `HttpGenerationService.deliverable_image` refuses a response whose header label, reasons, unmet ids or digest differ from the record (`deliverable_label_mismatch`, `deliverable_digest_mismatch`). A 200 from `/deliverable` is **not** a pass.

Header size (protocol-bound): one list header value is at most `MAX_HEADER_VALUE_BYTES = 8000` UTF-8 bytes, an intermediary-safe transport limit (common 8 KiB header line limits; the project's own uvicorn and h11 accept 16 KiB per block). The reason list always fits (32 tokens of at most 128 characters, 4127 bytes). The unmet list (up to 256 ids of at most 128 ASCII characters) is cut at a whole-id boundary (`header_unmet_ids`); the reason `unmet_list_truncated` and `X-Image-Unmet-Truncated: <full count>` say so, and the JSON record keeps the full list. The client accepts exactly the server's cut (the kept ids equal `header_unmet_ids(record list)` and the count equals the record's length) and refuses anything else.

## State to label

| Flow | State or gate | Image | Label |
|---|---|---|---|
| Gen | `completed` | selected candidate or the bound correction | `passed` |
| Gen | `not_completed` | selected candidate | `not_met` (violated ids), else `unverified` |
| Gen | `needs_review`, `completed_unverified` (any cap, deadline, verification timeout, restored after restart, `identity_unreferenced`) | selected or first candidate | `unverified` |
| Gen | `awaiting_selection` | top-ranked candidate | `awaiting_review` |
| Gen | `failed` with a stored candidate | that candidate | `unverified` + the failure reason; state and reason unchanged |
| Gen | `failed` or `timed_out` with no candidate, `cancelled`, refusals | none (409 `job_has_no_deliverable` or a named error) | none |
| Edit | `completed` | certified composite, else raw candidate; `planning_no_op` returns the source | `passed` |
| Edit | `completed_unverified` | best ranked candidate | `not_met` when its report lists violated ids, else `unverified` |
| Edit | G15/G21, composite verification failed | the **raw** candidate, never the composite | `unverified` + `composite_not_certified` |
| Edit | no trusted plan (G39), instruction-capable route | mask-free candidate | `unverified` + `mask_free_best_effort` |
| Edit | the same with SDXL and no user mask; nothing left in the region | source | `not_edited` + `editor_mask_required` / `out_of_region_dropped` |
| Edit | the planner itself failed or was untrusted (`planner_execution_failed`, `planner_incomplete`, `planner_identity_mismatch`; edf1008) | source | `not_edited` + `planner_untrusted` (the trigger stays in the disposition) |
| Edit | `awaiting_candidate_review` | candidate | `awaiting_review` |
| Edit | permission, capability or authorizer gates with no candidate | source (no editor run) | `not_edited` + gate reason |

The planning rows above assume the `correction.planning_dispatch` keys are off. When one admits a plan-less edit, the job ends `completed_unverified` instead ([rules](../editors.md#generation-api-edits-without-a-plan-1052-1061)).

Caps never yield `completed`. Any job cap (`CAP_*`, including `identity_unreferenced`) ends `completed_unverified` and the label is `unverified`; a correction pass cannot lift a cap. With `correction.mode: after_generation` the correction image replaces the generation candidate only when its own label ranks strictly higher (`passed` > `unverified` > `not_met`); on a tie the generation candidate stays and `tie_generation_wins` is recorded beside the deliverable (decision 384(3)). One exception: with `correction.planning_dispatch.deliver_unplanned_edit` on, a generation-API edit sent without a plan is delivered over its equally labelled source ([editors](../editors.md#generation-api-edits-without-a-plan-1052-1061), decision 1061).

Decision 410 (closes the former open point): with `correct_when: not_passed` the correction is skipped, record `{"status": "skipped", "reason": "correction_skipped_capped", "capped_by": [...]}`, when the verdict is `completed_unverified`, the job has at least one limit, and every cap and verdict reason is on the closed allowlists of `generation_correction_skip.py` (job caps that describe the batch, deadline, budget or frozen reference material; `count_route_*` absent reasons). A violated requirement, an unknown reason or `claude_escalation_*` / identity-not-judged reasons run the correction. The allowlist includes `auto_reference_negation_scope_unproven` from the correction [frozen handoff](../generation-pipeline.md#frozen-reference-reuse-with-unproven-negation). The label stays `unverified`; `correct_when: always` still corrects every candidate. `count_route_claude_budget_refused` is not on the list (no path into a verdict reason shown).

Nothing-violated skip (genskip, R-261): with `correct_when: not_passed` a `needs_review` or `completed_unverified` verdict whose `violated_count` is exactly 0 (an `int`; bool, None, negative and float run the correction) and that has no count-repair facts is not corrected. Record `{"status": "skipped", "reason": "correction_skipped_nothing_violated", "violated_count", "unverifiable_count", "policy"}`. There is no planner call and no pass: the verdict keeps its own state, so a soft `needs_review` reason alone no longer starts a correction. A `not_completed` verdict (blocking new issue, identity mismatch) still corrects, and so does `always`. Code: `generation_correction_skip.py::nothing_violated`, wired in `_correct`.

Neither skip applies to an edit job with the `ledger_untrusted` cap that the [dispatch without a plan](../editors.md#generation-api-edits-without-a-plan-1052-1061) may still send (decision 1052).

## Reference trim record (E12, R-225)

`record.retrieval.reference_trim = {bundle_sha256, limit, sent, dropped, sha256}`: `sent` is the reference asset ids sent to the generator in roster order; `dropped` lists `{keyword_id, reference_asset_id, outcome}` for every allocation not sent (`dropped_by_cap` and the other non-`sent` allocation outcomes); `sha256` is the canonical-JSON digest of the other four fields; `bundle_sha256` is the frozen bundle's digest. The trim is **not** a cap and not a label input (`dropped_by_cap` stays a plain trim). Checks: the server refuses a stored trim that differs from the one recomputed from its bundle (`bundle_integrity_failed`; a record written before the field has none and is read as before); `reference_trim_problem` is the reader's check (`reference_trim_missing`, `_malformed`, `_bundle_mismatch`, `_digest_mismatch`, `reference_drop_codes_mismatch`). The e2e driver copies the record into each HTTP case row (`reference_trim`, `reference_trim_error`) and a trim problem makes the case `evidence_incomplete`. **Drop codes (audit row 27, auditfix1):** each dropped outcome is also a visible code, `reference_` + the outcome token (for example `reference_dropped_by_keyword_limit`, `reference_dropped_reference_off_concept`), so a requirement that lost a reference is readable without opening the trim. `retrieval.reference_drop_codes` (sorted, distinct, written only when something was dropped), the case row's `reference_drop_codes` (always a list, derived from the trim) and the test-ui `references.drop_codes` carry them (`generation_references.reference_drop_codes`). A stored list that is not the trim's own is `reference_drop_codes_mismatch`. The codes are informational: they are no cap, change no verdict, label or pass decision, and a drop that must cap keeps its own cap reason. The edit flow's allocation outcomes are not exposed by the correction receipt and no receipt field was added: the edit half of E12 is `not_run`.

## E11: more references than allowed

Refused by name before any work, no job and no stage call. Generation: the multipart bound (`generation_request_too_large` 413; the metadata part plus every reference part is bounded by the listener's `max_parts`), an unsupported `user_references` field (`user_references_unsupported`), `user_references_invalid`, `user_reference_duplicate`. Edit: explicit references over `policy.max_reference_images` are `correction_submission_invalid` (422). Pinned by `tests/unit/test_e11_reference_refusal.py`.

## Edit side (B3a-B5)

- **Region (E6).** A plan edit outside the allowed region is dropped alone (`out_of_region_dropped`), never the whole plan. When nothing is left the planning gate asks for a plan inside the region up to `correction.region_replan_max_attempts` (required, committed 1 in every profile, 0 turns it off); still nothing -> source, `not_edited`. A re-plan never widens the region. Each re-plan's planner receipt lives in `vlm/replan-region-NN`; a review bundle is accepted only when its evidence ends in an accepted `in_region` attempt NN, and then the receipt of that directory is the one verified. The re-plan evidence is bounded only by the attempt count and the planning deadline (no separate size bound).
- **Best effort (E5, E7, E8, G39).** `correction.best_effort_edit.enabled` (required, committed `true`, decision 378) lets a job with no trusted plan try one editor call: automatic job only, production route only, no reference, never a composite. FLUX.2, Qwen-Image and Gemini take a mask-free instruction edit (Gemini only with `allow_cloud` and budget; no implicit cloud fallback); SDXL runs only with a user mask, otherwise the source is returned (`not_edited` + `editor_mask_required`). Decision 409: a false `allow_pose_change` / `allow_layout_change` adds a keep-it preservation line to the instruction and the permissions are recorded in the candidate summary. A best-effort result is never `passed`: the store refuses a candidate record that names a best-effort token on any transition except its own.
- **User mask (decision 384).** An optional `mask` part of `POST /v1/correction/jobs` (binary, same geometry as the source, digest-bound, request-scoped). Multipart precedence, first match wins: a reference-slot part that is a valid mask for this source -> `mask_in_reference_slot`; any other reference-slot part -> `reference_part_not_accepted`; any other unknown part -> `correction_submission_invalid`; a declared mask without a part or a part without a declaration -> `mask_metadata_mismatch`; a declaration that disagrees with the part (role, media type, size, digest) -> `mask_metadata_mismatch`; a mask that is a frozen reference -> `reference_sent_as_mask`; then the strict decode (`mask_geometry_mismatch`, `mask_multi_frame`, `mask_not_an_image`, `mask_media_type_invalid`, `mask_not_binary`, `mask_orientation_not_identity` for a non-identity EXIF orientation, `mask_empty`).
- **Soft guide.** A route that only hints at the user's mask (soft guide) records `user_mask_soft_guide` with the candidate; no terminal path (automatic, review accept, legacy mode) can turn it into `passed`, so a human accept stays `unverified`.
- **Pixel invariant.** The pipeline never plans, composites or pastes outside the allowed region. Editor drift in a raw candidate (E10) or in a mask-free edit (E7) is measured where possible, labelled `unverified` and never `passed`.

## e2e driver

`scripts/r3_e2e/run_generation_e2e.py` (HTTP mode) reads the record, never fills a missing deliverable in: a record with a result that declares no deliverable is `no_deliverable` and the case `evidence_incomplete`. A FAILED or timed-out job that kept a candidate has no candidate route (409 `job_has_no_result`), so `/deliverable` is read directly and bound to the digest the record states for that candidate (`generation.candidates`), only when the declared kind is `generation`, the state is a no-verdict state and the index is an int. Case rows carry `deliverable_label`, `deliverable_reason_codes`, `deliverable_unmet_requirement_ids`, `reference_trim`, `reference_trim_error` and `reference_drop_codes`. Older reports are not rebound.

## Compatibility

Additive only: no new route version, job `state` values and `result.passed` are unchanged, and the new fields and headers are optional for old readers. The one behaviour change: `/deliverable` answers 200 for non-pass jobs (it answered 409 `job_has_no_deliverable` when no correction stage ran). A client that read 200 as a pass must read `X-Image-Status`.

## Deferred (recorded, not changed)

Source-evidence module lists (G-F3), the pixel-union check (S-F2) and the time reserve (S-F5) wait for the GPU round (user, 2026-10-16). The edit half of the trim record is `not_run` (see above).
