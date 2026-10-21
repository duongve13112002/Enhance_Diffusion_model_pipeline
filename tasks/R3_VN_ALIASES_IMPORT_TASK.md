# R3-VN-ALIASES-IMPORT task (R-225; user decisions 434, 435, 436, 438)

- **Role:** implementer, attempt 1. **Worktree:** `.tmp/worktrees/r3-alias-import`, branch `r3-alias-import-20261021`, base `c1ac47f7`. No commit (PM commits). No live store write: the user runs the final command with the PIN.
- **Root copy of this file:** `tasks/R3_VN_ALIASES_IMPORT_TASK.md` in the main checkout is an untracked Step 0 copy; I may not delete it outside `.tmp` (tool guard), so the PM should remove it.
- **Approved content (user, decisions 436/438):** `.tmp/vn-aliases/aliases-draft.csv` minus every `nd` alias (10 rows) and minus six Phở bò variants; relabel `concept-3c5ceeafa0e62e8e` to "Phù hiệu lục quân"; bare "phở" / "quân hiệu" stay unaliased (decision 434). Q1 yes (`set-concept-labels`), Q2 relabel in place and keep re-import idempotent, Q3 leave approved `depicts` assertions untouched.

## Step 0 findings (kept short; full list was sent to the PM)

- No supported path changes labels of an ACTIVE concept (`knowledge_curator_cli.py:90-128`, `knowledge_api.py:1056-1079`, import preflight refuses differing heads `knowledge_curator_import.py:1633-1644`). The store allows ACTIVE to ACTIVE revisions with a new nested concept `version_id` (`knowledge_contracts.py:525-531,540-568`).
- Concept id = hash of the casefolded label (`knowledge_curator_import.py:754`), so a rename keeps the stored id; a re-import with the new label would create a second concept.
- Approval is recorded as `ReviewDecision(reviewed_by, reviewed_at, reason<=4096)` plus a REVISE audit event (`knowledge_store.py:458-486`); human gate = listed curator id + PIN in a real terminal (`knowledge_curator_review.py:102-120`, `knowledge_curator_pin.py`).
- Label change alters the embedded catalogue text (`concept_catalog.py:221-265`, `knowledge_text_projection.py:195-210`): index rebuild and re-embedding needed. Asset approvals, rights and grants link by id/hash, not label.

## Q3 result (VLM prompt check; no STOP needed)

The VLM sees only `concept_id`, `name` (= `concept.preferred_label`, `concept_catalog.py:260,270`; `concept_retrieval_service.py:431`) and `description` (`merged_vlm_contract.py:243-252`, `merged_concept_source.py:337-362`). The assertion value `depicts` (`object_or_value`) is used only in the embedding text `Depicts: <value>` (`concept_catalog.py:221-230,265`, `knowledge_text_projection.py:211-217`, embedded at `concept_retrieval_service.py:383`). No prompt under `prompts/` mentions `depicts` or `object_or_value` (grep: none). So the stale "Quân hiệu lục quân" stays only as one retrieval-embedding line of that concept after the relabel; it is never shown to a VLM.

## Design decisions (attempt 1)

1. **Data (committed):** `evaluation-data/r3-vn-aliases/vn-concept-labels-v1.csv` (columns `concept_id,previous_label,preferred_label,alias`, one row per alias) and `approval-v1.json` (decisions 436/438 with the user's verbatim quotes and the CSV sha256). Chosen over a curator input folder because the curator tool has no input folder; `evaluation-data/` already holds frozen user-approved data.
2. **Profile:** new required key `concept_labels` in `knowledge_curator_import` (null disables): `table_file`, `table_sha256`, `approval_file`, `approval_sha256`, `max_concepts`, `max_aliases_per_concept`, `max_alias_characters`, `max_table_bytes`, `banned_aliases` (the decision 434/436 exclusions as data). Example profile carries today's values.
3. **`set-concept-labels --curator ID --expect-sha256 HEX [--dry-run] [--report PATH]`:** no credential flags. Order: profile/data pins and pure validation, development profile + curator identity (no record-author check: the content is the user's own, approved by the user), store read plan (collisions, head state), dry-run stops here, interactive console, PIN verify, then ONE `create_versions` transaction (ACTIVE to ACTIVE, `reviewed_by` = curator, reason carries decisions, quotes, table and approval sha256). Nothing is written before the PIN.
4. **Re-import idempotency (Q2):** `import-infor` consults the same pinned table. A keyword equal (NFC casefold) to `previous_label` or `preferred_label` binds to the table's concept id, label, aliases and derived `version_id`, so the rebuilt concept payload is byte-identical to the stored head (preflight: already present). The user's ignored `data/.../infor.txt` is NOT edited (untracked user data outside the worktree).
5. **Backup/verify:** `backup-store --dest DIR` (SQLite online backup with the store's own driver + blob tree copy + manifest with sha256, integrity_check, counts) and `verify-concept-labels --backup DIR --expect changed|unchanged` (head diff against the backup). Rollback = stop services, restore the backup file.

## Open points for the PM

- The draft alias `phù hiệu lục quân` equals the new preferred label (casefold), so it is dropped from the data (duplicate of the label). The old label "Quân hiệu lục quân" is not kept as an alias (not approved). Rows: 120 draft, minus 10 nd, minus 6 phở, minus 1 duplicate = 103.
- `pho bo`, `Ha Long Bay` are typed `english` in the draft, not `nd`, so they stay as approved.

## Steps

1. Data: `evaluation-data/r3-vn-aliases/` table (16 concepts, 103 aliases) + approval record, both sha-pinned in the example profile (`concept_labels`).
2. Code: `knowledge_concept_labels.py` (table, plan, revisions), `knowledge_store_backup.py` (backup, verify), CLI `backup-store`, `set-concept-labels`, `verify-concept-labels`, `import-infor` binding in `knowledge_infor_import.py`. Imports checked: example profile loads, 16/103.
3. Tests: `test_knowledge_concept_labels.py` (grammar, rule, pins, Hypothesis) green; existing curator/import/infor suites green after one expectation change (infor test now uses `concept_labels: null` for the no-alias assertion) and the `curator_project` fixture copying the label files.
4. `test_knowledge_concept_labels_cli.py` (store flows, PIN gate, backup/verify/rollback on scratch stores): 137 tests green together with step 3 file. Also fixed `tests/support/config_effect_allowlist.py` (ConceptLabelApproval is a skipped evidence root); `test_config_key_effect.py` 24 green; 5035 tests of the config/profile family green.
5. Findings while testing: (a) head after approval is v2, so apply makes v3; (b) a folder whose infor.txt is edited to the new label binds to the same concept id but still differs in provenance records (locator carries infor sha), so the user's data stays unedited (Q2); (c) rollback by restoring the backup file works and the store reopens (tested: restore, verify unchanged, apply again).
6. Done: lint nits, docs (`docs/knowledge-platform.md`, `docs/agent-workflow.md`, `implementation-notes.md`), `lenh-cho-ban.md` (Vietnamese, MAIN repo `.tmp/pm-state/`), mutants, Configuration audit below. mypy gate is `src/image_correction` only: clean. Five mypy errors remain in `tests/unit/test_knowledge_curator_review.py`; they pre-date this task (outside the gate).

## Checks run (once, on the final bytes)

- `ruff check src tests/unit/test_knowledge_concept_labels_cli.py tests/unit/test_knowledge_concept_labels.py`: All checks passed. `ruff format --check` on `src/image_correction` and the five changed test files: 390 files already formatted.
- Focused tests via `tools/agent-workflow/test_slot.py`, `pytest -n 2` on `test_knowledge_concept_labels_cli.py`, `test_knowledge_concept_labels.py`, `test_knowledge_curator_review.py`, `test_knowledge_infor_import.py`, `test_config_key_effect.py`: 374 passed (134 s). The Hypothesis `ci` profile is derandomized.
- mypy on `src/image_correction`: clean.

## Mutants (decision 110; changed lines only, focused tests, 2 workers)

Run 1 (`.tmp/r3-alias-import/mutants1.txt`) and the re-run of four (`mutants2.txt`) after test fixes. All 10 killed in the end.

| Id | Mutation | Result |
|---|---|---|
| M1 | no PIN verify before the write (`set-concept-labels`) | killed |
| M2 | no `check_curator_identity` in `set-concept-labels` | survived in run 1 (the PIN and development-profile gates refused first); killed after the test also asserts the identity gate's own error on an agent-looking, listed development id |
| M3 | `--dry-run` still writes | run 1 not applied (wrong occurrence index); killed on re-run |
| M4 | `expected_heads` ignored (None) | survived in run 1 only because its `-k` selected the race test, which also expects a refusal; killed with the apply tests selected |
| M5 | mixed state (some concepts already changed) allowed | killed |
| M6 | alias equal to a label allowed | killed |
| M7 | NFC check inverted | killed |
| M8 | new preferred label not bound for re-import | killed |
| M9 | revision author is the previous author, not the curator | survived in run 1 (the apply test did not isolate it); new unit test `test_revisions_are_authored_and_approved_by_the_curator_not_the_previous_author` kills it |
| M10 | verify accepts any revision gap | killed |

Test strengthening from the survivors: the unit test for M9 and the `CuratorIdentityError` assertion for M2.

## Configuration impact and audit

Impact: new required profile section `knowledge_curator_import.concept_labels` (nullable) and three CLI commands. No model, device, GPU, network or provider setting is touched. Values below sit in `configs/knowledge-curator-import.example.yaml`; tests are in `tests/unit/test_knowledge_concept_labels.py` (T1) unless marked CLI = `test_knowledge_concept_labels_cli.py`.

| Setting | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| `concept_labels` (whole section) | required key, `null` disables | present | CLI fresh import with the table vs `null` plain import | key missing refused; `null` makes `set-concept-labels` refuse (CLI) |
| `table_file` | path inside the project root, containment checked | `evaluation-data/r3-vn-aliases/vn-concept-labels-v1.csv` | scratch tables with other file names (CLI) | outside-root, missing file (T1) |
| `table_sha256` | 64 hex, must equal file bytes | `08316d25…411b` | scratch tables with their own pins (CLI) | wrong pin gives `table_pin_mismatch`; drift refused (T1, CLI) |
| `approval_file` | path inside the root | `…/approval-v1.json` | scratch approval (CLI) | outside-root, missing (T1) |
| `approval_sha256` | 64 hex, must equal file bytes | `42e831a4…572e` | scratch approval (CLI) | wrong pin refused (T1) |
| `max_concepts` | int >= 1 | 64 | lowered in param tests | exceeded refused; 0 invalid (T1) |
| `max_aliases_per_concept` | int >= 1 | 16 | lowered in param tests | exceeded refused; 0 invalid (T1) |
| `max_alias_characters` | int >= 1 | 64 | lowered in param tests | too-long alias refused (T1) |
| `max_table_bytes` | int >= 1 | 262144 | lowered in param tests | oversize file refused (T1) |
| `banned_aliases` | list, folded compare | 18 entries (decisions 434/436) | extra entry in param tests | each banned alias refused, case-insensitive (T1) |
| `--expect-sha256` (CLI) | required, compared to the pinned table | passed in the Vietnamese command file | correct value applies (CLI) | missing or wrong refused (CLI) |
| `--dest` (backup) | must be inside the root and not exist | `lenh-cho-ban.md` | scratch destination (CLI) | outside-root, existing folder refused (CLI) |
| `--backup`, `--expect` (verify) | folder with manifest; `changed` or `unchanged` | `lenh-cho-ban.md` | both values (CLI) | missing folder, tampered backup, wrong expectation (CLI) |
| Transaction cap | existing `store_limits.max_records_per_transaction` | existing | n/a (reused) | `transaction_too_large` (CLI) |
| Curator, PIN, profile gate | existing `curator_ids`, `development_actor_id`, PinVault | existing | n/a | unlisted, agent, importer, uppercase, no terminal, wrong PIN, gateway profile (CLI) |

Not configurable on purpose: the PIN has no flag, no env var and no cache (decision 267); no model, device, worker, retry or deadline exists in this path.

## Literal classification

| Literal | Class | Reason |
|---|---|---|
| `TABLE_COLUMNS`, `APPROVAL_SCHEMA` | protocol-bound | file schema names |
| `_CONCEPT_ID` regex, concept id `concept-<16 hex>` | artifact-bound | matches `concept_id_for` of the stored ids |
| `_VERSION_INFIX` `-lbl-`, `_VERSION_DIGEST_CHARS` 16 | artifact-bound | derived nested `version_id` shape, must be reproducible on re-import |
| `_REFUSED_CATEGORIES` (Cc, Cf, Cs, Co, Cn, Zl, Zp), NFC rule | safety-bound | hidden or unnormalized text cannot be reviewed by eye |
| `_SHOWN_CHARS` 48 | safety-bound | bound on text echoed into errors |
| `_REASON_MAX_CHARS` 4_096 | protocol-bound | `ReviewDecision.reason` limit |
| approval `scope` / text `1_024` | safety-bound | bound on user-quote text in the approval file |
| `CONCEPT_LABELS_DECISION_MARKER` text | artifact-bound | audit-reason marker identifying the command |
| `concept-labels-<sha32>-<sha16>` idempotency key | artifact-bound | binds one apply to its table and approval |
| `BACKUP_SCHEMA`, `DATABASE_NAME`, `BLOB_DIRECTORY`, `MANIFEST_NAME` | artifact-bound | backup layout and the store's own file names |
| `_SHA_CHUNK_BYTES` 1 << 20 | protocol-bound | read chunk size for hashing, no behaviour effect |
| EXIT codes reused from the CLI | protocol-bound | existing exit-code contract |
| test names, quotes, ids in tests | test-only | fixtures |

No `defect` literals.

## Handoff

- **Current status:** implementation, tests, docs and mutants complete in the worktree, uncommitted. Nothing written to the live store.
- **What was already done:** table and approval data with pins; `knowledge_concept_labels.py`; `knowledge_store_backup.py`; CLI `backup-store`, `set-concept-labels`, `verify-concept-labels`; import binding; docs; Vietnamese command file `.tmp/pm-state/lenh-cho-ban.md` in the main repo; 374 focused tests, ruff, mypy.
- **What the next agent must do:** two fresh reviews of the authorization path (decision 130, Gemini first), delta-only on re-review. The PM merges, deletes the untracked root copy of this task file, and hands the user the command file. After the user applies it: rebuild the retrieval index and re-embed (labels are in the embedding text).
- **What must not be repeated:** do not run the full suite in the worktree; do not rerun the mutants M1-M10 unless the target changes; do not edit `infor.txt` or `approval-v1.json`; no agent runs `set-concept-labels` without `--dry-run` or approves for the user.

## not_run

- Live store write, backup of the real store and real-store dry run (user and PM, with the PIN).
- Index rebuild and re-embedding after the labels change.
- Full test suite (Ubuntu CI is canonical); Windows plus Ubuntu manual dispatch.
- GPU, network and paid calls: none needed.
- Linux run of the new tests (path and file locking tested on Windows only).
