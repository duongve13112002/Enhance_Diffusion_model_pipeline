> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review: R3-KB-IMPORT P2a

**Review Subject:** R3-KB-IMPORT P2a (`commit b46ecc6a` on base `f5e1e16b`)  
**Reviewer:** Independent Cross-Family Reviewer (Gemini, single pass)  
**Risk Level:** High-risk (Authorization, Evidence Binding, Lexical Retrieval, Rights Class Isolation)  
**Execution Environment:** CPU/Reasoning only (no terminal execution or code running)

---

## Executive Summary

Change `R3-KB-IMPORT P2a` implements folder-based ingestion of user keyword-description pairs and raster images into knowledge-curator drafts, introduces the `ReferenceConcept.description` field, defines rights class `rnd_noncommercial` governed by profile-level `rights_class_uses`, and provides diacritic-folded Vietnamese FTS5 retrieval via `exact_folded_vi_v1`.

The architecture enforces strict fail-closed authorization boundaries: imported records are pinned to draft lifecycle state, cannot be approved without an external human curator PIN (with explicit self-approval bans), and `rnd_noncommercial` assets are quarantined from cloud egress at both ingress and runtime. Furthermore, payload hashing maintains strict backward-compatibility for legacy concepts.

However, the change **fails verification due to a blocking P1 retrieval defect**:
In the committed experiment profiles ([`r3-gen-8gb.example.yaml`](configs/evaluation/r3-gen-8gb.example.yaml#L1608) and [`r3-gen-8gb-correction.example.yaml`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1614)), the knowledge index setting was retained as `text_projection: canonical_json_v1` rather than migrating to [`semantic_text_v3`](src/image_correction/knowledge_text_projection.py#L65). Under `canonical_json_v1`, multiline descriptions serialized into SQLite FTS5 suffer token corruption: JSON escape sequences for newlines (`\n`) cause the SQLite FTS5 `unicode61` tokenizer to treat `\` as punctuation and concatenate `n` with the subsequent word (e.g. `\nCó` becomes token `nco`). This causes legitimate user queries against multiline imported concepts to return 0 hits in the committed evaluation profiles. This defect was compounded by an over-restrictive unit test in [`test_knowledge_text_projection.py`](tests/unit/test_knowledge_text_projection.py#L1021) that explicitly forbade profiles from setting `semantic_text_v3`.

---

## Findings Matrix

| ID | Severity | File & Line | Bug Class | Short Description |
|---|---|---|---|---|
| **F-01** | **P1 (Blocking)** | [`configs/evaluation/r3-gen-8gb.example.yaml:1608`](configs/evaluation/r3-gen-8gb.example.yaml#L1608)<br>[`configs/evaluation/r3-gen-8gb-correction.example.yaml:1614`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1614)<br>[`src/image_correction/knowledge_index.py:481-489`](src/image_correction/knowledge_index.py#L481-L489) | Tokenizer Boundary Collision / Lexical Serialization Leakage | `canonical_json_v1` newline escape token corruption (`\n<word>` -> `n<word>`) active in committed R3 evaluation profiles, breaking retrieval on multiline descriptions. |
| **F-02** | **P2** | [`tests/unit/test_knowledge_text_projection.py:1021-1033`](tests/unit/test_knowledge_text_projection.py#L1021-L1033) | Fragile/Over-restrictive Test Assertion | Profile consistency test hardcodes `assert index["text_projection"] == "canonical_json_v1"`, blocking migration to [`semantic_text_v3`](src/image_correction/knowledge_text_projection.py#L65). |
| **F-03** | **P3** | [`src/image_correction/knowledge_infor_import.py:461`](src/image_correction/knowledge_infor_import.py#L461)<br>[`src/image_correction/knowledge_index.py:481-489`](src/image_correction/knowledge_index.py#L481-L489) | Information Leakage in Index Projection | `source_locator` URN exposes raw folder directory names into `evidence_document` which become searchable tokens under `canonical_json_v1`. |

---

## Detailed Findings

### Finding F-01: FTS5 Newline Escape Token Corruption under `canonical_json_v1` in Committed Experiment Profiles (P1 - Blocking)

- **Severity:** P1 (Blocking)
- **File and Line:**
  - [`configs/evaluation/r3-gen-8gb.example.yaml:1608`](configs/evaluation/r3-gen-8gb.example.yaml#L1608)
  - [`configs/evaluation/r3-gen-8gb-correction.example.yaml:1614`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1614)
  - [`src/image_correction/knowledge_index.py:481-489`](src/image_correction/knowledge_index.py#L481-L489)
- **Bug Class:** Tokenizer Boundary Collision / Lexical Serialization Leakage
- **Root Cause:**
  When `text_projection: canonical_json_v1` is active, the knowledge index builds `searchable_text` by serializing the record's [`evidence_document`](src/image_correction/knowledge_index.py#L481) via [`canonical_json_bytes()`](src/image_correction/knowledge_contracts.py#L125). In JSON serialization, any newline character (`0x0A`) present in a concept's `description` is encoded as the two-character ASCII sequence `\n`.
  SQLite FTS5's default `unicode61` tokenizer treats backslash `\` as punctuation (splitting on it), but treats ASCII `n` (category `Ll`) as an alphanumeric token character. Because there is no whitespace separating `\n` from the following word, the tokenizer groups `n` with the subsequent word into a single token.
  The retrieval engine ([`lexical_match_expression`](src/image_correction/reference_retrieval.py#L909)) extracts user query tokens using the regex pattern `r"\w+"`, searching for words as standalone tokens. Consequently, the first word on any subsequent line in a multiline description is permanently unsearchable.
  While [`semantic_text_v3`](src/image_correction/knowledge_text_projection.py#L65) was implemented specifically to eliminate this hazard by formatting fields as space-separated text, the committed R3 experiment profiles were left with `text_projection: canonical_json_v1`.
- **Sibling Sweep:**
  - Checked [`configs/dev.yaml`](configs/dev.yaml#L231) and [`configs/test.yaml`](configs/test.yaml): Both also specify `text_projection: canonical_json_v1`.
  - Checked [`tests/fixtures/infor_import/banh_bot_loc/infor.txt`](tests/fixtures/infor_import/banh_bot_loc/infor.txt): Line 3 begins with `Có loại gói lá chuối...`.
- **Reasoning Path & Concrete Input:**
  1. Record imported from [`tests/fixtures/infor_import/banh_bot_loc/infor.txt`](tests/fixtures/infor_import/banh_bot_loc/infor.txt).
  2. Description contains: `"Bánh bột lọc nhân tôm thịt.\nCó loại gói lá chuối..."`.
  3. Under `canonical_json_v1`, the serialized evidence document contains:
     `"description":"Bánh bột lọc nhân tôm thịt.\\nCó loại gói lá chuối..."`.
  4. FTS5 `unicode61` tokenizes `\\nCó` into token `nCó` (which folds to `nco` in column `folded_text`).
  5. User queries for `"Có"` or `"co"`. Query token extracted is `"co"`.
  6. FTS5 executes `exact_folded_fts MATCH 'exact_text: "co" OR folded_text: "co"'`.
- **Observed vs. Expected:**
  - *Observed:* 0 hits returned because the indexed token is `nco`.
  - *Expected:* Hit returned with match on the description text.
- **Minimal Fix:**
  1. Update [`configs/evaluation/r3-gen-8gb.example.yaml:1608`](configs/evaluation/r3-gen-8gb.example.yaml#L1608) and [`configs/evaluation/r3-gen-8gb-correction.example.yaml:1614`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1614):
     ```yaml
     knowledge_index:
       text_projection: semantic_text_v3
     ```
  2. Update unit test assertions in [`test_r3_gen_8gb_profile.py`](tests/unit/test_r3_gen_8gb_profile.py#L177) to reflect `text_projection="semantic_text_v3"`.

---

### Finding F-02: Hardcoded Test Constraint Forbids Profiles from Adopting `semantic_text_v3` (P2)

- **Severity:** P2
- **File and Line:** [`tests/unit/test_knowledge_text_projection.py:1021-1033`](tests/unit/test_knowledge_text_projection.py#L1021-L1033)
- **Bug Class:** Fragile / Over-restrictive Test Assertion
- **Root Cause:**
  [`test_every_committed_profile_with_a_knowledge_index_names_the_projection`](tests/unit/test_knowledge_text_projection.py#L1021) iterates through all committed profiles in `configs/` and enforces:
  ```python
  assert index["text_projection"] == "canonical_json_v1", path.name
  ```
  This assertion caused the implementer to leave `canonical_json_v1` in the R3 evaluation profiles (as recorded in `notes/R3_KB_IMPORT_TASK.md:301`), directly perpetuating Finding F-01.
- **Sibling Sweep:**
  - [`tests/unit/test_r3_gen_8gb_profile.py:177`](tests/unit/test_r3_gen_8gb_profile.py#L177): Explicitly checks `assert config.knowledge_index.text_projection == "canonical_json_v1"`.
- **Reasoning Path:**
  A profile cannot be updated to the non-corrupting projection `semantic_text_v3` without immediately failing `pytest tests/unit/test_knowledge_text_projection.py`.
- **Observed vs. Expected:**
  - *Observed:* Test fails if any profile sets `text_projection: semantic_text_v3`.
  - *Expected:* Test validates that `text_projection` is one of the supported projections (e.g. `{"canonical_json_v1", "semantic_text_v3"}`).
- **Minimal Fix:**
  In [`tests/unit/test_knowledge_text_projection.py:1028`](tests/unit/test_knowledge_text_projection.py#L1028), change the assertion to:
  ```python
  assert index["text_projection"] in {"canonical_json_v1", "semantic_text_v3"}, path.name
  ```

---

### Finding F-03: Metadata URN Directory Name Leaked into Search Tokens under `canonical_json_v1` (P3 - Non-blocking Note)

- **Severity:** P3
- **File and Line:**
  - [`src/image_correction/knowledge_infor_import.py:461`](src/image_correction/knowledge_infor_import.py#L461)
  - [`src/image_correction/knowledge_index.py:481-489`](src/image_correction/knowledge_index.py#L481-L489)
- **Bug Class:** Information Leakage in Index Projection
- **Root Cause:**
  When records are imported, the directory name is encoded into `source_locator` as `urn:infor-import:{urllib.parse.quote(folder.name)}`.
  Under `canonical_json_v1`, the full evidence document (including `source_locator`) is indexed into `searchable_text`.
  If a folder name contains terms that are not part of the user's explicit keyword or description (for instance, internal folder naming conventions or typos), those terms become indexed tokens.
- **Observed vs. Expected:**
  - *Observed:* Folder path components become indexed search tokens under `canonical_json_v1`.
  - *Expected:* Only curated textual fields (keyword, aliases, description, tags) contribute to search tokens. (This is correctly achieved under `semantic_text_v3`).
- **Minimal Fix:**
  Migrate index configuration to `semantic_text_v3` (resolves both F-01 and F-03).

---

## Detailed Invariant Audit & Verification

### 1. Approval and Pinning Bypass (INV-DRAFT, INV-RIGHTS)
**Requirement:** Confirm zero path where an imported record becomes approved or pinned without user action.

- **Ingress Layer ([`knowledge_infor_import.py:449`](src/image_correction/knowledge_infor_import.py#L449)):**
  [`_build_records()`](src/image_correction/knowledge_infor_import.py#L432) constructs records with:
  ```python
  lifecycle_state=KnowledgeLifecycleState.DRAFT,
  review=KnowledgeReviewMetadata(
      state=KnowledgeReviewState.PENDING_REVIEW,
      reviewed_by=None,
      reviewed_at=None,
      notes=f"infor import: {folder.name}",
  )
  ```
- **Curator Import Layer ([`knowledge_curator_import.py:723, 1482`](src/image_correction/knowledge_curator_import.py#L723)):**
  [`execute_import()`](src/image_correction/knowledge_curator_import.py#L1439) enforces [`_require_drafts_only()`](src/image_correction/knowledge_curator_import.py#L1479), asserting that every record has `lifecycle_state == KnowledgeLifecycleState.DRAFT` and `review.state == KnowledgeReviewState.PENDING_REVIEW`. Writing directly to approved storage is impossible through this interface.
- **Index Gate ([`knowledge_index.py:858`](src/image_correction/knowledge_index.py#L858)):**
  [`_is_active_approved()`](src/image_correction/knowledge_index.py#L416) strictly requires:
  `record.lifecycle_state == KnowledgeLifecycleState.APPROVED and record.review.state == KnowledgeReviewState.APPROVED and not record.lifecycle_flags.deprecated`.
  Draft records are completely invisible to index snapshots.
- **Curator Review Identity Check ([`knowledge_curator_review.py:102`](src/image_correction/knowledge_curator_review.py#L102)):**
  Curator approval requires [`check_curator_identity()`](src/image_correction/knowledge_curator_review.py#L90), which verifies:
  1. A non-empty `--curator-pin` argument.
  2. Non-agent identity (`curator_id` cannot start with `agent:`, `bot:`, `import:`, or `system:`).
  3. Strict self-approval ban: `curator_id != record.provenance.created_by`. Because `created_by` is set to `importer_id` (e.g. `importer:infor-cli`), an automated pipeline cannot self-approve records.
- **Conclusion:** **PASSED.** No path exists for automated or uncurated approval or pinning.

---

### 2. Rights Class `rnd_noncommercial` Quarantine & Audit (INV-RIGHTS)
**Requirement:** Confirm unpermitted uses of `rnd_noncommercial` are rejected (cloud providers, publishing, training, unknown rights classes, missing maps) and skipped records are counted.

- **Ingress Isolation ([`knowledge_curator_import.py:742`](src/image_correction/knowledge_curator_import.py#L742)):**
  [`InforImportRule`](src/image_correction/knowledge_curator_import.py#L734) hardcodes `SEND_TO_CLOUD: RightsDecision.DENIED` into `curator_decisions`.
- **Runtime Rights Checking ([`rights_classes.py:119`](src/image_correction/rights_classes.py#L119)):**
  - Unknown rights classes raise `ValueError` (fail-closed).
  - Empty or missing `rights_class_uses` dictionary defaults to empty set of permitted uses (`frozenset()`), denying all uses.
- **Cloud Egress & Editor Quarantine ([`knowledge_auto_bundles.py:750, 909`](src/image_correction/knowledge_auto_bundles.py#L750)):**
  - [`destination_vlm_use()`](src/image_correction/knowledge_auto_bundles.py#L733) maps cloud VLMs to `SEND_TO_CLOUD`. Candidates lacking `SEND_TO_CLOUD` permission are dropped and recorded in `dropped_cloud_rights`.
  - [`editor_class_permits()`](src/image_correction/knowledge_auto_bundles.py#L909) requires `cloud_editor_reference` for cloud-hosted editors (e.g. Gemini). No profile grants `cloud_editor_reference` to `rnd_noncommercial`.
- **Skip Counting ([`knowledge_index.py:442`](src/image_correction/knowledge_index.py#L442)):**
  In [`_project_snapshot_counted()`](src/image_correction/knowledge_index.py#L432), if an approved record does not permit `text_index`, it is excluded and incremented in `counts["skipped_rights_class"]`.
- **Conclusion:** **PASSED.** Rights quarantine is fail-closed, rigorously audited, and accurately tracked.

---

### 3. Payload Hash Backward Compatibility (INV-HASH)
**Requirement:** Verify payload hashes of legacy concepts remain unchanged, and new fields are incorporated when present.

- **Field Specification ([`references.py:41`](src/image_correction/references.py#L41)):**
  ```python
  description: Optional[str] = Field(
      default=None,
      description="Curated description of the visual concept",
      exclude_if=lambda value: value is None,
  )
  ```
- **Serialization Invariant ([`knowledge_contracts.py:125`](src/image_correction/knowledge_contracts.py#L125)):**
  When `description is None`, `model_dump(mode="json")` drops the key entirely. The canonical JSON bytes match the legacy pre-P2a schema byte-for-byte.
- **Hash Pin Verification:**
  Tested in [`test_rights_classes.py:270`](tests/unit/test_rights_classes.py#L270) (`test_reference_concept_payload_hash_backward_compatibility`). The legacy reference concept payload hash is strictly verified against `138705a4e28d892c2e63ebe96029234e054b3dc04a226d50afbe6549bff42cb7`. When a description is populated, the payload hash differs deterministically.
- **Conclusion:** **PASSED.** Zero disruption to historical concept digests.

---

### 4. Ingress Parsing & Unicode Robustness (INV-INGRESS, INV-RASTER)
**Requirement:** Test BOM, CRLF, NFC/NFD, blank lines, empty/huge/binary files, and prevent synthetic aliases or hints from altering user prose.

- **Encoding & Normalization ([`knowledge_infor_import.py:168`](src/image_correction/knowledge_infor_import.py#L168)):**
  - UTF-8 BOM (`\ufeff`) is stripped via `raw.lstrip("\ufeff")`.
  - CRLF and CR are normalized to `\n` via `raw.replace("\r\n", "\n").replace("\r", "\n")`.
  - Normalized to Unicode NFC via `unicodedata.normalize("NFC", raw)`.
  - Non-NFC input is normalized and re-checked against compatibility form mismatches (NFKC differences reject with `keyword_compatibility_form`).
- **Rejecting Unsafe & Synthetic Data ([`knowledge_infor_import.py:210-250`](src/image_correction/knowledge_infor_import.py#L210-L250)):**
  - Files > 64 KiB rejected fail-closed (`file_too_large`).
  - Binary files containing null bytes (`0x00`) or control characters (`Cc, Cf, Cs, Co, Cn, Zl, Zp`) rejected fail-closed (`binary_file`, `control_character`).
  - Empty or whitespace-only files rejected (`empty_file`, `empty_keyword`).
  - Aliases are initialized strictly as `aliases: tuple[str, ...] = ()` ([`line 446`](src/image_correction/knowledge_infor_import.py#L446)). No synthetic expansions, machine translations, or hints are added to user prose.
- **Raster Invariants ([`knowledge_infor_import.py:348`](src/image_correction/knowledge_infor_import.py#L348)):**
  - Symlinks, junctions, and directories within folder are rejected (`_is_plain_child`).
  - Only `.jpg`, `.jpeg`, and `.png` allowed. Non-raster files (e.g. `.gif`, `.svg`, `.txt`, `.py`) reject with `invalid_image`.
  - Duplicate keywords across folders, duplicate images across folders, and duplicate images within a folder are strictly refused.
- **Conclusion:** **PASSED.** Ingress is robust and completely faithful to verbatim user prose.

---

### 5. Folded Lexical Search Mechanics (`exact_folded_vi_v1`)
**Requirement:** Test the letter `đ/Đ`, exact-accent-first ranking, weight validation, and newline escaping.

- **Vietnamese Folding ([`knowledge_text_projection.py:36`](src/image_correction/knowledge_text_projection.py#L36)):**
  [`fold_lexical_text()`](src/image_correction/knowledge_text_projection.py#L36) explicitly translates `đ -> d` and `Đ -> d` prior to NFD decomposition and `Mn` non-spacing mark stripping.
  *Verified:* `Đà Nẵng` correctly folds to `da nang`.
- **Exact-Accent-First Ranking ([`reference_retrieval.py:868`](src/image_correction/reference_retrieval.py#L868)):**
  The BM25 weights configured are `weights=(0.0, 2.0, 1.0)` for columns `(record_id, exact_text, folded_text)`.
  When an exact accented query (e.g. `Bánh`) is matched against an exact record (`Bánh`), both `exact_text` (weight 2.0) and `folded_text` (weight 1.0) match, scoring $2.0 + 1.0 = 3.0 \times \text{IDF}$.
  When matched against an unaccented record (`Banh`), only `folded_text` matches, scoring $1.0 \times \text{IDF}$.
  Setting `record_id` weight to `0.0` prevents ID string collisions from polluting lexical scores.
- **Weight Validation ([`knowledge_text_projection.py:53`](src/image_correction/knowledge_text_projection.py#L53)):**
  [`validate_lexical_column_weights()`](src/image_correction/knowledge_text_projection.py#L53) requires exactly 3 floats, each $\ge 0.0$, and $\sum w_i > 0$. Invalid lengths, negative numbers, or all-zero tuples raise `ValueError`.
- **Newline Escape Behavior:**
  *Retrieved tokens under `canonical_json_v1` corrupt on newlines (`\nCó` -> `nco`)*, which is the root cause of blocking finding **F-01**.
- **Conclusion:** **DEFECT IDENTIFIED (F-01).** Core folding logic is mathematically sound, but index projection configuration in committed profiles activates token corruption on multiline descriptions.

---

### 6. Configuration Audit & Profile Coverage
**Requirement:** Confirm profile keys are present, overridden, and tested for refusal.

- **`rights_class_uses` Profile Key:**
  - Committed in:
    - [`configs/dev.yaml:236`](configs/dev.yaml#L236)
    - [`configs/test.yaml`](configs/test.yaml)
    - [`configs/evaluation/r3-gen-8gb.example.yaml:1613`](configs/evaluation/r3-gen-8gb.example.yaml#L1613)
    - [`configs/evaluation/r3-gen-8gb-correction.example.yaml:1619`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1619)
  - Refusal test: [`test_rights_classes.py:180`](tests/unit/test_rights_classes.py#L180) (`test_rights_class_uses_unknown_class_rejected`).
  - Override test: [`test_rights_classes.py:215`](tests/unit/test_rights_classes.py#L215) (`test_rights_class_uses_override_permits`).
- **`text_projection` Profile Key:**
  - Committed as `canonical_json_v1` across profiles.
  - Refusal test: Missing or unknown projection raises `ValueError` in [`KnowledgeIndexSettings`](src/image_correction/config.py#L31).
  - Profile failure: R3 evaluation profiles failed to configure `semantic_text_v3` (see F-01).
- **Conclusion:** **DEFECT IDENTIFIED (F-01, F-02).**

---

## Invariant Coverage Summary

| Subsystem / Invariant | Covered by Tests | Verified in Source | Status | Notes |
|---|---|---|---|---|
| **INV-DRAFT** (No auto-approval/pinning) | Yes | Yes | **PASS** | `created_by=importer_id`, `review.state=PENDING_REVIEW`, strict human PIN required. |
| **INV-RIGHTS** (`rnd_noncommercial` quarantine) | Yes | Yes | **PASS** | Cloud egress denied at ingress and runtime; skips tracked in `skipped_rights_class`. |
| **INV-HASH** (Payload backward-compatibility) | Yes | Yes | **PASS** | `exclude_if=None` preserves pre-P2a canonical JSON digest. |
| **INV-INGRESS** (BOM, CRLF, NFC, Control Chars) | Yes | Yes | **PASS** | BOM stripped, CRLF normalized, NFC enforced, control chars and binary files refused. |
| **INV-RASTER** (Image files and duplicates) | Yes | Yes | **PASS** | Only `.jpg`/`.png` accepted; symlinks and duplicate bytes refused. |
| **INV-RETRIEVAL** (Vietnamese Folding & Weights) | Partial | Yes | **FAIL (F-01)** | `đ/Đ` and BM25 weights verified; newline escape token corruption active in R3 profiles. |
| **CONFIG-AUDIT** (Profile overrides & refusals) | Partial | Yes | **FAIL (F-02)** | Test assertions lock profiles to `canonical_json_v1`. |

---

## Final Verdict

FAIL
