# R3 semantic preservation and global-region approval

Date: 2026-10-09. Source-only/Windows CPU contracts; pending independent review.
Decisions 187, 195, 196, 198b; spec PM corrections and PM scope answer apply.
Evidence and commands: [task](../../tasks/R3_SEMANTIC_DEFAULT_TASK.md).

## Configuration and behavior
- Every runtime correction policy explicitly declares preservation_mode and allow_global_edit; omission refuses at YAML load and PolicySettings validation. Semantic is the request/source default. Dev/H200 enable global permission; other examples retain explicit false.
- GL maps to RequirementKind.GLOBAL, and the existing GLOBAL operation is the wire's scene-wide transformation. Empty edit/region targets are mandatory. Dependency chains may contain only resolved global requirements; local/unresolved/cyclic chains refuse. Instruction text never grants scope. Planner grammar, parser, AuditPlan and support assembly enforce the same allowlist; A1 still bounds request permissions by deployment.
- Every technical route declares outside_support_mode and max_outside_support_change_ratio. Committed modes are quoted 'off' (YAML otherwise parses off as false). Report computes unaligned raw pixel diagnostics without rejecting solely on that ratio. No calibrated deployment gate exists: gate refuses with a precise calibration error. Protected-region/decode/canvas/nonidentity checks remain active. Composite finals always use the existing strict zero outside-pixel check regardless of raw diagnostic mode.
- Automatic global candidates on composite routes may retain raw output only with a registered, bound semantic global plan, both permission flags, complete trusted visual/technical checks, and durable matching report/raw bytes. Local/composited candidates retain the original composite integrity requirement.
- Independence behavior belongs to the Claude provider change and is untouched. Same-model trust_all remains measurable.

## AUTO-MODE integration contract
Call ReviewedExecutionRegistry.automatic_global_region_approval(job_id, actor_id, expected_bundle_sha256, audit_context) using resolved deployment settings after persisting the exact review bundle, before registering an execution authorization.
The registry rereads and validates durable request/source/ledger/plan bindings, checks configuration identity and both global flags, and returns AutomaticGlobalRegionApproval: automatic label, job, canonical plan, source, policy, config and exact global-region IDs.
This is a recipe, not standalone authority. AUTO-MODE must bind those values into SupportAssemblyEvidence and ReviewedPlanProvenance with an explicitly automatic actor label, independently supply protected-evidence completeness and all other support decisions, register the ordinary route authorization, then resolve it at execution. Never claim human approval; never fill protection or placement evidence from this recipe. Recompute after any changed input/configuration; the existing M6 plan-hash check refuses stale evidence.
Automatic plan admission/default mode selection remains R3-AUTO-MODE scope. This task preserves AWAITING_PLAN_REVIEW and existing review defaults.

## Verification limits
The attack-report tests use labelled judge doubles and prove gate refusal, not actual detection of identity/text/count/layout drift. No live semantic quality, GPU/H200/Linux, model/provider performance, independent review or release qualification is claimed. Historical runs and gate BASE hashes are unchanged; changed source/profile identities require new live qualification, not rebinding historical reports.
