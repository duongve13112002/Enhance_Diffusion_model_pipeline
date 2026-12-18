# Per-role VLM/LLM backends (decision 1011, tasks T1 and T2)

Plan: `.tmp/plan1011/PLAN.md` (approved as decision 1015). Requirements R-261, R-267. Status: T1 measured and T2 built with CPU tests only; no GPU, paid or live call. The planner-chain removal (T3), the executor change and the profile migration (T6) are not built yet.

User words (decision 1011): "cho chọn BE VLM/LLM khác chứ ko lấy từ n model combine lại nha ... cho phép trùng nha (có warmning khi chạy)"; "mỗi con có thể config riêng BE ý hoặc có thể xài 1 con á chứ ko phải All for one"; no automatic fallback.

## T1 baseline (measured before any change, `baseline_before.json`)

| Fact | Measured |
|---|---|
| Tracked YAML | 59 loadable runtime profiles, 16 refused standalone (host and evaluation fragments), 99 not runtime profiles |
| Overlays on `configs/dev.yaml` | 39 load, 27 refuse alone; 8 pinned compositions |
| Planner chains | 18 profiles `[local_vlm]`, 2 `[local_vlm, claude_escalation]`, 1 `[local_vlm, gemini]`, 38 without a planner; compositions all `[local_vlm]`; overlays 32 local, 6 claude, 1 local plus claude_escalation |
| `runtime_config_sha256` consumers | 39 places in 11 modules: cli, correction_http_client, correction_review_operator, generation_run, method_comparison, reviewed_authorizations, reviewed_placement, vlm_selection, wp8_evaluation, wp8_live, wp8_live_process; 53 test files mention it; `config_sha256` is also stored by about 46 modules (job tables) |
| Digest after T2 | all 59 profiles and 39 overlays-on-dev equal the baseline digest: both new blocks are `exclude_if None`, so an absent block keeps every digest and every pin |

## Roles

17 roles, each bound to exactly one backend by name (`model_memory` and `count` take a list of distinct backends, one per confirmer or agreement member): `edit_planner`, `audit`, `edit_verifier`, `generation_verifier`, `reference_verifier`, `identity_judge`, `count`, `merged_vlm`, `prompt_enhancement`, `concept_select`, `reference_judge`, `reviewed_second_reader`, `image_reader`, `model_text_reader`, `mark_inventory`, `sam_concept`, `model_memory`.

Deviation from the plan: its single `language_reader` role is three roles, because the `haiku-lmf691` overlay mixes a Claude second reader with a local image reader.

| Role | Images per call (min) | Cloud grant it needs | Attests |
|---|---|---|---|
| edit_planner, audit | 1 (planner 0 without source image) | claude `planner`/`audit`; gemini stage of the same name | no |
| edit_verifier | 2 | claude `verification`; gemini `edit_verifier` | yes (listing, 537) |
| generation_verifier | 1 | claude `verification`; gemini: none | yes |
| reference_verifier, identity_judge | 1 | claude/gemini `reference_verify` | yes |
| count | 1 | claude `count`; gemini `count` | agreement only |
| merged_vlm, mark_inventory | 1 (merged 0 without edits) | claude `merged_vlm_primary`; mark_inventory: none | no |
| prompt_enhancement, concept_select, sam_concept | 0 | claude `*_primary` / `sam_concept` | no |
| readers (3), reference_judge, model_memory | 1 | claude `reader`; reference_judge and mark_inventory: local only | no |

Family, budget and attestation checks keep their strictness: the family decides the ledger window and the grant, `verification.attesting_providers` lists families (a backend name never attests), and a backend never opens a budget.

## T2 behaviour

- `vlm_backends`: named definitions (`provider`, `model_id`, `connection` required for local and null for cloud, `capabilities.image_input|structured_output|max_images`). `vlm_role_backends`: one name per used role, no default, no fallback key. Both blocks or neither.
- Compile: the binding fills legacy leaves the profile omitted and is checked for agreement with leaves it wrote; it never overrides one (`vlm_backend_binding_mismatch`).
- Sharing is allowed. `load_runtime_settings` logs one WARNING per process and group (`vlm_backend_shared: backend "<name>" (<provider>/<model_id>) serves roles ...`); `RuntimeSettings.vlm_backend_sharing()` returns the same groups as JSON for a job record.
- Refusal codes: `vlm_backend_unknown`, `vlm_role_backend_missing`, `vlm_role_backend_unknown_role`, `vlm_backend_capability_missing`, `vlm_backend_capability_overdeclared`, `vlm_backend_family_mismatch`, `vlm_backend_budget_missing`, `vlm_backend_attest_unlisted`, `vlm_backend_fallback_refused`, `vlm_backend_duplicate_in_agreement`, `vlm_backend_local_topology`, `vlm_backend_binding_mismatch`, `vlm_backend_blocks_must_pair`.
- Fallback switches (planner chain beyond one member, escalation, Gemini fallback, merged escalation) refuse the profile only once it adopts the blocks; 5 tracked compositions do (r3-gen-8gb, r3-gen-8gb-correction, r1-gemini-planner-e2e, two Claude escalation overlays) and need T3/T6.

## Limits (not done)

Job-record embedding of the sharing list (needs a job-table schema change), the no-fallback executor behaviour (T3), `vlm_backend_legacy_shape` and the pinned-window translator (T6). `min_structured` is `prompt_only` for every role (`ROLE_MIN_STRUCTURED`), so no role refuses a weaker backend yet; the ordering is unit-tested through a patched table. Identity of the local model is not checked for `reference_judge` (unresolvable in the existing settings). Live behaviour of a split-backend profile is unmeasured.

## Deferred to T3-T5

- A local backend's `max_images` is not checked against the vision adapter (`image_limit_per_prompt`); T3 adds the over-declaration check.
- `ROLE_MIN_STRUCTURED` is inert (`prompt_only` everywhere); T3 sets real minimums per role.
- Roles outside the per-role binding: post-edit placement verifiers (`automatic_add.post_edit_verification.verifiers`), the count source counter (`relative_count.source_counter`) and the diagnostic arm still use the legacy validators; bind them in T3-T5.
- `vlm_backends` is on `EXTRA_TOOL_MODULES` (`tests/support/config_effect_allowlist.py`) because its reads are validation-only; drop that entry when T3 makes the binding the runtime source.

Tests: `tests/unit/test_vlm_backends.py` (unit and Hypothesis properties of the binding invariant and the closed role-key set); `tests/support/vlm_backend_profiles.py` derives the blocks from a legacy profile and seeds T6.
