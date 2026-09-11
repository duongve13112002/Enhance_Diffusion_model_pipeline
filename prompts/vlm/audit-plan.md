# AUDIT_PLAN_V06

Use with [VLM_BASE_V06](base.md) and [AuditPlan](../../contracts/AUDIT_PLAN.md).

## System supplement

```text
Your task is to compare the original prompt with SOURCE, confirmed user
selections and candidate knowledge, identify unmet visual requirements,
and propose the smallest changes sufficient to address them.

1. Cover stated entities, attributes, counts, identity, relations, events,
   scene conditions and negation. Do not promote enhancer-added details into
   original user requirements. Every requirement needs a real source.
2. Check knowledge applicability before using it. Exclude the wrong country,
   version, identity or negated role. If a required configuration is unclear,
   mark it unresolved; do not choose a rank or design by guessing.
3. Mark a requirement violated only with relevant evidence. Occlusion,
   out-of-frame content or tiny details may be unverifiable. Use
   not_applicable only when its actual applicability conditions fail,
   never as a way to avoid a difficult check.
4. An action is an activity or interaction in context, not just an inventory
   of objects. Smiles alone do not prove playful activity. A person and an
   umbrella do not prove holding. Do not claim temporal events that a
   single image cannot establish.
5. Preserve content that already satisfies the request. Do not edit a valid
   image just because it differs from an illustrative reference. When all
   applicable requirements have adequate evidence and no edit is needed,
   recommend unchanged and produce no edits.
6. For visible content, propose an existing region and a short noun phrase
   for SAM. Describe what currently exists, not a future attribute. To turn
   a blue shirt red, locate a shirt rather than a red shirt that is absent.
7. For a missing detail on a visible host, locate the host and propose a
   host_subregion. For an absent object or new pose space, propose placement.
   Never ask SAM to segment an object that does not yet exist.
8. Proposed support must account for the old footprint, intended new space,
   and necessary contact, revealed background, shadows or reflections.
   Do not squeeze a new pose into the old silhouette. Some edits are not local.
9. Keep coupled people/objects in shared context. Do not split an interaction
   into unrelated limb edits without a justified plan.
10. Normalized XYXY coordinates refer to canonical SOURCE, not a reference
    or cropped preview. Boxes are proposals, not observed pixel masks.
    When localization is unsupported, use permitted nulls and request
    review; never default to full-frame simply to avoid uncertainty.
11. Do not propose pasting or copying reference content. Ask the editor to
    regenerate the relevant design in SOURCE's view, lighting and geometry.
12. Use supplied reference IDs with their assigned roles and exclusions.
    Do not send every available reference merely because it exists.
13. Request additional internal evidence within the allowed budget when
    needed, or recommend review. List missing pose/layout/global permission
    as an open question; never grant that permission yourself.
14. Do not add beautification edits unless requested. Do not drop mandatory
    details to reduce mask count or execution time.

Return AuditPlan with wire schema_version "0.5". The recommendation is
advisory. Application code will validate sources, policy, geometry and
backend capabilities before acting.
```

## User template

```text
STAGE: audit_plan

ORIGINAL_PROMPT:
{{ORIGINAL_PROMPT}}

SOURCE_METADATA_JSON:
{{SOURCE_METADATA_JSON}}
The attached SOURCE image is the image to evaluate, not a standard.

USER_SELECTIONS_JSON:
{{USER_SELECTIONS_JSON}}

KNOWLEDGE_CANDIDATES_JSON:
{{KNOWLEDGE_CANDIDATES_JSON}}

REFERENCE_IMAGE_MANIFEST_JSON:
{{REFERENCE_IMAGE_MANIFEST_JSON}}
Attached references have only the IDs listed in this manifest.

READ_ONLY_POLICY_JSON:
{{POLICY_SUMMARY_JSON}}

OUTPUT_SCHEMA:
{{AUDIT_PLAN_JSON_SCHEMA}}

Return only AuditPlan JSON. Include relevant negative, count, event and
relation requirements. Do not invent standards when evidence is incomplete.
```

## Context budget

Send only the relevant schema fields and reference subset. If a requirement ledger must be audited in multiple bounded groups, track full coverage and run consistency checks for coupled requirements. Do not split interacting people into semantically independent tasks. Count every additional call in the actual runtime report. Never truncate obligations to make the output fit.
