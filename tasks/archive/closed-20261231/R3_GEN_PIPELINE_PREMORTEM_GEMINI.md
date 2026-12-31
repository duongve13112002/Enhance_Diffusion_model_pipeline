> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# GEN-PIPELINE Pre-Mortem Supplement (Gemini)

- **Author:** Gemini 3.8 Flash (High), other-family supplement to Claude Opus 5.5 pre-mortem (`notes/R3_GEN_PIPELINE_PREMORTEM.md`).
- **Target:** GEN-PIPELINE orchestrator, durable store, API, CLI. Evidence read at INT `dac85fb` in `src/image_correction/`.

## 1. Corrections to Claude Catalogue

| Item | Claude Claim | Code Fact & `file:line` Evidence | Impact |
| --- | --- | --- | --- |
| Enhance signature | `PromptEnhancer.enhance` at `prompt_enhancement.py:683` (line 19) | Line 683 is `from_resolved`. `enhance()` is defined at `prompt_enhancement.py:779-794`. Claude missed `escalation_job_id: str | None = None` (`:793`), which raises `ValueError` if Claude escalation is enabled and id is `None` (`:810-811`). | Orchestrator must pass `escalation_job_id`. |
| Generator close | `image_generation_client.py:535` and `:834` (line 20) | In `image_generation_client.py`, `close()` is at line 543 (file has 670 lines; line 535 is param assignment). `:834` is `reference_generation.py:834`. | Correct lifecycle hook call sites. |
| Cross-actor error | DL-12 & IR-03 claim 404 for cross-actor access (lines 93, 183) | `correction_jobs_api.py:1328-1331` (`_owned_job`) raises 403 `correction_job_forbidden`, NOT 404. `correction_jobs.py:699-707` raises 409 conflict, NOT 404. | API contract must expect 403 on foreign job, 409 on key conflict. |
| Planner signature | `plan_generation_prompt(service, *, request_id, original_prompt, allow_cloud)` (line 15) | `generation_planning.py:47` accepts `escalation_job_id: str | None = None`. Also `generation_retrieval.py:185,211` already accepts and forwards `escalation_job_id`. | Escalation ID wiring is already present at INT. |

## 2. Disagreements with Invariant and PM Decisions

1. **Disagreement on Invariant Terminal State at Deadline (DL-03 vs R-205):** Claude invariant and DL-03 state that unverified candidates at deadline end in `timed_out`. **Correction:** Under R-205 (Decision 219), in automatic mode at job deadline, deliverable candidates end `completed_unverified` (never passed), NOT `timed_out`. `timed_out` is reserved strictly for when zero candidates were generated.
2. **Disagreement on PM-1 (Source of Licence Duties):** Claude proposes extending `GenerationReferenceBundleBody` (re-opening Wave 2 GEN-RETRIEVAL). **Disagreement:** Re-opening Wave 2 invalidates frozen hash scopes across retrieval modules. Under R-238, duties are conditional on generator use. A digest-bound registry lookup against frozen `AutoBundleRights(policy_id, version_id, payload_sha256)` preserves schemas, avoids hash scope invalidation, and fails closed via digest mismatch (LC-04).
3. **Disagreement on PM-2 / IR-05 (`awaiting_selection` on restart):** Claude leaves `awaiting_selection` intact without recovery action. **Disagreement:** If the server restarts, memory timers for `selection_deadline_seconds` vanish. A restart recovery sweeper must inspect `awaiting_selection` jobs: if elapsed wall time exceeds `selection_deadline_seconds`, it must resolve `deadline_default` immediately; otherwise re-arm the timer.
4. **Disagreement on PM-3 (`awaiting_selection` vs `deadlines.job_seconds`):** Decoupling `awaiting_selection` without accounting for active execution time will starve subsequent stages: if active stages used 55s of 60s before a 3600s manual wait, a subsequent `correcting` stage (R-165) would immediately timeout. `deadlines.job_seconds` must bound *active CPU/GPU execution time* only, excluding pause duration.
5. **Invariant Gap in Generate-Then-Correct (R-165):** Invariant lacks terminal state mapping when generation passes but correction fails. If generation passes and correction fails, the job must return the passed generation artifact as `completed` with `correction_failed` in evidence, NOT fail the entire job.

## 3. New Attack Rows

| ID | Class | Concrete Scenario | Expected Safe Result | Pinning Test |
| --- | --- | --- | --- | --- |
| CL-14 | CL | All generation chunks fail (0 candidates produced); orchestrator invokes acceptance. | Orchestrator short-circuits to `failed` (`generator_failed`). Never calls `accept_generation_candidates` with `candidates=()`, which raises `candidates_invalid` (`generation_acceptance.py:1201`). | P `test_zero_candidates_short_circuits_acceptance` |
| CL-15 | CL | `AsyncImageGenerationClient` built with internal `_enhancer` invoked at Stage 4. | Stage 4 client must have `enhancer=None`. An internal enhancer causes duplicate VLM enhancement or `enhanced_prompt_refused_mode_off` (`image_generation_client.py:349,366`). | P `test_text_generator_client_has_no_internal_enhancer` |
| CL-16 | CL | Selected generator family has no prompt template in `enhancement.prompt_ids`. | `PromptEnhancer.enhance` raises `ValueError` before fallback (`prompt_enhancement.py:817-819`). Caught at admission or fails closed as `failed` (`generator_family_unsupported`). | P `test_unconfigured_generator_family_fails_closed` |
| CL-17 | CL | DINO embedding service returns empty vector array or length mismatch. | Unpack `candidate_vector, *refs = embeddings.vectors` (`generation_acceptance.py:800`) raises `ValueError` outside try-block. Handled as `DinoMetric(status="unavailable", cause="embedding_shape_invalid")`. | P `test_dino_empty_vectors_handled_as_unavailable` |
| DL-13 | DL | Deadline reached after candidates produced, but before acceptance completes. | Under R-205, terminal state is `completed_unverified` with produced candidates, NOT `timed_out`. (Corrects DL-03). | P `test_deadline_with_candidates_is_completed_unverified_r205` |
| DL-14 | DL | Job in `awaiting_selection` reaches `selection_deadline_seconds` without user action. | Top candidate selected automatically with `selection_status="deadline_default"` (`generation_acceptance.py:1092,1146`), not stalled. | J `test_selection_deadline_defaults_to_top_candidate` |
| FT-25 | FT | Allocated references exceed generator pixel area budget (`sum(w*h) > max_total_pixels`). | `ReferenceGenerationClient.generate` raises `reference_pixel_budget_exceeded` (`reference_generation.py:624`). Dropped to text-only with cap `reference_pixel_budget_exceeded`. | P `test_reference_pixel_budget_exceeded_capped` |
| FT-26 | FT | Planner service misconfigured with `include_source_image: true`. | `plan_generation_prompt` raises `PlannerSourceImageMissingError` (`generation_planning.py:59`). Fails closed as `failed` (`planner_source_image_misconfigured`). | P `test_planner_source_image_missing_fails_job` |
| FT-27 | FT | Planner returns ledger unbound to original prompt (`GenerationPlanningError`). | `GenerationPlanningError` (`generation_planning.py:91-96`) terminates job as `failed` (`ledger_binding_mismatch`). Never proceeds to text-only generation. (Distinguished from FT-01). | P `test_planner_binding_mismatch_fails_job` |
| FT-28 | FT | Generate-then-correct dispatcher is full (503) or closing upon candidate handoff. | Generation output retained and served; terminal outcome reflects generation verdict, with `correction_status="correction_dispatcher_full"`. | P `test_correction_dispatcher_full_preserves_generation` |
| RT-08 | RT | Timezone-naive datetime passed as `horizon` to `retrieve_generation_references`. | `allocate_generation_references` raises `ValueError` (`generation_references.py:428`) which escapes `generation_retrieval.py:613`. Enforce timezone-aware UTC in orchestrator. | P `test_retrieval_horizon_naive_datetime_handled` |
| ID-13 | ID | Composed prompt exceeds generator token limit; roster dropped (`roster_over_budget`). | Generator call must switch from `ReferenceGenerationClient` to `AsyncImageGenerationClient` (text-only). Never send references without roster text. | P `test_roster_over_budget_switches_to_text_client` |
| IR-09 | IR | Process restart while job is in `awaiting_selection` and wall deadline has passed. | Recovery inspects persisted `awaiting_since`; resolves `deadline_default` and transitions to terminal; never hangs indefinitely. | J `test_recovery_awaiting_selection_expired` |
| PP-07 | PP | Windows file handle held by verifier/reader during candidate file rename/delete. | Handlers explicitly close file descriptors via context manager before rename/cleanup; avoids WinError 32 `PermissionError`. | J `test_windows_candidate_file_handles_closed_before_rename` |
| CF-06 | CF | Service profile `correction` hosts generation orchestrator without optional section. | `STANDALONE_OPTIONAL_SECTIONS["correction"]` (`config.py:5820`) lacks `generation_pipeline`. Must be added to allow orchestrator hosting without validation failure. | C `test_standalone_correction_admits_generation_pipeline` |
| CF-07 | CF | `GenerationPipelineSettings.require_explicit_profile` (`config.py:6215-6222`) rejects missing blocks. | Adding new settings (`deadlines`, `store`) breaks `set(model_fields) - set(value)`. Config factories and profiles must declare them simultaneously. | C `test_explicit_profile_validator_updated_with_new_sections` |

## 4. Truthful Reporting and Unverified Assumptions

- **Verified:** All `file:line` citations verified against INT `dac85fb` source files under `src/image_correction/`.
- **Assumption (unverified):** Exact wire behavior of Gemini text-only image generation via `interactions.create` (R-223) cannot be verified without network or SDK live execution; deferred to GEN-GEMINI.
- **Limitation:** In accordance with constraints, no commands, external networks, subagents, or background tasks were executed.
