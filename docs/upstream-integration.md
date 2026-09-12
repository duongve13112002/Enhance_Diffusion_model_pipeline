# Upstream Integration and User Entrypoints

Expose correction as a service/library callable and a CLI. Accept the generated image and original prompt as mandatory fields; accept the enhanced prompt, selections, references and policy as optional fields. Do not require replacing the generator service or rewriting prompt enhancement.

Inspect the actual upstream service contract before proposing hooks. Use release/reacquire callbacks only where the real lifecycle supports them; document missing hooks rather than killing processes or inventing APIs. An enhanced prompt is separately sourced and does not promote enhancer-created details to mandatory user requirements. Wire schema 0.5 preserves the exact natural-language, tag, JSON, XML or other caption string. Release 0.8 implements the richer prompt envelope, hashes and source locators as internal models without changing the public wire fields. Structured parsers are bounded and non-executing; XML DTD/entities/external resolution are disabled, and malformed structured input retains redacted diagnostics rather than being guessed into authority.

The implemented commands cover environment/config doctor, immutable Qwen/SAM artifact verification/bootstrap, Qwen image/AuditPlan/concurrency smoke, SAM functional/concurrency/lifecycle smoke and SAM cached/uncached parity. Editor execution, edited-candidate verification, complete correction runs and production benchmarks remain later deliverables; help text must reflect only real behavior.

No stage protocol is localhost-only. Managed Qwen owns a loopback llama.cpp process and stops after its final request lease. Managed SAM owns transient compute children and reaps them after each compatible batch. External mode may call any explicitly configured compatible service through HTTPS and a lazily loaded project-local credential. It cannot silently switch providers, use remote image URLs/shared paths or claim the remote service's artifacts and teardown as local evidence.

Interactive review UI is optional initially. A versioned plan plus previews is sufficient for development, but manual selections must be labeled and tied to hashes. All GPU-capable commands need configurable Single-GPU/Multi-GPU operation appropriate to their workload; CPU-only logic must remain testable.

See [script requirements](../scripts/README.md), [resource design](dev-8gb.md), and [state tracking](state-and-artifacts.md).
