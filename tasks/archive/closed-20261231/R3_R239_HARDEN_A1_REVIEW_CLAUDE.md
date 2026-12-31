> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239-HARDEN Attempt 1 (+ a2 preposition stop): First Review (QA, Claude Opus 5.5, effort high)

- **Scope:** `git diff 33120ba HEAD` (`071e192`), worktree `.tmp/worktrees/r3-r239h`. Reviewer did not write this code.
- **Method:** code reading of the diff; ledger-level probes (`_prose` planner double, real ledger and gate) on a copied allowlisted tree at HEAD and at `33120ba` (via `git archive`) for regression comparison; delta tests; `--hypothesis-profile=explore`; 3 mutants + 1 sanity mutant; a tested candidate fix for F1 (copied tree only, restored).

## Verdict: FAIL (two P2)

F1-F5 of the Gemini review are fixed as written (colon, 8-language table, one reach, docs), and no index or measure form is re-admitted through a real preposition. But the a2 preposition stop has a skeleton collision that **re-opens the F4 class** (wrong admissions) and **over-blocks common Vietnamese names** (F1 below), and the F2/F3 class stays open for German and Dutch closed compounds (F2 below).

## Findings

All prompts use the review's failure premise: the ledger binds the span as one ENTITY with no COUNT (`_prose(text, [("event", ...), ("entity", span, [])])`). "Admitted" = `status == "request"` keyword.

### F1 (P2, reproduced): marked Vietnamese words read as foreign prepositions

- **Where:** `src/image_correction/generation_keyword_gate.py:736-747` (`_preposition_vocabulary`), `:1009-1010` (`_subject_preposition`); used by `_head_scope` `:1035` and `_plain_word` `:1005`. Table: `generation_index_heads.py:741-750`.
- **Class / root cause:** cross-language skeleton collision. Unmarked prepositions of every language (`de du des di del su con cho van met`) go into one skeleton set; `_skeleton` strips Vietnamese marks, so `dễ/để/đề -> de`, `dì/đi -> di`, `sử/sự -> su`, `văn/vân -> van`, `mét -> met`, `dữ/dù -> du`, `cơn -> con`, `chó/chợ -> cho` (probed). Such a word (a) stops the reach of image and weak nouns and (b) is never a plain name head. The task's "skeleton match, except marked Vietnamese words" protects only table entries, not marked input tokens.
- **Wrong admissions (F4 class re-opened):**

| Prompt (ENTITY = span) | HEAD | a1 (no stop; reasoned: the noun is 3 words before, inside reach 4) | `33120ba` |
|---|---|---|---|
| `Vẽ khung dễ thương Hai.` (`khung dễ thương Hai`, "cute frame Two") | admitted `khung dễ thương hai` | refused | admitted |
| `Vẽ trang dễ thương Hai.`, `Vẽ tấm dễ thương Hai.`, `Vẽ khung để đẹp Hai.`, `Vẽ khung chó đẹp Hai.`, `Vẽ trang dì mới Hai.`, `Vẽ khung đi đẹp Hai.`, `Vẽ tấm dữ dội Hai.`, `Vẽ khung cơn mưa Hai.`, `Vẽ trang sử mới Hai.` | all admitted | refused | admitted |
| Control: `Vẽ khung xinh đẹp Hai.`, `Vẽ khung mới đẹp Hai.` (same shape, no collision) | refused | refused | admitted |

  Expected: refused (a weak noun numbering a frame/page/sheet, the exact F4 case). Wrong result: the frame/page index reaches retrieval as an entity keyword and roster subject.
- **Over-blocks of real names (regressions vs `33120ba`, which admitted all):** `Vẽ Lê Văn Tám.` (historical figure), `Vẽ ông Nguyễn Văn Hai.`, `Vẽ chú Văn Ba.` (`Văn`, the most common Vietnamese middle name, reads as Dutch `van`), `Vẽ dì Hai.`, `Vẽ dì Ba.` (aunt + birth-order name, the same form as the admitted `chị Hai`), `Vẽ sư Ba.`.
- **Minimal fix (verified on the copied tree):** a token with marks matches only the exact written forms; skeletons match only unmarked tokens.
  ```python
  # _preposition_vocabulary
  if _marked(folded):
      exact.add(folded)
  if not (language == "vi" and _marked(folded)):
      skeletons.add(_skeleton(folded))
  # _subject_preposition
  if token.folded in _EXACT_PREPOSITIONS:
      return True
  return not _marked(token.folded) and token.skeleton in _PREPOSITIONS
  ```
  Result: all 10 admissions above refused; `Lê Văn Tám`, `Nguyễn Văn Hai`, `Văn Ba` admitted again; `test_generation_index_heads`, `_keyword_gate`, `_number_sense`, `_retrieval_attacks`: 787 passed.
- **Sibling sweep:** every unmarked preposition of the table x the marked Vietnamese syllables with that skeleton (list above); English input tokens equal to foreign prepositions (`van`, `over`, `con`) stop too (`Draw the frame over red Two.` admitted, also admitted at base; `over` is English anyway; R-18 territory). Index heads have the same collision (`mau -> màu`, `canh -> cạnh`, `so -> sợ`, `pha -> phá`, `cuon -> cuộn`) but it only over-blocks (fail closed); `màu`/`cạnh`/`số` predate this change. Tests to add: a property over marked Vietnamese syllables whose skeleton is a table preposition (stop must not apply; name head must stay plain), plus the rows above.

### F2 (P2, reproduced, not a regression): German and Dutch closed compounds bypass the F2/F3 heads

- **Where:** `generation_keyword_gate.py:706-731` (`_index_vocabulary`, whole-word skeletons only) and `_glued_image_noun` `:791-806` (the glued marker set `no nr num number` lacks German `nummer`).
- **Prompts / observed (HEAD and `33120ba` alike):** `Bildnummer Zwei.` ("image number two") -> admitted `bildnummer zwei`; `Seitenzahl Zwei.` ("page number") -> `seitenzahl zwei`; `Schuhgröße Acht.`, `Kleidergröße Acht.` -> `schuhgrösse acht`, `kleidergrösse acht`; Dutch `Schoenmaat Acht.` -> `schoenmaat acht`. Expected: refused, like `Bild Nummer Zwei`, `Größe Acht`, `Maat Acht`.
- **Class:** F2/F3 (index and measure heads in de/nl) is closed only for spaced words; German and Dutch write these heads as closed compounds by default, so the class is not closed for two of the eight languages. Not listed in R-10.
- **Minimal fix:** for `de` and `nl` forms of at least 4 letters, also match a token whose skeleton (or German transliteration) ends with the form (`...nummer`, `...grosse/groesse`, `...maat`, `...kapitel`, `...folge`); add `nummer` to the glued markers read by `_glued_image_noun`. Over-blocks (`Vorteil`, `Urteil` via `teil`) are fail-closed; or record compounds as a named residual with this evidence if the PM accepts it.
- **Sweep:** `Bildnr Zwei` style glued markers already refuse; `Bild Nummer Zwei`, `Größe Acht`, `Groesse Acht` refuse (tests).

### F3 (P3, reproduced): residual and over-block tables are not truthful

`tasks/R3_R239_HARDEN_TASK.md`:
- **R-16** says "`A photo of the Two.`-like article forms are refused"; observed admitted (`the two`), same at `33120ba` (`Draw the Two.` also admitted). Fix: move it to the admitted list (R-6 family).
- **R-10** lists `Série Deux` and `Seri Dua` as admitted; both are refused (the table has `série`/`seri`, and the same row says Series is closed). Fix: delete them.
- **Measured over-blocks** says only the colon rows remain. Also new vs `33120ba`: the F1 names above, and English words that are foreign table forms (any-language match): `The fall of Louis XVI.` (de `fall`), `A lot of Henry VIII.` (fr `lot`), `A tour of Henry VIII.` (fr `tour`), `Draw the Band of Henry VIII.`, `Draw my band Henry VIII.` (de `band`). Fix: list them (new residual, fail closed) or drop forms whose English sense dominates if the PM prefers; that is a product choice.

### F4 (P3): mutants show untested invariants

| Mutant (copied tree, focused files `-x -n 2`) | Result | Reading |
|---|---|---|
| MR1 `_head_scope` scans from `position - 1` (adjacent preposition stops) | survived | equivalent for name form (the head would be the preposition, never plain); differs only for kinship (`ảnh của ba tôi`, refused at base and HEAD by other rules) |
| MR2 prepositions count as plain name heads (`_plain_word` without `_subject_preposition`) | survived | `Draw the best of Two.` (`of Two`) is refused at HEAD, admitted under the mutant; no test pins it (every pinned case also has an image noun in scope) |
| MR3 no after-number reach (`high = position + 1`) | survived | `Draw Rocky Two, the photo.` refused at HEAD, untested; the invariant's `_HEAD_AFTER = 2` has no test |
| Sanity: `_HEAD_REACH = 3` | killed | harness valid |

Fix: two tracked rows (`Draw the best of Two.` refused; a veto word within two words after the closer refused).

## Non-blocking notes

- **PM decision consequence (for the user's pending review):** the stop re-admits the English F4 siblings of the Gemini review, `Draw a frame of nice Two.` and `Draw a page of nice Two.` (admitted at HEAD and at base). Consistent with the rule (the subject is judged alone, `Draw nice Two.` is admitted anyway), but it is not in the residual list.
- **No index or measure form re-admitted by a real preposition:** `Photo Two of Henry`, `Size of Two`, `Chapter of Two`, `Photo of Size Two`, `Cỡ của Tám`, `Ảnh của cỡ Tám`, `Ảnh về số Hai`, `Chương về Hai`, `Ảnh Hai của anh`, `Talla de Ocho`, `Foto de la Talla Ocho`, `Größe von Acht`, `Bild von Größe Acht`, `Foto dari Ukuran Delapan`: all refused (several were admitted at `33120ba`). An index head more than 4 words away (`Size of the big red Two.`) is admitted, as documented.
- **Translation spot-check** (reviewer language knowledge, not a second primary source; es, fr, de, it, nl, id, vi rows read): forms are correct. Flags: fr "shot" `cadrage` means framing; the film shot is `plan` (`gros plan`), and `Plan Deux` is admitted; vi "shot" `cú quay` is unusual (`cú máy` is usual); vi "plate" `phiến` is unusual. Common heads missing (R-10 candidates, probed admitted): vi `kỳ` (installment), `tầng` (floor/level), `đợt` (round/batch); es `entrega`, fr `volet` (installment).
- R-17/R-18 confirmed as documented (`Vẽ khung con mèo Hai.` admitted; `Draw Margaret Cho Two.` refused at veto level).
- Earlier R-239 rows: `Henry VIII.`, `Toy Story Two.`, `A photo of Henry VIII.`, `A frame of Toy Story Two.`, `A photograph of Henry VIII.` admitted; the colon rows (`Henry VIII: a king.`, `Rocky Two: the sequel.`, `Vẽ chị Hai: dễ thương.`) refused (R-15, PM decision); `_STILL_ADMITTED` rows and every R-10/R-13 residual reproduced, apart from the two R-10 errors in F3.

## Coverage

| Dimension | Result |
|---|---|
| F1 colon parity (one closer list) | fixed; fullwidth colon, dash and openers refuse (tests); no finding |
| F2/F3 table and parity test | fixed for spaced words in 8 languages; compounds open (F2); translation flags (notes) |
| F4 one reach helper | `_head_scope` + `_veto_scope` serve all four lists and pairs; re-opened by the collision (F1) |
| Preposition stop vs index/measure forms | no re-admission through a real preposition (notes); collision with non-prepositions (F1) |
| F5 residual truthfulness | R-16, R-10 and the over-block table wrong (F3) |
| Regressions vs `33120ba` | over-blocks only (F1 names, F3 English collisions); no admission regression beyond the a1 state, apart from F1 re-opening a1's fix |
| Hypothesis explore | `test_generation_index_heads` + `test_generation_number_sense`, explore profile: 337 passed |
| Tests (delta, slot limiter, `-n 2`) | `test_generation_index_heads`, `_keyword_gate`, `_number_sense`, `test_generation_retrieval`, `_attacks`, `_config`, `_service`, `test_image_generation`: 1111 passed + 2 failed only because the copied tree lacked `scripts/`; after copying `scripts/` the 2 passed |
| Mutants | 3 run, all survived (F4); sanity killed |
| Configuration audit | no setting; literal classes in the task file match; `SUBJECT_PREPOSITIONS` "a missing preposition only keeps refusing" is true, but an extra skeleton match admits (F1) |
| Security, secrets, lifecycle | not touched by this diff; nothing found |

## not_run

ruff and mypy (no suspicion; author ran them), the full suite (CI is canonical), `test_image_generation_fix_round` and `_followup` (not in the brief's list), any live or GPU test (none apply), a native-speaker check of the id and vi forms beyond the flags above.
