> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-ESCALATION a3: delta review (Claude)

- **Reviewer:** QA, Claude Code CLI, Opus 5.5 (`claude-opus-5-5`), effort medium; no agent definition or skills loaded. I did not write the code. Decision 243: sole reviewer before acceptance.
- **Scope:** `git diff ac7f222 HEAD` (HEAD `0aad0cf`, 9 files) against the a2 review and the Attempt 3 section of `tasks/R3_CLAUDE_ESCALATION_TASK.md`.
- **Verdict: PASS.** No P0-P2 finding. F1 is fixed as a class at the gate; the whole-path structure change mirrors the verifier scope; F2/F3 wording fixed. Three P3 notes below (non-blocking).

## Findings

| ID | Sev | Class / file:line | Steps | Observed vs expected | Minimal fix | Proof |
|---|---|---|---|---|---|---|
| N1 | P3 test-coverage | General disagreement guard is only tested with a structural comparison present. `result_gate.py:292` | Mutant MC: guard also requires `visual.payload.structural_comparison is not None` (an instance-only fix). Ran focused selection (below). | Survived (73 passed). Both new tests (`test_gate_never_passes_a_report_that_records_a_disagreement`, `test_merged_structure_disagreement_...`) build reports with a comparison. Today the mutant is behaviour-equivalent for merge-produced labels (every other disagreeing check is evaluated, or gives `optional_unresolved`), so no wrong result; it only leaves the "any future unevaluated check" claim untested. | Add one case to `test_gate_never_passes_a_report_that_records_a_disagreement` with `structural_comparison=None`. | reproduced (mutant survived) |
| N2 | P3 wording | `docs/note/N068-blocking-gates-inventory.md:120` (row R6) | Read the gate-reason inventory. | Lists the R6 review reasons without `verifier_disagreement`. | PM adds it at acceptance (docs once). | reproduced (grep) |
| N3 | P3 wording | `tasks/R3_CLAUDE_ESCALATION_TASK.md`, Attempt 3 header and handoff | Read; `git log`. | Header says "Developer, Sonnet 5.5"; the brief to me says the attempt ran on Opus 5.5. Handoff says "Staged with `git add` ... not committed", but the delta is commit `0aad0cf`. | PM corrects model identity and commit state at integration. | reproduced (`git log --oneline ac7f222..HEAD`) |

Non-blocking note: on a global edit in automatic mode, a `needs_review` with `verifier_disagreement` can still reach `COMPLETED_UNVERIFIED` via `candidate_coordinator.py:895-917` (pre-existing G18/G19 path, `allow_unverified=True`). That is not a pass and the disagreement record still exists for PM review, so it meets R-240 "không pass"; PM may decide whether such jobs should stay in review instead.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| F1 class: any non-empty disagreement blocks a pass on every gate path | holds | The only `PASSED_AUTOMATED_CHECKS` return of the gate is `result_gate.py:309`, after the guard at 292; `apply_result_gate` only downgrades. Callers (`git grep`): `correction_pipeline.py:1432` (main), `:1561` (multipass whole), `candidate_coordinator.py:1727` (reapply; a stale persisted pass now mismatches `fresh != decision` and fails closed). Generation acceptance does not use the gate. An injected `result_gate` replaces it only by explicit composition. |
| Whole-path structure requirement | correct | `_requires_global_structure` (`correction_pipeline.py:1926`) uses `whole_regions` when not `None`, else `request.regions`; the verifier scope uses the same rule (`visual_composition.py:495` override vs `:687` default from `request.regions`) and `VisualVerificationRequest.requires_global_structure` reads `support_kind == "global"` (`visual_verifier.py:210`). `()` gives no structure on both sides. The request copy at `:1506` changes only `request_id`. |
| No wrong failure without a global region | holds | Not required + comparison absent → base decision (`result_gate.py:123`); not required + unverified/unchanged → base decision, no record (`:142`). Only a present, trusted, bound `changed` downgrades. Tests `test_unrequired_unverified_structure_does_not_block_a_pass`, `[1-1]` case. |
| Changed existing test keeps its intent | holds | `test_a2_each_base_review_reason_survives_structure` still compares against the structure-free base decision; stripping the comparison reproduces the old base exactly, since the old unrequired gate ignored structure entirely. |
| F2/F3 wording | fixed | Invariant line and a2 handoff reworded; N070 sentence matches the code. |
| Regressions in changed lines | none found | Focused suites pass; Hypothesis `explore` passes; mutants MA, MB killed. |
| Configuration audit | holds | No new setting; `verifier_disagreement` is a protocol-bound reason code. |
| Security, secrets, lifecycle | n/a / holds | No I/O, process or credential change in the delta. Nothing under `.secrets/` opened. |

## Checks run

Project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH`/`-o pythonpath` = worktree `src` (import origin asserted), basetemp/`TEMP`/`TMP` under `.tmp/r3ce-a3-review/`; every pytest through `test_slot.py`.

| Check | Result |
|---|---|
| `test_claude_escalation`, `test_correction_pipeline`, `test_result_gate`, `test_global_structure`, `test_candidate_coordinator`, `test_semantic_default_a2` (`-n 2`) | `525 passed in 66.80s` |
| Same minus coordinator/semantic, `-k "never_passes or disagreement or structure"`, `--hypothesis-profile=explore` | `69 passed, 149 deselected` |
| MA: unrequired gate attaches a record for `unchanged` too (`:142` `is not CHANGED` → `is UNVERIFIED`) | killed (1 failed) |
| MB: `_requires_global_structure` uses `whole_regions or request.regions` | killed (1 failed) |
| MC: disagreement guard requires a structural comparison | **survived** (N1) |

Mutants ran on a copied allowlisted tree (`src tests prompts configs contracts scripts`, `pyproject.toml`), import origin asserted, focused selection `-k "structure or disagreement or merge or never_passes"` of `test_global_structure`, `test_claude_escalation`, `test_correction_pipeline` (baseline 73 passed).

## not_run

| Item | Reason |
|---|---|
| `test_auto_reference_authority`, `test_auto_reference_use_guard` | Excluded by the brief (known pre-existing hang). |
| ruff, mypy | No concrete suspicion (decision 111). |
| Full suite, CI | PM-owned (decision 120). |
| Author mutants G1-G5 | Sampled by reading; not rerun (decision 110). |
| Live Claude, GPU, network | Not authorized. |

Scratch `.tmp/r3ce-a3-review/` removed; nothing kept. Nothing staged or committed.
