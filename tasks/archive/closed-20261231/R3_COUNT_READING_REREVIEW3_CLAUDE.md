> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-READING attempt 3 delta re-review (Claude)

Reviewer `opus-countread-rerev` (`opus-qa-high`, Claude Opus 5.5, effort high). Delta `6081b441..f6a7bbca`, round 2 of 2 (decisions 112, 130).

**Verdict: ACCEPT** for the reading modules. **PM merge condition (blocking for the batch merge, outside this task's allowed scope):** see I-1.

## Findings

| ID | Sev | Where | Evidence | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| I-1 | PM integration (not an implementer defect) | `visual_composition.py:720`, `visual_verifier.py:1209-1221`; batch `8e91dd2d` `count_removal.py` `_requested_k` | reproduced: `observe_count("Exactly three children are present.", EXACT, 3, 5).typed` is `False`; with `("children",)` it is `True` | Choice (a) leaves every edit COUNT U and untyped, so F4 never attests an edit. On the batch, T1 calls `observe_count` without `bound_entities`, so it always raises `count_removal_count_untyped`. Every automatic count removal ends unverified, which contradicts decision 298d. | Before or with the batch merge: carry `count_entities` (from the plan's `depends_on`) on the edit `VerificationRequirementInput` into `_validate_observation_output`, and pass the computed `bound` to `observe_count` in `_requested_k`. |
| P3-1 | P3 | `count_claims.py:622-628` (`_merge`) | reproduced: "exactly two or more mugs" and "ちょうど2匹以上の猫" read AT_LEAST 2 (SATISFIED and typed for AT_LEAST 2, observed 5) | An explicit "exactly" lead is treated as neutral, although the rule says "forms must agree". There is no false pass: `claim_agrees` refuses the kind mismatch against EXACT. | Treat a non-empty exact lead as a named kind. |
| P3-2 | P3 test gap | `count_claims.py:867` | Mutant x1 (drop the check that the entity's number equals the claim) survived 784 focused tests; under it, "2 tulips" bound to "three tulips" reads EXACT 2 | The code is correct. Only the positive case ("three" / "three red tulips") is tracked. | Add the negative case to `test_count_reading_classes`. |
| P3-3 | P3 test gap | `count_claims.py:537` | Mutant x2 (drop `_COMPARISON_MARKS` from `_noun_ok`) survived; under it, "2只以上猫" bound to "以上猫" reads EXACT 2 instead of None | The code is correct. The comparison-mark half of the N2 guard is untested; only `NON_TOTAL_WORDS` is (`test_count_claim_grammar.py:598`). | Parametrize the bound-entity test over comparison marks too. |

No P0-P2 against the attempt.

## Implementer choices (a)-(i)

- **(a) Fail-closed, with proof, not an unproven narrowing.**
  - Proof: the edit wire carries no binding (source-verified), and the brief forbids coordinator and edit-plan changes (task line 14). The choice is flagged as a PM decision.
  - Consequence: I-1.
  - Attempt 4 (source count, typed M−k check) also needs the edit-wire binding. Relative forms are edit requirements, and I3 needs the bound entity to type the final count.
- **(b)-(g), (i):** fail-closed. Each narrows toward U.
  - (i): source-verified. `requirement_planner.py:639-649` returns the structured ledger as-is, and `requirement_ledger.py:1064-1073` gives a tags COUNT no `depends_on`.
- **(h):** widens the grammar with trailing at-least/at-most forms. About 240 probes found no false pass.

## Coverage

| Dimension | Result |
|---|---|
| Invariant (one whole-text total claim per closed grammar) | Holds. About 240 probes in 13 languages found no false pass: NFKC and full-width forms, dashes and tildes, zero-width characters and soft hyphens, combining marks, Thai/Arabic digits, superscripts, circled and Kangxi forms, negation, ranges, two numbers, multipliers, distribution, glued comparators ("<deux chats"), mixed languages, prefix entities (猫头鹰), ordinals, particles. "⼆匹の猫" reads 2 via NFKC (correct, untyped). |
| N1-N3, M3 as a class | Fixed. All sibling forms above read None or demote. |
| Entity binding | Holds: two subjects, another noun or a modifier give None. P3-2 covers the remaining test gap. |
| M7 equivalence | Confirmed within the vocabulary. No marker or neutral token reads as a numeral alone, and no read claim was demoted in 13×(1500+800) explore draws. |
| M8 equivalence | Confirmed. "dozen" is refused without the table, and "two dozen eggs" reads None. |
| Own mutants (3) | x1 and x2 survived (P3-2, P3-3). x3 (accept the first of several language claims) survived, but 13×1500 draws mixing in cross-language tokens found no text with two claims, so it is likely equivalent. |
| Explore | 4 count suites, `--hypothesis-profile=explore`: 784 passed. |
| Regression | Hash scopes, golden, JSON depth, R3 depth attempts 2 and 3: 301 passed (1 warning). The stale list is unchanged. The WP9 refreeze is a PM item. |
| Security and lifecycle | Read-only for tracked files except this report. No `.secrets/`, no `.git` writes, no GPU, no paid calls. Scratch `.tmp/rev/` deleted. |

`not_run`:
- Ruff/mypy (no concrete suspicion, decision 111).
- Full suite (worktree rule; CI is canonical).
- Batch T1 executed on `8e91dd2d` (reasoned from source plus the reproduced `observe_count` call).
