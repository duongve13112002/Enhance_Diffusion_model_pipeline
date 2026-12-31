> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VOCAB-WIDEN: open-vocabulary generation keywords (decision 235)

## Task brief

- **Task name:** R3-VOCAB-WIDEN attempt 1.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** hard, high-risk (negation, Unicode, evidence binding); Claude Code CLI worker, Opus 5.5 (`claude-opus-5-5`).
- **Reasoning effort and reason:** high, set by the PM brief (`.tmp/codex-prompts/r3-vocab-widen-a1-opus.md`).
- **Preloaded skills:** none (config-audit and handoff-report formats followed from the template).
- **Objective:** let a trusted generation ledger yield open-vocabulary ENTITY keywords ("prompt → top-k keywords → top-m reference images per keyword"; user approval of Option 3: "Tui ok phương pháp này nha"), under a fail-closed allowlist invariant, without touching the correction path.
- **Current status:** see Handoff.
- **What was already done:** GEN-RETRIEVAL a2 merged at `7be1b36`; the GEN-RETRIEVAL a1 review (lines 18-28) showed the closed 192-word vocabulary capping real prompts.
- **Scope and affected files:** see Completion report.
- **Expected output:** code, tracked attack table (31 rows), Hypothesis properties, N1 over-block fix, coverage report on the 60 R3-E2E prompts, unchanged-correction proof, 3-10 mutants, hash-scope list, one-page handoff.
- **Acceptance criteria:** the brief's Acceptance list.
- **Constraints and security cautions:** footer rules (project `.venv`, slot limiter, `-n 2`, no Git writes, no PM-owned files, no network or model calls, mutants on a copied allowlist tree).
- **What must not be repeated:** the a2 F1 forms must stay blocked; the correction path stays byte-for-byte unchanged.

### Research required before code

1. Current keyword flow with file:line (`generation_retrieval.py`, `generation_planning.py`, `auto_reference_negation.py`, `auto_reference_safety.py`, `requirement_ledger.py`).
2. How the reviewed negative scope and dependencies are represented in the ledger.
3. `unicodedata` behaviour for NFKC, script detection and default-ignorables on the installed CPython 3.12.

### Configuration impact

| Setting | Schema | Profiles and examples | Notes |
| --- | --- | --- | --- |
| `generation_pipeline.retrieval.max_keyword_characters` | `GenerationRetrievalSettings` (`config.py`), int 1..4096 (the knowledge contract cap) | `configs/dev.yaml`, `configs/linux-h200.yaml` (the only profiles that declare the block; both keep `mode: "off"`, so the block stays out of the dump and no digest changes) | Bound on the normalized generation keyword query. |
| `generation_pipeline.retrieval.keyword_scripts` | same, non-empty unique tuple of `latin`, `han` | same | Letter scripts the generation keyword gate admits; each has a closed cue list. |

The cue lists themselves are `safety-bound` literals (not settings). No other runtime setting changes.

## Completion report

### Result

Implemented Option 3. Generation keywords are open-vocabulary under a fail-closed invariant. The correction path is byte-for-byte unchanged.

- `generation_keyword_gate.py` (new) is the surface gate. It covers denial cues (after NFKC, case, confusable and diacritic folding, matched on whole tokens), structure, script and reference safety, and the roster-subject gate.
- `generation_keywords.py` (new) holds the ledger rules:
  - The negative scope is the reviewed scope plus dependency paths from every NEGATIVE requirement.
  - Every segment that holds a keyword span is screened for cues.
  - `original_denied_texts` implements N1.
- `generation_retrieval.py`:
  - Uses the new extraction.
  - Adds `keyword_gate(settings)`.
  - Ignores function words in the caller overlap.
  - Adds glued-affix overlap: "dogless", "hatfree" and "sleeveless" now deny "red dog", "hat" and "sleeves". This is a sibling of the a2 F1 class: on the base commit, `entity:dogless` let caller `red dog` through. The Hypothesis property below found it.
- `generation_references.py`: allocation uses `generation_subject_is_safe` instead of the closed-vocabulary `subject_is_safe`.

### Research evidence

| Source and version | Raw or summary | Finding | Evidence class |
| --- | --- | --- | --- |
| `generation_retrieval.py:250`; `auto_reference_keywords.py:105,186,233`; `auto_reference_negation.py:116,123,244`; `auto_reference_safety.py:377` @ `7be1b36` | summary | The old flow passed every ENTITY through `clause_negation_proven` → `positive_text_supported`, a closed set of 192 `POSITIVE_CONTENT_WORDS`. The allocation subject check was also closed-vocabulary, so open keywords would always end as `dropped_subject_unresolved`. | code inspection |
| `reviewed_ledger.py:117,131,143,528,1177` | summary | `reviewed_negative_scope` taints whole segments: a lexicon cue, NEGATIVE ids with their direct `depends_on`, overlaps, then dependents. It raises on `except`/`lack*`, on multiple markers and on scripts outside Latin/CJK (`_build_view`). | code inspection |
| `requirement_ledger.py:467-476,796,855,898`; `prompt_segments.py:362,394` | summary | `depends_on` is allowed only on dependent kinds (NEGATIVE included). Targets must be ENTITY requirements in the same segment, so a NEGATIVE path has depth 1 under contract v3. Ambiguous excerpts are rejected. Any uncovered alphanumeric unit makes the ledger `needs_review`. | code inspection |
| CPython 3.12.10, `unicodedata` 15.0.0 | raw probe | NFKC of fullwidth `ｎｏ` is `no`. NFKD keeps đ. U+3164 is default-ignorable. U+200C/D, U+00AD, U+2060 and U+FEFF are Cf; U+E000 is Co; U+0378 is Cn. `numeric('〇')` is 0. | experiment |
| `knowledge_auto_bundles.py:445,473`; `knowledge_unicode.py:300,308`; `editor_contracts.py:44` | summary | `normalize_ingress_text` applies NFC (not NFKC), strips Cc/Cf/ignorables and case-folds. Kana and hangul map to HAN. `MAX_REFERENCE_SUBJECT` is 256. | code inspection |
| `.tmp/pm-state/vocab-premortem-gemini-20261010.md` §4 | summary | UNI-01/04/05/06: the code gives whole-prompt `negation_scope_unproven`, not an ingress 422. NEG-02 (`except`) and QTY-04 are stricter than the pre-mortem predicted. CLR-04 has no "additive check". FLR-05 has no `gemini.cloud_references` setting (the input is `cloud_route`). `auto_reference_keywords` does exist. The tests assert the code's behaviour. | code inspection vs. Gemini analysis |

### Checks

| Check | Result |
| --- | --- |
| Delta tests (gate, attacks, retrieval, references, retrieval config and service, off-golden, hash scopes, auto_reference keywords/safety/negation, auto-bundle inputs), `-n 2` | 884 passed, 1 skipped; config file rerun after its last edit: 62 passed |
| Wider profile and pin sweep (`test_config`, `test_auto_reference_config`, `test_editor_smoke`, `test_embedding_server_legacy_wire`, `test_r3_semantic_attestation`, and others) | 930 passed, 1 skipped, 1 failed. The failure is pre-existing: `test_r3_semantic_attestation.py::test_r3_automatic_review_mode_never_completes_a_placement_child` fails identically on an untouched `7be1b36` tree. |
| Attack table | 31 rows in `test_generation_retrieval_attacks.py::ATTACK_TABLE`; a meta-test checks that every row names an existing test |
| Hypothesis | (a) `test_no_text_with_a_listed_cue_is_ever_admitted_property`, plus the reviewed-lexicon alignment property; (b) `test_no_entity_in_the_negative_scope_is_ever_admitted_property` (independent BFS oracle) and `test_a_denied_tags_object_never_returns_through_the_caller_property` |
| Unchanged correction | `git hash-object` equals `7be1b36` for `auto_reference_keywords`, `auto_reference_negation`, `auto_reference_safety`, `reviewed_ledger`, `auto_reference_client` and `correction_runtime`. `config.py` changes only `GenerationRetrievalSettings`. Behaviour test: `test_the_correction_path_keeps_the_closed_vocabulary`. |
| ruff format --check / ruff check / mypy src | quoted in the handoff |

### Mutants (copied allowlist tree, focused tests, `-n 2`)

| Mutant | Result |
| --- | --- |
| M1 negation stems dropped | killed (gate `lacking wheels`) |
| M2 blank symbols no longer split | survived: redundant. The second view (ignorables split) and the control-character refusal still refuse; the gate and attack tables pass under the mutant. |
| M3 clause screen off | killed (ATK-NEG-05) |
| M4 NEGATIVE accepted without a dependency | killed (N1 no-dependency row) |
| M5 glued-affix overlap off | killed (ATK-NEG-06, caller property) |
| M6 zero numerals ignored | killed (ATK-QTY-02) |
| M7 raw subject length unchecked | survived at first; the new row `"e\N{COMBINING ACUTE ACCENT}" * 129` was added and the replay is killed |
| M8 script uniqueness check dropped | killed (config refusal) |
| M9 configured scripts ignored | killed (configured-gate test) |

The later edits only swapped literal characters for `\N{}` escapes, applied `pairwise` and added a `Final` annotation. The code-point sets were verified equal, so the mutants were not replayed.

### Coverage on the 60 R3-E2E prompts (offline, labelled double)

The planner double (`.tmp/vocab/coverage.py`) splits each segment into function-word runs (RELATION) and content runs of at most 4 words (ENTITY). It measures gate admission, not planner quality. Before = the `7be1b36` tree; after = this worktree; same ledgers; `max_keywords=4`.

| Measure | Before | After |
| --- | --- | --- |
| Trusted ledgers (double) | 52 | 52 |
| Prompts with requested keywords | 0 | 44 |
| Prompts capped | 60 (negation_scope_unproven 52, ledger_untrusted 8) | 29 (query_unsupported 11, ledger_untrusted 8, negation_scope_unproven 8, dropped_subject_unresolved 2) |
| Keyword statuses | 298 excluded `negation_scope_unproven` | request 175 (173 usable), keyword_limit_exceeded 108, query_unsupported 15 |
| `needs_reference` prompts with a usable keyword | 0 / 12 | 11 / 12 (e2e-042: the double's ledger is untrusted) |
| PM `reference_queries` sharing a word with a usable keyword | 0 / 35 | 28 / 35 |

### Over-blocks (each one fails closed and drops or caps only a reference)

| Class | Instances | Acceptability |
| --- | --- | --- |
| Reviewed scope rejects multi-marker negation | e2e-023, 024, 025, 026, 030, 040, 051, 060 | Acceptable. These are all negation-class prompts with `needs_reference: false`; invariant 2 requires the reviewed scope. |
| Possessive `its` read as deixis | e2e-028, 035, 044, 049, 050 (×2) | Over-block of real entity phrases; PM question Q3. |
| `left`/`right`/`above` read as deixis | e2e-017, 019 (×2), 036, 048, 058 (×2), 059 | Mostly the double's artefact (spatial phrases a planner labels RELATION). `above` is a real over-block. Acceptable. |
| Non-zero numeral | e2e-044 (`16 strings`); `Boeing 747` | Acceptable: COUNT owns quantities, and an index number could name an image. |
| Subject punctuation (period, comma, parenthesis) | e2e-005, 041 (the double's comma merges), e2e-057 (`(Balaeniceps`); `Dr. O'Connor` | Acceptable: the editor subject alphabet. |
| Unaccented Vietnamese / foreign-list collisions | `cho`, `cha`, `bo`, `vang`, `chua`, `dung`, `nem`, `ga`, `mai` | Acceptable: unaccented text is ambiguous. |
| Vietnamese syllable whose skeleton is an English cue | `nơ`, `nở`, `nổ`, `nốt`, `nó` | Acceptable: a marked syllable cannot be told apart from a diacritic-evasion form. Since R3-GATE-ACCENT only the `no`/`not` skeletons remain; marked syllables of `ban`/`non` (`bàn`, `bán`, `nón`) are admitted (`tasks/R3_GATE_ACCENT_TASK.md`). Since R3-GATE-NOFAMILY (decision 385) the seven real words `nô nốt nơ nó nở nổ nợ` are admitted as well (closed list, raw token after NFC and case folding, no default-ignorable character inside); `nỗ`, `nò`, `nõ`, `nọ` and every look-alike still refuse (`tasks/R3_GATE_NOFAMILY_TASK.md`). |
| Vietnamese compound holding a cue word | `không gian`, `không khí`, `thiếu nữ`, `chân không`, `trên không`, `chân dung`, `chan dung` | Since R3-GATE-COMPOUNDS (decision 385) these seven are admitted as a closed, position-bound phrase table (exact NFC spelling, ASCII spaces only, same decision in every view, one occurrence frees only its own cue word; `chân không`, `trên không` and the unmarked `chan dung` only when clause-final, judged on the whole text; the marked `chân dung` with no follow-up condition, decision 389). Real negation (`không có nón`, `không không gian`, `không gian không có cây`, `chân không có giày`, `chân dung không có mũ`) and unmarked spellings (`khong gian`) still refuse. Residual over-admission: `thiếu nữ trang`, `không gian bếp`, `không khí hậu`; accepted over-refusal: `trống không`, `trên không trung`, `chan dung cô gái` (`tasks/R3_GATE_COMPOUNDS_TASK.md`). |
| Privative and stem words | `stainless`, `wireless`, `carefree`, `exceptional`, `removable` | Acceptable: mirrors the reviewed `_ABSENCE_TAINT`. |
| Image nouns | `photo frame`, `picture frame`, `photon`, `picturesque` | Acceptable: reference safety. |
| Glued-affix caller overlap | caller `red` after an original denial of `bored` | Acceptable: only an optional caller keyword is dropped. |
| N1 residue for originals | `kitchen` in "a kitchen with no microwave" stays excluded as an ORIGINAL keyword (`negated`) | Allowed by invariant 2; PM question Q1. |
| `negative:red` blocks caller `red scarf` | kept | PM question Q2. |
| Untrusted double ledgers | e2e-018, 022, 027, 029, 042, 053, 054, 056 | Artefact of the double's coverage, not of the gate. |

### PM questions (conservative choice taken)

1. Should originals also use the refined N1 rule (a cue bound by a NEGATIVE with a dependency that reaches the segment end)? Kept: reviewed segment taint, as the invariant states.
2. Should `negative:red` stop blocking caller `red scarf`? Kept blocking: telling it apart from `red dog` needs vocabulary knowledge.
3. Should possessive `its`/`their` stop counting as deixis inside a trusted ENTITY span? Kept refusing.

### Configuration audit

| Value | Configuration path | Validation | Profile | Override / failure test | Literal class |
| --- | --- | --- | --- | --- | --- |
| Keyword length bound 128 | `generation_pipeline.retrieval.max_keyword_characters` | StrictInt 1..4096 (`KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS`); mandatory | dev, linux-h200 | `test_the_keyword_gate_limits_flow_through_with_non_default_values`, `test_the_configured_keyword_bound_and_scripts_are_observed`; refusals 0, 4097, True, "128", missing | configurable |
| Admitted scripts `[latin]` | `generation_pipeline.retrieval.keyword_scripts` | non-empty unique tuple of `latin`/`han`; mandatory; Literal aligned with `KEYWORD_SCRIPTS` (tested) | dev, linux-h200 | same tests; refusals `()`, duplicate, `cyrillic`, a bare string, missing | configurable |
| Cue, image-noun, deixis and blank-symbol lists; letter ranges | `generation_keyword_gate.py` | — | — | gate tables and properties | safety-bound (provenance in the module docstring) |
| `_IGNORED_WORDS`, `_MIN_AFFIX_WORD = 3`, `_MIN_PLURAL_WORD` | `generation_retrieval.py` | — | — | N1 and caller-property tests | safety-bound |
| `_SEGMENT_TAIL` | `generation_keywords.py` | — | — | N1 short-of-end row | safety-bound |
| Refusal codes, `NEGATION_SCOPE_UNPROVEN`, `_FAMILY_SCRIPT` | gate and keywords modules | — | — | asserted throughout | protocol-bound |
| `MAX_REFERENCE_SUBJECT` (256, imported) | `editor_contracts.py` | — | — | subject table | protocol-bound |

Committed profiles keep `mode: "off"`, so the block stays out of the dump and no configuration digest changes (`test_the_tracked_profiles_keep_generation_retrieval_off_and_out_of_the_dump`, off-golden).

### Hash scopes (every `implementation_*` digest, base vs. worktree)

- **Changed (11):**
  - `embedding_live_smoke`
  - `flux2_private_http`
  - `gemini_reference_smoke`
  - `gemini_smoke`
  - `image_generation.implementation_digest`
  - `images_edit_qualification`
  - `images_edit_served` (capacity-one and micro-batch)
  - `qwen21` HTTP
  - `reviewed_placement`
  - `wp8.implementation_closure` (new members `generation_keyword_gate.py`, `generation_keywords.py`)
- **Unchanged (6):**
  - `editor_smoke`
  - `flux2_smoke`
  - `editor_concurrency_smoke` service
  - `flux2_service_concurrency_smoke` service
  - `qwen21` base and service
- **Pins:** `git grep -F` for the 11 old digests finds no tracked pin, so no pin changes. Stored live evidence bound to these scopes becomes stale, as with a2.

### not_run

- **Full suite:** worktrees never run it; it runs at the R3 batch merge.
- **Windows/Ubuntu CI:** pushes are held.
- **GPU, live planner and knowledge-service tests:** CPU-only task, so live ledgers were not measured; the coverage uses a double.
- **Hypothesis `explore` profile:** reviewer hunt.
- **Mutant replays after the escape-only edits:** behaviour-neutral, and the code-point sets were verified.
- **Coverage rerun after the same edits:** same reason.

### Lesson candidate (for the PM at acceptance)

- **Symptom:** the Write/Edit tools decode `\uXXXX` in their arguments, so escaped confusables and invisible characters land in files as literal characters (RUF001, unreadable tests).
- **Prevention:** write `\N{NAME}` or `chr(0x...)` in Python sources, and check the bytes with `grep`/`od` after writing.

## Attempt a2 (fixes the PM-triaged list from both a1 reviews)

Changed files:
- `src/image_correction/generation_keyword_gate.py`
- `src/image_correction/generation_retrieval.py`
- `tests/unit/test_generation_keyword_gate.py`
- `tests/unit/test_generation_retrieval_attacks.py`

`generation_keywords.py`, `config.py`, the profiles and `auto_reference_safety.py` are byte-identical to `fe1c035`.

### Fix table

| ID | Class and root cause | Fix | Tests |
| --- | --- | --- | --- |
| V1 (P1) | **Comparison under different folding.** The caller overlap compared `_fold` views only, so `pinata` against a denied `piñata` (and the reverse) missed. | `_views(text)` gives `_fold` plus the new public `gate.skeleton_text` (NFKC, casefold, mark stripping, `_CONFUSABLES`, `_LATIN_FOLDS`, joined single-letter runs). The denial side and the caller side now both use both views, for tags and prose alike. | `test_v1_an_accent_variant_of_a_denied_object_is_excluded` (10 rows, both directions: piñata, café, jalapeño, dög, DÖG, `d-o-g`, NFD); `test_v1_a_prose_denial_blocks_the_unaccented_caller_spelling` ("A birthday party with no piñata."). The caller property now draws accented nouns and ten caller forms (plain, marked, NFD, upper, letter-spaced) and asserts on `skeleton_text`. |
| V2 (P1) | **Denylist parity.** Families that the old `subject_is_safe` refused were absent from the new allowlist gate. | Ported as safety-bound lists, with `auto_reference_safety.py` unchanged:<br>• number words (English and 7 languages)<br>• Roman numerals 2..89, unmarked only<br>• image nouns: fig/figs/figure/figures/exhibit/example/figura, plus glued forms and index markers<br>• deixis: other/another/last/next/final/top/bottom/upper/lower/middle/center/both/each/following/earlier/later/attached/uploaded<br>• weak nouns within ±2 of a deixis word<br>• joined 2-3 token and single-letter-run spellings<br>• Vietnamese numbers, deixis and weak nouns (khung bản tấm bức trang tệp)<br>• CJK image characters, ordinal `第`, and the position characters 左右前后後另上下, now standalone<br>`dog two` and `dog 2` are both NUMERAL. | `test_numbering_and_pointing_words_are_refused` (27 rows; each also checks the subject is refused); `test_marked_or_longer_words_are_not_roman_numerals`; parity property `test_the_gate_refuses_everything_the_correction_denylists_refuse_property` (whatever old `_has_numeral`, `_raw_refuses` or `_skeleton_refuses` refuses, the gate refuses); `test_v2_numbering_and_relative_keywords_never_reach_the_roster` |
| V3 (P2) | **Lexicon completeness.** | Added:<br>• English: skip, drop, delete, erase (all inflections), `all but`<br>• Vietnamese: cấm, tránh, xóa/xoá, ko, hok, xoa<br>• Chinese: 去掉, 拿掉, 冇<br>• `tranh` as a Vietnamese image noun<br>Non-ASCII is written as `\N{}`. | `test_the_a2_removal_and_slang_cues_are_denials`; `test_plain_words_left_out_because_of_a_real_collision_stay_admitted` |
| F3 (P3) | **Unfoldable Latin look-alike.** | `_LATIN_FOLDS` maps æ→ae, œ→oe, ð→d, þ→th. Any other admitted Latin letter whose skeleton is empty (ŋ, ħ, ĸ, ƞ, ɑ, ...) makes cue absence unprovable, so `_word_denial` refuses it as NEGATION_CUE. This also flags clause segments. | `test_a_latin_letter_without_an_ascii_fold_makes_cues_unprovable`; `test_latin_letters_with_a_listed_fold_stay_admissible`; `test_the_skeleton_view_folds_marks_look_alikes_and_letter_runs` |
| F5 (P3) | Missing tests for the NEGATIVE-span denial and the joined-query cue reason. | Tests only. | `test_a_requirement_overlapping_a_negative_span_is_denied_to_the_caller` (kills MR3); `test_a_cue_formed_only_by_the_joined_query_excludes_with_the_denial_reason` (kills MR2) |
| F6 (P3) | Per-test `max_examples` overrides. | Both `@settings(max_examples=...)` decorators were removed, so the `ci`/`explore` profiles now govern. | Explore run: 5 properties passed |

Other test edits:
- The `ɑpple` SCRIPT_UNSUPPORTED row was removed. The letter now refuses as NEGATION_CUE and is covered by the F3 test.
- The CLR-03 flood test now uses consonant-only names, because `object ba` is now NUMERAL (Vietnamese "three").

**Side effect on R1/R2:** none. V1 changes only the caller overlap. R2 (contradictory tags) lives in original extraction, and R1 (cross-sentence negation) is cross-segment. Both stay residuals.

### Sibling sweeps

- **V1:** checked precomposed and decomposed marks in both directions, case, letter-spaced and hyphenated runs, plurals and glued affixes. All are covered by the view pair and the property.
  - Cyrillic and fullwidth caller forms are refused by the gate before the overlap.
  - Not covered: synonyms (out of scope).
  - Opus note N1 (`_IGNORED_WORDS` holds nouns such as `can`, `show`) is untriaged and unchanged.
- **V2:** every family in `auto_reference_safety` was enumerated and ported, and the parity property guards future drift. The Roman range was widened from the old list to 2..89.
- **V3:** the following were left out on purpose because of a real collision or because the evidence is too weak:
  - `cam` (orange)
  - `tranh` as a cue (it is the image noun "painting")
  - `k`
  - `hong`/`hông` (pink, hip)
  - `hide`
  - `fewer`
  - the misspellings khóng/khòng/chẵng
  - `空` (sky, empty)
  - the `un-`/`anti-` prefixes
  - `nary`
  - glued `nodog`

  The gate comment records the Vietnamese exclusions.

### Mutants (changed lines only; copied tree, focused tests, `-n 2`, `-X faulthandler`; script `.tmp/vocab-a2/mutants.py`)

| Mutant | Result |
| --- | --- |
| MA1 skeleton view dropped (V1) | killed, 12 failed |
| MA2 unfoldable Latin ignored (F3) | killed, 5 |
| MA3 number words dropped | killed, 6 |
| MA4 Roman numerals dropped | killed, 3 |
| MA5 joined spellings and weak window dropped | killed, 3 |
| MA6 letter runs not joined | killed, 2 |
| MA7 CJK position characters dropped | killed, 3 |
| MA8 glued head forms dropped | killed, 1 |
| MR2 replay (reviewer): denial reason mapping dropped | killed, 1 |
| MR3 replay (reviewer): NEGATIVE-span overlap denial dropped | killed, 1 |

### Checks

| Check | Result |
| --- | --- |
| Delta suite (same 12 files as a1), `-n 2` | 961 passed, 1 skipped |
| Gate and attack files rerun on the final bytes | 338 passed |
| Hypothesis `explore` profile, the 5 properties | 5 passed |
| `ruff format --check` (4 changed files) | `4 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` (configured `src/image_correction`) | `Success: no issues found in 234 source files` |

### Coverage (same double and ledgers as a1; `.tmp/vocab/coverage-after-a2.json`)

| Measure | a1 | a2 |
| --- | --- | --- |
| Prompts with requested keywords | 44 | 44 |
| Prompts capped | 29 | 41 (query_unsupported 23, ledger_untrusted 8, negation_scope_unproven 8, dropped_subject_unresolved 2) |
| Keyword statuses | request 175 (173 usable), limit 108, query_unsupported 15 | request 171 (169 usable), limit 91, query_unsupported 36 |
| `needs_reference` prompts with a usable keyword | 11 / 12 | 11 / 12 (e2e-042) |
| PM queries sharing a word | 28 / 35 | 27 / 35 |

### New over-blocks (each fails closed and drops only a reference keyword)

- **Count phrases with number words:** e2e-003, 006, 007, 008, 009, 010, 011, 021, 033, 048, 052.
- **Other relative and numbering words:**
  - `each` (e2e-007, 008)
  - `top` (e2e-021, 049)
  - `other` (e2e-034)
  - `following` (e2e-055)
  - `figs` and `the fruit` (e2e-052)

  None of these prompts needs a reference.
- **Probes:**
  - Henry VIII, size XL, Li, Formula One, top hat, first aid, "one dog"
  - figs (the fruit), example, water drops, drop earrings
  - Vietnamese `ba`/`năm`/`hai`/`thứ`/`sau`/`phải`
  - 上海, cạnh tranh
- **Unfoldable Latin letters:** 126 of the 706 code points in the admitted Latin ranges. Examples: H/h with stroke, kra, eng, T/t and b with stroke, hooked and IPA-like letters in U+0180-U+024F. They refuse as a denial.

### Configuration audit delta

None. No setting, schema, profile or example changed. Every new literal is a safety-bound list or regex in `generation_keyword_gate.py`, with its provenance in the module docstring:
- the cue, number, Roman, image, deixis and weak-noun lists, plus the Vietnamese and CJK lists;
- `_WINDOW = 2`;
- `_LATIN_FOLDS`.

`_views` in `generation_retrieval.py` adds no literal.

### Hash scopes (a1 `fe1c035` vs. a2, 18 scopes)

- **Changed:** `reviewed_placement` and `wp8.implementation_closure`. Members are unchanged; only content changed.
- **Unchanged:** the other 16.
- **Pins:** `git grep -F` for both old digests finds no tracked pin.

### not_run

- **Full suite, Windows/Ubuntu CI:** held for the R3 batch merge.
- **GPU, live planner and knowledge-service tests:** this is a CPU-only task. Coverage uses the labelled double.
- **Mutants on unchanged lines:** decision 110.
- **PM questions Q1-Q3:** the conservative choices are unchanged.

## Attempt a3 (fixes the a2 delta review `tasks/R3_VOCAB_WIDEN_A2_REVIEW_CLAUDE.md`)

This is a narrow redesign under a stated invariant (decision 130, review round 2).

Changed files:
- `src/image_correction/generation_keyword_gate.py`
- `src/image_correction/generation_retrieval.py`
- `tests/unit/test_generation_keyword_gate.py`
- `tests/unit/test_generation_retrieval_attacks.py`

Unchanged: `generation_keywords.py`, `config.py`, the profiles and `auto_reference_safety.py`.

### Invariant

**Word segmentation in the gate is an allowlist.**
- After NFKC, case folding, accent folding and look-alike folding, a word is a maximal run of letters, including their combining marks.
- Every other character splits a word:
  - ASCII and typographic apostrophes, and their NFKC forms (U+FF07);
  - modifier letters that NFKC does not turn into a letter (U+02BC, U+02BB, U+02C8, ...);
  - hyphens, dots, digits, and invisible and format characters.
- Digit runs are split from letters, as in `skeleton_tokens`. Every non-zero numeral refuses as NUMERAL and every zero numeral as ZERO_QUANTITY, so this is stricter than "letters and digits" and drops no refusal.
- Every refusal list reads these split words, on the caller side and the denied side alike. Both sides go through `_views`, which feeds `denial_cue_spans`, `denial_refusal` and `_reference_refusal`. The lists covered are negation cues, zero words, numbering, ordinals, Roman numerals, image and figure words, and position words.
- **Joined forms are read in addition, never instead.** `_views` yields the split view first, then three joined views:
  - apostrophes joined: `don't`;
  - invisible characters skipped: `n<ZWNJ>o`;
  - both joined. This is the a2 tokenization, except that NFKC apostrophe forms (U+FF07) and the four added apostrophe characters now join as `'`.

  So the union of refusals is a superset of a2.

### Fix table

| ID | Fix | Tests |
| --- | --- | --- |
| A1 (P2) | **Code:**<br>• `_tokens(join_apostrophes, skip_ignorables)` defaults to the allowlist split.<br>• `_character_class(joined=)` splits at modifier letters outside the joined view.<br>• `_is_apostrophe` also reads the NFKC form, so U+FF07 joins in the joined view.<br>• `_APOSTROPHES` adds U+02BB, U+02BD, U+055A and U+2035.<br>• `_views` yields 4 views, and `_reference_refusal` now reads all of them (it read only the joined view before).<br><br>**Result:** `other's`, `that's`, `second's`, `another's`, `VIII's`, `other’s`, `abbildung're`, `no'dog`, `nothing's`, `nobody's` and `ko's` all refuse. | `test_an_apostrophe_ending_never_hides_a_reference_word` (9 forms × 6 apostrophes: ASCII, U+2019, U+02BC, U+FF07, U+02BB, U+02C8). It checks the exact code on the prompt-span path, plus the public keyword and subject paths.<br>`test_an_apostrophe_never_hides_a_denial_cue` (8 × 6).<br>`test_an_apostrophe_between_admitted_words_stays_admitted` (O'Neill, cat's toy).<br>`test_a3_apostrophe_forms_of_reference_words_never_reach_the_roster` (end to end through `_keyword_set`).<br>**Parity property:** every word may carry an apostrophe ending (`s`/`re`/`ll`/`d` in the four forms), and the separators add `'` and `’`.<br>**Cue property:** new form `ending` (`nothing's`, `no'dog`). |
| A2 (P3) | Decided by the invariant: retrieval `_views` adds the caller's and the denial's skeleton without spaces, as a joined form in addition to the split words. `do g`, `d og` and `ki tte n` now meet `dog`/`kitten`; any split into pieces of any length is covered, not only short pieces. | Three rows in `test_v1_an_accent_variant_of_a_denied_object_is_excluded`. The caller property gains the form `{s}` (split after two letters) and asserts on the space-free skeleton. |
| A3 (P3) | Row `第几只狗` → NUMERAL. `几` has no numeric value (guard test `test_the_ordinal_row_has_no_other_numeral`). | `test_numbering_and_pointing_words_are_refused` |

### Sibling sweep (bug class: a separator inside a word hides a listed word)

- **Separators:**
  - ASCII `'`, U+2019, U+2018, U+201B, backtick, U+00B4, U+2032, U+2035, U+02B9, U+02BC, U+02BB, U+02BD, U+055A and U+FF07: split, plus joined;
  - other modifier letters (U+02C8): split, plus joined as before;
  - hyphen, dot, slash and digits: already split in a2;
  - invisible characters: split and skipped, both views as before.
- **Endings:** `s`, `re`, `ll`, `d`, `ve`, `t`, and a glued noun (`no'dog`).
- **Lists:** cue words, zero words, cue stems and privative suffixes, contractions (joined view), deixis, number words, Roman numerals, image nouns (plain and glued), weak-noun window, and the Vietnamese lists. Probe: all rows refuse with the expected code on the span path.
- **Bigram cues** (`other than`) still match on adjacent words of any view. A word with an apostrophe ending between them (`other's than`) is not a bigram. This is not an English cue form; recorded, no change.
- **Admitted controls:** `O'Neill`, `O’Neill` and `cat's toy` stay admitted.
- **Retrieval side:** `skeleton_text` already splits at every non-letter (`skeleton_tokens`); the space-free view closes A2.

### Over-block residuals (review R1-R6; recorded, no change)

| Residual | Status |
| --- | --- |
| R1: capped prompts 29 → 41 of 60 (count phrases, each, top, other, following, figs) | Parity with the old `subject_is_safe`; relaxing it changes product semantics (user decision). |
| R2: Henry VIII, size XL, Li, Formula One, first aid, top hat, one dog | Whole-token number, Roman and deixis words; fail-closed. |
| R3: Vietnamese `ba`, `năm`, `hai`, `thứ`, `sau`, `phải`; `cạnh tranh` | **PM decision pending user review.** The current refusal is kept. |
| R4: `上海` and other CJK position characters anywhere in a run | No CJK word segmentation; `han` is off in the committed profiles. |
| R5: 126 Latin letters without an ASCII fold refuse as `negation_cue` | Kept until a reviewed fold table exists. |
| R6: `drop`/`drops`/`skip` as cues (water drops, drop earrings) | Recorded in the gate comment. |

**New over-blocks from a3:**
- `one's`, `it'll` and the like now refuse; `it's` already did.
- The space-free caller view can drop an optional caller keyword whose cross-word spelling contains a denied word: `fire dog` against a denied `red`.

**Coverage double rerun** (`.tmp/vocab/coverage-after-a3.json`): identical to a2, row for row (41 capped, 169 usable keywords, 11/12 `needs_reference`, 27/35 PM queries).

### Mutants (changed lines only; copied allowlist tree, focused tests, `-n 2`, `-X faulthandler`; `.tmp/vocab-a3/mutants.py`)

| Mutant | Result |
| --- | --- |
| MB1 allowlist split views dropped (joined views only) | killed, 94 failed |
| MB2 reference lists read the last joined view only | killed, 57 |
| MB3 modifier letters no longer split | killed, 15 |
| MB4 NFKC apostrophe forms not recognized | killed, 2 (`don＇t`, `isn＇t`) |
| MB5 space-free caller view dropped | killed, 4 |
| MB6 replay of reviewer m2 (CJK ordinal check deleted) | killed, 1 (`第几只狗`) |

### Checks

| Check | Result |
| --- | --- |
| Delta suite (same 12 files), `-n 2` | 1074 passed, 1 skipped (symlinks unavailable on this host) |
| Hypothesis `--hypothesis-profile=explore -k property` (gate and attack files) | 5 passed |
| Gate file after `ruff format` and a docstring-only edit | 376 passed |
| `ruff format --check` (4 changed files) | `4 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` (configured `src/image_correction`) | `Success: no issues found in 234 source files` |

### Configuration audit delta

None. No setting, schema, profile or example changed. The new literals are safety-bound: the four added `_APOSTROPHES` entries, the view tuple in `_views` and the space-free view.

### Hash scopes (a2 `d83d559` vs. a3)

- **Changed (content only):** `reviewed_placement` and `wp8.implementation_closure`.
- **Unchanged:** the other 16.
- **Pins:** `git grep -F` for both a2 digests finds no tracked pin.

### not_run

- **Full suite, Windows/Ubuntu CI:** held for the R3 batch merge.
- **GPU, live planner and knowledge-service tests:** this is a CPU-only task. Coverage uses the labelled double.
- **mypy after the docstring-only edit:** it ran before that edit.
- **Mutants on unchanged lines:** decision 110.
- **Gemini delta review:** pending; it covers a2 and a3 together.
