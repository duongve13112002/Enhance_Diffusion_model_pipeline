> OUTDATED (audit 2026-12-31, decision 1229): describes an earlier worker setup and is NOT in force; kept in place only because tests, tools or documents still read this path. Rules in force: AGENTS.md, tasks/PM_POLICY.md, .agents/ORCHESTRATION.md.

# Project context | 2026-12-29

Decisions 1011, 1015, 1017–1024, 1177, 1181–1182. [Current status](STATUS.md), [plan and delivery order](IMPLEMENTATION_PLAN.md), [requirements](REQUIREMENTS.md), [decision index](DECISIONS_INDEX.md), [previous snapshot](archive/PROJECT_CONTEXT-before-1024.md).

## Objective and scope

- The product generates, edits, or generates and corrects an image against the user's requirements. These include counts, identity, attributes, objects, relationships, events, global context and negation. See the [service architecture](../docs/architecture.md) and the capability limits of each configured route. FLUX.2 and Qwen-Image-2.1 target the same scope. A model name alone proves no capability.
- R-090 assigns each active VLM/LLM role its own backend. Several roles may share one with a warning. Backend selection, budget grants, verdict authority and evidence checks are separate. Decisions 1011 and 1015 retire automatic provider fallback. A failed or unverifiable result cannot pass.
- R-261 measures intent, preservation, accuracy, leaks, false passes, judge agreement and latency separately for each flow. Windows 8 GB results are diagnostic. Record known laptop model limits without tuning individual cases (1017). The final gate is one L40S run of at most 480 minutes including setup. The user rents only after readiness and an explicit go.

## Delivery

- R1 and R2 closed. R3 continues on `r3-batch-20261011`. The PM keeps the local schedule in `.tmp/pm-state/next-tasks.md` with deadlines and actuals. Use [STATUS](STATUS.md) for evidence and current gaps. Follow the approved sequence in the plan.
- 1011 through [1040](archive/closed-20261231/R3_DISPATCH_PLAN.md) shipped. The Dec 29 X01 and X03 edits produced images without automatic verification. Requalify FLUX on the merged bytes before further live jobs. [Bilingual reports](archive/closed-20261231/R3_LABELS_1008D.md) passed QA. L40S flow selection, ordinary GPU admission, clock, hosted receipt checks, same-rental edit evidence, registered input staging and the separate local 27B and split Qwen4 assessment profiles passed independent QA. The catalogue experiment is a schema check only. Continue [L40S preparation](R3_L40S_READINESS.md) and the project audit autonomously (1041). External enhancement remains a future API option (1039).
- The current workflow uses native Codex only. CLI and cross-agent support remain available (1026). [PM policy](PM_POLICY.md) owns model selection, effort and review. The lead PM owns priorities, verification, Git and communication. No unrelated calls to provider services. Only approved live windows permit metered inference. [Standing rules](USER_STANDING_RULES.md) govern resources and GPU notices.

## Assets and environment

- DINOv2 `models/n4/dinov2-{small,base,large,giant}`; DINOv3 `models/n4/dinov3-{vits16,vits16plus,vitb16,vitl16}` (LVD-1689M, sha256-verified manifests, tool `.tmp/pm-scripts/dinov3_download.py`).
- Hugging Face token: `model_setup.hf_token_file` in `configs/dev.yaml` (under `.secrets/`, never opened by agents).
- Use the project `.venv` and verify worktree import origin. Workers run scoped CPU checks under the root test limiter. Keep tests and prepush work clear of live GPU jobs. Follow [platform rules](PLATFORM_GPU_RULES.md) for hardware preflight, lifecycle, artifacts and CI.
- Never inspect credentials or remove models, environments, secrets, run evidence or ledgers.

## Next-agent essentials

- **Do not repeat:** the N=3 Qwen 1536 reference chain on 8 GB; rebinding kept failure directories; re-evaluating R3-P thresholds on the used held-out set; the full suite in a worktree; asking the user for answers already given (check DECISIONS_INDEX first).
- Reassess evidence whenever the tested implementation, dependency or profile changes. Preserve previous results and report stale scopes explicitly.
