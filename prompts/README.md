# Runtime Prompt Registry

Prompt revision: **V06**. Wire schema: **0.5**. Audit, schema-repair, retrieval, instance resolution, editing and verification stages have runtime implementations; the registry documents their contracts. A minimal live audit and later bounded stage evidence do not certify broad prompt quality. The instructions to the coding agent are in [AGENTS.md](../AGENTS.md), not in these runtime prompts.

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
| `REQUIREMENT_LEDGER_V13` | Exact spans, reply-local entity bindings (superset rule restricted by kind) and atomic coverage (wire `requirement-planner-wire-v4`, payload v3) | Code: `requirement_planner.py`, `planner_wire_schema.py`; [guidance](vlm/requirement-planner.md) | Every planner call for a segment the application cannot type itself. |
| `OBSERVATION_AUDIT_V01` | Per-requirement observations, then edit proposals for violated items | Code: `observation_audit.py` | When `requirement_planner.audit_protocol: observation_first_v1`. |
| `OBSERVATION_VERIFY_V02` | Kind-bound per-requirement, per-preservation and damage observations of CANDIDATE | Code: `observation_verify.py` | Local calls when `verification.protocol: observation_first_v1`. |
| `OBSERVATION_VERIFY_V03` | Global verification with SOURCE/CANDIDATE structural comparison | Code: `observation_verify.py` | Global calls when `verification.protocol: observation_first_v1`. |
| `GENERATION_REFERENCE_VERIFY_V01` | Keep or drop each retrieved generation reference against the original request | Code: `generation_reference_verification.py`; [contract](vlm/generation-reference-verify.md) | Once per generation job with references, when `retrieval.reference_verification.mode: on`. |
| `PLACEMENT_REFINE_V08` | Integer footprints, trusted total, anchor, kept-object boxes, other salient scene objects and visible instances for an object a requirement adds | Code: `observation_audit.py` | After an `add_missing_object` proposal, when `placement_planning.enabled` and the policy approves placement scope. The application validates every box. |

`PLACEMENT_REFINE_V06` above documents the full-audit sub-stage and is not used by the observation-first audit.

Optional query, resolve, V06 placement and schema-repair calls share `max_extra_vlm_calls`. A V08 placement call is instead bounded by `placement_planning.max_placements_per_audit` (always 1: one group for the human F4 path and the closed grammar). Enabled automatic ADD with `count_reading: vlm_reading` has no kind cap (decision 282b): it batches kinds into one call while their context fits `max_placement_context_bytes`, places a count above the 64-box reply bound by chunk calls of 64, and admits each further call only while it fits `planning_timeout_seconds` (decision 278 sets no product limit on the count). The reading variant `PLACEMENT_READ_V01` (`observation_audit.py`) sends the original prompt with the image and asks for the count form, value and verbatim span (decision 282d); only its schema repairs use the shared budget, further capped by `placement_planning.max_schema_repairs`. A per-stage upper bound does not add another independent budget. Audit and normal verify are separate ordinary calls.

The application merges placement requirements only on a whole-sentence slot match: nominal with exact modifiers, owner, sentence frame, predicate and place (including anchor or holder identity). In all nine open modifier positions, every modifier must belong to the head-independent allowlist `coherent`, `intact`, `lakeside`; every other modifier, including colour, material, size, shape and finish, routes to review (decision 137). Bare nouns are unchanged when no other requirement mentions the target; an outside requirement that shares a word with the target (for example `a cat bowl`, `a dog next to the cat` or `the tail of the cat is long` beside `a cat`) now goes to review. Plural equivalence applies only to the head noun. Count leads use a complete allowlist of identity-free forms, with retained owner/demonstrative determiners bound separately; holder/place count leads refuse. Raw and NFKC ledger text must pass the closed ASCII letter/digit/space alphabet (plus the ASCII hyphen inside the closed compound numerals) with at most a final period; only recognized NEGATIVE contractions allow an apostrophe. Owners must be certified determiners and agree across target, counts and grouped requirements. The model cannot repair or override these authorization rules. See [the placement rules](../docs/architecture.md#logical-flow), [accepted residuals](../tasks/R2_C2R_RESIDUALS_TASK.md#acceptance) and [N1 acceptance](../tasks/R2_C2R_RESIDUALS_TASK.md#n1-acceptance).

## Code-owned protocol prompts

`OBSERVATION_VERIFY_V01` remains historical provenance only.

`REQUIREMENT_LEDGER_V09` remains historical evaluation provenance. V11 lets (and V12 keeps letting) the planner propose zero-based entity references; the application validates them before minting durable IDs. V2 replies still use containment inference. V3 conflicts block the ledger; no live quality improvement is claimed. See the [binding contract](../contracts/REQUIREMENT_PLANNER.md).

The three code-owned revisions above are short grammar-bound protocols for the local 2B model. The application segments the prompt and owns every durable ID, span, dependency, region and recommendation; the model quotes segment text, proposes reply-local entity references, picks enumerated labels and writes short evidence or instructions. Each observation item restates a fixed `const` text right before its answer, the grammar emits the free-text field before the label, and evidence excludes quote, backslash and control characters so a grammar converter cannot let the model end the JSON string early. `full_audit_plan_v06` and `full_payload_v06` keep the V06 templates for explicit comparison and reviewed Luna replay. The local SDXL adapter does not receive `EDIT_INSTRUCTION_V06` text: it receives a deterministic projection (repaired requirement texts, then reviewed change instructions) and fails with `prompt_too_long` instead of letting CLIP truncate it; the compiled V06 instruction remains the bound provenance record. See [N026](../docs/note/N026-language-neutral-planner-observation-audit.md).

## Rendering and inputs

Each call receives only its base/stage template, the necessary schema and relevant data/images. Do not send this entire repository or every example to Qwen 2B. Start with a compact zero-shot contract; add a relevant example only if measured benefit justifies context cost.

The application renders `{{VARIABLES}}` from validated data. Serialize JSON safely; never eval template values. Images must be transmitted through actual multimodal input and labeled `SOURCE`, `CANDIDATE`, `REFERENCE:<id>`, or `REGION_PREVIEW:<id>` with a manifest of order, dimensions, crop mapping and hashes. Do not let the VLM infer anonymous image indices.

For reference-free FLUX correction, `flux_correction_compact_v1` compiles the validated plan into one short instruction. Each edit keeps its requirement text and area binding, with one shared preservation list and no editor-inert IDs. The final compiler binds the exact text and template SHA-256 in `CompiledEditorInstruction`; literal `{{...}}` in reviewed text remains literal. Reference plans retain `flux_reference_compact_v1` and its ordered image transfer rules. Check A runs each route's final text compiler before review and again at trusted authorization registration/import; check B counts the selected final projection before dispatch. Both use the exact chat template and the configured limit, no higher than the currently qualified project ceiling of 512. Overflow refuses without truncation. See [N046](../docs/note/N046-flux-correction-prompt-budget.md).

Deterministically compile the editor instruction from validated changes rather than adding a mandatory prompt-writing agent. Provider-specific appendices must match actual capabilities. No keys, local secrets or unnecessary paths belong in prompts.

## Versioning and evaluation

The English rewrite changes runtime wording, so these are V06 templates even though wire field names remain 0.5. Store template version and hash in every manifest. Do not reuse old approvals/cached plans as if prompts were unchanged. Regression tests must cover paraphrases, negation, multi-entity roles, absence, occlusion, fine detail, events, global changes and no-op. See [prompt evaluation](../tests/VALIDATION_AND_PROMPT_EVAL.md).
