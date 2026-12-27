DONE

# N1FIX-1227 · R-261

**0 live images run or passed.** The shared roster check now refuses an automatic plan row with `edit_reference_plan_mismatch` when its asset ID exists in the frozen bundle with a different original digest. Single-pass allocation, pass planning, and pass-scoped allocation all exercise the refusal. [Roster implementation](src/image_correction/auto_references.py#L263)

| Roster case | Disposition |
|---|---|
| Known asset ID, different original | Refuse before projection can hide the row. The check covers all frozen bundle entries and uses the reviewed original digest. |
| Automatic plan ID absent from the bundle | Keep it optional. It contributes no attachment or roster-local drop code. A valid user reference stays in the ready request. |
| Bundle candidate absent from the plan | Keep the planned exclusion. The admitted plan controls membership and upstream transport records size and envelope drops. |
| User versus automatic kind | Keep separate inputs. Projection checks automatic rows and dispatch validates the kind and required user prefix. |
| Duplicate identity | The plan validator refuses duplicate IDs. Identical bundle uses share one attachment, and binding conflicts are recorded. |
| Canvas, catalogue, or pass exclusions | Keep evidence-only canvas handling, catalogue admission, and pass scope refusal when eligible entries are lost. |

**Checks.** 1,381 CPU tests passed across disjoint runs, including 65 roster cases, 648 profile and evidence checks, and all 668 importer tests. The combined importer attempt hit 15 minutes and passed in smaller groups. Ruff check, Ruff format, and scoped mypy passed. Ruff format reported `2 files already formatted` and `1 file already formatted` on the fixture-only replay. The six-test scratch baseline passed. All three mutants were killed by removing the refusal, admitting user rows, or comparing the sent digest. [Commands, research evidence, and audit](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/n1fix1227/.tmp/n1fix1227/TASK.md)

**Configuration audit.** No operational setting is affected. The audit records the original identity as artifact-bound, the refusal guard as safety-bound, kind and reason as protocol-bound, and fixture inputs as test-only. The property exercises a budget that fits the complete fixture.

**Evidence and limits.** FLUX, served Images Edit, generation-keyword, Gemini reference smoke, and Qwen HTTP qualification hash this source. Refresh FLUX qualification before citing live evidence. If the typed exception reaches the coordinator, the existing generic handler can record `candidate_outcome_ambiguous`. Live inference, GPU, provider calls, CI, Git-backed profile sweeps, and requalification were `not_run`. An initial `git status --short --branch` ran before the brief's Git restriction was read. Owned commands exited and scratch cleanup reclaimed 326,391,575 bytes.

- **Current status** REVIEWING. Worker changes and CPU checks are complete.
- **What was already done** Restored the original-digest refusal and verified Fix A positives, the ready-roster property, and three mutations.
- **What the next agent must do** Delta-review the two changed files, integrate the fix, and refresh the bound FLUX evidence.
- **What must not be repeated** The timed-out combined importer command and the completed same-byte checks.

## Worker completion

- [x] Changes: Restored the roster refusal and closed the QA finding by recording `edit_reference_plan_mismatch` in both coordinator review modes.
- [x] Checks: 1,381 roster-round CPU checks and 289 QA-round CPU checks passed. All targeted mutants were killed, and Ruff and mypy passed in both rounds.
- [x] Cleanup: Owned commands exited, the approved scratch helper removed both rounds' scratch, and the stray root `REVIEW.md` was removed.
- [x] Remaining: Lead delta review, integration, and FLUX requalification. See [.tmp/n1fix1227/RESULT2.md](.tmp/n1fix1227/RESULT2.md).
