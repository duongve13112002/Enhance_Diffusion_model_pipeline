> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ROUTE-A-SET2: a new frozen query set for the hypernym-guard measurement (R-225, R-261; decisions 441, 440, 336, 130, 340)

Trivial: no. Role: implementer (Sonnet 5.5, effort as set by the launcher). Data-only task: builds the set and nothing else. Touches only `evaluation-data/r3-concept-route-a-set2/` and this file. No Claude call, no GPU, no model, no network. Blind to the guard: I read no guard or prompt change and propose none.

## Current status

Built and frozen after PM approval of Step 0 (answers Q1-Q5 below). Nothing committed; no Claude call, no GPU, no process left.

## PM answers applied

Q1 every one of the 27 concepts has a positive. Q2 `pos_span` replaces `pos_exact`; set2 core gate = {alias, span, fold, typo} (42 rows), recall >= 70%, pre-registered in the README; `concept_route.py` not edited. Q3 `neg_easy` cut to 8. Q4, Q5 as proposed. Unresolvable rows dropped and recorded in the README.

## Steps

1. Drafted 136 rows; re-read each hypernym and sibling against `concept-texts-v1.csv`; dropped 7 hypernyms the store text does not support and added `headwear`; the build script looked up every id by label (27 of 27 covered).
2. The first overlap run found 2 diacritic-only typos that were accent folds of v1 rows (cc020, cc024); replaced them with letter-drop typos; rebuilt; overlap_count 0; the CSV loads through `dense_calibration.load_queryset` (CPU). README, overlap script and its output written to `evaluation-data/r3-concept-route-a-set2/`.

## Result

`queryset-set2.csv`: **130 rows** (not the 136 of the PM answer: 6 fewer hypernyms after the dropped rows, see README). Classes: `pos_alias` 14, `pos_span` 14, `pos_fold` 8, `pos_typo` 6, `pos_xling` 10, `pos_article` 8; `neg_hard_hypernym` 30, `neg_hard_sibling` 24, `neg_easy` 8, `neg_truncated` 8. Positives 60, negatives 70. Overlap count 0 (v1 172, context 18, window 13, labels 27). sha256 of the LF bytes `28c193969d63a25076513f33e5604f3217631b835adf8efef573b6b282eadcc1`. Budget: 130 queries leave 20 spare calls inside 150. Hypernym minimum of 30 met with no margin; truncated negatives to be glanced at by the user (README caveats).

## Step 0

### Research evidence (all file checks, read-only)

| Question | Answer | Source |
|---|---|---|
| What is the catalogue? | **27 concepts**: 16 Vietnamese (long description) and 11 English alias-only (`concept-e2e-*`). The snapshot holds 70 asset records of these 27; the concept-catalogue sqlite has `record_manifest` = 27 rows. | `evaluation-data/r3-concept-route-a/concept-texts-v1.csv` (derived from `snapshot-b42c398ded1030b143dcab8e`); `data/knowledge/concept-catalogue/*.sqlite` |
| v1 columns | `query_id,query,normalized_query,language,class,expected_concept_id,expected_label,source_field`; `amb_sibling` rows hold two ids joined by `\|`; negatives carry empty id and label. `normalized_query` must equal `normalize_ingress_text(field="keyword")` (the loader refuses otherwise). | `evaluation-data/r3-cosine-calib/queryset-v1.csv`; `tasks/R3_COSINE_CALIB_TASK.md` |
| v1 classes (n) | `pos_exact` 27, `pos_fold` 15, `pos_alias` 21, `amb_sibling` 3, `pos_xling` 4, `pos_typo` 5, `pos_span` 7, `pos_article` 4; `neg_hard_sibling` 40, `neg_hard_hypernym` 24, `neg_easy` 20, `neg_truncated` 2. | same |
| Where expected ids come from | `concept-texts-v1.csv` (27 ids and preferred labels) is the single id source. v1 `pos_exact`/`pos_fold` rows are the label itself or its accent-fold; `pos_alias` rows of the English concepts are the store's own `labels[query-2..3]`. | queryset-v1 `source_field`; ROUTE_A task, research row "What the snapshot holds" |
| Context set | 18 rows `ctx_pos/ctx_none/ctx_open`, column `expected_concept_ids` (`\|` joined, empty = none); window set = 13 full prompts, no labels (report-only). | `context-queries-v1.csv`, `window-prompts-v1.csv` |
| Harness gate | `GATE_CLASSES = ("pos_exact","pos_alias","pos_fold")` is fixed in source; the query set is read by `dense_calibration.load_queryset` (same 8 columns). A set without `pos_exact` is a valid file but its gate would hold only alias + fold rows. | `scripts/retrieval_eval/concept_route.py:26,40,216`; `concept_route_cli.py:405` |
| Pass bar | 0 false matches on the negatives (any non-empty pick) and core recall >= 70%. | `preregistration-haiku-v1.json` `pass_bar` |

### 1. Unknowns and failure modes

1. **The catalogue has only 27 concepts**, so "at least 30 distinct concepts" cannot hold (Q1).
2. **Exact and fold rows cannot be new.** The 27 exact labels and their accent-folds are already v1 rows, so the no-overlap rule forbids `pos_exact`; a fold row must be a fold of a new phrase (Q2).
3. **Label noise on hypernyms.** A "general word" can be a near-synonym or can name a concept (for example "lên đồng" would be a synonym of Hầu đồng, a positive). Every negative is checked against the concept's own description in `concept-texts-v1.csv`; a row I cannot settle from the store's text is dropped, not guessed.
4. **No outside facts.** Aliases and paraphrases use only the store's `labels` and facts stated in the concept's own description; no web or memory facts.
5. **Gendered pairs** (ngũ thân, xuân hè, dã chiến: 6 concepts): a positive names the gender; there is no `amb_sibling` row, so no row has two accepted ids.
6. **Overlap definition.** Equality alone is too weak; the check compares a key (NFC, casefold, accent-fold with `đ` -> `d`, punctuation removed, whitespace collapsed) against v1 `query` and `normalized_query`, the context queries, the 13 window prompts (whole prompt) and the 27 preferred labels; plus duplicates inside set2.
7. **Hidden bias toward the one failure.** `nghi lễ` and its folds are excluded; hypernyms are spread over 8 domains with no domain above 6 rows, and ritual rows are at most 4 of 36.
8. **Windows/encoding.** Write LF, UTF-8 without BOM, `csv` module with `lineterminator="\n"`; assert no `\r` before hashing.

### 2. Questions (ranked; proposed answer in each)

1. **Concept spread.** Catalogue = 27, so "30 distinct" is impossible. Proposed: every one of the 27 concepts gets at least one positive (target 27 of 27, about 2.2 positives per concept; the 16 Vietnamese concepts get 2-3, the 11 English ones 1-2). OK?
2. **Core gate of set2.** `pos_exact` cannot be new (unknowns 2). Proposed: no `pos_exact`; the label inside a short natural phrase is `pos_span`. Core recall gate = `pos_alias` + `pos_span` + `pos_fold` (36 rows), >= 70%; `pos_xling`, `pos_typo`, `pos_article` are reported with a Clopper-Pearson bound, not gating. This is a harder gate than v1 (no bare label) and needs a one-line `GATE_CLASSES` change in the harness for set2 (the harness worker's file, not mine). OK, or keep v1's tuple unchanged and gate alias + fold only (22 rows)?
3. **Row budget.** Proposed 140: positives 60 (`pos_alias` 14, `pos_span` 14, `pos_fold` 8, `pos_xling` 10, `pos_typo` 6, `pos_article` 8); negatives 80 (`neg_hard_hypernym` 36, `neg_hard_sibling` 24, `neg_easy` 12, `neg_truncated` 8). Calls: at most 140 (one per query with a non-empty pool; v1 used k=1, t=0.35) plus at most 10 repairs = 150, so 0 spare. Proposed: if the PM wants spare, cut `neg_easy` to 8 (they rarely reach the pool). OK?
4. **Truncated negatives.** They follow decision 434 item 3 ("phở", "quân hiệu" match nothing). Proposed 8 fragments of store labels that name no single concept (a head noun or a half name), listed in the README for a quick user glance; the one policy risk is a fragment that a user would count as a valid short form. OK?
5. **Language mix.** Proposed: about 80% Vietnamese (accented, plus accent-free only in `pos_fold` and a few `neg_easy`), 20% English (all `pos_xling`, 8 hypernyms, 4 siblings). OK?

### 3. Design of set2

| Class | n | What a row is (new, no hint, realistic prompt fragment) |
|---|---|---|
| `pos_alias` | 14 | A different name or a description-derived paraphrase of one concept: a store `labels` entry not used in v1, or a colloquial name or paraphrase whose every fact is in the concept's own description |
| `pos_span` | 14 | The label (accented or not, differently cased) inside a short phrase with a new context (place, time, colour, action), not a v1 context |
| `pos_fold` | 8 | Accent-free phrase containing the concept name with a new modifier; not the fold of any v1 query |
| `pos_xling` | 10 | The other language: Vietnamese concept named in English or the English concept named in Vietnamese |
| `pos_typo` | 6 | Dropped or swapped letter or diacritic in a new phrase |
| `pos_article` | 8 | Article or classifier plus name ("một bức ảnh ...", "an old ...") |
| `neg_hard_hypernym` | 36 | A general word or phrase whose specific child is in the catalogue. 26 Vietnamese, 10 English. Domains: ritual and festival (4), dish (5), garment (6), headwear (2), building (4), landscape and rock (5), bridge (2), animal, plant, instrument, vehicle, instrument-like object (8) |
| `neg_hard_sibling` | 24 | A named item of the same family that is not in the catalogue (other bridges, bays, dishes, garments, uniforms, towers, birds, instruments). 18 Vietnamese, 6 English. Never a synonym of a catalogue concept |
| `neg_easy` | 12 | Generic scene phrases, unrelated to any concept |
| `neg_truncated` | 8 | Fragment of a store label naming no single concept (Q4) |

Row schema: the 8 v1 columns, `query_id` `s2-001` to `s2-140` (no clash with `cc`/`px`), `source_field` = a short provenance note (for example `store:labels[...]`, `description:<fact>`, `probe:hypernym of <concept label>`). The expected id and label of every positive are looked up by the build script from `concept-texts-v1.csv` by preferred label, never typed by hand; the script fails if a label is missing or an id is not among the 27. For hypernym and sibling negatives the README names the related catalogue concept (documentation only; the CSV id stays empty).

### 4. Plan (finish line)

1. Draft the 140 rows in a scratch file `.tmp/r3-route-a-set2/work/draft_rows.py` (query, class, concept label, note) and re-read every hypernym and sibling row against its concept text.
2. `build_set2.py` (scratch): import `normalize_ingress_text` from the worktree `src` (assert origin), look up ids, write the CSV (LF, UTF-8, no BOM), refuse on any class count different from the table or an unknown label.
3. `check_overlap.py` (kept in the set directory, stdlib only): the key of unknowns 6 against v1, context, window and labels, plus intra-set duplicates; writes `overlap-check-output.txt` and exits non-zero unless the overlap count is 0.
4. CPU check: load the CSV through `dense_calibration.load_queryset` with its sha256 (loader accepts the schema; no model, no GPU).
5. `README.md` in the set directory: classes and counts, row rules, per-concept positive table, truncated list, overlap result, sha256, the blind-to-guard statement, caveats (tune-free but small n: 80 negatives bound a zero count to about 3.7% one-sided at 95%).
6. Freeze: sha256 of the LF bytes written in the README and the task file.

**Finish line:** `queryset-v1`-schema CSV with 140 rows and the class counts above; README; `check_overlap.py` and its output with overlap count 0; sha256 of the LF bytes; every positive id belongs to the 27; all 27 concepts have a positive (or the Q1 answer governs); no Claude call, no GPU, no process left; scratch removed; nothing committed.

## Configuration impact

None, with reason: a frozen evaluation data set and a stdlib check script. No runtime service, model, provider, device or threshold is added or changed. Query text, labels and class counts are data, frozen by sha256 and consumed by the existing harness through its required `--queryset-sha256` argument. The only source-bound value touched in thought is the harness `GATE_CLASSES` (Q2), which I do not edit.

## Configuration audit

Not applicable until acceptance; rows: set path and sha256 = existing required CLI args (harness refuses a changed file); class counts = protocol-bound to the README and checked by the build script; no `defect` rows expected.

## Next agent

Must do: the PM answers Q1-Q5; then steps 1-6. Must not repeat: reading the v1/context/window sources (summarised above).

## not_run

Any model, GPU or provider call; the full test suite; ruff and mypy (no Python under `src`/`scripts`/`tests` changed; `check_overlap.py` is a stdlib data check not run through ruff); mutants (data set, no logic under test); commit.
