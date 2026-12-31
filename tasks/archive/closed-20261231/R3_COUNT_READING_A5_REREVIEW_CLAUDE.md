> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING attempt 5 delta re-review (Claude)

Reviewer `opus-countread-a5-rerev` (opus-qa-high, Claude Opus 5.5, effort high). Scope: `git diff a4698db3 HEAD` (HEAD `273c760b`), delta only (decision 112, round 2). R-IDs: R3 count reading, decisions 302c, 304.

**Verdict: ACCEPT.** Both P2 findings are fixed as a class. There are no new P0-P2 findings.

## Per-finding table

| Finding | Status | Evidence |
|---|---|---|
| F-A4-1 (Claude, P2) | Fixed (class) | See below. In F4 (`candidate_coordinator.py:1571-1575`), a T2 pass goes only through `removal_attested`, which requires `count.source == stored` and `attested_change == -k`. `stored` comes from `stored_removal_source` (`count_removal.py:400-431`), which takes `len(candidate_ids)` of the strictly revalidated `plural_candidates[region_id]`, only when the inner `region_id`, the `count_selection.requirement_id` and the `selection_count` all match the binding. |
| F-A4-REV-01 (Gemini, P2) | Fixed (same root cause) | Same fix. |
| Sibling: F1 marked a relative COUNT satisfied on the reply's own M | Fixed | `observation_verify.py:590-598` demotes it to U. |

**Probe results.** All reproduced by calling `stored_removal_source` and `removal_attested` directly.

- `stored_removal_source` returns `None` for every refusal case:
  - missing evidence;
  - no `plural_candidates`;
  - `plural_candidates` given as a list instead of a dict;
  - another region key;
  - an inner `region_id` that differs from its key;
  - another requirement;
  - another k, either in the binding or in the stored value;
  - a binding without a region or without a k;
  - malformed approvals: duplicate ids, an extra field, `selection_count=True`, no `count_selection`, string ids, depth-200 nesting, NaN.
- No exception escaped. The good case returns 5.
- `removal_attested("Remove one of the cups", …)` gives:
  - True for verifier M 5, observed 4, stored 5;
  - False for (4, 3, stored 5) (the review case), (5, 3, stored 5), stored `None`, stored 4, and (1, 0) (untyped).
- **Stale evidence (reasoned):** F4 reads the plan and the evidence from the same job/route authorization artifact, and the verifier's SOURCE is bound to the job source along the chain (`candidate_coordinator.py:2011-2026`, `:2147`; `correction_gate.py:781`). A count from another job or another source cannot be reached without tampering with the artifact.

## Brief checks

1. **F-A4-1 as a class:** clean (above).
2. **"Add N more" is U on every path:**
   - In F1, a source-asked COUNT row gives U, and a non-source COUNT row with "exactly 2", "exactly 5" or a relative form also gives U (probe).
   - F4 refuses `binding.source` (`:1553-1554`).
   - An ATTRIBUTE row with a positive change would assemble as satisfied, but it is unreachable: `count_source` comes only from `_bindings`, which binds non-COUNT rows only as T2 with change == −k < 0 (`count_removal.py:298-320`, `visual_composition.py:767`). This is reasoned, not a finding.
   - Method B (decision 304) is out of scope.
3. **(m), (n), (o):**
   - **(m)** bare "bỏ" now reads None ("bỏ 1 cốc", "bỏ 2 viên đá vào cốc"); "bỏ bớt", "bỏ đi" and "loại bỏ" read −1; negated forms read None. This **fails closed**: T2 is refused at authorization (`_requested_k`, `count_removal_count_untyped`) and goes to review. No false-pass risk.
   - **(n)** "Entferne eine Tasse", "Quita un vaso", "Enlève une tasse" and "удали одну чашку" now read None; partitive and digit forms read −1. This is a **fail-closed coverage narrowing, not P2**. Nothing reaches a wrong pass, and the rule is consistent with English, where "Remove a cup" already reads None (the article/numeral homograph is read only in the unambiguous "one of the" form). Whether to restore the singular article forms is a user decision; the a4 review judged them harmless.
   - **(o)** Do **not** extend the rule to English. English "one" is only a numeral (the articles "a"/"an" are already unread), so "remove one cups" has an unambiguous number and a noun bound to the SAM target. Extending the rule would refuse the correct "remove one cup" for no safety gain.
4. **No regression in the changed lines:**
   - `expected_total ≥ 1` has only the 3 `count_observation` callers.
   - `_change_value` has one call site.
   - The partitive check uses `_opened` (a prefix match), so "Entferne eine der der Tassen" reads None.
   - The depth row matches the call. The re-encoded subtree is already bounded by `loads_bounded`, and a too-deep probe returns None.
   - The `LegacyVisualRevision` rename keeps the wire value "V06".
   - The docs (`docs/verification.md`, N087, `prompts/README.md`, `implementation-notes.md`) match the code.
5. **Properties and mutants:** see below.

## Checks run

| Check | Result |
|---|---|
| `pytest -n 2 --hypothesis-profile=explore` on `test_count_relative`, `test_count_attestation`, `test_count_removal`, `test_vlm_diagnostic` (via `test_slot.py`) | `450 passed in 45.15s` |
| R1: `stored_removal_source` drops the inner `region_id` check | killed: `test_a_t2_reading_without_the_same_stored_m_keeps_g17[region_id_differs_from_its_key]` |
| R2: F4 call site uses the verifier's own M as `stored` (the original bug, at the wiring) | killed: `…keeps_g17[another_k]` |
| R3: F4 drops the SOURCE-revision gate (`if False:`) | killed: `test_a_t2_reading_short_of_typed_m_minus_k_keeps_g17[count_revision_without_source]` |

## New findings

None at P0-P2. Nonblocking notes:

- **P3:** the `_PARTITIVES` comment (`count_claims.py:1088-1091`) gives "agreement unchecked" as the reason. The effective rule also refuses grammatical singular forms, and the actual rationale is the article/numeral homograph. Consider rewording it.
- **Residual (not a finding):** M equality is against a SAM count, a different modality, so a false pass now needs SAM, the selection VLM and the verifier to miss the same instance and the editor to over-remove at the same time. This is inherent to the design.

## not_run

| Item | Reason |
|---|---|
| Ruff, mypy, flake8 | Decision 111: the author ran them; no suspicion |
| Depth inventory, hash-scope, golden tests | The author ran them on these bytes (751 passed); the row was checked by reading |
| Full suite and CI | PM-owned |
| Live VLM, GPU, paid calls | Forbidden by the brief |
| Native-speaker review | Not available |

Probes and scratch under `.tmp/rev/` were deleted.
