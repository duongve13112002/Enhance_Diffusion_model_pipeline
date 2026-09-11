# Runtime Prompt Registry

Prompt revision: **V06**. Wire schema: **0.5**. Audit and schema-repair rendering are implemented in Sprint 2; other stage templates remain specifications for later adapters. One minimal live audit passed, but that does not certify broad prompt quality. The instructions to the coding agent are in [AGENTS.md](../AGENTS.md), not in these runtime prompts.

Write runtime instructions and ordinary generated explanations in English. Original prompt spans, required image text, proper names and intentional multilingual fixtures retain the language needed by the task. The user's conversational language is independent of repository language.

| Prompt ID | Stage | Location | Required? |
|---|---|---|---|
| `VLM_BASE_V06` | Common local VLM rules | [base](vlm/base.md) | Every VLM call. |
| `AUDIT_PLAN_V06` | Requirements, observations and proposed changes | [audit-plan](vlm/audit-plan.md) | Except explicitly labeled replay. |
| `RETRIEVAL_QUERY_V06` | Additional internal evidence queries | [retrieval-query](vlm/retrieval-query.md) | Optional and bounded. |
| `INSTANCE_RESOLVE_V06` | Select among real segmentation candidates | [instance-resolve](vlm/instance-resolve.md) | Only when needed. |
| `PLACEMENT_REFINE_V06` | Propose future support | [placement-refine](vlm/placement-refine.md) | Optional; not a geometry guarantee. |
| `SAM_QUERY_RULES_V06` | Compile concept/box prompts | [query-rules](sam3/query-rules.md) | When grounding. |
| `EDIT_INSTRUCTION_V06` | Compile validated edits | [edit-instruction](editor/edit-instruction.md) | When editing. |
| `GEMINI_GUIDE_APPENDIX_V06` | Explain an optional visual hint | [edit-instruction](editor/edit-instruction.md) | Only in guide mode. |
| `LOCAL_NATIVE_MASK_APPENDIX_V06` | Explain tested native mask input | [edit-instruction](editor/edit-instruction.md) | Only in native mode. |
| `VERIFY_V06` | Requirement completion and preservation | [verify](vlm/verify.md) | After an edit. |
| `SCHEMA_REPAIR_V06` | Unambiguous structural repair | [schema-repair](vlm/schema-repair.md) | Bounded structural-error retry. |

Optional query, resolve, placement and schema-repair calls share `max_extra_vlm_calls`. A per-stage upper bound does not add another independent budget. Audit and normal verify are separate ordinary calls.

## Rendering and inputs

Each call receives only its base/stage template, the necessary schema and relevant data/images. Do not send this entire repository or every example to Qwen 2B. Start with a compact zero-shot contract; add a relevant example only if measured benefit justifies context cost.

The application renders `{{VARIABLES}}` from validated data. Serialize JSON safely; never eval template values. Images must be transmitted through actual multimodal input and labeled `SOURCE`, `CANDIDATE`, `REFERENCE:<id>`, or `REGION_PREVIEW:<id>` with a manifest of order, dimensions, crop mapping and hashes. Do not let the VLM infer anonymous image indices.

Deterministically compile the editor instruction from validated changes rather than adding a mandatory prompt-writing agent. Provider-specific appendices must match actual capabilities. No keys, local secrets or unnecessary paths belong in prompts.

## Versioning and evaluation

The English rewrite changes runtime wording, so these are V06 templates even though wire field names remain 0.5. Store template version and hash in every manifest. Do not reuse old approvals/cached plans as if prompts were unchanged. Regression tests must cover paraphrases, negation, multi-entity roles, absence, occlusion, fine detail, events, global changes and no-op. See [prompt evaluation](../tests/VALIDATION_AND_PROMPT_EVAL.md).
