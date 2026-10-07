# Pre-Mortem Attack Catalogue: R3-P N3 Preservation Labels Ingestion & Scoring

**Author:** Pre-Mortem Author (Gemini 3.8 Flash high)  
**Task:** R3-P N3 — Ingesting the user-filled preservation labels CSV (`labels-filled.csv`) and scoring it (evidence binding gate)  
**Status:** Pre-implementation failure analysis  
**Target Schema & Package:** `bounded-drift-label-package-v3`, Package ID `56689ea2f4c045cab516249e70cfb723a9b1ed4c4f465b019220d26259210592` (36 items, 23 columns)

---

## 1. Executive Summary & Scope

In R3-P N3, the user returns `labels-filled.csv` containing preservation labels (`good`, `bad`, `unsure`) and free-text notes across 36 calibration candidates from 5 groups (`sdxl_composite` [9], `flux_native` [10], `qwen_native` [5], `global_relight` [3], `sdxl_native` [9]). Because this evidence determines the bounded-drift calibration thresholds (decision 159b), ingestion and scoring are high-risk evidence-binding gates.

A naive ingestion implementation would parse CSV rows as simple dictionary records and directly calculate threshold percentiles. Doing so creates acute attack surfaces: historical v2 quality label re-injection, metadata drift, cross-row candidate conflation, file tampering, spreadsheet type-mangling, and scoring leakage.

The catalogue below specifies every concrete attack vector, its failure mode under naive implementation, the fail-closed invariant preventing it, and the unit test proving enforcement.

---

## 2. Attack Catalogue

### Class 1: Identity and Binding

#### ATK-ID-01: Package ID Mismatch / Foreign Package Injection
- **Class:** Identity and binding
- **Concrete input:** A returned CSV containing 36 rows where column 23 is set to `0000000000000000000000000000000000000000000000000000000000000000` or the historical v2 package digest `f416056545e3a7c68e00fbe68ca200ff1c666c7ce206de35cbb2624c60adf1a5`.
- **Naive result:** Ingestion accepts the labels, linking ratings from an older or synthetic package to the v3 manifest.
- **Fail-closed invariant:** Tripartite package lock: every row's `package_id` must match `manifest["package_id"]` (`56689ea2...`), which in turn must equal `manifest["labels_csv_sha256"]` and the SHA-256 digest of the canonical unlabelled `labels.csv`.
- **Test:** `test_ingest_refuses_mismatched_package_id` (submits CSV with mutated `package_id`; asserts `CalibrationError("package_id does not match canonical manifest")`).

#### ATK-ID-02: Non-Label Metadata Drift / Column Tampering
- **Class:** Identity and binding
- **Concrete input:** Row `sdxl_composite-01` has its `split` column altered from `"calibration"` to `"test"`, or `edit_request` modified to an empty string.
- **Naive result:** Ingestion extracts only `(item_id, label)`, allowing tampered metadata to redefine split assignment or obscure edit provenance.
- **Fail-closed invariant:** Byte-for-byte non-label equality: for all rows, columns 0 through 19 (`item_id` through `split`) must match the canonical `labels.csv` exactly.
- **Test:** `test_ingest_refuses_tampered_non_label_metadata_columns` (parametrizes tampering across each of the 20 non-label columns; asserts `CalibrationError`).

#### ATK-ID-03: Question ID Swapping (Local on Global or Global on Local)
- **Class:** Identity and binding
- **Concrete input:** Row `global_relight-01` has `label_question` set to `outside-support-noticeable-change-v3`, or row `flux_native-01` has `label_question` set to `global-scene-identity-layout-v3`.
- **Naive result:** Scoring evaluates a whole-image relight with an outside-support local metric (which has no support mask) or scores a localized edit on whole-scene layout.
- **Fail-closed invariant:** Strict per-item question allowlist:
  $$\text{label\_question} = \begin{cases} \text{global-scene-identity-layout-v3} & \text{if } \text{global\_edit} = \text{"yes"} \\ \text{outside-support-noticeable-change-v3} & \text{if } \text{global\_edit} = \text{"no"} \end{cases}$$
- **Test:** `test_ingest_refuses_question_scope_mismatch` (swaps question ID on local and global items; asserts `CalibrationError`).

#### ATK-ID-04: Old v2 Quality Question ID Replay
- **Class:** Identity and binding
- **Concrete input:** A row contains `label_question = "overall-quality-v2"` or `label_question = "preservation-labels-v2"`.
- **Naive result:** Ingests legacy v2 quality judgements that evaluated general aesthetic satisfaction instead of localized pixel preservation.
- **Fail-closed invariant:** Explicit question ID registry validation against `manifest["label_questions"]`. Any unknown or superseded question ID fails closed.
- **Test:** `test_ingest_refuses_v2_and_unregistered_question_ids` (injects v2 question IDs; asserts `CalibrationError`).

#### ATK-ID-05: On-Disk Image Content Tampering (Modified Candidate PNG)
- **Class:** Identity and binding
- **Concrete input:** The file at `output_path` is replaced or modified on disk such that `sha256(read(output_path)) != output_sha256`.
- **Naive result:** Ingestion reads paths from the CSV and scores pixels that do not match the hashes verified at package generation time.
- **Fail-closed invariant:** Mandatory re-hash verification: before scoring, every referenced asset (`source_path`, `output_path`, `raw_path`, and `mask_path` when present) must be re-read and its SHA-256 verified against the corresponding `*_sha256` column.
- **Test:** `test_ingest_refuses_tampered_image_bytes` (alters 1 pixel in `output_path`; asserts `CalibrationError("output digest mismatch")`).

#### ATK-ID-06: Authorization Evidence Tampering (.blob)
- **Class:** Identity and binding
- **Concrete input:** The `.blob` file at `edit_request_evidence_path` is touched, corrupted, or replaced with another job's artifact.
- **Naive result:** Ingestion only checks image files, ignoring the provenance artifact that binds the edit request text.
- **Fail-closed invariant:** Ingestion re-reads `edit_request_evidence_path` and verifies its digest against `edit_request_evidence_sha256`.
- **Test:** `test_ingest_refuses_tampered_edit_request_evidence` (mutates `.blob` file; asserts `CalibrationError`).

#### ATK-ID-07: Historic v2 CSV Replay
- **Class:** Identity and binding
- **Concrete input:** The user returns the original attempt-3 `labels.csv` from `.tmp/r3p-labels/` (22 columns, package `f4160565...`, lacks `edit_request`, `label_question`, and `package_id`).
- **Naive result:** Ingestion parses columns positionally, shifting data into wrong fields or failing silently with default values.
- **Fail-closed invariant:** Exact 23-column header and package digest check: CSV header must match `CSV_COLUMNS + ("package_id",)`. Any v2 CSV fails closed immediately.
- **Test:** `test_ingest_rejects_v2_csv_file` (submits v2 CSV; asserts `CalibrationError("schema version or column mismatch")`).

#### ATK-ID-08: Duplicate Rows / Conflicting Label Injection
- **Class:** Identity and binding
- **Concrete input:** The CSV contains 37 lines with two copies of `flux_native-01`, one labelled `good` and one labelled `bad`.
- **Naive result:** Dictionary loading silently overwrites the first entry with the second, or positional zip-pairing misaligns subsequent rows.
- **Fail-closed invariant:** Bijection invariant: the set of `item_id`s in `labels-filled.csv` must be pairwise distinct and strictly equal to the 36 items in `manifest.json`.
- **Test:** `test_ingest_refuses_duplicate_item_ids` (duplicates row with conflicting labels; asserts `CalibrationError("duplicate item_id")`).

#### ATK-ID-09: Reordered / Shuffled Rows in CSV
- **Class:** Identity and binding
- **Concrete input:** The 36 rows are sorted alphabetically by `case` rather than the canonical manifest order.
- **Naive result:** Naive code iterating `zip(manifest.items, csv_rows)` applies labels to the wrong candidate images.
- **Fail-closed invariant:** Ingestion either enforces exact sequential row ordering matching `labels.csv` OR strictly joins records by validated `item_id`.
- **Test:** `test_ingest_handles_or_refuses_row_reordering_deterministically` (shuffles rows; asserts that labels bind to the correct `item_id` and never by row index).

#### ATK-ID-10: Cross-Row Candidate Conflation (`sdxl_native` vs `sdxl_composite`)
- **Class:** Identity and binding
- **Concrete input:** Items `sdxl_composite-01` and `sdxl_native-01` share case `C01`, `source_sha256`, and `raw_sha256`. A naive cache deduplicates by `raw_sha256`.
- **Naive result:** The composite candidate is scored with the raw candidate's metrics, or the native raw is scored using composite final labels, masking edge drift and corrupting the comparison.
- **Fail-closed invariant:** Quadruple candidate identity: an item is uniquely identified by `(item_id, route, role, output_sha256)`. Deduplication must never key solely on `(case, raw_sha256)`.
- **Test:** `test_ingest_distinguishes_shared_raw_between_composite_and_native` (verifies distinct evaluations for `sdxl_composite` and `sdxl_native`).

---

### Class 2: CSV and Unicode Parsing

#### ATK-CSV-01: UTF-8 Byte Order Mark (BOM) Ingestion
- **Class:** CSV and Unicode parsing
- **Concrete input:** The file starts with `\xef\xbb\xbfitem_id,group,...` (produced when user re-saves CSV in Excel on Windows).
- **Naive result:** `csv.DictReader` parses the first column name as `\ufeffitem_id`. Lookups for `row["item_id"]` throw `KeyError` or fail string equality checks against the manifest.
- **Fail-closed invariant:** The file is decoded with `utf-8-sig` to transparently strip BOM while validating UTF-8 compliance, or rejects BOM with a deterministic diagnostic.
- **Test:** `test_ingest_handles_utf8_bom` (prepends BOM to valid CSV; asserts successful ingestion with identical digests).

#### ATK-CSV-02: CRLF Line Endings Tainting the Final Column (`package_id\r`)
- **Class:** CSV and Unicode parsing
- **Concrete input:** Lines end in `\r\n`.
- **Naive result:** If parsed without `newline=""`, the trailing `package_id` retains `\r`, resulting in `56689ea2...\r`, failing the 64-hex lowercase digest check.
- **Fail-closed invariant:** Ingestion opens files with standard `open(..., newline="", encoding="utf-8-sig")` and asserts `len(package_id) == 64` and `package_id.isalnum()`.
- **Test:** `test_ingest_handles_crlf_without_tainting_package_id` (converts all line endings to `\r\n`; asserts clean 64-hex `package_id`).

#### ATK-CSV-03: Unquoted Commas in Free-Text Notes
- **Class:** CSV and Unicode parsing
- **Concrete input:** `note = Noticeable shift, especially on edge, but acceptable` without wrapping quotes.
- **Naive result:** Row splits into 25 columns; fields shift right, causing `package_id` to receive arbitrary text and failing with column mismatch.
- **Fail-closed invariant:** RFC 4180 parsing compliance; every row must yield exactly 23 fields. Malformed unquoted lines fail closed on parse.
- **Test:** `test_ingest_refuses_malformed_unquoted_commas` (injects unquoted comma; asserts `CalibrationError`).

#### ATK-CSV-04: Embedded Newlines in Multi-Line Notes
- **Class:** CSV and Unicode parsing
- **Concrete input:**
  ```text
  sdxl_composite-01,...,good,"Noticeable drift on hat brim.\r\nSubject looks shifted.",56689ea2...
  ```
- **Naive result:** A naive line-by-line reader (`for line in f:` or `.splitlines()`) splits this into two lines, breaking row counts and parsing line 2 as an invalid record.
- **Fail-closed invariant:** RFC 4180 multiline CSV parsing via `csv.reader` / `csv.DictReader`. Total records parsed must equal exactly 36.
- **Test:** `test_ingest_parses_multiline_embedded_newlines` (embeds CRLF and LF inside notes; asserts exactly 36 records parsed with intact note content).

#### ATK-CSV-05: Spreadsheet Boolean Coercion (`"no"` $\to$ `FALSE`, `"yes"` $\to$ `TRUE`)
- **Class:** CSV and Unicode parsing
- **Concrete input:** Opening in Excel converts `global_edit="no"` to `global_edit="FALSE"` and `held_out_3_seen="yes"` to `held_out_3_seen="TRUE"`.
- **Naive result:** Non-label column validation compares strings and fails, OR naive boolean coercion (`bool("FALSE") == True`) misclassifies `global_edit` as True, switching local items to global questions!
- **Fail-closed invariant:** Strict literal validation: `global_edit` must be strictly in `{"yes", "no"}` and `held_out_3_seen` strictly in `{"yes", "no"}`. Any spreadsheet token (`"FALSE"`, `"TRUE"`) is rejected with a clear error instructing raw CSV preservation.
- **Test:** `test_ingest_refuses_spreadsheet_boolean_tokens` (injects `FALSE` and `TRUE`; asserts `CalibrationError`).

#### ATK-CSV-06: Spreadsheet Hex Truncation and Scientific Notation Conversion
- **Class:** CSV and Unicode parsing
- **Concrete input:** Excel interprets a SHA-256 hash starting with `0e` (e.g. `0e384729...`) as floating-point scientific notation, formatting it as `0.00E+00`, or drops leading zeroes.
- **Naive result:** Hash strings are corrupted, failing image re-verification.
- **Fail-closed invariant:** Regex validation on all hash fields: `^[0-9a-f]{64}$`. Any scientific notation or non-64-hex string fails closed.
- **Test:** `test_ingest_refuses_scientific_notation_hashes` (replaces hash with `0.00E+00`; asserts `CalibrationError`).

#### ATK-CSV-07: CSV Formula Injection (DDE) in Note or Label
- **Class:** CSV and Unicode parsing
- **Concrete input:** `note = "=cmd|' /C calc'!A0"` or `note = "+@SUM(1,2)"` or `label = "=good"`.
- **Naive result:** Formula is executed if downstream tools re-export to Excel, or naive stripping changes note text and invalidates file hashes.
- **Fail-closed invariant:** Inert string handling: note text is treated as raw data, never evaluated. If written to spreadsheets, leading `[=+\-@]` must be prefixed with a single quote. `label` must strictly match `{"good", "bad", "unsure"}` (rejecting `=good`).
- **Test:** `test_ingest_rejects_formula_in_label_and_inertially_stores_note` (verifies formula in label is refused and formula in note is stored inertly).

#### ATK-CSV-08: Case and Whitespace Taint in Labels
- **Class:** CSV and Unicode parsing
- **Concrete input:** `label = "Good"`, `"GOOD"`, `"good "`, `" bad\t"`, or `"\tunsure\r"`.
- **Naive result:** Case-sensitive equality `if label == "good"` fails silently, treating `"Good "` as neither good nor bad and dropping it from calibration.
- **Fail-closed invariant:** Strict closed enumeration: `label` must be exactly one of `{"good", "bad", "unsure"}`. Leading or trailing whitespace is disallowed and fails closed.
- **Test:** `test_ingest_refuses_unnormalized_label_whitespace_and_case` (parametrizes `"Good"`, `" good"`, `"bad\n"`; asserts `CalibrationError`).

---

### Class 3: File and Platform

#### ATK-PLAT-01: Path Traversal via Relative Paths
- **Class:** File and platform
- **Concrete input:** CSV contains `output_path = "../../../etc/passwd"` or `..\..\..\windows\system32\calc.exe`.
- **Naive result:** Ingestion attempts to read files outside the project workspace root, violating Rule 6.
- **Fail-closed invariant:** Path containment gate: every path is resolved against `project_root` and must satisfy `path.resolve().is_relative_to(project_root.resolve())`.
- **Test:** `test_ingest_refuses_path_traversal_outside_root` (injects relative traversal path; asserts `CalibrationError`).

#### ATK-PLAT-02: Reparse Point / Symlink Traversal Outside Workspace
- **Class:** File and platform
- **Concrete input:** An image path resolves to a symlink or Windows directory junction pointing outside the workspace.
- **Naive result:** Reads external files, potentially bypassing access policies or introducing unstable external dependencies.
- **Fail-closed invariant:** Verification that the resolved path is a regular file (`is_file()`) within `<project_root>` with zero traversing symlinks/junctions outside the allowed root.
- **Test:** `test_ingest_refuses_symlink_pointing_outside_root` (creates symlink pointing outside root; asserts `CalibrationError`).

#### ATK-PLAT-03: Windows vs Linux Path Separator Drift
- **Class:** File and platform
- **Concrete input:** The CSV has paths stored with Windows backslashes: `runs\r2-editor-comparison\wp8-final-e\...`.
- **Naive result:** String comparison against canonical `labels.csv` (which uses `/`) fails, rejecting valid Windows runs; or converting them changes the file hash.
- **Fail-closed invariant:** Canonical POSIX path storage: in the CSV, all paths MUST use forward slashes `/`. The ingestion path resolver normalizes to native OS paths via `Path(root / Path(posix_path))` strictly at file read time, keeping CSV string equality intact.
- **Test:** `test_ingest_enforces_posix_separators_in_csv_while_reading_on_windows` (verifies POSIX strings are read cleanly on Windows).

#### ATK-PLAT-04: Missing Referenced Image File on Disk
- **Class:** File and platform
- **Concrete input:** An asset path in `runs/` has been deleted or moved.
- **Naive result:** `FileNotFoundError` crashes execution ungracefully midway, or the row is skipped and marked unlabelled.
- **Fail-closed invariant:** Atomic preflight check: before scoring starts, existence and digest of all referenced files across all 36 rows must be verified. A single missing file fails the entire ingestion transaction.
- **Test:** `test_ingest_refuses_missing_referenced_file` (deletes one mask file; asserts `CalibrationError` before any metric is computed).

#### ATK-PLAT-05: Global Relight Null Mask Path Crash
- **Class:** File and platform
- **Concrete input:** Items in group `global_relight` have `mask_path = ""` and `mask_sha256 = ""`.
- **Naive result:** Naive loop calls `_read_verified(root / row["mask_path"], row["mask_sha256"])`, trying to open `root` as a file or crashing on empty hash.
- **Fail-closed invariant:** Conditional mask validation: if `global_edit == "yes"`, `mask_path` and `mask_sha256` must be empty strings and are skipped during file verification. If `global_edit == "no"`, `mask_path` and `mask_sha256` are required.
- **Test:** `test_ingest_handles_empty_global_mask_path_correctly` (verifies global rows pass file verification without attempting to read empty mask paths).

---

### Class 4: Scoring

#### ATK-SCORE-01: Held-Out Calibration Sample Leaked into Test Split
- **Class:** Scoring
- **Concrete input:** A row's `held_out_3_seen` is changed to `"no"` and `split` is changed to `"test"`.
- **Naive result:** The sample is included in a future test split evaluation, violating the pre-registration protocol (Attempt 3 Pre-registration Rule 2: all 36 WP8 items were seen by run 3 and can only be used for calibration).
- **Fail-closed invariant:** Held-out calibration immutability: for all 36 items, `held_out_3_seen` must be `"yes"` and `split` must be `"calibration"`. Any item with `held_out_3_seen == "yes"` is permanently barred from test split membership.
- **Test:** `test_scoring_refuses_held_out_items_in_test_split` (attempts to score calibration-flagged item under test split; asserts `CalibrationError`).

#### ATK-SCORE-02: Global Relight Contaminated into Local Threshold Derivation
- **Class:** Scoring
- **Concrete input:** All 36 rows are passed together into `derive_thresholds`.
- **Naive result:** Global relights (which have scene-wide illumination shifts) produce massive outside-support difference scores, blowing out local tolerance thresholds or failing local checks.
- **Fail-closed invariant:** Strict scope partitioning: `global_relight` items (`route == "*"`, `role == "global_raw"`) must be partitioned out and scored strictly on global scene identity, never feeding into local drift or seam threshold derivations.
- **Test:** `test_scoring_isolates_global_relight_from_local_threshold_derivation` (asserts that global metrics never appear in local threshold derivations).

#### ATK-SCORE-03: Unsure Label Misinterpretation
- **Class:** Scoring
- **Concrete input:** A route has 5 `good`, 3 `bad`, and 2 `unsure` items.
- **Naive result:** `unsure` items are counted in the denominator ($5 / 10 = 50\%$, failing the route) or treated as `bad` ($5 \text{ good}, 5 \text{ bad}$).
- **Fail-closed invariant:** Unsure exclusion invariant: per Pre-registration step 1 and instruction 6, items with `label == "unsure"` are completely excluded from threshold derivation and agreement rates. They are recorded in an audit counter and never enter the numerator or denominator of calibration separation.
- **Test:** `test_scoring_excludes_unsure_labels_from_threshold_derivation` (asserts identical thresholds whether `unsure` rows are present or omitted).

#### ATK-SCORE-04: Route Calibration Approval Below Pre-Registered Sample Minimums
- **Class:** Scoring
- **Concrete input:** The user labels `qwen_native` (5 items) as 4 `good` and 1 `bad`. An implementation attempts to derive thresholds for `qwen_native`.
- **Naive result:** Thresholds are derived on 4 goods and 1 bad, declaring Qwen native calibrated despite violating the pre-registered floor of at least 5 real goods and at least 3 bads.
- **Fail-closed invariant:** Pre-registration Rule 4 gate: calibration is only computed for routes satisfying:
  $$\text{good\_count} \ge 5 \quad \text{and} \quad \text{bad\_count} \ge 3$$
  Routes not meeting this threshold receive no thresholds and stay `pixel_exact` / review-only.
- **Test:** `test_scoring_refuses_route_below_minimum_counts` (provides 4 goods and 2 bads; asserts route is flagged `insufficient_sample` and remains `pixel_exact`).

#### ATK-SCORE-05: Degenerate One-Sided Distribution (Zero Goods or Zero Bads)
- **Class:** Scoring
- **Concrete input:** A route has 6 `good` and 0 `bad` labels.
- **Naive result:** In `_place()`, `nearest_bad` is `None`; threshold defaults to vacuous headroom without separation against bads, or raises an unhandled `CalibrationError("no known-good value")`.
- **Fail-closed invariant:** Distribution completeness check: derivation requires non-empty sets for both good and bad samples. A one-sided distribution aborts derivation and leaves the route `pixel_exact`.
- **Test:** `test_scoring_refuses_derivation_with_zero_bads_or_zero_goods` (submits 6 goods and 0 bads; asserts clean fallback to `pixel_exact` without uncaught exceptions).

#### ATK-SCORE-06: Resubstitution Violation Silent Pass
- **Class:** Scoring
- **Concrete input:** Derived thresholds allow 1 labelled bad to pass, or refuse 1 labelled good.
- **Naive result:** Scoring accepts partial separation (e.g. 8/9 agreement) and adopts the threshold profile.
- **Fail-closed invariant:** Complete resubstitution separation invariant (Pre-registration Rule 4): resubstitution agreement on the calibration set must be 100% (every good passes, every bad is refused). Any disagreement rejects threshold adoption for that route.
- **Test:** `test_scoring_rejects_thresholds_if_resubstitution_has_disagreement` (injects a bad sample that falls within the good distribution; asserts calibration failure and retention of `pixel_exact`).

---

### Class 5: Failure Paths

#### ATK-FAIL-01: Truncated / Partial CSV (Fewer than 36 Rows)
- **Class:** Failure paths
- **Concrete input:** The CSV contains only 20 rows due to an interrupted download or accidental line deletion.
- **Naive result:** Scoring proceeds on the partial set, silently calibrating some routes while leaving others unmeasured.
- **Fail-closed invariant:** Exact cardinality invariant: `len(csv_rows) == 36`. Any partial file fails closed immediately.
- **Test:** `test_ingest_refuses_partial_csv` (submits 35 rows; asserts `CalibrationError("expected 36 rows, found 35")`).

#### ATK-FAIL-02: Missing / Blank Labels for Skipped Items
- **Class:** Failure paths
- **Concrete input:** Row `flux_native-04` has `label = ""` and `note = ""`.
- **Naive result:** Empty string is treated as `unsure` or fails midway through execution.
- **Fail-closed invariant:** Completeness invariant: every row must have an explicit label in `{"good", "bad", "unsure"}`. Blank labels cause immediate refusal with an itemized list of unlabelled items.
- **Test:** `test_ingest_refuses_empty_labels_with_item_list` (submits CSV with 2 blank labels; asserts `CalibrationError` naming the missing `item_id`s).

#### ATK-FAIL-03: Extra Columns or Column Injection
- **Class:** Failure paths
- **Concrete input:** The header contains `...,package_id,user_score` or has an extra trailing comma `,`.
- **Naive result:** Trailing empty column creates a 24th field, causing index mismatches or unvalidated data persistence.
- **Fail-closed invariant:** Strict column schema matching: the header must contain exactly the 23 recognized columns in exact order. Any extra column fails closed.
- **Test:** `test_ingest_refuses_extra_columns` (appends `,extra_col` to header; asserts `CalibrationError("unexpected columns")`).

#### ATK-FAIL-04: Empty CSV / Header-Only File
- **Class:** Failure paths
- **Concrete input:** A file containing 0 bytes or only the header row.
- **Naive result:** Unhandled `StopIteration` or zero-division errors during metric aggregation.
- **Fail-closed invariant:** Explicit non-empty check before CSV parsing.
- **Test:** `test_ingest_refuses_empty_file` (submits 0-byte file; asserts `CalibrationError("empty CSV file")`).

---

## 3. The 5 Most Important Invariants

1. **Tripartite Package & Integrity Binding:**
   Every row's `package_id` must match `manifest.json["package_id"]` (`56689ea2...`), which must equal `manifest.json["labels_csv_sha256"]` and the SHA-256 digest of the unlabelled canonical `labels.csv`. Historical v2 packages (`f4160565...`) and mismatched digests fail closed immediately.
2. **20-Column Non-Label Exact Match:**
   Columns 0 through 19 (`item_id` through `split`) in every row of `labels-filled.csv` must be identical to the canonical `labels.csv`. No field drift, split re-assignment, or metadata modification is permitted.
3. **Exhaustive On-Disk File Digest Verification:**
   Every referenced asset path (`source_path`, `output_path`, `raw_path`, `edit_request_evidence_path`, and `mask_path` when present) must be verified to exist within `<project_root>` (no symlink or path traversal outside root) and its SHA-256 digest must match the recorded hash.
4. **Strict Scope-Question Binding & Global Isolation:**
   Local items (`global_edit == "no"`) must strictly carry question `outside-support-noticeable-change-v3`; global items (`global_edit == "yes"`) must strictly carry question `global-scene-identity-layout-v3`. Global relight items must be strictly isolated from local route calibration.
5. **Pre-Registration Sample Floor & Resubstitution Gate:**
   Items with `label == "unsure"` are excluded from threshold derivation. A route is admitted to calibration if and only if it has $\ge 5$ goods and $\ge 3$ bads, and achieves $100\%$ resubstitution separation. Any failure keeps the route at `pixel_exact` / review-only.

---

## 4. Flaws Identified in the N3 Definition

Reviewing the task specifications across `TASK_AND_REPORT.md` (lines 1093, 1187), Note N057, and `bounded_drift_realdata.py` reveals several underspecified requirements and potential deadlocks:

### Flaw F1: Asymmetry in Column Count Between `labels.csv` and `labels-filled.csv`
- **Severity:** **P1** (High — Will cause all valid user exports to fail if implemented naively)
- **Description:**
  `labels.csv` generated by `bounded_drift_realdata.py` has **22 columns** (`CSV_COLUMNS`, lines 95–118).
  When exported from the web page (`contact_sheet_html`, line 1175), JavaScript appends `package_id`:
  `const exported = columns.concat(["package_id"]);`
  producing a returned CSV with **23 columns**.
  The N3 definition states: *"non-label columns must equal `labels.csv`"*.
  If an implementation checks non-label columns by comparing the entire column sets of the two files, it will immediately fail because `package_id` exists in `labels-filled.csv` but is absent in `labels.csv`.
- **Remediation:** The N3 specification must clarify that non-label columns are defined as the 20 columns `item_id` through `split`, column 23 (`package_id`) is validated separately against `manifest.json["package_id"]`, and columns 21–22 (`label`, `note`) are the user input fields.

---

### Flaw F2: Omission of Authorization Evidence and Null Mask Handling in File Verification
- **Severity:** **P2** (Medium — Incomplete tamper resistance and potential crash on global items)
- **Description:**
  The N3 definition states: *"every image file must still match its digest"*.
  This leaves two dangerous edge cases:
  1. `edit_request_evidence_path` (.blob) is not an image file. If the validator only checks image files (source, output, mask, raw), authorization provenance is left unverified.
  2. For `global_relight` rows, `mask_path` and `mask_sha256` are empty strings (`""`). A naive file verifier checking all path columns will attempt to open the empty path as a file and crash.
- **Remediation:** Explicitly define the asset verification set as:
  $$\{\text{source\_path}, \text{output\_path}, \text{raw\_path}, \text{edit\_request\_evidence\_path}\} \cup (\{\text{mask\_path}\} \text{ if not global else } \emptyset)$$

---

### Flaw F3: Ambiguity on Blank / Skipped Labels
- **Severity:** **P2** (Medium — Risk of partial calibration)
- **Description:**
  The export script outputs `label: ""` for items the user skipped.
  The N3 definition states: *"labels are good, bad or unsure; note is free text"*, but does not specify whether a CSV containing blank labels should:
  (a) Fail closed and reject ingestion until all 36 items are explicitly labelled;
  (b) Treat blank labels as `unsure`;
  (c) Calibrate on whatever is labelled.
  Allowing (c) would silently violate balanced calibration requirements without alerting the operator.
- **Remediation:** Mandate option (a): fail closed if any row has `label == ""`, requiring the user to explicitly designate unresolved items as `unsure`.

---

### Flaw F4: Pre-Registration Sample Floor Deadlock for Qwen and Global Relight
- **Severity:** **P2** (Medium — Pipeline deadlock if not handled per-route)
- **Description:**
  Pre-registration Rule 4 requires at least 5 goods and 3 bads per route to calibrate.
  The package contains only 5 `qwen_native` items and 3 `global_relight` items.
  `global_relight` can never reach 5 goods. `qwen_native` cannot reach 3 real bads from 5 items (and its raw candidates currently fail the 2 px alignment tolerance).
  If N3 treats calibration as an all-or-nothing pipeline across all groups, the pipeline will deadlock.
- **Remediation:** The scoring specification must explicitly handle `qwen_native` and `global_relight` as deferred/uncalibrated routes, recording them as `insufficient_sample / review_only` while permitting `sdxl_composite` and `flux_native` to proceed to calibration independently.

---

### Flaw F5: Missing Output Report Contract and Schema Version
- **Severity:** **P3** (Low — Protocol integration defect)
- **Description:**
  The N3 definition specifies ingestion rules but defines no machine-readable output contract (JSON schema, report filename, directory location, or required status codes). Downstream agents will lack an immutable schema to consume scoring results.
- **Remediation:** Define schema `bounded-drift-scoring-report-v1` written create-only to `.tmp/calibration/r3p-n3-scoring-report.json`, recording per-route counts, agreement matrices, resubstitution outcomes, and derived thresholds.

