# R3-NAME-IDENTITY B1-B6 review (Sonnet, single pass)

Commit `8c510864` against `bdb676f0`, worktree `r3-name-identity`. Read-only review; no source edits.
Verdict: **RETURN** (two P2 defects with a concrete wrong outcome; the rest is P3).

## Evidence run

- Changed tests, once, through the limiter: `test_generation_name_identity.py`, `test_generation_keyword_scripts.py`,
  `test_generation_negation_ledger.py`, `test_generation_number_sense.py`, `test_generation_retrieval*.py` (3 files),
  `test_planner_contract_v3.py`, `test_requirement_planner.py`, `test_generation_correction_stage.py`: **844 passed**, 94 s.
  Ruff/mypy not rerun (no concrete suspicion).
- Reviewer mutants (scratch copy, focused tests `test_generation_name_identity.py` + `test_generation_correction_stage.py`;
  applied together, attributed by failing test names), 3 of 3 killed:
  1. `knowledge_name_match.name_key`: drop the mark-on-digit / mark-at-start refusal -> killed by
     `test_name_key_refuses_anything_outside_the_allowlist[Landmark 8ः]` and `[ःLandmark 8]`.
  2. `generation_references.allocate_generation_references`: drop the echoed-key inequality (`resolution.name_key != keyword.name_key`)
     -> killed by `test_a_missing_or_foreign_name_echo_is_no_match_and_caps[...]` (2 cases).
  3. `generation_pipeline._correction_pass_is_bound`: drop the `IDENTITY_UNREFERENCED` guard -> killed by
     `test_property_completed_needs_a_full_pass_...` and `test_a_bound_correction_pass_never_completes_a_job_with_a_no_rescue_cap[identity_unreferenced]`.
- Probes (deleted): name keys of 34 separator/mark/width variants; extraction of digit-split names through the real gate;
  index nouns in 30 spellings/languages; `check_identity_unreferenced` on TAGS and JSON structured prompts; `concept_name_keys` on digit-separated labels.

## Findings

### F1 (P2, reproduced) JSON string delimiters count as "quotes": every JSON identity is exempt from the P4 cap

- `src/image_correction/generation_retrieval.py:813` calls `_wholly_quoted(original.raw_content, item)` (`:823`) for every format.
  A structured JSON prompt delimits each string value with `"`; the identity span (the string content) has `"` right before and after it,
  and the straight-quote parity check passes (an even number of `"` precedes the opener).
- Input: `{"entity": "cap", "identity": "Nike"}` and `{"identity": "Elon Musk"}` declared `PromptFormat.JSON`, trusted structured ledger
  (`build_structured_requirement_ledger`), `sent_requirement_ids=()`, committed profile (`quoted_identity_exempt: true`).
- Observed: `check_identity_unreferenced` -> **False** (no cap); with `quoted_identity_exempt: false` -> True. The same prompt as TAGS
  (`entity:cap, identity:Nike`) -> True (capped) under both profiles.
- Expected: syntax delimiters are not user quotation; a JSON identity with no reference must cap `identity_unreferenced` exactly like the TAGS form.
  Impact: in every committed profile a JSON-format job with an unreferenced named person/brand can reach `completed` on the checker's memory alone,
  the exact false pass P4 closes.
- Minimal fix: take the quote exemption only when `original.declared_format is PromptFormat.NATURAL_LANGUAGE` (structured formats cap), or
  require the quote characters to lie inside the segment text rather than in the container syntax. Add a JSON test beside the TAGS one.
- Bug class: container syntax mistaken for user content. Siblings probed: TAGS (`identity:"Nike"` quotes are user-written; capped path unchanged), XML text nodes
  (no quote delimiters; attribute values are not segmented, `reasoned`), natural language (parity, mismatched, reversed, partial quotes: correct, tested).

### F2 (P2, reproduced) `name-key-v1` drops a separator between two digits, so a label can match a different number

- `src/image_correction/knowledge_name_match.py:51-72`: `compact_name_text` drops every ASCII space/hyphen, including one between digits.
  `name_key("Route 1-10") == name_key("Route 110") == "route110"`; `"Area 5-1"` = `"Area 51"`; `"Boeing 7 47"` = `"Boeing 747"`;
  `"Highway 1 10"` = `"Highway 110"`.
- End to end on the service side: `concept_name_keys` of an active concept labelled `Route 1-10` returns `{"route110"}`
  (probe with the `Ref`/`_concept_evidence` doubles), so a prompt "Route 110" (key `route110`, extraction accepts it) keeps that record and
  the reference of the wrong concept is sent as `matched`. The prompt side is safe (`_name_digit_run` refuses `5-1`, `8 1`, `1-10`, observed
  `query_unsupported`); only label keys collide. The gate documents ranges as never lifted, so the label side should not equate them.
- Expected: a label with a separator between digits gets no key (or keeps the separator) so it can never equal a contiguous number.
- Minimal fix: in `name_key`, return None when a dropped space/hyphen has an ASCII digit on both sides in the folded text
  (check before `compact_name_text`, or return the separator-preserving form). Add pins `("Area 5-1", "Area 5 1", "Highway 1-10") -> None` and extend the
  Hypothesis property (below, F4).
- Bug class: normalisation that equates distinct identifiers. Siblings probed: letter-letter separators ("Land mark 81" = "Landmark 81", intended and documented),
  Kelvin sign / sharp s / Turkish dotted I (fold to the same letter, intended), fullwidth Latin letters (no ASCII key, never match), tab/NBSP/soft hyphen/ZWSP/word joiner (no key), mark on digit
  (Mc refused; Mn is removed by the fold before the check and the extraction side refuses a mark after a digit in `_name_digit_run`).

### F3 (P3, reasoned) P4 does not re-check the ledger-to-prompt binding

- `generation_retrieval.py:778-820`: `check_identity_unreferenced` uses `item.source.start/end` against `original.raw_content` in `_wholly_quoted` without
  `ledger.original_prompt_sha256 == original.sha256` (extraction does check it, `generation_keywords.py` `extract_generation_keywords`). The pipeline
  passes the envelope of the same submission, so no wrong outcome today; `ledger_negative_scope` only proves offsets lie inside segments.
- Minimal fix: return True (cap) when the digests differ, as an allowlist step.

### F4 (P3, reasoned) Test oracles reuse implementation helpers and miss both P2 forms

- `test_a_digit_lift_only_lifts_the_numeral_refusal_property` takes `digit_runs` and `_SUBJECT_PUNCTUATION` from the code under test and its alphabet has no
  digit-separator-digit case; `test_name_key_is_an_ascii_digit_fixpoint_property` checks output shape only, not that distinct numbers keep distinct keys
  (a property "digit sequence of the folded text == digit sequence of the key" would have found F2). No JSON-quoted P4 case exists (F1).

### F5 (P3, reasoned, fail-closed) Planner V14 breadth and quote list can only over-cap

- "place/landmark/insignia/cultural item" as `identity` (and "place" still in `entity`) lets a small planner type a generic "a temple" or "ao dai" as identity;
  P4 then caps the job unless a reference for its entity was sent. That lowers intent-met pass rate, never creates a false pass. Live effect is `not_run`
  (the brief says so); watch it in the first P5 qualification.
- `_QUOTE_PAIRS` has four pairs; German `„“`, Japanese `『』`, `‹›` quotes are not exempt (cap). Fail-closed; add by profile only if a case appears.

## Coverage table

| Dimension | Result |
|---|---|
| Name key: width/case/diacritic/superscript/enclosed/Roman/non-ASCII digits, Zs/Pd/zero-width separators, enclosing marks | clean (tests + probe) except digit-separator-digit (F2) |
| Name key accepted without service echo | clean: client `_verify_binding` equality of `name_key` dicts; allocation requires echo + `matched`; mutant 2 killed |
| Name key from unapproved/inactive label | clean: `concept_name_keys` takes only ACTIVE concept subjects of verified, non-withdrawn assertions (`knowledge_index._join_assertion`); withdrawn tested |
| Index nouns / "Landmark 0" / "81st" / ranges / decimals | clean: 30 spellings in 12 languages refused or script-excluded; zero refused |
| Negation / quantity moving a name or identity in or out of scope | clean: COUNT/ATTRIBUTE over the digit vetoes; negative scope direct + transitive; structured-prompt ancestor negation caps (fail-closed) |
| Quoted exemption: unquoted / partially quoted text | natural language clean (parity, pairs, partial); **JSON delimiters bypass (F1)** |
| `identity_unreferenced` reaching a pass via correction, retry, resume | clean: `_correction_pass_is_bound` guard (mutant 3 killed); cap recomputed on every path incl. resume and retrieval off; `verdict_cap_mismatch` forces failed on a capped pass |
| Planner typing a common noun as identity | F5 (fail-closed only) |
| Same-span IDENTITY and R-239 | clean: number words still refuse (`Henry VIII`, open user question, not a finding) |
| Decision 315 | clean: `name_numerals`, `identity_without_reference`, `quoted_identity_exempt` are validated required profile keys in all 6 committed profiles with override and refusal tests; no single-value Literal or source cap added; retained literals are classified (name-key digits/marks, gaps, quote pairs, 256 bound). Quote pairs are a closed list (F5) |
| Config-effect allowlist | clean: `references.ReferenceConcept` is a record class like `ReferenceAsset`; the three new keys have runtime reads |
| Protocol compatibility | clean: v1 request/body/digest bytes unchanged; v2 only with a name key; v1 with a key refused; `exclude_if` keeps absent == None for bundles |
| Hypothesis oracles independent | F4 |
| Docs / lifecycle / secrets | docs deferred to acceptance per decision 113; no process, GPU, network or secret touched |

Known residual (not a finding): the standalone correction service has no P4 cap.
