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
       an external project editor service (project_editor_v1), or an
       OpenAI Images Edit server (openai_images_edit), including each
       managed editor-serve's served /v1/images/edits
    -> retain raw candidate and metadata
    -> technical checks + visual verification
    -> passed_automated_checks / needs_review / not_completed /
       unsupported / failed
```

Boxes in this flow are responsibilities, not necessarily separate models or calls. No segmentation is required for a justified no-op or an authorized global edit. Optional query refinement, instance resolution and schema repair share a bounded extra-call budget. Missing-object placement has its own bounded one-call-per-object allowance (`max_placements_per_audit`); only its schema repairs consume the shared `max_extra_vlm_calls` budget.

**Missing-object placement (R2 C2, user decision 123).** In the observation-first audit, a violated requirement whose edit proposal is `add_missing_object` gets one `PLACEMENT_REFINE_V08` Qwen call per object to add, after the edit call:
- The call runs only when `placement_planning` is configured and enabled, the request policy has `placement_approval: approved_scope`, and nothing else already routes the plan to review. The target, required total, relation and anchor come from deterministic parsing of the trusted requirement text. A count is established only when the **entire requirement**, after Unicode NFKC normalization and casefolding, matches the closed grammar: optional complete lead phrase, exactly one cardinal (normalized ASCII digits 1-999 or one through twelve), the proposal's exact noun phrase under N5, and an optional closed tail. Leads are empty, exactly, only, just, the, these, those, its, his, her, their, with, has, have, is, are, there is, there are, there is exactly, or there are exactly. Tails are empty, `are present`, `are playing together` (C05), or `on the` followed by exactly a ledger ENTITY noun phrase. Each proposal and bound location/ENTITY noun slot must be certified in full: at most one determiner followed by one to five ASCII letters-only tokens, none of which is in the parser's finite function-word vocabulary (determiners, quantifiers and numbers, pronouns, auxiliaries, modals and copulas, negators, conjunctions, prepositions, degree adverbs and apostrophe-less contraction forms, drawn from standard English inventories). That vocabulary is reviewed and finite, not provably exhaustive, and open-class words are never interpreted: an open-class predicate such as `absent` repeated inside a certified slot is not detected (recorded residual). No predicate suffix or punctuation is discarded to certify an ENTITY. The counted phrase uses the same nominal certification, without a determiner after its cardinal. C02's balcony needs no count tail; its unrelated house-story count does not set a balcony total. Only ASCII letters/digits and whitespace survive lexical validation, with at most one final period. Any unconsumed word, unknown tail, apostrophe, other punctuation, additional numeric character or quantity word (including scale words such as billion/trillion) leaves the count unestablished. Scale words are detected quantities, not supported cardinal values. Every relevant group or outside COUNT/quantity-bearing requirement must match this same complete grammar and exact target noun phrase; conflicting totals refuse. Quantity detection examines both raw and normalized numeric characters so Unicode Roman numerals cannot disappear into the default-one path. With no relevant count or quantity the total is one, provided the proposal noun slot is certified. This conservative English parser is not a general natural-language interpreter. A target named by a NEGATIVE requirement under the same NFKC/casefold comparison, or text the binding cannot resolve, is refused before any placement call. Add proposals are grouped by target identity: NFKC, casefold, the certified nominal and any possessive or demonstrative determiner; only an article (`a`, `an`, `the`) is dropped. Proposals whose identities are equal form one group, bound once and only when every grouped requirement itself names the target (a requirement that names the object only by a pronoun refuses the group). Two groups whose head nominals match up to number (`cup`/`cups`, `child`/`children`), differ only in an identity-bearing determiner (`his cup`/`her cup`, `cup`/`this cup`), or whose totals come from the same quantity-bearing requirement are refused with `placement_target_ambiguous` before any call; the final cross-group check repeats the head-nominal comparison over all accepted decisions. Number tolerance undoes regular `-s`/`-es`, `-ies`, `-ves` (to `-f`) and `-men` endings without a lexicon and knows a closed list of irregular plurals (`children`, `people`, `mice`, `lice`, `geese`, `feet`, `teeth`, `oxen`, `knives`, `lives`, `wives`); an irregular plural outside that list is another word to the parser (recorded residual). Otherwise the requirement goes to review with a reason code (`placement_not_configured`, `placement_not_permitted`, `placement_not_attempted`, `placement_negative_requirement`, `placement_target_unbound`, ...).
- Qwen returns integer boxes on a 0-1000 grid: the visible instances, the anchor box (its name and relation are fixed by the trusted text: `on`, `in`, `above`, `below`, `left of`, `right of`, `next to`), the boxes of every object another requirement keeps, the other salient objects in and around the chosen place, a negation conflict, and the new footprints. With no relation, Qwen chooses free or background space.
- The application checks, in order: box validity, boxes for every kept object the verdict call saw, the trusted total and the configured instance limit, negation, configured size bounds, no contact with a kept object (only the kept item whose box matches the `on`/`in` anchor box is exempt), relation geometry, configured occlusion of the union of all new footprints over the anchor, host, visible instances, scene objects and each other, and plausible scale. The first failed check is the review reason code, which also reaches the gate's `NEEDS_REVIEW` outcome.
- An accepted placement becomes an `add` edit with one `placement` region per footprint. For `on`/`in`, the host becomes an `existing` region (SAM) that is the placement's parent: it locates the object but is not edit support, and a footprint that does not touch the SAM host mask stops with `support_empty_host_intersection`, or with `support_insufficient_host_contact` when less than the configured `placement_planning.min_host_contact_fraction` (never below the 0.1 safety floor) of it lies on that mask. Without that setting such a placement stops with `placement_host_contact_unconfigured`.
- Editors get the footprint by their capability: a native mask, a soft region guide (Gemini), or only the region description with its location in words (mask-less Qwen-Image).
- Each placement call may spend at most `max_schema_repairs` structural repairs, bounded further by the request's shared `max_extra_vlm_calls`; an invalid reply routes to review (`placement_response_invalid`). Placement never widens edit permissions: placement edits still need trusted approval and reviewed support evidence.

The deployment direction is a provider-neutral pipeline with separate orchestrator, Qwen VLM, SAM 3, embedding and editor service boundaries. Every stage may use a project-managed process or any explicitly configured compatible external service; self-deployment and localhost are not requirements. Both modes implement the same versioned request/response, capability and concurrency contracts. External transport uses HTTPS, opaque project-local credentials and bounded bytes or logical object identities rather than shared filesystem paths. The project retains its client-side artifacts under the project root and does not claim remote service models/caches/runtimes as local artifacts. A stage never silently falls back to a public or alternate provider. See [N004](note/N004-service-runtime-and-quality-gates.md).

Durable correction tries `correction.candidate_policy.ordered_service_ids` in order. Each route uses one of three editor protocols: `gemini_interactions` (hosted Gemini, always a third-party data boundary), `project_editor_v1` (an external project editor service, project-operated) or `openai_images_edit` (an OpenAI-compatible Images Edit server such as self-hosted vLLM-Omni or SGLang Diffusion, R2 WP7). Since R2 WP12-A2, correction reaches the managed SDXL, FLUX.2 Klein and Qwen-Image-2.1 editors only through each `editor-serve`'s own `POST /v1/images/edits`, as `self_hosted` `openai_images_edit` routes; an ordered managed `project_editor_v1` route is refused, and `/v1/edit` remains for qualification and smoke tools ([served Images Edit](editors.md#served-images-edit)). An Images Edit route declares `data_boundary: self_hosted | third_party`. That value, not the protocol, decides whether request assets use the cloud reference projections and whether `policy.allow_cloud` is required. A third-party Images Edit route is evaluation-only. A self-hosted one may be production-eligible only with live-endpoint evidence bound to its exact endpoint, runtime, model variant and data boundary. Every route's capabilities come from hash-bound evidence, and the route is chosen by configuration only. See [editors](editors.md#durable-correction-route-r2-wp7).

**Independently deployable services (R2 WP12-A1).** Each service is started from its own standalone profile.

**Standalone profiles:**
- A standalone profile (`service_profile: sam3 | editor | vlm | knowledge | embedding | correction`, examples in `configs/services/`) validates only the sections that service owns.
- The correction profile knows each downstream only by endpoint, protocol, identity and key.
- A full single-host profile (`service_profile: null`, for example `dev.yaml`) remains the managed-local development mode.
- Serve commands load their profile with `load_service_settings`: `sam3-serve`, `editor-serve`, `vlm-serve`, `knowledge-serve`, `embedding-serve` and the correction serve path. A profile of another kind is refused.

**Inbound boundary (`service_boundary.py`):**
- A non-loopback bind requires `allow_remote_bind`, `tls.mode: service` and an `inbound_api_key_file` under `.secrets/` of at least 32 characters in the RFC 6750 `b64token` grammar (one grammar for every service, checked at load).
- The key is compared in constant time with the single `Authorization` header, as raw bytes. A non-ASCII header is a 401, never a 500.
- An encrypted TLS private key is refused at load; the preflight never prompts for a passphrase.
- No service app serves `/docs`, `/redoc` or `/openapi.json`.
- Wire format: SAM 3 and the editor take the raw key as the whole header value (their existing wire contract); knowledge, embedding, correction and the VLM gateway take `Bearer <key>`.
- A failure is a fixed 401 body with no detail.
- `GET`/`HEAD /health` (correction: `/health/live`) stays public.
- In knowledge and correction, a key maps to exactly one configured `gateway_actor_id`.
- `tls.mode: proxy` keeps the listener on loopback behind a same-host TLS proxy. Forwarded headers are honoured only from the listed loopback proxy addresses; uvicorn's environment-driven `proxy_headers` is always off.

**Outbound trust:** every outbound HTTP binding declares `tls_ca_bundle_file`. A configured bundle becomes a verifying `ssl.SSLContext` passed to httpx or the OpenAI client as `verify=`; `null` keeps the default store. No client disables verification. See [configs/README.md](../configs/README.md#standalone-service-profiles-r2-wp12-a1).

**VLM:** `llama-server` is never exposed. `vlm-serve` runs an authenticated gateway in front of the loopback replicas. The gateway forwards only the WP10 chat-completions request shape and rejects anything else with 400: inline PNG, JPEG or WebP data URLs whose decoded magic bytes match the declared type, within the image byte budgets, the configured image count and pixel bound; `n = 1`; no streaming; a capped max-tokens field; samplers, seed and stop sequences within the WP10 ranges; and a `json_schema` within configured byte and depth caps. Admission overflow is 429 `overloaded`; the uvicorn connection guard (`max_open_connections`) answers 503 before the application runs. That guard counts unauthenticated connections, so a remote gateway bind must sit behind a proxy or network ACL (accepted and documented; PM decision pending user review).

**Liveness of owned GPU work:** the embedding service and the knowledge service with an in-process managed embedding answer `/health` with 503 and a public reason (`gpu_lease_stranded` or `backend_cleanup_failed`) once a failed unload leaves a lease or device memory in an unknown state; only a restart recovers.

**Outbound keys:** one outbound `service_api_key_file` authenticates exactly one `(scheme, host, port)` listener. Bindings to the same listener may share it; configuration loading refuses a key shared across listeners. The same check covers the profile's own `inbound_api_key_file` values (one owner per listener section, and per `service_id` for managed editors) and `editor.gemini.api_key_file`, so no key file is both a listener's inbound key and a client or provider key.

**GPUs** are shared between services only through the host-local lease described in [GPU execution](gpu-execution.md#sharing-gpus-between-independent-services-r2-wp12-a1). See [N036](note/N036-wp12-service-independence-audit.md) and [N037](note/N037-wp12-service-boundary-libraries.md).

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
