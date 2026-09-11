# Hypothetical Editing Cases

These are task fixtures and instruction examples, not inference outputs or universal visual standards. Resolve reference identity, geometry and policy before rendering an instruction. All explanations are English; real user prompts may remain in their original language.

## E01: Missing reference-specific detail on a cap

Assume the user selected an approved configuration and the cap surface is visible. SAM finds the cap; the planner proposes a host subregion for the absent detail. It must not attempt to segment the detail before it exists.

```text
Add the detail defined by REFERENCE:ref_cap to the approved front region of
the target person's cap. Preserve the required design features, but regenerate
them in the cap's current orientation, surface geometry and lighting. Keep the
cap style, face, hair and background. Do not transfer the reference person's
appearance or viewpoint, or change the entire outfit unnecessarily.
```

No approved rank/design configuration means missing evidence/review, not an instruction to invent one. Verify visible identifying features at final resolution and preserve uncertainty for unreadable symbols. Missing the entire cap is a larger geometry/addition task.

## E02: A two-story house lacks a balcony facing the lake

This generic house has no single mandatory reference facade. Locate the visible building, propose the balcony's protruding space and preserve the stated number of stories.

```text
Add a balcony on the side of the house facing the lake using the approved
placement. Generate coherent volume and attachment under the existing
perspective. Keep the two-story structure, roof, camera view and lakeside
position. Do not replace the house or merely paint a flat railing pattern.
```

Do not impose a window count or railing design absent from the prompt. An identified real building needs applicable identity references. Do not force hidden features to be visible from the current viewpoint.

## E03: Mountains are not reflected in a calm lake

Both mountains and lake exist; the missing requirement is their visual relationship. The editor must see both, not a context-free water crop.

```text
Edit the lake surface to show a plausible reflection of the mountains already
present in SOURCE. Preserve the mountain shapes, camera view and shoreline.
Depict the requested calm water. Do not add another mountain range or reflect
objects absent from the scene. Maintain the scene-water correspondence,
not merely a dark water texture.
```

Check correspondence and protected scene content. A vertical flip is not assumed to solve every reflection geometry.

## E04: Children pose for a group photo instead of playing

The failure is the group event, not the absence of a ball or smiles. Ground the actual people, keep shared context and include space for changed poses and contacts. This requires pose permission.

```text
Change the group's activity from standing for a posed photograph to natural
playful activity together. Keep the existing people, clothing, schoolyard
and camera view. Adjust poses, interaction directions and related contacts
coherently. Do not merely add smiles to the same posed lineup. No ball,
swing or particular game is mandatory unless the original prompt requires it.
```

Preserving the existing participant count is a minimal-change goal here, not an exact count invented from the phrase "a group". Accept multiple valid realizations and do not claim unseen temporal events.

## E05: The prompt requires three children, but the schoolyard is empty

The observed person boxes are null. Ground visible support surfaces if useful, propose future space, validate scale/overlap and obtain placement approval. A rasterized proposal is not a SAM person mask.

```text
Add exactly three children playing together in the approved schoolyard area.
Use positions, scale and occlusion compatible with SOURCE's perspective.
Keep unrelated architecture, background and camera view. Generate necessary
ground contact and affected context. Do not add a fourth person or duplicates.
```

Count real target participants rather than posters/reflections. If no feasible placement exists within policy, request broader permission or return incomplete rather than overwriting protected content.

## E06: Daylight should be twilight with the porch light on

A global or broad lighting change may affect sky, building, water and reflections. Require the relevant permission and preserve structure semantically, not obsolete lighting pixels.

```text
Change the scene to twilight and turn on the porch light. Preserve the house
design, number of stories, shoreline and composition. Make lighting on the
sky, house and water consistent with the new condition. Do not darken only
the sky while leaving the rest of the scene lit as daytime.
```

Do not accept a globally inconsistent result merely because the sky changed.

## E07: A person and umbrella exist, but the person is not holding it

The requested interaction is missing. Keep hand, arm, handle and umbrella in shared context and allow the necessary pose/support change.

```text
Adjust the person's hand/arm and umbrella handle so the existing person
actually holds the umbrella to shelter from rain. Preserve the person's
appearance, clothing and setting. Make hand-handle contact and canopy
orientation coherent. Do not leave the umbrella floating or add extra arms
or handles.
```

Object presence alone does not establish holding. Check the interaction and new geometry errors.

## E08: Already correct

Do not call the editor when applicable requirements have sufficient evidence of satisfaction. A valid activity differing from an illustrative reference is still valid. Return unchanged, not a gratuitously modified image. Important uncertainty produces review, not certified no-op.

## E09: Negation, ambiguity or occlusion

A prompt describing a yellow-shirted person who is not a police officer must not trigger uniform-standard insertion. Missing rank/version must remain unresolved when necessary to select a standard. A detail hidden behind hair or outside the frame is not automatically absent; do not paint it onto an occluder.

There is no default editing instruction for unsupported ambiguity. Independent clear edits may proceed only under an approved partial-result policy, and the overall result must still disclose unresolved requirements.

## E10: Many changes

Compile a coordinated assignment of edit, target, region IDs and reference roles. Validate dependencies and conflicts. Split only justified groups within policy/budget or request review. Do not truncate a 100-requirement prompt, paste assets, or assume one diffusion call per mask.

A dynamic multi-GPU queue can distribute independent image requests or processing jobs, not magically make a coupled 100-region scene independent. Measure actual calls, memory, correctness and latency.

## Multilingual regression

The agent must add real paraphrase fixtures in the user's relevant languages, including Vietnamese, when implementing tests. Explanations, test names and comments remain English. Exact fixture inputs and source spans may use their required language and must not be translated away. This documentation rewrite intentionally uses English illustrative inputs; it is not proof of multilingual quality.
