> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

- The draft alias `phù hiệu lục quân` equals the new preferred label (casefold), so it is dropped from the data (duplicate of the label). The old label "Quân hiệu lục quân" is not kept as an alias (not approved). Rows: 120 draft, minus 10 nd, minus 6 phở, minus 1 duplicate = 103; fix round 1 also drops `pho bo` = 102.
- `Ha Long Bay` is typed `english` in the draft, not `nd`, so it stays as approved (`pho bo` was dropped in fix round 1, see below).

## Steps

1. Data: `evaluation-data/r3-vn-aliases/` table (16 concepts, 102 aliases after fix round 1) + approval record, both sha-pinned in the example profile (`concept_labels`).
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
| `table_sha256` | 64 hex, must equal file bytes | `a653f534…ce8a` (was `08316d25…411b`) | scratch tables with their own pins (CLI) | wrong pin gives `table_pin_mismatch`; drift refused (T1, CLI) |
| `approval_file` | path inside the root | `…/approval-v1.json` | scratch approval (CLI) | outside-root, missing (T1) |
| `approval_sha256` | 64 hex, must equal file bytes | `7d7be688…07ca` (was `42e831a4…572e`) | scratch approval (CLI) | wrong pin refused (T1) |
| `max_concepts` | int >= 1 | 64 | lowered in param tests | exceeded refused; 0 invalid (T1) |
| `max_aliases_per_concept` | int >= 1 | 16 | lowered in param tests | exceeded refused; 0 invalid (T1) |
| `max_alias_characters` | int >= 1 | 64 | lowered in param tests | too-long alias refused (T1) |
| `max_table_bytes` | int >= 1 | 262144 | lowered in param tests | oversize file refused (T1) |
| `banned_aliases` | list, folded compare | 19 entries (decisions 434/436, plus `pho bo`) | extra entry in param tests | each banned alias refused, case-insensitive (T1) |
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

## Sonnet review (reviewer 1, read-only; single pass, decisions 112/130)

Verdict: **RETURN** (one P1: the sha pin fails under a Windows CRLF checkout). Scope: diff `c1ac47f7..84e96b1a`. Probes ran on a scratch copy (`.tmp/review-sonnet/`, removed at the end); probe file `test_probe_review.py` (32 probes) was scratch-only. The live store under `data/knowledge/` and `runs/` was never opened; one directory listing of `data/knowledge` printed file names only (to check the command sheet paths). `.secrets/` untouched.

### Findings

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P1 | `src/image_correction/knowledge_concept_labels.py:305` (sha256 over raw bytes); `.gitattributes` (`* text=auto`, no `*.csv` rule); pin in `configs/knowledge-curator-import.example.yaml:193` | Table bytes with CRLF (what `core.autocrlf=true` writes on a Windows checkout/merge; `git ls-files --eol` shows `i/lf attr/text=auto`, `git config core.autocrlf` = `true`; the user's machine) | LF sha `08316d25...411b` matches; CRLF sha `d8daef38...82af` gives `table_pin_mismatch`. Expected: the pinned table loads on the user's checkout. With the scratch table converted to CRLF, **49 tests fail** in `test_knowledge_infor_import.py`, `test_knowledge_curator_review.py`, `test_knowledge_concept_labels_cli.py` (205 pass). Linux CI checks out LF and passes. | After the PM merges into the main checkout on Windows, `set-concept-labels`, `verify-concept-labels --expect changed` and **every `import-infor` run with the example profile** refuse (`plan_infor_import` loads the table). Fails closed, but the user cannot run the command sheet and the Windows suite is red. | Add `*.csv text eol=lf` to `.gitattributes` in this change (branch `r3-cosine-calib-20261021` already has that line: use the identical text so the merge is clean), add a test that reads `.gitattributes` or runs `git check-attr` for the table, and add a first step to `lenh-cho-ban.md`: `(Get-FileHash -Algorithm SHA256 evaluation-data\r3-vn-aliases\vn-concept-labels-v1.csv).Hash.ToLower()` must equal `$sha`; after the merge re-checkout the file if not. Optional hardening: hash `data.replace(b"\r\n", b"\n")` for both pin and parse (PM decision: the pin would then bind normalised text). | reproduced |
| F2 | P3 | `evaluation-data/r3-vn-aliases/vn-concept-labels-v1.csv`; `banned_aliases` in the example profile | Table alias `pho bo` (concept-1602263ff9ab036d) | Decision 436 says drop every accent-free (nd) alias. The draft typed `pho bo` as `english` (draft CSV line 113), so it was approved as listed and is not in `banned_aliases`; it is still the accent-free spelling of "phở bò". Other accent-free rows (`Ha Long Bay`, `L81`, `Landmark81`, `Golden Bridge`...) are English/brand names and fine. | Low: a retrieval alias the user may not have meant to keep. | PM asks the user once (keep or drop `pho bo`); if dropped, remove the row, repin the table and add it to `banned_aliases`. | reproduced (table vs draft diff) |
| F3 | P3 | `knowledge_curator_cli.py:424-460` | Probe: during the PIN prompt a DRAFT concept holding label `Bánh lọc` is created | Store-collision check runs once, before the prompt; `expected_heads` guards only the 16 concepts. Write succeeds; `Bánh lọc` is now a label of two concepts (probe printed the two owners). Expected: refusal or re-check. | Narrow window (an import must run during the human prompt); the other concept is a pending draft that a curator reviews anyway. | Re-read heads and re-run `plan_changes` right after the PIN, before `create_versions` (the expected-head guard still covers races on the 16). | reproduced |
| F4 | P3 | `knowledge_concept_labels.py:86,436-444` | Store collision uses NFC+casefold only; retrieval folds diacritics (`concept_mentions.trigram_fold`) | Committed table: no cross-concept collision under NFC-casefold, NFKC-casefold or `trigram_fold` (probe, 0 hits). Collisions with the other store concepts under `trigram_fold` are not checked (store not opened). | Low. | In `_store_labels`/`plan_changes` also compare `trigram_fold` keys. | reproduced (table), reasoned (store) |
| F5 | P3 | `knowledge_store_backup.py:128-157` | Copy fails after `target.mkdir` (disk full, locked blob) | `StoreBackupError` is raised, the half-made folder stays, a retry with the same `--dest` is refused `backup_exists`. | The user must pick another name. | Remove the folder this call created on failure, or say so in the sheet. | reasoned |
| F6 | P3 | `.tmp/pm-state/lenh-cho-ban.md` steps 3 and 5 | `_emit`/`print(json.dumps(...))` keeps `ensure_ascii=True` | The console JSON shows every non-ASCII letter as a backslash-u escape sequence, not as the Vietnamese text the sheet tells the user to look for. Commands themselves are correct for Windows PowerShell 5.1 (the `cli` function with `@args`, no PIN on any command line, PIN by `getpass` only). | Confusion only. | One sentence in the sheet, or `ensure_ascii=False` for the console report. | reasoned |
| F7 | P3 | task file "Literal classification" | Retained literals not classified: `_ApprovalDecision.quote max_length=512`, `decisions max_length=16`, `table_file max_length=255`, idempotency-key slices `[:32]`/`[:16]`, record version suffix `[:12]` | Rule 5 wants every retained literal in the changed path classified. | Audit completeness. | Add rows (`safety-bound` for the three length bounds, `artifact-bound` for the slices). | reasoned |
| F8 | P3 | `tests/unit/test_knowledge_concept_labels_cli.py` (`test_a_head_that_moves_during_the_prompt_aborts_the_whole_transaction`, line ~518) | Mutant R4 (one `create_versions` per record) | No tracked test asserts all-or-nothing when the failure hits a *later* record; the race test moves the first-sorted concept. Expected: a failure on record 2 leaves record 1 unwritten. | A regression to per-record writes would pass the suite unnoticed (other than via the write-order test). | Promote my probe: monkeypatch `KnowledgeStore._insert_audit` (a staticmethod: wrap with `staticmethod`) to raise on its 2nd call, run `_set`, assert all SQLite tables equal the baseline, then a clean run applies. Source: `.tmp/review-sonnet/probes/test_probe_review.py::test_crash_mid_transaction_leaves_no_partial_state`. | reproduced |

### Checked and clean

1. **Table against decisions 436/438** (probe on the committed table and the draft CSV): draft 120 rows; expected after removals 104; table 103; extra 0; missing 1 = `phù hiệu lục quân`, the documented duplicate of the new label. No `nd` row, none of the six phở variants, no bare `phở` or `quân hiệu`. 16 concepts; only `concept-3c5ceeafa0e62e8e` is relabelled (`Quân hiệu lục quân` to `Phù hiệu lục quân`); `Hạ Long` kept. `banned_aliases` holds exactly the 10 nd forms, the 6 variants and the 2 bare words (18). A CRLF-free, BOM-free, final-newline file.
2. **Sha pin:** computed over the raw bytes read in binary (no normalisation); see F1. `approval-v1.json` and the yaml are protected by `*.json`/`*.yaml eol=lf`. The approval quotes match the PM state record of decisions 436 and 438.
3. **Authorization** (scratch store, ScriptedConsole; every refusal followed by a dump of all SQLite tables): empty PIN, wrong PIN, unlisted id `bob`, no terminal each exit 2 and leave all tables identical (records, heads, audit, idempotency, identity/commit tokens). PIN gate precedes `create_versions`; no PIN flag; a second run asks nothing and writes nothing; one wrong then the right PIN inside the budget applies (2 prompts), by design. Replay: the idempotency key is reached only after the PIN, and a re-run plans `unchanged` first. A non-ACTIVE (draft) concept and a head moved during the prompt are refused (existing tests, plus my race probe). The agent-like path needs a real tty (`SystemConsole`); residual risk is the documented one of the PIN module.
4. **Atomicity and idempotence** (probes): an exception on the 2nd audit insert and one at the commit token each leave all tables identical to the baseline and a later clean run applies (revision v3); three consecutive re-runs are a no-op with no duplicate aliases; a missing concept fails the whole batch (existing test).
5. **Unicode** (21 cases): NFD, zero-width, NBSP and other Z-spaces, fullwidth, ligature, soft hyphen, CGJ, variation selector, bidi controls, tag characters, tab, padding, Cyrillic or Greek letters inside Latin text are refused with the intended code; casefold clashes across concepts (`Hầu bóng`/`HẦU BÓNG`, `Straße`/`STRASSE`) and within a concept are `duplicate_alias`. Note: a pure single-script Cyrillic alias is accepted (curation risk only; the table is pinned).
6. **Backup and restore:** by reading and the existing WAL/restore/tamper tests; I did not rerun them (no new suspicion beyond F5). The online-backup API with a `journal_mode=DELETE` copy, the manifest digest and a fixed database name are sound.
7. **Command sheet:** paths exist (`configs/dev.yaml` with `development_actor_id: local-curator`; 16 keyword folders in `data/requirement_experiment/database`); report keys `conflicts`, `records_created` exist; `$bk` parent is created by the backup; steps in the right order. PIN is typed only at the `getpass` prompt.
8. **Configuration audit:** every row has an example value, an override test and a refusal test as stated; mutants confirm the tests bite.

### Reviewer mutants (scratch copy, focused tests)

| Id | Mutation | Result |
|---|---|---|
| R1 | approval-to-table digest check disabled (`knowledge_concept_labels.py` `approval_table_mismatch`) | killed (`test_an_approval_for_another_table_is_refused`) |
| R2 | `_require_console` removed in `_run_set_labels` | killed (`test_agents_unlisted_ids_and_sessions_without_a_terminal_write_nothing[local-curator-False]`) |
| R3 | cross-concept duplicate alias check disabled in `_check_batch` | killed (`test_sibling_aliases_may_not_clash_even_across_case`) |
| R4 | one transaction per record instead of one for all (`create_versions` in a loop) | **survived the tracked atomicity tests**; killed only incidentally by `test_the_pin_gate_precedes_every_store_write` (it sees two writes). The race test passes because the moved head is the first record written. Killed by my probe (crash on the 2nd audit insert, all tables compared) |

### Coverage

| Dimension | Result |
|---|---|
| Correctness / data vs decisions | clean |
| Pin and line endings (platform) | **F1** |
| Authorization / PIN / identity | clean (F3 residual race on collisions) |
| Atomicity, idempotence, failure paths | clean (F5) |
| Unicode / identity binding / duplicates | clean (F4 narrow) |
| Secrets | clean (no credential on any command line, none logged) |
| Configuration audit and literals | F7 |
| Docs and command sheet | F6 (plus F1 sheet step) |
| Tests | F8 (atomicity assertion on a later record) |

## Fix round 1 (implementer; decisions 112, 130, 315, 436, 438)

Scope: the deduplicated list of the Sonnet and Gemini reviews. Worktree only, nothing committed, no live store, no `.secrets/`, no GPU, no network, no paid call.

### Per-finding verdict

| Finding | Verdict | What changed | Test / evidence |
|---|---|---|---|
| F1 (P1, both reviews) CRLF breaks the pin | fixed | `.gitattributes`: `*.csv text eol=lf` inserted after `*.jsonl`, the same line and position as `r3-cosine-calib-20261021` (`git diff r3-cosine-calib-20261021 -- .gitattributes` is empty, so the merge is clean). `git check-attr text eol` on the table now says `set` / `lf`. Sheet step 0 added (two `Get-FileHash` lines before backup and PIN). | `test_every_sha_pinned_file_is_checked_out_with_lf_line_endings` (table and approval: parses `.gitattributes`, later lines win, and asserts no CR byte) |
| F2 drop `pho bo` | fixed; **PM decision, pending user review** | CSV row removed (102 aliases); `pho bo` added to `banned_aliases`; table sha `a653f534…ce8a`; `approval-v1.json` names the table sha, so it changed too: sha `7d7be688…07ca`. Both re-pinned in the example profile, the audit rows and the sheet (`$sha`, new `$shaApproval`). | `test_the_committed_table_holds_no_excluded_alias` asserts `pho bo` is banned and absent |
| F3, F4 (P3) | recorded, no fix (brief) | F3: the store-collision check is not repeated after the PIN prompt (narrow race; the other concept would be a pending draft). F4: the store collision compares NFC-casefold only, not `trigram_fold`. | - |
| F5 failed backup leaves its folder | fixed | `backup_store` removes the directory it created on any failure (`_discard`). An unverified copy (integrity, count or blob-name problem) now raises `backup_unverified` and is removed too, so a retry with the same `--dest` works. If the folder cannot be removed, `backup_not_cleaned` names it. The manifest therefore always says `verified: true`; `_run_backup` returns `EXIT_OK`. | 3 tests: copy failure then retry; unverified copy removed then retry; remainder named |
| F6 console JSON escaped | fixed in code | `_print_json` (`ensure_ascii=False`; a console whose encoding cannot show the text gets the escaped, still valid JSON instead of a crash), used by `_emit`, `backup-store` and `verify-concept-labels`. `--report` files are UTF-8 with readable text. Sheet step 3 says so and names `Get-Content -Encoding UTF8` for a garbled terminal. | 3 tests: readable console, UTF-8 report file, ASCII console fallback |
| F7 literal table incomplete | fixed | rows added below | - |
| F8 atomicity on a later record | fixed | tracked test crashes the second `_insert_audit`, compares every SQLite table with the baseline, then a clean run applies both concepts | `test_a_crash_on_a_later_record_leaves_no_partial_state`; reviewer mutant R4 replayed as M4 (killed) |
| Gemini F-02 synopsis | fixed | `docs/knowledge-platform.md` `import-infor` synopsis has `--config <knowledge service profile>` | docs only |
| Gemini F-03 root copy | recorded, no fix (the PM removed it) | - | - |

### Sweep (sibling forms probed)

- **Sha-pinned text files this task reads:** (1) the table CSV, fixed; (2) `approval-v1.json`, covered by `*.json text eol=lf` (`git ls-files --eol`: `attr/text eol=lf`); (3) the example profile YAML holds the pins but is not hashed (`*.yaml` is `eol=lf` anyway); (4) the user's `infor.txt` is hashed by the existing import, is ignored user data outside the tracked tree, and `*.txt` is `eol=lf`. One approach throughout: **LF checkout by a `.gitattributes` rule plus a test that pins the rule** (the pin keeps binding the exact bytes), not hashing normalised bytes. The test covers both files the profile pins; a future pinned file is covered once it is named in the profile.
- **Other tracked CSV files:** none (`git ls-files "*.csv"` lists only the table), so the new rule renormalises nothing else.
- **Pure ASCII aliases still in the table (draft type `english` or `short`); none is a bare Vietnamese word, so none was dropped. For the user:** they carry accent-free Vietnamese names inside English phrases: `Ha Long Bay`, `Golden Bridge`, `Golden Bridge Da Nang`, `Hue tapioca dumplings`, `four-panel ao dai`, `Landmark81`, `L81`, `Landmark 81 Vinhomes Central Park`. The rest are plain English: `Fighting Cock Islet`, `clear tapioca dumplings`, `Golden Hand Bridge`, `spirit possession ritual Vietnam`, `Vietnamese turban`, `Landmark 81 skyscraper`, the four `Vietnamese ... uniform` aliases, `beef pho`, `Vietnamese beef noodle soup`, the two patch aliases. Probe: `.tmp/r3-alias-import/ascii_sweep.py` (draft rows whose alias survives in the table and is pure ASCII).
- **Pin sites re-pinned:** example profile (table and approval sha), `approval-v1.json` (table sha inside), the audit rows above, `lenh-cho-ban.md`. The old values `08316d25` and `42e831a4` survive only in "was" notes.
- **Other `print(json.dumps(...))` sites** in `knowledge_curator_cli.py` (`pending`, `decide`) belong to older commands and are unchanged.
- **Backup failure forms probed:** copy failure after `mkdir` (blob `copytree`), unverified copy, cleanup that itself fails. A `KeyboardInterrupt` is cleaned and re-raised as it is.

### Audit delta

- Configuration impact: none new. No new user value: `*.csv` EOL is a repository text rule; `banned_aliases` gained one data entry; two pins changed.
- `banned_aliases` row: 19 entries; the override and refusal tests are unchanged in form, plus the committed-data assertion above.
- `table_sha256` and `approval_sha256` rows: new values; the pin-mismatch tests are unchanged.
- `--dest` row: adds "a failed backup leaves no folder; the same `--dest` can be retried" (3 tests).
- New literals are classified below (F7). No `defect`.

### Literal classification, added rows (F7)

| Literal | Class | Reason |
|---|---|---|
| `_ApprovalDecision.quote` `max_length=512` | safety-bound | bound on the user-quote text stored in the approval file and echoed into the review reason |
| `ConceptLabelApproval.decisions` `max_length=16` | safety-bound | bound on the decisions listed; keeps the review reason under `_REASON_MAX_CHARS` |
| `ConceptLabelApproval.table_file` `max_length=255` | safety-bound | file-name length bound of the table name in the approval |
| `min_length=1` on `decisions`, `quote`, `scope`, `table_file` | safety-bound | an approval with no decision or an empty quote binds nothing |
| idempotency key slices `[:32]` (table sha) and `[:16]` (approval sha) in `_run_set_labels` | artifact-bound | shape of the key that binds one apply to its table and approval |
| record version suffix `[:12]` in `revised_records` | artifact-bound | shortened digest in the new `version_id` (`<id>-v<n>-<12 hex>`), unique per head, payload and curator |
| `table_sha256[:12]` in the PIN prompt text | test-only (display) | shortened digest shown to the human; no behaviour effect |
| `alias-<n>` key of `ConceptLabelEntry.labels` | artifact-bound | label key shape stored in the concept; head comparison and the re-import rebuild must reproduce it |
| NUL separators in hashed text (`revised_records`, `_head_digest`) | artifact-bound | unambiguous field separator inside a digest input |
| `PRAGMA journal_mode=DELETE`, `mode=ro&immutable=1` in `knowledge_store_backup` | artifact-bound / safety-bound | a backup is one self-contained file and is only ever opened read-only |
| blob file name equals its SHA-256 | artifact-bound | the store's own blob naming, used to check the copied tree |
| `ensure_ascii=False`, `indent=2`, `sort_keys=True` in `_print_json` / `_emit` | protocol-bound | report layout: readable Vietnamese, stable key order |
| report `status` values `dry_run`, `unchanged`, `applied`, `verified`, `mismatch` | protocol-bound | machine-read result vocabulary of the commands |
| error codes (`backup_unverified`, `backup_not_cleaned`, ...) | protocol-bound | refusal vocabulary asserted by tests and the sheet |

### Mutants (decision 110; scratch copy `.tmp/r3-alias-import/mut`, focused `-k`, 2 workers; runner `.tmp/r3-alias-import/mutants.py`)

| Id | Mutation | Result |
|---|---|---|
| M0 | control, no change | survived as expected (4 passed) |
| M1 | `*.csv text eol=lf` removed from `.gitattributes` | killed |
| M2 | `_discard` reports success without removing | killed |
| M3 | console JSON back to `ensure_ascii=True` | killed |
| M4 | one transaction per record (reviewer R4) | killed by the new tracked crash test |
| M5 | unverified backup kept (no `backup_unverified`) | killed |
| M6 | `pho bo` removed from `banned_aliases` | killed |
| M7 | uncleaned remainder not reported (`backup_not_cleaned`) | killed |

### Checks result (fix round 1; once, on the final bytes)

- `test_slot.py` + `pytest -n 2`: `test_knowledge_concept_labels.py`, `test_knowledge_concept_labels_cli.py`, `test_knowledge_curator_review.py`, `test_knowledge_infor_import.py`, `test_config_key_effect.py`: **383 passed** (140 s). One isort-only import move in the CLI test file followed; 3 affected tests rerun green.
- `ruff check src tests/unit/test_knowledge_concept_labels_cli.py tests/unit/test_knowledge_concept_labels.py`: All checks passed. `ruff format --check src/image_correction` plus the two test files: `387 files already formatted`.
- `mypy src/image_correction`: `Success: no issues found in 385 source files`.
- `eol_check.py`: clean.
- `not_run`: full suite (Ubuntu CI is canonical), Linux run, live store, backup of the real store, index rebuild.

