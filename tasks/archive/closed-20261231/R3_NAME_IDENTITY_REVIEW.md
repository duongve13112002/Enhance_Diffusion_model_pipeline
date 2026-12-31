> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Delta review (fix round 1)

Reviewer: Sonnet 5.5, single pass on `e835a7bb` against `8c510864`, delta only. Read-only; no source edits. Verdict: **RETURN** (one new P2, reproduced).

### Evidence run

- `test_generation_name_numerals.py` + `test_generation_name_identity.py` through the limiter, once: **340 passed** (11.6 s). Ruff/mypy not rerun (no concrete suspicion). Wider 1410-test run not repeated (the implementer's, same bytes).
- Reviewer mutants (scratch copy, the two focused files, `-x`), **3 of 3 killed**:
  1. JSON quote view: `\uXXXX` decoding off -> killed by `test_a_json_value_with_its_own_quote_marks_is_exempt_only_by_profile[...“SOUP”]`.
  2. `name_key`: numeral-token split on spaces only (hyphen no longer a separator) -> killed by `test_two_numeral_tokens_never_meet_across_a_dropped_separator[Louis X-IV]`.
  3. `allocate_generation_references`: drop the `resolution.status != "matched"` clause of the echo check -> killed by `test_a_missing_or_foreign_name_echo_is_no_match_and_caps[landmark81-landmark81-labels1]`.
- Probes (deleted with the scratch tree): 19 JSON/XML/TAGS P4 inputs through the real structured builder; 100+ name-numeral extractions (Roman validity, counting phrases, capitalised forms, number words); name-key boundary pairs end to end through the `Service`/`Ref` doubles.

### First-review findings

| Finding | Result | Evidence |
|---|---|---|
| F1 JSON delimiters exempt a JSON identity | **fixed as a class** | `{"entity":"cap","identity":"Nike"}`, `{"identity":"Elon Musk"}`, `{"a":"\"","identity":"Nike"}`, escaped-backslash values: capped under the exempting profile. `\"Nike\"`, `"Nike"`, curly/guillemet/corner values: exempt (user wrote them). XML: tag/comment/attribute quotes, `&quot;`, apostrophes, a quote in a sibling element: capped; text and CDATA quotes: exempt. TAGS keeps user quotes. Unknown or `None` format: never exempt (`_quote_view` returns None). A span cutting an escape never maps (`starts`/`ends` equality). A stray earlier `\"` flips parity and over-caps (fail-closed, no false pass). |
| F2 `name_key` merges distinct numbers | **fixed for digits, not for Roman tokens** (new F6) | `Route 1-10`, `Area 5-1`, `Boeing 7 47`, mark between digits: no key. Adjacent numeral tokens (`Louis X IV`, `Henry V III`, `Route 1 V`): no key. Raw ASCII digit runs must equal the key's, so no digit collision survived the probes. A shifted Roman boundary still collides (F6). |
| F3 digest mismatch | **fixed** | `check_identity_unreferenced` returns True when `ledger.original_prompt_sha256 != original.sha256` and the ledger has an identity; test `test_p4_caps_a_ledger_bound_to_another_prompt`. |
| F4 oracles | **fixed** | The two properties use an oracle written without `digit_runs`; JSON/XML/TAGS P4 cases exist. The Roman collision below shows the properties' alphabet does not reach a letter/numeral boundary shift (see F6). |
| F5 | no change needed | fail-closed only, as in the first review. |

### New findings

#### F6 (P2, reproduced) `name-key-v1` merges Roman numerals whose boundary moved across a dropped separator

- `src/image_correction/knowledge_name_match.py:105-113` (and `:51-58`): the guard only refuses two numeral tokens that meet across a dropped space or hyphen. A Roman numeral that gives its first letter to the previous word, or takes the last letter of it, has only one numeral token and keeps the same key.
- Input and observed (real `name_key`, then the real extraction and `Service`/`Ref` doubles with label `Hari II` approved and active):
  - `name_key("Hari II") == name_key("Har III") == "hariii"`; `"Hal IV"` and `"Hali V"` -> `"haliv"`; `"Basil II"` and `"Basi LII"` -> `"basilii"`; `"Alexander VI"` and `"Alexanderv I"` -> `"alexandervi"`.
  - Prompt `entity:Har III` is a keyed request (`name_key=hariii`, waived `iii`); the service echoes the key for the concept labelled `Hari II`; result: `references == ['r-1']`, `cap_reasons == ()`. Same for prompt `Basi LII` against `Basil II` and `Hal IV` against `Hali V`.
- Expected: two different numerals (III against II, LII against II, IV against V) never share a key, so the reference of `Hari II` is not sent for `Har III`. This is the F2 bug class (normalisation that equates distinct identifiers), reached through a letter that is also a Roman letter instead of a digit.
- Exposure: needs an approved concept label and a user name that differ only by a Roman-letter boundary (`Basil II` / `Basi LII`, `Emil II` / `Emi LII`). Rare, but the wrong reference goes out as `matched` with no cap, the same outcome as first-review F2.
- Minimal fix in `name_key`: refuse a key when a dropped space or hyphen has a numeral token on one side and a Roman-letter character (`i v x l`) as the adjacent character of the other token, on either side (`Hal|IV`, `Hali|V`, `Hari|II`, `Basil|II` all become unkeyed; `Har III`, `Louis XIV`, `Alexander VI`, `Pius XI` keep theirs). Then at most one of any boundary-shifted pair is keyed. Over-refusal (`Basil II`, `Emil II`) is fail-closed; if that is too costly, key the numeral token with a marker (this changes `name-key-v1` and the server containment check, a PM choice). Add pins `("Hari II", "Hal IV", "Basil II") -> None`, and extend the Hypothesis alphabet with `i v x l` plus letters so a boundary shift is generated; the property oracle: texts that share a key have the same list of all-uppercase Roman tokens.
- Bug class: normalisation that equates distinct identifiers. Siblings probed: digit-digit (clean), digit-Roman and Roman-Roman adjacency (clean), Roman-letter boundary (this finding), number words (`Four Teen` = `Fourteen`; the prompt `Apollo Four Teen` is not waived because the numeral does not close the clause, so only a label-side collision remains; the implementer lists it as a residual, agreed), letter-letter separators (intended).

#### F7 (P3, reasoned, fail-closed) Pure `ivxl` words count as numeral tokens

- `_NUMERAL_TOKEN` (`knowledge_name_match.py:57`) matches any token made only of `i v x l` after folding, so `Ill 5`, `Lil 5`, `Xi 5` get no key. The key is refused, never granted: over-refusal only. No fix needed; noted so the F6 fix does not widen it.

### Decision 380 hunt (clean)

- Roman range and shape: `IIII`, `VX`, `IL`, `XC`, `LXXXX`, `VV`, `LL`, `IIV`, `XIIX`, `XXXX`, `IXI` stay unkeyed and unwaived; `II`, `IV`, `XL`, `LIV`, `LX`, `LXXX`, `LXXXIX` are keyed. Lower and mixed case, single letters (`Henry I`, `Prince V`, `Vitamin C`), Unicode Roman code points, Cyrillic or Greek lookalikes: refused or unkeyed (tests plus probes).
- Counting phrases and common words: `Henry VIII horses`, `Three Kings`, `VIII apples`, `Two dogs`, `dog two`, `Group Of Five`, `Chapter/Step/Number Two`, `Fifth Avenue`, `Final Fantasy VII`, `Ocean's Eleven` stay refused and capped. Capitalised name-form phrases (`Dog Two`, `Cats Three`, `Table Five`, `Gate Nine`) become keyed requests; with no approved label they are text-only and capped `query_unsupported`, so no false pass (this is the intended design of 380).
- Key without echo: none. A key rides on the keyword only when `status == "request"` and the ENTITY text has a key contained in the compacted query; `allocate_generation_references` needs `resolution.name_key == keyword.name_key` and `matched`; `check` at `generation_retrieval.py:738-742` caps an unmatched mandatory keyed keyword; v1 with a key is refused; mutant 3 killed. Both digit and number-word waivers use the same key; `GenerationKeyword.__post_init__` ties a key to a waived numeral.
- `refuse` mode: `number_waiver(record_match=False)` returns `scope.contains(start, end)` as before; `test_refuse_mode_keeps_the_pre_380_behaviour` passes.

### Coverage table (delta)

| Dimension | Result |
|---|---|
| F1 JSON/XML/TAGS/NL/unknown quote view, escapes, spans that cut escapes | clean (probes, tests, mutant 1) |
| F2 digit separators, marks, Unicode digits, width, superscripts, enclosed, non-ASCII separators | clean |
| F2 Roman tokens across a dropped separator | **F6** |
| Decision 380 acceptance: shape, range, case, counting phrases, kinship, lookalikes | clean |
| Decision 380 key only with a service echo of an approved, active label | clean (mutant 3) |
| `refuse` mode legacy | clean |
| F3 digest check | clean |
| F4 tests and properties | independent oracle; alphabet misses F6 |
| Configuration audit | no new key; `name_numerals` meaning extended and documented in the module docs; override and refusal tests unchanged. Literals classified (`_DIGIT_RUN`, `_SEPARATOR_RUN`, `_NUMERAL_TOKEN`, `_SYNTAX_MARK` safety-bound; `_JSON_ESCAPES`, `_HEX_DIGITS` protocol-bound) |
| Lifecycle / secrets / network / GPU | none touched; scratch tree deleted |
| PM-pending choices (refuse legacy, plain-ENTITY name numeral record-gated, unkeyable name refused) | design choices, not findings |

Verdict: **RETURN** for F6 only. F1, F2 (digits), F3, F4, F5 and decision 380 otherwise accepted; the fix is one guard in `name_key` plus pins and a property alphabet.

## Delta review (fix rounds 2-3)

Reviewer: Sonnet 5.5, single pass on `3e4a8528` against `e835a7bb`, delta only (round 2 `fed69b59` is superseded by round 3 `3e4a8528`). Read-only except this section. Verdict: **ACCEPT** (F6 fixed as a class; one new P3 and one P3 note, both nonblocking).

### Evidence run

- Changed test files (`test_generation_name_boundaries`, `_name_numerals`, `_name_identity`) through the limiter, once: **471 passed** (9.6 s). `--hypothesis-profile=explore` on the same three files, once: **471 passed** (19.8 s). Ruff/mypy not rerun (no concrete suspicion).
- Reviewer mutants (scratch copy, the three files, `-x`), **3 of 3 killed**: (1) numeral piece wrapped by the closing mark only; (2) Roman test `fullmatch` -> `match` (whole-token rule off, "Levi" reads as `l`); (3) server echo check `keyword.name_key not in label_keys` -> `False` (111 passed, 1 failed).
- Probes (`.tmp/r3-review/`, deleted after): 55 hand-picked texts (Unicode digits, fullwidth, superscript, Roman code points, NBSP, ZWSP, U+2010/2212, `_`, tabs, combining marks, `|` inside names); random token/separator runs (200 000 to 400 000 texts each); a value-based oracle written for this review (own Roman parser and own number-word set, no module regex); 300 000 random strings over a hostile alphabet (`|`, Unicode digits and numerics, enclosing and spacing marks, ZWJ, dotted capital I, Kelvin sign); 44 entities through the real builder with the `Service`/`Ref` doubles; 12 server containment cases through `normalize_auto_bundle_request`.

### F6 verdict: **fixed as a class**

- Oracle comparison, 400 000 random token lists (names, `i..lxxxix`, `xc`, `c d m`, number words, glued `a8`/`x5`/`ii5`, separators `" "`, `"-"`, `""`, `" - "`): 139 101 distinct keys, **0 collisions** (two texts with one key always have the same piece list), and **0 splits** the other way (same pieces, different key). `Hari II` `hari|ii|` != `Har III` `har|iii|`; `Hal IV` / `Hali V`, `Basil II` / `Basi LII`, `Alexander VI` / `Alexanderv I`, `Le VI` / `Levi`, `Hari XX` / `Har IXX`, `Apollo Four Teen` / `Apollo Fourteen` all differ. Marker injection: 300 000 hostile strings produced **0** keys from an input holding `|` (the allowlist refuses it: `|` is Sm, neither letter, numeric nor mark), 0 keys holding a non-ASCII numeric character. Fullwidth `８`, `²`, `Ⅷ`, `五`, circled, Arabic-Indic digits, mark on a digit: no key. NBSP, ZWSP, U+2010, U+2212, `_`, tab, `.`/`,` inside the name: no key.
- Echo: the key never reaches a result without the echo. Server keeps a record only when `keyword.name_key in concept_name_keys(record.evidence_document)` (active concepts only, equality); the client needs `resolution.name_key == keyword.name_key` and `matched` (`generation_references.py:624-626`) and caps an unmatched mandatory keyed keyword (`generation_retrieval.py:738-742`); the key is in the request digest (`knowledge_auto_bundles.py:680`). A shape-valid key that no `name_key` input produces (`|x|i`, `x|ix|a`) is accepted by `is_name_key` but cannot equal any label key (labels are keyed by `name_key`), so it matches nothing: harmless.
- Decision 380 (real extraction): `Edward VII`, `William II`, `Richard III`, `Henry VIII`, `Louis XIV`, `Pope Pius IX` -> keyed request, no cap; `Landmark 81`, `Mr Bean 2`, `Steel Magnolias II`, `Apollo Eleven` -> keyed; with the same label on the service echo the reference is sent (`test_the_same_spelling_still_sends_the_reference_on_the_echo`, 9 names). `2 dogs`, `Two cats`, `Three Dogs`, `henry viii`, `Henry Viii`, `HENRY VIII`, `Henry Ⅷ`, `Henry ８`, `Henry V III`, `Seven Eleven`, `Li Na`, `Vi`, `Ii`: `query_unsupported`, no key. `Henry V`, `Henry I`, `X`, `I`, `Malcolm X`, `Mix`, `Hal`, `Pi`: request with no key, as in `refuse` mode (unchanged). `refuse` mode: identical statuses to the pre-380 behaviour on all 38 probe entities; `number_words.py` is a verbatim move of the gate's tables (diff read).
- The two extras: query-side punctuation ends a word (`Henry VIII.`, `(Henry VIII)`, `Henry VIII's crown`, `Henry VIII, king` hold `henry|viii|`; `Henry, VIII`, `Henry VIII5`, `Henry VIIIx` do not). Clean. `is_name_key` as a shape check: see F8.

### New findings

#### F8 (P3, reproduced at unit level, not reachable through the real builder in 44 shapes) `name_key` writes keys that `is_name_key` refuses

- `src/image_correction/knowledge_name_match.py:219-222` (`is_name_key` adjacency) against `:185-189` (`name_key` adjacency). `name_key` tests adjacency on separator-delimited tokens; `is_name_key` tests it on the key's pieces, where a digit run glued to letters is a separate numeral piece.
- Input and observed: `name_key("Audi A8 L") == "audia|8||l|"` and `is_name_key("audia|8||l|") is False`; same for `Audi A6 L`, `Model X5 V`, `Galaxy S23 L`, `Windows11 X`, `X 8V`, `x7 - ii`. 8 409 of 300 000 random texts (alphabet with glued `a8`, `x5`, `7x`) give such a key; the Unicode fuzz found 127. Through `normalize_auto_bundle_request`: `name_key_invalid` (422); the client runs the same function, so it would raise `AutoReferenceClientError("request_invalid")` for the whole retrieval, not just that keyword.
- Expected: every key `name_key` writes passes `is_name_key` (the module doc, the round-3 report and `test_every_written_key_is_a_shape_the_service_accepts` state this). The property's token alphabet (`_NAMES`, `_ROMANS`, `_WORDS`, `_DIGIT_TOKENS`) has no letter-digit glued token, and the pin list stops at `Model X5`, so tests never reach it; `explore` did not either.
- Exposure now: none seen. The gate waives no numeral in `Audi A8 L`, `Landmark81 II`, `Route66 V`, `Boeing 7X7 L`, `Apollo 11 Seven`, `Landmark 81 L` and 20 more shapes (all `query_unsupported`, no key), and a key rides on a request only after a waiver. It becomes a whole-request failure if the gate ever waives such a pair.
- Minimal fix: in `name_key`, run the adjacency refusal over pieces (two consecutive numeral pieces that are digit runs or `ivxl` Roman, with no name text between) instead of tokens; that makes `Audi A8 L` unkeyed (fail-closed) and equal to the `is_name_key` rule. Add `A8 L`, `X5 V`, `X 8V` to the pins and a glued token (`a8`, `x5`, `7x`) to the property alphabet. Bug class: validator stricter than producer (two implementations of one rule on different units). Siblings probed: `is_name_key` looser than `name_key` (harmless, above), fold/length checks (`MAX_NAME_KEY_CHARACTERS` counts the marks on both sides, consistent), case (`is_name_key` demands the folded form, `name_key` writes it).

#### F9 (P3, reproduced, defence in depth only) a literal `|` in the query forges a numeral mark in `compact_name_text`

- `knowledge_name_match.py:125-146`: a `|` in query text is a non-word run kept as plain text, so it can sit where a mark would. `compact_name_text("Hari|II5") == "hari|ii|5|"` contains `hari|ii|`; the server accepts `name_key="hari|ii|"` for that query (`name_key_not_in_query` should fire: the query holds no numeral II). Same for `Hari|ii5`.
- Impact: none on matching. The key only matches a label whose own key equals it, and an honest client derives the key from its entity text (which cannot hold `|`). The check is the server's guard against a client asking for a name its query does not hold, and it is already a substring test (`Hari II` holds `ari|ii|`, `Landmark 81` holds `mark|81|`), so this is the same weakness class, not a regression.
- Minimal fix if wanted: have `compact_name_text` map a literal `NUMERAL_MARK` in the input to a separator-like plain character (or drop it) so only numeral pieces write marks. Probed siblings: `||ii||` runs, `hari |ii| x` (balanced forgery needs the glued digit form above).

### Coverage table (delta)

| Dimension | Result |
|---|---|
| F6 boundary shift across a dropped separator, Roman and worded | **fixed as a class** (oracle, 0 collisions in 400 000) |
| Marker injection (`|` in user text, label, query) | key side clean; query side F9 (P3) |
| Unicode digits, fullwidth, superscript, enclosed, numeric letters, marks on digits, separators | clean (no key) |
| Glued Roman tail / number word | clean (`Levi` != `Le VI`, `Fourteen` != `Four Teen`) |
| Echo binding with the new format (server containment, label equality, client echo, digest) | clean (mutant 3 killed) |
| `is_name_key` against `name_key` | **F8** (P3) |
| Decision 380 acceptance, counting phrases, case, lookalikes, single letters, `refuse` mode | clean |
| Round-1 fixes F1-F5 in the changed lines | intact (the 340 round-1 tests pass; `number_waiver` / digest / quote view untouched) |
| Hypothesis oracles | independent of the module (own value parser, own tables); alphabet misses glued letter-digit tokens (F8) |
| Configuration audit | no new key; `NUMERAL_MARK` protocol-bound, `_ROMAN_NUMERAL` mirror of the gate with a parity test, number-word tables moved verbatim |
| Lifecycle / secrets / network / GPU | none touched |

Verdict: **ACCEPT**. F6 is fixed; F8 and F9 are nonblocking P3 and can ride with the acceptance docs or a later task. Reviewer note: I created `tests/unit/test_zz_review_probe.py` (untracked probe) by mistake and the write guard refused its deletion outside `.tmp/`; the PM should delete it (the scratch tree under `.tmp/r3-review/` is removed).
