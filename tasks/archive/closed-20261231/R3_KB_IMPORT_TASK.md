> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KB-IMPORT: `infor.txt` folders to curator drafts, concept description, folded retrieval

Phase A P2 (decisions 340, 346(2), 351(5), 355; R-258, R-261). High-risk: rights class, evidence binding. Worktree `.tmp/worktrees/r3-kb-import`, branch `r3-kb-import-20261015`.

## Task brief

- **Goal:** import the 16 `database/` folders as curator drafts carrying a verbatim concept `description` and a user-declared R&D rights class. Vietnamese retrieval matches with and without diacritics.
- **Done check:** dry-run lists every draft (keyword, image count, hashes, rights class, description length); tests use a two-folder fixture; FTS folded-query tests; Hypothesis parser properties; Configuration audit; knowledge docs.
- **Scope:** `src/image_correction/{knowledge_curator_import,knowledge_curator_cli,knowledge_curator_review,references,knowledge_text_projection,knowledge_index,reference_retrieval,knowledge_production,config}.py`, a new `knowledge_infor_import.py`, matching tests, `configs/knowledge-curator-import.example.yaml` plus the knowledge `index` sections of the committed profiles, and the knowledge docs. Not in scope: `data/requirement_experiment/` (read-only), hooks, `tools/agent-workflow/`, `.claude/`, the editor and generation services.
- **Run limit:** CPU only; no network, GPU, paid calls, approvals or pins (decision 267).
- **Trivial:** no.

## Step 0

### 1. Unknowns and failure modes (evidence from read-only inspection)

| # | Failure mode | Evidence | Planned guard |
|---|---|---|---|
| U1 | Adding `description` to `ReferenceConcept` changes the payload hash of **every stored concept record**. `KnowledgeRecord` re-checks `payload_sha256` when it is built, so existing stores would stop loading. | `knowledge_contracts.py:416, 480-483` (`model_dump` digest); a field defaulting to `None` would still serialize `"description": null` | Leave the field out of the serialized form when it is `None`. A test pins the digest of a concept payload without a description to its pre-change value. |
| U2 | The current import refuses these folders. The licence regex allows only CC0 and CC BY(-SA), each row needs a CSV with `source_url` and author, and a publisher must exist for the URL's host. `infor.txt` has none of these. | `knowledge_curator_import.py:103, 121-124, 778-788` | Add a separate `infor.txt` reader that reuses `draft_record`, image inspection, `execute_import` and the real validator. The R-230 licence path is unchanged. |
| U3 | The rights class could leak into profiles that never allowed it. Nothing at runtime reads `commercial_use_allowed` today. | grep: only the import modules set it | Two gates: the import refuses a class missing from `rights_classes`; the index build excludes and counts assets whose rights class is not in the index profile's list (Q1). |
| U4 | FTS5 does not fold `đ` with any tokenizer option. `unicode61 remove_diacritics 2` folds the multi-mark vowels (ầ, ở, ộ) but not `đ` (U+0111 has no decomposition). | Probe on stdlib SQLite 3.49.1 and on pysqlite3 3.53.4 (the knowledge driver): "banh", "bot", "loc", "pho" and "hau" match; "dong" does not match "đồng". Survey 7.3 shows the same. | Fold in Python on both the index text and the query: NFD, drop category Mn, `đ/Đ`→`d`, casefold, NFC. Store the result in a folded shadow column. A tokenizer option alone cannot meet goal 3. |
| U5 | Changing what the index contains or how it is tokenized could be read from an older snapshot without notice. | `knowledge_production.py:2230-2301` refuses on a `text_projection` mismatch | Add a new projection id `semantic_text_v3` (v2 plus a `Description:` line) and a `lexical_normalization` id in the snapshot metadata. A mismatch means "rebuild required", the existing behaviour. |
| U6 | Description input could be messy: BOM, CRLF, NFD, a blank first line, an empty description, control or default-ignorable characters, or an oversized file. | All 16 files are UTF-8 without BOM, LF, NFC, 2 lines, 550-931 description characters (probe) | Strict parser with typed refusals (`keyword_missing`, `description_missing`, `control_character`, `too_large`). NFC normalization is the only change; Hypothesis properties cover it. |
| U7 | A folder may hold a file that is not an image, a duplicate image, or an extension that disagrees with the bytes. | `Hon_trong_mai` holds only `Vinh-Ha-Long-1.jpg` (6.0 MB); `.webp` and `.png` files are present | Every non-`infor.txt` regular file must pass `validate_raster_image` (detected from the bytes), or the folder is refused. Identical bytes across concepts are refused unless they map to one concept. Symlinks and junctions are refused. |
| U8 | Concept id collision: `_concept_id` hashes the casefolded label. An existing concept record with the same keyword, for example from a CSV import, would conflict. | `knowledge_curator_import.py:654-655`; `_preflight` | Refuse with a `concept_conflict` issue. Never revise or approve an existing record. |
| U9 | `source_locator` must be inert HTTPS or a URN, and these files have no URL. | `knowledge_contracts.py:161-184` | Use `urn:` plus the folder name plus the `infor.txt` SHA-256 as the locator. Publisher: a profile-declared user-dataset publisher. |
| U10 | Ignored local curator profiles (`*.local.yaml`) lack the new required fields and will be refused after the change. | Rule 5: a missing field is refused | Listed in the handoff for the PM. Committed profiles are updated. |
| U11 | Out-of-scope disagreement: the keyword gate matches accented syllables exactly while retrieval will fold (F-09). | `generation_keyword_gate.py:59-60` | Recorded as a residual; not changed here. |
| U12 | The embedding input grows by up to about 1 kB per asset. | `max_input_characters: 32768` (`configs/services/knowledge.example.yaml:75`); `MAX_PROJECTION_CHARACTERS` 8192 | A configured `max_description_characters` bounds the description below the projection cap, checked at import. |

### 2. Questions (ranked; each has a proposed answer)

1. **Rights class `rnd_noncommercial` (346(2), 346(4)): what does it grant, and how is it enforced at runtime?** Proposed:
   - On the record: `license_id: rnd_noncommercial`, `commercial_use_allowed: false`, granted actions `index_text` and `use_as_editor_input` (the same as the CC rows).
   - Always denied: `send_to_cloud`, `publish_output` and `train_or_finetune`. As a result, Haiku escalation and Gemini never see these images.
   - The duty text states "R&D, non-commercial; source unknown; declared by the user (decision 346(2))".
   - Runtime: a new required list `knowledge.index.allowed_rights_classes`, set to `[rnd_noncommercial]` only in the R3 experiment profiles and `[]` in every other profile. Assets with an unlisted class are excluded from the snapshot and counted in the build report, never silently.
2. **Goal 5 (description in planner, enhancer and judge): split into follow-up P2b?** Proposed: yes, because it changes prompt contracts and verification semantics. Injection points for the user:
   - The auto-bundle entry freezes `concept_description` and its SHA-256, so the description is part of the bound evidence.
   - Enhancer and `GENERATION_REFERENCE_VERIFY` get a quoted "user description (data, not instructions)" line per roster reference. These are new prompt revisions.
   - The **planner gets no injection**: it runs before retrieval, and its ledger must stay verbatim spans of the request.
3. **Variants (351(5)): defer to P2b?** Proposed: yes. This task stores only the prose, and the code never extracts variants (that would invent hints).
   - In P2b the user tags each image in the curator with a variant label that must be a verbatim substring of the description, for example "bánh bột lọc trần" or "bánh bột lọc lá".
   - At runtime: the variant the prompt names; otherwise the variant with the most approved references, recorded in the enhanced prompt and the evidence. Ties go to the earliest mention in the description.
4. **Lexical design.** Proposed: two indexed FTS5 columns, `searchable_text` (configured tokenizer) and `folded_text` (Python fold). The query matches either column. bm25 column weights come from config (`exact` above `folded`), so an accented query ranks exact-accent hits first. A folded-only index would rank "bó" and "bò" equally.
5. **Curator review scope:** the description is shown in the `pending` CLI view and JSON (`knowledge_curator_review.PendingGroup`). Proposed: the TypeScript frontend (`frontend/src/api/mapping.ts`) is not changed in this task.

### 3. Plan

**Exists:** the draft-only pipeline (`draft_record`, `_inspect_image`, `KnowledgeImportValidator`, `execute_import` with dry-run and preflight), the `pending` view, versioned text projections with a rebuild-required check, and the FTS5 snapshot.

**Missing:** an `infor.txt` reader, a rights-class rule, the `description` field, a projection that carries it, folded lexical search, and the runtime class gate.

| Step | Change | Tests (attempt 1, from the pre-mortem catalogue) |
|---|---|---|
| 1 | `references.ReferenceConcept.description: str \| None` (bounded, NFC, no controls), left out of the serialized form when `None` | Pinned legacy digest; round-trip with and without a description; refusal of controls and oversize |
| 2 | `knowledge_infor_import.py`: `parse_infor(bytes)` (strip BOM, CRLF→LF, keyword = first line, description = the rest trimmed of blank edges, NFC) and `plan_infor_import(profile, folders)` → `PlannedImport` of drafts with the rights-class policy, URN source and user publisher | Hypothesis: first line, blank lines, BOM, CRLF, NFC/NFD equivalence, idempotence, no added text; refusals U6-U9; two-folder fixture copied into tmp (tiny generated PNGs, no real images) |
| 3 | Profile: `rights_classes` (name → granted actions, commercial flag, duty text, publisher), `infor_filename`, `max_description_characters`, `max_folders`, `max_images_per_folder`; the refused-grant rule extended (`send_to_cloud`, `publish_output`, `train_or_finetune`) | A non-default override and a refusal for each field; refusal of an unlisted class |
| 4 | CLI `import-infor --source <dir> [--dry-run]`; dry-run report rows: keyword, image count, hashes, rights class, description length | CLI dry run on the fixture writes nothing (store hash unchanged); commit stores only drafts with `pending_review` |
| 5 | Review view: description in `PendingGroup` and the JSON output | Pending view shows the verbatim description |
| 6 | `semantic_text_v3` projection (`Description: ` frame); folded shadow column; `lexical_normalization` and tokenizer settings in `HybridRetrievalSettings` and the snapshot metadata; query folding | "banh bot loc" → "Bánh bột lọc"; "hau dong" → "Hầu đồng"; accented query ranks the exact hit first; a v2/unfolded snapshot is refused as rebuild-required |
| 7 | Index gate `allowed_rights_classes` (exclusion counted in the build report) | Class allowed → indexed; not listed → excluded and counted; CC records unchanged |
| 8 | Docs: `docs/knowledge-platform.md`, `docs/retrieval.md`, the example profiles; residuals U10 and U11 | n/a |
| 9 | Mutants (3-10) on the parser, the class gate, the fold and the serializer omission; Ruff and mypy once | n/a |

**Finish checks → done check:** dry-run on a scratch copy of the real 16 folders under `.tmp/` lists 16 drafts and 45 hashes (store untouched); the tests above pass under `test_slot.py`; `ruff format --check`, `ruff check` and `mypy` are quoted; the Configuration audit has one row per new value; `not_run` is listed.

### Research required before code

| Question | Status |
|---|---|
| FTS5 `unicode61` `remove_diacritics` 0/1/2 semantics, `tokenchars`, bm25 column weights, column filters (`{col}: term`) at SQLite 3.53.4 (pysqlite3) and 3.49.1 | Probe done (U4); the primary document (sqlite.org/fts5.html) is cited in survey 7.3. Network is disallowed here, so section numbers are re-checked against the SQLite source only if it is vendored. Otherwise the probe stays as the experimental evidence and the docs row is `documented (survey)`. |
| Pydantic 2.13.5: field omission when `None` (`model_serializer(mode="wrap")` or `exclude_if`) and its effect on `model_dump(mode="python")` and the JSON schema | To verify in installed source before step 1 |
| Unicode: `đ` (U+0111) has no canonical decomposition; NFD and Mn-drop semantics in `unicodedata` 15.0.0 | stdlib `unicodedata`; to record |

### Configuration impact

| Value | Path | Today's committed value |
|---|---|---|
| Rights classes the importer may write | `knowledge_curator_import.rights_classes` | `rnd_noncommercial` in a new `configs/knowledge-curator-infor-import.example.yaml`; `{}` in the CC example |
| `infor.txt` file name, description and folder limits | `knowledge_curator_import.{infor_filename,max_description_characters,max_folders,max_images_per_folder}` | `infor.txt`, 4096, 64, 16 |
| User-dataset publisher | `knowledge_curator_import.rights_classes.<name>.publisher` | `publisher-user-rnd-dataset` |
| Projection id | `knowledge.index.text_projection` (adds `semantic_text_v3`) | Unchanged in existing profiles; v3 in R3 experiment profiles |
| Lexical normalization and bm25 column weights | `knowledge.index.lexical_normalization`, `knowledge.index.lexical_column_weights` | `fold_vi_v1` and `{exact: 2.0, folded: 1.0}` in every committed knowledge profile (an index rebuild is required) |
| FTS5 tokenizer options | `knowledge.index.lexical_tokenizer` | `unicode61 remove_diacritics 2` |
| Rights classes the index admits | `knowledge.index.allowed_rights_classes` | `[]` everywhere except the R3 experiment profiles |

## PM approval (2026-10-15) and resulting design

- Approved with answers: Q1 uses are a per-profile map (`rights_class_uses`, uses `text_index`, `editor_reference`, `local_vlm`, `cloud_vlm`, `publish`, `training`); experiment profiles grant `text_index`, `editor_reference` and `local_vlm`; cloud is denied (PM logs it for user review). Q2 and Q3 are split to P2b (proposal section below). Q4: two columns with weights; prove `đ`. Q5: CLI and JSON only.
- Input: the configurable `--source`, read-only from the main checkout by absolute path. Tests use a tiny fixture under `tests/`.
- **Class marker:** the record's `RightsPolicy.license_id` is `rights-class:<name>` (for example `rights-class:rnd_noncommercial`). A licence id without the prefix keeps today's behaviour. A prefixed id whose class is missing from the map has no uses, so it is skipped and counted.
- **Gate placement (knowledge service, which hands out every reference):** `text_index` at the index build (skipped plus a count in the build result); `local_vlm` / `cloud_vlm` per bundle destination in `_gate_candidate` (new drop reason `dropped_rights_class`); `editor_reference` in `editor_capable` (a candidate without it requests no editor right, and the editor projection follows the candidate's requested rights). `publish` and `training` have no consumer in code today; they are declared and validated, and the record denies them anyway.
- The map changes candidate selection, so it is bound in the threshold set (`auto-threshold-set-v4`, field `rights_class_uses`).
- `ReferenceConcept.description` uses pydantic `Field(exclude_if=...)` (present in installed pydantic 2.13.5, `pydantic/fields.py:65, 133`), so a concept without a description keeps its old digest.
- **PM update (decision 356):** committed experiment profiles also grant `cloud_vlm` to `rnd_noncommercial` (Haiku route only). Gemini must not get the set, so a cloud editor needs a separate use, `cloud_editor_reference`, which no profile grants. Today `cloud_vlm` has no live consumer: `claude_visual_transport.py:63-67` refuses automatic references, and the importer keeps record-level `send_to_cloud` DENIED (`_REFUSED_LICENSE_GRANTS`), so a cloud bundle still drops the records as `dropped_cloud_rights`. Enabling Haiku references is a P2b item (PM decision pending user review).
- **Lexical form (replaces the separate tokenizer setting):** `knowledge.index.lexical_form` is `unicode61_v1` (legacy: one column, `tokenize='unicode61'`) or `exact_folded_vi_v1` (two columns, `unicode61 remove_diacritics 0`; the folded column is Python-folded: NFD, drop Mn, `đ/Đ`→`d`, casefold, NFC). Accent-exact ranking needs `remove_diacritics 0`, so the tokenizer belongs to the form id. `knowledge.index.lexical_column_weights` keys must equal the form's columns (`exact` or `exact`+`folded`), so no value is ignored. The query is NFC-normalized before tokenizing; an NFD query used to split at combining marks.
- **Binding:** `lexical_form` and `rights_class_uses_sha256` go into the retrieval descriptor, FTS metadata and the persisted manifest (`knowledge-production-snapshot-v3`). A mismatch means rebuild required. The threshold set v4 binds `lexical_form`, `lexical_column_weights` and `rights_class_uses`.
- **Pre-mortem triage:** `tasks/R3_KB_IMPORT_PREMORTEM.md`. In scope as attempt-1 tests: UNI-01..07 (UNI-05: Cf/zero-width are refused, not stripped, so user evidence is never silently changed; UNI-06/07: the keyword is refused on mixed letter scripts or NFKC≠NFC), PARSE-01..06, PATH-01..07, AUTH-01, AUTH-03 and RET-01..04. AUTH-02 is checked against `knowledge_export`. AUTH-04 is already covered by the existing curator tests. VAR-* and INJ-* go to P2b.

## Steps

(two lines per step)

1. `references.py` description field plus `knowledge_text_projection.py` `semantic_text_v3`. Done; the legacy digest `138705a4…42cb7` was verified at HEAD and after the change.
2. `rights_classes.py` (map parser, class marker, `class_permits`). Done.
3. Wiring is done but not yet tested:
   - Lexical form ids, the fold and the weight check moved into the pure `knowledge_text_projection.py`, which avoids the config import cycle.
   - `KnowledgeIndexSettings` gained 3 required fields; `knowledge_runtime` passes them through.
   - All 17 committed profiles carry the keys: `r3-gen-8gb*.example.yaml` use `exact_folded_vi_v1` {exact 2, folded 1} and `rnd_noncommercial: [text_index, editor_reference, local_vlm, cloud_vlm]`; the rest use `unicode61_v1` {exact 1} and `{}`. `text_projection` is unchanged (canonical JSON already carries the description).
   - The index skips a class-denied asset and counts it (`skipped_rights_class` on Prepared and Activated); a class-denied source raises; Prepared binds the map digest; v3 adds the description.
   - The manifest is v3, with `_require_bound_descriptor` and the generalized rebuild message.
   - Auto bundles: threshold set v4 with `class_uses()`; the selection policy carries `rights_class_uses`; `dropped_rights_class` with code `rights_class_use_not_granted:<use>`; `editor_class_permits` (cloud also needs `cloud_editor_reference`); the editor projection also needs the candidate's requested editor right; `_validate_resolution` re-checks the class.
   - Test helpers, doubles and the v3/v4 asserts are updated.
4. The 8 golden pins in `test_auto_reference_off_golden.py` were recomputed (old to new: dev d1e47818→c851553e, linux-h200 2e62d2ad→419f2ecc, klein-9b a13800d2→71f525fb, klein a39f7b4f→0a4dfbe6, r1-c06 21de4e45→d90c860c, gemini-planner a8290e09→65948e96, private-flux 75302ee5→4d4c5de4, white-mug 8aa71511→884babc9; correction.example unchanged). The `test_r3_gen_8gb_profile` documented-field list was updated. 17 tests passed.
5. Importer:
   - `knowledge_curator_import.py`: `RightsClassRule` (commercial flag, grants with no send_to_cloud, a verbatim `duty`, a publisher) and `InforImportRule` (`infor_filename`, `max_infor_bytes`, `max_description_characters` ≤ the contract's 8192, `max_folders`, `max_images_per_folder`). The profile requires `rights_classes` and `infor_import` (null disables the command).
   - The shared `linked_asset_payloads` and `RightsGrant` build the CSV path unchanged. Also made public: `inspect_image_file`, `ImageInfo`, `file_reader`, `describe_validation_error` and `concept_id_for`.
   - New `knowledge_infor_import.py`:
     - `parse_infor`: BOM, CRLF/CR, NFC, stripped edges. It refuses Cc/Cf/Cs/Co/Cn/Zl/Zp and default-ignorable characters, an empty keyword or description, an oversized file or description, a keyword with NFKC≠NFC, and a keyword with mixed scripts.
     - `plan_infor_import` and `scan_infor_folders`: no links or junctions; every file is `infor.txt` or a valid raster; duplicate keywords and duplicate image bytes are refused; the source locator is a URN. `origin.drafts` gives the dry-run rows.
   - CLI: `import-infor --source --rights-class [--dry-run] [--report]`.
   - Decision: rights classes and `infor_import` go in the existing `configs/knowledge-curator-import.example.yaml`, not a new file, so `NON_RUNTIME_TRACKED_PROFILES` stays unchanged.
   - AUTH-02 is not applicable: `scripts/r3_e2e/knowledge_export.py` exports collector manifests, never store records.
6. Done:
   - The `pending` view shows descriptions (text and JSON).
   - The example profile has `rights_classes.rnd_noncommercial` and `infor_import`.
   - `link_directory`/`remove_link` moved to `tests/knowledge_curator_support.py`.
   - Fixes found by the tests:
     - `parse_infor` now refuses hidden characters before `strip()`; an edge U+0085 was silently dropped.
     - `no_images` is no longer added beside an image refusal.
   - New `tests/unit/test_knowledge_infor_import.py` (118 tests, passing): parser cases, 2 Hypothesis properties, the legacy digest pin, description contract refusals, folder scan, drafts, TOCTOU, links/junctions, and profile override/refusal.
   - 3 CLI tests in `test_knowledge_curator_review.py` (dry run, commit plus `pending`, undeclared class plus CSV concept conflict), passing.
7. Done (tests, all passing in focused runs):
   - `test_knowledge_auto_bundles.py` (+25): verifier gating local/cloud, an absent class, editor gating (5 cases; a cloud editor needs `cloud_editor_reference`), the `_validate_resolution` tamper (verifier and editor messages), threshold digest binding, 8 refusals and the canonical form.
   - `test_knowledge_infor_import.py` (+9): approved drafts in a real index.
     - `exact_folded_vi_v1` and `semantic_text_v3` find "banh bot loc", NFD, upper, "hau dong" and "tin nguong".
     - The legacy `unicode61_v1` pins its partial fold ("tin" yes, "nguong"/"chuoi" no).
     - `skipped_rights_class` counts 0 or 1 with two classes; an empty map gives "no indexable"; `canonical_json_v1` indexes the description.
   - New `test_rights_classes.py` (34): parser refusals, the bound, the canonical form, fail-closed markers and 2 Hypothesis properties.
   - New `test_folded_lexical_retrieval.py` (41): exact accent first despite the id tiebreak, `đ`, NFD, FTS operators as plain words, no-token queries, the match expression, ties, weights reaching the ranking, refusals and snapshot mismatch.
   - `test_knowledge_text_projection.py` (+16): the 3 index fields' override reaches the runtime; missing or invalid values are refused.
   - Probes (`.tmp/r3-kb-import/probe_*.py`, stdlib SQLite 3.49.1):
     - The default `unicode61` folds only single-diacritic letters; `remove_diacritics 2` folds all but `đ`.
     - FTS5 bm25 multiplies a column weight into the term frequency inside the saturation, so weights of 100 saturate; {0.01,1} vs {1,0.01} flip the ranking.
   - Docs updated: `knowledge-platform.md` (import-infor, rebuild for form or map) and `retrieval.md` (lexical forms and rights classes).
   - Local profiles in the main checkout:
     - There are no local curator profiles (only the example has `knowledge-curator-import-v1`).
     - 139 `configs/**/*.local.yaml` have `knowledge.index`. The 19 with `text_projection` (r3-a0-*, r3-count-*, r3-e2e-knowledge-profile, r3-gen-8gb*, zz-2bdec-*) need `lexical_form`, `lexical_column_weights` and `rights_class_uses`; the other 120 already fail on `text_projection`.
8. Done. Cleanup of `.tmp/r3-kb-import/` (keeping `real_dry_run.json`, `mutants.json` and the probe scripts) is the last step.
   - **Real dry run:** `real_dry_run.py` loaded the worktree's example profile and read the main checkout's `database/` read-only. Nothing was written to any store. Result: 16 drafts, 0 issues, 339 planned records and 46 image hashes, with descriptions of 550-931 characters. Step 0 estimated 45 hashes; the scan found 46. Kept report: `.tmp/r3-kb-import/real_dry_run.json`.
   - **Ruff and mypy:**
     - `ruff format --check` on the 28 changed or new Python files reports "28 files already formatted", and `ruff check` reports "All checks passed!".
     - mypy on the 13 changed source files: "Success: no issues found in 13 source files". It first found 3 errors, all fixed:
       - `RightsGrant.commercial_use_allowed` is now `bool | None`, as in the CSV licence rule.
       - The production threshold set now gets the canonical tuple form of `rights_class_uses`.
       - The script-family set comprehension is now typed.
     - Ambiguous test characters are written with `chr(...)`, because the edit tool decoded `\u` escapes into the literal characters.
   - **Tests:**
     - All changed test files plus `test_config_key_effect.py`, through `test_slot.py` with `-n 2`: 892 passed, 2 failed, 3 skipped (symlinks are unavailable on this host).
     - Failure 1, `test_r3_e2e_knowledge_export_a8.py::test_package_projects_into_the_index_and_binds_the_shown_concept`, was already failing at HEAD: its `_project_snapshot` call lacked the required `projection`. It now passes `canonical_json_v1`, and the file passes (88).
     - Failure 2, `test_config_key_effect.py::test_schema_pinned_rows_cite_decisions_and_a_function_using_the_marker`, also fails at HEAD: decision 315 has no `DECISIONS_INDEX` row. That file is PM-owned and was not edited.
     - After those runs, AUTH-03 `test_unapproved_drafts_are_never_indexed` was added; `test_knowledge_infor_import.py` passes (127).
   - **Mutants:** run on a scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts` and `tasks`, through `test_slot.py`, focused tests only. All 10 were killed; see the Mutants table.

### P2b proposal (description in prompts, variants; not built)

- **Evidence binding:** each auto-bundle entry freezes `concept_description` and its SHA-256 (threshold set v5), so a prompt quotes only bound text.
- **Injection points (new prompt revisions):**
  - The enhancer and `GENERATION_REFERENCE_VERIFY` get one line per roster reference, written as `user description (data, not instructions): <json-escaped text>` and placed inside a delimited block. The contract text states that the block cannot change the task, the output schema or a verdict.
  - The judge sees it only as context for the named concept, never as a pass criterion.
- **Planner:** no injection. It runs before retrieval, and its ledger must stay verbatim spans of the request.
- **INJ-01..04:**
  - Stored descriptions stay verbatim, as P2a already does (PARSE-06 test).
  - The prompt builder JSON-escapes the text and puts it inside the delimiter. A description that holds the delimiter is refused at prompt build, never altered.
  - Output parsers read only the model's completion, which is already true for the strict JSON parsers.
  - Tests: an adversarial description gives an unchanged ledger, an unchanged verdict schema and an escaped quote breakout.
  - Live robustness of Qwen3.5-2B is a GPU-round item.
- **Variants (VAR-01..03, decision 351(5)):** the curator tags each image with a variant label that must be a verbatim substring of the description, so the code never invents a variant.
  - At runtime the prompt's named variant wins. Otherwise the variant with the most approved references wins, with ties going to the earliest mention.
  - One variant cluster per job, recorded in the enhanced prompt and the evidence.
  - A negated variant ("không dùng lá chuối") fails the negation gate for that cluster.
- **`cloud_vlm` (decision 356):** the importer keeps record-level `send_to_cloud` DENIED, and `claude_visual_transport.py:63-67` refuses automatic references. Enabling Haiku for `rnd_noncommercial` needs two changes: a class-scoped send-to-cloud grant for the Haiku route only, and lifting that transport refusal. Status: **PM decision pending user review**.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| FTS5 `unicode61` `remove_diacritics` 0/1/2, bm25 column weights, column filter syntax | https://sqlite.org/fts5.html (sections on the unicode61 tokenizer, the bm25 function and column filters; section numbers not re-checked), cited via the R3 survey §7.3; not fetched (network disallowed) | summary | 1 folds only single-diacritic letters, 2 folds multi-mark letters, and no option folds `đ`. bm25 takes one weight per column. `{col} : (...)` restricts a phrase to one column. | documented (survey) |
| The same behaviour on the installed drivers | `.tmp/r3-kb-import/probe_unicode61.py`, `probe_bm25.py`; stdlib sqlite3 3.49.1 and pysqlite3 3.53.4 | raw | Matches the docs. A column weight multiplies the term frequency inside the saturation, so weights of about 100 saturate. Document length is the whole row. IDF is floored at 1e-6 for terms in half the rows or more. | experiment |
| Pydantic `Field(exclude_if=...)` omits a `None` field from dumps | `.venv` pydantic 2.13.5, `pydantic/fields.py:65, 133` | raw | `exclude_if` exists and applies to `model_dump` (python and json). The legacy digest pin `138705a4…42cb7` holds. | source-verified |
| `đ` (U+0111) has no decomposition; NFD and Mn removal | stdlib `unicodedata` 15.0.0 | raw | `normalize("NFD","đ") == "đ"`, so the fold maps `đ/Đ` explicitly. | source-verified |
| Script families and default-ignorable characters | `src/image_correction/knowledge_unicode.py` (`letter_script_family`, `is_default_ignorable`, Unicode 15.0 tables) | raw | Reused for UNI-05 and UNI-06. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Rights classes the importer may write (commercial flag, grants, duty, publisher) | `knowledge_curator_import.rights_classes.<name>` | name `[a-z][a-z0-9_]{0,63}`, at most 64; grants exclude `send_to_cloud`; strict bool; duty bounded, no controls | `configs/knowledge-curator-import.example.yaml` (`rnd_noncommercial`) | `test_rights_class_and_infor_bounds_overrides_are_honoured`; `test_invalid_or_missing_rights_class_and_infor_settings_are_refused`, `test_too_many_rights_classes_are_refused` | configurable |
| `infor.txt` name, byte, description, folder and image bounds | `knowledge_curator_import.infor_import.{infor_filename,max_infor_bytes,max_description_characters,max_folders,max_images_per_folder}` (null disables the command) | plain file name; positive ints; description ≤ 8192 | same example: `infor.txt`, 16384, 4096, 64, 16 | the same override test plus `test_folder_and_image_count_bounds_are_profile_values`, `test_a_renamed_infor_file_is_a_profile_value`, `test_byte_and_description_bounds_are_profile_values`; refusals in the same refusal test | configurable |
| Input folder and declared class per run | CLI `import-infor --source <dir> --rights-class <name>` | inside the project root, a directory, no links; the class must be declared | `docs/knowledge-platform.md` | `test_source_outside_the_project_or_not_a_folder_is_refused`, `test_undeclared_class_and_disabled_infor_import_are_refused`, `test_cli_import_infor_refuses_an_undeclared_class_and_a_concept_conflict` | configurable |
| Projection carrying the description | `knowledge.index.text_projection` (adds `semantic_text_v3`) | enum | unchanged in committed profiles | `test_projection_ids_are_the_three_selectable_forms`, `test_canonical_projection_indexes_the_description` | configurable |
| Lexical form | `knowledge.index.lexical_form` | `unicode61_v1` or `exact_folded_vi_v1`; required | `r3-gen-8gb*.example.yaml` use `exact_folded_vi_v1`, the other 15 profiles `unicode61_v1` | `test_lexical_and_rights_class_overrides_reach_the_retrieval_settings`; `test_config_refuses_a_missing_lexical_or_rights_class_field`, `test_config_refuses_invalid_lexical_or_rights_class_values`, `test_invalid_lexical_form_or_weights_are_refused` | configurable |
| bm25 column weights | `knowledge.index.lexical_column_weights` | keys exactly the form's columns; finite, strictly positive float | `{exact: 2.0, folded: 1.0}` or `{exact: 1.0}` | same three tests plus `test_column_weights_reach_the_ranking` | configurable |
| Uses each rights class permits | `knowledge.index.rights_class_uses` | the `parse_rights_class_uses` map; `None` refused; unknown or duplicate use refused; at most 64 classes | r3-gen-8gb: `rnd_noncommercial: [text_index, editor_reference, local_vlm, cloud_vlm]` (decision 356); the others `{}` | `test_lexical_and_rights_class_overrides_reach_the_retrieval_settings`, `test_a_class_without_text_index_is_skipped_and_counted`; `test_invalid_or_missing_use_maps_are_refused`, `test_config_refuses_a_missing_lexical_or_rights_class_field` | configurable |
| Map, form and weights bound into bundles and snapshots | threshold set v4; descriptor and manifest v3 | digest equality | n/a | `test_threshold_digest_binds_lexical_form_weights_and_class_uses`, `test_a_snapshot_is_refused_under_another_lexical_form`, `test_a_snapshot_is_refused_under_another_rights_class_map` | protocol-bound |

Retained literals in the changed path:

| Literal | Class and reason |
|---|---|
| `RIGHTS_CLASS_PREFIX "rights-class:"`, class-name regex, `MAX_RIGHTS_CLASSES 64` | protocol-bound: the wire marker and parser bound |
| `RightsClassUse` values | protocol-bound: the use vocabulary |
| `MAX_CONCEPT_DESCRIPTION_CHARACTERS 8192` | artifact-bound: the contract ceiling; the profile value sits under it |
| `_MAX_KEYWORD_CHARACTERS 1024` | artifact-bound: the concept label bound |
| Refused Unicode categories (Cc, Cf, Cs, Co, Cn, Zl, Zp) and default-ignorables | safety-bound: user text is never silently changed |
| NFKC≠NFC and mixed-script keyword refusals | safety-bound: homoglyph identity |
| Fold table `đ/Đ→d`, `remove_diacritics 0`, the `[^\W_]+` token pattern | protocol-bound: part of the `exact_folded_vi_v1` form id, and a change needs a new id |
| bm25 call-site weight `0.0` for the `record_id` column | protocol-bound: an unindexed id column |
| Importer refusal of a `send_to_cloud` grant | safety-bound under PM approval Q1. Decision 356 makes widening it a P2b item (pending user review), not a source default to flip. |
| Test fixtures and dry-run probes | test-only |

### Pre-mortem triage (`tasks/R3_KB_IMPORT_PREMORTEM.md`)

| Item | Disposition and test |
|---|---|
| UNI-01 | `test_bom_line_endings_nfd_and_padding_parse_to_the_same_text`, `test_nfd_keyword_gives_the_concept_id_of_the_nfc_keyword`, `test_nfd_query_scores_like_its_nfc_form` |
| UNI-02 | `test_reversed_combining_marks_normalize_to_the_same_keyword`; the stacked-mark fold is in `test_folded_lexical_retrieval.py` |
| UNI-03 | `đ` cases in `test_folded_lexical_retrieval.py`; "hau dong" in `test_folded_index_finds_each_keyword_with_and_without_diacritics` |
| UNI-04 | BOM case of the NFD/CRLF test plus the Hypothesis variant property |
| UNI-05 | `test_hidden_characters_refuse_the_file_instead_of_being_removed`. Deviation: zero-width characters are refused, not stripped, so user evidence is never silently changed. |
| UNI-06 | `keyword_mixed_script` case. The issue code differs from the suggested name. |
| UNI-07 | `keyword_compatibility_form` (full width, ligature): refused, not NFKC-normalized |
| PARSE-01 | `keyword_missing`: refused, not trimmed, because the keyword is the first line |
| PARSE-02, PARSE-03 | CRLF, CR and padding cases |
| PARSE-04 | `description_missing`. The suggested minimum of 20 characters is rejected as an arbitrary threshold; an empty description is refused. |
| PARSE-05 | `description_too_large`, `infor_too_large` (profile values) |
| PARSE-06 | `test_directive_looking_description_is_kept_verbatim_as_data`; prompt handling is P2b |
| PATH-01 | `test_accented_folder_name_with_a_space_is_only_percent_encoded_provenance`; the folder name is never the keyword. Linux runs in Ubuntu CI (not run here). |
| PATH-02 | `test_duplicate_keyword_across_folders_is_refused_including_case_and_nfd` |
| PATH-03 | `test_a_bad_image_refuses_the_whole_import` (non-image), `test_byte_bound_media_type_and_layout_refusals`. Every non-`infor.txt` file must be a raster; nothing is ignored. |
| PATH-04 | pixel-bound case; decompression bombs are covered by the existing `validate_raster_image` tests. The long-side 1536 px question (F-23) is out of scope (editor). |
| PATH-05 | truncated PNG case |
| PATH-06 | `test_links_and_junctions_are_never_followed` (folder and file) |
| PATH-07 | `test_import_commits_drafts_only_and_a_changed_image_fails_the_commit` |
| AUTH-01 | class gates: `test_a_class_without_text_index_is_skipped_and_counted`, `test_rights_class_must_permit_the_destination_verifier`, `test_rights_class_decides_whether_an_entry_reaches_the_editor`. The profile use map is the mechanism, not a commercial flag. |
| AUTH-02 | rejected as not applicable: `scripts/r3_e2e/knowledge_export.py` exports collector manifests, never store records |
| AUTH-03 | `test_unapproved_drafts_are_never_indexed` |
| AUTH-04 | covered by the existing curator PIN and identity tests; the importer never approves |
| RET-01 | exact-accent-first ranking tests. Pruning by dense score and REF-VERIFY is existing behaviour, not changed here. |
| RET-02 | tie tests (id tiebreak) |
| RET-03 | no-token query tests |
| RET-04 | FTS operators as plain words (both forms) |
| VAR-01..03, INJ-01..04 | P2b proposal above |

### Mutants

| Id | Mutant | Focused tests | Result |
|---|---|---|---|
| M1 | an absent class permits every use (`rights_classes.py`) | `test_rights_classes.py` | killed |
| M2 | a missing use map becomes `{}` | `test_rights_classes.py`, `test_knowledge_text_projection.py` | killed |
| M3 | the folded column is dropped from MATCH (`reference_retrieval.py`) | `test_folded_lexical_retrieval.py` | killed |
| M4 | `skipped_rights_class += 0` (`knowledge_index.py`) | skip-count test | killed |
| M5 | a cloud editor no longer needs `cloud_editor_reference` | `test_knowledge_auto_bundles.py` | killed |
| M6 | hidden characters are checked after `strip()` | `test_knowledge_infor_import.py` | killed |
| M7 | a folder without images is accepted | `test_knowledge_infor_import.py` | killed |
| M8 | lexical column weights are not validated | folded retrieval and projection tests | killed |
| M9 | the fold keeps `đ` | `test_folded_lexical_retrieval.py` | killed |
| M10 | an absent description is serialized as null | legacy digest pin | killed |

### not_run

- Full suite: not run (worktree rule); the push's Ubuntu CI is canonical.
- Windows and Ubuntu dispatch: PM.
- The real import with `--commit` into a store: not run. The brief allows only drafts, and the PM asks the user to approve them.
- Live retrieval on the real 16 concepts with a real embedding model: not run (no GPU or model).
- `explore` Hypothesis profile: not run.

## Completion report

**Current status:** P2a is implemented and self-reviewed. Ruff, mypy and the focused tests are green, apart from the pre-existing PM-owned `test_config_key_effect` failure. 10/10 mutants were killed. Nothing was committed (the PM commits).

**What was already done:**
- `import-infor` (dry run, drafts only), the `rnd_noncommercial` rights class and the per-profile `rights_class_uses` gates (index, verifier, editor).
- The `ReferenceConcept.description` field, with the legacy digest kept.
- `semantic_text_v3`, the `exact_folded_vi_v1` two-column folded FTS with configured weights, and the curator CLI/JSON description view.
- Docs: `docs/knowledge-platform.md`, `docs/retrieval.md`. No new note was written.
- Real dry run: 16 drafts, 0 issues.

**What the next agent must do:**
1. PM: decide the `cloud_vlm` enablement and the P2b scope (pending user review).
2. PM: decide whether to switch the experiment profiles to `semantic_text_v3`.
3. PM: update the 19 ignored local profiles listed in step 7.
4. PM: add the decision-315 index row.
5. User: run `import-infor --commit` and approve the drafts in the curator.

**What must not be repeated:** the FTS5/bm25 probes, the real dry run, the 10 mutants and the full test runs on these bytes.

**Residuals:**
- Under `canonical_json_v1` a description newline is JSON-escaped, so the next word indexes as `n<word>`; `semantic_text_v3` avoids this.
- `skipped_rights_class` is not in the API `IndexStatus` (fixed in fix round 1, F5).
- The folder name is in the provenance text, so it is lexically searchable (fix round 1: v3 only; F-03).
- bm25 weights of about 100 saturate (fix round 1: range 0.01-100, F6).
- The text view may print non-ASCII badly on a cp1252 console.
- The keyword gate matches accented syllables exactly while retrieval folds (U11, F-09).

## Fix round 1 (reviews `R3_KB_IMPORT_REVIEW.md` F1-F7, `R3_KB_IMPORT_REVIEW_GEMINI.md` F-01..F-03)

### Findings closed

| Finding | Fix | Tests |
|---|---|---|
| F1 (P2) curator freeze ignores the class map | `build_frozen_reference_bundle(..., rights_class_uses)` (required): selection needs `local_vlm` (every entry reaches the verifier), editor projection `editor_reference`, cloud editor also `cloud_editor_reference`, cloud verifier `cloud_vlm`. `create_bundle` refuses 422 `bundle_selection_rights_class` with the count instead of dropping a curator-selected record | `test_reference_bundles.py` (`test_curator_bundle_*`: all granted, each use withheld, no `local_vlm`, class absent from the map); `test_knowledge_curator_review.py` (`test_curator_freeze_projects_a_class_record_only_into_its_permitted_uses`, `..._refuses_a_class_record_without_the_local_verifier`) |
| F-01 (P1) = F2 description changed v1 bytes | `_join_assertion` dumps the concept with `exclude={"description"}`, so only `semantic_text_v3` indexes it; v1/v2 bytes are identical with or without one (legacy digest pin unchanged). Both `r3-gen-8gb*.example.yaml` switched to `semantic_text_v3` (PM choice; STATUS log is PM-owned) | `test_only_semantic_text_v3_indexes_the_description[v1,v2]`, `test_v1_and_v2_bytes_do_not_depend_on_the_description[v1,v2]`, `test_v3_folds_the_words_of_a_description_second_line` (6 queries), `test_r3_gen_8gb_profile.py` |
| F-02 (P2) profile pin | committed profiles: `semantic_text_v3` where `rights_class_uses` is non-empty, else `canonical_json_v1`; any other id fails | `test_every_committed_profile_with_a_knowledge_index_names_the_projection` |
| F3 source-evidence class check untested | hand-built graph: source documents point at a class asset without `text_index` | `test_source_evidence_whose_class_denies_text_index_is_refused` (with a permitted control) |
| F4 description bound vs v3 cap | `max_v3_description_characters(label)` = 8192 - 2x1024 - frames - 2 = 6120; `InforImportRule` refuses above it at load, so no imported description fails a build | `test_the_largest_allowed_description_fits_semantic_text_v3_beside_two_longest_labels`; refusal 6121 and 8192; override 6120 |
| F5 skip count not surfaced | `skippedRightsClass` in `IndexStatus`; required in manifest `_PersistedSnapshot` (v3 unreleased) and in `_ProductionState` (default 0 for old state, like `indexed_records`) | `test_index_status_reports_the_class_records_left_out_and_keeps_it_on_restart`, manifest refusal of missing/-1, `test_knowledge_api.py` |
| F6 bm25 weight range | `MIN_LEXICAL_COLUMN_WEIGHT` 0.01, `MAX_LEXICAL_COLUMN_WEIGHT` 100.0 (protocol-bound: saturation above, underflow below) | refusals 1e308, 100.001, 1e-300, 0.0099; bounds accepted |
| F7 publish/training by omission | committed curator class grants exactly `index_text`, `use_as_editor_input`; committed map permits exactly 4 uses | `test_committed_example_declares_the_user_class_without_cloud_or_commerce`, `test_committed_experiment_map_honours_no_publish_training_or_cloud_editor_use[2 profiles]` |
| F-03 folder/URN tokens | `semantic_text_v3` holds keyword and description only | `test_v3_keeps_folder_and_locator_names_out_of_search_tokens` (6 tokens); residual pinned by `test_canonical_projection_still_indexes_the_import_provenance` |

### Sibling sweep (class: a record becomes a reference, verifier input, export or prompt without the class gate)

| Path | Result |
|---|---|
| Index (`_project_snapshot_counted`, source evidence) | gated, skipped and counted; F3 test |
| Automatic bundles (`_gate_candidate`, `_validate_resolution`, blob re-read) | gated (attempt 1) |
| Curator freeze (`create_bundle`) | fixed (F1) |
| Explicit references (`reference_pipeline.py:156`) | must be a subset of `selected_entries`; class-denied records are never selected (reasoned, no change) |
| Export (`scripts/r3_e2e/knowledge_export.py`) | reads collector manifests, not store records; not applicable |
| Prompt input (`knowledge_candidates` in audit/VLM prompts) | no production producer (default `()`); not applicable |
| Retrieve API | curator-only output; selection is gated at freeze |
| Cloud | importer writes `send_to_cloud: denied`; four independent denials |

### Residuals

- `canonical_json_v1` keeps indexing the source locator and method (its text is the whole evidence document by definition); profiles serving imported knowledge use v3.
- Frontend `IndexStatus` type does not show `skippedRightsClass` yet (extra JSON field, no UI change).
- `reference_bundle_v1` has no per-projection skip counter (contract change); the narrowing is visible as selected entries vs projection.
- Ignored local profiles (`configs/**/*.local.yaml`, 19 named in the Sonnet review; none is a curator profile) need `text_projection` review before their next use with imported knowledge.
- Rule slip: the first progress note in this section was appended with a bash heredoc; later edits use Edit.

### Checks

- Tests (limiter, `-n 2`): `test_reference_bundles.py`, `test_knowledge_curator_review.py`, `test_knowledge_api.py`, `test_knowledge_infor_import.py`, `test_rights_classes.py`, `test_folded_lexical_retrieval.py`, `test_knowledge_text_projection.py`, `test_r3_gen_8gb_profile.py`, `test_knowledge_index.py`, `test_r3_depth_attempt3.py`: all passed (2 pre-existing symlink skips in `test_knowledge_index.py`).
- `ruff format --check`: "16 files already formatted"; `ruff check`: "All checks passed!"; mypy on 8 changed modules: "Success: no issues found in 8 source files".
- Mutants (scratch copy, `.tmp/r3-kb-import/mutants.py`, report `mutants-fix1.json`), 8 of 8 killed: F11 selection without `local_vlm`; F12 editor without `editor_reference`; F13 cloud verifier without `cloud_vlm`; F14 `create_bundle` refusal removed; F15 description back in the evidence document; F16 weight upper bound removed; F17 description bound ignores the v3 room; F18 manifest read-back drops the skip count.

### Configuration audit delta

| Item | Value | Class | Evidence |
|---|---|---|---|
| `knowledge.index.text_projection` in `r3-gen-8gb*.example.yaml` | `semantic_text_v3` | configurable | profile pin test, F-02 test |
| `MIN_LEXICAL_COLUMN_WEIGHT`, `MAX_LEXICAL_COLUMN_WEIGHT` | 0.01, 100.0 | protocol-bound (bm25 saturation and float underflow; profile chooses inside) | F6 refusal and bound tests |
| `max_v3_description_characters(MAX_CONCEPT_LABEL_CHARACTERS)` | 6120 | protocol-bound (v3 projection cap 8192 minus two labels, frames, line breaks) | F4 exact-fit test |
| `MAX_CONCEPT_LABEL_CHARACTERS` | 1024 | protocol-bound (existing `preferred_label` bound, now named once) | unchanged behaviour |
| `infor_import.max_description_characters` | 4096 committed; override 6120, refusal 6121 / 8192 | configurable | F4 tests |
| `skippedRightsClass`, manifest `skipped_rights_class` | count | protocol-bound (API/manifest field) | F5 tests |

### not_run

- Full suite: worktree rule (CI is canonical). Frontend tests: no frontend change. Hypothesis `explore` profile: no parser or grammar change in this round.

## Integration round (merge `0ecdac8b` of batch head `01af57fc`)

### Failures fixed

- Class: a new module imported by the correction path is missing from the hashed evidence manifests (`test_evidence_hash_scopes.py`, 15 cases). The branch adds two modules: `rights_classes.py` is in every top-scope closure, and `knowledge_infor_import.py` is reached only by the curator CLI (in no closure). `rights_classes.py` was added to `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (capacity-one and global-edit derive from it) and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`. The direct-import scopes (`gemini_smoke`, `embedding_live_smoke`) list `config.py` but not its imports, by design; they are unchanged.
- Broad delta set (LESSONS line 27) plus KB and every `configs/*.yaml` sweep, 122 files, limiter `-n 2`: 12490 passed, 60 failed, 50 errors. Triage:
  - 95 were transient `0xC0000142` (`STATUS_DLL_INIT_FAILED`) subprocess launches under load: bash, git, python, and `icacls` behind the PIN `.secrets` refusal. Rerunning those 8 files alone: 464 passed, 1 failed (baseline `test_driver_import_chokepoint`).
  - Baseline: `test_missing_object_placement` (11), `test_vlm_diagnostic_config` (1), `test_driver_import_chokepoint` (1), `test_image_generation[True]` (1).
  - `test_image_generation[False]` has the same cause as the baseline `[True]`: `scripts/qwen21_generation_smoke.py` reads `args.preflight_profile`, which the test namespace lacks. The branch changes neither file; this is a batch-head defect, not fixed here.

### Evidence scopes whose hash changes (dev requalifies FLUX.2 only, decision 280)

| Scope | Why | Recorded evidence now stale |
|---|---|---|
| flux-http, served, capacity-one, flux-global-edit, gemini-reference, qwen-http | closure gains `rights_classes.py`; 10 hashed modules changed, plus the 4 manifest modules | every `flux2-http-qualification.json`, `images-edit-qualification.json` (FLUX, Qwen, SDXL), `gemini-reference-influence.json`, `qwen21-http-qualification.json` under `runs/` |
| qwen-base, qwen-service | hash `qwen21_qualification.py`, which holds the HTTP list | every `qwen21-qualification.json`, `qwen21-service-concurrency.json` |
| embedding-live-smoke, gemini-smoke | hash `config.py` (+ `knowledge_runtime.py` for embedding) | every `embedding-live-smoke-v3.json`; Gemini smoke reports |
| flux-base, flux-service, sdxl-base, sdxl-service | no changed file | unchanged |

### Ignored local profiles (main checkout)

All 135 `configs/**/*.local.yaml` runtime profiles have `knowledge.index` and none declares the three keys now required: `lexical_form` (dev value `unicode61_v1`), `lexical_column_weights` (keys equal the form's columns, each 0.01-100) and `rights_class_uses` (`{}` for none). `text_projection` was already required. No local curator profile exists; a new one needs `rights_classes` and `infor_import`.

### Checks

- `ruff format --check` on the 4 changed modules: "4 files already formatted"; `ruff check`: "All checks passed!"; mypy: "Success: no issues found in 4 source files".
- Docs (decision 113, at acceptance): `configs/README.md` (required `knowledge.index` keys; curator import profile entry). `docs/knowledge-platform.md` and `docs/retrieval.md` were already current from fix round 1; the notes index was not touched.

### not_run

- Mutants: the change is a manifest list entry, which `test_closure_equality_rejects_mutated_manifest` already mutates (drop/add per scope).
- Full suite: worktree rule; Ubuntu CI is canonical.
