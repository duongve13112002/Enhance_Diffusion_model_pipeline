> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# P3 parallel prerequisite inventory for B3 and WP8

## Task brief

- **Task name:** Read-only B3/WP8 dependency and evidence-freeze inventory.
- **Responsible role:** BA/QA planning; PM chooses all product/security changes.
- **Task difficulty and assigned model:** Medium, GPT-6 Luna (`gpt-6-luna`).
- **Reasoning effort and reason:** Medium; bounded mapping of existing code/runbooks, not implementation or model research from scratch.
- **Preloaded skills:** No applicable project skill package exposed; follow the explicit template and repository rules.
- **Objective:** Identify remaining B3/WP8 prerequisites and any source/profile changes that must happen before P4 GPU qualification, so known code gaps do not force another expensive rerun.
- **Current status:** FLUX accepted/pushed; Qwen exact early preflight is being implemented in a different worktree by Sol. No GPU currently running. B3/WP8 execution is not authorized by this planning assignment.
- **What was already done:** PM inspected B3 scope, decisions 24/53/96, `SecretLoader._validate_path` and the test TLS helper. The approved B3 keys/certificates must be created under `.tmp`, while current runtime secret loading requires direct `.secrets` children. Existing unit tests use a separate test-owned project root; that alone does not prove actual model-backed standalone services can share canonical artifacts with that arrangement. This is a question to resolve, not an approved bypass.
- **Scope and affected files:** Read `R2_PM_WORKTREE_DELIVERY_PLAN.md`, B3 section in `R2_WP12_INDEPENDENT_SERVICES_TASK.md`, current decisions in STATUS, N036–N039 as needed, actual service/config/secret/TLS/lease constructors, existing TLS tests, `scripts/README.md`, WP8 fixture/manifest definitions and approved evaluator/runbook code. No secrets, weights, private image content, historical run payload dump or held-out planner fixture content. Do not browse outside the project or internet. Write only `tasks/R2_B3_WP8_PREREQUISITES.md` and a concise completion note in this task in your assigned checkout.
- **Expected output:** A compact prerequisite matrix: requirement, actual file/API/fixture, already done, missing work, likely hash/profile impact, evidence required, PM/user decision if needed. Include exact minimal sources for any proposed blocker and two bounded options with tradeoffs. Do not design or implement a large new framework.
- **Acceptance criteria:** B3 actual standalone TLS/key/host-lease path and cleanup are mapped; credential-root mismatch is confirmed or refuted with code evidence without weakening it. WP8 fourteen-case inventory, source/reference provenance, route variants, frozen-plan versus autonomous classification, image scoring/output artifacts and cleanup/attempt bounds are mapped. All hash-affecting prerequisites are identified before GPU freeze. Proposed changes are labelled proposals, not user approvals.
- **Constraints and security cautions:** Read-only source. Own isolated worktree for documents; shared canonical `.venv` read-only only if a small static check is essential, with explicit own source/TMP and import origin. Prefer no Python. No installs, network, GPU/cloud, model/service launch, reading `.secrets`, runtime/config edits, evidence rewriting, private artifact publication, commits, merge/push or subagents. Keep the report bounded (roughly two pages plus exact references).
- **What must not be repeated:** Do not revive superseded decision24 `.secrets` placement; decision96 governs. Do not assume a test-only root solves live model-path containment, change `.secrets` policy silently, claim external deployments from loopback, or treat reviewed-plan editing as autonomous success.

### Configuration impact

None implemented: documentation/read-only inspection only. Inventory potential changes to credential/TLS paths, standalone profiles, host GPU lease, per-service ports/security/capacity/deadlines, WP8 case/route/budget/output settings and evidence hash scopes. Mark each unconfirmed choice as requiring PM review; do not add any runtime setting or default.

## Required handoff

- **Current status:** Read-only planning lane, independent of the ongoing Qwen implementation.
- **What was already done:** Existing decisions and specific credential-root question supplied by PM.
- **What the next agent must do:** Deliver a concrete bounded inventory and proposed ordering; PM decides any follow-up assignment.
- **What must not be repeated:** No implicit implementation, safety bypass, private data exposure or live evidence claims.

Completion must include work/result/important findings/reasons/risks/remaining work, a Configuration audit stating no settings changed and listing proposed impacts separately, and the four exact handoff labels above.

## Completion

Read-only inventory delivered in [R2_B3_WP8_PREREQUISITES.md](R2_B3_WP8_PREREQUISITES.md). The B3 mismatch is confirmed: config validation and `SecretLoader` accept only direct `.secrets` children, while decision 96 requires smoke-owned material in project-local `.tmp`. A `.tmp` project root with verified hard-linked model files is a feasibility option, but its different absolute managed paths are part of editor HTTP evidence hashes; it may require another full editor qualification. An explicit B3-scoped temporary credential contract avoids the root move but changes security/runtime policy and needs PM/user decision. WP8 source is the existing 14-case Sprint 4 manifest; C01/C13 reference flags remain false in this checkout despite decision 71, and its current evaluator is Qwen planner evaluation rather than editor comparison. Accepted A01/A03/A08 and Decision 76/78 work remain closed and are not reopened here. No source/profile/hash changes, tests, live service, GPU, network, secrets or private images were accessed. No implementation, approval, qualification or evidence rebinding is claimed.

**Configuration audit:** None changed. Potential credential-root/TLS, project-root/model/lease, route/reference variant, budget, timeout, output and scoring settings are enumerated in the report; no override/failure tests run because this task is read-only.

- **Current status:** Read-only planning lane complete; B3 and WP8 execution not run.
- **What was already done:** PM supplied the decision-96 question and current workstream state; the report traces the credential constraint, service startup/lease/cleanup, WP8 cases and evidence requirements.
- **What the next agent must do:** PM selects the B3 root/security approach, records the required implementation brief, and completes WP8 freeze decisions before GPU qualification.
- **What must not be repeated:** No `.secrets` access, runtime/config changes, unapproved path bypass, private-image inspection, live calls or historical evidence rebinding.
