> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-R239-HARDEN Attempt 2: Delta Review (QA, Claude Opus 5.5, effort medium; review round 2)

- **Scope:** `git diff 90d5d8c HEAD` (`b1bf70a`; `90d5d8c` is the review-file commit on top of `071e192`), worktree `.tmp/worktrees/r3-r239h`. Reviewer did not write this code.
- **Method:** code reading of the delta; ledger-level probes (`_veto` plus `_prose` planner double, failure premise: the span is one ENTITY with no COUNT) on a copied allowlisted tree (`.tmp/a2rev/tree`, import origin asserted); delta tests and explore profile through the slot limiter (`-n 2`); 3 mutants; one candidate fix tested on the copy and reverted (`cmp` clean). "Admitted" = veto passes and `status == "request"` keyword.

## Verdict: FAIL (one P2, one-line fix verified)

The collision class is closed as designed: marked words match only exact marked forms, flagged unmarked forms match nothing, and the stoplist test constrains the gate's merged sets. F1-F4 of the a1 review are applied. One wrong-admission class remains: German and Dutch compounds whose **stem** has a mark (F1 below). That leaves the a1 F2 class (closed compounds) open for most real German compounds.

## Findings

### F1 (P2, reproduced): compounds with a marked stem escape the compound rule

- **Where:** `src/image_correction/generation_keyword_gate.py:1077-1082` (`_index_head`, marked branch). An umlaut anywhere in the token makes the whole token "marked", so only `_EXACT_COMPOUND_TAILS` (the marked tails `grösse bände fälle ...`) are tried. The plain tails `nummer kapitel teil variante beispiel entwurf ...` are never read for that token.
- **Class / root cause:** invariant 1 is applied to the whole token, but invariant 4 needs it per part. In a compound, only the tail is the table word, and a plain tail written without marks is an exact spelling of a table word.
- **Wrong admissions (ledger: one ENTITY = the span, no COUNT; all `status == "request"`):**

| Prompt | Requested keyword | Expected |
|---|---|---|
| `Rückennummer Zwei.` (shirt number), `Zeige Rückennummer Acht.` | `rückennummer zwei`, `rückennummer acht` | refused |
| `Übungsnummer Zwei.`, `Schülernummer Zwei.`, `Gerätenummer Zwei.`, `Größennummer Zwei.` | as written | refused |
| `Hörbuchkapitel Zwei.`, `Prüfungsteil Zwei.`, `Lösungsvariante Zwei.`, `Übungsbeispiel Zwei.`, `Bühnenbildentwurf Zwei.` | as written | refused |
| nl `Ideeënnummer Twee.` | as written | refused |
| Controls: `Rueckennummer Zwei.`, `Ruckennummer Zwei.`, `Bildnummer Zwei.`, `Schuhgröße Acht.` | refused | refused |

  These index or part heads reach retrieval as entity keywords and roster subjects. This is not a regression (compounds were unhandled at `071e192`), but the task file says F2 is closed ("Marked tokens match marked tails").
- **Minimal fix (verified on the copy):** `_index_head` marked branch: `_compound_head(token.folded, _EXACT_COMPOUND_TAILS | _COMPOUND_TAILS)`. A plain tail matched by `endswith` on the folded spelling is an exact unmarked spelling, so invariant 1 still holds for the part that is the table word. Result: all 15 rows above refused, controls unchanged. Delta tests: 1014 passed, 1 failed: `test_a_marked_word_never_matches_an_unmarked_table_form_of_another_language` (`tests/unit/test_generation_index_heads.py:666-669`) on `ầuflagen`. That spelling is stem `ầuf` plus nl tail `lagen`, a compound by design, so the test needs the same exemption (`or gate._compound_head(token.folded, gate._COMPOUND_TAILS)`). Add the rows above as tracked refusals.
- **Sibling sweep:** marked stem plus marked tail (`Bildbände`, `Schuhgrösse`) refused; unmarked transliterated stems (`Rueckennummer`) refused; marked stem plus flagged unmarked tail (`Grössenband`) would stay admitted by the R-19 design.

### F2 (P3, reproduced): `ß` folds away, so `maß~` never matches as written

- `_fold` (NFKC plus casefold) maps `Maß` to the unmarked `mass`. So the flagged `maß~ | maße~` matches nothing. That contradicts the table docstring and invariant 2 ("marked, it matches only as written"). Admitted: `Draw Maß Acht.` (`mass acht`), `Draw Maße Acht.`, `Schuhmaß Acht.` (`schuhmass acht`). R-19 names only `Mass Acht`. Fix: name `Maß`, `Maße` and `-maß` compounds in R-19 (minimal), or key German forms on the lowercased spelling before casefold. `Größe` is unaffected (`ö` keeps it marked).

### F3 (P3, reproduced): Vietnamese old-style tone placement misses the new form `tùy chọn`

- `Vẽ tuỳ chọn Hai.` and `Vẽ Tuỳ Chọn Hai.` are admitted (`tuỳ chọn hai`), while `tùy chọn` is refused. Both tone placements are standard (`tuỳ/tùy`, `hoà/hòa`). Exact marked matching treats them as different words. Of the vi table forms, only `tùy chọn` has an open `oa/oe/uy` syllable; `đoạn`, `loại`, `loạt` place the tone the same way in both styles. This is not a regression (the form is new in a2). Fix: add `tuỳ chọn` as a form, or normalize old/new tone placement on both sides. Record it under R-21 otherwise.

### F4 (P3): mutants show three unpinned claims

| Mutant (copy, `test_generation_index_heads` plus `_keyword_gate`, `_number_sense`, `_retrieval_attacks`, `-x -n 2`) | Result | Consequence under the mutant |
|---|---|---|
| MA `_compound_head` stem `>=` to `>` (minimum 4) | survived (352 + 663 passed) | `Hutnummer Zwei.` admitted; the stem boundary 3 has no row |
| MB `_table_key` returns the skeleton for marked tokens | survived | `Vẽ vì đủ Hai.` refused (over-block only); the task's "`vì đủ` does not" match is unpinned |
| MC `_pair_keys` exact spelling only (no skeleton for marked pair words) | survived | `Vẽ vi du Hai.`, `Vẽ ban in Hai.` admitted (wrong admission); the claim that unaccented `vi du` still matches is unpinned |

Fix: three rows (`Hutnummer Zwei` refused, `vì đủ Hai` admitted, `vi du Hai` / `ban in Hai` refused).

### F5 (P3, doc): R-13 is stale

`tasks/R3_R239_HARDEN_TASK.md:36` (R-13) still says the unaccented skeleton of `số mẫu ... cảnh ... mục` is a head. a2 removed `so mau canh muc` and lists `So/Mau/Canh/Muc Hai` as admitted in R-19. Fix at integration: drop those words from R-13.

## Confirmed as intended (no finding)

- **a1 probes:** `Vẽ khung dễ thương Hai.`, `Vẽ trang dì mới Hai.`, `Vẽ khung cơn mưa Hai.` refused; `Vẽ Lê Văn Tám.` admitted (`lê văn tám`); `Bildnummer Zwei.`, `Seitenzahl Zwei.` refused.
- **Collision class:** dumped `_PREPOSITIONS` = `about avec dari degli dei del della delle dello dengan des featuring mit of over showing sobre sur tentang ueber vom von with`, exact `của về với über`. None is a common unaccented Vietnamese syllable except the declared `von`/`mit` (`Vẽ khung von đẹp Hai.` admitted; `vốn`, `mít` with marks refused). Unaccented `ve`, `cua` stop nothing (fail closed). Stoplist test: it checks the merged gate sets, not only the table (`_INDEX_HEADS`, `_PREPOSITIONS`, `_COMPOUND_TAILS`), including transliterations. Omissions only over-block for heads.
- **R-20:** `Foto de Luis XIV.` refused; `Bild von Ludwig XIV.` admitted.
- **After-number pair reach:** `Draw Rocky Hai, the ví dụ.`, `Draw Rocky Hai, ví dụ.`, `Draw Rocky Two, the uji coba.` refused.
- **Corrections:** `Plan Deux`, `Volet Deux`, `kỳ`, `tầng`, `đợt`, `cú máy`, `cảnh quay`, `bản in`, `kích cỡ`, `tùy chọn` refused; unaccented `ky`, `tang`, `dot` admitted (R-21, declared).
- **de/nl compound over-blocks (acceptable, fail closed, R-22):** `Kontakte`, `Wiesendeel`, `Vanderdeel`, `Teil` (as a name word). Admitted names: `Heinrich`, `Friedrich`, `Wilhelm`, `Ludwig`, `Gustav`, `Ottokar`, `Willem`, `Kirchhoff`, `Rotunde`, `Hals`. No other wrong admission in the de/nl compound rule beyond F1 and the declared `Schuhgrosse` (R-19 analog).
- **Earlier R-239 rows:** `Henry VIII.`, `Draw Toy Story Two.`, `A photo of Henry VIII.`, `A frame of Toy Story Two.`, `Vẽ chị Hai.`, `Draw Rocky Two.` admitted. `Draw Page Two.`, `Draw photo Two.`, `Vẽ ảnh Hai.`, `Vẽ ảnh của Hai.`, `Ảnh về số Hai.`, `Talla de Ocho.`, `Foto de la Talla Ocho.` refused.
- **R-16 family (PM decision):** `Draw the frame over/with/des/sur red Two.` and `Draw the frame Del Rey Two.` are admitted: the subject is judged alone, consistent with `Draw a frame of nice Two.`. Note `over` and `des` stop as English words too.

## Coverage

| Dimension | Result |
|---|---|
| Collision class (marked exact, flags, stoplist) | closed for single words and prepositions; ß gap (F2); tone-placement variant (F3) |
| de/nl compound veto | marked-stem gap (F1, P2); over-blocks acceptable |
| a1 F1-F4 corrections, Gemini table fixes | applied; R-13 stale (F5) |
| F3/F4 tests of a1 | present (`test_harden_a2_f3_*`, `_f4_*`); mutants MA-MC show 3 gaps (F4) |
| After-number reach | correct; tested for single words and pairs |
| Regressions vs earlier R-239 rows | none found |
| Hypothesis explore | `test_generation_index_heads` + `_number_sense`: 565 passed |
| Delta tests (slot limiter, `-n 2`) | `index_heads`, `_number_sense`, `_keyword_gate`, `_retrieval_attacks`: 1015 passed |
| Configuration audit | no setting; the `~` and compound constants are classified safety-bound; agree |
| Security, secrets, lifecycle | not touched; nothing found |

## not_run

ruff and mypy (no suspicion; author ran them). Full suite (CI is canonical). `test_generation_retrieval*`, `test_image_generation` (not on the changed path beyond the gate; the author ran them). Native-speaker check (reviewer knowledge only). Any live or GPU test (none apply). Procedure deviation: one diagnostic single-test pytest run (the F1 fix's failing test, to read its assertion) was run directly, not through the slot limiter.

Probe scripts and rows are kept in `.tmp/a2rev/probe/` (small); the copied tree is deleted.
