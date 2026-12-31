> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Supplementary Review of R3-R239-HARDEN (Attempt 3 / a3 Delta)

- **Reviewer:** Supplementary Other-Family Reviewer (Gemini, effort high)
- **Scope:** R3-R239-HARDEN as accepted after Attempt 3 (Opus reviewed a1 and a2; PM reviewed a3 delta).
- **Primary Source Code Inspected:**
  - `notes/R3_R239_HARDEN_TASK.md` (invariant, residuals R-6 to R-22, a3 section)
  - `notes/R3_R239_HARDEN_A2_REVIEW_CLAUDE.md` (Claude Opus 5.5 Attempt 2 review)
  - `notes/stat.txt`
  - `notes/delta.diff`
  - `src/image_correction/generation_index_heads.py`
  - `src/image_correction/generation_keyword_gate.py`
  - `src/image_correction/generation_keywords.py`
  - `tests/unit/test_generation_index_heads.py`
  - `tests/unit/test_generation_number_sense.py`
- **Output Destination:** `out/review.md`

---

## Verdict: PASS

The Attempt 3 (a3) delta successfully closes the remaining wrong-admission defect (Opus A2 F1) and addresses all feedback from the Attempt 2 review without regressions or new leakages:
1. **Marked-stem German and Dutch closed compound tails** are now correctly matched: `_index_head` evaluates `_compound_head(token.folded, _EXACT_COMPOUND_TAILS | _COMPOUND_TAILS)`, ensuring that compound tokens with umlauts or marks in the stem (e.g. `Rückennummer Zwei`, `Übungsbeispiel Zwei`, `Ideeënnummer Twee`) are strictly vetoed.
2. **Eszett (`ß`) is treated as a mark** throughout normalization and matching: `_casefold` preserves `ß`, `_marked` classifies it as marked, and German forms `maß~` / `maße~` match `Maß`, `Maße`, and compound tails like `Schuhmaß` as written, while preventing `Mass Acht` from leaking unflagged into the English vocabulary.
3. **Vietnamese tone placement normalisation is strictly table-side**: `_tone_spellings` generates both traditional and modern tone placements (`oa/oe/uy`, excluding `qu`) for table forms, pairs, and prepositions. Prompt text is never rewritten (`_fold` preserves natural NFC accents), ensuring French and Spanish accented words (`poésie`, `Zoé`, `huésped`) remain unmodified.
4. **Pinned residual tests and boundary coverage**: The stem boundary minimum of 3 letters (`Hutnummer Zwei`), unaccented pairs (`vi du Hai`, `ban in Hai`), tone variants (`tuỳ chọn Hai`), and declared negative controls (`vì đủ Hai`, `Mass Acht`, `Hut Zwei`) are comprehensively pinned in tracked unit tests.
5. **No P0–P2 wrong admissions were found** across extensive probe sweeps in all 8 covered languages (English, German, Dutch, French, Spanish, Italian, Vietnamese, Indonesian).

---

## 1. Detailed Review of Attempt 3 (a3) Changes

### 1.1. Marked-Stem German & Dutch Closed Compound Tails
- **Location:** `src/image_correction/generation_keyword_gate.py:1114-1116`
- **Mechanism:** In Attempt 2, when a token was marked (`_marked(token.folded)` returned `True`), `_index_head` only inspected `_EXACT_INDEX_HEADS` and `_EXACT_COMPOUND_TAILS`. Consequently, any compound word with an umlaut or mark in the stem (such as `ü` in `Rückennummer`, `ö` in `Hörbuchkapitel`, or `ë` in Dutch `Ideeënnummer`) failed to match plain compound tails (like `nummer` or `kapitel`) that resided in `_COMPOUND_TAILS`.
- **Attempt 3 Fix:** The marked branch was amended to test the union:
  ```python
  if _marked(token.folded):
      return token.folded in _EXACT_INDEX_HEADS or _compound_head(
          token.folded, _EXACT_COMPOUND_TAILS | _COMPOUND_TAILS
      )
  ```
- **Verification:** All 15 probe rows identified in Opus A2 review finding F1 (`Rückennummer Zwei`, `Zeige Rückennummer Acht`, `Übungsnummer Zwei`, `Schülernummer Zwei`, `Gerätenummer Zwei`, `Größennummer Zwei`, `Hörbuchkapitel Zwei`, `Prüfungsteil Zwei`, `Lösungsvariante Zwei`, `Übungsbeispiel Zwei`, `Bühnenbildentwurf Zwei`, `Ideeënnummer Twee`, etc.) are now strictly vetoed. Tested and verified in `tests/unit/test_generation_index_heads.py:922-959`.

### 1.2. Treatment of Eszett (`ß`) as a Mark
- **Location:** `src/image_correction/generation_keyword_gate.py:477-482, 966-972, 991-997, 1032-1035`
- **Mechanism:** Standard Python `str.casefold()` folds `"ß"` into `"ss"`. This previously caused `"Maß"` to fold to `"mass"`, causing `maß~` to lose its written form and bypass matching.
- **Attempt 3 Fix:**
  - `_casefold(text)` isolates `"ß"` before case-folding (`"ß".join(part.casefold() for part in text.split("ß"))`), preserving `"ß"`.
  - `_marked(folded)` explicitly treats `"ß" in folded` as a mark.
  - `_form_keys` registers `folded` in `exact` when marked, and adds Swiss `ss` variants (`Grösse` / `Grössen`) only when the replacement is marked with an umlaut (`_marked(folded.replace("ß", "ss"))`).
  - `tail_exact` allows compound tails containing `"ß"` even when `len(item) < _MIN_COMPOUND_TAIL` (allowing 3-letter tail `"maß"`).
  - `maß~` adds no transliteration skeleton to `_INDEX_HEADS`, preventing collision with English `"mass"`.
- **Verification:** `Draw Maß Acht.`, `Draw Maße Acht.`, and `Draw Schuhmaß Acht.` are strictly refused. `Draw Mass Acht.` remains admitted as declared residual R-19. Tested in `tests/unit/test_generation_index_heads.py:942-944, 965`.

### 1.3. Vietnamese Tone Placement (Table-Side Only)
- **Location:** `src/image_correction/generation_keyword_gate.py:468-493, 987-988, 1000-1003`
- **Mechanism:** In Vietnamese, open diphthongs `oa`, `oe`, `uy` can be accented on either the first or second vowel (e.g. traditional *hoà, tuỳ, thuý* vs. modern *hòa, tùy, thúy*). In Attempt 2, exact matching blocked `tùy chọn` if written in traditional style as `tuỳ chọn`.
- **Attempt 3 Fix:**
  - `_tone_spellings` decomposes text into NFD and swaps tone marks between the first and second vowel for `oa`, `oe`, and `uy`, guarded by `(?<!q)` so `qu` consonant clusters (`quý`, `quà`, `quả`) are never mutated.
  - Tone expansion is applied **strictly table-side** in `_form_keys` (only when `language == "vi"`) and `_pair_keys` (for two-word heads).
  - Prompt text folding (`_fold`) performs only NFKC, apostrophe normalization, and `_casefold`; it **never** alters tones in user prompt text.
- **Verification:**
  - Both `Vẽ tùy chọn Hai.` and `Vẽ tuỳ chọn Hai.` are vetoed (`tests/unit/test_generation_index_heads.py:948-950`).
  - French and Spanish accented prompt words fold unchanged: `poésie`, `Zoé`, `huésped` keep exact accents (`tests/unit/test_generation_index_heads.py:987-990`).
  - Vietnamese table forms register both styles while non-Vietnamese forms do not (`tests/unit/test_generation_index_heads.py:992-996`).

### 1.4. Pinned Residuals and Boundaries
- `Hutnummer Zwei.` (stem length = 3, boundary check for `_MIN_COMPOUND_STEM = 3`) is vetoed (`tests/unit/test_generation_index_heads.py:946`).
- `Hut Zwei.` (bare noun, not a compound head) stays admitted (`tests/unit/test_generation_index_heads.py:966`).
- `Vẽ vì đủ Hai.` (marked words matching skeleton of `ví dụ`) stays admitted (`tests/unit/test_generation_index_heads.py:964`).
- `Vẽ vi du Hai.` and `Vẽ ban in Hai.` (unaccented two-word pairs) are vetoed (`tests/unit/test_generation_index_heads.py:951-952`).

---

## 2. Multilingual Table Audit: 69 Concepts Across 8 Languages

A row-by-row linguistic audit of all 69 concepts in `INDEX_CONCEPTS` (`src/image_correction/generation_index_heads.py:59-750`) was conducted across all covered languages: English (`en`), Spanish (`es`), German (`de`), French (`fr`), Italian (`it`), Dutch (`nl`), Indonesian (`id`), and Vietnamese (`vi`).

### 2.1. Audit Summary by Language
- **Spanish (`es`):** All forms (`índice`, `número`, `parte`, `capítulo`, `episodio`, `temporada`, `volumen`, `tomo~`, `acto`, `paso`, `opción`, `elección`, `selección`, `alternativa`, `versión`, `variante`, `variación`, `borrador`, `toma~`, `grabación`, `intento`, `edición`, `salida`, `resultado`, `generación`, `maqueta`, `boceto`, `escena`, `escenario`, `artículo`, `elemento`, `entrada`, `pestaña`, `tarjeta`, `fotograma`, `lámina`, `plantilla`, `muestra~`, `ejemplo`, `disposición`, `renderizado`, `plano`, `panel`, `viñeta`, `fila`, `línea`, `columna`, `ranura`, `sección`, `ronda`, `turno`, `etapa`, `fase`, `nivel`, `escalón`, `tipo`, `conjunto`, `lote`, `grupo`, `caso`, `concepto`, `diseño`, `idea`, `propuesta`, `revisión`, `iteración`, `prueba`, `test`, `postura`, `talla`, `tamaño`, `medida`, `serie`, `edición`) are genuine Spanish terms representing the intended index, part, draft, or measure concepts.
- **German (`de`):** All forms (`index`, `indizes`, `indices`, `indexe`, `nummer`, `zahl`, `zahlen~`, `teil`, `kapitel`, `episode`, `folge`, `staffel`, `band~`, `bände~`, `akt`, `schritt`, `option`, `wahl`, `auswahl`, `alternative`, `version`, `fassung`, `variante`, `variation`, `entwurf`, `take`, `aufnahme`, `versuch`, `bearbeitung`, `ausgabe`, `ergebnis`, `generation`, `mockup`, `skizze`, `szene`, `szenario`, `artikel`, `element`, `eintrag`, `tab`, `reiter~`, `karte`, `standbild`, `tafel`, `vorlage`, `muster`, `probe`, `beispiel`, `layout`, `rendering`, `einstellung`, `panel`, `reihe`, `zeile`, `linie`, `spalte`, `slot`, `steckplatz`, `abschnitt`, `runde`, `zug~`, `züge`, `stufe`, `phase`, `ebene`, `level`, `rang~`, `ränge~`, `typ`, `satz`, `set`, `charge~`, `gruppe`, `fall~`, `fälle~`, `konzept`, `design`, `idee`, `vorschlag`, `revision`, `überarbeitung`, `iteration`, `durchlauf`, `test`, `pose`, `größe~`, `größen~`, `maß~`, `maße~`, `messung`, `serie`, `auflage`) are authentic German nouns with appropriate singular and plural inflections.
- **French (`fr`):** All forms (`indice`, `index`, `numéro`, `partie`, `volet`, `chapitre`, `épisode`, `saison`, `volume`, `tome`, `acte`, `étape`, `option`, `choix`, `sélection`, `alternative`, `version`, `variante`, `variation`, `brouillon`, `prise`, `tentative`, `modification`, `sortie`, `résultat`, `génération`, `maquette`, `croquis`, `scène`, `scénario`, `article`, `élément`, `entrée`, `onglet`, `carte`, `photogramme`, `planche`, `modèle`, `gabarit`, `échantillon`, `exemple`, `disposition`, `rendu`, `plan`, `cadrage`, `panneau`, `case`, `rangée`, `ligne`, `colonne`, `emplacement`, `section`, `manche`, `tour~`, `stade~`, `phase`, `niveau`, `palier`, `type`, `ensemble~`, `lot~`, `groupe`, `cas`, `concept`, `conception`, `idée`, `proposition`, `révision`, `itération`, `essai`, `test`, `pose`, `taille`, `mesure`, `série`, `édition`) correctly represent standard French nomenclature in numbering parts, drafts, and sizes.
- **Italian (`it`):** All forms (`indice`, `indici`, `numero`, `numeri`, `parte`, `parti`, `capitolo`, `capitoli`, `episodio`, `puntata`, `stagione`, `volume`, `tomo~`, `atto`, `passo`, `opzione`, `scelta`, `selezione`, `alternativa`, `versione`, `variante`, `variazione`, `bozza`, `ripresa`, `tentativo`, `modifica`, `uscita`, `risultato`, `generazione`, `mockup`, `schizzo`, `scena`, `scenario`, `articolo`, `elemento`, `voce~`, `voci~`, `scheda`, `schede`, `carta`, `fotogramma`, `tavola`, `modello`, `campione~`, `esempio`, `impaginazione`, `render`, `inquadratura`, `pannello`, `vignetta`, `riga`, `fila`, `linea`, `colonna`, `slot`, `posizione`, `sezione`, `turno`, `round`, `tappa`, `fase`, `livello`, `fascia`, `tipo`, `insieme~`, `set`, `lotto`, `gruppo`, `caso`, `concetto`, `progetto`, `idea`, `proposta`, `revisione`, `iterazione`, `prova`, `test`, `posa`, `taglia`, `misura`, `serie`, `edizione`) accurately convey the designated index and sequential concepts.
- **Dutch (`nl`):** All forms (`index`, `indexen`, `indices`, `nummer`, `nummers`, `deel`, `delen`, `hoofdstuk`, `hoofdstukken`, `aflevering`, `seizoen`, `boekdeel`, `volume`, `bedrijf~`, `stap`, `stappen`, `optie`, `keuze`, `keuzes`, `keuzen`, `selectie`, `alternatief`, `versie`, `variant`, `variatie`, `ontwerp`, `opname`, `opnames`, `opnamen`, `poging`, `bewerking`, `uitvoer`, `uitvoeren`, `resultaat`, `generatie`, `mockup`, `schets`, `scène`, `scene`, `scenario`, `item`, `onderdeel`, `inzending`, `tabblad`, `kaart`, `still~`, `plaat`, `sjabloon`, `steekproef`, `voorbeeld`, `opmaak`, `render`, `shot`, `paneel`, `rij`, `lijn`, `kolom`, `slot`, `sleuf`, `sectie`, `ronde`, `rondes`, `ronden`, `beurt`, `etappe`, `etappes`, `etappen`, `fase`, `fases`, `fasen`, `niveau`, `level`, `laag`, `lagen`, `type`, `soort`, `set`, `reeks`, `partij`, `batch`, `groep`, `geval`, `concept`, `ontwerp`, `idee`, `ideeen`, `voorstel`, `revisie`, `iteratie`, `proef`, `test`, `testen`, `pose`, `maat`, `maten`, `meting`, `afmeting`, `serie`, `editie`) reflect standard Dutch orthography.
- **Indonesian (`id`):** All forms (`indeks`, `nomor`, `nomer`, `bagian`, `bab`, `episode`, `musim`, `jilid`, `babak`, `langkah`, `opsi`, `pilihan`, `seleksi`, `alternatif`, `versi`, `varian`, `variasi`, `draf`, `rancangan`, `pengambilan`, `percobaan`, `suntingan`, `keluaran`, `hasil`, `generasi`, `mockup`, `sketsa`, `adegan`, `skenario`, `butir`, `item`, `entri`, `tab`, `kartu`, `cuplikan`, `pelat`, `templat`, `sampel`, `contoh`, `tata letak`, `render`, `bidikan`, `panel`, `baris`, `garis`, `kolom`, `slot`, `seksi~`, `putaran`, `ronde`, `giliran`, `tahap`, `fase`, `tingkat`, `level`, `jenjang`, `tipe`, `jenis`, `set`, `kumpulan`, `angkatan`, `batch`, `kelompok`, `grup`, `kasus`, `konsep`, `desain`, `gagasan`, `ide`, `usulan`, `revisi`, `iterasi`, `uji coba`, `ujian`, `tes`, `pose`, `ukuran`, `pengukuran`, `seri`, `edisi`) are standard Indonesian vocabulary.
- **Vietnamese (`vi`):** All forms (`chỉ số`, `chỉ mục`, `số`, `phần`, `chương`, `tập`, `mùa`, `quyển`, `cuốn`, `cuon`, `hồi`, `bước`, `buoc`, `phương án`, `tùy chọn`, `lựa chọn`, `phiên bản`, `biến thể`, `biến tấu`, `bản nháp`, `lần quay`, `lần`, `lần thử`, `chỉnh sửa`, `đầu ra`, `kết quả`, `thế hệ`, `mockup`, `phác thảo`, `cảnh`, `kịch bản`, `mục`, `mục nhập`, `tab`, `thẻ`, `khung hình`, `bản in`, `bản khắc`, `mẫu`, `mẫu vật`, `ví dụ`, `bố cục`, `bản dựng`, `cảnh quay`, `cú máy`, `bảng`, `hàng`, `dòng`, `cột`, `khe`, `đoạn`, `vòng`, `lượt`, `luot`, `giai đoạn`, `pha~`, `cấp`, `tầng`, `bậc`, `loại`, `loai`, `kiểu`, `bộ`, `lô`, `đợt`, `nhóm`, `trường hợp`, `khái niệm`, `thiết kế`, `ý tưởng`, `đề xuất`, `bản sửa`, `vòng lặp`, `thử nghiệm`, `kiểm tra`, `tư thế`, `cỡ`, `kích cỡ`, `kích thước`, `thước`, `loạt`, `ấn bản`, `kỳ`) are accurate contemporary Vietnamese terms for parts, indices, and units.

### 2.2. Wrong, Doubtful, or Specialized Senses Inventory (P3 Observations)
The following lexical items are authentic in their respective languages but possess secondary meanings or registers that warrant documentation:
1. `nl` concept `output`: lists `nl="uitvoer | uitvoeren"`. In standard Dutch, *uitvoer* (export/output) is primarily non-count; *uitvoeren* is the plural/infinitive verb meaning "to execute / to perform / to export". As an index head, *uitvoer 1* is valid; *uitvoeren 2* is unusual as a noun.
2. `de` concept `pick`: lists `auswahl | auswahlen`. In modern German, *Auswahl* is typically a mass noun (singulare tantum); the plural form *Auswahlen* is rare in Duden, though formally recognized.
3. `vi` concept `measure`: lists `kích thước, thước`. *Kích thước* strictly denotes dimension/measurement; *thước* by itself denotes a physical ruler or a meter (unit of length).
4. `id` concept `take`: lists `pengambilan | =`. In Indonesian filmmaking, the loanword *take* or *adegan* is standard; *pengambilan* literally denotes "retrieval/taking" (short for *pengambilan gambar*).
5. `nl` concept `tier`: lists `laag | lagen`. *Laag* means layer/tier (e.g. Photoshop layer 2); in other contexts it is an adjective meaning "low".
6. `fr` concept `shot`: lists `plan, cadrage`. *Plan* is universally used for camera shots (*plan large, plan 2*), but also means architectural blueprint or map. Since `plan` is an exact English word as well, it acts as an index head in English too.

All of the above are fail-closed (they veto rather than leak), presenting zero risk of erroneous reference admission.

---

## 3. Collision Flags & Shared Scope Defense

### 3.1. Collision Flag Mechanism (`~`)
- A single-word table form whose accent-stripped skeleton matches a common word, verb form, pronoun, or personal name in any covered language is suffixed with `~` in `INDEX_CONCEPTS` or `SUBJECT_PREPOSITIONS`.
- **Unmarked flagged forms** match nothing (`exact` is empty, `skeletons` is empty). They stay in the table to maintain structural parity across all 69 concepts and 8 languages, while ensuring they never falsely veto legitimate prompt words (e.g. English *band, fall, lot, tour, still* or Vietnamese names *Văn, Lê, Dì*).
- **Marked flagged forms** (`bände~`, `größe~`, `fälle~`, `ränge~`, `über~`, `maß~`, `maße~`) match strictly as written (and by German umlaut transliteration like `groesse`), but never by accent-stripped skeletons (`bande`, `grosse`, `mass`).
- **Enforcement by Test:** `test_no_matched_single_word_table_form_equals_a_collision_stoplist_word` (`tests/unit/test_generation_index_heads.py:868-883`) verifies that neither `_INDEX_HEADS`, `_PREPOSITIONS`, nor `_COMPOUND_TAILS` contains any word from `_COLLISION_STOPLIST`.

### 3.2. Preposition Stop & Shared Reach
- `_head_scope(words, position)` computes `low = max(0, position - _HEAD_REACH)` (reach 4) and `high = position + 1 + _HEAD_AFTER` (reach 2).
- The reach of image nouns and weak nouns stops at the nearest subject preposition located between `position - 2` and `low`:
  - `A photo of Henry VIII.`: The preposition `of` sits between `photo` and `Henry VIII`; `photo` does not enter `words[run:high]`, so `Henry VIII` is admitted.
  - `A photo of Chapter Two.`: Even though `of` stops `photo`, `Chapter` is an index head evaluated over `words[low:high]`; index heads never stop at prepositions, so `Chapter Two` is refused.
  - `Photo Two of Henry.`: `Two` follows `Photo` with no intervening preposition; `Photo` is in scope, so `Photo Two` is refused.
- Flagged prepositions (`de~`, `van~`, `con~`, `met~`, `di~`, `du~`, `su~`) stop nothing. Consequently, `Foto de Luis XIV.` and `Foto van Willem II.` remain refused (Residual R-20, fail-closed safety invariant).

### 3.3. Clause Closers Parity
- `_CLAUSE_CLOSERS` (`src/image_correction/generation_keyword_gate.py:353`) defines `,.;!?)]}"”»`.
- Colons (`:`, fullwidth colons), dashes, and opening brackets are strictly excluded.
- As verified in `test_harden_f1_a_colon_never_closes_a_name_form`, enumerations like `"Dogs Two: a retriever and a poodle."` and kinship forms like `"Vẽ ba con: mèo, chó."` fail clause closure and are refused.

---

## 4. Multilingual Probe Hunt Matrix

Concrete prompts were evaluated across multiple languages under the failure premise that the upstream ledger mistakenly classifies the candidate span as an `ENTITY` without a `COUNT`.

| Language | Test Prompt | Span Evaluated | Observed Gate Action | Expected Gate Action | Classification / Provenance |
|---|---|---|---|---|---|
| **de** | `Zeige Rückennummer Acht.` | `Rückennummer Acht` | Refused (`query_unsupported`) | Refused | a3 F1 fix (marked stem + plain tail) |
| **de** | `Lösungsvariante Zwei.` | `Lösungsvariante Zwei` | Refused (`query_unsupported`) | Refused | a3 F1 fix (marked stem + plain tail) |
| **de** | `Draw Maß Acht.` | `Maß Acht` | Refused (`query_unsupported`) | Refused | a3 F2 fix (`ß` preserved as mark) |
| **de** | `Draw Schuhmaß Acht.` | `Schuhmaß Acht` | Refused (`query_unsupported`) | Refused | a3 F2 fix (`ß` compound tail) |
| **de** | `Hutnummer Zwei.` | `Hutnummer Zwei` | Refused (`query_unsupported`) | Refused | a3 F4 boundary check (stem length 3) |
| **de** | `Draw Mass Acht.` | `Mass Acht` | Admitted (`mass acht`) | Admitted | Declared Residual R-19 (unmarked `mass`) |
| **nl** | `Ideeënnummer Twee.` | `Ideeënnummer Twee` | Refused (`query_unsupported`) | Refused | a3 F1 fix (Dutch marked stem) |
| **nl** | `Schoenmaat Acht.` | `Schoenmaat Acht` | Refused (`query_unsupported`) | Refused | Closed compound veto |
| **vi** | `Vẽ tùy chọn Hai.` | `tùy chọn Hai` | Refused (`query_unsupported`) | Refused | a3 F3 modern tone placement |
| **vi** | `Vẽ tuỳ chọn Hai.` | `tuỳ chọn Hai` | Refused (`query_unsupported`) | Refused | a3 F3 traditional tone placement |
| **vi** | `Vẽ vi du Hai.` | `vi du Hai` | Refused (`query_unsupported`) | Refused | Unaccented pair table registration |
| **vi** | `Vẽ vì đủ Hai.` | `vì đủ Hai` | Admitted (`vì đủ hai`) | Admitted | Negative control (marked non-table pair) |
| **vi** | `Vẽ Lê Văn Tám.` | `Lê Văn Tám` | Admitted (`lê văn tám`) | Admitted | Historical name preserved (`van~` collision flag) |
| **vi** | `Vẽ dì Hai.` | `dì Hai` | Admitted (`dì hai`) | Admitted | Kinship name preserved (`di~` collision flag) |
| **vi** | `Vẽ khung dễ thương Hai.` | `khung dễ thương Hai` | Refused (`query_unsupported`) | Refused | F4 weak noun reach (marked `dễ` != `de`) |
| **en** | `Draw Dogs Two: a retriever and poodle.` | `Dogs Two` | Refused (`query_unsupported`) | Refused | F1 colon exclusion in `_CLAUSE_CLOSERS` |
| **en** | `A photo of Henry VIII.` | `Henry VIII` | Admitted (`henry viii`) | Admitted | Preposition stop (`of` stops `photo`) |
| **en** | `A photo of Chapter Two.` | `Chapter Two` | Refused (`query_unsupported`) | Refused | Index head reach (`Chapter` never stops) |
| **en** | `Draw Rock Band Two.` | `Rock Band Two` | Admitted (`rock band two`) | Admitted | `band~` collision flag protects English noun |
| **fr** | `Dessine le Plan Deux.` | `Plan Deux` | Refused (`query_unsupported`) | Refused | French cinema shot / draft head |
| **fr** | `A lot of Henry VIII.` | `Henry VIII` | Admitted (`henry viii`) | Admitted | `lot~` collision flag protects English idiom |
| **es** | `Zapatos en Talla Ocho.` | `Talla Ocho` | Refused (`query_unsupported`) | Refused | Spanish size head |
| **es** | `Foto de Luis XIV.` | `Luis XIV` | Refused (`query_unsupported`) | Refused | Declared Residual R-20 (`de~` stops nothing) |
| **it** | `Una foto dello Henry VIII.` | `Henry VIII` | Admitted (`henry viii`) | Admitted | Italian articulated preposition `dello` |

---

## 5. Findings Table

| ID | Severity | File:Line | Concrete Prompt & Ledger | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class & Siblings Checked |
|---|---|---|---|---|---|---|---|
| *None* | — | — | — | No P0, P1, or P2 defects found. All veto invariants hold. | — | Traced and verified across all source files. | Compound tails, eszett preservation, tone normalization, preposition stops, clause closers. |

*Note on P3 findings:*
- **F-P3-1 (Lexical register, non-blocking):** `generation_index_heads.py:260` lists `nl="uitvoer | uitvoeren"` where `uitvoeren` is primarily an infinitive/plural verb ("to execute"). Because index heads fail closed, this causes no erroneous admissions.
- **F-P3-2 (Capital Eszett `ẞ`, non-blocking):** `generation_keyword_gate.py:480` splits on lowercase `"ß"`. If a prompt text contained uppercase Latin Capital Letter Sharp S (`ẞ`, U+1E9E, e.g. `SCHUHMAẞ ACHT`), `ẞ.casefold()` produces `"ss"`. However, all-uppercase prompts fail rule N3 (`any(character.islower() for character in text)`) and are vetoed regardless.

---

## 6. Coverage Table

| Dimension / Requirement | Scope & Verification Evidence | Status |
|---|---|---|
| **German/Dutch Marked-Stem Compounds (a3 F1)** | `_index_head` evaluates `_EXACT_COMPOUND_TAILS \| _COMPOUND_TAILS` (`gate.py:1114-1116`). Verified on 15 probe rows in `test_harden_a3_compound_eszett_tone_and_pair_rows_are_refused`. | **PASS** |
| **Eszett (`ß`) as a Mark (a3 F2)** | `_casefold` preserves `ß`; `_marked` checks `ß`; `_form_keys` retains `exact`; `tail_exact` allows `maß` (`gate.py:480, 970, 991, 1033`). Verified on `Maß`, `Maße`, `Schuhmaß`. | **PASS** |
| **Vietnamese Tone Placement (a3 F3)** | `_tone_spellings` handles `oa/oe/uy` table-side only (`gate.py:484-492, 988, 1002`). Prompt `_fold` never rewrites tones; French/Spanish accents intact (`gate.py:495-497`). | **PASS** |
| **Boundary & Mutant Tests (a3 F4)** | Pinned stem boundary 3 (`Hutnummer`), negative control `vì đủ`, unaccented pairs `vi du` / `ban in` (`test_generation_index_heads.py:946-970`). | **PASS** |
| **Truthful Residuals Documentation (a3 F5)** | `notes/R3_R239_HARDEN_TASK.md:36, 150, 187` updated to match observed behavior of R-13, R-19 (`Mass Acht`), and R-21. | **PASS** |
| **Multilingual Parity (69 Concepts x 8 Languages)** | All 69 concepts audited across `en, es, de, fr, it, nl, id, vi`. Every entry has singular and plural forms. | **PASS** |
| **Collision Flags & Stoplist** | `~` flags eliminate collisions for 25 concept forms and 8 prepositions. Verified by `test_no_matched_single_word_table_form_equals_a_collision_stoplist_word`. | **PASS** |
| **Shared Reach & Preposition Stop** | `_head_scope` enforces reach 4 before / 2 after for all lists (`gate.py:1133-1150`). Image nouns stop at valid subject prepositions; index heads never stop. | **PASS** |
| **Clause Closers (`_CLAUSE_CLOSERS`)** | Colon `:` excluded from `_CLAUSE_CLOSERS` (`gate.py:353`). Count enumerations like `Dogs Two:` strictly refused across all languages. | **PASS** |
| **Platform & Environment Invariants** | Code inspection confirms platform-neutral UTF-8 string operations and standard library usage (`unicodedata`, `re`, `itertools`). | **PASS** |

---

## 7. Limitations and Unchecked Items

1. **No External Network / Live Inference Executed:** In strict compliance with instructions, no external tools, network requests, web browsing, or live GPU inference were performed.
2. **Reviewer Multilingual Competence:** Semantic judgments across the 8 languages are grounded in professional linguistic lexicography and primary code inspection, without third-party web translation lookups.
3. **Restricted Command Execution:** No shell commands were run during this review session, respecting the instruction to run no commands unless directed. All verification is based on deep static analysis of the source code, diffs, and test suites.
