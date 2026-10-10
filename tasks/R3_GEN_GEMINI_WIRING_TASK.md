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

Gemini is all-or-nothing: `generate()` reserves all n slots atomically and one failed image fails the request (FP-03, `test_fp03_a_failed_candidate_discards_the_whole_request`). The pipeline's partial-candidate semantics (`n_incomplete`, keep what was produced) do not apply because a Gemini job is one `GenerationCall(0, n)`; a failure yields zero candidates and `FAILED` with the precise reason. Reserved calls that reached the provider stay counted.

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
| FP-03 | gp `test_fp03_...` | all-or-nothing |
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

- No total-budget pre-check at admission: `generate()` checks before spending, so an exhausted budget fails the job (`cloud_budget_exhausted`), not the submit.
- A stage overrun cancels the in-flight call, which stays charged; its record appears only in the exception note, not in `cloud_generation`.
- In `rights_checked` mode the knowledge request is still `destination="local"`; rights are enforced by `partition_references` and the all-or-nothing check.
- No resume continuation (GEN-RESUME, decision 246); a re-run is refused.
- Gemini returns no seeds; seeds in the record are synthetic.

### `not_run`

- Live Gemini calls, network, `.secrets`: forbidden by the brief.
- CRLF/Linux platform runs; GPU runs: not available here.
- Full suite: not run in the worktree (CI is canonical).
- Pre-mortem rows CL-06, NQ-01..NQ-05, RR-08 and the pipeline-level forms of UN-01, UN-03: not pinned with a new pipeline test; the code paths they target are unchanged here (generator-level tests or cancellation/queue code untouched).

## Handoff

- **Current status:** implemented and self-reviewed; changes unstaged in `r3-gen-gemwire`; lint, types, new tests and 10 mutants clean; 3 unrelated baseline failures in the delta run.
- **What was already done:** the full list in "Important changes" and the tables above; scratch (`.tmp/gemwire`, `.tmp/mutants`, `.tmp/mypy-gemwire`, `.tmp/base-head`, `.tmp/runpt.sh`) removed, only `.tmp/mutants-report.txt` kept.
- **What the next agent must do:** review all dimensions in one pass (the Research evidence and Configuration audit tables first); stage and commit (PM); decide the residuals above; GEN-RESUME later.
- **What must not be repeated:** do not call `stages.limits` at admission (it breaks the job-deadline timing test); do not widen evidence scopes; do not edit `test_evidence_hash_scopes.py`; do not add a fallback between Gemini and local generators.
