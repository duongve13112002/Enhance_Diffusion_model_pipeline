> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VERIFIER-SELECT Attempt a1 Review (Second Reviewer)

## Files Opened
- `notes/brief.md` (task brief with user requirements and objectives 1-6)
- `notes/handoff.md` (implementer handoff with open questions)
- `src/python-src.diff`
- `src/tests.diff`
- `src/profiles-sample.diff` (three of 39 profiles)

## 1. Verdict
**PASS** — All user requirements and objectives 1–6 are met. The fail-closed allowlist invariant holds across all configuration and runtime dispatch paths, Clopper-Pearson binomial computation is exact and tested against Decision 198 criteria, Claude runtime revision derivation fails closed, and provenance/gate semantics are preserved.

## 2. Allowlist Invariant Audit
| Check | Status | Evidence / Hunk Citation | Finding |
|---|---|---|---|
| Load-time cross-checks | Enforced | `config.py:102-136` (`RuntimeSettings.validate_verification_selection`) | Refuses `qwen` if `model_id != qwen35-2b` or Claude role enabled; refuses `claude-api` if `!allow_cloud`, Claude disabled, role disabled, model mismatch, or outer timeout < client deadline. |
| Implicit Claude selection | Eliminated | `visual_composition.py:478-517` | Factory dispatches on `verification.provider_id` only (`claude-api` vs `qwen`); role flags no longer trigger Claude verifier. |
| Residual vision reads | Bound | `visual_composition.py:410-456`, `qwen_client.py:164,173-180` | Claude builder never touches vision (`test_claude_builder_never_touches_vision`). Qwen builder reads only byte budgets. Verifier stage deadline reads `verification.timeout_seconds`. *Note:* `qwen_client.py:164` retains `vision.model_alias` for wire transport (see Section 7). |
| Cross-provider fallback | None | `visual_composition.py:483-517`, `tests:1458-1536` | Failures do not trigger alternate provider; unknown providers raise ValueError immediately. |
| Missing-key defaults | Removed | `config.py:89-95`, `visual_verifier.py:573-580` | All 5 keys in `VerificationSettings` are required. `VisualVerifierSettings.verifier_provider_id` and `timeout_seconds` source defaults removed. |
| Model ID whitespace/Unicode | Fail-closed | `config.py:91`, `tests:1007,1096-1100` | Pattern `^[a-z0-9][a-z0-9.-]{2,63}$` rejects Unicode/zero-width; surrounding whitespace normalized by project-wide `FrozenConfigModel`. |
| Reviewed replay binding | Clean | `r1_cli_manifests.py:205-223` (`_replay_verifier`) | Uses `visual_verifier_settings_from_runtime(settings, protocol="full_payload_v06")`; derives provider/model/timeout from `verification.*`. |
| B3 server lease budget | Bound | `b3_cluster_smoke.py:9-12` (`server_lease_budgets`) | Adds `verification.timeout_seconds` to `vlm_callers` only when `provider_id == "qwen"`. |

## 3. Decision-198 Switch Helper (`verifier_switch.py`)
- **Clopper-Pearson 95% one-sided upper bound:** Computed via 200-step bisection on the exact Binomial CDF `_binomial_cdf` (`math.lgamma` formulation).
- **Check $k=0, n=59$ vs $n=58$:** $k=0, n=59 \implies \text{upper} = 1 - 0.05^{1/59} \approx 4.945\% \le 5.0\%$ (`retain_qwen`). $k=0, n=58 \implies 1 - 0.05^{1/58} \approx 5.030\% > 5.0\%$ (`switch_to_haiku`).
- **Edge cases:** $k=n \implies 1.0$; $n=0 \implies 1.0$ (`clopper_pearson_upper:338`).
- **Unverifiable records:** Enforced in `VerifierMeasurementRecord.__post_init__` (`passed and unverifiable` raises `ValueError`). Counted separately in `unverifiable_count` / `unverifiable_rate` (`:370,388-389`), never scored as passes.
- **Verdict rule:** `retain_qwen` requires `scored > 0` and $\text{upper} \le \text{max\_upper\_bound}$; zero scored passes defaults fail-closed to `switch_to_haiku` (`:373,390`).
- **Config purity:** Pure function; zero imports or access to `RuntimeSettings`, YAML, filesystem, or env vars (`test_helper_is_pure...`).

## 4. Claude Runtime Revision Fail-Closed
- `claude_runtime.verified_claude_runtime_revision()` (`claude_runtime.py:36-46`) queries `importlib.metadata.version("anthropic")`.
- Raises `ClaudeSetupError("Claude SDK is not installed")` on `PackageNotFoundError`.
- Raises `ClaudeSetupError("Claude SDK version does not match the pinned version")` if `installed != CLAUDE_SDK_VERSION` (`"1.12.1"`).
- Hardcoded literal `"anthropic-1.12.1"` eliminated from factory; `VisualVerifierSettings.validate_provider_revision` (`visual_verifier.py:588-595`) strictly enforces revision is `CLAUDE_RUNTIME_REVISION` for `claude-api` and `None` for `qwen`.

## 5. Provenance and Result Gate
- `VisualVerifierSettings` model identity and provider come strictly from `verification.*` (no default fallbacks).
- `VerificationProvenance`, `verification_trust`, and result gate consumers (`result_gate.py`) remain untouched; scope, relation, `is_independent`, and `is_trusted` derivations are preserved identically.

## 6. Recommendations for Handoff Open Questions
| # | Question | Recommendation | Rationale |
|---|---|---|---|
| 1 | Claude timeout check `timeout_seconds >= claude.request_timeout_seconds` | **Confirm** | Prevents outer verifier timeout from masking the Claude client's internal deadline and error reporting. |
| 2 | `VisualVerifierSettings` defaults for prompt bytes (294KB) and images (66) | **Confirm as protocol-bound** | Constants represent V06 prompt wire envelope limits, not runtime deployment options. Keep as protocol-bound literals. |
| 3 | Inert `verification` block required on 18 service profiles | **Confirm required** | Preserves schema uniformity across all 39 profiles; matches mandatory `independence_scope` policy without special-casing. |
| 4 | `model_id` surrounding whitespace normalization | **Confirm normalization** | Consistent with project-wide `FrozenConfigModel` (`str_strip_whitespace=True`); pattern regex strictly rejects interior whitespace and invalid characters. |

## 7. Other Defects in Changed Lines (P0–P3)
| Severity | File / Hunk | Concrete Input | Observed vs Expected | Bug Class | Minimal Fix |
|---|---|---|---|---|---|
| **P2** | `qwen_client.py:164` | Profile with `verification.model_id: "qwen35-2b"`, `vision.model_alias: "custom_wire"` | Observed: `expected_model` is `"custom_wire"`. Expected per Brief Obj 2: no read of `vision.model_alias` on verification stage config. | Residual coupling to `vision` field | `expected_model=resolved.settings.verification.model_id if stage == VERIFICATION_STAGE else vision.model_alias` |
| **P3** | `verifier_switch.py:375` | Custom criterion `SwitchCriterion(0.90, 0.10)` | Reason states "upper bound is within the decision-198 limit" instead of dynamic criterion description. | Hardcoded message string | Use `f"upper bound is within the limit ({criterion.max_upper_bound})"` |

*Note on P2:* In all 39 committed profiles, `vision.model_alias == APPROVED_QWEN_MODEL_ID == "qwen35-2b"`, so this defect produces no wrong result on committed configurations. No P0 or P1 defects found.

## 8. What Could Not Be Checked
- Live inference execution with actual Qwen or Claude APIs (CPU-only test harness by contract; verified via labelled doubles).
- Requalification of live evidence bound to the modified evidence hash scopes (`qwen21_qualification`, `images_edit_qualification`, etc.).
- Hypothesis `explore` profile (ran under `ci` profile with 120 / 60 examples).
- Three known pre-existing hanging test files (`test_a3_synthesized_placement.py`, `test_auto_reference_authority.py`, `test_auto_reference_use_guard.py`).
- Pre-existing failures on baseline (`test_vlm_diagnostic_config.py` and `test_weellm_runtime_pin.py`).

## PM triage (2026-10-09)
- Verdict PASS accepted. The P2 on `qwen_client.py:164` names no wrong result on any committed profile (alias equals model id everywhere) and the wire alias is the transport name the endpoint serves; triage with the Claude review (P3 unless the Claude review shows a profile where they differ and verification identity is mis-recorded).
- P3 reason text in `verifier_switch.py:375`: residual.
