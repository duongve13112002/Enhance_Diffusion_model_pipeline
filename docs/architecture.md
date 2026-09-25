# Architecture and Non-Negotiable Behavior

Read [the design index](README.md) and [working rules](../AGENTS.md). This is a specification, not evidence of deployed behavior.

## Scope and authority

The user already has prompt enhancement and diffusion generation in an upstream service. Add correction without replacing that upstream system. The mandatory inputs are the original prompt and its generated image. The enhanced prompt is optional and non-authoritative. User selections, optional knowledge/reference data and an explicit policy may also be supplied. Prompt content may use natural language, tags, JSON, XML or another caption representation. Wire schema 0.5 preserves the exact prompt string; the richer raw bytes/media type/hash/parser-diagnostics envelope in N003 is a proposal for the next reviewed schema rather than an undocumented current field set.

Support entities, attributes, counts, identity, spatial/visual relations, actions, multi-entity events, whole-scene conditions, and negation. Generality comes from requirement representation and operation selection, not from pretending every concept has a canonical reference image.

The original prompt and confirmed selections define intent. An enhanced prompt may help retrieval but cannot create mandatory requirements. Approved standards add requirements only when their applicability is established. Context evidence explains meaning but does not impose a visual target. The generated image is observational evidence, not ground truth. Illustrative references do not override the user's request. The VLM proposes; application validators enforce identifiers, geometry, capabilities, and permissions.

The coding-agent test environment is CPU-only by default. The user's 8GB GPU is a separate integration environment; H200 validation happens later. Production-oriented engineering does not mean quality or latency have already been certified.

## Logical flow

```text
Original prompt + generated image + optional enhanced prompt + selections + policy
    -> normalize source and calculate hashes
    -> optional semantic retrieval / explicit references
    -> local Qwen audit and proposed plan
    -> source, identifier, geometry and policy validation
    -> explicit reviewed/frozen replay boundary
    -> unchanged / needs_review / valid edit proposal
    -> SAM 3 Transformers for existing content
       + host-subregion / proposed placement / permitted global support
    -> instance selection and edit-support checks
    -> editor capability and permission gate
    -> ordered editor routes: Gemini (gemini_interactions),
       project editor service (project_editor_v1), or external
       OpenAI Images Edit server (openai_images_edit)
    -> retain raw candidate and metadata
    -> technical checks + visual verification
    -> passed_automated_checks / needs_review / not_completed /
       unsupported / failed
```

Boxes in this flow are responsibilities, not necessarily separate models or calls. No segmentation is required for a justified no-op or an authorized global edit. Optional query refinement, instance resolution, placement refinement, and schema repair share a bounded extra-call budget.

The deployment direction is a provider-neutral pipeline with separate orchestrator, Qwen VLM, SAM 3, embedding and editor service boundaries. Every stage may use a project-managed process or any explicitly configured compatible external service; self-deployment and localhost are not requirements. Both modes implement the same versioned request/response, capability and concurrency contracts. External transport uses HTTPS, opaque project-local credentials and bounded bytes or logical object identities rather than shared filesystem paths. The project retains its client-side artifacts under the project root and does not claim remote service models/caches/runtimes as local artifacts. A stage never silently falls back to a public or alternate provider. See [N004](note/N004-service-runtime-and-quality-gates.md).

Durable correction tries `correction.candidate_policy.ordered_service_ids` in order. Each route uses one of three editor protocols: `gemini_interactions` (hosted Gemini, always a third-party data boundary), `project_editor_v1` (the project's managed or external editor service, project-operated) or `openai_images_edit` (an OpenAI-compatible Images Edit server such as self-hosted vLLM-Omni or SGLang Diffusion, R2 WP7). An Images Edit route declares `data_boundary: self_hosted | third_party`. That value, not the protocol, decides whether request assets use the cloud reference projections and whether `policy.allow_cloud` is required. A third-party Images Edit route is evaluation-only. A self-hosted one may be production-eligible only with live-endpoint evidence bound to its exact endpoint, runtime, model variant and data boundary. Every route's capabilities come from hash-bound evidence, and the route is chosen by configuration only. See [editors](editors.md#durable-correction-route-r2-wp7).

**Upgrade rule for the durable SQLite stores (R2 WP12-A0).** The correction job store (schema 6), the Gemini call ledger (schema 4) and the knowledge store (schema 3) record a random token with every commit. The first process of the new build migrates an older file additively when it opens it. Stop every process of the older build that uses a store before upgrading: an older process that is still running keeps writing commits without tokens, and the new build then fails closed with an error that names the generation, such as `commit token is missing at generation N`. That file needs a restore from a backup taken before the mixed writes, or a re-created store; it is never repaired silently. Several new-build processes may open and migrate the same file at the same time.

Windows and Linux are global supported platforms, not a Sprint-specific option. Shared contracts, request payloads and lifecycle semantics are OS-neutral. Native runtime acquisition/build, executable names, permissions and live evidence are platform-specific and must be selected explicitly; Windows evidence never certifies Linux/H200 behavior.

## Invariants

| ID | Requirement |
|---|---|
| R01 | Exact keyword matching is not the primary intent/retrieval mechanism. |
| R02 | The core does not depend on a fixed clothing-slot schema. |
| R03 | Entity, attribute, count, relation, event, global and negative requirements are representable. |
| R04 | Missing, occluded, out-of-frame and too-small observations are distinct. |
| R05 | Segmentation of existing content is distinct from proposed future layout. |
| R06 | No reference-asset paste or hidden candidate compositing to conceal preservation errors. |
| R07 | A planner mask is not automatically a hard constraint for an editor. |
| R08 | Do not invent exact standards when authoritative data is missing. |
| R09 | An unresolved mandatory requirement prevents whole-request acceptance. |
| R10 | A valid image can produce no-op without an editor call. |
| R11 | Do not assume one mask requires one diffusion call. |
| R12 | Coupled relations/events retain the context required for a coherent edit. |
| R13 | Default segmentation is SAM 3 through Transformers, not the native repository API. |
| R14 | Gemini and local adapters have separate capabilities; neither impersonates the other. |
| R15 | Cloud and edit permissions belong to the user/application, not model output. |
| R16 | Successful transport is distinct from correct image content. |
| R17 | A small VLM is not an independent certificate for every detail. |
| R18 | Mock, replay, CPU live, GPU live, cloud live and server benchmarks are distinct evidence. |
| R19 | Cache keys include source, references, policy, prompt and implementation revisions. |
| R20 | No silent reduction of requirements, references, resolution, or permissions to meet budgets. |
| R21 | Shared project behavior supports Windows and Linux; platform-native artifacts may never be mixed. |
| R22 | Managed services unload or stop at zero runnable/in-flight work on success, failure, timeout and cancellation. |
| R23 | Remote microservice endpoints are explicit HTTPS deployments with credentials and no localhost-only protocol assumption. |
| R24 | Every offline GPU service uses every explicitly selected compatible GPU through per-device workers or an actually supported sharding topology; a selected device cannot be ignored silently. |
| R25 | A schema-valid VLM plan is not executable until semantic coverage and provenance pass application review and the plan is frozen. |

## Module boundaries

| Module | Input and output | Forbidden shortcut |
|---|---|---|
| InputNormalizer | Image bytes to canonical RGB source, hashes and size. | Overwrite the source or resize it silently. |
| KnowledgeResolver | Prompt/selections to candidate records and references. | Approve a standard by similarity to an already-wrong output. |
| VisionController | Source, intent and candidates to AuditPlan. | Emit actual pixel masks, arbitrary paths, or self-granted permissions. |
| PlanValidator | Proposal plus registries/policy to valid plan or errors. | Fill missing semantics with guesses. |
| Sam3TransformersGrounder | Image and concept/box prompts to actual instances. | Invent a mask for an absent object. |
| MaskComposer | Instances and approved proposals to support masks. | Use full-frame as fallback for failed detection. |
| EditorAdapter | Validated EditRequest to raw generated candidate. | Hide soft-hint versus native-mask differences. |
| CorrectionService | Pre-registered reviewed execution plus canonical binary parts to one bounded pipeline result. | Reconstruct context-bound trusted objects directly from untrusted HTTP JSON. |
| Verifier | Frozen requirements, before/after and references to checks. | Treat the planner's conclusion as ground truth. |
| ResultGate | Checks, diagnostics and policy to status. | Average away a mandatory failure. |
| ResourceManager | Stage tasks and device profile to owned execution. | Kill unrelated processes or infer cancellation from timeout. |

## Implementation strategy

Start with one controller and one editor implementation path per provider. Scene-level and precision-level changes remain distinguishable in the plan, but two large local editor models are not mandatory. Additional experts, geometry solvers, training, or repeated editing require measured benefit and explicit scope approval.

The default remains one coordinated editing round, not one round per mask. Multiple devices serve independent eligible jobs through a dynamic queue. One scene's dependent operations must preserve their ordering and context. See [GPU execution](gpu-execution.md).
