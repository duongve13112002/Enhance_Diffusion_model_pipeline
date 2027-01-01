# N034: External Images Edit routes: data boundary and correction reachability

- **Status:** code inspection on 2026-09-25 by the PM (agent work under user delegation). No runtime change, no live call. The user decided every open question the same day (see "User decisions").
- **Implementation status:** R2 WP7 (2026-09-25, uncommitted, independent QA pending) implemented the decisions: required `data_boundary`, one `route_uses_cloud_boundary` helper at the three sites, `OpenAIImagesCorrectionRouteExecutor`, the `seed` extension allowlist and `mask_encoding`. Its QA follow-up added decision 6 (third-party evaluation-only invariant) and the live-qualification rule for self-hosted production routes. Findings 1 and 2 describe the code before WP7. Evidence is `unit`/`mock_contract` only; live qualification is `not_run`.
- **Used by:** R2 WP7 ([task](../../tasks/archive/closed-20261231/R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md)), later WP12.

## Question

WP7 adds example profiles that point the `openai_images_edit` editor route at a self-hosted vLLM-Omni (FLUX.2 Klein) or SGLang Diffusion (Qwen-Image-2.1) server. Can the durable correction pipeline use such a route, and how is the route classified when the data policy is checked?

## Findings (code inspection at `dad0c0c` plus the uncommitted flaky-test change set)

### 1. The durable correction pipeline refuses every `openai_images_edit` route today

- `correction_production.py:371-375` (`correction_production_from_settings`) accepts only `project_editor_v1` and `gemini_interactions` in `correction.candidate_policy.ordered_service_ids`. Any other protocol fails startup with "configured correction route lacks a qualified production adapter".
- `candidate_coordinator.py:855-856` (`candidate_routes_from_runtime`) repeats the same restriction ("editor route lacks a destination-specific reviewed adapter").
- The adapter itself is implemented and CPU-contract tested (`openai_images_editor.py`, factories in `external_openai_services.py`). Nothing in the correction path constructs it: only its unit tests import those factories.
- **Consequence:** WP7 profiles and mocks alone make an external server usable only through the adapter, not by correction. CLAUDE.md section 10 requires Qwen-Image-2.1 to be reachable by the correction pipeline through an OpenAI-compatible Images Edit endpoint, including external SGLang and vLLM-Omni. Closing that gap needs a correction route executor for `openai_images_edit`: capability loading, reviewed authorization, technical verification and cancel/cleanup, like the SDXL and FLUX `_RouteExecutor`.

### 2. Three code sites classify `openai_images_edit` as a cloud editor by protocol alone

- `correction_production.py:139` and `:487`: registering or importing a reviewed authorization.
- `correction_review_operator.py:233`: the human operator review path.

Each sets `cloud_editor = selected.protocol in {"gemini_interactions", "openai_images_edit"}` and passes it to `load_request_assets`. When `cloud_editor` is true:

1. The request must have `policy.allow_cloud = true`. Otherwise `correction_runtime.py:385` or `reference_pipeline.py:66` rejects it ("cloud editor is disallowed by correction policy").
2. The editor receives the bundle's `cloud_editor_projection` instead of `editor_projection` (`reference_pipeline.py:105`). The cloud projection only includes references whose rights policy grants `SEND_TO_CLOUD`, and cloud retention when `require_cloud_retention_permission` is set. It is empty when `cloud_projection_enabled` is false (`reference_bundles.py:264-274`, `:419-422`).
3. The verifier likewise receives the cloud verifier projection.

- **Consequence once finding 1 is fixed:** a server the user runs on their own machine or cluster would be treated like a third-party cloud.
  - Jobs with the default `allow_cloud = false`, which WP8 requires, would be refused.
  - References would need cloud-sending rights.
- The protocol name does not say who operates the endpoint. Only the operator knows whether it is self-hosted or a third-party provider.

### 3. The managed Qwen-Image-2.1 service speaks `project_editor_v1`, not Images Edit

- The R2 WP4 backend runs behind `editor-serve` `POST /v1/edit` (`project_editor_v1`), as the WP4 task specified.
- An earlier user requirement (implementation-notes, 2026-09-23, N016) bound the managed correction-facing facade to `POST /v1/images/edits`.
- `editor_service.py` has no `/v1/images/edits` route. It is evidence-hashed, so adding a facade stales the SDXL, FLUX and Qwen service evidence. That fits WP12, which re-qualifies every editor anyway.

## Options for finding 2 (PM recommendation first)

1. **Explicit per-route data boundary (recommended).**
   - Add a required field on every `openai_images_edit` route, for example `data_boundary: self_hosted | third_party`, with no default.
   - `third_party` keeps today's cloud behavior.
   - `self_hosted` uses the local editor and verifier projections and does not need `allow_cloud`. It still requires HTTPS plus a service key for a non-loopback endpoint (WP12 rule).
   - The three sites then read the route's field instead of the protocol set.
   - Test both values and the missing-field failure.
2. **Keep every `openai_images_edit` route as cloud.**
   - The most conservative option.
   - Self-hosted runs need `allow_cloud = true` and cloud-sending reference rights, which also opens the door to Gemini under the same policy flag.
3. **Infer from the endpoint address** (loopback or private IP means self-hosted).
   - Rejected. An address does not prove ownership: a private IP can belong to a provider VPC or a proxy. CLAUDE.md forbids guessing deployment semantics.

## User decisions (2026-09-25)

1. **Option 1 is selected.** Every `openai_images_edit` route declares a required `data_boundary: self_hosted | third_party`, with no default. The three `cloud_editor` sites read that field.
2. **WP7 closes finding 1.** It adds a real correction candidate executor for `openai_images_edit`, besides the example profiles and the test-only mocks.
3. **Finding 3 is extended to all local editors.** In WP12, `editor-serve` exposes `/v1/images/edits` for SDXL, FLUX.2 Klein and Qwen-Image-2.1. Correction then reaches every local editor only through that endpoint, reusing the WP7 executor. `/v1/edit` stays for internal qualification and smoke tools only.
4. **Per-request extension fields such as `seed` and `strength` use a per-route allowlist.** A field is enabled only when the pinned runtime documents it and capability evidence proves it. Unknown fields are still rejected.
5. **Mask encoding is declared per route: `openai_alpha`, `binary` or `none`.** The project endpoint uses the OpenAI alpha convention, strictly validated (alpha 0 or 255 only, source-sized, transparent means editable).
6. **Third-party routes are evaluation-only by invariant, like Gemini** (confirmed later on 2026-09-25, during the WP7 QA follow-up). A `third_party` `openai_images_edit` route can never be `production_eligible`. A `self_hosted` route can be production-eligible only with live-endpoint evidence bound to its exact endpoint, runtime, model variant and data boundary. WP7 enforces both at load time, in the coordinator and in the executor (`EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES`).
7. **Other decisions made the same day, during the WP7 follow-up:**
   - **Geometry preflight:** each route declares a `source_size_multiple`. A source that does not fit is refused before transport; it is never resized.
   - **`strength` is deferred to WP12.**
   - **`allow_cloud`:** any enabled `third_party` route requires `policy.allow_cloud: true` at load time.
   - **FLUX.2 Klein 4B and 9B** are both supported as explicit variants.
   - **9B production:** a self-hosted 9B route (FLUX Non-Commercial License) may be production-eligible once it has the explicit license acknowledgement and live-endpoint evidence. The user's reason: the project is mainly R&D, but it targets production quality. Compliance for any commercial use stays the operator's responsibility.

## Evidence limits

- Inspection only. No test was written for this note, and no endpoint exists.
- The line numbers are at the stated revision.
