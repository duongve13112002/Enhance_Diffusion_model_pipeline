> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VERIFIER-SELECT attempt 1 (task file and handoff)

Requirements: R-077 (196 independence), R-191 (214 canonical Qwen id), decisions 190b/191 (Reading A), 198 (switch criterion). Worktree `.tmp/worktrees/r3-verifier-select`, branch `r3-verifier-select-20261009` from r3-integration `958cde2`. Not committed; the PM commits.

## Task brief

- **Task name:** R3-VERIFIER-SELECT a1.
- **Responsible role:** Developer (high-risk: model identity, evidence binding, cloud policy).
- **Assigned model:** Claude Code, `sonnet-implementer-high` (Sonnet 5.5). Effort as set by the agent definition; not changed by me.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** the visual verifier is exactly the provider named in committed configuration (`verification.provider_id`), with no implicit selection, no inheritance from `vision.*` or `claude.*`, no runtime cross-provider fallback; plus the pure decision-198 switch report.
- **Allowlist invariant (stated in code at `VerificationSettings` and `RuntimeSettings.validate_verification_selection`):** a profile loads only if provider, model, cloud policy and Claude role agree; the factory dispatches on `provider_id` alone and refuses any other value.
- **Scope and affected files:** see "Changed files".
- **Constraints:** no `.secrets`, no network, no GPU, slot limiter for every test command, no commit, PM-owned files untouched.
- **What must not be repeated:** see Handoff.

### Research required before code

Answered in `Research evidence` below (done before the first code change).

### Configuration impact

New required keys `verification.provider_id`, `model_id`, `protocol`, `timeout_seconds` (schema `VerificationSettings` in `src/image_correction/config.py`; profiles: all 39 `configs/**/*.yaml` runtime profiles). `vision.verification_protocol` is removed (moved to `verification.protocol`; the old key is refused with a message). `VisualVerifierSettings.verifier_provider_id` and `timeout_seconds` lose their source defaults. The Claude runtime revision is no longer a literal in the factory. Detail in `Configuration audit`.

## Completion report

### Work completed

1. `VerificationSettings`: required `provider_id` (`qwen` | `claude-api`), `model_id` (pattern `^[a-z0-9][a-z0-9.-]{2,63}$`), `protocol`, `timeout_seconds` (strict float in (0, 3600], finite), existing `independence_scope`. No defaults.
2. Load-time cross-check `RuntimeSettings.validate_verification_selection` (after `validate_claude_boundary`):
   - `qwen`: `model_id == qwen35-2b` (`APPROVED_QWEN_MODEL_ID`, same source VLM-SELECT uses) and `claude.roles.verification.enabled` must be false.
   - `claude-api`: `policy.allow_cloud`, `claude.enabled`, `claude.roles.verification.enabled`, `model_id == claude.model_id`, and `timeout_seconds >= claude.request_timeout_seconds` (the outer deadline may not cut the client's own deadline short; my addition, see Open questions).
3. Factory `visual_pipeline_verifier_from_settings` dispatches on `verification.provider_id` only. New shared builder `visual_verifier_settings_from_runtime(settings, *, protocol=None)` (in `visual_composition.py`, already in every hash scope) builds `VisualVerifierSettings` from `verification.*`; the Claude branch never reads `vision` and takes budgets from `claude.*`; the Qwen branch reads only the three byte budgets from `vision`. No cross-provider fallback; an unknown provider raises `verification provider is not allowlisted`.
4. Claude runtime revision: `claude_runtime.verified_claude_runtime_revision()` returns `CLAUDE_RUNTIME_REVISION` only when `importlib.metadata.version("anthropic") == CLAUDE_SDK_VERSION`, else `ClaudeSetupError`. `VisualVerifierSettings.validate_provider_revision` allows the revision exactly for `claude-api`.
5. Provenance: `VisualVerifierSettings.verifier_provider_id` and `timeout_seconds` have no default; model id comes from `verification.model_id`. `VerificationProvenance` and the gate are unchanged and still record relation, scope, `is_independent`, `is_trusted` (covered by existing `test_configured_independence_table`).
6. Qwen verification stage (`qwen_client.qwen_client_config_from_settings`): deadline from `verification.timeout_seconds`; the wire alias `vision.model_alias` stays as transport detail (comment added). Reviewed replay (`r1_cli_manifests._replay_verifier`) now uses the shared builder with `protocol="full_payload_v06"` (closes the VLM-SELECT P3 that read the wire alias as identity). `openai_images_correction_route` derives `cloud_verifier` from the selection. `b3_cluster_smoke.server_lease_budgets` adds `verification.timeout_seconds` to the VLM caller deadlines when the verifier is Qwen.
7. `src/image_correction/verifier_switch.py` (new, pure): `SwitchCriterion`, `DECISION_198`, `VerifierMeasurementRecord`, `clopper_pearson_upper`, `switch_report`, `SwitchReport`. No ledger, no config access.
8. All 39 profiles declare the block; `configs/claude-vlm.example.yaml` documents the switch edit in a comment.
9. Tracked tests: `tests/unit/test_verifier_select.py` (127 tests: 44-row premortem table, per-key override tests, Hypothesis property over the cross-check against an independent oracle, factory/builder/dispatch, no-fallback, revision, stage deadline, replay, switch report incl. Hypothesis property on the exact binomial tail) and a b3 lease test. 12 existing test files moved to a test-owned `verification_settings()` factory; 9 golden profile digests recomputed.

### Result and evidence

See `Checks` below. Summary of behaviour: a Claude-selected profile loads only with cloud policy, Claude enabled, the verification role and the matching model; a Qwen-selected profile refuses an enabled Claude verification role. Moving to Haiku is a committed edit of `verification.*` (instructions in `configs/claude-vlm.example.yaml`).

### Problems, risks and remaining work

- `test_vlm_diagnostic_config.py::test_enabled_block_requires_the_vision_profile` fails with `policy.preservation_mode is required explicitly` on the unmodified baseline too (pre-existing, not caused by this change).
- `test_weellm_runtime_pin.py` (several tests) fails on the unmodified baseline copy too (CPU environment / pinned build; pre-existing).
- Docs: only statements that would now be false were corrected (`configs/README.md`, `prompts/README.md`, `README.md`, N026, N067). The full documentation pass (implementation-notes entry, LESSONS_LEARNED, configs README switch section, DECISIONS) is left to the accepted attempt per CLAUDE.md s13; `implementation-notes.md:594` and `tasks/R1_*` keep the historical key name.
- Profiles without `vision` (18 service profiles) carry the same four values although the verifier is not composed there; they are inert but required (no source default).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What is the switch rule and what is a "switch"? | `.tmp/pm-input/DECISIONS_INDEX-main.md` decisions 190b, 191, 196, 198 (2026-10-08/09) | raw | Qwen self-check first; switch to Haiku if the one-sided 95% Clopper-Pearson upper bound of the false-pass rate is > 5% (k=0 needs n>=59); a switch is a committed configuration change, never a runtime fallback; scopes trust_all/model/provider; relation always recorded | documented |
| Canonical Qwen id and ownership of provenance fields | decisions 213, 214; `model_artifacts.APPROVED_QWEN_MODEL_ID` (= `qwen35-2b`); `verification_contracts.py` `_PROVIDER_LINEAGES`, `verification_relation`, `VerificationProvenance` | raw | `qwen35-2b` is the identity; wire alias is separate; provenance already records relation/scope/independence/trust | source-verified |
| Spec, delta and premortem inputs | `.tmp/pm-input/verifier-select-spec-*.md`, `verifier-spec-delta-*.md` (PM triage overrides), `verifier-select-premortem-*.md`, `verifier-vlm-overlap-*.md` | raw | no source defaults; stale premortem names corrected (`qwen35-2b`, `verification.*`); VLM-SELECT already moved roles | documented |
| What did earlier Claude fix rounds fix (must stay fixed)? | `tasks/R3_CLAUDE_PROVIDER_*REVIEW*.md`, `claude_visual_transport.py`, `claude_settings.py` | raw | scope honoured (F-01), trust derivation and cloud gating (C-F1/C-F2); transport checks `call.model_id == client.settings.model_id` and `allow_cloud` | source-verified |
| Is the pinned runtime revision derivable from the installed SDK? | `claude_settings.py` (`CLAUDE_SDK_VERSION="1.12.1"`, `CLAUDE_RUNTIME_REVISION="anthropic-1.12.1"`); Python 3.12 `importlib.metadata.version`; `.venv` anthropic distribution | raw + experiment | installed version equals the pin (test `test_verified_revision_returns_the_pin_for_the_installed_sdk`); mismatch and missing package map to `ClaudeSetupError` (two tests, mutant M07/M09 killed) | experiment |
| Pydantic strictness of the new fields | pydantic 2.13 (`StrictFloat`, `Literal`, `extra=forbid` in `FrozenConfigModel`); tests | experiment | bool/str/NaN/inf/0/negative/over-bound refused; unknown provider spellings refused; padded `model_id` is whitespace-normalised by the shared model config to the canonical value (test `test_model_id_padding_is_normalized...`) | experiment |
| Clopper-Pearson one-sided upper bound | Clopper & Pearson 1934 (exact binomial); closed form for k=0: `1 - alpha^(1/n)`; no scipy dependency in `requirements.txt` | summary | bisection on the exact binomial CDF; tests check k=0 against the closed form (n=50 -> 5.81%, n=58 -> 5.03%, n=59 -> 4.95%) and a Hypothesis property that the CDF at the bound equals alpha | experiment |

### Configuration audit

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Verifier provider | `verification.provider_id` | `Literal["qwen","claude-api"]`, required, cross-checked at load | all 39 profiles `qwen`; `claude-vlm.example.yaml` comment shows the `claude-api` edit | `test_claude_api_selection_loads_when_everything_agrees`; premortem rows `provider_*` (8 refusals); Hypothesis `test_property_no_accepted_profile_selects_a_disagreeing_provider` | protocol-bound (allowlist) |
| Verifier model identity | `verification.model_id` | pattern, required; `qwen` needs `qwen35-2b`; `claude-api` needs `claude.model_id` | all profiles `qwen35-2b` | rows `claude_with_qwen_model`, `qwen_with_claude_model`, `qwen_with_stale_spelling`, `*_zero_width`, `empty_model_id`, `non_string_model_id`, `claude_with_other_claude_model`; `omit_model_id` (no inheritance) | `qwen35-2b`: artifact-bound (`APPROVED_QWEN_MODEL_ID`); value: configurable |
| Verifier protocol | `verification.protocol` | `Literal["observation_first_v1","full_payload_v06"]`, required; old `vision.verification_protocol` refused | all profiles `observation_first_v1` (copied from the 21 vision profiles, none differed) | `test_protocol_and_scope_overrides_are_read_from_verification` (both values), `protocol_*` rows, `legacy_vision_protocol` row, `test_builder_protocol_argument_binds_replay_without_changing_provider` | configurable; reviewed replay `full_payload_v06` is artifact-bound (V06 prompt hash) |
| Verifier call deadline | `verification.timeout_seconds` | strict float, finite, `0 < t <= 3600`; `claude-api`: `>= claude.request_timeout_seconds` | all profiles `120.0` (equals every former `vision.request_timeout_seconds`) | `test_timeout_override_reaches_the_verifier_settings` (0.5/45.5/3600), 7 `timeout_*` rows, `claude_api_timeout_below_client`, `test_claude_api_timeout_equal_to_client_deadline_is_accepted`, `test_qwen_stage_config_takes_only_the_verifier_deadline_from_verification`, `test_b3_vlm_deadline_follows_verification_timeout_only_for_the_qwen_verifier` | configurable; `3600.0` bound is protocol-bound |
| Independence scope | `verification.independence_scope` (unchanged) | `Literal`, required | `trust_all` | existing scope tests plus `test_reviewed_replay_verifier_uses_verification_selection...` (provider scope reaches settings) | configurable |
| Verifier budgets (bytes, images) | `claude.max_*` for `claude-api`; `vision.max_*` bytes for `qwen` (unchanged settings, new read path) | existing validators | existing | `test_claude_builder_never_touches_vision...` (`max_prompt_bytes`, `max_images`), `test_qwen_builder_reads_only_budgets_from_vision` | configurable |
| Claude runtime revision | none (derived) | installed `anthropic` version must equal `CLAUDE_SDK_VERSION` | n/a | `test_verified_revision_refuses_a_missing_or_mismatched_sdk`, `test_claude_builder_refuses_when_the_installed_sdk_is_not_the_pinned_one`, revision-binding table | artifact-bound (`CLAUDE_RUNTIME_REVISION`, `CLAUDE_SDK_VERSION`; the factory literal is removed) |
| `VisualVerifierSettings.verifier_provider_id`, `.timeout_seconds` | constructor | now required | n/a | `test_verifier_settings_have_no_source_default_for_selection` | configurable (no default) |
| Switch criterion | `SwitchCriterion(confidence, max_upper_bound)` argument of `switch_report` | finite floats in (0,1) | `DECISION_198` = 0.95 / 0.05 | `test_non_default_criterion_changes_the_threshold`, `test_criterion_refuses_invalid_values` | `DECISION_198` values: protocol-bound (user decision 198); bisection count 200: protocol-bound numeric |
| Remaining literals in the changed path | `"qwen"`, `"claude-api"` branch names; `"full_payload_v06"` in `_replay_verifier`; `"verification"` stage name | n/a | n/a | covered by the dispatch and replay tests | protocol-bound / artifact-bound as above; no `defect` |

## Checks

All pytest commands ran through the slot limiter with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`, TEMP/TMP/basetemp under `.tmp/verifier-a1/`, `-n 2`. `ANTHROPIC_*` variables are removed by my runner because `claude_client.refuse_sdk_environment` refuses them.

### Tests (all through the slot limiter; counts are from the final bytes unless noted)

| Scope | Result |
|---|---|
| `tests/unit/test_verifier_select.py` (new) | 127 passed (44 premortem rows, 2 Hypothesis properties, switch report, factory, revision, stage deadline, replay) |
| `test_b3_cluster_smoke.py`, `test_b3_best_effort.py` (new lease test included) | 412 passed, 2 skipped (POSIX-only probes) |
| Batch A: `test_auto_reference_config`, `test_claude_client`, `test_claude_config`, `test_claude_fix_round`, `test_claude_roles`, `test_config`, `test_editor_route_profiles`, `test_images_edit_mock_isolation`, `test_knowledge_auto_bundle_inputs`, `test_missing_object_placement`, `test_observation_verify`, `test_r3_precision_fix1`, `test_visual_composition` | 4425 passed, 1 skipped (symlinks unavailable) |
| Batch B: `test_vlm_diagnostic`, `_config`, `test_vlm_runtime`, `test_weellm_runtime_pin`, `test_wp12_a2_profiles`, `test_wp9_diagnostic_script`, `test_wp12_vlm`, `test_dino_service`, `test_requirement_runtime`, `test_evidence_hash_scopes`, `test_r1_cli_manifests`, `test_qwen_service`, `test_qwen_smoke`, `test_visual_verifier`, `test_sam3_service` | 884 passed, 22 skipped, 8 failed; the 8 (7 in `test_weellm_runtime_pin`, 1 in `test_vlm_diagnostic_config::test_enabled_block_requires_the_vision_profile`) fail identically on a pristine `git archive HEAD` tree (same 8 ids) |
| Every other test module that loads a profile or validates `RuntimeSettings` (133 files, each run as its own bounded job; excludes the three known hanging files) | 116 files pass; 17 files had failures. `test_auto_reference_a9` failed only on the stale pinned digests and passes after the golden recomputation (46 passed). The other 16 files fail with the same test ids on a pristine `git archive HEAD` tree: 123 failing ids with the change, 124 on HEAD, none new (environment: Windows junction/link and listener-evidence tests, missing `.venv` in a worktree for `doctor`) |
| Golden digests | `test_auto_reference_off_golden.py` 11 passed after recomputing the nine pins |
| `ruff format --check` (33 changed or new Python files) | `33 files already formatted` |
| `ruff check` (same files) | `All checks passed!` |
| `mypy` (project config, 9 changed `src` files) | `Success: no issues found in 9 source files` |
| Line endings | no CR in any changed or new file |

### Targeted mutants (copied allowlist tree `.tmp/verifier-a1/mut`, never in place; focused tests, `-n 2`, `-x`)

14 mutants of the changed lines: 12 killed, 2 survived as equivalent.

| Mutant | Result |
|---|---|
| M01 qwen model check inverted | killed |
| M02 qwen allows an enabled Claude verification role | killed |
| M03 claude-api model need not equal `claude.model_id` | killed |
| M04 deadline check `<` to `<=` | killed |
| M05 claude builder uses the client deadline | killed |
| M06 qwen builder takes identity from the vision wire alias | killed |
| M07 claude revision is a literal | killed |
| M08 factory guard for unknown provider removed | survived, equivalent: the shared builder raises the same `not allowlisted` error first (the guard is defence in depth) |
| M09 SDK version mismatch accepted | killed |
| M10 verification stage deadline from `vision.request_timeout_seconds` | killed |
| M11 `scored > 0` guard removed from the verdict | survived, equivalent: zero scored passes gives bound 1.0, which exceeds every criterion in (0, 1) |
| M12 false pass counts usable labels | killed |
| M13 b3 lease deadline ignores the Qwen verifier timeout | killed |
| M14 route ignores the claude-api selection | killed |

The unmutated copy passed its focused tests first (baseline), and M13/M14 targets were re-run unmutated to prove the kill was an assertion, not a collection error. Hypothesis ran under the default derandomized `ci` profile only; the `explore` profile is `not_run`.

### Changed digests and hash scopes (requalification list)

- Profile digests (`runtime_config_sha256(load_runtime_settings(profile, ROOT))`): 38 of 39 profiles change (the 39th, `external-sglang-qwen-image-2-1.example.yaml`, fails to load before and after with the same message). Old and new full digests were computed with the pre-change `git` tree and the worktree and are reproducible by the test procedure; the nine pins in `tests/unit/test_auto_reference_off_golden.py` are replaced. Reason for every change: the `verification` block gained four keys and `vision.verification_protocol` was removed. `external-sglang-qwen-image-2-1.example.yaml` also carries the new block, but its load failure is pre-existing (see `test_the_pre_existing_sglang_profile_failure_is_unchanged`).
- Gate fixture BASE constants (`BASE_EDIT_BUNDLE`, `BASE_EDIT_OUTCOME`, `BASE_NO_OP_OUTCOME`): unchanged and still pass.
- Evidence hash scopes containing changed files (changed files in parentheses): `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_qualification.IMPLEMENTATION_FILES` and `MICRO_BATCH_IMPLEMENTATION_FILES`, `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES` and `CAPACITY_ONE_IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `CAPACITY_ONE_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (all: `claude_runtime.py`, `config.py`, `openai_images_correction_route.py`, `qwen_client.py`, `r1_cli_manifests.py`, `visual_composition.py`, `visual_verifier.py`); `embedding_live_smoke._IMPLEMENTATION_FILES` (`config.py`); `scripts/wp10_vlm_live_requalification.IMPLEMENTATION_SOURCES` (`config.py`, `qwen_client.py`, `visual_composition.py`); `scripts/wp9_gemini_diagnostic.IMPLEMENTATION_SOURCES` (`config.py`, `qwen_client.py`, checked by text, not by import). Any recorded live evidence bound to these scopes is stale after this change and needs requalification before it is cited; none was re-run here. `verifier_switch.py` and `b3_cluster_smoke.py` are in no scope (`test_evidence_hash_scopes.py` passes without edits to the scope lists).

Cited reports kept (small): `.tmp/verifier-a1/reports/` (`digests-old.json`, `digests-new.json` with the full digests per profile, `mutants-report.txt`, `perfile-report.txt`). Everything else under `.tmp/verifier-a1/` was removed.

### not_run

- Live Claude or Qwen verification, any cloud call, GPU work, requalification of the scoped live evidence (no credentials, no hardware, no network by contract).
- Hypothesis `explore` profile.
- Full suite (prohibited for worktrees); the three known hanging files (`test_a3_synthesized_placement.py`, `test_auto_reference_authority.py`, `test_auto_reference_use_guard.py`).
- Wiring `switch_report` to the R3-AUTO-MODE false-pass fields (separate branch; only the input type is defined).
- The full docs pass (see Problems).

### Open questions for the PM

1. The `claude-api` load check `verification.timeout_seconds >= claude.request_timeout_seconds` is my addition (an outer deadline shorter than the client's would cut the call short and hide the client's own error). Confirm or drop.
2. `VisualVerifierSettings` still has source defaults for `max_prompt_bytes` (294912) and `max_images` (66) and, on the Qwen branch, `max_response_bytes` is read from `vision` but prompt/image-count budgets are not configurable. Unchanged by this task (protocol caps of the V06 manifest); say if they should become `verification.*` keys.
3. The 18 `configs/services/*` profiles without `vision` still carry the four values (required, inert there). Alternative: make the block optional per service profile; I kept it required to match the existing `independence_scope` rule.
4. `model_id` surrounding whitespace is normalised by the shared model config (not refused). I kept the project-wide behaviour.

## Handoff

- **Current status:** implementation, tests, formatting, mutants and this file complete for attempt 1; nothing committed; scratch removed except what is listed.
- **What was already done:** see Work completed.
- **What the next agent must do:** review per CLAUDE.md s13 (two reviewers, high-risk); requalify the hash scopes listed above before any live evidence is claimed; accepted attempt updates `implementation-notes.md`, `configs/README.md` switch section and LESSONS_LEARNED once; connect `switch_report` to the R3-AUTO-MODE false-pass fields when that branch merges.
- **What must not be repeated:** do not re-add `vision.verification_protocol` or a default for any `verification.*` key; do not select the verifier from `claude.*` flags; do not run the three known hanging files (`test_a3_synthesized_placement.py`, `test_auto_reference_authority.py`, `test_auto_reference_use_guard.py`) or whole-tree copies for mutants.

## Attempt 2 (P3 fixes and acceptance docs; Claude Sonnet 5.5, `sonnet-implementer-medium`, effort as set by the agent definition)

Brief: `.tmp/codex-prompts/r3-verifier-select-a2-sonnet.md`. Not committed. Configuration impact: `verification.timeout_seconds` gains a Qwen-only cross-field rule (below); no new keys; profile digests unchanged (all 38 loadable profiles re-hashed against the a1 digests: 38 same, 0 changed; `external-sglang-qwen-image-2-1.example.yaml` still fails to load identically), so the golden pins stay.

### PM decision pending user review (Q-A)

False-pass denominator: the verdict keeps n = automatic passes (conservative, as a1). The report now also carries the rate per prompt with its bound: for 60 prompts and 40 automatic passes with no false pass, 7.2% per pass (switch) versus 4.87% per prompt. The verdict rule is unchanged. The user decides whether decision 202b means per prompt.

### Research evidence (item 1)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Which value is the expected served model, which the recorded identity? | `qwen_client.py:1346-1348` (stage config `expected_model=vision.model_alias`, used at `:820`, `:851`, `:1060`, `:1237`, `:1253` to match the response model); `visual_composition.py:769,785-791` (`expected_model_id=qwen_settings.verifier_model_id`), `:706,721` (`verifier_model_id=selection.model_id`); `visual_composition.py:293` (transport refuses `call.model_id != expected`) | raw | The wire name is the alias (what the endpoint answers with); the recorded identity and the transport identity check already came from `verification.model_id` in a1. Gemini's suggested change (use `verification.model_id` as the wire name) would break any deployment whose served alias is a transport name, so it is not applied. Claude F-3 MB was a surviving mutant (no test with alias != id), not a live defect | source-verified |
| How does an alias resolve to a canonical id? | `vlm_selection.py:63-142` (`VlmProviderDescriptor.model_id`, `require_supported` pins it to `APPROVED_QWEN_MODEL_ID`), `:155-236` (descriptors bind to a `connection`), `:348-366` (the verification stage has no descriptor), `:405-410`; `test_vlm_selection_a2.py:72-90,126` (non-canonical alias `transport-a` is a supported planner configuration); `config.py:909` (alias default) | raw | The only canonical resolution is a `vlm` descriptor on the same connection. Invariant implemented: alias == `verification.model_id`, or every descriptor bound to the `vision` connection has `model_id == verification.model_id`; otherwise refuse at load (`config.py` `validate_verification_selection`) | source-verified |
| Is `vlm` always present when `vision` is? | experiment: a profile with `vision` and `vlm: null` fails with "vision requires explicit vlm role descriptors" | experiment | the alias rule's no-descriptor branch is defence in depth | experiment |
| Hypothesis profiles | `tests/conftest.py:33-35` (`ci` derandomized, `explore` 2000 examples) | raw | a decorator `max_examples` overrides both | source-verified |

### Fix list status

| # | Item | Result |
|---|---|---|
| 1 | Wire alias vs identity | Rule above in `RuntimeSettings.validate_verification_selection` (Qwen branch). Tests `test_a_resolving_alias_keeps_identity_on_verification_and_the_wire_name_on_transport` (alias `transport-a`: stage config `expected_model == transport-a`, verifier settings and transport identity `qwen35-2b`), `test_alias_differing_from_the_verifier_id_is_refused_without_a_resolving_descriptor` (descriptor id differs; descriptor on another connection), `test_alias_differing_from_the_verifier_id_is_refused_without_the_vlm_section`, `test_alias_equal_to_the_canonical_id_needs_no_descriptor_match`, `test_claude_api_selection_ignores_the_qwen_wire_alias`. Sibling sweep: the stage config for `planner`/`prompt_enhancer` keeps `role_call_identity` with `validate_role_call_identity` (alias must equal the call model); `is_configured_planner_model` accepts alias or descriptor id (planner side, unchanged); no other reader of `vision.model_alias` on the verification path (grep of `src`: `qwen_client.py:1348` wire only, `vlm_gateway`/`qwen_service` serve and check the alias on the wire) |
| 2 | F-3 MC, MA | `test_point_estimate_is_the_false_pass_fraction_of_automatic_passes` (3 of 200); `test_claude_max_response_bytes_override_reaches_the_verifier_settings` (65536, default differs) |
| 3 | F-2 | decorator `max_examples` removed from both properties. `explore` run once (`-n 0 --hypothesis-profile=explore --hypothesis-show-statistics`): selection property 144 passing, 0 failing, 0 invalid, "Stopped because nothing left to do" (the 144-combination space is exhausted, ~12 s); Clopper-Pearson property 2000 passing, 0 failing, 0 invalid, stopped at `max_examples=2000` (~22 s). `ci` stays derandomized with the default budget |
| 4 | F-4 | Qwen branch: `verification.timeout_seconds <= vision.request_timeout_seconds` when `vision` is present. Tests: equal accepted, +0.5 refused, non-default vision deadline (300 accepted, 60 refused), no `vision` (`sam3.example.yaml`, 3600.0 accepted), `claude-api` unbounded by vision. The Hypothesis oracle states the rule independently. All 38 loadable committed profiles still load (script `load_all.py`, digests unchanged). Three tests that lowered one side were updated (`test_b3_cluster_smoke` shorter-VLM overlay, `test_b3_best_effort` vision-timeout override, `test_qwen_smoke` delayed-startup profile) |
| 5 | F-5 | `HumanLabel` gains `cannot_judge`; excluded from false-pass counts, from `auto_passed` (per-pass n) and from `prompts_scored`; counted in `cannot_judge_count`; an unlabelled automatic pass still raises. Tests: `test_cannot_judge_is_excluded_from_false_pass_counts_and_every_denominator`, `test_cannot_judge_passes_alone_are_no_evidence`, `test_an_unlabelled_automatic_pass_still_refuses` |
| 6 | Reason text | names `limit <max> at confidence <conf> (upper bound <x>)`; test `test_non_default_criterion_changes_the_threshold` |
| 7 | Q-A | `SwitchReport.prompts_scored`, `per_prompt_point_estimate`, `per_prompt_upper_bound` (information only). Tests: `test_report_carries_both_denominators_and_the_verdict_stays_per_automatic_pass`, `test_per_prompt_rate_counts_false_passes_over_all_judged_prompts`, `test_empty_report_has_no_per_prompt_estimate`. A record is one prompt |
| 8 | F-1 | `gemini_smoke._implementation_sha256` (hashes `config.py`) is added to the requalification list below |
| 9 | Literals | audit rows below |
| 10 | Docs | N067 BOM restored and row 1.10 rewritten with current cell references (other rows of N067 keep their old references, noted in the index); `configs/README.md` duplicate `independence_scope` sentence removed and rules added; `docs/verification.md`; `docs/note/README.md`; `implementation-notes.md`; `tasks/LESSONS_LEARNED.md`; Lessons section below. `README.md` and `prompts/README.md` needed no further change |

### Configuration audit (attempt 2 rows; attempt 1 rows above stand)

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Qwen verifier deadline bound | `verification.timeout_seconds` vs `vision.request_timeout_seconds` | load-time `<=` for provider `qwen` when `vision` is present | all 38 loadable profiles `120.0` / `120.0` | `test_qwen_timeout_equal_to_the_vision_deadline_is_accepted`, `test_qwen_timeout_above_the_vision_deadline_is_refused`, `test_qwen_timeout_rule_follows_a_non_default_vision_deadline`, `test_qwen_timeout_has_no_vision_bound_when_the_profile_has_no_vision`, Hypothesis oracle | configurable (rule has no literal) |
| Wire alias vs verifier identity | `vision.model_alias`, `verification.model_id`, `vlm.providers.*.model_id` | alias equals id, or every descriptor on the `vision` connection equals id | all profiles alias = `qwen35-2b` | tests listed in item 1; mutants M1-M3, M8, M9 | `qwen35-2b`: artifact-bound (`APPROVED_QWEN_MODEL_ID`); alias: configurable (transport name) |
| `verification.model_id` pattern bound `{2,63}` | `verification.model_id` | `^[a-z0-9][a-z0-9.-]{2,63}$` | all profiles | `empty_model_id`, `qwen_with_upper_case`, `qwen_with_zero_width`, `non_string_model_id` rows | protocol-bound (lowercase identity grammar length; not a deployment choice) |
| Human label `usable` | `VerifierMeasurementRecord.human_label` | `Literal`, set check | n/a (input record) | `test_record_refuses_inconsistent_or_untyped_input` (`Usable`, `great`) | protocol-bound (user label vocabulary R-075) |
| Human label `unusable` | same | same | n/a | `test_false_passes_move_the_bound_across_the_limit` | protocol-bound (R-075) |
| Human label `cannot_judge` | same | same | n/a | `test_cannot_judge_*`, mutant M6 | protocol-bound (R-179) |
| Verdict `retain_qwen` | `SwitchReport.verdict` | `Literal` | n/a | `test_zero_false_passes_need_at_least_59_scored_passes` | protocol-bound (decision 198 outcome) |
| Verdict `switch_to_haiku` | `SwitchReport.verdict` | `Literal` | n/a | same, `test_no_scored_pass_is_no_evidence_and_switches` | protocol-bound (decision 198 outcome) |
| Switch criterion values `0.95` / `0.05` | `DECISION_198` (argument `criterion`) | finite floats in (0,1) | n/a | `test_non_default_criterion_changes_the_threshold`, `test_criterion_refuses_invalid_values` | protocol-bound (user decision 198) |
| Report reason format (`:.4f`) | `SwitchReport.reason` | n/a | n/a | `test_non_default_criterion_changes_the_threshold`, M10 | test-only presentation (human-readable text, not behaviour) |
| Qwen `max_prompt_bytes` `294_912` | `VisualVerifierSettings.max_prompt_bytes` source default, not read from `vision` | `Field(ge=1, le=1_048_576)` | n/a (builders do not set it for `qwen`) | existing prompt-budget refusal tests in `test_visual_verifier.py` (unchanged) | protocol-bound (V06 wire envelope; not a user choice; unchanged by this task) |
| Qwen `max_images` `66` | `VisualVerifierSettings.max_images` source default | `Field(ge=2, le=66)` | n/a | existing image-count refusal tests in `test_visual_verifier.py` | protocol-bound (V06 manifest cap, upper bound equals the default) |
| `VisualVerifierSettings.max_response_bytes` default `1_048_576` | source default; both builders pass an explicit value (`vision.max_response_bytes` or `claude.max_response_bytes`) | `Field(ge=1, le=16_777_216)` | n/a | `test_claude_max_response_bytes_override_reaches_the_verifier_settings`, `test_qwen_builder_reads_only_budgets_from_vision` | residual: pre-existing source default reached only by direct construction; recorded, not changed (changing the field default shifts the hash scopes again) |

### Checks (attempt 2; all pytest commands through the slot limiter, `-n 2`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` the worktree `src`; import origin asserted `...\r3-verifier-select\src\image_correction\__init__.py`)

| Scope | Result (unit / mock_contract; CPU only) |
|---|---|
| `test_verifier_select.py` (final bytes) | 145 passed (a1: 127) |
| Final bytes: `test_verifier_select`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_qwen_smoke`, `test_b3_best_effort` | 377 passed |
| Affected modules (before the last comment-only edits): `test_vlm_selection`, `_a2`, `test_correction_review_operator`, `test_reviewed_placement`, `test_wp12_vlm`, `test_visual_composition`, `test_claude_config`, `test_claude_roles`, `test_wp8_evaluation`, `test_wp8_live_process`, `test_missing_object_placement`, `test_config`, `test_wp13_qwen_live`, `test_r1_cli_manifests`, `test_images_edit_mock_isolation`, `test_b3_cluster_smoke`, `test_b3_best_effort` | first run 820 + 4365 passed; the two failures it found (b3 shorter-VLM overlay, `test_caller_bound_nondefault_profile_override[vision.request_timeout_seconds]`) were fixed and the files re-run: 412 passed, 2 skipped (POSIX-only) |
| a1 Batch A/B remainder: `test_auto_reference_config`, `test_claude_client`, `test_claude_fix_round`, `test_editor_route_profiles`, `test_knowledge_auto_bundle_inputs`, `test_observation_verify`, `test_r3_precision_fix1`, `test_vlm_diagnostic`, `_config`, `test_vlm_runtime`, `test_weellm_runtime_pin`, `test_wp12_a2_profiles`, `test_wp9_diagnostic_script`, `test_dino_service`, `test_requirement_runtime`, `test_qwen_service`, `test_qwen_smoke`, `test_visual_verifier`, `test_sam3_service`, `test_sam3_artifacts`, `_parity`, `_smoke` | 1110 passed, 23 skipped, 9 failed: the same 8 pre-existing failures as a1 (7 `test_weellm_runtime_pin`, 1 `test_vlm_diagnostic_config::test_enabled_block_requires_the_vision_profile`) plus `test_qwen_smoke::test_concurrency_smoke_uses_startup_budget_beyond_old_short_barrier` (new rule, fixed; file re-run 12 passed); sam3 files 24 passed |
| Committed profiles | `load_all.py`: 38 loaded, 1 fails as before (sglang), digests identical to a1 (38 same) |
| Hypothesis `explore` | quoted in item 3 |
| `ruff format --check` (6 changed Python files) | `6 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 227 source files` |
| Line endings | scripts wrote LF; N067 keeps its BOM (restored) |

### Targeted mutants (copied allowlist tree `.tmp/verifier-a2/mut`, focused `test_verifier_select.py`, `-n 2`, `-x`; baseline 145 passed)

11 mutants, 11 killed: M1 alias check removed; M2 unbound alias accepted; M3 descriptor mismatch accepted; M4 timeout `>` to `>=`; M5 timeout rule removed; M6 `cannot_judge` counted in denominators; M7 per-prompt denominator = passes; M8 transport identity from the wire alias (the a1 survivor MB); M9 wire name from `verification.model_id`; M10 hardcoded reason text; M11 unlabelled automatic pass accepted.

### Requalification list (a1 list plus F-1)

Same as attempt 1 and in addition `gemini_smoke._implementation_sha256` (hashes `config.py`). `config.py` and `verifier_switch.py` changed again in a2, so every scope that contains `config.py` stays stale; `verifier_switch.py` is in no scope. No live evidence was re-run.

### not_run

Live Claude or Qwen verification, cloud or GPU work, requalification of scoped live evidence; the full suite (prohibited for worktrees); the three known hanging files; the a1 133-file per-file profile-loading sweep (replaced by the grep-driven module selection above plus the all-profile load script); wiring `switch_report` to the R3-AUTO-MODE false-pass fields. The Bash tool of this host failed with `ENAMETOOLONG`, so everything ran through PowerShell.

### Lessons (for `tasks/LESSONS_LEARNED.md`, already appended)

Identity fixtures that coincide hide a class; decorator `max_examples` caps override profiles; a new cross-field rule needs a grep of tests editing either field (three tests failed after it).

### Handoff (attempt 2)

- **Current status:** TESTING complete for attempt 2; ready for the delta review (items 1, 4, 5 and the docs); nothing committed.
- **What was already done:** all ten fix-list items with tests, docs once (this is the acceptance attempt), mutants 11/11 killed, ruff and mypy clean.
- **What the next agent must do:** review the delta only (`config.py` `validate_verification_selection`, `verifier_switch.py`, `test_verifier_select.py`, the three adjusted tests, docs); the PM records Q-A in `tasks/STATUS.md`; requalify the hash scopes before any live evidence is cited; wire `switch_report` to the R3-AUTO-MODE false-pass fields.
- **What must not be repeated:** do not apply the suggestion to use `verification.model_id` as the wire name; do not add `max_examples` to Hypothesis decorators; do not rerun the 133-file sweep or the three hanging files; do not use the Bash tool in this host (ENAMETOOLONG).
