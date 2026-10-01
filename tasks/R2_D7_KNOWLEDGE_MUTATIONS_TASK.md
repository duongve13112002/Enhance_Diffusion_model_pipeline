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

## User decision and design (2026-10-02)

**User decision 114 item 3:** option A, implement. The user answered the design questions on 2026-10-02:
1. An open conflict that touches a selected candidate's asset, or its `assertion_ids`, **refuses the bundle freeze with 409 `open_conflict`**. The bundle contract is unchanged, and already-frozen bundles stay immutable.
2. Region geometry is a **normalized box only**: `x0<x1`, `y0<y1`, values in [0,1], finite, with a configured minimum area. Polygons and masks are deferred.
3. **The same curator** may flag, resolve and approve. Two-person control waits for Sprint 7.
4. Conflicts are **registered by hand**. Automatic suggestions are deferred.
5. Scheduling follows user decision 114 item 4: D7 merges before P4b.

**Design** (read-only Plan agent, 2026-10-02; file:line references are relative to main `36baa75`):
- **Contract:** additive `knowledge-v1`. Two new kinds, `asset_region` and `conflict`, are added to the union in `knowledge_contracts.py:53-63, 272-284`.
  - No existing model changes and no new `KnowledgeRecord` field, because any change would alter stored ETags (`knowledge_store.py:1334-1338`).
  - Store `_SCHEMA_VERSION` goes from 3 to 4, with 3 migratable (`knowledge_store.py:166-167, 955-961`). Tables are unchanged.
  - Add a golden test showing that a stored record's ETag and payload hash stay the same.
- **`asset_region`:**
  - Pins `asset_id`, `asset_version_id` and `asset_sha256`.
  - Has a `label`, a `role` taken from `ReferenceRole` (`references.py:80-88`), the box `geometry`, and a display `selector` derived by the server.
  - Has optional `assertion_ids` and `concept_ids`.
  - Uses the normal lifecycle and review. Staleness (the asset head has moved) is computed on read.
- **`conflict`:**
  - Has `conflict_type` from: version, identity, jurisdiction, context, negation, provenance, rights (`docs/knowledge-platform.md:70`).
  - Has 2 to N unique `member_record_ids`, each with a pinned version, and a `summary`.
  - Status maps to lifecycle: open = draft, resolved = active and approved with a `resolution`, dismissed = withdrawn and approved with a reason.
  - **Resolution is one atomic transaction.** Each losing member gets a new `superseded` revision, approved, with an unchanged payload. The winner must already be active. Stale pins answer 409 `conflict_stale`; an inactive member answers 409 `conflict_member_not_active`.
- **API** (`knowledge_api.py`; replaces the 501 routes at 294-307, 878-891 and 1042-1063):
  - The feature gate answers 404 when a flag is off; a test must prove the gate runs before body validation.
  - `_require_actor` on every route; `If-Match` on mutations; `Idempotency-Key` on creates, with ids derived from actor and key.
  - Routes: `GET`/`POST /assets/{id}/regions`, `GET`/`POST /conflicts`, `POST /conflicts/{id}/supersession`, `POST /conflicts/{id}/dismissal`.
  - The dashboard counts open conflicts (today it hard-codes 0 at `:709`).
  - The generic PUT, review and import routes reject the new kinds as specified.
  - `create_versions` gains optional `guard_heads`; the operation hash is unchanged when it is empty.
  - An `asyncio.Lock` serializes region and conflict creation, relying on the single-worker server.
- **Index:** filter the new kinds out before link validation in `knowledge_index.py:351`. A region on a withdrawn asset must not fail the build.
- **Configuration:**
  - `knowledge.api.enable_asset_regions` and `enable_conflicts` (`config.py:3802-3803`).
  - A new required `knowledge.api.curation_limits` block: `max_regions_per_asset`, `region_min_normalized_area`, `max_region_links`, `max_conflict_members` (at least 2), `max_conflict_summary_chars`, `max_conflict_payload_bytes` (no larger than `public_max_payload_bytes`).
  - Contract models also carry hard ceilings.
  - Flags are `true` in `dev.yaml`, `services/knowledge.example.yaml`, `external-knowledge.example.yaml` and `linux-h200.yaml`. Every profile with `knowledge.api` gets the limits block.
  - The two startup refusals (`knowledge_api.py:579-580`, `knowledge_server.py:138-139`) become an equality check between the runtime document's features and the flags.
  - Do not touch `knowledge_runtime.py`, which is in the embedding evidence scope.
- **Hash scope:** `config.py` and `knowledge_*.py` are in the Images Edit, Qwen HTTP, FLUX HTTP and Gemini scopes. **Add no new module**: `test_evidence_hash_scopes.py:306` requires each scope to equal the full import closure.
- **SPA (D7b):** extend `types.ts`, `mapping.ts`, `client.ts` and `OperationsPages.tsx`. Fix `createRegion`'s response mapping. Add Vitest and Playwright tests, and update `fakeClient.ts` and the `curator.spec.ts` fixtures. `public/runtime-config.json` stays false.
- **Tests and mutants:** as listed in the design. Contracts, store migration and atomicity, index filtering, the API (gate, auth, `If-Match`, idempotency, every limit with a non-default override, supersession refusals, the bundle 409), server configuration, and the SPA.
- **Split:**
  - D7a (backend): tier 2, GPT-6.1 Sol first, effort high.
  - D7b (SPA): the same implementer family.
  - Review: a fresh Sol 6.1 plus Opus 5.5, because the work is high-risk (durable schema and authorization).