> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX review (commit 1f58a6a4, base c13bca6a)

## Step 0

- Plan: read the diff and task fixes; check each fix against the CI failure mechanism; probe the ratio floor; verify the validator against `audit_service.py:1024`; grep for sibling traps; run the named test sets once.
- Finish line: findings table with coverage; at most 3 mutants; scratch removed.

## Verification

| Dimension | Result |
|---|---|
| Sweep slices (nofamily) | `code % 32` partition is complete and disjoint by construction and a test asserts it. Each slice is about 1/32 of 227 s x 4.6 = about 33 s on Ubuntu with `--cov`, far under the 600 s kill. Per-slice floor `> 31` matches the old `> 1000` proportionally. Clean. |
| Scan ratio (compounds, spaced_vi) | Probe (this machine, best of 3, process time): small input costs 0.25-1.1 s, 4x input 0.9-4.4 s, so ratio about 3.4-4.1. The small cost is far above `SCAN_CLOCK_FLOOR` (0.05 s), so halving sizes did not blunt quadratic detection (16x vs limit 8). Best-of-3 on both sizes drops a single noisy sample; the new spiky-sample test pins it. Clean. |
| Status-script clock | Ledger pinned to 2026-10-15 through the module attribute; the month logic still runs, and a sibling test pins that a month without credit reads 0. Does not hide a month bug. Clean. |
| Validator `>=` | Matches the runtime rule `elapsed + worst > budget` (audit_service.py:1024) for any elapsed above 0; equality was an unreachable-success config. Committed profiles are far below. Boundary tests cover exact, +1, and below. Clean. |
| Placement test | Headroom derived from `PLACEMENT_LIMITS`; sibling test with an advancing clock pins the Linux behaviour. Clean. |

## Findings

- P3 (nonblocking), sibling trap class: absolute wall bounds on real-clock timing exist elsewhere (for example `tests/unit/test_correction_jobs_api.py:1395,1453` `< 0.2`/`< 0.15`, `test_knowledge_index.py:1391` `< 0.08`, `test_merged_vlm_edit_check_cap.py:59`). They bound waits and sleeps, not CPU work, and I have no CI evidence of failure; not a defect now. Other full 0x110000 sweeps (`compounds.py:978,1016,1034`, `nofamily.py:532`) are not sliced; the neighbouring one measured 186 s on Ubuntu, under 600 s, so no action is needed unless they grow.
- No P0-P2.

## Checks and mutants

- Test sets: `not_run`. Two attempts through `test_slot.py` never got a slot (both slot locks, `slot-0`/`slot-1`, were held by other agents for over an hour); I stopped my own queued processes by PID and did not bypass the limiter. The author's recorded runs (2056 + 965 passed; configs sweep 29357 passed) are not re-verified by me.
- Mutants: `not_run` (same blocker; the author's 7 + 4 mutants are not re-verified). My only evidence is code inspection and the timing probe above (run directly, not pytest).
- Scratch removed; no process of mine left running.

## Verdict

No P0-P2 found; the five fixes and the validator edge look correct. Open risk: my own test execution is missing.
