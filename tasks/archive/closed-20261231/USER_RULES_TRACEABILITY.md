> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# User Working-Rule Traceability

This checklist maps the latest user requirements to active English documents and implementation gates. Documentary coverage is not substituted for live evidence.

| User requirement | Location and implementation obligation |
|---|---|
| English documents/code; chat in the user's language | AGENTS.md and CLAUDE.md section 1; English runtime prompts; preserve necessary original-language evidence. |
| Analyze requirements step by step; clarify ambiguity immediately | Agent rules section 2; M0 plan; do not implement ambiguous dependent behavior. |
| Research when needed and keep useful notes | Agent rules sections 2-3; docs/note/ with purpose/usage/status index and a note template. |
| Read actual codebase before a detailed implementation plan | Agent rules section 3; tasks/IMPLEMENTATION_PLAN.md. |
| Verify functions, arguments and library behavior | Agent rules section 3; SAM/VLM/editor docs; record exact-version evidence. |
| No hardcoded operational settings | Agent rules section 5 blocking configuration gate; every runtime task requires `Configuration impact`, a handoff audit table, validated schema, example/profile and non-default override/failure evidence. Unclassified literals block release; Sprint 5 evidence is persisted in [SPRINT5_CONFIGURATION_AUDIT.md](SPRINT5_CONFIGURATION_AUDIT.md). |
| CPU-friendly tests; small smoke training when training applies | Agent rules section 7; tests/CPU_GPU_TEST_PLAN.md; no unnecessary training feature. |
| Provide GPU smoke scripts | scripts/README.md; actual live output must be reported separately from mocks. |
| Single-GPU and Multi-GPU support | Agent rules section 8; docs/gpu-execution.md; configuration/CLI changes only. |
| Entire project supports Windows and Linux | Agent rules section 4; architecture/environment docs; OS-neutral contracts, platform manifests/source builds and Windows/Ubuntu CPU CI. |
| Dynamic work queues for independent workloads | GPU design and CPU scheduler test cases; do not split coupled scene edits blindly. |
| DDP/FSDP and sharding for oversized training models | Conditional training policy; DeepSpeed or supported equivalent, not DDP replication alone. |
| Mandatory virtualenv; no base/global installations | Agent rules section 4; dependencies/environment doc; test interpreter checks. |
| Production-oriented code and documentation | Agent rules section 5; validation, failures, acceptance and external-review checklist. |
| No fake TODO implementations | Agent rules section 5; acceptance requires actual required adapters and transparent blockers. |
| No decorative comment separators | Agent rules section 5; review and delivery checklist. |
| Update README, CLAUDE, AGENTS and dependency files | Agent rules section 9; synchronized rule files; requirements convention documented. |
| Every environment/model/cache/temp/wheel/build/output stays inside the project | Agent rules sections 4 and 6; environment/model-storage/config docs; outside paths and escaping links fail. |
| Original prompt and generated image required; enhanced prompt optional | Architecture, upstream integration, wire contract and project snapshot; enhanced text cannot add mandatory requirements. |
| Natural language, tags, JSON, XML and other caption forms | Architecture, upstream integration and N003 prompt envelope; preserve raw input and use safe non-executing parsers. |
| VLM, embedding and editor as separate project-managed services | N004 and architecture; provider-neutral contracts, project-local service environments/artifacts and explicit GPU lifecycle. A service may run on another backend through the same explicit protocol. |
| SDXL starts as a concurrent editor service without locking out Qwen Image Edit or FLUX.2 | Agent rules section 10, Sprint 4 plan and N008; orchestration depends on a versioned capability contract while backend-specific adapters own vendor/model arguments. |
| Microservices are not localhost-only | Architecture, Qwen/config/upstream docs and external profile; managed-local is loopback, while external Qwen requires explicit HTTPS and an opaque credential without public fallback. |
| Reference hierarchy/context requires deep research | N003/N004 and retrieval design; typed graph edges, applicability facets, provenance, rights, bindings and QA metrics. |
| User-selectable `pixel_exact` preservation | Configuration, data model, N003/N004 and verification rules; unsupported strict behavior fails honestly without hidden compositing. |
| PM preserves state and concise cross-agent context | Agent rules section 13 and tasks/PROJECT_CONTEXT.md; task assignment and mandatory four-part handoff. |
| PM handles simple work directly to conserve usage | Agent rules section 13; small bounded low-risk work stays with the PM, while delegation requires material specialization, independent QA or parallel benefit. |
| Preferred agent model allocation | Agent rules section 13; Terra/Luna for easy-medium, Sol for hard and Astra only when genuinely necessary. |
| Wait for an explicit implementation command | Agent rules section 13, implementation plan and project snapshot; requested research/documentation remains in scope. |
| Hugging Face and Gemini keys are opaque Python-loaded files | Agent rules section 6, `.secrets/README.md`, security/configuration docs and Sprint 1; agents never inspect values and Git ignores all credential files. |
| Release CPU/RAM/VRAM resources when unused | Agent rules section 8, Sprint 1, development/GPU docs and configuration; stop/unload on queue drain and all exit paths, with no implicit warm pool. |
| Ongoing decisions, deviations and tradeoffs | implementation-notes.md with initial documentation decisions and a future-entry format. |
| Push code after completion | Agent rules section 11; confirmed authorized remote/branch, commit and actual push reporting. |
| No Co-Authored-By commit trailers | Agent rules section 11; delivery checklist, without false identity or legal-notice removal. |
| Other agents may review the work | Self-review and evidence obligations; no invented external-review claim. |
| GPT-5.6 Luna subagent may simulate the VLM in full-flow evaluation | Agent rules section 10, Sprint 4 plan and N008; its artifacts are labeled replay/evaluation evidence and are not represented as a production API or service. |

All rule sections are included in both [AGENTS.md](../AGENTS.md) and [CLAUDE.md](../CLAUDE.md), not merely referenced by one of them. Both files must stay synchronized as the project evolves.
