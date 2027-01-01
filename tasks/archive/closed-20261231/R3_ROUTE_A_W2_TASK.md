> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ROUTE-A-W2: generation-side route-A stage (labelled experimental Haiku arm)

Requirements R-261, R-225. Decisions 440, 441, 442 (interim, PM decision pending user review), 439, 412, 236, 309, 315, 130, 384, 336. Risk: **high** (paid-call authorization, evidence binding). Route A with Haiku is a labelled experimental arm; its component FAIL stays on record (v1 1/86 false match; set2 guard 2/70 and hypernym 0/30). Worktree `.tmp/worktrees/r3-route-a-w2`, branch `r3-route-a-w2-20261022` from `9fbad358`. Not committed (the PM commits).

## Step 0

Approved before this task started: [plan](../.tmp/pm-state/plans/R3_ROUTE_A_WIRE_STEP0.md) (Q1 = request-v3 `concept_id`, Q2 = pick is the concept verdict for its own references, `excluded` vetoes, STOP if M2 weakens) and the Gemini pre-mortem `.tmp/pm-state/briefs/w2-premortem.md`. Research required before code (answered below): (1) the body of `apply_concepts_to_bundle`; (2) the ledger/arm admission path a new arm role takes; (3) how a job record block and the stage hook are added without touching mode-off output; (4) whether a second v3 freeze per job is possible.

## Design decisions (W2)

| # | Decision | Why (evidence) |
|---|---|---|
| D1 | New arm role `concept_select_primary` in `CLAUDE_ARM_ROLES`, enabled by the arm switch (as `verification_primary`), label `primary_vlm_route`, window 439 | `claude_settings.py` roles/labels; `claude_call_ledger.reserve_escalation` already admits any arm role through `_admit_arm` (BEGIN IMMEDIATE) |
| D2 | One idempotent freeze per (principal, job, ledger, destination): a second request with other content is 409 `idempotency_conflict` (`knowledge_production.py:1137-1152`). So route A runs **before** the single freeze, for the requested keywords in rank order (not after a cosine miss). "A keyword whose cosine yields no reference" is not knowable before that one freeze; **PM decision pending user review** (conservative reversible: route A is additive, a keyword without a pick keeps the unchanged cosine path; the profile block can be removed) | idempotency code above |
| D3 | Stage = async `select_concepts` between `plan` and `retrieve` with its own stage timer (`concept_selection.stage_seconds`), carried to the blocking `retrieve` on `PlanOutcome.concept_selection`. Mode off: field null, no stage, no call | `generation_pipeline._retrieve` (sync `retrieve` runs in a thread; Claude is async) |
| D4 | Failure of route A for a keyword (cloud not allowed, job not in manifest, pool down/failed/empty/too large, window/job/day/USD exhausted, refusal, timeout, malformed reply, none, ambiguous) = route A **skipped for that keyword with a code**; the keyword keeps the unchanged pre-W2 cosine path; route A never produces a reference silently. A freeze refusal naming the binding (`concept_binding_unknown/mismatch/stale`, `concept_not_in_pool`, `concept_pool_disabled`, `concept_assets_not_indexed`) re-freezes the same job once **without** the picks (v1/v2 body), records `binding_refused:<code>` per picked keyword. Pre-mortem items 7, 36, 37 ask for text-only instead; rejected (see table) | brief point 6; baseline retrieval carries no route-A claim |
| D5 | Binding: `apply_concepts_to_bundle(..., route_a=RouteABinding)`. A reference whose sent records all belong to a picked keyword whose asset is in the pick's pool `asset_ids` is governed by the pick; if the merged call also ruled that concept id, the merged row decides (keep, excluded, unclear); if the merged call is `unavailable`, the reference drops and caps (as today). Unbound references still drop and cap. `route_a=None` is the old code path byte for byte. M2 is not weakened: no reference survives without either a merged `wanted` row or an explicit recorded pick, and a merged non-keep row always wins; `_verify_references` remains the last gate | `merged_vlm_references.py:331-403`, `merged_concept_evidence.target_outcome` |
| D6 | Prompt/parser: `concept_selection_prompts.py` duplicates the measured texts/schema/parser (scripts cannot be imported from `src`; editing the measured harness and its 3 test files was rejected). `tests/unit/test_concept_selection_prompts.py` pins every prompt digest and the parser against the harness, so one cannot drift. Profile value `prompt_id` + `prompt_sha256` + `pick_relations` (guard `concept_select_guard_pc_r1`, `["same"]`; prompt v01 is a profile switch, decision 442) | brief scope 2 |
| D7 | Booking: `ClaudeEscalationController.complete(..., trigger="primary_vlm_route", role_cap=max_calls_per_job)` only; ledger `escalation_role_reservations` (new read-only method) gives `ledger_calls`. `claude.sdk_max_retries` must be 0 and `repair_attempts` 0 (capability-bound) when route A is on | brief scope 3 |
| D8 | Record `record["concept_selection"]` written from a stage-owned per-job record (survives a stage overrun): `label`, `evidence_class`, `qwen_2b_evidence: false`, `route: primary_cloud`, `arm_id`, `window_decision`, prompt id/sha, parser, pick relations, `calls_dispatched`, `calls_ok`, `ledger_calls`, per keyword rows | brief scope 5 |
| D9 | CORRECTED in fix round 1 (review F2): resume re-plans ACCEPTED/PLANNING/RETRIEVING jobs from the request and re-runs the stage, so a crash inside the stage could spend more than `max_calls_per_job` (the exempted in-flight row is not counted by the job cap). The stage now reads `escalation_role_reservations(job, role)` first: any existing row = `resumed_job`, no pool request, no call, cosine path; an unreadable ledger = `ledger_refused`. Only states past RETRIEVING (ENHANCING and later) skip the stage because retrieval is not re-run there (`generation_pipeline.py:2719-2744`) | `generation_concept_selection.select`, `test_a_crash_inside_the_stage_never_spends_the_jobs_route_a_calls_again` |

## KEY FINDING (M2, reported to the PM in the reply)

`GenerationReferenceBundle._validate_merged` re-derives every sent reference's fate from the stored `merged_concepts` rows (`reference_outcome`). A route-A reference has no merged row, so the stored bundle (re-read on resume) would be refused. Not a weakening of M2 (the user-approved Q2 allows the pick as the concept verdict), but "a binding in `apply_concepts_to_bundle`" alone is not enough: the pick must be a validated part of the bundle. Done without touching `MergedConceptEvidence` rows: new leaf `route_a_evidence.py` (`RouteAConceptRow`, `RouteAPick`, `governed_outcome`, `route_a_reference_outcome`), new optional bundle field `route_a` (excluded from the digest while empty), `_validate_route_a`, and `combine_outcomes` split out of `reference_outcome` (same behaviour). Rule: merged row of the SAME concept decides; merged row of ANOTHER concept owning the record = `ambiguous`; merged `unavailable` = drop+cap; no merged row = the pick is the verdict. This is stricter than "excluded vetoes" (unclear also drops). If the PM reads Q2 as "only excluded vetoes", change `route_a_target_outcome`.

## Completion report

**Status: READY for review** (not committed; the PM commits). Evidence is CPU-only with labelled doubles: no live Claude call, no GPU, no network, no key read.

**Result.** For each requested keyword the stage asks `concept-pool-v1` for the pool, asks the configured Claude arm model (guard prompt `concept_select_guard_pc_r1`, pick relations `["same"]`) to pick one concept or none, books every call through `reserve_escalation` under arm role `concept_select_primary` in the decision-439 window, freezes the pick on request v3 (`concept_id` + `pool_sha256`) and binds it as the concept verdict of its own references. The stage is absent (nothing runs, reads or sends) unless the profile carries `generation_pipeline.retrieval.concept_selection`; only `configs/overlays/route-a-generation.example.yaml` does.

### Allowlist invariant (stated in code: `generation_concept_selection` module docstring, `route_a_evidence` module docstring)

A reference is bound to a picked concept only when ALL hold: cloud allowed (`allow_cloud is True`), job registered in the arm manifest, pool `ok` and non-empty for this job and keyword query, call booked in the 439 window under role `concept_select_primary` within the per-job role cap, model identity verified, reply strictly valid with exactly one candidate of that pool carrying a pick relation, pool digest echoed on the v3 request and accepted by the service, the reference's asset in the pick's pool asset ids, no merged `excluded`/`unclear` verdict of the same concept, no merged row of ANOTHER concept owning the record, merged call applied (`unavailable` = drop and cap). Any false term: route A is skipped for that keyword with a closed code and the keyword keeps the unchanged cosine path; `_verify_references` stays the last gate.

### Checks run (commands in the form `.venv python -B tools/agent-workflow/test_slot.py -- .venv python -m pytest <files> -q -p no:cacheprovider -n 2`)

| Check | Result |
|---|---|
| New route-A tests: `test_route_a_{config,pipeline,binding,retrieval,runtime,ledger}.py`, `test_generation_concept_selection.py`, `test_concept_selection_prompts.py` (Hypothesis `ci` profile inside: binding/veto oracle, cap/window, prompt parity) | 310 passed (before the last additions); final combined run with the generation pipeline, resume, reference-verification and arm label/config suites: 606 passed |
| Existing suites touching changed modules (generation pipeline/failures/resume/verification, retrieval + attacks + config + service, references, merged references + premortem + wiring + config + hardening, `test_claude_escalation`, `test_config`, `test_r3_gen_8gb_profile`) | 1203 passed |
| Arm, ledger, labels, hash scopes, method comparison, verifier select | 822 passed, 19 failed, all three causes fixed in this change: evidence-hash manifests (5 scopes lacked `concept_selection_prompts.py`, `route_a_evidence.py`), the arm-role set pin (`test_claude_arm_labels.py` now names the third role), the overlay sweep (`test_claude_arm_config.py` knows the route-A fragment). Re-run: 228 passed |
| `ruff format --check`, `ruff check` on the 18 changed/new `src` files and the 12 changed/new test files | clean |
| `mypy` on the 18 changed/new `src` files | no issues |
| `eol_check` | clean (the first manifest edits had written CRLF; fixed with `--fix`) |
| Full suite | not run in the worktree (workflow rule 111); Ubuntu CI is the canonical run |

### Worst-case call table (`.tmp/w2/table.py`, printed from the overlay stack's profile values; also pinned by `test_the_worst_case_call_table_fits_the_job_cap_and_thirteen_jobs_fit_the_window`)

| Per generation job | Calls |
|---|---|
| route A picks (`concept_selection.max_calls_per_job`) | 3 |
| merged call | 1 |
| merged repair (`primary_vlm_arm.repair_attempts`) | 1 |
| candidate verifications (`n.default`) | 2 |
| subtotal | 7 |
| `claude.escalation.budget.max_calls_per_job` (headroom 1 for a count-reseed verification) | 8 |

13 jobs x (3 route A + 2 merged call and repair + 2 verifier + 1 count-reseed headroom) = 13 x 8 = **104 <= 300** (window ceiling of decision 439; the PM's `13 x (3 + merged + verifier) <= 104`). Route-A calls are bounded twice: the stage stops at `max_calls_per_job` and the ledger enforces the same number as a role cap.

### Targeted mutants (scratch copy `.tmp/w2/mut`, focused tests only, 2 workers; `.tmp/w2/mutate.py`)

10 of 10 killed. The first run reported `INVALID(exit 2)` for M1-M4 and M7-M10 only because xdist `-x` exits 2 after a failure (each line shows "N failed"); M5 and M6 first hit a missing `scripts` package in the scratch copy and were re-run after fixing the copy.

| # | Mutant | Killed by |
|---|---|---|
| M1 | stage overrun code becomes the error code | `test_route_a_pipeline` overrun row |
| M2 | an empty selection is carried on the plan | `test_route_a_pipeline` pick/no-pick test |
| M3 | every client failure re-freezes (not only binding refusals) | `test_route_a_retrieval` other-failure rows |
| M4 | picks travel when only one of merged/`plan.merged` exists | `test_route_a_runtime` without-merged rows |
| M5 | the merged veto of the picked concept is ignored | `test_route_a_binding` veto tests |
| M6 | another concept owning the record is no longer ambiguous | `test_route_a_binding` ambiguity test |
| M7 | the stage may not fill `job_seconds` exactly (`>=`) | `test_route_a_config` boundary test |
| M8 | SDK retries tolerated beside the window | `test_route_a_config` cross-field row |
| M9 | per-job call cap off by one | `test_generation_concept_selection` cap tests |
| M10 | a cancelled reservation is counted | `test_route_a_ledger` |

### Pre-mortem disposition (`.tmp/pm-state/briefs/w2-premortem.md`, items 1-49; one line each)

| Items | Disposition |
|---|---|
| 1, 4 | Tested: `test_every_dispatched_call_is_a_row_in_the_pinned_window_and_no_other`, `test_a_pick_is_booked_in_the_439_window_...`, `test_a_stage_for_another_window_role_or_model_is_not_composed`, `test_a_profile_without_the_arm_switch_does_not_compose_the_stage`, `test_the_arm_role_switch_off_refuses_the_block` |
| 2, 7 | Tested: `claude.sdk_max_retries` must be 0 (config row), `repair_attempts` le 0 (row), `test_a_malformed_reply_fails_closed_with_zero_repairs` |
| 3 | Tested: `test_every_call_has_its_own_call_id` |
| 5, 6, 8 | Tested: cap tests, concurrent-jobs rows == dispatched, role cap across runs, Hypothesis cap/window property, job-budget row and the worst-case table test |
| 9, 10 | Tested: `test_a_reply_that_is_not_about_exactly_this_pool_picks_nothing`, `test_each_keyword_keeps_its_own_pick_and_pool_digest`, request test "pick on its own keyword only", `test_a_pick_governs_only_references_of_its_own_keyword_and_pool_assets` |
| 11 | Tested: all 6 binding refusals re-freeze without picks (`test_a_binding_refusal_freezes_the_job_again_without_any_pick`) |
| 12, 13 | Tested: veto/ambiguity/unavailable rows; forged `route_a` rows refused; `_verify_references` code is untouched (no code path skips it) |
| 14 | Tested: record keys (`label`, `evidence_class`, `arm_id`, `window_decision`) in `test_a_pick_is_booked_...` and the pipeline record test |
| 15 | Record carries `qwen_2b_evidence: false`; the report wording is reporting, not code |
| 16 | `test_two_picks_for_one_keyword_cannot_claim_the_same_record`; the asset filter on the service side is W1's |
| 17 | Tested: `test_a_negated_object_is_no_keyword_and_never_reaches_the_pool_or_the_model` (the stage reads only `keyword_set.requested`) |
| 18, 20 | Prompt behaviour of the measured guard prompt, not stage logic: `unrelated` never yields a pick (`test_broader_sibling_and_unrelated_never_yield_a_pick_under_same_only`); a model's judgement of "without lanterns" is evidence for the GPU/live round, not a CPU test (reported as `not_run`) |
| 19 | Tested: `test_several_same_relations_are_ambiguous_and_pick_nothing` |
| 21 | Tested: `picked_none` outcome rows and the record |
| 22 | Rejected as a stage test: NFC is the keyword gate's job; the service re-checks the text (`concept_binding_mismatch` re-freeze row) |
| 23, 26, 27, 28, 29, 30, 31, 32 | Tested in `test_concept_selection_prompts.py` (closed lowercase vocabulary, wire ids, malformed/extra/duplicate keys, missing relations, size bound, reason bound, line-ending-independent digest) |
| 24 | Tested: fullwidth spellings in the provider/model/role override-refusal rows |
| 25 | Tested: `test_a_query_with_instructions_stays_json_data` |
| 33 | N/A: no new path handling (the manifest path goes through the existing `load_arm_job_manifest`) |
| 34, 35 | Tested: refusal row, hanging-call deadline row, pipeline overrun row |
| 36, 37 | Rejected as written (text-only for the job): the keyword keeps the unchanged cosine path and a binding refusal re-freezes once without picks (decision D4); the failure is recorded with a code either way |
| 38 | Tested: `test_only_the_boolean_true_allows_the_cloud` |
| 39 | Tested: `no_reference_bound` detail row |
| 40 | Tested at state ENHANCING (`test_a_resumed_job_never_runs_the_stage_again`) and, since fix round 1, at RETRIEVING with the real ledger (`test_a_crash_inside_the_stage_never_spends_the_jobs_route_a_calls_again`, D9) |
| 41, 42, 43, 44 | Tested: mode-off request/outcome/bundle equality, no record key and no stage call, stage not composed without the block, no committed profile declares the block (sweep) |
| 45, 46 | Tested: every field has an override and refusal row; a missing field is refused per key |
| 47 | `["same", "narrower"]` is a measured harness set; both sets are accepted and anything else refused (row and registry tests) |
| 48 | Tested: a digest that does not match its id is refused at load |
| 49 | The existing ledger pin (`arm_ledger_path_pinned`) and window registry tests cover it |

### Configuration impact

Affected: the pick prompt/model/route, window and arm role, call caps, deadlines, pool bounds and the knowledge client for the pool; none of device, dtype, VRAM, workers, batch, geometry, steps, guidance, seed, cache/temp/output paths (the stage is a cloud call plus one HTTPS request; the ledger path and job manifest are the arm's existing pinned values). Every value lives in `generation_pipeline.retrieval.concept_selection` (class `GenerationConceptSelectionSettings`) or an existing block.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Route A on/off | `generation_pipeline.retrieval.concept_selection` (optional) | absent = off; `retrieval.mode off` refuses it; whole block explicit | overlay only; every committed profile absent | `test_route_a_config` stack/absent/sweep/mode-off rows; pipeline mode-off test | configurable |
| `label` | `.label` | pattern `^experimental_[a-z0-9_]+$`, 14-64 (fix round 1, review P3-1: a profile cannot name the arm like a Qwen label) | overlay | `ROWS["label"]` (qwen_2b_route_a, `experimental_`, upper case refused) | configurable (the `experimental_` prefix is protocol-bound) |
| `provider_id`, `model_id` | `.provider_id`, `.model_id` | pattern; must equal Claude provider and `claude.escalation.model_id` | overlay | `ROWS` + cross-field rows (provider, model) | configurable |
| `arm_role` | `.arm_role` | must equal `concept_select_primary` | overlay | `ROWS` + cross-field row | protocol-bound (the ledger's closed role vocabulary) |
| `window_key` | `.window_key` | must equal `primary_vlm_arm.authorizing_decision` AND be in `ARM_ROLE_WINDOWS[concept_select_primary]` = {439} (fix round 1, review F1); the window registry holds ceiling 300 for 439 | overlay | `ROWS` + cross-field row + 412/429 refusal rows (profile and ledger admission) | safety-bound (`ARM_ROLE_WINDOWS`, the user grant of decisions 439-442; the profile value must lie inside it) |
| `prompt_id`, `prompt_sha256`, `pick_relations` | same names | registry resolve; digest must match; relations fit the reply kind | overlay (pc_r1 + `[same]`); v01/pa/pb rows | switchable-prompt rows; unregistered/mismatched rows refused | artifact-bound (prompt texts and digests) |
| `max_calls_per_job` | `.max_calls_per_job` | ge 1; also the ledger role cap; Claude job budget must hold merged + repair + this | overlay 3 | `ROWS`; job-budget row; cap tests | configurable |
| `repair_attempts` | `.repair_attempts` | ge 0 le 0; the stage constructor also refuses a non-zero value (a real read site, fix round 1: the config-effect gate flagged the key as unread) | overlay 0 | `ROWS` (1, 2, -1 refused); `test_a_stage_built_with_a_repair_count_it_cannot_honour_is_refused` | protocol-bound (the stage implements no repair call; a larger value would be ignored) |
| `max_reason_characters` | `.max_reason_characters` | 1..65,536 | overlay 200 | `ROWS`; reason-bound test | protocol-bound (reply byte bound) |
| `max_pool_candidates` | `.max_pool_candidates` | 1..256 | overlay 32 | `ROWS`; pool-too-large test | protocol-bound (pool wire maximum) |
| `call_timeout_seconds`, `pool_timeout_seconds` | same names | gt 0; stage must hold `max_keywords * pool + max_calls * call` | overlay 60 / 90 | `ROWS`; stage-holds-worst-case test; hanging-call test | configurable |
| `stage_seconds` | `.stage_seconds` | 1..86,400 (as the sibling deadlines); counted in `job_seconds` | overlay 600 | `ROWS`; exact-boundary job-deadline test; pipeline overrun test | configurable (the 86,400 ceiling is safety-bound, the same as `job_seconds`) |
| `max_pool_response_bytes` | `.max_pool_response_bytes` | 1,024..268,435,456 | overlay 1 MiB | `ROWS`; pool client bound tests | safety-bound (bounds parse memory) |
| Pool knowledge client (URL, key file, CA) | existing `retrieval.knowledge` | existing validators | overlay tunnel port | existing client tests; composition test | configurable |
| Claude per-job budget | `claude.escalation.budget.max_calls_per_job` | must hold merged + repair + route A | overlay 8 | job-budget row; call table test | configurable |
| SDK retries | `claude.sdk_max_retries` | must be 0 with the block | existing | cross-field row | safety-bound (the window counts calls, not attempts) |
| Job deadline | `generation_pipeline.deadlines.job_seconds` | stages incl. `stage_seconds` fit | overlay 8000 | boundary test | configurable |
| Cloud permission | `policy.allow_cloud` and the job's `allow_cloud` | both must be true | existing | cross-field row; stage cloud rows | safety-bound |
| Call id prefix, outcome codes, `_MAX_RECORD_TEXT` (300), generation mode `"generate"` for the manifest | source | closed vocabularies / record truncation | n/a | record and vocabulary tests | protocol-bound (codes, prefix, manifest mode); `_MAX_RECORD_TEXT` safety-bound (record size) |
| Lifecycle | n/a | the pool request opens and closes its own `httpx.AsyncClient`; no process, server or model is started | n/a | cancel test leaves the record and the ledger count | n/a |

No retained literal is a `defect`. Not changed: device/dtype/RAM/VRAM, workers/batch, geometry/steps/guidance/strength/seed, cache/temp/output paths (none exist in this path).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Body of `apply_concepts_to_bundle` and the M2 survival rule | `merged_vlm_references.py`, `merged_concept_evidence.py` at `9fbad358` | raw | the stored-bundle validator re-derives each reference's fate from merged rows (KEY FINDING) | source-verified |
| Ledger admission of a new arm role | `claude_call_ledger.reserve_escalation` / `_admit_arm` | raw | any arm role in `CLAUDE_ARM_ROLES` is admitted under BEGIN IMMEDIATE | source-verified |
| Job-record block without changing mode-off output | `generation_pipeline._run`, Pydantic `exclude_if` | raw | optional fields excluded while null/empty keep digests unchanged | source-verified |
| Second v3 freeze per job possible? | `knowledge_production.py:1137-1152` | raw | no: other content under the same key is 409 `idempotency_conflict` (D2) | source-verified |
| Measured prompts, schema, parser | `scripts/` harness (`concept_select_*`) | raw | duplicated and pinned by digest/parity tests (D6) | experiment (prior), parity tested |

### Requalification list

1. Evidence manifests that hash `src` files: `gemini-reference`, `flux-http`, `qwen-http`, `served` (micro-batch) and `capacity-one` now list `concept_selection_prompts.py` and `route_a_evidence.py`, and every other changed `src` file is inside their closures. Their implementation digests change, so any frozen report bound to the old digest must be regenerated at its next live round (no frozen report was regenerated here).
2. The configuration digest of every committed profile is unchanged (block absent); the overlay stack has its own digest.
3. Route A itself is unqualified: the paid run needs the user's per-run go (decision 365), the knowledge service with the `concept-pool` overlay and key, a 439 job manifest containing the jobs, and W3 (`route_a` preflight check, R3-PREFLIGHT-WIRE).
4. Items reported `not_run`: live Claude/pool calls, GPU, any measurement of model judgement (pre-mortem items 18, 20), full-suite run, Windows+Ubuntu CI dispatch.

### Docs list (for the accepting PM, workflow rule 113; none edited here)

`docs/retrieval.md` (route-A stage, v3 request, binding rule, failure codes), `docs/generation-pipeline.md` (stage order, `concept_selection` record key, deadline accounting), `configs/README.md` (overlay and the stacking order), `docs/note/R3-haiku-primary-arm.md` and `docs/note/R3-automatic-concept-retrieval.md` (+ `docs/note/README.md` index), `implementation-notes.md` (D1-D9 below and the M2 finding), `tasks/STATUS.md`, `tasks/DECISIONS_INDEX.md` (442 interim, D2), `tasks/IMPLEMENTATION_PLAN.md`. `AGENTS.md`/`CLAUDE.md` need no change (no rule changed; if the PM adds the 439 window to section 10, edit both).

### Open items for the PM

1. **KEY FINDING (M2 / bundle validator):** the pick needed a validated bundle field (`route_a`); rule is stricter than "only `excluded` vetoes": a merged `unclear` or another concept's row also drops the reference. If Q2 means "only excluded vetoes", change `route_a_target_outcome` (one function) and its tests.
2. **D2 (PM decision pending user review):** route A runs before the one idempotent freeze, for the requested keywords in rank order, not only after a cosine miss (a second freeze with other content is 409).
3. **Stray-file incident:** a placeholder file `tests/unit/test_route_a_retrieval.py` (content `PLACEHOLDER`, untracked) was created by mistake in the MAIN checkout `D:/Project_github/Enhance_Diffusion_model_pipeline/tests/unit/`; the tool guard blocks deleting it from this worktree. The PM must delete it. The worktree has the real file.
4. Prompt v01 and pa take `pick_relations: []`; pb/pc take `[same]` or `[same, narrower]` (the first draft of the overlay comment said otherwise; fixed).
5. A stage that fails before leaving a record still writes `{label, qwen_2b_evidence: false, stage_outcome}` to the job record.

## Addendum: PM follow-up after READY (asset schema, decision costs, one import place)

Progress: (1) new leaf `src/image_correction/concept_selection_schema.py` holds the outcome codes, `OUTCOMES`, strict models (`ConceptSelectionRecord`, `KeywordRecord`, `CandidateRecord`, `StageFailureRecord`), `parse_record`, `assets_outside_pick`; `generation_concept_selection` imports and re-exports the codes. (2) `candidates[].asset_ids` (picked candidate only) and `bound_assets` (per keyword row) added; `record_binding` fills `bound_assets` from `bundle.references`; a refusal or an unbound pick (`mark_unbound`) clears both. (3) `concept_selection_schema.py` is NOT in the evidence manifests: no root of the 5 scopes imports it (the closure test names an unreachable entry as an extra); the preflight imports it directly. (4) Tests: `tests/unit/test_concept_selection_schema.py` (32), the production-stage runtime test (bound assets equal the frozen bundle's assets per keyword and `assets_outside_pick == {}`).

### The asset schema the preflight reads (one import place: `image_correction.concept_selection_schema`)

| Field | Where | Content |
|---|---|---|
| `candidates[].asset_ids` | every candidate of every keyword row | the picked candidate: the concept's catalogue asset ids from the bound pool, sorted, unique (at most `MAX_RECORD_ASSETS` = 4096); every other candidate: `[]` |
| `bound_assets` | every keyword row | the asset ids of the references that entered the FINAL bundle (after the merged binding) for the keyword, sorted, unique, bounded; `[]` until the binding ran |
| non-picked outcomes | all other `OUTCOMES`, including `binding_refused` | both fields `[]`, never missing; a refusal (`record_binding(..., refusal)`) or an unbound pick (`mark_unbound`) clears them, because the keyword took the cosine path |

Proof helper: `assets_outside_pick(record)` returns, per requirement id, the bound assets that are not assets of the picked candidate; the gate fails on a non-empty result. Also exported: `OUTCOMES`, `STAGE_OUTCOMES`, every outcome code, `ConceptSelectionRecord`, `KeywordRecord`, `CandidateRecord`, `StageFailureRecord` (the `{label, qwen_2b_evidence, stage_outcome}` block of a stage that failed before it left a record), `parse_record`, `RECORD_KEYS`, `KEYWORD_KEYS`, `CANDIDATE_KEYS`. `generation_concept_selection` re-exports the codes (same objects). The models are `extra="forbid"`: an added field must be added to the schema.

### What the two PM decisions cost (reasoned estimates, nothing measured, no live run)

**Stricter veto** (`unclear`, or another concept's row, also drops the reference). Rule: for a picked keyword's reference, a merged row of the SAME concept decides (`wanted` keeps; `excluded`/`unclear` drop without a cap); a merged row of ANOTHER concept that owns the same record makes it `ambiguous` (drop and cap `concept_binding_ambiguous`); an `unavailable` merged call drops and caps.
- *How often can `unclear` drop a correct pick?* Only when the merged call ruled the same concept id. The merged call sees concepts from the concept-retrieval route and the pick comes from the pool route over the same catalogue, so for a clear keyword the two usually name the same concept: the overlap is high (assumption: most correct picks, say 60-80%). The loss is then that overlap times the merged call's `unclear` rate on a concept it was asked about. That rate is unmeasured (no figure exists in `docs/note` or the merged task file); for a 2B-class merged model on short concept cards it is plausibly a few percent to about 15% (assumption), which gives roughly 2-12% of correct picks dropped. The record already carries the measure: count `reference_outcomes` values `dropped_concept_unclear` over picked keywords in the first GPU round.
- *Ambiguous drops:* a record owned by two merged concepts happens where concepts nest (a species and its group); for a flat catalogue it is rare (assumption: under 5% of picked keywords), for a nested one it can reach 10-20%. This one also caps the job, so the job ends capped, not just text-only for that keyword.
- *What a drop costs:* the keyword's references are lost, so generation is text-only for it (recall loss), and `ambiguous`/`unavailable` also cap. It never produces a wrong reference. The alternative rule ("only `excluded` vetoes") would keep the `unclear` and `ambiguous` references: it recovers the recall above but admits the references the merged call doubted, against a recorded route-A false-match rate of about 1-3% (1 of 86 in v1, 2 of 70 in set2, hypernym 0 of 30). A merged call that flags only part of those false matches cannot make that trade clearly positive, which is why the stricter rule stays. One function to change: `route_a_target_outcome`.

**D2: route A before the single freeze, rank order, at most 3 calls per job.**
- *Calls:* route A spends up to 3 calls on keywords whose cosine path might have matched anyway (a typical 2-keyword job: 2 calls). Over the 13-job table that is up to 39 of the 104 worst-case calls (38%), and every call is a window slot (300 ceiling) and a USD guard row.
- *Latency:* the stage runs serially before retrieval: per keyword one pool request (service work, estimate 1-3 s) plus one Haiku call (estimate 2-5 s), so about 3-8 s per keyword and 6-24 s for 2-3 keywords (assumption). Against the H200 full-flow target of 40 s (hard limit 1 min) that is a large share, and the worst case is bounded by `stage_seconds` (600 s in the overlay, a profile value). The 8 GB host is not latency-gated.
- *Coverage:* the cap is per job, so with `max_keywords` 4 the 4th keyword in rank order gets `job_cap` and keeps the cosine path.
- *Blast radius of a refused binding:* one stale/unknown pick makes the service refuse the whole freeze, and the single re-freeze carries NO picks, so every pick of that job is lost, not only the bad one.
- *Why not after a miss:* the freeze is idempotent per (principal, job, ledger, destination), so route A after a miss would need a second freeze with other content, which is a 409. It would need a service-side change (a phase in the idempotency key). Reversal cost today: remove the `concept_selection` block; nothing else changes.

## Fix round 1 (reviews: w2-sonnet RETURN with F1-F3 P2; w2-g READY with 1 P3)

Classes fixed, not instances; no live call, no key, no network. Uncommitted.

| Finding | Bug class | Fix | Sibling sweep |
|---|---|---|---|
| F1 | A spend role booked into a window the user did not grant to it (over-budget) | `ARM_ROLE_WINDOWS` in `claude_settings.py` (safety-bound): `concept_select_primary` -> {439}; `merged_vlm_primary` and `verification_primary` -> {412, 429, 439}. Refused in `RuntimeSettings.validate_concept_selection` AND in `ClaudeCallLedger.reserve_escalation` (the one admission every arm role passes). | The sibling roles keep every window they were granted (412, 429, 439 = all of `AUTHORIZED_ARM_WINDOWS`), so no existing profile can do anything different: nothing to report. A test pins the map keys == `CLAUDE_ARM_ROLES`, windows within `AUTHORIZED_ARM_WINDOWS`, and the siblings admitted in all three windows. The count role and the fallback labels take no arm and are unchanged. |
| F2 | Re-run of a paid stage after a crash (idempotence) | `select()` reads the ledger count first: `existing > 0` -> every keyword `resumed_job`, `record.refusal=resumed_job`, no pool request, no call; unreadable -> `ledger_refused`. Seeding the cap is subsumed: with any existing row nothing is dispatched, so `existing + dispatched <= max_calls_per_job` holds by the ledger role cap. D9 corrected above. | The other paid stage, the merged call, already replaces interrupted calls by `resumed_call_id` and is unchanged. Pool requests are free and not repeated either. A second freeze under the same idempotency key (409) cannot happen: the resumed stage returns no picks, so the re-planned request equals a no-route-A request. |
| F3 | A record that claims what the run did not carry (truthfulness under cancel, overrun, error) | `select()` catches `BaseException` and calls `mark_stage_overrun`: every `picked` row becomes `stage_overrun` with assets cleared; `_call` catches `CancelledError`, marks the row `stage_timeout` (dispatched, still counted) and re-raises. | Covers overrun (`_within_stage` cancels), job cancel, job deadline and an unforeseen error, since each ends as an exception out of `select()`. `STAGE_OUTCOMES` stays the timeout/error pair the pipeline writes; `resumed_job` and `stage_overrun` are in `OUTCOMES` (rows and `refusal`). Keyword failures the stage survives keep the other keywords picks, which do travel. |
| P3-1 (Sonnet) | Label could read as Qwen evidence | `label` pattern requires `experimental_`; the failure-before-record block now carries `evidence_class`, `arm_role`, `window_decision` (the pipeline does not know `arm_id`, so it is omitted there; the full record always has it). `parse_record` tells the two shapes apart by `keywords`. | `StageFailureRecord` is closed (extra forbidden, all fields required). |
| P3-3 (Sonnet) | Cause lost behind a generic detail | A picked keyword left without a governed reference after a text-only freeze gets `no_reference_bound:<retrieval_failure>`. | |
| P3 (Gemini) | "two arm roles" docstring | Fixed (three). | |

Residuals, not changed: P3-2 (the job budget holds merged + repair + route A but not the candidate verifications; a profile at exactly the minimum lets route A starve the verifier, which fails closed as `BUDGET_EXHAUSTED`) and P3-4 (`calls_dispatched` can exceed ledger rows by design: duplicate call id, deadline before reservation; **W3's check must allow `ledger_calls <= calls_dispatched`**).

Also fixed (found by running the config-effect, depth-inventory and root-discovery gates once, which earlier rounds had not run; all three would have failed Ubuntu CI): `repair_attempts` had no read site (now read by the stage constructor); `tests/fixtures/r3_depth_inventory.json` lacked three `loads_bounded` rows (`concept_pool_client._error_code`, `._parse`, `concept_selection_prompts.load_strict_reply`); `tests/support/config_effect_allowlist.py` `SKIPPED_ROOTS` lacked `ConceptSelectionRecord`, `StageFailureRecord` and `ConceptPoolResponse` (data records, not profile settings).

Tests added or changed: ledger admission (412/429 refused for route A with nothing written; siblings admitted in all three windows; map pins), profile validation 412/429 and label rows, stage-level resume (`resumed_job`, no call, another job unaffected), unreadable ledger, cancel with a hanging second call, repair-count refusal, failure-block schema rows, `no_reference_bound:<cause>`, and two pipeline tests over the real stage and ledger (crash at RETRIEVING then restart; overrun after a pick). The old cancel test now expects `stage_timeout`, not `not_attempted`.

Mutants (focused tests, in place with restore, 2 workers): M1 resume skip off, M2 no cancel marker, M3 picks kept after a cut-off, M4 ledger admits any window, M5 profile accepts any window, M6 retrieval cause dropped: 6 of 6 killed. Checks, run once on the final bytes: route-A, stage, schema, prompts, arm label/ledger/config and evidence-hash-scope suites 682 passed; config-effect, depth inventory, json depth and root discovery suites 300 passed; ruff check and format, flake8 on the changed files, mypy on the changed `src` files and `eol_check` clean. Mode off unchanged: the digest-equality, no-record-key, stage-not-composed and committed-profile-sweep tests pass. Not run: full suite (CI), live calls.

Configuration audit delta: `ARM_ROLE_WINDOWS` safety-bound (user grant); `experimental_` prefix protocol-bound; the two new outcome codes protocol-bound; no new profile value and no new default.

## Handoff

- **Current status:** implementation, tests, lint and typing finished in the worktree; uncommitted; scratch `.tmp/w2/` removed at the end of the task.
- **What was already done:** everything above; the stage, binding, request v3, record, overlay, config validators, role/ledger pieces, 4 evidence manifests.
- **What the next agent must do:** review (single pass, workflow rule 112; high-risk, so two reviewers by decision 377), integrate and commit, delete the stray main-checkout file, update the docs list, queue W3 (`R3-PREFLIGHT-WIRE`) and the user-approved live round.
- **What must not be repeated:** the prompt/parser parity work, the M2 analysis, the 10 mutants and the 1203-test regression sweep (rerun only on changed bytes).
