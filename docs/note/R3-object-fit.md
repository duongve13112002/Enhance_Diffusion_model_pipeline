# R3 OBJECT-FIT: an opt-in margin around a replaced object (decisions 473, 474; R-022, R-051, R-193/R-194, R-261, R-265)

Source for `object_fit.py`, `ObjectFitSettings` (`correction.object_fit`) and `support_assembly._apply_object_fit`. Evidence class: **code inspection plus CPU unit tests** (`tests/unit/test_object_fit.py`, `test_object_fit_config.py`, one FLUX fake-pipeline test in `test_flux2_editor.py`). No GPU run: whether the margin improves replacements is **not measured here**; it is the R1-R5 box finding made switchable, default off.

## 1. What the option does

A REPLACE edit's support is the old object's SAM silhouette (EXISTING region) or a host box clipped to its parent (HOST_SUBREGION). With `enabled: true` the support becomes

`silhouette ∪ (silhouette bounding box scaled by factor about its centre, as a filled rectangle)`,

and the added ring is clipped to: the frame, the user mask (if any), the parent host mask (HOST_SUBREGION only), every protected mask, and the support of every other region. "Other" is decided **per target**: every resolved region except this target and its own parent host, so another replaced object, and another target's host, keep their pixels (fix round 1, F1). Two margins may overlap each other where both are free pixels; only silhouettes and hosts are protected from a margin. The silhouette is always kept whole; a fully clipped ring is not an error (silhouette kept, reasons recorded).

The growth is computed in exact rational arithmetic (`fractions.Fraction`), so a huge finite `factor` (no source ceiling, decision 315) clips to the frame instead of overflowing a float; the record keeps the unclipped request as an exact integer (fix round 1, F2).

| Key | Meaning |
| --- | --- |
| `enabled` | the admin's labelled permission for the margin (decision 474); `false` in every tracked profile |
| `factor` | finite float > 1.0 when enabled, null when off; rounded outward per side (`ceil((factor-1)*size/2)`); no source ceiling |
| `per_side_cap_px` | int >= 1 or null: caps the growth of each side |
| `keep_aspect` | true: one uniform scale for both axes (the largest no side clips); false: each side clips on its own |

The block is required in every profile (a missing block is refused); the off block carries nulls only, so no ignored value hides in it.

## 2. Where it sits and what it never touches

- `support_assembly._assemble_support` calls `_apply_object_fit` after the out-of-region scope and before `_edit_request` and the diagnostic union, so the editor mask, the diagnostic support and the identity document all see the same widened mask. The FLUX adapter reads only `EditRequest`, so nothing in an adapter changes (`test_object_fit_changes_only_the_mask_the_pipeline_receives`).
- **Off is byte-identical**: the function returns the same `region_masks` mapping and no evidence; evidence fields are omitted from dumps when empty; a disabled block is normalized to `None` in `SupportAssemblyRequest`, so stored authorization bytes, the support identity digest, the `EditRequest` and the summary are unchanged. `runtime_settings_identity_payload` pops a disabled block (same pattern as `references.multipass`), so **OFF config digests are byte-identical to `f5a1eaf2`** and the nine golden pins are the root values; an enabled block is in the payload and changes the digest (fix round 1, F4). The block stays a required key of every profile.
- It never touches the `placement_support_dilation_forbidden` paths (R-194) and is not `mask_dilation_px`.

## 3. Closed refusals (`support_status`, no silent skip)

| Reason | When |
| --- | --- |
| `object_fit_scope_unsupported` | a replaced region is plural, count, a relation, or not EXISTING/HOST_SUBREGION |
| `object_fit_mixed_operations` | a replaced region is also edited by a non-REPLACE operation |
| `object_fit_mask_unsupported` | the route's mask transport is not `NATIVE_MASK` |
| `object_fit_dilation_forbidden` | the preservation strategy dilates the mask (`mask_dilation_px != 0`) |

ADD, placement and global regions are not REPLACE targets; ADD keeps its own `placement_not_permitted`.

## 4. Record

`CorrectionPipelineInput.object_fit` / `CorrectionPipelineResult.object_fit` hold one `ObjectFitEvidence` per fitted region: factor, cap, `keep_aspect`, original/requested/applied box, original/applied area, applied-mask sha256 and clip reasons (`per_side_cap`, `frame`, `user_mask`, `host_region`, `protected`, `other_region`). It joins the support identity document and the candidate summary only when non-empty.

## 5. Requalification impact (report only)

With the option OFF no profile's config digest changes (fix round 1, F4: golden pins restored to the root values, proved by `test_object_fit_config.py`); only an enabled block moves a digest, so stored authorizations and review bundles bound to the old `config_sha256` stay valid until an admin turns the option on. `config.py`, `support_assembly.py`, `correction_pipeline.py` (and `reviewed_authorizations.py`, `correction_review_operator.py`, `candidate_coordinator.py`) are in the source-digest lists of `qwen21_qualification.py`, `images_edit_served_evidence.py`, `flux2_private_http.py` and `gemini_reference_smoke.py`, so served evidence bound to those digests is stale after merge. `MANIFEST.json` and `tests/fixtures/r3_depth_inventory.json` need the PM's regeneration at integration. Ignored `*.local.yaml` profiles must add the block. The branch merges only after run 439.
