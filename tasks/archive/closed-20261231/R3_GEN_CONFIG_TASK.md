> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-CONFIG attempt 1: generator registry, per-request generator, product `n`

## Task brief

- **Task name:** R3-GEN-CONFIG a1.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** medium-high; Claude Code CLI worker, Sonnet 5.5, effort high.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** `generation_pipeline.generators` registry with a profile default and a per-request generator choice that is never rerouted; product `n` default 2 with a per-profile limit; migration refusal of the root `generation` block; fold-ins RV-1 and RV-3.
- **Current status:** TESTING complete, awaiting review.
- **What was already done:** branch `r3-gen-config-20261010` at `63b8040` (GEN-PLANNER, AUTO-P3, GEN-WIRE integrated).
- **Scope and affected files:** see `Completion report`.
- **User's own words (acceptance):** "Không có tối đa nha chỉ có mặc dịnh là 2 nha"; "Mặc định 2, giới hạn theo máy trong config"; "FLUX.2 Klein trên 8 GB". Decision 224, decision 227c (dev `n.max` 4 is provisional).
- **Constraints:** only the root `generation` block and its migration; `generation_pipeline.enhancement`, `knowledge.auto_bundle` and retrieval blocks untouched; no commit.
- **What must not be repeated:** none yet.

### Research required before code

- The root `generation` schema, consumers and tests at `63b8040`; how `from_resolved` and the per-call `max_n` work. Answered in `Research evidence`.

### Configuration impact

- Settings (all in `RuntimeSettings.generation_pipeline`, class `GenerationPipelineSettings` in `src/image_correction/generation_registry.py`): `enabled`, `host_class`, `default_generator`, `generators.<id>.{kind,host_scope,client}`, `n.default`, `n.max`. The old root `generation` becomes `generators.<id>.client` (class `GenerationClientSettings`, unchanged).
- Profiles/examples migrated: `configs/dev.yaml` (default `flux2-klein`, `n.max` 4), `configs/linux-h200.yaml` (default `qwen-image-2.1`, `n.max` 8), `configs/qwen-image-2-1.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`. All keep `enabled: false` and every generator off. Profiles that never carried the root block (seven pinned ones and the service profiles) are unchanged: the field is omitted from dumps while absent.
- Test factories: `tests/config_factories.py` (`generation_pipeline_payload`, `generator_client`).
- Evidence: two profile pins change (below); hash scopes change (below).

## Completion report

- **Work completed:**
  - New `src/image_correction/generation_registry.py`: `ProductCountSettings`, `GeneratorSettings`, `GenerationPipelineSettings` (`select_generator`, `resolve_count`), `ProductCountError`, `plan_generation_calls`/`GenerationCall`, `LEGACY_GENERATION_MESSAGE`.
  - `config.py`: `RuntimeSettings.generation` replaced by `generation_pipeline` (optional, omitted from dumps while absent); `enabled_generation_clients()`; before-validator and loader refusal of a root `generation` key with the migration message; managed-binding validator (`_validate_managed_generation_client`), loopback inventory and the enhancement-evidence gate now iterate every enabled generator.
  - `image_generation_client.py`: `from_resolved(resolved, *, generator_id=None, managed_clients=None)` resolves the client per generator id; `external_openai_services.py` forwards `generator_id`.
  - `image_generation.py`: comment documenting per-call `max_n` as protocol-bound.
  - RV-3: `images_edit_qualification._INFO_GENERATION_MODES` derived with `typing.get_args`.
  - Hash-scope lists gained `generation_registry.py`: `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification` (HTTP list).
  - `scripts/qwen21_generation_smoke.py`: `--generator`.
  - Profiles/examples migrated (see impact). Tests: new `test_generation_registry.py` (62), `test_gen_wire_residuals.py` (RV-1 x2 backends, RV-3; 11); existing tests migrated.
- **Result and evidence:** (all CPU unit/mock_contract; no live, GPU or cloud run; `not_run` for those)
  - Delta run through the slot limiter (`-n 2`, `ANTHROPIC_*` unset, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted = worktree `src`): 22 test files, `1 failed, 1603 passed, 25 skipped`. The 1 failure, `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job`, fails identically at `63b8040` (`ProjectPathError: Required project path does not exist`).
  - A wider batch of 35 config/profile/qualification files: `100 failed, 2090 passed`. 85 failures are pre-existing and identical on an exported `63b8040` copy (`test_editor_process` 15, `test_loopback_composition_security` 36, `test_images_edit_served_evidence` 30, `test_cli` 1, `test_flux2_private_http` 1, `test_vlm_diagnostic_config` 1, `test_wp12_service_boundary` 1: missing project paths / `allow_tf32: null` in the sandboxed tree). The other 15 were mine (`test_evidence_hash_scopes`, missing `generation_registry.py` in four scope lists) and are fixed; `test_evidence_hash_scopes.py` passes.
  - `ruff check src tests scripts`: `All checks passed!`; `ruff format --check src tests scripts`: `639 files already formatted` (new files formatted afterwards; re-checked clean); `mypy src`: `Success: no issues found in 231 source files`.
  - One earlier run reported `test_image_generation.py::test_sdk_json_wire_and_bounded_response` failed; it passed in every later run including a solo-free rerun of the file. Unexplained, treated as a load flake; not re-investigated (`not_run`: repeated solo runs).
  - Mutants (copied tree under the scratch dir; focused tests only): 10 of 10 killed. M1 unknown id rerouted to default; M2 disabled accepted; M3 `n >= max`; M4 duplicate chunk seeds; M5 loader migration check removed; M6 Vast scope unenforced; M7 `from_resolved` ignores the id; M8 only the first generator bound; M9 RV-3 modes hand-copied minus `qualification`; M10 RV-1 limit check removed. Survivors: none.
- **Important changes and reasons:**
  - Generator `enabled` is derived, not stored: usable iff `client` is set and `client.request.mode != "disabled"` (one source of truth; the old client already refused `disabled`). A `client: null` entry is a reserved slot; the Turbo slot uses it because its artifact is not pinned (R-217 open), so no identity is invented.
  - "Vast-only" is enforced by `generators.<id>.host_scope: vast` plus `generation_pipeline.host_class: local|vast`: a vast-scope generator may be enabled only when `host_class` is `vast`. This pair is my addition (PM decision pending user review); alternative was a documentation-only slot.
  - Pipeline `enabled: true` requires an enabled default generator; with `enabled: false` the default may be disabled (committed profiles). `from_resolved` does not require `enabled: true`, because qualification precedes enabling.
  - Per-call defaults in each client (`request.n` 1, `max_n` 2/4) are unchanged: they are part of the policy digest bound to listeners and qualification evidence. Product `n` lives only in `generation_pipeline.n`. Chunking is exposed as `plan_generation_calls`; the orchestrator (GEN-PIPELINE) calls it.
  - Error codes `generator_unknown` (400), `generator_disabled` (503), `n_exceeds_profile_limit` (400, `ProductCountError` carries `requested`/`limit`) are not added to `SERVER_ERROR_CODES` (server wire vocabulary). `from_resolved` of a disabled generator now raises `generator_disabled` (was `generation_disabled`).
  - A new FLUX client block was added to dev and h200 (copied from the FLUX listener's `images_generations`), and a Qwen/Vast Turbo slot to both; the h200 FLUX client targets the existing managed `http://127.0.0.1:8101/v1` listener.
- **Problems, risks and remaining work:**
  - Docs (README, `docs/`, `implementation-notes.md`) not updated in this attempt (lean delivery: at acceptance). They must replace the root `generation` description with the registry; historical notes (e.g. N072) mention the old block.
  - Service profiles (`STANDALONE_SECTIONS`) do not accept `generation_pipeline`, as they did not accept the root block; GEN-PIPELINE must add it where the orchestrator is hosted.
  - `n.max` 4 (dev) and 8 (h200) are provisional until the R-216 measurement (decision 227c).
  - Evidence staleness: see hash scopes. Generation/Edit qualification and concurrency reports for those scopes are stale until requalified (PM schedules).
  - Pre-existing environment failures listed above are not fixed here.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Root `generation` schema, consumers, tests | `config.py` (field, `validate_managed_generation_binding`, `_loopback_outbound_destinations`, `_require_enhancement_generation_support`), `image_generation_client.py` `from_resolved`, grep of `settings.generation` in `src`, `scripts`, `tests` at `63b8040` | raw | Four consumers in `config.py`, one in `from_resolved`, one script, tests that mutate the raw mapping; WP8 `settings.generation` is an unrelated section | source-verified |
| `from_resolved` and per-call `max_n` | `image_generation_client.py` (`from_resolved`, `_generate_admitted`), `image_generation.py` (`GenerationSettings.max_n`, `normalize_generation`), `editor_worker_protocol.MAX_BATCH_ITEMS`, `config.py` `max_n > max_batch_size` | raw | `max_n` is a worker batch limit (`le=8`); `normalize_generation` caps `n` at it and checks `seed + n - 1 <= max_seed`; effective seeds are `seed + i` | source-verified |
| Design and acceptance | `docs/note/N078-generation-pipeline-design.md` s2, 3.4, 4; `tasks/GEN_PIPELINE_TASK_SPLIT.md` task 5; `tasks/REQUIREMENTS.md` R-005, R-217, R-220, R-221, R-228 | summary | Registry, no reroute, `n` default 2 with profile limit, 64 sanity bound | documented (project design; proposal approved via brief) |
| RV-1 admission path | `editor_process.py:443-458, 643-646`, `flux2_image_backend.py:145-157`, `qwen21_editor.py:619-650`, `reference_generation.py` `ReferenceGenerationLimits.require` | raw | Admission is parent-side; `None` limits raise `reference_generation_disabled`; `require` raises `reference_limit_exceeded` / `reference_pixel_budget_exceeded` | source-verified |
| RV-3 | `images_edit_qualification.py` `_INFO_GENERATION_MODES`, `GenerationSettings.mode` Literal | raw | Hand copy of the Literal; derived with `typing.get_args(model_fields["mode"].annotation)` | source-verified (Python 3.12 `typing.get_args`, pydantic 2.13 `model_fields`, exercised by tests) |
| Pre-existing failures | export of `63b8040` (`git archive`) run with the same tests | experiment | Same 85 failures at HEAD | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Pipeline block present/absent | `generation_pipeline` | `GenerationPipelineSettings` extra=forbid, required keys; absent -> `None`, omitted from dumps | dev, h200, qwen example, sglang example; absent in 7 pinned profiles | `test_registry_entries_and_the_block_are_strict`, `test_profile_without_the_block_omits_it_from_dumps`, `test_off_mode_profile_digests_include_explicit_verifier_trust` | configurable |
| Pipeline switch | `generation_pipeline.enabled` | `StrictBool`; true needs an enabled default generator | `false` in all four | `test_pipeline_enabled_requires_an_enabled_default_generator` (true accepted/refused), `test_committed_profiles_keep_the_pipeline_and_every_generator_off` | configurable |
| Host class | `generation_pipeline.host_class` | `Literal["local","vast"]` | `local` in all | `test_vast_only_slot_is_enabled_only_on_a_vast_host`, `test_registry_entries_and_the_block_are_strict` (`cloud` refused) | configurable |
| Default generator | `generation_pipeline.default_generator` | id grammar; must be registered | dev `flux2-klein`, h200/examples `qwen-image-2.1` | `test_dev_registry_defaults_flux2_klein_and_h200_defaults_qwen`, `test_default_and_named_selection_return_the_requested_generator` (override), `test_default_generator_must_be_registered_and_well_formed`, `test_a_disabled_default_is_refused_not_replaced_by_another_generator` | configurable |
| Generator ids and count | `generation_pipeline.generators` keys | grammar, 1..16 entries | 3 in dev/h200, 1 in examples | `test_generator_ids_must_match_the_grammar_and_the_registry_is_bounded` | configurable; grammar and 16 protocol-bound |
| Generator kind | `generators.<id>.kind` | `Literal["openai_images"]` | all | `test_registry_entries_and_the_block_are_strict` | protocol-bound (single kind until GEN-GEMINI) |
| Host scope | `generators.<id>.host_scope` | `Literal["any","vast"]` | `any`; Turbo `vast` | `test_vast_only_slot_is_enabled_only_on_a_vast_host`, `test_turbo_slot_is_vast_only_reserved_and_disabled_outside_vast` | configurable |
| Generator endpoint, identity, per-call limits | `generators.<id>.client` (unchanged `GenerationClientSettings`) or `null` | existing client validators; enabled iff client set and `request.mode != disabled`; managed clients bound to their listener and exact policy | dev flux/qwen (disabled), h200 qwen remote + flux managed, Turbo `null` | `test_each_enabled_generator_is_bound_to_its_own_listener_and_identity`, `test_managed_profile_listener_binding_and_policy_refusals`, `test_no_listener_generation_identity_check`, `test_loopback_inventory_lists_every_enabled_generator_once`, `test_enhancement_evidence_is_required_for_every_enabled_managed_generator` | configurable (values copied from the listeners/old block) |
| Per-request generator | `select_generator(id)` / `from_resolved(generator_id=)` / `--generator` | exact registered id; unknown -> `generator_unknown`, disabled -> `generator_disabled`, never rerouted | n/a | `test_unknown_generator_id_is_refused_exactly`, `test_disabled_generator_is_refused_and_never_rerouted_to_the_default`, `test_property_selection_returns_the_exact_key_or_refuses`, `test_from_resolved_*`, smoke double test | safety-bound |
| Product `n` default | `generation_pipeline.n.default` | `StrictInt` 1..64, <= `n.max` | 2 in all | `test_n_default_and_limit_overrides_take_effect`, `test_n_default_is_two_with_a_per_profile_limit`, `test_n_block_refusals` | configurable |
| Product `n` limit | `generation_pipeline.n.max` | `StrictInt` 1..64 | dev 4, h200 8, examples 4 (provisional) | `test_n_above_the_limit_is_refused_with_the_limit_attached`, `test_n_must_be_a_positive_int`, `test_n_block_refusals` | configurable; 64 protocol-bound |
| Per-call `max_n` and chunk seeds | `generators.<id>.client.request.max_n` (existing) | 1..8 (`MAX_BATCH_ITEMS`) | dev 2, h200 qwen 2 / flux 4 | `test_n5_with_per_call_2_is_three_calls_with_consecutive_seeds`, `test_chunking_boundaries_and_default_seed`, `test_property_chunks_cover_the_range_once_in_order_within_the_per_call_limit`, `test_chunking_respects_the_flux_seed_floor` | protocol-bound |
| Legacy root block | `generation` | refused with `LEGACY_GENERATION_MESSAGE` (loader and model) | none left | `test_root_generation_block_is_refused_with_a_migration_message`, `test_a_null_root_generation_key_is_still_the_legacy_block`, `test_no_committed_profile_or_example_still_declares_the_root_block` | n/a |
| RV-1 reference admission per backend | listener `reference_generation` limits | within / above / absent | n/a | `test_adapter_admits_references_within_the_configured_limit`, `..._refuses_references_above_...`, `..._limit_is_the_configured_value_not_a_constant`, `..._refuses_the_total_pixel_budget`, `..._without_limits_refuses_as_disabled` (FLUX and Qwen) | configurable |
| RV-3 service-info modes | `GenerationSettings.mode` Literal | derived with `get_args` | n/a | `test_service_info_generation_modes_are_derived_from_the_settings_literal` | protocol-bound |
| Error statuses 400/503 | n/a | fixed per code | n/a | selection/count tests assert codes and statuses | protocol-bound |

Literals retained in the diff: `GENERATOR_ID_PATTERN`, `PRODUCT_N_SANITY_BOUND = 64`, `MAX_GENERATORS = 16` (protocol-bound parser bounds); the `1 << 20` evidence read cap in `_require_enhancement_generation_support` (moved, pre-existing, protocol-bound); scope-list file names (artifact-bound identity). No `defect` literals.

### Hash scopes and pins changed

- Profile pins (`tests/unit/test_auto_reference_off_golden.py`, procedure `runtime_config_sha256`): `configs/dev.yaml` `1fec157d...c00c0` -> `53b76cd16a00ee55c4f8b23d98f529ad96bad4dc5bc77dfcdaae5c7815ad36eb`; `configs/linux-h200.yaml` `2146b41b...b151e` -> `13129d022b2417bf55976f50784fc764b938e366223c0372969eb3d670f0599b`. The other seven pins and the three gate fixtures are unchanged (verified).
- Implementation digests (before -> after, first 12 hex; sources `63b8040` vs worktree): generation `d681553d04f0` -> `f8e1255e61a3`; `flux2_private_http` `09775012494f` -> `111d50cda703`; `images_edit_qualification` and served micro-batch `ad9bffef9307` -> `3f893af4c00d`; served capacity-one `f1496e8eaf48` -> `618146db95ce`; `qwen21_qualification` BASE `abdf711ee89f` -> `4d1d02e61974`, SERVICE `5dd825bd186d` -> `889864fb9f75`, HTTP `275490fe044d` -> `e67970731a17`; `editor_concurrency_smoke` service `f21c50cdc143` -> `bde87819be90`; `flux2_service_concurrency_smoke` service `cfdd137d2742` -> `5cf9972502b6`; `gemini_reference_smoke` `3c961218a941` -> `2197f03de7c4`; `embedding_live_smoke` `7146d16a6a4f` -> `26797e1e6abf`. No digest is pinned as a literal in tracked tests or configs (grep); all are recomputed at run time. Existing qualification/serve/concurrency evidence for these scopes is stale.
- Scope lists edited: `generation_registry.py` added to `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` (micro-batch and capacity-one via shared lists) and `qwen21_qualification` HTTP lists; the `image_generation.implementation_files()` closure picks it up automatically.

## Handoff

- **Current status:** TESTING done; REVIEWING next.
- **What was already done:** registry, selection, product `n`, chunk planner, migration refusal, four profiles, RV-1, RV-3, 10 mutants killed, delta tests green except pre-existing failures.
- **What the next agent must do:** review (single pass, all dimensions); PM integrates, updates docs once, schedules requalification for the stale scopes, decides the `host_class`/`host_scope` proposal.
- **What must not be repeated:** do not re-run the 85 pre-existing failures as if mine (identical at `63b8040`); do not recompute the two pins, they are final unless config changes again.
- **Lessons learned:** adding a module imported by `config.py` puts it in every hash-scope file list that includes `config.py`; run `test_evidence_hash_scopes.py` right after adding a module. Do not `cd` into the main checkout from a worktree shell (a read there moved the shell outside the worktree once; no file was written there).
