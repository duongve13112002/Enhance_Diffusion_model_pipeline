> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R-FOLD-RISKS review B (harness and evidence of the numbers)

Reviewer: Sonnet 5.5, single pass (decision 112), read-only. Range `d9d9744c..91ee0459` (worktree HEAD `91ee0459`). R-IDs R-261, R-236; decisions 562, 563, 569, 570, 568. Step 0 (read-only role): nothing to ask; the plan was the brief's five checks, each answered below.

## Verdict: **FAIL** (2 x P2, 7 x P3). The numbers are correct; the paid-call admission is not bound to the ledger the profile uses, and nothing tests it.

Every reported number (probe 1-4 matrices, V03 end-to-end G1-G4, the 246 calls) reproduces from the stored raw records. The two P2s concern the safety of the next paid run, not the evidence already collected. Neither changes the probe-4 result that decision 570's adoption rests on.

## Evidence recomputed (all from stored records, none from the task file)

Scratch scripts (removed): raw checker reply -> role and taken -> confusion; raw planner and checker replies -> production `ledger_from_planner_payload` with and without verdicts -> G1-G4; read-only SQLite on the ledgers.

| Check | Result |
|---|---|
| 1 Fixture sha256 (task file vs committed bytes vs worktree bytes) | set_1 `94378907...`, probe 1 `a034a4ea...`, probe 2 `7cb28de0...`, probe 3 `6478ba79...`, probe 4 `e826c665...`: all five equal in all three places |
| 1 Written before its first call (file mtime vs first ledger reservation, +0700) | set_1 11-05 21:40 vs 11-06 00:28; probe 1 00:42:33 vs 00:46:50; probe 2 00:52:49 vs 00:55:30; probe 3 01:18:25 vs 01:27:08; probe 4 02:15:45 vs 02:18:28. Consistent, but see F3: git cannot show it (commits 01:01, 02:12, 03:30, 05:22 all came after the calls) |
| 1 No probe-4 item copied | No probe-4 item matches probes 1-3 or the set (exact, normalised, excerpt plus entities). Probe 2 D23 is an exact copy of set-1 `ar-D3` (F7); not probe 4 |
| 2 Probe 4 matrix (60 items, each id once, 60 `fold_check` calls, all revision V03, stored role = role re-parsed from the raw reply in 60/60) | depiction 30: order 0, depiction 30; order 30: order 29, depiction 1 (O08, taken [] vs expected [2]); orders with the expected `taken` 29. Equals the task file. Gate (<=1, >=27) met |
| 2 Probe 3 / 2 / 1 matrices | 3: dep 2 order (D09, D16) + 28 dep, orders 29/1 (O05); 2: dep 2 order (D02, D07) + 28, orders 30/30; 1: 10/10 and 10/10. All equal the task file |
| 2 E2E V03 rerun (15 seeded cases = the pre-registered list; strata T5 D5 M3 C2) | G1 D verb dropped flag-only 0 / checked 0 of 5; G2 M: 2 events folded in vi-M1, same in both, hand-read correct; G3 T folded 3 / 3 of 5; G4 trusted C/D/M 8 / 8 of 10 (ja-D3, th-C2 `needs_review`); checker roles order 9, depiction 1. Equals the task file. Gate thresholds are the pre-registered ones. The production service's own fold equals the offline checked fold in 15/15; stored harness fields equal my recompute in 15/15 (the enum fix holds) |
| 3 Ledgers (read-only SQLite) | first window 43 (limit 50), probe 2: 60 (60), probe 3: 60 (60), probe 4: 60 (60), e2e: 23 (50). All `planner/succeeded`, `attempts` 1, model `claude-haiku-5-5`, 0 repairs. Sum **246** = the task file. Each run has its own ledger file except probe 1 (inside the first window, 23 -> 43) |
| 3 `--max-calls` | `required=True`; refused if smaller than the item count (probe) or `2 x cases` (live); checked before every call; repairs are counted through the ledger delta. Enforcement works only when the ledger path read is the one the provider books into (F1) |
| 4 `--route local` | Runs with no paid call: `allow_cloud=False`, no ledger read, a Claude-primary profile is refused; `cross_check` with a Gemini primary is refused at construction. Same `confusion` and same hand-applied gate as the Haiku arm (the script computes no PASS/FAIL in either) |
| 4 `--base-profile` and section 10a | Regex `configs/[A-Za-z0-9._/-]+\.yaml`, no `..`, resolved through `resolve_in_root` + `require_inside`. The 10a steps are executable as written (`artifacts-vlm` precedes `flow-profiles` in `l40s-host.json`; the rendered name exists). Untested live: acknowledged `not_run` in the task file. `vast_flow_profile render --fold-check` verifies no passing probe record (human-gated, F6) |
| 5 Hygiene | Every write goes through `resolve_in_root`/`require_inside`; no `.secrets/` access; records contain no `sk-ant`, `api_key`, `Authorization`, `Bearer` or `.secrets` strings; `runs/` and `configs/evaluation/*.local.yaml` are git-ignored |

## Tests run (FOREGROUND via `test_slot.py`, absolute interpreter, `-n 2`, worktree `src`)

| Set | Result |
|---|---|
| `test_fold_risks_probe/profiles/live_analysis/set` + `test_claude_arm_report` | 162 passed |
| `test_config_key_effect`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`, `test_haiku_planner_fold_check_overlay`, `test_edit_fold_check_config` | 1079 passed |
| `test_evidence_hash_scopes`, configs sweep | `not_run`: no changed manifest or profile, no suspicion |

## Mutants (3, scratch copy, focused files `test_fold_risks_probe.py` + `test_fold_risks_live_analysis.py`)

| # | Change | Result |
|---|---|---|
| M1 | Disable `call_allowed` in the probe `run()` loop (`fold_risks_probe.py:239`) | **SURVIVED** (64 passed) |
| M2 | `depiction_answered_order` also counts `unsure` | KILLED (`test_the_confusion_matrix_counts_true_label_by_returned_role`) |
| M3 | Live `calls_used + 2` -> `+ 1` (`fold_risks_live.py:505`) | **SURVIVED** (64 passed) |

## Findings

### F1 (P2) The call cap reads a ledger file named by the operator, not the one the provider books into
- Where: `fold_risks_probe.py:157,212,239`; `fold_risks_live.py:64,418,487,504-505,556,584-586`.
- Observed: both scripts take `--claude-ledger` and count with `ledger_counts(path, settings)`, which returns `{}` for an absent file. The paid calls are booked into the profile's `claude.ledger.path`. Nothing asserts the two are the same file. If they differ, the booked delta stays 0 for the whole run.
- Expected: the cap counts the same ledger the provider writes.
- Impact: a typo or stale path makes `--max-calls` never fire, `claude_calls_total` reads 0 for paid calls in the record (false evidence on spend), and the local-route "cloud call recorded" guard is blind. The only remaining stop is the profile's per-window limit. All five runs here used matching paths (verified from the ledgers), so no past number is affected.
- Minimal fix: derive the ledger path from the loaded settings (or assert `resolve_in_root(root, claude.ledger.path) == ledger_path` and refuse otherwise); also refuse a missing ledger file on the claude route after the first call.
- Root cause: the admission count and the booking are two independent inputs with no binding between them; a missing file is treated as zero rather than as an error.
- Sibling sweep: both scripts (probe, live) fixed together; `planner_only.py`, `planner_effort_ab.py`, `claude_vlm_smoke.py`, `review_references.py` use the same `ledger_counts`-style read of an operator path and were seen to share the pattern but **not probed in depth** (outside this diff).

### F2 (P2) No test drives the paid-call loops; the cap, the +2 per case and repair counting are untested
- Where: `fold_risks_probe.py:232-241` (`run()` claude-route loop), `fold_risks_live.py:504-505` (`one()`).
- Observed: only `call_allowed` is unit-tested, and the local-route test makes no ledger call. Mutant M1 (cap removed) and M3 (+2 -> +1) both survived 64 tests.
- Expected: a regression in the one control that bounds paid spend fails a test.
- Impact: the next edit of the loop can silently remove the cap, with no signal until the money is spent.
- Minimal fix: tests with a patched `ledger_counts` and a fake provider that (a) stop at the cap, (b) assert the +2 reservation per live case, (c) count a repair as a call, (d) with F1's fix, refuse a mismatched ledger path.
- Root cause: the admission logic was factored into one small pure function that is tested, while the loops that use it were left untested.
- Sibling sweep: the same shape (pure helper tested, loop not) exists for `claude_arm_report` and `fold_risks_profiles` ledger paths; their tests do bind the profile values (checked in `test_fold_risks_profiles.py`), so no further gap found there.

### F3 (P3) Pre-registration is provable only by file mtimes
Git shows every fixture committed after its calls. mtimes plus ledger timestamps agree, but mtimes are editable. Process fix: the PM records the sha256 in a commit (or the task file) before any paid run. Sibling: all four probe fixtures and the set share this.

### F4 (P3) V03 end-to-end G1, G3 and G4 do not discriminate
Flag-only also drops 0 of 5 D verbs; the checked fold is a subset of the flag-only fold; the checker changed no fold. The pre-registered G4 comparison (V21 vs V22, 0.4) was replaced by "checked vs flag-only" and is `not_run`. Adoption rests on probe 4 alone (0 of 30 depictions answered `order`; rule-of-three upper bound about 10%). Section 10a says "passed G1-G4" without this caveat; add it. Root cause: baseline did not fold in this draw (planner nondeterminism: es-T2 and ja-M2 folded in the V01 arm, not in the V03 rerun).

### F5 (P3) `order_taken_as_expected` does not check `role == "order"` (`fold_risks_probe.py:145`)
Safe today (the parser zeroes `taken` for non-order roles and every `expected_taken` is non-empty), verified by scan of probe 4. Add the check so the scorer does not depend on parser behaviour. Siblings: `depiction_answered_order` and the e2e `verb_dropped_*` use roles explicitly (checked).

### F6 (P3) The L40S gate is by hand, not bound to a passing record
`depiction_answered_order <= 1` and `order_taken_as_expected >= 27` are read by eye in both arms; `vast_flow_profile render --fold-check` checks no probe record. A wrong reading renders `cross_check` unverified. Minimal fix: have the probe print `GATE PASS/FAIL` from the pre-registered thresholds and have `render --fold-check` take the results path and refuse on FAIL.

### F7 (P3) Probe 2 D23 is an exact copy of set-1 `ar-D3`
From an earlier set, not from probe 4; probe 4 is clean against probes 1-3 and the set. Note for any later reuse of probe 2 as independent evidence.

### F8 (P3) Pool arithmetic is a conservative overcount
The 246 includes the 43 calls of the first window, which Step-0 Q4 attributed to the 50-call A/B allowance and not to the pool. Pool accounting should say so.

### F9 (P3) Records hold full system and user prompt text and raw replies
Of our own pre-registered prompts, git-ignored, no secret. Broader than the T-PLANNER-OBS docstring ruling (spans only). State the exception in the record contract or store spans.

## Hygiene and cleanup
The cleanup list in the task file omits the worktree `.tmp/r3-fold-risks/` (about 94 KB: logs, `g4.py`, `derive_to_root.py`). Present git-ignored leftovers otherwise listed: root profiles `zz-fold-risks-haiku-probe-3`, `-probe-4`, `-e2e-v03`; approvals `fold-risks-qwen/haiku/e2e-v03.json`; ledgers and evidence; run records; the stray worktree `configs/evaluation/zz-fold-risks-qwen.local.yaml`. My own scratch (`.tmp/review-b/`) is removed.

## Coverage
| Dimension | Status |
|---|---|
| Correctness (scorer, enums, off-by-one, double count) | clean (recomputed) |
| Evidence binding / pre-registration | clean on content; F3 on provability |
| Paid-call admission | F1, F2 |
| Failure paths (route local, bad base profile) | clean |
| Security / secrets | clean |
| Lifecycle / cleanup | clean (no process left); cleanup list incomplete (above) |
| Tests | F2 |
| Docs | F4, F6 |
| Not run | live execution of section 10a; `test_evidence_hash_scopes`; configs sweep |
