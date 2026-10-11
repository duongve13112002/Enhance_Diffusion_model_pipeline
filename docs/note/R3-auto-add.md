# R3 automatic ADD placement and review page

Requirements R-163, R-190, R-193, R-194, R-195; decisions 202d, 215, 216, 264. Evidence class: code inspection plus CPU tests; no live VLM, GPU or hosted SAM run.

## Behaviour

- In `review.mode: automatic` with `review.automatic_add` enabled, an ADD case that stops for a human placement decision (G02) is settled by the system: the configured VLM proposal is validated, the edit runs, and the job ends `completed_unverified` (never passed).
- The selection is an `automatic_placement` artifact on the same job (record schema `correction-automatic-placement-v1`, actor `automatic-mode`). It binds the job, request, source, plan, config and planning-evidence hashes. It is never a `PlacementSourceAttestation`, final-count attestation or any human attestation, and the human fork still refuses automatic parents.
- Validation, first failure wins: count equals the ledger total minus the visible count; count at most `max_placements`; boxes on the 0..1000 grid inside the image; area fraction and pixel aspect inside the configured ranges; boxes pairwise disjoint; zero overlap with any protected-mask pixel; boxes equal the plan's PLACEMENT regions (host relation for hosted placements).
- Terminal non-success reasons (`FAILED`, no candidate): `automatic_add_proposal_invalid`, `_count_mismatch`, `_count_above_cap`, `_count_unquantified`, `_out_of_host_or_region`, `_out_of_image`, `_area_out_of_range`, `_aspect_out_of_range`, `_protected_overlap`, `_boxes_overlap`, `_auto_reference_unsupported`.
- Ordinal ("the second mug") and unquantified plural requests end `automatic_add_count_unquantified`; a count is never guessed.
- On `completed_unverified` the runtime observer writes `add-review.html` (name configurable) into the job's run output directory: static, no scripts, forms or external assets, escaped text, images as data URIs with the SHA-256 shown and checked, a prominent unverified banner and the read-only status request `GET /v1/correction/jobs/{job_id}`. A page failure is logged and never changes the job.

## Configuration

`correction.review.automatic_add` (all eight keys required, `null`/absent = off; legal only in `mode: automatic`, needs enabled `placement_planning`): `enabled`, `max_placements` (profiles: 3, at most `placement_planning.max_added_instances`, raised 2 to 3), `min_area_fraction` 0.002, `max_area_fraction` 0.25 (inside the planning bounds), `min_aspect` 0.25, `max_aspect` 4.0, `review_page_enabled`, `review_page_name`. Declared in `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml` and `configs/evaluation/r3-gen-8gb.example.yaml`.

## Verification status

CPU tests: `tests/unit/test_automatic_add_*.py` (selection, record, runtime, page, page write, config, mint) plus the regression files listed in [the task](../../tasks/R3_AUTO_ADD_TASK.md). Not run: live VLM proposal, GPU edit, hosted SAM preview for a plural host, the on-disk planner-response re-read in the mint tests. The hash-scoped evidence reports listed in the task are stale until the GPU requalification window.
