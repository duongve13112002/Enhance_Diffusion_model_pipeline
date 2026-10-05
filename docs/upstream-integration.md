# Upstream Integration and User Entrypoints

Expose correction as a service/library callable and a CLI. Accept the generated image and original prompt as mandatory fields; accept the enhanced prompt, selections, references and policy as optional fields. Do not require replacing the generator service or rewriting prompt enhancement.

Inspect the actual upstream service contract before proposing hooks. Use release/reacquire callbacks only where the real lifecycle supports them; document missing hooks rather than killing processes or inventing APIs. An enhanced prompt is separately sourced and does not promote enhancer-created details to mandatory user requirements. Wire schema 0.5 preserves the exact natural-language, tag, JSON, XML or other caption string. Release 0.8 implements the richer prompt envelope, hashes and source locators as internal models without changing the public wire fields. Structured parsers are bounded and non-executing; XML DTD/entities/external resolution are disabled, and malformed structured input retains redacted diagnostics rather than being guessed into authority.

The implemented commands cover environment/config doctor, immutable Qwen/SAM artifact verification/bootstrap, Qwen image/AuditPlan/concurrency smoke, SAM functional/concurrency/lifecycle smoke and SAM cached/uncached parity. Editor execution, edited-candidate verification, complete correction runs and production benchmarks remain later deliverables; help text must reflect only real behavior.

No stage protocol is localhost-only. Managed Qwen owns a loopback llama.cpp process and stops after its final request lease. Managed SAM owns transient compute children and reaps them after each compatible batch. External mode may call any explicitly configured compatible service through HTTPS and a lazily loaded project-local credential. It cannot silently switch providers, use remote image URLs/shared paths or claim the remote service's artifacts and teardown as local evidence.

Interactive review UI is optional initially. A versioned plan plus previews is sufficient for development, but manual selections must be labeled and tied to hashes. All GPU-capable commands need configurable Single-GPU/Multi-GPU operation appropriate to their workload; CPU-only logic must remain testable.

See [script requirements](../scripts/README.md), [resource design](dev-8gb.md), and [state tracking](state-and-artifacts.md).

## Reviewed ledger replacement (decision 142)

The existing `correction-review-fork` command also accepts `correction-reviewed-fork-v2`. It requires all v1 packet identities, confirmations, reviewer/author identity, exact parent ETag/evidence digest, route and reviewed plan, plus `ledger_source` and `reviewed_ledger`. The source is `stronger_model_simulation` or `reviewer_corrected`, and must match `plan_source`. The author must name the actual simulator or reviewer, distinct from the configured Qwen model. No live endpoint is constructed or called. Historical GPT-5.6 Luna artifacts cannot be relabelled.

`reviewed_ledger` is a `reviewed-ledger-proposal-v1` object containing `original_prompt_id`, `original_prompt_sha256`, paired nullable `enhanced_prompt_id`/`enhanced_prompt_sha256`, and a `RequirementPlannerPayload` under `payload`. Its `requirements` propose segment index, kind, verbatim excerpt, and optional v3 reply-local entity bindings. A full serialized ledger, supplied requirement IDs/verdicts, unknown fields, dependency cycles and `non_visual` suppression refuse. Use `request_prompt_envelopes(parent_request)` and `construct_reviewed_ledger(...)` from `image_correction.reviewed_ledger` with the selected planner settings and immutable request policy to derive the ledger and application-owned IDs before reviewing the plan. This is an offline library operation, not reviewer approval. The reviewed plan must observe every computed mandatory ID and reconcile as an edit against that exact ledger.

Replacement is admitted only for durable `needs_review` evidence with allowlisted planner failure codes and configured Qwen response hashes. A COMPLETE/untrusted ledger may terminate after one NORMAL/SUCCEEDED or a bounded retry/SUCCEEDED; incomplete/missing ledgers require normal plus one eligible repair/re-evaluation. The exact saved attempts bind the ledger and lineage. `configured_vision` maps to `qwen-requirement-planner`; audit `max_extra_vlm_calls` is a separate budget. Missing response evidence, infrastructure/unknown failures, foreign identities, fallback and trusted coverage refuse. An absent ledger needs explicit saved `planner_attempts`; the generic production planner-exception path currently supplies none. V1 retains its trusted-ledger plan-only meaning. Global ledger context grants no global edit permission. A requirement keeps non-removal edit authority only when the application proves its whole segment affirmative from the raw prompt (decoded, NFKC-normalized recognition view whose every character is in a closed allowlist and is never stripped; closed absence lexicon with Latin-class cue boundaries; closed affirmative structure-name allowlist; no NEGATIVE in the segment); any cue taints every requirement in the segment, before and after the cue, to removal only. Supported simple negative clauses also require a full negative span; unsupported text, ambiguous or unsupported forms refuse. The operator and the registry repeat the same proof (see N054 for the exact allowlists, the over-refusal residuals and the semantic-review limits).

The application reparses the immutable parent prompt, verifies exact Unicode source slices, enforces every proposed item's atomic bound, recomputes configured deterministic coverage, checks policy and reconciles the plan. Structured payload spans cannot include XML/JSON delimiters; reviewers may not relabel parser-declared kinds. Negative requirements need declared entity anchors; edits in a tainted segment are conservatively limited to removal. The lexicon-based guards are a closed, fail-closed admission rule that over-refuses some legitimate prompts (N054 residuals), not a semantic validator for every language or spelling. Reviewers still inspect semantic kinds, quantity and negation; deterministic `trusted` coverage alone is not semantic correctness or image quality.

Lineage v3 binds the proposal digest, computed child ledger, parent ledger digest or typed absence, failure codes, Qwen attempts, author and reviewer. Registration and every registry authority/dispatch resolution recompute the replacement and refuse missing, downgraded or altered lineage. Parent state/ETag is checked atomically when creating the child. References bind the child ledger's full reference-bundle digest. The immutable policy/source/prompts stay with the child; output paths resolve inside project `runs/` and cannot alias the parent's directory. No refused proposal creates a child or dispatches an editor. Metadata uses the existing configured operator/runtime byte bounds and the lineage codec's protocol bound.

Keep raw failed Qwen evidence. Changed source closures stale existing qualification and WP8 freezes; the PM must requalify affected phase A scopes and create a new run rather than rewrite `wp8-final-c`. Operator acceptance still requires a separately reviewed support decision and downstream candidate verification. See [N054](note/N054-reviewed-ledger-admission.md) and [Attempt 1](../tasks/R2_LEDGER_SIMULATION_TASK.md#attempt-1--completion-report).

## F4 placement review operator

The [F4 flow](architecture.md#f4-reviewed-missing-object-placement-decisions-137-and-138) uses the existing correction operator fork command, not the WP8 comparison harness's `fork` command. The WP8 parser explicitly refuses F4 decision packets. These commands are implemented but **live `not_run`** in this acceptance. Run from the project environment and root with the same configuration that produced the durable proposal:

```powershell
python -m image_correction correction-placement-show --project-root . --config configs/dev.yaml --proposal-id PROPOSAL_ID --output runs/f4-review/proposal.html
python -m image_correction correction-review-fork --project-root . --config configs/dev.yaml --fork-packet runs/f4-review/decision.json --confirm-reviewed-fork
```

Replace `PROPOSAL_ID` with the stored ID. The offline display is create-only (an existing output refuses), and shows the source/footprint overlay, kept boxes, requirements including all negatives, proposal hash, route and expiry. Inspect these before creating the decision file. Both output and packet paths must resolve under project `runs/`; the bounded packet has exactly this shape, using the displayed full lowercase SHA-256:

```json
{
  "schema_version": "correction-placement-decision-v1",
  "proposal_id": "PROPOSAL_ID",
  "proposal_sha256": "FULL_64_CHARACTER_LOWERCASE_SHA256",
  "decision": "accept"
}
```

The strings above are operator placeholders, not a runnable fixture. Use `reject` instead of `accept` to refuse the proposal, through the same command. Do not submit both: one immutable decision wins. No reviewer ID, plan, support, seed, route or deadline field is permitted. The local fork CLI requires `correction.service.development_actor_id`, checks proposal actor ownership, and attributes the decision to that configured loopback actor. It does not expose an external authenticated review endpoint.

Acceptance creates and registers the single destination-bound W2 child using only the durable proposal; it queues authorized candidate work without another plan approval or Qwen call. Rejection leaves the parent stopped and creates no child. Same-proposal retries refuse; claims remain spent after failed/uncertain execution, with no fallback route. Changing configuration/source/lineage or reaching the inherited deadline invalidates acceptance. A longer review window or a different seed must be configured before producing a new proposal. Candidate verification and quality review are still required; acceptance does not certify an image. Review all negative requirements for semantic hypernym conflicts, which lexical validation cannot prove absent.
