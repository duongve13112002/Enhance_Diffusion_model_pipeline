# R2 D7: Knowledge Asset-Region and Conflict Mutations

Source: [R2 capability audit](R2_CAPABILITY_AUDIT_REPORT.md) item D7. User decision 105 item 4 (2026-10-01) asks for a tracked task. Plan R2 position: after D6, before the P8 Astra audit. This position is a PM proposal.

## Task brief

- **Task name:** D7, define or retire the knowledge asset-region and conflict mutation routes.
- **Responsible role:** BA/PM first, for the decision and contract; a developer second, for implementation.
- **Task difficulty and assigned model:** medium-hard. A contract and schema change in the knowledge service. Tier 2: GPT-6.1 Sol first, after the user picks an option.
- **Reasoning effort and reason:** high, because it touches a durable `knowledge-v1` record schema and the curator API.
- **Preloaded skills:** `config-audit` and `handoff-report`.
- **Objective:** the plan (`tasks/IMPLEMENTATION_PLAN.md`, Sprint 6) promises asset-region and conflict-registry mutation. Today both routes answer 501 behind `enable_asset_regions: false` and `enable_conflicts: false` (`configs/dev.yaml`). The reason given is that `knowledge-v1` defines no durable record for them (`docs/knowledge-platform.md`). Nothing defers them by decision.
- **Options for the user:**
  - **A. Implement (PM recommendation if the curator workflow needs regions or conflicts):**
    - define versioned durable records (a new `knowledge-v2` contract or an additive `knowledge-v1` extension), with immutable audit history;
    - add the mutation routes with authorization and validation;
    - enable the flags in the relevant profiles;
    - add CPU contract tests and curator SPA tests.
  - **B. Retire:** record a user decision that removes both mutations from the plan, keep the 501 routes or remove them, and update the plan and docs.
- **Current status:** `PLANNING`, awaiting the user decision.
- **What was already done:** the capability audit (read-only).
- **Scope and affected files (option A):**
  - `contracts/` (knowledge schema);
  - the knowledge store and service modules under `src/image_correction/`;
  - the curator frontend;
  - `configs/*.yaml`;
  - `docs/knowledge-platform.md`;
  - focused tests.
- **Expected output:** the recorded decision. For option A, a reviewed candidate as well.
- **Acceptance criteria:**
  - No plan promise is left without a route, a contract or a decision.
  - For option A: durable, audited records, fail-closed authorization, and override tests for both flags.
- **Constraints and security cautions:**
  - Curator mutations require the existing service-key and authorization checks.
  - Keep data under the project root.
  - Do not mark any record production-active without curator approval.
- **What must not be repeated:** the capability audit.

### Configuration impact

Option A changes `knowledge.api.enable_asset_regions` and `knowledge.api.enable_conflicts` (schema in `src/image_correction/config.py`; profiles `configs/dev.yaml` and the knowledge service profiles). Each needs an example and a non-default override test. It may also need new limits, such as region count and conflict payload size, as validated configuration.

Option B: none beyond removing the plan item and the docs.

## Handoff

- **Current status:** `PLANNING`, awaiting the user decision (A or B).
- **What was already done:** the audit.
- **What the next agent must do:** nothing until the user decides.
- **What must not be repeated:** re-auditing the routes.
