> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

FAIL

# Independent Cross-Family Code Review: R3-CLAUDE-PROVIDER (Attempt 1)

**Reviewer Model**: Independent Cross-Family Reviewer  
**Target Submission**: `R3-CLAUDE-PROVIDER attempt 1` by Codex Sol  
**Repository Branch**: `r3-claude-provider-20261008` (based on `r3-integration-20261008`)  
**Workspace Bounds**: Worktree isolated under `.tmp/agy-work/claude-provider-review`; zero commands executed; no external network/file access; credentials untouched.  
**Review Verdict**: **FAIL** (1 blocking P2 finding producing concrete erroneous decision evidence; 2 non-blocking P3 findings).

---

## 1. Executive Summary & Findings Overview

A thorough, single-pass architectural and implementation review was conducted on `DELTA.diff`, `src/` (complete post-change Python sources), `HANDOFF.md`, and `PREMORTEM.md`. The implementation demonstrates outstanding engineering rigor across most dimensions:
- Strict zero-retry HTTP client instantiation with complete proxy, redirect, and environment override prevention (`refuse_sdk_environment`, `safe_claude_http_transport`).
- Durable SQLite-backed ACID call ledger with `BEGIN IMMEDIATE` transaction locking, instance/budget tampering detection, and pessimistic double-holding of in-flight and ambiguous requests against both spend (60) and API error (20) ceilings.
- Precise wire schema projection stripping unconfirmed/unsupported bounds (`maxItems`, `minimum`, `maximum`) while preserving semantic constants, property names, and re-validating against strict local Pydantic models.
- Fail-closed spatial EXIF handling enforcing canonical orientation (Orientation 1 or absent) across visual audit and verification roles (`refuse_noncanonical_spatial_exif`), while permitting recorded normalization in planner context.
- Full explicit configuration coverage across 35 leaves with `@model_validator(mode="before")` preventing hidden defaults.

However, the submission contains **1 blocking P2 defect** in the evidence independence semantics (Decision 196 / Pre-Mortem Attack 5) where `VerificationProvenance.is_independent_from_planner` and `FinalResultDecision.independent_visual_evidence` report `True` for cross-model pairings sharing the `claude-api` lineage when `independence_scope == "provider"` is configured. This produces a concrete contradictory result in persisted audit and decision artifacts (reporting visual evidence as independent while rejecting automated acceptance because provider independence failed).

### Finding Summary

| ID | Severity | File : Line | Bug Class | Blocking | Short Description |
|---|---|---|---|---|---|
| **F-01** | **P2** | `src/verification_contracts.py:326`<br>`src/result_gate.py:226,234` | Evidence Provenance / Independence Discrepancy | **YES** | `is_independent_from_planner` ignores configured `independence_scope`, emitting `independent_visual_evidence: True` under `provider` scope for same-provider pairs. |
| **F-02** | **P3** | `src/claude_audit.py:259`<br>`src/claude_audit.py:85-86` | Idempotency / State Handling | NO | Exclusive file creation (`xb`) in `_persist` causes audit re-execution/retries on identical digests to fail with `claude-audit-validation-failed`. |
| **F-03** | **P3** | `configs/claude-vlm.example.yaml:1-58` | Configuration Schema Inconsistency | NO | Example standalone profile omits mandatory `STANDALONE_COMMON_SECTIONS` (`paths`, `model_setup`, `loopback_test_security`). |

---

## 2. Review Coverage Table by Dimension

| Dimension | Scope & Verification Invariants | Status | Evaluation Notes |
|---|---|---|---|
| **1. Correctness** | Functional contracts, protocol typing, Pydantic validation, pipeline wiring. | **CONCERNS** | Type contracts and protocol adapters (`PlannerProvider`, `VisualProviderTransport`) correctly typed. Blocked by F-01 in decision evidence contract. |
| **2. Edge & Failure Paths** | HTTP errors, timeouts, token starvation, malformed payloads, process crashes. | **PASS** | Exhaustive taxonomy: 429 spend-cap treated as permanent stop; HTTP 200 stop reasons (`refusal`, `max_tokens`) count against budget; streaming byte caps strictly bounded. |
| **3. Security & Secrets** | No environment injection, no reflection in logs/debug, direct key loading. | **PASS** | `refuse_sdk_environment` rejects `ANTHROPIC_*` variables before client factory; HTTP-core DEBUG logging rejected at startup and dispatch; secret substrings scrubbed from errors/receipts. |
| **4. Evidence Binding** | SHA-256 digests, schema projection, closed receipts, immutability. | **PASS** | Capability snapshot byte-pinned by SHA-256; prompt and response digests recorded; receipts restricted to closed allowlist (`_safe_receipt`). |
| **5. Independence Semantics** | Decision 196 scopes (`trust_all`, `model`, `provider`), 3-way relation tracking. | **FAIL** | 3-way relation properly derived, but `is_independent_from_planner` ignores `independence_scope`, emitting contradictory facts under `provider` scope (F-01). |
| **6. EXIF & Orientation** | Decision 194d, spatial roles refusal (orientations 2–8), planner normalization. | **PASS** | Spatial audit/verifier roles fail closed on noncanonical EXIF tags via `refuse_noncanonical_spatial_exif`; planner context normalizes and records encoded vs displayed geometry. |
| **7. Budget & Cancellation** | ACID SQLite ledger, 60/20 caps, atomic reservations, owned cancellation tasks. | **PASS** | SQLite `BEGIN IMMEDIATE` locks last-slot races; in-flight reservations hold against spend and error ceilings; `wait_non_abandonable_task` guards ledger settlement on cancel. |
| **8. Configuration Audit** | 35 config leaves, explicit profiles, no hidden defaults, literal classification. | **PASS** | `@model_validator(mode="before")` enforces explicit declaration of all leaves; all 36 runtime profiles updated; literals classified per Rule 5. Example profile has minor omission (F-03). |
| **9. Pre-Mortem vs Tests** | All 19 pre-mortem catalogue attack classes verified against tracked tests. | **PASS** | All 19 attacks from `PREMORTEM.md` mapped to dedicated CPU unit/contract tests across `test_claude_*.py`. |
| **10. Documentation & Residuals** | Accurate reporting in `HANDOFF.md`, truth in testing, residual disclosure. | **PASS** | Author truthfully reported 10 residual unchanged-source failures; explicitly marked untested live/cloud capabilities; disclosed process sequencing miss. |

---

## 3. Detailed Findings

### Finding F-01: Inconsistent Independence Provenance under `provider` Independence Scope

- **Severity**: **P2** (High — Evidence Provenance & Policy Contract Discrepancy) **[BLOCKING]**
- **File & Line**: `src/verification_contracts.py:326` and `src/result_gate.py:226, 234`
- **Bug Class**: Evidence Provenance / Independence Contract Discrepancy
- **Reasoning Path**:
  1. Decision 196 establishes three configurable independence scopes for verification:
     - `trust_all`: same-model self-checks are accepted.
     - `model`: requires different models (`relation != "same_model"`).
     - `provider`: requires different providers (`relation == "different_provider"`).
  2. In `src/verification_contracts.py:269-270`, `VerificationProvenance` carries both `independence_scope: VerificationIndependenceScope` and `relation: VerificationRelation`.
  3. In `src/verification_contracts.py:321-326`, `VerificationProvenance.is_independent_from_planner` is implemented as:
     ```python
     @property
     def is_independent_from_planner(self) -> bool:
         """Derive independence from identities; never accept a self-claimed flag."""
         if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
             return False
         return self.relation != "same_model"
     ```
     This property completely ignores `self.independence_scope`. It defines independence exclusively as model inequality (`relation != "same_model"`).
  4. In `src/verification_contracts.py:329-338`, `is_trusted_verifier` correctly implements the scope logic:
     ```python
     @property
     def is_trusted_verifier(self) -> bool:
         if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
             return False
         if self.independence_scope == "trust_all":
             return True
         if self.independence_scope == "model":
             return self.relation != "same_model"
         return self.relation == "different_provider"
     ```
  5. In `src/result_gate.py:207, 226, 234`, `apply_result_gate` sets:
     `is_independent = visual.provenance.is_independent_from_planner`
     and emits:
     ```python
     _decision(
         FinalResultStatus.NEEDS_REVIEW,
         tuple(review_reasons),
         technical,
         independent=is_independent,
         trusted=visual.provenance.is_trusted_verifier,
     )
     ```
  6. **Concrete Failure Scenario**: An operator configures `independence_scope: "provider"`. The planner is Claude Haiku (`claude-api`, `claude-haiku-5-5`) and the visual verifier is Claude Sonnet (`claude-api`, `claude-sonnet-4-6`).
     - `verification_relation` computes `relation = "same_provider_different_model"`.
     - `visual.provenance.is_trusted_verifier` evaluates to `False`.
     - `apply_result_gate` rejects automated acceptance with `review_reasons = ("visual_evidence_not_trusted",)`.
     - However, `visual.provenance.is_independent_from_planner` evaluates to `True`!
     - `FinalResultDecision` is emitted with:
       ```python
       status = FinalResultStatus.NEEDS_REVIEW
       reason_codes = ("visual_evidence_not_trusted",)
       independent_visual_evidence = True
       trusted_visual_evidence = False
       ```
  7. This directly violates `PREMORTEM.md` Attack 5:
     > *"Identity: Verifier Independence Spoofing: Claude-on-Claude pairing (e.g. Haiku planner + Sonnet verifier) reported as independent due to model ID inequality. Fail-Closed Expected Behaviour: Enforce provider-family check: shared `claude-api` lineage must evaluate `is_independent_from_planner == False`."*
  8. The output artifact `FinalResultDecision` records contradictory facts: it reports that the evidence is independent (`independent_visual_evidence: True`) while failing acceptance specifically because provider independence was required and failed (`visual_evidence_not_trusted`).
- **Observed**: `independent_visual_evidence` is emitted as `True` for same-provider cross-model verification when `independence_scope == "provider"`.
- **Expected**: `independent_visual_evidence` must evaluate to `False` under `provider` scope when models share the same provider lineage (`self.relation != "different_provider"`).
- **Minimal Fix**:
  Update `VerificationProvenance.is_independent_from_planner` in `src/verification_contracts.py` to respect `independence_scope`:
  ```python
  @property
  def is_independent_from_planner(self) -> bool:
      """Derive independence from identities; never accept a self-claimed flag."""
      if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
          return False
      if self.independence_scope == "provider":
          return self.relation == "different_provider"
      return self.relation != "same_model"
  ```

---

### Finding F-02: Non-Idempotent Audit Output Persistence via Exclusive File Creation

- **Severity**: **P3** (Low — Idempotency / State Handling Defect) [Non-blocking]
- **File & Line**: `src/claude_audit.py:259` and `src/claude_audit.py:85-86`
- **Bug Class**: Idempotency / State Handling Defect
- **Reasoning Path**:
  1. In `ClaudeAuditService._persist`:
     ```python
     target = self._paths.resolve(
         directory / f"claude-audit-{stage}-{completion.sha256}.txt",
         approved_directories={"runs"},
     )
     with target.open("xb") as stream:
         stream.write(completion.content.encode("utf-8"))
     ```
  2. Mode `"xb"` requires exclusive file creation. If the target file already exists, it raises `FileExistsError`.
  3. If an audit stage is re-executed, retried, or replayed within the same run directory for an identical payload (having the same completion SHA-256), `target.open("xb")` raises `FileExistsError`.
  4. In `ClaudeAuditService.audit()`:
     ```python
     except (ValueError, OSError):
         raise ClaudeAuditExecutionError("claude-audit-validation-failed") from None
     ```
     `FileExistsError` is a subclass of `OSError`.
  5. The exception is converted to `ClaudeAuditExecutionError("claude-audit-validation-failed")`, incorrectly reporting a validation failure on an otherwise valid, deterministic identical rerun.
- **Observed**: Re-running audit stage with identical completion raises `FileExistsError`, terminating execution with `"claude-audit-validation-failed"`.
- **Expected**: Deterministic duplicate output persistence should either be idempotent if byte-identical, or cleanly overwrite with verified SHA-256.
- **Minimal Fix**:
  Check if `target.exists()` before opening:
  ```python
  if target.exists():
      if target.read_bytes() != completion.content.encode("utf-8"):
          raise ClaudeAuditExecutionError("claude-audit-artifact-collision")
  else:
      with target.open("wb") as stream:
          stream.write(completion.content.encode("utf-8"))
  ```

---

### Finding F-03: Incomplete Standalone Profile Structure in Example Configuration

- **Severity**: **P3** (Low — Configuration Schema Inconsistency) [Non-blocking]
- **File & Line**: `configs/claude-vlm.example.yaml:1-58`
- **Bug Class**: Configuration Schema Inconsistency
- **Reasoning Path**:
  1. In `src/config.py:4996-5006`, standalone profile validation mandates:
     ```python
     STANDALONE_COMMON_SECTIONS = frozenset(
         {
             "schema_version",
             "profile",
             "service_profile",
             "paths",
             "model_setup",
             "loopback_test_security",
             "verification",
         }
     )
     ```
  2. `configs/claude-vlm.example.yaml` specifies `schema_version`, `profile`, `verification`, `service_profile`, `segmentation`, `placement_planning`, `vlm_diagnostic`, and `claude`.
  3. It omits `paths`, `model_setup`, and `loopback_test_security`.
  4. If an operator or test invokes `resolve_runtime_settings` on `configs/claude-vlm.example.yaml`, standalone profile schema validation will raise an error due to missing common sections.
- **Observed**: `configs/claude-vlm.example.yaml` is missing `paths`, `model_setup: null`, and `loopback_test_security: null`.
- **Expected**: Reference example profiles should be directly valid against `STANDALONE_COMMON_SECTIONS`.
- **Minimal Fix**:
  Add `paths: { project_root: . }`, `model_setup: null`, and `loopback_test_security: null` to `configs/claude-vlm.example.yaml`.

---

## 4. Configuration Audit Verification

All 35 configuration leaves under `RuntimeSettings.claude` and `RuntimeSettings.verification` were audited against `src/claude_settings.py`, `src/config.py`, and the profiles (`dev.yaml`, `linux-h200.yaml`, `claude-vlm.example.yaml`).

| Setting Path | Type & Validation | Profile Explicit Value | Override & Refusal Test | Literal Class |
|---|---|---|---|---|
| `claude.enabled` | `StrictBool` | `False` | `C::test_boolean_switch_override_and_refusal[enabled]` | configurable |
| `claude.model_id` | Pattern `^claude-[a-z0-9.-]{3,64}$` | `claude-haiku-5-5` | `C::test_every_config_leaf_has_override_and_refusal[model_id]` | configurable |
| `claude.api_key_file` | Child of `.secrets`, length 2 | `./.secrets/claude.api-key` | `C::test_every_config_leaf_has_override_and_refusal[api_key_file]` | configurable |
| `claude.base_url` | `str \| None`, HTTPS origin | `None` | `C::test_every_config_leaf_has_override_and_refusal[base_url]` | configurable |
| `claude.request_timeout_seconds` | `StrictFloat`, `(0, 600]` | `120.0` | `C::test_every_config_leaf_has_override_and_refusal[request_timeout_seconds]` | configurable |
| `claude.sdk_max_retries` | `Literal[0]` | `0` | `C::test_one_attempt_no_retry_are_protocol_refusals` | safety-bound |
| `claude.max_attempts_per_call` | `Literal[1]` | `1` | `C::test_one_attempt_no_retry_are_protocol_refusals` | safety-bound |
| `claude.max_response_bytes` | `StrictInt`, `[1, 1048576]` | `1048576` | `C::test_every_config_leaf_has_override_and_refusal[max_response_bytes]` | configurable |
| `claude.max_prompt_bytes` | `StrictInt`, `[1, 1048576]` | `294912` | `C::test_every_config_leaf_has_override_and_refusal[max_prompt_bytes]` | configurable |
| `claude.max_output_tokens` | `StrictInt`, `>= 1` | `4096` | `C::test_every_config_leaf_has_override_and_refusal[max_output_tokens]` | configurable |
| `claude.thinking_mode` | `Literal["default", "adaptive", "disabled", "enabled"]` | `adaptive` | `C::test_every_config_leaf_has_override_and_refusal[thinking_mode]` | configurable |
| `claude.thinking_budget_tokens` | `StrictInt \| None`, `>= 1024` | `None` | `C::test_enabled_thinking_budget_is_validated_and_not_ignored` | configurable |
| `claude.thinking_display` | `Literal["omitted", "summarized"] \| None` | `omitted` | `C::test_every_config_leaf_has_override_and_refusal[thinking_display]` | configurable |
| `claude.effort` | `Literal["low", "medium", "high", "xhigh", "max"] \| None` | `None` | `C::test_every_config_leaf_has_override_and_refusal[effort]` | configurable |
| `claude.sampling_temperature` | `StrictFloat \| None`, `[0, 1]` | `None` | `C::test_every_config_leaf_has_override_and_refusal[sampling_temperature]` | configurable |
| `claude.response_format_mode` | `Literal["json_schema", "prompt_only"]` | `json_schema` | `C::test_every_config_leaf_has_override_and_refusal[response_format_mode]` | configurable |
| `claude.max_images` | `StrictInt`, `>= 1` | `20` | `C::test_every_config_leaf_has_override_and_refusal[max_images]` | configurable |
| `claude.max_total_image_bytes` | `StrictInt`, `>= 1` | `16000000` | `C::test_every_config_leaf_has_override_and_refusal[max_total_image_bytes]` | configurable |
| `claude.inference_geo` | `Literal["us", "global"] \| None` | `None` | `C::test_every_config_leaf_has_override_and_refusal[inference_geo]` | configurable |
| `claude.prompt_cache` | `Literal["off", "system"]` | `off` | `C::test_every_config_leaf_has_override_and_refusal[prompt_cache]` | configurable |
| `claude.prompt_cache_ttl` | `Literal["5m", "1h"] \| None` | `None` | `C::test_every_config_leaf_has_override_and_refusal[prompt_cache_ttl]` | configurable |
| `claude.capability_snapshot_path` | Child of `configs`, relative path | `./configs/providers/claude-capabilities-20261008.json` | `C::test_every_config_leaf_has_override_and_refusal[capability_snapshot_path]` | configurable |
| `claude.capability_snapshot_sha256` | Pattern `^[0-9a-f]{64}$` | `12bde97bae03ce569e243e55ac1e86bd00948dd184f6970c42097d6232cf1e9c` | `C::test_every_config_leaf_has_override_and_refusal[capability_snapshot_sha256]` | configurable |
| `claude.ledger.path` | Child of `runs`, relative path | `./runs/claude-provider/call-ledger.sqlite3` | `C::test_every_config_leaf_has_override_and_refusal[ledger.path]` | configurable |
| `claude.ledger.busy_timeout_ms` | `StrictInt`, `[1, 60000]` | `5000` | `C::test_every_config_leaf_has_override_and_refusal[ledger.busy_timeout_ms]` | configurable |
| `claude.ledger.max_successful_calls` | `StrictInt`, `[1, 60]` | `60` | `C::test_every_config_leaf_has_override_and_refusal[ledger.max_successful_calls]` | configurable |
| `claude.ledger.max_api_errors` | `StrictInt`, `[1, 20]` | `20` | `C::test_every_config_leaf_has_override_and_refusal[ledger.max_api_errors]` | configurable |
| `claude.ledger.role_limits.planner` | `StrictInt`, `[1, 60]` | `60` | `C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.planner]` | configurable |
| `claude.ledger.role_limits.audit` | `StrictInt`, `[1, 60]` | `60` | `C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.audit]` | configurable |
| `claude.ledger.role_limits.verification` | `StrictInt`, `[1, 60]` | `60` | `C::test_every_config_leaf_has_override_and_refusal[ledger.role_limits.verification]` | configurable |
| `claude.roles.planner_primary.enabled` | `StrictBool` | `False` | `C::test_boolean_switch_override_and_refusal[roles.planner_primary.enabled]` | configurable |
| `claude.roles.planner_fallback.enabled` | `StrictBool` | `False` | `C::test_boolean_switch_override_and_refusal[roles.planner_fallback.enabled]` | configurable |
| `claude.roles.audit.enabled` | `StrictBool` | `False` | `C::test_boolean_switch_override_and_refusal[roles.audit.enabled]` | configurable |
| `claude.roles.verification.enabled` | `StrictBool` | `False` | `C::test_boolean_switch_override_and_refusal[roles.verification.enabled]` | configurable |
| `claude.evidence_directory` | Child of `runs`, relative path | `./runs/claude-provider/evidence` | `C::test_every_config_leaf_has_override_and_refusal[evidence_directory]` | configurable |
| `verification.independence_scope` | `Literal["trust_all", "model", "provider"]` | `trust_all` (explicit in 36 profiles) | `C::test_verification_scope_override_is_explicit` | configurable |

**Validation Assessment**:
- `ClaudeConfigModel.explicit_profile` validates that no field is omitted at parsing time.
- No material defaults are hidden in source code; material defaults are declared in YAML profiles.
- Retained literals are properly classified as `configurable`, `safety-bound`, `protocol-bound`, `artifact-bound`, or `test-only`.

---

## 5. Pre-Mortem Attack Catalogue vs. Tracked Tests Reconciliation

All 19 attack classes defined in `PREMORTEM.md` Section 1 were reconciled against the tracked test implementations in `HANDOFF.md`:

| Attack Class | Threat Description | Fail-Closed Expected Behavior | Tracked Test(s) in Handoff | Result |
|---|---|---|---|---|
| **1. Env Injection** | Host sets `ANTHROPIC_BASE_URL` or custom headers. | Reject initialization if any `ANTHROPIC_*` env var exists. | `test_claude_client.py::env_injection_refuses_before_client_or_credential`, `environment_rechecked_at_dispatch` | Covered |
| **2. Credential Leakage** | Key dumped in exception logs or ledger. | Key in-memory only; redacted in `__repr__`; sha256 digests in ledger. | `test_claude_client.py::typed_api_errors_are_free_but_stop_limited`, `request_cannot_reflect_key_into_sdk_debug_or_budget` | Covered |
| **3. Model ID Drift** | Unpinned alias returned by API. | Byte-exact model comparison; reject unpinned aliases as `RESPONSE_FAILURE`. | `test_claude_client.py::model_identity_is_byte_exact`, `response_identity_verification_is_explicit_in_call_evidence` | Covered |
| **4. Snapshot Drift** | Upstream limits change unexpectedly. | Hash-pinned immutable capability snapshot checked before dispatch. | `test_claude_config.py::snapshot_mutation_and_path_overrides_are_bound`, `snapshot_capabilities_are_enforced` | Covered |
| **5. Independence Spoof** | Claude-on-Claude pairing reported as independent. | Shared `claude-api` lineage rejects independence under `provider` scope. | `test_claude_roles.py::configured_independence_table`, `explicit_role_aliases_share_lineage` | **Defect Identified (F-01)** |
| **6. Dispatch Crash** | Process crash between dispatch and settle. | In-flight reservations held against budget across restart; no stolen leases. | `test_claude_call_ledger.py::crash_after_dispatch_and_before_dispatch_remain_charged`, `child_exit_after_dispatch_claim_is_durably_charged` | Covered |
| **7. Concurrency Race** | Concurrent workers racing last slot. | SQLite `BEGIN IMMEDIATE` locks row insertion; atomic ceiling check. | `test_claude_call_ledger.py::concurrent_last_slot_reservation_is_atomic`, `global_budget_shared_across_roles_and_role_limit_independent` | Covered |
| **8. Refusal Counting** | HTTP 200 refusal treated as free. | Every HTTP 200 debited against spend ceiling regardless of stop reason. | `test_claude_client.py::every_http_200_stop_failure_counts`, `schema_invalid_http_200_is_spent` | Covered |
| **9. Hidden Retries** | SDK/transport retries double-spending. | `max_retries=0` enforced on SDK and transport; single dispatch claim. | `test_claude_client.py::official_client_disables_redirects_proxies_and_retries`, `test_claude_call_ledger.py::single_dispatch_identity_binding_idempotent_settlement` | Covered |
| **10. Thinking Blocks** | Thinking precedes text block. | Extract exactly one `text` block; reject multiple or missing text blocks. | `test_claude_client.py::text_selected_by_type` | Covered |
| **11. 200 Refusal** | Model refusal under HTTP 200. | Check `stop_reason == "refusal"`; map to non-retryable `SAFETY_BLOCKED`. | `test_claude_client.py::every_http_200_stop_failure_counts[refusal-safety_blocked]` | Covered |
| **12. Rejected Keywords** | Wire schema contains unsupported keywords. | Project wire schema to strip keywords; enforce strictly in local validator. | `test_claude_schema.py::rejected_or_unconfirmed_keywords_omitted`, `unknown_schema_constructs_fail_closed` | Covered |
| **13. Truncated JSON** | Output token starvation mid-object. | Map `stop_reason == "max_tokens"` to `RESPONSE_FAILURE`; discard without repair. | `test_claude_client.py::every_http_200_stop_failure_counts[max_tokens]`, `test_claude_roles.py::claude_primary_gets_no_speculative_repair` | Covered |
| **14. Payload Limits** | Excessive images or bytes. | Local byte, dimension, and count checks precede ledger reservation. | `test_claude_client.py::image_snapshot_edge_base64_and_many_image_limits`, `prompt_and_response_nondefault_byte_limits_are_enforced` | Covered |
| **15. Ambiguous Order** | Unlabelled images confuse targets. | Deterministic `IMAGE_LABEL: <label>` prepended before each image block. | `test_claude_client.py::image_order_orientation_and_original_transfer_binding` | Covered |
| **16. EXIF Corruption** | EXIF rotation alters visual evidence. | Spatial roles refuse EXIF 2–8; planner context normalizes and records. | `test_claude_client.py::spatial_roles_refuse_every_noncanonical_exif_before_spend`, `test_claude_roles.py::public_audit/verifier_exif_acceptance_and_precise_refusal` | Covered |
| **17. Negation Loss** | Numeric constraints lost in projection. | Local Pydantic models re-enforce constraints; Hypothesis property tests. | `test_claude_schema.py::projection_preserves_negative_quantity_constants_and_field_names` (50 examples) | Covered |
| **18. Platform Drift** | Path traversal or backslash mismatch. | Strict `pathlib.Path` resolution inside project bounds; forward-slash normalization. | `test_claude_config.py::platform_neutral_path_normalization_and_traversal`, `test_claude_client.py::official_client_disables_redirects_proxies_and_retries` | Covered |
| **19. Error Taxonomy** | Misclassified 401/429/500 masking caps. | Map 401/403 to `PROVIDER_FAILURE`; 429 spend-limit to permanent stop. | `test_claude_client.py::typed_api_errors_are_free_but_stop_limited`, `test_claude_call_ledger.py::global_sixty_success_and_twenty_api_error_ceilings` | Covered |

*Reconciliation Note*: While Attack 5 has a mapped test in `test_claude_roles.py`, the test verified `is_trusted_verifier` rather than `is_independent_from_planner`, masking Finding F-01.

---

## 6. Review Conclusion & Next Steps

The R3-CLAUDE-PROVIDER implementation establishes high standards for transport safety, ACID budget management, schema projection, and non-canonical EXIF refusal. However, because Finding **F-01** is a Severity **P2** defect that emits a concrete contradictory decision fact (`independent_visual_evidence: True` when provider independence fails under `independence_scope: "provider"`), the submission cannot be accepted as-is.

### Actionable Next Steps:
1. **Fix F-01**: In `src/verification_contracts.py:321-326`, update `VerificationProvenance.is_independent_from_planner` to evaluate `self.relation == "different_provider"` when `self.independence_scope == "provider"`. Add regression tests in `test_claude_roles.py` asserting `is_independent_from_planner is False` for Claude-on-Claude under provider scope.
2. **Fix F-02**: In `src/claude_audit.py:259`, handle existing identical files idempotently rather than failing via `"xb"`.
3. **Fix F-03**: In `configs/claude-vlm.example.yaml`, add missing `STANDALONE_COMMON_SECTIONS`.
4. Resubmit for verification.
