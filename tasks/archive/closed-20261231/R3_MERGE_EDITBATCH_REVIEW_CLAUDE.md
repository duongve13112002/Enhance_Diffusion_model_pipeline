> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MERGE-EDITBATCH delta review (decision 112)

Reviewer: `opus-merge-editbatch-rev` (Claude Opus 5.5, effort high), fresh. Scope: `git diff 2b0ab5e1 HEAD` (`2f3a2114`), handoff `tasks/R3_MERGE_EDITBATCH_TASK.md`, decision 306 addendum.

**Verdict: ACCEPT.** No blocking P0-P2 finding in the delta. One P2 is pre-existing (unchanged `count_removal_names`, the same at base) and goes to the PM as a separate task. One P3 is a test gap.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Part 1: fixture-only fix | clean | `count_reading()` binds `("apples",)` (I3). The claim grammar, `candidate_coordinator._count_attested` and the plan-id bindings are not in the diff. Every relative gate added in `count_observation` reduces to the base check when `merged_change is None` (`effective_change` returns `change`), so no gate was loosened. |
| SOURCE M equals the stored SAM M | clean | `stored_removal_source` checks `binding.lead or requirement_id`. A single binding has `lead=None`, so the base behaviour is kept. A merged binding needs the stored selection to name the lead and `selection_count == Σk`. Doubts `selection_not_the_lead`, `selection_one_member_k` and `source_not_stored_m` cover this. |
| New T2 and relative-COUNT chain tests | clean | `test_a_whole_verified_chain_attests_its_t2_removal[plain,re_edited]`, 6 `T2_CHAIN_DOUBTS`, `test_a_chain_relative_count_stays_unverifiable`. |
| 301b price-row rule | clean | `claude_settings.py` is not in the diff. `with_price_row` uses `setdefault` in test-only fixtures. |
| Local-route fixtures | clean (probe) | The base `_two_local_routes()` validates. The unmatched `raises` at `test_r1_local_routes.py:101` fires "loopback project editor service cannot use a remote credential", which is the intended credential refusal. The other refusals are matched by message. |
| 306a, every member attests | clean (reasoned) | `_count_attested` (`candidate_coordinator.py:1524-1596`) requires every named id bound and `matched == required`. A member without an attesting reading keeps G17. |
| 306a, wrong M and double count | clean | Σk is read from the member texts in both `_bindings` and `_requested_k` (`sum != k` gives unbound / `count_mismatch`). Duplicate ids are refused by the validator, and `len(set(ids)) == len(removed)`. Positive or unread members are unbound. |
| 306a overflow and mixed groups | clean | `Σk >= M` gives `count_removal_not_surplus`. A T1 with a T2 in one cluster gives REVIEW `count_removal_same_entity`. COUNT or NEGATIVE members are refused by `_validate_count_regions`. |
| 306a Unicode and spelling | see F1 and F2 | NFKC and casefold variants merge (tested). A singular and plural pair splits; see F1. |
| 306b mint and assembly | clean | Both `check_removals_disjoint` calls and the function are removed, with no stale references in `src/`. |
| 306b lost kept instance fails closed | clean | Pass check: `count_check_status` is unverifiable for observed ≠ M−Σk (`test_a_member_reading_short_of_the_merged_total_fails_closed`). Whole check: `kept_instance_lost` in both `T2_CHAIN_DOUBTS` and `MERGED_DOUBTS`. Keep rows are pre-existing. |
| Intra-removal check kept | consistent | The addendum targets cross-removal overlap (`check_removals_disjoint`). The within-set check in `bind_selection` predates 303b (R3-COUNT-REMOVE). It refuses a mask that edits a kept instance of the same removal by construction. That is the conservative reading; the user should confirm it. |
| Security, secrets, lifecycle, configuration | clean | No new setting. `count_merged_change` is protocol-bound `-999..-2`, validated, and needs `count_source` on a non-COUNT row. |
| Docs | clean | N087, the note index, `AUDIT_PLAN.md` and `verification.md` match the code. |

## Findings

**F1 (P2, pre-existing, nonblocking for this delta; separate task)**

- **Location:** `audit_plan.py:117` (`count_removal_names`), used by `observation_audit._removal_clusters` and `_mergeable`.
- **Defect:** the target identity is folded with NFKC and casefold only. The change grammar, however, reads singular and plural as one noun: `application_change("Remove one cup", ("cups",)) == -1`.
- **Input:** "Remove one cup" with VLM target `cup`, plus "Remove one of the cups" with target `cups`.
- **Observed (reproduced):** two independent count regions (`cup` k=1, `cups` k=1), each with its own unmerged binding of k=1. With both targets `cups`, the same request merges to one region of k=2.
- **Wrong result:** after 306b, nothing stops both selections from choosing the same physical cup. With 3 cups the editor removes 1, both rows attest 3−1=2, and the job passes. Under 306a semantics, 1 cup should remain.
- **Pre-existing:** the same at base (`test_two_removals_of_one_shared_instance_edit_it` was READY), so this is not introduced by the delta. The PM specified "match by the existing `count_removal_names`".
- **Fix:** cluster count removals whose texts the grammar reads against each other's SAM text, so they merge or refuse. Alternatively, refuse two count removals whose selected unions share an instance.

**F2 (P3, test gap)**

- **Location:** `observation_audit.py:916` (`len(texts) == 1`).
- **Mutant:** `len(texts) >= 1` survived (`test_count_removal_merge`, `test_count_removal`, `test_count_removal_pairs`, `test_observation_audit`: 134 passed).
- **Impact:** no false pass. A cluster of different targets would then refuse later, at the task (untyped). But no test asserts that a cluster meeting through another name with different spellings is refused by name at assembly.
- **Fix:** add that test.

**Note (P3, already in the handoff):** the PM's own example "remove one more cup" reads as no change, so it refuses `count_removal_count_untyped` with or without a merge. This is an under-delivery, not a false pass.

## Checks run (reviewer only)

The environment was the project `.venv` with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted: worktree `src/image_correction/__init__.py`. Every pytest run went through `test_slot.py` with `-n 2`.

- `--hypothesis-profile=explore` over `test_count_removal_merge.py`, `test_count_removal.py` and `test_count_removal_pairs.py`: 117 passed. Every property ran under explore.
- Mutants, on a scratch copy (`src`, `tests`, `configs`, `contracts`, `prompts`), focused tests only:

| Mutant | Focused tests | Result |
|---|---|---|
| M1: drop `k < observed` in the merged `_requested_k` | `test_count_removal_merge.py` | killed (2 failed) |
| M2: drop `sum(removed) != k` in the merged `_requested_k` | `test_count_removal_merge.py` | killed (1 failed) |
| M3: `_mergeable` `len(texts) == 1` → `>= 1` | four modules | **survived** (F2) |

- Probes: `application_change` on singular, plural, "one more" and other-noun texts; the singular/plural assembly and bindings (F1); the `_two_local_routes` baseline and the line-101 refusal message.
- `not_run`:
  - author lint, mypy and the 28-module suite (decision 111: same bytes, no suspicion);
  - the full suite (worktree rule);
  - GPU and live VLM/SAM/editor (out of scope);
  - an end-to-end F1 coordinator pass (reasoned from the bindings plus the base shared-instance READY test).
- Scratch `.tmp/rev/` was deleted.
