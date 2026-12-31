> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREEXIST-FIX attempt 1 (restart)

Branch `r3-preexist-fix-20261010` from INT `dac85fb`. Role: Developer/QA, Sonnet 5.5, effort medium.
Configuration impact: None. No setting, schema or profile changes; the only source change is a process-level memo of an already-computed artifact digest (`artifact-bound`).

## Problem 3: `test_all_query_and_response_identity_fields_remain_bound`

- Cause: `SamResponse` gained `precision_owner`; the table asserts `set(changes) == set(model_fields)` and had no entry for it.
- Fix: the previous session's one-line entry `"precision_owner": {"policy": False, "owner": "other-owner"}` is correct (`_sam_response_sha256` changes with it; test passes). Its edit had converted the whole file to CRLF (HEAD is LF; `ruff format --check` failed); restored LF, diff is now one line.
- Class sweep: other tables over `model_fields` of changed models use the same `set(changes) == set(model_fields)` guard; this was the only stale one found by running the affected file.
- Checks: test passes alone; file passes in the `-n 2` run below.

## Problem 2: `test_images_edit_served_evidence.py` (30 failures)

- Not reproduced on this head: 74 passed (single process) and 116 passed with `-n 2` together with the attempt2 file.
- Likely cause (reasoned, not proven): fixed earlier by R3-BASE-FIX a2 (`869bf81`, "served-evidence test directories") already in INT, or failures under the CPU-starved/crashed xdist run of problem 1. No change made.

## Problem 1: auto-reference revocation "hang"

- Finding: not a deadlock or an unbounded loop. Stack sampling (main-thread `sys._current_frames()` from a watchdog thread; no faulthandler) and cProfile show the pipeline running; each parametrized case is just very slow (about 50-80 s per case on this machine). `test_auto_reference_use_guard.py` has 75 cases and `test_auto_reference_authority.py` 44, so a serial file is about an hour, and under `-n` with a busy machine it looks like a worker spinning at 100% CPU.
- Cost drivers (profile of `...[add-owner-before_visual-ordinary]`, 84 s under cProfile): about 10,000 SQLite connections, 317k `_getfinalpathname` calls, from 133 `_stored_review_binding` re-validations (every automatic-reference dispatch re-derives the stored review chain by design) and about 800 `placement_implementation_sha256()` calls.
- Fix (partial): `placement_implementation_sha256` rehashed all 238 package `.py` files (24 ms) on every call, about 19 s per case. It is now `functools.cache`d per process (the loaded code is fixed at import; mutant/copied-source tests run separate processes). Case time went from over 70 s to about 50 s.
- Not fixed (residual, needs PM decision): the remaining cost is the deliberate per-dispatch re-validation of stored review evidence in `reviewed_authorizations._stored_review_binding`/`resolve_placement`. Reducing it (for example a per-lease memo keyed on the store's artifact etags) touches revocation/authority security code, so it is out of scope for a pre-existing-test fix and is left as a separate task. Suggested test-side mitigation: mark the 119 cases as slow or reduce parametrization in the exhaustive grids.
- Class sweep: `grep` for other whole-package or per-call digests: only `placement_implementation_sha256` uses `rglob("*.py")` in `src`.
- A flaky failure (`F`) appeared once in `test_revocation_leaves_no_derived_candidate_bytes` while other jobs (ruff, mypy, a `-n 2` run) were running. Not reproduced: the four ids re-ran green one by one (62-78 s each). Cause of the one `F` unknown (no timing assertion in the test; reproduction would need the contended run); recorded as an unexplained flake, not a fix.

## Checks

| Check | Result |
| --- | --- |
| `test_all_query_and_response_identity_fields_remain_bound` | passed |
| `test_images_edit_served_evidence.py` | 74 passed |
| served_evidence + support_preview_attempt2, `-n 2` | 116 passed |
| `test_revoked_references_never_reach_visual_verification[add-owner-before_visual-ordinary]`, `[add-owner-active_visual-ordinary]` | passed, 52 s and 56 s |
| `test_revocation_leaves_no_derived_candidate_bytes` all 4 timings x composite sampled: `before-False`, `before-True`, `after_raw-False`, `after_raw-True` | passed (one `F` seen once under load, not reproduced) |
| `ruff check` / `ruff format --check` / `mypy` on changed files | clean (`2 files already formatted`; mypy: no issues) |

## not_run

- The remaining 119 auto-reference revocation cases (about 1 h serial each file); only sampled ids ran.
- Full suite (CI is canonical).
