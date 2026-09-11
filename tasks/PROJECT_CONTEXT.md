# Project Context Snapshot

Updated: 2026-09-11. Owner: project PM. Project state: `PLANNING`.

This is the compact continuity record for agents. Update it after every completed task or milestone. It does not replace requirements, research notes, plans or test evidence.

## Current objective

Design a production correction stage after an existing prompt-enhancement and image-generation service. The correction stage audits the generated image against the original request, resolves applicable references, plans minimal changes, edits through Gemini or a validated local backend and verifies correctness, naturalness and preservation.

## Confirmed context

- Mandatory upstream inputs: `original_prompt` and generated image.
- Optional upstream input: `enhanced_prompt`; it may help retrieval but cannot add mandatory requirements.
- Prompt representations may include natural language, tags, JSON, XML or other caption forms.
- Preservation is user-selectable and includes `pixel_exact`; strict support requires backend evidence.
- Dev target: Windows 11, 32 GB RAM, one RTX 5070 with 8 GB VRAM.
- Deployment target described so far: one H200 GPU.
- Qwen target: Qwen3.5-2B, exact 2-bit GGUF variant and matching multimodal projector still to be pinned.
- VLM, SAM, embedding and local editor run as separate services/processes inside this project-managed monorepo boundary.
- Every service environment, model, cache, temporary tree, wheel/build artifact and output remains under the project root.
- The local editor is not selected; it must be evaluated before a decision.
- Implementation starts only after an explicit user command.
- Sprint 1, Foundation and Contracts, is approved as a plan but has not started.
- Hugging Face and Gemini credentials use separate ignored files under `.secrets/`; agents never inspect their contents. Only the authorized Python bootstrap loads the Hugging Face token while acquiring a gated snapshot, and only the Gemini adapter loads the Gemini key for an approved cloud call.
- Project-owned models, workers, servers and CPU/RAM/VRAM allocations must unload or stop when no task is runnable or in flight. Warm residency is disabled unless the user explicitly approves a bounded profile.

## Completed work

- Repository inspection confirmed a documentation-only starting point with no application package, runtime dependencies or model artifacts.
- Project-local environment/artifact rules were synchronized in AGENTS.md and CLAUDE.md and delivered in commit `2d800b3601c4e44045b6d3ed63b5514689417225` on `main`.
- Reference knowledge, retrieval/QA and service-runtime research completed; see N003 and N004 in `docs/note/`.
- Sprint 1 scope, acceptance criteria, secret policy and stop-on-idle lifecycle are recorded in the implementation plan.

## Current work state

- Release 0.7 discovery research is complete and Sprint 1 planning is approved.
- No runtime implementation, model installation, live inference or quality benchmark is running.

## Confirmed decisions and research direction

- Confirmed: services and all project-managed artifacts stay inside the project root; `pixel_exact` is an explicit user-selectable policy.
- Proposed: use typed graph relationships plus applicability facets; do not use one generic parent/child tree.
- Proposed: separate `binding_standard`, `identity_reference`, component evidence, `context_reference`, illustration, negative, verification-only and placement-guide roles.
- Proposed: semantic retrieval proposes candidates; deterministic applicability, provenance and rights gates decide eligibility.
- Proposed: default-deny transfer so a reference exposes only approved properties to an editor.
- Proposed: do not standardize all services on vLLM. Current baseline direction is llama.cpp for Qwen GGUF, Transformers for SAM 3, evaluated TEI/vLLM for embeddings and an evaluated dedicated editor runtime.

## Open risks and decisions

- Exact Qwen GGUF quantization, publisher/revision/hash, projector and llama.cpp build are not pinned or live-tested.
- Embedding model and local editor checkpoint/runtime are not selected.
- Authoritative reference corpus, rights policy, curator workflow and labelled evaluation set do not exist yet.
- Strict `pixel_exact` may be unsupported by generative editor candidates.
- Service lifecycle on 8 GB VRAM and production concurrency on one H200 require measurements.
- Python cannot reliably zeroize immutable secret strings; minimize lifetime and prevent persistence/logging rather than claiming guaranteed memory erasure.

## Relevant files

- `docs/note/N003-reference-knowledge-architecture.md`
- `docs/note/N004-service-runtime-and-quality-gates.md`
- `docs/architecture.md`
- `docs/retrieval.md`
- `contracts/DATA_MODEL.md`
- `tasks/IMPLEMENTATION_PLAN.md`
- `tasks/STATUS.md`
- `implementation-notes.md`

## Next authorized task

Wait for the user's implementation command. Then execute the approved Sprint 1 beginning with project-local environment/bootstrap and contracts. Do not read real secret files, download models or call paid services by default.

## Handoff note

- **Current status:** `PLANNING`; Sprint 1 is approved, implementation has not begun.
- **What was already done:** Inputs, deployment boundary, hardware, preservation, reference/service proposal, Sprint 1, opaque secret handling and stop-on-idle lifecycle are recorded.
- **What the next agent must do:** On the user's implementation command, execute S1-01/S1-02 first and preserve the sprint acceptance evidence.
- **What must not be repeated:** Do not rediscover the same baseline, read secret contents, choose a universal runtime, flatten the reference graph, install globally, write outside the root, leave owned resources idle or claim live model quality without a test.
