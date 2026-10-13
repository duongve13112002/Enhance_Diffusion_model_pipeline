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
  - **Relative and T2 (F-A4-1):** a relative COUNT item attests only under `relative_count_method: sam_cross_check` (decision 304: the verifier's SOURCE count must equal the stored SAM count M); under `unverified` it never attests. A T2 counted removal attests only through its typed M − k reading with M > k on a V06/V07 call whose M equals the SAM candidate count its stored selection holds for the same region, requirement and k (`count_removal.removal_attested`, `stored_removal_source`); missing, malformed or different stored evidence keeps G17. Any other edit on a count region keeps G17.
  - Also required: result and decision passed, trusted live provenance on a count revision bound to the retained candidate, no multipass, no editor-placed double count (291a).
- **Default off.** The key is absent in every profile; no tracked profile sets `count_verified`, and none can without a bound, passing qualification report (below). Pass reason: `final_count_verifier_attested`.

### Count-verifier qualification (R-073, decisions 304, 308; [task](../tasks/R3_COUNT_VERIFIER_QUAL_TASK.md))

- **Set** `count-verifier-set/1` ([example](../configs/evaluation/count-verifier-set.example.json), zero digests, refused). Per case: `case_id`, `language` (one of the 13 grammar languages), the counted `entity`, a SOURCE and a CANDIDATE image under `data/` or `runs/` with SHA-256 and the user-confirmed true count (0 allowed), and `claims`. Each claim is read by the production readers (`attested_total`: kind `total`; `application_change`: kind `relative`, expected `source_count + change`); an unreadable claim refuses the set by name. Each kind a case uses must cover the totals N, N−1 and N+1 (where 1..999). F4 exact totals read English forms plus a digit before a noun in ASCII letters ([N087](note/N087-count-surplus-deficit-support.md)), so a total claim in another language uses that form.
- **Runner** (`scripts/count_verifier_qualification.py`, `image_correction.count_qualification`): one live call per claim through the configured Qwen `VisualVerifier.verify_live` (observation-first), bounded concurrency; attestation uses the F4 functions (`attested_match`; `relative_attested` with the registered M as the SOURCE reference). Every image is hashed again before its call. Refused before any call: unregistered or other set digest, altered image, a route that is not Qwen observation-first.
- **Report** `count-verifier-qualification/1`, written once and atomically under `runs/`: the set and its digest, the route identity (provider, model, protocol, vision runtime and artifact pins, request parameters, prompt fingerprints) and its digest, the thresholds, every row, and a summary recomputed on load.
- **Pass rule (decision 308b):** every count kind present has at least `min_cases` cases, a negative probe and no failed call, and the run has at most `max_false_attestations` false attestations over all its probes (an absolute count, no rounding). Reported beside it: images, trials, negatives, the one-sided Clopper-Pearson bound at `confidence`, exact accuracy, unverifiable readings and nearest-rank latency.
- **Gate:** `count_verified` needs `count_verifier_qualification.report_path` and `report_sha256`. Load and composition refuse by name a digest mismatch, another set, other thresholds, any route difference (named by key path), a failed verdict or a path outside `runs/`. At use, `_count_attested` also requires the provenance's provider and model, no escalation, a qualified prompt revision per kind and an attested total within the kind's largest qualified true count.
- **Set confirmation (308a):** sources are FLUX.2 images from the dev GPU; the user confirms every true count before the digest is frozen (PM procedure in the task file). No case is marked confirmed without the user.
- **Residuals.** See [implementation-notes.md](../implementation-notes.md) (R3-COUNT-FIX entry).
