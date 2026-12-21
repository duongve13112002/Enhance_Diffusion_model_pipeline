# System Design Index

The [L40S readiness record](../tasks/R3_L40S_READINESS.md) lists unresolved prerequisites for the single R-261 gate. Follow the [operator procedure](note/N079-vast-gpu-host.md#transfer-and-credentials) only after approval.

[Per-role VLM/LLM backends](note/R3-vlm-role-backends.md) documents decision 1011's independent model-role bindings, provider grant and trust constraints, and CPU-only evidence.

[DINO service](note/N065-dino-service.md): standalone image embeddings, deployment/API, local artifact trust and queue-drain lifecycle. Attempt 1 CPU/source scope, merged into the R3 batch branch; GPU/evaluation `not_run`.

The [planner contract](../contracts/REQUIREMENT_PLANNER.md) documents the standalone v6/v16 opt-in and the v5/v15 profile setting. The [acceptance note](note/R3-planner-v16-binding.md) records offline evidence and open live measurements. [N044](note/N044-wp13-phase-c-atomic-decomposition.md) records the historical payload v3 / wire v4 extension.

Release 0.14 specifies the image-correction system and includes the delivered Sprint 1 foundation, Sprint 2 Qwen vision audit, Sprint 3 SAM segmentation service, Sprint 4 editor/verification/correction slice and current Sprint 5 planner/editor recovery work. It is a backend/system design, not a UI component design system. Read [the agent rules](../AGENTS.md) and [project context](../tasks/PROJECT_CONTEXT.md) before further implementation. Contracts remain at wire schema 0.5; runtime templates are V06.

| Document | Responsibility |
|---|---|
| [architecture.md](architecture.md) | Scope, authority, flow, invariants, module boundaries. |
| [DATA_MODEL.md](../contracts/DATA_MODEL.md) | Request, policy, requirements, regions, results, capabilities. |
| [AUDIT_PLAN.md](../contracts/AUDIT_PLAN.md) | AuditPlan wire fields and complete example. |
| [retrieval.md](retrieval.md) | Semantic candidates, applicability, reference roles and budgets. |
| [knowledge-platform.md](knowledge-platform.md) | Implemented Sprint 6 schema/store/API/embedding/retrieval/bundle/curator boundaries and honest release gates. |
| [sam3-transformers.md](sam3-transformers.md) | Transformers-only SAM 3 integration, coordinate and feature paths. |
| [masking.md](masking.md) | Existing masks, host regions, placements, selection, edit support. |
| [qwen-vlm.md](qwen-vlm.md) | Implemented local/external GGUF vision serving, prompts, context, CUDA finding and reliability boundaries. |
| [note/R3-ocr-readers.md](note/R3-ocr-readers.md) | R3 `ocr-v1` text-reading service: routes, `/health`, readers, venvs, lifecycle and failure semantics. |
| [editors.md](editors.md) | Gemini/local adapters, transport and actual capability differences. |
| [verification.md](verification.md) | Technical checks, visual checks, preservation and result gates. |
| [r1-service-cli-artifacts.md](r1-service-cli-artifacts.md) | R1 managed-service launch controls and versioned smoke/replay artifact contracts. |
| [dev-8gb.md](dev-8gb.md) | CPU agent, 8GB development profile, process memory ownership. |
| [gpu-execution.md](gpu-execution.md) | Single/multi-GPU, queues, worker placement, training/sharding policy. |
| [model-storage.md](model-storage.md) | Local default paths, overrides, download and cache policy. |
| [dependencies-and-environments.md](dependencies-and-environments.md) | Mandatory virtualenv, dependency manifests, CPU/GPU profiles. |
| [configuration](../configs/README.md) | Validated settings and documented configuration examples. |
| [state-and-artifacts.md](state-and-artifacts.md) | Provenance, run artifacts, replay, cache invalidation. |
| [errors-and-security.md](errors-and-security.md) | Failure handling, secrets, permissions and untrusted inputs. |
| [upstream-integration.md](upstream-integration.md) | Existing generator boundary and callable/CLI interface. |
| [deployment.md](deployment.md) | R2 WP12-D deployment guide: topology, standalone profiles, keys, TLS modes, GPU sharing, admission/backpressure, scaling and troubleshooting for running every service independently. |
| [deployment-containers.md](deployment-containers.md) | R2 WP12-C per-service Dockerfiles, example compose file, base-image pins and known capability limits. Build/run itself stays `not_run`. |
| [generation-pipeline.md](generation-pipeline.md) | Generation job stage machine, terminals, resume, enhancement deadline, Gemini route, per-role verification. |
| [migration-and-open-decisions.md](migration-and-open-decisions.md) | Changes from earlier handoffs and unresolved choices. |
| [agent-workflow.md](agent-workflow.md) | Agent team overview: roles, lifecycle, orchestration flow, guard hooks, hard rules. Full orchestration rules: [.agents/ORCHESTRATION.md](../.agents/ORCHESTRATION.md). |
| [sources.md](sources.md) | Inherited primary-source register; not a new API certification. |
| [note/README.md](note/README.md) | Research-note manager: purpose, usage, evidence and status. |

Use [the implementation plan](../tasks/IMPLEMENTATION_PLAN.md) to order the work and [acceptance requirements](../tests/ACCEPTANCE.md) to judge it. Update [implementation-notes.md](../implementation-notes.md) continuously. Missing runtime evidence must remain visibly missing.
