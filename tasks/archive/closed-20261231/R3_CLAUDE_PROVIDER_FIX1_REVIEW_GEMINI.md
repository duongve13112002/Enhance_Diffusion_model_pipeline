> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Independent Cross-Family Delta Re-Review: R3-CLAUDE-PROVIDER Fix Round 1

- **Reviewer:** Independent Cross-Family Delta Re-Reviewer (Decision 112 Step 5)
- **Target:** R3-CLAUDE-PROVIDER Fix Round 1 by Codex Sol
- **Workspace:** Isolated under `.tmp/agy-work/claude-provider-delta`; zero commands executed; no credential access.
- **Scope:** Delta review (`DELTA.diff` and post-fix `src/`) against `FIX_BRIEF.md`, `PRIOR_REVIEW_CLAUDE.md`, and `PRIOR_REVIEW_GEMINI.md`.
- **Verdict:** **PASS** (7/7 fix items verified as FIXED; 0 blocking findings, 0 new findings).

---

## 1. Per-Finding Status Table

| ID | Prior Sev | Status | Changed Files & Lines | Summary / Resolution Evidence |
|---|---|---|---|---|
| **C-F1 + G-F01** | P1 | **FIXED** | `src/verification_contracts.py:233-286, 343-358`<br>`src/correction_review_operator.py:256, 680, 1056, 1316`<br>`src/reviewed_placement.py:580, 826`<br>`src/wp8_live_process.py:761`<br>`src/visual_verifier.py:160-166` | **(a) Canonical producer identities & fail-closed allowlist:** Real producers (`preview_reviewed_support`, `propose_relation_envelope`, `register_human_reviewed_plan`, `publish_pending_placement`, `production_route_facts`) emit `QWEN_PLANNER_PROVIDER_ID` (`"qwen-requirement-planner"`). `_PROVIDER_LINEAGES` is an explicit allowlist mapping protocol aliases to canonical lineages (`qwen`, `gemini`, `claude`, `codex`, `human`). `provider_lineage_identity()` raises `ValueError("verification provider identity is not allowlisted")` on unmapped IDs (`configured_vision`, `openai_compatible`, etc.), failing closed. `VisualVerificationRequest` validates `planner_provider_id` against the allowlist.<br>**(b) Single source of truth for relation & trust (Decision 196):** `verification_relation()` derives the factual relation (`same_model`, `same_provider_different_model`, `different_provider`). `verification_trust()` derives trust from `(relation, scope)` (`trust_all` trusts all; `model` requires `relation != "same_model"`; `provider` requires `relation == "different_provider"`). `VerificationProvenance.is_trusted_verifier` returns `verification_trust(self.relation, self.independence_scope)`. `VerificationProvenance.is_independent_from_planner` evaluates `self.relation != "same_model" and verification_trust(self.relation, self.independence_scope)`. Under `provider` scope, same-provider cross-model pairs evaluate both `independent_visual_evidence` and `trusted_visual_evidence` to `False`. |
| **C-F2** | P1 | **FIXED** | `src/openai_images_correction_route.py:359-363, 431`<br>`src/gemini_correction_route.py:292`<br>`src/visual_composition.py:448, 564, 623, 636-641, 665`<br>`src/visual_verifier.py:144, 328, 396-400, 540, 561`<br>`src/claude_visual_transport.py:25, 43, 113` | **Comprehensive cloud policy gating:** Every cloud verification component gates on `allow_cloud is True` before construction, preparation, reservation, or dispatch. All defaults fail closed (`allow_cloud=False`). `OpenAIImagesCorrectionRouteExecutor._revalidate` rejects a cloud verifier when `not assets.request.policy.allow_cloud`. `visual_pipeline_verifier_from_settings` raises `ValueError` before constructing the Claude client. Direct verifier (`VisualVerifier.verify_live`) raises `VisualVerifierError("claude_cloud_not_allowed")` before reading image bytes. `ClaudeVisualVerifierTransport.__call__` and `complete_inline` enforce `allow_cloud is True` before dispatching. Planner and audit cloud gates remain intact. |
| **C-F3** | P2 | **FIXED** | `src/config.py:5393-5396`<br>`src/claude_client.py:626-629`<br>`src/claude_audit.py:87-90`<br>`README.md:10`<br>`configs/README.md:20`<br>`docs/note/N070-claude-provider-implementation.md:48` | **Unsupported audit role refused before spend:** `validate_claude_boundary` rejects `claude.roles.audit.enabled` at configuration validation time with `ValueError("Claude audit is unsupported until a provider-neutral audit receipt exists")`. `ClaudeStageClient.complete` refuses `request.role == "audit"` before `prepare` or reservation. `ClaudeAuditService.audit` rejects with `ClaudeAuditExecutionError("claude-audit-unsupported")` before calling the client or reserving spend. Documentation (`README.md`, `configs/README.md`, `N070`) and task handoff updated to disclose residual. |
| **C-F4** | P2 | **FIXED** | `src/claude_client.py:658-668, 730-746` | **Reservation handle retained & settled on cancellation:** In `ClaudeStageClient.complete`, reservation write runs via `reserve_task = asyncio.create_task(asyncio.to_thread(self._ledger.reserve, ...))`. `wait_non_abandonable_task(reserve_task)` shields the thread. On cancellation during reserve, `cleanup()` adopts the committed handle (`reservation = reserve_task.result()`) and settles it as `"cancelled"`, releasing both spend (60) and error (20) ceilings. Settlement and client closure execute inside an unabandonable task. |
| **G-F02** | P3 | **FIXED** | `src/claude_audit.py:263-290` | **Idempotent persistence on identical digest:** In `ClaudeAuditService._persist`, `FileExistsError` on `target.open("xb")` triggers an exact byte check (`stream.read(len(content) + 1) == content`). Identical payload retries succeed idempotently and return existing registered artifact records from `_artifacts`. Differing content or SHA-256 collisions raise `ClaudeAuditExecutionError("claude-audit-artifact-collision")`. |
| **G-F03** | P3 | **FIXED** | `configs/claude-vlm.example.yaml:6-9` | **Mandatory standalone sections added:** `configs/claude-vlm.example.yaml` adds `paths: {project_root: .}`, `model_setup: null`, and `loopback_test_security: null`. The profile satisfies `STANDALONE_COMMON_SECTIONS` and passes standalone load validation. Added unit tests verify explicit presence, overrides, and refusals. |
| **C-notes** | P3 | **FIXED** | `src/claude_client.py:173-176`<br>`src/claude_requirement_provider.py:88-89`<br>`scripts/claude_vlm_smoke.py:1`<br>`tests/unit/test_claude_fix_round.py:1014-1045, 1166-1229` | **Surviving mutants killed & notes applied:** Tests kill both surviving mutants (`test_claude_ledger_separation_is_required` for separate ledgers, `test_dispatch_environment_change_after_prepare_with_injected_factory` for dispatch environment recheck). N1: Setup, ledger, and credential errors map to typed `PlannerProviderError(PROVIDER_FAILURE)`. N2: `safe_claude_http_transport` re-raises sanitized `httpx2.ReadTimeout`, preserving timeout semantics through Anthropic 1.12.1 mapping to `DEADLINE_EXCEEDED`. N4: Smoke docstring updated to 4 calls; Decision 196 / 194d cited. N5-N8: Local profile updates and access controls recorded in docs/handoff. |

---

## 2. Bug Class & Sibling Sweep Verification

### C-F1 + G-F01: Identity Lineage & Independence Semantics
- **Bug Class:** Identity derivation with fail-open unknown identities, and decoupling of independence evidence from configured policy.
- **Sibling Sweep:**
  - Evaluated every producer of planner provider identity: `preview_reviewed_support` (`correction_review_operator.py:256`), `propose_relation_envelope` (`:680`), `register_human_reviewed_plan` (`:1056`), `fork_reviewed_child` (`:1316`), `validate_proposal_configuration` (`reviewed_placement.py:580`), `publish_pending_placement` (`:826`), and `production_route_facts` (`wp8_live_process.py:761`). All emit or enforce canonical `QWEN_PLANNER_PROVIDER_ID`.
  - Evaluated identity consumer allowlist: `_PROVIDER_LINEAGES` allowlists only known canonical identities. `provider_lineage_identity()` uses strict dict lookup, failing closed on unknown IDs with `ValueError`. `VisualVerificationRequest` validates `planner_provider_id` against `provider_lineage_identity` before request construction.
  - Decision 196 truth table: `verification_trust(relation, scope)` exactly implements:
    - `trust_all`: True for all relations.
    - `model`: True for `same_provider_different_model` and `different_provider`; False for `same_model`.
    - `provider`: True only for `different_provider`; False for `same_model` and `same_provider_different_model`.
  - Evidence consistency: `VerificationProvenance.is_independent_from_planner` requires `self.relation != "same_model" and verification_trust(...)`. Under `provider` scope, same-provider cross-model evidence reports `independent_visual_evidence: False` and `trusted_visual_evidence: False`, matching `apply_result_gate` refusal reasons.
- **Coverage:** Complete bug class resolved.

### C-F2: Cloud Authorization Across Verification Roles & Routes
- **Bug Class:** Cloud policy check missing on a sibling route/transport.
- **Sibling Sweep:**
  - `openai_images_correction_route.py:359-363`: Revalidates job `policy.allow_cloud` before constructing pipeline verifier.
  - `visual_composition.py:636-641`: `visual_pipeline_verifier_from_settings` refuses cloud verification if `allow_cloud is not True` before constructing `ClaudeStageClient` or `VisualVerifier`.
  - `visual_verifier.py:396-400`: `VisualVerifier.verify_live` enforces `request.allow_cloud is True` before inspecting image attachments or EXIF data.
  - `claude_visual_transport.py:43, 113`: Both `__call__` and `complete_inline` enforce `allow_cloud is True` before preparing or dispatching.
  - Fail-closed defaults: Default parameter values across `visual_pipeline_verifier_from_settings`, `PipelineVisualVerifier`, `build_visual_verification_request`, `VisualVerificationRequest`, and `VisualVerifierCall` are strictly `allow_cloud: bool = False`.
- **Coverage:** Complete bug class resolved.

### C-F3: Authority Seam for Unsupported Cloud Audit
- **Bug Class:** Provider-specific authority assumption leading to unapprovable plan bundles and dead-end executions.
- **Sibling Sweep:**
  - Refused at configuration validation: `config.py:5393` (`validate_claude_boundary`).
  - Refused at client dispatch: `claude_client.py:626` (`ClaudeStageClient.complete`).
  - Refused at service entry: `claude_audit.py:87` (`ClaudeAuditService.audit`).
  - Public documentation and task handoff align: Claude audit is explicitly documented as unsupported pending a provider-neutral audit receipt.
- **Coverage:** Complete bug class resolved.

### C-F4: Owned Operation Loss During Async Cancellation
- **Bug Class:** Cancellation discarding results of unabandonable background tasks.
- **Sibling Sweep:**
  - Reservation task creation uses `asyncio.create_task(asyncio.to_thread(...))`.
  - `wait_non_abandonable_task` shields task completion.
  - In `cleanup()`, if `reservation is None` and `reserve_task` finished without error or cancellation, `reservation = reserve_task.result()` adopts the committed handle.
  - Settle call explicitly transitions `reservation` to `"cancelled"` when cancellation occurred prior to dispatch, releasing both `_SPEND_STATES` and `_ERROR_HELD_STATES`.
  - Nested `finally:` guarantees `await client.close()` is executed even if ledger settlement throws.
- **Coverage:** Complete bug class resolved.

---

## 3. Library API Citations & Platform Verification

- **anthropic 1.12.1:** Verified in installed SDK source `_base_client.py:2052-2055`: `httpx2.TimeoutException` caught by SDK base client is wrapped and re-raised as `anthropic.APITimeoutError`. By preserving an `httpx2.ReadTimeout` exception with a sanitized message in `safe_claude_http_transport` (`claude_client.py:173-176`), the exception passes through the SDK client and is caught as `anthropic.APITimeoutError` in `ClaudeStageClient.complete` (`claude_client.py:697`), correctly mapping to `PlannerAttemptOutcome.DEADLINE_EXCEEDED`.
- **Environment Sanitation:** Host `ANTHROPIC_BASE_URL` is safely scrubbed in test fixtures by variable name without inspecting value, respecting security boundaries.

---

## 4. Review Conclusion & Verdict

All 7 findings triaged from Attempt 1 reviews have been thoroughly and cleanly addressed across their entire bug classes with zero shortcuts, zero stubs, and comprehensive regression test suites in `tests/unit/test_claude_fix_round.py`. The changed lines introduce no regressions, preserve all fail-closed security invariants, and adhere strictly to Decision 196 and Decision 194d semantics.

- **Verdict:** **PASS**
- **Finding Count:** 0
