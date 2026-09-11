# Implementation Roadmap and Planning Contract

This is a detailed starting roadmap for the coding agent, not completed implementation. Before code changes, adapt it to the actual repository after requirements analysis, clarification, code inspection and necessary research. Keep [status](STATUS.md), [research index](../docs/note/README.md), and [implementation notes](../implementation-notes.md) current.

## Confirmed discovery context for the next implementation command

- Upstream is a separate generation service. The correction request requires the original prompt and generated image; the enhanced prompt is optional and non-authoritative.
- Prompt representations may be natural language, tags, JSON, XML or another caption format. Preserve raw data and add safe parsing diagnostics/source locators.
- Qwen VLM, SAM 3, embedding and local editor run as separate project-managed services/processes. Their code, environments, models, caches, temporary trees, wheels, builds and outputs remain under this project root.
- Development target: Windows 11, 32 GB RAM and one RTX 5070 with 8 GB VRAM. Deployment target currently described: one H200 GPU.
- Preservation is user-selectable and includes strict `pixel_exact`; unsupported backends must fail or request review honestly.
- The local editor and embedding model are evaluation decisions, not approved selections. See [N003](../docs/note/N003-reference-knowledge-architecture.md), [N004](../docs/note/N004-service-runtime-and-quality-gates.md) and the [project snapshot](PROJECT_CONTEXT.md).
- Do not start code, install dependencies or download models until the user gives the implementation command.

## M0: Understand, inspect and prepare

Break down requirements, identify ambiguities, and ask before dependent work. Inspect the actual codebase, upstream interfaces, existing tests and dependency conventions. Identify the CPU-only agent environment separately from the 8GB user GPU and H200 server.

Create/select the project virtualenv and verify interpreter ownership before installation or testing. Validate actual library symbols/arguments against the selected versions. Create research notes with purpose, usage, sources and evidence status. Confirm the project-root/model-path strategy and configurable execution profiles. Record a file/module-level implementation plan and test matrix.

Completion evidence: environment check, codebase mapping, clarified decisions, research index, detailed plan and explicit remaining blockers. No speculative compatibility claims.

## M1: Contracts and boundary tests

Implement typed request/policy/result schemas, registry IDs, hashes, canonical coordinates, configuration validation, model path resolution, capability gates and truthful no-op/review/failure statuses. Add English test descriptions and tiny clearly labeled fixtures.

Test ambiguity rejection, invalid sources/IDs, defaults/overrides, project-local download control, forbidden global caches, policy escalation attempts, malformed geometry and no-op without editor execution. Implement dynamic-queue control flow with one-worker and simulated multiple-worker tests on CPU; do not claim actual multi-GPU inference.

## M2: Real VLM adapter

Implement Qwen3.5-2B GGUF vision through the OpenAI client and local endpoint, correct projector, finite token/time/retry budgets, schema validation and stage prompts. Implement complete request/response handling even if live weights/server are unavailable.

When prerequisites are present and a bounded live test is authorized, ask the same question about different images to verify image dependence. Test negation, ambiguity and no-op, not just JSON syntax. If hardware/models prevent live testing, provide the user-run smoke command and record `not_run` or `blocked`, not pass.

## M3: SAM 3 Transformers and edit-support composition

Implement the actual Sam3Model/Sam3Processor snapshot path, text/box prompts, native-size postprocessing, instance selection, host-subregion/placement/global support and mask provenance. Test non-square images, EXIF/crop mappings, empty and multi-instance results, and cached/uncached feature consistency when supported.

Verify imports/API contracts in the isolated environment. Provide a real GPU smoke script with configurable one/multiple GPUs and output artifacts. Do not fall back to the native repository or SAM 2 to disguise an integration failure. Do not make heavy live inference mandatory in the CPU test suite.

## M4: Real editing adapters with known-good plans

Implement both Gemini and a configured local editor, their distinct capabilities, mask modes, image ordering and raw output handling. Contract tests may use explicit doubles; required production adapters may not be stubs.

Run authorized small live tests with a reviewed plan/reference to separate editor errors from planner errors. Report Gemini and local evidence separately. Check returned geometry, mask semantics and leakage. No secret cloud fallback, reference paste, or hidden crop reinsertion. An unavailable key/checkpoint blocks only the corresponding live test.

## M5: End-to-end orchestration and multiple domains

Connect retrieval, audit, validation, grounding/support, editing, technical checks and visual verification. Implement resume/replay with hash invalidation, owned worker lifecycle, logs, CLI and library entrypoints, bounded queues and configuration-based Single-GPU/Multi-GPU operation.

Exercise the multi-domain cases, no-op, missing objects, protected conflicts, ambiguous instances and failures. A manual plan is not autonomous planning. Independent image jobs may run dynamically across workers; coupled editing remains one coordinated logical task.

## M6: Review, documentation, acceptance and Git delivery

Self-review as if an external coding agent will audit the changes. Update README, synchronized AGENTS/CLAUDE, dependencies, setup documentation, runtime prompt versions, research index, implementation notes and test reports. No TODO-shaped required functions, hardcoded deployment settings, decorative comments or fabricated evidence.

Run the CPU-bounded suite in the virtualenv and provide user-run GPU smoke scripts. Distinguish functional completion, task quality and server SLA. User-device live integration precedes H200 performance acceptance; missing hardware must remain a visible pending gate, not a fake test pass.

When the actual GitHub destination/branch and credentials are confirmed, commit reviewed changes with English messages without a Co-Authored-By trailer, then push normally. Do not publish to an unspecified repository or force-push. Record branch/commit/push evidence or the exact blocker. See [delivery checklist](DELIVERY_CHECKLIST.md).

## Per-task plan format

For each concrete task, record purpose, acceptance criteria, inspected files/callers, affected modules, verified APIs, configuration changes, failure behavior, CPU tests, GPU tests, documentation updates, risks/tradeoffs, estimates only when justified, and prerequisites. Update the plan when scope changes rather than silently implementing a different task.

Check the latest user-rule coverage in [USER_RULES_TRACEABILITY.md](USER_RULES_TRACEABILITY.md) before delivery.
