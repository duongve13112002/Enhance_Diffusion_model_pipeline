> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX5: WP8 live client rejects the receipt `deliverable` field

Brief: decisions 259, 375, 382; R-254, R-261; `trivial` (no Step 0). Sonnet implementer. Worktree
`r3-ci-fix5`, branch `r3-ci-fix5-20261016`, base `004c2184`. Not committed (the PM commits).

## Configuration impact

None. The change adds a strict parser branch for a server wire field. The retained literals are
`protocol-bound` (the receipt key set, the deliverable key set and kind set, parity-tested against
`CorrectionDeliverableDocument`); the label vocabulary and the reason and unmet-id grammars come
from the shared `deliverable_label.DeliverableLabel`, not from a copy. No model, endpoint, device,
budget, timeout, path or deployment choice is introduced, so no profile field, override test or
missing-field refusal test applies.

## Report

**Cause.** Always-image B3a added `deliverable: CorrectionDeliverableDocument | None` (omitted when
None) to `CorrectionJobReceipt`. `wp8_live_io.parse_job_receipt` did not know the key, so a live
receipt that carried a deliverable was refused with "job receipt fields differ from the protocol".
A real client defect; the failing CI test `test_parity_constants_equal_the_server_code` was the
parity guard catching it.

**Fix** (`src/image_correction/wp8_live_io.py`).
- `deliverable` joins `_RECEIPT_OPTIONAL_OBJECTS`; new parity constants `_DELIVERABLE_KEYS` and
  `_DELIVERABLE_KINDS`.
- New `_check_deliverable`, called when the key is present. It requires a JSON object whose key
  set equals the server model's, `kind` in the closed kind set, `sha256` lower-case 64-hex,
  `label` a string, and `reason_codes` / `unmet_requirement_ids` lists of strings. It then rebuilds
  `DeliverableLabel(label, reasons, unmet)`, which enforces the decision 382 vocabulary, the token
  and requirement-id grammars, uniqueness and bounds, and the consistency rules the server also
  applies when it writes the record (`passed` carries no reason and no unmet id; `not_met` names at
  least one unmet id; only `not_met` lists any; every other label states a reason). That is no
  looser than `CorrectionDeliverableDocument` and stricter where the label model is.
- Absent stays valid; `null`, a non-object, an extra or missing key, a wrong type, an unknown
  kind or label, and a `passed` with a reason are refused with "job receipt deliverable is invalid".
- `JobReceipt` is unchanged (no caller needs the deliverable).

**Tests** (`tests/unit/test_wp8_live_io.py`).
- The parity test also asserts that `_DELIVERABLE_KEYS`, `_DELIVERABLE_KINDS` and the
  `DELIVERABLE_LABELS` vocabulary equal the server model's fields and Literal arguments.
- `test_job_receipt_parser_accepts_a_server_deliverable`: every label x every kind, built through
  the server `CorrectionJobReceipt`.
- `test_job_receipt_parser_accepts_an_absent_deliverable`; `test_deliverable_fixture_covers_every_label`.
- `test_job_receipt_parser_refuses_a_malformed_deliverable`: 30 forms (non-object x4, extra key,
  each missing key, unknown kind, kind type, sha256 case/length/type, unknown label, label case,
  label type, reasons as string/item type/grammar/duplicate/empty, unmet on unverified, unmet as
  string/item type/grammar/empty on `not_met`, `passed` with a reason, `passed` with an unmet id).
- Existing receipt cases are unchanged.

**Sweep** (strict client parsers that mirror server models B1/B2/B3a/B5 changed).
- `generation_http_client.parse_receipt` `_RECEIPT_KEYS` (12 keys) equals the
  `GenerationJobReceipt` fields; `record` is an unconstrained dict on both sides. Clean.
- `generation_http_client.parse_service_identity` `_IDENTITY_KEYS` equals the dict that
  `generation_entry` serves. Clean.
- `generation_http_client._label_from_headers` / `_require_declared` already rebuild
  `DeliverableLabel` from the `X-Image-*` headers and the record. Clean.
- `b3_cluster_smoke` validates with `CorrectionJobReceipt.model_validate` (the server model). Clean.
- `wp8_live_io` telemetry (`_WORKER_KEYS`), operator output (`_OPERATOR_KEYS`) and the error body
  mirror the editor step clock and operator scripts, which B1-B5 did not touch. Clean.
- Not fixed, residual: `generation_http_client` has no test that compares `_RECEIPT_KEYS` /
  `_IDENTITY_KEYS` with the server models, so a future drift would surface only on a live reply.
  Not in this brief; suggested follow-up.

**Checks** (each run once on the final bytes unless noted).
- `test_wp8_live_io.py`: 171 passed. The wider slot run (13 files: `test_correction_jobs_api.py`,
  `test_generation_http_client.py`, `test_wp8_*.py`, `test_wp8_live_io.py`): 1244 passed, run
  before one redundant-check removal and before `ruff format` reflowed one test line; the final
  `test_wp8_live_io.py` rerun after both is the 171-pass result.
- `ruff check`: All checks passed! `ruff format --check`: 2 files already formatted. `flake8`:
  clean. `mypy --platform win32` and `--platform linux` (full configured set): Success, no issues
  found in 330 source files.
- Mutants (scratch copy, `PYTHONPATH` and `-o pythonpath` on the scratch `src`; the origin test
  `test_suite_imports_this_worktree_source` passed there), focused on `-k "receipt or parity or
  imports_this"`:

  | # | Mutant | Result |
  |---|---|---|
  | 1 | `deliverable` dropped from the optional keys | killed (parity test) |
  | 2 | key set `!=` relaxed to `>=` | killed (`extra-key`) |
  | 3 | sha256 check removed | killed (`sha256-case`, `sha256-length`) |
  | 4 | `DeliverableLabel` rebuild removed | killed (8 cases) |
  | 5 | kind check removed | killed (`unknown-kind`) |
  | 6 | `_check_deliverable` call removed | killed (30 cases) |
  | 7 | explicit `label in DELIVERABLE_LABELS` removed | survived: equivalent, `DeliverableLabel` enforces the same vocabulary; the redundant check and its import were deleted instead |

**`not_run`.** Live correction-serve smoke (no network, GPU or listener allowed); the Ubuntu CI
shard (the PM's batch run is canonical); the full suite (worktrees never run it).

**Notes.** No `ANTHROPIC_*` clearing was needed. Scratch under `.tmp/ci-fix5/` was deleted; no
server or background process remains.
