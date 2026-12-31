> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GENCLIENT-PARITY: generation HTTP client key-set parity test (2026-10-16)

Brief: `.tmp/pm-state/briefs/genclient-parity.full.md` (main checkout). Decisions 259, 382; R-254. Haiku implementer. `Trivial: yes` (test-only; Step 0 skipped).

## Brief header

- **Goal:** a test fails when `generation_http_client` key sets drift from the server, instead of a live refusal.
- **Done check:** both new tests pass; each fails on its scratch mutant; ruff, ruff format --check and flake8 clean; the file passes through `test_slot.py`.
- **Scope:** `tests/unit/test_generation_http_client.py` only. No product code.
- **Run limit:** CPU only; no Git writes, network, GPU or paid calls.

## Current status

Complete, uncommitted (PM commits). Changed: `tests/unit/test_generation_http_client.py` (+23/-1).

### Research required before code

None: project-owned parity check, no external API or algorithm. Sources read in-repo (see evidence).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does `_RECEIPT_KEYS` equal the server receipt fields? | `src/image_correction/generation_jobs_api.py` `GenerationJobReceipt` (l.131-145); `src/image_correction/generation_http_client.py` `_RECEIPT_KEYS` (l.90-105) | raw | Same 12 names: job_id, state, reason_code, version, request_sha256, config_sha256, cancel_requested, created_at, updated_at, deadline_at, terminal_at, record | source-verified |
| Does `_IDENTITY_KEYS` equal the identity the server serves? | `src/image_correction/generation_entry.py` `_identity` (l.68-86), served at `generation_jobs_api.py` `service_info` (l.417-423); `generation_http_client.py` `_IDENTITY_KEYS` (l.106-115) | raw | Same 6 names: contract, service_id, config_sha256, correction_mode, correction_provider_profile_id, unsupported_fields | source-verified |
| Test style | `tests/unit/test_wp8_live_io.py` `test_parity_constants_equal_the_server_code` | raw | Plain asserts comparing constants to server-side values | source-verified |
| Build the server identity without copying keys | `tests/unit/test_generation_request_v2.py` `test_service_info_lists_the_refused_fields_in_contract_order` | raw | Same `SimpleNamespace` context and `make_service` double | source-verified |

### Changes

- `test_parity_receipt_keys_equal_the_server_receipt_model`: `frozenset(GenerationJobReceipt.model_fields) == _RECEIPT_KEYS`.
- `test_parity_identity_keys_equal_the_server_identity_dict(tmp_path)`: calls the real `generation_entry._identity` with a `SimpleNamespace` context (`generation_pipeline=None`, `correction=None`, `config_sha256="c"*64`) and the `make_service` double, then compares its keys with `_IDENTITY_KEYS`. No key list is copied into the test.
- Imports added: `SimpleNamespace`, `_identity`, `_IDENTITY_KEYS`, `_RECEIPT_KEYS`, `GenerationJobReceipt`.

### Configuration impact

None: test-only change. It reads or sets no runtime value, default, path, timeout, model or device.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None (test-only; no runtime value changed) | n/a | n/a | n/a | n/a | test-only (the `"c" * 64` digest is a labelled test double) |

## Steps

1. Read `generation_http_client.py`, `generation_jobs_api.py`, `generation_entry.py`, the wp8 parity test and the request-v2 identity test; recorded in Research evidence.
2. Added the two tests and imports after `test_the_runtime_digest_the_driver_compares_is_the_digest_the_server_reports`.
3. Ruff reported SIM300 (Yoda comparison) on both asserts; swapped operands. Re-ran all checks on the final bytes.

## Checks

- Import origin: `image_correction/__init__.py` under worktree `src`.
- `tests/unit/test_generation_http_client.py` via `test_slot.py` (`-o pythonpath=<worktree>/src`): **127 passed** (final bytes). An earlier run had 16 setup errors only because the `--basetemp` parent did not exist; fixed by creating it, not a code failure.
- `ruff check tests/unit/test_generation_http_client.py`: "All checks passed!" (after the SIM300 fix).
- `ruff format --check tests/unit/test_generation_http_client.py`: `1 file already formatted`.
- `flake8 tests/unit/test_generation_http_client.py`: exit 0, no output.
- mypy on the file: first run resolved `image_correction` from an installed copy (248 errors, misleading). Second run with `MYPYPATH=<worktree>/src` (cache under `.tmp/`): no errors reported in `test_generation_http_client.py`; 112 errors in 11 other test modules imported by it, none changed here. The project gate (`python -m mypy`, `files = src/image_correction`) was not run: no `src` file changed.

## Mutants (scratch copy `.tmp/parity/`, deleted)

- **M1:** `"fake_receipt_key"` added to `_RECEIPT_KEYS` → `test_parity_receipt_keys_equal_the_server_receipt_model` FAILED: `Extra items in the left set: 'fake_receipt_key'`. (`-k parity` also ran a hypothesis property test, which failed on the same mutated key set.)
- **M2:** `"fake_identity_key"` added to `_IDENTITY_KEYS` → `test_parity_identity_keys_equal_the_server_identity_dict` FAILED: `Extra items in the left set: 'fake_identity_key'`.

Both mutants were run once each, on the scratch copy only; the worktree module was never edited for them.

## not_run

- Whole-project `python -m mypy` gate: no `src` file changed; the test-file mypy run is above.
- Full test suite: worktrees never run it; Ubuntu CI on push is canonical.
- Hypothesis `explore` profile: not run; the default `ci` profile was used.

## Completion report

- **Work completed:** two parity tests added; both mutants caught; lint clean.
- **Result and evidence:** 127 passed; M1 and M2 failed as shown above; ruff check and format clean; flake8 clean.
- **Important changes and reasons:** the identity test uses the real `_identity`, so a key added on the server side fails it without a copied list.
- **Problems, risks and remaining work:** none in product code. The key sets match today. Scratch removed; no servers or subprocesses started.

## Handoff

- **Current status:** complete; uncommitted; PM to review and commit.
- **What was already done:** tests added, mutants M1/M2 run and reverted, checks above.
- **What the next agent must do:** review the diff of `tests/unit/test_generation_http_client.py` and commit per PM rules.
- **What must not be repeated:** the mypy run on the test file with default import resolution (it loads an installed `image_correction` and reports misleading errors); the `-k parity` mutant run (already recorded).
