> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-ESCALATION a2: delta review (Claude)

- **Reviewer:** QA, Claude Code CLI, Opus 5.5 (`claude-opus-5-5`), effort high. No agent definition file and no skills loaded. I did not write the code. Decision 243: I am the only reviewer before acceptance.
- **Scope:** `git diff 89265eb ac7f222` (28 files), checked against the a2 section of `tasks/R3_CLAUDE_ESCALATION_TASK.md`, the a1 reviews (Claude, Gemini) and decisions 241 and 242 (R-240).
- **Verdict: FAIL, on one P2 finding (F1).** A merged verification that recorded a disagreement can still pass the result gate when the gate does not evaluate the disagreeing check. On the multipass whole-request path, the global-structure check is that case. Everything else holds. F2 and F3 are wording only.

## Findings

| ID | Sev | Class / file:line | Steps | Observed vs expected | Minimal fix | Proof |
|---|---|---|---|---|---|---|
| F1 | P2 | **A recorded disagreement passes because the consumer ignores that check.** `verification_merge.py:168-194` merges the structural comparison as one check. `correction_pipeline.py:1560-1570` (`verify_multipass_whole`) builds `ResultGateInput` without `require_global_structure` (default `False`, `result_gate.py:58`, so `result_gate.py:113` skips structure). The same verification gets `region_scope_summary` from `whole_regions` (`reference_pass_execution.py:341-349` → `visual_composition.py:495-504`). If any pass region is `global`, `requires_global_structure` is true (`visual_verifier.py:210`), so both verifiers return a `structural_comparison`. | Probe `test_probe_multipass_whole_gate_passes_a_structure_disagreement`, using the exact gate input `verify_multipass_whole` builds. Local: r1 `unverifiable` (the per-request trigger), r2 and r3 satisfied, preservations passed, structure `unchanged`. Claude: everything satisfied, structure `changed`. Also the Hypothesis `explore` probe `test_probe_gate_pass_implies_both_verifiers_allow_every_check`, which draws `require_global_structure` independently. It shrank to local `unchanged`, Claude `changed`, `require_structure=False`. | **Observed:** the merge records a `global_structure` disagreement (merged `changed`) and writes a review record. Claude fills r1. The gate returns `passed_automated_checks` (`all_automated_checks_passed`). Without escalation, the same job is `needs_review`, because local r1 is unverifiable. So the escalation creates a pass that uses Claude's pass on r1 and ignores Claude's structural failure. **Expected (R-240, task invariant "apply_result_gate cannot accept it"):** a disagreement never passes. | Fix the class, not only structure: the result gate must refuse an automatic pass whenever `visual.provenance.escalation.disagreements` is non-empty. For example, add a `verifier_disagreement` reason (review or not completed, as the PM chooses) in `_apply_result_gate` before the pass return, so the rule holds whatever checks a consumer evaluates. Extend `test_merge_never_passes_a_failed_or_unjudged_check` to draw `require_global_structure` independently of whether a comparison is present. Add a test for the `verify_multipass_whole` gate input. | reproduced (merge plus gate, both probes); production path reasoned (full code path above) |
| F2 | P3 wording | Stale handoff. `tasks/R3_CLAUDE_ESCALATION_TASK.md:352` | Read the a2 handoff. | It says "Staged with `git add`, not committed … at `89265eb`". The delta is commit `ac7f222`. | PM fixes the line at integration. | reproduced (`git rev-parse HEAD`) |
| F3 | P3 wording (part of F1) | Invariant text. `tasks/R3_CLAUDE_ESCALATION_TASK.md:258`; N070 escalation paragraph | Read the "Disagreement" invariant. | It says `apply_result_gate` cannot accept a disagreement. That is false on the F1 path until F1 is fixed. | Reword once F1 is fixed. | reasoned |

**F1 sibling sweep** (where else the merge judges a check but a consumer might not):

| Form | Result |
|---|---|
| Structure in the main correction gate | `require_global_structure=_is_global_edit(request)` and the verification scope come from the same `request.regions`, so they agree. No gap. |
| `candidate_coordinator.py:1736` | Always `require_global_structure=True`. No gap. |
| Optional (non-mandatory) checks | A disagreement merges as violated or failed. That gives `optional_unresolved`, which means `needs_review`. No gap. |
| NOT_APPLICABLE | The registry forces both reports to match (`verification_contracts.py:259-264`), so no disagreement is possible. |
| Recommendation | The gate ignores it (`result_gate.py:165`). The merged value is the stricter one. No effect. |
| **Pre-existing, outside the delta** | `verify_multipass_whole` also ignores a local-only `changed` structure. That gap exists without escalation. Record it as a residual or separate task for the PM. The gate-level fix for F1 does not close it. |

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Merge invariant (never pass a check either verifier failed or neither judged) | holds at check level; **F1** at acceptance level | `_choose` (`verification_merge.py:86-94`): a local unverifiable check takes Claude's verdict only if Claude judged it. Otherwise the higher rank wins. `{0, 2}` is a disagreement. The tracked property passed under `explore`. My `explore` probe (2000 cases, biased toward passing values so the pass branch is reached, about 0.3% passes) confirmed the following for every gate pass with structure required: Claude passed every check, local failed none, local trusted, no blocking or uncertain issue, no free-text uncertainty. The only counterexample is F1. |
| Binding: source, candidate, registry, planner ids, request | holds | `_labelled` (`claude_visual_transport.py:369-376`) compares local and remote digests and the request candidate digest. `merge_verification_payloads` revalidates both reports against `request.validation_context()`. A different registry refuses (my probe and `test_merge_refuses_reports_of_another_registry`). `VerificationProvenance.validate_replay_boundary` checks source, candidate, planner ids and scope. Request ids are distinct (validator) and the local report comes from the same `request` object (`visual_composition.py:547`). |
| Trust needs both verifiers | holds | `is_trusted_verifier` and `is_independent_from_planner` AND the local provenance. In my probe an untrusted local verifier never passed. Nested-escalated or Claude local provenance is refused (`verification_contracts.py:405-411`). JSON round trip of the label passed in every probe case. |
| Disagreement records: complete, inside `runs/`, no bytes or credentials | holds | Fields: job, trigger, source and candidate digests, check, merged status, both verifier ids, statuses, reasons and request ids. `_under(..., "runs")` at load, plus `ProjectPaths.resolve(approved_directories={"runs"})` before and after `mkdir` and per file. Probe: a Windows junction `runs/.../escalation-disagreements` pointing outside the root raises `ProjectPathError` and writes nothing outside. The tracked test asserts that no candidate bytes are present. |
| Write failure refuses the merge and keeps the local result | holds | `except (OSError, ValueError)` → `visual_escalation_merge_refused` → `_verify` keeps local. `ProjectPathError` is a `ValueError` (`paths.py:10`). Mutants RB1 and RB2 were killed. |
| Concurrency-safe names | holds | Name = sha256(job, Claude request id, kind, check id), created with `xb`. Identical bytes are accepted and different bytes refused. Probe: 8 threads replaying the same merge at once gave no refusal. Note: the write is not atomic, so a crash mid-write leaves a truncated file. A later replay then refuses, which keeps the local result (fail closed). |
| F2 `allow_cloud=false` consumes nothing | holds | The test now asserts no route row and no triggered attempt (a1 MR2 gap closed). |
| F3 no second call after a failed window route | holds | `visual_composition.py:557-559` guards on `not window_routed`. Tests cover both failure points. Planner (`requirement_planner.py:625, 694`) and enhancer (`window is None`) are unchanged and correct. |
| F4 one job id across roles | holds | `plan()` and `enhance()` refuse a missing id when escalation is composed. The Claude planner provider reserves under the job id. `correction_production` passes `request.request_id`, which is the durable job id (`artifacts_for_job(request.request_id)`, `correction_production.py:836`). The routes pass `context.job_id`. Generation planning, caller-enhanced keywords and the client pass the id through. `test_one_job_id_spans_every_role` passed. |
| F5 allowlisted window failures | holds | Planner: `_ESCALATION_TRIGGER_OUTCOMES` or an untrusted ledger. Enhancer: `_LOCAL_MODEL_FAILURE_REASONS` (refusals such as `refused_overloaded` are excluded). Verification: `_LOCAL_FAILURE_CODES`. Refusal tests passed. |
| F6, F7 | holds | `git grep` found no `configs/claude-escalation` path outside the a1 review and the fix table. Row 1.3 is reworded. |
| Day-share profiles (decision 241) | holds | dev, linux-h200, claude-vlm.example and the overlay all set 10. `test_host_day_shares_fit_the_per_key_cap` checks the sum is at most 20 and that the example shares the dev ledger. Comments state the per-key rule. |
| Configuration audit | holds | `disagreement_directory` is required (no hidden default), present in all three profiles and the overlay, with override and refusal rows. Literal classes are plausible. |
| Pins and the five hash scopes | holds | Dev and h200 pins were recomputed (`test_auto_reference_off_golden.py` passed). `verification_merge.py` is in `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` (micro-batch; capacity-one inherits it) and `qwen21_qualification` HTTP. `test_evidence_hash_scopes.py` (closure equality) passed. |
| Regressions in changed lines | none found | Delta suites pass. Mutants were killed. |
| Credentials and live calls | holds | Dummy keys and fake transports only. I opened nothing under `.secrets/`. |

## Checks run

Environment: project `.venv` with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. `PYTHONPATH` and `-o pythonpath` pointed at a copied allowlisted tree (`src tests prompts configs contracts scripts` plus `pyproject.toml`) under `.tmp/r3ce-a2-review-claude/`. The import origin was asserted to be that copy. The copy was checked identical to `ac7f222`, and the worktree was clean. Basetemp, `TEMP` and `TMP` were under the scratch directory. Every pytest went through `test_slot.py`, with `-n 2` at most.

| Check | Result |
|---|---|
| `test_claude_escalation.py`, `test_claude_config.py`, `test_auto_reference_off_golden.py`, `test_evidence_hash_scopes.py`, `test_verification_contracts.py` | `296 passed in 87.87s` |
| Tracked `test_merge_never_passes_a_failed_or_unjudged_check`, `--hypothesis-profile=explore` | `1 passed` (it cannot find F1: `require_global_structure` is derived from whether a comparison is present) |
| Reviewer probes `.tmp/r3ce-a2-review-claude/probes/test_probe_a2_review.py`, `explore` | Gate-pass property: **failed** in 1 of 2 biased runs with the F1 counterexample (the first unbiased run never reached the case). Junction refusal: passed. Concurrent replay: passed, no errors. Mismatched registry: passed. Multipass-whole gate: reproduces F1 (`passed_automated_checks`). |
| RB1: a record conflict accepts different bytes (`verification_merge.py:303`) | killed (2 failed) |
| RB2: the merge refusal catches only `OSError` (`claude_visual_transport.py:418`) | killed (1 failed) |
| RB3: the merged structure always keeps the local comparison (`verification_merge.py:177`) | killed (1 failed) |

Mutant selection: `-k "merge or review_record or disagreement or misbound"` of `test_claude_escalation.py`; the baseline passed 9 tests.

## not_run

| Item | Reason |
|---|---|
| ruff, mypy | No concrete suspicion (decision 111). |
| Full suite, CI | PM-owned (decision 120). |
| Planner, enhancer and route suites outside the five files | The author ran 42 delta files on the same bytes. The escalation hooks are covered in `test_claude_escalation.py`. |
| End-to-end `verify_multipass_whole` run with a global pass region | No such fixture exists. The production path for F1 is reasoned from code, and the merge-plus-gate step is reproduced. |
| Author mutants M1-M8 | Sampled by reading. Not rerun (decision 110). |
| Live Claude, GPU, network | Not authorized. |

Scratch: the copied tree, basetemps (including the probe junction, whose target was inside the same basetemp) and temp files were removed. Kept: `.tmp/r3ce-a2-review-claude/probes/test_probe_a2_review.py`.
