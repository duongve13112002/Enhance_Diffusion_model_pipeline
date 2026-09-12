# Research Note Index and Manager

This index manages project-relevant research notes. It is a document registry, not an additional model/agent in the inference pipeline. Update it whenever a note is added, revised, superseded or found to be wrong. Read the relevant notes before implementing their affected modules.

All note prose is English. Exact original-language inputs or quotations may remain when required as evidence. A URL is not proof an API has been tested.

## Active note register

| ID | Note | Purpose | Where it is used | Evidence status |
|---|---|---|---|---|
| N001 | [Baseline source register](N001-baseline-source-register.md) | Preserve the earlier API/research entrypoints and identify what must be rechecked. | SAM 3, Qwen/llama.cpp, Gemini and local editor adapters. | Inherited documentation; not revalidated or inferred live in release 0.6. |
| N002 | [Working decisions for release 0.6](N002-v06-working-decisions.md) | Explain language, environment, model storage, distributed execution and delivery choices. | Repository rules, configs, scripts, tests and future implementation. | User requirements plus explicit documentation decisions; no runtime evidence. |
| N003 | [Reference knowledge architecture and retrieval evaluation](N003-reference-knowledge-architecture.md) | Propose typed reference graphs, faceted applicability, provenance, rights, binding, safe multi-format prompt handling and evaluation. | Knowledge service, requirement ledger, reference bundle, retrieval tests and review. | Primary standards/papers and official-source inspection on 2026-09-11; proposal only, no runtime or corpus validation. |
| N004 | [Project-local service runtime and quality gates](N004-service-runtime-and-quality-gates.md) | Define provider-neutral managed/external service boundaries, project-local client artifacts, concurrency and runtime quality gates. | Qwen, SAM 3, embedding/editor services, capability contracts, GPU profiles and QA. | User-confirmed architecture plus Sprint 2 implementation and live evidence; Sprint 3 SAM evidence in progress. |
| N005 | [Sprint 1 dependency and API verification](N005-sprint1-dependency-verification.md) | Record the exact isolated environment, installed foundation APIs, wheelhouse/lock evidence and tool limitations. | Python package, ASGI service, configuration, tests and dependency maintenance. | Installed-source/signature checks and CPU validation on Windows 11; no AI model or cloud inference. |
| N006 | [Qwen3.5-2B GGUF service selection and validation](N006-qwen35-2b-gguf-service-planning.md) | Record the selected immutable model/projector/runtime, Windows/Linux delivery paths, CUDA regression and live gates for Sprint 2. | Qwen service, model manifest/bootstrap, OpenAI-compatible client, prompt runtime and GPU smoke tests. | Official/third-party source inspection, local hash verification and Windows/RTX 5070 live evidence on 2026-09-11; Linux/H200 live pending. |
| N007 | [Sprint 3 SAM 3 Transformers planning and evidence](N007-sprint3-sam3-transformers-planning.md) | Verify and record the selected SAM artifact/API/dependency, provider-neutral service, geometry, concurrency, process lifecycle and live gates. | SAM adapter/service/client, artifact bootstrap, mask composition, transient worker and GPU smoke. | Official source plus installed API, CPU contracts and Windows/RTX 5070 live evidence on 2026-09-12; Linux/H200 live pending. |
| N008 | [Sprint 4 editor and correction-slice planning and evidence](N008-sprint4-editor-and-correction-planning.md) | Record Gemini/local editing boundaries and the broad dual-editor, verification and orchestration sprint. | Editor contracts/adapters/services, verifier, result gate, correction orchestrator, configuration and live gates. | Official/installed-source inspection, CPU contracts and Windows/RTX 5070 SDXL/Qwen evidence on 2026-09-12; the Gemini error/retry interpretation is superseded by N009. |
| N009 | [Sprint 5 planner and editor recovery](N009-sprint5-recovery-planning.md) | Diagnose the Gemini Interactions error/retry boundary and define the trusted-ledger plus quality recovery scope. | Gemini adapter/smoke, requirement planning, Qwen evidence binding, editor capability qualification and Sprint 5 acceptance. | Exact installed-source and offline runtime inspection on 2026-09-13; implementation and cloud requalification pending user decisions. |
| N010 | [Sprint 5 Gemini fallback and WeeLLM FLUX.2 qualification](N010-sprint5-gemini-fallback-weellm-flux2.md) | Assess Flash-Lite as a Qwen-first fallback planner, bound Luna to evaluation, and qualify WeeLLM/FLUX.2 Klein for an 8 GB editor path. | Planner provider ordering/accounting, editor adapter/artifact/lifecycle/concurrency design and Sprint 5 live gates. | Official documentation plus exact WeeLLM revision/source and model metadata inspection on 2026-09-13; no install, download, API or GPU execution. |

[NOTE_TEMPLATE.md](NOTE_TEMPLATE.md) is the required authoring template, not an active research result. New notes must receive a stable ID and an index row with purpose, affected modules and status. Keep superseded rows with replacement links instead of silently deleting history.

## Required note metadata

Record title/ID, question, why the project needs the finding, relevant modules, source URLs or code locations, accessed/version information, what was actually inspected or run, findings, uncertainties, decision impact, required validation and status. Mark documentation, source inspection, mock test and live experiment as different evidence types.

Record important unverified assumptions as such. Do not invent an access date, commit, benchmark or successful API call. If external material changes, update the note and implementation impact. Keep secrets, raw private images and unnecessary request bodies out of notes.

## Relationship to other documents

[docs/sources.md](../sources.md) lists external entrypoints. This index explains why individual research notes exist and where they are used. [implementation-notes.md](../../implementation-notes.md) records project decisions, deviations and tradeoffs; link evidence notes there. [tasks/STATUS.md](../../tasks/STATUS.md) records implementation progress. Avoid duplicating contradictory conclusions across these files.
