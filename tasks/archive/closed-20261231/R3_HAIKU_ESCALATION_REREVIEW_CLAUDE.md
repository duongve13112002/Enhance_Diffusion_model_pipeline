> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-ESCALATION attempt 2 delta re-review (Claude Opus 5.5)

Delta `45d483fe..196a70ac` (decision 112 step 4); CPU only, no network, no `.secrets/`.

**Verdict: RETURN.** F2, F3 and the resume residual are fixed. F1 is fixed for every form round 1 named, but one sibling form in the rewritten precedence still lets the deadline wrapper shadow a model failure (F4, P2). Trust, budget and stored records are clean.

## Round-1 findings

| # | Status | Basis |
|---|---|---|
| F1 | partly fixed; see F4 | Probe A (no escalation and `allow_cloud=False`), local truncation, probe B and the queued deadline are tracked tests. The roles are explicit and disjoint. The AST guard covers every literal `code=` in `requirement_ledger.py`/`requirement_planner.py` (`:647`, `:655`, `:667-669`, `:938`, `:546`, `:881`); `planner_<issue>` is covered by the blocking-issue test. MR3 is killed (below) |
| F2 | fixed | `docs/generation-pipeline.md:100` and the task row use `planner_provider`, `attempt_sequence`, `untrusted_reason`, `untrusted_cause` = `LedgerAttribution.as_record` |
| F3 | fixed | `contracts/README.md:19` documents `escalation_failure_code` |
| Resume residual | fixed | `claude_call_ledger.py:524-548`. Replacement happens only for a row in `claude_escalation_resumed`. Exemption (`:498-522`) takes only `reserved`/`dispatch_started` rows. A settled or live un-exempted row keeps its id, so the reservation is refused and the attempt is never paid twice (tests `:81`, `:99`). Ids are `prefix:<sha256 hex>` (`claude_escalation.py:178-182`); the hex has no `.`, so `<id>.rN` cannot equal any generated id, and FALLBACK and REPAIR replacements derive from distinct bases. Concurrent resumes race on the unique reservation, and only one wins. A ledger error returns the original id, which is fresh-correct or refused (fail closed). Job cap and day count bind (`:113`, `:60-62`). Length: about 90 + 4 characters, within the 256 limit |

## New finding

| # | Sev | Where | Evidence | Observed vs expected | Impact | Minimal fix |
|---|---|---|---|---|---|---|
| F4 | P2 | `src/image_correction/planner_attribution.py:198-201` (steps 4-5); root `requirement_planner.py:538-548` (the timeout path rebuilds the structured base and drops the planner ledger); doc `docs/generation-pipeline.md:100` | `reproduced` on the real `RequirementPlannerService` (scratch probe). Local Qwen NORMAL returns `valid_payload(complete=False)`, the local REPAIR sleeps past `timeout_seconds=0.5`, with `allow_cloud=False` | Attempts `[local:normal:incomplete_coverage]`, diagnostics `[unstructured_prompt_requires_planner, planner_deadline_exceeded]` give `planner_deadline_exceeded` / `prompt_or_system`. Expected `local_incomplete_coverage` / `model` (tabled). The same sequence with a schema failure first gives `local_schema_failure` / `model` (synthetic check of both) | F1 bug class, sibling form: the cancelled in-flight attempt is never recorded, and step 4 considers only a non-ledger-bearing last attempt. So a model coverage failure, whose diagnostics the timeout path discarded, is labelled a system failure. This contradicts the doc ("never override an attempt outcome") and the PM-pending rule ("a deadline after a prior local attempt reports that attempt's reason"). It biases the objective-5 model-vs-prompt split toward exculpating the model; attempt 1 gave `unclassified` here. Same path, `reasoned`: escalation INCOMPLETE_COVERAGE, then the REPAIR in flight at the deadline, gives `prompt_or_system` instead of `escalation_incomplete_coverage`. The likely 8 GB case is a local incomplete reply with the Claude fallback in flight at the deadline. No trust effect | Step 4: also return `attempt_reason_code(last)` when `last.outcome is INCOMPLETE_COVERAGE` and no own diagnostic survived. Alternatively, keep the latest planner ledger as base in the timeout path, as `:877` does. Add probe C as a tracked service test. Fix the property's quiet model (`test_planner_attribution_precedence.py:403`): it assumes the planner diagnostics survive for a ledger-bearing last attempt, which the timeout path breaks. This also kills M4 |

No unchanged-code P0/P1 miss. The enhancer and verification resume ids remain an author `not_run`; a collision there is refused (fail closed, no double pay), so it is not P0/P1.

## Regression check of the changed lines

| Dimension | Result | Basis |
|---|---|---|
| Trust | clean | Attribution is still computed after trust. The replacement call goes through the same `_attempt` hold and trust path |
| Budget | clean | The replacement reserves through `reserve_escalation` (job cap of 3, day ceiling). The exempt original stays in the 24 h count |
| Stored records | clean | No key rename and no ledger schema change (existing tables only). `summarize_planner_attributions` counts stored `untrusted_cause` values and never recomputes them, so the new `planner_deadline_exceeded` table entry does not change old records |
| Docs | F4 | The `:100` precedence text is accurate except for the F4 case |

## Mutants (scratch copies under `.tmp/rerev/`, focused tests, `-n 2`, through the limiter)

| # | Mutant | Result |
|---|---|---|
| MR3 | `planner_attribution.py:189` scope check removed | killed: `test_property_an_unknown_code_is_unclassified_never_model` (1 failed, 29 passed) |
| M4 | `:200` deadline step only when no attempt ran (`and last is None`) | **survived**: precedence file 30 passed; `test_haiku_escalation`, `test_requirement_planner`, `test_generation_planner_identity`, `test_r3_e2e_generation_driver` 216 passed. The deadline-after-an-attempt branch is untested; this is the F4 branch |
| M5 | `claude_call_ledger.py:541` replacement keyed on in-flight state, not exemption | killed: `test_a_live_unexempted_attempt_is_never_duplicated`, `test_the_ledger_resolves_unused_exempt_and_settled_ids` |

## Checks run

- Import origin: the scratch `src`; user site disabled.
- Probe C (service and synthetic): output as quoted in F4.
- MR3, M4 and M5 as above.

`not_run`:
- The focused suite on unchanged bytes: author-run, decision 111.
- Ruff and mypy: no suspicion.
- The full suite: Ubuntu CI is canonical.
- The explore-profile Hypothesis run: the delta property tests are covered by the mutants.
- Live calls and GPU: not allowed.

Scratch `.tmp/rerev/` is deleted. The other `.tmp/` directories predate this review and were left alone.

## Attempt 3 delta check

Delta `196a70ac..edc635b7` only; CPU only, no network, no `.secrets/`.

**Verdict: ACCEPT.** F4 is fixed as a class. There is no regression and no new P0-P2.

| Question | Result | Basis |
|---|---|---|
| F4 as a class | fixed | `planner_attribution.py:204-209`. Every recorded last attempt names the reason: `attempt_reason_code` for any non-`SUCCEEDED` outcome, and `None` for `SUCCEEDED`. The deadline (`:210`) and the context (`:212-213`) are now reachable only with no attempt, which matches the invariant. Probe C (local incomplete coverage or schema failure, then the repair past the deadline) and the escalation sibling (Claude fallback incomplete, then the strict repair past the deadline) are tracked service tests (`test_planner_attribution_precedence.py:221-296`). The 27-case sweep (9 outcomes x 3 scopes beside every wrapper, context and deadline code) matches the task's sweep table. The property model is corrected: `ledger_codes` now samples both the surviving and the dropped planner diagnostics, and asserts that the deadline is never the reason when an attempt exists. `<scope>_incomplete_coverage` is tabled `model` for all three scopes, and any other untabled outcome code falls to `unclassified`, never `model` |
| M4 killed | yes (successor) | The literal round-2 M4 (`and last is None` on the deadline step) is now **equivalent**: step 4 returns whenever `last` is not `None`, so it cannot be killed. Its semantic successor, step 4 reverted to the attempt-2 form `if last is not None and failed_last` (the F4 regression), is **killed**: probe C local and escalation, sweep `incomplete_coverage-*` and `succeeded-*`, both properties (12+ failed) |
| New mutant M10 | killed | A `SUCCEEDED` last attempt falls through to the deadline (`last.outcome is not SUCCEEDED` guard). Killed: escalation `succeeded-None-unclassified`, sweep `succeeded-{local,claude,escalation}`, `test_context_is_not_a_reason_once_...`, wrapper property (6 failed, 55 passed). This confirms "never the deadline" for the open item |
| Regressions | none | `requirement_planner.py` is unchanged, so trust (decided before attribution), budget and the resume ids are untouched. No record key or schema change, and the summary counts stored causes. Dropping `if last is None` from the context step is equivalent, because only `last is None` reaches it. Off the timeout path, a non-`COMPLETE` planner ledger always carries its own diagnostics (`requirement_ledger.py:1093`, `:937`), so step 2 still wins there and the wider step 4 changes only the dropped-ledger (timeout) cases |
| Open item: succeeded-but-untrusted, then cut | acceptable residual (P3), fail-closed | The result is `None` / `unclassified`: never `model`, never `prompt_or_system`, and visible in `untrusted_by_cause`. The ledger stays `NEEDS_REVIEW` / untrusted (trust is unaffected). Attempt 2 reported the deadline (`prompt_or_system`) here, so this is strictly more honest. Recovering the true reason needs the timeout path to keep the latest planner ledger (`requirement_planner.py:538-548` vs `:877`), which changes stored diagnostics of timed-out jobs: a PM/user decision, not a defect |

Nonblocking (P3): `docs/generation-pipeline.md:100` states the invariant twice ("the cause only when no attempt recorded an outcome", then the same sentence again). Condense it at integration (token economy).

Checks run: import origin asserted in both scratch copies (`.tmp/rerev3/<mutant>/src`). Mutant runs used `tests/unit/test_planner_attribution_precedence.py`, `-n 2`, through the limiter: M4 successor killed; M10 6 failed / 55 passed. `not_run`: the focused suite on unchanged bytes (author-run, decision 111); Ruff and mypy (no suspicion); the full suite (CI is canonical); explore-profile Hypothesis; live calls and GPU. Scratch `.tmp/rerev3/` is deleted.
