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
