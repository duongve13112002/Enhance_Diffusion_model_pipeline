> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EDIT-BATCHING attempt 1 review (Claude Opus 5.5, effort high, single pass)

Scope: `git diff 115ffb0e HEAD` (c3249f66). Inputs: task file, Gemini pre-mortem, PM_ADDENDUM_302B, R-252, R-248, decisions 278, 298d, 301d, 302 (302 read from the main checkout index; the worktree index has no row 302). CPU only; no GPU, no paid calls; `.secrets/` not touched.

**Verdict: RETURN** (one P2, evidence-binding test coverage). Everything else is P3 or a PM/user question.

## Findings

### F1 (P2, test-coverage / evidence binding, reproduced): the coordinator's chained-composite branch is untested

- Where: `src/image_correction/candidate_coordinator.py:2513-2535` (`_chain_support_pixels`), `:2540-2565` (`_stored_chain_origin`), the chained branches of `_has_bound_raw_candidate`, `_has_automatic_composite_evidence`, `_has_durable_composite_integrity` and `verify_stored_composite`; and the `"whole"` source validator in `src/image_correction/correction_pipeline.py:468`.
- Probe: three reviewer mutants on a scratch copy, focused tests `test_edit_batching_execution`, `test_candidate_coordinator`, `test_automatic_coordinator`, `test_native_only_routes`, `test_composite_transforms` (`-n 2`, via test_slot). Baseline: 383 passed.
  - X1: drop `or composite.provenance.outside_mismatch_pixels != 0` (`:2524`). The result is SURVIVED (383 passed).
  - X2: `if source is None or source != previous:` → `if source is None:` (`:2560`). The result is SURVIVED.
  - X3: `if self.chained_support == "whole" and (` → `if False and (` (`correction_pipeline.py:468`). The result is SURVIVED.
  - `grep chained_support tests/` matches only `test_edit_batching_execution.py`. No test calls any coordinator chained function.
- Observed vs expected:
  - Expected: decision 130 / section 7 require attempt-1 tracked tests for high-risk evidence binding.
  - Observed: the code that decides whether a chained composite (H200 SDXL composite route) is automatically accepted and durably bound has no positive or negative test.
  - Under X2, a stored chain whose pass-k source is not pass k-1's final is accepted as durably bound. That is a wrong-authorization result that ships undetected.
- Positive path (reasoned + probe): a valid composite chain from the `execute()` fixture behaves correctly. `_has_bound_raw_candidate` is True; `_chain_support_pixels` gives 18, equal to the whole technical support pixels; the visual source is S0; `_stored_chain_origin(_result_summary(...))` gives S0. So the current code has no defect, only no regression net.
- Impact: future edits to the only binding of chained composite evidence (live once H200 runs chains) can widen acceptance without failing a test.
- Minimal fix: add tracked tests in `test_edit_batching_execution.py` or the coordinator tests:
  - one positive test: a composite chain is accepted;
  - one negative test per mutant:
    - pass composite `outside_mismatch_pixels=1` → no automatic evidence;
    - stored pass k source ≠ previous final → not durably bound;
    - `"whole"` technical report with a non-S0 source → `ValidationError`.
  - Each must kill X1/X2/X3.

### F2 (P3, docs/decision text, reproduced): "removals run before additions" holds per coupled group, not per pass

- Where: `edit_batching.py` (rank sort, then first-fit into bins); PM decision 3 text and pre-mortem map rows 3.4/6.1 in the task file.
- Probe: brute-force oracle `.tmp/rev/probe_partition.py`, seed 7, 4000 random cases.
  - The partition is optimal in all 4000 cases (fewest passes, then lowest max load, then highest min load), keeps groups whole and covers every edit. There are 0 mismatches.
  - The pass-order claim fails in 69 of 4000 cases. Example: passes `[(GLOBAL, ADD), (REMOVE, other), (ADD)]` — an ADD runs in pass 1 before a REMOVE in pass 2.
- Impact: safety-neutral, because every pass is verified on its own support and the whole chain against S0. The quality intent of 6.1, and the decision text, are inaccurate.
- Fix: either state "groups are ordered by rank; balancing may place a later-rank group in an earlier pass", or sort each bin's ranks and order bins by their minimum rank (the digest version changes).

### F3 (P3 + PM/user question, reasoned): PM decision 4 makes every chained count plan end G17

- Where: `candidate_coordinator.py:1465-1466` (`_count_attested` returns False for `result.multipass` / `multipass_final_verifications`) → G17 (`automatic_review.py:136`, "final count not attested").
- Input: a T1 counted removal plan with N > M (or `sequential` with more than 1 group). The pass and whole typed counts match.
- Observed: `completed_unverified`. Expected under the 302b/298d intent: a count that the pass and the whole check both verify could reach F4.
- Analysis:
  - The result fails closed, and 302b's literal acceptance is met: the count is checked in its pass and in the whole check.
  - It is still a narrowing: batching makes every N > M count plan unattestable.
  - With the default M = 5, it bites only on plans with more than 5 edits, or in `sequential` mode.
  - Admitting a whole-verified chain to F4 is an authorization change. It needs user approval and its own task (the top-level `visual_report` of a chain is already the whole visual on the final, so it is feasible).
- Not blocking.

### F4 (P3, config naming, reasoned): `max_passes` is a deadline-derived value named as a pass limit

- Values: dev 2 passes (1400 s candidate deadline: support + 2·2·270 + cleanup fits); H200 3 passes (600 + 2·3·195 + 30 = 1800, an exact fit). The refusal `edit_batch_pass_limit_exceeded` (`edit_batching.py:201, 204, 217`) is named, so R-248/decision 278 (no silent product cap) is satisfied.
- Risk: an operator can set `max_passes` below what the deadline allows. That is a quantity knob, not a feasibility limit.
- Fix: either derive the effective limit from the deadline and validate `max_passes` as an upper safety bound, or document in the config reference and `docs/editors.md` that `max_passes` is the deadline-feasibility bound. Record the choice in implementation-notes.

### F5 (P3, deadline calibration, reasoned): in-pass rounds are mostly unreachable on dev

- Where: `reference_pass_execution.py:262-265` (`remaining_windows = 2*(len(passes)-index+1) + len(results)`).
- On the dev profile (2 × 270 s), a round inside pass 1 needs about 5 windows (≈ 1350 s) against the remaining budget, so it ends TIMED_OUT `multipass_deadline_budget_unavailable`. This fails closed.
- This compounds the open decision 6 risk: 270 s is below the 480 s FLUX transport bound.
- To do: calibrate on the GPU round; nothing to do in code now.

### F6 (P3, test settings, reproduced): the `explore` profile does not raise the example counts of the new properties

- `@settings(max_examples=150/60/24)` (`test_edit_batching.py:398, 459`, `test_edit_batching_execution.py:417`) overrides the profile's 2000. Under `explore`, only derandomization changes.
- This is a repo-wide convention (about 40 files), so it is noted, not charged to this task.

## Hypothesis

`pytest tests/unit/test_edit_batching.py tests/unit/test_edit_batching_execution.py --hypothesis-profile=explore -n 2`: 54 passed (8.9 s); no property failure. The reviewer oracle above was the stronger probe for the partition.

## PM decisions 1-10

| # | Topic | Verdict |
|---|---|---|
| 1 | Coupling = entity, region family, `depends_on`; references never couple | Fail-closed. Overlapping regions verify per pass (a later pass that changes an earlier object fails its check, which the kept-requirement test covers) |
| 2 | Balanced minimal partition, digest-bound | Correct (oracle, 0/4000 mismatches); 6→3+3, 11→4+4+3 |
| 3 | Rank order GLOBAL, REMOVE, other, ADD | Group order correct; the per-pass claim is inaccurate (F2) |
| 4 | Chained count results end G17 | Fail-closed, but a narrowing of 302b/298d intent for N > M (F3; user question) |
| 5 | Route fallback reruns the whole chain from S0 | Fail-closed; no mid-chain fallback exists |
| 6 | `max_passes` 2 dev / 3 H200 | Named refusal; effectively deadline-derived; naming/derivation is P3 (F4); 270 s vs 480 s risk stays open (F5) |
| 7 | A chained "pass" result is never bound or reviewable | Fail-closed (`_has_bound_raw_candidate` keeps it unbound) |
| 8 | Editor-placed plans needing a chain refuse | Fail-closed, named (`editor_placed_batching_unsupported`, m5 killed) |
| 9 | One counted removal per plan (two → REVIEW) | Fail-closed; it narrows 302b only for a two-count plan, which 302b did not ask for |
| 10 | Absent block = legacy behaviour, no hidden default | Correct; per-route keys must equal the verified routes; no source default for M |

## 302b counted removal

- **Mixed in one pass:** yes. `test_a_counted_removal_shares_a_pass_with_an_overlapping_edit` covers it; the native mask is the removed union plus the other support.
- **Overlapping regions:** allowed, with no overlap guard (as 302b asks). The removal's count and the must-keep requirements are pending or SATISFIED in every pass, so another edit that changes a kept instance stops the chain (`edit_round_scope_unsupported`). That stop is not a widening.
- **Removal re-edited alone:** the round narrows to the failed group (`narrow_pass`, test covered).
- **Keep and count verification:** typed F1 `observe_count` in the pass and in the whole check.
- **T2:** stays `completed_unverified` (302c).
- **G17:** see F3.

## Mutants

- **m6 (implementer survivor):** equivalent, as stated. In own-support mode the runner passes `()` prior masks, so the pipeline guard alone is redundant; m6b (both sites) is killed.
- **Reviewer mutants X1, X2, X3:** all survived (F1).

## Coverage

| Dimension | Result |
|---|---|
| Correctness (partition, coupling, own support vs C(k-1), whole S0 check over the union of every pass and round mask) | Clean (oracle + reading) |
| Edge and failure paths (missing mask, deadline, cancellation, oversized group, reference cap, search bound) | Clean; named refusals |
| Authorization / permission widening | Clean: scope is narrowed per pass; requirements another pass violated stop the chain; `narrow_pass` stays inside its pass; no approval is reused beyond the reviewed plan |
| Evidence binding and hash scopes | Code clean (probe); tests missing (F1); `edit_batching.py` is in all 4 scope lists; digest in every pass report |
| Configuration audit | Clean: complete rows, override and refusal tests, literals classified. One stale sentence about keys (`route_chain` vs verified routes) is already flagged for the final write-up |
| Lifecycle / deadlines | Fail-closed; calibration open (F5) |
| Tests | P2 gap F1; the rest are strong (11 implementer mutants, 10 killed + 1 equivalent) |
| Docs | Deferred to acceptance per decision 113. The stale list and the docs-to-update list are complete; F2 and F4 add text to them. The worktree's DECISIONS_INDEX lacks row 302 (the PM syncs it) |
| Security / secrets | Clean; no secrets, model files or paths outside the root in the diff |

## not_run

- GPU, live editor, VLM and Gemini runs: CPU-only review.
- Full suite and CI: the PM's push CI is canonical.
- Implementer lint and focused runs: not repeated on unchanged bytes (decision 111).
- Full T1 count inside a batched `execute()` chain: no fixture (as the implementer also records).

Probes and the scratch copy lived under `.tmp/rev/` and were deleted before the handoff.
