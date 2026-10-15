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
- **Current status:** Step 0 written; waiting for PM approval. No code changed.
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

- Q1: `quoted_identity_exempt` profile value, committed `false` (PM decision pending user review); tests cover both values.
- Q2: B6 deferred, **waiting for the user**; not built.
- Q3: approved as proposed (v2 request with optional `name_key`, `knowledge_name_match.py`, `name_matched` echoed, digests bind `name_key`, stored v1 bundles resume correctly). Stay out of `reference_retrieval.py` fusion.
- Q4: `name-key-v1` approved; the three profile values approved with committed `record_match`, `cap`, `false`; no rebase; list ignored local profiles needing the keys.
- Q5: B5 approved under the same `identity_without_reference` value.

## Steps

(empty until research is done)

## Completion report

(pending)

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| (filled before the first code change) |  |  |  |  |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| (filled at handoff) |  |  |  |  |  |

## Handoff

- **Current status:** Step 0 done; stopped for PM approval (decision 336).
- **What was already done:** see Task brief.
- **What the next agent must do:** answer Q1-Q5; then build B1-B4 (B5 and B6 only if approved).
- **What must not be repeated:** see Task brief.

## AUTO PROGRESS 2026-10-15T19:07:31+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity):
  - `## r3-name-identity-20261015`
  - `?? tasks/R3_NAME_IDENTITY_TASK.md`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-name-identity\tasks\R3_NAME_IDENTITY_TASK.md`
- last assistant text: Research 1: where the knowledge service has concept labels and aliases at query time.
