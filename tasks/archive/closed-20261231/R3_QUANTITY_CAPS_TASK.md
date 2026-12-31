> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUANTITY-CAPS, phase 1: quantity-rule audit (read-only)

Agent `sonnet-qcaps` (Claude Sonnet 5.5, high effort). Worktree `r3-qcaps` at `2b710015`. Trigger: decision 278 ("no limit on quantities; the user decides how many; a system that blocks it is not OK"). Requirements cited: R-190, R-193 to R-195, R-221, R-225, R-233, R-235, R-056, R-180. No source edit, no git write, no test or mutant run (phase 1 is an audit); one pure-Python probe of the count grammar, run through the limiter.

Research evidence (code inspection and one probe; no external source needed):

| Source (version) | Raw/summary | Finding | Evidence class |
|---|---|---|---|
| `observation_audit.py` @2b710015, probe `trusted_count` via `test_slot.py`, import origin asserted = this worktree | raw output | `seven`/`twelve`/`13`/`999 mugs` -> 7/12/13/999; `thirteen mugs`, `1000 mugs`, `twenty-one mugs`, `twenty one mugs` -> `None`; ordinal `a twelfth mug`, `a 12th mug`, `a fourth mug`, `a 4th mug` -> 12/12/4/4; `a thirteenth mug`, `a 13th mug`, `a 15th mug`, `a twenty-first mug` -> `None` | experiment |
| code at the file:line cited per row | code reading | each row below | code inspection |

Legend. Class: PC product-cap, CAP capability, FEA feasibility, PRO protocol-bound, COST cost-budget. Named: **N** = the outcome names the limit (reason code or message); **S** = silent or misleading (generic code, truncation, or wrong reason).
"Profiles" = dev / linux-h200 / r3-gen-8gb.example / services/correction.example / external-qwen.example.

## 1. Rule table

### 1a. AUTO-ADD (add N objects) and count grammar

| ID | Rule (file:line) | Config key and profile values | Behaviour | Class | Evidence | Named | Proposed change |
|---|---|---|---|---|---|---|---|
| A1 | `automatic_placement.py:335` `len(boxes) > limits.max_placements` | `automatic_add.max_placements` ge1 le8 (`config.py:5198`); 3 / 3 / 3 / 3 / unset | refusal `automatic_add_count_above_cap` | PC | decision 273 provisional; R-195 "count capped by a validated configuration setting"; superseded by decision 278 | N (code only, no number) | Remove field and check; keep area/aspect/overlap as the real limits. Amend R-195. |
| A2 | `observation_audit.py:3342` `to_add > max_added_instances` -> `placement_count_exceeds_limit`; `config.py:6146` | `placement_planning.max_added_instances` ge1 le8; 3 / 3 / 3 / 3 / 2; cross-check `config.py:7070` | refusal (maps to A1 reason) | PC | same as A1 | N | Remove as a user-facing cap; keep only the reply ceiling A3 as a documented protocol bound, with a named reason. |
| A3 | `observation_audit.py:853` `MAX_ADDED_INSTANCES = 8`, schema `maxItems` `:2976`, reply model `:3123`, prompt `max_new_objects` `:3040` | wire constant, not in config | VLM reply with more than the bound fails parse -> one schema repair -> generic `automatic_add_proposal_invalid`; the prompt also tells the VLM to propose at most the cap | PC (presented as wire constant) | decision 278; no source for 8 | S | Replace by a protocol ceiling set well above realistic asks (value to be chosen from the reply size budget, see Q2), and map overflow to a named `automatic_add_reply_bounds` reason. |
| A4 | `observation_audit.py:897` `_ORDINAL_WORDS` second..twelfth, 2nd..12th; `config.py:5206` comment "2nd..12th within max_placements" | none | `thirteenth`, `13th`, `15th`, `twenty-first` -> `trusted_count` None (probe) -> `count_unestablished` or `modifier_uncertified` | PC | decision 278 (N1 ordinal cap named for removal) | S (wrong reason: "unestablished") | Generate the ordinal grammar (words to hundredth plus compounds, and suffix forms 1st/2nd/3rd/4th/11th-13th/21st...) instead of a table. |
| A5 | `observation_audit.py:878` `_NUMBER_WORDS` one..twelve; `_QUANTITY_WORDS` `:959` marks 13..90, hundred, dozen as quantity but unparseable; `_COUNT_TEXT` `:1058` has no hyphen | none | `thirteen mugs`, `twenty-one mugs`, `twenty one mugs` -> None (probe) -> `count_unestablished` | PC | decision 278 | S | Cardinal words to 999 including hyphen compounds (narrow alphabet exception), same bound as digits. |
| A6 | `observation_audit.py:1059` `_CARDINAL_DIGITS = [1-9][0-9]{0,2}` | none | `1000 mugs` -> None (probe) -> `count_unestablished` | PRO (parser bound) | no source; harmless if named | S | Keep 999 as a documented parser bound, give it its own named reason (`automatic_add_count_beyond_grammar`). Feasibility refuses it long before 1000 anyway. |
| A7 | `observation_audit.py:849` `MAX_EXISTING_INSTANCES = 16`; reply `visible_count` 0..16 (`:3064-3127`) | none | an ordinal request needs `visible_count == n-1` (`automatic_placement.py:463`); n >= 18 cannot be expressed; overflow -> generic `automatic_add_proposal_invalid` | PRO | no source; scene-size heuristic | S | Raise with A3 and name the overflow (`automatic_add_reply_bounds`). |
| A8 | `observation_audit.py` `MAX_KEEP_BOXES = 8`, `MAX_SCENE_OBJECTS = 8` | none | reply overflow -> generic `automatic_add_proposal_invalid` | PRO | no source | S | Name the overflow; they bound context, not the user's count. Keep unless Q2 sets a different reply budget. |
| A9 | `observation_audit.py:2837` `MAX_KEEP_ITEMS = 16`, `MAX_FORBIDDEN_ITEMS = 16` | none | `context_limit_exceeded` | PRO | no source | N | None; message may name the count and limit. |
| A10 | `observation_audit.py:2817` `max_placements_per_audit` (ge1 le1, every profile = 1) and `:2821` `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` | `placement_planning.max_placements_per_audit` = 1 everywhere | "add a mug and a plate" -> `limit_exceeded` / `placement_target_ambiguous`, goes to review | CAP (a lexicon-free parser cannot prove two distinct nouns) | invariant I1 (N068 S9), architecture.md:65 | S (generic `target_ambiguous`) | Keep, but the message must say "one object kind per audit; N kinds requested". Open question Q1. |
| A11 | `observation_audit.py:844` `MAX_PLACEMENT_GROUPS = 8` | none | schema bound on groups in a reply | PRO | no source | S | Follows A10; unreachable while A10 = 1. |
| A12 | `automatic_placement.py:182` `AutomaticPlacementRecord.boxes max_length=8` | none | a 9th box makes the record invalid | PC (in effect) | decision 278 | S | Raise together with A3; the record must hold as many boxes as A3 allows. |
| A13 | `observation_audit.py:486` and `auto_reference_synthesis.py:447` `[:MAX_PRESERVE_ITEMS]` (6) | `MAX_PRESERVE_ITEMS = 6` (`:55`) | SATISFIED requirements are truncated to 6 when building the "preserve" instruction; no record of the dropped ones | PC | no source found | **S (silent clamp)** | Either keep all (bounded by prompt budget) or record `preserve_truncated: k of n` in evidence and put the bound under a prompt-budget rule. |
| A14 | `automatic_placement.py:463` ordinal needs `visible_count == required_total - 1` | none | `automatic_add_ordinal_count_mismatch` | FEA | R-193/R-195 | N | None. |
| A15 | `automatic_placement.py:346-354`, `observation_audit.py` `validate_placement` (size, protected-region contact, relation, occlusion, scale ratio) | `automatic_add.min/max_area_fraction`, `min/max_aspect`, `placement_planning.*` thresholds | `automatic_add_area_out_of_range`, `_aspect_out_of_range`, `_boxes_overlap`, `placement_size_out_of_bounds`, `_touches_protected`, `_occlusion_exceeded`, `_scale_implausible` | FEA | R-193/R-195, decision 278 allows it | N | Keep; add requested n and the number that fit to the message ("room for 4 of 7"). |
| A16 | `automatic_placement.py:368-394` `_total_established` | none | `automatic_add_count_unquantified` when no trusted count or singular determiner | FEA | R-195 | N | None. |
| A17 | `observation_audit.py:52-55` `MAX_EVIDENCE_CHARACTERS`, `MAX_INSTRUCTION_CHARACTERS` 400, `MAX_TARGET_CHARACTERS` 80, `_NOMINAL_MAX_WORDS = 5` | none | bound on reply text and on the noun phrase; overflow behaviour not traced | CAP / PRO | no source | S (not traced) | Phase 2 traces the code path and names it. |

### 1b. Edit rounds

| ID | Rule | Config / values | Behaviour | Class | Evidence | Named | Proposed change |
|---|---|---|---|---|---|---|---|
| E1 | `correction_runtime.py:1846` request `max_edit_rounds` > deployment | `execution.max_edit_rounds` default 1, ge1 (`config.py:5033`); `generation_correction.max_edit_rounds` le100 | refusal "request edit rounds exceed deployment policy" | COST | DATA_MODEL.md:26 | N (no numbers) | Add requested and allowed numbers to the message. |
| E2 | `candidate_coordinator.py:1514,1518`; `correction_review_operator.py:1327-1330,1905` `ordered[:max_edit_rounds]` | same; `config.py:7394` requires `max_edit_rounds >= len(ordered)` | silent slice of the route list | COST | none | **S (silent clamp)**, unreachable in a validated profile | Replace the slice with a failure or a recorded `routes_dropped` entry. |
| E3 | `contracts.py:87-90` `max_edit_rounds` le100, `max_reference_images` le1000, `max_extra_vlm_calls` le100 | policy defaults 1 / 8 / 1 | schema validation | PRO | contracts | N (pydantic) | None. |

### 1c. Output images (n)

| ID | Rule | Config / values | Behaviour | Class | Evidence | Named | Proposed change |
|---|---|---|---|---|---|---|---|
| G1 | `generation_registry.py:397` `resolve_count`: `n > n.max` -> `ProductCountError("n_exceeds_profile_limit")`; `generation_pipeline.py:1318-1340` re-raises with code only | `generation_pipeline.n.default/max`: dev 2/4, r3-gen-8gb 2/4, qwen and sglang examples 2/4, linux-h200 `max` 8 (`:1163`) | HTTP 400, the requested/limit values are dropped at the pipeline boundary | PC (R-221: "no fixed product maximum; profile limit from VRAM, deadline, queue"; R-233: dev 4 provisional) | R-221 contradicted-status, R-233 | N (code), limit value lost | Keep as a capability limit derived from VRAM/deadline/queue (not a product number), and carry `requested` and `limit` into the response. Open question Q3. |
| G2 | `GenerationSettings.max_n` le8 (`config.py`); `generation_registry.py:418` `plan_generation_calls` | profile `max_n` | larger n is split into calls of at most `max_n` | CAP (worker batch, `editor_worker_protocol.MAX_BATCH_ITEMS`; comment "not a product maximum") | R-221 | N | None. |
| G3 | `generation_registry.py:44` `PRODUCT_N_SANITY_BOUND = 64` | none | upper sanity bound on n | PRO | none | N | Keep; name it in the message. |
| G4 | `images_edit_endpoint.py:361` `n != "1"` -> `n_unsupported` | none | refusal | CAP (one image per Images Edit call) | R-221 | N (field only) | Name the limit ("this edit service returns 1 image per call"). Open question Q4. |
| G5 | `image_generation.py:392 normalize_generation`: `invalid_prompt`, `size_geometry_unsupported`, `inference_setting_out_of_bounds` | profile bounds | generic codes without the value or the bound | CAP | R-221 "precise reason" | S | Add `field`, `requested`, `limit` to the error detail. |

### 1d. Reference images

| ID | Rule | Config / values | Behaviour | Class | Evidence | Named | Proposed change |
|---|---|---|---|---|---|---|---|
| R1 | `contracts.py:90` `CorrectionPolicy.max_reference_images` default 8 | policy default | application budget | COST | DATA_MODEL.md:27 "configurable application budget, not a vendor limit" | N | None. |
| R2 | route `max_reference_images` (`config.py:3075` le64; `QWEN21_MAX_REFERENCE_IMAGES = 9` `:305`); `editor_contracts.py:706` `REFERENCE_LIMIT_EXCEEDED`; `images_edit_endpoint.py:393`; `correction_production.py:814` returns False | per route: Qwen 9, FLUX 4, H200 10 | refusal by capability; `correction_production.py:814` returns a plain refusal | CAP | R-056, R-180, R-235 | N (editor, endpoint); S at `correction_production.py:814` | Name the limit at `:814`. |
| R3 | `auto_references.py:404-406` `cap = min(policy.max_reference_images, route_max, total_reference_limit)` | `total_reference_limit` dev 4 / 2, H200 10; `per_keyword_max_references` 1 to 3 | lowest-scoring keywords dropped | COST | R-225 | N (`dropped_by_cap`, `dropped_by_route_cap` recorded) | None. |
| R4 | `auto_reference` `max_keywords` le256 (`config.py:4742`) | profile | retrieval fan-out | COST | R-225 | N | None. |
| R5 | `generation_correction.max_reference_images` le64, `generation_enhancement.max_reference_images` le32 | profile | schema bound | CAP | none | N (pydantic) | None. |

### 1e. Prompt, image size, planner

| ID | Rule | Config / values | Behaviour | Class | Evidence | Named | Proposed change |
|---|---|---|---|---|---|---|---|
| P1 | `contracts.py:173,177` prompts max 65_536 characters; `GenerationAdmissionSettings.max_prompt_characters` le65_536 | profile | HTTP 413 | PRO | R-190 | N | None. |
| P2 | editor `max_prompt_characters` 16_384 (`config.py:2066`), `max_prompt_tokens` (RoPE bound); `images_edit_endpoint.py` `prompt_too_large` | profile | refusal | CAP | model cards | N (no number) | Add the limit to the message. |
| P3 | `generation_prompt_budget.py:271` Gemini character budget -> `PROMPT_TOO_LONG_CODE` "the prompt exceeds the generator budget" | tokens-per-character factor, limit | refusal | CAP | R-170 | N (no number) | Add counted and limit values. |
| P4 | `max_image_bytes` (16 MiB), `max_image_pixels` | profile | refusal | PRO | none | not traced | Phase 2 confirms the message. |
| P5 | `source_max_side` 1536, `source_max_pixels` 1_048_576, `FLUX_REFERENCE_MAX_PIXELS`; `correction_pipeline.py:918,1935` `_exceeds_resolution` -> `RESOLUTION_UNSUPPORTED` on a composite route | profile | named refusal on a composite route; non-composite routes not traced for silent downscale | CAP | R-203, decision 35 | N on composite; not traced otherwise | Phase 2 traces whether a non-composite route downscales silently. |
| L1 | `requirement_ledger.py:36-37` `MAX_LEDGER_REQUIREMENTS = 512`, `MAX_LEDGER_TEXT = 4_096`; `planner_wire_schema.py:121` ValueError | none | the planner schema refuses more than 512 indices with a plain `ValueError`; no named path found in `requirement_planner.py` | PRO | none | S | Name the overflow reason; not a realistic user count. |

### 1f. Cost budgets (not user quantities; listed for completeness)

| ID | Rule | Class | Named | Note |
|---|---|---|---|---|
| C1 | `max_extra_vlm_calls` (default 1, le100), `max_schema_repairs` 0..1, `generator_busy_retries` | COST | N | none |
| C2 | R-094 Haiku at most 60 successful calls, R-096 at most 40 Gemini calls, R-170 stop after 20 API errors | COST | N | none |
| C3 | R-174 at most 300 images / 600 MB for E2E reference download | COST | N | none |

Totals (39 rows): **PC 8** (A1, A2, A3, A4, A5, A12, A13, G1), **CAP 10** (A10, A17, G2, G4, G5, R2, R5, P2, P3, P5), **FEA 3** (A14, A15, A16), **PRO 10** (A6, A7, A8, A9, A11, E3, G3, P1, P4, L1), **COST 8** (E1, E2, R1, R3, R4, C1, C2, C3). A17 is listed once, under CAP.

Silent or misleading outcomes: A3, A4, A5, A6, A7, A8, A10, A11, A12, A13, A17, E2, G5, R2 (`correction_production.py:814`), L1. Silent clamps proper (truncation without a record): **A13** (preserve list cut to 6) and **E2** (route list sliced; guarded by `config.py:7394`, so unreachable in a validated profile).

## 2. Proposed phase-2 change list (ordered by user impact)

1. Remove `automatic_add.max_placements` (A1) and the check at `automatic_placement.py:335`, `_PLACEMENT_CODE_REASONS[COUNT_EXCEEDS_LIMIT]` (`:130`), `REASON_COUNT_ABOVE_CAP`, the cross-check at `config.py:7070`, and the field from all five profiles' `automatic_add` blocks. "Add a fourth mug" and "add 7 mugs" are then limited only by A15.
2. Replace `placement_planning.max_added_instances` (A2/A3) by one documented protocol ceiling for the VLM reply (`MAX_ADDED_INSTANCES` raised, see Q2), drop the user-facing config key, and drop `max_new_objects` from the prompt payload or set it to the requested n. Raise `AutomaticPlacementRecord.boxes max_length` (A12) to the same ceiling.
3. Generate the number grammar (A4, A5, A6): cardinal words 1..999 including hyphen compounds, ordinals to 999 (words and suffix forms), digits as today. Add a named reason for text beyond the grammar. Raise `MAX_EXISTING_INSTANCES` with it (A7) so "a fifteenth mug" can state `visible_count = 14`.
4. Give reply-bound overflow a named reason (`automatic_add_reply_bounds`, with field and limit) for A3, A7, A8, A11, instead of the generic `automatic_add_proposal_invalid`. Register it in the R-190 reason grammar.
5. Make feasibility messages quantitative (A15): requested n, how many boxes fit, which check failed ("room for 4 of 7 non-overlapping boxes").
6. Make A10's message name the limit ("one object kind per audit; 2 kinds requested").
7. Carry `requested` and `limit` through G1 and G5, name the limit in G4, P2, P3, R2 (`correction_production.py:814`), E1.
8. Remove the silent clamps: A13 (record or keep all) and E2 (fail or record).
9. Amend R-195 ("count capped by a validated configuration setting"), the `AutomaticAddSettings` docstring (`config.py:5206`), `config.py` ordinal comment, `docs/architecture.md`, `docs/note/R3-auto-add.md`, N056, N068 (S-rows touching `max_placements_per_audit`), `prompts/README.md:28`, and the profile examples.
10. Tests: non-default override tests are replaced by property tests that the grammar accepts every n in 1..999 in all forms and that the only refusals are A15 or the named bounds (Hypothesis, per decision 130); remove tests that assert `automatic_add_count_above_cap` (`tests/unit/test_automatic_add_*.py`, `test_missing_object_placement.py`, `test_reviewed_placement_*.py`, `test_wp8_grounding.py`, `test_auto_reference_config.py`, `reviewed_placement_fixtures.py`).

## 3. Stale evidence scopes (reasoned from code; not verified by a hash recomputation)

- Config hash and policy hash of every profile touched: dev, linux-h200, r3-gen-8gb.example, services/correction.example, external-qwen.example (removal of `max_placements`, `max_added_instances`).
- Stored `AutomaticPlacementRecord` artifacts: the record embeds the frozen `limits: AutomaticAddSettings` (`automatic_placement.py:188`) and the registry compares them with the live config, so any change of `AutomaticAddSettings` stales every stored automatic placement record and the evidence derived from it.
- C2 placement-planning evidence and the `placement_semantic_guard` binding: the reply schema (`maxItems`), the prompt payload (`max_new_objects`) and the reason-code set change, so planning evidence minted before phase 2 does not re-derive (reasoned; check which hashes include the schema).
- Qualification manifests and R3 reports that bind a profile config hash (`tasks/reports/**`, E2E evidence) and the R-190 reason-grammar registration.
- Not staled: generation `n` handling (G1/G5 change the response body only), edit-round messages.

## 4. Open questions for the user (recommendations)

- **Q1 (A10, ambiguous class).** Is "add a mug and a plate" a capability limit of the lexicon-free parser (keep, name it) or a limit to lift? Recommendation: keep as a named capability; send to review with "N kinds requested, 1 supported". Lifting it is a separate, larger task.
- **Q2 (A3).** What ceiling for the VLM reply box count? The real capacity of Qwen3.5-2B to place N non-overlapping boxes is unmeasured. Recommendation: protocol ceiling 64 in the schema; feasibility decides the rest; measure Qwen3.5-2B in the R3 E2E run and record the observed failure point rather than pre-setting it.
- **Q3 (G1).** Is the dev generation `n.max` 4 a limit to keep? Recommendation: keep it as a capability limit (8 GB VRAM and deadline), report it by name, and do not call it a product maximum; revisit with the H200 profile (8).
- **Q4 (G4).** Should Images Edit support `n > 1`? Recommendation: no change now; return a named capability message.

## 5. not_run

- No test, mutant, Ruff, mypy or hash recomputation was run (read-only audit). Only the grammar probe was run (output above), through `test_slot.py`, then deleted with `.tmp/qcaps/`.
- Not traced: the exact failure path of A17 (text length overflow), P4 (`max_image_bytes`, `max_image_pixels`), P5 on non-composite routes, L1 beyond the schema `ValueError`, SAM instance caps (no `max_instances` key found in `sam3_*.py`), `explicit_reference_ids` and API body-size bounds, `reviewed_placement.py` (human F4 path) and `automatic_add_review_page.py` caps, frontend (out of scope).
- Not verified: that the removed fields are the only ones in the `AutomaticPlacementRecord` hash input; the VLM's real behaviour above 3 boxes (no model call allowed).

## 6. Handoff labels

- **Current status:** phase 1 done; this file is the deliverable; no source or doc other than this file changed; nothing running; `.tmp/qcaps/` deleted.
- **What was already done:** swept `src/`, `configs/`, `contracts/` and `prompts/` for quantity rules in AUTO-ADD, count grammar, edit rounds, generation `n`, references, prompt/image size, planner ledger and cost budgets; probed the count grammar (cardinals and ordinals beyond twelve, hyphen compounds and 1000 return `None`); classified each row.
- **What the next agent must do:** phase 2 (needs an explicit user command per CLAUDE.md section 10): implement the change list in section 2 in order; first answer Q2; write a Configuration impact for the removed keys; update R-195 and the docs listed; add the Hypothesis grammar properties; re-mint stale records per section 3; trace the "not traced" items in section 5 before editing them.
- **What must not be repeated:** the sweep and the probe; relaxing feasibility checks (area, aspect, overlap, protected region) to make a count pass; treating `max_edit_rounds`, reference and cost budgets as product caps; replacing a removed cap with a larger hidden constant instead of a named, documented protocol bound.

# Phase 2, attempt 1 (agent `sonnet-qcapsimpl`, Claude Sonnet 5.5, high effort; worktree `r3-qcaps` at `7f35cf3e`)

Requirements: R-190, R-193, R-194, R-195 (amended), R-221, R-233, R-056, R-180, R-235 as cited in the phase-1 table. PM decisions Q1-Q4 applied as written in the brief.

## P2.1 Fail-closed allowlist invariant (decision 130; stated before code)

`trusted_count` / `_count_phrase` establish a count only when ALL hold; otherwise the result is `None` (never a default, never a clamp):

1. **Alphabet.** The raw text and its NFKC form use ASCII letters, digits, single spaces and one final period. A hyphen is allowed only inside a closed numeral compound (`twenty-one` .. `ninety-nine`, `twenty-first` .. `ninety-ninth`); any other hyphen, and every non-ASCII dash or space-like character, leaves the text unestablished. Ordinals must be ASCII in the raw spelling; cardinal words may fold through NFKC as at HEAD, and several non-decimal numeric characters (`2²`) are refused (see P2.7).
2. **One numeral.** The text holds exactly one contiguous numeral span and no other numeric character or quantity word. Cardinal spans: digits `[1-9][0-9]{0,2}`; words 1..19; a tens word alone or followed by one hyphen or one space and a units word 1..9; `[unit|a] hundred` followed optionally by `[and] <1..99 numeral>`. Ordinal spans (2..999): words second..nineteenth, tens-th, tens + units-th (hyphen or space), `[unit] hundredth`, `[unit] hundred [and] <ordinal 1..99>`; suffix forms `2nd`..`999th` with the correct suffix for the value. `and` is accepted only after `hundred` inside one span.
3. **Position.** The tokens before the span are exactly one allowed lead (`_COUNT_LEADS`, or `_ORDINAL_LEADS` for ordinals), then one nominal phrase equal to the target, then one allowed tail.
4. **Bound.** Values 1..999 (ordinal 2..999). A numeral that is well formed but above 999 (`1000`, `one thousand`, `a million`; `1,000` has a comma, which the alphabet excludes, so it stays `count_unestablished`) never establishes a count; it is classified `placement_count_beyond_grammar` -> `automatic_add_count_beyond_grammar`, which routes to review. This classification changes the reason only; it never yields a number.
5. **Refusals of an accepted n.** After the grammar, the only reasons an accepted n can be refused are feasibility (`automatic_add_area_out_of_range`, `_aspect_out_of_range`, `_boxes_overlap`, `_protected_overlap`, `placement_size_out_of_bounds`, `_occlusion_exceeded`, `_scale_implausible`, `_touches_protected`, relation checks), the named capability limit (one kind per audit, `automatic_add_target_ambiguous`/`placement_limit_exceeded`), and the named protocol bound `automatic_add_reply_bounds` (reply carries at most 64 boxes; named field, requested and limit).

## P2.2 Design decisions so far (progress note)

- Code read: `observation_audit.py` grammar (`_NUMBER_WORDS`, `_ORDINAL_WORDS`, `_COUNT_TEXT`, `_count_phrase`, `_bind_group`, `validate_placement`, reply model and schema), `automatic_placement.py` (`check_selection`, `derive_selection`, record), `config.py` fields. Pre-mortem class 4 and 6 numbers checked against the code: current caps are 8 (`max_placements`, `max_added_instances`), `MAX_EXISTING_INSTANCES` 16, record boxes 8 (the pre-mortem agrees).
- New `PlacementCode` members `COUNT_BEYOND_GRAMMAR` and `REPLY_BOUNDS` map by the default rule (`automatic_add_` + code minus `placement_`) to the two named reasons; both are added to `AUTOMATIC_ADD_REASONS`.
- `_closed_alphabet` gains the closed hyphen numeral set only; `_QUANTITY_WORDS` gains every generated number word so an ordinal such as `thirteenth` is never read as an open-class modifier.

## P2.3 Progress (context checkpoint 1)

DONE in source: `observation_audit.py` (numeral tables generated from word lists; `_numeral_span` / `_numeral_value` / `_cardinal_words`; hyphen set in `_closed_alphabet`; `count_beyond_grammar`; `MAX_REPLY_BOXES = 64` for `MAX_ADDED_INSTANCES`, `MAX_EXISTING_INSTANCES`, `MAX_KEEP_BOXES`; `PlacementCode.COUNT_EXCEEDS_LIMIT` replaced by `COUNT_BEYOND_GRAMMAR` and `REPLY_BOUNDS`; `PlacementLimits.max_added_instances` removed; `_bind_group` returns `REPLY_BOUNDS` when the total cannot fit any reply: total > 64 + 64, or > 64 + 1 for an ordinal); `automatic_placement.py` (cap check, `REASON_COUNT_ABOVE_CAP` removed; two named reasons added; failure mapping reports the named bounds).
TODO: `config.py` (two keys, docstrings, cross-check), `requirement_runtime.py:494`, five profiles + `configs/README.md`, the A13/E2/G/P/R named-limit messages, tests (update old, add pre-mortem and Hypothesis), docs (R-195, architecture, R3-auto-add, N056, N068, prompts/README), checks, mutants, final audit rows and stale scopes.

## P2.4 Progress (context checkpoint 2)

DONE: config keys and five profiles and `configs/README.md` (P2.3 TODO list); `wp8_grounding.py` wire codes; existing tests updated (`test_automatic_add_{config,selection,record,mint}`, `test_auto_reference_config`, `test_reviewed_placement_{planning,properties}`, `test_missing_object_placement`, `reviewed_placement_fixtures`); new `tests/unit/number_forms.py` (independent spelling oracle). `observation_audit.py`: `_Refusal(code, detail)`, `PlacementDecision.detail`, `PlacementPlan.details`, `PlacementOutcome.details/detail_for`, `COUNT_GRAMMAR_MAX = 999`, A10 "one object kind per audit; N kinds requested", A15 "R requested, k pass the <check> check" (`_room_detail`), open_questions text carries the detail.
TODO (in order): `audit_service.py:469,552` pass `details`; `AutomaticPlacementError.detail` + `AutomaticRefusal.detail` (A15 in `check_selection`); A13 clamp (`observation_audit.py ~486`, `auto_reference_synthesis.py:447`); E2 clamps (`candidate_coordinator.py:1514,1518`, `correction_review_operator.py:1327,1905`); E1 `correction_runtime.py:1846`; G1/G4/G5/P2/P3/R2 named-limit messages; new tests (pre-mortem classes + Hypothesis); focused run; ruff/format/flake8/mypy; mutants; docs (task 9); Phase 2 section (audit rows, literal classes, stale scopes, not_run, labels); delete `.tmp/qcapsimpl`.
Tip: a bash heredoc with python containing quotes fails in this tool; write the patch with the Write tool into `.tmp/qcapsimpl/` and run it.

## P2.5 Progress (context checkpoint 3)

DONE since P2.4: A13 clamp removed (`observation_audit.preservation_goals`, `auto_reference_synthesis`, `MAX_PRESERVE_ITEMS` deleted); E2 clamps replaced by `config.route_window` (raises `ValueError` "N candidate routes are configured but execution.max_edit_rounds allows M"; callers: `candidate_coordinator._eligible_routes` -> `CandidateCoordinatorError`, `correction_review_operator._route_window` -> `OperatorReviewError`, `automatic_route_bound` -> `AutomaticRefusal("G36", ..., detail)`); tests updated (`test_automatic_mint`, `test_candidate_coordinator`). E1 numbers in `correction_runtime._validate_request_policy`. G1/G5/G3: `GenerationError.detail` + `limit_detail()` (`image_generation.py`), `ProductCountError` detail, `GenerationPipelineError.detail`, jobs API body `{"error", "detail"}` only when a detail exists. G4/P2/R2: `ImagesEditInputError.detail`, `openai_error_body(detail=)`, editor_service passes it. P3: `generation_prompt_budget` messages carry counted and limit. R2 at `correction_production`: `_qwen_budget_refusal`. ruff check and format clean on changed files.
TODO: fix 5 focused failures (jobs API `n_exceeds_profile_limit` body now has `detail`; images edit message for non-`n` fields must stay "Images Edit request failed." -> detail only for `n`), add tests for E1/G1/G4/G5/P2/P3/R2/E2/A13 messages, pre-mortem + Hypothesis tests (`tests/unit/test_quantity_caps_grammar.py`), full focused rerun, flake8, mypy, mutants (scratch copy under `.tmp/qcapsimpl/mut`), docs (task 9), Phase 2 section, delete `.tmp/qcapsimpl`.

## P2.6 Progress (context checkpoint 4)

DONE: new tests `tests/unit/test_quantity_caps_grammar.py` (Hypothesis `ci` properties: every cardinal 1..999 and ordinal 2..999 in every accepted form, oracle implication over random token lists, beyond-grammar naming, reply-bound property for n 1..999; pre-mortem classes 1-5 cases; A10/A15 details; 64-box schema bound) and `tests/unit/test_quantity_caps_messages.py` (E2 `route_window`, A13, G5, R2); message assertions added to `test_correction_runtime` (E1), `test_generation_registry` (G1), `test_generation_pipeline_gemini` (P3), `test_images_edit_endpoint` (G4, P2, R2 upload). Finding while testing: grouping fails with `REPLY_BOUNDS` above 128; with one visible object a reply may add at most 64, so n in 66..128 is `REPLY_BOUNDS` ("N to add; one reply carries at most 64 new boxes") unless the reply lists the visible objects.
TODO: focused rerun; ruff/format/flake8/mypy once; mutants (scratch `.tmp/qcapsimpl/mut`); docs (task 9); Phase 2 section (audit rows, literal classes, stale scopes, not_run, labels); delete `.tmp/qcapsimpl`.

## P2.7 Result (final for attempt 1)

Status: change-list items 1-10 are implemented; focused checks pass (below). Nothing was committed or pushed (the brief does not ask for it). No full suite, no CI, no live model call was run.

### Pre-mortem class to test map (`tests/unit/test_quantity_caps_grammar.py` = G, `test_quantity_caps_messages.py` = M)

| Class | Tests |
|---|---|
| 1 Unicode and spelling | G: `test_unicode_space_folds_to_the_one_space_of_a_compound`, `test_malformed_or_foreign_numerals_never_establish_a_count`, `test_an_ordinal_is_plain_ascii_in_its_raw_spelling`, `test_text_outside_the_allowlist_never_yields_a_count` (property) |
| 2 Negation and quantity | G: `test_negation_range_and_quantity_modifiers_never_establish_a_count`, `test_one_contiguous_numeral_is_one_count`; `test_missing_object_placement.py::test_a_compound_quantity_never_becomes_the_trusted_total` |
| 3 Identity and binding | G: `test_a_count_of_another_noun_never_binds_to_the_target`, `test_two_object_kinds_are_refused_naming_the_capability_limit`; `test_automatic_add_record.py::test_a_stored_record_that_still_carries_a_removed_limit_is_refused` |
| 4 Ordinal arithmetic | G: `test_ordinal_arithmetic_attacks_are_not_counted`, `test_the_ordinal_total_is_the_ordinal_and_adds_exactly_one`, `test_every_ordinal_in_every_accepted_form_parses_to_its_value` (property); O1 in the existing ordinal mismatch tests |
| 5 Resource exhaustion | G: `test_an_accepted_count_is_only_ever_refused_by_a_named_bound` (property, n 1..999), `test_the_hundred_and_thirty_cups_request_names_the_reply_bound`, `test_the_largest_count_a_reply_can_carry_is_planned`, `test_a_reply_with_more_than_the_protocol_boxes_is_a_schema_failure`, `test_a_number_beyond_the_grammar_is_named_and_never_counted` |
| 6 Protocol and evidence integrity | G: `test_the_protocol_bounds_are_named_constants_not_configuration`, `test_a_feasibility_refusal_names_how_many_footprints_pass_the_check`, `test_two_object_kinds_...`; M: G5 (n, prompt, size), E2, A13, R2 |
| 7 False pass | G: `test_text_outside_the_allowlist_never_yields_a_count`, `test_beyond_grammar_is_only_a_well_formed_numeral_over_the_limit` (beyond-grammar never yields a number); a cardinal is never read as an ordinal (`test_every_ordinal_...`) |

Hypothesis properties on the default `ci` profile: (1) every n in 1..999 in every accepted cardinal form parses to n, every ordinal 2..999 likewise; (2) text outside the allowlist never yields a count (oracle implication over random token lists); (3) for an accepted n the only refusals are feasibility or the named bounds (reply-bound property).

### Correction to P2.1 item 1

Raw-spelling ASCII applies to ordinals only. Cardinal words may fold through NFKC (fullwidth letters stay accepted as at HEAD, and one compatibility numeric character stays one cardinal); several non-decimal numeric characters ("2²") are refused. This keeps the pre-existing behaviour and is covered by the existing fullwidth tests.

### PM override applied

`twenty one mugs`, `twenty-one mugs`, `a hundred and one mugs` -> accepted (22/42/101 in tests). `twenty mugs and one plate`, `five and two mugs`, `two pairs of cups` stay unestablished. `tests/unit/test_missing_object_placement.py` expectations for "twenty two cups"/"twenty-two cups"/"forty two cups" changed from `None` to 22/22/42; the Sol S1 compound test now uses `twenty two cups and one plate`. The superseded refusals in `tasks/R3_QUANTITY_CAPS_PREMORTEM_GEMINI.md` were not edited (PM file).

### Configuration audit

| Setting / limit | Config path or constant | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `review.automatic_add.max_placements` | REMOVED | `AutomaticAddSettings` is frozen and strict; an unknown key fails profile load | five profiles + `configs/README.md` updated | `test_automatic_add_config.py::test_a_removed_count_limit_is_refused_in_both_blocks` (key parametrised) | n/a (removed) |
| `placement_planning.max_added_instances` | REMOVED | same (`PlacementPlanningSettings`) | five profiles | `test_automatic_add_config.py::test_a_removed_count_limit_is_refused_in_both_blocks` and `test_no_committed_profile_declares_a_removed_count_limit` | n/a (removed) |
| `placement_planning.max_placements_per_audit` | KEPT, `ge=1 le=1` | `config.py` field | all profiles = 1 | existing config tests | safety-bound (I1: one ADD group) |
| `automatic_add.min/max_area_fraction`, `min/max_aspect` | KEPT, config | `AutomaticAddSettings` ranges | profiles | existing non-default tests | configurable (feasibility) |
| `automatic_add.ordinal_requests` | KEPT, config | `StrictBool` | profiles true | existing | configurable |
| `execution.max_edit_rounds` vs route order (E2) | KEPT, config; clamp removed (`config.route_window`) | profile load already requires coverage | profiles | M: Hypothesis `route_window` | configurable |
| dev generation `n.max` (G1) | KEPT, `ProductCountSettings.max` (`le=PRODUCT_N_SANITY_BOUND`; dev `configs/dev.yaml` `max: 4`) | `generation_registry` | dev 4, H200 8 | `test_generation_registry` (detail `n: 5 requested, profile limit 4`), M (G5) | configurable; named capability limit (Q3) |
| Images Edit `n` = 1 (G4) | service capability | `images_edit_endpoint` | n/a | `test_images_edit_endpoint` message | protocol-bound (capability, Q4) |
| reference images upload limit (R2) | route capability | `images_edit_endpoint` | n/a | `test_images_edit_endpoint` | protocol-bound |

No new setting was added. Reason: every new bound is a protocol or feasibility bound with no deployment choice in it.

### Retained literals in the changed path (classification)

| Literal | Class |
|---|---|
| `COUNT_GRAMMAR_MAX = 999` (grammar reads 1..999) | protocol-bound (grammar; above it `automatic_add_count_beyond_grammar`) |
| `MAX_REPLY_BOXES = 64` and `MAX_ADDED_INSTANCES`, `MAX_EXISTING_INSTANCES`, `MAX_KEEP_BOXES` (= 64) | protocol-bound (VLM reply schema, `automatic_add_reply_bounds`) |
| `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` | safety-bound (I1) |
| ordinal adds exactly one, requires `visible_count == n - 1` | safety-bound (O1) |
| `MAX_PLACEMENT_GROUPS = 8`, `MAX_SCENE_OBJECTS = 8`, `MAX_KEEP_ITEMS = 16` | protocol-bound (reply/payload schema, unchanged) |
| 512 requirements/plan field, `PRODUCT_N_SANITY_BOUND = 64`, `MAX_TRANSPORT_PROMPT = 65_536` | protocol-bound (unchanged, now named in the message) |
| `_DEFAULT_PRESERVE` text | protocol-bound (plan field default, unchanged) |
| number words/ordinal stems, suffix table | protocol-bound (grammar vocabulary, generated, oracle independent in `number_forms.py`) |
| test literals (`"twenty one mugs"`, 80x80 grids, counts) | test-only |
| defect | none found |

### Checks (each run once on the final bytes unless noted)

- Focused batch 1 (`test_missing_object_placement`, `test_a3_synthesized_placement`, `test_reviewed_placement*`, `test_r3_semantic_attestation`, `test_wp8_grounding`, `test_automatic_*`, `test_native_only_routes`, `test_observation_audit`, `test_candidate_coordinator`): 4974 passed.
- Focused batch 2 (`test_config*`, `test_auto_reference_config`, `test_correction_runtime`, `test_correction_production`, `test_correction_review_operator`, `test_editor_service*`, `test_generation_*`, `test_image_generation*`, `test_flux2_generation*`, `test_images_edit*`, the two new test files): 4486 passed, 2 starlette deprecation warnings.
- After the last two source/test edits (a mypy rename in `observation_audit.py`, one added ordinal test): re-ran `test_missing_object_placement`, `test_observation_audit`, both new files and `test_automatic_add_selection`: 3865 passed.
- `ruff check`: `All checks passed!`. `ruff format --check` (38 changed/new Python files): `38 files already formatted`. `flake8`: no output, rc 0. `mypy` (project config, `src/image_correction`): `Success: no issues found in 262 source files`. (mypy on `tests/` is not part of the project config and reports pre-existing errors; not changed.)
- Windows only; Ubuntu CI not run.

### Mutants (scratch copy `.tmp/qcapsimpl/mut`, each loaded, focused tests: both new files + `test_reviewed_placement_planning`, `test_automatic_add_selection`, `test_generation_registry`)

| # | Mutant | Result |
|---|---|---|
| M1 | `COUNT_GRAMMAR_MAX` 999 -> 99 | killed (2 failed) |
| M2 | `MAX_REPLY_BOXES` 64 -> 32 | killed (2) |
| M3 | `total > reply_room` -> `>=` | killed (1) |
| M4 | `to_add > MAX_ADDED_INSTANCES` -> `>=` | killed (1) |
| M5 | `route_window` `>` -> `>=` | killed (1) |
| M6 | A13 clamp restored (`satisfied[:8]`) | killed (1) |
| M7 | `_room_detail` numbers swapped | killed (1) |
| M8 | ordinal raw-ASCII check disabled | first SURVIVED; added `test_an_ordinal_is_plain_ascii_in_its_raw_spelling`; then killed (2) |
| M9 | ordinal floor 2 -> 1 | killed (2) |
| M10 | `limit_detail` field order swapped | killed (3) |

### Stale evidence scopes (listed, not regenerated)

All of section 3, plus: the reply schema `maxItems` (8 -> 64) and prompt payload `max_new_objects`; the `PlacementCode`/reason-code registration (new `automatic_add_count_beyond_grammar`, `automatic_add_reply_bounds`, removed `automatic_add_count_above_cap`); `AutomaticPlacementRecord` and `AutomaticAddSettings` hashes (field removed); `PlacementPlanningSettings` hash; config and policy hashes of dev, linux-h200, r3-gen-8gb.example, services/correction.example, external-qwen.example; `tasks/R3_AUTO_ADD_*` evidence reports; the jobs API error body now carries an optional `detail`.

### not_run / not traced

- Full suite, Ubuntu/Windows CI, any live VLM/GPU/hosted call, regeneration of evidence reports.
- `detail` is not propagated through the cross-service `image_generation_client`; `qwen_client.py:805` and `openai_images_editor.py:1242` prompt-too-large messages were not changed or traced.
- Phase-1 untraced items A17, L1, P4 (`max_image_bytes`, `max_image_pixels`), P5 on non-composite routes: not re-traced; no new silent clamp was found in the changed paths.
- The real Qwen3.5-2B behaviour above 3 boxes (no model call allowed).
- `implementation-notes.md`, `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`, `tasks/LESSONS_LEARNED.md` untouched by instruction (PM at integration).

### Handoff

- **Current status:** implementation, tests, docs and mutants complete in worktree `r3-qcaps` (uncommitted, 48 files changed plus 3 new test files). Ready for review; not integrated.
- **What was already done:** everything in P2.3-P2.7; the PM override on compound numerals; named, quantitative messages for A10, A15, G1, G4, G5, P2, P3, R2, E1, E2; clamps A13 and E2 removed; docs of change-list item 9.
- **What the next agent must do:** review the delta once (grammar `_numeral_span`/`_numeral_value`/`_count_phrase`, `_bind_group` reply room, `route_window` callers, `detail` plumbing); the PM runs CI once, regenerates stale evidence, updates `implementation-notes.md`, STATUS, DECISIONS_INDEX and LESSONS_LEARNED.
- **What must not be repeated:** do not re-add a count cap or a clamp; do not run `ruff check --fix` on `test_quantity_caps_grammar.py` (it unescapes `\uXXXX`); do not rerun the focused batches on unchanged bytes; do not read `detail` as user text (it carries numbers only).

# Attempt 2 (agent `sonnet-qcaps2`, Claude Sonnet 5.5, high effort; worktree `r3-qcaps` at `9b4493c3`)

## A2.1 Findings, class, fix and test

| ID | Root cause | Class and siblings probed | Fix | Regression test (fails on `38c57405`) |
| --- | --- | --- | --- | --- |
| F1 (P2) | The reply schema and parser capped `visible_count` at 64 while totals up to 128 are accepted, so a decoder with 70 visible cups was forced to state 64 and `to_add` became 36 (undercount, 106 cups). | An observation bounded by a proposal limit. Swept every limit on the path: `visible_count` (now 0..999), `existing_boxes` (schema 64; parser reads up to 999), `new_boxes` (schema 64; parser up to 999), keep boxes (unchanged, 64: a proposal, not an observation), the cardinal total (128) and the ordinal total (65) at grouping, and the `derive_selection` path that shares `validate_placement`. | `visible_count`, `existing_boxes` and `new_boxes` above 64 are `automatic_add_reply_bounds` naming field, value and limit, checked before `to_add` is derived; nothing is clamped. | `test_a_hundred_cups_with_seventy_visible_names_the_reply_bound[64, 70]`, `test_the_reply_schema_states_every_visible_count_the_grammar_reads`, `test_more_listed_boxes_...`, `test_more_new_boxes_...`, Hypothesis `test_for_any_total_and_visible_count_the_outcome_is_exact_or_a_named_refusal`, `test_a_visible_count_above_the_reply_bound_is_the_named_bound_refusal[64, 70]` (derive path). |
| F2 (P3) | The ordinal ASCII check ran on the raw span after `casefold`, so the long s (U+017F) and the `fi` ligature (U+FB01) had already folded to ASCII. | Fold before check. Siblings: the long s and ligatures inside compounds (`twenty-` + ligature `fifth`, long-s `seventh`); cardinals keep the compat-numeric rule. | `if ordinal and not text.isascii(): return None` at the top of `_count_phrase`, before any fold. | `test_an_ordinal_is_plain_ascii_in_its_raw_spelling` (4 new cases). |
| F3 (P3) | `a thirty-second timer` read as ordinal 32. | Duration-unit ambiguity, hyphenated-unit class. Probed `thirty-second`, `twenty second`, `ninety-second`, `hundred and twenty-second`, `sixty-minute`, `twenty-first-century`, `thirty-second-long`: only the `<tens> second` form can reach an ordinal; the rest already fail the closed grammar or tail. | Decision: fail closed, unestablished. `_numeral_value` returns `None` for a tens word followed by `second`. The digit form (`32nd`) stays. | `test_a_duration_like_unit_is_never_an_ordinal`, `test_an_ordinal_with_no_duration_reading_is_still_counted`, Hypothesis `test_a_tens_second_ordinal_in_words_is_never_counted`; oracle `duration_ambiguous` in `number_forms.py`. |
| F4 (P3, Gemini gap) | Test gap: no test above the ordinal reply room (65). | Ordinal sibling of F1. No source change (the ordinal `reply_room` is already 64 + 1). | None. | `test_an_ordinal_above_the_reply_room_names_the_bound`, `test_the_largest_ordinal_a_reply_can_carry_is_planned`, Hypothesis over ordinals 2..999. Kills the surviving mutant (M9 below). |
| F5 (P3) | Docs said "one through twelve" and an ASCII alphabet with no hyphen. | Doc drift. The brief cited `prompts/README.md:190`; that file has 52 lines, so the wording changed where it lives (line 30). | `docs/architecture.md` lines 70 and 73, `prompts/README.md` line 30; also the F3 and F6 behaviour and the reply bounds. | Docs only. |
| F6 (P3) | `a 1000th mug` and `a thousandth mug` fell to `count_unestablished`; the beyond-grammar check knew cardinals only. | Ordinal sibling of the beyond-grammar class. Probed `1000th`, `1001st`, `thousandth`, `thousand and first`, `one hundred thousandth`, `millionth`, `99999th`, and the negatives `999th`, `hundredth`. | `_BEYOND_ORDINAL_WORDS` and `_BEYOND_ORDINAL_DIGITS` are numeral tokens; `count_beyond_grammar(..., ordinal=True)` is called by `_bind_group` when `ordinal_requests` is on. | `test_an_ordinal_beyond_the_grammar_is_named_and_never_counted`, `test_an_ordinal_is_beyond_the_grammar_only_when_well_formed_over_the_limit`, `test_an_ordinal_over_the_grammar_gets_the_beyond_grammar_reason`, `test_a_compound_ordinal_over_the_grammar_gets_the_beyond_grammar_reason`. |

On the `38c57405` source with the new tests, 31 test cases fail (F1, F2, F3, F6). The F4 tests pass there by design (they close a test gap) and kill M9.

## A2.2 Trade-offs and notes for the PM

- F3 removes the word forms of ordinals 22, 32, ..., 92, 122, ... (`twenty-second`, `thirty second`). The digit forms `22nd`, `32nd` still work. This is deliberate and fail-closed; reverse it only with a lexicon that can tell a duration from an object.
- `visible_count` now accepts up to 999 in the reply schema, so the prompt payload and schema changed: evidence recorded under the old schema hash is stale (the same stale scopes as section 3, plus the schema `visible_count` maximum).
- On the derive path an ordinal with visible above 64 meets the ordinal mismatch check (`REASON_ORDINAL_COUNT_MISMATCH`) before `REPLY_BOUNDS`. Both are named refusals; nothing is added.
- The human F4 path (`reviewed_placement.py`) is unaffected.

## A2.3 Configuration impact and literals

Configuration impact: none. No new setting. Retained literals in the changed path: `MAX_EXISTING_INSTANCES`, `MAX_ADDED_INSTANCES` (64), `COUNT_GRAMMAR_MAX` (999): `protocol-bound` (reply protocol and closed grammar). The `_BEYOND_ORDINAL_*` token sets and the tens-plus-`second` guard: `protocol-bound` (closed grammar). No `defect`, `configurable` or `safety-bound` literal added.

## A2.4 Checks (each run once on the final bytes)

- `test_quantity_caps_grammar.py`, `test_automatic_add_selection.py`: 187 + 102 passed in the default profile; with `--hypothesis-profile=explore`, `test_quantity_caps_grammar.py`, `test_quantity_caps_messages.py` and `test_automatic_add_selection.py`: 300 passed.
- Focused batch 1 (`test_a3_synthesized_placement`, `test_automatic_add_{config,mint,record,runtime,receipt}`, `test_missing_object_placement`, `test_observation_audit`, `test_quantity_caps_messages`, `test_requirement_ledger`, `test_reviewed_placement{,_authority,_planning,_properties}`, `test_wp8_grounding`): 3922 passed.
- Focused batch 2 (`test_auto_reference_{stage,synthesis}`, `test_claude_{fix_round,roles}`, `test_r3_semantic_attestation`, `test_semantic_default`, `test_vlm_diagnostic`, `test_wp12_vlm`, `test_automatic_add_{page_write,review_page}`, `test_reviewed_placement_store`, `test_generation_registry`): 877 passed.
- `ruff check`: `All checks passed!` (after fixing E501 and the F402 `field` shadowing). `ruff format --check`: `4 files already formatted` (the first run reported `1 file would be reformatted` at `observation_audit.py:2287`; fixed with `ruff format`). `flake8`: no output. `mypy src/image_correction/observation_audit.py`: `Success: no issues found in 1 source file` (mypy on the test files reports older untyped-test errors that this change did not add).

## A2.5 Mutants (scratch copy, focused tests, `-n 2`)

11 mutants on the fixed lines, all KILLED: M1 `visible_count` check removed; M2 `existing_boxes` check removed; M3 `new_boxes` bound loosened; M4 schema `visible_count` max back to 64; M5 pydantic `visible_count` le back to 64; M6 `>` to `>=` on the box bound; M7 F2 pre-fold check disabled; M8 F3 tens-second guard disabled; M9 ordinal `reply_room` `+MAX_ADDED_INSTANCES`; M10 F6 ordinal call dropped in `_bind_group`; M11 F6 digit pattern needs 5 digits.

## A2.6 not_run

Full suite and CI (PM-owned); live VLM or editor runs; Windows/Linux dispatch; evidence regeneration for the stale scopes; mutants on docs.

## A2.7 Handoff labels

- **Current status:** Attempt 2 complete in the worktree, uncommitted (the PM commits); F1-F6 fixed, tested and mutation-checked.
- **What was already done:** `observation_audit.py` (F1, F2, F3, F6), the `number_forms.py` oracle, tests in `test_quantity_caps_grammar.py` and `test_automatic_add_selection.py`, docs in `docs/architecture.md` and `prompts/README.md`.
- **What the next agent must do:** re-review the delta only (`validate_placement` bound block, `_count_phrase` head, `_numeral_value` ordinal branch, `count_beyond_grammar`, schema and parser bounds); the PM runs CI once, regenerates stale evidence, and records the F3 trade-off in `implementation-notes.md`, STATUS and DECISIONS_INDEX.
- **What must not be repeated:** do not clamp `visible_count` to the box bound; do not relax the F3 guard without a duration lexicon; do not rerun the focused batches on unchanged bytes; do not run `ruff check --fix` on `test_quantity_caps_grammar.py`.
