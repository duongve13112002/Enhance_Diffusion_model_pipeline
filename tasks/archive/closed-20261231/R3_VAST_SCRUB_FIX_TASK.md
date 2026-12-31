> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-SCRUB-FIX: the Vast scrub never deletes outside its roots

Owner: PM (direct, small high-risk fix). Requirements: R-198, R-212; CLAUDE.md section 6. Configuration impact: None (validation of an existing CLI; no setting added).

## Origin

CI run 6 (Ubuntu shard 1) reported that `runs/../models` did not raise. The PM then reproduced a real wrong deletion on Windows: `scrub_paths` called `unlink()` on a file target before any containment check, so `runs/../models/w.bin` deleted `models/w.bin`.

## Attempt 1 (`b602535e`)

- `..` is refused.
- The parent of a nested target is resolved inside the scrub root.

Both reviewers RETURNED it:
- **Opus** ([review](R3_VAST_SCRUB_FIX_REVIEW_CLAUDE.md)):
  - F1 P2: `runs/C:w.bin` escapes to another drive.
  - F2 P2: a scrub root or `.secrets` that is an in-tree link was followed.
  - F3 P2: Windows junctions are not `is_symlink()`, and `os.walk` enters them.
  - F4-F6 P3.
- **Gemini** ([review](R3_VAST_SCRUB_FIX_REVIEW_GEMINI.md)): the same class as F2, rated P0.

## Attempt 2 (class fix)

- **Validate everything first (F6):** every requested path and secret name is checked before anything is deleted.
- **Part validation (F1):** parts may not be empty, `.`, `..`, or contain `:` (drive, alternate data stream). The first part must be exactly `.tmp` or `runs`.
- **No link is ever followed (F2, F3):** a symlink or junction (`_is_link` = `is_symlink() or is_junction()`) in any middle segment, the scrub root or `.secrets` included, is refused. One in the last segment is removed itself, falling back to `rmdir` for Windows directory links. The tree removal is a `scandir` recursion that treats every link or junction as a leaf. It replaces `os.walk`, which enters junctions on Windows.
- **Tests:** `tests/unit/test_vast_host_remote.py` gains drive and stream parts, middle links, a scrub root that is a link, a `.secrets` link, nested links inside a scrubbed tree, and validate-before-delete.
  - On Windows without the symlink privilege, `_dir_link` makes a real junction (`mklink /J`, test-only), so these tests run on both OSes instead of skipping.
  - 11 of the new cases fail on `b602535e` and all 36 scrub cases pass on attempt 2.
- **Sibling sweep:** every other recursive delete in `src/` is `shutil.rmtree`, which does not follow symlinks or junctions (Python 3.8+), on code-owned staging paths. `b3_cluster_smoke` walks with `followlinks=False` only to inspect before `rmtree`. No other site has the class.
- **Residual (P3, accepted):** a time-of-check/time-of-use race between validation and deletion. The Vast host is single-tenant and destroyed after use (Opus F5).

## Round 2

Opus ([re-review](R3_VAST_SCRUB_FIX_REREVIEW_CLAUDE.md)) and Gemini ([re-review](R3_VAST_SCRUB_FIX_REREVIEW_GEMINI.md)) ACCEPT; every round-1 finding fixed as a class. PM fixed the Opus P3 notes: N1 (a part ending in a dot or space is refused), N2 (iterative post-order removal, no recursion limit). N3 (an `OSError` mid-tree loses the counts; same as before) stays a residual.

## Checks

- Focused `test_vast_host_remote.py`: 173 passed, 0 skipped (junctions on Windows); ruff, ruff format, mypy clean on `vast_host.py`. Linux symlink branches run in Ubuntu CI (run 8).

`not_run`: a live scrub on a Vast host (none rented).

## Handoff

- **Current status:** accepted after round 2; merged on `r3-batch-20261011`.
- **What was already done:** class fix, residual fixes, tests, reviews.
- **What the next agent must do:** nothing; residuals F5 (TOCTOU) and N3 stay accepted.
- **What must not be repeated:** the round-1 and round-2 probes; the tests cover them.
