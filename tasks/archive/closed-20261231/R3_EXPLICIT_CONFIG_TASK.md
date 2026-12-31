> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EXPLICIT-CONFIG: hidden source defaults and fixed quality knobs (N088 G3 + G4)

## Task brief

- **Task name:** R3-EXPLICIT-CONFIG (decision 314(2); requirement R-255, new: "material settings are declared in every profile; no hidden source default for a deployment/quality choice"; CLAUDE.md section 5).
- **Responsible role:** implementer `sonnet-explicit-config`.
- **Task difficulty and assigned model:** medium-hard, many files, configuration only - Claude Code CLI worker, Claude Sonnet 5.5, effort high. Review: Opus + Gemini.
- **Objective:** the user's words: "về vấn đề count này tui thấy bạn lại hard config rùi đấy ... list ra nha", then "1 ok 2 ok 3 làm theo đề xuất của bạn nha" (decision 314). Make the N088 G3 hidden defaults explicit and the G4 quality knobs configurable, with TODAY's values written into every committed profile, so behaviour at those values is unchanged.
- **Current status:** not started. Branch `r3-explicit-config-20261014` from `d75f3929`, worktree `.tmp/worktrees/r3-explicit-config`.
- **What was already done:** the audit. Read `docs/note/N088-hardcoded-choices-audit.md` (groups G3, G4) and the raw rows in `tasks/archive/hardcode-audit-20261014/report-A.md` (#6, #7, #9, #12, #13, #14) and `report-B.md` (#13, #15, #17, #18, #21, #22, #27). Re-verify every file:line before changing it (line numbers are from reading, not all verified).
- **Scope:**
  - **G3 explicit-profile gate** (the existing `require_explicit_profile` pattern in `src/image_correction/config.py`, e.g. lines 1033, 1730, 1845): `SegmentationSettings` (config.py ~1428: device, dtype, attention backend, instance/mask thresholds, queries/batch/concurrency, batch window, deadline, gpu ids/count, byte limits), `ExecutionSettings` (~5143), optional `AutomaticAddSettings` / `EditorPlacedSettings` keys excluded from digests (~5314-5470: `pass_policy`, `placement_mode`, `placement_fallback`, `placement_mode_by_route`), `flux_reference_ceiling` (`FLUX2_DEFAULT_REFERENCE_CEILING = 3`, ~311 / ~2073, hidden by `exclude_if`), the `candidate_coordinator.py:314,317` dataclass defaults (`placement_fallback`, `relative_count_method`) and the adapter/client dataclass defaults listed in report A #12 and report B #22 (make them required or derive them only from the validated settings object; trace `sam3_client.py:69` and `correction_api.py:61-67` builders, which the audit did not).
  - **G4 quality knobs**, configurable with today's value in profiles: `RESTORE_RESAMPLE = "bicubic"` (`deterministic_composite.py:48`, allowlist of Pillow filters; the record already carries `restore_resample`), `HOST_MATCH_MIN_IOU = 0.9` (and `ANCHOR_HOST_MIN_IOU`, `observation_audit.py:1271-1276`), `RELATION_ENVELOPE_FRACTION_CEILING = 0.4` (`config.py:5801`), Gemini editor `output_resolution: Literal[1024]` (`config.py:~1707`; allow only values the Gemini model documents - research it, see below; if undocumented keep 1024 as the only verified value and say so), keyword-gate windows `_WINDOW`, `_HEAD_REACH`, `_HEAD_AFTER`, compound minima and `_COMPOUND_LANGUAGES` (`generation_keyword_gate.py:323-331, 503, 1019-1021`), and the language tables (keyword gates and `count_numerals.py` numeral languages): move language word tables to versioned data files under the repo (for example `configs/languages/` or `data/`-free project path; NOT the ignored `data/` folder) loaded and validated at startup with a configured `enabled_languages`; a language outside the enabled set must stay fail-closed (refused or untyped exactly as today), never silently pass.
  - Profiles: every committed profile under `configs/` (and `configs/evaluation/*.example.yaml`, overlays) gets the explicit values. Do not edit ignored `*.local.yaml`; list for the PM which local profiles need which keys.
  - Golden profile digests/pins in tests will change: re-pin through the existing tooling only if the test suite has a documented re-pin path; otherwise report the exact list for the PM.
  - Docs: `configs/README.md` and the owning docs of each setting; `tasks/REQUIREMENTS.md` add R-255 (allowed edit).
- **Out of scope:** G1 count routes (separate task R3-COUNT-ROUTES), G2 budget clamps (R3-DAY-CEILING), G5 policy choices (separate task). Do not change behaviour at today's values.
- **Acceptance criteria:** every G3/G4 item has a validated config path, today's value in every committed profile, a refusal test (missing / out of range) and a non-default override test showing the value is used; no new hidden default; ruff format/check, flake8, mypy win32+linux clean on changed src files; targeted mutants 3-10; the configuration audit table complete.
- **Constraints:** CPU only; no GPU, no model loading, no network or paid calls; never `.secrets`; no git writes; pytest through `test_slot.py`, `-n 2`, focused tests only (not the full suite).

### Research required before code

1. Gemini image model `gemini-3.1-flash-lite-image` output resolutions the API accepts (official Gemini API docs). If not reachable, record `not_run` and keep 1024 only.
2. Pillow resampling filter names at the installed version (`.venv` Pillow source) for the allowlist.
3. Existing `require_explicit_profile` semantics in `config.py` (how it detects absent keys) - reuse it.

### Configuration impact

Adds explicit fields / gates for SAM 3 segmentation runtime, execution topology, ADD placement keys, FLUX reference ceiling, adapter defaults, deterministic-composite resample, host-match IoU, relation envelope ceiling, Gemini output resolution, keyword-gate windows and language tables. Values unchanged.

## Completion report

**Work.** R-255 implemented for G3 + G4 (decision 314). Every setting in the Configuration audit is now a required, validated profile key (a missing key is refused with its name) or a required constructor argument on the adapter/client dataclasses. The current values are written into all committed profiles (incl. `configs/evaluation/*.example.yaml`), so behaviour at those values is unchanged. Language tables moved to `configs/languages/{keyword_gate,numerals}.json` (`language_tables.py`, validated, sealed and root-relative; superseded by the Attempt 2 report below: disabling a language only makes a check stricter). Docs: `configs/README.md` (R-255 section), `tasks/REQUIREMENTS.md` R-255, `docs/editors.md`, `docs/note/R3-auto-add.md`. Tests: new `test_explicit_config_r255.py` (50), `test_language_tables.py` (44); `tests/config_factories.py` `make_*` helpers hold test-owned values.

**Checks (each run once on the final bytes).**
- `ruff format --check` (119 changed py files): `119 files already formatted`; `ruff check`: `All checks passed!`; flake8 on changed src: clean; mypy strict win32 + linux on src (283 files): clean. Pre-existing, not mine: `tests/config_factories.py:446` no-any-return (also at HEAD).
- Pytest (test_slot, `-n 2`, 24 chunks of changed/affected files plus re-runs after fixture fixes): last re-run 1493 passed; r255 + composite-transform files 102 passed. Full suite not run (worktree rule; Ubuntu CI is canonical). `test_sam3_process.py::test_startup_failure_closes_owned_handles_and_clean_retry_works` flaked once and passed on re-run.
- Golden pins (`tests/unit/test_auto_reference_off_golden.py`, re-pinned with the test's own `runtime_config_sha256`; old -> new, first 12 hex): correction.example 2f4f5fd5e592 -> 7619f179e1b5; flux2-klein-9b 6309b4b817db -> d2ab8308574a; flux2-klein 9249825578eb -> 3c2ef296afc6; r1-c06 775f4f783e33 -> 077b4297fb8e; r1-gemini-planner cde7117e389f -> 5a423c31eb57; r1-private-flux 96173c4b3480 -> e5bcb4a9ec06; r1-white-mug e4e4ad0f1ab6 -> b1a447ecad9e; dev c0a0ba5985af -> 0a43ee358c65; linux-h200 fd8b76949bef -> b73eb5da86fb. The full digests are the pins in the test file.

**Targeted mutants (scratch copy, focused tests, 9 run).**

| # | Mutant | Result |
| --- | --- | --- |
| M1 | segmentation explicit-key gate removed | KILLED |
| M2 | `max_edit_rounds` upper bound 100 -> 1000 | first survived (weak test); added direct bound test; re-run KILLED |
| M3 | restore path hardcodes bicubic | first survived; route test now uses a textured editor and asserts bytes differ; re-run KILLED |
| M4 | host-match IoU hardcoded 0.9 | KILLED |
| M5 | relation envelope ceiling hardcoded 0.4 | KILLED |
| M6 | FLUX ceiling may be null on FLUX | KILLED |
| M7 | numeral language gating disabled | KILLED |
| M8 | `placement_fallback` hidden field default | equivalent (the gate reads `model_fields`, so a field default is unobservable); replaced by M9 |
| M9 | automatic-ADD explicit-key gate removed | KILLED |

**Problems / risks / remaining.**
- Residual: per-language numeral word tables and the keyword-gate cue / image-noun / deixis lists stay in code (not moved to data files).
- Stored proposals/limits/dumps lacking the new required keys no longer validate; route-zero placement records now include `placement_fallback`; digests changed (pins above).
- Decision 35 "never Lanczos": the allowlist is accepted (decision 315); every profile keeps today's filter.
- Standalone service profiles keep an inert `execution` placeholder (`STANDALONE_SECTIONS`, protocol-bound).
- `llama-build` CLI: `--build-jobs` and `--build-timeout-seconds` have no source default; a source build refuses without both (the Vast bootstrap passes the host profile's `llama_build_jobs` / `llama_build_timeout_seconds`).
- Not run: GPU/model/network/paid tests; full suite; Windows+Linux CI dispatch.

### Research evidence

| # | Question | Source | Finding | Status |
| --- | --- | --- | --- | --- |
| 1 | Which `output_resolution` values does the Gemini image model accept? | https://ai.google.dev/gemini-api/docs/image-generation | "Gemini 3.1 Flash Lite Image only supports 1K resolution"; other Gemini image models list 512, 1K, 2K, 4K. The field stays `Literal[1024]` (model-bound) | documented |
| 2 | Which resample filters does Pillow 12.3.0 offer for the restore step? | `PIL.Image.Resampling` in the project `.venv` | bilinear, bicubic, lanczos allowlisted; the sent-source downscale stays bicubic (digest-bound) | source-verified |
| 3 | How does the explicit-profile gate work? | `require_explicit_profile` in `src/image_correction/config.py` | `model_validator(mode="before")` compares `model_fields` with the present keys; a required key set to `null` means N/A | source-verified |

### Configuration audit

Columns: value | config path | validation | example/profile | override / failure test | literal class. Tests are in `tests/unit/test_explicit_config_r255.py` unless named otherwise.

| Value | Config path | Validation | Profile | Override / failure test | Class |
| --- | --- | --- | --- | --- | --- |
| Segmentation runtime (device, dtype, attention, TF32, thresholds, vision reuse, queries, byte/pixel limits, queue, batch, concurrency, batch window, deadline, GPU ids/count/workers) | `segmentation.*` | typed, ranged | all full profiles | missing-key x20, out-of-range x5, override test | configurable |
| `local_files_only`, `offline_only_startup`, `resource_residency`, `idle_grace_seconds`, `allow_warm_pool` | `SegmentationSettings` invariants | Literal | n/a | existing config tests | safety-bound |
| Execution (gpu ids/count/workers, concurrency, `max_edit_rounds`, `max_extra_vlm_calls`, `save_artifacts`) | `execution.*` | ranged (rounds 1-100) | all full profiles + correction | missing x7, range, direct bound (0/1/100/101), override | configurable |
| Execution `strategy`; inert standalone placeholder | `ExecutionSettings` / `STANDALONE_SECTIONS` | Literal | standalone profiles | `restrict_standalone_sections` tests | safety-bound / protocol-bound |
| `pass_policy`, `placement_mode`, `placement_fallback`, `placement_mode_by_route`, `editor_placed` | `correction.review.automatic_add.*` | Literal / mapping / block | every ADD profile | missing x4, invalid fallback, override | configurable |
| `flux_reference_ceiling` | `editor.local[*]`, `editor.local_services[*]` | 1..4, null only off FLUX | FLUX profiles 3, others null | FLUX-null refusal (M6), override | configurable |
| `restore_resample` | `correction.preservation.<route>` | allowlist, null for native_only | all profiles | `test_composite_transforms.py` route test (bicubic bytes differ) | configurable |
| Sent-source resample | `SENT_SOURCE_RESAMPLE` | constant | n/a | digest-bound tests | protocol-bound |
| `host_match_min_iou`, `anchor_host_min_iou` | `placement_planning.*` | 0..1 | all profiles | wp8 grounding tests, M4 | configurable |
| `relation_envelope_fraction_ceiling` | `support_preview.*` | 0..1 | all profiles | support tests, M5 | configurable |
| Gemini `output_resolution` | `editor.gemini.output_resolution` | `Literal[1024]` | gemini profiles | missing; 512/2048/4096 refused | artifact-bound (model-bound) |
| Gemini model ids | `GEMINI_*_MODEL` | Literal | n/a | existing | artifact-bound |
| Gate windows, compound minima, reference-safety window, retrieval minima, per-language tables | `configs/languages/keyword_gate.json` (v2, no language switch) | schema, ranges, duplicate keys, `en` rows, `digest` verified, NFC | committed data, sealed | `test_language_tables.py` (missing, malformed, out-of-range, unknown `enabled_languages`, no `en`, bad/mismatching digest) | configurable |
| Numeral languages | `configs/languages/numerals.json` | schema, known readers, `digest` verified | committed data, sealed | `test_language_tables.py` (disabled reader keeps its value, reading incomplete; Hypothesis monotonicity) | configurable |
| Language data root | `--project-root` / the profile's root (`configure_language_data_root*`) | `resolve_project_path`: containment, `..`, foreign drive, links | n/a | outside / traversal / cwd-independence tests (symlink test skipped on Windows) | configurable |
| Language data identity | `digest` field -> `language_data_binding_bytes` in the FLUX private HTTP, Gemini reference smoke, images-edit served and Qwen 2.1 HTTP implementation hashes and the WP9 manifest | sha256 of canonical JSON | n/a | `test_a_table_edit_changes_every_implementation_identity` | artifact-bound |
| Llama source build deadline | host profile `llama_build_timeout_seconds` -> `--build-timeout-seconds`; `--build-jobs` from `llama_build_jobs` | positive float <= 86400; `LlamaBuildConfig` 30..7200 | `configs/vast/*-host.json` (1800, today's value) | `test_qwen_bootstrap_source_build_requires_explicit_jobs_and_deadline`, vast host tests | configurable |
| Restore filter per route (decision 35 value kept in every profile: bicubic everywhere today) | `correction.preservation.<route>.restore_resample` | allowlist (PM accepted, decision 315) | all profiles | existing + `test_reverification_restores_with_the_recorded_filter_and_refuses_another` | configurable |
| Numeral word tables, gate cue/image-noun/deixis lists | code | n/a | n/a | existing | configurable (residual, not moved) |
| Adapter/client limits (Qwen, SAM3, planner, correction API, editor client/service, FLUX2, local SDXL, llama build, Gemini editor/planner) | required dataclass args, built from validated settings | TypeError when absent | n/a | `test_adapter_dataclasses_have_no_limit_defaults`, `test_adapter_overrides_reach_the_objects` | configurable |
| `allow_loopback_http=False`, Qwen builder `host=127.0.0.1`, `"primary_only"` when no ADD, `GEMINI_IMAGE_EDIT_CALL_LIMIT` fallback, coordinator `allow_global_edit` / `automatic_global_pass` / `automatic_count_pass` defaults | code | n/a | n/a | existing | safety-bound |
| `flux2_smoke._backend_config` reference-free values | code | n/a | n/a | smoke tests | protocol-bound |
| `max_resolution`, `mask_dilation_px` optional keys | unchanged | n/a | n/a | n/a | out of scope |
| Test factory defaults in `tests/config_factories.py` | tests | n/a | n/a | n/a | test-only |
| Literals classified `defect` | none found | | | | defect: none |

### Handoff

- **Current status:** implementation, docs, tests, lint, mypy and mutants are complete in the worktree. Nothing is committed or pushed (no git writes allowed). Ready for PM integration and one reviewer pass.
- **What was already done:** all items above; the nine golden pins re-pinned; docs updated once; scratch `.tmp/r3ec` removed and runners stopped.
- **What the next agent must do:** review the delta; run Ubuntu CI (the canonical full suite); settle the PM flags (decision 35 Lanczos; residual word tables; `enabled_languages` location; invalidated stored proposals/dumps). Ignored `*.local.yaml` profiles need: `restore_resample` per preservation route (`null` for native_only); `support_preview.relation_envelope_fraction_ceiling`; `placement_planning.host_match_min_iou`; the full `segmentation` block (26 keys); the `execution` block (7 keys); ADD keys `placement_mode`, `placement_fallback`, `placement_mode_by_route`, `editor_placed` (null or a block with `pass_policy`); `flux_reference_ceiling` (3 on FLUX, null elsewhere); Gemini `output_resolution: 1024`. Dict-payload tests need `execution`. CLI only: `--build-timeout-seconds`.
- **What must not be repeated:** do not re-pin the golden digests unless profiles change; do not re-run the chunked suite or mutants M1-M9 on unchanged bytes; do not treat the `placement_fallback` field-default mutant as a gap (it is equivalent).

### Progress note (implementer, mid-task; harness: `.tmp/r3ec/run.sh <pytest args>` wraps test_slot + -n 2)

- **Research:** Q1 Gemini docs (https://ai.google.dev/gemini-api/docs/image-generation): "Gemini 3.1 Flash Lite Image only supports 1K resolution" -> `output_resolution` stays `Literal[1024]` (documented, model-bound; other models list 512/1K/2K/4K but the route is pinned to flash-lite). Q2 Pillow 12.3.0 `Image.Resampling`: NEAREST 0, LANCZOS 1, BILINEAR 2, BICUBIC 3, BOX 4, HAMMING 5; allowlist = bilinear, bicubic, lanczos. Q3 `require_explicit_profile` = `model_validator(mode="before")` raising when `set(model_fields) - set(value)` (minus optional-key set) non-empty (config.py:1033).
- **DONE (tests green):** (1) `correction.preservation.<route>.restore_resample` (required key; null native_only; bilinear/bicubic/lanczos composite; 23 profile entries; `PreservationStrategy.restore_resample` required; sent-source downscale stays bicubic = `SENT_SOURCE_RESAMPLE`, protocol-bound, digest-bound). (3) `support_preview.relation_envelope_fraction_ceiling` required, 0.4 in 12 profiles; constant removed.
- **IN PROGRESS:** fixing test dict fixtures lacking `restore_resample` (test_config_r1_edges:298, test_native_only_routes:144/153, test_openai_images_correction_route:480, test_private_flux_evaluation:58, test_support_preview_attempt2:401, test_wp12_b2c_settings:268, test_wp8_evaluation:221).
- **TODO:** HOST_MATCH_MIN_IOU/ANCHOR_HOST_MIN_IOU; keyword-gate windows + language data files (+ count_numerals); SegmentationSettings gate; ExecutionSettings gate; ADD placement optional keys; flux_reference_ceiling; candidate_coordinator defaults; adapter dataclass defaults (qwen_client, sam3_client, requirement_planner, correction_api, editor_client, editor_service, flux2_editor, local_editor, llama_build, qwen_service, gemini_editor, gemini_flash_lite_planner); profiles; golden digest re-pins (test_auto_reference_off_golden.py, own function); docs (configs/README.md, owning docs), REQUIREMENTS R-255; lint/mypy; mutants; audit table; final report.


### Progress note 2 (implementer)

- **DONE (focused tests green):** (2) `placement_planning.host_match_min_iou` (required; `PlacementLimits.host_match_min_iou`; 0.9 in 6 profiles; constant `HOST_MATCH_MIN_IOU` removed; builders `automatic_placement`/`reviewed_placement` pass it through `model_dump`; old stored proposals without the key no longer validate -> flag to PM) and WP8 `GroundingThresholds.anchor_host_min_iou` (required in the annotation; constant `ANCHOR_HOST_MIN_IOU` removed).
- **IN PROGRESS (language tables, design fixed):** new `src/image_correction/language_tables.py` (loader/validator/activation, `LanguageTablesError`); data `configs/languages/keyword_gate.json` (enabled_languages, gate window/head_reach/head_after/min_compound_tail/min_compound_stem/compound_languages, reference_safety.window, retrieval min_plural_word/min_affix_word, index_concepts, subject_prepositions) and `configs/languages/numerals.json` (enabled numeral languages). `generation_index_heads.py` now reads the active tables (`covered_languages()`, `index_concepts()`, `subject_preposition_table()`; module constants COVERED_LANGUAGES/INDEX_CONCEPTS/SUBJECT_PREPOSITIONS removed -> update tests/unit/test_generation_index_heads.py). NEXT: generation_keyword_gate.py (subscribe + `global` rebinding of _WINDOW/_HEAD_*/_MIN_COMPOUND_*/_COMPOUND_LANGUAGES and vocab), auto_reference_safety `_WINDOW` and generation_retrieval minima (call-time read), count_numerals enabled languages (reading uses enabled; masking keeps all lexicons = stricter), tests (refusal + override), docs. Numeral per-language word tables stay in code (residual, report).
- **TODO after:** SegmentationSettings gate; ExecutionSettings gate; ADD optional keys; flux_reference_ceiling; candidate_coordinator defaults; adapter dataclass defaults + sam3_client/correction_api builders; GEMINI_IMAGE_EDIT_CALL_LIMIT fallback; output_resolution default removal; profiles; golden digest re-pins; docs; REQUIREMENTS R-255; lint/mypy; mutants; audit table; final report; clean `.tmp/r3ec`.

### Progress note 3 (implementer)

- **DONE (focused tests green):** language tables (`language_tables.py`, `configs/languages/{keyword_gate,numerals}.json`, tests in `tests/unit/test_language_tables.py` incl. refusal + override). `SegmentationSettings` explicit-profile gate (defaults removed except the five safety-bound invariants; 11 sparse profiles expanded; `tests/config_factories.py` fixed). `ExecutionSettings` gate (all required except strategy + three invariants); `RuntimeSettings.execution` is declared in every full/correction profile (15 profiles got a block) and standalone service profiles carry an inert placeholder (`_standalone_execution_placeholder`, protocol-bound); `restrict_standalone_sections` refuses a full profile without `execution`. Profile sweep script `.tmp/r3ec/sweep.py` (9 non-profile files fail as at baseline: policy keys / legacy generation).
- **Known flake to recheck:** `test_sam3_process.py::test_startup_failure_closes_owned_handles_and_clean_retry_works` (startup deadline under load).
- **TODO:** tests for segmentation + execution refusal/override (test_config.py); ADD optional keys (pass_policy/placement_mode/placement_fallback/placement_mode_by_route; config.py ~5352-5440, remove exclude_if); `flux_reference_ceiling` (config.py ~2092); candidate_coordinator defaults; adapter dataclass defaults; GEMINI_IMAGE_EDIT_CALL_LIMIT; Gemini output_resolution default; golden re-pins; docs; R-255; lint/mypy; mutants; audit table; final report; clean `.tmp/r3ec`.

### Progress note 4 (implementer)

- **DONE:** ADD optional keys required (`pass_policy`, `placement_mode`, `placement_fallback`, `placement_mode_by_route`; exclude_if removed; 5 profiles); `flux_reference_ceiling` required (`int | null`, null off FLUX; 14 profiles; `tests/unit/test_flux_reference_ceiling.py` rewritten, 11 green); profile sweep clean (only the 9 known non-profile files fail as at baseline). `CandidateCoordinatorSettings.placement_fallback/relative_count_method` required (builder keeps "primary_only" when no ADD is configured: safety-bound). Adapter defaults removed: QwenClientConfig, Sam3ExternalClientConfig, CorrectionApiLimits, EditorExternalClientConfig, EditorServiceConfig, Flux2BackendConfig, SdxlBackendConfig (max_prompt_characters), LlamaBuildConfig (+ new CLI `--build-timeout-seconds`), QwenServerConfig, GeminiEditorSettings (output_resolution stays `Literal[1024]`, model-bound), GeminiFlashLitePlannerSettings, RequirementPlannerService. `GEMINI_IMAGE_EDIT_CALL_LIMIT` fallback kept and classified safety-bound (ledger ceiling to validate history; not a deployment choice). Tests: `tests/config_factories.py` gained `make_*` helpers holding the old default values; 49 test files rewritten to call them (ruff F401/I fixed + formatted).
- **NEXT:** run the focused test chunks (a 151-file batch is too slow: run chunks of ~12 files, `--tb=line`); fix failures; add segmentation/execution/ADD/Gemini output_resolution refusal+override tests; re-pin golden digests; docs (configs/README.md, R-255, owning docs); ruff/flake8/mypy; mutants; audit table; clean `.tmp/r3ec`.

### Progress note 5 (implementer)

- **DONE:** all src changes (see notes 1-4); new tests `tests/unit/test_explicit_config_r255.py` (written, not yet run) and `test_language_tables.py`; docs (configs/README.md, R-255, docs/editors.md restore_resample, docs/note/R3-auto-add.md); ruff format/check + flake8 + mypy (win32+linux) clean on changed src (only pre-existing `tests/config_factories.py:446` no-any-return in mypy, not src). Test helpers added: `make_execution_settings`, `make_runtime_settings`, `make_requirement_planner_service(cls, **kw)`; dict payloads in test_config.py (+4 files) now carry `"execution": make_execution_settings()` (22+ sites) because a full profile without `execution` is refused.
- **Chunk run (`.tmp/r3ec/chunks.sh`, 8 files per call, outputs `.tmp/r3ec/chunkA.part.NN.out`):** parts 00-03 seen: only failures are (a) the 9 golden digests in test_auto_reference_off_golden.py (expected, re-pin with that test's tooling), (b) test_config.py (fixed above, to re-run), (c) test_correction_gate.py subclass planners (fixed via factory). Parts 04+ pending.
- **NEXT:** read remaining chunk outputs, fix, re-run failed files, run test_explicit_config_r255.py, re-pin goldens, 3-10 mutants on scratch copy, final report + audit table, clean `.tmp/r3ec`, stop chunk runner (shell PID in chunks.pid; children via CIM).

### Progress note 6 (implementer)

- **DONE:** chunk run over 24 parts finished; every failure was a stale test fixture (planner/Execution/ADD factories, `editor_placed: null`, dump-omission assertions inverted to "declared") and fixed; the nine golden pins re-pinned with the test's own `runtime_config_sha256` (old/new in `.tmp/r3ec/repin.txt`, copied into the audit below); re-run of all failed files + new `test_explicit_config_r255.py` green except the last factory-argument fix (re-run pending). `flux2_smoke._backend_config` now passes the five reference values (mypy src win32+linux clean).
- **NEXT:** final lint pass, 3-10 mutants, completion report, clean `.tmp/r3ec`, stop runners by PID.

### Attempt 2 progress (implementer; fix round after both RETURN reviews)

- Design decided: (F1) numerals: `read_word_numerals` keeps ALL values as if every language were enabled and only sets `complete=False` when a disabled reader found a value (strictly monotone: complete_subset => complete_all, values equal); `phrase_value`/`numeral_prefix` read every lexicon again. Gate: vetoes (index heads, pairs, compounds, subject prepositions) are built from every table language; a gate language switch is non-monotone (preposition stops also make a word "plain"), so `enabled_languages` leaves keyword_gate.json (schema v2); coverage = table rows. (F2) bind canonical content digest (`digest` field in each file, verified at load) into every implementation hash list that names a consumer module. (F3) root-relative loading with containment via `paths.resolve_project_path`. (F4..F6) see PM message.
- Scratch dir for this round: `.tmp/r3ec2` (delete at the end).

#### Attempt 2 coding progress (checkpoint)
- DONE (source): `language_tables.py` rewritten (root-relative via `paths.resolve_project_path`, `digest` verified, NFC, "en" required, gate schema v2 without `enabled_languages`, `language_data_binding_bytes`, seal CLI); data files sealed; gate vocabulary lazy `Vocabulary`/`_vocabulary()` over every table language; `count_numerals.read_word_numerals` monotone (disabled reader value => incomplete; claims `phrase_value`/`numeral_prefix` ignore the enabled set); `cli.main`/`load_runtime_settings` configure the root; `llama-build` flags required for source builds (host profile key `llama_build_timeout_seconds`, 1800 kept); hash sites extended (flux2_private_http, gemini_reference_smoke, images_edit_served_evidence, qwen21_qualification) + `language_tables.py` added to their file lists.
- TODO: import lines in the 4 hash modules; wp9 script; wp8 comment; conftest root; tests (rewrite 2 weak, Hypothesis, MR1/MR3, digest/path/NFC/en/identity); docs (configs/README, REQUIREMENTS R-255, R3-auto-add note, editors.md, scripts/README); lint/mypy/tests/mutants; final report. Scratch: `.tmp/r3ec2` (delete at the end).

#### Attempt 2 coding progress (second checkpoint)
- DONE: all source, data, doc edits (configs/README, REQUIREMENTS R-255, scripts/README), tests (rewritten `test_language_tables.py` incl. Hypothesis, MR1 in `test_explicit_config_r255.py`, MR3 in `test_composite_transforms.py`, `test_cli.py` required-flag tests), ruff format/check, flake8, mypy win32+linux (clean), mutants MU1-MU8 + MR1 + MR3 on `.tmp/r3ec2/mut`.
- TODO: read the focused-chunk result (`.tmp/r3ec2/out2.txt`), fix failures, final report block below, delete `.tmp/r3ec2`.

### Attempt 2 completion report (fix round after both RETURN reviews)

**Result.** All findings of `R3_EXPLICIT_CONFIG_REVIEW_CLAUDE.md` and `..._GEMINI.md` fixed in one attempt, by bug class.

| Finding | Class and fix | Sibling forms probed |
| --- | --- | --- |
| Opus F1 / Gemini F1 (disable weakens) | Non-monotone switch. The gate has no language switch: every table language contributes its vetoes (index heads, pairs, compound tails, subject prepositions). `read_word_numerals` always reads every reader and returns the full values; `complete` is False when a disabled reader found a value or the restricted spaced reading differs; claim readers (`phrase_value`, `numeral_prefix`) ignore the set. | `_head_scope`, `_veto_scope`, `_joined_reference`, `_subject_preposition`, the `_EXACT_*` sets, `_char_numeral` and character-script readers (th/ko/ja tested), `reads_target`, `mask_foreign_numeral_runs` (read all languages, unchanged). Hypothesis: `sub.complete => full.complete` with equal values over reader subsets; the gate vocabulary only grows with rows and no numeral subset changes a veto. README, R-255 row and the two weak tests rewritten. |
| Opus F2 (evidence binding) | Each file carries a `digest` (canonical JSON sha256, EOL- and platform-independent) verified at load; `language_data_binding_bytes` / `language_data_bindings` append the digests to every implementation hash whose list names a consumer module, and `language_tables.py` joins those lists. | All five hash sites (flux2_private_http, gemini_reference_smoke, images_edit_served_evidence, qwen21_qualification HTTP list, wp9 manifest). Qwen BASE/SERVICE lists name no consumer module, so they do not change. |
| Gemini F2 / Opus F3 (path) | Files resolve against the configured project root via `resolve_project_path` (containment, `..`, foreign drive, links); the CLI and `load_runtime_settings` configure the root; the autouse test fixture re-points it. | Loader defaults, `cli.main`, config loader, wp9 script, conftest. |
| Gemini F3 / F4, Opus F4-F6 | NFC in `parse_word`; `en` rows required and `all_forms("en")` guarded; MR1 and MR3 tests added; `wp8_grounding` comment corrected; llama-build flags required (host key `llama_build_timeout_seconds`). | Other CLI flag defaults: none left for material choices. |

**Evidence changes.** `runtime_config_sha256` and the nine golden pins are unchanged. These implementation hashes change (they bind the tables now): FLUX private HTTP, Gemini reference smoke, images-edit served, Qwen 2.1 HTTP evidence, and the WP9 diagnostic manifest. Approved evidence recorded before this change is stale for those hashes.

**Checks (once, final bytes).**
- `ruff format --check src scripts tests/unit/test_cli.py tests/unit/test_language_tables.py`: `310 files already formatted`. `ruff check`: `All checks passed!`. flake8 on changed src: clean. mypy strict win32 and linux on the 12 changed src files: `Success: no issues found in 12 source files` (both).
- Pytest via test_slot, `-n 2`: 4758 passed, 9 skipped (count, gate, retrieval, auto-reference, evidence-hash, FLUX, Gemini, served, Qwen21, vast, wp10, composite files plus `test_language_tables.py`); 1169 passed, 2 skipped (registry, attestation, vast remote, config, wp8, cli, r255, composite); wp9 + wp8: 118 passed after one fix (a manifest root without data files records no binding, as a missing source is omitted). Hypothesis `explore` profile on the 3 property tests: passed. Full suite not run (Ubuntu CI is canonical).
- Mutants (scratch copy in the `git ls-files` layout, focused tests, 10): MU1 digest check off KILLED; MU2 containment off KILLED; MU3 NFC off KILLED; MU4 disabled numeral reader no longer incomplete KILLED; MU5 gate reads only `en` KILLED; MU6 unguarded `en` KILLED; MU7 flux binding removed KILLED; MR1 KILLED (replay); MR3 KILLED (replay). MU8 (CLI required-flag check removed) SURVIVED as equivalent: `LlamaBuildConfig` refuses `None` jobs and deadline the same way, the check only gives the clearer message.

**Literal classification (changed path).** Schema names and `REQUIRED_GATE_LANGUAGE="en"`: protocol-bound; relative data paths: protocol-bound (the root is configurable); `llama_build_timeout_seconds` 1800: configurable; `maximum=86_400` in the host parser: safety-bound; decision 35 value: kept in every profile (configurable allowlist). Defects: none.

**PM flags.** (1) The gate has no language switch, so `enabled_languages` left `keyword_gate.json` (schema v2); `numerals.json` keeps it. (2) Non-CLI entry points that hash evidence or read tables must call `configure_language_data_root(root)` first, else `LanguageTablesError`. (3) The Vast host profiles gained a required key (ignored local host profiles need `llama_build_timeout_seconds`). (4) `--build-jobs` and `--build-timeout-seconds` are now required for source builds.

**Handoff.** Current status: attempt 2 complete in the worktree, no git writes. Already done: everything above; `.tmp/r3ec2` removed. Next agent: review the delta only (each listed finding fixed, no regression), run Ubuntu CI. Must not be repeated: the focused chunks and mutants above on unchanged bytes.

### Attempt 3 completion report (fix round after the delta re-review `R3_EXPLICIT_CONFIG_REREVIEW_CLAUDE.md`)

**Result.** N1 (P2), R1, N3, N2 and the batch flake are fixed in one attempt, by bug class. Worked on HEAD `76cc9c03` (contains the batch merge `15ffe1c0`). No git writes.

| Finding | Class and fix | Sibling forms probed |
| --- | --- | --- |
| N1 (P2) package-wide identities miss the tables | Evidence identity that covers code but not the data the code reads. `image_generation.implementation_digest` now adds `language_data_bindings(closure file names)` to its per-file dict; `wp8_evaluation.implementation_closure` hashes `configs/languages/{keyword_gate,numerals}.json` under the root (null when absent, link refused), as it does for prompts; `reviewed_placement.placement_implementation_sha256` binds both digests (the per-file package hash stays cached in `_placement_package_entries`, the bindings are read per call so a new root takes effect). | Programmatic sweep of every module-level list or tuple naming a consumer module (`count_numerals`, `auto_reference_safety`, `generation_keyword_gate`, `generation_index_heads`, `generation_retrieval`, `language_tables`): only the five already bound sites. Sweep of every whole-package hash (`glob`/`rglob` of `*.py` plus `read_bytes`): exactly the three above. Hashes of lists without a consumer module (editor, embedding, FLUX smoke, Gemini smoke, WP10, Qwen BASE/SERVICE) read no table and stay unchanged. |
| R1 (CI red) | Stale fixture. `test_auto_reference_release_gate.py` builds the settings with `make_gemini_editor_settings(max_safe_transport_attempts=2)` (the factory holds the committed-profile values). | The only other `GeminiEditorSettings(` call in tests is the factory. The two release-gate tests pass. |
| N3 (second root) | The tables are cached for one root and dropped when another root is named (pre-existing; now tested: root A, root B with other numerals, back to A). A second root without the files used to keep root A silently; `configure_language_data_root_if_present` now logs `language_data_root_unchanged requested_root=... configured_root=...` and still returns False. Refusing was rejected: the tests load profiles from table-less temp roots by design. | In-process two-root paths: `configure_language_data_root`, `_if_present`, `load_runtime_settings`, `cli.main`, wp9 `_language_data_bindings` (returns `{}` for a table-less root). |
| N2 (surviving MA, MB) | Coverage gap. `test_load_runtime_settings_names_the_language_root_of_the_project_it_loads` and `test_the_cli_names_the_language_root_of_its_project_root_before_a_command_runs` start from the repository root (conftest) and require the project's own root afterwards. | Same call in `wp9_gemini_diagnostic` is covered by its own test (attempt 2). |
| Batch flake `test_new_seed_without_room_or_range_is_refused` | Unseeded randomness in a test. It monkeypatches `pipeline_module.secrets.randbelow` to `starts - 1`; no runtime change. | Other `secrets.randbelow` users in the reseed tests already script it. |
| N4, N5 | N5: the always-true assertion is now `both == gate_bytes + numerals`. N4 (late refusal above 7200 s) is left as a P3 residual; the host parser bound is a safety bound and the build refuses clearly. | |

**Tests added** (`test_language_tables.py`): a re-sealed edit of either table changes all seven identities (FLUX private HTTP, Gemini reference smoke, served micro-batch, Qwen 2.1 HTTP, generation digest, placement, WP8 closure) and restores them when the root returns; the committed root gives the same six digests as a byte-different base project (digests are content-based); the WP8 closure hashes the two files and records null for a missing one and refuses a link (skipped where links are unavailable); an unconfigured root stops the generation and placement identities (`not configured`); second-root tables and the warning; the `load_runtime_settings` and `cli.main` root tests.

**Evidence changes.** Newly stale because the table digests are now bound: generation-service qualified evidence (`image_generation.implementation_digest`, also used by `flux2_operations` and `flux2_global_edit_qualification`), frozen WP8 runs (`implementation_closure`), reviewed placement proposals (`placement_implementation_sha256`). Already stale from attempt 2: FLUX private HTTP, served micro-batch, capacity-one and global-edit, Gemini reference smoke, Qwen 2.1 HTTP, WP9 manifests. Unchanged: Qwen 2.1 BASE/SERVICE lists, `runtime_config_sha256`, the nine golden pins. `placement_implementation_sha256` now needs the language root before every call (it raises `LanguageTablesError` otherwise; production entry points configure it).

**Checks (once, final bytes).**
- `ruff format --check src tests scripts`: `867 files already formatted`. `ruff check src tests scripts`: `All checks passed!`. flake8 on the 7 changed files: clean. mypy strict, `--platform win32` and `--platform linux`, whole `src`: `Success: no issues found in 283 source files` (both).
- Pytest via test_slot, `-n 2`: `test_language_tables`, `test_auto_reference_release_gate`, `test_generation_count_reseed`: 186 passed, 1 skipped (symlink); then 23 files (cli, config, r255, FLUX and image generation, global-edit qualification, index heads, reviewed placement and replan, WP8): `2017 passed`. The later wp8-link test was added after that run; it skips here and runs on Ubuntu CI.
- Mutants (in place, restored after each, focused `-k` tests): MN1 generation binding removed KILLED; MN2 placement binding removed KILLED; MN3 WP8 table hashing removed KILLED; MN4 (= MA) root setup removed from `load_runtime_settings` KILLED; MN5 (= MB) removed from `cli.main` KILLED; MN6 warning removed KILLED; MN7 WP8 link refusal removed: not killable on Windows (the link test skips), `not_run`, covered by Ubuntu CI. MR1, MR3, MU1-MU7 not replayed (unchanged bytes).

**Literal classification (changed path).** `language-data/...` binding labels: protocol-bound; relative table paths: protocol-bound (root configurable); the warning text is a log message, not a decision. Defects: none.

**Handoff.** Current status: attempt 3 complete in the worktree, no git writes, scratch removed (`.tmp/r3ec3`, `.tmp/flux2-gen`, `.tmp/tests`). Already done: everything above. Next agent: review the delta only (N1 three identities plus tests, R1, N3, N2, the flake test); Ubuntu CI is canonical. Must not be repeated: the focused chunks and mutants above on unchanged bytes. PM flags: stale approved evidence listed under Evidence changes; entry points must configure the language root before computing the placement digest.

## Attempt 3 addendum: N3r (fail-closed root switch)

- **Fix:** `language_tables.configure_language_data_root_if_present`. A newly named root without the two table files now drops `_ROOT` and the loaded tables (warning `language_data_root_dropped` with both roots) and returns False. The next table read raises `LanguageTablesError` ("not configured"); `load_runtime_settings` and `cli.main` never read the tables and keep working. Before: the warning only, root A's tables kept, and the WP8 closure for B recorded null while the gate still ran on A.
- **Bug class and sweep:** a stale module-level root surviving a root switch. Siblings checked: `configure_language_data_root` (a valid second root already replaces the tables; refuses on bad files), the three table-reading identities (`implementation_digest`, `implementation_closure`, `placement_implementation_sha256`) and the wp9 script (`{}` on False). All now fail or record consistently with the dropped root. `configs/README.md` (language data section) documents the behaviour.
- **Tests:** `test_a_second_root_without_table_files_stops_every_table_read_instead_of_keeping_the_first` (root A, then profile load from table-less B, warning asserted, five reads raise); the earlier first-root test renamed `..._a_root_without_files_drops_the_old_root`.
- **Mutant MN8:** remove the three drop assignments (old behaviour). KILLED, 2 tests fail; file restored byte-identical.
- **Checks (once):** focused `test_language_tables`, `test_cli`, `test_explicit_config_r255`: 157 passed, 2 skipped (symlink, Windows). Wider run of 12 families (config, wp8, wp9 script, image_generation, flux2, generation pipeline/acceptance/keyword, reviewed placement, placement): 7924 passed. ruff format/check, flake8 clean; mypy win32 and linux: 283 files clean.
- **Literals:** none added (the log event name is a diagnostic string, `test-only`/diagnostic).
- **Handoff:** Current status: N3r done, nothing open. Done: fix, test, mutant, docs. Next agent: re-review only `configure_language_data_root_if_present` and its two tests. Do not repeat: the wide run or the lint/mypy pass on unchanged files.
