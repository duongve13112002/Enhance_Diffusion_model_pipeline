> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP9-A: Explicit Per-Stage Gemini Diagnostic VLM Provider

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP9-A, explicit per-stage `diagnostic` VLM provider for the Gemini diagnostic (plan steps 1-2 of the WP9 section in [R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md)). CPU implementation only.
- **Responsible role:** AI Engineer (delegated implementer).
- **Task difficulty and assigned model:** hard; Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-high.md`.
- **Reasoning effort and reason:** high. The change adds a paid cloud path next to the Qwen-first stages, so budget accounting, fail-closed persistence and profile gating must be exact.
- **Preloaded skills:** `config-audit`, `handoff-report` (and `gpu-live-run`, loaded but not used because no live run is in scope).
- **Objective:** add an explicitly labelled, evaluation-only `diagnostic` provider selection per VLM stage (planner, audit, verification) that sends the same prompt revision, images and schema that Qwen receives to Gemini `gemini-3.1-flash-lite`. It records durable, labelled evidence under a hard per-host paid-call cap. It is never a production fallback.
- **Current status:** implementation complete on CPU; live run not performed (see the completion report).
- **What was already done:** WP10 made per-stage Qwen request settings explicit (`vision.stage_overrides`, thinking and budget). N026 recorded the five case findings. User decision 18 approved at most 15 logical paid calls to `gemini-3.1-flash-lite` (five cases times three stages), one physical attempt each, no retry, in a separate diagnostic budget role.
- **Scope and affected files:** `src/image_correction/config.py`, `src/image_correction/gemini_call_ledger.py`, new `src/image_correction/vlm_diagnostic.py`, new `scripts/wp9_gemini_diagnostic.py`, new `configs/evaluation/wp9-diagnostic-cases.yaml`, every tracked runtime profile, the ten ignored `configs/evaluation/*.local.yaml` profiles (scripted, backed up under `.tmp/wp9/local-backup/`), tests and documentation.
- **Expected output:** validated configuration, the provider-neutral stage client, durable cap accounting, the driver with `--dry-run`, CPU tests, documentation and this record's completion report.
- **Acceptance criteria:** the brief's gates (full CPU suite with coverage at least 86.77 %, ruff, ruff format, flake8, mypy, every profile loads, `git diff --check`, LF endings, AGENTS.md and CLAUDE.md identical, `runs/` top-level count unchanged at 162).
- **Constraints and security cautions:** no paid or cloud call, no GPU, no model download, never read `.secrets/`, no commit, no heredoc or in-place `sed`, mutants only on an isolated copy under `.tmp/wp9/`, stop everything started, leave other projects' processes alone.
- **What must not be repeated:** the WP10 per-stage settings work and the N026 case analysis.

### Configuration impact

A new top-level section `vlm_diagnostic` in `RuntimeSettings` (`src/image_correction/config.py`). Every YAML profile must declare the key (`load_runtime_settings` refuses omission). `configs/dev.yaml` carries a complete disabled block; every other tracked runtime profile declares `vlm_diagnostic: null`; the ten ignored local profiles gain the same `null` line by script.

| Setting | Meaning | Validation |
|---|---|---|
| `enabled` | turns the diagnostic arm on | strict bool; `true` needs `policy.allow_cloud`, a vision profile, no `correction` section, no standalone `service_profile`, and a profile file under `configs/evaluation/` named `*.local.yaml` |
| `purpose` | `evaluation_only` | literal |
| `data_boundary` | `third_party` | literal |
| `provider` | `gemini_developer_api` | literal |
| `model` | `gemini-3.1-flash-lite` | required literal, no default |
| `thinking_level` | Gemini thinking level | required; `minimal`, `low`, `medium`, `high` |
| `api_key_file` | credential path | direct child of `.secrets/`; shares the `("provider", "gemini")` key owner |
| `max_paid_calls` | durable logical-call cap | 1..15 (15 is the user-approved ceiling, safety-bound) |
| `transport_retries` | automatic retries | exactly `0` (exact type) |
| `max_attempts_per_call` | physical attempts per logical call | exactly `1` (exact type) |
| `call_ledger_path` | durable diagnostic ledger | under `.tmp/` or `runs/`; distinct from `requirement_planner.gemini_call_ledger_path` |
| `ledger_busy_timeout_ms` | SQLite busy timeout | 1..60,000 |
| `request_timeout_seconds` | per-call deadline | (0, 600] |
| `max_response_bytes` | reply bound | 1..1,048,576 |
| `max_output_tokens` | Gemini output cap | 1..65,536 |
| `max_total_image_bytes` | inline image bound per call | 1..20,971,520 (Gemini inline request limit, protocol-bound) |
| `sampling_temperature` | optional temperature | required key; `null` or 0..2 |
| `response_format_mode` | `provider_json_schema` or `prompt_only` | literal |
| `evidence_directory` | evidence root | under `runs/` |
| `stage_providers.{planner,audit,verification}` | per-stage provider | `configured_vision` or `gemini_diagnostic`; enabled needs at least one Gemini stage, disabled needs none |

Profiles: `configs/dev.yaml` (disabled block), `configs/linux-h200.yaml` and every other tracked runtime profile (`null`), the ten local profiles (`null`), and the driver-generated `configs/evaluation/wp9-<label>.local.yaml` (enabled). Not runtime profiles: `configs/evaluation/sprint4-cases.yaml`, `configs/hosts/gpu-host.example.yaml`.

Unchanged: the Qwen-first rule, `requirement_planner.gemini_fallback` semantics, every production service composition. `config.py` is hashed by the FLUX private-HTTP and Qwen21 HTTP evidence scopes, so those bindings become stale (reported, not re-bound).

Required tests: cap exceeded, `allow_cloud` false, production profile refusal, retries not 0, missing credential, schema mismatch recorded as a failure, plus the non-default override rows in the audit table.

## Completion report (2026-09-26)

**Current status:** CPU implementation complete and tested. No live run was performed: no Gemini call, no Qwen server, no GPU and no credential access. Nothing is committed. Live evidence is `not_run`.

### What was done

- **Configuration** (`config.py`): the `vlm_diagnostic` section, as described in Configuration impact. `load_runtime_settings` refuses a profile that omits the key, and refuses an enabled block outside an ignored `configs/evaluation/*.local.yaml`. `RuntimeSettings.validate_vlm_diagnostic` enforces `allow_cloud`, vision, no correction, no service profile and a ledger distinct from the planner's. `resolve_runtime_settings` resolves the credential path (never reads it) and the component paths `vlm_diagnostic_call_ledger` (`.tmp/` or `runs/`) and `vlm_diagnostic_evidence` (`runs/`).
- **Budget** (`gemini_call_ledger.py`): a new `GeminiCallRole.DIAGNOSTIC` with a `diagnostic_limit` keyword (1..15, safety maximum `GEMINI_DIAGNOSTIC_CALL_SAFETY_MAXIMUM = 15`). Without a configured limit the role is refused. The planner and image-edit roles are unchanged.
- **Stage client** (`vlm_diagnostic.py`, new):
  - `VlmStageRequest` is the one immutable prompt, image and schema object sent to every arm.
  - `project_gemini_response_schema` maps the stage schema onto the documented Gemini subset and refuses anything else before budget is reserved.
  - `GeminiDiagnosticStageClient` makes one no-retry SDK call per stage, in this order: routing check, local checks, credential load, reservation, attempt claim, call, settle, evidence.
  - `run_qwen_stage` runs the Qwen arms through a leased `QwenClient`.
  - `evaluate_reply` is the one shared parse-and-validate path.
  - `DiagnosticEvidenceWriter` writes exclusive-create JSON records and raw reply files under `runs/`.
  - Planner, audit and verification builders reuse the production prompt renderers and validators.
  - Case loading and `plan_diagnostic` complete the module.
- **Driver** (`scripts/wp9_gemini_diagnostic.py`, new): `profile` and `run` (`--dry-run`, or `--confirm-live --confirm-paid-calls N`). The run writes a manifest, including when it aborts.
- **Cases** (`configs/evaluation/wp9-diagnostic-cases.yaml`, new, tracked): vi-mug, json-lake and zh-mug (findings) plus xml-umbrella and tags-mug (controls), with stored sources under `runs/`. No verification candidates.
- **Profiles:** `configs/dev.yaml` has a full disabled block. The 25 other tracked runtime profiles declare `vlm_diagnostic: null`. The 10 ignored local profiles got the same line by script, with backups in `.tmp/wp9/local-backup/`.
- **Docs:** `configs/README.md`, `scripts/README.md`, an N029 addendum and its index row, `implementation-notes.md`.
- **Tests:** `tests/unit/test_vlm_diagnostic_config.py`, `tests/unit/test_vlm_diagnostic.py`, `tests/unit/test_wp9_diagnostic_script.py`.

### Decisions (PM decision pending user review)

1. An enabled block is accepted only from an ignored `configs/evaluation/*.local.yaml` profile. It is refused next to a `correction` section or in a standalone service profile. `linux-h200.yaml` declares `null`, and a production-shaped file cannot enable it.
2. The credential is loaded before the reservation, so a missing key spends no budget. Local rejections (schema projection, image budget) also spend nothing.
3. One stable ledger path (`./.tmp/gemini-diagnostic-call-ledger.sqlite3`) is used for every run on a host, so the 15-call cap spans runs. Deleting the file resets the count.
4. The default `response_format_mode` is `provider_json_schema`, for parity with Qwen's grammar. `pattern` and the other undocumented constraints are dropped from the provider schema, and the shared local validator still enforces them. N010 recorded an HTTP 400 risk for provider schemas; `prompt_only` is the configured alternative.
5. The audit arm uses the observation-first audit (`OBSERVATION_AUDIT_V01`) for all three arms.
6. No verification candidates are tracked: the stored white-mug SDXL candidates are blue-handle edits and do not fit these prompts. The plan is therefore at most 10 Gemini calls (planner and audit for five cases), not 15. Choosing candidates needs a user or PM decision.
7. The audit and verification input ledger follows a fixed precedence: the structured ledger if complete, then Qwen off, then Qwen on, then Gemini. It never depends on which arm looks best.
8. The Qwen thinking budget is a required CLI flag (1024 per WP10). The thinking-off arm refuses a profile where any stage has thinking on (decision 21).
9. The driver runs stages sequentially. This is an evaluation driver, not a service; the order keeps inputs identical and the budget exact.

### Configuration audit

| Value or behavior | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained literal classification |
|---|---|---|---|---|---|
| Diagnostic switch | `vlm_diagnostic.enabled` | strict bool; gated by location, `allow_cloud`, vision, no correction, no service profile | `dev.yaml` (`false`), driver profile (`true`) | `test_an_enabled_block_loads_only_from_an_ignored_evaluation_profile`, `test_the_production_profile_refuses_an_enabled_block`, `test_enabled_block_requires_allow_cloud_and_no_correction`, `test_enabled_block_requires_the_vision_profile`, `test_a_standalone_service_profile_cannot_carry_the_block` | configurable |
| Key must be declared | every profile | `load_runtime_settings` refuses omission | all 36 profiles (26 tracked, 10 local) | `test_omitting_the_key_fails_at_load`, `test_every_tracked_runtime_profile_declares_the_key` | configurable |
| Purpose and data boundary | `purpose`, `data_boundary` | literals `evaluation_only`, `third_party` | `dev.yaml` | `test_identity_and_bounds_are_strict` | safety-bound |
| Provider and model identity | `provider`, `model` | literals `gemini_developer_api`, `gemini-3.1-flash-lite`; no default | `dev.yaml` | `test_identity_and_bounds_are_strict`, `test_every_setting_is_explicit` | artifact-bound (user decision 18) |
| Thinking level | `thinking_level` | `minimal`/`low`/`medium`/`high`, required | `dev.yaml` (`minimal`) | `high` in `test_gemini_receives_the_qwen_prompt_images_and_schema` (wire body) and the config override test | configurable |
| Credential path | `api_key_file` | direct child of `.secrets/`; key owner `("provider","gemini")` | `dev.yaml` | `test_credential_must_be_a_direct_secret_child`, `test_credential_shares_only_the_gemini_provider_owner`, `test_missing_credential_spends_no_budget` | configurable |
| Paid-call cap | `max_paid_calls` | 1..15 | `dev.yaml` (15) | `3` override; `test_paid_call_cap_is_bounded_by_the_user_decision`; `test_a_call_at_the_cap_is_refused_before_network`; `test_diagnostic_cap_holds_under_concurrency_and_across_stages`; driver over-cap refusals | configurable within the safety maximum 15 (safety-bound) |
| No retry | `transport_retries` | exactly int `0` | `dev.yaml` | `test_retries_must_be_exactly_zero`; `test_http_failures_make_exactly_one_attempt` | safety-bound |
| One attempt | `max_attempts_per_call` | exactly int `1` | `dev.yaml` | `test_attempts_per_call_must_be_exactly_one`; SDK `HttpRetryOptions(attempts=1)` asserted by the test factory | safety-bound |
| Durable ledger | `call_ledger_path` | `.tmp/` or `runs/`; differs from the planner ledger (normalized, case-folded) | `dev.yaml` | `runs/` override; `test_the_diagnostic_needs_its_own_ledger`; `test_ledger_and_evidence_paths_stay_in_project_storage`; `test_ledger_failures_fail_closed` | configurable |
| Ledger busy timeout | `ledger_busy_timeout_ms` | 1..60,000, strict int | `dev.yaml` (5000) | failing bounds `0`, `60001`, `True` in `test_identity_and_bounds_are_strict`; `2500` in `test_numeric_operational_bounds_accept_non_default_values` and `test_ledger_busy_timeout_override_loads_from_a_profile`; driver pass-through (`busy_timeout_ms=2500`) in `test_ledger_busy_timeout_reaches_the_ledger_and_open_failure_is_refused` | configurable |
| Request deadline | `request_timeout_seconds` | (0, 600], strict float | `dev.yaml` (120.0) | failing bounds `0.0`, `600.5`, `"45"`; `45.0` accepted; `test_non_default_deadline_and_output_cap_reach_the_wire` asserts the SDK HTTP timeout `45000` ms, the `asyncio.wait_for` deadline `45.0` and the recorded setting; `test_timeout_and_network_failures_settle_the_single_attempt` | configurable |
| Reply bound | `max_response_bytes` | 1..1,048,576 | `dev.yaml` | `100` in `test_oversized_reply_is_not_kept` | configurable |
| Output tokens | `max_output_tokens` | 1..65,536, strict int | `dev.yaml` (8192) | failing bounds `0`, `65537`, `2048.0`; `2048` accepted; `test_non_default_deadline_and_output_cap_reach_the_wire` asserts `maxOutputTokens: 2048` on the wire and in the evidence record | configurable |
| Inline image bound | `max_total_image_bytes` | 1..20 MiB | `dev.yaml` (20,971,520) | `test_unprojectable_schema_and_image_budget_are_rejected_locally` | configurable within the 20 MiB Gemini inline limit (protocol-bound) |
| Temperature | `sampling_temperature` | required; `null` or 0..2 | `dev.yaml` (`null`) | `0.3`/`0.4` overrides; `test_prompt_only_mode_sends_no_provider_schema` asserts the wire value; `null` asserts it is absent | configurable |
| Structured output | `response_format_mode`; driver `profile --response-format` | `provider_json_schema` or `prompt_only`; the driver option is a choice list | `dev.yaml` (`provider_json_schema`) | `test_prompt_only_mode_sends_no_provider_schema`; `test_profile_response_format_choice_and_disabled_planner_fallback` | configurable |
| Evidence root | `evidence_directory` | under `runs/` | `dev.yaml`; driver sets `runs/<root>/<label>/diagnostic-evidence` | `test_ledger_and_evidence_paths_stay_in_project_storage`; `test_evidence_write_failure_fails_closed`; driver label-mismatch refusal | configurable |
| Stage routing | `stage_providers.*` | `configured_vision`/`gemini_diagnostic`; must match `enabled` | `dev.yaml` (all `configured_vision`) | audit-only override; `test_stage_routing_must_match_the_switch`; `test_routing_is_explicit_per_stage` | configurable |
| Qwen thinking-on budget | driver `--qwen-thinking-budget` | positive; validated by the runtime adapter (below the output cap) | scripts README | `0` and `4096` refused; `1024` asserted in the plan and the built client | configurable (CLI) |
| Paid-call confirmation | driver `--confirm-live --confirm-paid-calls N` | exactly one mode; `N` equals the plan; ledger headroom | scripts README | `test_live_run_requires_explicit_matching_confirmation`, `test_live_run_refuses_label_mismatch_reused_label_and_spent_ledger` | configurable (CLI) |
| Evidence schema IDs, identifier regex, schema keyword lists, case-file bounds | `vlm_diagnostic.py` constants | - | - | projection and case-file tests | protocol-bound |
| `google-genai-2.23.0` runtime label | `VLM_DIAGNOSTIC_RUNTIME_REVISION` | aliases the planner label | - | recorded in every Gemini evidence record | artifact-bound |
| `nvidia-smi` probe timeout 5 s | driver `_GPU_PROBE_TIMEOUT_SECONDS` | metadata only | - | `test_gpu_probe_is_bounded_and_optional` | safety-bound (bounded probe) |
| Systemic-rejection stop (QA round) | driver `systemic_rejection` | 4xx provider failure, `rate_limited`, `credential_failure`, `budget_exhausted` stop; 5xx, timeout, refusal and schema failure continue | runbook | `test_a_systemic_rejection_stops_the_run_before_any_later_call`, `test_a_server_error_is_recorded_and_the_run_continues`, `test_systemic_rejection_classification` | safety-bound |
| Inline request bound (QA round) | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` (20 MiB, existing constant in `config.py`) | base64 images (4/3) plus labels, prompt text and provider schema | - | `test_inline_request_size_is_bounded_after_base64_inflation` | protocol-bound |
| Planner fallback in the generated profile (QA round) | `requirement_planner.gemini_fallback.enabled` | forced `false` by `profile` | generated `wp9-<label>.local.yaml` | `test_profile_response_format_choice_and_disabled_planner_fallback` | safety-bound |
| Dropped-constraint re-check (QA round) | `check_schema_constraints` in `evaluate_reply` | `pattern` (ECMA `$`), `minLength`, `maxLength`, `uniqueItems`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf`, with `type`/`anyOf`/`$ref`/`prefixItems` traversal | - | `test_dropped_schema_constraints_are_enforced_on_every_reply`, `test_gemini_and_qwen_are_judged_by_the_same_full_contract`, `test_schema_constraint_check_covers_the_dropped_keywords` | protocol-bound |

### Tests and gates

- **New tests:** three files with 110 tests. They use labelled test doubles only: the real google-genai SDK over `httpx.MockTransport`, and a scripted OpenAI-compatible Qwen transport.
- **Mutants:** 17 of 17 killed. They ran on an isolated copy under `.tmp/wp9/mutants/work` (`-o pythonpath=<copy>/src`, with an import-origin test in every run). No tracked file was mutated.
- **Full CPU suite:** 4,118 passed, 28 skipped, branch coverage 87.02 % (gate 86.77 %). `TEMP`/`TMP` were set to `.tmp/wp9/os-temp`, and `CUDA_VISIBLE_DEVICES` was not exported.
  - This measurement excluded the untracked WP12-B1 work in progress: `--ignore=tests/unit/test_images_edit_qualification.py`, and coverage omitted `images_edit_qualification.py` via `.tmp/wp9/coveragerc-exclude-wp12b1`.
  - An unfiltered run on the same tree gave 4,145 passed, 5 failed and 86.74 %. Four of the failures were in `test_images_edit_qualification.py`, and the coverage drop comes from that module. The fifth was a timing failure in `test_editor_service.py::test_short_caller_deadline_does_not_cancel_compatible_sibling`, which passed alone. `editor_service.py` was already modified by others before WP9 started.
  - The PM must re-measure once WP12-B1 lands.
- **Static checks:** at the final check, Ruff check on `src tests scripts`, Ruff format check, Flake8 and bare mypy were clean repository-wide.
  - An earlier run flagged only `src/image_correction/images_edit_qualification.py`, an untracked file that the concurrent WP12-B1 agent was still editing. WP9 did not touch it.
- **Repository hygiene:** all 36 runtime profiles (26 tracked, 10 ignored local) load. `git diff --check` is clean, the new files are LF, AGENTS.md and CLAUDE.md are identical, and the `runs/` top-level count is unchanged at 162.
- **Not run:** any live Gemini call, any live Qwen call, Linux CI.

### Stale evidence (expected)

`config.py` is inside the hash scopes of the FLUX private-HTTP and Qwen21 HTTP evidence. Those bindings now fail on the `config.py` hash and need re-binding or re-qualification. They were not re-bound here.

### Next agent (live run, user-run or PM-assigned)

Prerequisites:
- the user confirms the paid-call count;
- `.secrets/gemini.api-key` is present (user-created);
- the managed Qwen artifacts are verified;
- the GPU is free of other projects.

Commands:
1. `.venv\Scripts\python.exe scripts\wp9_gemini_diagnostic.py profile --base configs/dev.yaml --label <label> --output-root runs/wp9-gemini-diagnostic --gemini-stages planner,audit,verification`
2. `... run --config configs/evaluation/wp9-<label>.local.yaml --cases configs/evaluation/wp9-diagnostic-cases.yaml --label <label> --output-root runs/wp9-gemini-diagnostic --qwen-thinking-budget 1024 --dry-run`
3. `... run <same arguments> --qwen-thinking-budget 1024 --confirm-live --confirm-paid-calls <planned_gemini_calls from step 2>`

Then record the result from `runs/wp9-gemini-diagnostic/<label>/wp9-manifest.json` in N029.

**Must not be repeated:** the WP10 per-stage settings work, the N026 case analysis, the SDK surface verification (google-genai 2.23.0, recorded in the module), or a live run with a new label to "retry" the paid calls. The ledger cap spans runs.

## QA fix round (2026-09-26)

QA verdict: APPROVE WITH FIXES (agent review under PM delegation). `config.py` was not changed in this round; its diff is the one from the first round.

### Fixes

- **P1, systemic HTTP 400s:**
  - `scripts/wp9_gemini_diagnostic.py` stops the whole run at the first systemic Gemini rejection: a 4xx `provider_failure`, `rate_limited`, `credential_failure` or `budget_exhausted`.
    - `budget_exhausted` was added beyond the QA list because later calls could only be refused.
    - No later Gemini or Qwen call is made, and the Qwen pool is still stopped.
    - The manifest records `status: stopped_systemic_rejection`, `stop_reason` (case, stage, outcome, failure code), `unspent_planned_calls`, `remaining_ledger_slots`, `gemini_calls_dispatched` and `gemini_model_replies`.
    - The driver exits with code 3.
    - A 5xx, a timeout, a refusal or a schema failure is recorded and the run continues.
  - A mandatory one-call canary is documented here, in `scripts/README.md` and in N029.
  - `profile --response-format provider_json_schema|prompt_only` sets the mode per run. Without it the base value is kept, so the default is unchanged.
- **P2-a, the reduced schema hid failures:** `evaluate_reply` now runs `check_schema_constraints` for every arm. It checks the reply against the original schema's dropped constraints before the stage validator runs.
  - Python's `$` also matches before a trailing newline, so the pattern check treats `$` outside a class as `\Z`, matching the ECMA dialect.
  - The QA probe values (`The fox is "red".`, an embedded newline, and `back\slash`) pass the audit validator alone and are now `schema_invalid` for Gemini and for Qwen.
  - The wording in the module, `configs/README.md` and N029 was corrected.
- **P2-b, missing audit tests:** test-only changes, recorded in the three corrected audit rows above.
- **P3:**
  - **M5:** `test_the_service_profile_refusal_holds_when_reached_directly`. The standalone-section guard (`mode="before"`) refuses a service profile first, so the dedicated branch is defense in depth. It is exercised directly on a validated settings copy.
  - **M6:** `--confirm-paid-calls` above the plan is refused.
  - **P3-3:** `estimated_inline_request_bytes` bounds the request against the existing `GEMINI_INLINE_REQUEST_BYTE_LIMIT`. The estimate is 4/3 of the image bytes, plus labels, prompt and schema. An over-limit request is `request_rejected_locally` / `inline_request_too_large`, with no reservation. `config.py` was untouched.
  - **P3-4:** `paid_call_dispatched` is true only once the request is handed to the SDK.
    - A failure while building the request or the client is `local_request_error` with `paid_call_dispatched: false`.
    - The reserved slot is still counted and settled as `failed`.
  - **P3-5:** the manifest records ledger totals through `_finish_manifest`. A ledger error at the end is recorded as `ledger.error`, never raised past the manifest write.
    - A ledger that cannot be opened or read before any call is a preflight refusal (exit 2) with no manifest, like every other preflight refusal.
  - **P3-6:** six more sources are hashed in `IMPLEMENTATION_SOURCES`.
  - **P3-7:** the generated profile forces `requirement_planner.gemini_fallback.enabled: false`.
  - **P3-8:** the plan and manifest carry `parity_caveats` (per-arm output caps, `max_response_bytes`, notes), and N029 states them.

### Gates (QA round)

- **WP9 tests:** 177 in three files.
- **Mutants:** 28 of 28 killed on an isolated copy under `.tmp/wp9/mutants/work` (`-o pythonpath=<copy>/src`, with an import-origin test in every run). These are the first-round 17 plus 11 QA-round mutants.
  - `qa-base64-inflation-ignored` survived at first. The inline-size test now asserts the exact estimate, and a rerun killed it.
  - The copy was deleted afterwards.
- **Full CPU suite:** 4,183 passed, 28 skipped, branch coverage 87.07 % (gate 86.77 %).
  - WP12-B1's `test_images_edit_qualification.py` and `images_edit_qualification.py` are still untracked and in progress. They were excluded as in the first round (`--ignore` and `.tmp/wp9/coveragerc-exclude-wp12b1`).
  - `TEMP`/`TMP` were set to `.tmp/wp9/os-temp`, and `CUDA_VISIBLE_DEVICES` was not exported.
  - One test failed: `test_editor_route_profiles.py::test_correction_reaches_managed_editors_only_through_images_edit[configs/dev.yaml]`.
    - It expects the all-zero placeholder digest for the `sdxl-images-edit` route.
    - The concurrent WP12-B1 agent has meanwhile bound live evidence in `configs/dev.yaml` (`capability_evidence_sha256: 6fe487ca…`, under `runs/r2-wp12b1/`, and `batch_window_milliseconds: 100`).
    - That hunk is not WP9's and is outside this task's files. WP12-B1 or the PM must update the test or the binding.
- **Static checks:** Ruff check and Ruff format check on `src tests scripts`, Flake8 and bare mypy are clean.
- **Repository hygiene:** all 41 runtime profiles present now load, up from 36 because of files other agents added. `git diff --check` is clean, and the WP9 files are LF.
- **`runs/` count:** the top level is now 163. The added entry `runs/r2-wp12b1` belongs to the concurrent WP12-B1 run; WP9 created nothing under `runs/`. The first-round statement "unchanged at 162" was true only before that directory appeared.
- **Not run:** any live Gemini or Qwen call.

### Updated live runbook (supersedes the commands above)

The prerequisites are unchanged.

1. **Canary cases:** copy one case, for example vi-mug, from `configs/evaluation/wp9-diagnostic-cases.yaml` into an ignored `configs/evaluation/wp9-canary-cases.local.yaml`.
2. **Canary profile:** `.venv\Scripts\python.exe scripts\wp9_gemini_diagnostic.py profile --base configs/dev.yaml --label <canary> --output-root runs/wp9-gemini-diagnostic --gemini-stages planner`. The canary always uses `provider_json_schema` (user decision 42).
3. **Canary dry run:** `... run --config configs/evaluation/wp9-<canary>.local.yaml --cases configs/evaluation/wp9-canary-cases.local.yaml --label <canary> --output-root runs/wp9-gemini-diagnostic --qwen-thinking-budget 1024 --dry-run`. It must plan exactly 1 Gemini call.
4. **Canary live run:** the same `run` with `--confirm-live --confirm-paid-calls 1`. Then follow user decision 42. The canary is one planner call with `provider_json_schema`. If it returns a model reply, run the full plan with `provider_json_schema`. If it returns `http_400` or another schema-type 4xx, run the full plan with `--response-format prompt_only` (1 + 10 = 11 of the 15 slots). On `rate_limited` (429), `http_401`/`http_403` or `credential_failure`, stop and report to the user: changing the format cannot help. The driver prints this as `canary next step: ...` and records it as `next_step` in the canary manifest.
5. **Full run:** a new profile with `--gemini-stages planner,audit,verification`, adding `--response-format prompt_only` only when the canary's next step says so. Dry run it, then run it live with `--confirm-paid-calls <planned>`.
   - The run refuses if the canary slot plus the plan exceed 15. With the current plan that is 1 + 10 = 11.
6. **Record the result** in N029 from the full-run manifest, including `parity_caveats`.

### Handoff (QA round)

- **Current status:** REVIEWING. The QA fixes are applied with CPU evidence only; the live run is `not_run`.
- **What the next agent must do:**
  - the PM re-runs QA on this round;
  - after WP12-B1 lands, re-measure the full suite without the exclusion;
  - re-bind or re-qualify the stale FLUX private-HTTP and Qwen21 HTTP hash scopes (from the first-round `config.py` change);
  - with the user's confirmation, run the canary and then the full live runbook.
- **What must not be repeated:** spending Gemini calls without the canary; relabelling a stopped run to retry the same rejected configuration.
- **Lessons:** Python's `re` `$` matches before a trailing newline, so a JSON Schema `pattern` checked with `re.search` silently accepts `"value\n"`. Translate `$` to `\Z` (outside character classes) when checking ECMA patterns in Python. This did not recur, so it is recorded here only.

## QA round 2 (2026-09-26)

QA round 2 approved the change and asked for four P3 items before the live run. `config.py` and every WP12-B1 file or process were left untouched.

### Fixes

- **Runbook and user decision 42:** step 4 of the updated live runbook above, `scripts/README.md`, N029 and the driver docstring now state decision 42 exactly.
  - The canary is one planner call with `provider_json_schema`.
  - A model reply: run the full plan with `provider_json_schema`.
  - `http_400` or another schema-type 4xx: run the full plan with `--response-format prompt_only` (1 + 10 = 11 of the 15 slots).
  - `rate_limited` (429), `http_401`/`http_403` or `credential_failure`: stop and report to the user.
  - A one-call run's manifest carries `next_step` from `canary_next_step`, and the driver prints `canary next step: <action> (response format <format>): <reason>`.
  - Any other canary outcome (a 5xx, a timeout, a local failure, or a 4xx that already used `prompt_only`) is also `stop_and_report_to_user` (PM decision pending user review: fail closed).
- **Aborted-run manifest:** the results list is filled in place. Each case record is appended before its first stage and updated after every arm. The completed, stopped and aborted paths therefore record the same partial results, and `gemini_calls_dispatched` and `gemini_model_replies` are accurate after an interrupt.
- **Surviving mutants R3 and R10:** new tests cover a stop on the second case (the first case is kept whole) and `unspent_planned_calls` with `used_before > 0`, for both a completed run and a stop.
- **Deterministic local failures:** `local_request_error` and `local_transport_error` are systemic stops (exit 3).
- **Typing:** the driver's arm names now use `DiagnosticArm`, so `mypy src scripts/wp9_gemini_diagnostic.py` is clean too. The bare mypy gate covers only `src/`.

### Gates (QA round 2)

- **WP9 tests:** 197 in three files.
- **Mutants:** 39 of 39 killed on an isolated copy under `.tmp/wp9/mutants/work`, with `-o pythonpath=<copy>/src` and an import-origin test in every run. These are the 28 earlier mutants plus 11 round-2 mutants: local codes not systemic; results recorded only on completion; abort drops partials; Qwen arm not recorded; a later case drops earlier ones (R3); unspent ignores `used_before` (R10); 403 switches the format; canary reply ignored; format check dropped; next step never written; next step on full runs. The copy was deleted afterwards.
- **Full CPU suite:** 4,205 passed, 0 failed, 28 skipped, branch coverage 87.07 % (gate 86.77 %), with the same WP12-B1 exclusions (`--ignore=tests/unit/test_images_edit_qualification.py`, `--cov-config=.tmp/wp9/coveragerc-exclude-wp12b1`), `TEMP`/`TMP` at `.tmp/wp9/os-temp` and `CUDA_VISIBLE_DEVICES` not exported.
- **Static checks:** Ruff check and Ruff format check on `src tests scripts`, Flake8 and bare mypy are clean.
- **Repository hygiene:** all 43 runtime profiles present load (the two new ignored WP9 profiles included). `git diff --check` is clean, the WP9 files are LF, and AGENTS.md and CLAUDE.md are identical.
- **Not run:** any live Gemini or Qwen call.

### Canary prepared (dry run only)

- **Files (ignored, kept for the PM):**
  - `configs/evaluation/wp9-canary-cases.local.yaml`: the vi-mug case copied verbatim.
  - `configs/evaluation/wp9-canary.local.yaml`: from `profile --base configs/dev.yaml --label canary --output-root runs/wp9-gemini-diagnostic --gemini-stages planner`.
  - `configs/evaluation/wp9-full.local.yaml`: from the same command with `--label full --gemini-stages planner,audit,verification` (`provider_json_schema`).
- **Canary dry run:** `planned_gemini_calls: 1`, `planned_qwen_calls: 4`, `within_cap: true`, `response_format_mode: provider_json_schema`, and no network, credential, ledger or GPU use.
- **Full-plan dry run:** `planned_gemini_calls: 10` (planner and audit for five cases; the five verification stages are `not_run`), `planned_qwen_calls: 20`, `within_cap: true`.
  - The audit calls are contingent on a complete ledger, so the live count can be lower.
- **After a `prompt_only` next step:** profile labels are write-once, so generate a new profile, for example `--label full-prompt-only --response-format prompt_only`, and dry run it again.
- Nothing was written under `runs/`.
- **Base profile:** `configs/dev.yaml` currently carries WP12-B1's uncommitted edits. The diagnostic profile removes the correction service and does not use the editor sections, but the PM should regenerate both profiles if `dev.yaml` changes before the live run.

### Handoff (QA round 2)

- **Current status:** REVIEWING, CPU evidence only; the live run is `not_run`.
- **What the next agent must do:** show the user the planned counts (canary 1, then full 10, so 11 of 15). With the user's confirmation, run the canary live and follow its printed next step.
- **What must not be repeated:** spending calls beyond the canary before reading its `next_step`; reusing a label.

## WP9-B: live runs, the schema-rejection diagnosis and fix (PM, 2026-09-26)

- **Assignment:** done directly by the PM (host Claude Code, Opus 5.5). It was a bounded fix, and the paid-call control stayed with the PM.
- **Configuration impact:**
  - `vlm_diagnostic.max_paid_calls`: the ceiling moves from 15 to 25 (decisions 47 and 48) in `config.py` `VLM_DIAGNOSTIC_PAID_CALL_CEILING` and `gemini_call_ledger.GEMINI_DIAGNOSTIC_CALL_SAFETY_MAXIMUM`, and `configs/dev.yaml` declares 25.
  - New run-time CLI option `--provider-schema-omit`.
  - No other profile key changes.

### Live runs

See N029, "Addendum 2026-09-26: WP9 live runs and the schema rejection". Ledger total: 15 of 15.

### Changes

- **Provider error evidence:** `vlm_diagnostic.provider_error_evidence` keeps the provider's `status` and message.
  - The key is redacted before the message is bounded to `MAX_PROVIDER_ERROR_CHARACTERS` (2048), and non-printable characters are replaced.
  - It goes to the evidence only; the log line still carries only the HTTP status.
  - Evidence schema v2 also records `provider_schema.schema`.
- **Diagnostic omission:** `PROVIDER_SCHEMA_OMISSIONS` holds `integer_enum`, `array_bounds` and `additional_properties`.
  - It flows through the `project_gemini_response_schema(omit=...)`, `GeminiDiagnosticStageClient(provider_schema_omissions=...)` and `run --provider-schema-omit` paths.
  - Unknown names are refused, and so is any use without `provider_json_schema`.
  - The omission is recorded in the plan, the manifest and each call's `request_settings`.
- **Local structural checks:** `check_structural_constraints` checks `enum`, `const`, `required`, `additionalProperties: false` and `minItems`/`maxItems`.
  - `evaluate_reply` runs it on every arm after the stage validator accepts, so stage-validator failures keep their attribution.
- **Fix:** `minItems`/`maxItems` moved from the forwarded to the local-only Gemini keywords, with a comment citing the probes.

### Configuration audit

| Value or behaviour | Configuration path | Validation | Example/profile | Override or failure test | Classification |
|---|---|---|---|---|---|
| Paid-call ceiling 25 | `vlm_diagnostic.max_paid_calls` (≤ `VLM_DIAGNOSTIC_PAID_CALL_CEILING`), ledger `diagnostic_limit` | pydantic `le=25`; ledger `_validate_limit` | `configs/dev.yaml` 25; `configs/README.md` | `test_paid_call_cap_is_bounded_by_the_user_decision[26]`, `test_dev_profile_declares_a_disabled_block_and_production_declares_null`, `test_vlm_diagnostic.py` ledger bound test (`GEMINI_DIAGNOSTIC_CALL_SAFETY_MAXIMUM + 1`) | safety-bound (user decisions 47 and 48) |
| Schema omissions | `run --provider-schema-omit` | argparse name check, client check, projection check | scripts README | `test_a_schema_omission_reaches_the_provider_request_and_the_manifest`, `test_a_schema_omission_is_refused_without_the_provider_schema`, `test_the_client_refuses_an_unknown_or_prompt_only_omission`, `test_schema_omissions_leave_out_only_their_keyword_group` | configurable (CLI); group names protocol-bound |
| `minItems`/`maxItems` local-only | none (projection rule) | `_LOCAL_ONLY_SCHEMA_KEYWORDS` | N029 | `test_schema_omissions_leave_out_only_their_keyword_group[*]` (always absent), `test_omittable_constraints_are_always_checked_locally[minItems/maxItems]` | protocol-bound (live probe evidence) |
| Provider error message bound 2048 | none | `MAX_PROVIDER_ERROR_CHARACTERS` | none | `test_provider_error_evidence_is_bounded_and_printable`, `test_a_provider_rejection_keeps_googles_status_and_redacted_message` | safety-bound (parser bound) |
| Evidence schema `r2-wp9-vlm-diagnostic-call-v2` | none | constant | none | `test_a_provider_rejection_keeps_googles_status_and_redacted_message` | protocol-bound |
| Structural checks after the stage validator | none | `evaluate_reply` order | none | `test_structural_constraints_are_checked_after_the_stage_validator`, the existing validator-attribution tests unchanged | safety-bound (shared contract) |

No retained literal is classified as a defect.

### Gates

- The WP9 test files (`test_vlm_diagnostic.py`, `test_wp9_diagnostic_script.py`, `test_gemini_call_ledger.py`, `test_vlm_diagnostic_config.py`): 259 passed, 1 skipped.
- ruff, ruff format, flake8 and mypy are clean.
- The full suite result is recorded in STATUS.
- No formal mutant run was made. Each new test was written against a behaviour that is absent without the change.

### Handoff

- **Current status:** the fix is CPU-tested. The live schema-arm re-run and the VLM re-qualification are pending.
- **What the next agent must do:**
  - re-run the WP10 VLM re-qualification for the `config.py` change and bind its new manifest;
  - run the full plan with `provider_json_schema` under a new label: 10 calls, bringing the ledger to 25 of 25;
  - record the comparison in N029.
- **What must not be repeated:**
  - the three bisect probes;
  - deleting or replacing the ledger file to regain slots;
  - re-binding the stale VLM manifest.
