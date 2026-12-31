> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-CONTRACT attempt 2: delta re-review (Opus, round 2 of 2)

Reviewer: `opus-rereview-planner` (QA, Claude Opus 5.5, effort high). Delta `9bcc94e7..9ade41a5`, worktree `r3-planimpl`. Requirements R-206, R-244. Configuration impact: None (review only). Decisions 265 and 276 as quoted in the brief.

**Verdict: RETURN.** Two P2 findings (N1, N2). Both are repair-monotonicity siblings of decision 276. Neither fails closed: each yields a trusted ledger. Each fix is small. Everything else is fixed as a class or is an acceptable residual.

## Per-finding table

| Finding | Status | Evidence |
|---|---|---|
| Opus F1 / Gemini F1: few-shot indices and doubled quotes | **fixed as class** | `requirement_planner.py:1127-1172`: the illustrations are data and the indices are derived. `test_every_prompt_illustration_is_a_trusted_ledger` passes for both. The rendered text has no `""`. A1 probe superseded by the tracked test. |
| Opus F2 / Gemini F3: repair drops or coarsens | **partial** | The Claude site is fixed (`requirement_planner.py:689-720`). A1 rerun `A1_F2_DROPPED`: trusted False, `planner_repair_dropped_requirement` True. Gemini coarsening and absorbed-negative tests pass. Still open: the Qwen REPAIR site (N1) and the over-limit exemption (N2). |
| Opus F3: SUCCEEDED+untrusted trigger untested | **fixed** | `test_rep_succeeded_but_untrusted_first_reply_is_repaired`; implementer mutant M5 was killed. |
| Opus F4: "over-binding is stricter" claim | **fixed as class** | Attribute, count and identity can no longer fan out. Participant lists keep their "about:" semantics. The contract doc (`REQUIREMENT_PLANNER.md` superset bullet) is corrected. |
| Opus F5: stale-report list | **fixed** | Task file l.134-140 lists capacity-one, wp9/wp10/wp13 and V11/V12 measurements. |
| Opus F6: token headroom | **residual, fail-closed** | See "Changed-line checks". |
| Opus F7: config nits | **fixed** | `primary_repair_attempts` is now a required keyword (`requirement_planner.py:377`). Test-only limits are labelled. |
| Gemini F2: fan-out binding | **fixed as class** | Probe `FAN`: `green`→[0,1] gives `binding_fan_out`. An attribute containing one entity plus another target gives `binding_fan_out`. Duplicate targets are a schema refusal. Relation, event and negative lists are allowed. The durable decode applies the same rule (`requirement_ledger.py:391-394`). |
| Gemini F4: sham fixtures | **fixed, one P3 left (N4)** | Quantity, BIND-03, quoted-text, pronoun and repair tests now cover every word. They assert the real outcome or a named residual. |
| Gemini F5: entity in quoted identity | **fixed for enclosing identity; P3 sibling (N3)** | Probe `IDN`: nested, curly “”, unbalanced, guillemet «» and nested quotes are all refused. The rule is span-based, so the quote style does not matter. |
| Gemini F6: atomic limit ceiling | **fixed** | `_require_atomic_limit` (`requirement_ledger.py:567-572`) is used in three functions. |
| PM items 1-5 and the P3 list (`planimpl-a2.md`) | as the rows above | Item 3 is partial (N1, N2). The rest are fixed. |

## New findings

**N1 (P2, blocking): the Qwen bounded REPAIR has no decision-276 obligation check.**
- **Where:** `requirement_planner.py:740-763`. The code is unchanged in this delta, but it is a sibling of the finding being fixed, in the same function. Decision 130 requires a class fix.
- **Probe `QWEN_FAN`** (scratch):
  - Qwen primary. The first reply is `A red cup` / `a green bowl` / `beside` / `red`[0] / `green`[0,1], so the fan-out refusal gives DOMAIN_FAILURE.
  - The REPAIR reply keeps only the two entities and the relation.
  - Observed: calls `[NORMAL, REPAIR]`, `_trusted` True, no `planner_repair_dropped_requirement`.
  - Expected under decision 276 ("planner repair is strict"): `needs_review`, because `red` and `green` were dropped.
- **Scope:** this is the default 8 GB Qwen path. The Claude test `test_repair_that_fixes_a_binding_refusal_keeps_the_obligations` shows the intended behaviour; Qwen does not get it.
- **Minimal fix:**
  - Move the obligation check into one helper.
  - Call it on `retry_ledger` when `retry_kind is REPAIR`.
  - Add the Qwen form of the coarsen, drop and absorbed-negative tests.
- **If the user scopes 276 to the Claude primary only:** by decision 112(4) this becomes a separate task, not an attempt failure. The PM should confirm with the user.

**N2 (P2, blocking): the atomic filter exempts every over-limit non-entity item, not only the catch-all.**
- **Where:** `requirement_planner.py:1110`, also stated in `contracts/REQUIREMENT_PLANNER.md:53`.
- **Probe `LONGNEG`:**
  - Claude primary, prompt `A vase on a shelf, no water inside the vase.`
  - The first reply has `no water inside the vase` as a negative bound to [0]. That is 5 units, so the words are uncovered and the repair fires.
  - The repair has entity `no water`, entity `the vase` and relation `inside`.
  - Observed: trusted True, no dropped code. The negative is gone and "no water" became a required entity.
- **Why the filter exists:** decision 276 says *every* non-entity item. Mutant MA (filter removed) is killed by `test_rep_one_repair_settles_an_untrusted_first_reply`, so the filter is what lets a `global` catch-all be repaired. The legitimate split also needs it: `LONGNEG_SPLIT` (negative `no water inside` + entity `the vase`) is trusted.
- **What is wrong:** the exemption is wider than its purpose, and the doc does not flag it as a deviation from decision 276.
- **Minimal fix:**
  - Keep the exact (kind, span) rule for atomic items.
  - For an over-limit item that is not GLOBAL, require at least one repaired item of the same kind located inside its span.
  - Exempt only GLOBAL. Alternatively, record the exemption as "PM decision pending user review".
  - Tests: `LONGNEG` (needs_review) and `LONGNEG_SPLIT` (trusted).

**N3 (P3): quoted text that no identity item encloses.**
- Split form: identity `"NO` + entity `SMOKING"` is trusted, with an entity `SMOKING"`.
- Overlap form: entity `SMOKING" sign` crosses out of `"NO SMOKING"` and is trusted.
- The span rule only sees identity items. This is the same class as the recorded "quoted text typed as an entity" residual and needs an unlikely malformed excerpt.
- Fix: widen the residual wording to name partial-identity forms. A quote-aware check is a possible follow-up.

**N4 (P3): the UNI-01 fixture is not NFD.**
- `test_planner_contract_v3.py:418` has `"ca\\u0300 phe\\u0302"`, which is a literal backslash string.
- A real NFD excerpt (`unicodedata.normalize("NFD", "cà phê")`) also gives `excerpt_not_found` and is untrusted, so production behaviour is correct. Only the test is still weak.
- Fix: use single backslashes.

**N5 (P3): fan-out through two overlapping single-target spans.**
- `green`→bowl plus `a green`→cup is trusted.
- This equals single-target mis-binding (the BIND-02 class). Residual.

## Changed-line checks

- **Repair monotonicity:**
  - A repair that adds items is trusted (`ADDS`).
  - A partial drop gives needs_review (`PARTIAL`).
  - Re-typing a negative to an attribute gives needs_review (`RETYPED`).
  - Merging `tall glass` gives needs_review (strict, as decision 276 says).
  - A dropped atomic negative gives needs_review (tracked test).
  - A dropped over-limit negative is trusted (N2).
- **Fan-out:**
  - The limit applies when the excerpt has no entity (one target), and it requires an exact set when entities are contained.
  - An explicit `[]` is the same as omission (residual 3).
- **Quoted identity:** see the Gemini F5 row and N3.
- **Few-shot trust:** both illustrations are trusted (tracked test).
- **Version:**
  - The prompt revision is V13 (`requirement_planner.py:64`), pinned in two tests.
  - `LEDGER_CONTRACT_VERSION` stays "3". Ledger v3 has not been integrated, so a second bump is not needed.
  - A stored v3 ledger with fan-out now fails to load (fail-closed, `test_stored_v3_ledger_with_fan_out_is_rejected_on_load`).
  - v1 and v2 ledgers are still forced to needs_review (the a1 tests pass).
- **Token headroom: acceptable fail-closed residual.**
  - The Claude repair is not bound to the 8192 llama.cpp slot.
  - For the pre-existing Qwen REPAIR, an over-long request either fails (a provider or response failure) or produces a reply that is validated locally against the raw prompt.
  - Trust never depends on the rendered prompt arriving intact. That llama.cpp refuses over-length input is an assumption I did not verify here.

## Residuals judged

| Residual | Judgement |
|---|---|
| 1. A first reply that never resolved imposes no repair obligation | Acceptable. There is nothing to compare, and the repair is held to the same contract as a first reply. |
| 2. Relation, event and negative may list extra participants | Acceptable. A violated or unseen extra target routes to review (a1 test `test_participant_over_binding_routes_more_to_review_and_authorizes_nothing`). |
| 3. Explicit empty `depends_on` | Acceptable. It is identical to omission. |
| 4. NEG-04, ADV10, entity-typed quoted text, pronoun mis-binding | Acceptable as user-approved bounds (decision 265: no word list). These are not fail-closed: the downstream observation stage is the guard. The tests now name each one. |
| 5. Headroom | Acceptable fail-closed (above). |
| 6. wp13 scorer | Acceptable. Historical, and it authorizes nothing. |

## Commands

All commands used the canonical `.venv` with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to `src`, and `TEMP`/`TMP`/basetemp under `.tmp/planner-rerev/`. Every command went through `test_slot.py`. The `image_correction` origin was asserted for the worktree and for the scratch copy.

- **Focused run, once, `-n 2`, worktree:** `test_planner_contract_v3`, `test_planner_binding_invariants`, `test_requirement_planner`, `test_requirement_ledger`, `test_planner_binding`, `test_claude_config`, `test_evidence_hash_scopes`. Result: **394 passed** in 78.96 s.
- **Probes:** `test_zz_rerev_probes.py` on the scratch copy, 10 probes. Outputs are cited above. The file was deleted.
- **Mutants:** scratch copy, each confirmed loaded, run with `-x` against the four focused files.

| Mutant | Change | Result |
|---|---|---|
| MA | `_reply_obligations` atomic filter → `True` | killed (`test_rep_one_repair_settles_an_untrusted_first_reply`) |
| MB | identity nesting `identity.start <= other.start` → `<` | killed |
| MC | `_fans_out` `targets > 1` → `> 2` | killed |

**`not_run`:**
- ruff, mypy and flake8: run by the author; I had no concrete suspicion.
- `--hypothesis-profile=explore`: the time went to the targeted probes instead.
- Live provider calls and the tokenizer count: forbidden by the brief.
- Full suite and CI: worktree rule.

**Cleanup:** scratch `.tmp/planner-rerev/` was deleted. Nothing is running.

## Handoff

- **Current status:** re-review complete, RETURN on N1 and N2 (P2). N3-N5 are P3.
- **What was already done:**
  - every listed finding was checked;
  - the probes for repair, fan-out, identity quote forms and attempt 1 were run;
  - the focused run passed (394);
  - 3 mutants were killed.
- **What the next agent must do:**
  - apply the obligation check to the Qwen REPAIR (N1), or have the PM confirm with the user that decision 276 is Claude-only;
  - narrow the over-limit exemption to GLOBAL, with a same-kind-inside-span rule (N2);
  - optionally fix the N4 fixture and the N3 residual wording;
  - re-review only that delta.
- **What must not be repeated:** the fan-out, identity-quote, version and few-shot checks (all clean), and the focused run on unchanged bytes.
