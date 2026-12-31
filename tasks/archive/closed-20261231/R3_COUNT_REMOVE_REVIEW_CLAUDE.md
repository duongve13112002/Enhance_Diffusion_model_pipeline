> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-REMOVE attempt 1 review (Claude, `opus-countremove-rev`)

Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), effort high, role `opus-qa-high`; first of two high-risk reviewers (decision 112 single pass). Diff `65e41963..3ff95171`. Base stale-double failures fixed in `9add9ce4` are not findings.

**Verdict: RETURN** (F1, F2 are P2 with a concrete wrong result).

## Findings

| ID | Sev | Location | Input / path | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P2 (blocking) | `src/image_correction/count_removal.py:71-78`, `removal_task` l.300-304 | Ledger [count "two cups" (T1, N=2, observed 3), entity "cups", count "one red cup"] or [..., entity "red cup"] | `keep` is `[]`; expected the "red cup" ENTITY and the other COUNT item listed as must-keep (design item 2: never remove an instance another mandatory requirement needs) | VLM may pick the only red cup; edit removes it, final verify fails the job (`not_completed`) after a needless destructive edit. Not a false pass. | Keep every ENTITY item except the counted requirement's own bound entity, and every other COUNT item; add tracked tests for both ledgers | reproduced (probe 1, 2) |
| F2 | P2 (blocking) | T2 path: `count_removal.py:260-269`; `observation_verify.py:148-151` (`asks_count` only for `RequirementKind.COUNT`); `candidate_coordinator.py:1378` (`_requires_final_count` kind-based); `docs/note/N087-count-surplus-deficit-support.md:70` | T2 item kind ATTRIBUTE "Remove one of the cups", M=3, k=1; editor re-inpaints a cup inside the union mask; VLM yes/no verdict says "yes" | Job passes with 3 cups; expected an application-compared F1 count of M-k=2 before `satisfied` (design item 5). N087 l.70 claims F1 re-verify for both triggers. | False pass on a destructive automatic edit; violates "unverifiable results never pass" (CLAUDE.md §10) | Either verify T2 with a typed F1 count against M-k (treat as counted for `_requires_final_count`), or hold T2 at `completed_unverified`, or restrict F2 to T1 until then; correct N087 l.70; add a test where the T2 candidate still shows M | reasoned full path + probe 3 (`asks_count` False for the T2 kind) |
| F3 | P2 scope (nonblocking) | `count_removal.py:184-201` (`_removal_phrase`) | Non-English removal request ("Bỏ một cái cốc") | Fails closed at G29 (no T2); decision 299d targets many languages | Narrower scope than 299d; no wrong result | Log "PM decision pending user review"; follow-up via the R3-COUNT-READING multilingual readers | reasoned |
| F4 | P3 | `correction_review_operator.py` `register_automatic_plan` (evidence/route reuse ~l.1740-1745) | Resume after all routes minted | SAM preview and VLM selection rerun before deterministic route reuse; a refusal on resume blocks reuse | Wasted calls; resume robustness | Short-circuit when every route record for the evidence_id exists | reasoned |
| F5 | P3 | `audit_service.py` `select_count_removal` | Any F2 job | Selection call not debited from a job VLM budget; only repairs capped by `max_extra_vlm_calls` (task file wording implies the whole call) | Budget accounting gap | Debit or document | reasoned |
| F6 | P3 | `correction_production.py` `_count_selector` closure | Selector raises a non-`AuditExecutionError` (e.g. `OSError` loading SOURCE) | Propagates unmapped instead of `selection_failed` | Unclear failure reason | Map expected I/O errors | reasoned |
| F7 | P3 | `support_assembly.py:848` | Assembly | `selection_evidence_sha256` copied, not checked against a stored artifact | Weaker audit binding (selection itself is re-derived and bound, so no widening) | Resolve and hash-check the artifact | reasoned |

No separate plan permission flag: judged safe (model-facing schema drops `count`; automatic mint needs F2 enabled + selector + app-derived T1/T2 trigger; human review refuses COUNT; `reviewed_authorizations` requires `AUTOMATIC_REVIEWER_ID`; assembly requires `count_selection` iff COUNT). Different k-subsets per route on resume: each route has its own bound approval, not a widening.

## Coverage

| Dimension | Result |
|---|---|
| k-set enforcement (exactly k, proper subset, sorted/unique, subset of SAM set) | clean; mutants R2, R3 killed |
| Support binding re-derived at assembly (request/mask/union digests, SAM response digest, full candidate set, filter to chosen) | clean; mutant R1 killed |
| Native mask only, dilation forbidden for COUNT | clean |
| Approval reuse after change / fallback re-pick | clean (request_sha256 over payload + labels/ids/masks; mismatch refuses) |
| Negated / non-exact / lenient / relative triggers | clean (refused) |
| Protected / other-requirement instances | **F1** |
| Combination with placement / rounds / resume | clean for authorization (G29 kept for placement jobs; >1 counted removal or counted + placement goes to review); F4 robustness |
| False pass (`satisfied` without F1 re-verify) | **F2** (T2); T1 clean |
| Scope (299d languages) | **F3** |
| Plan schema 0.7, `exclude_if` pre-0.7 bytes, model schema | clean |
| Prompts / wire `OBSERVATION_AUDIT_EDIT_V02` | clean |
| Config validation + override, audit rows | clean |
| Security / secrets / paths | clean (per-call namespace inside root; raw responses digest-checked) |
| Lifecycle / cleanup | clean (no new processes) |
| Docs | N087 l.70 overclaim (part of F2) |
| Hypothesis properties | pass under explore; support property self-capped at `max_examples=40` |

## Commands and evidence

All via `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest ...`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `-n 2`.

- Hypothesis: `tests/unit/test_count_removal.py tests/unit/test_count_removal_support.py -k property --hypothesis-profile=explore` -> 4 passed (11.94 s).
- Probes (`.tmp/rev/probe/test_rev_probe.py`, deleted): 3 passed -> F1 ledgers give `keep == []`; T2 kind ATTRIBUTE and `asks_count` False.
- Mutants on scratch copy (`.tmp/rev/mut`, deleted), focused `test_count_removal.py test_count_removal_support.py test_audit_plan_count.py -x`; baseline M0 133 passed:
  - R1 drop COUNT candidate filter (`support_assembly.py:1030`) -> killed
  - R2 `observation.delta != k` -> `False` (`count_removal.py:257`) -> killed
  - R3 proper subset `<` -> `<=` (`support_preview.py:169`) -> killed

## not_run

- Full suite (worktree rule; Ubuntu CI is canonical).
- Ruff/mypy (no concrete suspicion; author ran them).
- Live GPU/VLM/SAM (no GPU, no paid calls).
- Hypothesis beyond 40 examples for the support property (test's own `@settings`).

## Process note

One scratch `cp` targeted `/tmp_sa` (outside the project) by mistake; verified not created (`ls` reports no such file). All `.tmp/rev/` scratch removed before handoff.
