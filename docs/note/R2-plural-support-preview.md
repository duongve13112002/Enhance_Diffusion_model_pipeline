# R2 plural support preview (decision 142)

Purpose: document additive preview/decision contracts and their authorization boundary. Used by the correction operator, durable registry, support assembly and WP8. Verification status: CPU contract candidate; independent review pending, live/GPU/cloud/quality/performance `not_run`.

The invariant is one immutable job-bound preview, canonical SAM request/response identity and complete unique candidate-set equality. The durable registry resolves actual stored artifacts, never caller locators. Preview-bound assembly has no SAM fallback. Registration and registry resolution recompute support before generation reservation/debit. The real SAM client sends one batched request, unlike the pre-mortem's sequential loop assumption. `review_required` can mean truncation, so `all` refuses it; frozen single/ROI decisions may choose the exact reviewed candidate from an ambiguous response.

## Explicit configuration

Every tracked correction profile declares `SupportPreviewSettings` under `correction.support_preview`, with no source defaults:

| Setting | Validation | Declared initial value | Effect |
|---|---|---|---|
| `envelope_dilation_px` | Strict integer 0–64 | 8 | Square binary dilation after the hull. |
| `max_envelope_fraction` | Finite strict float, greater than zero and at most one | 0.4 | Maximum finalized envelope area/canvas area. |
| `max_plural_candidates` | Strict integer 1–128 | 128 (decision 278, audit D5) | Complete exact-set cap, ALL retrieves cap plus one, limited to the SAM protocol ceiling 128, and refuses truncation; checked again at assembly. |
| `preview_max_side` | Strict integer 1–4096 | 256 | Overlay thumbnail size; masks/envelopes remain source-sized. |
| `expected_external_sam_provenance` | Pinned `SamProvenance` or null | null | Explicit remote backend/revision/version/device/dtype expectation; missing external identity refuses before existing-region SAM inference. Global-only and placement-only previews need neither provenance nor a client. Managed previews derive their identity and reject an external override. |

PNG, red half-opacity overlay and deterministic PNG encoding are protocol-bound choices. Existing support deadline, maximum pixels, metadata bytes and contained artifact paths are reused. Publication refuses above `correction.service.max_metadata_bytes`; no hidden larger budget exists. PM must refresh ignored WP8 live profiles, freeze new runs and requalify affected source/config evidence.

The layout allowlist matches AuditPlan: interaction, relation, reshape_pose. Derived envelope support is clipped, binary, area-bounded and checked against finalized protected overlap. Its digest/area/bounds enter preview, pipeline result, durable final report and gallery metadata. A singleton keeps its original mask. Mixed layout/non-layout scope and extra downstream composite dilation refuse; no configured value is silently ignored. Existing resize/composite verification retains the original envelope binding.

See [Attempt 1](../../tasks/archive/closed-20261231/R2_PLURAL_SUPPORT_PREVIEW_TASK.md#attempt-1) and [Attempt 2](../../tasks/archive/closed-20261231/R2_PLURAL_SUPPORT_PREVIEW_TASK.md#attempt-2) for the complete attack table, sibling sweep, commands, configuration audit, mutations, source hash impact and remaining gates. New configuration bytes stale old config-bound authorizations. CPU evidence is not live or quality acceptance.


Attempt 2 correction: the segmentation digest excludes only request timeout; all source, query, protocol and provenance fields remain bound. Routes may reduce remaining time without changing frozen identity, and still enforce deadlines. Legacy live ONE/ROI review-required responses retain the base refusal; only explicit frozen single-candidate review permits selection. Sealed reruns acquire no client. Registration and registry full assembly pass registry-resolved placement authority. The CLI returns support_preview_conflict for a concurrent differing seal. Explicit 256-pixel tracked overlays reduce bundle size without changing native masks or the metadata budget; oversized bundles still refuse. Synthetic WP8-sized CPU tests and review remain distinct from live acceptance. See the Attempt 2 task report for exact verification.
