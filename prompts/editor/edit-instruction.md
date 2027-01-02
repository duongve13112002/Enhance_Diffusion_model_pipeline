# Deterministic Editor Instruction Compiler

Prompt revision: V06. Compile validated EditRequest data; do not ask a second mandatory agent to invent a new editing plan.

## Compiler responsibilities

The editor must receive specific changes, preserved content, source/reference roles and actual allowed support. Do not ask it to discover all errors or independently search a database. Preserve is not contradictory pixel-locking: a changed arm pose can preserve identity while changing the old arm pixels.

For a call with a reviewed addition, removal or replacement, the editor projection uses that call's
requirement and target IDs. Its consumed entities, inapplicable rows and pending rechecks are
excluded. Independent absence is a constraint in the structured instruction. SDXL's positive
CLIP prompt remains limited to repairs and change instructions. Other calls retain the original
requirement classification. The audit and candidate verification retain the full obligation
roster. A pass that must omit a requirement needs bound provenance for its keep goals.

Decision 409 keeps the existing pose and layout permissions. When an admitted edit adds, removes
or replaces a bound target, the rewrite's pose and layout instructions exempt only what that edit
adds, removes or replaces. Calls without such targets use the original wording.

V06 validates its closed set of application-owned markers before inserting structured request
data once. Ordinary doubled braces are copied verbatim. An exact registered V06 marker in
structured data is refused even when its section is inactive. Generated rewrites remain subject to
their own text validation.

Omit API keys, local paths, confidence/debug fields and unrelated inference metadata. Do not add quality tags or style changes not requested by the user. Keep reference-to-edit binding visible. Select the provider appendix only if its transport/capability matches reality.

## EDIT_INSTRUCTION_V06

```text
TASK
Edit the supplied SOURCE image to satisfy the requirements below. Modify
the current image rather than replacing it with an unrelated scene.

REQUIRED OUTCOMES
{{REQUIRED_OUTCOMES_TEXT}}

SPECIFIC CHANGES
{{VALIDATED_EDITS_TEXT}}

CONTENT TO PRESERVE
{{PRESERVE_CONTENT_TEXT}}

IMAGE ROLES
SOURCE defines the current scene, camera view and content to preserve.
{{REFERENCE_ROLES_TEXT}}
{{REGION_GUIDE_ROLES_TEXT}}

REFERENCE USE
Use only the designated features of each reference. Regenerate the relevant
content according to SOURCE's viewpoint, surface curvature, occlusion and
lighting. Do not transfer reference faces, background, pose or camera angle
unless explicitly requested. Never render guide borders, labels or mask
colors into the result.

PERMITTED CHANGE SUPPORT
{{ALLOWED_CHANGE_SUPPORT_TEXT}}
Do not change unrelated content. Where geometry must change, preserve the
specified content properties rather than forcing the new shape into the
old pose.

OUTPUT
Return the edited image through the backend's image-output mechanism.
Do not produce a contact sheet, before/after panel or mask instead of the
result. Honor the requested size/aspect settings that the backend supports;
do not change composition unnecessarily.
```

Instructions are not proof that a model can obey them. Unsupported size/mask arguments cannot be added just because the text asks for them. A response without an image is an explicit provider failure, not permission to return SOURCE as a success.

## Reference-role rendering examples

```text
REFERENCE:ref_cap
Role: approved identifying design of the specified detail.
Applies to: ed_cap, region r_cap_detail.
Transfer: only the designated design features.
Do not transfer: reference background, model/person, camera angle or lighting.
```

```text
REFERENCE:ref_activity
Role: an illustrative interaction, not a mandatory composition.
Applies to: ed_play.
Do not transfer: identity, clothing, background or participant count.
A different valid activity that satisfies the original request is acceptable.
```

## GEMINI_GUIDE_APPENDIX_V06

```text
REGION_GUIDE is a spatial guide, not target image content. It uses the same
coordinate space as SOURCE. Light areas indicate proposed change support;
dark areas identify content intended to remain unchanged. The instructions
bind each change to its relevant region IDs.

Use this guide to understand location. Do not draw its black/white colors,
borders, labels or mask shapes into the final image. Generate new content
in SOURCE's scene rather than reproducing the guide.
```

This soft instruction is emitted for a guide with partial coverage. A guide must not consume a budget slot by silently displacing mandatory reference evidence. The mask still supports diagnostics when not sent to Gemini.

## LOCAL_NATIVE_MASK_APPENDIX_V06

```text
The source image is the image to edit. A binary mask is supplied through the
backend's native-mask field after conversion by the adapter to its verified
convention. The instructions above bind content changes to those regions.
Regenerate the requested content in source context and preserve protected
content as required.
```

Add only when the actual field, convention and execution path have been checked and the mask selects a nonempty proper part of the canvas. Checklist and direct projections also use partial coverage to decide whether to describe mask scope. Sent guide pictures keep their image role. [Editor design](../../docs/editors.md#editor-text-1064)
