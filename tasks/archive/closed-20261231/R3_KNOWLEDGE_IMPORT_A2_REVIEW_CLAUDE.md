> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-IMPORT a2 delta re-review (decision 112)

Reviewer `opus-review-kimport2`, QA (`opus-qa-high`), Claude Opus 5.5, effort high. Delta `f25501eb..f0797f0d`.
Requirements R-029, R-230, R-240; decisions 238, 240, 257, 267. No git writes, GPU, network or provider calls.
`.secrets/` was not opened; probes used each test project's own temporary `.secrets/` through the `_main` seam.

## Verdict

**ACCEPT.** Every blocking finding is fixed as a class. The F2 label patch is still unapplied, but that state cannot
make an unreviewed draft retrievable, and the patch itself checks out. Three new P3 items and one note follow; none
of them blocks.

## Per-finding table

| Finding | Outcome | Evidence |
|---|---|---|
| Opus F1 / Gemini P1 (P1) `decide` approves without auth | **Fixed as a class** | `_require_development_profile` (`knowledge_curator_cli.py:230-243`) runs before any store read in `decide` (`:283-284`) and in `set-pin` (`:268`). It refuses a gateway profile, a missing `development_actor_id`, and any `--curator` other than that actor. A PIN is then checked (`:291-292`) before `build_review_app`. The injection hook is gone from public `main(argv)` (`:327-328`); it now lives in private `_main` (`:305`). Tests: review `:470`, `:490`, `:509`, `:626`; probe 5. A PTY still passes `isatty`, but it also needs the PIN. |
| Opus F2 / Gemini P2b (P2) R-230 allowlist | **Fixed** (port gap is P3 N1) | The example profile adds CC-BY-2.5 and CC-BY-SA-2.5, plus ports flagged as an assumption. `_check_license_family` (`knowledge_curator_import.py:169-186`) restricts ids to R-230 families with matching flags. Tests: import `:231-326`. |
| Gemini P2a assertion `user_approved` label | **Patch delivered, not applied; no retrieval leak** | Unapplied state: the index admits only `active + approved` records, and `_join_assertion` refuses `unverified` (`knowledge_index.py:506`). A pending draft labelled `user_approved` therefore cannot be indexed or retrieved before a human decision. The label stays misleading at rest only. See "F2 patch" below. |
| Gemini P2c / Opus P3 `.yml` evasion | **Fixed** | Renamed to `.yaml` and registered in `tests/support/tracked_profiles.py:21-35`, with a load test so the entry cannot hide a broken file. |
| Opus P3 drafts-only assert | **Fixed** | `_require_drafts_only` (`knowledge_curator_import.py:1325-1337`) is called in `execute_import` (`:1358`); test at import `:612`. |
| Opus P3 NC/ND refused in code | **Partial** (N1) | Refused in the non-port forms; port-shaped ids slip through. |
| Gemini P3 `duplicate_of_existing_asset` untested | **Fixed** | import `:608`. |
| Gemini P3 junction fallback | **Fixed** | import `:511-529`. It ran here (not skipped); only the file-symlink test at `:505` skips. |
| Opus doc nit (re-import ids) | **Fixed** | Task file attempt-2 F5 row. |

## PIN handling (scope item 2)

| Check | Result |
|---|---|
| scrypt parameters and salt | N=2^17, r=8, p=1, dklen 32 (`knowledge_curator_pin.py:59-63`). These are the OWASP scrypt minimum. The salt is 16 bytes from `secrets.token_bytes` (`:160`). Stored parameters are bounded to 2^14..2^18, r≤16, p≤4, and `maxmem` is set (`:67-72`, `:126-128`, `:150`). Clean. |
| Constant-time compare | `hmac.compare_digest` on the derived keys (`:183`) and on the repeated entry (`:348`). The curator-id check is not secret. Clean. |
| Attempt limit | An `O_EXCL` slot file is reserved **before** the compare (`:294-306`, `:323`), so the budget is shared across processes and a crash counts as a failure. Probe 3: 5 wrong PINs lock the vault, then the right PIN is refused with no prompt. **Reset:** deleting `.secrets/<pin>.attempt-*` resets it, as documented. Raising `pin_max_attempts` in an agent-writable profile also reopens it, up to the ceiling of 10 (probe 3). Both are bounded and reasoned acceptable with `pin_min_length ≥ 6`; recorded as a note. |
| `getpass`, pipes, argv, env | `is_interactive` needs both streams to be TTYs (`:105-106`). On Windows, `win_getpass` reads the console through `msvcrt.getwch`, not stdin, and sends a replaced `sys.stdin` to the fallback (installed `getpass.py:97-100`). On POSIX it opens `/dev/tty`. The fallback's `GetPassWarning` is promoted to an error (`:111-116`). There is no `--pin` argument and no environment read. Mutant R2 was killed. Clean. |
| File permissions | POSIX: `O_CREAT` 0o600 plus `chmod 0o600`. Windows: a protected current-user DACL (the same script as `b3_cluster_smoke.py:412-416`, through `trusted_powershell`), then `SecretLoader.validate_file`; on failure the file is unlinked (`:369-378`). Nit: on Windows the hash line is written before the DACL is replaced, so for a moment it sits under the inherited `.secrets/` ACL. The POSIX mode test was not run (Windows host). |
| Overwrite without the old PIN | Replacing calls `verify` first (`:343-345`). The create path uses `O_EXCL` on the target (`:359-366`). Clean. Deleting the file out of band is the documented residual. |
| PIN or hash in logs or errors | All messages are fixed strings. `CalledProcessError` is swallowed (`:374-378`). Probe 3 found neither the wrong PIN nor `TEST_PIN` in stdout or stderr. Clean. |

## F2 patch (scope item 5)

- **Misleading in its unapplied state?** Not for retrieval or indexing (reasons in the table above). It misleads only at
  rest (`status: user_approved`, `reviewed_by: null`), and the profile comment says so (`example.yaml:21-23`).
- **Correctness:**
  - `git apply --check` is OK. In scratch the patch applied with one hunk offset by 4 lines (review tests).
  - Patched `test_knowledge_curator_review.py` + `test_knowledge_curator_import.py`: **165 passed, 1 skipped**. That
    includes `test_import_approve_build_activate_retrieves_only_the_approved_asset`, so the new nested
    `version_id`/`revision_of` joins and is retrieved.
  - The stamp is deterministic from the reviewed `version_id`, so a retried decision reuses it.
  - Re-import after approval stays idempotent through `_is_approval_of`.
- **PM notes (nonblocking):**
  1. Apply the patch before any real-store import. Drafts already stored as `user_approved` are not re-stamped
     (`_payload_after_review` only promotes `UNVERIFIED`). A re-import of those drafts would also conflict: the
     planned record is `unverified`, the stored pending one is `user_approved`, and `_is_approval_of` needs
     `APPROVED`. Today the 285-record set exists only on a deleted scratch store (task `:13`).
  2. The patch promotes every approved `UNVERIFIED` assertion, including SPA-created ones. That is consistent with
     "approval is the human decision", but it is a semantic change to the API; note it in the API docs at
     integration.
  3. Applying the patch makes the four hash-scoped reports stale (task `:194`).

## New findings (all P3, nonblocking)

### N1 (P3, reproduced): port-shaped NC/ND/PD ids pass the R-230 family check

- **Where:** `knowledge_curator_import.py:121-123`. The port group is `-[A-Z]{2}`, and the refused-mark scan runs
  only when there is no match (`:172-179`). The test oracle shares the same port definition
  (`test_knowledge_curator_import.py:292-294`).
- **Probe 1:** a profile row with id `CC-BY-3.0-NC`, `CC-BY-SA-3.0-ND` or `CC-BY-2.5-PD` (and a by-nc-nd URL)
  validates.
- **Expected:** the comment says "Public-domain marks, NC and ND ids match nothing here".
- **Impact:** low. It needs a profile row whose id is not a real CC id; real NC/ND ids (`CC-BY-NC-4.0`) are refused.
  Still, a claimed safety-bound check fails open on these shapes.
- **Fix:** also apply `_REFUSED_LICENSE_MARKS` to matched ids, or replace `[A-Z]{2}` with an explicit port list, and
  update the oracle.

### N2 (P3, reproduced): residual understated; an agent can mint a second curator and PIN at any time

- **Where:** task `:264` and `knowledge_curator_pin.py:15-17` say "before the user does". `pin_file`,
  `curator_ids` and `development_actor_id` are all selected by agent-writable `--profile`/`--config` files.
- **Probe 2:** the user's PIN for `local-curator` already exists. An agent then writes `agent-knowledge.yaml`
  (`development_actor_id: mary`) and `agent-import.yaml` (`curator_ids: [mary]`, `pin_file: .secrets/agent-pin`),
  runs `set-pin` and then `decide` through a TTY console. Observed: exit 0; the records are `approved`, with
  `reviewed_by = mary`, in the shared store. The user's PIN file is untouched.
- **Baseline:** this adds no reach. `DevelopmentLoopbackAuthorizer` (`knowledge_server.py:96-110`) already gives any
  loopback client the configured actor with no credential, so a self-written dev config plus the server does the
  same thing with no TTY and no PIN. The barrier is a rule ("agents never run `set-pin`"), and that rule is still
  pending in PM policy.
- **Fix:**
  - Correct the residual text to "at any time, via its own profile and PIN file".
  - Optionally, put the PIN path and curator in `CLI_DECISION_MARKER`, so the audit shows which PIN file authorized
    each decision.
  - Optionally, make the PIN path a fixed protocol constant, so a second PIN cannot exist without touching the
    user's file.
  - Add the PM-policy rule.

### N3 (P3, reproduced): `set-pin` create path deletes an unrelated `.secrets/<name>.new`

- **Where:** `knowledge_curator_pin.py:357-358` unlinks the staged path even when `replace` is false.
- **Probe 4:** with `pin_file: .secrets/other` and an existing `.secrets/other.new`, `set-pin` exits 0 and the `.new`
  file is gone. `_clear_attempts` (`:308-311`) similarly deletes any `<name>.attempt-*`.
- **Impact:** it needs the user to run `set-pin` with a profile that names such a file; possible loss of an unrelated
  secret file.
- **Fix:** unlink the staged file only when `replace` is true, and create it with `O_EXCL` (already done).

## Coverage

| Dimension | Result |
|---|---|
| Listed findings | All fixed; F2 label as a verified unapplied patch (accepted, PM decision). |
| Dev-only gate | Clean. Gateway, wrong actor and agent-looking ids are refused before the PIN. Agent-written profiles: N2 (baseline parity). |
| Public `main()` signature | Clean: `["argv"]` (probe 5); console and cost are injectable only through `_main`. |
| PIN handling | Clean except the note and N3; see the PIN table. |
| Licence allowlist | Fixed; N1. |
| Retrieval before a human decision | None (index `active + approved` gate plus the `unverified` refusal). |
| Audit | `CLI_DECISION_MARKER` plus the user's reason; a reject needs a reason before any prompt (review `:675`). |
| Config audit (a2 rows) | Present and classified. `pin_*` are required with no default (review `:609`), bounded, and have override tests. |
| Lifecycle / cleanup | No servers; the staging cleanup is unchanged. |
| Secrets | The PIN never reaches argv, the environment or output (probe 3). |
| Tests / mutants | Adequate. The 3 reviewer mutants below were all killed. |
| Docs | Deferred to acceptance (decision 113); N2 wording. |

## Tests, probes, mutants

All runs used a scratch copy (`src tests prompts configs contracts scripts tasks` + `pyproject.toml`) under
`.tmp/kimport-rev2/`, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted to be
the scratch `src`. Every run went through `test_slot.py`.

- **As committed** (`pin` + `review` + `import`, `-n 2`): **214 passed, 3 skipped** (POSIX mode bits; 2× symlink).
- **F2-patched tree** (`review` + `import`, `-n 2`): **165 passed, 1 skipped**.
- **Probes** (`test_rev2_probes.py`, scratch only, deleted): 7 passed. These are probes 1-5 above; the outcomes are
  quoted under N1-N3 and in the tables.
- **Mutants** (on `test_knowledge_curator_pin.py`, `-n 2`):

| Mutant | Target | Result |
|---|---|---|
| R1 | `verify` curator binding removed (`:319`) | killed (`test_verify_refuses_a_pin_stored_for_another_curator`) |
| R2 | `GetPassWarning` no longer an error (`:112`) | killed (`test_system_console_never_falls_back_to_reading_a_pipe`) |
| R3 | `O_EXCL` dropped from the attempt slot (`:297`) | killed (3 tests: lockout, persistence, property) |

## not_run

| Item | Reason |
|---|---|
| ruff / mypy / flake8 / `ruff format --check` | Superseded by the author's runs (decision 111); no suspicion. |
| The author's 10 mutants | Not replayed (decision 110). |
| POSIX permission test, Linux PTY | Windows host. |
| Live `set-pin` / `decide` on a real console | Brief forbids it against the real secrets root. |
| Hypothesis `explore` profile | N1 was found by reading; the oracle shares the same gap. |
| Config-scan neighbour tests | Outside the brief's focused set. |

## Cleanup

`.tmp/kimport-rev2/` (89.6 MB, no links or junctions inside) was deleted after this report. No processes were left running.

## Handoff

- **Current status:** delta re-review done; **ACCEPT**, with P3 residuals N1-N3.
- **What was already done:** finding-by-finding check, PIN audit, probes 1-5, focused tests on both trees, 3 mutants.
- **What the next agent must do:** the PM decides on the F2 patch and applies it before any real-store import (note
  1). The PM records N1-N3 as residuals or folds them into a small P3 fix (one fresh reviewer), corrects the N2
  wording, and adds "agents never run `set-pin`" to the PM policy.
- **What must not be repeated:** these probes and test runs on the same bytes.
