> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-GEMINI attempt 1: optional hosted Gemini text-to-image generator

## Task brief

- **Task name:** R3-GEN-GEMINI a1.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** medium-high; Claude Code CLI worker, Sonnet 5.5, effort high.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** a `gemini` generator kind in `generation_pipeline.generators`, refused without `policy.allow_cloud`, bounded by a durable call budget, no automatic references unless `cloud_references: rights_checked` and then only rights-checked ones (R-223; N078 3.6, Q2).
- **Current status:** TESTING complete, awaiting review.
- **What was already done:** branch `r3-gen-gemini-20261010` at INT `101b3d1` (GEN-CONFIG, GEN-RETRIEVAL, ENHANCE-WIRING, GEN-SELECT-ACCEPT integrated).
- **User's own words (acceptance):** Q-5 "Có, tùy chọn qua cấu hình"; decision 227(b): the cloud Gemini generator gets no automatic references by default, with an optional rights-checked mode.
- **Constraints:** `generation_pipeline.py` untouched (GEN-PIPELINE is parallel); no live call; no commit (`git add` only by the PM).
- **What must not be repeated:** none yet.

### Research required before code

Exact text-to-image call of the installed google-genai (arguments, return types, how image bytes and references are passed), answered below from `.venv` source without network.

### Configuration impact

- Settings: `generation_pipeline.generators.<id>` with `kind: gemini` (`GeminiGeneratorSettings`, `src/image_correction/generation_registry.py`): `enabled`, `model`, `api_key_file`, `image_size`, `aspect_ratio`, `thinking_level`, `max_calls_per_job`, `max_calls_total`, `call_ledger_path`, `max_transport_attempts`, `max_concurrent_requests`, `request_timeout_seconds`, `max_candidate_bytes`, `max_output_pixels`, `cloud_references`, `require_cloud_retention`, `max_reference_images`, `max_reference_image_bytes`, `max_total_reference_bytes`. Every field is required (no hidden default).
- Cross-validation in `RuntimeSettings` (`config.py`): an enabled entry needs `policy.allow_cloud`, excludes `loopback_test_security`, needs its own ledger (not the planner, diagnostic, Claude or another Gemini generator ledger) and its key file may be shared only with the Gemini provider role.
- Example: `configs/overlays/gemini-generator.example.yaml` (fragment, like the Claude overlay). Committed `dev.yaml` and `linux-h200.yaml` register no Gemini generator (disabled by absence), so their profile bytes and golden digests are unchanged.
- Test factory: `tests/config_factories.py::gemini_generator_payload`.

## Completion report

- **Work completed:**
  - New `src/image_correction/gemini_generator.py`: `GeminiGenerator` (`generate`, `partition_references`, `from_resolved`), `GeminiReference`, `GeminiGeneratorError`. It returns the OpenAI-Images generator delivery dict (`request`, `identity`, `images`, `image_sha256s`, `qualified`, `quality_acceptance`, `prompt_enhancement`) plus `cloud` (provider response ids and the reference lineage).
  - `generation_registry.py`: `GeminiGeneratorSettings`, discriminated union `AnyGeneratorSettings` on `kind`; `select_generator` returns either kind; the Vast-scope check applies to `openai_images` entries only. The two Gemini input-image constants moved here from `config.py` (which re-exports them) to avoid a circular import.
  - `config.py`: `enabled_gemini_generators()`, `validate_gemini_generator_boundary`, path/credential resolution of every Gemini entry (enabled or not), key-file ownership under the Gemini provider role; `enabled_generation_clients()` now lists `openai_images` entries only.
  - `gemini_call_ledger.py`: new role `GeminiCallRole.GENERATION` with `generation_limit` (off unless set; bounded by `GEMINI_GENERATION_CALL_SAFETY_MAXIMUM`). Other roles and the schema are unchanged (the role is plain TEXT).
  - `image_generation_client.py`: `from_resolved` refuses a Gemini entry with `generator_kind_mismatch`.
  - Behaviour: `allow_cloud is not True` -> `cloud_not_allowed`; disabled entry -> `generator_disabled`; `n > max_calls_per_job` or `used + n > max_calls_total` -> `cloud_budget_exhausted` before any credential load or call; a race that exhausts the ledger mid-request also maps to `cloud_budget_exhausted`; one reservation, one claimed transport attempt and one settlement per logical call (`gemini-generation:<job_id>:<i>`), so a resubmitted `job_id` fails `gemini_call_already_attempted` and never pays twice; retries only on an explicit HTTP 429 and only up to `max_transport_attempts`; all `n` calls must succeed (no partial result); the prompt may not name an image index that is not sent.
  - References: `forbidden` (default) sends the prompt only and records each offered reference as withheld (`cloud_references_forbidden`) with its SHA-256. `rights_checked` sends a reference only when `may_send_to_cloud(policy, require_retention=...)` holds on a `RightsPolicy` rebuilt from the bundle's frozen `AutoBundleRights`, the rights outlast `now + request_timeout_seconds`, and the count and byte bounds hold; the lineage lists each sent reference (id, SHA-256, media type, bytes, rights policy id, version id and payload SHA-256) and each withheld one with a reason.
  - Tests: `tests/unit/test_gemini_generator.py` (177 tests incl. one Hypothesis property on the rights partition), all with labelled doubles (`FakeInteractions`, `FakeSecretLoader`); no live call, no key read.
- **Result and evidence:** CPU unit and mock_contract only. Live Gemini text-only generation is `not_run`.
  - New file: `177 passed` (`239 passed` together with `test_generation_registry.py`, final run) (slot limiter, `-n 2`). Delta run of 10 neighbouring files (registry, image generation, ledger, editor, claude/diagnostic/retrieval/acceptance config, gen-wire residuals): `634 passed, 1 skipped`, 5 failed of which 1 was mine (the overlay lacked `generation_pipeline.enabled`; fixed, rerun green) and 4 are pre-existing. Wider batch (golden digests, `test_config*`, `test_flux2_generation`, `test_semantic_default_a2`, `test_missing_object_placement`, `test_vlm_diagnostic_config`): `4153 passed, 1 failed` (pre-existing). `test_evidence_hash_scopes.py`: `82 passed`.
  - Pre-existing failures, identical on an exported pristine `HEAD` (4 of 4 checked): `test_r3_gen_8gb_profile.py` (x4) and `test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load`, all from `configs/evaluation/r3-gen-8gb.example.yaml` whose `claude` block lacks the settings added by decision 236 ("Claude profile must declare every setting explicitly"). Not fixed here.
  - `ruff check src tests/unit/test_gemini_generator.py tests/config_factories.py`: `All checks passed!`. `ruff format --check` on the 7 changed files: `7 files already formatted`. `mypy` on the 5 changed `src` modules (project config covers `src/image_correction`): `Success: no issues found in 5 source files`.
  - Mutants (copied tree, focused tests, `-x`, `-n 2`): 16 of 16 killed (details below).
- **Important changes and reasons:**
  - `max_calls_per_day` of N078 4 is replaced by `max_calls_total`: the ledger stores no timestamps, so a per-day window needs a schema change. **PM decision pending user review**: keep the durable total ceiling, or approve a ledger schema change for a daily window.
  - All-or-nothing result: if one of `n` calls fails, the request fails and the other candidates are discarded (they were paid). Conservative because the consumer (GEN-PIPELINE) was not yet built; partial delivery can be added once its contract is known.
  - The caller composes the final prompt. The generator rejects a prompt whose image index points at a reference that is not sent (a withheld reference shifts the roster). A caller composing a roster should call `partition_references` first.
  - Reuse over duplication: the response parser and error classifier import private helpers of `gemini_editor.py` (`_close_client`, `_gemini_api_failure_reason`, `_is_safe_retry_status`, ...). A rename there needs a matching change here.
  - `kind: gemini` has no `host_scope` field (a hosted API has no host); the Vast-only check ignores it.
- **Problems, risks and remaining work:**
  - `rights_checked` cannot be fed end to end yet: generation retrieval currently allows only a local destination (`generation_references.py` invariant 4), so a cloud-rights bundle needs GEN-RETRIEVAL/GEN-PIPELINE support for a cloud destination. This task proves the generator side with synthetic frozen rights only.
  - Image sizes `512`, `2K`, `4K` and `aspect_ratio` are SDK-valid values (source-verified) but not exercised on this model; only `1K` matches the editor adapter. The text-only list-of-blocks `input` is source-verified, not live-verified.
  - Docs not updated (lean delivery, at acceptance): `configs/README.md` overlay entry, N078 3.6/4 (`max_calls_total`, text-only shape now source-verified), `implementation-notes.md`.
  - Evidence staleness: `config.py`, `generation_registry.py`, `gemini_call_ledger.py` and `image_generation_client.py` changed; any evidence hash scope that includes them is stale until requalified (PM schedules). `test_evidence_hash_scopes.py` still passes.
  - GEN-PIPELINE must dispatch on the registry entry type (`GeminiGeneratorSettings` -> `GeminiGenerator.from_resolved`), pass `job_id` (one per job) and `GeminiReference` objects built from bundle blobs and `AutoBundleRights`. Prompt enhancement for the `gemini` family stays the pipeline's job (`prompt_enhancement` is `None` here).

### Research evidence

Installed `google-genai` 2.23.0 (`.venv/Lib/site-packages/google/genai`, `version.py:16`). Paths below are relative to that directory. No network use; no live call.

| Question | Source (file:line, version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Entry point of a text-to-image call | `client.py:96` (`AsyncClient.interactions`), `_gaos/google_genai.py:378,396` (`AsyncGeminiNextGenInteractions.create`), 2.23.0 | raw | `await client.aio.interactions.create(*, request=None, api_version=None, extra_headers=None, extra_query=None, extra_body=None, timeout: float \| httpx.Timeout \| None = None, **body)`; returns `Interaction` (or a stream when `stream=True`) | source-verified |
| Allowed body keys, unknown keys | `_gaos/google_genai.py:1089-1112` | raw | `_CREATE_BODY_KEYS` is the field set of `CreateModelInteraction` and `CreateAgentInteraction`; an unknown key raises `TypeError` | source-verified |
| Is a text-only `input` valid | `_gaos/types/interactions/interactionsinput.py:27-29`, `createmodelinteraction.py:104`, `_gaos/google_genai.py:1114-1119,1122-1125,1129-1145` | raw | `InteractionsInput = Union[Content, List[Step], List[Content], str]`; a list of content blocks is wrapped as one `user_input` step and a block with `text` but no `type` becomes `{"type": "text"}`; `[{"type": "text", "text": prompt}]` is therefore valid. This is the editor's block shape minus the images | source-verified (live: `not_run`) |
| Request fields used | `createmodelinteraction.py:101-170`, `gemini_editor.py:203-221` | raw | `model`, `input`, `response_format`, `generation_config`, `background`, `store`, `stream` exist; the editor already sends exactly these plus `timeout` | source-verified |
| Image output format | `imageresponseformat.py:30-76` | raw | `response_format={"type": "image", "image_size": "512"\|"1K"\|"2K"\|"4K", "aspect_ratio": <14 ratios>, "delivery": "inline"\|"uri", "mime_type": "image/jpeg"}`; `mime_type` has the single value `image/jpeg`; omitted `delivery` is not set by this module (response is checked for inline data) | source-verified |
| How image bytes are passed in | `imagecontent.py:53-62` | raw | input block `{"type": "image", "data": <base64 str>, "mime_type": ..., "uri"?}`; accepted types `image/png`, `image/jpeg`, `image/webp`, ... | source-verified |
| Return type and where output bytes are | `interaction.py:151,220,302`, `modeloutputstep.py` | raw | `Interaction.status` (`completed`, `failed`, `cancelled`, `incomplete`, `budget_exceeded`, ...), `steps: List[Step]`; a `model_output` step has `content: List[Content]` whose image block has base64 `data`, `mime_type`, optional `uri`; `errors` / step `error` mark failure | source-verified |
| Where references go | `gemini_editor.py:620-659` | raw | ordered `image` blocks before the final `text` block; limit 14 input images (`config` constant, now `generation_registry.GEMINI_FLASH_LITE_MAX_INPUT_IMAGES`) | source-verified |
| Client construction, retries, debug logging | `gemini_editor.py:166-176,612-617` | raw | `genai.Client(api_key=, http_options=HttpOptions(retry_options=HttpRetryOptions(attempts=-1), client_args/async_client_args={"follow_redirects": False}))`; `GOOGLE_GENAI_DEBUG` makes the SDK log the full request body, so reference bytes are refused in that mode | source-verified |
| Call ledger roles and budget semantics | `gemini_call_ledger.py:44-52,217-300,721-790` | raw | role is plain TEXT (no schema CHECK); `reserve` is idempotent per logical id and raises `GeminiBudgetExhaustedError` past the role limit; `claim_transport_attempt` returns False for an already dispatched call; no timestamps are stored | source-verified |
| Reference rights decision | `knowledge_auto_bundles.py:297-310,824-829,1165-1172`, `references.py:223-248` | raw | `AutoBundleRights` freezes granted actions, expiry and `cloud_retention_allowed`; `may_send_to_cloud(policy, require_retention)` needs `SEND_TO_CLOUD` granted plus retention when required; a cloud bundle already uses the same rule | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Generator exists and is active | `generation_pipeline.generators.<id>.enabled` (`kind: gemini`) | `StrictBool`; enabled needs `policy.allow_cloud`, no loopback test security | overlay; committed profiles register none | `test_enabled_generator_requires_the_cloud_policy_and_a_disabled_one_does_not`, `test_loopback_test_security_excludes_an_enabled_generator`, `test_refused_without_the_cloud_policy_or_an_enabled_entry` | configurable |
| Hosted model | `...model` | `Literal["gemini-3.1-flash-lite-image"]` (the editor's approved model) | overlay | `test_unknown_field_other_model_and_other_kind_are_refused` | artifact-bound (`GEMINI_GENERATOR_MODEL`) |
| Credential file | `...api_key_file` | direct `.secrets/` child, no traversal; shared only with the Gemini provider role; loaded only by `SecretLoader` | overlay `./.secrets/gemini.api-key` | `VALUE_ROWS[api_key_file]` accept + 7 refusals, `test_credential_file_cannot_be_shared_with_another_provider_role`, `test_credential_failure_is_redacted_and_spends_nothing` | configurable |
| Image size | `...image_size` | `Literal["512","1K","2K","4K"]` | overlay `1K` | `VALUE_ROWS[image_size]` (`2K` accepted; `8K`, `1k`, int refused), `test_configured_size_ratio_and_thinking_reach_the_request` | configurable (wire values protocol-bound) |
| Aspect ratio | `...aspect_ratio` | 14 SDK ratios or `null` | overlay `null` | `VALUE_ROWS[aspect_ratio]` | configurable |
| Thinking level | `...thinking_level` | `minimal` or `high` | overlay `minimal` | `VALUE_ROWS[thinking_level]`, request test | configurable |
| Per-job call budget | `...max_calls_per_job` | `StrictInt` 1..1000, <= `max_calls_total` | overlay 4 | `VALUE_ROWS`, `test_per_job_budget_fails_before_any_call`, `test_per_job_budget_cannot_exceed_total...`, `..._may_equal_the_total` | configurable (1000 protocol-bound sanity) |
| Total call budget | `...max_calls_total` | `StrictInt` 1..1000; the ledger ceiling must equal it | overlay 20 | `VALUE_ROWS`, `test_total_budget_exhaustion_fails_without_a_fallback`, `test_concurrent_jobs_cannot_overspend_the_total`, `test_ledger_ceiling_must_equal_the_configured_total` | configurable |
| Call ledger | `...call_ledger_path` | project-relative under `.tmp` or `runs` at resolution; distinct from planner, diagnostic, Claude and other Gemini ledgers | overlay `./.tmp/gemini-generation-call-ledger.sqlite3` | `VALUE_ROWS`, `test_generator_ledger_must_be_its_own`, `test_ledger_path_outside_approved_directories_is_refused_at_resolution` (x3), `test_disabled_generator_paths_are_still_checked_at_resolution` | configurable |
| Transport retries | `...max_transport_attempts` | `StrictInt` 1..3; retry only on explicit HTTP 429 | overlay 1 | `VALUE_ROWS`, `test_rate_limit_retry_is_bounded_and_one_logical_call`, `test_retries_follow_the_configured_attempts_and_safe_statuses_only` | configurable (the 429-only rule is safety-bound) |
| Concurrency | `...max_concurrent_requests` | `StrictInt` 1..6 | overlay 2 | `VALUE_ROWS`, `test_n_images_make_n_budgeted_calls_that_overlap` (peak 2), `test_the_concurrency_limit_is_enforced_per_generator` (peak 1) | configurable |
| Deadline | `...request_timeout_seconds` | `StrictFloat` 0 < x <= 600; also the rights horizon | overlay 180.0 | `VALUE_ROWS`, request test (`timeout` 42.5), `test_rights_ending_exactly_when_the_call_may_end_are_withheld` | configurable |
| Candidate bounds | `...max_candidate_bytes`, `...max_output_pixels` | `StrictInt` bounded | overlay 16777216, 4194304 | `VALUE_ROWS`, `test_candidate_size_and_pixel_bounds` | configurable |
| Reference policy | `...cloud_references` | `forbidden` or `rights_checked`; every field explicit | overlay `forbidden` | `VALUE_ROWS`, `test_forbidden_default_withholds_and_records_every_reference` (x2), `test_rights_checked_sends_only_references_with_cloud_rights`, Hypothesis `test_partition_sends_only_references_that_pass_every_gate` | configurable |
| Retention grant | `...require_cloud_retention` | `StrictBool` | overlay `true` | `VALUE_ROWS`, `test_retention_grant_is_only_required_when_configured` | configurable |
| Reference count and bytes | `...max_reference_images`, `...max_reference_image_bytes`, `...max_total_reference_bytes` | 0..13 (artifact limit 14 minus the prompt-only slot), bytes bounded, total >= one image | overlay 4, 16 MiB, 64 MiB | `VALUE_ROWS`, `test_reference_count_and_byte_bounds_refuse_before_any_call`, `test_forbidden_mode_ignores_reference_limits_because_nothing_is_sent` | configurable (13 artifact-bound) |
| Every field is declared | all of the above | no field has a default | overlay, factory | `test_every_field_must_be_declared_explicitly` (x20), `test_every_field_has_an_override_and_a_refusal_row`, `test_overlay_is_a_fragment_not_a_profile` (overlay equals the factory) | n/a |
| Output media type | none (fixed) | the only value of `ImageResponseFormatMimeType` | n/a | `test_unusable_responses_fail_the_request_and_stay_charged` (mime cases) | protocol-bound (`GEMINI_OUTPUT_MIME_TYPE`) |
| Prompt and job id grammar | none (fixed) | prompt <= 65536 characters, job id `[A-Za-z0-9_-]{1,128}` | n/a | `test_invalid_requests_are_refused_before_any_work` (x10) | protocol-bound (`MAX_PROMPT_CHARACTERS`, `_JOB_ID_PATTERN`) |
| Model revision labels | none (fixed) | lineage identity only | n/a | `test_text_only_call_uses_the_verified_interactions_shape` | artifact-bound (`GEMINI_GENERATOR_MODEL_REVISION`, `GEMINI_RUNTIME_REVISION`) |

No literal in the changed path is classified `defect`.

### Tests and mutants

- Commands: `test_slot.py -- <venv python> -m pytest <files> -q -n 2 -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/gen-gemini/...`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted to be the worktree `src`. `test_auto_reference_authority` and `test_auto_reference_use_guard` were not run (known hang).
- Mutants M1-M16 on changed lines, each with `tests/unit/test_gemini_generator.py`: M1 cloud refusal removed; M2 `cloud_references` check inverted; M3 expiry `<=` to `<`; M4 retention forced off; M5 per-job `>` to `>=`; M6 total `>` to `>=`; M7 index `>` to `>=`; M8 withheld-shift check removed; M9 `per_job > total` to `>=`; M10 OpenAI client kind check removed; M11 `allow_cloud` config check removed; M12 retry `not final` removed; M13 multiple-image check weakened; M14 JPEG header check removed; M15 `SEND_TO_CLOUD` grant check removed; M16 shared-ledger check removed.
  - Results: all 16 KILLED, 0 survived. Two boundary tests (`..._withheld` at exactly the horizon, `per_job == total`) were added before the run because M3 and M9 would otherwise have survived.
- Not run (`not_run`): live Gemini call; GPU; Windows+Ubuntu CI; the full suite (CI is canonical); `test_auto_reference_authority`, `test_auto_reference_use_guard`; mutants of `gemini_call_ledger.py` beyond the new role (covered by `test_generation_limit_is_bounded_and_off_by_default`).
- Cleanup: scratch under `.tmp/gen-gemini/` removed before handoff; no process left running.

## Handoff

- **Current status:** code and tests complete on the worktree; all changes are unstaged except what the PM adds.
- **What was already done:** see Completion report.
- **What the next agent must do:** review (Opus `opus-qa-high`); the PM answers the pending question (`max_calls_per_day` vs `max_calls_total`), updates docs at acceptance and schedules requalification for the changed hash scopes. GEN-PIPELINE wires `GeminiGenerator`.
- **What must not be repeated:** the SDK source verification, the pre-existing failure check on an exported `HEAD`, and the closure test run.


---

# Attempt 2 (Sonnet 5.5, effort high): fixes for the Opus a1 review F1-F3 and P3-1..P3-4

Review: [R3_GEN_GEMINI_A1_REVIEW_CLAUDE.md](R3_GEN_GEMINI_A1_REVIEW_CLAUDE.md). Worktree head = a1 `4237240` plus the review commit `65a7c8c`. No live Gemini call, no key read; `git add` only by the PM.

## Configuration impact (a2)

- No new setting. Changed behaviour of existing settings: `cloud_references: rights_checked` now also needs the `use_as_editor_input` grant; `max_calls_total` / `max_calls_per_job` are reserved atomically per request; `request_timeout_seconds` is the rights margin at every send.
- Files: `src/image_correction/gemini_generator.py`, `src/image_correction/gemini_call_ledger.py` (new `reserve_batch`, `GeminiCallAlreadyReservedError`; a lowered ceiling now raises the existing `GeminiBudgetExhaustedError` subclass), `configs/overlays/gemini-generator.example.yaml` (comments only; the overlay still equals `tests/config_factories.py::gemini_generator_payload`), `tests/unit/test_gemini_generator.py`.

## PM decisions applied (pending user review)

- **F1:** `CREATE_DERIVATIVE` is not required (not in the approved set `index_text` / `use_as_editor_input`, decision 240a); the required pair is `SEND_TO_CLOUD` plus `USE_AS_EDITOR_INPUT`.
- **Budget shape:** keep `max_calls_per_job` plus `max_calls_total` (no per-day window; the ledger has no timestamps). Stated in the module docstring and the overlay comment.

## Fixes by bug class (decision 130)

| Finding | Class and root cause | Fix | Sibling sweep (probed) |
|---|---|---|---|
| F1 (P2) | Authorization allowlist gap: the transfer right was checked, the use right was not | `_withhold_reason` also requires `USE_AS_EDITOR_INPUT` (reason `model_input_rights_not_granted`); the Hypothesis property asserts it | `SEND_TO_CLOUD`, retention and expiry gates unchanged and still tested; a use-only reference (no transfer) is `cloud_rights_not_granted`; `PUBLISH_OUTPUT` / `CREATE_DERIVATIVE` are out of the approved set |
| F2 (P2) | Time-of-check versus time-of-use on rights: one horizon computed once per request | `_rights_live` re-runs the same `_withhold_reason` gate on the sent references with the current clock after the semaphore wait and before every attempt (queued call and retry), before the ledger claim; a failure stops the request with `gemini_reference_rights_expired` | queued calls (test), 429 retry (test), first send after the partition (test, status `refused`), rights without expiry never stop a request (test); the roster cannot be re-partitioned mid-request, so a re-check failure fails the request instead of withholding |
| F3 (P2) | Partial failure of `n` paid calls: per-call reservation, no stop, wrong status, no record | `GeminiCallLedger.reserve_batch` reserves all `n` slots in one `BEGIN IMMEDIATE` transaction (all or nothing; a known id or too few slots writes nothing); a shared `_Dispatch` stop flag is set by the first failure and checked before every attempt; `status` is `failed` only when a provider request was started, else `refused`; `GeminiGeneratorError.record` carries `cloud_references` lineage, `reserved_calls`, `dispatched_calls` (hashes and counts only) | race of two jobs (exactly one refused, no call), resubmitted `job_id` with a larger `n` (refused as a whole, nothing reserved), failure with calls in flight, cancellation (the `CancelledError` carries the record as a note `gemini_generation_record <json>`), 429 retry stays one logical call |
| P3-1 | Input validation: lone surrogate passed the check | prompt must be UTF-8 encodable (`gemini_request_invalid`) before the reservation | other string inputs already pattern-checked (`job_id`, reference id) |
| P3-2 | Untested production path | `from_resolved` tests: success with the configured ceiling, `cloud_not_allowed`, other-kind entry (labelled `SimpleNamespace` double), no planner, not configured | mutant M8 (drop `generation_limit`) killed |
| P3-3 | Untested boundary | a reference exactly at the per-image and total byte limits is accepted | mutant M10 killed |
| P3-4 | Raw ledger error | construction maps a ceiling below the durable usage to `gemini_ledger_budget_below_usage` and other ledger faults to `gemini_ledger_unavailable` | `GeminiCallLedger` now raises `GeminiBudgetExhaustedError` (a `GeminiCallLedgerError` subclass, same message) for that case; the planner tests still match |

## Configuration audit (rows changed in a2)

| Value or behavior | Config path | Validation | Example | Override or failure test | Class |
|---|---|---|---|---|---|
| Reference model-input right | `generation_pipeline.generators.<id>.cloud_references` (`rights_checked`) | allowlist of frozen grants | overlay comment | `test_rights_checked_sends_only_references_with_cloud_rights` (transfer-only and use-only withheld), Hypothesis property | configurable (the required pair is a safety invariant) |
| Per-job and total budget | `...max_calls_per_job`, `...max_calls_total` | unchanged; now reserved atomically | overlay | `test_ledger_batch_reserves_every_slot_or_none`, `test_ledger_batches_cannot_overspend_when_racing`, `test_budget_exhaustion_is_found_before_anything_is_sent`, `test_concurrent_jobs_cannot_overspend_the_total` | configurable |
| Rights margin | `...request_timeout_seconds` | unchanged; applied at every send | overlay | `test_rights_are_judged_again_before_each_queued_call`, `..._before_a_retry` | configurable |
| Lowered ceiling | `...max_calls_total` below usage | ledger check at construction | n/a | `test_a_ceiling_below_the_durable_usage_is_a_precise_budget_error`, `test_a_lowered_ceiling_is_a_budget_error_in_the_ledger` | configurable |
| New fixed codes and strings | none | `gemini_reference_rights_expired`, `model_input_rights_not_granted`, `gemini_ledger_budget_below_usage`, `gemini_ledger_unavailable`, note prefix `gemini_generation_record` | n/a | asserted in the tests above | protocol-bound |

No retained literal in the changed path is classified `defect`.

## Checks

| Check | Result |
|---|---|
| `ruff check src tests/unit/test_gemini_generator.py tests/config_factories.py` | `All checks passed!` |
| `ruff format --check` (generator, ledger, test file) | `3 files already formatted` |
| `mypy` on `gemini_generator.py` and `gemini_call_ledger.py` | `Success: no issues found in 2 source files` |
| `test_gemini_generator.py` (slot limiter, `-n 2`) | `192 passed` (a1: 177; +15 tests) |
| Delta neighbours: `test_gemini_call_ledger`, `test_generation_registry`, `test_image_generation`, `test_auto_reference_off_golden` | with the file above: `476 passed, 1 skipped` (symlink test, host) |
| Ledger users: editor, flash-lite planner, requirement provider/planner, sqlite merge and P2 fix1, smoke | `254 passed` |
| Mutants (copied tree, `test_gemini_generator.py -x -n 2`) | 10 of 10 killed: M1 model-input right dropped; M2 rights re-check removed; M3 stop flag ignored; M4 status always `failed`; M5 batch off by one; M6 existing-id check inverted; M7 surrogate check off; M8 `from_resolved` drops `generation_limit`; M9 rights horizon without the timeout; M10 byte limit `>` to `>=` |

`not_run`: live Gemini call; GPU; Windows+Ubuntu CI and the full suite (CI is canonical); the Hypothesis `explore` profile (the reviewer ran it on a1; the property only gained one assertion); the 16 a1 mutants (their targets are unchanged apart from the gates re-checked by M1-M10); `test_auto_reference_authority` and `test_auto_reference_use_guard` (known hang).

## Residuals and notes

- **Reserved but unsent slots stay counted** after a failure (fail closed); the same `job_id` can never be sent again, so a caller retries with a new `job_id` and a new budget charge.
- **The rights re-check runs before the ledger claim**, a few milliseconds before the transport call; the `request_timeout_seconds` margin covers that gap and the call itself.
- **Cancellation** records the egress as an exception note (a `CancelledError` cannot carry a payload); callers that need it must read `__notes__`.
- **Binding of references to bundle entries** (reviewer note) stays a GEN-PIPELINE duty: build `GeminiReference` only from frozen bundle entries with `entry.blob.blob_id == sha256`. `rights_checked` still cannot be fed end to end until retrieval supports a cloud destination.
- **Docs** (README for configs, N078 3.6/4, `implementation-notes.md`) are still due at acceptance (lean delivery).
- Cleanup: scratch `.tmp/gen-gemini-a2` removed; nothing left running.

## Handoff (a2)

- **Current status:** code, tests and the overlay comment complete on the worktree; unstaged.
- **What was already done:** F1-F3 and P3-1..P3-4 fixed as classes, 15 new tests, 10 mutants killed.
- **What the next agent must do:** delta re-review of the changed lines only (decision 112): `gemini_generator.py` dispatch path, `reserve_batch` in `gemini_call_ledger.py`, the new tests; the PM answers the two pending decisions and stages.
- **What must not be repeated:** the SDK source verification, the a1 pre-existing-failure check, the a1 mutants.
