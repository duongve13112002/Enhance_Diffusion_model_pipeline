> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-FIX: count observation, surplus REMOVE-k, final-count attestation, optional count reseed (decision 295)

## Task brief

- **Task name:** R3-COUNT-FIX
- **Responsible role:** `opus-count-fix`, implementer
- **Task difficulty and assigned model:** high risk (edit authorization, false passes, evidence-hashed prompts); Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)
- **Reasoning effort and reason:** high (set by the brief).
- **Preloaded skills:** none loaded (config-audit, handoff-report available).
- **Objective:** F1 count observation (integer per COUNT item, typed exact/at_least/at_most/unquantified, app-side comparison, direction and delta, unknown never passes); F2 automatic REMOVE-k of a surplus (SAM instances, VLM picks k, bounded automatic plural approval); F4 final-count attestation (only on a qualified count-verifier route, R-073); F3 count reseed option (default off). F5 out of scope (Vast).
- **Requirements:** R-050, R-073, R-195, R-246, R-218, R-248 (also R-075, R-076, R-187, R-188, R-249).
- **Decisions:** 295, 282, 278, 287-291, 185/186/191, 236, 130.
- **Base:** `14442f04` (worktree `.tmp/worktrees/r3-count-fix`, branch `r3-count-fix-20261013`).
- **Constraints:** worktree only; no `.git` writes; CPU only; labelled doubles; defaults unchanged except decision-295 behaviour.

## Progress log

- Session 1 read: CLAUDE.md, brief, N087, pre-mortem, AGENT_TASK_TEMPLATE, R3_ADD_EDITOR_PLACED_TASK, EDITOR_VLM_RULES, PLATFORM_GPU_RULES, docs/verification.md, LESSONS digest, REQUIREMENTS rows, DECISIONS 278/282/287-291/295.
- Code read: `observation_verify.py` whole (V02 / GEN V01, answers map to status, no count field); `add_counts.py` whole (numeral reader: Nd runs + structural Han; word numerals deliberately unreadable); `audit_plan.Requirement` (no numeric count field; COUNT = text + depends_on); planner prompt `requirement_planner.py:1235-1310` (contract_version 3, count excerpt = quantity words, e.g. "three").

- Session 2 read: `visual_verifier.py` request models + `build_observation_call`/`build_generation_call`/`_validate_*_output`; `verification_contracts.py` (RequirementCheck, VerificationPayload); `generation_acceptance.py:100-660` (CandidateVerdict pass allowlist, `_ledger_rows` label = text + "(about: subject)"); `candidate_coordinator.py:800-1030,1358-1396,2140-2270` (G17 sites, `_editor_placed_counts`, `_is_reviewable`, `automatic_global_pass` pattern); `config.py:5342-5378` (`CorrectionReviewSettings`); pre-mortem whole.

- Session 3 read: `correction_review_operator.py:1350-1630` (automatic mint, G29 at :1484, plural approval = all SAM candidates), `support_assembly.py:780-920` (plural approval set must equal every SAM candidate), `observation_audit.py:1-870` (edit proposal schema: scope/target/operation, remove -> `selection: all`), `generation_pipeline.py:2290-2530` (`_execute`, single verification stage, no retry loop).
- Session 3 code (F1 in progress): NEW `src/image_correction/count_observation.py` (CountBound, CountDirection, wire forms, `compare_count`, `is_typed`, `contradicts_text`, `CountObservation`, `count_check_status`, `attested_match`). `verification_contracts.RequirementCheck.count` added (exclude when None, validator: satisfied needs observed + no surplus/deficit).
- **Next:** `observation_verify.py` count items + conditional revisions; `visual_verifier.py` Literals + `count_text`; generation `count_text` = raw ledger text; tests; then F4, F3, F2.
- **Status rule revised (monotone):** F1 only demotes `satisfied` to `unverifiable`. It never turns a `no` answer into anything else and never promotes. An unreadable numeral ("1,200", "3-4") leaves the reading untyped rather than contradicted. A relative edit form ("two more") is untyped. F4 must also require an observation count revision, because a V06 payload could carry a forged `count`.

- Session 4 code: `observation_verify.py` count items + `EditRevision`/`GenerationRevision` Literals; `visual_verifier.py` (V04/V05/GEN V02 revisions, count system texts appended when `asks_count`, `_generation_prompt_revision`, `_count_texts`); `verification_contracts` Literal V04/V05; `vlm_diagnostic.verification_stage` uses `edit_revision` + count text; `generation_acceptance` sets `count_text` = raw ledger text on COUNT rows. `CountObservation` is not model-strict (enum values read back from JSON). Tests updated (fixtures with COUNT items): `generation_acceptance_doubles` (`count_reading`), `test_generation_verification` (V02), `test_vlm_diagnostic` (V04). Focused suites green except `test_generation_verification_escalation.py` (19 fail; escalation label None, investigating: likely the escalation merge/label path checks `GEN_OBSERVATION_VERIFY_V01` or the `claude_reply` fake lacks count fields).
- Escalation fixed (`claude_reply` fake lacked count fields; 54 passed). NEW `tests/unit/test_count_observation.py` (80 tests incl. 3 Hypothesis properties). `count_observation.py` declared in the four evidence scope lists (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`); hash-scope + golden + depth + new tests: 322 passed. `prompts/README.md` rows for V04/V05 and GEN V01/V02.
- **Next:** F4, F3, F2; lint; mutants; audit; stale-evidence list.
- F4 design (session 5, in progress): G17 site `candidate_coordinator.py:879-903` (`gate_counted` = editor-placed, decision 291a). Box-placement child jobs (`_is_placement_job`) are the real G17 target: a non-placement "introduces" plan cannot execute without F4 authority. New helper `_count_attested(route, result)`: only when `gate_counted` is false, `automatic_count_pass == "count_verified"`, result PASSED + `final_decision` passed, `visual_report` trusted with `prompt_revision in COUNT_REVISIONS`, no multipass, and (from `ReviewedExecutionRegistry.for_job_route` plan) every content-introducing edit names >=1 COUNT requirement, and every applicable COUNT check is `attested_match`. Settings: `CorrectionReviewSettings.automatic_count_pass` optional (absent = never lift; forbidden outside automatic), `CandidateCoordinatorSettings.automatic_count_pass`, wiring at `candidate_coordinator.py:~2153`. Still to find: the Haiku escalation attribution table ("closed reason").

- Session 6 F4 done: `candidate_coordinator._count_attested` (lazy imports; reads stored authorization plan: requirements kind count, edits `requirement_ids`, `payload_edit_facts`), G17 lift only when `not gate_counted` (291a), `count_attested` initialised before the reviewable block, pass reason `FINAL_COUNT_VERIFIER_ATTESTED` = `final_count_verifier_attested` in `record_automatic_pass`. Requires: setting `count_verified`, result + decision PASSED, `trusted_visual_evidence`, provenance trusted + `live_service` + revision in `COUNT_REVISIONS`, provenance candidate = `decision.candidate_retained_sha256`, no multipass, plan not global (`_requires_global_structure` false; G19/G20 skip final-count jobs), every COUNT requirement checked SATISFIED + `attested_match`, >=1 COUNT, every introducing edit names a COUNT id (list of str). Manual review path untouched. NEW `tests/unit/test_count_attestation.py` (43 passed: positive incl. placement job, off/None, manual, 12 doubtful results, 5 plan gaps, editor-placed no double count, settings refusals, config defaults/override/refusal/outside-automatic). Example comment in `configs/services/correction.example.yaml`, row in `configs/README.md`.
- Haiku escalation attribution table: the only closed table is `planner_attribution.LEDGER_CAUSE_TABLE` (planner ledger reason codes, decision 296e); no verifier/count reason reaches it, so no row added (a dead row would be untestable). PM decision pending user review.
- **Next:** F3 (`GenerationAcceptanceSettings` config.py:6088, `generation_pipeline._execute`), then F2, lint, mutants, audit, stale list, handoff.
- Session 7: lint clean (ruff check, ruff format --check "814 files already formatted", flake8, mypy). Focused suites: 1076 passed, 1 failed (`test_json_depth::test_closed_capability_inventory`: new parse site); fixed with a `_count_attested` row in `tests/fixtures/r3_depth_inventory.json` (149 passed).
- F3 design (session 7, in progress):
  - Config: `generation_pipeline.count_reseed` (optional, absent = off; it sits at the pipeline level because it is cross-validated against `store` and `deadlines`). Fields: `enabled`, `max_rounds` 1..4, `candidates_per_round`, `deadline_share` (0,1], `seed_policy` `next_candidate | new_seed`.
  - Refusals: `enabled` with `interruption_policy: resume` is refused, because extra seeds break the planned-seed resume check (`generation_pipeline.py:2141-2179`); every committed profile uses `fail`. A share that cannot fit one round (`generation_seconds + verification_seconds`) is also refused.
  - Runtime, in `_execute` after the first `stages.accept`: self-hosted only (cloud calls are charged, `cloud_generator`); job caps empty; no automatic pass. Some candidate must have a trusted report with no new issues or uncertainties, identity all matched, and every non-satisfied check a typed count with direction surplus or deficit.
  - Each round: reserve a worst-case `generation + verification` seconds within `deadline_share * job_seconds` and the remaining job time. Generate the new seeds through `_generate(reseed=calls)`, verify only the new candidates, then merge with `rank_candidates` (real ranking). A round that fails or hits a deadline stops reseeding and keeps the verdicts so far. Recorded in `record["count_reseed"]`, never as a cap (caps would forbid every pass).
  - Seeds: `next_candidate` continues the plan's consecutive seeds; `new_seed` is CSPRNG-drawn inside `GeneratorLimits.seed_range` (a new optional field) and recorded.
- Session 8 F3 code done (lint and mypy clean): `_generate(reseed=)` returns `(failed_seeds, last_failure)`; `_count_reseed`, `_reseed_refusal`, `_record_reseed_candidates` (keeps `record["generation"].candidates/produced` complete so `_generation_view` and CLI downloads see reseeded candidates); `_reseed_first_seed`; `_NEW_SEED_DRAWS = 8` (safety-bound). Deviation from the design: a job deadline inside a round is re-raised (normal deadline end, never a pass) instead of keeping the verdicts. Stop reasons: automatic_pass, not_count_only, cloud_generator, resume_policy, max_rounds, deadline_share_spent, job_deadline, candidate_limit, seed_range_unknown, seed_range_exhausted, round_infeasible, verification_timeout. Example comment block in `configs/evaluation/r3-gen-8gb.example.yaml`. NEW `tests/unit/test_generation_count_reseed.py` (being fixed: the double's `plan_text` must equal the prompt).
- **Next:** pass F3 tests; configs/README row; F2 decision; focused suites; lint; mutants; task-file sections; cleanup.
- Session 9: F3 tests green (48), `configs/README.md` row, job-deadline and untyped-surplus tests added after mutants M4/M2; focused suites, mutants, audit, stale list and handoff below. F2 not implemented (see Handoff).

## Design notes (decided; PM decision pending user review where marked)

- **Requested count source (F1).** Planner contract v3 has no numeric field; changing it stales every planner family, so no planner change. 282d precedent: the verifier VLM reads the requested form and number per COUNT item in the same call; the app types the number with `add_counts.numeral_values` over the requirement's count text (generation: raw ledger text, not the "(about: subject)" label). Form is VLM-read, not keyword-parsed.
- **Word numerals** ("three", "ba", "пять") are unreadable by the 282 reader, so the reading is *untyped*: recorded, status keeps the answer mapping subject to the monotone rule. Untyped readings never trigger F2 and never lift G17 (F4). PM decision pending user review: digit/Han numerals only for F2/F4 until a qualified word-numeral reader exists.
- **Forms (wire -> bound):** `exactly`, `at least`, `at most`, `no number` (both); `more or fewer than in SOURCE` -> `relative` (edit only; never compared, never typed, exempt from the text cross-check). Generation refuses the relative form.
- **Status (monotone, `count_check_status`):** only demotes SATISFIED to UNVERIFIABLE, when: counted is `unknown` or out of range; readable numerals contradict the reading (another number, or "no number"); or a comparable stated bound does not MATCH. VIOLATED and UNVERIFIABLE answers are kept. Unreadable numerals ("1,200", "3-4") leave the reading untyped, not contradicted. Wrong types (bool, float, other strings, missing keys) refuse the reply.
- **Record:** `RequirementCheck.count` (`CountObservation`: form, requested, observed, typed, direction, delta) excluded when None; the validator recomputes direction/delta and refuses SATISFIED with no count or a surplus/deficit.
- **Residual risk:** `count_text` is application-supplied and not in `requirements_sha256` (id, kind, text); on generation the ledger digest binds it. A forged `count` in a V06 payload is possible, so F4 requires a count revision and trusted provenance.
- **F4:** new `correction.review.automatic_count_pass: completed_unverified_only | count_verified` (mirrors `automatic_global_pass`; absent = never lift). Lift G17 only when set to `count_verified`, provenance trusted, every COUNT check typed + match, and the job is not editor-placed (291a policy owns that, no double count).

## Configuration impact (written before code)

- **F1 count observation:** no new user value. Count forms, the 0..999 integer range (`add_counts.COUNT_VALUE_MAX`), the wire tokens `none`/`unknown` and the conditional revisions (`OBSERVATION_VERIFY_V04`, `_V05`, `GEN_OBSERVATION_VERIFY_V02`) are protocol-bound. On by default (decision 295), with no switch, because it can only make a check stricter (an unverifiable count never passes).
- **F4 final-count attestation:** new `correction.review.automatic_count_pass: completed_unverified_only | count_verified`. It is optional, and absent means `completed_unverified_only`, so G17 never lifts and existing profiles are unchanged. It is forbidden outside automatic mode, as `automatic_global_pass` is. It is wired into `CandidateCoordinatorSettings.automatic_count_pass`. Example: `configs/services/correction.example.yaml`; schema: `config.py` `CorrectionReviewSettings`.
- **F3 count reseed:** a new optional block `generation_pipeline.acceptance.count_reseed` (`enabled` false by default, `max_attempts` 1..4, `deadline_share` (0,1], `seed_policy` `new_seed | next_candidate`). Absent or disabled leaves today's behaviour byte-identical. The exact path is confirmed when F3 is written; it is recorded in the audit. *Confirmed at code:* `generation_pipeline.count_reseed` with `max_rounds` and `candidates_per_round` (see Configuration audit).
- **F2 REMOVE-k:** reuses `support_preview.max_plural_candidates` (the SAM instance limit) and the route capability view. No new deployment value is planned; any k limit is protocol-bound to `COUNT_VALUE_MAX` and to the SAM candidate count.
- **Not affected:** model, provider, endpoint, device, dtype, workers, timeouts, paths and lifecycle. No service, process or GPU change.

## Invariant (fail-closed allowlist, stated before code)

A count check passes only on answer "yes" with an observed integer 0..999, no contradiction by a readable numeral of the count text and, for a comparable stated bound, an application comparison that matches; the count reading never raises a status. No default 0. Only a typed match (every readable numeral equals the number) feeds F2/F4. REMOVE-k is authorized only for a typed surplus (exact/at_most) on the original ledger, with exactly k SAM instances chosen, bound to (job, ledger item, sorted instance ids, mask digests, union mask digest, request digest); any other plural case keeps G29. G17 lifts only on a declared `count_verified` route with trusted provenance and all counts typed-match. F3 is off unless configured and reseeds only a count-only violation with deadline room.

## Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can the verifier VLM supply the requested number without a planner change? | `requirement_planner.py:1235-1310` (contract v3), `audit_plan.Requirement`, base `14442f04` | raw | No numeric field; COUNT = text + `depends_on`. The verifier reads form/number; the app types it via `add_counts.numeral_values`. | source-verified |
| Which numerals are readable? | `add_counts.py` (282 reader), base `14442f04` | raw | Nd runs + structural Han; word numerals and "1,200"/"3-4" are unreadable, so the reading is untyped. | source-verified |
| Where does G17 fire and what owns editor-placed passes? | `candidate_coordinator.py:800-1030`, decision 291a | raw | `gate_counted` = editor-placed; F4 lifts only when it is false (no double count). | source-verified |
| How is G29 plural approval bound today? | `correction_review_operator.py:1350-1630`, `support_assembly.py:780-920` | raw | Plural approval must equal every SAM candidate; no k-subset path exists (F2 would add one). | source-verified |
| Does `_execute` already loop over verification? | `generation_pipeline.py:2290-2530` | raw | One verification stage; F3 adds bounded rounds after the first accept. | source-verified |
| Can a reseed survive `interruption_policy: resume`? | `generation_pipeline.py:2141-2179` (decision 246) | raw | Resume re-checks stored seeds against the planned seeds, so extra seeds would refuse: config refuses resume + reseed. | source-verified |
| Generator seed range | `generation_pipeline_runtime.py:367-380` (`seed_minimum()`, `max_seed`) | raw | Self-hosted request bindings expose a range; Gemini none, so `new_seed` stops `seed_range_unknown`. | source-verified |
| `secrets.randbelow(n)` | https://docs.python.org/3.12/library/secrets.html; Python 3.12.10 | summary | Returns a CSPRNG int in `[0, n)`; `n` must be positive (guarded by `starts < 1`). | documented |
| `Field(exclude_if=...)`, `StrictBool/StrictInt/StrictFloat`, `allow_inf_nan` | pydantic 2.13.5 (project `.venv`); existing use `config.py:6911-6913` | raw (existing pattern) + tests | Absent block omitted from dumps; strict types refuse coercion (refusal tests pass). | experiment |
| Hypothesis `given`/strategies, derandomized `ci` profile | hypothesis 6.168.3; `tests/conftest.py` profile | summary | Property tests run derandomized by default. | documented |
| Pass-reason/escalation attribution table for counts | `planner_attribution.LEDGER_CAUSE_TABLE` (decision 296e) | raw | Planner-only table; no count reason reaches it, so no row (PM decision pending user review). | source-verified |
| Reused notes | `docs/note/` N087 (count verification research) | summary | Basis for 282d precedent and the stale list. | documented |

## Pre-mortem mapping (`R3_COUNT_FIX_PREMORTEM_GEMINI.md`)

| Item | Status | Tracked test(s) |
|---|---|---|
| 0.1, 1.1, risk 1, 10 (unknown/malformed/out-of-range never passes, no default 0) | covered | `test_count_observation.py`: `test_a_malformed_count_refuses_the_reply`, `test_a_count_item_without_its_count_fields_refuses_the_reply`, `test_a_forged_or_malformed_observation_is_refused`, `test_property_the_count_reading_only_ever_demotes_a_satisfied_answer`; `test_count_attestation.py::test_any_doubtful_reading_or_provenance_keeps_g17[unknown,no_count]` |
| 1.2 plausible wrong integer (reflections, cut-offs) | partial | Prompt text in V04/V05/GEN V02 count instructions (`test_edit_system_text_gains_the_count_text_only_for_counts`); real accuracy is the R-073 qualification (`not_run`). Box anchors per instance: not added (would need a schema change for all routes; deferred). |
| 1.3 match hiding another mismatch | covered | Per-check pass allowlist (every mandatory check satisfied); `test_any_doubtful_reading_or_provenance_keeps_g17[surplus]`, `test_a_plan_the_reading_does_not_cover_keeps_g17[unchecked_count]` |
| 1.4, risk 4 bounds inverted | covered | `test_compare_count_table`, `test_property_comparison_is_the_bound_and_never_matches_without_two_numbers`; mutant M8 killed |
| 1.5, risk 5 unqualified route (R-073) | covered | `test_an_undeclared_route_keeps_g17`, `test_committed_profiles_leave_the_count_pass_absent`, `test_the_count_pass_is_refused_outside_automatic_mode`; qualification evidence `not_run` |
| 2.x, risks 2/3/6/7/9 (F2 authorization) | not done | F2 not implemented; these are the attempt-1 tests of the F2 task (Handoff) |
| 2.6 enhanced-prompt count | covered (F1/F3) | `test_generation_request_types_counts_against_the_raw_ledger_text`, `test_count_texts_type_against_the_ledger_text_not_the_label` |
| 3.1 multilingual numerals | covered (reader 282 + English words, attempt 2) | `test_typing_needs_every_readable_numeral_to_be_the_number`, `test_property_an_english_word_numeral_types_its_value_and_contradicts_any_other`; non-English word numerals untyped (`test_an_untyped_count_miss_is_not_a_count_shortfall`, `test_an_untyped_surplus_is_not_a_count_shortfall`) |
| 3.2-3.5 quantifier grammar | fail-closed | Form is VLM-read; "five or six"/"dozen"/"pairs" have unmatched or unreadable numerals → untyped or contradicted, never F3/F4 (`test_typing_needs_every_readable_numeral_to_be_the_number`). Unit atomicity is an F2 concern. |
| 3.6 injection | existing | Verifier system text treats text as data (unchanged); the app, not the reply, computes direction (`test_a_forged_or_malformed_observation_is_refused`) |
| 4.3 editor-placed ADD | covered | `test_an_editor_placed_pass_is_not_counted_twice` |
| 4.1/4.2/4.4/4.5 composition with REMOVE-k | not done | F2 |
| 5.1, risk 8 F3 deadline | covered | `test_generation_count_reseed.py`: deadline share, job-deadline, round-infeasible/config share refusal |
| 5.2 call budgets | covered (F3; corrected in attempt 2, finding C) | No cloud generator (`cloud_generator` refusal); reseed rounds compose no Claude escalation (`test_reseed_rounds_add_no_escalation_call`, `test_a_count_reseed_round_composes_no_escalation`); rounds bounded by `max_rounds` and `MAX_CANDIDATES_PER_JOB` |
| 5.4 resume | covered | config refuses `resume` + reseed |
| 6.1, 6.2 config bounds/default off | covered | `test_generation_count_reseed.py` config tests; `test_count_attestation.py` config tests |
| 6.3 prompt revisions | covered | `test_only_a_call_that_asks_a_count_changes_revision`, `test_count_free_generation_call_is_unchanged`, evidence-hash-scope test |
| 6.4 JSON depth | covered | `tests/fixtures/r3_depth_inventory.json` row for `_count_attested`; `test_json_depth.py` |

## Tests and mutants

- New test files: `test_count_observation.py` (80, 3 Hypothesis properties), `test_count_attestation.py` (43), `test_generation_count_reseed.py` (48, 1 Hypothesis property). Updated doubles: `generation_acceptance_doubles.py`, `generation_pipeline_doubles.py`, `test_generation_verification.py`, `test_vlm_diagnostic.py`.
- Focused run (session 9, through `test_slot.py`, `-n 2`): 23 files incl. hash scopes, auto-reference golden, JSON depth, config, all `test_generation_pipeline*`, acceptance, resume pipeline, run, verification, batch dispatch: **1426 passed, 1 warning**.
- Lint (session 9): `ruff check` "All checks passed!"; `ruff format --check src tests scripts` "815 files already formatted"; `flake8 src tests` clean; `mypy src` "Success: no issues found in 273 source files". (mypy with tests reports pre-existing errors in other doubles; none in the new test.)
- Mutants (scratch copy `.tmp/r3-count-fix/mut`, focused tests only, `-n 2`):

| Mutant | Site | Result |
|---|---|---|
| M1 cap ignored | `generation_acceptance._count_only_miss` | killed |
| M2 untyped count accepted | `_count_only_miss` | survived → added `test_an_untyped_surplus_is_not_a_count_shortfall` → killed |
| M3 share check off by one | `_count_reseed` | killed |
| M4 no job-time stop | `_count_reseed` | killed (by `test_a_round_that_cannot_fit_the_remaining_job_time_is_not_started`) |
| M5 empty round allowed | `_count_reseed` | killed |
| M6 next seed overlaps | `_reseed_first_seed` | killed |
| M7 new seed not disjoint | `_reseed_first_seed` | killed |
| M8 `AT_LEAST delta >= 0` → `> 0` | `compare_count` | equivalent (delta 0 falls through to MATCH); replaced by `>= -1` → killed |
| M9 untyped attested | `attested_match` | killed |
| M10 stale revision attested | `_count_attested` | killed |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| F4 final-count pass policy | `correction.review.automatic_count_pass` → `CandidateCoordinatorSettings.automatic_count_pass` (`config.py:5364`) | Literal, optional, refused outside automatic mode | `configs/services/correction.example.yaml` (commented); `configs/README.md` row | `test_a_count_pass_override_reaches_the_coordinator`, `test_an_invalid_count_pass_is_refused`, `test_the_count_pass_is_refused_outside_automatic_mode`, `test_committed_profiles_leave_the_count_pass_absent` | configurable |
| F3 switch | `generation_pipeline.count_reseed.enabled` (`config.py:6866`) | StrictBool, explicit | `configs/evaluation/r3-gen-8gb.example.yaml` (commented block) | `test_generation_count_reseed.py` absent/disabled/enabled tests; committed profiles absent | configurable |
| F3 rounds | `count_reseed.max_rounds` | StrictInt 1..4 | same | override 3; invalid values refused; `max_rounds` stop test | configurable (bounds safety-bound) |
| F3 round size | `count_reseed.candidates_per_round` | StrictInt 1..64, capped at runtime by `MAX_CANDIDATES_PER_JOB` | same | override 5; candidate-limit stop test | configurable (bounds safety-bound) |
| F3 deadline share | `count_reseed.deadline_share` | StrictFloat (0,1], finite; must fit one `generation + verification` round | same | override 1.0; 0.74 refusal; share-spent stop test | configurable |
| F3 seed policy | `count_reseed.seed_policy` | Literal `next_candidate | new_seed` | same | `new_seed` override + run test; unknown/exhausted range stops | configurable |
| F3 + resume | `generation_pipeline.store.interruption_policy` | cross-validator refuses `resume` | n/a | resume refusal test | safety-bound (decision 246 seed check) |
| Generator seed range | `GeneratorLimits.seed_range` from the request binding (`seed_minimum()`, `max_seed`) | from validated generator settings | generator profiles (unchanged) | seed-range unknown/exhausted tests | artifact-bound |
| `_NEW_SEED_DRAWS = 8` | n/a | n/a | n/a | Hypothesis disjointness property | safety-bound (bounded retry of a CSPRNG draw) |
| F3 stop-reason strings, `count_reseed` record keys | n/a | n/a | n/a | asserted in tests | protocol-bound |
| F1 forms, `none`/`unknown` tokens, 0..999 range, V04/V05/GEN V02 | n/a | reply validation | `prompts/README.md` | `test_count_observation.py` | protocol-bound |
| `FINAL_COUNT_VERIFIER_ATTESTED` pass reason | n/a | n/a | n/a | `test_a_typed_match_on_a_count_verified_route_passes` | protocol-bound |
| F2 REMOVE-k | not implemented | none added | none | none | n/a |

No model, provider, endpoint, device, dtype, worker, timeout, path or lifecycle value changed. No `defect` literal found.

## Stale evidence and requalification (never relabel)

- **Prompt revisions:** calls asking a COUNT item now use `OBSERVATION_VERIFY_V04/_V05` and `GEN_OBSERVATION_VERIFY_V02`. Any live evidence for COUNT-bearing families recorded under V02/V03/GEN V01 is stale for count claims. Count-free calls keep their revision (tested).
- **Evidence hash scopes changed** (new `count_observation.py` plus edited in-scope modules): `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`; `config.py` also sits in `embedding_live_smoke` and `gemini_smoke`. Frozen manifests from base `14442f04` do not match. Script-pinned source hashes are stale too: WP9 (`scripts/wp9_gemini_diagnostic.py`: `observation_audit.py`, `observation_verify.py`, `verification_contracts.py`, `config.py`) and WP10 (`scripts/wp10_vlm_live_requalification.py`: `config.py`).
- **R-073 count-verifier qualification:** never existed; no profile may set `count_verified` until it does.
- **R-218 false-pass benchmark** rows for count families; **R-249 latency**: F3 rounds are outside the normal-path target and were never measured.
- **Requalification steps:** (1) PM integrates and refreezes the affected scope manifests on the merged commit; (2) rerun the live count families on the 8 GB server with V04/V05/GEN V02; (3) run the R-073 count-verifier qualification (pre-registered set, Clopper-Pearson upper bound) per route; the set must include digit, Han and English word numerals ("three", "twenty-one", "a hundred and one"), lenient forms ("at least 3", "no more than 2", relative, unquantified), multiplier and unreadable texts ("two dozen", "three pairs", ordinals, above 999) and non-English word numerals ("drei", "ba"), each with surplus, deficit and match images; (4) only then a profile may set `automatic_count_pass: count_verified`; (5) measure F3 latency on real hardware before enabling it in any profile.

## not_run

- Live verifier/VLM count reading, R-073 qualification, GPU runs, F3 latency on real hardware: no GPU/network/model access in this brief.
- Full suite: worktrees never run it (Ubuntu CI is canonical).
- Windows/Ubuntu manual-dispatch CI: PM-owned.
- F2 tests and mutants: F2 not implemented.

## Handoff

- **Current status:** F1, F4, F3 implemented and tested (CPU, labelled doubles); F2 **not implemented**; lint clean; 10/10 non-equivalent mutants killed. Nothing committed (PM commits).
- **What was already done:** see Progress log, Tests and mutants, Configuration audit. Docs updated: `prompts/README.md`, `configs/README.md`, example YAMLs (commented). Not yet updated (docs-once at acceptance): `docs/verification.md`, `docs/generation-pipeline.md`, `implementation-notes.md`, `tasks/REQUIREMENTS.md` status rows.
- **What the next agent must do:** (1) F2 as a separate high-risk task (PM decision pending user review): fresh pre-mortem section 2 and 4 items → attempt-1 tests; bounded plural approval bound to job, ledger item, sorted SAM instance ids, mask digests, union-mask digest, request digest; VLM picks exactly k; one union-mask edit; F1 re-verify; numeric remove count in edit plans; two reviewers. (2) Reviewer: review F1/F3/F4 delta on this branch. (3) At acceptance: the docs listed above. (4) Requalification steps above.
- **What must not be repeated:** the focused 1426-test run and the 10 mutants on these bytes; the Research evidence reads; the Haiku attribution-table search (no count row applies).

## Attempt 2 (`opus-countfix-a2`, Claude Opus 5.5, effort high)

### Progress log (attempt 2)

- Session 1 read: both reviews, `count_observation.py`, `observation_audit.py:1040-1270,2250-2510` (English 1..999 grammar), `candidate_coordinator._count_attested`, `generation_acceptance._count_only_miss/_escalate/accept_generation_candidates`, `automatic_placement.py:189-250,447-770,961-1021`, `verification_contracts.RequirementCheck`.
- Decisions so far:
  - A: new public `observation_audit.english_numeral_values(text)` over `_expand_hyphens`/`_numeral_span` logic/`_numeral_value(ordinal=False)`; word tokens only (digits stay with `add_counts`); ordinals, beyond-999 words, non-ASCII tokens that fold to a numeral word, and broken hyphen numerals make the text unreadable (untyped, never contradicted). `text_numerals` = digit/Han values + English word values. Typing additionally refuses multiplier words ("dozen", "pairs", ...): the cited numeral is not the instance total.
  - B: `attested_match` needs `form is EXACT`; `_count_attested` re-reads the number from the stored plan's requirement text (`application_count`) and needs `requested == observed == N`. ADD: the plan stores no per-requirement total (count-reading groups keep `required_total` at its default 1), so the ADD edit's named COUNT checks must equal the application-read N, the value `trusted_count` fixes as `required_total` for non-reading groups.
  - F-01: comparable form needs direction MATCH (requested None -> unverifiable); validator hardened.
  - C: next, in `generation_pipeline._count_reseed`.
- Session 2 progress (code done for A, B, F-01, C; tests in progress):
  - A: `observation_audit.english_numeral_values` (+ `_numeral_spans`, `_NUMERAL_TEXT_TOKEN`, `_COUNT_MULTIPLIERS`); `count_observation.text_numerals` = digits + English words; new `application_count`; `is_typed` uses it.
  - F-01: `count_check_status` demotes any comparable form without MATCH; `COMPARABLE_BOUNDS` public; `RequirementCheck` validator hardened the same way.
  - B: `attested_match` needs EXACT; `_count_attested` reads each COUNT total from the stored plan text (`application_count`, duplicate ids refused) and needs requested == observed == total.
  - C: `StageContext.escalation` (default True) + `may_escalate`; `_count_reseed` passes `replace(run.context(), escalation=False)`; runtime `accept` and `ScriptedStages.accept` (new `escalation_factory`) gate on `may_escalate`.
  - Tests done: test_count_attestation.py (plan text, at_least/at_most, text cases, duplicate id, English word attests, mixed typed/untyped E) - 52 pass.
  - Session 3: tests, docs, checks, mutants complete (below).

### Findings, bug class, fix, tests (attempt 2)

| Finding | Bug class (root cause) | Fix | Tracked tests |
|---|---|---|---|
| A + F-02 (P2) | Reader gap: the application could not read English word numerals, so "five" read as 7 was neither typed nor contradicted | `observation_audit.english_numeral_values` (decision 278 closed 1..999 grammar, `_numeral_spans`); `count_observation.text_numerals` = digit/Han + English words; `application_count` (all numerals agree, 0..999); unreadable (ordinal, >999, digit-word mix, broken hyphen, non-ASCII spelling, multiplier word) → untyped, never guessed | `test_count_observation.py`: English typing-table rows ("three", "twenty one", "twenty-one", "a hundred and one", "five" read 7 contradicted, dozen/pairs/ordinal/thousand/fullwidth/"twenty 1"/"drei"/"ba"); `test_property_an_english_word_numeral_types_its_value_and_contradicts_any_other` |
| B (P1) | The model chooses the bound the code trusts (form/number from the reply) | `attested_match` needs `form is EXACT`; `_count_attested` reads each COUNT total N from the stored plan text (= trusted ledger text, `_requirement_payload`) and needs `requested == observed == N`; unreadable text or duplicate ids keep G17; ADD: named COUNT checks must equal the expected total N | `test_count_attestation.py`: `at_least_surplus`, `at_most_deficit`, `text_asks_another_number`, `text_states_no_number`, `text_unreadable`, `duplicate_count_id`, `test_an_english_word_numeral_attests_like_digits`; `test_attested_match_needs_a_typed_exact_match` |
| F-01 (P1, class B) | Comparable bound with requested None/out of range stood as SATISFIED | `count_check_status`: comparable form without direction MATCH → UNVERIFIABLE; `is_typed` refuses None/out of range; `RequirementCheck` validator refuses SATISFIED the same way | F-03 row `("three", EXACT, None, 3)` → unverifiable; "drei"/"apples" comparable rows; validator "unstated" case; `test_property_a_comparable_form_without_a_number_never_stands` |
| C (P1) | F3 reseed rounds re-entered acceptance with escalation, exceeding decision 248.1 (one Claude call per generation check) | Chosen: **disable escalation in reseed rounds** (`StageContext.escalation=False`, `may_escalate`; runtime `accept` gates on it). Reason: 248.1 budgets one call per check; the job's first acceptance has spent or declined it; F3 is a local feature; counting rounds as one check would need shared call state across acceptances. Reseeded candidates pass on local verdicts only | `test_reseed_rounds_add_no_escalation_call` (`max_rounds` 2: 3 acceptances, one call, `may_escalate` `[True, False, False]`); `test_a_count_reseed_round_composes_no_escalation` (runtime) |
| D (P3) | Stale list incomplete | WP9/WP10 script hashes added to "Stale evidence" | n/a (doc) |
| E (P3) | Mixed typed/untyped COUNT checks untested (mutant R2 survived) | Test only | `test_every_count_check_must_attest[False/True]`; R2 replay killed (A8) |
| F (P3) | R-073 set missing lenient/word-numeral cases | Requalification step (3) lists them | n/a (doc) |

Known limit (docs: N087 "Numeral reading of F1"): non-English word numerals ("drei", "ba", "пять") stay untyped; "one" as a pronoun makes the text untyped and contradicting (stricter, never a false pass).

### Sweeps (decision 130)

- Consumers of `requested_form`/`requested_number` (`CountObservation.form/requested`): `observation_verify._count_item` (parse only; status via `count_check_status`), `count_check_status` (F-01 demotion), `is_typed`/`contradicts_text` (application number), `attested_match` (EXACT), `candidate_coordinator._count_attested` (application total), `RequirementCheck` validator (hardened), `generation_acceptance._count_only_miss` (typed + application-computed direction; the form only decides whether a local reseed runs, never a pass). Claude escalation replies carry no count field (grep). No other consumer in `src`.
- Sibling numeral forms probed: digits, Han, English words (cardinal, hyphen, "a hundred and"), ordinals, >999, multipliers, fullwidth/long-s, digit-word mix, non-English, pronoun "one".
- Escalation callers: only `generation_pipeline_runtime.accept` and the test double compose escalation; both gate on `may_escalate`.
- Test assumptions: the two "count:two horses" reseed tests switched to "zwei" (English is now typed); grep for `_COMPARABLE`, `is_typed`, `text_numerals` and `count:<word>` across `tests/` found no other dependent.

### Checks (attempt 2)

- Focused (`test_slot.py`, `-n 2`): runtime, pipeline, acceptance, `test_evidence_hash_scopes.py`, `test_json_depth.py`: **447 passed**; 33 count/placement/escalation/observation/ADD/golden (`test_auto_reference_off_golden.py`) files: **4969 passed, 1 warning**; after the format/LF fixes, 5 changed test files: **286 passed**.
- `ruff check`: "All checks passed!"; `ruff format --check` (12 changed .py): "12 files already formatted"; `flake8`: clean (rc 0); `mypy` (6 changed src): "Success: no issues found in 6 source files".
- Fixed before the final lint: two test files written CRLF by a script (normalized to LF); RUF001/RUF003 fullwidth literals (comment reworded; test row `# noqa: RUF001`, repo precedent).
- Mutants (scratch `.tmp/r3-count-fix-a2/mut`, focused tests, `-n 2`): 10/10 killed.

| Mutant | Site | Killed by |
|---|---|---|
| A1 form ignored | `attested_match` | `test_attested_match_needs_a_typed_exact_match` |
| A2 total dropped | `_count_attested` | `[text_asks_another_number]` |
| A3 reseed escalates | `_count_reseed` | `test_reseed_rounds_add_no_escalation_call` |
| A4 F-01 demotion dropped | `count_check_status` | comparable-form property |
| A5 multipliers read | `english_numeral_values` | `[two dozen eggs]` |
| A6 non-ASCII numeral read | `english_numeral_values` | fullwidth "three cups" row |
| A7 validator hardening dropped | `RequirementCheck` | comparable-form property |
| A8 replay R2 `not matched` | `_count_attested` | `test_every_count_check_must_attest[False]` |
| A9 runtime ignores `may_escalate` | runtime `accept` | `test_a_count_reseed_round_composes_no_escalation` |
| A10 disagreeing numerals typed | `application_count` | `[5 or 6]` |

### Research evidence (attempt 2)

| Question | Source | Class |
|---|---|---|
| English numeral grammar to reuse | `observation_audit.py` `_numeral_value`, `_HYPHEN_NUMERALS`, `_BEYOND_WORDS` (decision 278) | code |
| Plan text = trusted ledger text | `observation_audit._requirement_payload` (`"text": requirement.text`) | code |
| Escalation budget | `generation_acceptance._escalate`, decision 248.1 | code, documented |
| `dataclasses.replace` on `StageContext` | Python 3.12 stdlib; exercised by the reseed tests | documented, CPU test |

### Configuration audit (attempt 2)

Configuration impact: none. No new setting; `StageContext.escalation` is per-round runtime state, not a deployment choice. Retained literals: `_COUNT_MULTIPLIERS`, `_NUMERAL_TEXT_TOKEN` protocol-bound (closed numeral grammar); `escalation=False` in `_count_reseed` safety-bound (decision 248.1 call budget). No `defect` literal.

### not_run (attempt 2)

- Live verifier/VLM, R-073 qualification, GPU, F3 latency: no GPU/network/model in this brief.
- Full suite and Windows/Ubuntu CI: worktrees never run it; PM-owned.
- Hypothesis `explore` profile: the reviewer's hunt, not run here.
- F2: out of scope (separate task).

### Handoff (attempt 2)

- **Current status:** findings A, B, C, D, E, F, F-01, F-02, F-03 fixed and tested (CPU, labelled doubles); lint clean; 10/10 mutants killed. Nothing committed (PM commits).
- **What was already done:** the tables above; docs: N087 section and index row. Docs-once at acceptance still pending: `docs/verification.md`, `docs/generation-pipeline.md`, `implementation-notes.md`, `tasks/REQUIREMENTS.md` (attempt-1 Handoff list).
- **What the next agent must do:** reviewer: delta review of attempt 2 (escalation gate, `_count_attested` totals, English reader); PM: refreeze stale manifests incl. WP9/WP10; requalification steps above.
- **What must not be repeated:** the attempt-2 focused runs (447, 4969, 286) and the 10 mutants on these bytes; the consumer sweep above.

## Attempt 3 (`opus-countfix-a3`, Claude Opus 5.5, effort high)

### Progress log (attempt 3)

- Session 1: read the re-review (G1-G4), `count_observation.py`, `observation_audit._count_phrase/english_numeral_values`, `candidate_coordinator._count_attested`, `generation_acceptance._count_only_miss`, `verification_contracts.RequirementCheck`, `add_counts.numeral_values`, WP9/WP10 scopes.
- Probe: `_count_phrase` returns None for the 4 G1 texts, "at least 3 mugs", "two more mugs", "3 mugs on the table" (no entity names) and comparator tails; reads "2 apples", "the two apples", "there are exactly 4 cups.", "a hundred and one dalmatians".
- Decisions:
  - I1: new `observation_audit.exact_count_total(text, entity_names)` over `_count_phrase`; `attested_match(text, observation, entity_names)` needs that total == requested == observed, EXACT, MATCH, typed; `_count_attested` passes ledger ENTITY texts as entity names.
  - I2: `english_numeral_reading` returns (values, complete) per span; digits read per token; contradiction = any readable numeral != requested or != observed (literal brief; RELATIVE exemption removed). Typing stays complete-only.
  - G3: residual (dropping a pronoun "one" loses the demotion of "exactly one of the cats is black" counted 2).
  - G4: add `count_observation.py` to WP9 `IMPLEMENTATION_SOURCES`.
- Session 2: tests, WP9 scope test, focused runs, lint, mutants, N087; regression R1 found and fixed (below).

### Invariants (attempt 3; stated in the `count_observation.py` module docstring)

- **I1:** the bound form and the number of any automatic count pass (F4) are read by the application from the requirement text with the decision-278 exact count grammar (`observation_audit.exact_count_total` over `_count_phrase`; location tail only on a ledger ENTITY text). The reply's `requested_form`/`requested_number` can only refuse or demote. Grammar-rejected texts never attest. Property: `test_property_i1_the_reply_never_supplies_an_attested_bound`.
- **I2:** every readable numeral (digits and Han per token, English words per span) feeds `contradicts_text` independently (`read_numerals`); an unreadable part only marks the reading incomplete (no typing). A readable numeral != observed or != the reply's number demotes `satisfied`, whatever the form. Property: `test_property_i2_an_unreadable_part_never_hides_a_readable_numeral`.

### Findings, bug class, fix, tests (attempt 3)

| ID | Bug class / root cause | Fix | Tests |
|---|---|---|---|
| G1 (P2) | identity/binding: F4 took form and number from the VLM reply, so a comparator, negation or foreign text with a typed numeral attested | `attested_total` = `exact_count_total`; `attested_match` needs total == requested == observed; `_count_attested` refuses a COUNT text with no grammar total and passes ledger entity names | `test_a_text_the_grammar_rejects_never_attests` (14 texts incl. the 4), `test_a_text_outside_the_exact_count_grammar_keeps_g17` (6, coordinator), `test_a_location_tail_attests_only_on_a_ledger_entity`, I1 property |
| G2 (P2) | negation/quantity: one reader failure (ordinal, "couple", "half", "three-legged", "1,200") dropped every value; RELATIVE was exempt | per-token digit reading, per-span English reading with a `complete` flag; contradiction on all read values vs requested and observed; RELATIVE exemption removed | G2 rows in the typing and satisfied tables, I2 property (9 unreadable parts) |
| G3 (P3) | pronoun "one" | residual (below) | row "three cats, one of them black" → unverifiable |
| G4 (P3) | evidence scope: `count_observation.py` absent from WP9 `IMPLEMENTATION_SOURCES` | added; the existence test names it | `test_every_certified_implementation_source_exists`; `test_evidence_hash_scopes.py` (all scopes) passed |
| R1 (attempt-1 regression, found here) | test double: the WP9 scripted Gemini reply lacked the F1 count fields, so `test_a_stop_on_a_later_case_keeps_the_earlier_cases` failed (passes on a `git archive` of `14442f04`, fails on `d05491f6`) | `answer_for` fills "no number"/"none"/"unknown" for COUNT items | WP9 + `test_vlm_diagnostic.py`: 161 passed |

### Sweeps (decision 130)

- Consumers of the reply form/number: `_count_attested` (now I1); `_editor_placed_counts` (decision 291a) relies on a satisfied status, now guarded by I2; for comparator texts it rests on the VLM answer (pre-existing, unchanged). `generation_acceptance._count_only_miss` (F3) uses the typed reply number only to choose a reseed, never a pass. `RequirementCheck.require_consistent_count`, `observation_verify._count_item`: unchanged, demote-only.
- Value-drop sites: `text_numerals` (whole-text None), `english_numeral_values` (whole-text None on a multiplier, hyphen, non-ASCII or unreadable span), the 282d digit reader (whole-text raise): all now per token or span. `application_count`/`is_typed` keep the complete-only reading (typing never guesses).
- Hand-listed hash scopes: only WP9 names observation modules; the other scopes are import-closure checked by `test_evidence_hash_scopes.py`.
- Scripted verification doubles (grep `["answer"]["enum"]`): only WP9 lacked the count fields; the generation, visual and vlm_diagnostic doubles pass (sweep below).

### Checks (attempt 3)

- Interpreter `.venv`; `image_correction` origin = worktree `src` (asserted).
- Focused (`test_slot.py`, `-n 2`), 14 files (count observation/attestation, hash scopes, json depth, off-golden, WP9, generation acceptance, count reseed, observation verify/audit, fix282 count reading, verification contracts, missing-object placement, a3 placement): **4388 passed, 6 failed** → 5 test-side fixes (job-id characters; "at least 5" counted 9 now unverifiable per I2) + R1; reruns of the failing files: **202 passed** (count files), **161 passed** (WP9 + vlm_diagnostic).
- Consumer sweep, 21 files (automatic/candidate coordinator, correction pipeline, editor-placed, generation pipeline/verification/number-sense/n-bound, visual composition/verifier, vlm_diagnostic): **1036 passed**.
- `ruff check`: "All checks passed!"; `ruff format --check` (7 changed .py): "1 file would be reformatted, 6 files already formatted" (`count_observation.py:184`, line join) → fixed; recheck: "1 file already formatted"; `flake8`: clean; `mypy` (4 changed src/scripts): "Success: no issues found in 4 source files".
- Mutants (scratch `.tmp/r3-count-fix-a3/mut`, focused tests, `-n 2`): **9/9 killed**.

| Mutant | Site | Result |
|---|---|---|
| M1 I1: attestation reads N via `application_count` | `attested_match` | killed (15) |
| M2 I1: no ledger entity names | `_count_attested` | killed (1, location tail) |
| M3 I1: coordinator trusts a typed EXACT MATCH reply | `_count_attested` | killed (1) |
| M4 I2: whole-text digit `try` | `read_numerals` | killed (2) |
| M5 I2: drop digits when words are incomplete | `read_numerals` | killed (13) |
| M6 I2: a multiplier drops all word values | `english_numeral_reading` | killed (2) |
| M7 I2: observed ignored | `contradicts_text` | killed (5) |
| M8 I2: RELATIVE exemption restored | `count_check_status` | killed (3) |
| M9 G4: WP9 entry dropped | `IMPLEMENTATION_SOURCES` | killed (1) |

### Research evidence (attempt 3)

| Question | Source | Class |
|---|---|---|
| Closed exact grammar and location tail | `observation_audit._count_phrase` (decision 278); entity names = ledger ENTITY texts, as in `observation_audit` placement (l.~3115) | code, probe |
| Per-token digit reading | `add_counts.numeral_tokens`, `numeral_values` raising `CountUnreadableError` (decision 282) | code |
| R1 origin | `git archive` of `14442f04` vs `d05491f6`, same test | experiment |

### Configuration audit (attempt 3)

Configuration impact: none; no setting added or changed. Retained literals: `_UNREAD_TOKEN = ""` protocol-bound (span separator of the closed grammar); WP9 path entry artifact-bound; double reply values test-only. No `defect` literal.

### Residuals; PM decision pending user review

- **G3 (residual):** the pronoun "one" stays a numeral: "three cats, one of them black" is always unverifiable (pass-rate cost, no false pass). Dropping it would lose the demotion of "exactly one of the cats is black" counted 2.
- **I2 pass-rate cost (PM decision pending user review):** a relative form of a text with a numeral ("add two more" counted 6) stays unverifiable (R-REL, [R3_COUNT_READING_TASK.md](R3_COUNT_READING_TASK.md)); the lenient forms were fixed there for generation entities. Fail-closed; lowers the R-073 pass rate.
- `add_counts.py` (imported by `observation_audit` before this task) is also absent from WP9 `IMPLEMENTATION_SOURCES`: pre-existing gap, not fixed here.
- Stale evidence: WP9 manifests (the scope gained a file) and count-bearing verifier evidence; PM refreeze.

### not_run (attempt 3)

- Live verifier/VLM, R-073 qualification, GPU, network, paid calls: barred by the brief.
- Full suite and Windows/Ubuntu CI: worktrees never run it; PM-owned (R1 shows attempt-1 regressions outside the focused files are possible).
- Hypothesis `explore` profile: the reviewer's hunt.
- Rerun of the 14-file focused set after the fixes: superseded by the per-file reruns (decision 111).

### Handoff (attempt 3)

- **Current status:** G1, G2, G4 fixed under invariants I1/I2 with properties and coordinator tests; G3 residual; R1 regression fixed; lint clean; 9/9 mutants killed. Nothing committed (PM commits).
- **What was already done:** the tables above; docs: N087 F1 section and index row. Docs-once still pending at acceptance: `docs/verification.md`, `docs/generation-pipeline.md`, `implementation-notes.md`, `tasks/REQUIREMENTS.md`.
- **What the next agent must do:** reviewer: delta review of I1/I2 (`count_observation.py`, `observation_audit.exact_count_total`/`english_numeral_reading`, `_count_attested`, the WP9 double); PM: rule on the I2 pass-rate cost and G3, refreeze WP9 manifests, run Ubuntu CI.
- **What must not be repeated:** the focused runs (4388, 202, 161, 1036) and the 9 mutants on these bytes; the consumer and scope sweeps.

## Attempt 4 (`opus-countfix-a4`, Claude Opus 5.5, effort high)

### Progress log (attempt 4)

- Session 1: read re-review H1; `exact_count_total`/`_count_phrase`/`trusted_count`/`_same_phrase`; `Requirement.depends_on` (`audit_plan.py:179`); planner binding rule (`requirement_planner.py:1291-1295`, 1336: a count lists the entities inside its excerpt or the one it describes).
- Code done: I3 allowlist in `exact_count_total` (via `trusted_count`), `attested_total/attested_match` take `bound_entities`, `_count_attested` resolves `depends_on` ids to ENTITY texts; tests; WP9 `add_counts.py`. Focused count/golden/depth: 444 passed.
- Session 1 (cont.): consumer sweep, lint, 3 mutants, N087 I3 bullet, this section.

### Invariant I3 (attempt 4; `count_observation.py` module docstring)

A count attests only when the counted noun phrase of the app-read exact phrase is the whole certified nominal of the recorded text of a ledger ENTITY the COUNT item is bound to by id (`depends_on`). Any other noun, including words of absence, shortfall or distribution, never attests. This is an allowlist bound to the ledger entity (it reuses `observation_audit.trusted_count`/`_same_phrase`, decision 278 N5), not a word blocklist.

### Finding, bug class, fix, tests (attempt 4)

| ID | Bug class / root cause | Fix | Tests |
|---|---|---|---|
| H1 (P2) | identity/binding (G1 class): the noun slot was checked only against a function-word denylist, so "2 apples removed/missing/gone/short/apiece" read as an exact 2 | `exact_count_total(text, bound_entities, entity_names)` returns a total only through `trusted_count` against a bound entity; `attested_total`/`attested_match` take `bound_entities` (required, no default); `_count_attested` resolves each COUNT `depends_on` (a non-empty list of known ENTITY ids, else G17) to their texts; duplicate ENTITY ids refuse | coordinator `test_a_count_of_another_noun_than_the_bound_entity_keeps_g17` (the 5 reviewer texts); PLANS rows `unbound_count`, `bound_to_unknown_id`, `bound_to_a_count`, `bound_to_another_noun`, `bound_to_another_modifier`, `bound_as_string`, `no_binding_field`; positive `test_a_count_bound_to_its_noun_and_its_place_attests`; unit `test_a_count_of_another_noun_than_the_bound_entity_never_attests` (8 texts incl. "deleted", "hidden", "the 3 mugs removed"), `test_the_counted_noun_must_be_a_bound_entity`; property `test_property_i3_only_the_bound_entity_is_ever_counted` (random and H1 words after the bound noun, or any noun not starting with "appl"/"mug"; positive control asserted) |
| WP9 (P3) | evidence scope: `add_counts.py` absent from WP9 `IMPLEMENTATION_SOURCES` | added; the existence test names it | `test_every_certified_implementation_source_exists`; `test_evidence_hash_scopes.py` |

- **Sibling forms probed:**
  - the noun before the numeral ("the 3 mugs removed");
  - a modifier mismatch ("red apples" bound vs "2 apples");
  - a quantity in the recorded entity text (`_certified_nominal` refuses "2 apples");
  - a non-entity or unknown `depends_on` target;
  - a missing binding field.
- **Consumers:** of `attested_*`/`exact_count_total`, only `_count_attested` (grep over src/scripts/tests); only `test_count_attestation.py` enables `count_verified`.
- **Fixtures:** the test COUNT items now carry `depends_on` to an ENTITY, so `unchecked_count` and `duplicate_count_id` still fail for their stated reason, not on a missing key.

### Checks (attempt 4)

- Interpreter `.venv`; `image_correction` origin = worktree `src` (asserted; in scratch, the scratch `src`).
- Focused (`test_slot.py`, `-n 2`):
  - count observation + attestation + WP9 + evidence hash scopes: **370 passed, 1 failed** (a test-side call missing the new argument) → fixed;
  - count observation/attestation + `test_auto_reference_off_golden.py`, `test_json_depth.py`, `test_r3_depth_attempt2.py`, `test_r3_depth_attempt3.py`: **444 passed**;
  - after `ruff format`, the mutant baseline on the scratch copy (count observation, attestation, WP9): **289 passed**.
- `ruff check`: "All checks passed!".
- `ruff format --check` (7 files): first "2 files would be reformatted, 5 files already formatted" (CRLF written by a scripted edit; one long line) → fixed; recheck "7 files already formatted".
- `flake8`: clean. `mypy` (3 src + WP9 script): "Success: no issues found in 4 source files".
- Mutants (scratch `.tmp/r3-count-fix-a4/mut`, focused tests, `-n 2`, `-x`): **3/3 killed**; sources restored (`diff -rq` clean).

| Mutant | Site | Result |
|---|---|---|
| M1 I3: grammar total without the bound entity (attempt-3 body) | `exact_count_total` | killed (1) |
| M2 I3: bind every ledger entity, drop the `depends_on` checks | `_count_attested` | killed (2) |
| M3 WP9: `add_counts.py` entry dropped | `IMPLEMENTATION_SOURCES` | killed (1) |

### Research evidence (attempt 4)

| Question | Source | Class |
|---|---|---|
| How a COUNT item binds its entity | `audit_plan.Requirement.depends_on`; planner rule `requirement_planner.py:1291-1295`, binding feedback l.1336 ("an attribute, count or identity item lists only the entities inside its excerpt, or the one entity it describes"); ledger check `requirement_ledger.py:395-430` | code |
| Noun-phrase identity to reuse | `observation_audit.trusted_count` (N5: the whole noun phrase, `_same_phrase`; the head may change number, modifiers exact) | code, test |
| Stored plan carries `depends_on` | stored plan = `ReviewedPlanReplay.plan` (`AuditPlan.model_dump(mode="json")`, `evaluation_replay.py:87-108`) | code |

### Configuration audit (attempt 4)

Configuration impact: none; no setting, default, profile or prompt changed. Retained literals in the changed path: none new in `src` (the `depends_on` key is protocol-bound, a stored `AuditPlan` wire field); WP9 path entry artifact-bound; test nouns and words test-only. No `defect` literal.

### Residuals; PM decision pending user review (attempt 4)

- **I1/I2 pass-rate cost (broader, reviewer point 4):** these forms are `unverifiable` and never attest:
  - every relative edit with a numeral ("add two more cats" counted 5, "remove one cat" counted 2), since the RELATIVE exemption was removed (R-REL: the verifier wire has no source count);
  - the lenient forms ("at most N", "N to M") on the edit path, whose request carries no `depends_on` binding (fixed for bound generation entities by R3-COUNT-READING).
  - Under I1, the reply's form cannot lift a demotion.
- **I3 pass-rate cost:** these keep G17 (fail-closed):
  - a COUNT item without a `depends_on` ENTITY binding;
  - a counted noun that differs from the entity's recorded text in any modifier ("2 red apples" bound to "apples").
- G3 and the attempt-3 stale-evidence note stand. WP9 manifests need another refreeze (the scope gained `add_counts.py`).

### not_run (attempt 4)

- Live verifier/VLM, R-073 qualification, GPU, network, paid calls: barred by the brief.
- Full suite and Windows/Ubuntu CI: worktree rule; PM-owned.
- Hypothesis `explore` profile: the reviewer's hunt.
- The 444-test set after `ruff format`: superseded (decision 111). The scratch baseline covers the reformatted count files, and the golden/depth files were not touched.
- `test_evidence_hash_scopes.py` after formatting: no source changed since its passing run.

### Handoff (attempt 4)

- **Current status:** H1 fixed as a class under I3 (an allowlist bound to the COUNT item's `depends_on` ENTITY text); WP9 gains `add_counts.py`; lint clean; 3/3 mutants killed. Nothing committed (PM commits).
- **What was already done:** the tables above; the N087 I3 bullet. Docs-once still pending at acceptance: `docs/verification.md`, `docs/generation-pipeline.md`, `implementation-notes.md`, `tasks/REQUIREMENTS.md`.
- **What the next agent must do:**
  - reviewer: delta review of `exact_count_total`, the `attested_*` signatures, the `_count_attested` binding and the I3 property;
  - PM: rule on the residual pass-rate costs, refreeze WP9 manifests, run Ubuntu CI.
- **What must not be repeated:** the focused runs (370+1, 444, 289) and the 3 mutants on these bytes; the consumer sweep.
