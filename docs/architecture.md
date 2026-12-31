# Architecture and Non-Negotiable Behavior

## VLM/LLM role selection (decision 1011)

The runtime validates the named backend registry and each active role's backend binding before composition. Planner, audit, edit and generation verification, enhancement, concept selection and other model roles have their own identities. Their grants, call budgets, attestation policies and transport capabilities are enforced on the selected role. Sharing is allowed and recorded in a warning and the job record. A provider failure produces the role's refusal. Cloud verification still needs a listed provider, and COUNT attestation needs qualified reader evidence. [Configuration and role inventory](note/R3-vlm-role-backends.md).

## WP8 matched editor evaluation harness (R2 P7)

The [WP8 harness](../scripts/wp8_editor_comparison.py) evaluates editor routes in a frozen matched GPU comparison; it is separate from production correction and upstream image generation. WP8 is accepted in CPU/source scope and ran live in `wp8-final-e` (report v001, delivered as a private artifact). Scoring is complete; run accounting and lifecycle are incomplete: 9 thinking-arm planner-only rows are unpaired, and in `wp8-final-e` Qwen-Image-2.1 is partial (one candidate) after a release-check stop. FLUX.2 Klein produced the only visually accepted candidates; no SDXL candidate was accepted. The reduced rerun `wp8-final-q` (SDXL base control plus Qwen-Image-2.1, delivered as a second private artifact) completed scoring and lifecycle but not run accounting: Qwen C01 and C10 timed out at the correction pipeline's 300 s support deadline and stop at `candidate_outcome_not_retry_safe`, which the report allowlist does not accept yet, so `comparison_complete` is false. The primary scorer judged 0 of 11 SDXL and 3 of 11 Qwen-Image-2.1 emitted images visually acceptable. The deadline fix is on the unmerged R3 branch `r3-deadline-20261006`; see the [Qwen rerun record](../tasks/archive/closed-20261231/R2_QWEN_RERUN_TASK.md). See the [phase E record](../tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_E_TASK.md). Earlier runs `wp8-final`, `-b`, `-c` and `-d` are preliminary and kept as evidence. Linux live and performance measurements remain `not_run`. See the [specification](../tasks/archive/closed-20261231/R2_P7_WP8_PLAN.md), [acceptance record](../tasks/archive/closed-20261231/R2_P7_WP8_HARNESS_TASK.md#acceptance) and [operator commands](../tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run).

The harness shares one SOURCE-only Qwen planning job per case/thinking arm, then uses the durable reviewed-plan fork and registered operator decision for each route/variant. Child lineage retains the parent evidence and the actual reviewer/simulator identity; it is reviewed-plan evidence, never autonomous success. Before dispatch, a create-only shared comparison binds source, reviewed semantics, canonical SAM/protected support, ordered fixture references, preservation goals and seed. Only explicit N/W reference assignments and the row's bound dilation width may vary. Reload and pre-debit validation reject divergence. Placement continuation never enables `approved_scope` here; a passed grounding gate still requires a separate freeze.

The step watchdog checks structural telemetry, dispatch and absolute generation deadlines, and first/maximum/tail step intervals against a frozen baseline and configured slowdown factor. Before the first step, bounded idle/unload/reload and counter resets may rebase lifecycle comparisons without extending deadlines. A fixed pre-dispatch generation comparison and retained worker evidence prevent rebasing from erasing observed editor work. Only a non-success terminal job with neither an observed startup nor a changed generation may omit completed history; new slots with nonzero counters count as changed generations. Finalization still requires complete history for candidates, and absent final telemetry fails closed. After progress, worker identity and monotonic history are fixed. Worker generation duration survives idle/teardown. A violating or incomplete observed generation becomes a watchdog failure and stops dependent execution. Calibration is either the configured first generation or a verified contained calibration report with matching identity; caller-supplied timings are not trusted. Process-tree, port and memory-release evidence remain separate lifecycle checks.

Preparation binds fixture bytes, strict settings, rubric, generated route profiles, evidence bindings/composition, the entire `image_correction` package, harness entry point and prompts. Sealing binds the expanded matrix, latest receipts, debits, phase records, reviewed forks/comparisons, baselines and candidate artifact closure. The optional decision-131 Qwen phase follows the SDXL/FLUX family seal and fresh evidence admission; default `defer_stale` retains explicit zero-call Qwen exclusions. Changed closure bytes invalidate evidence rather than rebind history. Reports are create-only `reports/vNNN/` versions with hash-bound local HTML, private packet/assets and a report receipt written last. Primary and PM scores must cover exact reviewed preservation goals at canonical and final-display scales.

Completeness is computed from stored receipt outcome, reason and stage through an explicit terminal allowlist, before presentation remapping. Missing receipts, raw `PLAN_READY`, absent plan decisions, pending candidate review, generic `phase_not_reached` and unknown reasons stay unprocessed. Frozen exclusions and grounding/admission stops require their exact bound context. One verdict drives HTML, packet HTML and report JSON: `run_accounting`, `scoring`, `lifecycle` and `delivery` are separate boolean gates. Gallery completeness requires the first three; comparison completeness also requires delivery. A delivery receipt copies the work gates unchanged and cannot upgrade incomplete work. Terminal safe stops can complete accounting without claiming successful edits; recovered rows remain lifecycle-incomplete and their timing is never measured evidence.

Read [the design index](README.md) and [working rules](../AGENTS.md). This is a specification, not evidence of deployed behavior.

## F4 reviewed missing-object placement (decisions 137 and 138)

Attempt 1 was merged as `eb2c0e4` after Sol 6.1, Gemini and the single final Opus 5.5 review all returned READY. GPU live flows, Linux live, quality and performance remain `not_run`. See the [acceptance record and configuration audit](../tasks/archive/closed-20261231/R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance) and [operator commands](upstream-integration.md#f4-placement-review-operator).

An eligible missing object under `policy.placement_approval: review_required` yields a typed, non-executable `PLACEMENT_PROPOSAL` artifact. Its canonical hash binds durable source bytes, original request and prompt, complete ledger, observations, original placement reply/provenance, deterministic plan, settings, destination child, route, seed and deadline. The parent remains `NEEDS_REVIEW`; a proposal is neither an executable review bundle nor authority.

The human operator may only accept or reject that exact proposal. The closed decision packet contains its schema, proposal ID, full proposal hash and decision. It accepts no editable plan, box, mask, region IDs, route, seed, policy or deadline. Acceptance atomically claims one W2 child; its plan and support come only from the durable proposal. `reviewed-plan-lineage-v2` records `accepted_placement_proposal` and separates actual Qwen planner provenance from reviewer identity. The child uses the existing reviewed-execution registry and registration flow, with no second approval mechanism or child Qwen call. The local CLI uses the configured loopback development actor as reviewer attribution; this is not an external operator-authentication service.

Only `ReviewedExecutionRegistry.resolve_placement` supplies the immutable, non-serializable in-process `RegistryResolvedPlacement` binding. Decoding a packet, proposal, lineage or manifest grants no authority. Store/configuration/source/lineage comparisons and C2/N1 reconstruction run at acceptance, registry resolution and before dispatch: rebuild the group, parse the original reply, call `validate_placement` and `finalize_placements`, and require the regenerated plan to equal the frozen payload. Every negative ledger requirement is checked again before dispatch, independent of model-supplied forbidden indices. Support is the exact rasterized footprint; host SAM contact/provenance and protected-region checks remain mandatory. References, arbitrary masks, mixed existing edits, support dilation and unqualified transforms refuse on this F4 path.

Append-only store records enforce one decision, one child and one dispatch per proposal. Rejection is terminal. A failed, cancelled, expired or uncertain attempt never restores the claim or permits another route/candidate fallback. Forking does not renew the inherited deadline, change `review_required`, or expand another permission. Placement acceptance grants insertion permission; candidate verification stays separate, and human candidate review applies when `correction.review.mode` requires it (shipped profiles use `policy_selectable`; `automatic` mode can complete a placement candidate without a human candidate review).

Residuals: lexical checks do not establish semantic hypernym/synonym negation, such as `no animals` versus `kitten` (decision 138b); the offline review displays all negative requirements so the human must assess that conflict. Self-consistent wrong visual counts also remain a quality risk. Placement parent/child job graphs are permanently excluded from automatic retention pruning; safe reclamation needs a future explicit graph-retention operation.

## Scope and authority

The user already has prompt enhancement and diffusion generation in an upstream service. Add correction without replacing that upstream system. R3 also adds this repository's own generation service and pipeline (decisions 185, 188a; [Generation pipeline (R3)](#generation-pipeline-r3)). The mandatory inputs are the original prompt and its generated image. The enhanced prompt is optional and non-authoritative. User selections, optional knowledge/reference data and an explicit policy may also be supplied. Prompt content may use natural language, tags, JSON, XML or another caption representation. Wire schema 0.5 preserves the exact prompt string; the richer raw bytes/media type/hash/parser-diagnostics envelope in N003 is a proposal for the next reviewed schema rather than an undocumented current field set.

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

**Missing-object placement (R2 C2, user decision 123).** The observation-first audit projects typed intent from the trusted planner ledger and requires one permitted, source-grounded edit action. A validated `add_missing_object` action can proceed to `PLACEMENT_REFINE_V11` through the configured auditor:
- The call runs only when `placement_planning` is configured and enabled, `placement_semantic_guard` is configured, the other eligibility gates pass, and the request policy is `review_required`, which plans an exact F4 proposal. R3 (user decision 148, [N056](note/N056-semantic-negation-and-count-truth.md)): every addition needs a human SOURCE-count and clause attestation in a `placement-proposal-v3` F4 decision, so `approved_scope` no longer places autonomously; it spends no placement call and stops each bindable addition with `placement_not_permitted`. Support assembly, the execution registry (registration and every load) and candidate review share one content predicate: an edit *introduces content* when its operation is ADD or any target or region entity is not observed (`visible` or `partial`) in SOURCE, whatever its operation label; the instruction text is never read. An introducing edit needs the registry authority of an attested F4 decision, and every such candidate needs a human final count before acceptance. A placement or host-subregion region may be used only by such an edit, or by a `reshape_pose`, `relation` or `interaction` edit whose entities are all observed (which keeps its `approved_scope` behaviour); every other combination refuses with `placement_not_permitted`. The human F4 path plans **one ADD group** (one reply attested as one total); multiple distinct groups go to review before a placement call. The profile rule holds `placement_planning.max_placements_per_audit` at 1. Enabled automatic ADD has no kind cap: it batches kinds into one placement call while their context fits `placement_planning.max_placement_context_bytes`, splits them into further calls otherwise, refuses a call that would overrun `planning_timeout_seconds` (`automatic_add_deadline_exceeded`) and accepts the kinds only together ([N084](note/N084-r3-fix282-editing-rounds-multikind.md), decision 282b). A group may contain several footprints for its total; single-group capacity does not mean a total of one instance. There is no product limit on how many objects a user requests (decision 278, R-195): the count is read up to 999, and only feasibility (area, aspect, non-overlap, protected regions) or a named protocol bound refuses a count, always naming the requested number and the limit. A VLM reply carries at most 64 boxes: an automatic plan places a larger count by chunk calls of 64 that repeat the same reading and are validated together, while one human F4 reply refuses it (`placement_reply_bounds`); a count above the 999 parser bound refuses by name.
- One binder serves both paths, in any language; no text is parsed for meaning (decisions 576, 577, 591). The reply reads the count from the original prompt (`count_form`, `count_value`, verbatim `count_span`, decision 282d); `add_counts` cross-checks the span and every digit-bearing numeral of the prompt. Relation and anchor come from the planner's checked fields (`language_fields.ledger_relation_readings`): the closed `relation_type` and the ENTITY named as anchor, whose own text is the anchor name; no checked reading refuses `placement_relation_unestablished`. The target must be an NFKC casefold substring of every grouped requirement, so a paraphrase refuses `placement_target_unbound`; a NEGATIVE containing the target or a configured relative refuses, and the reply's `forbidden_conflict` decides every other wording. Groups key on the target's folded spelling; two keys that cite one count phrase refuse together. Planning and reply validation rebind through the same rules.
- **Post-edit verification of an automatic placement (decision 502, revises 148; R-261, R-073, R-193 to R-195).** A boxes-mode ADD job under `review.mode: automatic` ends `completed` only when its final image passes the independent check: a profile-listed verifier (`review.automatic_add.post_edit_verification`: `pass_policy` `independent`, `verifiers[{provider_id, model_id}]`, both required in every profile) that is a different model from every model that answered the placement calls (set frozen in the hash-bound planning evidence, never read from configuration), with the full result-gate pass, every stored-plan requirement satisfied exactly once (right object, count, place or relation), and every preservation check passed (no damage outside the edit). Anything missing, duplicated or unreadable ends G17 `completed_unverified` (`placement_verification_policy_unverified`, `placement_verifier_not_listed`, `placement_verifier_not_independent`, `placement_identity_unbound`, `placement_verification_missing`, `placement_verification_incomplete`, `placement_verification_unconfirmed_not_applicable`: an id the placer called not applicable that the independent report did not confirm satisfied). A non-visual clause the placer called not applicable (a mood) also passes when that report itself says `not_applicable` for a ledger kind listed in `post_edit_verification.not_applicable_kinds` (`[global]`; never `negative` or `count`), with visible evidence, from a different-provider verifier, on an automatic boxes placement only (T-PLACE-NA). The count is still attested only by a qualified route (decisions 309, 316); a frozen not-applicable count row is consumed only when bound to the same reviewed plan, source, final candidate and complete frozen registry (AUD-023), and placer-open rows stay under decision 502. `approved_scope` keeps its decision-148 meaning; editor-placed and F4 jobs are unchanged. Behaviour: [R3-auto-add.md](note/R3-auto-add.md).
- One reply lists at most 64 existing and 64 new boxes while `visible_count` ranges up to 999: a visible count or a box list above 64 is `placement_reply_bounds` naming the field, value and limit, and is never clamped into an addition. Production and h200 keep `review_required`; F4 executes only exact accepted proposals that pass the same checks; human acceptance cannot waive a validator refusal.
- Qwen returns integer boxes on a 0-1000 grid: the visible instances, the anchor box (its name and relation are fixed by the planner's checked fields: `on`, `in`, `above`, `below`, `left of`, `right of`, `next to`), the boxes of every object another requirement keeps, the other salient objects in and around the chosen place, a negation conflict, and the new footprints. With no relation, Qwen chooses free or background space.
- The application checks, in order: box validity, boxes for every kept object the verdict call saw, the cross-checked reading and the reply bound, negation, configured size bounds, no contact with a kept object (only the kept item whose box matches the `on`/`in` anchor box is exempt), relation geometry, configured occlusion of the union of all new footprints over the anchor, host, visible instances, scene objects and each other, and plausible scale. The first failed check is the review reason code, which also reaches the gate's `NEEDS_REVIEW` outcome.
- An accepted placement becomes an `add` edit with one `placement` region per footprint. For `on`/`in`, the host becomes an `existing` region (SAM) that is the placement's parent: it locates the object but is not edit support, and a footprint that does not touch the SAM host mask stops with `support_empty_host_intersection`, or with `support_insufficient_host_contact` when less than the configured `placement_planning.min_host_contact_fraction` (never below the 0.1 safety floor) of it lies on that mask. Without that setting such a placement stops with `placement_host_contact_unconfigured`.
- Editors get the footprint by their capability: a native mask, a soft region guide (Gemini), or only the region description with its location in words (mask-less Qwen-Image).
- Each placement call may spend at most `max_schema_repairs` structural repairs, bounded further by the request's shared `max_extra_vlm_calls`; an invalid reply routes to review (`placement_response_invalid`). Placement never widens edit permissions: placement edits still need trusted approval and reviewed support evidence.

The deployment direction is a provider-neutral pipeline with separate orchestrator, Qwen VLM, SAM 3, embedding and editor service boundaries. Every stage may use a project-managed process or any explicitly configured compatible external service; self-deployment and localhost are not requirements. Both modes implement the same versioned request/response, capability and concurrency contracts. External transport uses HTTPS, opaque project-local credentials and bounded bytes or logical object identities rather than shared filesystem paths. The project retains its client-side artifacts under the project root and does not claim remote service models/caches/runtimes as local artifacts. A stage never silently falls back to a public or alternate provider. See [N004](note/N004-service-runtime-and-quality-gates.md).

Durable correction tries `correction.candidate_policy.ordered_service_ids` in order. Each route uses one of four editor protocols: `gemini_interactions` (hosted Gemini, always a third-party data boundary), `openai_image_api` (the hosted [OpenAI image service](editors.md#openai-image-service), always third-party and alone in its route order), `project_editor_v1` (an external project editor service, project-operated) or `openai_images_edit` (an OpenAI-compatible Images Edit server such as self-hosted vLLM-Omni or SGLang Diffusion, R2 WP7). Since R2 WP12-A2, correction reaches the managed SDXL, FLUX.2 Klein and Qwen-Image-2.1 editors only through each `editor-serve`'s own `POST /v1/images/edits`, as `self_hosted` `openai_images_edit` routes; an ordered managed `project_editor_v1` route is refused, and `/v1/edit` remains for qualification and smoke tools ([served Images Edit](editors.md#served-images-edit)). An Images Edit route declares `data_boundary: self_hosted | third_party`. That value, not the protocol, decides whether request assets use the cloud reference projections and whether `policy.allow_cloud` is required. A third-party Images Edit route is evaluation-only. A self-hosted one may be production-eligible only with live-endpoint evidence bound to its exact endpoint, runtime, model variant and data boundary. Every route's capabilities come from hash-bound evidence, and the route is chosen by configuration only. See [editors](editors.md#durable-correction-route-r2-wp7).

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

**VLM:** `llama-server` is never exposed. `vlm-serve` runs an authenticated gateway in front of the loopback replicas. The gateway forwards only the WP10 chat-completions request shape and rejects anything else with 400: inline PNG, JPEG or WebP data URLs whose decoded magic bytes match the declared type, within the image byte budgets, the configured image count and pixel bound; `n = 1`; no streaming; a capped max-tokens field; samplers, seed and stop sequences within the WP10 ranges; and a `json_schema` within configured byte and depth caps. Admission overflow is 429 `overloaded`; the uvicorn connection guard (`max_open_connections`) answers 503 before the application runs. That guard counts unauthenticated connections, so a remote gateway bind must sit behind a proxy or network ACL (accepted and documented; PM decision approved, decision 159).

**Liveness of owned GPU work:** the embedding service and the knowledge service with an in-process managed embedding answer `/health` with 503 and a public reason (`gpu_lease_stranded` or `backend_cleanup_failed`) once a failed unload leaves a lease or device memory in an unknown state; only a restart recovers.

Knowledge health returns `status` (`alive`, or `degraded` when an operator accepted SQLite risk), `service: knowledge-curator`, `protocol_version: v1`, and `sqlite`: `driver`, `module_version`, `distribution_version`, `sqlite_version`, `sqlite_source_id`, `minimum_version`, `wal_reset_fixed`, `accepted_risk`. This public engine provenance was measured at setup; health opens no database file or connection and exposes no database-instance identity. Keep accepted-risk text free of private information. A SQLite driver setup error stops the store and app from being created. The defensive health failure response uses 503 with `status: unhealthy` and `reason: sqlite_runtime_unavailable` if setup identity becomes unavailable. Detected database rollback remains a data-request refusal; health must not turn it into a restart signal. Existing GPU-cleanup liveness failures still return 503.

**Gemini dispatch authority (decision 176a):** the handoff commit is the final
synchronous admission immediately before SDK entry: a registry-bound token is
consumed under the registry lock, and the route rechecks live cancellation and
candidate/support deadlines without an asyncio yield. Revocation observed at or
before token admission, or cancellation/deadline observed at or before the final
guard completes, prevents dispatch. Already-handed work is not recalled: a
revocation completing on another thread after token admission may be followed by
that one SDK invocation, even if revocation returns before SDK entry. The mutex
does not cover SDK entry or network egress; no egress-owner design is provided.
A cancel written only to the store by another process is seen only during
off-loop preparation. See the [P3 tracked boundary tests](../tasks/archive/closed-20261231/R3_SQLITE_DRIVER_TASK.md#attempt-2-p3-follow-up);
Sol A2 F1 is retained as a residual under this boundary (PM triage pending user review).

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
| R26 | (R-259) An edit is authorised only by its change kind: every bound ledger requirement is non-negative and tagged with the edit's one kind, and (kind, scope) is in both the request grants and the required deployment `change_kind_ceiling`; otherwise the plan is refused with a stable `change_kind_*` code. The planner tags kinds from the excerpt in any language (no keyword table); the three legacy flags stay and must agree with the ceiling. See [configs](../configs/README.md), [audit plan](../contracts/AUDIT_PLAN.md), [note](note/R3-R259-change-kind-plan.md). |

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

## Frozen plural support preview (decision 142)

The reviewed child is previewed while awaiting plan review or route authorization. The operator rebuilds its plan/source from durable evidence, sends one bounded batched request for every existing region through the configured SAM client, then seals one content-addressed `support_preview` JSON artifact. It contains actual PNG masks/overlays, the canonical response/digest and job/source/plan/config/policy/request hashes. No partial response publishes a manifest. Preview leaves the job ETag unchanged and invokes no editor. Identical reruns verify frozen bytes and preserve timestamps; competing different results refuse replacement.

`correction-operator-review-v3` adds `support_evidence.preview_artifact_id`, `preview_sha256` and region-scoped `plural_candidates`. Each approval carries `region_id`, unique `candidate_ids`, `sam_response_sha256`, `approve_envelope` and optional `envelope_sha256`. Every `all` region requires an exact, nonempty, capped frozen candidate set. Registration and registry resolution reload the job-owned artifact and recompute support before generation reservation/debit. Preview-bound execution never calls SAM again. Legacy v1/v2 single/ROI files keep `candidate_id` and cannot carry plural fields. An `all` singleton also needs frozen approval and retains its original mask.

Multi-candidate `interaction`, `relation` and `reshape_pose` regions require explicit envelope approval and layout policy. Attribute edits retain the frozen union; mixed layout/non-layout scope refuses. Geometry is the raster convex hull of selected pixel centres, unioned with the original binary masks, then square binary dilation by `envelope_dilation_px`, clipped to the source. Point/line degeneracies stay binary. Final area must satisfy `max_envelope_fraction`, and final support must not overlap protected masks. Custom polygons are forbidden. Additional composite mask dilation refuses as `envelope_transform_unqualified`, because it would widen the approved envelope.

Native masks, visual hints, diagnostic masks, preservation verification and deterministic composites use this envelope boundary. Preview and pipeline/durable reports retain digest, area and bounds; replay identity binds the preview digest. Compositing keeps the raw candidate and verifies zero decoded-pixel mismatch outside the approved support, without certifying editor preservation or quality. WP8's `support-preview` phase writes candidate identities, envelope evidence and POSIX PNG paths into decision requests; its gallery shows envelope report metadata. See [the contract/configuration note](note/R2-plural-support-preview.md).

## Generation pipeline (R3)

Text-to-image jobs run a durable stage machine (accepted, planning, retrieving, enhancing, generating, verifying, optional awaiting_selection and correcting) with immutable terminals, owned by [generation-pipeline.md](generation-pipeline.md). It reuses the VLM planner, knowledge retrieval, generators, the verifier and correction through their existing contracts; `completed` has one writer.

An image is delivered unless the diffusion or edit service is down (decisions 375-378): every generation and edit job that produced an image serves it with one label (`passed`, `unverified`, `not_met`, `not_edited`, `awaiting_review`) and reason codes, and only `passed` means verified. Contract, routes and open points: [R3-always-image](note/R3-always-image.md).
