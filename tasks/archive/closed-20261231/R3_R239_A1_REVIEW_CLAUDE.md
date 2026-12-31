> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239 attempt 1: first review (QA, Claude)

- **Reviewer:** Claude Code CLI, Opus 5.5 (`claude-opus-5-5`), effort high (set by the PM brief). Did not write this code.
- **Scope:** `git diff daa4904 HEAD` (commit `d8c44c3`): `generation_keyword_gate.py`, `generation_keywords.py`, `generation_references.py`, `generation_retrieval.py`, `tests/unit/test_generation_number_sense.py`, `tasks/R3_R239_TASK.md`, pre-mortem PART B.
- **Verdict: FAIL.** Three P2 findings, each with a reproduced wrong admission: F1 (kinship form admits pure Vietnamese counts), F2 (index-head nouns pass the name form, including exact Vietnamese translations of English forms the delta refuses), F3 (a merged query lifts a number token that was never proven). F4 (test gap: 3/3 reviewer mutants survive) and F5 (docs) are P3.

## Findings

### F1 (P2): the kinship form admits every Vietnamese cardinal, but only `ba` has a kinship sense

- **Where:** `src/image_correction/generation_keyword_gate.py:949` (`_kinship_form`, rule K1: `token.folded not in _VIETNAMESE_CARDINALS`).
- **Class:** veto agrees with a sense that does not exist (allowlist too wide). The veto exists to catch a planner that misses a COUNT (ATK-239-TRS-01). For K-form, it only checks the shape "cardinal + closed pronoun + clause end". Only `ba` (father) has a non-count reading in that shape. `năm`, `mười`, `trăm`, `nghìn`, `ngàn`, `mươi`, `bốn`, `sáu`, `bảy`, `tám`, `hai` followed by `con`/`em`/`anh`/`chị`/`cháu`/`chúng tôi`/`họ` are plain counts ("five children", "ten of them", "the two of us"). For them the veto never disagrees, so the ledger is the only guard. That is the "ledger alone" design the user and PM rejected (decision 242b: deterministic rules cross-check).
- **Steps (reproduced):** probe script under `.tmp/r3-r239-review/` (deleted after the review). The outputs are quoted below.
  - TAGS `_keyword_set("entity:<x>")` gives `request` with a waiver for: `năm con` {nam}, `mười con` {muoi}, `trăm con` {tram}, `nghìn con` {nghin}, `ngàn con` {ngan}, `mươi con` {muoi}, `hai em` {hai}, `sáu chị` {sau}, `bốn anh` {bon}, `tám cháu` {tam}, `bảy con` {bay}, `hai chúng tôi` {hai}, `mười họ` {muoi}.
  - Prose (labelled planner double `_prose`, v3): the planner misses the COUNT, as in TRS-01.
    - Input: `"Vẽ mèo mẹ và năm con."` ("draw a mother cat and five kittens"), ENTITY `năm con`.
    - Observed: `('năm con', 'request', ['nam'])`.
    - Same for `"Gia đình có hai chúng tôi."`: `('hai chúng tôi', 'request', ['hai'])`.
- **Expected:** refused (`query_unsupported`), as `Năm con mèo.` and `ba người lính` are. A cardinal with no kinship reading is a count in this position.
- **Why it matters:** the count "five" travels to retrieval and to the roster subject ("image 1 shows the năm con"), and the deterministic cross-check never fires.
- **Minimal fix:**
  - Replace `_VIETNAMESE_CARDINALS` in K1 with a closed kinship-noun set `{"ba"}` (safety-bound; the user's case, PM answer 4).
  - Add the rows above as refusals.
  - Change the property oracle `_VIETNAMESE_KEYS` (test:668) to `{"ba"}`. The oracle currently encodes the over-wide K1, so the property cannot find this.
- **Sibling sweep (reproduced):**
  - `:` is a closer, so `"Vẽ ba con: mèo, chó."` ("draw three animals: cat, dog") admits `ba con` {ba}. A colon after the number introduces the enumeration of the count. This is within R-8 for `ba`, but R-8 does not mention it. I suggest dropping `:` from the closers of the kinship form, or recording it in R-8.
  - Followers with wrong accents and a following word refuse as documented.
  - `chín đứa` refuses (`đứa` is not a follower).
- **Note on R-8:** R-8 already lists `hai em` as "read as both kinship and a count". That is not true: `hai` has no kinship reading. So the accepted risk was stated on a false premise. The PM may still keep `ba con`/`ba em`/`ba anh` under R-8.

### F2 (P2): index-head nouns outside the window lists now pass the name form (regression from base)

- **Where:** `generation_keyword_gate.py:881` (`_plain_word`, the N2 head) and `:1036` (the ±2 window). Both only veto `_IMAGE_NOUNS`, `_WEAK_NOUNS`, `_GLUED_INDEX_MARKERS` and the 6-word `_VIETNAMESE_WEAK`.
- **Class:** index position through an unlisted head noun. Before R-239 every number word refused, so these lists only had to catch deixis neighbours. Now they are load-bearing for "not in an index position" (invariant rule 4, IDN-01).
- **Steps (reproduced, TAGS `_keyword_set`, all `request` with the number waived):**
  - English: `Index Two`, `Variation Two`, `Variations Two`, `Choice Two`, `Alternative Two`, `Draft Two`, `Take Two`, `Attempt Two`, `Edit Two`, `Output Two`, `Result Two`, `Generation Two`, `Mockup Two`, `Sketch Two`, `Step Two`, `Part Two`, `Scene Two`, `Item Two`, `Entry Two`, `Tab Two`, `Card Two`, `Still Two`, `Plate Two`, `Template Two`, `Layout Two`, `Pick Two`, `Case Two`.
  - Refused as expected: `Option Two`, `Version Two`, `Variant Two`, `Render Two`, `Shot Two`, `Sample Two`, `Example Two`, `Candidate Two`, `Panel II`.
  - Vietnamese, the exact translations of forms the delta's own tests refuse:
    - `ví dụ Hai` = Example Two
    - `số Ba` = Number Three (IDN-01 pins `Number Two` as refused)
    - `mẫu Hai` and `mẫu số Hai` = Sample (number) Two
    - `phương án Hai` and `lựa chọn Ba` = Option Two/Three
    - also `kiểu Hai`, `lần Hai`, `bước Ba`, `phần Hai`, `cảnh Ba`, `kết quả Ba`
  - Prose: `"Dùng ví dụ Hai."` with ENTITY `ví dụ Hai` gives `('ví dụ hai', 'request', ['hai'])`, while `"Use Example Two."` gives `('example two', 'query_unsupported')`.
- **Expected:** refused, like the English forms and like the same inputs at base `daa4904`.
- **Why it matters:** the roster then reads "image 1 shows the ví dụ Hai" / "the Output Two" / "the Index Two". An index into supplied or generated images reaches the editor prompt. This is the F2/F-02 defect class that IDN-01 exists to block, and the Vietnamese gap breaks parity inside the same invariant.
- **Minimal fix:**
  - Add a veto-only index-head list, used only by `number_in_name_position` (head and window), so the `auto_reference_safety` parity lists stay unchanged. Classify it as safety-bound.
    - English: index, variation(s), choice(s), alternative(s), draft(s), take(s), attempt(s), edit(s), output(s), result(s), generation(s), mockup(s), sketch(es), step(s), part(s), scene(s), item(s), entry/entries, tab(s), card(s), still(s), plate(s), template(s), layout(s), pick(s), case(s).
    - Vietnamese, NFC exact: `số`, `mẫu`, `ví dụ` (two words), `phương án`, `lựa chọn`, `kiểu`, `lần`, `bước`, `phần`, `cảnh`, `kết quả`, `phiên`.
  - Add the rows above as refusals.
  - Record the open-list remainder as a residual. Any list is open; this is the same flaw-1 tradeoff, applied to heads.
- **Sibling sweep:**
  - Measure heads (`Size Eight`) were not probed; reasoned to fall under R-6.
  - `bản Hai` and `phiên bản Ba` refuse (denial path).
  - `khung`, `trang`, `hình`, `tấm` refuse.

### F3 (P2, low likelihood): a token formed only in the merged query is lifted by skeleton without proof

- **Where:** `generation_keywords.py:234-245` builds the waiver over the unmerged `query.spans`. But `auto_reference_keywords._query` builds `query.text` from merged spans: touching spans are joined with no separator. The gate then lifts any query token whose skeleton is in `waiver.words` (`generation_keyword_gate.py:834`).
- **Class:** binding across tokenization boundaries (merged queries). Rule 5 of the invariant says "lift a skeleton only if every occurrence of it was proven". It fails for an occurrence that exists only in the merged text.
- **Steps (reproduced, `_prose`, v3, ledger COMPLETE and TRUSTED):**
  - Input: `"Louis XI, size XI tall."` with ENTITY `Louis XI`, ATTRIBUTE `size X` (depends on 0) and ATTRIBUTE `I tall` (depends on 0).
  - Observed: `('louis xi size xi tall', 'request', ['xi'])`.
  - Control: the same prompt with one ATTRIBUTE `size XI tall` gives `query_unsupported`.
  - The raw texts `size X` and `I tall` hold no number token (single letters), so nothing is refused. The merged text holds `xi`, which is lifted because `Louis XI` proved `xi`.
- **Expected:** `query_unsupported`, since the size `XI` was never proven (this is the IDN-02 `size XL` class).
- **Minimal fix:** in `number_waiver`, also tokenize every merged span (merge like `_query`: sorted, `start <= previous end`). Add every number token whose absolute offsets were not proven to `refused`. Pin the probe above as a test.
- **Sibling sweep:**
  - Roster subject: the ENTITY text only, no merge. Safe.
  - Per-raw-text span waivers: exact offsets. Safe.
  - Joined-apostrophe view: a trailing `'` widens the token end (`_tokens` keeps `end` past the stripped apostrophe). It fails closed (`anh Ba'` refuses; over-block only).
  - My random hunt (3000 examples, mid-word span cuts and closers) did not hit this by chance; it needs a planner reply that cuts one word between two dependent ATTRIBUTE excerpts. The PM may downgrade to P3 on likelihood. It is recorded as P2 because it breaks the stated invariant with a trusted ledger.

### F4 (P3): load-bearing invariant lines are not pinned (3/3 reviewer mutants survive)

Copied allowlist tree (`src`, `tests`, `configs`, `prompts`, `contracts`). Focused tests were `test_generation_number_sense.py` and `test_generation_keyword_gate.py` (`-n 2`, slot limiter). The import origin of each mutant tree was asserted. Each mutant was confirmed non-equivalent by a probe.

| Mutant | Change | Focused tests | Behaviour under the mutant |
|---|---|---|---|
| M1 | `_name_form` N2: drop `head.start + low < first` (head may lie outside the ENTITY) | 471 passed (survived) | `"Henry VIII."` with RELATION `Henry VIII` and ENTITY `VIII`: a bare `('viii', 'request', ['viii'])`, subject `VIII`. Same for `"Anh Ba."` with ENTITY `Ba` |
| M2 | `_kinship_form` K3: drop the plain-previous-word check | 471 passed (survived) | `number_in_name_position("x ba tôi.", ...)` is True |
| M3 | `_SENSE_CONTAINERS` += IDENTITY, GLOBAL | 471 passed (survived) | `"Henry VIII."` with ENTITY plus IDENTITY or GLOBAL over the token: `request` (rule 3 says refuse) |

- **Fix:** add these three rows as tracked tests.
- **Property:** let the strategy draw IDENTITY/GLOBAL kinds, closers (`,`, `:`) and two-segment prompts. Tighten the oracle as in F1.
- Production code is correct today on these three lines. This blocks nothing, but M1 shows that the worst case (a bare numeral keyword) is held by one untested condition.

### F5 (P3, docs): residual and invariant text not yet truthful

- `tasks/R3_R239_TASK.md:108` (R-8): the claim that `hai em` reads both ways is wrong (see F1). The non-`ba` admissions (`mười con`, `hai chúng tôi`, ...) and the `:` enumeration are not listed.
- `tasks/R3_R239_TASK.md:47` (rule 5) and the module docstrings claim every lifted occurrence is proven; F3 shows a counterexample.
- Fix at acceptance together with F1-F3.

## Non-blocking notes

- **N1 (pre-existing, out of delta):** accented Roman numerals are not number tokens at base `daa4904` either. `keyword_refusal(("Henry VIIÌ",), ...)` is None and `generation_subject_is_safe("Louis XÌ")` is True at base (the `marked` exclusion exists for Vietnamese `vì`). Suggest a separate task.
- **N2:** for a caller-enhanced prompt that the format classifier reads as TAGS, `_sense_provenance` passes on STRUCTURED. There it means "caller-typed", not "user-typed", so the waiver then rests on the veto alone. These are optional extras, and the original-negation overlap check still runs. Worth one line in the invariant text.
- **N3:** `_SENSE_PAYLOAD_VERSION = "3"` repeats the literal at `requirement_ledger.py:851` (no shared constant exists there). Classified correctly as protocol-bound.

## Checks run

| Check | Command (abbreviated; all through `test_slot.py`, `.venv` Python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted = worktree `src`) | Result |
|---|---|---|
| Delta and dependent suites | `pytest -n 2` on number_sense, keyword_gate, retrieval_attacks, retrieval, references, retrieval_config, auto_reference_keywords, retrieval_service, image_generation, auto_reference_off_golden | **989 passed** in 40.8 s (covers the dependent suites the author did not rerun after the kinship change) |
| Property, explore profile | `pytest --hypothesis-profile=explore --hypothesis-show-statistics ...::test_no_count_index_or_image_token_is_ever_admitted_property` | 2000 passing, 0 failing, 245 invalid; 6.95% waived, 5.48% Vietnamese cardinal waived (matches the author). The oracle cannot see F1 to F3 by construction |
| Independent hunting property (scratch, not tracked) | random words, closers `, : ;`, mid-word span cuts, random kinds; oracle: no waived skeleton more often in the query than in the ENTITY | 3000 examples, 38 waived, no hit (F3 needs a specific split; reproduced by hand) |
| Probes | TAGS and prose ledgers for F1, F2, F3; Unicode list below | as quoted |
| Mutants | M1 to M3 (table in F4) | 3/3 survived |
| ruff, mypy | not run: no concrete suspicion (decision 111) | `not_run` |

Unicode, case and spelling probes, all refused or not admitted as expected:

- NFD accents
- ZWNJ, ZWSP, soft hyphen, word joiner (existing tests)
- fullwidth `Ｂa`
- `Ⅷ`
- Cyrillic `а`, Greek `Ο`
- dotless `ı`, small-capital `ɪ`
- NBSP between `ba` and `tôi`
- `ǅ` titlecase digraph
- combining overlay `T̵wo`
- `HENRY VIII`, `ANH BA`
- `Henry VIII’`
- `Henry Two Two`
- `ba tôi tôi`
- `ba tồi`, `ba tỗi`

`Ba Tôi` (Title Case) and `BA TÔI` are admitted by the kinship form, as documented.

## Coverage

| Dimension | Result |
|---|---|
| Invariant on every path: ledger trust and digest re-check, STRUCTURED or v3 provenance | Holds (`number_waiver` re-checks trust and digest; TRS-03 and FLR-02 green). Note N2 |
| Exact sub-span binding: four views, whole segment, merged queries | Views and whole-segment binding hold. **Merged-query gap F3** |
| No COUNT overlap or dependency; only ENTITY, RELATION, EVENT may overlap | Holds in code. IDENTITY/GLOBAL refusal not pinned (F4 M3) |
| Non-waivable kinds (image nouns, index markers, deixis, ordinals, zero, digits, CJK) | Holds: `_waivable_number` and the final `unicodedata.numeric` scan are never lifted; probes confirm |
| Name rule (clause end, head, capitalization) | Holds as written; head-inside-ENTITY not pinned (F4 M1). **Head-noun index gap F2** |
| Kinship rule (closed pronouns, exact accents, clause end) | Followers, accents and clause end hold. **K1 too wide, F1**; K3 not pinned (F4 M2); `:` enumeration (F1 sibling) |
| Unicode, case, spelling | No new defect (list above). N1 pre-existing |
| Multilingual homographs (`BA degree`, `vier`, `neuf`, `elf`) | Hold as documented (R-5) |
| Pre-mortem attacks pinned by tests | All 18 rows map to existing tests. TRS-01's Vietnamese sibling (non-`ba` kinship) and the IDN-01 sibling (unlisted index heads) are not pinned (F1, F2) |
| Property generates hard cases | Partly: no IDENTITY/GLOBAL, closers, multi-segment or mid-word splits; the oracle mirrors K1 (F1, F4) |
| Regression in existing VOCAB refusals | None: 989 passed, including the keyword gate, attacks and auto_reference_off_golden suites |
| Configuration audit | None needed; new literals correctly classified (safety-bound or protocol-bound). F2's fix adds one safety-bound list |
| Security and secrets | No secret, network or file path touched; `.secrets/` not accessed |
| Lifecycle and cleanup | N/A in code. Scratch under `.tmp/r3-r239-review/` (mutant trees, base archive, pytest basetemps, probe scripts) deleted after the review |
| Docs and residuals truthful | F5 |

## not_run

- ruff and mypy: no concrete suspicion (decision 111).
- Full suite: worktrees never run it.
- Live planner or VLM: not allowed. Every prose ledger is the labelled planner double `_prose` (v3) or the real structured builder.
- Measure heads (`Size Eight`): reasoned under R-6, not probed.

## Handoff

- **Current status:** review complete, verdict FAIL (F1, F2, F3 at P2; F4, F5 at P3). Nothing staged or committed.
- **What was already done:**
  - Full diff read and invariant checked against the code.
  - 989 delta and dependent tests passed.
  - Explore-profile property passed.
  - Independent hunt run; probes reproduced F1 to F3.
  - 3 mutants (all survived).
- **What the next agent must do:**
  - PM: triage F1 to F5. In particular, decide whether the R-8 acceptance covers non-`ba` cardinals and whether F3 stays P2.
  - Implementer: one attempt fixing F1 to F4 as classes (K1 = `{"ba"}`, a veto-only index-head list, merged-span proof, the three mutant rows, the property oracle and strategy), then F5 docs.
- **What must not be repeated:** the 989-test rerun on these bytes, the explore property run on these bytes, and probes M1 to M3 (rerun only after a fix, as tracked tests).
