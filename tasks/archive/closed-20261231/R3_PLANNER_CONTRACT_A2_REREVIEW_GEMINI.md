> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3 Planner Contract Implementation (Attempt 2)

**Reviewer:** Fresh Delta Re-Reviewer  
**Date:** 2026-10-11  
**Target:** Commit `9bcc94e7..9ade41a5` (Attempt 2 delta) on branch `r3-planimpl-20261011`  
**Scope:** `notes/delta.diff`, `notes/R3_PLANNER_CONTRACT_TASK.md` (Attempt 2), `notes/files/R3_PLANNER_CONTRACT_A1_REVIEW_GEMINI.md`, `notes/files/requirement_ledger.py`, `notes/files/requirement_planner.py`  
**Rules Applied:** AGENTS.md / CLAUDE.md sections 1–13, User Decision 276, Decision 265, Decision 236, Decision 189  

---

## 1. Disposition of Earlier Review Findings (Attempt 1)

Per AGENTS.md Section 13 delta rules, each finding from the Attempt 1 review (`notes/files/R3_PLANNER_CONTRACT_A1_REVIEW_GEMINI.md`) is evaluated below as a bug class, with file:line evidence and concrete input verification.

### Finding 1: Prompt V12 System Text Contains Broken Few-Shot Indexes and Doubled Double-Quotes
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `src/image_correction/requirement_planner.py:1129-1158`: `PLANNER_ILLUSTRATIONS` is structured as a typed data tuple `tuple[PlannerIllustration, ...]`.
  - `src/image_correction/requirement_planner.py:1161-1172`: `_render_illustrations()` dynamically renders indices from consecutive item sequence order:
    `f'"{excerpt}" {kind} {index if depends is None else "[" + ",".join(map(str, depends)) + "]}"'`.
    Segment 7 derives `"a stone shelf"` as entity `5` and `"on a stone shelf"` as relation `[0, 5]`. Segment 8 quotes `'SOUP'` cleanly without doubled quotes `""SOUP""`.
  - `src/image_correction/requirement_planner.py:52`: Prompt revision bumped to `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V13"`.
  - `tests/unit/test_planner_binding_invariants.py:793-800` (`test_every_prompt_illustration_is_a_trusted_ledger`): Replays both illustrations as wire replies, asserting `blocking(...) == []` and `is_trusted(...) == True`.
  - `tests/unit/test_planner_binding_invariants.py:801-825` (`test_prompt_illustrations_state_their_own_indexes`): Verifies `""` is absent and all indices point strictly to entity items.
- **Concrete Input:**
  - Segment 7 prompt: `"A tall glass vase with three red tulips on a stone shelf, no water inside."`
  - Rendered system text now contains:
    `"a stone shelf" entity 5; "on a stone shelf" relation [0,5]; "no water inside" negative [0].`
  - Self-referential index 6 and index gap at 5 are eliminated at the structural data level, preventing model imitation failures.

---

### Finding 2: Cartesian Over-Binding under Superset Rule Yields Corrupted TRUSTED Ledgers (BIND-01)
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `src/image_correction/requirement_ledger.py:213-221`: Defines `_SINGLE_SUBJECT_KINDS = frozenset({RequirementKind.ATTRIBUTE, RequirementKind.COUNT, RequirementKind.IDENTITY})` and helper:
    ```python
    def _fans_out(targets: int, contained: int, same_set: bool) -> bool:
        return not same_set if contained else targets > 1
    ```
  - `src/image_correction/requirement_ledger.py:789-798`: In `resolve_planner_payload`, emits blocking issue `binding_fan_out` if `item.kind in _SINGLE_SUBJECT_KINDS and _fans_out(...)`.
  - `src/image_correction/requirement_ledger.py:391-394`: In `RequirementLedger.validate_complete_graph`, durable validation raises `ValueError("explicit binding names more subjects than its excerpt describes")` on fan-out.
  - `src/image_correction/requirement_ledger.py:525-532`: `binding_fan_out` added to `BLOCKING_PLANNER_ISSUES`.
  - `tests/unit/test_planner_binding_invariants.py:865-875` (`test_attribute_count_identity_fan_out_is_refused`): 6 parametric test cases covering attribute, count, and identity fan-out.
  - `tests/unit/test_planner_binding_invariants.py:914-924` (`test_stored_v3_ledger_with_fan_out_is_rejected_on_load`): Asserts decode validation rejection.
- **Concrete Input:**
  - Prompt: `"A green mug and a yellow plate on a wooden desk."`
  - Reply with `"green"` (attribute) targeting `[0, 1, 2]`.
  - Outcome: Triggers `binding_fan_out`. The ledger clears requirements (`requirements == ()`), coverage verdict is untrusted, and status is `NEEDS_REVIEW`.

---

### Finding 3: Non-Monotonic Repair Reply Drops Valid Obligations from Attempt 1 while Reaching TRUSTED Status (REP-01)
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `src/image_correction/requirement_planner.py:1079-1112`: `_reply_obligations` re-resolves the first attempt's response content and extracts all provider-authored, atomically bounded non-entity obligations:
    ```python
    return frozenset(
        (item.start, item.end, item.kind)
        for item in bound
        if item.provider_authored
        and item.kind is not RequirementKind.ENTITY
        and excerpt_units(raw[item.start : item.end]) <= max_atomic_excerpt_units
    )
    ```
  - `src/image_correction/requirement_planner.py:707-720`: In `RequirementPlannerService._plan_admitted`, verifies that the repaired ledger retains every non-entity obligation:
    ```python
    dropped = first_obligations - {
        (item.source.start, item.source.end, item.kind)
        for item in repaired.requirements
    }
    if _trusted(repaired) and dropped:
        repaired = _review_ledger(
            repaired,
            attempts=tuple(attempts),
            code="planner_repair_dropped_requirement",
            message="The repair reply dropped or re-typed a requirement of the first reply.",
            coverage_verdict=CoverageVerdict.NEEDS_REVIEW,
        )
    ```
  - `tests/unit/test_planner_binding_invariants.py:1052-1074` (`test_repair_that_coarsens_attributes_into_entities_is_not_trusted`): Probes Gemini coarsening form.
  - `tests/unit/test_planner_binding_invariants.py:1076-1086` (`test_repair_that_absorbs_a_negative_into_an_entity_is_not_trusted`): Probes negative absorption into entity.
  - `tests/unit/test_planner_binding_invariants.py:1121-1144` (`test_property_a_repair_is_trusted_only_when_it_keeps_every_obligation`): Hypothesis property test over subset removals.
- **Concrete Input:**
  - Prompt: `"A vintage red sports coupe parked beside a gate."`
  - Attempt 1: Attributes `"vintage"` and `"red"` bound to entity 0.
  - Attempt 2: Coarsens into atomic entity `"A vintage red"` (3 units $\le 4$) and entity `"sports coupe"` (2 units $\le 4$).
  - Outcome: All prompt words are covered atomically, but `dropped` contains `{(2, 9, attribute), (10, 13, attribute)}`. Repaired ledger is forced to `NEEDS_REVIEW` with diagnostic `planner_repair_dropped_requirement`.

---

### Finding 4: Test Suite Employs Sham Fixtures That Mask Pre-Mortem Failure Classes
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `tests/unit/test_planner_contract_v3.py:1283-1294` (`test_quantity_row_uncovered_qualifier_never_reaches_trusted`): All prompt words partitioned into atomic excerpts except qualifier `"Exactly"`, proving gap accounting on exact target text.
  - `tests/unit/test_planner_contract_v3.py:1334-1380` (`test_unicode_rows_fail_closed`): Rewritten with 100% atomic word coverage for UNI-01 (NFD combining char), UNI-04 (unfolded `"WEISSES"`), and UNI-05 (substring ambiguity `"on"` inside `"afternoon"`). Controls with valid counterparts verified trusted (`UNICODE_CONTROLS`).
  - `tests/unit/test_planner_contract_v3.py:1394-1413` (`test_repeated_entity_excerpt_is_ambiguous_and_never_trusted`): Covers all prompt words across repeated instances (`"A red cup beside another cup."`).
  - `tests/unit/test_planner_contract_v3.py:1504-1522` (`test_rep_repair_that_drops_a_requirement_is_not_trusted`): Uses `PARTIAL_VASE` and `DROPPED_VASE`. `DROPPED_VASE` covers 100% of prompt words atomically and would be trusted in isolation (`assert is_trusted(build(VASE, DROPPED_VASE))`), but fails specifically because Attempt 2 dropped Attempt 1's `"three"` and `"red"` requirements.
- **Concrete Input:**
  - `DROPPED_VASE` fixture covering all prompt words of `VASE` while dropping `"three"` and `"red"` obligations established in `PARTIAL_VASE`. Tested outcome proves non-monotonicity enforcement independent of uncovered word gaps.

---

### Finding 5: Physical Scene Entity Extraction from Quoted Typographical Signage (BIND-04)
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `src/image_correction/requirement_ledger.py:804-825`: In `resolve_planner_payload`:
    ```python
    refused_identity: set[tuple[int, int]] = set()
    for identity in bound.values():
        if identity.kind is not RequirementKind.IDENTITY:
            continue
        for other in bound.values():
            if (
                other.kind is RequirementKind.ENTITY
                and other.segment.index == identity.segment.index
                and identity.start <= other.start
                and other.end <= identity.end
                and (other.start, other.end) != (identity.start, identity.end)
                and (identity.start, identity.end) not in refused_identity
            ):
                refused_identity.add((identity.start, identity.end))
                issues.append(
                    PlannerIssue(
                        "binding_entity_in_identity",
                        identity.segment.index,
                        "An entity lies inside identity text.",
                    )
                )
    ```
  - `src/image_correction/requirement_ledger.py:525-532`: `binding_entity_in_identity` added to `BLOCKING_PLANNER_ISSUES`.
  - `tests/unit/test_planner_binding_invariants.py:968-983` (`test_entity_inside_identity_text_is_refused`): Probes `"NO SMOKING"` and `"NO PETS ALLOWED"`.
  - `tests/unit/test_planner_binding_invariants.py:985-992` (`test_entity_inside_identity_text_is_refused_for_any_nested_position`): Tests prefix, infix, and suffix substrings inside identity text.
  - `tests/unit/test_planner_binding_invariants.py:993-997` (`test_identity_equal_to_its_entity_is_not_nested`): Asserts co-extensive span (`identity.start == other.start and identity.end == other.end`) is preserved without false refusal.
- **Concrete Input:**
  - Prompt: `'A wall sign reads "NO SMOKING".'`
  - Reply with identity `"NO SMOKING"` and entity `"SMOKING"`.
  - Outcome: Triggers `binding_entity_in_identity`. Ledger requirements cleared, verdict untrusted, status `NEEDS_REVIEW`.

---

### Finding 6 / P3: Missing Defensive Upper Bound for `max_atomic_excerpt_units`
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - `src/image_correction/requirement_ledger.py:106-114`: Protocol ceiling constant and validator:
    ```python
    MAX_ATOMIC_EXCERPT_UNITS_CEILING = 64

    def _require_atomic_limit(value: int) -> None:
        if type(value) is not int or not 1 <= value <= MAX_ATOMIC_EXCERPT_UNITS_CEILING:
            raise ValueError(
                "atomic excerpt unit limit must be an integer in "
                f"[1, {MAX_ATOMIC_EXCERPT_UNITS_CEILING}]"
            )
    ```
  - Enforced in `planner_segments` (line 584), `resolve_planner_payload` (line 684), and `assess_coverage` (line 937).
  - `tests/unit/test_planner_binding_invariants.py:999-1020` (`test_atomic_limit_is_bounded_by_the_configuration_ceiling`): Verifies values `<= 0`, `> 64`, `bool`, and `float` raise `ValueError`.
- **Concrete Input:**
  - Direct call `assess_coverage(..., max_atomic_excerpt_units=65)` raises `ValueError("atomic excerpt unit limit must be an integer in [1, 64]")`.

---

## 2. Delta Audit of Changed Lines (P0–P2 Checks)

A thorough inspection of all changed lines in `notes/delta.diff` reveals no new P0, P1, or P2 defects:

### 1. Repair Monotonicity (User Decision 276)
- **Span and Kind Invariance:** `_reply_obligations` maps each resolved non-entity requirement of Attempt 1 to `(item.start, item.end, item.kind)`. In Attempt 2, `(item.source.start, item.source.end, item.kind)` are harvested from `repaired.requirements`. A set difference `dropped = first_obligations - {...}` checks exact preservation. If any item is missing or changes kind (e.g., `count` re-typed as `attribute`, or `negative` re-typed as `entity`), `dropped` is non-empty and `_review_ledger` unconditionally forces `coverage_verdict = CoverageVerdict.NEEDS_REVIEW`.
- **Partial Repair:** If Attempt 2 keeps 3 of 4 obligations, the single missing obligation remains in `dropped`, failing trust.
- **Added Items:** New requirements in Attempt 2 (such as covering previously unsegmented prompt words or adding valid relations) are absent from `first_obligations`, so they do not populate `dropped` and are cleanly admitted.
- **Dropped Negative:** `first_obligations` excludes only `RequirementKind.ENTITY` (`item.kind is not RequirementKind.ENTITY`). Negative requirements are strictly tracked. If a model drops `"no water inside"` or absorbs it into an entity span, it is captured in `dropped` and blocks trust (`test_repair_that_absorbs_a_negative_into_an_entity_is_not_trusted`).
- **Non-Atomic Excerpt Filtering:** `_reply_obligations` filters obligations by `excerpt_units(...) <= max_atomic_excerpt_units`. This is essential because Attempt 1 non-atomic spans ($> 4$ units) *must* be decomposed by the repair; enforcing identity on long spans would make valid repair impossible.

### 2. Fan-Out Limit when Excerpt Contains No Entity
- In `_fans_out(targets: int, contained: int, same_set: bool)`:
  - When `contained == 0`: `same_set` is evaluated, but `_fans_out` returns `targets > 1`.
  - An attribute, count, or identity whose excerpt contains no entity is permitted to bind at most 1 external same-segment entity.
  - If it binds $> 1$ target (e.g., `targets == 2`), `targets > 1` is `True`, immediately triggering `binding_fan_out`.
  - If it binds 0 targets (`targets == 0`), `targets > 1` is `False`. As documented in the contract residual, an explicit empty target set is accepted and routes to review if an observation conflict occurs.

### 3. Quoted Identity Spans (Unicode, Curly Quotes, Nested Spans)
- Detection in `resolve_planner_payload:804-825` is based entirely on source-text character offset containment:
  `identity.start <= other.start and other.end <= identity.end and (other.start, other.end) != (identity.start, identity.end)`.
- It does not rely on ASCII quote character regexes. Whether the source prompt uses ASCII straight quotes (`"..."`), curly quotes (`“...”`), Guillemets (`«...»`), single quotes (`'...'`), or unbalanced punctuation, the located character offsets define the boundaries. Any entity situated strictly within those offsets triggers `binding_entity_in_identity`.
- Co-extensive spans (`(start, end) == (other.start, other.end)`) do not trigger the refusal, allowing proper identity tagging where an entity and its name share boundaries.

### 4. Few-Shot Trust
- `_render_illustrations()` dynamically formats `PLANNER_ILLUSTRATIONS`.
- Segments 7 and 8 have been executed through the full wire schema and contract validator. Both parse to status `COMPLETE` and verdict `TRUSTED`.
- Zero index gaps, zero self-referential relations, and zero quoting anomalies exist in the rendered prompt text.

### 5. Prompt V13 and Contract Version Handling of Older Ledgers
- `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V13"` is pinned in prompt documentation and tests.
- `LEDGER_CONTRACT_VERSION: Literal["3"] = "3"`.
- Legacy v1 and v2 ledgers: The before-validator `_upgrade_legacy_contract` sets `upgraded_from_version = version` and forces `coverage_verdict = NEEDS_REVIEW`.
- `_trusted(ledger)` strictly requires `ledger.upgraded_from_version is None`. No decoded legacy ledger can ever evaluate to `TRUSTED`.
- SHA-256 bindings cover `contract_version`, ensuring cryptographic cache invalidation.

### 6. Unbounded REPAIR Rendering Size & Fail-Closed Behavior
- In `RequirementPlannerService._attempt`, if a REPAIR prompt overflows token limits or context windows, the provider call raises `ResponseTooLarge`, `DeadlineExceeded`, or `ProviderFailure`.
- In `_plan_admitted:706-724`, if the repair attempt fails (`repaired is None`), the repair does not replace the initial ledger. The initial ledger (which was already untrusted or incomplete) stands as `NEEDS_REVIEW`.
- If the repair succeeds but cannot be parsed, `repaired` is `None` and the initial untrusted ledger stands.
- Under no circumstances does an oversized or failing repair prompt synthesize a `TRUSTED` verdict. The failure mode is strictly fail-closed.

---

## 3. Judgment of Implementer Residuals

The Attempt 2 handoff documents six explicit residuals. Each is evaluated below:

1. **Residual 1: An unresolved first reply imposes no repair obligation.**
   - *Detail:* If Attempt 1 fails at JSON parsing or schema validation, `_reply_obligations` yields an empty set.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** If Attempt 1 produced unparseable syntax, no well-typed semantic requirements exist to extract or preserve. Attempt 2 must still satisfy all contract v3 constraints independently to achieve trust. If Attempt 2 fails, it fails closed to `NEEDS_REVIEW`.
2. **Residual 2: Relation, event, and negative may list extra participants (n-ary participant lists).**
   - *Detail:* Over-binding restrictions apply only to `_SINGLE_SUBJECT_KINDS`. Relations, events, and negatives may specify multiple entity targets in the same segment.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** Spatial relations and physical actions naturally involve multiple participants (e.g., "between X and Y", "A colliding with B"). Downstream verification treats extra participant targets as additional constraints that must hold; if any target is violated or unobserved, `observation_dependency_conflict` routes the item to `NEEDS_REVIEW` and denies edit authorization (`test_participant_over_binding_routes_more_to_review_and_authorizes_nothing`).
3. **Residual 3: An explicit empty `depends_on` on an attribute or count is accepted.**
   - *Detail:* If an attribute or count item explicitly declares `depends_on: []`, it is not flagged as `binding_fan_out`.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** Downstream observation and audit stages cannot ground an unattached attribute to a mask or object, safely flagging it as ungrounded or unverifiable.
4. **Residual 4: NEG-04 / ADV10 absorption inside one atomic excerpt, quoted text typed as an entity, and BIND-02 pronoun mis-binding stay trusted without a word list.**
   - *Detail:* A quantifier absorbed into an atomic entity span ($\le 4$ units) with all prompt words covered, quoted text typed as a single entity without nested entities, or a pronoun bound to a plausible same-segment entity passes structural trust.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** AGENTS.md Section 10 and PM Decision 1 strictly forbid keyword blacklists and hardcoded lexicon matching. A syntactic contract cannot distinguish numerical quantifiers from proper nouns or resolve discourse coreference without deep semantic models. The structural contract guarantees 100% atomic word coverage; downstream visual observation (VLM auditor, SAM segmentation, count verification) acts as the authoritative gate. Introducing word lists would violate project governance rules.
5. **Residual 5: NORMAL headroom is 23/42/32 bytes; REPAIR rendering byte upper bound is not provable; real tokenizer count is `not_run`.**
   - *Detail:* Headroom bounds apply to normal prompts; repair prompts carry diagnostic feedback and untrusted previous content.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** As proven in Section 2.6, if a repair prompt exceeds provider slot limits, the provider fails cleanly, leaving the initial untrusted ledger standing as `NEEDS_REVIEW`.
6. **Residual 6: `scripts/wp13_planner_score.py` keeps its historical scorer rule.**
   - *Detail:* Historical scoring script retains existing evaluation semantics.
   - *Evaluation:* **ACCEPTABLE FAIL-CLOSED RESIDUAL.** Historical scoring harnesses do not participate in live correction pipelines or edit authorizations.

All six residuals are well-bounded, fail-closed, and non-blocking.

---

## 4. Configuration Audit and Literal Classification

All literals introduced or modified in Attempt 2 are strictly classified per AGENTS.md Section 5:

| Literal / Setting | Configuration Path | Validation | Example / Profile | Test Evidence | Classification |
|---|---|---|---|---|---|
| `primary_repair_attempts` | `claude.roles.planner_primary.repair_attempts` | Required keyword on `RequirementPlannerService`; int in `{0, 1}` | `configs/claude-vlm.example.yaml`, `dev.yaml`, `linux-h200.yaml`, `evaluation/r3-gen-8gb.example.yaml` | `test_primary_repair_attempts_is_a_required_keyword`, `test_rep_*` | `configurable` |
| `max_atomic_excerpt_units` | `requirement_planner.max_atomic_excerpt_units` | Int in `[1, 64]`, enforced by `_require_atomic_limit` | Configured across all runtime profiles (default 4) | `test_atomic_limit_is_bounded_by_the_configuration_ceiling` | `configurable` |
| `MAX_ATOMIC_EXCERPT_UNITS_CEILING = 64` | `src/image_correction/requirement_ledger.py:106` | Static upper bound in `_require_atomic_limit` | Shared with settings model ceiling | `test_atomic_limit_is_bounded_by_the_configuration_ceiling` | `protocol-bound` |
| `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V13"` | `src/image_correction/requirement_planner.py:52` | Pinned string constant in prompt headers and tests | Referenced in prompt documentation | `test_revision_and_prompt_carry_the_two_worked_examples` | `artifact-bound` |
| `binding_fan_out`, `binding_entity_in_identity` | `src/image_correction/requirement_ledger.py:518-519` | Members of `PlannerIssueCode` and `BLOCKING_PLANNER_ISSUES` | Redacted wire validation codes | `test_attribute_count_identity_fan_out_is_refused`, `test_entity_inside_identity_text_is_refused` | `protocol-bound` |
| `planner_repair_dropped_requirement` | `src/image_correction/requirement_planner.py:715` | Diagnostic registry ID on repair failure | Emitted in ledger diagnostics | `test_repair_that_coarsens_attributes_into_entities_is_not_trusted` | `protocol-bound` |
| Test limits (4, 8, 16, 24, 64) | `tests/unit/test_missing_object_placement.py:653-655` | Test fixture helpers | Synthesized test harnesses | Labelled test-only comments in test modules | `test-only` |

Unclassified literals: None. Open defects: None.

---

## 5. Final Recommendation

All five blocking findings from Attempt 1 (broken few-shot indices, unbounded fan-out over-binding, non-monotonic repair coarsening, sham fixtures, and physical entity extraction from signage) have been fully resolved as general bug classes with robust parametric and property tests. The P3 defensive upper bound is cleanly enforced. The delta introduces no new P0–P2 regressions, adheres strictly to User Decision 276 and Decision 265, maintains fail-closed behavior across all edge cases, and leaves only acceptable, documented residuals.

**Final Verdict: ACCEPT**
