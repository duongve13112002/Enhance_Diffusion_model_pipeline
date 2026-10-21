# r3-concept-route-a-set2: frozen query set for the hypernym-guard measurement

Purpose: a new set, frozen before any call, to measure route A (low-cosine pool, then the VLM picks one concept or none) after a design change that this set is blind to. Requirements R-225, R-261; decisions 441, 440, 336, 130, 340. The builder read no guard and no prompt change.

## Files

| File | Role |
|---|---|
| `queryset-set2.csv` | 130 rows, the v1 schema (8 columns), UTF-8, LF, no BOM |
| `check_overlap.py` | stdlib-only overlap check; run `python -B -I check_overlap.py <worktree root>`; exits 1 unless the overlap count is 0 |
| `overlap-check-output.txt` | its output on the frozen CSV: `overlap_count=0` |

**sha256 of the LF bytes of `queryset-set2.csv`: `28c193969d63a25076513f33e5604f3217631b835adf8efef573b6b282eadcc1`.** The CSV loads through `scripts/retrieval_eval/dense_calibration.load_queryset` with this hash (130 rows, class counts below; CPU check, no model).

## Classes (130 rows)

| Class | n | Gate | Row rule |
|---|---|---|---|
| `pos_alias` | 14 | **core** | another name or a paraphrase whose every fact is in the concept's own description (`concept-texts-v1.csv`) |
| `pos_span` | 14 | **core** | the label inside a short phrase with a new context (stands in for `pos_exact`, which cannot be new) |
| `pos_fold` | 8 | **core** | accent-free phrase with a new modifier |
| `pos_typo` | 6 | **core** | a dropped letter or hyphen, or a wrong diacritic, in a phrase |
| `pos_xling` | 10 | reported | the other language |
| `pos_article` | 8 | reported | article or classifier plus label |
| `neg_hard_hypernym` | 30 | scored negative | general word whose specific child is in the catalogue |
| `neg_hard_sibling` | 24 | scored negative | named item of the same family, not in the catalogue |
| `neg_easy` | 8 | scored negative | unrelated scene |
| `neg_truncated` | 8 | scored negative | fragment of a store label that names no single concept (decision 434 item 3) |

Positives 60, negatives 30 + 24 + 8 + 8 = 70, total 130. English rows: 12 of 60 positives, 21 of 70 negatives (about 25% of the set).

Hypernym domains (30): ritual and belief 3, dish 3, garment 5, headwear 2, building 4, landscape and rock 4, bridge 2, animal 2, plant 1, instrument 1, vehicle 2, other object 1 (each row's `source_field` names the catalogue concept it generalises). 30 meets the minimum with no margin.

## Pre-registered pass bar for set2 (fixed here, before any call)

- **Core gate classes: {`pos_alias`, `pos_span`, `pos_fold`, `pos_typo`} = 42 rows.** Bar: recall >= 70% on these rows (at least 30 of 42), and **0 false matches on the 70 scored negatives** (any non-empty pick on a negative is a false match). `pos_xling` and `pos_article` are reported with a one-sided 95% Clopper-Pearson bound, not gated.
- This differs from the v1 gate (`pos_exact`, `pos_alias`, `pos_fold`, fixed in `concept_route.py` `GATE_CLASSES`); that file was not edited. The measuring worker makes the gate classes a pre-registered parameter.
- With 70 negatives, zero false matches bounds the false-match rate only to about 4.2% (one-sided 95%).
- Budget: 130 queries means at most 130 calls (one per query with a non-empty pool) plus repairs, so at most 20 repairs fit inside 150.

## Labels and provenance

- Every expected id and label is looked up by the build script from `evaluation-data/r3-concept-route-a/concept-texts-v1.csv` (27 concepts) by preferred label; a missing label would have failed the build. Negatives carry no id.
- All 27 concepts have at least one positive (1 to 5 each: Hầu đồng 5; Cầu Vàng, Áo tứ thân, Vịnh Hạ Long, Landmark 81, Khăn đóng, Bánh bột lọc 4; Phở bò, Quân hiệu lục quân, Hòn Trống Mái 3; Áo ngũ thân nam and nữ, xuân hè nam, dã chiến nữ, Fritillaria imperialis 2; the other 10 concepts 1).
- The six gendered concepts are named with their gender in every positive; there is no `amb_sibling` row.
- Aliases and paraphrases of Vietnamese concepts use only facts in the concept's own description. The 11 English concepts have no description, so their positives only reuse the label, a Vietnamese frame around it, or a typo of it.
- The hypernym label of an English row (for example "hunting dog" for the Basenji, "astronomical instrument" for the armillary sphere) rests on general knowledge, not on store text; the Vietnamese rows were each re-read against the concept description.
- `nghi lễ` and every fold or variant of it are absent.

## Overlap rule

Key = NFC, casefold, accent fold (`đ` -> `d`), punctuation removed, whitespace collapsed. A set2 query overlaps if its key equals the key of a v1 `query` or `normalized_query` (172 rows), a context query (18), a window prompt (13, whole prompt), a concept preferred label (27) or another set2 query. Result: **0** overlaps on the frozen file. Substring containment (for example a phrase that contains a v1 query) is allowed and not counted.

## Rows dropped or changed before the freeze

| Draft row | Class | Why |
|---|---|---|
| `phở nước truyền thống` | `pos_alias` of Phở bò | collides with decision 434 item 3 (a bare `phở` matches nothing) |
| `khăn xếp` | `pos_alias` of Khăn đóng | the store text does not give it as another name |
| bộ xanh ô liu mùa nóng dành cho nữ quân nhân | `pos_alias` of xuân hè nữ | too close to context row ctx-08 |
| `quần áo rằn ri` | hypernym | names both dã chiến concepts (nam and nữ); no single label |
| `buổi lễ ở đền` | hypernym | the Hầu đồng text says it takes place in a temple, so not settled as a general word |
| `Hòn Phụ Tử` | sibling | identity of the place not settled from store text |
| `phở cuốn` | sibling | the Phở bò text groups phở kinds; not settled |
| `lễ hội mùa xuân` | hypernym of Hầu đồng | the season is not in the store text |
| `món ăn sáng` | hypernym of Phở bò | breakfast is not in the store text |
| `đồ ăn đường phố` | hypernym of Phở bò, Bánh bột lọc | street food is not in the store text |
| `trang phục lễ hội` | hypernym of Áo ngũ thân | festival wear is not in the store text |
| `mũ truyền thống` | hypernym of Khăn đóng | a khăn is not a mũ |
| `hòn đảo nhỏ` | hypernym of Hòn Trống Mái | the text describes two limestone blocks, not an island |
| `cầu bắc qua sông` | hypernym of Cầu Vàng | the text gives no river |
| `trang phục lục quan xuân hè nam`, `trang phục lục quân dả chiến cho nữ` | `pos_typo` | the overlap check found them to be accent folds of v1 rows cc020 and cc024; replaced by letter-drop typos `trang phục lục qân xuân hè nam` and `trang phục lục quân dã chiế cho nữ` |

The seven dropped hypernyms cut that class from the 36 proposed to 30; `headwear` was added as a clearly general English word for Khăn đóng.

## Caveats

- Small n. No row was run through route A before the freeze. Drafts that could not be settled from the store text were dropped, not guessed (table above).
- A truncated fragment such as `khăn` is also a general word; its class follows its form (a fragment of a store label), per decision 434 item 3. Four of the eight (`khăn`, `hầu`, `landmark`, `bánh bột`) are the ones a user is most likely to question.
- The set tests the route in isolation (no `name_key` gate), as v1 did.
