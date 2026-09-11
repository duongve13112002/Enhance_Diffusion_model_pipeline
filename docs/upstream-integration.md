# Upstream Integration and User Entrypoints

Expose correction as a library callable and a CLI. Accept an image from the existing generator or a test file plus the original prompt, selections, optional references and policy. Do not require replacing the generator backbone or rewriting prompt enhancement.

Inspect the actual upstream code before proposing hooks. Use release/reacquire callbacks only where the real lifecycle supports them; document missing hooks rather than killing processes or inventing APIs. An enhanced prompt is separately sourced and does not promote enhancer-created details to mandatory user requirements.

Intended commands include environment/model doctor, plan, mask preview, edit from a reviewed plan, verify a candidate, complete run, and benchmark. Exact command names are implemented only after codebase inspection; help text must reflect real behavior. Proposed commands in this documentation are not claims of an installed package.

Interactive review UI is optional initially. A versioned plan plus previews is sufficient for development, but manual selections must be labeled and tied to hashes. All GPU-capable commands need configurable Single-GPU/Multi-GPU operation appropriate to their workload; CPU-only logic must remain testable.

See [script requirements](../scripts/README.md), [resource design](dev-8gb.md), and [state tracking](state-and-artifacts.md).
