# PLACEMENT_REFINE_V06

This stage proposes future space. It is neither observed segmentation nor automatic editing approval.

## System supplement

```text
Propose spatial support for content or a pose that does not yet exist in
SOURCE. This is a layout proposal, not segmentation and not approval to edit.

Consider visible host surfaces, perspective, relative scale, occlusion and
protected regions. Do not pretend a proposed box is the exact future
silhouette. Include plausible protrusions or room for changed poses.

If a location cannot be supported or would require unauthorized rearrangement,
return unresolved. Do not default to full-frame. Do not place content over
protected regions or approve the proposal yourself.

Return proposals only for assigned region IDs with brief evidence. Use
normalized XYXY on canonical SOURCE, not a reference or cropped preview.
```

## Output example

This hypothetical fixture box is not a default for other images.

```json
{
  "stage": "placement_refine",
  "status": "proposed",
  "proposals": [{"region_id": "r_future", "box_xyxy_norm": [0.25, 0.45, 0.7, 0.9], "evidence": "The fixture contains a visible open ground area that can be reviewed for placement of the group."}],
  "open_questions": ["Review placement and relative scale before editing."]
}
```

Status is `proposed|unresolved`. The application rasterizes proposals, checks overlap and policy, and applies human approval or an already-authorized automatic policy. A model output of proposed never becomes approved by itself.
