# Verification and Result Gating

## Technical checks

Check decodability, canonical geometry, color/alpha handling, suspicious reused outputs, absent image responses, required-reference transmission, complete unique IDs, allowed/protected region overlap, policy and manifest consistency. Compute raw outside-support pixel diagnostics only when geometry matches.

`technical_verifier.py` implements these checks against the raw candidate. It validates descriptor bytes and headers, canvas policy, source reuse, native-support bounds, reference transmission evidence and exact request/result identities. It calculates changed-pixel diagnostics without modifying either image and yields pass, fail, review or not-applicable evidence per check.

Do not silently align, resize or recolor the candidate to improve a metric. A transformed diagnostic may exist as a separately labeled research measure, not as a replacement for the raw one. Compression or small photometric changes do not automatically establish semantic corruption; calibrate thresholds per preset. For global edits, outside-support metrics are not applicable. Each route explicitly selects `outside_support_mode`: `off` disables outside-support diagnostics; `report` records them without a ratio-based rejection; uncalibrated deployment `gate` is refused. Composite final verification retains zero decoded-pixel outside mismatch independently of this mode. See [semantic-default scope](note/R3-semantic-default.md).

## Visual verification

The verifier receives frozen requirements, SOURCE, CANDIDATE, applicable references and preservation goals. It evaluates repaired requirements, requirements previously satisfied and new issues introduced by the edit. Do not prime it with the editor's self-congratulation.

`visual_composition.py` constructs one ordered SOURCE/CANDIDATE/reference request using immutable reviewed-plan bindings. Requirements frozen as `not_applicable` remain explicitly non-applicable in the visual verification request; all other frozen requirements remain applicable. The production path calls the configured Qwen endpoint and retains bounded raw evidence; a Luna artifact can enter only through an explicitly reviewed, frozen, hash-bound evaluation replay and never appears as a deployable provider. The synchronous pipeline adapter executes async transport outside the API event-loop worker without writing temporary images.

A valid play activity need not match the reference's exact game or pose. An unreadable symbol remains unverifiable. Semantic identity preservation is different from pixel equality; pixel measurements belong to application code. Reusing the planner's VLM does not produce an independent judge. The visual verifier is exactly the provider named by `verification.provider_id` (`qwen` self-check or `claude-api` Haiku), with no fallback to the other at run time; the Qwen self-check is kept only while the one-sided 95% Clopper-Pearson upper bound of the false-pass rate is at most 5% (zero false passes need at least 59 automatic passes), otherwise the committed profile is edited to `claude-api` (decision 198, [configs/README.md](../configs/README.md)).

The C01-C14 Sprint 4 evaluation demonstrates why schema and semantic coverage are separate: Qwen returned nine structurally valid plans and Luna produced fourteen context-valid plans. The trusted hidden ledger accepted only Luna C08 in v3 and only C09 after one answer-key-blind v4 self-review; no Luna edit route passed, and C08 regressed. Further repair stopped instead of tuning against hidden answers. Other cases remain `needs_review` and cannot invoke an editor.

Global automatic acceptance additionally requires exhaustive source/candidate object inventories, unchanged per-object counts, protected identity and layout, checked by the configured verifier in the same call. Missing/incomplete/unverifiable evidence is never a pass; the final decision records its structural reason and image bindings. See [structural contract and qualification limits](note/R3-semantic-default.md#structural-auto-pass-g-03-r-058r-027-decision-153b).

## Status definitions

| Status | Meaning |
|---|---|
| `unchanged` | Applicable requirements have sufficient evidence of satisfaction; no editor call. |
| `plan_ready` / `mask_ready` | Requested review boundary reached; no claim of a completed edit. |
| `passed_automated_checks` | All required checks pass the current rubric with adequate coverage; not absolute correctness. |
| `completed_unverified` | Global candidate retained; structural evidence cannot establish unchanged structure. Automatic jobs terminate with this non-pass status and a precise reason. |
| `needs_review` | Missing information, ambiguity, uncertainty, approval or preservation evidence. |
| `unsupported` | Required operation/capability is unavailable under current policy/backend. |
| `not_completed` | Candidate exists but required outcomes remain unmet or the allowed budget ended. |
| `failed` | Runtime, transport, file or unrecoverable schema failure. |

The application owns final status. Mandatory failures cannot be hidden by an average score. Missing or duplicate verification IDs invalidate the response; never fill them with pass. Unknown mandatory checks prevent acceptance. Candidate files can be retained for diagnosis without being promoted to final results.

## Evidence requirements

Keep task-quality evidence separate from transport, schema and mock evidence. Report the abstention/review rate instead of hiding it outside success denominators. Include human-reviewed subsets and no-op cases. See [acceptance](../tests/ACCEPTANCE.md) and [the report template](../tests/TEST_REPORT_TEMPLATE.md).

## Generation verification (R3)

Every candidate is verified locally; a candidate that fails or is unverifiable may be escalated once to Claude Haiku 5.5 (stricter check verdict wins; a disagreement never passes; REJECT is never lifted). Capped jobs never end `completed`. Details: [generation-pipeline.md](generation-pipeline.md).

### Count observation and attestation (R-050, R-073, decision 295; [task](../tasks/R3_COUNT_FIX_TASK.md))

- **F1 observation.** Each COUNT check carries an integer 0..999 or `unknown`, the requested form (`exactly`, `at least`, `at most`, `no number`, edit-only `relative`) and a typed bound. The application, not the reply, compares and records direction (match, surplus, deficit) and delta. Prompt revisions `OBSERVATION_VERIFY_V04/_V05` and `GEN_OBSERVATION_VERIFY_V02` apply only to calls that ask a COUNT item.
- **Edit binding and SOURCE count (decision 302c).** Each count reading is bound by plan id, never by free text: a COUNT item to its `depends_on` ENTITY texts; a T2 counted removal (the one non-COUNT, non-negative requirement of the one REMOVE edit owning a `count` region) to that region's SAM target, only when its text reads as removing exactly `selection_count` of it. The verification request carries the binding (`count_entities`, `count_source`; a merged removal's members also `count_merged_change` = -Σk, decision 306a: each member's reply types its own number and CANDIDATE must show M - Σk). An item whose text reads as a change against SOURCE ("two more", "remove one of"; closed grammar in en vi id ru de es pt it fr zh ja ko th) also reads the SOURCE count M (`OBSERVATION_VERIFY_V06/_V07`); a T2 row is satisfied only when the change, the reply's number and a typed integer M agree and CANDIDATE shows M + change in 1..999 (at least one left). A relative COUNT item is at most unverifiable: no SOURCE count independent of the same reply is stored for it (F-A4-1). An untyped M, a total below one or an unread form stays unverifiable. Closed-grammar guards: Vietnamese bare "bỏ" ("put" or "remove") reads only in an unambiguous compound ("bỏ đi", "bỏ bớt", "loại bỏ"); in ru de es pt it fr a written "one" reads as 1 only before a partitive ("eine der Tassen", "uno de los vasos"), never before the noun ("ein Tassen mehr").
- **Monotone status.** The reading only demotes `satisfied` to `unverifiable` (unknown or out-of-range count, a readable numeral that contradicts the reply, a comparable bound without a match). It never promotes and never turns a `no` into anything else. A forged `count` in a payload is refused by the `RequirementCheck` validator.
- **Numerals.** The application reads digits, Han numerals and closed 1..999 word-numeral grammars (English plus the `count_numerals.SUPPORTED_LANGUAGES` readers; decisions 298e, 299d). Other languages, oblique case forms, ordinals, multipliers ("two dozen") and unreadable texts stay untyped: recorded, never typed, never attested.
- **F4 attestation (opt-in).** `correction.review.automatic_count_pass: count_verified` lifts G17 only when all hold:
  - **I1:** the form and number come from the requirement text read by the application (decision-278 exact grammar), never from the reply; requested = observed = that total, form `exactly`, direction match.
  - **I2:** every readable numeral in the text agrees with the reply and the count, whatever the form; an unreadable part only blocks typing.
  - **I3:** the counted noun phrase is the whole recorded text of a ledger ENTITY that the COUNT item names in `depends_on`.
  - **Relative and T2 (F-A4-1):** a relative COUNT item never attests. A T2 counted removal attests only through its typed M − k reading with M > k on a V06/V07 call whose M equals the SAM candidate count its stored selection holds for the same region, requirement and k (`count_removal.removal_attested`, `stored_removal_source`); missing, malformed or different stored evidence keeps G17. Any other edit on a count region keeps G17.
  - Also required: result and decision passed, trusted live provenance on a count revision bound to the retained candidate, no multipass, no editor-placed double count (291a).
- **Default off.** The key is absent in every profile and no profile sets `count_verified` until the R-073 count-verifier qualification exists (`not_run`). Pass reason: `final_count_verifier_attested`.
- **Residuals.** See [implementation-notes.md](../implementation-notes.md) (R3-COUNT-FIX entry).
