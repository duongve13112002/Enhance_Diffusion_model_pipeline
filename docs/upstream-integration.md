# Upstream Integration and User Entrypoints

Expose correction as a service/library callable and a CLI. Accept the generated image and original prompt as mandatory fields; accept the enhanced prompt, selections, references and policy as optional fields. Do not require replacing the generator service or rewriting prompt enhancement.

Inspect the actual upstream service contract before proposing hooks. Use release/reacquire callbacks only where the real lifecycle supports them; document missing hooks rather than killing processes or inventing APIs. An enhanced prompt is separately sourced and does not promote enhancer-created details to mandatory user requirements. Wire schema 0.5 preserves the exact natural-language, tag, JSON, XML or other caption string. Release 0.8 implements the richer prompt envelope, hashes and source locators as internal models without changing the public wire fields. Structured parsers are bounded and non-executing; XML DTD/entities/external resolution are disabled, and malformed structured input retains redacted diagnostics rather than being guessed into authority.

The implemented commands cover environment/config doctor, immutable Qwen/SAM artifact verification/bootstrap, Qwen image/AuditPlan/concurrency smoke, SAM functional/concurrency/lifecycle smoke and SAM cached/uncached parity. Editor execution, edited-candidate verification, complete correction runs and production benchmarks remain later deliverables; help text must reflect only real behavior.

No stage protocol is localhost-only. Managed Qwen owns a loopback llama.cpp process and stops after its final request lease. Managed SAM owns transient compute children and reaps them after each compatible batch. External mode may call any explicitly configured compatible service through HTTPS and a lazily loaded project-local credential. It cannot silently switch providers, use remote image URLs/shared paths or claim the remote service's artifacts and teardown as local evidence.

Interactive review UI is optional initially. A versioned plan plus previews is sufficient for development, but manual selections must be labeled and tied to hashes. All GPU-capable commands need configurable Single-GPU/Multi-GPU operation appropriate to their workload; CPU-only logic must remain testable.

See [script requirements](../scripts/README.md), [resource design](dev-8gb.md), and [state tracking](state-and-artifacts.md).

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
