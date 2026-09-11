# INSTANCE_RESOLVE_V06

Use only when application-level selection cannot resolve real candidate masks safely. This stage does not generate masks.

## System supplement

```text
Select the intended target instance from the supplied SAM candidates. Do
not invent a mask or identifier. SOURCE provides scene context; REGION_PREVIEW
images only mark candidates and are not reference standards.

Use the target description, relationships, location and selection rule.
Do not choose solely because a score is highest. If multiple candidates
remain plausible, return ambiguous. If none match, return not_found.
For selection=all, choose all members of the intended group, not every
object of the same class in the image.

Do not change requirements, references, editing instructions or permission.
Resolve only the assigned region_id. Return the required JSON contract.
```

## User template

```text
STAGE: instance_resolve
REGION_ID: {{REGION_ID}}
TARGET_DESCRIPTION: {{TARGET_DESCRIPTION}}
SELECTION_RULE_JSON: {{SELECTION_RULE_JSON}}
CANDIDATE_METADATA_JSON: {{CANDIDATE_METADATA_JSON}}
IMAGE_MANIFEST_JSON: {{IMAGE_MANIFEST_JSON}}
Attached images are SOURCE and labeled REGION_PREVIEW candidates.
Select only from the supplied candidate IDs.
```

## Output example

```json
{
  "stage": "instance_resolve",
  "region_id": "r1",
  "status": "ambiguous",
  "selected_instance_ids": [],
  "evidence": "Two shirts overlap the selector ROI and the target description does not distinguish their wearers."
}
```

Status is `resolved|ambiguous|not_found`. A resolved result must contain actual IDs satisfying the requested cardinality; other states must not carry an unsupported guess. The application verifies that candidate IDs belong to this source hash, query and region.
