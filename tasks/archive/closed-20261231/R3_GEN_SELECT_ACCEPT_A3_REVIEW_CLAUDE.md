> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-SELECT-ACCEPT a3: delta re-review (Claude Opus 5.5, effort medium)

- **Scope:** `git diff 0ade2d7 d8a573f`, read against `tasks/R3_GEN_SELECT_ACCEPT_A2_REVIEW_CLAUDE.md` and the a3 section of `tasks/R3_GEN_SELECT_ACCEPT_TASK.md` (decision 112 step 5: delta only).
- **Verdict: PASS.** A2-F01 is fixed as a class. N-A is partly closed, and its limit is recorded truthfully. N-B kills the label mutant. N-C is recorded in the docstrings. The changed lines show no regression. No P0-P2 finding.
- **Environment:** project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted to be the worktree `src` for the delta tests and the scratch copy `src` for probes and mutants. Every test command ran through `test_slot.py` with `-n 2`. The scratch copy held only the allowlist plus `pyproject.toml`, under `.tmp/gsa3-review-claude/`.

## A2-F01 re-check

| Item | Result | Evidence |
|---|---|---|
| a2 form (1): `judge_missing`, then `identity_total=0` and the status flipped to a pass | refused, `verdict_binding_invalid` | probe `test_probe_a2_form1_judge_missing_total_zeroed` (one reference, the a2 setup) |
| a2 form (2): `mismatch`, then evidence, total and matches dropped (or only the total dropped) | refused, `verdict_binding_invalid` | probe `test_probe_a2_form2_...` |
| a2 form (3): evidence for other reference bytes on the same candidate, `identity_matches=1` | refused, `verdict_binding_invalid` | probe `test_probe_a2_form3_...` |
| Obligation read from the verdict's own `references_sha256` | yes, `generation_acceptance.py:385-402`. "None" (`references_sha256(())`) forbids any claim. Otherwise `identity_total >= 1`. When evidence is present it must match the candidate digest, the request id `<job>-c<index>`, the evidence `references_sha256`, `len(items) == identity_total` and the confirmed count. A pass then needs `matches == total >= 1`, so `identity` is not `None` and every item is confirmed (`:419`). | code read |
| Producer stamps and checks the digest | `judge_reference_identity` sets `references_sha256(references)` (`:731`). `judge_candidate` refuses a mismatch (`:961`, `identity_reference_mismatch`). | code read and tracked tests |
| Class hunt (`dataclasses.replace`, `explore`) | 0 forged passes in 4000 examples. It mixed every field except `cap_reasons` from 288 genuine verdicts across two candidates and 4 reference sets ((), 1 reference, 2 references, 2 other references). Donors had a report or none, 3 report outcomes and 4 identity states, plus evidence reordered by `replace`. An accepted pass always equalled a genuine pass in every rule field. The author's property also passes under `explore`. | probe `test_probe_hunt_replace_pass_is_genuine`; `-k property --hypothesis-profile=explore`: 5 passed |

## Notes (non-blocking)

| ID | Sev | File:line | Note | Class and sibling sweep | Evidence |
|---|---|---|---|---|---|
| A3-N1 | P3 (residual) | `generation_acceptance.py:209-224` | `IdentityEvidence` cannot check its items against its own `references_sha256`. The digest also covers role and requirement ids, which the items do not carry. So evidence built by `replace(items=items[:1])` with all items matching still passes a verdict that sets `identity_total=1`. The verdict does not know how many references it has. | Authenticity (a2 N-C): no constructor can prove origin. The module docstring (`:17-23`) and `CandidateVerdict` docstring now say that only `judge_candidate` output is trusted. Sibling: two genuine runs with different outcomes are recorded in the task as not closable. | reasoned |
| A3-N2 | P3 (test) | `test_generation_acceptance.py:813-831` | Pools now draw caps once per job, so a capped `COMPLETED_UNVERIFIED` verdict no longer meets a pass in one pool. The cross-tier property is **not** weakened: `NEEDS_REVIEW` shares the `UNVERIFIED` tier (`:108-113`), so uncapped pools still mix all 3 tiers. `test_ranking_orders_...` still checks the order inside the tier, with `_unverified` (`report=None`). Optional: add a `report=None` recipe so uncapped pools also contain `COMPLETED_UNVERIFIED`. | Ranking coverage: the `best.passed` and order properties were checked under the new fixture | code read; explore properties passed |
| A3-N3 | info | `test_generation_acceptance.py:1966-2006` | The author's replace property did not kill mutant M-R1 (below) under the default profile. The tracked example test did kill it. | Property strength | mutant M-R1 |

N-A: `verdicts_span_caps` (`:476`) refuses a result where one verdict's caps were dropped while its siblings kept them. A single forged verdict, or every verdict changed alike, cannot be detected here. This is stated in the docstrings and in the task's wiring notes (the caller compares caps). That is truthful, and no wrong result follows inside this module.

## Coverage

| Dimension | Result |
|---|---|
| Identity binding (A2-F01 class) | Fixed: 3 a2 forms refused, and the hunt found no forged pass |
| Report binding, counters, pass allowlist | Unchanged lines. The hunt re-covered them with mixed donors: no forged pass. |
| Caps (N-A) | Mixed-cap result refused; the limit is recorded |
| Label (N-B) | "Oscar"/"car" row kills the lookbehind mutant (M-R2) |
| Trust boundary (N-C) | Docstrings match the code |
| Ranking fixtures | Not weakened (A3-N2) |
| `IdentityEvidence` validation | Duplicate keyword ids and a non-digest are refused (tracked test) |
| Configuration | No setting, literal or default added. `verdicts_span_caps` is a fixed error code, which is protocol-bound. |
| Security, lifecycle, docs | Nothing in the delta. Docs are due once, at acceptance. |

## Checks run

| Check | Result |
|---|---|
| `tests/unit/test_generation_acceptance.py` (worktree `src`, `-n 2`) | 139 passed |
| Other users of the changed double (`test_dino_identity_client.py`, `test_generation_verification.py`) | 99 passed |
| Explore Hypothesis, `-k property` | 5 passed |
| Reviewer probes (scratch copy): 3 a2 forms and a 4000-example hunt | 4 passed (every forgery refused) |
| Mutant M-R1: the `identity_total < 1` branch disabled | **killed** by the 2 probes and `test_a2f01_a_verdict_with_references_cannot_drop_its_identity_obligation` (the replace property did not catch it, A3-N3) |
| Mutant M-R2: the label lookbehind `(?<!\w)` dropped (the a2 survivor M-C) | **killed** by `test_requirement_label_names_its_subjects_by_whole_word[Oscar-...]` |

**not_run:** ruff and mypy (no concrete suspicion). The full suite (CI is canonical). The author's 7 mutants (not replayed; I sampled the 2 above). The other a2 delta files (not changed in a3). Live DINO, Qwen, judge and GPU.

Probe source is kept at `.tmp/gsa3-review-claude/test_probe_a3_review.py`. The rest of the scratch tree was deleted. Nothing was staged or committed, and no process is left running.
