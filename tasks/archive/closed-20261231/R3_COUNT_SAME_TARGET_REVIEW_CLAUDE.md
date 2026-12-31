> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-SAME-TARGET attempt 1 review (Claude)

Reviewer: `opus-same-target-rev` (Claude Opus 5.5, effort high), fresh. Diff `8b52790d..d793b6a3`. Single pass (decision 112).

## Verdict: ACCEPT

No P0-P2 finding. Four P3 notes (nonblocking).

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| F1 class: number forms | closed | Probe `application_change`/`reads_target` (deleted): cup/cups, people/person, children, oxen, leaves, buses, boxes, fishes, NFKC `ｃｕｐ`, case, trailing space all read, so they merge (306a) or refuse `count_removal_same_entity`. There were no false joins: cup holder, coffee cup, teacup, cupcake, pineapple/apple, red cup, "pair of glasses" all return `None`. |
| F1 class: synonyms, other languages, invisible characters | closed by the selected-instance check | Unfolded pairs become two removals. `check_removals_distinct` runs pairwise over every region of the whole plan, at the mint (`correction_review_operator.py:1725`, after all selections and before minting) and at assembly (`support_assembly.py:1105`). Reasoned: if the selections are disjoint, the editor removes both objects, so each row's M - k fails. If they share an instance, the check refuses. |
| Three or more removals | closed | The property test runs with up to 3 groups, in every permutation. The transitive cluster test and F2 refuse a cluster with a synonym. |
| Different passes of an edit-batching chain | closed | The mint checks every `counted` region of the plan. `_resolve_regions` uses the whole `reviewed_plan.plan` on the source on every pass (`support_assembly.py:880`, `:899`), not the pass scope. |
| Resume | safe | `resumed` skips the check only when every grant digest matches. The digest includes `runtime_config_sha256`, which changes with the new key, so there is no stale grant from before this change. |
| 306b / 307 | confirmed | `bind_selection` no longer refuses kept overlap, and no stale `kept_instance_overlap` reference remains in src, contracts, docs or configs. The check covers only SELECTED instances. Mutant R1 (mint passes the whole pool) is killed by `test_the_mint_binds_a_removal_of_an_instance_the_other_keeps`. On the assembly side, `test_assembly_allows_a_selection_of_another_removals_kept_instance` covers it. A lost kept instance fails because M - k - 1 ≠ M - k (`count_check_status` tests; see P3-2). |
| Threshold edges | acceptable | Touching: below the threshold, so not one instance (tested, 8/32). Nested: refuses, which is fail-closed (it may over-refuse a spoon in a cup; this is calibration debt). Occluded or fragmented (8.4): the `parse_selection` rule `visible_count == len(candidate_ids)` (`count_removal.py:670`) refuses a pool where SAM split one object, unless the VLM also miscounts. That case is residual and reasoned. |
| Setting `same_instance_min_overlap` | pass | `StrictFloat`, gt 0, le 1, no inf/NaN, no source default. This matches `max_envelope_fraction`. All profiles that have `support_preview` declare 0.5 (`grep -L` is empty). Config diff: 12 files, +36/-0, each the key plus a 2-line comment. There is an override test and refusal tests (0, 1.5, .nan, true, '0.5', missing). The use-site check (`count_removal_overlap_unconfigured`) is defence in depth. |
| Golden repin | justified | Only the 9 digests and a docstring changed. The only cause is the new required key. |
| P3 items | done | F2 (killed M1). EB N1 (`lone_pass_result` forgery). MASKFREE N1 (docstring). MASKFREE N2: the only `execute` raise is at `openai_images_correction_route.py:474`, before any provider call; the `edit()` raise at `:526` is swallowed by the pipeline. The allowlist gate is tested. The partitive comment is accurate. |
| `not_run` claims | hold | COUNT-REMOVE N1: the mint harness has one eligible route (`test_automatic_mint.py:173`). `_two_local_routes` in `test_r1_local_routes.py` is config-only. The test is reachable only with a new two-route mint harness: not impossible, but a separate task. EB N2: same conclusion as `R3_EDIT_BATCHING_REREVIEW_CLAUDE.md` N2 (no native two-removal mint fixture). |
| Configuration audit, literals | pass | Rows complete. `histogram()[255]` is protocol-bound (`validate_mask_png` enforces binary 0/255). |
| Security, secrets, lifecycle | clean | No I/O, process, or credential change. |

## P3 notes (nonblocking)

- **P3-1 (docs, PM):** decision 307 is cited in the N087 index, the task file and code comments, but it is not in `tasks/DECISIONS_INDEX.md`, which ends at 306. The PM should add it at integration.
- **P3-2 (tests):** the "lost kept instance fails" assertions (`test_count_removal.py:749`, `test_count_removal_support.py:600`) call `observe_count`/`count_check_status` directly, not through a pass or whole verification run. The path is reasoned to hold: the pass defers COUNT rows to the whole check, and the whole check verifies from S0.
- **P3-3 (tests):** the mint check has no three-removal test. The code has no branch that depends on N (`len(counted) > 1`, pairwise loop), and the property test and assembly cover N = 3.
- **P3-4 (calibration):** 0.5 is provisional. Nested legitimate pairs over-refuse (fail-closed). This is already listed as PM decision pending 2.

## Checks run

- pytest `-n 2 --hypothesis-profile=explore` (through the limiter): `test_count_removal_same_target`, `_support`, `_pairs`, `test_count_removal`, `test_edit_batching_counts`, `test_count_removal_merge`: **251 passed** in 44.81s. Import origin is the worktree `src` (asserted in the probe).
- Reviewer mutants (scratch copy, focused tests, `-x`):

| # | Mutant | Result |
|---|---|---|
| R1 | mint `_check_selections_distinct` passes the whole SAM pool instead of the chosen ids | killed (`test_the_mint_binds_a_removal_of_an_instance_the_other_keeps`) |
| R2 | mint guard `len(counted) > 1` → `> 2` | killed (`test_the_mint_refuses_two_selections_of_one_instance`) |
| R3 | assembly guard `len(count_sets) > 1` → `> 2` | killed (`test_assembly_reads_the_configured_threshold[0.5-False]`) |

- Probes: grammar readings (32 pairs, listed above). Exception order in the coordinator. Pipeline swallowing of `edit()` errors.
- `not_run`: Ruff, mypy, flake8 (no suspicion; the author ran them, per decision 111). Golden test rerun (superseded by the author's run on the same bytes). Full suite (worktree rule). Live SAM/VLM.
- Scratch `.tmp/rev/` deleted.
