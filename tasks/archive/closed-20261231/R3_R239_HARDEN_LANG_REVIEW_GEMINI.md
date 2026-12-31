> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Multilingual Review of R3-R239-HARDEN Veto Vocabulary

Reviewer: Gemini (Effort High)  
Date: 2026-10-10  
Workspace: `image_correction` (R3-R239-HARDEN branch `r3-r239-harden-20261010`)  
Target Files Inspected:
- [notes/R3_R239_HARDEN_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/notes/R3_R239_HARDEN_TASK.md)
- [src/image_correction/generation_index_heads.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/src/image_correction/generation_index_heads.py)
- [src/image_correction/generation_keyword_gate.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/src/image_correction/generation_keyword_gate.py)
- [tests/unit/test_generation_index_heads.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/tests/unit/test_generation_index_heads.py)

---

## 1. Executive Summary & Most Critical Findings

The R3-R239-HARDEN change introduced `generation_index_heads.py`, defining 69 index concepts across 8 languages (~1,048 forms) and `SUBJECT_PREPOSITIONS` across 8 languages. The gate in `generation_keyword_gate.py` derives three global structures:
1. `_INDEX_HEADS`: a single shared `frozenset[str]` of lowercase ASCII skeletons across **all** languages (augmented by English `-s`, `-es`, `-ies` suffix stripping in `_index_head`).
2. `_EXACT_INDEX_HEADS`: exact marked Vietnamese single words (`_marked(words[0])`).
3. `_INDEX_HEAD_PAIRS`: adjacent two-word skeleton pairs across all languages.
4. `_PREPOSITIONS`: a single shared `frozenset[str]` of ASCII skeletons of subject prepositions across all languages.

Because `_INDEX_HEADS` and `_PREPOSITIONS` are **global and language-agnostic**, any single-word entry in any language whose ASCII skeleton matches an English word, a proper name, or a high-frequency grammatical particle in another language creates an immediate **system-wide over-block defect**. Furthermore, under rule N2 of `number_in_name_position`, a number's preceding name head must be a `_plain_word`, meaning that if the name head matches `_index_head` or `_subject_preposition`, legitimate named entities (e.g., *King Thomas VIII*, *Saint Thomas Two*, *Rock Band Two*, *Champion Otto*) are unconditionally refused.

### Top Critical Defects & Over-Block Risks

1. **Catastrophic Cross-Language Skeleton Collisions in `_INDEX_HEADS`**:
   - **`so`** (from Vietnamese `số` in concept `number`): The author added unmarked `so` to `_INDEX_HEADS`. In English, `so` is one of the highest-frequency adverbs/conjunctions ("so big", "so two...", "so happy"). Any English prompt where `so` appears within reach (4 words before a number) has its number vetoed as an index head.
   - **`tomas`** (from Spanish `toma | tomas` in concept `take`): `Tomás` / `Tomas` is a widely used Spanish and international first name. In `_INDEX_HEADS`, `tomas` (and `toma`) is registered as an index head. In prompts like *"Tomás VIII"* or *"Tomas Two"*, rule N2 fails (`_index_head("Tomas")` is True), causing legitimate named entities to be blocked.
   - **`band`** (from German `band | bände` in concept `volume`): In English and German, "Band" denotes a musical band ("Rock Band Two", "Jazz Band Three") or ribbon/strap. Because `band` is in `_INDEX_HEADS`, prompts containing musical bands before a number are vetoed.
   - **`still`** (from Dutch and English `still | stills` in concept `still`): In English, `still` is an ubiquitous adverb/adjective ("standing still Two dogs played", "still Two cats"). It unconditionally vetoes adjacent numbers.
   - **`lot`** (from French `lot | lots` in concept `batch`): In English, `lot` occurs in "a lot of Two dogs", "parking lot Two".
   - **`fall`** (from German `fall | fälle` in concept `case`): In English, `fall` is autumn or drop ("in the fall Two leaves dropped").
   - **`charge`** (from German `charge | chargen` in concept `batch`): In English, `charge` is an everyday noun/verb ("in charge of Two...", "electric charge Two").
   - **`rang`** (from German `rang | ränge` in concept `tier`): In English, `rang` is the past tense of `ring` ("he rang Two bells").

2. **Severe Target-Language Semantic & Grammatical Collisions**:
   - **French `ensemble`** (concept `set`): In French, `ensemble` is universally used as the adverb meaning **"together"** (*"Deux chiens jouent ensemble"*). Placing `ensemble` in `_INDEX_HEADS` vetoes numbers in standard French sentences describing multiple subjects acting together.
   - **Italian `insieme`** (concept `set`): In Italian, `insieme` is the universal adverb meaning **"together"** (*"Due gatti giocano insieme"*). It suffers the exact same fatal over-block as French `ensemble`.
   - **Italian `voce`** (concept `entry`): In Italian, `voce` means dictionary entry, but its universal primary meaning is **"voice"** (*"Voce Due"* in choir/vocal scoring, *"a due voci"*).
   - **Italian `campione`** (concept `sample`): In Italian, `campione` means sample, but its most prominent meaning is **"champion"** (*"Campione del mondo"*, *"Campione Due"* for sports champions or horses).
   - **Dutch `bedrijf`** (concept `act`): In Dutch, `bedrijf` is an act in theater, but in 99% of contemporary usage it means **"company / enterprise / business"** (*"Bedrijf Twee"*).
   - **Dutch `slot`** (concept `slot`): In Dutch, `het slot` means **"castle"** (*Slot Zeist*, *Slot Twee*) or **"lock"**.
   - **German `reiter`** (concept `tab`): In German, `Reiter` is a UI tab, but its primary meaning is **"rider / horseman"** (*"Reiter Zwei"*).
   - **Vietnamese `canh`** (concept `scene`): Unmarked `canh` was added for `cảnh`. In Vietnamese, `canh` is an everyday culinary noun meaning **"soup"** (*"bát canh Hai con tôm"*) or night watch (*"canh hai"*).
   - **Vietnamese `mau`** (concepts `template`, `sample`): Unmarked `mau` was added for `mẫu`. In Vietnamese, `mau` means **"fast"**, and without marks it represents **"màu"** (color - ubiquitous in image prompts!) and **"máu"** (blood).
   - **Vietnamese `pha`** (concept `phase`): In Vietnamese, `pha` is an extremely common verb meaning **"to mix / brew / blend"** (*"pha Hai cốc trà"*, *"pha Hai màu"*).
   - **Indonesian `seksi`** (concept `section`): In Indonesian, `seksi` is the common loanword for **"sexy"** (*"gadis seksi Dua"*).

3. **Defective Translations & Lexical Errors**:
   - **Vietnamese `kích`** (concept `size`): In Vietnamese, `kích` alone is **never** a noun meaning size. It is a verb (*"to stimulate / trigger / jack up"*). The correct standalone word is `cỡ`, or the compound `kích cỡ`. Test `test_harden_f2_f3_the_reviewed_index_and_size_forms_are_vetoed` used an artificial phrase *"Giày kích Tám"* to force a pass.
   - **Vietnamese `phiên`** (concept `plate`): `phiên` in Vietnamese means a "session" (court/meeting) or "shift" (*phiên tòa*, *phiên họp*). It does not mean an illustration plate. An illustration plate in Vietnamese is `bản in`, `tranh in`, or `bản khắc`.
   - **Indonesian `uji`** (concept `trial`): `uji` in Indonesian is a bound root / verb prefix (*menguji*). As a standalone noun for a trial or test, Indonesian requires `uji coba` or `ujian`.
   - **French `indices` as plural of `index`** (concept `index`): In French, the plural of `index` is `index` (invariable: *un index, des index*). `indices` is the plural of `indice` (clue/hint).
   - **French `cadrage`** (concept `shot`): Misses `plan | plans`, the universal French cinematic term for a shot (*Plan 1*, *Plan 2*, *gros plan*).

4. **Missing Articulated Prepositions in `SUBJECT_PREPOSITIONS`**:
   - **German**: Misses `vom` (*von + dem*). A prompt like *"Foto vom Henry VIII"* fails the preposition stop because `vom` is missing, causing the reference noun `Foto` to reach `Henry VIII` and veto it.
   - **Italian**: Misses `dello` (*di + lo*, e.g., *"ritratto dello scultore Due"*) and plurals `dei`, `degli`, `delle`.
   - **Spanish**: Misses `del` (*de + el*, e.g., *"foto del rey Enrique VIII"*). It only works currently by accidental collision with Italian `del`.
   - **Vietnamese**: Includes `cho` (*"for / give to"*), which does not introduce depicted image subjects (*"ảnh cho Hai"* means a picture given to Hai, not of Hai), and needlessly blocks the Korean surname "Cho".

---

## 2. Comprehensive Review Table

*Legend for Problem Class*:
- `wrong`: Incorrect translation or inappropriate semantic meaning for this concept.
- `misspelled`: Typographical, orthographic, or diacritical error.
- `missing`: Missing standard singular/plural form or mandatory preposition contraction.
- `over-block risk`: Word collides with an ordinary high-frequency word, adverb, or proper name, causing unwarranted vetoes.

| Language | Concept | Form | Problem Class | Suggested Correction | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **vi** | `size` | `kích` | `wrong` | Replace with `cỡ, kích cỡ \| =` (`kích` is a verb meaning trigger/stimulate, never size). | High |
| **vi** | `plate` | `phiên` | `wrong` | Replace with `bản in, bản khắc \| =` (`phiên` means session or work shift). | High |
| **vi** | `number` | `so` | `over-block risk` | Remove unaccented `so`; keep only marked `số` in `_EXACT_INDEX_HEADS` (collides with English adverb `so`). | High |
| **vi** | `scene` | `canh` | `over-block risk` | Remove unaccented `canh`; keep only marked `cảnh` (collides with Vietnamese `canh` = soup / night watch / surname). | High |
| **vi** | `item` | `muc` | `over-block risk` | Remove unaccented `muc`; keep only marked `mục` (collides with Vietnamese `mực` = squid / ink). | High |
| **vi** | `template` | `mau` | `over-block risk` | Remove unaccented `mau`; keep only marked `mẫu` (collides with Vietnamese `mau` = fast, `màu` = color, `máu` = blood). | High |
| **vi** | `sample` | `mau` | `over-block risk` | Remove unaccented `mau`; keep only marked `mẫu vật, mẫu`. | High |
| **vi** | `phase` | `pha` | `over-block risk` | Use two-word `giai đoạn pha` or remove bare `pha` (collides with high-frequency Vietnamese verb `pha` = mix / brew / blend). | High |
| **vi** | `option` | `phương án` | `missing` | Add `tùy chọn \| =` (standard Vietnamese software/UI terminology for option). | High |
| **vi** | `preposition` | `cho` | `wrong` / `over-block risk` | Remove `cho` from `SUBJECT_PREPOSITIONS` (means "give to/for", not "depicting of"; blocks Korean surname "Cho"). | High |
| **es** | `take` | `tomas` | `over-block risk` | Use `toma \| tomas` only with explicit context or match `toma` singular only, avoiding collision with given name `Tomás` / `Tomas`. | High |
| **es** | `volume` | `tomo` | `over-block risk` | Note: `tomo` collides with 1st person verb *"yo tomo"* (I take) and Japanese name `Tomo`. | Medium |
| **es** | `sample` | `muestra` | `over-block risk` | Note: `muestra` collides with 3rd person verb *"él muestra"* (he shows). | Medium |
| **es** | `preposition` | `del` | `missing` | Add `del` to Spanish `SUBJECT_PREPOSITIONS` (contracted *de + el*, e.g., *"foto del rey"*). Currently relies on Italian entry. | High |
| **de** | `volume` | `band` | `over-block risk` | Isolate German `Band` from global skeleton or match titlecase in German only (collides with English "Band Two" = music band / ribbon). | High |
| **de** | `tab` | `reiter` | `over-block risk` | Remove `reiter` or require pair (collides with primary German meaning `Reiter` = rider / horseman, blocking *"Reiter Zwei"*). | High |
| **de** | `turn` | `zug` | `over-block risk` | Note: collides with German `Zug` = train (*"Zug Zwei"* = Train Two). | Medium |
| **de** | `tier` | `rang` | `over-block risk` | Remove `rang` from bare skeleton (collides with English past tense *"he rang Two bells"*). | High |
| **de** | `batch` | `charge` | `over-block risk` | Remove bare `charge` (collides with English *"in charge of Two"*, *"electric charge Two"*). | High |
| **de** | `case` | `fall` | `over-block risk` | Remove bare `fall` (collides with English autumn / drop: *"in the fall Two"*). | High |
| **de** | `episode` | `folge` | `over-block risk` | Note: collides with German imperative / 1st person verb *"folge"* (*"Folge zwei Katzen"* = follow two cats). | Medium |
| **de** | `index` | `index` | `missing` | Add `indexe` to plural list (`indizes, indices, indexe` per Duden). | High |
| **de** | `preposition` | `vom` | `missing` | Add `vom` (*von + dem*) to German `SUBJECT_PREPOSITIONS` (fixes *"Foto vom Henry VIII"*). | High |
| **fr** | `set` | `ensemble` | `over-block risk` | Remove `ensemble` or use `jeu, lot, coffret \| jeux, lots, coffrets` (collides with ubiquitous French adverb `ensemble` = together). | High |
| **fr** | `index` | `indices` | `wrong` / `missing` | Change entry to `indice, index \| indices, index` (in French, plural of `index` is `index`, while `indices` is plural of `indice`). | High |
| **fr** | `shot` | `cadrage` | `missing` | Add `plan \| plans` to entry: `plan, cadrage \| plans, cadrages` (in French cinema, shot is universally `plan`). | High |
| **fr** | `row` | `rangée` | `missing` | Add `rang \| rangs` (`rang 1, rang 2` is standard French for row). | High |
| **fr** | `batch` | `lot` | `over-block risk` | Note: skeleton `lot` collides with English *"a lot of Two dogs"*, *"parking lot Two"*. | High |
| **fr** | `turn` | `tour` | `over-block risk` | Note: `tour` collides with French `la tour` = tower (*"Tour Deux"* = Tower Two). | Medium |
| **fr** | `stage` | `stade` | `over-block risk` | Note: `stade` collides with French `stade` = sports stadium (*"Stade Deux"* = Stadium Two). | Medium |
| **it** | `set` | `insieme` | `over-block risk` | Remove `insieme` or use `set, serie` (collides with universal Italian adverb `insieme` = together: *"giocano insieme Due cani"*). | High |
| **it** | `entry` | `voce` | `over-block risk` | Remove bare `voce` or qualify it (collides with Italian primary meaning `voce` = voice: *"Voce Due"* in music). | High |
| **it** | `sample` | `campione` | `over-block risk` | Remove bare `campione` (collides with Italian `campione` = champion: *"Campione Due"* in sports/competitions). | High |
| **it** | `preposition` | `dello` | `missing` | Add `dello` (*di + lo*) and plurals `dei, degli, delle` to Italian `SUBJECT_PREPOSITIONS`. | High |
| **nl** | `act` | `bedrijf` | `over-block risk` | Qualify `bedrijf` or warn (in contemporary Dutch, 99% of occurrences mean company / business / enterprise: *"Bedrijf Twee"*). | High |
| **nl** | `slot` | `slot` | `over-block risk` | Remove `slot` or use `sleuf` only (in Dutch, `het slot` means castle: *"Slot Twee"* or lock/conclusion). | High |
| **nl** | `tier` | `laag` | `over-block risk` | Note: `laag` is the common Dutch adjective meaning "low". | Medium |
| **nl** | `choice` | `keuze` | `missing` | Add plural `keuzen` (`keuzes, keuzen` are co-standard in Dutch). | High |
| **nl** | `take` | `opname` | `missing` | Add plural `opnamen` (`opnames, opnamen` are co-standard in Dutch). | High |
| **nl** | `round` | `ronde` | `missing` | Add plural `ronden` (`rondes, ronden` are co-standard in Dutch). | High |
| **nl** | `stage` | `etappe` | `missing` | Add plural `etappen` (`etappes, etappen` are co-standard in Dutch). | High |
| **nl** | `phase` | `fase` | `missing` | Add plural `fasen` (`fases, fasen` are co-standard in Dutch). | High |
| **nl** | `sample` | `steekproef` | `missing` | Add `monster \| monsters` (in Dutch, a physical/product sample is a `monster`, while `steekproef` is a statistical sample). | High |
| **nl** | `still` | `still` | `over-block risk` | Note: skeleton `still` collides with English adverb/adjective `still` (*"still Two"*). | High |
| **id** | `trial` | `uji` | `wrong` / `missing` | Change to `uji coba, ujian \| =` (`uji` is a bound root / verb prefix, not a standalone noun in Indonesian). | High |
| **id** | `section` | `seksi` | `over-block risk` | Replace with `bagian, seksi \| =` or warn (in popular Indonesian, `seksi` is the loanword for "sexy": *"gadis seksi Dua"*). | High |
| **id** | `series` | `seri` | `over-block risk` | Note: `seri` also means tie/draw in games, and royal title honorific (*Seri Paduka*). | Low |

---

## 3. Systematic Linguistic Analysis by Language

### 3.1. Vietnamese (`vi`)
1. **Unmarked Skeletons Inadvertently Added to Global `_INDEX_HEADS`**:
   The module header in [generation_index_heads.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/src/image_correction/generation_index_heads.py#L13-L15) states:
   > *"A single Vietnamese form with marks matches exactly ("lần" is a head, "Lan" a name); write the unmarked spelling as an extra form where the skeleton is safe to match too ("so" for "số")."*

   In practice, adding unmarked forms was **not** safe because `_INDEX_HEADS` is shared across all languages:
   - `so` (for `số`): Matches the English word **"so"**, one of the top 50 most common words in English.
   - `canh` (for `cảnh`): In Vietnamese, **canh** is the standard noun for soup (*"bát canh"*, *"nấu canh chua"*) and night watch (*"canh ba"*). A prompt describing two bowls of soup (*"bát canh Hai..."*) is treated as an index head.
   - `muc` (for `mục`): In Vietnamese, **mực** is squid (*"con mực"*) or writing ink (*"bút mực"*). Unaccented prompts describing squid (*"con muc Hai..."*) are blocked.
   - `mau` (for `mẫu`): In Vietnamese, **mau** is an adjective meaning fast/quick (*"mau lên"*), while unaccented **mau** represents **màu** (color - essential to image generation prompts: *"màu xanh", "màu đỏ"*) and **máu** (blood).
   - `pha` (for `pha`): Unmarked `pha` is a frequent verb meaning to mix, brew, or blend (*"pha trà"*, *"pha màu"*).
   - **Recommendation**: Restrict Vietnamese single words strictly to `_EXACT_INDEX_HEADS` (marked NFC forms). Never inject unmarked Vietnamese single words into global `_INDEX_HEADS`.

2. **Severe Lexical / Translation Errors**:
   - `kích` (under concept `size`): In Vietnamese, `kích` is an active verb meaning to trigger, stimulate, jack up (*kích thích, kích hoạt, kích cá, kích nổ*). It is **never** a standalone noun meaning size. The author fabricated *"Giày kích Tám"* in [test_generation_index_heads.py line 171](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/tests/unit/test_generation_index_heads.py#L171). The proper word is `cỡ` (already listed) or the compound `kích cỡ`.
   - `phiên` (under concept `plate`): `phiên` means session or round (*phiên tòa, phiên họp, phiên chợ*). An illustration plate is `bản in` or `bản khắc`.

3. **Preposition Stop Inadequacy**:
   - `SUBJECT_PREPOSITIONS["vi"]` includes `cho`. In Vietnamese, `cho` means "for" or "to give" (recipient: *"vẽ cho Hai"* = draw for Hai). It does not introduce depicted image subjects (*"ảnh của Hai"* = picture of Hai; *"ảnh về Hai"* = picture about Hai). Moreover, unmarked `cho` enters global `_PREPOSITIONS`, which prevents the Korean surname "Cho" from acting as a valid name head in English or foreign prompts.

### 3.2. Spanish (`es`)
1. **The `tomas` Proper Name Defect**:
   - In concept `take`, `toma | tomas` injects skeleton `tomas` into `_INDEX_HEADS`.
   - `Tomás` / `Tomas` is a very common given name across the Spanish-speaking and Western world.
   - Under [generation_keyword_gate.py lines 993-1006](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/r239h-lang-g/src/image_correction/generation_keyword_gate.py#L993-L1006), `_plain_word` rejects any token matching `_index_head`. Therefore, in *"King Tomás VIII"* or *"Tomas Two"*, the head `Tomas` is classified as an index head, causing the name waiver to fail.

2. **Verb Collisions**:
   - `tomo` (concept `volume`): 1st person present of *tomar* (*"tomo dos fotos"*).
   - `muestra` (concept `sample`): 3rd person present of *mostrar* (*"muestra dos fotos"*).

3. **Missing Contraction**:
   - `del` (*de + el*) is omitted from `SUBJECT_PREPOSITIONS["es"]`. It currently only functions because Italian coincidentally defined `del`.

### 3.3. German (`de`)
1. **Cross-Language Collisions into English**:
   - `band` (concept `volume`): German *der Band* (volume) injects skeleton `band`, blocking English musical bands (*"Rock Band Two"*).
   - `rang` (concept `tier`): German *der Rang* (tier/rank) injects skeleton `rang`, blocking English past tense *"he rang Two bells"*.
   - `charge` (concept `batch`): German *die Charge* (batch/consignment) injects skeleton `charge`, blocking English *"in charge Two hours ago"*.
   - `fall` (concept `case`): German *der Fall* (case) injects skeleton `fall`, blocking English autumn/drop (*"in the fall Two"*).

2. **Target Language Collisions**:
   - `reiter` (concept `tab`): In German, *Reiter* is predominantly a rider or horseman. Prompts like *"Reiter Zwei"* (Horseman Two) are blocked as index heads.
   - `zug` (concept `turn`): In German, *Zug* predominantly denotes a railway train (*"Zug Zwei"* = Train Two).
   - `folge` (concept `episode`): Verb imperative/present of *folgen* (*"Folge zwei Katzen"* = follow two cats).

3. **Missing Forms**:
   - Concept `index`: Missing standard plural `indexe` (Duden explicitly authorizes both *Indizes* and *Indexe*).
   - `SUBJECT_PREPOSITIONS["de"]`: Missing `vom` (*von + dem*). Phrases like *"Foto vom Henry VIII"* fail the preposition stop and refuse *Henry VIII*.

### 3.4. French (`fr`)
1. **Catastrophic Collision: `ensemble`**:
   - In concept `set`, French lists `ensemble | ensembles`.
   - In French, `ensemble` is the universal everyday adverb meaning **"together"** (*"Deux enfants jouent ensemble"*, *"Ils marchent ensemble"*).
   - Because `ensemble` is in `_INDEX_HEADS`, any number following or preceding `ensemble` within 4 words is vetoed as an index head!

2. **Orthographic / Plural Error: `indices`**:
   - For concept `index`, the entry `indice, index | indices` incorrectly implies `indices` is the plural of `index`.
   - In French grammar, nouns ending in *-x* are invariable in the plural (*un index, des index*). `indices` is strictly the plural of `indice`.

3. **Missing Essential Terminology**:
   - Concept `shot`: French cinema universally refers to camera shots as `plan | plans` (*Plan 1, Plan 2, plan large*). Listing only `cadrage` (framing) misses the primary head.
   - Concept `row`: French seating and line numbering uses `rang | rangs` (*rang 1, rang 2*).

### 3.5. Italian (`it`)
1. **Catastrophic Collision: `insieme`**:
   - In concept `set`, Italian lists `insieme, set | insiemi, set`.
   - In Italian, `insieme` is the universal adverb meaning **"together"** (*"Due gatti giocano insieme"*).
   - It produces the identical fatal over-block defect as French `ensemble`.

2. **Severe Proper / Semantic Collisions**:
   - `voce` (concept `entry`): Universal word for **"voice"** (*"Voce Due"* in musical parts or choir arrangements).
   - `campione` (concept `sample`): Universal word for **"champion"** (*"Campione Due"*, *"Campione d'Italia"*).

3. **Missing Articulated Prepositions**:
   - `SUBJECT_PREPOSITIONS["it"]` lists `di, del, della, su, con`.
   - Missing masculine singular `dello` (*di + lo*, mandatory before *s+consonant, z, gn, ps*, e.g., *"foto dello scultore Due"*).
   - Missing plurals `dei`, `degli`, `delle` (*"foto dei due cani"*).

### 3.6. Dutch (`nl`)
1. **Severe Semantic Collisions**:
   - `bedrijf` (concept `act`): In modern Dutch, `bedrijf` universally denotes a company, enterprise, or business (*"Bedrijf Twee"* = Company Two).
   - `slot` (concept `slot`): In Dutch, `het slot` denotes a castle (*Slot Zeist, Slot Twee*) or a door lock.
   - `laag` (concept `tier`): Universal adjective meaning "low".

2. **Systematic Omission of Standard `-en` Plural Endings**:
   In Dutch grammar, many nouns have co-equal standard plural suffixes in `-s` and `-en`. The author listed only `-s`:
   - `keuze`: lists `keuzes`, misses `keuzen`.
   - `opname`: lists `opnames`, misses `opnamen`.
   - `ronde`: lists `rondes`, misses `ronden`.
   - `etappe`: lists `etappes`, misses `etappen`.
   - `fase`: lists `fases`, misses `fasen`.

3. **Lexical Precision for `sample`**:
   - Concept `sample` lists `steekproef | steekproeven`. In Dutch, a `steekproef` is strictly a statistical random check. A physical or material sample is a `monster | monsters` or `staal | stalen`.

### 3.7. Indonesian (`id`)
1. **Incomplete Word / Bound Root Error**:
   - Concept `trial` lists `uji | =`.
   - In Indonesian grammar, `uji` is a bound root / verbal stem (*menguji*). As an independent noun for a trial or test, Indonesian requires `uji coba` (trial/pilot) or `ujian` (examination/test).

2. **Slang / Over-Block Collision**:
   - Concept `section` lists `seksi | =`.
   - In Indonesian, `seksi` is the universal colloquial loanword for **"sexy"** (*"cewek seksi Dua"*). Standard administrative Indonesian uses `bagian`.

---

## 4. Missing Common Index & Measure Heads Inventory

A user prompting an image generation or editing pipeline frequently writes index, measure, or sequential heads before numbers that are currently missing from `INDEX_CONCEPTS`.

| Concept | English | Spanish | German | French | Italian | Dutch | Indonesian | Vietnamese |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **lesson** | lesson, lessons | lección, lecciones | lektion, lektionen | leçon, leçons | lezione, lezioni | les, lessen | pelajaran, bab | bài, bài học |
| **class** | class, classes | clase, clases | klasse, klassen | classe, classes | classe, classi | klasse, klassen | kelas | lớp, lớp học |
| **rank** | rank, ranks | rango, rangos | rang, ränge | rang, rangs | rango, ranghi | rang, rangen | peringkat | hạng, thứ hạng |
| **grade** | grade, grades | grado, grados | grad, grade | grade, grades | grado, gradi | graad, graden | tingkat, jenjang | cấp, khối |
| **track** | track, tracks | pista, pistas | track, titel | piste, pistes | traccia, tracce | track, nummer | trek, lagu | bài, bản nhạc |
| **disk / disc** | disc, discs | disco, discos | disc, platte | disque, disques | disco, dischi | schijf, plaat | cakram | đĩa |
| **room** | room, rooms | habitación, cuarto | zimmer, raum | chambre, salle | stanza, camera | kamer, kamers | kamar, ruang | phòng |
| **speed** | speed, speeds | velocidad, marchas | geschwindigkeit | vitesse, vitesses | velocità | snelheid | kecepatan | tốc độ |
| **angle** | angle, angles | ángulo, ángulos | winkel | angle, angles | angolo, angoli | hoek, hoeken | sudut | góc, góc quay |
| **height** | height, heights | altura, alturas | höhe, höhen | hauteur, hauteurs | altezza, altezze | hoogte, hoogtes | tinggi, ketinggian | chiều cao |
| **weight** | weight, weights | peso, pesos | gewicht, gewichte | poids | peso, pesi | gewicht, gewichten | berat, bobot | cân nặng, trọng lượng |
| **width** | width, widths | ancho, anchura | breite, breiten | largeur, largeurs | larghezza | breedte, breedtes | lebar | chiều rộng |

---

## 5. Architectural Recommendations for the Keyword Gate

1. **Decouple Global Skeletons by Language**:
   Do not collapse non-English words into a single shared ASCII skeleton set `_INDEX_HEADS`. If a word belongs to German, French, or Italian, matching it against English prompts without language context creates unavoidable false-positive vetoes on common English words (`so`, `band`, `fall`, `charge`, `rang`, `lot`, `still`).
2. **Eliminate Unmarked Vietnamese Skeletons in `_INDEX_HEADS`**:
   Vietnamese single-word heads should strictly be preserved in `_EXACT_INDEX_HEADS`. Unmarked syllables (`so`, `canh`, `muc`, `mau`, `pha`) collide heavily with ordinary Vietnamese words and English vocabulary.
3. **Handle Name Exceptions in Rule N2**:
   Recognize common proper first names (`Tomás`, `Tomas`, `Otto`, `Leo`, `Mark`, `Guy`) so that legitimate historical and personal names are not vetoed when a homograph exists in the index table.
4. **Fix Articulated Prepositions**:
   Update `SUBJECT_PREPOSITIONS` to include standard contractions (`vom` for German, `dello`/`dei`/`degli`/`delle` for Italian, `del` for Spanish) and remove `cho` from Vietnamese.

---

## 6. Limitations & Unchecked Items

1. **No Network / External Web Search**:
   In strict adherence to instructions, this review was conducted without external web search tools or online dictionaries. Lexical judgments reflect standard linguistic competence (native and professional multilingual lexicographical standards).
2. **Subprocess & Test Execution**:
   No commands or tests were executed during this review session, conforming to the instruction to run no commands. The analysis was conducted through comprehensive source code inspection of `generation_index_heads.py`, `generation_keyword_gate.py`, and `test_generation_index_heads.py`.
