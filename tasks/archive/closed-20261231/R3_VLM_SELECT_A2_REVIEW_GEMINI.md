> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review: R3-VLM-SELECT Attempt a2

Files opened:
- `notes/a1-review.md`
- `notes/a2-brief.md`
- `src/a2-src.diff`
- `src/a2-tests.diff`

## 1. Verdict
**PASS**. Findings F1–F5 and all brief items are resolved as classes. Wire/model identity split eliminated; R-187/R-188 ledger verification & mode gating fail closed; no P0–P2 defects in changed lines.

## 2. Brief Item Audit
| Item | Class Fix | Diff File & Hunk | Tracked Test Name | Sibling Forms Open |
|---|---|---|---|---|
| F1 (P2): One model identity | Yes | `reviewed_placement.py` (@@ -606,7 +607,7), `wp8_live_process.py` (@@ -750,7 +751,7), `requirement_runtime.py` (@@ -489,6 +489,7) | `test_every_planner_consumer_reads_the_same_identity`, `test_placement_proposal_binds_the_descriptor_id_not_the_wire_alias` | `r1_cli_manifests.py:655` (P3 Luna manifest reads `vision.model_alias`) |
| D-V1: Canonical id `qwen35-2b` | Yes | `model_artifacts.py` (@@ -50,6 +50,9), `config.py` (@@ -898,7 +905,8), `vlm_selection.py` (@@ -22,23 +22,30) | `test_canonical_model_id_is_the_artifact_manifest_identity`, `test_stored_canonical_id_evidence_is_accepted_and_the_dotted_id_is_refused` | None |
| F2 (P2): Key renames | Yes | `scripts/wp9_gemini_diagnostic.py` (@@ -236,7, -426,7, -755,7), `scripts/wp13_qwen_live.py` (@@ -62,8), `configs/README.md` (@@ -89,7) | `test_wp9_diagnostic_script.py::test_profile_payload_enables_only_the_named_stages`, `test_wp13_qwen_live.py` (line 1968) | None |
| F3 (P2): Key ownership & loopback | Yes | `config.py` (@@ -5552,6 +5560,11, -6442,6 +6462,18, -6474,6 +6506,9) | `test_connection_cannot_share_a_key_with_another_listener`, `test_external_connections_join_the_loopback_destination_inventory` | None |
| F4 (P2): Deadline cross-val | Yes | `vlm_selection.py` (@@ -2083,17 +2084,50), `prompt_enhancement.py` (@@ -475,65 +399,222) | `test_enhancement_deadline_must_cover_every_call`, `test_the_window_covers_both_calls_and_reserves_cleanup` | None |
| F5 (P2): Provider match test | Yes | `config.py` (@@ -6133,6 +6146,13) | `test_vlm_selection_a2.py::test_requirement_planner_provider_must_match_the_planner_role` | None |
| Spec: Remove `roles.verifier` | Yes | `vlm_selection.py` (@@ -2034,23, -2070,17, -248,13), `config.py` (@@ -7280,6 +7349,17), `visual_composition.py` (@@ -732,17) | `test_role_selection_refuses_a_verifier_with_the_migration_message`, `test_verification_stage_passes_through_the_primary_connection` | None |
| R-187: Ledger verification call | Yes | `prompt_enhancement.py` (@@ -1188,57, -1632,50) | `test_vlm_rewrite_is_verified_by_one_ledger_call_inside_one_lease`, `test_semantic_drift_falls_back_to_the_plain_prompt` | None |
| R-188: Enhancement modes | Yes | `vlm_selection.py` (@@ -2083,17), `image_generation_client.py` (@@ -237,6 +238,32, -278,32), `prompt_enhancement.py` (@@ -1447,20) | `test_off_mode_never_calls_the_model_and_records_the_mode`, `test_a_request_cannot_change_the_mode_or_smuggle_a_prompt` | None |
| Gemini P3: WeeLLM gate | Yes | `config.py` (@@ -6858,6 +6893,39) | `test_enhancement_mode_requires_enhanced_prompt_in_the_qualification`, `test_generation_gate_refuses_changed_unreadable_or_unqualified_evidence` | None |
| P3: Notes & mutant fixes | Yes | `vlm_prompts.py` (@@ -126,6), `prompts/vlm/prompt-enhancer.md` (new), `requirement_runtime.py` (@@ -489,6), `vlm_selection.py` (deleted cache key) | `test_model_mismatch_response_carries_no_model_identity`, `test_enhancer_prompt_is_a_registered_template_with_provenance` | None |

## 3. Wiring
- **Production generation paths**: No production caller passes `original_ledger` or `generator_prompt_budget` (`image_generation_client.py:270-271, 969-970`).
- **Fail-closed behaviour**: When `mode == "vlm"` or `mode == "caller_supplied"` with `verify_caller_supplied: true`, missing `original_ledger` returns `enhanced_prompt=None` with reason `original_ledger_unavailable` (`prompt_enhancement.py:1466-1467`); missing `budget` returns `generator_token_budget_unavailable` (`:1472-1473`). The client generates the plain prompt (`image_generation_client.py:1020-1027`).
- **Unverified prompts**: Cannot reach generator. In `PromptEnhancer._calls` (`prompt_enhancement.py:1629-1647`), candidate is returned only if `candidate == original` (`preservation_proven`) or `ledger_mismatch` passes (`ledger_equivalence_verified`). All drifts, invalid JSON, or timeouts fall back to plain prompt.

## 4. Identity
- `qwen35-2b` is derived from single canonical artifact constant `APPROVED_QWEN_MODEL_ID` in `model_artifacts.py:1037` (imported by `config.py:778`, `qwen_service.py:1814`, `vlm_selection.py:2027`).
- Consumers (`reviewed_placement.py:607`, `wp8_live_process.py:753`, `requirement_runtime.py:489`) read descriptor id via `configured_planner_identity(resolved)[1]`.
- Wire alias (`vision.model_alias`) is transport-only (`qwen_client.py:1335-1343`, `test_vlm_selection.py:697-700`); never recorded as model identity in receipts or lineage.

## 5. Evidence & Hash Scopes
| Digest / Hash Scope | Diff File & Line | Changed Bound Input | Justified? |
|---|---|---|---|
| 9 profile digests in `EXPECTED_PROFILE_DIGESTS` | `test_auto_reference_off_golden.py:20-51` | All 9 configs modified in `a2-src.diff` (`model_id: qwen35-2b`, `roles.verifier` removed, `enhancement` mode/timeout) | Yes |
| `enhancer_prompt` template sha256 | `prompts/vlm/prompt-enhancer.md`, `vlm_prompts.py:2010` | New registered system prompt file `PROMPT_ENHANCER_V06` | Yes |
| Prompt & ledger SHA-256s in lineage | `prompt_enhancement.py:1424-1428, 1625, 1642` | `original_prompt`, candidate prompt, original ledger, and candidate extracted ledger | Yes |
| Gate fixture pins | `test_auto_reference_off_golden.py:53-54` | Unchanged (gate fixtures untouched) | Yes |

## 6. Other Defects in Changed Lines
None of severity P0–P2. No wrong result blocks identified in changed lines.
- Open P3 sibling (unchanged file): `src/image_correction/r1_cli_manifests.py:655` still reads `settings.require_vision().model_alias` instead of `configured_planner_identity(resolved)[1]`.

## 7. What Could Not Be Checked
1. Test execution / runtime pass rates (no commands run per review instructions).
2. Live GPU/model inference or external endpoint network traffic (no network or live environment access).
3. Underlying git worktree working directory state outside the provided diff files.

## PM triage (2026-10-09)
- PASS accepted as the static second review. Wiring answer (no production caller passes `original_ledger`; vlm and verified caller_supplied modes fall back to the plain prompt with `original_ledger_unavailable`) is fail-closed: recorded as residual P3 (configurable mode cannot yet enhance in production) pending the Sonnet review.
- P3 sibling `r1_cli_manifests.py:655` reads the wire alias: include in the next fix round or as a residual (R-191).
- Missed the Haiku-checker lead `prompt_enhancement.py:585` (`enhancer-role` fallback identity); the Sonnet review decides.
