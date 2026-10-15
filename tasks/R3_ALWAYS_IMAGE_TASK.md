# R3-ALWAYS-IMAGE: always deliver the produced image with a status label

Requirements: R-261 (intent first; unverifiable results never pass), R-225 (reference trim), R-258/R-260 (request contract). Decisions 375, 376, 378, 382 (`tasks/DECISIONS_INDEX.md`). High-risk: edit permissions, pixel integrity, evidence binding, false pass.

## User words

- "Tui muốn service editting và generate vẫn cho ảnh đến user ở phía cuối chứ ko có send gì nha trừ khi service diffusion chết thui nha" (374/375).
- 375/376/378/382 answers are quoted in the decision rows; this file does not restate them.

## Goal

The generation and edit services return every produced image to the caller with exactly one status label and reason codes. A job ends without an image only when the diffusion or editor service cannot produce a candidate (or the request is invalid before any work). Nothing is relabelled as a pass: `passed` only when verified.

## Done looks like (user-approved examples, decision 377 A)

| # | Input / situation | Expected result |
|---|---|---|
| E1 | Generation; acceptance finds 1 dog where the prompt asked for 3 | Best candidate returned, label `not_met`, unmet list names the count requirement |
| E2 | Generation passes without a correction stage | Deliverable recorded and served (today likely 409 `job_has_no_deliverable`: `generation_pipeline.py:3334` sets `deliverable` only inside `if correction is not None`; prove with a test first) |
| E3 | Generation; prompt enhancement or knowledge service down | Generated from the plain prompt, label `unverified`, reasons name the skipped stage |
| E4 | Generation or edit; cloud verification budget spent | Cloud step skipped, local work continues, label `unverified`; budget never exceeded |
| E5 | Edit; planner returns no trusted plan | Editor runs best-effort, label `unverified`, source kept |
| E6 | Edit; plan touches the face while the user allowed only the shirt | Shirt part edited, face untouched, reason `out_of_region_dropped`; nothing in region left -> re-plan inside the region up to `region_replan_max_attempts` (profile value, committed 1, missing/invalid refused) -> still nothing -> source returned, label `not_edited` |
| E7 | Edit; VLM/SAM/planner down before the editor, route FLUX.2 / Qwen-Image / Gemini | Mask-free instruction edit, label `unverified` |
| E8 | Same as E7 but route SDXL inpainting and no user mask | Source returned, label `not_edited`; with a user mask SDXL runs |
| E9 | Review mode, candidate waiting for a human | Candidate viewable, label `awaiting_review`; automatic mode instead returns the best candidate labelled |
| E10 | `deterministic_composite` cannot be certified | Raw editor candidate returned (never the composite), label `unverified`, reason `composite_not_certified` |
| E11 | User sends more references than allowed | Request refused with a named error before work |
| E12 | Automatic references exceed `max_reference_images` | R-225 trim, generation continues, trim record (sent, dropped, why) in result and digest |
| E13 | Diffusion/editor service down or produces no candidate | No image, terminal failure with a named reason |

Labels (382): `passed`, `unverified`, `not_met` (+ unmet requirement list), `not_edited`, `awaiting_review`.

## Inputs

- Gemini audit of every no-image path (105 paths, categories A-H, file:line): `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-state/always-image-audit-g.md` (read sections 4-6 first; it is an agent finding, verify each path).
- Coordination: R3-REQUEST-V2 (branch `r3-request-v2-20261015`, not merged) owns the request contract and the E11/E12 trim record; reuse its design, do not duplicate. R3-NAME-IDENTITY owns `identity_unreferenced` (a cap that now yields `unverified`, not a missing image).

## Step 0 (decision 336): STOP after it

Unknowns and failure modes; at most 5 ranked questions; a plan in batches (one bug class or flow per batch) with the finish line above; where each label is stored and served (job record, deliverable endpoint, HTTP header/JSON field, digest) and how clients tell `passed` from the rest; which existing tests assert "no deliverable" and must change honestly. Then stop for the PM.

## Run limit

Implementation after the PM reads Step 0. Targeted tests only; full suite on CI. No GPU, no paid calls.
