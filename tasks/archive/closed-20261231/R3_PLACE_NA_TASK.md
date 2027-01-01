> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLACE-NA: the independent verifier judges placer-`not_applicable` ids

Step 0 (decision 336), read-only. Requirements: R-261 (intent), R-073, R-193 to R-195. Decisions: 130 (bug class), 148, 315, 457, 483, 502. Base: merged tree `a02a7b6f` (T-PLACE in r3-merge `82abd228`). Class: high-risk (verification semantics): pre-mortem plus 2 reviewers by the PM. No runtime code changed in this step.

## Brief header

- **Goal:** for an automatic boxes-mode ADD, a clause the placer wrote `not_applicable` (for example "thêm cái đèn vào góc, không khí ấm cúng") is judged by the independent verifier with `satisfied`, `violated` or `not_applicable`, and the job can end `completed` when that verdict is acceptable. F1 stays closed: the placer's mark never exempts a clause.
- **Done check:** see "Finish line" below.
- **Scope:** `support_assembly.py`, `verification_contracts.py`, `result_gate.py`, `visual_verifier.py`, `observation_verify.py`, `prompts/vlm/verify.md`, `placement_verification.py`, `candidate_coordinator.py` (facts only), `config.py`, five profiles, tests, docs. Not the planner, the editor, or the count route.
- **Run limit:** CPU only; no GPU, model, network or paid call.
- **Trivial:** no.

## 1. Trace (file:line, merged tree)

| Stage | Where | What happens |
|---|---|---|
| Written by the placer | `observation_audit.py:102-105`, `:117-120` | answer "not applicable to an image" maps to `NOT_APPLICABLE` + observation type `NOT_APPLICABLE`; `audit_plan.py:275-278` forces the pair. Prompt `prompts/vlm/audit-plan.md:20,64` |
| Assembled into the plan | `observation_audit.py:692-727` | status copied to the plan; each NA gets an open question; with no violated row the recommendation is `review` (`:722-727`); with a violated ADD row the NA row stays in the plan |
| Frozen upstream | `support_assembly.py:545-552` | `FrozenRequirement(applicable = status is not NOT_APPLICABLE)`; `correction_pipeline.py:297-309` refuses a pipeline whose applicability differs from the reviewed plan |
| Shown to the verifier | `visual_verifier.py:1162-1168` | the frozen requirement rows (with `applicable`) go into the prompt; the schema is `VerificationPayload` (all four statuses allowed by the enum) |
| Verifier answers, protocol `observation_first_v1` (profile `verification.protocol`, `configs/dev.yaml:7`) | `observation_verify.py:585-596`, answer sets `:90-100` | an inapplicable row is NOT ASKED: the application writes status `not_applicable` with the fixed evidence "Reviewed as not applicable to this candidate."; the answer sets have no not-applicable option at all |
| Verifier answers, protocol `full_payload_v06` | `prompts/vlm/verify.md:12-14` | the model may use NA "only when real applicability conditions fail" |
| Contract | `verification_contracts.py:294-299` | applicable and NA is refused; inapplicable and not NA is refused. `result_gate.py:517-520` repeats it |
| Result gate | `result_gate.py:335-336,359-360,464` | only mandatory AND applicable rows must be satisfied: an inapplicable row is exempt (the exemption F1 closed for the placement) |
| Placement judge | `placement_verification.py:274-296`, `CheckFacts.placer_not_applicable` (`:121`, built `:368`) | every plan id is required and must be `satisfied`; a placer-NA id the report does not confirm gives `placement_verification_unconfirmed_not_applicable` |
| Independence | `verification_contracts.py:352-372`; `placement_verification.py:254-266` | `verification_trust`: `trust_all` is always trusted, `model` trusts unless `same_model`, `provider` needs another provider. The placement judge ignores the scope: it refuses `relation == same_model`, a non-independent or replayed report, and any member whose normalised model id equals a placing model |

Consequence (verified by reading, no live run): in the real pipeline a placer-NA id is frozen inapplicable, so under `observation_first_v1` the id is never put to the verifier; the "verifier's" NA is application text. Round 2's `satisfied` path is unreachable end to end; the job always ends with the round-2 reason.

## 2. Gap table

| Clause (placer says NA) | Current behaviour | Evidence | Gap |
|---|---|---|---|
| "cozy mood" next to "add a lamp" | frozen inapplicable; report NA (application-written); judge: `unconfirmed_not_applicable`; ends `completed_unverified` | `support_assembly.py:549`, `observation_verify.py:589-596`, judge `:295` | over-refusal: R-261 intent lost for a non-visual clause |
| "no plant" (negative) | same path; refused (fail closed) | F1 tests, `test_placement_verification.py` per-kind test | none today; must stay refused after the change even if the verifier says NA |
| "and a plant" (second entity kind) | refused | same | must stay refused; verifier `violated` or NA refuses |
| "a red lamp" (attribute) | refused | same | must stay refused unless the PM puts `attribute` in the list (Q3) |
| "two lamps" (count) | refused; the count is attested only by the R-073 route | `candidate_coordinator.py` count order | never accepted as NA |
| identity / relation / event | refused | same | never accepted as NA |
| verifier NA on an id the placer called applicable | contract refuses (`:296`) | `verification_contracts.py:296-297` | keep: verifier NA is only possible on a placer-NA id |
| same-model verifier (`trust_all`, decision 483) says NA | judge refuses (`REASON_NOT_INDEPENDENT`) | `placement_verification.py:261,264` | keep |
| Non-placement jobs (human flow, F4 child, generation) | placer NA stays exempt (decision 148) | `result_gate.py:335` | unchanged |

## 3. Unknowns and failure modes

How this could fail:

- the placer's mark acting as an exemption again (F1 by another door);
- a lazy or wrong independent NA letting "no plant", "red" or "a second lamp" pass;
- the open flag forged, or a stale registry reused across jobs;
- prompt revision and frozen-registry changes moving hash-bound pins and stored evidence;
- the verifier anchoring on the placer's claim;
- a protocol (`observation_first_v1`) that cannot express NA for a row.

Questions, ranked by impact (each with a proposed answer):

1. **Which independent NA verdicts may count?** Recommend: only when the id is placer-NA, its ledger kind is in a profile list `post_edit_verification.not_applicable_kinds` (required, every committed profile, today `[global]`), the verifier is the independent listed one, and its evidence is non-blank. Example: "add a lamp, cozy mood", `mood` kind `global`, placer NA, Haiku NA with evidence "a mood is not a visible object" -> `completed`. Example: "add a lamp, no plant", `plant` kind `negative`, placer NA, Haiku NA -> refused `placement_verification_unconfirmed_not_applicable` (kind not listed); Haiku `violated` -> refused too. The placer's mark alone never changes the outcome.
2. **Under `trust_all` with the same model, does an independent NA count?** Recommend no. Example: `verification` = `local/qwen35-2b` with `trust_all` (decision 483: relation `same_model`) reports NA for the mood -> `placement_verifier_not_independent` (`placement_verification.py:261,264`); the same report from the listed `claude/claude-haiku-5-5` arm -> counts. `trust_all` only marks the evidence trusted for the result gate; it never makes a same-model verdict independent for the placement.
3. **What kind does the ledger planner give "ấm cúng"?** Unverified assumption: `global`. `attribute` is possible. Recommend: before code, read the kinds the requirement planner produced for 5 stored mood and style phrases (R3 run evidence, no new call); if they are `attribute`, ask the PM, because F1 named attribute ("red") as a clause that must not pass by NA. Example: kind `attribute` not in the list -> the mood job stays unverified (safe default).
4. **Where does the verifier get to answer NA?** Recommend a third frozen state, created only for an automatic boxes-mode placement: a placer-NA id is frozen `applicable=True` with a new flag `placer_not_applicable=True` (open); every other job freezes as today. The contract, the result gate and `observation_first_v1` then allow NA on open rows only (an extra answer "not applicable to an image" in that row's enum). Alternative: a separate second verifier call on the open ids only (one more paid call per such job, and a second report to bind). Recommend the first (one verification, one report). Example: open row, verifier `satisfied` -> counts; NA -> kind rule (Q1); `unverifiable`/missing -> refused.
5. **Blind or disclosed?** Recommend blind: the prompt rows show `applicable: true` and never the placer's claim (no anchoring); the new flag is excluded from the prompt dump. Cost: `prompts/vlm/verify.md` revision `VERIFY_V06` -> `V07` (a sentence for open rows), which moves the verify prompt hashes and the settings pins again. Ask the PM to approve the revision bump.

## 4. Plan

Invariant (fail-closed allowlist, decision 130): `verified=True` implies, for every stored-plan id, exactly one report entry and either (a) `satisfied`, or (b) `not_applicable` where all of: the id is placer-NA in the stored plan, its ledger kind is in `not_applicable_kinds`, the row was frozen open, and the evidence is non-blank; plus P3-P6 of decision 502 unchanged (listed, independent, outside the placer set, live, full gate pass, preservation all passed). Anything else, unknown status, missing, duplicate, forged flag, unlisted kind, is a closed reason and never a pass. The kind is read from the stored ledger, never from the plan, the prompt or the report.

Steps (two task-file lines each when built):

1. Config: `not_applicable_kinds` in `PostEditVerificationSettings`; subset of `RequirementKind` values, no duplicates; required in the five profiles (`[global]`); a missing, unknown or duplicate entry is refused; an empty list is valid and means no NA verdict is ever accepted.
2. `FrozenRequirement.placer_not_applicable` (default false, only with `applicable=True`); `support_assembly.py` sets it for an automatic boxes placement; `correction_pipeline.py:297-309` accepts exactly that pair; frozen registries and stored evidence carry it.
3. Contract and gate: `verification_contracts.py:296-299` and `result_gate.py:335,359,464,517-520` treat an open row as applicable, NA allowed; an open NA is exempt for the gate only (the placement judge decides acceptance).
4. Verifier: `observation_verify.py` adds the NA answer to open rows only; `prompts/vlm/verify.md` V07; the dump to the prompt omits the flag.
5. Judge: `check_facts` collects per id status, kind and evidence presence; `judge_placement_verification` applies the allowlist above; reasons: keep `placement_verification_incomplete` (missing, duplicate, violated ordinary id) and `..._unconfirmed_not_applicable` (open id not confirmed or NA of a kind not listed).
6. Docs once: `R3-auto-add.md`, `architecture.md`, `configs/README.md`, `implementation-notes.md`, this file.

Tracked tests (attempt 1, from the F1 sibling forms and the catalogue):

- negation: "no plant" NA by placer, Haiku NA -> refused (kind); Haiku `violated`/`unverifiable` -> refused;
- quantity: "two lamps" NA with NA verdict -> refused (count never listed); count route untouched;
- second kind: "and a plant" entity NA + NA verdict -> refused;
- attribute: "red lamp" NA + NA verdict -> refused with the default list;
- identity binding: report NA for an id the placer called applicable -> contract refuses; unknown, duplicate or missing id -> incomplete; verifier model equal to the placer (case, width, spacing variants) with an NA verdict -> `not_independent`; `trust_all` same model NA -> `not_independent`;
- cozy mood: verifier `satisfied` -> `completed`; NA with evidence and kind `global` -> `completed`; NA with blank evidence -> refused;
- forged flag: stored plan applicable but registry open -> pipeline refuses; registry applicable but plan NA -> placement judge refuses;
- non-placement jobs freeze exactly as before (golden pins unchanged for them);
- both protocols: `observation_first_v1` row enum has the NA answer on open rows only; `full_payload_v06` accepts it;
- coordinator end to end: mood job completes only with the listed independent verifier; every other variant ends G17 with a named reason.

Hypothesis property: for drawn ledgers (kinds, placer statuses including invented ones), report maps (statuses, omissions, duplicates, blank evidence), and lists of accepted kinds, `verified` implies the invariant above, checked against an oracle written without the judge's control flow; the profile `explore` run by reviewers.

Configuration impact: new required key `review.automatic_add.post_edit_verification.not_applicable_kinds` (schema `PostEditVerificationSettings`, five committed profiles, override test with `[global, attribute]`, refusal tests for missing, unknown kind, duplicate, non-list). Retained literals: the answer label "not applicable to an image" (protocol-bound, reuses the planner's label); the status `not_applicable` (protocol-bound). No new model, call, timeout, path, device, worker or budget; no extra paid call (one verification as today). Hashed scopes moved: config digests (five profiles), frozen registries, verify prompt revision/hash: the pins in `test_auto_reference_off_golden`, `test_call_limit_null`, `test_vlm_provider_neutral`, `test_object_fit_config` and any prompt-hash pin are recomputed once with each test's own procedure.

Size: about 150 source lines (judge 40, contracts/gate/assembly 40, verify protocol 40, config 25), about 400 test lines, 5 profile edits, 5 docs; one attempt, one fix round.

Finish line (checkable):

1. All new and edited tests pass through `test_slot.py` with `-n 2`; the property passes under `--hypothesis-profile=explore`.
2. The "cozy mood" coordinator test completes with the listed independent verifier and ends G17 for each refusal variant above, each with its named reason.
3. 3 to 5 mutants killed: kind check dropped, placer-NA treated as exempt, open flag not required, blank evidence accepted, `trust_all` same model accepted.
4. Pins recomputed with each test's own procedure, digest lines only; configuration audit rows complete; `ruff check` and `ruff format --check` clean; one mypy on the changed modules.
5. `test_automatic_gate_sweep.py` (from r3-auto-gaps) passes against the tree.

`not_run` in this step: all code, tests, mutants and the sweep (Step 0 is read-only); no live verifier call is planned (doubles only, labelled).

## Steps (go received; Q1-Q5 answered by the PM)

1. **Q3 evidence (read-only, done):** no stored ledger or fixture under `runs/` or `tests/` carries a mood clause with its kind; `tests/unit/test_concept_mentions.py:347` is a concept-mention test only. The planner prompt (`requirement_planner.py:1506-1511`) lists "style" under both `attribute` and `global`, so a mood phrase may arrive as `attribute`. Decision: `attribute` is never widened; if a live ledger types a mood phrase `attribute`, the placement stays `completed_unverified` (residual over-refusal for the next live round to measure). The planner is unchanged. Unit tests use both kinds.
2. **Trace correction:** `RegistryResolvedPlacement` is minted for an F4 child (`reviewed_authorizations.py:729`) and for an automatic ADD (`:885`), so its type cannot tell them apart. A registry-minted `automatic` flag on it (False for F4) is the discriminator; `CorrectionPipelineInput.automatic_placement` carries it into the frozen job.
3. **Design:** `FrozenRequirement.placer_not_applicable` (applicable row, plan status NA, automatic boxes only); `CorrectionPipelineInput` validator; gate coverage accepts NA on a flagged applicable row only; verifier request rows carry `placer_not_applicable` and `offer_not_applicable` (kind in the profile list, flagged or not); the observation protocol adds one NA answer on offered rows and maps an NA on a non-flagged row to `unverifiable`; the judge accepts an NA verdict only under the Q2 conditions; the coordinator refuses an unjudged open NA in a pass.

4. **Progress (source edits done, uncommitted):** `config.py` (`not_applicable_kinds`, validator refuses unknown, duplicate, `negative`, `count`), five profiles (`[global]`), `placement_verification.py` (policy field, `CheckFacts.kinds/evidence/frozen_open/automatic_boxes`, `_accepted_not_applicable`, record key `accepted_not_applicable` only when non-empty), `verification_contracts.py` (`FrozenRequirement.placer_not_applicable`, contract check), `result_gate.py` (coverage), `correction_pipeline.py` (`automatic_placement`, validator, `_withheld_kwargs` adds `placer_not_applicable_ids`), `placement_authority.py`/`reviewed_authorizations.py` (`automatic` minted True for automatic ADD only), `support_assembly.py` (flags from authority), `visual_verifier.py` (`placer_not_applicable`/`offer_not_applicable` row fields, shape validator, flag hidden from the V07 dump, observation offer), `observation_verify.py` (`NOT_APPLICABLE_ANSWER`, offered schema, NA on a non-flagged row -> unverifiable), `visual_composition.py` (`PipelineVisualVerifier._open_rows`, `_not_applicable_kinds`), `candidate_coordinator.py` (policy kinds, `frozen_open`/`automatic_boxes` facts, `_answered_open_not_applicable` pass guard), `prompts/vlm/verify.md` V06->V07 plus `expected_header`, `prompts/README.md`.
5. **Next:** fix the 32 existing tests that fail because `CheckFacts`/policy now need the new facts (helpers `check_facts()` in `test_placement_verification.py`); then the new tests in the PM order (pre-mortem rows, Hypothesis property, F1 sibling forms), pins, mutants, sweep, ruff/mypy, docs, audit rows, cleanup of `.tmp/place-na/`.

6. **Progress 2 (tests done):** `tests/unit/test_placement_na.py` (75 tests: pre-mortem rows 1-17 incl. named P1/P2/P7/P9/P11/P16, properties, F1 sibling forms, coordinator end to end) and the extended oracle in `test_placement_verification.py` pass; `--hypothesis-profile=explore` passes. The new coordinator test found a missed consumer: `automatic_review._frozen_flags` refused an open row answered `not_applicable` (excluded the candidate as `report_unverified`); fixed (open rows exempt from that equality; ranking still counts them unmet). Focused run (6.2k tests): only the 19 pin tests fail; pins recomputed with `.tmp/place-na/pins.py` (reduced-payload proof reproduces every old pin). Next: apply the pins, mutants (`mutate.py`, `mut_run.sh`), sweep, ruff/mypy, docs, audit rows, cleanup.

7. **Result (attempt 1, uncommitted):** tests, pins, mutants, sweep, lint and docs done. Commands (all through `test_slot.py`, `-n 2`, via `.tmp/place-na/run.sh`): `test_placement_na.py` 75 passed; `test_placement_na.py` + `test_placement_verification.py` + `test_placement_verification_coordinator.py` + correction pipeline + `test_automatic_add_config.py` + `test_automatic_coordinator.py` + `test_visual_composition.py` 436 passed (after format and the protocol edit); the focused set (49 `test_automatic_*`, placement, fix282, candidate, visual, support, missing-object, reviewed, vlm, object-fit, call-limit, correction, editor-placed, result-gate, observation files) 6246 passed, 21 failed (19 stale pins, now recomputed and green: 841 passed with `test_placement_replan.py`; 2 errors were a basetemp collision with a concurrent run, green on rerun); verify-prompt consumers (count, edit-batching, global-structure, generation-verification, visual-composition) 1586 passed; `--hypothesis-profile=explore` on the properties 11 passed. Sweep: `test_automatic_gate_sweep.py` copied from `r3-auto-gaps` into a scratch dir, 6 passed against the tree, copy deleted, not committed. `ruff check` on `src/image_correction` and the 11 changed/new test files: `All checks passed!`. `ruff format --check` (same scope): `434 files already formatted`. One `mypy` (strict, `files = src/image_correction`) on the 13 changed modules: no error in `src/` (the first run found the `VisualVerifier` protocol lacking `placer_not_applicable_ids`; fixed); the only messages are for `tests/unit/test_placement_na.py` when it is passed explicitly (cross-test imports `import-not-found`, not part of the project mypy scope).
   **Pre-mortem rows:** 1 `test_p1_...`, 2 `test_p2_...` (parametrized over kinds), 3/13/14 `test_row_3_13_14_the_answer_token_is_exact_...`, 4/5 `test_row_4_and_5_...` + `test_rows_4_5_the_schema_refuses_...`, 6 (kind parametrization), 7 `test_p7_...` (three), 8 `test_row_8_...` (judge, observation), 9 `test_p9_...`, 10 `test_row_10_...`, 11 `test_p11_...` (four: judge, contracts, pipeline input), 12 pins + config tests, 15 `test_row_15_...`, 16 `test_p16_...`, 17 `test_row_17_...`; coordinator end to end: listed kind completes with `accepted_not_applicable`, unlisted kinds, blank evidence, same-provider `trust_all` and the unjudged-open-NA pass guard end `completed_unverified`.
   **Mutants** (scratch copy `.tmp/place-na/mut`, `test_placement_na.py` + `test_placement_verification.py`, `-x`, `-n 2`): M1 kind check dropped killed (2 failed); M2 placer-NA exempt (final check removed) killed (2 failed); M3 open flag not required killed (1 failed); M4 blank evidence accepted killed (2 failed); M5 non-`different_provider` (`trust_all`) accepted killed (2 failed). All 5 killed; none survived.
   **Real finding of the new tests:** `automatic_review._frozen_flags` (a consumer the Step 0 trace missed) excluded an open row answered `not_applicable` as `report_unverified`; fixed with a 3-line exemption (open rows only), covered by the coordinator tests.
   **Q3 evidence:** step 1 above; unit tests cover `global` (passes) and `attribute` (refused unless the profile lists it).
   **Pins recomputed** (each test's own procedure, digest lines only, reduced-payload proof reproduces every old pin): `test_auto_reference_off_golden.py` (dev, linux-h200, correction.example), `test_object_fit_config.py` (same three), `test_vlm_provider_neutral.py` (8 compositions), `test_call_limit_null.py` (7 stacks). `PINNED_FILES` overlays and the verify-prompt consumers did not move. No prompt-hash pin exists for `verify.md`.

### Configuration audit (T-PLACE-NA)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Which ledger kinds the verifier may judge `not_applicable` | `correction.review.automatic_add.post_edit_verification.not_applicable_kinds` | `PostEditVerificationSettings.validate_not_applicable_kinds`: known `RequirementKind` values, unique, no `negative`/`count`; required (R-255) | `[global]` in `configs/dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `evaluation/r3-gen-8gb*.example.yaml` | override: `test_non_default_not_applicable_kinds_reach_the_policy_and_the_verifier` (`[]`, `[global]`, `[global, attribute]`); refusal: `test_a_missing_post_edit_verification_field_is_refused[not_applicable_kinds]`, `test_an_invalid_post_edit_verification_value_is_refused` (None, str, unknown, case, duplicate, `negative`, `count`, int) | Configurable |
| Policy default when the profile gives none (`PlacementVerificationPolicy.not_applicable_kinds = frozenset()`) | policy dataclass | `__post_init__`: frozenset of str, no `negative`/`count` | nobody (never a deployment choice) | `test_p11_the_judge_defaults_to_no_accepted_ids_for_a_pre_change_state`, `test_row_4_and_5_a_policy_listing_a_negative_or_count_kind_cannot_exist` | Safety-bound |
| `_NEVER_EXEMPT_KINDS = {negative, count}` (judge, config, request input, schema) | none (source) | four independent guards | n/a | `test_rows_4_5_the_schema_refuses_an_offer_...`, `test_the_offer_is_never_made_on_a_negative_or_count_row`, property `test_property_no_exemption_leaks_...` | Safety-bound (F1; decisions 309, 316) |
| `_NA_RELATION = "different_provider"` | none (source) | judge | n/a | `test_p9_same_provider_different_model_under_trust_all_is_refused_on_the_na_path`, mutant M5 | Protocol-bound (Q2 PM ruling; a provider-independence fact, not a deployment choice) |
| Answer label `NOT_APPLICABLE_ANSWER` and system text `NOT_APPLICABLE_SYSTEM_TEXT` | none | exact-token enum; padded/case/other tokens refused | n/a | `test_row_3_13_14_the_answer_token_is_exact_...` | Protocol-bound |
| Status `not_applicable` | none | `RequirementStatus` | n/a | contract and gate tests above | Protocol-bound |
| `RegistryResolvedPlacement.automatic`, `CorrectionPipelineInput.automatic_placement`, `FrozenRequirement.placer_not_applicable`, `offer_not_applicable` | none (frozen state, off the wire when False) | `StrictBool`; pipeline validator; registry mint | n/a | `test_p7_...`, `test_p11_...`, `test_the_registry_authority_is_automatic_only_when_minted_so`, `test_support_assembly_opens_a_row_only_for_an_automatic_authority`, mutant M3 | Safety-bound |
| Visible-evidence test `_has_text` (no whitespace/`Cf`-only) | none | judge | n/a | `test_row_15_blank_or_zero_width_evidence_is_refused`, mutant M4 | Safety-bound |
| Models, calls, timeouts, paths, devices, workers, budgets | unchanged | unchanged | unchanged | none added: one verification call as before | n/a (Configuration impact: no new value other than the kinds list) |

`not_run`: no live Haiku/Qwen/editor call (doubles only, labelled); no GPU; no Windows+Ubuntu CI dispatch (PM batches it); full-suite run (worktrees never run it); the pre-change replay of old mutants (none existed); mutants beyond the five; live measurement of how often a planner types a mood phrase `attribute` (residual, next live round).

**Handoff**
- **Current status:** implementation, tests, pins, mutants, sweep, lint and docs complete in the worktree `r3-place-502`, uncommitted (the PM commits). Scratch removed except the small cited reports.
- **What was already done:** config key and five profiles; frozen open state and registry-minted `automatic`; request offer and V07 prompt; observation/full-payload protocol mapping; gate coverage; judge allowlist; coordinator guard; `automatic_review` exemption; 75 new tests plus the extended oracle; pins; docs once.
- **What the next agent must do:** PM review (high-risk: a second fresh reviewer per decision 377), commit, batch the Ubuntu CI run; at the next live round measure how a mood clause is typed (`global` vs `attribute`) and the Haiku arm's `not_applicable` behaviour; decide whether `attribute` should be listed if the over-refusal is frequent.
- **What must not be repeated:** the pin recomputation (done once; the reduced-payload proofs are in the test comments), the Q3 read-only search (no ledger fixture carries a mood clause), the five mutants, and the broad focused run (about 5 minutes, 6246 tests).

## Review 1

Reviewer 1 (Sonnet 5.5), single pass, `140c0830..40d792b9`. Verdict: **no false pass found; no P0-P2. Four P3 residuals/gaps.**

**Probes** (judge level, scratch copy, 15 variants of `na_judge`): baseline mood with listed kind `global`, open row, `different_provider` Haiku, evidence: verified. Refused with a named reason: unlisted kind (entity) `unconfirmed_not_applicable`; row not frozen open; not an automatic boxes job; blank, whitespace and NBSP+ZWSP evidence; NA plus a violated object row `incomplete`; NA on the object row (placer applicable) `incomplete`; q1 not placer-NA `incomplete`; `same_model` and verifier in the placer set `not_independent`; `same_provider_different_model` (trust_all) `unconfirmed_not_applicable`; empty kinds list; `unverified` policy. All as the PM rulings require. Tests: 1250 passed in the 11 new/changed/pin files (`test_slot.py`, `-n 2`); Hypothesis `explore` on `test_placement_na.py` + `test_placement_verification.py` 173 passed.

**Findings**

| # | Sev | file:line | Probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| N1 | P3 | `placement_verification.py:_has_text` (about line 347) | evidence `U+3164` (Hangul filler) and `"."` | `verified=True`. Only whitespace and `Cf` count as blank, so an invisible Lo/So filler or bare punctuation is "visible evidence" | The non-blank condition is weaker than "shows a reason"; a lazy verifier that writes a filler passes. No false pass beyond the accepted NA-verdict-not-interpreted residual | Require at least one letter or digit (`char.isalnum()`), keeping the whitespace/Cf test | reproduced |
| N2 | P3 | `placement_verification.py:_accepted_not_applicable` | reasoned from `verifier_facts` and the merged escalation | The NA path checks only the report-level `relation == different_provider` and that no member is a placing model. In a merged Haiku escalation whose local member is another local model (listed by the admin), an NA that the local member wrote counts although it is the placer's provider | Needs the admin to list a second local verifier; committed profiles list Haiku only (member not listed -> `not_listed`), so unreachable today | Also require every member's provider differs from the planner provider | reasoned |
| N3 | P3 | `candidate_coordinator.py:1344-1349` | mutant M1 (drop the `_answered_open_not_applicable` clause of the pass block) | Survived: `test_placement_na.py` (75), the 3 coordinator suites and `test_count_attestation.py` (205 total) still pass. The helper is unit-tested but the pass-block use is not | Defence in depth only: G17 already ends an unjudged placement and the editor-placed policies reject NA; no reachable false pass found | One coordinator test with an open NA and `placement_verification=None` (non-boxes job) that must not reach `COMPLETED` | reproduced (mutant survived) |
| N4 | P3 | `prompts/vlm/verify.md` V07, `candidate_coordinator`/judge | reasoned | Accepted residual named by the PM: NA text is not interpreted, and the planner prompt lists "style" under `global`, so a visible clause ("in watercolor style") typed `global` and dismissed by the placer is offered the NA answer; a verifier error there passes without a visual check. Two models must err | Measure in the live round (rate of NA on visible `global` clauses); consider requiring the placer-NA kind list to be `[global]` only for clauses with no visual noun | none now | reasoned |

**Clean (checked):**
- `automatic_review._frozen_flags` exemption: it only skips the applicability-equality error for ids the registry marks open; a status other than NA already passed that test, other rows still raise, and ranking counts the open row as unmet. It cannot pass a candidate whose other row is `report_unverified`; it is a ranking function, not a pass path. Mutant M2 (exemption removed) killed (2 failed).
- Observation protocol: an NA on a non-flagged row is read as `unverifiable` (mutant M3, remap removed, killed: 1 failed); `negative`/`count` rows are never offered (four independent guards: config, policy, request model, schema); edits may name only violated or unverifiable rows (`audit_plan.py:713-745`), so the added object cannot be an NA row.
- Config: key required in all five profiles (`grep`), unknown, duplicate, `negative`, `count` and non-list values refused, empty list valid (nobody), `[]`/`[global]`/`[global, attribute]` override test present.
- Contracts/gate: an open row may read NA only for coverage; the pass needs the judge (coordinator G17 plus the guard); the pipeline refuses a flag without `automatic_placement` or without a plan-NA row; the verifier prompt dump hides `placer_not_applicable` (blind), the offer is uniform across the listed kind.
- Docs and pins: `prompts/README.md`, `R3-auto-add.md`, `architecture.md`, `configs/README.md`, `R3-config-effect-findings.md` match the code; no other consumer of the `VERIFY_V06` header; recomputed pin tests pass. `docs/verification.md` does not mention the verifier-NA path (nonblocking).

| Dimension | Result |
|---|---|
| Listed kind only / non-open / same-provider / placer-set / blank evidence / mixed NA+fail / count and object rows | clean (probes above) |
| `automatic_review` exemption | clean |
| Config (missing, invalid, empty, profiles, override) | clean |
| V07 prompt and protocol mapping, NA from a provider that never saw the row | clean for committed profiles; N2 residual |
| Tests and mutants | M1 survived (N3); M2, M3 killed |
| Docs and pins | clean |

Not run: `ruff`, `mypy`, the full suite; no live call. Scratch removed.

## Review 1 delta

Reviewer 1 (Sonnet 5.5), `git diff 40d792b9..f76ff1aa` (`placement_verification.py`, `test_placement_na.py`, this file). **PASS: N1, N2, N3 fixed; no regression; no new finding.**

| Item | Result | Evidence |
|---|---|---|
| N1 `_has_text` (`placement_verification.py:352-358`) | fixed | Needs a char of category `L*`/`N*` outside `_IGNORABLE_LETTERS` (U+115F, U+1160, U+3164, U+FFA0, the four Default_Ignorable `Lo`; the other ignorable code points are `Cf`/`Mn`/`Zs`, already dropped). Dot, punctuation, symbols, the four fillers, bare combining marks, format-only and mixes are refused (11 tests). Vietnamese, Thai, digit-only `7` and `". ㅤ mood"` are accepted (4 tests); precomposed Vietnamese letters are `Ll`, Thai consonants `Lo`, so no real script is refused. Braille blank U+2800 is `So`, so refused. reasoned + tests |
| N2 member check (`:379-383`) | fixed | `member[0] == verifier.planner[0]` compares provider ids (`Identity = (provider, model)`), applied to every member including the primary. Haiku (anthropic/claude) beside a `local` planner still verifies; a merged `(HAIKU, ("local", "qwen35-7b"))` is refused for NA but still verifies for the satisfied path; a `gemini` second member verifies. No legitimate different-provider verifier is refused. tests `test_n2_*` |
| N3 guard test | fixed | `test_n3_..._blocked_by_the_guard_alone` runs without a frozen planning artifact so G17 and the 502 condition stay out of the way. Mutant M1' (guard clause replaced by `False`, scratch copy) is now KILLED: 1 failed, 91 passed in `test_placement_na.py` |

Run (`test_slot.py`, `-n 2`): `test_placement_na.py` + `test_placement_verification.py` + `test_automatic_mode.py` = 256 passed. **`tests/unit/test_automatic_gate_sweep.py` does not exist in this tree**: it is only in commit `a7f5f3e2` (R3-AUTO-GAPS), which is not an ancestor of `f76ff1aa`, so the sweep is `not_run` (file absent). I ran `test_automatic_mode.py` (the human-exit tests) in its place; it is not that sweep. `ruff`, `mypy`: `not_run`. No git writes; scratch removed.

Research evidence (source-verified, merged tree `a02a7b6f`, no external API involved): every claim in section 1 comes from the file:line cited; `observation_verify.py:589-596` and `:90-100` were read directly. Unverified: the ledger kind of mood clauses (Q3); the real Haiku arm's behaviour on an NA answer (no live call).

## Round 2 (QA feedback: three P3s, one bug class: an NA accepted on weaker evidence than intended)

- **Findings:** N1 `_has_text` took `.` or U+3164 as evidence; N2 only the primary verifier had to be a different provider; N3 no coordinator test killed M1 (guard removed).
- **Fix:** `placement_verification.py`: `_has_text` needs one `L*`/`N*` character outside `_IGNORABLE_LETTERS` (U+115F, U+1160, U+3164, U+FFA0: the `Lo` Default_Ignorable_Code_Point set of DerivedCoreProperties.txt; `protocol-bound`, no per-language rule). `_accepted_not_applicable` also refuses a member whose provider equals the planner's provider (fail closed). No new config value, no digest change, no re-pin; no behaviour text changed outside this file, so no other doc edit.
- **Tests (`test_placement_na.py`):** `test_n1_evidence_without_a_visible_letter_or_digit_is_refused` (11 forms: dot, punctuation, symbols, U+3164, U+115F, U+1160, U+FFA0, combining marks, Cf only, filler plus space, punctuation plus filler); `test_n1_real_evidence_in_any_script_still_counts` (Vietnamese, Thai, digit, letter after filler); `test_n2_every_merged_escalation_member_must_be_a_different_provider`; `test_n3_a_pass_holding_an_open_not_applicable_is_blocked_by_the_guard_alone` (unseeded job: no G17, only the guard decides). `test_placement_na.py` + `test_placement_verification.py` via `test_slot.py -n 2`: 190 passed.
- **Mutants (scratch copy, `-x`, focused):** M1 guard removed: killed by N3 (the old coordinator tests passed it, which was the gap). M2 `_has_text` back to the old rule: killed (dot, symbols). M3 `L*`/`N*` without the ignorable set: killed (U+3164, U+115F). M4 no member-provider check: killed by N2.
- **Checks:** `ruff check`: `All checks passed!`; `ruff format --check` (both changed files): `2 files already formatted`; mypy on `placement_verification.py`: `Success: no issues found in 1 source file`.
- **Not run:** `test_automatic_gate_sweep.py` (brief limited the run to the changed test files; the change only narrows what counts as evidence); full suite; live calls. The whitespace-only `ruff format` edit came after the 190-test run.
