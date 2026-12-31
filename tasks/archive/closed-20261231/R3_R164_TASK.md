> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SMALL-R164: dev edit order FLUX.2 first

## Task brief

- **Task name:** R3-GEN-SMALL-R164
- **Responsible role:** Developer
- **Task difficulty and assigned model:** medium; Claude Code CLI, Sonnet 5.5
- **Reasoning effort and reason:** medium; many test files, no runtime logic change
- **Preloaded skills:** config-audit, handoff-report
- **Objective:** R-164, decision 202e ("FLUX.2 Klein trên 8 GB"): dev tries FLUX.2 Klein first; fix tests that assumed Qwen first.
- **Current status:** done, awaiting PM review and commit
- **What was already done:** none before this task (base `63b8040`)
- **Scope and affected files:** `configs/dev.yaml`; tests listed below
- **Acceptance criteria:** zero new failures in the two-pass comparison; ruff clean; 3-5 mutants
- **What must not be repeated:** the two full passes (about 28 min each)

### Research required before code

None: no external API or algorithm; a project-owned profile order and its tests.

### Configuration impact

`correction.candidate_policy.ordered_service_ids` in `configs/dev.yaml` only, validated by the existing `CorrectionCandidatePolicySettings` schema. Tests: profile test (FLUX first) and override test (Qwen first loads, duplicate refused).

## Completion report

- **Work completed:** dev order set to `[flux2-klein-images-edit, qwen-image-images-edit, sdxl-images-edit]` with an R-164 comment. 15 failing tests fixed in 6 modules (class below), one new test in `tests/unit/test_config.py`.
- **Result and evidence:**
  - Scope: 131 modules matching `config_factories|dev\.yaml` (the brief's `dev.yaml` filter missed `tests/config_factories.py` users), `-n 2`, `ANTHROPIC_*` unset, unit.
  - Pass 1, unchanged tree: 99 failed, 1 error, 10022 passed (pre-existing on this host, list in `.tmp/r164/base-fail.txt`; not fixed).
  - Pass 2, with only the config change: 15 new failures (`delta.txt`).
  - Pass 3, final: 99 failed, 1 error, 10023 passed; failure set identical to pass 1 (`comm` shows 0 new, 0 fixed). After pass 3 I edited only `test_qwen21_routes.py` (deadline-floor test); the 3 touched modules were rerun and pass.
  - `ruff format --check`: "7 files already formatted"; `ruff check`: "All checks passed!" (the 7 changed test files; the final qwen21 edit rechecked separately: same output).
- **Important changes and reasons:**
  - Dev-behaviour expectations updated: `test_qwen21_routes::test_dev_profile_defines_flux_first_then_qwen_in_the_production_order` (renamed), `test_dev_three_route_deadline_floor_boundaries` (asserts the FLUX-first order; floors do not depend on order, proven by mutant 4), `test_editor_route_profiles` (`_EXPECTED_ORDER` and `test_dev_profile_orders_flux_first_with_mixed_preservation`, renamed), `test_config_r1_edges::test_edit_round_budget_must_cover_every_explicit_editor_candidate`, `test_private_flux_evaluation` (two tests), `test_native_only_routes::test_dev_chain_mixes_strategies_in_the_configured_order`.
  - Qwen-first fixture class: `test_native_only_routes` operator and capability tests (`test_route_capability_carries_the_advertised_pixel_exact_fact`, `test_operator_authorizes_only_the_first_eligible_route`, `test_operator_route_window_for_a_placement_child_is_the_first_route_only`) now use a new `_qwen_first_resolved()` that sets the order explicitly; no dependency on dev order.
  - Pin recomputed with `runtime_config_sha256`: `configs/dev.yaml` in `test_auto_reference_off_golden.py`, `1fec157d...c00c0` to `9d544b1b84bb87a5d137b6822435377e5911e77a0f3f26e5c5673cb992039e32`. No other pin changed. The PM patch's pin (`9d86463c...`) belongs to an older base and was not used.
  - No assertion weakened, no test skipped.
- **Problems, risks and remaining work:** 99 failures plus 1 error pre-exist on this host (e.g. `test_sam3_parity`, `test_weellm_runtime_pin`, `test_wp12_service_boundary`); unrelated, not fixed. The PM's earlier ~25 (sprint4 `sam3-serve`, legacy `qwen_provider`) no longer fail on this base. Tests outside the 131 modules were not run (`not_run`; they do not load dev or the factories). Docs (README, implementation-notes) not updated: left to the PM at integration.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| None needed | n/a | n/a | n/a | n/a |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Dev candidate route order | `correction.candidate_policy.ordered_service_ids` | existing `CorrectionCandidatePolicySettings` (known routes, unique, round budget, technical verification per route) | `configs/dev.yaml` (FLUX, Qwen, SDXL); other profiles unchanged | `test_config.py::test_dev_route_order_is_flux_first_and_a_qwen_first_override_loads` (Qwen-first loads, duplicate id refused); `test_editor_route_profiles.py::test_profile_orders_its_intended_routes_and_backends` | configurable |
| Test literals (route IDs, pin, floors 1400/4440) | n/a | n/a | n/a | n/a | test-only |

Mutants (copied tree `.tmp/r164/mut`, focused tests only): 1 revert dev order, killed (4 failures); 2 revert digest pin, killed; 3 `_qwen_first_resolved` without pin, killed (3 failures); 4 drop the floor test's order pin, survived as an equivalent mutant (floors are order-independent), then the test was changed to assert the dev order and mutant 4b (dev reverted to Qwen-first) is killed (4 failures); 5 wrong first-route assertion in the override test, killed.

## Handoff

- **Current status:** TESTING done; ready for REVIEWING.
- **What was already done:** all items above; changed files: `configs/dev.yaml`, `tests/unit/{test_auto_reference_off_golden,test_config,test_config_r1_edges,test_editor_route_profiles,test_native_only_routes,test_private_flux_evaluation,test_qwen21_routes}.py`, this file.
- **What the next agent must do:** PM reviews, commits, updates docs and notes; recompute any other digest consumer if a later dev change lands.
- **What must not be repeated:** the full comparison passes; the PM patch pin is stale.
