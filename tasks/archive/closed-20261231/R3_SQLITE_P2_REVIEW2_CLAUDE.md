> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SQLITE-P2 fix round 1: delta re-review (Claude)

This is an agent review under user delegation, not a human review. The reviewer was Claude Opus 5.5 (agent definition `opus-qa-high`, high effort), working independently of the author. It followed decision 112 step 5. Scope: `4e8c303..51d524d` on `r3-sqlite-p2-20261008`, handoff [R3_SQLITE_P2_FIX1_TASK.md](R3_SQLITE_P2_FIX1_TASK.md). Scratch reports are in `.tmp/review-sqlfix1-claude/reports/`.

## Verdict: PASS

- No P0-P2 finding.
- All triaged items are fixed as classes: Sol F1, Claude F1/F2, the fixture drift and Claude N1-N3.
- The changed lines introduce no regression.
- Two P3 findings do not block. Both are claim or scope completeness issues; the code fails closed or the gap is pre-existing.
- The JSON-depth inventory failure is inherited from the SQLite part-1 branch tip `54898a4`, not from this fix. Its owner is given below.

## Triaged items

| Item | Verdict | Evidence |
|---|---|---|
| Sol F1 (P2): Qwen startup ownership | Fixed as a class | See the Qwen notes below the table. |
| Claude F1 (P3): non-interruptible worker backoff | Fixed | See the backoff notes below the table. |
| Claude F2 (P3): default final guard had no killing test | Fixed | `test_default_guard_refuses_invalidation_after_worker_handoff` (lease, scope, operation) passes. The author's M5 was killed. |
| Fixture drift at `test_correction_runtime.py:1025` | Fixed | Values are 1440 and 4600, with three-route order assertions. The test passes under the unchanged validator, and no production profile changed. |
| N1: Gemini inventory | Fixed for the named modules; the class is incomplete | See F1 below. |
| N2: timeout scope audit rows | Fixed | Audit rows 3 and 4 distinguish the Images request timeout from the enclosing Qwen provider cutoff. |
| N3: note status | Fixed, wording imprecise | See note N3. |

**Sol F1 details (`qwen_client.py:1507-1561`, `:1607-1615`):**
- Ownership passes to a tracked `_finish_cancelled_startup` task before any further await.
- That task observes a failed enter and calls `__exit__` exactly once after a late success.
- A bare `raise` after `suppress` re-raises the first cancellation; the test asserts `args == ("original cancellation",)`.
- `drain_cleanup` shields each owner, so a cancelled drain does not cancel cleanup.
- Six repeated-cancel cases pass: success, failure and exit_failure, each with and without drain cancellation.
- Reviewer mutant MC (owner awaited without shield) was killed in 6 of 6 cases: the cleanup set was empty while startup was still pending.

**Claude F1 details (`auto_reference_access.py:517-533`, `admitted_threads.py:33-98`, `:150-156`):**
- The worker checks its own admission before each wait and each retry.
- The wait uses `Condition(AUTHORITY_LOCK).wait_for`, so it releases L while waiting.
- Every admission state transition in `src/` notifies: `revoke`, `close` and `begin_close`. The only direct assignment, at `:130`, is on a fresh admission that has no waiter.
- `submit_ephemeral_cpu_work` always installs an admission, so the new `None` refusal cannot fire on a legitimate path.
- Cancel, group close, parent revoke and parent close each finish within 1 s against a 10 s backoff.
- Reviewer mutants MA (no notify in `begin_close`) and MB (predicate ignores the parent and group chain) were both killed.

## Findings

### F1 (P3, reproduced): the Gemini base implementation inventory still omits modules that run on every call

- **Bug class:** an evidence inventory leaves out a module on the per-call path, so the evidence stays "current" after that code changes. This is the same class as N1. The fix closed only the two named instances.
- **Location:** `src/image_correction/gemini_smoke.py:836-848`.
- **Omitted modules on the per-call path:**
  - `resources.py`: `run_non_abandonable_thread` at `gemini_editor.py:411` and `wait_non_abandonable_task` at `:529`, for every claimed transport.
  - `image_headers.py`: `read_encoded_image_header` at `gemini_editor.py:571`, for every successful response.
  - `secrets.py`: `SecretLoader`, on every call.
- **Steps:**
  1. Use the canonical `.venv` with `PYTHONPATH=<worktree>/src`.
  2. Run `python .tmp/review-sqlfix1-claude/probe_gemini_scope.py .tmp/review-sqlfix1-claude/temp`. The probe copies `src/image_correction/*.py`, points `gemini_smoke.__file__` at the copy, appends a comment to one module and recomputes `_implementation_sha256()`.
- **Observed:** `auto_reference_access.py: hash_changed=True`; `resources.py`, `image_headers.py` and `secrets.py`: `hash_changed=False` (`reports/gemini-scope-probe.txt`).
- **Expected:** a change to any module that every Gemini base call executes should stale the Gemini base evidence. `gemini_reference_smoke.IMPLEMENTATION_FILES` already lists all three.
- **Why it matters:** the check at `gemini_smoke.py:629` would accept Gemini base evidence as current after a change to response decode validation or settlement ownership. That is a false-current evidence binding.
- **Why it does not block:** the omitted entries are pre-existing code that this round did not change, and N1 named only the two modules. Under the re-review rule this is a residual.
- **Minimal fix:** add `resources.py`, `image_headers.py` and `secrets.py`, or derive the list from the reference-smoke closure. Extend `test_gemini_smoke_hash_binds_every_call_admission` to parametrize over the full list. The Gemini base evidence is already stale in this round, so doing it now costs no extra rebinding.
- **Sibling sweep:**
  - `gemini_reference_smoke`, `flux2_private_http`, `images_edit_served_evidence` and `qwen21_qualification` (HTTP) include all four changed modules (grep at the lines cited by the author).
  - The Qwen21 base and service sets, `flux2_smoke`, `editor_smoke`, `embedding_live_smoke` and the concurrency smokes contain none of the four changed modules.

### F2 (P3, reasoned, claim): the stale-scope list omits the two whole-package digests

- **Bug class:** an incomplete list of the evidence scopes that a change invalidates.
- **Location:** the handoff's "Stale evidence scopes" section (`R3_SQLITE_P2_FIX1_TASK.md:132-134`) against these two scopes:
  - `reviewed_placement.py:422-433`: `placement_implementation_sha256` hashes `rglob("*.py")` over the whole package and is rechecked at `:578` and `:653`.
  - `wp8_evaluation.py:1208-1222`: `implementation_closure` hashes every `image_correction/*.py`.
- **Code path:** any byte change to the four runtime files changes both digests. Placement proposals and WP8 runs recorded before `51d524d` then no longer match.
- **Observed:** the handoff lists only the Gemini, FLUX HTTP, Qwen HTTP and served Images scopes, and says the other inventories are "not independently staled".
- **Expected:** the list also names reviewed placement proposals and the WP8 implementation closure. Both are staled by every source change, including the merge `b658a46` itself.
- **Wrong outcome:** none at runtime, because both consumers refuse a mismatched digest. A reader of the handoff could still undercount which evidence needs fresh runs.
- **Minimal fix:** the PM adds both scopes to the stale list at integration. This costs no attempt.

## Inherited JSON-depth inventory failure: classification and owner

The failure is `tests/unit/test_json_depth.py::test_closed_capability_inventory`. The scanner (`tests/support/json_parser_inventory.py`, `DYNAMIC_IMPORTS`) flags `importlib.import_module(name)` at `sqlite_driver.py:107` as `UNKNOWN-PARSER-CAPABILITY`. The test refuses any UNKNOWN row (`:402`), and the fixture has no row for it.

| Tree | Result |
|---|---|
| `54898a4`, SQLite part-1 tip (`r3-sqlite-driver-20261008`) | Fails with the same row (index 165), 17.42 s, on a reviewer export. The SQLite branch never updated `tests/fixtures/r3_depth_inventory.json`; its blob equals base `4d3bee1`. |
| `b658a46`, the merge | Fails with the same row (index 171; the A3 rows shift the index). |
| `r3-integration-20261008` (`eee5738`) | Read-only: the scanner is present but there is no `sqlite_driver.py`, so no such row. |
| `main` (`a894959`) | Read-only: no scanner, no fixture and no driver. |

- **Classification:** the failure is inherited from the SQLite part-1 line. It is a latent defect in `54898a4` that the merge carried over, and is independent of this fix. Neither `main` nor `r3-integration` has it.
- **Owner:** the PM, as a small follow-up on this merge line (R3-SQLITE-P2) before the integration merge. It is attributed to the SQLite part-1 task, not the fix-1 implementer.
- **Fix options:**
  - Preferred (test-only): add an exact, closed classification for that one `(file, function, call)` in the scanner and fixture. It must not exempt other dynamic imports. Hashes of evidence-bound runtime files stay unchanged.
  - Alternative: replace the dynamic import with two explicit branch imports. This changes `sqlite_driver.py`, which stales every scope that lists it (Gemini base and reference, FLUX and Qwen HTTP, served Images).
- **Handoff stale-scope list:** it covers the scopes bound by name. It misses the two whole-package scopes in F2. The inventory fix itself stales nothing if it takes the test-only route.

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Correctness | Full diff read; traced shield semantics (outer cancel does not cancel inner), `suppress` plus bare `raise` re-raise, and the order of done callbacks before shield callbacks in `drain_cleanup` | No defect |
| Edge and failure paths | Late success, failure and exit failure; second cancel; cancelled drain; revocation before the wait, during it and after it expires; zero-delay first attempt | No defect; notes N1 and N2 |
| Concurrency and lifecycle | Condition on the RLock releases L fully; no caller holds L around `wait_revoked`; notify sweep over all state writers; drain shielding; owner tracked before the next await | No defect |
| Security and authorization | B/U/L and final guard unchanged; the new refusals fail closed with no transport; no permissive path added | No defect |
| Evidence binding | Inventory grep over all `*_implementation*` producers; scope probe | F1, F2 |
| Configuration audit | Rows checked against `config.py` bounds and the passing fixture. No new setting or default. New literals: refusal text is protocol-bound, filenames are artifact-bound, test waits are test-only | No defect |
| Secrets and paths | Diff adds no credential, `.secrets` path or artifact. All scratch was under the worktree `.tmp` | Clean |
| Tests | Delta files and covering files run; 3 reviewer mutants, all killed | Adequate; F1 test covers only the 2 named modules |
| Docs | Note and index status; lesson entry | Note N3 |
| Inherited inventory failure | Exported parent runs and read-only branch comparison | Classified above |

## Non-blocking notes

- **N1:** after cancellation, a late `__exit__` failure is consumed silently (`qwen_client.py:1559-1560`, `:1494-1497`).
  - The pool still records a failure cooldown and decrements the reservation (`qwen_service.py:621-631`), so this is fail-closed.
  - A structured log line would keep it diagnosable.
- **N2:** if the loop shuts down with an owner still pending, `asyncio.run` cancels the owner. That cancels the `to_thread` wrapper, and a late successful enter then gets no exit.
  - This is pre-existing and strictly better than before; `aclose` drains first in the normal lifecycle.
- **N3:** the note now says "Independent Sonnet attempt-2 review passed at 54898a4". That is imprecise:
  - Sonnet reviewed only the P3 follow-up delta `17ba566..46dba32`.
  - Attempt 2 itself had a Claude PASS and a Sol FAIL, with F1 triaged within decision 176a.
  - The PM can reword this at integration.
- **N4:** the synchronous `release_to_transport` still uses `time.sleep` on the dispatch thread. This is unchanged A3 behaviour and the author declared it.

## Checks

The environment for all checks:
- Canonical `.venv` (CPython 3.12.10).
- `PYTHONPATH` set to exactly the worktree `src` (or the copied `src`) with forward slashes, with the origin asserted (`reports/origin.txt`).
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONFAULTHANDLER=1`.
- `TEMP`, `TMP` and basetemp under `.tmp/review-sqlfix1-claude/`; `-n` at most 2.

| Check | Result (Windows CPU, unit/native SQLite/mock_contract) |
|---|---|
| Delta files: `test_r3_sqlite_p2_fix1`, `test_qwen_client`, `test_evidence_hash_scopes`, `test_auto_reference_a8_fix1`, `test_correction_runtime`; `-n 2` | **250 passed in 108.26s**, no worker crash (`reports/delta.txt`) |
| Covering files: `test_gemini_smoke`, `test_auto_reference_release_gate`, `_consumer_lifetime`, `test_r3_sqlite_merge`, `test_auto_reference_a8_regressions`; `-n 2` | **135 passed in 195.38s** (`reports/delta2.txt`) |
| Inventory test on `54898a4` and `b658a46` exports | Both 1 failed, same `sqlite_driver.py` row (`reports/inventory-parents.txt`) |
| Gemini scope probe | F1 (`reports/gemini-scope-probe.txt`) |
| MA: `begin_close` without notify | Killed: `[group_close]` waited out the 10 s backoff |
| MB: `wait_revoked` predicate checks only its own state | Killed: `[parent_revoke]`, `[group_close]` and `[parent_close]` |
| MC: lease awaits its owner unshielded | Killed: 6 of 6 repeated-cancel cases, owner set empty |

No SAM or Qwen child-process test was environment-blocked. The a8 peer tests passed with `PYTHONPATH` set to the exact `src`.

**not_run:**
- Ruff, format, mypy and flake8: no concrete suspicion; the author ran them on the same bytes.
- The author's 45-file selection and 8 mutants: same bytes (decision 111).
- The full suite and `test_auto_reference_a8.py`: not delta-specific beyond the files run.
- The Hypothesis explore profile: no parser or grammar change.
- Linux and CI, GPU, provider, network and live runs: out of scope.
- Sol F2 native crashes: PM residual, not re-litigated.
- Stage, commit and push: PM-owned.

## Handoff

- **Current status:** REVIEWING. The Claude delta re-review verdict is PASS, with two P3 findings and notes N1-N4.
- **What was already done:**
  - Delta and covering tests: 385 passed.
  - Three reviewer mutants, all killed.
  - Gemini scope probe.
  - Inherited inventory failure classified with exported-parent runs.
  - Scratch cleaned, keeping only `reports/` and the probe script.
- **What the next agent must do:**
  - The PM merges this verdict with the second reviewer's.
  - Apply F2, and the N3 wording, at integration.
  - Decide whether F1 widens the Gemini base inventory now, while the evidence is already stale, or becomes a residual.
  - Schedule the test-only inventory classification for the `sqlite_driver.py` dynamic import on this merge line.
- **What must not be repeated:** the same-byte statics and author mutants; the parent exports for the inventory question (already proven); the repeating faulthandler timer.
