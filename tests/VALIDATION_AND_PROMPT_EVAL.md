# Validator Checklist and Prompt Evaluation

## Application validators

Validate real source spans and supplied registry IDs; approval belongs to trusted metadata, not the VLM. IDs must be unique, dependency and parent graphs acyclic, and reference assignments valid for the source and edit.

Never assign observed boxes to absent entities or label future layouts as SAM masks. Region fields must match their kind. Existing regions need queries; global edits and placements need the relevant permission. Edits must repair a violation or justified dependency, not add unsolicited beautification.

No-op cannot carry hidden edit instructions. Mandatory uncertainty leads to review. `all` instance selection does not mean full-frame or every matching reflection/poster. A confidence maximum is not target evidence.

Validate backend mask mode and preserve strict capability boundaries. Record source/reference/guide ordering. Detection failure cannot justify support expansion. Protected conflicts stay visible. Verification needs every required ID once, with no unknown-to-pass conversion.

Reject silent prompt/reference truncation, stale replay hashes, invalid geometry, unsupported parameter dropping, unauthorized cloud calls, arbitrary model paths or endpoints, and fixture-based fake results after a failed live request.

## New operational validators

Check active virtualenv in implementation/test scripts and prevent global dependency installation. Validate model path resolution, project-local cache paths, download policy, per-model overrides and complete artifact sets. Verify configurable GPU IDs/counts, one-worker/multiple-worker operation, bounded queue policies and owned-process cleanup.

Check English repository-authored content, intentional exceptions for original multilingual data, synchronized AGENTS/CLAUDE, research index completeness and implementation-note updates. Detect required TODO/stub behavior through review and tests, not simplistic banning of the word TODO in a rule document.

## Prompt experiments

Compare direct editing with validated-plan editing on the same source/editor/settings. Compare reviewed plans with automatic plans to separate planning errors from editor errors. A/B Gemini instruction-only versus guide input and test local mask modes according to actual capabilities.

Cached/uncached SAM parity tests validate an inference path, not semantic understanding. English V06 templates require regression testing; keep prompt hashes in manifests. Do not call them the best prompts without an appropriate comparison.

Include paraphrases in relevant languages, negation, multiple roles, completely absent objects, occlusion, tiny details, events, global changes and no-op. Hold out concepts/reference identities not used during tuning. Do not evaluate only the exact examples used to write the prompts.

Report all additional calls and actual runtime. Never discard hard cases or unresolved outcomes to inflate success. Document limitations of using the same small VLM for planning and verification.
