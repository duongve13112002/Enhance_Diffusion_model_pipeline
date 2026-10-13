# N087: too many or too few objects (count surplus and deficit) in generation and editing

Head `4766b65b`, branch `r3-batch-20261011`. Research only (brief R3-COUNT-SUPPORT-RESEARCH); no code changed, no test or model run. Evidence classes: **documented** (doc or requirement text), **code** (code inspection), **CPU test** (a committed CPU test exists; not re-run here). Nothing here is `live` evidence.

## Summary (plain language)

The user asked: if the prompt (or enhanced prompt) asks for 5 objects and the image has more or fewer, is that supported?

- **Too few (deficit):** partly supported. The count is checked as a yes/no judgement by the VLM. A generated image with the wrong count is never reported as passed. Recovery is only "add the missing ones" (automatic ADD, up to any number, placed by VLM boxes). That result always ends `completed_unverified` because the final count is not attested.
- **Too many (surplus):** (pre-F2 state; F2 now removes a typed exact surplus, see [the F2 section](#surplus-remove-k-of-f2-decision-295-r3-count-remove-code-and-cpu-test)) detected at most as a failure, not fixed. There is no step "remove k extras to reach N". The ADD path refuses a surplus (`placement_count_inconsistent` / `nothing_to_add`). The generic remove edit targets every instance of the noun and needs a human plural approval that automatic mode refuses.
- **Nothing is retried with a new seed** after a wrong count. Generation relies on best-of-n ranking; otherwise the job ends `not_completed` (count judged wrong) or `needs_review` (count not judgeable).
- The verifier never reports a number or a direction ("saw 7, wanted 5"). It gives one generic answer for any count, so surplus and deficit are treated the same until the ADD planner counts boxes.
- Enhancement cannot change a count: a rewrite whose COUNT items differ from the original is dropped and the plain prompt is used. Counts always come from the original prompt's ledger.

## Support matrix

| Flow | Deficit (fewer than N) | Surplus (more than N) |
|---|---|---|
| **Generation only** | Verified by the VLM against the original ledger. Mandatory COUNT `violated` gives `not_completed`; `unverifiable` gives `needs_review`. No reseed; best-of-n ranking prefers candidates with more satisfied mandatory checks. (`result_gate.py` `_apply_result_gate`; `generation_pipeline.py:767-855`; `generation_acceptance.py:1038-1069`.) Code, documented, CPU test (gate level). | Same as deficit: the same generic answer, same end states. A surplus is indistinguishable from a deficit. `observation_verify.py:43-57,86-103`. Code. |
| **Generate + correct** (`after_generation`) | The correction audit may plan `add_missing_object`; automatic ADD adds exactly the derived number (`DELTA`/`UNQUANTIFIED` add n; `TOTAL` adds N minus visible). Placement by VLM boxes, chunks of 64, 1 to 999 in digits/words, no product cap (R-195, R-248, decision 278/282). End state `completed_unverified` (G17, R-073). `add_counts.py:308-323`; `observation_audit.py:4020-4075`; `candidate_coordinator.py:~825-870`. Code, documented, CPU test. | No removal by count. A TOTAL reading with visible >= N gives `review`, then `placement_count_inconsistent` / `automatic_add_count_mismatch` (terminal in automatic mode, review otherwise); an ORDINAL with visible >= N gives `nothing_to_add`. A planner `existing_object` + `remove` proposal builds `selection: "all"` (`observation_audit.py:~679`); automatic mode refuses it with G29 `automatic_plural_approval_unavailable` (`correction_review_operator.py:~1432-1441`), so the job fails before any editor call. Code, CPU test (G29 table). |
| **Editing** (user instruction) | "Add 3 X" = 3 more (DELTA), "make it 5 apples" with 3 visible = add 2 (TOTAL) via the same ADD grammar (decision 282). Edit rounds may retry only an allowlisted reason (`edit_rounds.py:1-80`). Final count not attested, so `completed_unverified` in automatic mode. Code, CPU test (grammar); live `not_run`. | "Make it 5 apples" with 7 visible: ADD refuses (`review`/count mismatch). "Remove one of the cups": the edit planner only knows scope `existing_object`, operation `remove` (`observation_audit.py:125-145`), with no numeric field; SAM selection is `all` and needs human plural approval (`support_assembly.py:805-894`). Human review mode can remove all instances or a human-approved candidate set; choosing exactly k is a human choice. Automatic: failed (G29). Code. |

Editor capability: `EditorCapabilities` (`editor_contracts.py:408-470`) has mask/reference/canvas fields and no operation-kind field. Remove and add are compiled into instruction text (`edit_compiler.py` `EDIT_INSTRUCTION_V06`), so no editor (FLUX.2, Qwen, SDXL, Gemini) declares "can remove" or "can add n". Differences are not declared per direction. Code. `docs/editors.md` and `tasks/EDITOR_VLM_RULES.md` give no per-direction remove evidence (grep, documented absence). Remove quality per editor is unmeasured (assumption: weaker than add on mask-less editors).

## Answers to the research items

1. **Planner.** A count is a `RequirementKind.COUNT` item: free text plus `depends_on` to its entity; there is no numeric field (`audit_plan.py:166-175`). The planner prompt asks for "count = quantity" and separate items for quantity words (`requirement_planner.py:1235-1252`). Exact, bounded ("at least 3", "no more than 2") and unquantified forms are all just text; bounded forms get no special semantics in the verifier or ADD grammar (the ADD grammar knows DELTA/TOTAL/ORDINAL/UNQUANTIFIED only). Counts come from the original prompt's ledger; enhancement is accepted only if the COUNT multiset is equal (`prompt_enhancement.py:370-392`, rule `candidate_count_or_negation_differs`; additive mode keeps every original COUNT and adds none, `prompt_enhancement.py:16-24`). Code, documented, CPU test (`test_generation_number_sense.py`).
2. **Generation verification.** VLM per-requirement answers from one generic set; the application maps them (`observation_verify.py:43-57`). The text "count what CANDIDATE shows and compare" (`:86-103`) is the only count instruction. No SAM instance count, no digit cross-check at generation time (the Unicode numeral cross-check belongs to ADD, `add_counts.py`). End state: violated gives `not_completed`; unverifiable gives `needs_review`; Claude Haiku escalation may strengthen the verdict (decision 236). No automatic reseed; only `generator_busy_retries` (`generation_pipeline.py:~2951`) retries, and for capacity only.
3. **Correction.** Deficit by ADD, see matrix. Surplus: no automatic k-extras selection exists. Editors: no per-direction capability.
4. **Editing requests.** See matrix, planned as ADD (deficit) or generic remove (surplus) and, after the edit, only the generic verifier runs (no numeric check; G17 holds the result at `completed_unverified`).
5. **Tests.** Deficit/ADD: `test_fix282_count_reading.py`, `test_fix282_chunking.py`, `test_fix282_multi_kind.py`, `test_fix282_numerals.py`, `test_automatic_add_selection.py`, `test_automatic_add_record.py`, `test_missing_object_placement.py`, `test_quantity_caps_grammar.py`; final-count gate `test_candidate_coordinator.py:1014,1055`; G29 `test_automatic_dispatch.py:166`, `test_automatic_mint.py:265`, `test_automatic_mode.py:200`; surplus refusal `test_fix282_chunking.py:110-117,176`, `test_automatic_add_selection.py:502-505,748`; enhancement count rule `test_generation_number_sense.py`. **Gaps:** no test of a generation job whose candidate has surplus vs deficit objects end to end; no test that an automatic edit "remove k of n" is planned, refused or executed as a count-driven removal; no bounded-count ("at least", "no more than") test; no live (GPU) count run (`not_run`, no GPU/model/network in this brief).

## Gaps ranked by user impact

1. **Surplus is not correctable.** "5 requested, 7 present" ends `not_completed` (generation) or fails/terminal/review (correction); nothing removes 2. High: the common model error (too many objects) has no repair.
2. **No direction or number in verification.** The verifier cannot say "7 seen, 5 wanted", so the correction planner cannot choose ADD or REMOVE, and the audit and the user see only "count violated".
3. **No retry with a new seed/candidate on a count failure** at generation (best-of-n only).
4. **Final count never attested after ADD** (`completed_unverified` always, R-073): a deficit repair cannot reach `passed_automated_checks`.
5. **Bounded counts** ("at least 3", "no more than 2") have no defined semantics beyond VLM judgement.
6. **No per-editor remove/add capability or quality evidence.**

## Fix proposals (propose only; none approved)

| # | Proposal | Requirement / decision | Cost | Evidence it would stale |
|---|---|---|---|---|
| F1 | Count-observation verifier: VLM returns an integer for each COUNT item; application compares (exact, at-least, at-most) and sets direction and delta | R-050, R-246; new decision; extends 282 | New prompt/schema contract, new parser plus Hypothesis tests, one VLM call shape change; Haiku escalation unchanged | `OBSERVATION_VERIFY_V02`/`GEN_OBSERVATION_VERIFY_V01` prompt hashes; verifier A/B and false-pass evidence (R-218) |
| F2 | Surplus REMOVE-k: SAM instances plus VLM chooses k to remove; automatic plural approval for a bounded subset | R-050, R-195 (mirror), decision 282; revisits G29 | New gate, plural-approval path for automatic mode, SAM, editor remove quality tests | Automatic gate table, plural approval evidence, `support_assembly` goldens |
| F3 | Reseed or next-candidate retry on a count-only violation at generation | R-050; generation retry policy decision | Extra generation time and cost against the 40 s p95 target (R-249) | Latency evidence, generation terminal docs |
| F4 | Final-count attestation after ADD via F1 (lifts `completed_unverified` when the count matches) | R-073 | Needs a qualified automatic count verifier (R-073's own condition) | R-073 acceptance, G17 tests |
| F5 | Declare remove/add operation capability per editor and measure it | R-050; EDITOR_VLM_RULES | Capability field plus GPU measurements (8 GB FLUX.2 only, decision 280) | Capability goldens, editor docs |

## Numeral reading of F1 (decision 295, R3-COUNT-FIX attempt 3; code and CPU test)

The application, not the verifier, reads N from the requirement text (`count_observation.application_count`): digits and Han numerals (`add_counts.numeral_values`, decision 282, token by token) plus English words 1..999 (`observation_audit.english_numeral_reading`, decision 278 grammar: "three", "twenty one", "twenty-one", "a hundred and one"). N is typed only when every numeral is readable and all agree.

- **Unreadable, never guessed (no N):** ordinals, words above 999, words mixed with digits ("twenty 1"), broken hyphen numerals ("three-legged"), non-ASCII spellings of numeral words (fullwidth), multiplier words (dozen, pair, couple, score, twice, thrice, double, triple, half, times).
- **I2 (contradiction):** every numeral a reader can read counts on its own (`read_numerals`); an unreadable part never hides it. Any readable numeral that differs from the observed count or the reply's number demotes `satisfied` to `unverifiable`, whatever the reply's form: "3 mugs on the first shelf" counted 7 and "at least 3 mugs" counted 5 are unverifiable (fail-closed; a lenient form with a numeral stands only at that exact number).
- **I1 (F4 attestation):** the form and N of an attestation come from the closed decision-278 exact count grammar (`observation_audit.exact_count_total`, location tail only on a ledger entity), never from the reply; the reply can only refuse. Comparators, negation and other languages ("fewer than 2", "not two", "höchstens 2") never attest.
- **I3 (F4 allowlist):** the counted noun phrase must be the whole certified nominal of the recorded text of an ENTITY the COUNT item is bound to by id (`depends_on`; `trusted_count`). An unbound count or any other noun ("2 apples removed", "missing", "short", "apiece") never attests.
- **Limit:** word numerals of other languages ("drei", "ba", "пять") are not read: the count stays untyped (no F3 reseed, no F4 attestation, a comparable form without N is unverifiable). "One" as a pronoun ("two cups and the red one") reads as a second numeral, so the text is untyped and a stated number is contradicted: stricter, never a false pass (residual G3).

## Surplus REMOVE-k of F2 (decision 295, R3-COUNT-REMOVE; code and CPU test)

The "too many" gap above is now fixed in automatic mode when `correction.review.automatic_count_removal.enabled` (on in every shipped automatic profile). Nothing here is `live` evidence.

- **Trigger (fail closed):** T1: a COUNT item whose exact total N the application reads (I1) on a bound entity (I3), with SAM finding M > N instances: `observe_count` typed SURPLUS, k = M - N. T2 (edit flow, for example "remove one of the cups"): only the closed English form `<remove|delete|erase|take away|take out|get rid of> <numeral> [of [the]] <SAM noun>` with 1 <= k < M. Any other wording, a total-like phrase ("keep 1 cup", "make it 5 apples", "all but one"), lenient, relative, untyped or negative count never removes. "Make it 5 apples" removes only through T1.
- **Plan:** the edit call (`OBSERVATION_AUDIT_EDIT_V02`) asks `remove_count`; the application assembles a schema-0.7 `count` region ([contract](../../contracts/AUDIT_PLAN.md)).
- **Selection:** SAM instances (bounded by `support_preview.max_plural_candidates`) go to `COUNT_REMOVAL_SELECT_V01`; the VLM must report `visible_count == M` and exactly k unique labels avoiding keep requirements. Unknown, ambiguous, overlapping with a kept instance or wrong-size answers refuse at G29 `automatic_count_removal_*`.
- **Authorization:** the plural approval carries `count_selection` (k sorted ids, their mask digests, union digest, request digest, requirement id, selection-evidence digest), a proper subset with no envelope, accepted only from the automatic reviewer. Support assembly re-derives every digest from the frozen SAM response and unions only the k masks. A route without `native_mask` transport (`count_removal_mask_unsupported`) or with mask dilation (`count_removal_dilation_forbidden`) refuses by name. G29 is unchanged for every other plural case and for human review.
- **Re-verify:** the F1 count reading checks the candidate; no source pixels are reinserted.
- **Limits:** the T2 grammar is English only (PM decision pending user review). Each route's mint re-runs SAM and the selection, so routes may remove different k-subsets, each checked by F1. A primary route whose mask is only a hint refuses (G34) instead of being skipped.

## Not run

Live inference, GPU, network, paid and Haiku calls (barred by the brief); no pytest executed (no test was needed to read the code; test names above were located by search, not re-run).

## Provenance of labels

Documented: `tasks/REQUIREMENTS.md` (R-050 l.64, R-073 l.85, R-187 l.200, R-195 l.228, R-246 l.326, R-248 l.328), `docs/generation-pipeline.md`, `docs/verification.md`. Code: files cited. Assumption: remove quality per editor (labelled above).
