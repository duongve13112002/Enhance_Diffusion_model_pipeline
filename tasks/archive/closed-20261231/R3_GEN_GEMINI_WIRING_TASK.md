> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-GEMINI-PIPELINE-WIRING (attempt 1)

Developer `sonnet-gengemwire` (Claude Sonnet 5.5, effort high). State: ready for review (changes unstaged). Pre-mortem: [R3_GEN_GEMINI_WIRING_PREMORTEM_GEMINI.md](R3_GEN_GEMINI_WIRING_PREMORTEM_GEMINI.md).

## Task brief

Wire `gemini_generator.GeminiGenerator` into the generation pipeline in place of the refusal `GEMINI_PIPELINE_UNSUPPORTED` (`generation_pipeline_gemini_unsupported`) (R-221..R-223, R-232, decisions 247, 253(3), 253(4)). Invariant: a Gemini job is `completed` iff `policy.allow_cloud`, an atomically reserved budget, rights-checked or withheld references (a withheld set caps the job `cloud_references_forbidden`), bound provider/model/kind identity and no open cap. `completed` is still written only by `_terminal_for_verdict`.

### Research required before code

- Gemini call semantics, budget and ledger: the existing `gemini_generator.py`, `gemini_call_ledger.py` and their tests (source-verified, below).
- Pipeline partial-candidate semantics, caps, heavy-GPU slot, evidence scopes: `generation_pipeline*.py`, `test_evidence_hash_scopes.py`.

### Configuration impact

| Setting | Schema and source | Profile |
|---|---|---|
| `generation_pipeline.generators.<id>` with `kind: gemini`, `enabled` | `GeminiGeneratorSettings` (`generation_registry.py`) | `configs/overlays/gemini-generator.example.yaml` |
| `...gemini.max_concurrent_requests` | same | same |
| `...gemini.cloud_references` (`forbidden` default, `rights_checked`) | same | same |
| `generation_pipeline.roster_style.gemini` (`image_n`/`caption`) | `GenerationRosterStyleSettings` (`config.py`) | five profiles below |
| `enhancement.prompt_ids.gemini` | existing, required per family | `configs/dev.yaml` and the four others |

Committed profiles keep `generation_pipeline.enabled: false` (R-233).

## Completion report

- **Work completed:** the registry no longer refuses an enabled Gemini entry; the runtime stages (`generation_pipeline_runtime.py`) gain a Gemini binding, a character-based prompt budget, rights recovery, the hosted generation call and cleanup; the orchestrator (`generation_pipeline.py`) gains a cloud route.
- **Result and evidence:** 50 new tests (`tests/unit/test_generation_pipeline_gemini.py`); delta suite below; 10 of 10 mutants killed.
- **Important changes and reasons:**
  - `registry`: `GEMINI_PIPELINE_UNSUPPORTED` removed. `config.validate_gemini_generator_boundary` already requires `policy.allow_cloud` and an own ledger.
  - `generation_prompt_budget.py`: `GeminiCharacterBudget` (`len * max_tokens_per_character`, an upper bound, no tokenizer; refuses NUL and lone surrogates).
  - `GeneratorLimits.cloud` and `GeneratedChunk.cloud`: the generation stage uses `heavy=not limits.cloud` (decision 253(3)); plan, prepare and accept still take `_heavy`. The generator's own semaphore (`max_concurrent_requests`) bounds in-flight calls.
  - `GeneratorCallError(code, record)`: a failed hosted call ends the job with the precise reason (`gemini_provider_blocked`, `gemini_rate_limited`, `cloud_budget_exhausted`, ...) and its egress record in `record["cloud_generation"]`; no other generator is tried.
  - `cloud_not_allowed` (403) at admission when the request lacks `allow_cloud`, and again in the stage.
  - References: `forbidden` retrieves with `cloud_route=True` (all dropped, cap `cloud_references_forbidden`). `rights_checked` stages references and sends them only if `partition_references` withholds none; rights come from `service_bundle_bytes`, checked against `outcome.bundle.service_bundle_sha256` (no evidence-scope widening; `test_evidence_hash_scopes.py` unchanged). Conflicting or missing rights mean no rights.
  - Evidence: `generator_route`, `generator_identity` (provider, model, kind) and `cloud_generation` (reserved calls, response ids, egress record).
  - `roster_style.gemini` added (`image_n` in all five profiles). Prompt enhancement uses the existing `PROMPT_ENHANCER_GEN_GEMINI_V01` (decision 253(4)); the new test pins that the enhancer is asked for `generator_family="gemini"` with the hosted budget.
  - Fix after the broad run: the first admission check called `stages.limits` early and broke `test_the_job_deadline_in_planning_times_the_job_out_without_a_pass`; it now reads the registry entry `kind` instead (that test passes again).
- **Problems, risks and remaining work:** see Residuals and `not_run`.

### Partial-n semantics (reported, per the brief)

Superseded by attempt 2 (F2, below): the pipeline now keeps the paid candidates of a partly failed request and caps the job `n_incomplete`. Attempt 1 text: Gemini is all-or-nothing: `generate()` reserves all n slots atomically and one failed image fails the request (FP-03, `test_fp03_a_failed_candidate_discards_the_whole_request`). The pipeline's partial-candidate semantics (`n_incomplete`, keep what was produced) do not apply because a Gemini job is one `GenerationCall(0, n)`; a failure yields zero candidates and `FAILED` with the precise reason. Reserved calls that reached the provider stay counted.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does `GeminiGenerator.generate` guarantee? | `src/image_correction/gemini_generator.py` (worktree HEAD) | raw | Atomic all-n reservation, keys `gemini-generation:{job}:{i}`, one call per image under `Semaphore(max_concurrent_requests)`, `GeminiGeneratorError(reason, status, record)`; re-run gives `gemini_call_already_attempted`; no seed | source-verified |
| Failed calls stay counted (decision 247) | `gemini_call_ledger.py`, `tests/unit/test_gemini_call_ledger.py` | raw | A reserved slot is never released after the provider was reached | source-verified |
| How are rights carried? | `auto_reference_bundle` / `GenerationRetrievalOutcome.service_bundle_bytes`, `AutoBundleRights`, `generator.partition_references` | raw | Rights live in the service bundle bytes bound by `service_bundle_sha256`; `partition_references` returns `(sent, withheld)` | source-verified |
| Cloud-route retrieval | `retrieve_generation_references(cloud_route=True)` | raw | Drops every reference as `dropped_cloud_destination`; job capped | source-verified |
| Orchestrator failure and cap paths | `generation_pipeline.py` `_call_with_retry`, `_terminal_for_verdict` | raw | A returned code with zero candidates ends `FAILED` with that code; capped jobs end `COMPLETED_UNVERIFIED` with `automatic_passes == []` | source-verified |
| Heavy slot scope | `generation_pipeline.py` `_stage(..., heavy=...)` | raw | Only the generation stage may skip `_heavy`; verified by `service._heavy._value` probes in tests | experiment (CPU, doubles) |
| Provider input limit (model) | `generation_registry.py` comment citing Google model page, checked 2026-10-10 | summary | `max_input_tokens` 65,536; 14 input images | documented (not re-fetched) |
| Live Gemini behaviour | none | none | No live call made (brief forbids) | assumption: not tested |

### Configuration audit

| Value | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Gemini generator enabled under the pipeline | `generation_pipeline.generators.<id>` (`kind: gemini`, `enabled`) | `GeminiGeneratorSettings` + `validate_gemini_generator_boundary` (needs `policy.allow_cloud`) | `configs/overlays/gemini-generator.example.yaml` | `test_the_overlay_enables_the_pipeline_with_an_enabled_gemini_entry`, `test_an_enabled_pipeline_may_register_an_enabled_gemini_generator`, `match=policy\.allow_cloud` | configurable |
| In-flight provider calls | `...gemini.max_concurrent_requests` | int 1..6 (`test_gemini_generator.py:158`) | overlay | `test_gemini_generator.py` field matrix (0, 7, True refused); `test_cl02_...` (limit 1 gives peak 1); `test_cl01_...` (limit 2 gives peak 2) | configurable |
| Reference mode | `...gemini.cloud_references` | `Literal["forbidden","rights_checked"]` | overlay (`forbidden` default) | field matrix (`allowed`, `Forbidden`, True, None refused); `test_rr01_...` (forbidden), `test_rr_rights_checked_sends_...` (rights_checked) | configurable |
| Budget | `...gemini.max_calls_total`, `max_calls_per_job` | `max_calls_per_job <= max_calls_total` | overlay | `test_bq01_...`, `test_bq02_...`, field matrix | configurable |
| Prompt budget | `...gemini.max_tokens_per_character`, `max_prompt_characters` | product bounded by `max_input_tokens` | overlay | `test_the_character_budget_is_an_upper_bound_with_the_configured_factor`, `test_gemini_generator.py:695-724` | configurable |
| Roster style | `generation_pipeline.roster_style.gemini` | `Literal["image_n","caption"]`, required | `dev`, `r3-gen-8gb.example`, `external-sglang-qwen-image-2-1.example`, `linux-h200`, `qwen-image-2-1.example` | `test_the_gemini_roster_style_is_a_validated_explicit_setting` (caption accepted; other and missing refused) | configurable |
| Gemini enhancer template | `enhancement.prompt_ids.gemini` | required for every generator family | same profiles | `test_the_enhancer_template_for_the_gemini_family_is_required_in_the_profile`, `test_the_gemini_family_names_one_approved_enhancer_template` | configurable (value `PROMPT_ENHANCER_GEN_GEMINI_V01` is artifact-bound) |
| Pipeline switch | `generation_pipeline.enabled` | existing | committed profiles `false` | `test_committed_profiles_keep_the_pipeline_off_and_name_a_gemini_roster_style` | configurable |
| `FAMILY_GEMINI = "gemini"`, `CAP_CLOUD_REFERENCES_FORBIDDEN` | `generation_pipeline_runtime.py` | n/a | n/a | `test_the_gemini_family_names_...`, `test_rr01_...` | protocol-bound |
| Codes `seed_unsupported`, `cloud_not_allowed`, `gemini_references_unbound`, `generator_unavailable`, `generator_identity_mismatch` | runtime / orchestrator | fixed wire codes (regex-checked) | n/a | `test_a_seed_is_refused_...`, `test_cloud_not_allowed_...`, `test_unbound_reference_bytes_...`, `test_the_generator_is_built_once_per_id_...`, `test_a_generator_of_another_identity_...` | protocol-bound |
| `cloud_route = gemini.cloud_references == "forbidden"` (no reference leaves unless rights-checked mode) | `generation_pipeline_runtime.py` `retrieve` | follows `cloud_references` | n/a | `test_rr01_...` and mutant M2 | safety-bound |
| Synthetic per-candidate seeds (the provider has no seed) | runtime `_generate_hosted` | n/a | n/a | `test_a_seed_is_refused_...` | protocol-bound |
| Doubles (`Ref.cloud`, `HybridStages`, `Harness`) | `tests/unit/` | n/a | n/a | labelled test doubles | test-only |

No `defect` literals. No new hidden material default.

### Pre-mortem coverage

New pipeline tests are in `tests/unit/test_generation_pipeline_gemini.py` (`gp-`); generator-level tests are in the pre-existing `tests/unit/test_gemini_generator.py` (`gg-`), cited rather than duplicated.

| Rows | Pinned by | Note |
|---|---|---|
| BQ-01 | gp `test_bq01_...`, `test_a_gemini_job_is_one_request_of_n_calls_and_never_split`, `test_an_invalid_n_is_refused` | |
| BQ-02 | gp `test_bq02_...` | key reuse avoided with `key-2` |
| BQ-03, BQ-05, BQ-06 | gg ledger/budget tests | generator-level |
| BQ-04 | gp `test_bq04_...` | `gemini_call_already_attempted`, no re-spend |
| RR-01 | gp `test_rr01_...`, `test_a_job_without_matched_references_completes_text_only` | |
| RR-02, RR-03, RR-04 | gp `test_rr02_to_rr04_...` (parametrized; an `editor` denial is dropped earlier as `reference_not_usable`), `test_retention_is_not_required_...` | RR-03 also gg `partition_references` tests |
| RR-05..RR-07 | gg rights/partition tests; gp `test_rr_rights_are_recovered_...`, `test_a_record_whose_rights_cannot_be_proven_...` | |
| RR-08 | not pinned beyond the above | see not_run |
| UN-02 | gp `test_un02_...` | NUL and lone surrogate |
| UN-01, UN-03 | gg prompt/Unicode tests | partial; see not_run |
| UN-04, UN-05 | gg | generator-level |
| IB-01 | gp `test_ib01_...`, `test_a_generator_of_another_identity_is_refused_and_not_cached` | |
| IB-02, IB-05 | gg | |
| IB-03 | gp `test_the_cloud_evidence_binds_provider_model_and_generator_kind` | |
| IB-04 | gp `test_ib04_...` | |
| FP-01, FP-02, FP-04 | gp `test_provider_failures_end_the_job_...` (blocked, image_missing, data_invalid, rate_limited, timeout) | failure stays charged, no local client |
| FP-03 | gp `test_fp03_a_failed_candidate_keeps_the_paid_ones_and_caps_the_job` | attempt 2: partial candidates kept, capped |
| FP-05..FP-07 | gg | |
| CL-01, CL-02 | gp `test_cl01_...`, `test_cl02_...`, `test_a_gemini_job_holds_no_local_heavy_slot_...`, `test_a_local_job_holds_a_heavy_slot_...` | |
| CL-03..CL-05 | gp `test_bq04_...` (fail-closed re-run only) | resume out of scope (decision 246) |
| CL-06 | not pinned | cancellation; see not_run |
| PP-01..PP-05 | gg `partition_references` and payload tests | generator-level |
| NQ-01..NQ-05 | not pinned | no queue/quota code was changed in this task; see not_run |

### Checks

| Check | Result |
|---|---|
| `ruff check` (10 changed .py files) | `All checks passed!` |
| `ruff format --check` (same files) | `10 files already formatted` |
| `mypy src/image_correction` | `Success: no issues found in 251 source files` |
| New file | 50 passed |
| Delta suite (`-n 2`, slot limiter; 24 files incl. `test_generation_pipeline*`, `test_gemini_generator`, prompt budget, registry, enhancement, retrieval, acceptance, profile and config tests, `test_evidence_hash_scopes.py`) | 2376 passed, 24 skipped, 4 failed; after the admission fix the pipeline plus gemini files gave 630 passed |
| The other 3 failures | also fail on a clean `git archive HEAD` copy, so not caused by this change: `test_wp12_service_profiles.py::test_standalone_profile_must_own_its_role[vlm-vision-configs/external-qwen.example.yaml-managed gateway]` (`descriptor_connection_identity_mismatch`), `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`, `test_image_generation.py::test_active_managed_generation_refuses_safetensors_without_changing_disabled_edit` (`validate_generation_listener() missing 1 required positional argument: 'info'`) |
| `test_evidence_hash_scopes.py` | unchanged and passing |

Mutants (copied allowlisted tree, each against `test_generation_pipeline_gemini.py` only; 10 of 10 killed; report `.tmp/mutants-report.txt`):

| Mutant | Killed by |
|---|---|
| M1 `heavy=True` for the cloud stage | `test_cl01_...` and the heavy-slot test |
| M2 cloud route inverted | `test_rr01_...` |
| M3 partial send allowed | `test_rr02_to_rr04_...[denied0]` |
| M4 rights sha unchecked | `test_rr_rights_are_recovered_...` |
| M5 identity unchecked | `test_a_generator_of_another_identity_...` |
| M6 in-stage `allow_cloud` unchecked | `test_cloud_not_allowed_...` |
| M7 unbound references unchecked | `test_unbound_reference_bytes_...` |
| M8 per-job n unchecked | `test_bq01_...` |
| M9 seed accepted | `test_a_seed_is_refused_...` |
| M10 admission check off | `test_cloud_not_allowed_...` |

### Residuals (fail closed unless stated)

- Closed in attempt 2: a read-only admission pre-check now refuses with `cloud_budget_exhausted` (400); the atomic reservation stays authoritative for the race.
- Closed in attempt 2 (F1): the call record is a live entry in the job record, registered before the call and updated on every exit, so an overrun, a cancel, the deadline or a shutdown keeps it in `cloud_generation`.
- In `rights_checked` mode the knowledge request is still `destination="local"`; rights are enforced by `partition_references` and the all-or-nothing check.
- No resume continuation (GEN-RESUME, decision 246); a re-run is refused.
- Gemini returns no seeds; the numbers in the record are slot indexes, labelled `seed_kind: slot_index` (attempt 2, F4).

### `not_run`

- Live Gemini calls, network, `.secrets`: forbidden by the brief.
- CRLF/Linux platform runs; GPU runs: not available here.
- Full suite: not run in the worktree (CI is canonical).
- Pre-mortem rows CL-06, NQ-01..NQ-05, RR-08 and the pipeline-level forms of UN-01, UN-03: not pinned with a new pipeline test; the code paths they target are unchanged here (generator-level tests or cancellation/queue code untouched).

## Handoff (attempt 1, superseded by attempt 2 below)

- **Current status:** implemented and self-reviewed; changes unstaged in `r3-gen-gemwire`; lint, types, new tests and 10 mutants clean; 3 unrelated baseline failures in the delta run.
- **What was already done:** the full list in "Important changes" and the tables above; scratch (`.tmp/gemwire`, `.tmp/mutants`, `.tmp/mypy-gemwire`, `.tmp/base-head`, `.tmp/runpt.sh`) removed, only `.tmp/mutants-report.txt` kept.
- **What the next agent must do:** review all dimensions in one pass (the Research evidence and Configuration audit tables first); stage and commit (PM); decide the residuals above; GEN-RESUME later.
- **What must not be repeated:** do not call `stages.limits` at admission (it breaks the job-deadline timing test); do not widen evidence scopes; do not edit `test_evidence_hash_scopes.py`; do not add a fallback between Gemini and local generators.

## Attempt 2 (PM-deduplicated review list: F1 blocking, F2-F6, Gemini P3)

### Rulings applied

| Item | Ruling | Result |
|---|---|---|
| F1 (P2) | Every call that may have reached the provider leaves a durable `cloud_generation` record on every terminal | A live entry dict is registered through `StageContext.cloud_record` before `generate` is awaited; the job record holds it by reference and the next transition or the terminal write persists it. `GeminiProgress` (lineage, reserved, dispatched, finished slots) is filled by the generator before the reservation, per dispatch and per finished slot, so a cancelled call still reports. `GeneratorCallError.record` and `GeneratedChunk.cloud` are removed (one path) |
| F2 | Keep k valid paid candidates, cap `n_incomplete`, also after an overrun with k<n | `generate(allow_partial=True)` returns the finished slots plus `failure`; a partial `GeneratedChunk` (`failure` set) is validated (1..n images, one length, strictly increasing seeds inside the call range) and its missing seeds go to `failed_seeds`. An overrun or the job deadline salvages the finished slots of the cut-off call (`StageContext.salvage`); a caller cancel or shutdown does not turn them into candidates. The generator default stays all-or-nothing |
| F3 | Pixel bound before any upload, precise cause | `_stage_cloud_references` reads each reference header with `max_image_pixels=binding.reference_max_pixels` and raises `gemini_reference_pixels_exceeded` before a call is reserved |
| F4 | Label the placeholder seeds | job `generation.seed_kind` and entry `seed_kind` are `slot_index` on the cloud route |
| F5 | Docs | overlay comment rewritten (retrieval is local; grant tuple checked at staging); residual wording fixed |
| F6 | R1, R2 tests | see Tests |
| Gemini P3 | Read-only admission pre-check | `_check_cloud_budget` (gemini only, separate stage method `remaining_cloud_calls`, never `limits`) refuses `cloud_budget_exhausted` (400) when remaining < n; an unreadable budget defers to the reservation; the atomic reservation stays authoritative (race test) |

### Configuration audit (rows added or changed)

| Value | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Reference pixel bound of a hosted call | derived: `_binding.reference_max_pixels = generator.max_output_pixels` (`...gemini.max_output_pixels`, 1..16_777_216) | `read_encoded_image_header(max_image_pixels=...)` before any upload | overlay (existing field) | `test_f3_an_oversized_reference_is_refused_before_any_call_is_paid` (`max_output_pixels=12` refuses 16 px, 0 calls, 0 charged), `test_f3_a_reference_at_the_bound_is_sent` | artifact-bound (derived from the configured generator) |
| Partial-delivery switch | none: `allow_partial=True` is passed by the pipeline only; the generator default stays `False` | keyword argument | n/a (code contract, not a deployment choice) | `test_allow_partial_delivers_the_finished_slots_with_the_failure`, `test_allow_partial_still_raises_when_no_slot_finished`, `test_one_failed_candidate_fails_the_request_without_a_partial_result` | protocol-bound |
| Admission budget read | `...gemini.max_calls_total` (existing) | advisory read, no new setting | overlay | `test_bq02_...`, `test_the_precheck_refuses_only_when_the_remaining_budget_is_below_n`, `test_the_admission_budget_read_is_advisory_...`, `test_an_unreadable_budget_defers_...` | configurable (existing) |
| `seed_kind` value `slot_index` | none | fixed evidence label | n/a | `test_fp03_...`, F1 tests | protocol-bound |
| Entry outcomes `dispatching`, `interrupted`, `failed`, `partial`, `completed` | none | fixed evidence vocabulary | n/a | F1 tests (`interrupted`), `test_fp03_...` (`partial`), `test_provider_failures_...` | protocol-bound |

No other value changed. No profile changed (an overlay comment only), so the three profile suites were not rerun.

### Pre-mortem rows touched

| Row | Test |
|---|---|
| FP-03 (rewritten) | `test_fp03_a_failed_candidate_keeps_the_paid_ones_and_caps_the_job` |
| CL-06 (cancel, shutdown, overrun, deadline exits; was not pinned for Gemini) | `test_f1_*` (each exit in both reference modes) |
| BQ-02 | `test_bq02_an_exhausted_total_budget_is_refused_at_admission_...` plus the race test |
| RR-02..RR-04 | `test_f6_r2_...` (policy, version and payload mismatch withhold all references) |
| RR-08 (staged but text-only) | `test_f6_r1_staged_references_are_never_sent_when_the_prompt_goes_text_only` |

### Sibling sweep (bug classes)

- **Evidence lost on an abnormal end (F1):** swept every exit of `_generate_hosted` (success, `GeminiGeneratorError`, cancel, any other exception through `finally`), the reservation failure before dispatch (entry `failed`, `reserved_calls=0`) and the persistence path (`_advance`, `_finalize_incident`, the cancel and shutdown terminals all copy `run.record`). Not covered, recorded as a residual: a hard process kill during a call.
- **Partial results (F2):** swept the producers of partial output (fail-fast failure, overrun, deadline); cancel and shutdown intentionally drop the images (no result was asked for). Chunk validation covers range, order, duplicates, count and ragged lengths (`test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase`).
- **Unchecked bound before paid work (F3):** the reference pixel bound was the only limit the hosted route checked after generation; prompt length, reference count and bytes were already refused before the reservation. Residual: on the local route an oversized reference is still found after generation (`reference_items` `ValueError` becomes `internal_error`); that route costs GPU time, not provider calls, and is unchanged here.
- **Mislabelled evidence (F4):** the only other numbers derived from slot position are `failed_seeds` and the candidate `seed`; both sit in the document that now carries `seed_kind`.

### Tests

| Test file | What |
|---|---|
| `test_generation_pipeline_gemini_evidence.py` (new) | F1 overrun, cancel, shutdown and deadline in both reference modes (k=0 and k=1 where the terminal keeps images); F2 keeps k with the caps and the zero-success failure; partial-chunk validation table; F3 both sides of the bound; F6 R1 and R2 (three tuple fields); pre-check refusal and the one-slot-left admission |
| `test_generation_pipeline_gemini.py` | bq02 rewritten, advisory-read race test, unreadable-budget test, fp03 rewritten, rr01 and the rights_checked test read the job record |
| `test_gemini_generator.py` | `allow_partial`, progress on a cancel, `remaining_calls` |

### Checks

| Check | Result |
|---|---|
| ruff check | `All checks passed!` |
| ruff format --check | `254 files already formatted` |
| mypy `src/image_correction` | `Success: no issues found in 251 source files` |
| Delta tests | 1027 passed, 1 failed in 170 s (`test_generation_pipeline*`, `test_gemini_generator`, `test_json_depth`, `test_evidence_hash_scopes`, `test_generation_registry`, `test_generation_prompt_budget`); the 1 failure is the baseline inventory mismatch below |
| Baseline failures (files not touched here) | `test_json_depth.py::test_closed_capability_inventory` (mismatch inside the untouched `images_edit_served_evidence.py`, argument `context=EDIT_EVIDENCE_PROJECTION_CONTEXT`); the three attempt-1 baseline failures: `test_r3_gen_8gb_profile::test_example_differs_from_dev_only_in_the_documented_fields`, the `test_wp12_service_profiles` external-qwen managed-gateway case, `test_image_generation` safetensors refusal |
| Latent attempt-1 defect fixed on the way | `_remember_rights` parsed the stored bundle with an unbounded `model_validate_json`; it now uses `parse_stored_bundle` (the bounded parser), so the depth inventory sees no site from this task |

### Mutants (copied allowlisted tree; focused tests: both Gemini pipeline files and `test_gemini_generator.py`; report `.tmp/mutants-report-2.txt`)

11 of 11 killed (`-x`, 2 workers each).

| Mutant | Killed by |
|---|---|
| A1 `allow_partial` accepted with no finished slot | `test_provider_failures_end_the_job_...`, `test_allow_partial_still_raises_when_no_slot_finished` |
| A2 entry not registered before the await | `test_f1_a_stage_overrun_keeps_the_record_...[0-forbidden]` |
| A3 overrun salvage skipped | `test_f1_a_stage_overrun_...[1-forbidden]` |
| A4 deadline salvage skipped | `test_f1_the_job_deadline_...[1-forbidden]` |
| A5 reference pixel bound unchecked | `test_f3_an_oversized_reference_...` |
| A6 pre-check never refuses | `test_the_precheck_refuses_only_when_...` |
| A7 `seed_kind` not labelled | `test_fp03_...` |
| A8 (attempt-1 R1) `sent = staged` | `test_f6_r1_...` |
| A9 (attempt-1 R2) grant tuple unchecked | `test_f6_r2_...` |
| A10 partial chunk range/order unchecked | `test_f2_a_partial_chunk_must_stay_inside_its_call_and_increase` |
| A11 interrupted images not salvaged | `test_f1_a_stage_overrun_...` |

### `not_run`

- Live Gemini calls, network, `.secrets`, GPU, Linux and CRLF platform runs, the full suite (CI is canonical).
- `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`: no profile or example changed, so not rerun.
- Replay of the attempt-1 mutants M1..M10: their targets are unchanged, superseded.

### Residuals

- A hard process kill mid-call keeps the ledger reservations (durable) but not the in-memory entry.
- Local-route oversized references still end `internal_error` after generation (see sweep).
- Entry outcome `interrupted` does not say which of cancel, overrun, deadline or shutdown ended the call; the job state, caps and reason carry that.

## Handoff (attempt 2)

- **Current status:** F1-F6 and the pre-check implemented and self-reviewed; changes unstaged in `r3-gen-gemwire`; lint, format, types and the delta tests clean apart from the listed baseline failures; mutant results above.
- **What was already done:** the rulings, tests, audit rows and sweep above; the stale overlay comment and residual wording corrected; scratch removed except the cited mutant reports.
- **What the next agent must do:** re-review the delta only (F1..F6 fixed, no regression in the changed lines; start with `tests/unit/test_generation_pipeline_gemini_evidence.py`); stage and commit (PM); decide the residuals.
- **What must not be repeated:** do not call `stages.limits` at admission; do not rename `_one_call` or change the `client.aio.interactions.create(**self._interaction_arguments(blocks))` expression (the depth inventory pins them); parse stored bundles only with the bounded parser; do not make `allow_partial` the generator default; do not widen evidence scopes or edit `test_evidence_hash_scopes.py`; do not add a fallback between Gemini and local generators.

## Attempt 3 (Opus N1 only, last review round)

**N1 (P2, reproduced; class: an admission refusal ordered before identity and replay resolution).** `submit` ran `_check_cloud_budget` before `lookup_replay`, so a retry with the same key after the budget was spent, or while the job held its slots, returned `cloud_budget_exhausted` 400 instead of the existing job. Invariant: a replay never runs new-job admission. Fix: in `generation_pipeline.py` `submit` the read-only budget check now runs inside the admission lock, after `lookup_replay` returned nothing and before the queue-capacity check; its docstring says "NEW hosted job". A new key still meets it; an expired idempotency key replays nothing and is a new job, so it meets it too.

### Sibling sweep (every check on the `submit` path)

| Check | Position | Verdict |
|---|---|---|
| `generation_pipeline_disabled` 503, `service_closing` 503 | before everything | existing behaviour, unchanged: the service takes no request at all in these states (replays included); not moved |
| `_resolve` validation (prompt, enhanced prompt, `allow_cloud` type, seed, generator, count, `plan_calls`, the `cloud_not_allowed` 403) | before the digest | request validation that shapes the digest. Settings are static, so a request that created a job passes it again; a request that fails it never created a job and has nothing to replay. Not an admission-state check; not moved. Pinned by `test_n1_request_validation_still_precedes_the_replay_lookup` |
| idempotency conflict (same key, other request) | inside `lookup_replay` | already before admission; now also before the budget (`test_n1_the_same_key_with_another_request_is_a_conflict_...`) |
| `generation_queue_full` 429 | after the replay lookup | already correct before this task (existing 429 test in `test_generation_jobs_api.py`) |
| `_check_cloud_budget` | moved to after the replay lookup | fixed |
| reference-mode and pixel checks (`_stage_cloud_references`) | inside the job's stage, not at admission | never run on a replay (a replay runs no stage); nothing to move |

### Tests (`test_generation_pipeline_gemini_evidence.py`, N1 block)

- `test_n1_a_replay_after_the_budget_is_spent_returns_the_existing_job` (replay: `created=False`, same `job_id`; a new key still gets `cloud_budget_exhausted` 400; one provider call, one charged).
- `test_n1_a_replay_while_the_job_holds_its_slots_returns_the_existing_job` (hung `Staged` double, both slots reserved; replay returns the job; a new key is refused).
- `test_n1_the_same_key_with_another_request_is_a_conflict_not_a_budget_refusal` (`idempotency_key_reused` 409).
- `test_n1_request_validation_still_precedes_the_replay_lookup` (`cloud_not_allowed` 403 for the same key without the opt-in).

### Checks

| Check | Result |
|---|---|
| Affected tests (`test_generation_pipeline_gemini_evidence.py`, `test_generation_pipeline_gemini.py`, `test_generation_pipeline_failures.py`, `test_generation_jobs_api.py`) | `164 passed` |
| ruff check | `All checks passed!` |
| ruff format --check | `692 files already formatted` |
| mypy `src/image_correction` | `Success: no issues found in 251 source files` |
| LF | 0 CRs in both edited files |

### Mutants (copied allowlisted tree; both Gemini pipeline files; report `.tmp/mutants-report-3.txt`): 4 of 4 killed

| Mutant | Killed by |
|---|---|
| budget check also put back before the replay lookup | `test_n1_a_replay_while_the_job_holds_its_slots_...` (2 failed) |
| budget check removed | `test_bq02_...` |
| `remaining < n` weakened to `<=` | `test_bq02_...` (2 failed) |
| opt-in 403 check off | `test_cloud_not_allowed_is_refused_at_admission_and_inside_the_stage` |

### `not_run`

Full suite (CI is canonical); the attempt-2 baseline failures (files untouched); live Gemini, network, GPU, `.secrets`; profile suites (no profile changed). No configuration value changed, so there is no new audit row (the pre-check keeps reading the existing `...gemini.max_calls_total`).

### Handoff (attempt 3)

- **Current status:** N1 fixed and self-reviewed; changes unstaged (`generation_pipeline.py`, the evidence test file, this file); checks above clean.
- **What was already done:** the move, the sibling sweep, four tests, four mutants, lint, format, types.
- **What the next agent must do:** re-review the delta only (the `submit` order and the N1 tests); stage and commit (PM).
- **What must not be repeated:** do not run `_check_cloud_budget` before `lookup_replay`; do not move request validation after the digest; do not call `stages.limits` at admission; keep the admission check advisory (the reservation stays authoritative).
