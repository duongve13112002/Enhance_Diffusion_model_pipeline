> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-FIX3 attempt 1 (sonnet-intfix3, Claude Sonnet 5.5, medium)

Current status: three tests fixed (tests and one example profile only); changes unstaged for the PM.
No product defect found; no validator order touched; no evidence-scoped source touched.

## Root causes
| Test | Introduced by | Cause | Class |
|---|---|---|---|
| `test_r3_gen_8gb_profile::...differs_from_dev_only_in_the_documented_fields` | `ab9b596d` GEN-CORRECT a1 (`generation_pipeline.correction` added to `configs/dev.yaml` only) | example profile not mirrored | profile gap |
| `test_image_generation::test_active_managed_generation_refuses_safetensors...` | INT-PREEXIST (`validate_generation_listener(self, info)`, config.py:2208) | test called validator with no args | test defect |
| `test_wp12_service_profiles::test_standalone_profile_must_own_its_role[vlm...]` | `3f507a51` R3-VLM-SELECT a1 (`descriptor_connection_identity_mismatch`, vlm_selection.py:181; runs in `require_configured_qwen_profile` before `validate_standalone_roles`) | test swaps only `vision`, leaving `vlm` descriptors that no longer match; the earlier check is an intended fail-closed cross-check | test defect |

## Changes
- `configs/evaluation/r3-gen-8gb.example.yaml`: `generation_pipeline.correction` block copied from dev (comment + 8 keys, mode `"off"`).
- `tests/unit/test_image_generation.py`: validator called with a labelled `SimpleNamespace(context=None)` info double.
- `tests/unit/test_wp12_service_profiles.py`: vlm row now asserts `descriptor_connection_identity_mismatch`; new test swaps both `vision` and `vlm` from the external-qwen donor and pins "managed gateway".

## Sweeps
- Profiles with `generation_pipeline`: dev (has block), r3-gen-8gb (fixed), external-sglang-qwen-image-2-1, linux-h200, qwen-image-2-1, overlays/gemini-generator carry no `correction`. The field is optional (`GenerationPipelineSettings.correction: ... | None`, absent means off) and no test pins them to dev, so they are unchanged; adding it there is outside the brief.
- Direct calls of `info`-taking validators under `tests/`: only the one fixed (grep of every such validator name).

## Checks
| Check | Result |
|---|---|
| pytest: test_r3_gen_8gb_profile, test_image_generation, test_wp12_service_profiles, test_auto_reference_off_golden | 219 passed |
| `ruff format --check` (2 changed test files) | "2 files already formatted" |
| `ruff check` (same) | All checks passed |
| golden digests | unchanged (golden test passes); no recompute needed |
| mypy, full suite | not_run (tests/config only; PM runs at integration) |

## Mutants (copied tree)
- M1 example `max_edit_rounds` 1->2: killed by the profile-diff test.
- M2 disable the managed-gateway check (config.py): killed by the new test.
- M3 drop the `runtime` clause in the vlm_selection mismatch check: survived; other clauses also differ for this donor, so it is equivalent for these tests.

## Configuration audit
| Config path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| generation_pipeline.correction.mode | `GenerationCorrectionSettings` (off\|after_generation) | r3-gen-8gb example, `"off"` | profile-diff test (M1) | configurable |
| .correct_when `not_passed`, .timeout_seconds 3600, .provider_profile_id null, .preservation_mode `semantic`, .max_edit_rounds 1, .max_reference_images 4, .max_extra_vlm_calls 1 | same model | same, equal to dev | existing GEN-CORRECT config tests; profile-diff test pins parity | configurable |

## Labels
- Current status: done, awaiting review.
- What was already done: above.
- What the next agent must do: PM stages and commits; mypy and CI at integration.
- What must not be repeated: no validator reorder; no broader profile sync.
