# Migration and Open Decisions

## Preserved choices

Keep local Qwen3.5-2B GGUF, SAM 3 through Transformers, Gemini and local editor implementations, generative rather than asset-paste editing, semantic retrieval, missing-object support, no-op/review paths and explicit capability checks. Do not ask the user to reconfirm these selected components.

## Changes in release 0.6

All repository-authored prose, runtime instructions and example explanations are English. Original multilingual input data remains allowed. AGENTS.md and CLAUDE.md now contain synchronized full working rules. The wire schema stays at 0.5; prompt IDs advance to V06 and need regression testing.

The coding-agent environment is CPU-only by default; this does not erase the separate 8GB development-machine limit. GPU scripts must support one/multiple GPUs with dynamic queues for independent tasks. Training support rules apply only when training is assigned.

Model defaults, auxiliary files and caches are project-local, with explicit per-model overrides and supported/authorized project-local bootstrap downloads. Requirements and code are implemented later; this handoff does not fabricate runtime locks or tests.

Earlier v0.4 native SAM workers must be replaced with the real Transformers adapter and compatible snapshot, not relabeled. Never copy earlier test counts into a report for new code.

## Changes in release 0.7

Confirmed upstream inputs are the original prompt and generated image, with an optional non-authoritative enhanced prompt in arbitrary caption representation. VLM, SAM, embedding and editor workloads are separate services/processes within one strict project-root artifact boundary. The development target is Windows 11 with 32 GB RAM and one RTX 5070 8 GB; the current deployment target is one H200 GPU.

Added the persistent PM [project snapshot](../tasks/PROJECT_CONTEXT.md), reference-knowledge/retrieval proposal [N003](note/N003-reference-knowledge-architecture.md) and service/capability proposal [N004](note/N004-service-runtime-and-quality-gates.md). The application wire schema remains 0.5 and prompt revision remains V06. Proposed new reference roles and prompt-envelope fields are not silently added to the existing schema.

## Changes in release 0.8

Sprint 1 implements the Python foundation while retaining public wire schema 0.5. Internal prompt/reference models carry the richer safe-parsing and applicability semantics. Project-local environment/path/secret/resource controls, service contracts, ASGI endpoints, CLI diagnostics, pinned dependencies and CPU tests are now real code rather than documentation-only proposals.

No AI adapter is implemented. Qwen, SAM 3, embeddings, Gemini and the local editor remain later milestones with separate live evidence requirements.

That last sentence is historical to release 0.8. Releases 0.9 and 0.10 subsequently delivered Qwen and SAM 3.

## Changes in release 0.11

Sprint 4 adds real Gemini Flash Lite and SDXL Inpainting editor adapters behind one provider-neutral contract, evidence-gated capabilities, reviewed-plan support assembly, technical/Qwen visual verification, final result gating and a concurrent correction API. SDXL has bounded Windows/RTX 5070 runtime and two-request micro-batch evidence; hosted Gemini remains pre-live until an explicitly reviewed minimal call set is executed.

Qwen-first C01-C14 evaluation confirms that the Q2 VLM is not sufficient as the sole production planner. A GPT-5.6 Luna Codex subagent is evaluation-only and cannot appear in runtime capability discovery. Context-valid output still requires hidden semantic coverage review before it can be frozen and passed to an editor.

Future multi-GPU deployment is now an explicit project-wide offline-service requirement. Qwen may use replica-per-GPU throughput or a verified backend sharding mode. SAM, embedding and editor services must dynamically dispatch independent batches across one worker per selected compatible GPU while retaining per-worker micro-batching. Physical multi-GPU success remains unclaimed until measured.

## Information to clarify when it blocks work

Actual generator response details; embedding model; approved production standards/reference usage rights; pose/layout/global edit permissions; per-request preservation selection; hosted Gemini qualification; Linux/H200 and physical multi-GPU evidence; production quality, residency, concurrency and SLA.

Use explicit configuration and open-decision tracking rather than hidden assumptions. Continue independent clear work, but ask before implementing an ambiguous dependent behavior. Record all decisions or necessary deviations in [implementation-notes.md](../implementation-notes.md).
