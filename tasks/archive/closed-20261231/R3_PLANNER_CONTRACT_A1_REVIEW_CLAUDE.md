> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-CONTRACT attempt 1: first review (Opus)

Reviewer: `opus-review-planimpl` (QA, Claude Opus 5.5, effort high). Single pass (decision 112). Worktree `r3-planimpl`, base `ba8e1954`, head `3289f2ef`. Requirements: R-206, R-244 (planner/ledger rows). Configuration impact: None (review only).

**Verdict: RETURN.** One P2 (F1). It has a one-line fix and needs one test. Every other finding is P3 and non-blocking.

## Findings

| ID | Sev | Where | Evidence |
|---|---|---|---|
| F1 | P2 | `src/image_correction/requirement_planner.py:1094-1096` | reproduced |
| F2 | P3 | `requirement_planner.py:682-703`, `tests/unit/test_planner_contract_v3.py:544` | reproduced |
| F3 | P3 | `requirement_planner.py:603-608` | reproduced (surviving mutant) |
| F4 | P3 | `src/image_correction/generation_acceptance.py:529-544` | reasoned (full path) |
| F5 | P3 | `tasks/R3_PLANNER_CONTRACT_TASK.md:62-64` | reasoned (scope manifests) |
| F6 | P3 | `tests/unit/test_planner_binding.py:351-385` | measured |
| F7 | P3 | `requirement_planner.py:375`, `tests/unit/test_missing_object_placement.py` | reasoned |

**F1 (P2): few-shot A in prompt V12 uses invalid indices.**
- **Defect.** The illustration says "in order" and numbers its items 0 vase, 1 tall, 2 tulips, 3 three, 4 with. It then gives `"a stone shelf" entity 6` and `"on a stone shelf" relation [0,6]`. In the stated order, item 6 is that relation itself, so the relation depends on itself.
- **Probe.** `test_p_fewshot_literal` (scratch) built the literal items. `RequirementPlannerPayload` rejected them with `self binding is forbidden [type=planner_binding_self]`. Renumbered to `entity 5` and `[0,5]`, the same items give no issues and a trusted ledger.
- **Expected vs observed.** The only worked relation example in V12 should be a valid reply. Observed: it is a SCHEMA_FAILURE.
- **Impact.**
  - It biases the 2B model and the Claude primary toward self or shifted bindings, so schema failures, repair spend and fallback rise in the pending live re-measure.
  - Fixing it later means a new prompt revision and stales every prompt-bound report again.
  - No false pass: the error fails closed.
- **Fix.** Renumber to `5` / `[0,5]`. Add a tracked test that converts both illustrations into payloads and asserts they are trusted.
- **Bug class.** Hand-written example drift after compaction: PM decision 8 dropped the glass, red and stone items without renumbering.
- **Siblings checked.**
  - Few-shot B indices are consistent (0-6).
  - Few-shot A omits the attributes glass, red and stone. This contradicts "One short item per object, attribute and count" (P3 consistency only; atomic coverage still holds).
  - `prompts/vlm/requirement-planner.md:13` gives prose only, with no indices.

**F2 (P3): a repair that drops requirements from the first reply can be trusted.**
- **Probe.** `test_p_repair_drops_count_after_complete_untrusted_first`:
  - First reply: `VASE_ITEMS` minus `with`. The ledger is complete but `needs_review`.
  - Repair reply: drops count `three` and attribute `red`.
  - Result: 2 calls, the repaired ledger is trusted, with 9 items against the first reply's 10.
- **Why it happens.** The repair is checked only by coverage. "three" and "red" stay covered by the atomic entity excerpt "three red tulips".
- **Expected vs observed.** The brief says a repair that drops a requirement must not be trusted. The code comment at l.683-685 claims "never trusted". Observed: trusted. The test at l.544 covers only drops that leave words uncovered.
- **Why P3.**
  - A first NORMAL reply without those items is trusted too (`test_p_count_absorbed_first_attempt` gives True). This is the accepted NEG-04 absorption class.
  - Downstream, the entity text still carries the count: `observation_audit.py:2496` `_carries_quantity`, and `prompt_enhancement.py:386` compares values.
  - I found no concrete false pass.
- **Fix (PM choice).** Either correct the comment and the test name, or mark the repaired ledger `needs_review` when any (kind, span) of the first resolved reply is missing from it.
- **Siblings checked.** An attribute dropped the same way is also trusted. A negative mistyped as an entity (`"no water inside"` → entity) is trusted (accepted residual ADV10).

**F3 (P3): the complete-but-untrusted repair trigger is untested.**
- **Probe.** Mutant MR2 replaced `and not _trusted(ledger)` with `and False`. The focused files `test_planner_contract_v3.py`, `test_claude_config.py`, `test_requirement_planner.py` and `test_requirement_runtime.py` gave 203 passed, so the mutant survived.
- **Why.** Every repair test reaches the repair through INCOMPLETE_COVERAGE. This clause (PM decision 3) fires only for a SUCCEEDED outcome with an untrusted verdict, for example when the blocking-run or fraction thresholds disagree with `assess_coverage`.
- **Fix.** Add one test where outcome = SUCCEEDED and verdict ≠ trusted, and assert that the repair fires.

**F4 (P3, pre-existing class ADV4/ADV10): the "over-binding only makes verification stricter" claim is broader than the code.**
- **Where it holds.**
  - Negative scope (`reviewed_ledger.py:1185-1290`) only restricts.
  - `generation_keywords.py:214` returns None when a COUNT is bound.
- **Where it does not.** The acceptance label is `f"{text} (about: {'; '.join(subjects)})"`. Grep for `about:` finds only this line, and there is no "each of" instruction. An attribute over-bound to A and B can therefore be judged on the wrong subject.
- **Fix.** Narrow the claim in the docs, or render "applies to each of: …".

**F5 (P3): the stale-evidence list is incomplete.**
- **What the list does.** It names modules, not reports.
- **Computed scopes.**
  - All 8 changed `src` files are in every top scope: gemini-reference, flux-http, qwen-http, served and capacity-one.
  - None is in qwen-base or qwen-service. `knowledge_api.py` is unchanged.
  - So the files beyond `requirement_planner.py` and `requirement_ledger.py` add no new top-scope report, but the list should name every stale report.
- **Missing from the list.**
  - The capacity-one report (root `images_edit_capacity_one_qualification`, `CAPACITY_ONE_IMPLEMENTATION_FILES`).
  - Recorded wp9/wp10/wp13 evidence, whose scripts hash the planner, ledger and runtime: `scripts/wp9_gemini_diagnostic.py:68-69`, `wp10_vlm_live_requalification.py:55-58`, `wp13_qwen_live.py:422`.
  - Planner measurements bound to `PLANNER_PROMPT_REVISION` V11.
- **Inventories.** `json_parser_inventory` and `r3_depth_inventory` are still green (tests below).

**F6 (P3): the token-budget guard has almost no headroom.**
- **Measured.** The dev and h200 byte bound leaves 26/45/35 bytes of headroom for the 3-word test prompts: input 4070 B + output 4096 against a slot of 8192.
- **Why it still fits.** Bytes are at least tokens, so V12 does fit the 8192 slot.
- **Gaps.**
  - The guard would reject any longer test prompt.
  - The REPAIR rendering (previous reply + feedback) is not bounded by any test.
  - Real tokenizer count: `not_run` (no tokenizer or model loading allowed).

**F7 (P3): configuration nits.**
- `RequirementPlannerService(primary_repair_attempts: int = 0)` has a source default. The only production construction site (`requirement_runtime.py:324`) passes the configured value, and 0 is the fail-safe "off" value.
  - Literal class: configurable, with a safe default.
  - Suggestion: make it a required keyword.
- The fixture limits `max_excerpt_units=16` and `=8` in `test_missing_object_placement.py` lack the "Test-only" label that the 64 limits carry.

## Scope items

1. **False pass.** No new false pass found.
   - **Negation and quantity outside atomic excerpts:** words left uncovered fail closed (`zw drop no` → `words_uncovered`). Absorption inside one atomic excerpt is the accepted NEG-04 class.
   - **CJK:** `花瓶里不要有水` is 7 characters = 4 units, so one entity or global excerpt is trusted with the negation absorbed. This is the pre-existing unit design (P3 residual, same class).
   - **NFD:** an NFC excerpt against an NFD prompt gives `excerpt_not_found`. NFD Vietnamese inflates the unit count (11 units for 6 words), so it fails closed with lower yield only.
   - **Zero-width and full-width:** zero-width gives `words_uncovered`; full-width over-counts (stricter).
   - **Substring ambiguity** (`black cat`×2, `cat` inside `concatenated`, `red-vase`/`red vase` in one segment): all are ambiguous and therefore rejected. Prose segmentation splits at `;`, so ambiguity is checked per segment, as designed.
   - **Unicode property:** I added a reviewer Hypothesis property using combining marks, full-width, CJK, zero-width and ideographic space. Over 400 examples (83 trusted, 317 untrusted), every trusted requirement span had at most `units` units.
2. **Superset binding.**
   - Holds for negative scope, the keyword/number sense and `validate_complete_graph`.
   - The acceptance label is the exception (F4).
3. **Version migration.**
   - A v2 ledger decoded via `model_validate` or `model_validate_json` becomes `contract_version` 3 with `upgraded_from_version` "2", `needs_review`, and `_trusted` False.
   - An integer `2`, a missing version, a forged marker and an unknown version "4" are all rejected.
   - The stored authorization raises `stored review ledger version requires needs_review`. `reviewed_ledger.require_qwen_failure_proof` and `correction_review_operator` refuse as well.
   - Only `review_bundle_sha256` changed in the pin fixture.
   - Nit: `test_stored_review_legacy_version_never_resolves` parametrizes "v1" and "upgraded" but not a raw "2". It is the same branch.
4. **Repair and budget.**
   - Bound: exactly one repair. The constructor refuses a non-Claude primary, and the provider permits REPAIR only when `repair_attempts>=1`.
   - The `call_id` differs per attempt; MR1 killed the mutant that removed this.
   - Budget: the implementer is right and the brief's premise is wrong. NORMAL and REPAIR each go through `ClaudeCallLedger.reserve`, which enforces the lifetime role and global budget (decision 189). The per-job cap of 3 (decision 236) applies only to the escalation path (`reserve_escalation`), which a Claude primary does not use.
   - No path exceeds either budget. Exhaustion gives PROVIDER_FAILURE and the first ledger stands. `planner_attempts` has at most 3 entries.
5. **Hash scopes.** See F5.
6. **Configuration.**
   - `repair_attempts` is a StrictInt in 0..1 and requires the role to be enabled. It is in 4 profiles, with an override and refusal test at `test_claude_config.py:134`. MR3 killed the mutant that removed the validator.
   - `max_atomic_excerpt_units` is limited to 1..64 (`config.py:3868`), is in every planner profile, and is re-checked by the service at l.435.
   - Nits: F7.
7. **Prompt V12.**
   - It fits under the byte-bound guard (F6).
   - The few-shot texts appear in no registered or e2e prompt file: `git grep` finds them only in the planner, its prompt doc, the design file and the v3 test.
   - Its index defect is F1.

## Coverage table

| Dimension | Result |
|---|---|
| Correctness (coverage, binding, repair) | F1, F2, F3 |
| Edge and failure paths (Unicode, ambiguity, refusal, budget) | clean apart from P3 residuals |
| Security and secrets | clean; nothing touched `.secrets` |
| Evidence binding and hash scopes | F5 |
| Configuration audit | clean apart from F7 nits |
| Lifecycle and cleanup | clean; no services started |
| Tests | F3 test gap, F1 missing illustration test |
| Docs and claims | F2 comment, F4 claim |

## Commands and results

All commands used the canonical `.venv` python with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src`, and `TEMP`/`TMP`/basetemp under `.tmp/planimpl-rev/`. I first asserted that `image_correction` is imported from the worktree `src`.

| Run | Files | Result |
|---|---|---|
| Focused tests, `-n 2`, once | `test_planner_contract_v3`, `test_planner_binding`, `test_requirement_planner`, `test_requirement_ledger`, `test_claude_config`, `test_evidence_hash_scopes`, `test_json_depth`, `test_reviewed_authorizations`, `test_reviewed_authorization_bindings`, `test_auto_reference_off_golden`, `test_requirement_runtime`, `test_prompt_segments`, `test_generation_number_sense`, `test_generation_retrieval_attacks`, `test_missing_object_placement`, `test_wp8_live`, `test_reviewed_ledger_attempt2/5`, `test_planner_wire_schema` | **5225 passed, 1 skipped** (pinned converter unavailable), 474.8 s |
| Inventory and script tests, `-n 2`, once | `test_auto_reference_reader_inventory`, `test_wp10_requalification_script`, `test_wp13_qwen_live`, `test_json_inventory_indirection`, `test_residual_yaml`, `test_reviewed_ledger_attempt3/4/6`, `test_planner_binding_live_fix` | **819 passed** |
| Hypothesis `--hypothesis-profile=explore` | 5 implementer properties (`-k prop`) | 5 passed |
| Reviewer probes | scratch copy | as cited above |

Mutants were run on the scratch copy against the 4 focused files:

| Mutant | Change | Result |
|---|---|---|
| MR1 | drop `:{attempt.value}` from the Claude `call_id` | killed |
| MR2 | remove the complete-but-untrusted repair trigger | **survived** (F3) |
| MR3 | remove the `repair_attempts` enabled-role validator | killed |

`not_run`:
- ruff and mypy: the author ran them; I had no concrete suspicion.
- Live Claude, Qwen and Gemini calls and the real tokenizer count: forbidden by the brief.
- Full suite and CI: worktree rule.
- GPU: out of scope.

Scratch `.tmp/planimpl-rev/` was deleted after the runs. Nothing is left running.

## Handoff

- **Current status:** review complete; RETURN on F1.
- **What was already done:** all 7 scope items checked; focused tests, explore properties, probes and 3 mutants run.
- **What the next agent must do:**
  - Fix F1: renumber the indices and add a test that the illustrations are trusted.
  - Optionally address F2 (PM choice), F3 (one test) and F4/F5/F7 (docs and labels) in the same attempt.
  - Re-review only that delta.
- **What must not be repeated:** the full focused run, the budget analysis, the version-migration probes, and Unicode or ambiguity hunting on unchanged helpers.
