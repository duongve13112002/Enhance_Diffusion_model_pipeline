# User Working-Rule Traceability

This checklist maps the latest user requirements to active English documents. It verifies documentary coverage, not runtime compliance by code that has not yet been implemented.

| User requirement | Location and implementation obligation |
|---|---|
| English documents/code; chat in the user's language | AGENTS.md and CLAUDE.md section 1; English runtime prompts; preserve necessary original-language evidence. |
| Analyze requirements step by step; clarify ambiguity immediately | Agent rules section 2; M0 plan; do not implement ambiguous dependent behavior. |
| Research when needed and keep useful notes | Agent rules sections 2-3; docs/note/ with purpose/usage/status index and a note template. |
| Read actual codebase before a detailed implementation plan | Agent rules section 3; tasks/IMPLEMENTATION_PLAN.md. |
| Verify functions, arguments and library behavior | Agent rules section 3; SAM/VLM/editor docs; record exact-version evidence. |
| No hardcoded operational settings | Agent rules section 5; configs/README.md; documented configurable defaults and validation. |
| CPU-friendly tests; small smoke training when training applies | Agent rules section 7; tests/CPU_GPU_TEST_PLAN.md; no unnecessary training feature. |
| Provide GPU smoke scripts | scripts/README.md; actual live output must be reported separately from mocks. |
| Single-GPU and Multi-GPU support | Agent rules section 8; docs/gpu-execution.md; configuration/CLI changes only. |
| Dynamic work queues for independent workloads | GPU design and CPU scheduler test cases; do not split coupled scene edits blindly. |
| DDP/FSDP and sharding for oversized training models | Conditional training policy; DeepSpeed or supported equivalent, not DDP replication alone. |
| Mandatory virtualenv; no base/global installations | Agent rules section 4; dependencies/environment doc; test interpreter checks. |
| Production-oriented code and documentation | Agent rules section 5; validation, failures, acceptance and external-review checklist. |
| No fake TODO implementations | Agent rules section 5; acceptance requires actual required adapters and transparent blockers. |
| No decorative comment separators | Agent rules section 5; review and delivery checklist. |
| Update README, CLAUDE, AGENTS and dependency files | Agent rules section 9; synchronized rule files; requirements convention documented. |
| Models and caches default inside the project | Agent rules section 6; model-storage doc; explicit override/default/download/error path. |
| Ongoing decisions, deviations and tradeoffs | implementation-notes.md with initial documentation decisions and a future-entry format. |
| Push code after completion | Agent rules section 11; confirmed authorized remote/branch, commit and actual push reporting. |
| No Co-Authored-By commit trailers | Agent rules section 11; delivery checklist, without false identity or legal-notice removal. |
| Other agents may review the work | Self-review and evidence obligations; no invented external-review claim. |

All rule sections are included in both [AGENTS.md](../AGENTS.md) and [CLAUDE.md](../CLAUDE.md), not merely referenced by one of them. Both files must stay synchronized as the project evolves.
