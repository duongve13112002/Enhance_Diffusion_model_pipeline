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
| Vietnamese syllable whose skeleton is an English cue | `nơ`, `nở`, `nổ`, `nốt`, `nó` | Acceptable: a marked syllable cannot be told apart from a diacritic-evasion form. |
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
