# Instance Selection and Edit Support

A segmentation mask describes visible content. An edit-support mask describes where the required change is allowed to occur. They are not interchangeable.

## Canonical coordinates

Use the RGB, EXIF-normalized source canvas with width W and height H, origin at top-left. Application boxes are normalized XYXY. A coordinate of 1.0 denotes the right/bottom edge W/H, not pixel index W-1/H-1.

For rasterization, use half-open intervals: floor left/top, ceil right/bottom, clamp to bounds, and reject empty areas. Store binary masks as uint8 with `0=preserve` and `255=allowed change`. Each editor adapter converts to its actual tested convention. Label-mask resizing, when required, uses nearest-neighbor; SAM logits use the verified postprocessor first.

Do not resize or align a candidate silently to make diagnostics appear correct.

## Instance selection

SAM can return multiple instances for a concept. `selection=one` needs evidence identifying the intended instance. A selector ROI can contribute spatial evidence under configured thresholds; the highest model confidence alone does not establish target identity.

`selection=all` means all members of the intended target set, not every matching poster, reflection or background person. If candidates remain ambiguous, use the bounded instance-resolution stage with actual IDs/previews or request human review. No random choice or unbounded prompt retry.

A positive box prompt may guide concept segmentation without guaranteeing exact instance clipping. Validate the output and apply a host subregion only when that is the intended operation.

## Four support kinds

**Existing:** select actual visible instance masks. Empty detection is unresolved; it does not automatically prove the user requirement is missing.

**Host subregion:** intersect a validated host mask with a reviewed source-space subregion. Suitable for adding a missing detail to a visible cap, shirt or wall. The host mask alone does not determine the correct surface or placement. A protruding balcony needs additional placement support rather than forced host intersection.

**Placement:** rasterize a proposed or human-annotated future region for absent content or changed geometry. SAM can supply visible ground/wall context but cannot observe the future object. Check perspective plausibility, target scale, overlaps and permission. If no supported location is available, request review.

**Global:** deliberately use full-frame support for a permitted scene-wide change. This is never the fallback for failed local detection. Outside-mask metrics are `not_applicable` when no outside region exists, not zero-error evidence.

## Include the whole consequence of an edit

```text
Required support
  = current footprint
    union proposed future footprint
    union necessary revealed background, contact, shadows or reflections
```

This is a planning principle, not a solver that infers exact future geometry. New poses need space beyond old silhouettes. Do not freeze the old depth/pose/edge structure where the requested edit must change it.

Retain per-region masks, provenance and assignment in addition to their union. Record halo/morphology parameters in canonical pixels and report the actual expanded area. A blur that crosses the approved support changes the real edit boundary.

If required support intersects a protected region, report a conflict. Do not silently remove needed support and claim the edit remains feasible, or enlarge permission to make it feasible. Source/plan/mask changes invalidate approvals.

## Multiple regions

Group by semantic and execution dependencies before spatial proximity. A hand holding an umbrella, interacting children, or an object and its reflection need shared context. Unioning masks provides location but not reference-to-region content binding; preserve this binding in the compiled instructions.

Do not turn 100 masks into 100 diffusion calls by default, or claim one call must satisfy all 100. If complexity exceeds supported context or budget, split only independent/approved groups or return review. Do not drop mandatory work or create an atlas that destroys interaction context merely to reduce calls.

## Diagnostics and limitations

Mask previews are review artifacts, not edited images. Gemini receives a guide only as a soft input when enabled. Pixel-exact preservation requires separately established backend evidence. The baseline performs no reference paste or hidden generated-region reinsertion; retaining source pixels via compositing would be a different policy and must not be concealed.
