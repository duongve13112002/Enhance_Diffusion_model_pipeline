> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NAME-IDENTITY task (P3 numerals inside proper names, P4 no-record identity keywords)

Brief: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-state/briefs/name-identity.full.md`. Decisions 355 (Phase A), 344; R-258, R-261 T2. High risk (pass/fail semantics, keyword gate).

## Brief header

- **Goal:** P3: a numeral that is part of an approved record's label or alias ("Landmark 81") stops refusing the keyword. P4: a trusted IDENTITY requirement with no approved, sent reference ends `completed_unverified`, never a pass on VLM memory.
- **Done check:** attempt-1 catalogue tests pass through `test_slot.py`; `ruff format --check`, `ruff check`, `mypy` clean on changed files; 3-10 mutants killed; the H5 strings behave as in the finish table below.
- **Scope:** files named under "Shared files"; nothing else without PM approval.
- **Run limit:** CPU only; no GPU, network, installs, paid calls; no git writes.
- **Trivial:** no.

## Task brief

- **Task name:** R3-NAME-IDENTITY. **Role:** implementer. **Model:** Opus 5.5 (`claude-opus-5-5`), Claude Code; effort not stated in the brief (not claimed).
- **Current status:** B1-B6 built; waiting for PM commit and review (see Handoff).
- **What was already done:** read the assessment note (P3, P4, H3, H5), the gap audit (H3, H5, II.6, II.7, IV.7, IV.11, IV.22), `docs/retrieval.md`, R-258/R-261, `generation_keyword_gate.py`, `generation_keywords.py`, `generation_retrieval.py`, `generation_references.py` (allocation, subject gate), `auto_reference_evidence.py` (cap map), `generation_acceptance.py` (identity judging, cap → `completed_unverified`), planner kind definitions (`requirement_planner.py:1496-1500`), ledger identity rules (`requirement_ledger.py:839-861`), `knowledge_auto_bundles.py` (request/entry shapes), `knowledge_text_projection.fold_lexical_text`, concept-retrieval brief and task file (read-only).
- **What must not be repeated:** the H5 probe (results are in the gap audit); re-reading the files above in full.
- **Ignored evidence paths:** None: no verdict here depends on ignored files.

## Step 0

### Findings that shape the plan

| # | Fact | Evidence |
|---|---|---|
| F1 | Digits (any script) are never waivable; only cardinal number words and Roman numerals have the R-239 ledger waiver. "Landmark 81" refuses `numeral` in the query and `subject_character` in the roster subject (non-letter character). | `generation_keyword_gate.py:1210-1248`, `:1647-1652` |
| F2 | A `query_unsupported` ORIGINAL keyword already caps the generation job (`GenerationKeywordSet.cap_reasons`), so H5 today is unverified, not a false pass; the gap audit's [A] for II.6 is wrong for generation. P3 is an intent-met fix, P4 the false-pass fix. | `generation_retrieval.py:152-156` |
| F3 | The knowledge bundle carries no record label or alias (`AutoBundleEntry`, `ReferenceBindingCandidate`); concepts have `preferred_label` and aliases only inside the knowledge service. Services share no filesystem (CLAUDE.md 8), so "check the record" needs a knowledge-protocol change. | `knowledge_auto_bundles.py:190-207, 389-399`; `references.py:361-381`; `knowledge_index.py:689` |
| F4 | The planner types a named place as `entity`; `identity` is "named person/character/brand/logo/design" and quoted text. So "Landmark 81", "Cầu Vàng", "Vịnh Hạ Long" usually get no IDENTITY item, and P4 keyed on IDENTITY alone does not cover landmarks. | `requirement_planner.py:1496-1500`; worked example B (`"SOUP"` is identity) |
| F5 | IDENTITY never forms a keyword (only ENTITY does); an IDENTITY item binds to an entity through `depends_on`. "No approved record" is therefore computed per bound entity: no keyword of it ended `matched` with a reference sent. | `generation_keywords.py:504-506`; `auto_reference_keywords.py:305-323` |
| F6 | Acceptance turns any cap into `completed_unverified` and judges identity only for sent references (`reference_identity_unconfirmed` is soft). A new cap reason needs no acceptance change. | `generation_acceptance.py:1128-1156` |
| F7 | With `retrieval.mode: off` (committed profiles) no keyword set exists, so a P4 cap there needs one branch in `generation_pipeline.py:2404-2407` (owned by r3-request-v2). | `generation_pipeline.py:2396-2409` |
| F8 | Concept retrieval (in flight) builds mentions, reranking and `no_concept` as eval modules, not wired into `generation_retrieval` yet; it rejects curated alias lists (decision 340). P3 matches only curator-approved labels and aliases, so it does not add a curated list. | `r3-concept-retrieval` src diff: `concept_*.py`, `reranker.py`, `config.py` |

### Unknowns and failure modes

1. Protocol change (F3) collides with concept-retrieval's planned `reference_retrieval.py` work; a version bump breaks old clients and stored bundles (resume).
2. Name keys: glued digits ("landmark81"), hyphens and spaces, diacritics and `đ`, confusables, fullwidth or non-ASCII digits, CJK numerals (五), Roman numerals (Ⅷ is NFKC-unstable and already refused as a compatibility form).
3. A lifted numeral in the roster subject could read as an image index in the compiled generator prompt ("image 81"); `prompt_image_indexes` behaviour on name subjects is unverified.
4. P4 over-capping: quoted sign text ("SOUP") is IDENTITY but is checked by reading, not by a record; capping it lowers intent-met with no honesty gain.
5. P4 under-coverage (F4): landmarks typed `entity` stay uncapped unless the planner's identity definition changes, which touches the planner contract (V13 text, byte budget test, live re-qualification).
6. Shared files with in-flight branches (`config.py`, committed profiles, `generation_pipeline.py`) cause merge conflicts.

### Questions (ranked; [U] = product semantics for the user, [PM] = technical)

1. **[U] Which IDENTITY items need an approved record?** R-261 ("unverifiable results never pass") already settles the direction of Q1: cap, so nothing is left for the user on capping itself. Open: should text the prompt quotes literally (`"SOUP"`, wholly inside one matched quote pair) be exempt, since it is verified by reading (T7) and needs no record? **Proposed:** exempt quoted literal text; cap every other trusted, in-scope IDENTITY item. Until answered, the conservative build caps quoted text too (exemption off by profile).
2. **[U] Landmarks and places (F4).** Should the planner type named places, landmarks, insignia and named cultural items as `identity` so P4 covers them? **Proposed:** yes, as a separate batch (B6) after B1-B5: planner text V14 plus offline tests; live planner effect `not_run` until a P5 qualification. Rejected alternative: cap every no-match ENTITY keyword (caps "a girl", "a dog").
3. **[PM] P3 protocol (F3).** **Proposed:** an optional per-keyword `name_key` in a new `auto-bundle-request-v2` (v1 still accepted); the knowledge service keeps only candidates whose concept `preferred_label` or alias has the same name key, in a new small module called by the auto-bundle handler, not inside `reference_retrieval` fusion (concept-retrieval owns it). The resolution echoes `name_matched: true`. May I edit `knowledge_auto_bundles.py`, `knowledge_api.py` (auto-bundle handler only), `auto_reference_client.py`?
4. **[PM] Name key and configuration.** **Proposed name key** (protocol-bound `name-key-v1`): `fold_lexical_text` (reused, no second fold), then drop spaces and hyphens only; it must hold a letter and a numeral; exact equality only (no fuzzy, so "landmak81" stays refused: typos are concept-retrieval's job). **Proposed profile values** (rule 315, committed in every profile, missing refused): `generation_pipeline.retrieval.name_numerals: record_match | refuse` and `generation_pipeline.acceptance.identity_without_reference: cap | uncapped`, plus `quoted_identity_exempt: bool` if Q1 is yes. They touch `config.py` and the committed profiles that both in-flight branches edit: rebase onto whichever lands first?
5. **[PM] Edit path.** Apply P4 to correction too (a new decision reason and cap in `auto_reference_evidence.py`), or defer to P5? **Proposed:** include as B5. Today edits get no references (H2), so every edit IDENTITY item would cap: correct under R-261, and it lowers 8 GB edit intent-met until P5 lands.

### Fail-closed invariant (decision 130)

- **P3:** a numeral token in a generation keyword is admitted only when ALL hold:
  1. Every other gate rule admits the text; ordinals, zero numerals, index markers and compatibility forms are never lifted.
  2. The trusted ledger proves the numeral inside the keyword's own ENTITY span (R-239 rules a-d: provenance, sole ENTITY, no COUNT or ATTRIBUTE overlap, no dependent COUNT), with no index word in the veto reach.
  3. The knowledge service, on the active snapshot, returns an approved concept whose label or alias name key equals the ENTITY excerpt's name key.
  
  References for that keyword come only from name-matched concepts; the subject lift covers only the matched name. Anything else keeps today's refusal and cap.
- **P4:** a trusted IDENTITY item outside the negative scope leaves the job pass-eligible only when a reference bound to one of its entities was sent (acceptance then judges identity). Otherwise the job gets cap `identity_unreferenced`. This includes retrieval off, no keyword, excluded, limit-exceeded, no match and a dropped reference.

### Bug-class catalogue (attempt-1 tracked tests; a fresh other-family pre-mortem may add to it)

| Class | Cases |
|---|---|
| Unicode/spelling | "Landmark 81", "landmark81", "LANDMARK 81", "Landmark-81", NBSP or ZWSP between the parts, fullwidth "８１" (compatibility refusal stays), Arabic-Indic "٨١" (no match unless the alias is spelled so), superscript and circled digits, Ⅷ, confusable Cyrillic "а", NFD vs NFC, `đ`/diacritics in the name ("Đường 9", "Quốc lộ 1A"), CJK "越南五身袄", Korean "랜드마크81", combining mark on a digit |
| Negation/quantity | "no Landmark 81", "Landmark 0" (zero stays never-lifted), "81 landmarks", "two Landmark 81 towers", COUNT bound to the entity, a second numeral outside the name in the same query, a name key with no letter ("81") |
| Identity/binding | an alias of record A while entries come from record B; partial match ("Landmark 81 Tower" vs "Landmark 81"); an attribute merged into the query; a caller-enhanced keyword (own ledger only); a retired, unapproved or rights-dropped record; a subject that differs from the matched name |
| Image-index confusion | "image 81", "photo 2 of Landmark 81", "Landmark #81", "№81", index heads ("Take 81", "Version 81") even when an alias exists; the compiled roster never yields an image index |
| P4 | sent reference (no cap); match but reference dropped (cap); no match (cap); retrieval off (cap); retrieval unavailable (existing cap kept); IDENTITY in the negative scope ("no Nike logo", no cap); bound entity excluded or limit-exceeded (cap); quoted forms `"…"`, `“…”`, `«…»`, `「…」` and mismatched quotes (if Q1 is yes); profile `uncapped` override |
| Protocol/platform | a v1 client against a v2 server and the reverse (refused, so a capped `retrieval_unavailable`, never silent); `name_key` bound into the request and bundle digests; a resumed job with a stored v1 bundle; a missing or invalid profile field refused |
| Lifecycle | no global cache of name keys across snapshots (the gate's `_VOCABULARY` stays tables-only) |

Grammars and binding logic get Hypothesis properties: the name key is idempotent; a lift never admits text that the gate refuses for a non-numeral reason; refusals are monotone under adding non-name text.

### Plan (batches; two task-file lines each when built)

| Batch | Work | Finish check |
|---|---|---|
| B1 | Gate and keywords: a `numeral`-only refusal probe in `generation_keyword_gate.py`, the ledger proof in `generation_keywords.py`, and a `name_key` on `GenerationKeyword` (status stays `query_unsupported` until matched) | Unicode, negation and image-index rows pass; existing gate, number-sense and script tests still pass |
| B2 | Protocol: `auto-bundle-request-v2` with `name_key`; knowledge-side name match (new module) reading concept label and aliases from the snapshot; resolution echoes the match; client parse | Protocol and binding rows pass; v1 still works |
| B3 | Allocation: a name-bound keyword uses only name-matched entries, and the subject lift covers the matched name only; otherwise `query_unsupported` and its cap stay | "Landmark 81" with a fixture concept is sent; without one it is capped |
| B4 | P4 generation: cap `identity_unreferenced` in `generation_retrieval.py` and `generation_references.py`, one retrieval-off branch in `generation_pipeline.py`, profile values | P4 rows pass; a pipeline test with doubles ends `completed_unverified` with the cap |
| B5 | (if Q5 approved) P4 in the correction path | Correction cap test |
| B6 | (if Q2 approved) planner identity definition V14 plus offline tests | Planner offline tests and byte budget test pass; live run `not_run` |
| Docs | At acceptance: `docs/retrieval.md`, the keyword-gate and auto-bundle protocol docs, the assessment note's P3/P4 status, `implementation-notes.md` | Docs match code |

**Finish table (H5 strings, fixture concept "Landmark 81" with alias "Landmark81"):** "girl, Landmark 81" and "bird past landmark81" are requested and name-matched; "landmak81" stays refused and capped; with no concept, "Landmark 81" stays capped; "image 81" is refused.

### Shared files (coordination)

- Gate and keywords (no in-flight edits): `generation_keyword_gate.py`, `generation_keywords.py`, `generation_retrieval.py`, `generation_references.py`.
- Knowledge protocol (Q3): `knowledge_auto_bundles.py`, `knowledge_api.py`, `auto_reference_client.py`, plus a new `knowledge_name_match.py`.
- Shared with r3-request-v2: `generation_pipeline.py` (one branch, F7).
- Shared with concept-retrieval and request-v2: `config.py` and committed profiles (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb*.yaml`).
- Only if Q5 or Q2 is approved: `auto_reference_evidence.py`, `auto_references.py`, `requirement_planner.py`.

### Research required before code

1. The knowledge snapshot: are concept `preferred_label` and aliases stored per indexed record and readable at query time? (`knowledge_index.py`, `knowledge_text_projection.py`, `knowledge_store.py`)
2. Auto-bundle versioning and digest binding (request → `ledger_sha256`, bundle hash), the v1/v2 coexistence path, and how `auto_reference_client` maps a refusal to `retrieval_unavailable`.
3. `reference_prompt_compiler.prompt_image_indexes` / `compiled_image_indexes` on a digit-bearing subject; the subject rules in `editor_contracts.py:204`.
4. The retrieval-off path: is `plan.keyword_set` None when mode is `off` (F7)? The stored-job resume shape (`generation_resume.py`).
5. Python 3.12.10 `unicodedata` (Unicode 15.0): `numeric("五")`, NFKC of Ⅷ, `８`, `①`, `⁸`; `fold_lexical_text` on digits and `đ`.
6. LESSONS digest entries on the gate and waivers; existing tests `test_generation_keyword_gate.py`, `test_generation_number_sense.py`, `test_generation_keyword_scripts.py`, `test_generation_keywords*.py`.

### Configuration impact

- **New (proposed, Q4):**
  - `generation_pipeline.retrieval.name_numerals` (`record_match | refuse`).
  - `generation_pipeline.acceptance.identity_without_reference` (`cap | uncapped`).
  - `quoted_identity_exempt` (bool, only if Q1 is yes).
  
  Each is validated in `config.py`, committed in every profile and refused when missing, with an override test and a refusal test each.
- **Protocol-bound:** `name-key-v1`, the request version, and the cap code `identity_unreferenced`.
- **Unchanged:** model, device, timeout, worker and concurrency settings (pure functions plus one existing HTTP call).

### PM answers (decision 355)

- Q1: `quoted_identity_exempt` profile value; the user chose exempt (decision 374): committed `true`; tests cover both values.
- Q2: the user approved B6 (decision 374); built in Step 14.
- Q3: approved as proposed (v2 request with optional `name_key`, `knowledge_name_match.py`, `name_matched` echoed, digests bind `name_key`, stored v1 bundles resume correctly). Stay out of `reference_retrieval.py` fusion.
- Q4: `name-key-v1` approved; the three profile values approved with committed `record_match`, `cap`, `false`; no rebase; list ignored local profiles needing the keys.
- Q5: B5 approved under the same `identity_without_reference` value.

## Steps

1. Research 1-6 done (table below). Design fixed in "Design" under Research evidence.
2. Deviation (needed, minimal): the auto-bundle freeze lives in `knowledge_production.py` (not `knowledge_api.py`); only its request-digest dict is replaced by the shared helper. Next: B1.
3. B2 built: `knowledge_name_match.py`; v2 request with `name_key` (v1 refuses a key); `_gate_candidate` drops `dropped_name_mismatch` first (unreadable concept list -> 409 `evidence_not_current`); resolution echoes `name_key` (`exclude_if` None); `auto_bundle_request_sha256` shared by service and client; client `_verify_binding` checks the echo. Existing 358 auto-bundle/client tests pass (v1 bytes unchanged).
4. B2 deviation: the echo is `name_key` itself, not a `name_matched` bool: matched + echoed key equal to the request = name-matched; a separate bool would be a second, derivable field with its own consistency rule.
5. B1 built: gate `NameDigitWaiver`, `digit_runs`, `_name_digit_run` (ASCII, not all zeros, no glued letter/mark/numeral, no numeral joined through one character), `digit_in_name_position` (D1-D5); `_reference_refusal` lifts only waived runs; subject gate takes `waived_digits`. `generation_keywords._sense_scope` (rules a, c, d shared with `number_waiver`), `name_digit_waiver`, extraction `waived_digits`/`name_keys` under required `name_numerals`.
6. Config: `retrieval.name_numerals`, `acceptance.identity_without_reference`, `acceptance.quoted_identity_exempt` (refused with `uncapped`), added to the 6 tracked profiles and test factories. Next: pass `name_numerals` at `generation_retrieval` call sites + `GenerationKeyword.name_key/waived_digits`, then B3 allocation, B4, B5, tests, pre-mortem merge (file `.tmp/pm-state/name-identity-pm-g.md`).

7. B3 built: `GenerationKeyword.name_key/waived_digits` (set together); v2 request when any keyword has a key; allocation treats an echo other than its own key, or an unmatched name-keyed keyword, as no match plus cap `query_unsupported`; subject lift only without image indexes. Existing 1899 gate/keyword/retrieval/auto-bundle/client/config tests pass; "Henry 8" moved out of the never-waived list (it is now the P3 record-match path).
8. B4 built: `generation_keywords.ledger_negative_scope` (planner-typed core split out of `generation_negative_scope`, behaviour unchanged); `generation_retrieval.identity_unreferenced` + `IDENTITY_UNREFERENCED` + `_wholly_quoted` (pairs `"…"` even-count, `“…”`, `«…»`, `「…」`; span with or without the quotes); pipeline calls it once after `sent_records` (every path incl. retrieval off and resume) with `original_prompt_envelope(run.job_id, prompt)`. Deviation: the pipeline has no planner settings, so a structured prompt's reviewed ancestor-key negation is not read (over-cap, fail-closed; residual). Untrusted ledger: no extra cap (already `ledger_untrusted`). Not added to bundle `CAP_REASONS` (job cap, not a bundle cap).
9. B5 built (PM decision pending user review): `_correction_pass_is_bound` refuses a claim when the job carries `identity_unreferenced` (correction reuses the ledger and frozen bundle; identity judged only for sent references). Standalone correction profiles have no `generation_pipeline.acceptance`, so the standalone edit service is NOT covered (would need a correction-side key; question for PM). Over-cap residual: a correction that itself sends the reference the generator dropped still cannot rescue the job. 1318 pipeline/correction/resume tests pass unchanged.
10. Tests: `tests/unit/test_generation_name_identity.py` (163 pass): name keys (Zs/Pd/zero-width pinned, Eth vs Đ), concept keys, accepted/refused keyword lists, refuse mode, prose lift/negation/count veto, gate lift property (only numeral refusals lifted, monotone), allocation echo binding, index-noun names never reach the roster, v1 resume allocation, end-to-end client+freezer (v2 body, label/alias match, no/other/withdrawn concept caps, v1 body kept, stripped echo refused), null vs absent digest, server key refusals, P4 unit (sent vs matched, empty `depends_on`, negative scope direct and transitive, untrusted, unprovable scope, quote pairs), config keys, pipeline (retrieval off caps; generator limit 0 drops a matched reference and caps, limit 4 does not). Correction-stage property oracle and no-rescue test extended with `identity_unreferenced`.
11. Pre-mortem finding fixed (1.4): `name_key` accepted an enclosing mark ("Landmark 8⃝" keyed `landmark8⃝`); now only Mn/Mc marks on a letter or mark. Scanner finding fixed: `identity_unreferenced` renamed `check_identity_unreferenced` (the config-effect scanner reads names with "identity" as evidence-only).
12. PM decision 374 applied: `quoted_identity_exempt: true` in the 6 committed profiles and the test factory; tests cover both values. B6 approved: build after B1-B5 (planner V14 text, offline tests, byte-budget test; live `not_run`).
13. Scanner row added: `references.ReferenceConcept` in `_RECORD_CLASSES` (`tests/support/config_effect_allowlist.py`), validated by `knowledge_name_match`. The earlier targeted run had 4861 passed, 2 failed (both scanner failures), 1 skipped; both scanner failures are fixed now.
14. B6 built (decision 374):
    - Planner text V14: identity = "named person/character/brand/logo/design/place/landmark/insignia/cultural item (a bare name is also its own entity, same excerpt)"; `PLANNER_PROMPT_REVISION` V14; two revision pins updated; prompt doc and `prompts/README.md` row updated so they match the code.
    - Probe finding fixed: an IDENTITY on the same span as the ENTITY made rule c (`_SENSE_CONTAINERS`) veto the P3 digit, so "Landmark 81" typed V14-style lost its name key. `_SenseScope.contains(naming=True)` (P3 only) now admits an IDENTITY with exactly the ENTITY span and `depends_on == (entity,)`, not negative. Number words (R-239) are unchanged. An IDENTITY over "81" alone still vetoes. A wider span or a wrong dependency is already refused by the ledger (probe: untrusted).
    - Byte-budget test passes. Live planner effect `not_run` (no GPU or paid calls; P5 qualification).
15. Tests added:
    - `test_an_identity_naming_exactly_the_entity_confirms_the_name` (bare name and sentence, plus P4 sent and not sent).
    - `test_an_identity_over_the_digit_alone_still_vetoes_the_name`.
    - `test_number_words_still_refuse_an_identity_on_the_name`.
    - `test_an_all_zero_run_is_never_in_name_position`.
    - `test_v14_types_named_places_and_cultural_items_as_identity`.
    - `test_a_bare_name_as_entity_and_identity_is_trusted`.
16. Mutants (decision 110), on a scratch copy, focused tests only, `-n 2`: 10 run, 10 killed.
    - **First run:** M1-M7, M9, M10 killed. M8 survived: the gate's zero-quantity denial refuses "Landmark 0" before the lift, so `_name_digit_run`'s zero rule was a second guard with no test of its own. Added a direct `digit_in_name_position` test; the replay killed M8.
    - **Note:** the runner first mislabelled the xdist `-x` exit code 2 as "survived". Each of those runs showed a real failure.

    | Mutant | Target | Result |
    |---|---|---|
    | M1 | `name_key`: mark after a digit | killed |
    | M2 | allocation ignores an echo mismatch | killed |
    | M3 | P4: any entity counts as sent | killed |
    | M4 | P4: negative scope ignored | killed |
    | M5 | bound correction ignores `identity_unreferenced` | killed |
    | M6 | straight-quote parity flipped | killed |
    | M7 | server `name_key_not_in_query` off | killed |
    | M8 | all-zero run waivable | killed (replay) |
    | M9 | naming IDENTITY admitted for number words | killed |
    | M10 | naming IDENTITY of any span | killed |
17. Checks on the final bytes:
    - `ruff format --check`: "24 files already formatted".
    - `ruff check`: "All checks passed!".
    - `mypy` (11 changed src files): "Success: no issues found in 11 source files".
    - Final targeted pytest (71 files: `test_generation_*`, `test_knowledge_auto_bundle*`, `test_auto_reference_client`, `test_config*`, `test_planner*`, `test_requirement_planner`, `test_reference_prompt_compiler`): 5296 passed, 2 skipped (no symlinks on this host; pinned research converter absent).
    - Full suite `not_run`: worktrees never run it; CI is canonical.

## Completion report

- **Result:**
  - **P3:** "Landmark 81" and "landmark81" are requested with `name_key` `landmark81` and count as matched only when the knowledge service echoes that key for an approved active concept label or alias. Otherwise the request stays text-only and is capped.
  - **P4:** a trusted, in-scope IDENTITY with no sent reference of an entity it depends on caps the job `identity_unreferenced` → `completed_unverified`. This covers retrieval off, a dropped reference and resume. Quoted literal text is exempt per decision 374.
  - **B5:** a bound correction cannot complete such a job.
  - **B6:** planner V14 types named places, landmarks, insignia and named cultural items as identity.
- **Finish table (H5):**
  - "girl, Landmark 81" and "bird past Landmark 81" are requested and name-matched (fixture concept).
  - With no, another or a withdrawn concept, the result is `dropped_name_mismatch` plus a cap.
  - "image 81", "Picture 81" and "Landmark 0" are refused.
  - "landmak81" (typo) stays refused, as before: exact match only.
- **Pre-mortem (Gemini) triage:**
  - **Built as tests:** top-10 items 1-10 (map in the test module docstring).
  - **Refuted:**
    - 5.4: B5 only affects the claim of an already-capped generation job; standalone edits are untouched.
    - 6.3: downgrade is covered by the existing client status tests.
    - 7.3: `MAX_NAME_KEY_CHARACTERS = 256` is a protocol bound, not a defect.
  - **Real finding fixed:** 1.4, the enclosing mark.
- **Residuals (not built, fail-closed or nonblocking):**
  - Fold collisions between two approved labels give one key (both records stay curator-approved).
  - "the Landmark 81" and "two Landmark 81 towers" are capped, not matched.
  - "Landmark 81 Tower" (a mid-name digit) is refused.
  - "dog 2" is requested and then capped (no concept).
  - A tags `identity:` always caps (no binding syntax).
  - A structured prompt's ancestor-key negation over-caps P4 (the pipeline holds no planner settings).
  - The standalone correction service has no P4 (no `generation_pipeline.acceptance` there).
  - A correction that sends the dropped reference cannot rescue the job.
  - Number words under a naming IDENTITY ("Henry VIII" typed V14-style) stay refused, as under R-239 rule c. That matches today's behaviour for named persons; widening it needs a PM decision.
- **Ignored local profiles needing the new keys** (main checkout, `generation_pipeline` present; each needs `retrieval.name_numerals` when it has `retrieval`, and `acceptance.identity_without_reference` plus `acceptance.quoted_identity_exempt`; not edited, they are ignored user files):
  - `configs/evaluation/r3-gen-8gb.local.yaml`
  - `r3-gen-8gb-e2e.local.yaml`, `r3-gen-8gb-e2e-reference.local.yaml`, `r3-gen-8gb-e2e-correction.local.yaml`
  - `r3-gen-8gb-e2e-gemini.local.yaml`, `r3-gen-8gb-e2e-gemini.g3.local.yaml`
  - `r3-e2e-knowledge-profile.local.yaml`
  - `r3-count-{vlm,sam,claude,agreement}-run.local.yaml`
  - `zz-2bdec-v{1-think,2-cap768,3-reppen,4-temp}.local.yaml`
- **Docs:** at acceptance (decision 113): `docs/retrieval.md`, keyword-gate and auto-bundle protocol docs, the assessment note P3/P4/F4 status, `implementation-notes.md`, decision 374. Already changed so nothing contradicts the code: `prompts/vlm/requirement-planner.md`, `prompts/README.md`.
- **Not run:**
  - Live planner V14 effect, live knowledge service, GPU and paid calls (out of scope).
  - Full suite (CI is canonical).
  - Windows/Ubuntu CI dispatch (PM).

### Retained literals (changed path)

| Literal | Where | Class | Reason |
|---|---|---|---|
| `name-key-v1` | `knowledge_name_match.py` | protocol-bound | Key algorithm identity bound into the request digest |
| `auto-bundle-request-v2` | `knowledge_auto_bundles.py` | protocol-bound | Wire version; v1 is still accepted |
| `IDENTITY_UNREFERENCED = "identity_unreferenced"` | `generation_retrieval.py` | protocol-bound | Cap code in job records |
| `dropped_name_mismatch`, `name_key_invalid`, `name_key_not_in_query` | `knowledge_auto_bundles.py` | protocol-bound | Wire codes |
| `MAX_NAME_KEY_CHARACTERS = 256` | `knowledge_name_match.py` | protocol-bound | Parser bound on a wire field |
| `_KEY_MARKS = {"Mn", "Mc"}` | `knowledge_name_match.py` | safety-bound | Allowlist; Me (enclosing) marks forge digit lookalikes |
| `_ASCII_DIGITS` / `_DIGITS` | gate, name match | safety-bound | Only ASCII digits are waivable (compatibility forms refused) |
| all-zero run rule | `generation_keyword_gate._name_digit_run` | safety-bound | Zero is a quantity, never a name |
| `_QUOTE_PAIRS` (`"…"`, `“…”`, `«…»`, `「…」`) | `generation_retrieval.py` | safety-bound | Exact quote grammar for the exemption; a mismatched pair is not a quote |
| naming IDENTITY rule (same span, sole dependency) | `generation_keywords._SenseScope.contains` | safety-bound | Fail-closed proof that an IDENTITY names the ENTITY |
| `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V14"` | `requirement_planner.py` | artifact-bound | Prompt identity pinned by tests and the prompt doc |

No `configurable` literal is left in source and no `defect` was found.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| 1 labels at query time | `knowledge_index.py:540-622, 709-726`; `reference_retrieval.py:168-192`; `knowledge_auto_bundles.py:820-836` | raw | Each `RetrievalRecord.evidence_document` (snapshot-bound by `records_sha256`) holds `evidence[*].subject` = the concept dump (`concept_id`, `preferred_label`, `labels`, no description) of every active approved assertion subject; `snapshot_asset` already parses it with `loads_bounded`. Name match can run per candidate inside `resolve_keyword`, no store call. | code inspection |
| 2 versioning, digests | `knowledge_production.py:1077-1191`; `auto_reference_client.py:152-189, 522-583`; `knowledge_auto_bundles.py:200-207, 435-487` | raw | `request_sha256` is computed twice (service and client) over principal, `request_version`, job, ledger, destination and normalized keywords; idempotency keys on (principal, job, ledger, destination) and 409s on a different digest; the bundle digest covers every resolution field. v2 changes the digest by its version string; v1 digest bytes must stay identical (no `name_key` key). Client failures map to `AutoReferenceClientError` codes, generation turns them into `retrieval_unavailable` (`generation_retrieval.py:601-604`). | code inspection |
| 3 roster index scan | `reference_prompt_compiler.py:118-121, 293-314`; `generation_references.py:851-883` | raw | `prompt_image_indexes` reads only `<imageN>` and `image/img/picture/reference` + digits, so "Image 1 shows the Landmark 81." names index 1 only; a subject such as "Reference 81" would make `compile_generation_roster` raise, so the subject lift also requires `prompt_image_indexes(subject) == ()`. | code inspection |
| 4 retrieval off, resume | `generation_pipeline_runtime.py:425-448`; `generation_pipeline.py:2051-2076, 2363-2425` | raw | Mode `off` or an untrusted ledger: `keyword_set` is None. Resume restores the plan with `keyword_set=None` and the stored caps. `sent_records` (line 2425) is computed on every path, fresh or resumed, so the P4 check goes there once. | code inspection |
| 5 Unicode | probe `.tmp/r3-name-identity/probe_unicode.py` (Python 3.12.10, Unicode 15.0.0) | experiment | `五` is `Lo` with numeric 5; `Ⅷ`→NFKC `VIII`, `８`/`①`/`⁸`→`8`/`1`/`8` (all NFKC-unstable, gate refuses `compatibility_form`); `٨` is a stable `Nd`; `fold_lexical_text` keeps digits, folds `Đ`→`d`, does not apply NFKC (`８` stays) and keeps NBSP. So name-key-v1 admits ASCII digits only and refuses any other numeric or non-letter character (key None). | experiment |
| 6 lessons, tests | `tasks/LESSONS_LEARNED.md` digest; `tests/test_generation_keyword_gate.py`, `test_generation_number_sense.py` | raw (digest) | Fail-closed allowlists, class fixes, LF writes via Edit; no gate- or waiver-specific lesson. | documented |

### Design (from research; binding for B1-B5)

- **B1:** gate gets a `NameDigitWaiver` (same shape as `NumberWaiver`: per raw text the offsets of proven ASCII digit runs, `words` = the digit strings). Only the final "any numeric character" rule of `_reference_refusal` reads it; a run is waivable only if ASCII, not all zeros, not followed by a letter or digit-separator. `generation_keywords.name_digit_waiver` mirrors `number_waiver` rules a-d (provenance, own ENTITY span, sole ENTITY, no COUNT/ATTRIBUTE overlap, no dependent COUNT) plus the veto: a plain-word head before the run (glued or spaces only) inside the span, the run closes its clause, no index word or reference noun in `_veto_scope`. Then `name_key(raw[entity span])` must exist. Keyword status `request` with `name_key`; `GenerationKeywordSet.cap_reasons` unchanged for it.
- **B2:** `knowledge_name_match.py`: `name_key` (fold, drop `" "`/`"-"`, allowlist letters without numeric value + ASCII digits, needs both) and `record_name_keys(record)` from the evidence document. `AutoBundleRequest.request_version` v1|v2; keyword `name_key` only in v2 (validated fixpoint, contained in the compacted query). `resolve_keyword` drops a non-matching candidate as `dropped_name_mismatch`; resolution echoes `name_key` (absent when None, `exclude_if`, so v1 bundles keep their digest). One shared request-digest helper used by service and client; v1 bytes unchanged.
- **B3:** allocation: a name-keyed keyword counts as matched only when the echoed key equals its own and entries exist; otherwise `no_match_above_threshold` plus cap `query_unsupported`; text-only paths cap it too. Subject digit lift only for a name-matched keyword and only when `prompt_image_indexes(subject)` is empty.
- **B4:** `identity_unreferenced_caps(ledger, sent requirement ids, settings)` in `generation_retrieval.py`, called once after `sent_records` in `generation_pipeline.py`; in scope = not on a NEGATIVE path, not overlapping a NEGATIVE span, closed over dependents; quoted exemption only when the profile says so.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Numerals inside names: lift by record match or always refuse | `generation_pipeline.retrieval.name_numerals` (`record_match \| refuse`) | `config.py` Literal, required (missing refused) | `record_match` in the 6 committed profiles and `tests/config_factories.py` | override: `test_refuse_mode_keeps_every_digit_a_numeral_refusal`, `test_the_keyword_gate_limits_flow_through_with_non_default_values`; refusal: `test_generation_retrieval_config.py` invalid/None rows and missing-field loop | configurable |
| Unreferenced IDENTITY caps the job | `generation_pipeline.acceptance.identity_without_reference` (`cap \| uncapped`) | `config.py` Literal, required | `cap` in the 6 committed profiles and the factory | override: `test_p4_caps_a_job_with_retrieval_off` (`UNCAPPED` row); refusal: `test_the_acceptance_keys_are_required_and_validated` | configurable |
| Wholly quoted literal text exempt from the cap | `generation_pipeline.acceptance.quoted_identity_exempt` (bool) | `config.py` StrictBool, required; `true` refused with `uncapped` | `true` in the 6 committed profiles and the factory (decision 374) | override: `test_a_quoted_identity_is_exempt_only_when_the_profile_says_so` (false); refusal: `test_the_acceptance_keys_are_required_and_validated` | configurable |
| Generator reference limit dropping a matched reference | existing `reference_limit` (unchanged) | existing | existing | `test_p4_caps_a_job_whose_matched_reference_the_generator_limit_dropped` (0 caps, 4 does not) | configurable (existing) |
| Model, device, workers, timeouts, concurrency | unchanged | n/a | n/a | n/a (pure functions plus the existing auto-bundle HTTP call) | n/a |

## Handoff

- **Current status:** B1-B6 built and self-reviewed; checks in Step 17; stopped for PM commit and two reviewers. No git writes made.
- **What was already done:** Steps 1-17; completion report; configuration audit; retained literals; 10/10 mutants killed; scratch `.tmp/r3-name-identity/` deleted.
- **What the next agent must do:** PM: commit, send to two reviewers (high risk: pass/fail semantics, gate), update docs at acceptance (list in the completion report), add the new keys to the ignored local profiles listed, and decide whether number words under a naming IDENTITY should also be admitted.
- **What must not be repeated:** the H5 probe; Research 1-6; the Unicode probe (Step 1 table row 5); mutants M1-M10 unless their target lines change; the final targeted run on unchanged bytes.

## Fix round 1 (decisions 374, 375, 380; Sonnet implementer; reviews `R3_NAME_IDENTITY_REVIEW.md` F1-F5, Gemini READY)

### Step 0

- **Unknowns (ranked; all answered from code, none changes product semantics beyond decision 380):**
  1. Under `name_numerals: refuse`, do Roman/worded names keep the pre-380 R-239 lift? **Choice (conservative, reversible; "PM decision pending user review"):** yes, exactly the old behaviour (no key, no naming IDENTITY), because `refuse` is the setting for deployments whose knowledge service cannot take a v2 request.
  2. Does a plain-ENTITY name-form numeral ("Henry VIII" with no IDENTITY) become record-gated too? **Choice (same label):** yes under `record_match`, otherwise the planner typing the same words differently would bypass the record gate. Kinship tokens ("ba tôi") stay unkeyed.
  3. `name-key-v1` is amended in place (branch unmerged, no shipped bytes): the key no longer needs a digit; a numeral guard replaces it.
  4. JSON/XML syntax quotes versus user quotes: one "user view" of the raw prompt per `PromptFormat`; TAGS keeps its quotes as user text.
  5. Server key check stays "fixpoint and contained in the compacted query" (a digit-free key is now valid); recorded as a residual, not a defect (the key only narrows candidates).
- **Plan:** F2 `name_key` (digit-run integrity + numeral-token adjacency) -> 380 (`number_position_form`, `NumberWaiver.named`, `number_waiver(record_match, key)`, extraction key, `GenerationKeyword` invariant) -> F1 `_wholly_quoted(raw, format, item)` with the user view -> F3 digest check -> tests (pins, properties, catalogue, P4 JSON/XML/TAGS) -> ruff/mypy -> mutants -> report.
- **Finish line:** F1/F2/380/F3/F4 tests pass through the limiter; ruff format/check and mypy clean on changed files; 3-10 mutants killed; task-file section complete.

### Fix round 1 report

**F1 (P2) JSON delimiters counted as quotes.**
- Root cause: `_wholly_quoted` read the raw characters around the span, so the `"` that delimits a JSON string looked like a user quote pair. Bug class: container syntax mistaken for user content.
- Fix (`generation_retrieval.py`): `_quote_view(raw, declared_format)` builds the text a user could have quoted, with a source span per character, and `_wholly_quoted(raw, declared_format, item)` runs the old pair logic on it.
  - JSON: escapes decoded (`\"`, `\\`, `\/`, `\b\f\n\r\t`, `\uXXXX`); every bare `"` becomes `_SYNTAX_MARK` (not a quote, not whitespace).
  - XML: quotes inside tags, comments and processing instructions (honouring quoted attribute values) become `_SYNTAX_MARK`; text and CDATA quotes stay.
  - NATURAL_LANGUAGE, TAGS, OPAQUE: the raw text (no syntax quotes; TAGS keeps the quotes the user wrote).
  - Any other format: fail-closed (nothing is quoted). A span that cuts an escape never maps, so it is not exempt.
- Sibling sweep (tests in `test_generation_name_numerals.py`): format x quote pair matrix over TAGS, JSON, XML (quoted exempt only by profile, bare, mismatched) and natural language; JSON `{"entity": "cap", "identity": "Nike"}`, `{"identity": "Elon Musk"}`, partial and unmatched user quotes (capped); `{"identity": "\"SOUP\""}`, curly, guillemet, corner and `“..”` values (exempt); `\\` before a delimiter; XML attribute (both quote styles), comment, instruction, `>` inside an attribute; CDATA; unknown format; spans cutting escapes. The brief's `{"sign": ...}` key is `needs_review` in the real builder (untrusted, already capped `ledger_untrusted`), so tests use the `identity` key.
- Residual (fail-closed): an XML entity (`&quot;SOUP&quot;`) is not decoded, so it caps.

**F2 (P2) `name_key` merged distinct numerals.**
- Root cause: the key dropped every space and hyphen, including one between digits. Bug class: normalisation that equates distinct identifiers.
- Fix (`knowledge_name_match.py`): the ASCII digit runs of the raw text must equal those of the key (catches "Route 1-10", "Area 5-1", "Boeing 7 47", "Highway 1 10", and a nonspacing mark the fold removes between digits); two numeral tokens (a digit run or a Roman token of I, V, X, L) never meet across a dropped space or hyphen ("Louis X IV", "Henry V III", "Route 1 V"). Other separators (dots, slashes, every Unicode dash or space, zero-width, soft hyphen) already failed the allowlist and are now pinned for digit-separator-digit.
- Tests: 23 no-key pins, key pins ("Route 110", "Area 51", "Boeing 747" keep theirs), pair pins, and two Hypothesis properties with an oracle that uses neither `digit_runs` nor a regex: (1) text pairs differing by inserted separators or marks never share a key unless their digit sequences agree; (2) a key keeps the digit sequence of its text.

**Decision 380 (user: "OK, cho phép như đề xuất").**
- Rule change: a cardinal number word or Roman numeral (range I-LXXXIX) in NAME form (gate rules N1-N3) is a name numeral under `name_numerals: record_match`:
  - it is waived only if the ENTITY text has a `name-key-v1` key; the keyword then carries that key (`NumberWaiver.named`, `name_keys`), the request is v2, and the keyword counts as matched only when the service echoes the key for an approved, active label or alias; otherwise it is text-only and capped `query_unsupported`;
  - an IDENTITY with exactly the ENTITY span and `depends_on == (entity,)` no longer vetoes it (`_SenseScope.contains(naming=True)`), so V14-style "Henry VIII" typing works.
- Unchanged: counting phrases ("Henry VIII horses", "three kings", "VIII apples", "Two dogs", "dog two"), lower-case or mixed-case Roman ("Henry viii", "Henry Viii", all-capitals prompt), the kinship form ("ba tôi" stays requested and unkeyed), R-239 outside the name position, single-letter or out-of-range Roman tokens ("Henry I", "Prince V", "Mix tape", "Civil war", "Dim sum" are plain words), Unicode Roman code points U+2160-217F (no key, refused), mixed scripts and lookalikes (Cyrillic or Greek I, fullwidth H, NBSP, ZWSP).
- `name_numerals: refuse` keeps the exact pre-380 behaviour (no key, no naming IDENTITY), because it is the setting for knowledge services that take only v1 requests.
- `name-key-v1` is amended in place: the key no longer needs a digit (labels such as "Henry VIII" need one); the unreleased branch has no shipped bytes. The server still checks fixpoint and containment in the compacted query.
- `GenerationKeyword`: a name key needs waived digits or waived number words; waived digits still need a key.
- Choices logged as **PM decision pending user review** (conservative, reversible): (1) `refuse` stays legacy; (2) a plain-ENTITY name numeral ("Henry VIII" with no IDENTITY) is record-gated too, otherwise the planner's typing would bypass the gate; (3) an ENTITY in name form whose text has no key (an apostrophe, "O'Neil VIII") is refused and capped under `record_match`.

**F3 (P3)** `check_identity_unreferenced` returns True (cap) when `ledger.original_prompt_sha256 != original.sha256` and the ledger has an identity (test `test_p4_caps_a_ledger_bound_to_another_prompt`).
**F4 (P3)** JSON-quoted P4 tests (above); digit-separator-digit in the properties (F2). The existing fixpoint property now also pins digit-free keys. **F5** nothing.

**Tests changed:** `test_generation_name_identity.py` (digit-free keys, server row, the number-word test now under `refuse`, `wholly_quoted` takes the format); new `test_generation_name_numerals.py` (172 tests).

**Configuration audit delta:** no new user choice and no new key. `name_numerals` now also governs name numerals (documented in the keyword module and gate docstrings). Override test: `test_refuse_mode_keeps_the_pre_380_behaviour` and the existing `test_refuse_mode_keeps_every_digit_a_numeral_refusal`; refusal tests unchanged (`test_generation_retrieval_config.py`). Docs at acceptance: `docs/retrieval.md` (name numerals, `refuse` meaning), the keyword-gate doc (rule 4 and 5), `implementation-notes.md`, decision 380 provenance.

**Literals (new, changed path):** `_DIGIT_RUN`, `_SEPARATOR_RUN`, `_NUMERAL_TOKEN` (`knowledge_name_match.py`) safety-bound (the numerals a key must keep apart; I V X L is the gate's range); `_SYNTAX_MARK` safety-bound; `_JSON_ESCAPES`, `_HEX_DIGITS` protocol-bound (RFC 8259); no `configurable` or `defect` literal.

**Residuals (nonblocking):** the server accepts any fixpoint key contained in the compacted query (a defective client could send a shorter key; it only narrows candidates); worded numerals joined across a separator ("Four Teen" = "Fourteen") are not merged-guarded because the number-word table is gate-side and per language; the key folds diacritics, so "anh Ba" and "anh Bà" share a key; XML entities cap.

**Targeted mutants (decision 110; scratch copy, the two focused test files, one worker; baseline 340 passed).** 10 of 10 killed:

| # | Mutant | Result |
|---|---|---|
| M1 | `name_key`: digit-run integrity off | KILLED |
| M2 | `name_key`: numeral adjacency off | KILLED |
| M3 | `number_waiver`: name form needs no key | KILLED |
| M4 | `number_waiver`: naming IDENTITY still vetoes | KILLED |
| M5 | JSON quote view: delimiters count as quotes | KILLED |
| M6 | XML quote view: tag quotes count as quotes | KILLED |
| M7 | P4: prompt digest not re-checked | KILLED (first pattern matched twice; rerun with a unique pattern) |
| M8 | waiver never marked `named` | KILLED |
| M9 | quote view: unknown format read as plain text | KILLED |
| M10 | `refuse` mode lifts name form like `record_match` | KILLED |

**Checks (final bytes, one run each).**
- `ruff format --check` (7 changed files): already formatted. `ruff check`: All checks passed.
- `mypy` (7 changed files, `MYPYPATH=src`): 0 errors in the 7 changed files. The run follows imports and reports 193 errors in 12 other files (for example `generation_pipeline_doubles.py`, `test_generation_retrieval.py:164`, `test_generation_pipeline_failures.py`), none touched by this round.
- pytest through the limiter, 12 files (`test_generation_name_numerals`, `_name_identity`, `_keyword_scripts`, `_negation_ledger`, `_number_sense`, `_index_heads`, `_retrieval`, `_retrieval_attacks`, `_retrieval_config`, `test_planner_contract_v3`, `test_requirement_planner`, `test_generation_correction_stage`): **1410 passed in 57.46s**.
- `not_run`: full suite (CI is canonical), `test_auto_reference_client.py` and the `test_generation_pipeline*` files (no changed code path; not rerun), live knowledge service, GPU and paid calls, GitHub Actions.

**Handoff.**
- *Current status:* F1, F2, F3, F4 and decision 380 are implemented and tested in the worktree; nothing is committed (no git writes).
- *What was already done:* the code and tests above; this section; scratch under `.tmp/r3-name-identity-fix1/` deleted.
- *What the next agent must do:* re-review the delta only (the listed findings and the changed lines); the PM updates the acceptance docs named in the configuration audit delta, records decision 380 provenance, and answers the three "PM decision pending user review" choices.
- *What must not be repeated:* the mutant run, the ruff/mypy run and the 1410-test run on these bytes.

## Fix round 2 (decision 336, round 2 of 3; Sonnet implementer; reviews `R3_NAME_IDENTITY_REVIEW.md` F6, F7)

### Fix round 2 report

**F6 (P2, reproduced) `name-key-v1` merged Roman numerals whose boundary moved across a dropped separator.**
- Root cause: round 1 refused two numeral tokens that meet across a dropped separator, but a Roman numeral that gives a letter to the previous word, or takes one from it, has one numeral token and the same compact text ("Hari II" / "Har III" -> `hariii`; "Hal IV" / "Hali V"; "Basil II" / "Basi LII"). Prompt `Har III` then received the reference of the approved label `Hari II` as `matched`, no cap.
- Bug class: a token boundary lost when a separator is dropped (the F2 class, reached through letters that are also Roman letters). Siblings: digit-digit (F2, clean), digit-Roman and Roman-Roman adjacency (round 1, clean), Roman letter on either side (this finding), Roman letters beyond the gate's range (C, D, M: "Richard III" reads "Richar DIII"), a numeral token that is itself a word ("Mix", "Di"), worded numerals ("Fourteen" reads "Four Teen"), digits glued to Roman (adjacency rule), a word glued to a Roman tail (residual below).
- **Invariant (recorded; module doc rule 3):** a `name-key-v1` key is never produced when a dropped space or hyphen leaves a Roman numeral token's boundary shiftable by characters of the adjacent token. A numeral token is a separator-delimited token that is a well-formed Roman numeral of any size; its boundary is shiftable when adjacent Roman letters (I V X L C D M), taken contiguously from the neighbouring token's near end, form with it a different well-formed Roman numeral, to the left or to the right. Of any two texts that differ only by such a shift at most one has a key (the grown reading is refused, the shrunk partner keeps the key), so no two readings share one.
- **Choice (logged as "PM decision pending user review"):** refuse the key, not keep the boundary in the key. Reason: keeping a marker changes `name-key-v1`, the fixpoint check and the server's containment check in the compacted query, and a marker needs the same marking on the compacted query; refusal is protocol-neutral and fail-closed. Cost, measured (`name_key` on 33 names x 9 numerals II..XIV): 131 of 306 pairs lose their key; the names ending in a Roman letter: Edward, Richard, William, Adam, Ahmed, Mehmed, Eric, Ferdinand (C/D/M, as instructed), Michael, Carl, Paul, Basil, Emil, Hal (L), Hari and Gustav (partly). Henry, Louis, Charles, George, Elizabeth, Victoria, Pius, John, James, Alexander, Nicholas, Frederick, Napoleon, Peter, Leo, Ivan keep every numeral. A text-only keyword is capped, never wrongly matched. Two levers if the PM finds this too costly: drop `c d m` from `_ROMAN_LETTERS` (regains Edward, Richard, William, Adam, Ahmed, Mehmed, Eric, Ferdinand; reopens only labels that spell a numeral of 100 or more beside a name), or move to a boundary-keeping key (a `name-key-v2` and a server change).
- Worded numerals: `number_word_overlap(text, words)` (`knowledge_name_match.py`, pure) is true when a number word of the text shares letters, at any alignment, with a different number word of the gate's tables ("Fourteen" holds "four", "Sixty" holds "six", "Su Nove" holds "uno"). `extract_generation_keywords` drops the entity key then, so the numeral is refused and capped. The table is the gate's `cardinal_number_words()` (new, `_CARDINAL_WORDS | _VIETNAMESE_CARDINALS`), folded like a key in `_CARDINAL_KEYS`; no second list. Only the prompt side can refuse; the label side holds no table. Over-refusal: -teen and -ty compounds ("Apollo Fourteen", "Route Sixty") and "tres"/"seis"/"duas"; "Eleven", "Twelve", "Thirteen", "Eight" keep their keys.
- Residuals (nonblocking, fail-open only for a curated label): (1) a label word glued to a Roman-looking tail ("Levi", "Taxi") shares the key of the separated spelling ("Le VI"); (2) an ill-formed Roman spelling in a label ("Har IXX" against "Hari XX"); (3) a label that splits a number word at a separator ("Four Teen") when the prompt spells it whole is refused only prompt-side, so it cannot match a keyed prompt. None is reachable without an approved label of that exact odd shape.

**F7 (P3, over-refusal):** no change needed; `_NUMERAL_TOKEN` (adjacency rule) is unchanged, so "Ill 5", "Lil 5", "Xi 5" are neither widened nor narrowed. The new shift guard treats a word that spells a well-formed numeral ("Di", "Mix") as a numeral token too ("Leonardo Di Caprio" and "J D Salinger" keep their keys).

**Tests** (`tests/unit/test_generation_name_boundaries.py`, new, 76 tests; the 340 of round 1 are unchanged):
- Pins: 17 ambiguous boundaries give no key (the three reviewed pairs and their mirrored, hyphenated and marked forms, "Richard III", "William III", "Marc IV"); 15 keys kept ("Har III", "Basi LII", "Alexander VI", "Henry VIII Crown", "Leonardo Di Caprio"); 7 shifted pairs never both keyed; the shrunk reading keeps the only key.
- Hypothesis (derandomized `ci` profile) with an oracle that parses and renders Roman numerals by value and shares no regex with the module: (1) a numeral taking letters from the name, (2) a numeral giving letters to the name; the surrounding context (prefix word, trailing word, separator style) varies.
- Worded numerals: 11 overlapping and 8 non-overlapping texts against the real tables, the pure function with custom word sets, and 5 end-to-end names (text-only and capped) against 3 keyed.
- End to end against the real builder: `Har III` with label `Hari II`, `Basi LII` with `Basil II`, `Hari II` with `Har III` send no reference and cap `query_unsupported`; `Har III` with label `Har III` still sends it; `refuse` mode unchanged.

**Targeted mutants (decision 110; scratch copy, `test_generation_name_boundaries.py` + `_name_numerals.py` + `_name_identity.py`, one worker; baseline 416 passed).** 8 of 8 killed:

| # | Mutant | Result |
|---|---|---|
| M1 | left grow check off | KILLED |
| M2 | right grow check off | KILLED |
| M3 | Roman letters stop at `ivxl` (no C, D, M) | KILLED |
| M4 | right shift counts any Roman head (no well-formedness test) | KILLED |
| M5 | numeral token limited to `ivxl` letters | KILLED |
| M6 | worded overlap not applied by extraction | KILLED |
| M7 | worded overlap sees only the inside of a word (no straddle) | KILLED |
| M8 | numeral adjacency off (round-1 rule) | KILLED |

**Checks (final bytes, one run each).**
- `ruff format --check` and `ruff check` (4 changed files): clean.
- `mypy` (4 changed files, `MYPYPATH=src`): 0 errors in the changed files; the run reports the same 193 errors in 12 untouched files as in round 1.
- pytest through the limiter, 14 files (`test_generation_name_boundaries`, `_name_numerals`, `_name_identity`, `_keyword_scripts`, `_negation_ledger`, `_number_sense`, `_index_heads`, `_retrieval`, `_retrieval_attacks`, `_retrieval_config`, `test_planner_contract_v3`, `test_requirement_planner`, `test_generation_correction_stage`, `test_auto_reference_client`): **1542 passed in 67.98s**.
- `not_run`: full suite (CI is canonical), `test_generation_pipeline*` files (no changed path), live knowledge service, GPU and paid calls, GitHub Actions.

**Configuration audit delta:** none. No new user choice or key; `name_numerals` behaves as in round 1 (`refuse` untouched, test above). Docs at acceptance: the `docs/retrieval.md` name-numeral section gains the boundary invariant and its cost, the module doc of `knowledge_name_match.py` already states it.

**Literals (new, changed path):** `_ROMAN_LETTERS` and `_ROMAN_NUMERAL` (`knowledge_name_match.py`) safety-bound (the Roman alphabet and shape; not the gate's I-LXXXIX, because a label is ungated); `_CARDINAL_KEYS` (`generation_keywords.py`) safety-bound, derived from the gate's table; no `configurable` or `defect` literal.

**Handoff.**
- *Current status:* F6 fixed as a class (Roman, with a worded-numeral guard); F7 no change; nothing committed (no git writes).
- *What was already done:* code in `knowledge_name_match.py`, `generation_keywords.py`, `generation_keyword_gate.py` (`cardinal_number_words`); the new test file; this section; scratch under `.tmp/r3-name-identity-fix2/` deleted.
- *What the next agent must do:* re-review the delta only (the F6 lines above); the PM answers the over-refusal choice (letters `c d m`, boundary-keeping key) and updates the acceptance docs.
- *What must not be repeated:* the mutant run, the ruff/mypy run and the 1542-test run on these bytes.

## Fix round 3 (decision 336, round 3 of 3, PM decision: keep the token boundary in the key)

### Step 0 (written before code; progress notes in this section survive a context compaction)

- **Version check (PM asked):** `name-key-v1` exists only on this branch (`git grep` of `main` and 20 other branches: 0 hits in src, configs, contracts, docs). `NAME_KEY_VERSION` is referenced nowhere else, and keys are computed per call from the snapshot evidence document, never stored. Decision: keep the string `name-key-v1`; the format is amended in place.
- **Design (binding for this round):**
  1. A *piece* is a name piece (letters and marks) or a numeral piece. Numeral pieces: a digit run (split at a letter/digit change inside a token, so `Landmark81` = `Landmark 81`); a whole separator-delimited token that is a well-formed Roman numeral (`HariII` and `Levi` are plain name tokens); a whole token that is a cardinal number word (table moved to the new pure module `number_words.py`, because `knowledge_name_match` cannot import the gate: the gate imports `knowledge_auto_bundles`, which imports it).
  2. Key = name pieces concatenated (letter-letter separators still dropped: `Land mark` = `Landmark`), each numeral piece written between two `|` markers (`NUMERAL_MARK`, protocol-bound; not a letter, digit, mark or separator, so it cannot occur inside a normalised token). Wrapping both sides, not only between name and numeral, keeps two adjacent numerals and a numeral beside a joined name segment unambiguous (`|i||eleven||v|` against `|i|` + `eleven` as name text + `|v|`).
  3. Server: fixpoint = `name_key(key.replace('|', ' ')) == key`; containment in the marked compact form of the query (`compact_name_text` now writes the marks, no allowlist).
  4. Kept from round 1: digit-run integrity and numeral-token adjacency (`Route 1-10`, `Boeing 7 47`, `Louis X IV` stay unkeyed; the PM kept the digit rules). Removed: the Roman-letter shift guard (`_boundary_shiftable`, `_ROMAN_LETTERS` check) and, if the marks close it, `number_word_overlap`.

### Fix round 3 report

**Result.** `name-key-v1` now carries the token boundary; the Roman-letter adjacency refusal is gone. Over-refusal on the same 34 names x 9 numerals (II..XIV) sample as round 2 (306 pairs): **0 unkeyed** (round 2: 131); no two spellings share a key; no glued spelling carries a mark. Edward VII, William II, Richard III and Michael VIII are keyed and match only when the service echoes their own key.

**Invariant (module doc rules 2-3, `knowledge_name_match.py`).** A numeral piece is a gate-range Roman numeral or a cardinal number word *only as a whole separator-or-punctuation-delimited token*, or an ASCII digit run inside any token. The key is the name pieces joined with every numeral piece written between two `NUMERAL_MARK` (`|`) characters, a character no normalised token holds. So the key fixes the numeral pieces of its text: distinct piece sequences never share a key; texts share a key only through letter-letter separators, case, removed marks, or space vs hyphen.
- Examples: `Hari II` `hari|ii|` != `Har III` `har|iii|` (both keyed); `HariII` `hariii`; `Levi` `levi` != `Le VI` `le|vi|`; `Landmark 81` = `landmark81` = `landmark|81|`; `Apollo Fourteen` `apollo|fourteen|` != `Apollo Four Teen` `apollo|four|teen`; `Seven Eleven` `|seven||eleven|`.
- Digit rules of round 1 stay (digit-run integrity, numeral-token adjacency): `Route 1-10`, `Boeing 7 47`, `Louis X IV`, `Route 1 V` stay unkeyed.
- Service side: `is_name_key` is now a *shape* check (folded; allowlist; balanced marks; digit runs and numerals only between marks; no two adjacent numeral tokens). My first design (re-key the key with `|` read as a space) was wrong: `0L` has the key `|0|l`, but `0 l` has none (digit beside the Roman letter L), so the service would have refused a key the client legitimately sent. Found by the `explore` Hypothesis profile; fixed, pinned (`0L`, `5X`, `X5`, `Boeing 7X7`) and covered by a property over the token alphabet. Containment uses `compact_name_text`, which writes the same marks with no allowlist. The echo binding is equality only.
- Found while testing: punctuation must end a word on the query side, or "Henry VIII." and "(Henry VIII)" would hide the numeral and the key would not be found. `compact_name_text` splits tokens into word runs (letters, marks, digits) and other runs; the other runs stay unmarked text, so a key never matches across punctuation ("Henry, VIII" does not hold `henry|viii|`). A key itself holds no punctuation.

**Version check.** No stored record uses `name-key-v1` (nothing persists keys; they are derived per call from the frozen evidence document; `NAME_KEY_VERSION` appears in `src` only at its definition and export). The string is kept; no bump.

**Removed.** `_ROMAN_LETTERS`, `_boundary_shiftable`, the shift checks; `number_word_overlap`, `cardinal_number_words`, `_CARDINAL_KEYS` and the extraction drop (no remaining collision: "Fourteen" is one token and `|fourteen|` != `|four|teen`). The cardinal tables moved verbatim to the new pure module `number_words.py` because `knowledge_name_match` cannot import the gate (cycle through `knowledge_auto_bundles`); the gate imports them back.

**Round-2 residuals.** (1) "Levi" vs "Le VI": closed (`levi` vs `le|vi|`). (2) "Har IXX" vs "Hari XX": closed (IXX is no numeral, `harixx` vs `hari|xx|`). (3) "Four Teen" vs "Fourteen": closed (`|four|teen` vs `|fourteen|`). Pinned in `test_a_glued_or_resplit_spelling_never_shares_the_key_of_a_separated_numeral` and end to end (`Hari XX` with label `Har IXX` sends nothing and caps `query_unsupported`).

**Residual I found (nonblocking, fail-closed).** Roman numerals above LXXXIX in a label (`Ferdinand XC`) are plain name pieces, as in the gate; the prompt side cannot waive them either, so they never produce a keyed request. Number words outside the gate's tables are plain name text.

**Tests** (`test_generation_name_boundaries.py`, rewritten for the marker; 131 tests; the 340 of round 1 are unchanged apart from fixture keys):
- Pins: 34 keys incl. every round-2 refused name now keyed ("Hari II" != "Har III", Edward VII, William II, Richard III, Michael VIII, Marc IV, ...); 15 glued or re-split spellings that must differ; glued tails carry no mark; 10 worded numerals; digit rules of round 1; Roman pattern equals the gate's `_ROMAN` on all `ivxl` strings of length 1-6; every cardinal word is marked and no ordinal is; query-side marks and punctuation; 19 `is_name_key` shapes; written keys pass `is_name_key`.
- Hypothesis (independent value-based Roman oracle, no module regex): one token list with other separators keeps its numeral pieces; a boundary shift across one separator never shares a key with other numerals; a numeral taking letters from the name has another key; **a glued Roman tail never produces a numeral token**; a glued number word never produces one; every written key passes `is_name_key` (also in `test_generation_name_identity.py`).
- End to end against the real builder: 8 numeral names are keyed requests with no cap; 11 label/prompt pairs with another boundary send no reference and cap `query_unsupported`; 9 same spellings send the reference on the echo; `refuse` mode unchanged.

**Targeted mutants (decision 110; scratch copy, 3 name files, one worker, `-x`).** 9 of 9 killed: marks off; opening mark only; glued Roman tail read as a numeral; number words off; digit split off; punctuation does not end a word; Roman range widened to any `ivxl` run; numeral adjacency off; `is_name_key` without the balanced-marks test.

**Checks (final bytes, one run each).**
- `ruff format --check`, `ruff check` (8 files): clean. `mypy` (`MYPYPATH=src`): 0 errors in the changed files; 193 errors in 12 untouched files, as in round 1. `eol_check`: clean.
- pytest through the limiter, the 14 files of round 2: **1597 passed in 58.74s**; the `explore` Hypothesis profile on the three name files once: passed after the `is_name_key` fix.
- `not_run`: full suite (CI is canonical), `test_generation_pipeline*` files (no changed path), live knowledge service, GPU and paid calls, GitHub Actions.

**Configuration audit delta:** none. No new user choice; `name_numerals` (`record_match` | `refuse`) unchanged. Literals (changed path): `NUMERAL_MARK` protocol-bound; `_ROMAN_NUMERAL` safety-bound (mirror of the gate's `_ROMAN`, parity test); `number_words` tables safety-bound (moved, not changed); `_DIGIT_OR_REST`, `_word_char` safety-bound; no `configurable` or `defect` literal.

**PM decisions pending user review.** (a) Punctuation ends a word on the query side only (needed for "Henry VIII."). (b) Version string kept at `name-key-v1`. (c) A bare Roman or worded name (`XI`, `Seven Eleven`) stays keyable, as a bare `XI` was in round 1. Docs at acceptance: the `docs/retrieval.md` name-numeral section needs the marker format and the closed residuals; the module doc is current.

**Handoff.**
- *Current status:* fix round 3 complete in the worktree; nothing committed (no git writes).
- *What was already done:* `number_words.py` (new), `knowledge_name_match.py`, `generation_keyword_gate.py`, `generation_keywords.py`, `knowledge_auto_bundles.py`, the three name test files, this section; scratch `.tmp/r3-name-identity-fix3/` deleted.
- *What the next agent must do:* review the delta only (the lines named above); the PM commits and updates the acceptance docs.
- *What must not be repeated:* the mutant run, the ruff/mypy run and the 1597-test run on these bytes.

### P3 round (F8, F9; after the ACCEPT delta review)

- **F8 fixed** (`knowledge_name_match.py`): `name_key` now runs the numeral adjacency refusal over pieces as well as tokens (two consecutive numeral pieces that are digit runs or `ivxl` Roman, no name text between), so `Audi A8 L`, `Audi A6 L`, `Model X5 V`, `Galaxy S23 L`, `Windows11 X`, `X 8V` and `x7 - ii` have no key (fail-closed, same as `Route 1 V`). A last guard returns a key only when `is_name_key` accepts it, so the producer can never be looser than the validator. `Audi A8`, `Audi A8 Long`, `Audi A8L` stay keyed.
- **F9 fixed** (record): `compact_name_text` reads a literal `|` as a separator (like a space), not as dropped text. Reason: it matches how punctuation already ends a word, so `Hari|II` equals `Hari II`; dropping would glue the tail and lose a legitimate numeral. `Hari|II5` no longer holds `hari|ii|`. `name_key` still refuses a `|` in label or entity text. Logged as PM decision pending user review.
- **Tests** (`test_generation_name_boundaries.py`, now 148 collected): pins for the 7 F8 texts (no key) and 3 kept keys; 4 query forgeries and the separator equivalence; glued letter-digit tokens (`a8`, `x5`, `7x`, `s23`) added to the property alphabet; new Hypothesis properties over a hostile alphabet (`|`, combining mark, en dash, Arabic-Indic digit, Roman numeral character): every written key passes `is_name_key`, and marks in the query text wrap only digit runs or whole numerals (balanced, odd-position segments valid).
- **Mutants (scratch copy, 3 name files, one worker).** P1 piece adjacency and guard off: KILLED. P3 literal mark kept: KILLED. P4 literal mark dropped instead of a separator: KILLED. P2 piece adjacency off with the guard kept, and P5 piece adjacency limited to a Roman left side: SURVIVED, equivalent by design (the guard refuses the same keys; output identical).
- **Checks (one run each).** `ruff format --check`, `ruff check`, `eol_check` clean; mypy 0 errors in the 2 changed files (193 elsewhere, unchanged); 14 files through the limiter **1614 passed in 41.13s**; the 3 name files once under `--hypothesis-profile=explore`: 488 passed. `not_run`: full suite, live service, GPU and paid calls, CI.
- **Config audit delta:** none. Scratch `.tmp/r3-p3/` deleted; no git writes.

## AUTO PROGRESS 2026-10-15T21:38:34+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity):
  - `## r3-name-identity-20261015`
  - `M src/image_correction/generation_keyword_gate.py`
  - `M src/image_correction/generation_keywords.py`
  - `M src/image_correction/knowledge_auto_bundles.py`
  - `M src/image_correction/knowledge_name_match.py`
  - `M tasks/R3_NAME_IDENTITY_TASK.md`
  - `M tests/unit/test_generation_name_boundaries.py`
  - `M tests/unit/test_generation_name_identity.py`
  - `M tests/unit/test_generation_name_numerals.py`
  - `?? src/image_correction/number_words.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\tests\unit\test_generation_name_boundaries.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\src\image_correction\knowledge_name_match.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\src\image_correction\generation_keyword_gate.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\src\image_correction\number_words.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\tasks\R3_NAME_IDENTITY_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\.tmp\r3-name-identity-fix2\run_mutants.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\src\image_correction\generation_keywords.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-name-identity/.tmp/r3-name-identity-fix1/run_mutants.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-name-identity/tasks/R3_NAME_IDENTITY_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-name-identity/tests/unit/test_generation_name_numerals.py`
- last assistant text: Round 3 is in progress: the two older test files have their fixture keys updated. I'm cleaning up a fixpoint assertion I wrote badly, and then I'll rewrite the boundary tests for the marker design.
