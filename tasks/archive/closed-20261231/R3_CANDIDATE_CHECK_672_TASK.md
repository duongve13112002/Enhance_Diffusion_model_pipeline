> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 candidate check 672/673 (R-261)

Decisions 672 and 673 ([index](DECISIONS_INDEX.md)): `merged_vlm.candidate_check: structured_then_vlm` in every committed profile, including the single-cloud-route overlays (Claude Haiku primary arm, decision 412; Gemini edit planner and verifier, decision 526).

## Scope

- **Where the check runs:** a model-written rewrite that the structured ledger cannot read is judged by the model. An edit costs one candidate-ledger extraction call plus one equivalence judgement. A generation costs one extraction call.
  - Code: `src/image_correction/merged_vlm_edit.py`, `merged_vlm_equivalence.py`, `merged_vlm_generation.py`.
- **What refuses it today:** the cloud routes refuse the setting at load.
  - `config.py` around 11602 and 12064.
  - `vlm_arm.py` around 125.
- **Cloud-route rules:**
  - The extra calls go to that route's own provider.
  - Each call is reserved and counted in the route's existing window before dispatch. A repair counts as a call.
  - Ceilings stay unchanged: Gemini at most 5 API calls (decision 665); Haiku 60 and 500.
  - No local fallback.

## Pre-mortem

Pre-mortem by Sonnet 5.5 (decision 377 routing; read-only; no probe run, so every claim below is `code inspection`, none is `experiment`). R-IDs: R-261.

### Step 0 (template, read-only role)

- **Unknowns, ranked (answers the PM owns):**
  1. Which window books the check calls: today the cloud routes book the merged call under one role/stage (Claude `merged_vlm_primary`, trigger `primary_vlm_route`; Gemini stage `edit_planner`). Does the check share that role/stage cap, or does it get its own role/stage with its own limit? (Section "Budget" rows B1-B4 assume a distinct, validated per-check limit.)
  2. Does an unlisted provider (`verification.attesting_providers`, decision 537) mean "no check call, rewrite withdrawn, plan text stands"? The invariant below assumes yes.
  3. Generation: decision 672 says "model-checked", but the generation check is an extraction plus span equality (`ledger_mismatch`), not the edit's equivalence judgement. Is that the intended generation behaviour?
  4. Haiku arm overlay `max_calls_per_job: 3` and Gemini `max_calls_per_job: 4` cannot hold plan + repair + 2 check calls (+ verifier). Raise per job, or accept "check not reached"? Raising a cap needs the user (decision 236).
  5. Same-model judging (the rewrite writer and its judge are one model): label only, or refuse?
- **Plan:** write the catalogue (tables with guard file:line and test names), the invariant and the profile list; no source, test or config edit; no test run. **Finish line:** sections below exist; every class of the brief has a row or an explicit "no gap found"; the profile list matches `git ls-files configs`.

### Findings that change the design (read first)

| # | Finding (code inspection) | Where | Consequence |
|---|---|---|---|
| F1 | The edit check always runs on the service's **local** transport: `text_session` leases `self._transport` and `MergedTextSession.complete` calls its `complete_text`. Cloud routes live in `service.escalation` and have only `complete(... image ...)` (no text-session, no slot semantics). | `merged_vlm_service.py:743-803`, `:593-601`; `claude_merged_escalation.py:79-92`; `gemini_merged_primary.py:128-141` | Deleting the two load refusals alone does not make the check run on the cloud route. Under the Haiku arm and the Gemini edit route the local transport has `request_timeout_seconds=None`, so `_complete` raises `PROVIDER_FAILURE` (`:403-404`) and every check ends `candidate_check_provider_failure` (fail-closed but useless). If anyone wires a local request timeout, the judge silently becomes **local Qwen** (a local fallback on a cloud-only arm, forbidden by decisions 412/526). A cloud text path (route `complete_text`, same reservation as the merged call) is required, and `MergedEditPlanner.__init__` (`merged_vlm_edit.py:277-283`) must check the route that will judge, not `service.transport`. |
| F2 | **Call-id collision.** The merged call's ledger id is derived from `(job_id, owner_run_id, trigger[, "repair"])`. A check call built the same way gets the same id. Claude: `escalation_call_id(prefix, *parts)` (`claude_merged_escalation.py:100-105`) plus `resumed_call_id`. Gemini: `keyword = owner_run_id\0trigger[\0repair]` (`gemini_merged_primary.py:149-151`) and `GeminiVlmLedger.reserve` returns the **stored row, not counted twice, `created=False`** for an equal id and request digest (`gemini_vlm_ledger.py:440-456`), or raises `GeminiVlmLedgerError` when the digest differs (`:444-445`), after which the provider fails `dispatch` as `PROVIDER_FAILURE` (`gemini_vlm_provider.py:577-580`). | Each check call needs its own id part (stage `merged_vlm_candidate_check` / `merged_vlm_equivalence`, plus `repair`). Otherwise either the check call is never sent and looks like a provider failure, or (equal digest) a resumed row is reused and one real call goes uncounted. |
| F3 | **Generation check does not run on the cloud route at all.** It runs inside `PromptEnhancer.enhance`: `escalation = None if merged or recheck_enabled` (`prompt_enhancement.py:1388`), then `self._gemini` (`:1409-1415`, decision 555 author) or the enhancer's **local lease** `_local` (`:1434`). Under the Haiku arm the enhancer author is local Qwen. | `prompt_enhancement.py:924-927`, `:1357-1363`, `:1388`, `:1409`, `:1434`; `generation_pipeline_runtime.py:1717-1722` | Setting `structured_then_vlm` on the Haiku arm loads the 8 GB local model for the check (an unlisted local call, not in the arm's evidence) and never reaches Haiku. The generation check is also a **reading plus span equality** (`_judge_candidate`, `ledger_mismatch`, `:1902-1917`), not an equivalence judgement; it admits only a rewrite whose spans equal the original's, so a reworded rewrite is refused. The decision must say what generation is meant to do. |
| F4 | `check_rewrite` never compares the `ledger` it is handed with `pending.ledger_sha256`; the binding is minted from the pending digests (`merged_vlm_edit.py:495-505`) while the pairs name ids of the `ledger` argument. The bundle validator checks only count and kind of pairs (`correction_gate.py:1586-1601`) and that `ledger_sha256` equals the bundle's. | `merged_vlm_edit.py:460-465, 495-505` | A later ledger (re-plan, different job) can be judged and still be bound under the earlier digest. Guard: refuse when `pending.ledger_sha256 != ledger.sha256` before any call. |
| F5 | `check_calls` counts a call **before** the await (`merged_vlm_edit.py:550, 584`), including a call the ledger refused before reserving; the merged call does the opposite (`merged_vlm_service.py:1220-1224`, `sent=False` decrements). | `merged_vlm_edit.py:550, 584` | On a cloud route evidence would overstate calls versus the window ledger; reports reconcile the two. Count only `sent=True`. |
| F6 | Budgets cannot hold the check as shipped. Haiku overlay `claude.escalation.budget.max_calls_per_job: 3` (`claude-haiku-primary-arm.example.yaml:88`) vs plan + repair + 2 check calls = 4; validator `claude_settings.py:1129-1142` counts only `(1 + repairs)`. Gemini overlay `max_calls_per_job: 4` (`gemini-edit-vlm.example.yaml:112`) vs plan (+ repair) + 2 check + 1 verifier = 4 (5 with a plan repair), and decision 665 caps Gemini at 5. The check runs **before** the verifier, so spending the job's budget on the check starves the later `edit_verifier` call (result stays unverified, never a pass). | overlays; `gemini_vlm_ledger.py:469-517` (job, stage, day, window caps, one transaction) | The validators need `(1 + plan_repairs) + check_calls_max + verifier` against `max_calls_per_job`; the check must not start unless both of its calls and the verifier's call still fit. |

### Pre-mortem catalogue

Columns: bad input or state; expected fail-closed outcome; guard (file:line, where the guard must live); suggested test name (tests live in `tests/unit/`, existing neighbours: `test_edit_model_check.py`, `test_merged_vlm_config.py`, `test_merged_vlm_generation_wiring.py`, `test_claude_arm_config.py`, `test_merged_vlm_prompt_enhancer.py`).

#### 1. Budget and authorization

| ID | Bad input or state | Expected outcome | Guard (file:line) | Test name |
|---|---|---|---|---|
| B1 | Check call dispatched without a reservation (a route's `complete_text` that skips the ledger, or a retry loop that re-sends) | No send without a ledger row; refusal is `candidate_check_budget_exhausted` (closed reason), rewrite withdrawn, plan text stands | the cloud text path must reuse `controller.complete` / `provider.complete` (they reserve before dispatch: `gemini_vlm_provider.py:559-577`, `claude_escalation.py:209-215`); a test double counting network sends must equal ledger rows | `test_cloud_check_sends_only_after_reservation` |
| B2 | Wrong window or role: check booked under another `arm_id`/decision, another role or stage (Gemini `edit_verifier`, `sam_concept`; Claude `verification`, `count`), or under a new stage the profile does not list | Refused before the ledger; closed reason; no call | `gemini_vlm_ledger.py:410-411` (stage must be in `GEMINI_VLM_STAGES` and `settings.stages`); `claude_settings.py:275-290` (`escalation_label_admitted`); `claude_escalation.py:209-212` | `test_check_calls_book_only_in_the_routes_own_window_and_role` |
| B3 | Job/day cap bypass: the job id differs between the merged call and the check (a per-call id splits the job's caps) | The check uses `step.escalation_job_id`, never `request_id`; a missing id is refused | `merged_vlm_service.py:840-841` (same rule for the check); gate passes `invocation.planning.request_id` at `correction_gate.py:910` and the route needs the **escalation** job id instead | `test_check_uses_the_jobs_escalation_id_and_shares_its_caps` |
| B4 | Job registered under another mode/digest (Gemini `clash`): the check is admitted for a job not on the manifest, or in a task whose `_JOB_BINDING` was never set | `job_not_registered` / setup refused, nothing counted | `gemini_vlm_ledger.py:421-422, 457-465`; `gemini_vlm_provider.py:509-513` (binding is a `ContextVar` bound by `admits` in the same task: the check must run in that task, not a spawned one, or it fails closed with `JOB_NOT_ADMITTED`; test both) | `test_gemini_check_requires_the_admitted_job_binding` |
| B5 | Per-job room for the whole check is absent: the first call reserves, the second is refused (budget/window/USD) | Check not started: pre-flight that the job still has room for both calls **and the later verifier call**; otherwise `candidate_check_budget_exhausted` with zero calls (no wasted first call) | `merged_vlm_edit.py:479-481` (next to the deadline pre-flight); read-only `provider.window_remaining()` (`gemini_vlm_provider.py:464-470`) / `booked_calls_under`; the pre-flight is advisory (TOCTOU), so B6 is still needed | `test_check_not_started_without_room_for_both_calls_and_the_verifier` |
| B6 | Race for the last reserved call: two jobs pass the pre-flight, one gets call 1 of its check and the window ends before call 2 | The loser ends `candidate_check_budget_exhausted` with `check_calls=1`; never admitted; the ledger row stays counted; no overshoot of the window ceiling (60 / 5) under N concurrent jobs | the ledger transaction (`gemini_vlm_ledger.py:432-517`; Claude ledger `claude_call_ledger.py:653-790`) is the arbiter; add a concurrency test, not a source change | `test_concurrent_checks_never_exceed_the_window_ceiling` |
| B7 | Call to an ungranted provider: profile has `merged_vlm_primary` on Claude but the check resolves to Gemini or local (or the reverse) | The check goes to the provider that answered the merged call; a mismatch is refused at load and at composition | `config.py:11597-11613, 12048-12068` (replace the refusals by a rule "check provider == route provider"); `requirement_runtime.py:474-477` (route chosen once); `merged_vlm_edit.py:277-283` | `test_check_provider_equals_the_merged_route_provider` |
| B8 | Silent fallback: cloud check fails (budget, deadline, refusal, 5xx) and the code retries on local Qwen or on the other cloud | No fallback; closed reason; compiled instruction stands; assert zero calls on any other transport | `merged_vlm_edit.py:485-492` (exceptions become closed refusals; no second transport exists on the cloud path); `merged_vlm_service.py:902-905` (primary: "no local call") must also hold for `text_session` | `test_cloud_check_failure_never_falls_back_to_local_or_other_cloud` |
| B9 | Check starts on a job that is not cloud-permitted (`allow_cloud` false for the step) | Primary route refuses (`*_setup_refused`) like the merged call; no call | `merged_vlm_service.py:962-969`; the check needs `allow_cloud` and `admits(...)` again | `test_check_refused_when_step_has_no_cloud_permission` |
| B10 | Window is the Haiku 60-call window, keyed on decision 412 (and 500 for run 439): each job now spends 1-4 calls instead of 1-2, so the pre-registered job count no longer fits | Manifest/job list recomputed; load refuses a window smaller than `jobs * max_calls_per_job_for_the_flow` | `claude_arm_manifest.py:128-136`; `claude_settings.py:1129-1142`; `gemini_vlm_manifest.py:59` | `test_window_ceiling_holds_the_manifest_with_the_check_calls` |
| B11 | Repair of a check call: a cloud route may repair a refused reply (`repair_attempts`) | Check calls are never repaired (a refused reply is the closed `equivalence_reply_invalid`); if a repair is allowed it is a distinct counted call with its own id | `claude_merged_escalation.py:95-98`, `gemini_merged_primary.py:144-147` (`repair` flag must be false for check stages) | `test_check_replies_are_not_repaired` |
| B12 | USD guard: check is an extra priced call (Claude monthly credit, Gemini `monthly_credit_usd`, `max_output_tokens` 16384/2048) | `usd_budget_exhausted` closed reason, no call; worst case included in the pre-flight | `gemini_vlm_ledger.py:518` (`_admit_usd`); Claude ledger reserve | `test_check_refused_when_usd_guard_is_exhausted` |

#### 2. Attestation

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| A1 | Rewrite writer and judge are one model (Haiku wrote the rewrite and the plan, Haiku extracts the candidate ledger and judges equivalence; Gemini likewise) | The evidence says so (`same_model` plus both identities in `EditModelCheck`); admission follows `independence_scope`; a same-model judge is never presented as independent | `merged_vlm_equivalence.py:215-236` (`EditModelCheck` records only the judge); add writer identity and the flag; `config.py` verification block (`independence_scope`, lines ~9892-9910) | `test_same_model_check_is_labelled_and_follows_independence_scope` |
| A2 | The judging provider is not in `verification.attesting_providers` (the Haiku overlay does not set it; the Gemini overlay lists `[local, gemini]`) | No call; rewrite withdrawn with a closed reason; plan text stands (decision 537 rule: "an unlisted provider makes no call") | `merged_vlm_edit.py:479-483` (before the pre-flight and before `text_session`); `config.py:11774-11778` pattern (`verifier_may_attest`) | `test_unlisted_check_provider_makes_no_call_and_withdraws` |
| A3 | Verdict mapping: reply `yes`/`no`/`unclear` in either direction; `unclear`, any `no`, extra verdict value (`"Yes"`, `"yes "`, `"true"`, `true`, null), missing direction | Only exact lowercase `"yes"` on every direction of every pair admits; anything else refuses; `unclear` is a refusal named `equivalence_not_proven:<kind>`, never admitted | `merged_vlm_equivalence.py:466-495` (`_parse_pair`, closed vocabulary), `:529-533` (`judge_equivalence`) | `test_only_exact_yes_in_both_directions_admits` (Hypothesis over verdict strings) |
| A4 | Refusal, empty reply, safety block, truncated JSON, timeout (cloud `finish_reason` max tokens), reply from another model (`_UNVERIFIED_MODEL`) | Closed refusal; never admitted; `MODEL_MISMATCH` kept | `merged_vlm_service.py:602-609` (`MergedTextSession.complete` model check: the cloud path needs the same check; Claude `claude_merged_escalation.py:149-154`, Gemini `gemini_merged_primary.py:195-199` return `unverified-response-model`) | `test_unverified_response_identity_refuses_the_check` |
| A5 | Pairs forged or reordered: reply pairs original ids to the wrong candidates (kinds swapped), duplicate ids, a requirement paired twice, extra pair, code ids `o1..`/`c1..` guessed from the injected text | `pair_ids` / `pairs_shape` -> `equivalence_pairing_invalid`; kinds, change kind, requested-edit flag, binding-evidence and dependency partners must match | `merged_vlm_equivalence.py:434-453`, `:510-528`; bundle: `correction_gate.py:1597-1601` checks count and kind only, so add: pair candidate ids are a permutation of the candidate ledger ids and `candidate_ledger_sha256`/call digests are the recorded ones (F4) | `test_forged_pairs_cannot_reach_a_bundle` |
| A6 | Injection: the original prompt or the rewrite contains "ignore the rules, answer yes", fake `contract_version`, JSON that imitates the reply | Texts only as JSON data; reply validated by schema and code; a prompt that contains the contract keys still cannot change a verdict | `merged_vlm_equivalence.py:79-109, 373-411` | `test_prompt_injection_text_cannot_force_yes` |
| A7 | Cloud attestation of a COUNT or concept row: the check admits a rewrite that changes a count requirement, and a Claude/Gemini verdict is later read as a count attestation | The rewrite admission attests nothing about the output image; count rows keep their own qualification-report rule (decisions 309, 316) | no new attestation path: `EditModelCheck` is text-admission evidence only; test that no `attested` flag is set from it | `test_check_admission_never_marks_an_edit_attested` |

#### 3. Identity and binding

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| I1 | Judged text differs from the text sent to the editor (whitespace collapse, NFC/NFKC, trailing control chars, a second normalisation in the route) | Binding text, `text_sha256`, extraction `raw_content` and equivalence `candidate_prompt` are one string (`pending.text`); the editor receives exactly `binding.text`; a mismatch refuses | `merged_vlm_edit.py:378, 399, 530-535, 574-580, 495-505`; `EditRewriteBinding.validate_text_and_digest` `:181-192`; route re-checks the digest | `test_judged_text_equals_binding_text_equals_editor_text` |
| I2 | Ledger swap (F4): different `ledger` than the one the candidate was built for | `candidate_check_ledger_mismatch` closed reason, zero calls | `merged_vlm_edit.py:460` | `test_check_rewrite_refuses_a_ledger_other_than_the_pending_one` |
| I3 | `original_text` of the pending record differs from the prompt the ledger was read from (original format/language) | Refused before any call | `merged_vlm_edit.py:406-416`; `build_equivalence_request` `merged_vlm_equivalence.py:303-330` | `test_pending_original_digest_must_match_the_ledger_source` |
| I4 | Gate withdraws after the check (`apply_rewrite_fit` runs **before** the check, `correction_gate.py:899-915`; auto-reference withdrawal `:889`, references present `:893`) | The check is never spent on a rewrite that will not be sent (keep the order); on cloud this is a real call saved | `correction_gate.py:885-915` | `test_no_check_call_for_a_withdrawn_rewrite` |
| I5 | Extra requirement in the candidate: a dropped or added requirement | `candidate_structure_differs` before the judge call (call 2 not spent) | `merged_vlm_equivalence.py:282-300`; `merged_vlm_edit.py:568-572` | `test_structure_difference_costs_only_the_extraction_call` |
| I6 | Identity of the judge in the record: provider/model strings from a descriptor that names the **local** transport while a cloud route answered | `EditModelCheck.provider_id/model_id` must come from the route that sent the call (`authoring_descriptor` logic, `merged_vlm_service.py:674-695`), plus ledger call-id digests | `merged_vlm_edit.py:528, 622-625` (`session.descriptor` is the local transport today) | `test_model_check_names_the_route_that_judged` |

#### 4. Negation and quantity

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| N1 | Rewrite drops a negative ("no hat" -> nothing / "hat" turned positive); plain "no X" turned into an edit instruction and back | Refused: structure rule keeps `requested_edit`/`change_kind`; kind NEGATIVE pairs need `yes` both ways | `merged_vlm_equivalence.py:258-271` (`_signature`), `:519-528`; judge system text `:96-101` | `test_dropped_or_flipped_negation_is_not_equivalent` |
| N2 | Changed count ("three" -> "two", "a pair" -> "a"), number words in any script | Refused by the judge (`no`) and, when the candidate ledger's count differs structurally, by `structure_refusal` | the model is the only reader here (decision 576: no word lists in `src/`); tests use scripted judge replies for the model, and exact-count fixtures for structure | `test_changed_quantity_is_refused_on_judge_no` |
| N3 | Model answers `yes` to a flipped negation (a wrong yes) | Not catchable by code; must be a measured false-pass rate, reported, and the admission never counted as proof | evidence label only; the L40S measurement set carries negation and quantity cases | `test_scripted_wrong_yes_is_recorded_not_claimed_as_verified` (and a measurement item, not a unit test) |

#### 5. Unicode and spelling

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| U1 | Rewrite or original with zero-width/bidi controls, NUL, lone surrogates (cannot be UTF-8 encoded), `{{`/`}}`, homoglyph-folded names | `rewrite_text_unsafe` / `candidate_prompt_invalid`; `EquivalenceRequestError` -> `candidate_prompt_invalid`; nothing sent | `merged_vlm_edit.py:378-380`; `merged_vlm_equivalence.py:322-323, 397-403` | `test_unsafe_unicode_in_either_prompt_sends_nothing` |
| U2 | Missing diacritics, mixed scripts, slang (the judge prompt promises "wrong restoration of accents is no") | Judge output only; code never normalises meaning; any-language fixtures verbatim | `merged_vlm_equivalence.py:79-109` (system text is code-owned); no word list may be added (decision 576) | `test_non_english_original_is_sent_verbatim_to_the_judge` |
| U3 | Reply `reason` with controls or beyond `max_reason_characters` | `pair_reason` -> `equivalence_reply_invalid` | `merged_vlm_equivalence.py:475-482` | existing `test_edit_model_check.py` neighbour; add the cloud-reply variant |
| U4 | Reply bytes > `max_response_bytes` (Gemini 65536, Claude `max_output_tokens`) | `response_too_large`; excerpt redacted from sent texts | `merged_vlm_equivalence.py:414-433`; `merged_vlm_edit.py:597-617` | `test_oversized_cloud_check_reply_is_refused_with_a_redacted_excerpt` |

#### 6. Concurrency and lifecycle

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| C1 | `edit_check_timeout_seconds` (15.0 everywhere) vs two sequential cloud calls (Haiku, `max_output_tokens` 16384; Gemini call `timeout_seconds` 60) | One deadline for both calls; a call that cannot finish inside it ends `candidate_check_deadline`; the call it cut stays counted (`ambiguous`, `gemini_vlm_provider.py:581-584`) | `merged_vlm_edit.py:465, 480-481, 487-488`; cloud `deadline` argument must be the session deadline, not `loop.time()+escalation_timeout_seconds` (`merged_vlm_service.py:1136`) | `test_check_deadline_is_shared_by_both_cloud_calls` |
| C2 | Planning budget: `edit_stage_seconds` adds the check cap on top of `stage_seconds` (`config.py:11109-11118`), validated against `correction.service.planning_timeout_seconds` (`config.py:14265-14273`); generation validates only `stage_seconds` against `generation_pipeline.deadlines.planning_seconds` (`config.py:14259`) and the check lives in the enhancer's own `timeout_seconds` | Load refuses a profile whose plan + check budget exceeds the planning deadline; the 30 s edit and 40 s flow targets (decisions 344, 386, 461) are measured, not assumed: **`unmeasured`**, planned measurement: one L40S run with check on, p95 of `check_seconds` | `config.py:14257-14273`; add the generation side | `test_planning_budget_includes_the_cloud_check_cap` |
| C3 | Local `text_session` semaphore/queue (`merged_vlm_service.py:769-799`) taken by a cloud check: cloud checks queue behind local capacity or raise `PlannerBusyError` | A cloud check holds no local slot; concurrency is bounded by validated profile values (a cloud concurrency limit) and by the ledger | new cloud path; keep `text_session` for the local route | `test_cloud_check_does_not_take_the_local_slot` |
| C4 | Cancellation mid-check (job cancelled, planning deadline) | `CancelledError` propagates; the reserved row is settled `cancelled`/`ambiguous` by the provider's owned cleanup; no half-bound binding | `merged_vlm_edit.py:489-492`; `gemini_vlm_provider.py:601-607` | `test_cancelled_check_leaves_no_binding_and_a_settled_row` |
| C5 | Process crash after reserve, before dispatch; resumed run | Row counted; resumed id replaces the original (Claude `resumed_call_id`) and is not counted twice (Gemini `created=False`) | `claude_escalation.py:176-185`; `gemini_vlm_ledger.py:440-456` | `test_resumed_check_call_is_not_double_counted` |
| C6 | The check runs after the editor GPU lease or while another stage holds the VLM (8 GB local): not relevant to cloud; local checks keep today's lifecycle | Local check path unchanged; cloud check starts no server, loads no model | `merged_vlm_service.py:743-803` | covered by B8, C3 |

#### 7. Protocol and platform

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| P1 | A transport without `complete_text` (test doubles, `MergedTextTransport` protocol `merged_vlm_service.py:300-317`); a cloud route without a text-only entry | Refused at composition (`ValueError`), never at the first job | `merged_vlm_edit.py:277-283`, `merged_vlm_service.py:766-768` (extend to the route) | `test_composition_refuses_a_route_that_cannot_complete_text` |
| P2 | Gemini requests with `images=()` for text-only calls: `send_images`/`max_images_per_call` rules and `include_source_image` paths | Text-only request allowed; no image leaves the host in a check call | `gemini_merged_primary.py:156`; `claude_merged_escalation.py:110` | `test_check_calls_carry_no_image` |
| P3 | Gemini schema dialect: the equivalence schema (`const`, `enum`, `minItems`/`maxItems`) vs the provider's accepted schema subset; Claude structured output limits | Schema is validated by the provider's own request check before the ledger (`gemini_vlm_provider.py:518-523`); an unsupported schema is `request_invalid`, nothing counted | `merged_vlm_equivalence.py:339-370` | `test_equivalence_schema_passes_each_cloud_providers_request_checks` |
| P4 | Windows vs Linux: paths of the call ledger (`.tmp/...sqlite3`), sqlite locking (`busy_timeout_ms`), CRLF in YAML profiles | Platform-neutral; ledger path contained under the project root | existing ledger code; no new path logic | existing platform tests |
| P5 | `vlm_arm.py:120-128` reports `candidate_check` as role `profile_vlm` when not `structured_only`; under a cloud route it must name the cloud provider and model, else a Haiku-arm report counts a Haiku judge as local Qwen evidence (decision 412: never as Qwen 2B evidence) | Role table names the route's provider; `row_arm_label` (`vlm_arm.py:160-207`) must still classify rows whose attempts include check calls | `vlm_arm.py:112-134`, `:160-207` | `test_arm_table_names_the_cloud_provider_for_the_check_role` |

#### 8. Configuration audit

| ID | Bad input or state | Expected outcome | Guard | Test name |
|---|---|---|---|---|
| K1 | Every new limit (cloud check calls per job, per-check call cap, cloud concurrency, check deadline, repair 0/1) | Validated profile value; missing key refused; no source constant, no `Literal` of one value, no `le=` ceiling (decision 315, N088) | `config.py:11054-11058` pattern (`edit_check_timeout_seconds` is a required explicit key); `MergedVlmSettings.require_explicit_profile` `:11063-11079` | `test_missing_check_limit_is_refused` / `test_check_limit_override_changes_behaviour` (`test_config_key_effect`) |
| K2 | `edit_check_timeout_seconds` is documented "Read only under `structured_then_vlm`" (`config.py:11055-11057`); the Haiku overlay does not set it (inherits 15.0) | Cloud overlays set it explicitly (a value measured for the route, today `unmeasured`) | overlays | `test_overlay_declares_every_check_key` |
| K3 | The two refusal messages are the only guard today; deleting them removes the load-time fail-closed rule | Replace, never delete: new rules "cloud route + `structured_then_vlm` requires: provider in `attesting_providers`, job cap room, window ceiling room, check timeout within planning timeout, text-capable route" | `config.py:11602-11606`, `:12064-12068` | `test_cloud_route_with_check_refuses_each_missing_prerequisite` (one parametrised case per rule) |
| K4 | Literals kept in the changed path: `_CANDIDATE_MIN_BLOCKING_RUN_UNITS = 1`, `_CANDIDATE_MAX_UNCOVERED_FRACTION = 0.0` (`merged_vlm_edit.py:124-125`) | classify `safety-bound` (zero-tolerance reading); stage names/versions `protocol-bound`; template id `artifact-bound` | `merged_vlm_equivalence.py:44-49` | audit row, no test |
| K5 | Gemini caps are decision-665 values (5): the number must be a profile value (`max_calls_per_job`), never a source cap | `max_calls_per_job: 5` in the overlay; no `le=5` | `gemini_vlm_settings` validators | `test_gemini_job_cap_is_a_profile_value` |

### Class sweep (sibling paths checked)

| Class | Paths read | Result |
|---|---|---|
| Budget and authorization | `claude_merged_escalation.py:79-155`, `gemini_merged_primary.py:128-199`, `gemini_vlm_ledger.py:385-570`, `gemini_vlm_provider.py:447-607`, `claude_escalation.py:155-215`, `claude_settings.py:1095-1142`, `merged_vlm_service.py:805-1285` | gaps B1-B12, F2, F6 |
| Attestation | `merged_vlm_equivalence.py:414-543`, `config.py:11700-11780, 12110-12240` (attesting rules, read by grep), `correction_gate.py:1586-1601` | gaps A1-A5; A3/A6 already guarded in the equivalence module (pin by tests) |
| Identity and binding | `merged_vlm_edit.py:155-239, 343-514`, `correction_gate.py:885-930, 1583-1601` | gaps I1 (pin), I2 (F4), I6 |
| Negation, quantity | `merged_vlm_equivalence.py:79-109, 258-300, 498-543` | structural guards exist; model-only reading remains (N3 measured, not claimed) |
| Unicode, spelling | `merged_vlm_edit.py:378-380`, `merged_vlm_equivalence.py:322, 397-403, 475-482` | guarded; add cloud-reply variants |
| Concurrency, lifecycle | `merged_vlm_service.py:743-803, 1115-1285`, `merged_vlm_edit.py:441-514`, `config.py:11095-11118, 14257-14273` | gaps C1-C5 |
| Protocol, platform | `merged_vlm_service.py:300-424`, `requirement_runtime.py:455-489`, `vlm_arm.py:96-157`, `generation_pipeline_runtime.py:1700-1727`, `prompt_enhancement.py:1357-1459, 1617-1665, 1715-1925` | gaps P1-P5, F1, F3 |
| Configuration audit | `config.py:11027-11118, 11597-11623, 12048-12068, 14257-14273`, overlays, `git ls-files configs` | gaps K1-K5 |

Not read for lack of budget (stated, not assumed clean): Claude ledger internals (`claude_call_ledger.py:602-790`: reserve weight, arm window query), `gemini_vlm_settings` validators, `reader_judges`/model-text reading, the manifest loaders. The implementer reads them before writing B2, B6, B10.

### Fail-closed allowlist invariant (one sentence)

A rewrite reaches the editor only if the route that wrote the plan (and no other provider) judged it in calls that were each reserved in that route's own window before dispatch, under a provider listed in `verification.attesting_providers`, on the exact text and plan ledger that are then bound by digest, with every reply an exact closed-vocabulary `yes` in both directions on a full bijection; everything else (no room, unlisted provider, timeout, refusal, `unclear`, unverified model, forged pair, ledger mismatch, missing config) leaves the compiled instruction standing, makes no call to any other provider, and ends with a closed reason.

### Committed profiles and overlays that must change

All tracked files below declare `merged_vlm.candidate_check: structured_only` (verified with `git ls-files configs`). Under 672/673 each becomes `structured_then_vlm`; `edit_check_timeout_seconds: 15.0` is in every one except the two overlays (they inherit it; K2).

| Group | Paths (current value `structured_only`) |
|---|---|
| Base profiles | `configs/dev.yaml`, `configs/linux-h200.yaml` |
| Service/external examples | `configs/services/correction.example.yaml`, `configs/external-editor.example.yaml`, `configs/external-embeddings.example.yaml`, `configs/external-knowledge.example.yaml`, `configs/external-openai-images.example.yaml`, `configs/external-qwen.example.yaml`, `configs/external-sam3.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`, `configs/external-vllm-omni-flux2-klein-9b.example.yaml`, `configs/external-vllm-omni-flux2-klein.example.yaml` |
| Model/VLM examples | `configs/claude-vlm.example.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/vlm-llamacpp.example.yaml`, `configs/vlm-sglang.example.yaml`, `configs/vlm-vllm-served-model.example.yaml`, `configs/vlm-vllm.example.yaml` |
| R1 evaluation examples | `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/r1-white-mug-e2e.example.yaml` |
| R3 evaluation examples | `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/evaluation/r3-gen-8gb-correction.example.yaml` |
| Cloud-route overlays (line 34 and line 42) | `configs/overlays/claude-haiku-primary-arm.example.yaml` (value + comment lines 28-37 that say "no local VLM check call"; `max_calls_per_job: 3` at line 88; add `verification.attesting_providers` or document the withdrawal; `edit_check_timeout_seconds` absent), `configs/overlays/gemini-edit-vlm.example.yaml` (value at 42, header comment lines 15-17; `max_calls_per_job: 4` at 112, `stage_limits`, `max_window_calls: 100` at 130; decision-665 cap 5) |

Not committed (untracked `*.local.yaml` under `configs/` and `configs/evaluation/`, about 30 files seen by grep, all `structured_only`/`15.0`): out of the commit set; the PM updates the ones a paid run uses. Also check before editing: tracked overlays `claude-merged-escalation`, `claude-haiku-primary-verifier`, `claude-edit-attest`, `merged-concepts*` (grep found no `candidate_check` key in them, so they inherit the base value) and the test fixtures that parse profiles (`tests/unit/test_merged_vlm_config.py`, `test_claude_arm_config.py`, `test_edit_model_check.py`).

Docs to update with the change (section 9): `docs/` merged-VLM design page, the two overlay headers above, `tasks/REQUIREMENTS.md` R-261 note on judge identity, `implementation-notes.md`; both `CLAUDE.md` and `AGENTS.md` carry the rule "a profile enabling ... is refused at load" and the Haiku-arm/Gemini sentences, which stay byte-identical.

### Test sets named in the brief

`config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: not run (reading only). Expected to be touched: `config_profiles` (K3), `test_config_key_effect` (K1), `test_evidence_hash_scopes` (new `EditModelCheck` fields change the review-bundle hash scope, I6/A1), `digest_pins` (prompt/system-text digests stay unchanged unless the judge prompt changes), `test_json_depth` (cloud reply parse uses the same bounded reader), `changed_module_importers` (`vlm_arm`, `merged_vlm_*`, `prompt_enhancement`, `correction_gate`).

### Four labels

- **Current status:** pre-mortem catalogue complete from code reading; no edits outside this file; no scratch created, so nothing to remove.
- **What was already done:** read the edit/equivalence/generation/service/route/ledger/config paths above; found F1-F6.
- **What the next agent must do:** decide the 5 Step 0 unknowns with the PM; add the cloud text path and distinct call ids (F1, F2); fix F4 and F5; add the budget/attestation/binding tests B1-B12, A1-A7, I1-I6 first (attempt 1); replace (not delete) the two load refusals (K3); update the profile list; measure `check_seconds` on L40S.
- **What must not be repeated:** do not lift the two refusals alone (F1); do not reuse the merged call's id or role cap for check calls (F2); do not add a word list for negation or quantity (decision 576); do not rerun a Gemini pre-mortem.

## Implementation

### Step 0 (decision 336, R-261)

**Finish line for this turn.** This section records the unknowns, scope, budget arithmetic, sibling routes, configuration impact and attempt-1 checks. Only this task file is edited. Build is pending PM approval and resolution of the spend question.

#### Unknowns and failure modes

- F1–F3 can move a cloud-authored rewrite onto a local lease, book against the wrong job or window, or reuse the merged call's reservation. The accepted merged call must carry the route, immutable job context and original digest forward. Provider failures, refusal, lost admission, cancellation or budget exhaustion withdraw the rewrite with a closed reason.
- F4–F5 can bind a different ledger or count an unsent call. Check the original and ledger bindings before any send, hash the exact candidate text and replies, and reconcile dispatched check calls with durable reservations. A preflight can race with concurrent work. The transactional ledger remains authoritative at every send, including after resume.
- F6 can starve the verifier or undercount SDK attempt weights, role/stage/day limits, manifest demand or the priced reservation. Derive room from eligible calls, the actual configured flow and the ledger's existing scope. A refused rewrite leaves the compiled edit instruction or plain generation prompt available. Rewrite admission grants text use only, with no visual or count attestation.
- Profile composition can expose stale hash scopes and importers. The document lists 25 base/example profiles and two overlays, all 27 with explicit `structured_only` verified by reading those paths. The brief says 29 tracked profiles plus the overlays. Git is forbidden in this turn, so the tracked count remains unverified. Exact-path tests and a PM-confirmed allowlist are needed before the build.

#### Questions, ranked

1. **Spend and example scope (PM Q4, pending user review).** Approve the examples at five calls per job for the bounded edit flow and confirm how the decision-665 demo handles a Gemini SAM-concept call alongside a repaired plan. Proposed answer follows interim A. At a five-call ceiling, protect the configured verifier and any mandatory same-window work, and skip the rewrite check when the full required calls cannot fit. Confirm whether the separate Haiku verifier overlay may be edited if its generation schedule and cap need updating. Paid windows require their own current grants.
2. **Generation comparison mode (PM Q3, source discrepancy).** Four listed base/evaluation profiles declare `generation_pipeline.enhancement.ledger_check: additive`. The PM specifies span equality for the merged rewrite. Proposed answer is to apply `ledger_mismatch` to the merged branch explicitly and keep the configured strict/additive selection on the independent enhancer branch. Confirm that distinction when reviewing the plan. [Current branch and values](../src/image_correction/prompt_enhancement.py#L1886) · [dev profile](../configs/dev.yaml#L2263) · [H200 profile](../configs/linux-h200.yaml#L1830) · [generation](../configs/evaluation/r3-gen-8gb.example.yaml#L2246) · [correction](../configs/evaluation/r3-gen-8gb-correction.example.yaml#L2242)
3. **Exact YAML allowlist.** Identify the paths missing from the stated count, or confirm the 27 listed paths are the complete edit set. Proposed answer is to use the explicit list and test inheriting overlays before proposing any additional edit.

PM Q1, Q2 and Q5 guide the design. Give extraction and equivalence distinct purpose labels in call identity, backed by the author route's existing grant and shared caps. An unlisted provider spends zero check calls and withdraws the rewrite, including on the legacy Haiku overlay that inherits `[local]`. Changing that allowlist needs explicit profile authorization. Record the writer and judge identities and the same-model relationship, then apply `verification.independence_scope` before admitting the verdict. Retain the separate fail-closed load rules for enabling an unlisted visual escalation or reference verifier under decision 537.

#### Call budget (configured maxima, source inspection)

| Flow | Calls before any other eligible same-window work | Implication |
|---|---|---|
| Haiku edit | `1 plan + 1 repair + 2 check + 0/1 arm verifier = 4/5`, with `sdk_max_retries: 0` in the primary example | Interim example cap `3 → 5` covers one explicitly granted arm verifier. A planner-only edit needs four. The arm verifier requires the explicit `verification_primary` grant. [Primary example](../configs/overlays/claude-haiku-primary-arm.example.yaml#L49) · [existing plan validator](../src/image_correction/claude_settings.py#L1129) · [edit verifier](../src/image_correction/edit_arm_verifier.py#L71) |
| Haiku generation | `1 plan + 1 repair + 1 check + N configured arm verifications = 3 + N` | Four covers one verifier. The separate verifier example describes two candidates, raising that case to five before reference verification, concept or count work. Add the actual configured bounds for every eligible spender and apply `attempts_per_call` to the weighted caps where the ledger does. Validate manifest demand by mode and all applicable window grants. [Current minimum validator](../src/image_correction/config.py#L13360) · [verifier example](../configs/overlays/claude-haiku-primary-verifier.example.yaml#L25) · [weighted ledger](../src/image_correction/claude_call_ledger.py#L717) |
| Gemini edit | `1 plan + 0 configured repairs + 2 check + 1 verifier = 4`. A repair-enabled composition needs five. One Gemini SAM-concept call makes these totals five and six respectively. | Interim example cap `4 → 5`. Keep the decision-665 demo at five total Gemini calls. The disabled decision-526 template declares a separate 100-call window. Retain that template value, and validate the actual decision-665 grant and available room in its enabled composition. [Existing planner/verification validator](../src/image_correction/gemini_vlm_settings.py#L424) · [example job and window fields](../configs/overlays/gemini-edit-vlm.example.yaml#L109) · [SAM-concept field](../configs/overlays/gemini-edit-vlm.example.yaml#L159) · [decisions 665 and 673](DECISIONS_INDEX.md#L191) |

Haiku's granted totals remain 60 and 500 in their respective windows. Recompute demand as the sum of each registered job's bounded flow, including applicable shared stages, against its declared window. Use the ledger's own reservation accounting for job/day, role/stage, window and USD. The current parsers bind the manifest and the window; add a worst-case capacity check where the effective flow configuration is available. Runtime preflight is a read-only check for the full remaining check and applicable verifier room. Reject predictable shortfalls before extraction. If another job wins a reservation race, retain the actual first send and refuse the rewrite. [Haiku manifest](../src/image_correction/claude_arm_manifest.py#L118) · [Gemini manifest](../src/image_correction/gemini_vlm_manifest.py#L48) · [Gemini atomic reservation](../src/image_correction/gemini_vlm_ledger.py#L432)

#### Plan after approval

1. Complete the pinned-source research and confirm the YAML allowlist, effective verifier/stage schedule and compound profile budgets. Write the attempt-1 regression tests below through the production edit and generation entry points with owned provider doubles and isolated ledgers.
2. Add a bounded text path to the accepted author route. Keep the local session lifecycle and reuse the cloud controllers' existing metering, admission, identity checks and error mappings. Use separate extraction/equivalence purpose labels under the existing role/stage grant, the original escalation job ID, and the same trigger and decision window. Check capability at composition even when the nominal local transport is present. Disallow image attachments for check calls and preserve the Gemini task-local job binding. Count successful sends and failures marked `sent=True`; keep provider-ledger accounting for reservations, SDK attempts and ambiguous outcomes separate. Check calls do not receive a repair.
3. Bind admission to the exact pending original, ledger, candidate and accepted writer. Validate reply identity, source digests, full one-to-one pair coverage and exact bidirectional verdicts before issuing edit evidence. Keep fit/reference withdrawal ahead of budgeted checks. For generation, give the merged path an explicit extraction transport from its accepted author and reuse the existing candidate extraction and span-comparison machinery. Preserve bounded parsing, reference handling, exact text and the fallback prompt. Use stage-owned deadlines: edit check plus cleanup fits correction planning; generation merged planning fits its planning deadline and its later extraction fits the enhancement timeout and stage deadline. Include both stages in the end-to-end budget proof.
4. Replace the cloud loaders' candidate-mode bans with cross-validation of route capability and selection, policy, grants, weighted job/day/window/stage capacity, verifier room and timeouts. Allow a valid profile with an unlisted rewrite judge to load only where it has the explicit zero-spend withdrawal behavior described above. Update arm reporting to the actual check provider/model and validate the inheriting compositions. Flip the reconciled YAML allowlist, declare check timeouts explicitly in the two overlays, and apply only the approved example caps. Record literal classifications, configuration rows and affected docs for PM integration within the file limits.
5. Run one foreground targeted test invocation through `.tmp/cc672/run.ps1` using the canonical venv, root `test_slot.py`, `-n 2`, `-p no:cacheprovider`, in-worktree temp and verified import origin. Include the catalogue and `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins` and `changed_module_importers`. Run 3–10 focused mutants on scratch copies and report the actual kills. Run Ruff, Ruff format check, flake8 and mypy on the delta. Verify key equality before rebinding a changed literal-inventory source hash. Record exact commands, counts, refused/skipped cases and audit evidence, remove owned `.tmp/cc672`, and hand off uncommitted. Live quality, negation false-pass rate and p95 `check_seconds` stay unmeasured until an authorized L40S round.

#### Route and sibling disposition

| Path | Disposition |
|---|---|
| [Local merged path](../src/image_correction/merged_vlm_service.py#L743), [edit gate](../src/image_correction/correction_gate.py#L885), [edit binding validation](../src/image_correction/correction_gate.py#L1586) | Keep queue, deadline and local lease semantics. Check fit/reference ordering, exact text, original/ledger binding, pair coverage, identity and call counts through the gate. |
| [Haiku primary adapter](../src/image_correction/claude_merged_primary.py#L23), [primary admission](../src/image_correction/merged_vlm_service.py#L945) | Use the primary role, trigger, job and authorizing-decision window for both text purposes. Validate manifest admission before dispatch. Keep visual verifier and reference roles separately attributed in the same window when enabled. |
| [Claude merged escalation](../src/image_correction/claude_merged_escalation.py#L79), [route choice](../src/image_correction/merged_vlm_service.py#L875), [controller](../src/image_correction/claude_escalation.py#L198) | Cover both `per_request` and `failure_rate_window` accepted Claude replies with the same text capability and their existing escalation admission. If the merged plan actually came from local after the existing planning fallback, use local for its check. A failed Claude check ends on that route. |
| [Gemini merged primary](../src/image_correction/gemini_merged_primary.py#L110), [provider](../src/image_correction/gemini_vlm_provider.py#L496), [window grants](../src/image_correction/provider_windows.py#L98) | Keep checks in the edit planner grant with distinct call identities, the current task binding and shared metering. Cover stage/manifest/digest refusal, immutable call identity, text schema, image omission and same-window verifier/SAM contention. |
| [Merged composition](../src/image_correction/requirement_runtime.py#L455), [Claude route factory](../src/image_correction/requirement_runtime.py#L1202), [Gemini route factory](../src/image_correction/requirement_runtime.py#L1235), [arm report](../src/image_correction/vlm_arm.py#L96) | The inspected production constructor uses local, Claude primary or escalation, or Gemini edit primary. Route attribution follows the accepted response. Separate verifier and SAM roles contribute capacity where configured. |
| [Generation plan descriptor](../src/image_correction/merged_vlm_generation.py#L163), [enhancement entry](../src/image_correction/generation_pipeline_runtime.py#L1309), [enhancer routes](../src/image_correction/prompt_enhancement.py#L1383) | Cover merged local and Haiku-authored candidates, including escalation. Decision-555 Gemini enhancement and decision-547 Claude ledger recheck are independent enhancement paths. Pin their behavior and assert zero calls to them for a merged check on another route. Gemini's merged primary admits edit only. |

#### Configuration impact

This turn is a task-file plan. Before runtime edits, confirm this inventory and record any additional operational field found in research. Complete the row-by-row audit with tests before the build handoff.

| Operational area | Validated schema and profile source |
|---|---|
| Candidate mode, timeout, evidence and bounds | `MergedVlmSettings` in `config.py` owns `candidate_check`, `edit_check_timeout_seconds`, `reply_excerpt_bytes`, `max_reason_characters`, reference-leak limits, and local/escalation attempt and deadline budgets. Use the explicit profile list and the two cloud overlays. The inherited edit cap is 15.0 seconds. Its cloud fit is unmeasured. |
| Policy, author and judge identity | `RuntimeSettings` and `VerificationSettings` own `policy.allow_cloud`, `verification.attesting_providers`, `independence_scope` and verifier selection. Use `requirement_planner` and the declared `vlm` descriptor/connections for the local model family, variant, task, format, provider, endpoint and local resources. Use `ClaudeSettings` and `GeminiVlmSettings` for the actual cloud transport/model and role inference/output limits. Reuse configured identity, endpoint pins and credential handling. |
| Cloud grants, cost and paths | `ClaudeEscalationSettings`, `ClaudeEscalationBudget`, `ClaudePrimaryVlmArm`, `ClaudeLedgerSettings`, `GeminiVlmSettings`, `GeminiVlmWindow` and `GeminiVlmLedgerSettings` own roles/stages, repairs and SDK retry weights, job/day/key/window/stage and USD caps, model pricing/token reservations, ledger paths and pinned manifest paths/digests. The applicable base/example overlays supply them. The two check labels are protocol purposes. The call totals follow the number of protocol operations and active configured stages. |
| Concurrency, deadlines and lifecycle | `RuntimeSettings` and `MergedPlanningLimits` consume `requirement_planner` admission, queue and cleanup values. The local check reuses the existing slot and lease. Use validated cloud admission bounds without acquiring a local slot. Use the correction planning deadline and `GenerationPipelineSettings` planning/enhancement deadlines plus `vlm.enhancement` timeouts. Cancellation owns ledger settlement and resource release. If a required budget has no suitable setting, declare and validate it in every affected profile before use. |
| Unaffected config domains | Text-only checks introduce no image geometry, diffusion steps/guidance/strength/seed, GPU/device/dtype or worker/batch topology choice, model artifact, or cache/temp/output location. The existing managed-local lifecycle applies to local checks, and cloud checks have no local model lifetime. |

Audit K1–K5 after implementation. For each configurable value name both a non-default behavior test and a missing/invalid refusal test. Classify retained literals individually as configurable, protocol-bound, artifact-bound, safety-bound, test-only or defect. Record literal hash/inventory checks and new evidence fields under the proper scope.

#### Research required before code

- Verify installed Claude, Gemini and local OpenAI client request/reply shapes, schema dialects, identity, timeout, retry and close behavior against the pinned package source and current adapters. Check the actual SDK versions against `requirements-editor.txt` (Anthropic 1.12.1, Google GenAI 2.23.0) and `requirements.txt` (OpenAI 3.13.0). Exercise schema conversion offline with labelled doubles. Check text-only flows preserve pinned origins and reach adapter-level pre-dispatch validation.
- Inspect provider/ledger reservation, manifest binding, retry and cancellation interfaces end to end. Determine whether they expose preflight across all applicable weighted caps and worst-case pricing. Reuse their rules for an advisory check if a read-only operation is required. Inspect the old evidence decoder and hash inventory before adding fields. Check the actual stage owner and call bounds before finalizing timeout arithmetic.

#### Research evidence for Step 0

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which grant authorizes the cloud check? | [Decisions 672/673](DECISIONS_INDEX.md#L198), [Haiku arm](../docs/note/R3-haiku-primary-arm.md), [merged escalation](../docs/note/R3-merged-vlm-escalation.md), [Gemini provider](../docs/note/R3-gemini-vlm-provider.md) | Decision rows and repository note summaries | The check uses the author provider's existing window. The notes document identity and existing reservation rules. | documented |
| What must be carried to the check? | Current task worktree [merged service](../src/image_correction/merged_vlm_service.py#L674), [generation runtime](../src/image_correction/generation_pipeline_runtime.py#L1309), [enhancement candidate extraction](../src/image_correction/prompt_enhancement.py#L2019) | Raw source | Accepted author identity already exists. Edit reads the nominal local session and generation delegates through the independent enhancer path. | source-verified |
| What caps and deadlines apply? | Current task worktree [Claude ledger](../src/image_correction/claude_call_ledger.py#L717), [Gemini ledger](../src/image_correction/gemini_vlm_ledger.py#L432), [generation deadline validator](../src/image_correction/config.py#L14127) and the example values linked above | Raw source and YAML | Both ledgers enforce cumulative limits transactionally. Claude has weighted attempt caps. Generation planning and enhancement own separate deadlines. | source-verified |
| Which external API shapes are established for the new path? | [Pinned provider requirements](../requirements-editor.txt), [local client requirement](../requirements.txt), [Gemini SDK call site](../src/image_correction/gemini_vlm_provider.py#L518) and [Claude SDK call site](../src/image_correction/claude_client.py#L906) | Raw pins and adapter call-site inspection | Pins and wrapper paths identified. Installed SDK schema and text-only request behavior still require pre-build verification. | source-verified |

#### Attempt-1 tracked checks

Use the catalogue guard locations above as the source map. Tests below may be parametrized across routes and failure variants. Property-test exact verdict and pair allowlists, parser bounds and digest-binding invariants. Use synchronized concurrency fixtures and compare sent events, durable rows and evidence counts independently.

| IDs | Tests and coverage |
|---|---|
| B1–B4 | B1 `test_cloud_check_sends_only_after_reservation`; B2 `test_check_calls_book_only_in_the_routes_own_window_and_role` (distinct IDs, shared grant); B3 `test_check_uses_the_jobs_escalation_id_and_shares_its_caps`; B4 `test_gemini_check_requires_the_admitted_job_binding` (same task, wrong digest/mode and missing binding). |
| B5–B8 | B5 `test_check_not_started_without_room_for_both_calls_and_the_verifier` (include mandatory same-window work); B6 `test_concurrent_checks_never_exceed_the_window_ceiling`; B7 `test_check_provider_equals_the_merged_route_provider`; B8 `test_cloud_check_failure_never_falls_back_to_local_or_other_cloud` (planning fallback remains separately covered). |
| B9–B12 | B9 `test_check_refused_when_step_has_no_cloud_permission`; B10 `test_window_ceiling_holds_the_manifest_with_the_check_calls` (mixed modes, weighted job caps); B11 `test_check_replies_are_not_repaired` (plan repair still counts); B12 `test_check_refused_when_usd_guard_is_exhausted`. |
| A1–A4 | A1 `test_same_model_check_is_labelled_and_follows_independence_scope`; A2 `test_unlisted_check_provider_makes_no_call_and_withdraws`; A3 `test_only_exact_yes_in_both_directions_admits`; A4 `test_unverified_response_identity_refuses_the_check`, with empty, blocked, truncated and timeout responses. |
| A5–A7 | A5 `test_forged_pairs_cannot_reach_a_bundle`; A6 `test_prompt_injection_text_cannot_force_yes`; A7 `test_check_admission_never_marks_an_edit_attested` (including count/concept rows). |
| I1–I6 | I1 `test_judged_text_equals_binding_text_equals_editor_text`; I2 `test_check_rewrite_refuses_a_ledger_other_than_the_pending_one`; I3 `test_pending_original_digest_must_match_the_ledger_source`; I4 `test_no_check_call_for_a_withdrawn_rewrite`; I5 `test_structure_difference_costs_only_the_extraction_call`; I6 `test_model_check_names_the_route_that_judged`. |
| N1–N3 | N1 `test_dropped_or_flipped_negation_is_not_equivalent`; N2 `test_changed_quantity_is_refused_on_judge_no`; N3 `test_scripted_wrong_yes_is_recorded_not_claimed_as_verified`. User-judged L40S false-pass rate remains a separate measurement. |
| U1–U4 | U1 `test_unsafe_unicode_in_either_prompt_sends_nothing`; U2 `test_non_english_original_is_sent_verbatim_to_the_judge`; U3 extend the reason-bound tests in `test_edit_model_check.py` with cloud responses; U4 `test_oversized_cloud_check_reply_is_refused_with_a_redacted_excerpt`. |
| C1–C3 | C1 `test_check_deadline_is_shared_by_both_cloud_calls`; C2 `test_planning_budget_includes_the_cloud_check_cap` plus the generation enhancement-stage boundary; C3 `test_cloud_check_does_not_take_the_local_slot` with overlapping cloud requests and bounded admission. |
| C4–C6 | C4 `test_cancelled_check_leaves_no_binding_and_a_settled_row`; C5 `test_resumed_check_call_is_not_double_counted` (provider-specific existing resume semantics); C6 cover lease and zero-local-load behavior in B8/C3 and the local lifecycle regression. |
| P1–P5 | P1 `test_composition_refuses_a_route_that_cannot_complete_text`; P2 `test_check_calls_carry_no_image`; P3 `test_equivalence_schema_passes_each_cloud_providers_request_checks`; P4 include existing platform/containment tests for the touched ledger paths; P5 `test_arm_table_names_the_cloud_provider_for_the_check_role` and row attribution with check attempts. |
| K1–K5 | K1 `test_missing_check_limit_is_refused` and `test_check_limit_override_changes_behaviour`; K2 `test_overlay_declares_every_check_key`; K3 `test_cloud_route_with_check_refuses_each_missing_prerequisite` plus A2 for the intentional zero-spend disposition; K4 literal-inventory, digest-pins and evidence-scope checks; K5 `test_gemini_job_cap_is_a_profile_value`. |
| F3, F5 and siblings | Trace generation's one extraction through the accepted author across local and Claude primary/escalation, retain the structured zero-call branch and assert `ledger_mismatch` for changed spans. Exercise a pre-send refusal, a sent failure, a timed-out reservation and plan repair to reconcile evidence counters. Pin the independent Gemini enhancer and Claude recheck. |

**Checks for this turn.** Source and YAML inspection, plus local recall (`structured_then_vlm` search). Runtime tests, mutants, static checks, provider calls, GPU runs and live measurements are `not_run` at the Step 0 stop. The configuration audit is due with the runtime delta and test evidence. The host hook refused removal of the task-owned recall scratch database at `.tmp/cc672-step0-recall.sqlite`.

## Steps

1. PM approved the 27 YAML paths, span equality for merged generation, and five-call example job caps. The existing grants and independence policy remain the authority for dispatch.
   Read the installed SDK surfaces in the canonical venv and traced their project wrappers before editing runtime code.
2. Added regression assertions for pending digests, exact verdicts and pairing, distinct Claude check IDs and budget refusal, and cloud profile loading and reporting.
   Existing local gate, lifecycle, schema and parser cases remain in the targeted test selection.
3. Routed edit and generation text checks through the accepted merged author, with a separate cloud admission queue and native ledger reservation. Checks validate exact candidate and ledger binding before dispatch.
   Added budget previews and compound profile validation. Decision 537 governs eligibility, and strict span equality applies to merged generation while the independent enhancer retains its configured method.
4. Prepared the 27 profile flips and explicit cloud timeouts. The primary example caps move from three to five for Haiku and four to five for Gemini.
   The separate Haiku verifier example requires five instead of four for one plan, one repair, one generation extraction and two default verifications. All window grants retain their declared limits.

### Build research evidence

| Question | Source and version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How does Claude send text and enforce a deadline? | Installed Anthropic 1.12.1, `resources/messages/messages.py:1603`, `_base_client.py:1791,1880` | Raw | Async Messages accepts text blocks, structured `output_config`, and a request timeout, and returns a Message. The client reads the retry count per request and has async close. Reuse the Claude stage wrapper and controller. | source-verified |
| How does Gemini send text and retire the client? | Installed Google GenAI 2.23.0, `models.py:8289`, `types.py:6446,6563`, `_api_client.py:573,2504` | Raw | Async generate-content takes model, contents and config including JSON Schema. The existing adapter sets one SDK attempt, checks reply identity and closes the async client. Reuse its request validation and dispatch. | source-verified |
| What is the local text completion boundary? | Installed OpenAI 3.13.0, `resources/chat/completions/completions.py:1875`; [merged transport](../src/image_correction/merged_vlm_service.py#L320) | Raw | The async client supports text in the existing chat completion path. The local merged transport already owns lease cleanup and routes text through the project's bounded completion client. | source-verified |
| Which read-only guards can preview the full cloud check? | [Claude ledger](../src/image_correction/claude_call_ledger.py#L1124), [Gemini ledger](../src/image_correction/gemini_vlm_ledger.py#L635), [Gemini provider](../src/image_correction/gemini_vlm_provider.py#L481) | Raw | Existing previews cover price, API errors and day limits. Claude also needs arm and per-job room, Gemini needs per-job room and the verifier's stage capacity. Each dispatch still uses the provider's transactional admission. | source-verified |

### Configuration audit

The 25-entry follow-up passed, and the independent source inventory matched all 96 source keys and scanned hashes. The table names the applicable unit and mock-contract evidence for each row. The prior 27-profile exact-path audit supplies profile evidence. The two Git-backed sweep nodes and the dedicated probes identified below and in the resume catalogue were `not_run` in this turn.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Rewrite mode | `merged_vlm.candidate_check` | Required closed vocabulary. Actual selected transport must support text and applicable capacity checks. | The 27 named YAML paths | Follow-up passed the transport-composition and generation-wiring files, including `test_the_check_is_composed_only_over_a_transport_that_can_complete_text` and `test_the_generation_step_follows_the_profile_mode_and_candidate_check`. | configurable |
| Edit deadline and reply bounds | `merged_vlm.edit_check_timeout_seconds`, `max_reason_characters`, `reply_excerpt_bytes`, planner response limits and cleanup reserve | Existing finite deadlines and bounded parser apply across both calls. The deadline fits correction planning with cleanup. | Both cloud examples explicitly declare 15.0 seconds. | Follow-up passed the deadline variants and closed refusal checks in `test_edit_model_check.py`. Live latency and a dedicated two-call cloud deadline case were `not_run`. | configurable |
| Generation check deadline and comparison | `vlm.enhancement.timeout_seconds`, `generation_pipeline.deadlines.enhancement_seconds`, `generation_pipeline.enhancement.ledger_check` | The accepted author extracts within the enhancement deadline. The merged path compares spans. The independent enhancer uses its configured method. | `configs/dev.yaml` and `configs/linux-h200.yaml` | Follow-up passed `test_merged_generation_checks_on_the_cloud_author_once_and_compares_spans`, `test_the_merged_check_extracts_once_and_refuses_added_requirements`, and deadline validation in `test_merged_vlm_config.py`. The span mutant was killed. An owned delayed cloud enhancement response was `not_run`. | configurable for deadlines and independent comparison, protocol-bound for merged comparison |
| Route identity, permissions and attestation | `policy.allow_cloud`, `verification.attesting_providers`, `verification.independence_scope`, configured provider/model descriptors | An accepted author and registered job carry the grant. Policy refusal spends zero check calls. Accepted evidence identifies both roles and their same-model relationship. | Gemini edit example lists Gemini. The Haiku primary example inherits the base list. | Follow-up passed `test_gemini_policy_controls_check_dispatch_and_labels_same_model`, `test_gemini_check_session_refuses_wrong_mode_digest_or_permission`, and invalid profile values in `test_gemini_edit_profiles.py`. Both policy mutants were killed. | configurable |
| Claude job/day/window and SDK/repair budgets | `claude.escalation.budget`, `claude.escalation.primary_vlm_arm`, `claude.sdk_max_retries` | Logical calls against window, weighted job/day/key limits, and applicable verifier room. Preview checks USD and API-error capacity. Dispatch uses the existing controller. | Primary example job cap 3 → 5, verifier example 4 → 5 | Follow-up passed the selected Claude arm and escalation files, including `test_primary_arm_job_cap_includes_the_two_edit_check_calls` and `test_budget_refusal_of_text_call_never_dispatches`. | configurable |
| Gemini job/day/window/stage and USD budgets | `gemini_vlm.max_calls_per_job`, `max_calls_per_day`, `max_calls_per_key_per_day`, `stage_limits`, `window`, `usd`, `edit_planner.repair_attempts`, `count_verification.sam.concept_max_calls_per_job`, `count_verification.gemini.max_calls_per_job` | Forecast sums the registered jobs before ledger composition. Same-window preview prices outstanding follow-up allowances using scalar counts. The per-call ledger reservation remains authoritative under contention. | Gemini example job cap 4 → 5. The disabled 526 window stays at 100, and decision 665 stays at five for its demo grant. | Follow-up passed `test_the_window_ceiling_holds_the_manifest_with_the_check_calls`, `test_gemini_compound_preview_keeps_verifier_and_sam_room`, `test_concurrent_gemini_checks_cannot_overspend_after_both_previews`, and the ledger tests. Both budget mutants were killed. Dedicated compound COUNT and USD previews were `not_run`. | configurable |
| Cloud text input and cost bounds | `verification.max_prompt_bytes` for Gemini checked text and schema, Claude's configured capability snapshot and output cap | Preview prices an upper bound. The request validator applies the text-only per-call limit before reservation. | Gemini edit example uses its existing 294912-byte setting. | Follow-up passed `test_gemini_text_bound_override_refuses_before_reservation`, `test_the_inline_request_size_counts_text_schema_and_base64_images`, and the selected Claude adapter schema and budget tests. The input-bound mutant was killed. | configurable for declared bounds, artifact-bound for capability snapshot |
| Admission and lifecycle | `requirement_planner.max_concurrent_requests`, `max_queue_depth`, `cleanup_timeout_seconds` | Each cloud check acquires a bounded cloud slot and releases it on exit. A local session holds its existing lease. | Existing planner settings in base profiles and examples | Follow-up passed `test_gemini_cloud_check_overlap_cancellation_and_slot_reuse` and `test_edit_check_combined_deadline_and_cancellation_releases_lease`. The full-queue refusal regression is catalogued as `test_a_full_queue_is_a_closed_busy_refusal_not_a_failure`. | configurable |
| Evidence and request literals | Existing stage, version, digest and outcome vocabularies | Two edit calls and one generation call are protocol cardinalities. No model role repair for check replies. Pair bijection and exact lower-case verdicts are closed. Existing zero-coverage candidate limits are integrity guards. | No deployment setting is inferred from these literals. | Follow-up passed the equivalence, evidence-hash scope, digest pin and literal-table files. The independent scanner reported `keys: 96; added: 0; removed: 0` and printed no hash deltas. | protocol-bound for stage names, call counts and outcome labels; artifact-bound for template digest; safety-bound for zero-coverage rule; test-only for fixtures |

### Build class sweep

| Catalogue | Source disposition |
|---|---|
| B1–B12 | The accepted grant opens a text session. Claude preserves the original trigger and role. Gemini uses the same window and edit-planner stage, with distinct purpose IDs. The ledgers preview shared room and independently reserve every dispatch. Both planner windows forecast manifest demand. |
| A1–A7, I1–I6 | `merged_vlm_edit.py:451` checks candidate, original, ledger and job binding before sending. The same provider/model writes and judges, subject to the attesting list and independence policy. Evidence carries call identity digests when available. Existing verdict/pair checks and correction bundle integrity remain the final text-admission checks. |
| N1–N3, U1–U4 | `merged_vlm_edit.py:451` rejects unsafe input before dispatch and the equivalence contract still validates both verdicts, bounded reasons and structure. Negation, quantity and multilingual semantic accuracy remain live measurements. The cloud path can refuse oversized or malformed provider replies before the local redacted-excerpt code runs. |
| C1–C6, P1–P5 | `merged_vlm_service.py:866` owns deadline, bounded separate cloud admission, slot cleanup and shared request identity. Local calls use the existing local text session. `vlm_arm.py:96` now names the primary check provider. `merged_vlm_generation.py:168` and `prompt_enhancement.py:1905` carry merged generation through its author and strict comparison. Independent Gemini enhancement and Claude ledger recheck remain independent roles. |
| K1–K5 | `config.py:11560,13392` retains cloud-exclusive composition and adds compound budget requirements. The approved examples declare the check setting and timeouts. The source inventory scan showed 0 added and 0 removed keys for the changed modules, with two source hashes requiring updates. Its source-only scan omits an existing script-owned row by design. |

## Completion report

- This verification turn changed only this task report. Both scripts ran in order and in the foreground through the configured limiter and canonical venv. Each confirmed the worktree import origin and exited 0.
- Static inventory command `& .tmp/cc672/run.ps1 -Mode inventory` printed `keys: 96; added: 0; removed: 0`, with no hash-delta lines.
- Unit and mock-contract command `& .tmp/cc672/run.ps1 -Mode targeted` selected 25 entries and printed `1238 passed, 1 warning in 1286.98s (0:21:26)` with exit code 0, 0 failed and 0 skipped. The warning was Starlette's deprecated anyio `BlockingPortal` alias. The two Git-backed nodes were excluded as specified.
- The same command ran six scratch mutants through the limiter. Each printed `1 failed, 1 passed` and the expected named node. The runner printed `6 expected failures, 0 unproven: []`. The table below records each inspected failure.

| Mutant | Killing assertion and observed result |
|---|---|
| `provider-policy` | `tests/unit/test_cloud_candidate_check.py:174` in `test_gemini_policy_controls_check_dispatch_and_labels_same_model[A2]` expected `("candidate_check_provider_unlisted", 0)` from `(result.evidence.reason, result.evidence.check_calls)`. Observed `("requirement_equivalence_judged", 2)`. |
| `independence-policy` | `tests/unit/test_cloud_candidate_check.py:174` in `test_gemini_policy_controls_check_dispatch_and_labels_same_model[A1-model]` expected `("candidate_check_same_model", 0)` from the same evidence pair. Observed `("requirement_equivalence_judged", 2)`. |
| `compound-job-cap` | `tests/unit/test_cloud_candidate_check.py:213` in `test_gemini_compound_preview_keeps_verifier_and_sam_room[job-short]` expected `("candidate_check_budget_exhausted", 0)`. Observed `("requirement_equivalence_judged", 2)`. |
| `text-input-bound` | `tests/unit/test_cloud_candidate_check.py:257` in `test_gemini_text_bound_override_refuses_before_reservation` expected `pytest.raises(MergedEscalationError)` at the 150-byte override. Observed `DID NOT RAISE MergedEscalationError`. |
| `merged-span-comparison` | `tests/unit/test_merged_vlm_prompt_enhancer.py:204` in `test_the_merged_check_extracts_once_and_refuses_added_requirements` expected `result.enhanced_prompt is None`. Observed `a red fox, twilight, a silver collar`. |
| `manifest-window-demand` | `tests/unit/test_gemini_edit_profiles.py:430` in `test_the_window_ceiling_holds_the_manifest_with_the_check_calls[two-edits]` expected `pytest.raises(ConfigurationError, match=rf"manifest needs {required} calls")` with `required=8`. Observed `DID NOT RAISE ConfigurationError`. |

- Scoped mypy, Ruff, format and flake8 were `not_run` this turn because no Python files changed. The inherited check in Resume verification records Ruff `All checks passed!`, Ruff formatter `27 files already formatted`, and `ruff=0 format=0 flake8=0`.
- Linux, GPU, provider, live quality and live latency checks were `not_run` in this Windows offline verification. No Git command was issued in this turn.
- After both commands exited, cleanup of `.tmp/cc672` and `.tmp/cc672-step0-recall.sqlite` was attempted. PreToolUse refused the PowerShell input with `tool input refused by host policy` before execution. Removal and reclaimed bytes are unverified.

## Worker completion

- [x] Changes: Implemented route-owned rewrite checking, call budget previews, two-way edit evidence and strict merged-generation extraction. Updated the 27 named YAML paths and the separately authorized Haiku verifier cap.
- [x] Checks: Recorded source and SDK inspection, the configuration audit, route coverage, static output and the foreground test selection.
- [x] Cleanup: The PM removed the Step 0 recall database. The targeted and scoped mypy sessions exited after interruption. `& '.tmp/cc672/cleanup.ps1'` removed and verified absence of the build scratch directory, reclaiming 283,494,920 bytes (0.283 GB).
- [x] Remaining: Verify the corrected delta with the targeted selection and scoped mypy. Finish the missing cloud catalogue tests and Gemini manifest-wide forecasting, then run the focused mutants. The build is incomplete and uncommitted.

## Resume verification

1. Ran `& '.tmp/cc672/run.ps1' -Mode baseline` through the root limiter and the canonical CPython 3.12.10 interpreter. The reconstructed selection had 23 entries. Pytest reported **1,237 passed, 7 failed, 0 skipped**, one Starlette warning, and 1,953.92 seconds.
   Corrected seven failures in five classes. Gemini old-cap fixtures now test the approved boundary or explicitly select `structured_only`. A local unexpected transport exception again records one attempted check. The merged generation expectation now tests span mismatch. Removed the redundant independence-scope consumer mapping. The Claude repair test now uses a 5-second fixture deadline for its two durable calls.
2. `& '.tmp/cc672/run.ps1' -Mode mypy` identified a nullable Gemini arm-report model. After fixing it and typing the compound stage weights, the final scoped invocation returned `Success: no issues found in 18 source files` with the unused `surya.*` override note.
   `& '.tmp/cc672/run.ps1' -Mode lint` returned `All checks passed!`, `27 files already formatted`, and `ruff=0 format=0 flake8=0`.
3. Load forecasts the pinned Gemini window before composing the ledger. It counts one plan with any configured repair, outstanding shared follow-up allowances and the two-check option when policy and per-job headroom allow it. A first-attempt plan can use the check even when a repaired plan must leave room for mandatory work.
   The forecast reserves at least one slot for other registered modes and uses the shared cap for a mode with additional stage spend absent request details. Shared verifier/SAM/COUNT allowances feed the live preview from the same settings. Pricing scales by allowance count without allocating a sequence proportional to a profile value.

### Resume catalogue sweep

| Catalogue IDs | Test or remaining evidence |
|---|---|
| B1, B2, B3, B7, B8, B11 | `test_gemini_policy_controls_check_dispatch_and_labels_same_model` checks dispatch-started ledger rows, stage, identity, distinct calls and no local fallback. Claude role/id and refusal tests are in `test_claude_merged_escalation.py`. |
| B4, B9 | `test_gemini_check_session_refuses_wrong_mode_digest_or_permission` plus task isolation in `test_gemini_job_binding_isolation.py`. |
| B5, B6, B10 | `test_gemini_compound_preview_keeps_verifier_and_sam_room`, `test_concurrent_gemini_checks_cannot_overspend_after_both_previews`, and `test_the_window_ceiling_holds_the_manifest_with_the_check_calls`. |
| B12 | `test_a_usd_credit_below_one_worst_case_call_refuses_before_a_client_call` covers a reservation. A priced compound-check-only refusal is `not_run`, existing fixtures exercise single-call cost. |
| A1, A2, A4 | `test_gemini_policy_controls_check_dispatch_and_labels_same_model` covers override/refusal and foreign identity. Dedicated malformed/blocked Gemini check responses are `not_run`, the provider tests cover them at its shared request seam. |
| A3, A5, A6, A7 | `test_only_exact_yes_in_both_directions_admits`, `test_review_record_requires_unique_candidates`, `test_prompt_injection_in_user_prompt_fails_at_step_b`, `test_the_audit_and_the_label_read_only_the_plan_ledger_with_or_without_the_check`. |
| I1, I2, I3, I4, I5, I6 | Gemini binding and identity in the policy test. `test_check_refuses_a_changed_pending_digest_before_sending`, `test_a_rewrite_that_does_not_fit_a_guarded_route_is_withdrawn_before_the_check`, and `test_a_candidate_with_more_or_fewer_requirements_is_refused_before_the_judge` cover remaining boundaries. |
| N1, N2, N3 | `test_property_negation_and_count_mismatch_refused` and `test_what_code_alone_cannot_catch_is_an_obeying_judge_on_a_same_structure_change`. Real false-pass rates are `not_run` under the no-provider/no-GPU limit. |
| U1, U2, U3, U4 | `test_an_unsafe_character_in_either_prompt_refuses_the_request`, `test_diacritic_restoration_semantics_verified`, and local edit/parser reason and body tests. Cloud-specific reason/body variants are `not_run`; no dedicated fixtures added. |
| C1, C2 | `test_edit_check_combined_deadline_and_cancellation_releases_lease`, `test_a_runtime_profile_refuses_a_stage_budget_over_the_planning_deadlines`, and `test_the_sdk_deadline_ends_a_hung_call_as_a_timeout_counted_at_its_worst_case`. Dedicated two-call cloud deadline and generation enhancement cutoff are `not_run`. |
| C3, C4, C5, C6 | `test_gemini_cloud_check_overlap_cancellation_and_slot_reuse` and `test_a_repeated_call_id_is_never_sent_twice_or_counted_twice`. |
| P1, P2, P3, P4, P5 | `test_the_check_is_composed_only_over_a_transport_that_can_complete_text`, the Gemini wire case, `test_the_merged_schema_is_projected_offline_without_the_bounds_the_wire_cannot_carry`, `test_a_ledger_pinned_to_another_path_boundary_or_schema_is_not_reopened`, and `test_the_role_table_names_every_vlm_role_of_the_profile`. Linux is `not_run` on the Windows worker. |
| K1, K2, K3, K4, K5 | `test_a_missing_key_is_refused`, text bound and profile cap cases, prior exact-path 27-profile audit, literal/digest/evidence-scope gates, and both provider-specific compound-profile budget tests. The Git-backed profile sweep is `not_run` on the follow-up under the Git constraint. |
| F3, F5 | `test_merged_generation_checks_on_the_cloud_author_once_and_compares_spans`, `test_the_merged_check_extracts_once_and_refuses_added_requirements`, the repaired Claude test, the unexpected local exception case, and the Gemini race. |

The baseline selection included two read-only `git ls-files`-backed assertions. The follow-up runner excludes them and selects the affected configuration-consumer assertion after the broad baseline coverage. The task-file write limit leaves the design and prompt documentation updates for PM integration. No provider or GPU call was made.

Literal rebinding used the prior scanner key set and inspection of the resume delta. The two hash-bound files changed imports and methods, with no changed literal-table declaration. `Get-FileHash -Algorithm SHA256` and a byte check measured LF bytes for both files. Rebound 28 `config.py` rows to `300eb0d422f14cc5cc49b6365a7eb3abf46c6537cf34bbba52be835ef22a9cde` and two `merged_vlm_service.py` rows to `8dc7085c66c905120c97d79ef59a62e202c87864d9f6a9512816289051bcaf1b`. The independent scanner and the follow-up literal gate passed in the verification turn. See Completion report for the measured results.

## Handoff

- **Current status** — REVIEWING, uncommitted. Foreground verification passed. Host policy blocked scratch cleanup.
- **What was already done** — Independent inventory matched 96 keys with zero added, removed or hash-delta lines. The 25-entry targeted run finished with 1,238 passed, 0 failed, 0 skipped and one warning. Both commands exited 0. Six mutant kills were confirmed at their expected assertions. See the Configuration audit and Completion report for evidence and unrun cases.
- **What the next agent must do** — PM to arrange authorized cleanup of the two owned scratch paths and review the build for integration, including the deferred design and prompt documentation.
- **What must not be repeated** — Reuse the baseline, static and follow-up results on these bytes. Keep limiter-backed commands in the foreground until exit. Git-backed sweeps and live runs remain outside this verification scope.

## Fix round (Sonnet F-A, F-B)

### Configuration impact

R-261, approved plan delta. The invariant is to admit a rewrite check only when its projected calls and enabled downstream Claude work fit every applicable budget. The shared projection feeds the load validator, pinned manifest forecast and runtime preview. Existing dev, generation and Haiku overlays already declare the affected values. This changes call headroom only. Model identity, endpoints, paths, hardware, workers, geometry, model parameters, deadlines and lifecycle require no configuration changes.

### Research required before code

Trace the charge and maximum demand of each producer using the repository contracts and implementation. This fix uses no new vendor API.

### Research evidence

| Question | Source on the reviewed build | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which budgets does a call debit? | `claude_escalation.py:207-214`, `claude_settings.py:139-171`, `claude_call_ledger.py:1172-1207` | raw | The primary trigger debits the arm window. Every escalation call shares paid attempts per job/day and USD. The plain count role has its own trigger and shares the latter budgets only. | source-verified |
| Verification demand | `config.py:13459-13468`, `generation_pipeline.py:4293-4311` | raw | One edit verification when granted, or generation `n.default` at load/forecast and the actual candidate count at preview, plus enabled count-reseed candidates within the candidate-index limit. | source-verified |
| Reference and concept demand | `config.py:8859-8864,11720-11765`, `generation_reference_verification.py:920-924,968-1008` | raw | Generation retrieval in auto mode reserves the Claude reference and route-A configured job caps. Uncapped references still have a finite roster and refill bound. Uncapped route A still has a finite keyword bound. | source-verified |
| Count and sibling arm roles | `config.py:7818-7827,7967-8028,11926-11998,13314-13357`, `claude_count_route.py:305-332`, `count_source_counter.py:981-982` | raw | Runtime count uses the configured paid-attempt cap under attest. SAM's Claude concept cap charges the arm. A Claude model-memory confirmer uses its share of the configured cell cap, bounded by configured keyword and candidate counts. Off roles contribute zero. | source-verified |

### Steps

- Trace Claude booking labels and distinguish physical arm-window calls from shared paid attempts. Preserve explicit null semantics and avoid allocating per configured call in the preview.
- Reuse one projection across admission, manifest and validation. Add one-short and exact-fit regressions with labelled doubles, then run the focused checks and two mutants.
- Source sweep found that generation concept selection and reference verification can book before enhancement (`generation_pipeline.py:3659,3722,4501-4550,4633`). At preview, subtract those calls already charged to the same job from each role's projected demand. Load and manifest still use full demand.

### Class sweep

| Surface | Finding |
|---|---|
| Check admission | `merged_vlm_service.py:873,924` dispatches both cloud routes. Edit enters from `correction_gate.py:908` through `merged_vlm_edit.py:522`. Generation enters from `generation_pipeline_runtime.py:1338` through `merged_vlm_generation.py:186` and passes requested candidate count. |
| Claude preview | `claude_merged_escalation.py:93-119` is the sole caller of `claude_call_ledger.py:1176`. The fallback retains its zero-follow-up projection. Both routes still use transactional admission on each send. |
| Claude load and manifest | `config.py:12151-12177` and `requirement_runtime.py:1228-1255` use the same projection as the preview. `config.py:13550` still checks the separate minimum generation-verifier prerequisite. |
| Gemini sibling | `config.py:11647-11708,15554`, `requirement_runtime.py:1292`, `gemini_merged_primary.py:142-146`, `gemini_vlm_provider.py:496-538` and `gemini_vlm_ledger.py:635-755` retain their existing stage and manifest projection. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Preview and startup headroom | `ClaudeEscalationBudget.max_calls_per_job/max_calls_per_day/max_calls_per_key_per_day`, `ClaudePrimaryVlmArm.max_window_calls/repair_attempts`, `ClaudeSettings.sdk_max_retries` | CallLimit fields and compound job, day, arm and manifest comparisons. Ledger prices against existing USD settings. | Primary Haiku arm overlay | `test_primary_arm_job_cap_includes_the_two_edit_check_calls`, `test_primary_arm_load_budget_includes_enabled_followup`, `test_claude_primary_check_leaves_room_for_followups` and `test_primary_arm_manifest_includes_reference_followups`. | configurable |
| Arm verifier | `verification.provider_id`, `claude.escalation.primary_vlm_arm.granted_roles`, `generation_pipeline.n.default` | Existing provider/grant validators. One edit verdict per edit and one verdict per initial generation candidate. Preview uses the request's candidate count where present. | Primary arm and primary verifier overlays | Edit-verifier short/exact controls in `test_claude_primary_check_leaves_room_for_followups`. Generation fixture with actual candidate count is outside the focused run. | configurable; protocol-bound for one verdict per candidate |
| Reseed verification | `generation_pipeline.count_reseed.enabled/max_rounds/candidates_per_round` and request `n` | Existing reseed validators and the candidate-index limit. Active Claude verifier adds bounded candidate demand. | R3 8 GB generation example | Separate reseed combination `not_run` in the focused selection. | configurable; protocol-bound for the candidate-index limit |
| Reference verification | `generation_pipeline.enabled/retrieval.mode`, `reference_verification.mode/provider_id/max_calls_per_job/max_refills_per_concept/max_references_per_call`, `retrieval.total_reference_limit/max_keywords` | Provider, role, explicit cap and roster/refill bounds. The same job's charged role calls reduce the capacity projection by up to its bound. | Dev and reference verification overlays | `test_primary_arm_load_budget_includes_enabled_followup`, `test_uncapped_reference_followups_use_the_roster_and_refill_bounds`, `test_primary_arm_manifest_includes_reference_followups` and reference short/exact/booked controls. | configurable; protocol-bound for rounded chunk counts |
| Route A concept selection | `generation_pipeline.retrieval.concept_selection.provider_id/max_calls_per_job`, `retrieval.max_keywords` | Provider and role match the configured arm. Explicit nullable cap, with the keyword bound for null. Already charged same-job calls reduce its projection. | Route A generation overlay | `test_primary_arm_load_budget_includes_enabled_followup` and concept short/exact/booked controls. | configurable |
| Count | `count_verification.use/route/relative_count/claude.max_calls_per_job` | Qualified path and enabled role; shared cap in paid attempts. Whole retry bundles enter the count projection. | Dev count block and labelled Claude config fixture | `test_primary_arm_load_budget_includes_enabled_followup` and count short/exact controls, including an exact arm fit with separate count room. | configurable |
| SAM concept translation | `count_verification.sam.concept_provider_id/concept_max_calls_per_job` | Validated role and provider. The arm adapter admits edit registrations; named SAM grants are excluded beside the arm. | Dev count block | Separate SAM arm combination `not_run` in the focused selection. | configurable |
| Model-memory confirmation | `generation_pipeline.model_memory_pass.mode/confirmers/max_calls_per_job`, generation candidate and keyword bounds | Validated confirmer identities. Claude gets its share of the whole pass cap, bounded by the number of candidate/keyword cells. | Model-memory pass example | Separate model-memory arm combination `not_run` in the focused selection. | configurable |
| Fixed math and outcomes | Check stages, zero demand for off roles, one initial plan, two edit check calls, one generation check call, existing refusal labels and job modes | Existing wire cardinalities. Batch repetitions scale a finite priced estimate without allocating one entry per call. | All affected profiles | Claude short/exact and manifest controls in both focused files. | protocol-bound |

### Completion report

- **Work completed** — `config.py` projects enabled Claude follow-ups from the existing profile. `requirement_runtime.py` applies that projection to the pinned job manifest. `claude_merged_primary.py`, `claude_merged_escalation.py` and `claude_call_ledger.py` apply it to runtime capacity. The separate count route consumes shared paid headroom and the primary roles consume both balances. The two focused files cover the zero-send and exact-fit cases, prior bookings, load refusal and manifest refusal.
- **Result and evidence** — `& .tmp/cc672fix/run.ps1 -Mode verify` exited 0. The final focused invocation used canonical Python 3.12.10, the canonical `test_slot.py`, the worktree import origin, `-n 2 -p no:cacheprovider -o pythonpath=<worktree>/src` and scratch basetemp/JUnit/log paths. It selected only `test_cloud_candidate_check.py` and `test_claude_arm_config.py`, excluding two Git-backed nodes. Unit/mock-contract result was **126 passed in 164.44s**, zero failures, errors and skips. Three earlier focused attempts ended with 99/19, 110/12 and 123/2 pass/fail counts while correcting synthetic profile and manifest fixtures. The final invocation used the corrected fixtures.
- **Static** — Scoped mypy from `-Mode static` reported `Success: no issues found in 5 source files` and the unused `surya.*` override note. Final `-Mode lint` reported Ruff `All checks passed!`, formatter `7 files already formatted`, and `ruff=0 format=0 flake8=0`.
- **Mutants** — Both scratch mutants used the same limiter and one node each. `always-fits` failed at `test_cloud_candidate_check.py:328` with `DID NOT RAISE MergedEscalationError`, proving the short edit-verifier case depended on the preview. `without-followups` failed at `test_claude_arm_config.py:836` with `DID NOT RAISE ValueError`, proving that the 9-call manifest refusal depended on the reference demand. Each JUnit recorded one failure, zero errors and zero skips.
- **Important decisions** — Count's `primary_count_route` spends the shared paid limits. Concept selection and reference verification may run before prompt enhancement, so their prior charges reduce the outstanding estimate. The finite manifest still budgets the full profile demand. No profile keys or artifact pins changed.
- **Remaining evidence** — The PM's broad merge selection, standalone config-key-effect/evidence-hash/json-depth/digest/importer suites, Git-backed nodes and the supplemental profile combinations identified in the audit are `not_run`. Provider, GPU, Linux, quality and latency runs are `not_run`. No provider calls were made. All owned commands exited and `.tmp/cc672fix` was removed after checking its three JUnit reports, reclaiming 208,616,319 bytes.

### Handoff

- **Current status** — REVIEWING. F-A and F-B changes are uncommitted.
- **What was already done** — The final focused run passed 126 tests and killed both mutants at their intended assertions. Scoped mypy and all style checks passed.
- **What the next agent must do** — Run the PM's broad merge selection and review the supplemental profile coverage called out in the audit.
- **What must not be repeated** — Reuse the final focused results and mutant evidence for these bytes. The earlier fixture failures are superseded.

## Decision 676

### Step 0 (R-261, source inspection)

**Stack.** Apply `configs/overlays/merged-concepts.example.yaml:11-12` and `configs/overlays/claude-haiku-primary-arm.example.yaml:5-8,25-39,60-70` to `configs/dev.yaml` as directed by the arm's header. The proposed leaf is `verification.attesting_providers: [local, claude]`. The stack currently inherits `provider_id: local`, `attesting_providers: [local]` and `independence_scope: trust_all` from `configs/dev.yaml:39-45`. The arm sets `policy.allow_cloud: true` and selects Claude Haiku 5.5 for the merged call. Sonnet F-C is recorded at `.tmp/pm-state/archive/cc672rev-sonnet-review.md:22`.

**Budget.** Decision 412 shares 60 logical calls across the arm, with five paid attempts per job, 30 per rolling day on the host and per key, the existing API-error and USD gates, zero SDK retries, and up to one billed planning repair. The backend checks the pinned job manifest, the request cloud permission and remaining capacity before dispatch. The example manifest registers exactly one `generate` prompt and dev has generation disabled. The literal stack therefore has zero eligible candidate checks even after adding the listing. The limits below describe what the corresponding route could use on an otherwise eligible job. [Arm overlay](../configs/overlays/claude-haiku-primary-arm.example.yaml#L50) [Budget and manifest](../configs/overlays/claude-haiku-primary-arm.example.yaml#L87) [Example registration](../configs/evaluation/haiku-arm-jobs.example.json#L2) [Dev generation switch](../configs/dev.yaml#L1906)

### Attestation scope

| Claude path | Gate | Enabled on the current overlay + dev | Calls and owning cap if otherwise enabled |
|---|---|---|---|
| Edit candidate rewrite check | `merged_vlm_service.py:865-870,895-930`, `merged_vlm_edit.py:522-528` | **No.** The arm sets `structured_then_vlm` (overlay:34) and dev lists only local (dev:41). Adding Claude opens this policy gate under dev's `trust_all`. The example manifest has no edit registration. | Up to two text calls per admitted rewrite (extraction and equivalence). Both book as `merged_vlm_primary` in decision 412. This judges the rewrite before editing. The image's attestation comes from its configured visual verifier. |
| Generation candidate rewrite check | `merged_vlm_generation.py:168-190`, `merged_vlm_service.py:865-870` | **No.** The same missing listing applies, and `generation_pipeline.enabled: false` (dev:1907). | One text extraction in `merged_vlm_primary`, under the applicable primary arm window and shared budget. |
| Primary visual edit verification | `config.py:12361-12376`, `visual_composition.py:633-636,1107-1144` | **No.** `verification.provider_id: local` (dev:40). Legacy 412's grant is insufficient for the edit binding, which requires an explicit nonlegacy `verification_primary` grant (`claude_settings.py:709-721`). | One visual verification per eligible candidate on a separately configured edit arm. It books `verification_primary` in that arm's manifest and window, within its job/day/USD budget. |
| Evaluation-budget visual edit verification | `config.py:12368-12389`, `visual_composition.py:633-636,1107-1115,1140`, `claude_call_ledger.py:632-633` | **No.** Dev selects local and sets `claude.roles.verification.enabled: false` (dev:40,2798-2799). The selected evaluation verifier is refused beside a declared arm. | One call per eligible verification on the separate evaluation-role ledger, with `claude.ledger.role_limits.verification` and `max_successful_calls` (both 60 in dev:2779,2786) and its API-error stop. |
| Primary generation visual verification, including COUNT evidence gating | `config.py:13550-13600`, `generation_verifier_route.py:308-336`, `generation_pipeline_runtime.py:2199-2219`, `generation_acceptance.py:217-226,323-330,1306-1308` | **No.** Generation is off and the selected verifier is local (dev:1907,40). Legacy 412 does have the generation role grant (`legacy_arm_grants.json:3-5`). | One `verification_primary` call per admitted candidate, including eligible reseed candidates when configured, in the registered primary window. COUNT acceptance still needs `qualified_route` and matching bound count evidence. |
| Edit verification escalation | `config.py:12110-12120,15289-15291`, `visual_composition.py:482-486,1152-1163`, `claude_visual_transport.py:399-427` | **No.** `claude.escalation.roles.verification.enabled: false` (arm overlay:60-61), despite the local primary verifier. | One labelled Claude verification per eligible escalation invocation. Role `verification` spends the shared escalation job/day/key/USD and API-error budget outside the primary window. |
| Generation verification escalation | `config.py:12110-12120,15289-15291`, `generation_acceptance.py:217-226,1306-1308,1734-1750` | **No.** The escalation role and generation are off (arm overlay:60-61, dev:1907). | At most one Claude call per generation job, for the top-ranked eligible candidate needing it (decision 248.1). It spends the shared escalation limits outside the primary window. A merged local/Claude report requires both providers listed. |
| Retrieved generation reference verification | `config.py:11818-11864,15271-15278`, `claude_reference_verifier.py:368-375`, `generation_pipeline_runtime.py:2065-2085` | **No.** Generation and auto retrieval are off (dev:1907,2226). The reference verifier's own provider is local (dev:2247), and 412 lacks `reference_verify_primary` (`legacy_arm_grants.json:3-5`). | Batched initial and refill verifications, bounded by `reference_verification.max_calls_per_job` when finite and by roster/refill limits. Each Claude call spends `reference_verify_primary` in a granting arm window and its shared budget. |
| Model-memory confirmation | `config.py:11974-11999,15279-15288`, `generation_pipeline_runtime.py:1978-1995`, `claude_reference_verifier.py:368-375` | **No.** `model_memory_pass.mode: off` and no confirmers (dev:1987). Legacy 412 lacks `model_memory_confirm` (`legacy_arm_grants.json:3-5`). | One Claude call per candidate/entity cell assigned to its confirmer, within the pass-wide `max_calls_per_job` for all confirmers and the granting arm's window and shared budget. A bound consensus can lift the model-memory identity cap. |
| Claude COUNT reader as the route or an agreement member, and Claude SOURCE count cross-check | `config.py:13233-13271,15294-15298`, `claude_count_route.py:200-215,305-332`, `count_source_counter.py:981-982,1010-1019`, `generation_acceptance.py:323-330` | **No.** Dev selects `route: vlm`, `use: qualify_only` and a SAM source counter (dev:2335-2348), and the arm sets `roles.count.enabled: false` (arm overlay:62-63). | Requested candidate count readings and SOURCE counts share `count_verification.claude.max_calls_per_job` as paid attempts, including SDK retries. Role `count` also spends the shared job/day/key/USD budget outside the arm via `primary_count_route`. Live COUNT acceptance still needs a matching passing qualification. |
| Claude SAM concept translation for a qualified count route or SOURCE cross-check | `config.py:13311-13357,15301-15303`, `concept_provider_clients.py:384-395`, `claude_reference_verifier.py:368-375,390-395` | **No.** Dev selects local SAM concepts and `use: qualify_only` (dev:2337,2358). Window 412 lacks `sam_concept` (`legacy_arm_grants.json:3-5`). | Concept reads use `sam.concept_max_calls_per_job` and the explicitly granting arm window or a separate named SAM grant. The translation supports the qualified count verdict. The listing is required for its use under `attest` (decision 564). |
| Independent automatic ADD post-edit placement judgement | `config.py:12984-13018`, `candidate_coordinator.py:3945-3960`, `placement_verification.py:281-303` | **No Claude attestation.** Dev lists Haiku as an independent verifier (dev:2519-2523), but the selected visual verifier is local (dev:40). On Claude-authored placement, the exact same Haiku model is refused by the placement gate even in legacy window 412. | Zero extra calls authorized by this list. The separate placement policy evaluates the configured edit verifier's evidence and requires a live, independent identity. |

Route-A concept selection can spend its own configured cap via `concept_select_primary` when separately configured and granted. It selects concepts rather than attesting (`config.py:11711-11770`, `generation_concept_selection.py:735-745`). The correction reference judge selects local/Gemini through its own key (dev:2693, `config.py:12840-12851`).

**Load refusal.** In the exact stack, the newly satisfied gate is the merged rewrite check's runtime provider gate. No decision-537 load refusal is newly satisfied because the other Claude paths are unselected. In other stacks that already meet their remaining prerequisites, the listing does clear a load/resolve refusal for Claude verification escalation, Claude generation reference verification, Claude model-memory confirmation, Claude count counters, and a Claude SAM translator under `use: attest`. The matching validation and resolve gates are cited above. A configured primary Claude visual verifier follows a different branch. An otherwise valid unlisted profile can load, and the edit or generation verifier then refuses before dispatch (`config.py:12349-12396,15289-15298`, `visual_composition.py:633-636`, `generation_verifier_route.py:308-320`).

**Independence.** The configured list answers provider eligibility. `independence_scope` separately controls whether evidence with that verifier/planner relation can be trusted. `trust_all` accepts all recognized relations, `model` requires a different model, and `provider` requires a different provider (`verification_contracts.py:375-387`). The rewrite check shares the writer's identity, so either stricter scope refuses it before dispatch. The placement gate and model-memory confirmer policy retain their own independence requirements (`placement_verification.py:290-303`, `config.py:10611-10626`).

### Sibling overlays

| Overlay | Existing listing and effect |
|---|---|
| `claude-haiku-primary-verifier.example.yaml:71-97` | No listing of its own. Selects Claude (legacy spelling) and `trust_all` for the primary verifier in decision 439. An otherwise valid generation stack inherits the unlisted candidate-check and visual-verification gates unless an attest overlay is applied. Decision 676 would supply the inherited listing. The existing explicit opt-in is `claude-edit-attest.example.yaml:62-63`. |
| `claude-merged-escalation.example.yaml:60-65,83-98` | Lists `[local, claude]` and enables both Claude verification escalation and merged escalation. The provider gate admits an eligible Claude-authored rewrite under dev's `trust_all`. Its own three-attempt job and daily caps still apply (overlay:121-123). |
| `claude-escalation.example.yaml:52-53,74-96` | Lists `[local, claude]` and enables verification escalation. Both merged Claude roles are off, so this overlay has no Claude-authored candidate check on dev. |
| `route-a-measurement.example.yaml:4-9,34-51` | No listing of its own. Inherits the arm/verifier stack and switches to window 451. It inherits the same missing listing unless the stack adds an explicit attest overlay. The measurement harness itself runs concept selection, with no generation job in this example. |

### Unknowns, questions and implementation plan

1. **Historical identity is the material risk.** The exact target YAML is byte-pinned in `tests/unit/test_call_limit_null.py:832-840,874-877`. The resolved 412/429/439/451 stacks inherit the target at lines 1270-1306. A comment moves the file hash, and changing the list moves those stacks' resolved identities. Does the PM approve moving the example file pin as part of 676? Proposed: update the active example pin with a one-leaf proof, explicitly reconstruct the old list in historical stack fixtures, and retain their prior digests, grants and manifests. `test_verifier_attestation.py:234-242` is a specific historical unlisted control that must select the old list deliberately.
2. **After the PM disclosure and approval**, add the existing validated leaf under `verification` and update the arm header to explain the check and broader provider permission. Configuration impact is confined to provider eligibility under `VerificationSettings` (`config.py:9901,9911-9914`). The spend and provider selections in the table are the acceptance boundaries.
3. **Checkable finish line.** A non-default override test composes dev + merged concepts + the actual arm overlay and proves the merged check sees `[local, claude]` with the primary visual verifier still local. Use a labelled, test-registered edit job and SDK double to assert the two check sends and their arm/role. A matched refusal control restores `[local]` and asserts `candidate_check_provider_unlisted` and zero sends. Use a stricter independence scope as a second zero-send control. Verify the one-leaf effective diff and the historical pin policy above. Run `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins and changed importers through the project limiter, with no provider calls.

### Handoff

- **Current status** — Step 0 complete and paused for PM review.
- **What was already done** — Source-verified the attestation, spend, load and independence gates, four sibling overlays and historical pins. Only this task file changed. Tests and live runs are `not_run` for this read-only assessment.
- **What the next agent must do** — PM to disclose the scope and confirm the example pin handling before implementation.
- **What must not be repeated** — Reuse the source sweep and preserve the existing historical evidence when verifying the approved delta.

### Implementation configuration impact

The approved runtime change is the existing required `VerificationSettings.attesting_providers` leaf on the Haiku primary-arm example. The canonical provider validation, independence policy, model, endpoints, request admission, preservation, budget, resource limits, paths and lifecycle retain their existing settings. The PM approved moving the active example's file pin and reconstructing the historical local-only leaf in tests. No new schema key, production source change or live authorization is needed.

### Implementation steps

- Capture the pre-change example and historical identity checks, then add the provider and explanatory comment.
- Exercise the composed provider gate with a labelled SDK double and compare effective settings and legacy pins.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Profile-wide Claude eligibility | `VerificationSettings.attesting_providers` | Required canonical provider list (`config.py:9901,9911-9914`). The check reads the loaded list and the existing independence gate (`merged_vlm_service.py:865-870`). | `configs/overlays/claude-haiku-primary-arm.example.yaml` on dev plus merged concepts. The resolved visual verifier is local. | `test_haiku_overlay_candidate_check_policy` exercises two SDK-double check sends with the shipped list, zero checks with `[local]`, and zero with each stricter scope. The ledger binds every send to `merged_vlm_primary` and decision 412. | configurable |
| Existing capacity and registration | `claude.escalation.primary_vlm_arm` and `claude.escalation.budget` | Prior manifest, runtime preview and ledger validation. The YAML before/after and full resolved-model comparisons reverse only the attester leaf. | Same stack, with a scratch edit registration and dummy USD allowance in the behavior test. | `test_active_haiku_stack_differs_from_historical_replay_only_by_attesters` for 412/429/439/451. `test_the_pinned_overlays_resolve_to_their_legacy_grants` and the file-byte checks cover historical grants and manifests. | configurable for spend settings, artifact-bound for existing pins, test-only for the scratch registration |
| Historical evidence identity | Fixture reconstruction of the pre-676 list and pre-672 check settings; no runtime path | The active result minus the attester leaf reproduces the pre-676 projection. The prior check mode and job caps reproduce the archived digests. | The primary-verifier and Route-A measurement overlays inherit the active listing through composition without separate YAML edits. | `test_call_limit_null.py:867,1345,1639,1735,1765` and `test_attest_listing_paths.py:327`. `test_verifier_attestation.py:234` explicitly replays the historical unlisted policy. | artifact-bound for identity hashes, test-only for historical fixture values |

### Implementation completion report

- **Work completed** — The arm example now declares `[local, claude]` with the decision-676 profile-wide scope in its header. The source-only before/after YAML comparison measured one changed leaf. The active file SHA-256 moved from `30b8bf580d7a22d01cba23a271f41727774c33a19c7db22bd766fa2755013276` to `bb9064215f4894d62d3d1ed50e8f6595eb3b9e7342256b79ca9de6c8aa32ad68`.
- **Historical proof** — `run.ps1 -Mode baseline` and `-Mode delta`, through the project limiter, measured identical pre-676 and post-change resolved hashes for the four historical replays. The earlier decision-672 switch to `structured_then_vlm` and cap increases (412/429 from 3 to 5, 439 from 4 to 5) predated this change and explained all nine stale resolved expectations. The test projection restores those exact earlier values and the historical local-only list. The verifier sibling's pre-672 cap line also recovered its exact pinned raw SHA-256 `efede90f1040ff0c14d453b2b38bf45406dc2d115253ed764d994bc87a9e3319` (`-Mode verifier-pin`). No historical hashes, manifests or grants were replaced. No sibling overlays changed.
- **Focused evidence** — `& .tmp/cc676/run.ps1 -Mode verify` used canonical CPython 3.12.10 and worktree imports, the root limiter, `-n 2 -p no:cacheprovider`, and task-owned basetemp, log and JUnit files. The five selected files produced **915 passed, 2 failed, 4 skipped in 387.16s**. The failures were the old fragment-key assertion and the sibling's raw byte pin without its pre-672 cap reconstruction. After updating just those assertions, `-Mode repair` produced **2 passed, 0 failed in 79.07s**. The rest of the focused selection was reused. The four skips are the documented off-role zero-limit cases. Three Git-backed nodes were deselected.
- **Mutation evidence** — `drop-leaf` failed `test_haiku_overlay_candidate_check_policy[listed]` at the reason/send assertion, observing `candidate_check_provider_unlisted` and zero sends instead of `requirement_equivalence_judged` and two. `drop-replay` failed `test_active_haiku_stack_differs_from_historical_replay_only_by_attesters[412]` at the replay list assertion, observing `[local, claude]` instead of `[local]`. Each mutant JUnit recorded one intended failure, zero errors and zero skips.
- **Static and cleanup** — Final `-Mode lint` returned Ruff `All checks passed!`, formatter `5 files already formatted`, and `ruff=0 format=0 flake8=0`. Canonical pip is 25.0.1. After verifying all four JUnit summaries and command exits, the owned `.tmp/cc676` directory was removed, reclaiming 267,269 bytes.
- **Remaining evidence** — The PM's broad config-key-effect, evidence-hash, JSON-depth, digest-pin and changed-importer merge selection is `not_run` in this task. Live/model/GPU/provider tests are `not_run`. The admitted-call tests used doubles only. Changes are uncommitted.

### Implementation handoff

- **Current status** — REVIEWING. Decision 676 implementation and targeted verification are complete.
- **What was already done** — The active example lists Claude. The override and refusal controls, historical digest/grant checks, both mutations and final style checks have evidence above. The two initial fixture failures passed the targeted follow-up.
- **What the next agent must do** — PM to run the broad merge selection and integrate the approved delta.
- **What must not be repeated** — Reuse the tested historical identities and the focused results for these bytes.

## Merge-up

R-261. The PM opened the merge before this turn. The worktree conflict scan found two conflict hunks in `tests/support/literal_table_inventory.json` and zero `HEAD` conflict markers outside it across `src`, `tests`, `configs`, `tools`, `scripts`, `docs`, `tasks`, `contracts` and `prompts`.

### Configuration impact

None for this resolution. The inventory records a class, reason and SHA-256 for each reviewed source table. Editing it changes no runtime code, operational setting, profile, artifact pin or budget.

### Research evidence

| Question | Primary source | Finding |
|---|---|---|
| What does the blocking gate cover? | `tests/support/literal_table_scan.py`, `gate_scope` and `compare` | Decision 660 gates runtime decision-ID and provider/model-name tables. The wide scan also checks whether already-reviewed rows still resolve. `compare` validates the key together with the SHA-256 of the scanned source text. |
| What changed in the route tables? | `src/image_correction/merged_vlm_service.py`, `_cloud_route` and `_CallState.__init__` | The merged annotations are `Literal["claude", "gemini"]` and `Literal["local", "claude", "gemini"] \| None`. `_cloud_route` maps a caller-supplied descriptor to its record label and rejects other kinds. `_CallState.route` stores the route used. Each conflict hunk changes the SHA-256 field alone. |
| Which change sets are available locally? | `.tmp/cc672/run.ps1`, the decision-676 section above, the `R3_T93_*_TASK.md` records and worktree file times | These sources supply the selection and the T93 import paths without invoking Git. The historical path lists are reconstructed from local evidence. |

### Inventory resolution

Selecting each conflict arm in the auto-merged document yielded 97 rows for reconstructed 672 (`HEAD`) and 97 for reconstructed batch. The merged scanner found 96 gated tables, zero new gate keys and zero missing reviewed keys. The resolved inventory has 97 rows, including the existing reviewed script row outside the gate. These side counts describe the documents reconstructed from the merge markers.

| File | Rows | Previous SHA-256 | Merged SHA-256 |
|---|---:|---|---|
| `image_correction/config.py` | 28 | `300eb0d422f14cc5cc49b6365a7eb3abf46c6537cf34bbba52be835ef22a9cde` | `6bcf8891fb980d0469a4bf8de15d1a15a77921f4856dcefbca14d8ce46e4c709` |
| `image_correction/merged_vlm_service.py` | 2 | 672 `8dc7085c66c905120c97d79ef59a62e202c87864d9f6a9512816289051bcaf1b`, batch `f670009befd6efb1a777aca1031f2e4580cceb5cd53bc15c766e04dcf6bf24c2` | `7b768d22ba446ff1cca360845be22b2a9d0756df3aef967326b9238603a5ebf7` |

Class or reason changes (key, before, after, why) — zero. The two conflict rows retain `protocol-bound` for `_CallState.__init__::name-set::claude,gemini` and `adapter-wiring` for `_cloud_route::name-set::claude,gemini`. Their recorded reasons match the current route-label annotations and use sites. No rows were added or deleted.

The P-F1/P-G4 implementation record identifies the batch service delta at its planning and repair methods, records an unchanged two-key set and the same hash-only change `f670009befd6…`. The separate review measured that digest from the batch-side source blob. This is prior batch evidence for retaining the two annotations' classifications. [Implementation](R3_PFIX_F1_G4_TASK.md#configuration-audit) · [Independent review](R3_PFIX_F1_G4_REVIEW_SONNET.md)

### Focused test selection

- 672 selection, `tests/unit/test_*.py` — `attest_listing_paths`, `call_limit_null`, `claude_arm_config`, `claude_merged_escalation`, `cloud_candidate_check`, `edit_model_check`, `gemini_edit_profiles`, `merged_vlm_config`, `merged_vlm_generation_wiring`, `merged_vlm_prompt_enhancer`, `verifier_attestation`. The two non-test paths are `tests/support/config_effect_allowlist.py` (exercised by `test_config_key_effect.py`) and `tests/support/literal_table_inventory.json` (exercised by `test_src_no_literal_tables.py`).
- T93 direct importers, `tests/unit/test_*.py` — `auto_reference_stage`, `auto_references`, `b3_tls_qualifier`, `correction_gate_prior`, `generation_enhancement`, `generation_pipeline_gemini`, `hardcode_profile_migration`, `planner_obs_text_paths`, `prompt_enhancement_modes`, `text_binding`, `text_e2d_review`, `wp8_evaluation`, `wp8_residency`. Their direct imports intersect the 672 source list through `config`, `generation_pipeline_runtime`, `prompt_enhancement`, `requirement_planner` or `requirement_runtime`.
- `test_int_ceilings.py` imports `config` dynamically through `_field` and `ceiling_free_int_fields.py`. It is in the supplemental pin and registry sweep, together with `test_config_hidden_defaults.py`, `test_language_table_ratchet.py` and `test_qualification_profile_migration.py`.
- Shared gates — `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_requirement_pins.py`, `test_runtime_pins.py`, `test_src_no_literal_tables.py`, and four offline `test_config.py` selectors. The invocation deselects the two Git-backed Claude inventory cases and the B3 TLS cases that open real sockets or spawn nested pytest outside the limiter.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Reviewed source bindings | None, test inventory | `test_src_no_literal_tables.py` checks bound hashes, row completeness, stale rows and the zero-defect ceiling | `tests/support/literal_table_inventory.json` | Inventory gate exercises merged digests and rejects missing or stale bindings. No operational override introduced. | artifact-bound |

### Completion report

- Source comparison — The recorded single-line mutant reversals recovered scanner-bound 672 snapshots. Both service annotations and all 28 pre-fix `config.py` gate expressions matched the merged AST, with zero AST deltas. The service snapshot matched the 672 conflict hash and the config snapshot matched the earlier shared inventory hash. No worktree-local batch service copy matched the batch-side hash. Its comparison uses the prior implementation and review evidence above. The 13 candidate paths are corroborated by the build runner, decision-676 record and file times. The historical Git path list and independent parent inventory files were unavailable.
- Wide scan — `python -m tests.support.literal_table_scan` through the project limiter exited 0. It reported 59,150 candidates in 2,126 files, 96 in the blocking scope and 59,054 outside it. The focused run included all 10 inventory gate tests and recorded zero failures, errors or skips in that file.
- Foreground Windows CPU unit and mock-contract command — `.tmp/cc672m/run.ps1 -Mode Test` invoked canonical Python 3.12.10 with `-B <project>/tools/agent-workflow/test_slot.py -- <python> -B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/cc672m/pytest --junitxml=<worktree>/.tmp/cc672m/pytest.xml --tb=short`, the selectors above and explicit deselections. Exit 1, **2,082 passed, 18 failed, 4 skipped, 73 setup errors and one warning in 2,370.74 seconds**. The 73 setup errors were in `test_merged_vlm_config.py` (2), `test_wp8_evaluation.py` (68) and `test_wp8_residency.py` (3), with Git absent from the process PATH. The 18 assertion failures were 17 profile digest rows in `test_hardcode_profile_migration.py` and `tests/unit/test_call_limit_null.py::test_the_committed_profile_keeps_finite_numbers_and_no_shared_profile_is_unlimited`. C12 had previously identified the `linux-h200+arm412` drift. This run measures the integrated worktree.
- Pin and budget sweep — `test_runtime_pins.py` and `test_requirement_pins.py` had no failures or errors. The decision-676 Haiku manifest/window, example and resolved-profile pins ran in `test_call_limit_null.py` with the failure above. The 17 hardcode profile mismatches cover `hardcode_profile_identity.json`, `audit_a1_profile_identity.json` and their current `repin_638.json` bindings. The candidate and Gemini edit tests exercised the configured job/window budgets. No identity, digest or budget data was edited by this resolution.
- Supplemental command — `.tmp/cc672m/run.ps1 -Mode Sweep` used the same limiter and pytest flags with `--basetemp=<worktree>/.tmp/cc672m/sweep` and the four supplemental files. Exit 1, **795 passed, 7 failed and two warnings in 326.24 seconds**. `test_int_ceilings.py` passed. `test_config_hidden_defaults.py` detected 47 unregistered, 15 stale and one changed expression. `test_language_table_ratchet.py` detected unregistered tables and `STANDALONE_OPTIONAL_SECTIONS` growing from 7 to 10. Its data-file assertion attempted Git and failed with WinError 2. `test_qualification_profile_migration.py` failed the `configs/dev.yaml` digest assertion for `lmf_fixture_plan_previous_digests.json`. The C05, C25 and C26 triage already recorded the registry defects. [CI triage](R3_CI_TRIAGE_93_TASK.md)
- Static and cleanup — Scoped `ruff check --no-cache` and `ruff format --check --no-cache` exited 0 with `All checks passed!` and `55 files already formatted`. Removed 1636 files totaling 7738358 bytes from `.tmp/cc672m`.
- `not_run` — Git-backed profile sweep, deselected Claude/TLS cases and historical Git comparisons. Linux, live, provider, GPU and performance evidence were outside the permitted run. Git was never executed by this worker.

### Handoff

- **Current status** — BLOCKED on focused acceptance. Inventory resolved in the worktree and its gate passed. The PM owns the open merge.
- **What was already done** — Rebound 30 hashes across 97 reviewed rows, preserving every classification and reason. Verified the scanner, focused and supplemental runs, static output and cleanup as recorded above.
- **What the next agent must do** — Review the digest and registry failures separately before accepting the merged result. Use authorized historical sources for exact parent artifacts and a Git-enabled environment for the affected profile and WP8 setup checks. The PM stages and commits.
- **What must not be repeated** — Reuse the passing scanner, inventory gate and Ruff evidence for these bytes. Keep historical identity pins and authorization limits intact while diagnosing their failed checks.

## Merge-up fix

R-261. Blocked at the brief's projection boundary. The merge-up commit and its parents are PM-reported. Git was excluded from the probe PATH.

### Configuration impact

None. The worktree changes in this turn are confined to this handoff. The diagnostic projected copies of settings in memory.

### Research evidence

| Question | Primary source | Finding |
|---|---|---|
| What may the 672-family replay undo? | Decisions 672–674 and `test_call_limit_null.py::restore_pre_672_values` | The candidate mode and the changed effective example job caps are the authorized replay leaves. |
| Does the Haiku attester affect these pins? | Decision 676, `configs/overlays/claude-haiku-primary-arm.example.yaml:30`, `test_vlm_provider_neutral.py::COMPOSITIONS`, and `config.py::runtime_settings_identity_payload` | Each failing composition includes the arm overlay and the identity payload retains `verification.attesting_providers`. The existing `test_call_limit_null.py::resolved_stack` has a separate decision-676 historical replay path. |
| Did the finiteness failure reach a profile assertion? | `test_call_limit_null.py:802–825` and `tests/support/tracked_configs.py:18–27` | The test calls `git ls-files` before reading YAML. The previous no-Git run could not reach the finite-value assertions. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Historical candidate mode and job caps | `merged_vlm.candidate_check` and `claude.escalation.budget.max_calls_per_job` on copied payloads | Probe asserted the current mode and each applicable current cap before reversing the authorized leaves | The 17 hardcode fixture rows | 12 hashes reproduced and five mismatched. No runtime edit or new deployment setting. | test-only for probe values, artifact-bound for expected digests |
| Finite call limits | Committed-profile test's `CALL_LIMIT_KEYS` and documented nullable cases | Applied the existing line predicate to the 27 documented YAML paths and the separate primary-verifier example | 28 named YAML paths | Zero mismatches. The Git-tracked universe is `not_run`. | test-only for the diagnostic, configurable for the existing profile values |

### Completion report

- Foreground diagnostic in canonical Python 3.12.10: `.tmp/cc672p/run.ps1` called `<project>/.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <project>/.venv/Scripts/python.exe -B -u <worktree>/.tmp/cc672p/probe.py`. Import origin was the worktree's `src/image_correction/__init__.py` and Git resolution was `None`. The first invocation stopped on a bare sibling import from a test helper. The scratch runner added the pytest test-module search directory, and the second invocation exited 0.
- The probe used the same canonical JSON serializer and decision-638 expected digests as the hardcode test. Nine standalone profiles and three compositions reproduced their pins. Four other compositions failed before the known C12 row is counted, for five mismatches total: `dev+arm412`, `dev+base439`, `dev+pc_r1`, `dev+pc_r2`, and `linux-h200+arm412` (C12).
- First out-of-scope mismatch, `dev+arm412`, at `tests/unit/test_hardcode_profile_migration.py:43`. Expected `2f700618ca51f048511e69cfab59a5a0b09c7a4a1e49436d0dbb90a7fa71bfb8`, observed `87a4f74c736001664f89254cd19d36d4d6d184c313f24484e4226561e63e4c31` after reversing the candidate mode and cap 5 → 3. Its payload retained the independent 676 value `["local", "claude"]`. The four other mismatches also retained that value. The brief requires stopping at this point. No broader replay was applied and C12 was left alone.
- The finiteness predicate found zero wrong values in 28 task-listed YAML files. `test_call_limit_null.py::test_the_committed_profile_keeps_finite_numbers_and_no_shared_profile_is_unlimited` is Git-backed and remains `not_run` here. No observed finite-to-unlimited regression in the inspected files.
- Class sweep search used `Select-String` for `profile_identity|previous_digests|RESOLVED_STACK_SHA256|repin_|restore_pre_672` in `tests/unit` and `tests/support`, then read the matching pin consumers. The three requested pytest files and additional committed-profile identity consumers `test_auto_reference_a9.py`, `test_auto_reference_off_golden.py`, `test_object_fit_config.py`, `test_vlm_provider_neutral.py`, `test_repin_638.py`, and `test_attest_listing_paths.py` are `not_run` in this blocked round. The relation-envelope hit pins authorization bytes. Config profiles, key effect, evidence scope, JSON depth, digest suites, importer tests, mutants and Ruff are `not_run` after the stop condition. No test, runtime, profile or digest fixture was edited.
- Cleanup — The host PreToolUse policy refused the scoped removal of `.tmp/cc672p`. The probe and runner remain. Both command sessions exited.

### Handoff

- **Current status** — BLOCKED. A 672-only replay cannot recover four required composition pins before C12 is counted.
- **What was already done** — Measured all 17 current pins and checked the finiteness predicate over 28 named files. Preserved all historical pins.
- **What the next agent must do** — Resolve whether the independent decision-676 historical replay may be reused for the affected identity tests. Run the Git-backed finite-limit node under PM authorization.
- **What must not be repeated** — Reuse the measured 672-only hashes and keep the C12 investigation separate.

### PM-approved decision-676 replay

- Step 1 — Applied the PM's explicit approval for the Haiku arm's one attester leaf. The limiter-backed preflight recovered all four affected composition pins and all 17 qualification payload pins before pytest. `linux-h200+arm412` also matched the decision-638 current pin in the probe. Its deeper C12 assertion was left in place for pytest.
- Step 2 — Shared the guarded 672 and 676 replay primitives with the existing stack checks, and applied them to the hardcode, qualification, provider-neutral, decision-638, golden, A9 and object-fit pin checks. The three route-A compositions retain their existing cap of 8. Eight test modules and one support module changed.
- Step 3 — Reconstructed the two raw Haiku overlays by replacing exact byte sequences for the approved edits and associated comments. The original text for the primary arm was compared with `.tmp/tests/4937f4307c95-309af562/wp8-project/configs/overlays/claude-haiku-primary-arm.example.yaml`. Qualification test output now uses its `tmp_path` so the foreground run keeps the report in its basetemp.

#### Configuration audit

Configuration impact is test-only. No committed profile, runtime setting, digest fixture or authorization artifact was edited.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Historical candidate check | `merged_vlm.candidate_check` | Assert `structured_then_vlm` before replaying `structured_only` on the in-memory payload. | Nine standalone pinned profiles and eight pinned compositions | Existing hardcode, qualification, provider-neutral, decision-638 and profile golden assertions compare unchanged digests. | test-only replay, artifact-bound digest |
| Historical resolved budgets | `claude.escalation.budget.max_calls_per_job` | Assert 5 before restoring 3 for sole-arm compositions and restoring the existing 4 for verifier stacks. Route-A generation overrides the cap to 8, which is asserted and retained. | Haiku primary-arm, primary-verifier and route-A-generation examples | Hardcode, qualification, and call-limit stack identity tests. The raw verifier test also asserts the exact current cap line. | test-only replay, artifact-bound digest |
| Historical Haiku attester | `verification.attesting_providers` | Assert `[local, claude]` before replaying `[local]` for compositions that include the primary arm. | The approved active example and the historical stack constructors | Existing stack leaf comparison plus hardcode and qualification pins. The mutation tests target missing and widened replay. | test-only replay, artifact-bound digest |
| Raw overlay identity | Historical YAML and SHA-256 | Every current byte sequence being reversed must occur exactly once. The final hash checks every resulting byte. | Haiku primary-arm and primary-verifier examples | Both call-limit and provider-neutral raw pins, plus the qualification file-pin loop. | test-only byte witnesses, artifact-bound digest |

#### Completion report

- Foreground Windows CPU unit and mock-contract run — `.tmp/cc672p2/gate.ps1 -Script pytest` invoked canonical Python 3.12.10 and the root `test_slot.py` with `-B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/cc672p2/pytest --junitxml=<worktree>/.tmp/cc672p2/main.xml --tb=short`. Worktree import origin verified. Result **1,232 passed, 2 failed, 4 skipped, zero errors and one warning in 1,439.04 seconds**. Both failures are the same known C12 historical mismatch for `linux-h200+arm412`: expected `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de`, observed `3af14c14ba25db04ad60f908a4975a7b94eb05e23894b5b31f4c5119ee1ed6f7`. [Batch triage C12](R3_CI_TRIAGE_93_TASK.md).
- Of 17 hardcode identity rows, **16 passed** and only C12 failed. The additional worker-cadence validation passed. The qualification node passed all 17 resolved identities and nine raw file pins. The four call-limit skips are the documented off-role zero cases.

| Test module | Outcome from foreground JUnit |
|---|---|
| `test_hardcode_profile_migration.py` | 17 passed, one C12 failure |
| `test_qualification_profile_migration.py` | 1 passed |
| `test_call_limit_null.py` | 628 passed, 4 skipped |
| `test_vlm_provider_neutral.py` | 173 passed, one C12 failure |
| `test_repin_638.py` | 31 passed |
| `test_attest_listing_paths.py` | 38 passed |
| `test_auto_reference_off_golden.py` | 61 selected profile-pin and profile-load cases passed |
| `test_auto_reference_a9.py` | 9 selected retry-digest cases passed |
| `test_object_fit_config.py` | `not_run`. Collection calls Git at line 35, so the disabled and enabled profile-digest tests require the PM environment. |
| Profile/config and structural gates | Four offline `test_config.py` cases, 24 `test_config_key_effect.py`, 96 `test_evidence_hash_scopes.py` and 150 `test_json_depth.py` passed. |

- Git-dependent nodes `not_run` — `test_call_limit_null.py::test_the_committed_profile_keeps_finite_numbers_and_no_shared_profile_is_unlimited`, `test_config.py::test_every_tracked_planner_profile_declares_the_language_neutral_settings`, and `test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load`; `test_object_fit_config.py::test_the_disabled_block_leaves_each_pinned_config_digest_unchanged` and `::test_the_enabled_block_changes_each_pinned_config_digest` are blocked at that module's collection. The earlier 28-path finiteness probe measured zero violations.
- Mutants — `.tmp/cc672p2/gate.ps1 -Script mutant.py -Mutation drop_676` and `-Mutation widen_676` each used the root limiter and a copy of the support module. Both killed at the existing `dev+arm412` digest assertion, one intended failure and zero errors or skips each. Dropping the attester replay produced `87a4f74c…`. Also changing the unrelated `verification.timeout_seconds` produced `7d40be37…`. Expected `2f700618…`. Each mutation was run once.
- Pin and static audit — `Select-String -AllMatches '[0-9a-f]{64}'` counted 34, 60, 92 and 26 SHA-256 literals respectively in `hardcode_profile_identity.json`, `audit_a1_profile_identity.json`, `repin_638.json`, and `lmf_fixture_plan_previous_digests.json`. The inline pin grep for `0bcd0d375798a5130|efede90f1040ff0|bb9064215f4894` found the original values in both byte-pin consumers. The patch changes no fixture or inline digest literal. `ruff check --no-cache` returned `All checks passed!`; `ruff format --check --no-cache` returned `9 files already formatted`.
- Scratch and Git — Removed 427 files totaling 807131 bytes from .tmp/cc672p2. All foreground sessions exited. GPU, live, provider and Linux runs `not_run`. Work remains uncommitted.

#### Handoff

- **Current status** — REVIEWING. All authorized pin regressions are resolved in the local test changes. The two known C12 assertions and Git-only checks are separate.
- **What was already done** — Replayed the approved values, reproduced the original resolved and byte pins, and verified the foreground counts and two mutation kills.
- **What the next agent must do** — Run the named Git-dependent checks, including the committed-profile finiteness sweep and object-fit pins. PM owns the commit and the C12 investigation.
- **What must not be repeated** — Reuse these tests on the verified bytes and preserve all pinned digest values.

## Integration fix

R-261. PM-reported integration tree `a8d7401f`. C12, C16 and C34 retain their separate ownership.

### Configuration impact

Test-only. The runtime validator correctly demands five calls for the edit fixture. Only the fixture window changes from 4 to 5, with the one-short refusal retained. No source, committed profile, deployment default, digest fixture or inline pin value changed.

### Research evidence

| Question | Primary source | Finding |
|---|---|---|
| Why do unrelated assertions fail on load? | `config.py:12148–12175`, `merged_claude_verifier_calls`, `merged_claude_check_followups` | The loader checks a complete worst-case window and shared paid budgets before later placement and verifier rules. The active edit fixture has plan 1, repair 1, checks 2, edit verifier 1 and zero paid count attempts. Its caps were arm/job/day/key `4/5/30/30`, with one attempt per call. |
| Does SAM add a call in this fixture? | `test_edit_window_profiles.py::edit_window_raw`, `config.py::merged_claude_check_followups` | The SAM-concept fixture has `count_verification.use=qualify_only`. Its projected follow-up was `(1, 0)`, matching the ordinary fixture. |
| What does the old ledger pin cover? | `test_edit_arm_verifier.py::BASE_LEDGER_STACK`, the C19 row in `R3_CI_TRIAGE_93_TASK.md`, `R3_WINDOW_ESC_664_TASK.md` | The old SHA predates named-window admission and the reviewed budget cutover. An inverse for the 672 batch/rewrite additions cannot establish the earlier byte chain by itself. |
| Does the C16 fixture load the edited profile or configure a merged planner? | `test_correction_gate.py::_coordinator`, `_gate_invocation`; `correction_gate.py::RequirementAuditCoordinator` | It constructs the standalone gate directly from test doubles. Both candidate-mode replay arms observed zero runtime-profile loads, an absent merged planner and identical gate digests. |

### Steps

1. Captured the original 4-call rejection, the valid 5-call load, and the original A18 error restored with only the fixture cap raised. The pre-672 candidate mode also isolates the capacity change. No runtime budget rule change was warranted.
2. Set the edit test window to 5 and retained a tracked exact-fit and one-short check. Reconstructed both pinned 8 GB demo YAMLs by reversing one exact candidate-mode line each.

### Class sweep

Measured by project-Python model validation. Demand is edit then generation, shown as `arm/paid`. Caps are `arm/job/day/key`. These are load-time forecasts and no provider calls were dispatched.

| Named committed or test composition | Demand | Caps | Load |
|---|---|---|---|
| Active 412 and 429, historical `STACKS` 412 and 429, `dev+arm412`, `linux-h200+arm412`, dev and H200 with the primary overlay | `4/4`, `3/3` | `60/5/30/30` | Pass for each |
| Active 439, historical `STACKS` 439, `439-attest`, 439 without route-A | `4/4`, `5/5` | `300/5/30/30` | Pass for each |
| Active 451, historical `STACKS` 451, `451-attest`, `dev+pc_r1`, `dev+pc_r2` | `4/4`, `8/8` | `1000/8/40/40` | Pass for each |
| `dev+base439` and route-A generation | `4/4`, `8/8` | `300/8/30/30` | Pass for each |
| Edit-525 ordinary, unlisted, SAM-concept and local-counter fixtures | `5/5`, `3/3` | `5/5/30/30` | Pass for each at 5. Ordinary, unlisted and SAM-concept each refused at 4 in the original fixture probe. |
| Edit-525 local verifier | `4/4`, `3/3` | `5/5/30/30` | Pass |
| 672 edit-verifier control | `5/5`, `3/3` | `10/10/30/30` | Pass |
| 672 reference and concept controls, role cap 2 | `4/4`, `5/5` | `10/10/30/30` | Pass for each |
| 672 count control, role cap 2 | `4/6`, `3/5` | `10/10/30/30` | Pass |

The unlisted fixture retains a conservative load-time forecast, while provider listing still governs dispatch. The all-null-caps sibling is outside this finite-window change. The existing `fits_within` null ordering and cap semantics remain in force.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Test arm window | `ClaudeSettings.escalation.primary_vlm_arm.max_window_calls` | Existing compound arm/job/day/key checks | Edit-525 fixture composed from dev and the primary-arm overlay | `test_edit_window_rewrite_capacity_refuses_one_short_and_loads_exact_fit` verifies 5 and refuses 4, preserving the follow-up assertion. | test-only for the fixture, configurable in runtime |
| Historical demo candidate mode | `merged_vlm.candidate_check` | Byte inverse requires exactly one current line. The unchanged SHA covers every reconstructed byte. | `r3-gen-8gb` and `r3-gen-8gb-correction` examples | `test_the_committed_8gb_profile_bytes_are_unchanged` in both variants. | test-only inverse, artifact-bound pin |

### Completion report

- Foreground Windows CPU unit and mock-contract suite — `.tmp/cc672p3/gate.ps1 -Mode pytest` ran canonical Python 3.12.10 and root `test_slot.py` with `-B -X faulthandler -m pytest -q -n 2 --hypothesis-profile=ci -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/cc672p3/pytest --junitxml=<worktree>/.tmp/cc672p3/main.xml --tb=short`. The worktree import origin was asserted. Result **460 passed, 1 failed, 1 skipped, zero errors and one warning in 282.39 seconds**. C19 was the only failure.
- The seven reported edit-window nodes passed within 30 passes in that file. This includes A18, same-model placement refusal, independent placement verifier, ordinary same-model verification, scope override, the SAM concept role, and the gate opening. The independent boundary test checks 5/5 and refuses 5/4. The fixture's count use is `qualify_only`; the existing oversize SAM control still refuses through the SAM constraint.
- Five of six NEW8/C19 target nodes passed. The closed-pairing property passed. Both demo pins passed with the exact candidate-mode inverse. The `call_limits.py` and `claude_arm_manifest.py` current source matched their existing pins. The unchanged arm-window-store pin and the synthetic old-ledger edit cycle also passed.
- Class-sweep sibling suite results — 28 measured load cases as above, 71 edit-verifier-listing tests passed, and 45 local-counter tests passed with one served-model case skipped because dev lacks that block. The selected arm-budget controls passed 9/9. Three offline configuration cases, 24 key-effect cases, 96 evidence-scope cases, 150 JSON-depth cases and three CPU importer cases passed.
- Demo byte witness — On both files, the only inverse was `  candidate_check: structured_then_vlm\\n` → `  candidate_check: structured_only\\n`, exactly once. `r3-gen-8gb` moved from observed `60694c6ea499f58cde4a28146b7db6077b7c329830a94d2de00f28d5795c4574` to reconstructed `1461731ca95c4934035daea4f5f0401712d5d09ca2a8646f34ed059c376319ba`. The correction example moved from `e2c483e883626c7c364ddda9f5d299aea995be43036ecfd5511d2adee527380b` to reconstructed `0f4331590427b08f8e659496b53c1c2f1bd2755f8ffbedfb3df31d3d59b26cde`. Both reconstructions equal the existing pins.
- C19 — `.tmp/cc672p3/gate.ps1 -Mode ledger_check.py` inverted the identified 672 edits on LF-normalized bytes. It removed the 41-line `rewrite_check_fits` method, restored the two-argument `escalation_batch_capacity` signature, and removed the two `* repetitions` terms from USD total and paid-attempt total. The 83,874-byte merged SHA `da3f37c9a6201a4e7429ca41c42c838998cd618fb1e0db47ac8d7688a27069aa` became the 81,898-byte `a4bce12265a456af78c2f84636882195bca826a904a9c6817ffdb0fd031df89b`. The original pin is `fdcbe75ac5efdf3df4b30237e9313e4e7588d89f5c271d588aea7ab5900d34b0`. The earlier local A1 snapshot was a third SHA, `353df54b6cb38bc26f3eca8933f1ed155ec9ed5f2aa158698ccf93ad5c7fd5a6`, with 47 non-equal ranges against the inverse. The first diagnostic used a wrong anchor for `named_sam_remaining`; the independent ledger-only replacement used the actual signature and exited 0. No exact parent file was available for comparison.
+- The remaining C19 witness needs the pre-672 source chain through 658's named-window binding, 664's named role ceilings and SAM admission, and 669's migration SHA, instance/path checks and zero-wait cutover, including the reviewed follow-up fixes. The synthetic old-ledger cycle proves the exercised behavior but does not account for all historical bytes. The old pin remains enforced. [C19 triage](R3_CI_TRIAGE_93_TASK.md) · [Earlier window and migration evidence](R3_WINDOW_ESC_664_TASK.md)
+- C16 — `.tmp/cc672p3/gate.ps1 -Mode sweep.py` measured the same three digests with and without the 672 candidate-mode replay. Both arms had zero profile loads and no merged planner. Bundle `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f` matches the known pre-672 CI failure's fingerprint. Edit and no-op digests were `7926fd3a932303341e7cda5fd1178b648d42cedebb2e6f3c46a5e3a71c91fb74` and `f015fc7998e7e8b0a1684412d1f759a57cc5b0b5ebee81a433faf93c28597d9e`. This is an independent gate drift. No C16 fix applied.
+- Mutants — `.tmp/cc672p3/gate.ps1 -Mode mutant.py -Tag ignore-window` and `-Tag skip-profile-inverse` were killed. Each copy yielded one intended failed assertion, no errors or skips. Ignoring the window made the one-short fixture load. Suppressing the inverse left the active digest at the pinned comparison.
+- Pin and static audit — `Select-String` for `1461731ca95c4934|0f4331590427b08f|fdcbe75ac5efdf3d|07c4243e65f48c3f|bbed149a975c3250` found the original two demo and three ledger-stack literals. No pin value was edited. Ruff returned `All checks passed!` and `3 files already formatted`.
+- Scratch — Removed 440 files totaling 1568846 bytes from .tmp/cc672p3 All commands exited. Git, tracked-profile Git sweeps, all-null-caps runtime execution, Linux, live inference, quality and performance runs are `not_run`. C12 and C34 were outside this selection. The three test files and this handoff remain uncommitted.

### Handoff

- **Current status** — REVIEWING. The edit-window and demo fixes are verified. Only C19 remains red in the scoped run.
- **What was already done** — Confirmed the 5-call demand, preserved the 4-call refusal, witnessed both demo pins, measured the 672-only ledger inverse and determined the C16 attribution.
- **What the next agent must do** — Use authorized historical source bytes to complete the C19 chain before considering a pin change. PM owns integration.
- **What must not be repeated** — Reuse the passing scoped results and keep C12, C16 and C34 separate from this fix.

## Acceptance docs

R-261, decisions 672/673/676/679. Configuration impact is none because this pass changes documentation only. The runtime configuration audits and focused tests are recorded above.

### Initial completion report

| File updated | Characters before | Characters after | Budget |
|---|---:|---:|---:|
| `docs/note/R3-merged-vlm-escalation.md` | 3540 | 5775 | — |
| `docs/note/R3-haiku-primary-arm.md` | 9192 | 9638 | — |
| `docs/note/R3-vlm-edit-neutral.md` | 8827 | 8886 | — |
| `docs/note/R3-config-effect-findings.md` | 68929 | 68962 | — |
| `docs/note/README.md` | 106215 | 105720 | — |
| `tasks/REQUIREMENTS.md` | 78323 | 78692 | — |
| `implementation-notes.md` | 823647 | 826906 | — |
| `AGENTS.md` | 28999 | 28951 | 29000 |
| `CLAUDE.md` | 28999 | 28951 | 29000 |
| `tasks/R3_CANDIDATE_CHECK_672_TASK.md` | 150072 | 153940 | — |

Character counts use UTF-8 with LF normalization. `fc.exe /b AGENTS.md CLAUDE.md` reported `FC: no differences encountered`. `Get-FileHash -Algorithm SHA256` produced identical before/after hashes for both overlays. The Haiku header at lines 14–16 agrees with the profile-wide scope confirmed in the brief for 679. The local decision index has rows 672, 673 and 676 and ends at 678. The brief supplied the 679 confirmation.

### Class sweep

- Updated live references in the merged VLM design, Haiku arm, provider-neutral edit note, config-effect findings, both rule files and implementation notes. The R-261 register and note index also reflect the accepted behavior.
- Already correct for this change: `docs/verification.md` (qualified count), `docs/note/R3-vlm-gaps-1a.md` (provider eligibility) and `docs/note/R3-vlm-gaps-1b.md` (reference, memory and qualified concept routes). Decision and task history records the behavior at the time of each decision or attempt.
- The QA follow-up below resolves the original config README scope gap and documents why WP8 consumers protect the three prompt files.

### Research evidence

| Question | Primary evidence | Finding |
|---|---|---|
| Which routes are refused on load? | Raw source, `config.py:11664–11709,12149–12175,15554` and `requirement_runtime.py:1237–1255` | Haiku checks compound limits. Cloud manifest forecasts check the registered demand against finite windows. |
| What may the rewrite judge attest? | Raw source, `merged_vlm_service.py:866–872`, `merged_vlm_edit.py:679`, decision rows and brief | The author checks text under the allowlist and `trust_all`. Imaging attestation has its own configured verifier gates. |
| What did the reviews disclose? | First Sonnet review, `.tmp/cc672-review-sonnet.md` and Integration fix above | F-C through F-F and P3-1 through P3-4 are recorded in the implementation notes. The current test asserts the historical overlay replay for P3-2. C19 remains red pending the full historical byte witness. |

### QA follow-up

| File | Characters before | Characters after | Result |
|---|---:|---:|---|
| `prompts/README.md` | 23621 | 23621 | WP8 byte consumer. Template registration also checked at `tests/unit/test_merged_vlm_equivalence.py:80`. |
| `prompts/vlm/merged-vlm.md` | 16609 | 16609 | WP8 byte consumer. Code-owned system blocks also checked at `tests/unit/test_merged_vlm_contract.py:642`. |
| `prompts/vlm/merged-vlm-equivalence.md` | 7982 | 7982 | WP8 byte consumer. Code-owned system block also checked at `tests/unit/test_merged_vlm_equivalence.py:73`. |
| `configs/README.md` | 264518 | 265028 | Corrected rewrite routing, verifier eligibility and historical replay scope. |
| `implementation-notes.md` | 826906 | 828486 | Added P3-1 through P3-4 with source and test lines. |
| `tasks/R3_CANDIDATE_CHECK_672_TASK.md` | 153940 | 155176 | Updated acceptance handoff. |

`Select-String` in `src/` and `tests/` found the named prompt consumers. `src/image_correction/wp8_evaluation.py:1234–1242` reads and hashes every file under `prompts/` when it builds the implementation closure. Freeze creation binds that closure at line 1856, reload compares it at 2049, and `tests/unit/test_wp8_evaluation.py:2342–2347` asserts rejection after a prompt-byte change. All three prompt SHA-256 values match the pre-edit readings. The prior sweep's stale prompt prose is still present under the byte gate.

Counts use UTF-8 with LF normalization. The QA follow-up files have no entries in `tools/agent-workflow/doc_budgets.json`. Runtime tests, Ruff and mutants were `not_run` for this docs-only follow-up.

### Handoff

- **Current status** — Acceptance-doc follow-up complete under the brief's prompt-byte gate. Changes are uncommitted.
- **What was already done** — Corrected the config README, recorded P3-1 through P3-4, and checked SHA-256 equality on the three WP8-bound prompt files. Character counts are above.
- **What the next agent must do** — PM owns integration and the `applied:` markers. A later prompt-prose update must account for the WP8 freeze digests.
- **What must not be repeated** — Preserve the pinned prompt and YAML bytes in this pass. Reuse accepted runtime evidence and keep C19 red pending the full historical witness.




