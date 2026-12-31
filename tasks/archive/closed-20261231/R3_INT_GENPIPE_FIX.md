> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-GENPIPE-FIX: repair of the GEN-PIPELINE merge into the R3 integration branch

- **Role:** Developer (Sonnet 5.5, effort high). Worktree `r3-integration`, branch `r3-integration-20261008`, head `198dd6f` (merge of R3-GEN-PIPELINE into INT `9b2d54e`). `git add` only, no commit.
- **State:** done (attempt 2 after the PM ruling on Decision C), ready for review.

## Root causes and fixes

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| 1 | mypy: 3 `union-attr` | GEN-GEMINI widened the registry to `GeneratorSettings \| GeminiGeneratorSettings`; GEN-PIPELINE assumed every generator has `.client` | Decision A |
| 2 | `test_json_depth::test_closed_capability_inventory` | GEN-PIPELINE added 4 parser call sites, 3 of them unbounded stored-data decoders against the depth policy (`tasks/R3_DEPTH_POLICY_TASK.md`) | The 3 stored reads (`generation_jobs._load`, `read_verified_bundle`, `generation_pipeline._restored_verdict`) use `loads_bounded` / `validate_json_bounded` with `MAX_STORED_JSON_DEPTH`; 4 `BOUNDED` rows added to `tests/fixtures/r3_depth_inventory.json` (byte caps in each reason; LF kept) |
| 3 | 23 `test_evidence_hash_scopes` failures + the DINO-isolation invariant | `cli.py` (`generation-run`) and `correction_production.py` (`_mount_generation_pipeline`) imported the pipeline, so the import closure of the 5 qualified scopes grew by 13 modules incl. `dino_identity_client` | **Decision C (PM ruling): the scopes are not widened.** Attempt 1's list additions and DINO allowance are reverted (the 4 scope modules and `test_evidence_hash_scopes.py` equal HEAD/`9b2d54e`). The pipeline is mounted from a new composition module outside every scope (below) |
| 4 | 24 `test_gemini_generator` failures | GEN-PIPELINE made `AutoBundleRights` carry `license_id`, `rights_holder`, `attribution_duties`; the GEN-GEMINI test helper built it without them | Helper passes `None`, `None`, `()` (test-only) |
| 5 | 34 `test_correction_production` + 2 `test_qwen_prompt_preflight` failures (pre-existing at `9b2d54e`) | R3-VAST-READY a2 (`f7efce4`) made `reference_floor_size` read `contract.algorithm_revision`; the test doubles `SimpleNamespace(condition_resolution=...)` lack it. `test_qwen_prompt_preflight` had a second stale double: production now trusts only `ReferenceImageEvidence` instances (`_qwen_reference_sizes`), the doubles were `SimpleNamespace(data=...)` | Doubles fixed (`algorithm_revision=QWEN_PROMPT_ALGORITHM_REVISION`; a `_evidence()` helper builds real `ReferenceImageEvidence`); no production change |
| 6 | `test_reference_generation::test_unknown_profile_failure_is_unchanged` (pre-existing) | The test expected `configs/external-sglang-qwen-image-2-1.example.yaml` to fail loading; that profile loads since R3-GEN-PIPELINE edited it (+34 lines; the exact earlier failure was not analysed) | Test now loads an absent profile (`configs/no-such-profile.yaml`) for the unknown-profile refusal |

## Decision A (PM decision pending user review): Gemini generator in the job pipeline

- **Chosen:** refuse, not wire. Wiring is a feature (`tasks/R3_GEN_GEMINI_TASK.md` lines 50/54/176: `rights_checked` cannot be fed end to end because generation retrieval allows only a local destination; `GeminiReference` objects, one `job_id` and Gemini-family prompt enhancement are pipeline duties; the adapter is all-or-nothing with its own ledger).
- **Behaviour:** `GenerationPipelineSettings` validation refuses an `enabled` pipeline that registers an **enabled** Gemini generator: `generation_pipeline_gemini_unsupported: ... (follow-up R3-GEN-GEMINI-PIPELINE-WIRING)` (`GEMINI_PIPELINE_UNSUPPORTED`). A disabled pipeline or disabled entry still loads. Run-time guards: `ReferenceGenerationClient.from_resolved` raises `GenerationError("generator_kind_unsupported", 503)`; `ProductionGenerationStages._binding` and the `clients` factory raise `StageFailureError("generator_unavailable")`. Committed profiles register no Gemini generator; no live call, no credential opened.
- **Follow-up:** `R3-GEN-GEMINI-PIPELINE-WIRING`.

## Decision C implementation: generation entry outside the qualified scopes

- New `src/image_correction/generation_entry.py` (in no scope closure): `mount_generation_pipeline` (the former `_mount_generation_pipeline`), `generation_run` (the former `_generation_run`), `install()` and `main()`. Heavy pipeline imports are inside the functions.
- `correction_production.py`: `ProductionAppContext`, `register_production_app_extension`, `apply_production_app_extensions`; called where the mount was. **Fail closed:** an enabled `generation_pipeline` without the registered `generation_pipeline` extension raises `CorrectionProductionError("generation_entry_not_loaded")`; it never drops the routes silently.
- `cli.py`: `register_command_extension`; the `generation-run` parser stays, its handler is the registered one, otherwise prints `{"status":"failed","reason":"generation_entry_not_loaded"}` and returns 2.
- Entry points: `__main__.py` and the `image-correction` script (`pyproject.toml`) now call `generation_entry.main`, which installs and then runs `cli.main`. **A reinstall of the package is needed for the changed console-script target (not done here).** Anything that calls `cli.main` or `correction_production_from_settings` directly (not via these entries) must call `generation_entry.install()` first.
- Tests: `test_generation_pipeline_wiring.py` (mounts through `apply_production_app_extensions` + `install()`; new: missing entry is a setup error, disabled needs none; new: `correction_production.py` / `cli.py` import no generation module), `test_generation_run.py` (via `generation_entry.main`; new: unloaded entry fails closed).

### Scope proof

`test_evidence_hash_scopes.py` is unchanged from `9b2d54e` and passes (closure equality and DINO isolation). File lists of all five scopes are identical at both commits. The **combined implementation hashes are NOT equal** and cannot be: 9 in-scope files differ in content from `9b2d54e` (computed with `images_edit_qualification.implementation_sha256` over each scope's file list):

`config.py`, `image_generation_client.py`, `auto_reference_client.py`, `correction_jobs_api.py`, `knowledge_auto_bundles.py` (GEN-PIPELINE's functional changes: settings, bundle v3, API), plus `cli.py`, `correction_production.py`, `reference_generation.py`, `generation_registry.py` (merge changes plus this fix).

| Scope | `9b2d54e` | now |
|---|---|---|
| gemini-reference | `70a4a083a03c58511d9589a87dc1991d448906f83fb8618211840f96a6074d21` | `516af91ee4fa54badbb443ba1116846855b4456975dfd221cec7246ce0506dd3` |
| flux-http | `caf0acad72638bb879807dce4291ed10809dbec318d8138a8c9566100c4858b0` | `190b54e94c81ce27d404546857a213be5e5e1ea6f256f5e42dfe6e3e5041ec7b` |
| qwen-http | `d8ec741ebeda5e4ff68bf48975fac5d3e10f5162336fd132947278857dec91ac` | `76dbb76dd67467bfc42fc4ec6f01fcf9501f383fe5c817bf4894be6fb8105b3b` |
| served | `b47a553e006a474a651f70878d0134f7b6dff5c64d3d3fee1efbf35510b2104d` | `dace21c2a9d1126c02e90cf222254f9d90976251e85f194fc22836f5cae7d430` |
| capacity-one | `a82b0bcad48380bf49e52f1cdb36043221ab99153a7efc9425d9f0b86b928261` | `79c0cadfb717212c7e2fcc6c58c63b077594d8cb7e5125571584f8e54bd14eaa` |

**PM question:** hashes bind file bytes, so any merge of GEN-PIPELINE (or GEN-CONFIG-style config changes) into `config.py` changes them; equality at `9b2d54e` would need those files reverted. The scope *membership* (no new module) is what the entry design preserves. If hash equality is required, the qualified routes must be requalified or the five functional files kept out of the merge.

## Configuration audit delta

| Value | Configuration path | Validation | Example/profile | Test | Class |
|---|---|---|---|---|---|
| Refusal of enabled Gemini in an enabled pipeline | `generation_pipeline.enabled` x `generation_pipeline.generators.<id>.enabled` (`kind: gemini`) | `GenerationPipelineSettings.registry_is_consistent` | overlay comment (pipeline stays `false`) | `test_an_enabled_pipeline_refuses_an_enabled_gemini_generator_until_it_is_wired` | protocol-bound |
| Stored JSON depth (store record, bundle, verdict) | none (`MAX_STORED_JSON_DEPTH` = 64) | `loads_bounded` / `validate_json_bounded` | n/a | `test_closed_capability_inventory` | protocol-bound |
| Extension names `generation_pipeline`, command `generation-run` | none | registry lookups, fail closed | n/a | wiring and run tests above | protocol-bound |
| No setting, default or profile byte changed | `configs/dev.yaml`, `configs/linux-h200.yaml` untouched | | | golden digests not recomputed | n/a |

## Remaining pre-existing failures (also at `9b2d54e`; left for a separate task, one line per root cause)

| Root cause | Tests |
|---|---|
| `TorchPrecisionError: unsupported_precision_baseline: process does not own this policy` (local editor needs an owned torch precision policy that the test process does not set up; R3-PREC) | `test_qwen_condition_size.py` (37) |
| `OpenAI Images route evidence is unavailable or invalid` / served qualification report "stale or invalid: recorded listener settings are invalid" for `flux2-klein-images-edit` (committed evidence no longer matches the settings/code) | `test_b3_tls_qualifier.py` (3) |
| `automatic_reviewed_fork_unavailable` -> "placement acceptance refused" in the automatic review-mode flow | `test_r3_semantic_attestation.py::test_r3_automatic_review_mode_never_completes_a_placement_child` (1) |
| Server job-state field set gained `candidate_review_mode`; the wp8 parity constants do not list it | `test_wp8_live_io.py::test_parity_constants_equal_the_server_code` (1) |

(The first two causes are from the reported error lines; their deeper origin was not analysed.) `test_automatic_config` / `test_config::test_b3_acl_all_tracked_runtime_profiles_still_load` failed only in a `git archive` copy (ignored files absent) and pass in the worktree.

## Checks

Runner: slot limiter, `-n 2`, `-p no:cacheprovider`, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = worktree `src`, temp under `<worktree>/.tmp/pm-int`.

| Check | Result |
|---|---|
| `mypy src` | `Success: no issues found in 249 source files` |
| `ruff check src tests scripts` | `All checks passed!` |
| `ruff format --check src tests scripts` | `695 files already formatted` |
| Delta set (pipeline, jobs, auto_reference_client, retrieval_service, correction_production, automatic_config, config, r3_gen_8gb_profile, json_depth, off_golden, integration_union, dispatch_cost) + gemini_generator, evidence_hash_scopes, generation_registry, reference_generation, qwen21_qualification, images_edit_served_evidence, flux2_private_http, gemini_reference_smoke, private_flux_evaluation, cli, generation_run, sprint4_cli, wp8_live_process, correction_jobs_api, b3_correction_setup, qwen_prompt_preflight, openai_images_production_and_geometry | `2128 passed, 17 skipped, 0 failed` (skips: e.g. Qwen processor absent) |
| Earlier wider sweep (85 files referencing merged modules, attempt 1) | all failures other than `test_evidence_hash_scopes` fail identically at `9b2d54e` and are listed above |
| Golden digests | not recomputed: no profile byte changed |
| Mutants | `not_run`: small guards and a registry indirection, each pinned by a focused test |

No process left running; no `.git` write; no live or Gemini call; scratch (`.tmp/pm-int`, baseline copy) removed at handoff.

## Next agent

- **PM:** triage Decision A and the hash question above; reinstall the package for the console-script change; assign `R3-GEN-GEMINI-PIPELINE-WIRING` and the four remaining pre-existing groups.
- **Must not be repeated:** baseline comparisons at `9b2d54e`; the scope-closure analysis.

## Acceptance (PM, 2026-10-10)

Gemini review PASS (	asks/R3_INT_GENPIPE_FIX_REVIEW_GEMINI.md). Residuals (P3): FINDING-01 no public reset for the extension registries (tests use monkeypatch); FINDING-02 targeted mutants not run on the guard lines (decision 110 gap, recorded); FINDING-03 workspace lacked pyproject.toml (review tooling, diff read instead). Scope hashes: PM decision pending user review, requalify the 5 scopes in the final GPU batch.
