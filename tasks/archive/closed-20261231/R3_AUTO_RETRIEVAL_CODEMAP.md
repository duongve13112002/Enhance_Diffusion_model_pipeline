> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 automatic retrieval: code map of the current path (2026-10-06)

Read-only Explore investigation at base `4d572c9`, commissioned by the PM for user decisions 155-156. The paths are under `src/image_correction/` unless they start with `configs/`. **[Inference]** marks the investigator's reading, not something the code states.

**Bottom line.** The knowledge service can already retrieve and freeze a bundle, but only for one requirement at a time, through curator HTTP calls. Automatic correction never calls it, never gives the planner reference candidates, and never uses the verifier projection.

## 1. Retrieval

- **Query unit.** One ledger requirement per call: `retrieve(requirement, query_vector)` (`reference_retrieval.py:319-393`). `requirement.text` is both the FTS5 query and the embedded text. The production service requires `request.query == requirement.text`, plus a caller-supplied `ledger` and `applicability_context` (`knowledge_production.py:1516-1537`). The embedding uses the configured instruction (`knowledge_production.py:596`, `:201`; `configs/dev.yaml:1235`).
- **Indexed documents.** One per (asset, role), `record_id = "{asset_id}:{role}"` (`knowledge_index.py:424-461`). The searchable text is canonical JSON of the asset, applicability, transfer policy, rights and evidence, not prose (`knowledge_index.py:587-604`).
- **No score threshold.** Only `candidate_limit`, then `per_requirement_limit` (`reference_retrieval.py:349`, `:352`), then the API `limit` (`knowledge_production.py:624`).
- **Fusion `weighted_sum_v1`:**
  - lexical = 1/rank of the bm25 order (`:567-586`);
  - dense = (cosine + 1) / 2 (`:717-722`);
  - fused = (wL·lex + wD·dense) / (wL + wD) (`:356-358`).
  - [Inference] An unrelated record still scores about 0.5 dense, so a threshold needs calibration.
- **Index-time drops.** A record is dropped unless it is active, curator-approved, has an ACTIVE asset, and has rights with `INDEX_TEXT` that have not expired (`knowledge_index.py:741-745`, `:374`, `:379`, `:753-760`). Withdrawn or unverified assertions, stale provenance and conflicts fail the whole build (`:476-477`, `:527-528`, `:584`).
- **Query-time gates** (`knowledge_index.py:607-682`): approved source; rights against `required_rights_actions` (default `INDEX_TEXT`, `:96`); `TARGET_IDENTITY_MATCH` needs `context.target_entity_id` (`:644`); facets for jurisdiction, organization, role, version/time and season (`:183-191`), where a missing context facet gives UNKNOWN (`:703-705`); negated facts. Any FAIL gives REJECTED; any UNKNOWN gives NEEDS_REVIEW (`references.py:435-447`, `:472-480`).
- **Settings.** `config.py:3661-3693` and `knowledge_runtime.py:216-232`. `candidate_limit` must be ≥ 20 (`config.py:3669`). `dev.yaml:1303-1321`: lexical 0.45, dense 0.55, candidate_limit 20, per_requirement_limit 20; bundle max_entries 64, max_entries_per_requirement 8, max_age 3600 s. The values are the same in the other profiles.

## 2. Bundle building

- **Callers.** Only the curator HTTP routes `POST /knowledge-v1/retrieval`, `/bundles` and `GET /bundles/{id}` (`knowledge_api.py:1487-1522`, curator identity `:745`).
- **Freeze rules:**
  - re-run retrieval and refuse if the result changed (`knowledge_production.py:689-695`);
  - selection ≤ min(64, 8) and all ACCEPTED (`:701-720`);
  - refuse unapproved evidence and open conflicts (`:766-802`);
  - freezes **exactly one** requirement (`:803-810`).
- **READY status** only when no ledger requirement is unresolved (`reference_bundles.py:239-247`, `:303`, `:178-181`). [Inference] A multi-requirement ledger therefore gives NEEDS_REVIEW.
- **Projections.** Selection is round-robin across requirements (`reference_bundles.py:228-258`).
  - editor: role in `EDITOR_INPUT_ROLES` and `USE_AS_EDITOR_INPUT` (`references.py:91-99`; `reference_bundles.py:411-416`);
  - cloud editor: also `SEND_TO_CLOUD` and retention (`:419-422`);
  - verifier: all selected entries (`:308`).
  - **No cap tied to the editor's reference limit.**

## 3. Correction side

- **Request.** `CorrectionRequestV06.reference_bundle` = bundle_id, snapshot_id and sha256 (`contracts.py:154-161`, `:265`). `explicit_reference_ids` ≤ `policy.max_reference_images` (default 8, `contracts.py:89`, `:212-215`). The full bundle JSON rides in the job submission (`correction_jobs_api.py:49`, `:289`).
- **Binding.** `bind_schema_06_request` checks integrity (a self-hash), identity, READY status, expiry and the explicit subset, then picks the cloud or local projection (`reference_pipeline.py:131-178`). `automatic_retrieval_used=True` only means that a bundle was attached.
- **From plan to editor:**
  - The ordered references are the plan's `edit.reference_ids` in first-seen order (`support_assembly.py:915-917`).
  - Their count must be ≤ min(the capability's, the policy's `max_reference_images`) (`:928-931`).
  - The bindings and images must equal the plan-referenced assets (`:935-938`).
  - Authorization requires the support evidence to equal the **whole** editor projection (`reviewed_authorizations.py:1337-1355`), and the plan's reference→requirement scope to equal the destination scope (`:1316-1327`).
- **Routes:**
  - Images Edit refuses more than `max_reference_images` (`openai_images_editor.py:1020`) and sends SOURCE, then the references in order (`:1103-1145`). Its limit must equal the capability evidence (`:543`, `:1447`, `:349-352`), and the listener `reference_hard_limit` must be ≥ the binding's (`config.py:3216-3220`).
  - FLUX private HTTP requires exactly `reference_hard_limit` exercised references (`flux2_private_http.py:726-727`).
  - The Qwen budget counts references and RoPE frames (`correction_production.py:631-657`).
  - Gemini uses min(configured, exercised) (`gemini_editor.py:763`, `:224`).
- **Prompt naming:**
  - The FLUX reference projection uses **image indexes** ("Use images 2, 3"; "Image N (role)") (`flux_reference_prompt.py:59-61`, `:86-108`).
  - The V06 prompt (Qwen, Gemini) uses `REFERENCE:<asset_id>`, with no ordinal (`edit_compiler.py:179-186`, `:206-226`).
  - Gemini interleaves a role label before each image (`gemini_editor.py:516-529`).
  - The description is only a generic `"Approved {role}."` (`support_assembly.py:1002`). The selector and assertion text never reach the editor.
- **Verifier.** It gets the editor request's references (`visual_composition.py:469-480`). `verifier_references` is never read (`reference_pipeline.py:61`, `:170`).

## 4. Planner link

- **Exists.**
  - Ledger requirements have stable IDs and kinds, including ENTITY (`requirement_ledger.py:218-226`).
  - The plan carries `requirement_ids`, `target_entity_ids` and `reference_ids` (`audit_plan.py:166-240`, `:320-328`).
  - The plan has a `retrieval_requests` field (`audit_plan.py:364-374`, `:467`).
- **Missing.**
  - Observation audit hard-codes `retrieval_requests: []` (`observation_audit.py:565`).
  - The production audit is built with no references or knowledge candidates (`correction_production.py:858`), so automatic plans cannot cite references; unknown IDs are refused (`audit_plan.py:594-602`).
  - References reach editors only through the reviewed-fork operator path (`correction_review_operator.py:151`, `:539`, `:1526-1572`).
  - There is no Python client for `/knowledge-v1/retrieval` or `/bundles`.

## 5. Gaps for automatic in-request retrieval

1. **Query unit.** Planner objects are never turned into retrieval queries or a `RequirementApplicabilityContext` (target entity, facets), so the identity and facet gates cannot pass.
2. **Threshold.** There is no minimum score, and the dense scale needs calibration.
3. **Caps.** 20 → 8 per requirement and 64 in total, none tied to the route's `max_reference_images`. Authorization requires the plan to use the whole editor projection, so the bundle must be sized per route.
4. **Bundle scope.** The freeze covers one requirement only, and any unresolved requirement gives NEEDS_REVIEW; there is no "no reference needed" status. The bundle's ledger must match the reviewed job ledger (`reviewed_authorizations.py:957-961`), but today the bundle is submitted before that ledger exists.
5. **Identity.** No non-curator service identity exists for correction jobs, and there is no server-side bundle fetch; a client-supplied bundle is trusted after its self-hash check.
6. **Reference bytes.** No path loads blobs from the knowledge store into `ReferenceImageEvidence`.
7. **Editor prompt.** The V06 prompt has no image-index naming, and no route passes descriptive text.
8. **Verifier.** The verifier projection, including verification-only and negative references, is unused.

## 6. Configs

Every profile has `knowledge.enabled: true`, with index, retrieval and bundles enabled. In `dev.yaml`, the correction order is `[flux2-klein-images-edit, sdxl-images-edit]`, and both have `max_reference_images: 0`. Qwen 1536 has 2 references (not in the order), and Gemini has 4 configured (effective limit = evidence). [Inference] In dev today, no correction route in the order accepts references.
