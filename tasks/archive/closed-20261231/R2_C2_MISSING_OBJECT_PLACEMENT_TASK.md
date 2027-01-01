> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 C2: missing-object placement and host-region planning

- **Assigned:** 2026-10-02 by the PM, under user decision 122: code first, GPU once at the end, independent work in parallel. It runs in parallel with R-F1.
- **Responsible role:** AI Engineer and Developer.
- **Host and model:** Claude Code, Opus 5.5 (`claude-opus-5-5`), agent definition `opus-implementer-high`, tier 3, attempt 1 of 4.
- **Difficulty:** hard. It is new runtime behavior across the planner, support assembly and the correction flow, it is architecture-relevant, and it sits on evidence-hashed paths.
- **Effort:** high.
- **Worktree:** `.tmp/worktrees/c2-20261002`, branch `c2-20261002`, base `2601c54`.

## Objective

When a mandatory requirement asks for an object that is absent from the generated image, the pipeline must plan where to add it, then pass that placement to the editors as a bounded edit region. Today such requirements stop at review. SAM cannot segment an object that is not there (AGENTS.md section 10: "Missing objects require host-region or placement logic").

## Context (read these, not the whole history)

- AGENTS.md section 10.
- `tasks/R2_CAPABILITY_AUDIT_REPORT.md`, row C2: missing objects stop at review, and `PLACEMENT_REFINE_V06` is a prompt with no runtime code (`observation_audit.py:559-577`). Downstream placement support already exists (`support_assembly.py:549-580`).
- STATUS decision 77, which deferred this task. Plan R2 now places it before the final GPU batch (decision 122).
- `docs/architecture.md`; `prompts/README.md` and the `PLACEMENT_REFINE_V06` prompt; `contracts/README.md`.
- `tasks/IMPLEMENTATION_PLAN.md` line 767: the "missing-object placement distinction" in selection and support.
- `tasks/LESSONS_LEARNED.md`, the last 5 entries.

## Scope

1. **Discovery first.** Map the current path for an absent target:
   - planner and ledger;
   - observation audit;
   - SAM support;
   - `support_assembly` placement support;
   - editor capabilities (mask transport, canvas);
   - review outcome.

   Write a short design under "Design" in this file. Cover:
   - how a placement is proposed: Qwen3.5-2B, the first VLM, through `PLACEMENT_REFINE_V06` or its successor, constrained by a host region from SAM or the VLM where a host exists;
   - how it is validated: bounds, overlap with protected regions, plausibility, and the relations or counts the requirement implies;
   - how it becomes an edit region with a mask, or a soft hint for Gemini;
   - its failure, no-op and review paths;
   - how a placement relates to edit permissions; it must never widen them silently.
2. **Implement** the design end to end on CPU-testable seams. Use the existing provider-neutral editor interfaces and do not couple anything to one editor. Respect the backend capability boundaries: Qwen has no mask transport, and Gemini masks are soft hints.
3. **Ambiguity rule.** If a product-semantics question is not resolved by the docs, put it under "Questions for the PM" with your recommendation, then continue with the most conservative option (route to review). Do not guess an edit-permission expansion. Examples: may the pipeline invent a host region when none exists; how many placement candidates are allowed.

## Out of scope

- GPU or live model runs. Qwen and Gemini are exercised only through labeled test doubles; the PM runs the live check in the final GPU batch.
- Evidence rebinding; commit and push.

## Acceptance criteria

- Absent-object requirements no longer stop at review when a valid placement exists. They still route to review when placement fails validation or is ambiguous, and the reason code says which.
- Tests:
  - CPU tests cover:
    - valid placement;
    - no host region;
    - placement overlapping a protected region;
    - count and relation constraints, for example "add a second cup on the table";
    - negation (never add a forbidden object);
    - a VLM schema failure with one bounded repair;
    - each editor capability path (native mask, soft hint, mask-less editor).
  - Doubles are labeled as test doubles.
  - 3-10 targeted mutants.
- Contracts and prompts: any changed record or wire shape is versioned. Old records decode deterministically, or are refused with a clear code.
- ruff, ruff format, flake8 and mypy (CI scope) clean. Run only the focused test files, serially.
- A hash-scope impact table: which bound reports' closures include the files you changed. The PM requalifies them in the final GPU batch.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from this worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/c2/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time. Another agent works in parallel, and the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite.
- Decision 122: keep paperwork short. Record your work only in this task file. Update the docs once, at the end, briefly: `docs/architecture.md` or the relevant design doc, `prompts/` and `contracts/` if changed, and a short `implementation-notes.md` entry.
- Delete your own scratch before handoff.

## Security cautions

- Never open, list, search, copy or hash anything under `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push. Do not edit `runs/` or `configs/` evidence bindings.

## Configuration impact

Expected new settings, to be confirmed in Design:
- the placement candidate count;
- the minimum and maximum placement-box size relative to the image;
- the protected-overlap tolerance;
- the VLM placement call and repair budget;
- the placement timeout.

Each must be validated configuration, added to `configs/dev.yaml` and the relevant example profiles, and override-tested with a non-default value. Classify every new literal as configurable, protocol-bound, safety-bound or test-only. Never hide a material default in a source model field.

## Design

Attempt 1 (Opus 5.5). User decision 123 (2026-10-02, relayed by the PM) is an approved requirement: free placement without a named host, bounded occlusion that never touches preserved objects, and one Qwen call plus at most one schema repair per placed object.

### Current path (discovery)

- Planner and ledger: trusted ledger, no geometry.
- Observation audit (`observation_audit.py`): verdict call, then the edit call. An `add_missing_object` proposal became REVIEW with free text.
- SAM: only after human review, only for EXISTING regions (`support_assembly._resolve_regions`).
- Support assembly: a PLACEMENT region becomes a box mask; it needs `policy.placement_approval == approved_scope` (AuditPlan validator and preflight) and a reviewed `approved_placement_region_ids` entry. A placement parent region was ignored for geometry but entered the edit union.
- Editors: native mask (SDXL, FLUX native), soft visual hint (Gemini), no mask (Qwen-Image). Each receives region descriptions.
- Review outcome: the gate reported only `observation_recommendation_conflict`.

### Placement proposal

- After the edit call, `add_missing_object` proposals are grouped by target phrase, as existing-object edits are. Each group is one placed object and one Qwen call, `PLACEMENT_REFINE_V07`, stage `audit_plan`, with at most `min(placement_planning.max_schema_repairs, remaining policy.max_extra_vlm_calls)` structural repairs (0 or 1) and a per-call timeout `min(placement_planning.request_timeout_seconds, vision stage timeout)`. A spent repair is deducted from the request's shared extra-call budget, so two placed objects cannot each spend a repair when the policy allows one. The placement call itself is bounded by `max_placements_per_audit` and is not charged to `max_extra_vlm_calls` (decision 123).
- The grammar-bound reply gives:
  - `required_count`, `existing_boxes` and `visible_count`, for counts;
  - an optional `anchor`: a visible object named by the prompt, its relation (`on`, `in`, `above`, `below`, `left of`, `right of`, `next to`, `other`) and its box;
  - one box per "keep" item, which is every other non-negative requirement (objects another requirement must preserve);
  - `forbidden_conflict` against every NEGATIVE requirement;
  - `new_boxes` and `status` (`proposed`, `unresolved`).
- Boxes are integers 0..1000 (`[x0, y0, x1, y1]`). The application divides them by 1000. Integer bounds keep the grammar simple. That Qwen3.5-2B grounds well in this convention is an assumption the live GPU check must confirm.
- No anchor means a free or background placement (decision 123, item 1).

### Deterministic validation (first failing check wins; one reason code per object)

1. `status: unresolved` gives `placement_unresolved`.
2. Every returned box must be ordered (`placement_box_invalid`).
3. Counts. Without a COUNT requirement in the group, exactly one new object is allowed and none may be visible. With one, `required_count - visible_count` new boxes are needed, at least 1 and at most `max_added_instances`. The codes are `placement_count_inconsistent` and `placement_count_exceeds_limit`.
4. A forbidden conflict reported by Qwen gives `placement_conflicts_with_negation`.
5. Relation presence: a RELATION requirement without an anchor gives `placement_relation_missing`; `other` gives `placement_relation_unsupported`.
6. Each new box area must lie within `[min_box_area_fraction, max_box_area_fraction]` of the image (`placement_size_out_of_bounds`).
7. A new box must have zero intersection area with every keep box (`placement_touches_protected`). This is safety-bound by decision 123 and is not configurable. The one exemption: when the anchor relation is `on` or `in` and Qwen names the anchor as a keep item (`keep_item`), that host's boxes may be touched, because the object rests on it; the occlusion limit in check 9 then bounds how much of the host it may cover.
8. Relation geometry (`placement_relation_unsatisfied`):
   - `on`: the bottom-center point is inside the anchor box;
   - `in`: the center is inside the anchor box;
   - `on` and `in` also need a contact fraction of at least `min_host_contact_fraction`;
   - `above`, `below`, `left of` and `right of`: the center lies past the anchor edge;
   - `next to`: the Chebyshev box gap is at most `max_adjacency_gap_fraction`.
9. Occlusion: a new box may cover at most `max_occlusion_fraction` of the anchor, of an existing instance, of the exempted host keep boxes or of another new box (`placement_occlusion_exceeded`). After all groups are validated, a later object that covers an earlier accepted one beyond the same limit is rejected with this code too.
10. Scale: an object `on` or `in` a host must be smaller than the host, and each new box is within `max_instance_scale_ratio` of the mean existing-instance area (`placement_scale_implausible`).

### Edit region and permissions

- Each accepted group adds:
  - an absent entity (`not_observed`);
  - one PLACEMENT region per new box, whose purpose carries a deterministic location phrase for mask-less editors;
  - one ADD edit that binds every requirement of the group.
- For `on` or `in`, a host entity and an EXISTING host region (`sam_text` = anchor name, selection `all`) are added and set as the placement parent.
- In support assembly, the EXISTING parent of a placement inside an ADD edit is a location constraint only:
  - it is excluded from the edit union;
  - SAM must find it, otherwise the existing `support_*` review reasons apply;
  - the placement box must touch the host mask, otherwise the existing support reason `support_empty_host_intersection` (decision 123: "constrain the placement to that host region"). No new support code was added.
  RESHAPE_POSE parents keep the old behavior.
- Masks per editor: native-mask editors receive the box union, Gemini receives it as a soft region guide, and Qwen-Image receives no mask, only region descriptions. The deterministic composite (when selected) bounds the change to the box.
- Permissions never widen:
  - placement runs only when `policy.placement_approval == approved_scope`; otherwise no placement call is made and the requirement goes to review with `placement_not_permitted`;
  - the deployment check in `correction_runtime` still caps the request policy;
  - the human review must still list each placement region ID;
  - `dev.yaml` keeps `review_required`.
- Profiles: the `placement_planning` block is declared in `configs/external-qwen.example.yaml` and `configs/services/correction.example.yaml`. It is deliberately **not** added to `configs/dev.yaml` or `configs/linux-h200.yaml` (a deviation from "Configuration impact"): the R1 CLI manifests bind the full runtime-settings hash and refuse a stale one, and served evidence records `runtime_settings_sha256`, so adding the block there would rebind evidence (out of scope). Absent means disabled, and every add proposal then routes to review with `placement_not_configured`. See "Questions for the PM".

### Failure, no-op and review paths

- Other review codes:
  - placement not configured or disabled: `placement_not_configured`;
  - the request policy does not approve placement scope: `placement_not_permitted`;
  - the audit already routes to review for another cause, so no placement call is spent: `placement_not_attempted`;
  - an add proposal for a NEGATIVE requirement: `placement_negative_requirement`;
  - an add proposal for a GLOBAL requirement: `placement_kind_unsupported`;
  - more groups than `max_placements_per_audit`: `placement_limit_exceeded`;
  - more keep or forbidden items than the protocol bound (16 each): `placement_context_limit_exceeded`;
  - a Qwen validation failure after the bounded repair: `placement_response_invalid`. The raw replies are retained.
- A Qwen transport failure (deadline or unavailable) still fails the audit, as for the other two calls.
- Each failing group adds an open question naming the requirement and code. The gate appends the placement codes (only codes it knows, deduplicated, at most 32 in total) to the `NEEDS_REVIEW` reason codes.

### Contracts

- No AuditPlan, authorization, ledger or durable-job wire change; schema 0.5 already has PLACEMENT regions and ADD edits.
- The new model wire is versioned by `protocol_revision: PLACEMENT_REFINE_V07`.
- `AuditExecution.review_reason_codes` is in-process only.
- The optional top-level `placement_planning` section is excluded from the settings dump when it is null, so the hashes of undeclared profiles are unchanged.

## Required handoff

Keep the handoff to about one page. It must contain:
- the result;
- a table of checks;
- the Configuration audit table, one row per new or changed value;
- the hash-scope impact table;
- "Questions for the PM";
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

## Completion report (attempt 1, Opus 5.5)

### Result

Implemented end to end on CPU seams; no live run. An `add_missing_object` proposal now becomes an ADD edit with PLACEMENT regions when the configured, policy-approved V07 placement passes every deterministic check; otherwise it routes to review with one `placement_*` code per object, carried into the gate's `NEEDS_REVIEW` reason codes. No new module (the hash-scope manifests enumerate modules), no AuditPlan, authorization, ledger or durable-job wire change.

Changed files (worktree):
- `src/image_correction/observation_audit.py`: V07 protocol constants, `PlacementLimits`, `placement_groups`, `placement_schema`, `render_placement_prompt`, `parse_placement_reply`, `validate_placement`, `finalize_placements`, `PlacementOutcome`, plan assembly of the ADD edit, location phrase.
- `src/image_correction/audit_service.py`: `QwenAuditService(placement=...)`, `_place_missing_objects` (one call per group, shared repair budget, transport errors re-raised), `AuditExecution.review_reason_codes`.
- `src/image_correction/qwen_client.py`: `request_validated(timeout_seconds=...)` caps both the normal and the repair request; it can only shorten the configured timeout.
- `src/image_correction/correction_gate.py`: placement codes appended to blocked outcomes (filtered, deduplicated, capped at the existing 32).
- `src/image_correction/support_assembly.py`: the `on`/`in` host parent of a placement in an ADD edit is a location constraint only (excluded from the union, must intersect the footprint).
- `src/image_correction/config.py`: `PlacementPlanningSettings`, optional `RuntimeSettings.placement_planning` (excluded from dumps when absent), cross-field checks, standalone correction section allowance.
- `src/image_correction/requirement_runtime.py`: `placement_limits_from_settings` and wiring into the auditor.
- `configs/external-qwen.example.yaml`, `configs/services/correction.example.yaml`: the `placement_planning` block.
- Docs (brief, once): `docs/architecture.md`, `prompts/README.md`, `configs/README.md`, `implementation-notes.md`.
- Tests: `tests/unit/test_missing_object_placement.py` (70 tests, every double labeled "Test double").

### Checks

| Check | Command or scope | Result |
|---|---|---|
| Import origin | `image_correction.__file__` | worktree `src` |
| Focused tests (serial, `-p no:cacheprovider`, unique basetemp) | new file plus `test_observation_audit`, `test_support_assembly`, `test_qwen_audit_service`, `test_correction_gate`, `test_requirement_runtime`, `test_config`, `test_config_preservation`, `test_evidence_hash_scopes`, `test_qwen_client`, `test_correction_runtime`, the wp12 profile tests, `test_editor_route_profiles`, `test_wp12_outbound_tls`, `test_loopback_test_security`, `test_correction_production`, `test_audit_plan`, `test_qwen_smoke`, `test_foundation_flow` | pass, except 2 pre-existing environmental failures that also fail on pristine base `2601c54` (see not_run) |
| Final-bytes rerun | `test_missing_object_placement`, `test_support_assembly`, `test_correction_gate` | 145 passed; new file alone 70 passed |
| ruff check, ruff format --check, flake8 | changed source and test files | clean |
| mypy (CI scope, `src`) | 154 source files | clean |
| Mutants (copied tree, focused tests only) | 11 mutants, `.tmp/c2/mutants-report-run1.txt`, `.tmp/c2/mutants-report.txt` | 11/11 killed (m4 replayed after its target changed) |

Mutants: m1 host keep item not exempt; m2 exemption for every relation; m3 occlusion ignores existing instances; m4 policy cannot lower repairs; m5 repair uses the client timeout; m6 host in the edit union; m7 no host-contact check; m8 gate drops placement codes; m9 no vision-timeout cap; m10 placement without approval; m11 repair budget not shared.

### Configuration audit

Profiles: both example profiles declare every field (values below); `dev.yaml` and `linux-h200.yaml` do not declare the block (absent means disabled; see Design "Profiles" and Questions).

| Value or behavior | Config path | Validation | Example value | Non-default override or failure test | Classification |
|---|---|---|---|---|---|
| Placement on/off | `placement_planning.enabled` | StrictBool, required | true | `enabled=False` gives no limits (`test_each_placement_setting_is_overridable_and_reaches_the_limits`); absent block makes no call (`test_without_placement_settings_no_call_is_made`) | configurable |
| Objects per audit | `placement_planning.max_placements_per_audit` | int 1..8 (protocol cap) | 2 | 3 accepted; 9 rejected; 1 gives `placement_limit_exceeded` (`test_grouping_records_why_no_placement_call_is_made`) | configurable |
| Added instances | `placement_planning.max_added_instances` | int 1..8 (protocol cap) | 2 | 1 gives `placement_count_exceeds_limit` (`test_added_instance_limit_follows_configuration`) | configurable |
| Minimum box area | `placement_planning.min_box_area_fraction` | (0,1), < maximum | 0.002 | 0.01 rejects a 0.0025 box (`test_size_bounds_follow_configuration`); min ≥ max rejected | configurable |
| Maximum box area | `placement_planning.max_box_area_fraction` | (0,1] | 0.25 | 0.04 rejects a 0.05 box (`test_size_bounds_follow_configuration`) | configurable |
| Occlusion of non-protected content | `placement_planning.max_occlusion_fraction` | [0,1], strict number | 0.3 | 0.1 rejects, 1.0 accepts (`test_occlusion_and_scale_limits_follow_configuration`); string rejected | configurable (decision 123) |
| Host contact | `placement_planning.min_host_contact_fraction` | (0,1] | 0.2 | 0.1 accepts a shallow contact (`test_occlusion_and_scale_limits_follow_configuration`); 0.0 rejected | configurable |
| Adjacency gap | `placement_planning.max_adjacency_gap_fraction` | [0,1] | 0.05 | 0.0 rejects `next to` (`test_next_to_within_the_adjacency_gap_is_accepted`); 1.5 rejected | configurable |
| Instance scale ratio | `placement_planning.max_instance_scale_ratio` | [1,100] | 3.0 | 1.5 rejects (`test_occlusion_and_scale_limits_follow_configuration`); 0.5 rejected | configurable |
| Schema repairs per call | `placement_planning.max_schema_repairs` | int 0..1 | 1 | 0 routes a broken reply to review (`test_no_repair_budget_routes_a_broken_reply_to_review`); 2 rejected; shared budget (`test_repairs_share_the_request_extra_call_budget_across_objects`) | configurable (decision 123) |
| Placement call timeout | `placement_planning.request_timeout_seconds` | (0,600], ≤ vision timeout | 120.0 | 30 s reaches the call and its repair (`test_service_spends_one_placement_call_with_its_own_timeout`, `test_one_bounded_schema_repair_recovers_a_structural_slip`); 121 > vision rejected | configurable |
| Protocol requirement | `requirement_planner.audit_protocol` | enabled block needs `observation_first_v1` | `observation_first_v1` | `full_audit_plan_v06` rejected (`test_placement_profile_must_be_explicit_and_needs_the_observation_audit`); service guard (`test_placement_requires_the_observation_first_protocol`) | configurable (existing field) |
| Placement scope permission | request `policy.placement_approval` | existing enum; deployment cap unchanged | n/a (request) | `review_required` gives `placement_not_permitted` (mutant m10) | configurable (existing) |

Retained literals:

| Literal | Location | Classification and reason |
|---|---|---|
| `PLACEMENT_REFINE_V07` | `observation_audit.py` | protocol-bound wire revision |
| 0..1000 coordinate grid | `PLACEMENT_COORDINATE_SCALE` | protocol-bound grammar encoding |
| 8 groups, 8 added, 16 existing, 16 keep items, 8 keep boxes, 16 forbidden, 80 anchor characters | `MAX_*` constants | protocol-bound grammar size limits; configuration may lower the first two, never raise them (`test_configuration_bounds_match_the_protocol_limits`) |
| Zero intersection with keep boxes | `validate_placement` | safety-bound (decision 123: never on protected objects) |
| Relation enum and host relations `on`/`in` | `_RELATIONS`, `_HOST_RELATIONS` | protocol-bound |
| Thirds in the location phrase | `location_phrase` | protocol-bound deterministic wording (`test_location_phrase_names_the_box_position`) |
| 32 reason codes | `correction_gate._MAX_REASON_CODES` | protocol-bound; the existing `PreEditorOutcome` bound, now named |
| Example values above | example profiles | test-only in `LIMITS` (tests) |

### Hash-scope impact

All seven changed source modules (`observation_audit.py`, `audit_service.py`, `qwen_client.py`, `correction_gate.py`, `support_assembly.py`, `config.py`, `requirement_runtime.py`) are in the import-closure scopes below. A probe (`.tmp/c2/scope_check.py`, deleted) confirmed that the base `2601c54` bytes of all seven equal the hashes recorded in `runs/r2-p4b/20261002-075438/sdxl-images-edit/images-edit-qualification.json` and the worktree bytes do not.

| Bound scope | Owner module | Effect after merge |
|---|---|---|
| Served Images Edit evidence (`MICRO_BATCH_IMPLEMENTATION_FILES`; `validate_served_report` refuses "implementation files changed since it ran") | `images_edit_served_evidence.py`, `images_edit_qualification.py`, `images_edit_capacity_one_qualification.py` | the p4b dev editor routes (sdxl, flux, qwen, qwen-2048) become unqualified until requalified |
| Qwen-Image-2.1 qualification | `qwen21_qualification.py` | requalify |
| FLUX.2 private HTTP | `flux2_private_http.py` | requalify |
| Gemini reference smoke | `gemini_reference_smoke.py` | requalify if still bound |
| WP9 Gemini diagnostic | `wp9_gemini_diagnostic.py` | requalify if still bound |
| Runtime-settings hash (R1 CLI manifests, served `runtime_settings_sha256`) | `config.py` dump | unchanged for profiles without the block (`test_absent_placement_block_keeps_older_profile_dumps_unchanged`); dev and h200 untouched |

The R-F1 change to `concurrency.py` stales the first scope as well, so one requalification in the final GPU batch can cover both.

### Questions for the PM

1. Enable placement in `dev.yaml` / `linux-h200.yaml`? It changes the full settings hash and stales R1 manifests and served evidence. Recommendation: enable in the final GPU batch, together with the requalification.
2. Should any deployment allow `policy.placement_approval: approved_scope`? Today the deployment cap keeps `review_required`, so live placements still need human review of each region. Recommendation: keep review until the live grounding check passes.
3. Host exemption: an object `on`/`in` a host that another requirement preserves may touch that host (bounded by occlusion). Recommendation: keep; otherwise "a cup on the preserved table" can never be placed.
4. Should the block become mandatory in every correction profile (today absent means disabled, `placement_not_configured`)? Recommendation: mandatory after question 1.
5. Should the durable job reason carry the placement code? Today it reaches the gate outcome and the open questions only. Recommendation: yes, as a separate small task.
6. The V07 placement call is not charged to `max_extra_vlm_calls` (decision 123: one call per object); only repairs are. Confirm.
7. Placement calls add up to `max_placements_per_audit` × timeout to the audit stage. Confirm the planning deadline budget for the live profile.

### not_run

- Live Qwen3.5-2B placement quality and 0..1000 grounding, SAM host lookup, every editor live path, GPU: out of scope (PM final GPU batch).
- Full suite: forbidden in worktrees.
- `test_cli` doctor and `test_correction_review_operator` register: fail identically on pristine base (no `.venv` at the worktree root); environmental.
- `test_qwen_prompt_preflight`: skips (processor artifact absent).
- Mutant replays other than m4: not needed (targets unchanged since they ran).

### Handoff

- **Lessons learned:** none new. One trap to note for the PM: changing any module in the served-evidence import closure stales the bound dev editor evidence, even when the change is unrelated to editing. The prevention rule already exists (hash-scope impact table).
- **Current status:** REVIEWING. Attempt 1 is complete and ready for review (high-risk: architecture and evidence-hashed paths). Not committed.
- **What was already done:** discovery, design, implementation, 70 CPU tests, 11 killed mutants, lint and mypy, brief docs, this report.
- **What the next agent must do:** review the worktree diff against base `2601c54`; the PM answers the Questions, merges with R-F1, and requalifies the scopes above in the final GPU batch, including a live V07 grounding check.
- **What must not be repeated:** the base-hash comparison of the seven modules, the full focused suite list above, and the 11 mutants (reports cited); do not rerun the pre-existing environmental failures as C2 regressions.

## Completion report (attempt 2, Opus 5.5, tier 3 attempt 2 of 4)

Input: the PM's triaged fix list from `.tmp/review/C2_REVIEW_OPUS55.md` and `.tmp/review/C2_REVIEW_SOL61.md`, user decision 124b and the PM answers Q1, Q4, Q5, Q6, Q7. Attempt 1 sections above are history; where they disagree, this section is current.

### Result

The wire is now `PLACEMENT_REFINE_V08`. The target, the required total and the relation with its anchor are bound to the trusted ledger text by deterministic, fail-closed English parsers before any call; Qwen must echo them as schema constants. Every finding has a regression test that fails without its fix (mutant column).

| Item | Fix | Regression test | Mutant |
|---|---|---|---|
| 1 Count (P2) | `required_total` comes from `trusted_count` over the group's COUNT requirements and every COUNT requirement naming the target; `to_add = total - visible_count`; `len(new_boxes)` must equal it; the reply's `required_total` is a const | `test_the_total_count_is_checked_against_the_trusted_number` (third cup refused), `test_trusted_count_reads_exactly_one_number` | m4 killed |
| 2 Relation (P2) | `trusted_relation` maps the RELATION text strictly (one supported phrase, else `placement_relation_unsupported`/`_unestablished`); anchor `name` and `relation` are consts; the relation's subject must name the target and the anchor must not; directional relations need full separation past the anchor edge | `test_trusted_relation_maps_the_requirement_strictly`, `test_relation_anchor_name_and_relation_are_fixed_by_the_trusted_text`, `test_each_relation_has_its_own_geometry` (on, in, above, below incl. edge, left of, right of, next to), `test_above_never_satisfies_on_and_on_never_satisfies_above`, `test_the_object_to_add_must_be_the_subject_of_its_relation` | mx2 killed, m11 killed |
| 3 Kept host (P2, PM decision pending user review) | Exempt only kept boxes of the `keep_item` whose text names the anchor, for `on`/`in`, with IoU >= `HOST_MATCH_MIN_IOU` (0.9, safety-bound) to the anchor box; every other kept box is strictly protected; host boxes stay occludable | `test_only_the_verified_host_is_exempt_from_the_protected_check` (two kept items, wrong `keep_item`, shifted box, `next to`), `test_host_overlap_still_counts_against_the_occlusion_limit` | mx3 killed |
| 4 Combined occlusion (P2) | Exact union coverage (`_covered_fraction`) of all new footprints over each occludable, and of each footprint by all others; `finalize_placements` repeats it across accepted groups and also checks earlier groups' kept boxes | `test_occlusion_is_measured_on_the_union_of_all_new_footprints` (18%+18% style case: 20%+20% = 36% > 30%), `test_later_objects_are_checked_against_every_earlier_accepted_one` | m5 killed |
| 5 Negation (P2) | A target sharing a content word with any NEGATIVE requirement is refused in grouping (`placement_conflicts_with_negation`) before any call; a target the requirement text does not name is `placement_target_unbound`; Qwen's `forbidden_conflict` is advisory only | `test_a_forbidden_target_is_refused_without_trusting_the_model`, `test_grouping_records_why_no_placement_call_is_made`, `test_service_spends_no_call_on_an_unbound_target` | m6 killed |
| 6 Missing keep boxes (P2) | A kept ENTITY/ATTRIBUTE/COUNT/IDENTITY requirement whose verdict was `visible` must have boxes, else `placement_keep_evidence_missing` | `test_visible_kept_object_without_boxes_is_missing_evidence` | m7 killed |
| 7 Host intersection (P2) | Support assembly needs at least `MIN_HOST_SUPPORT_FRACTION` (0.1, safety-bound: a floor under the configurable box-level `min_host_contact_fraction`, not a tuning knob) of the footprint's pixels on the SAM host mask, else `support_insufficient_host_contact` | `test_footprint_that_only_grazes_the_sam_host_routes_to_review` (1 of 15 pixels refused, 2 of 15 accepted) | m8 killed |
| 8 Scene objects (decision 124b) | Required `scene_objects` list (max 8, `name` + `box`) in the same single call; omission is a schema failure (one repair, then `placement_response_invalid`); their boxes are occludables under the same limit | `test_a_reply_without_the_scene_object_list_is_a_schema_failure`, `test_scene_objects_near_the_footprint_fall_under_the_occlusion_limit`, `test_one_bounded_schema_repair_recovers_a_structural_slip`, `test_no_repair_budget_routes_a_broken_reply_to_review` | m9 killed |
| 9 `approved_scope` | No profile sets it | `test_every_correction_profile_declares_the_placement_key` asserts none does | n/a |
| 10 F2 | `already_ok` for a violated NEGATIVE requirement routes the plan to review before any placement call | `test_already_ok_for_a_violated_negation_spends_no_placement_call` | m10 killed |
| 11 F3 | Failed repair charges the shared budget | `test_a_failed_repair_also_spends_the_shared_extra_call` | mx1 killed |
| 12 F5 | Standalone `vlm` and `sam3` profiles refuse a placement block | `test_standalone_correction_profile_may_declare_placement_but_others_may_not` | n/a |
| Q4 | `load_runtime_settings` refuses a full or `correction` profile without the key | `test_omitting_the_placement_key_fails_at_load` (dev and correction example) | not_run (loader guard, direct test) |
| Q1 | `dev.yaml` enables a conservative block with `review_required`; 18 other full profiles declare `null`; correction example timeout 120 -> 60 | `test_profiles_declare_placement_and_dev_enables_it_conservatively` | n/a |
| Q7 | With a `correction` section: `max_placements_per_audit x (1 + max_schema_repairs) x request_timeout_seconds <= correction.service.planning_timeout_seconds` | `test_placement_worst_case_must_fit_the_planning_stage_deadline` | not_run (direct boundary tests 240/244/239) |

Changed files in attempt 2: `src/image_correction/observation_audit.py` (placement section rewritten), `support_assembly.py`, `masking.py` (new reason literal), `config.py` (Q4, Q7); `configs/dev.yaml`, `configs/services/correction.example.yaml` and 18 full profiles (`placement_planning: null`); `tests/unit/test_missing_object_placement.py` (128 tests); five existing tests in three files isolated from the dev block (`test_config.py` 2, `test_config_r1_edges.py` 2, `test_requirement_runtime.py` 1, each sets `placement_planning` to `None` where it tests an unrelated validator or the legacy audit protocol); one-line doc consistency edits (V07 -> V08, required key) in `prompts/README.md`, `docs/architecture.md`, `configs/README.md`, `implementation-notes.md`. F4 (`docs/architecture.md:39`) left for the PM as instructed.

### Checks

| Check | Scope | Result |
|---|---|---|
| Import origin | worktree `src`; each mutant asserted its copy's `src` | ok |
| New placement tests (serial) | `test_missing_object_placement.py` | 128 passed |
| Config and consumer tests (serial, one run) | `test_config`, `test_config_preservation`, `test_config_r1_edges`, wp12 profiles/boundary, `test_vlm_runtime`, `test_b3_tls_qualifier`, `test_evaluation_cases`, `test_evidence_checker_scripts`, `test_vlm_diagnostic_config`, `test_wp9_diagnostic_script`, `test_wp13_qwen_live`, `test_requirement_runtime`, `test_r1_cli_manifests`, `test_correction_runtime`, `test_noncomposable_profiles`, `test_support_assembly`, `test_masking`, `test_observation_audit`, `test_qwen_audit_service`, `test_correction_gate` | 922 passed, 5 failed -> the 5 were fixture interactions with the new dev block, fixed and rerun (pass) |
| Further dev-profile consumers | `test_qwen21_routes`, `test_cli`, `test_sprint4_cli`, `test_correction_review_operator`, wp12 a2/b2b/b2c/b2d, `test_planner_binding`, `test_qwen_requirement_provider`, `test_flux_correction_prompt_budget`, `test_editor_route_profiles`, `test_private_flux_evaluation`, `test_r1_local_routes`, `test_foundation_flow` | 343 passed, 14 skipped, 2 failed: the known environmental `test_cli` doctor and `test_correction_review_operator` register (fail on base too) |
| Final-bytes rerun | placement, support assembly, masking, observation audit | 201 passed (placement file 128 after the last change) |
| ruff check, ruff format --check, flake8 | changed Python files | clean |
| mypy (`src`) | 154 files | clean |
| Profiles | every runtime profile loads; `external-sglang-qwen-image-2-1.example.yaml` is a known non-composable profile (`tests/support/tracked_profiles.py`) | ok |
| Mutants | 11 on copied trees, focused `-k` tests, serial; `.tmp/c2/mutants-report-a2.txt` | 11/11 killed |

### Configuration audit delta

| Value or behavior | Config path | Validation | Profile value | Override or failure test | Classification |
|---|---|---|---|---|---|
| Key presence | `placement_planning` | loader: required in every full and `correction` profile; `null` disables | dev block; correction and external-qwen examples block; 18 full profiles `null` | `test_omitting_the_placement_key_fails_at_load`, `test_every_correction_profile_declares_the_placement_key` | configurable |
| Dev block | `placement_planning.*` in `configs/dev.yaml` | existing field validators | enabled, 1 object, 2 instances, area 0.002-0.25, occlusion 0.2, contact 0.2, gap 0.05, scale 3.0, 1 repair, 90 s | `test_profiles_declare_placement_and_dev_enables_it_conservatively`; per-field overrides unchanged (`test_each_placement_setting_is_overridable_and_reaches_the_limits`) | configurable |
| Correction example timeout | `placement_planning.request_timeout_seconds` | <= vision timeout; Q7 budget | 60.0 (was 120.0) | 61 refused, 120 with 0 repairs accepted | configurable |
| Placement deadline budget | `max_placements_per_audit x (1 + max_schema_repairs) x request_timeout_seconds` vs `correction.service.planning_timeout_seconds` | cross-field, only with a `correction` section | dev 180 <= 240; correction example 240 <= 240 | `test_placement_worst_case_must_fit_the_planning_stage_deadline` | configurable (derived) |
| Placement approval | `policy.placement_approval` | unchanged | `review_required` everywhere | asserted for every tracked profile | configurable (decision 124b) |

Retained literals added in attempt 2: `PLACEMENT_REFINE_V08` (protocol-bound wire revision); `MAX_SCENE_OBJECTS = 8` (protocol-bound grammar limit); `HOST_MATCH_MIN_IOU = 0.9` (safety-bound: both boxes come from one reply on one grid, so a real host matches almost exactly; lower would let a model nominate another kept object); `MIN_HOST_SUPPORT_FRACTION = 0.1` (safety-bound floor under the configurable box contact, see item 7); parser vocabularies `_NUMBER_WORDS` (1..12), decimal counts of at most 3 digits, `_RELATION_PHRASES`, `_FUNCTION_WORDS`, `_ANCHOR_DETERMINERS`, `_ANCHOR_STOP_WORDS`, `_OBJECT_KINDS` (protocol-bound parser vocabulary; anything outside it routes to review, never to a guess); full-separation rule for directional relations (protocol-bound geometry definition, tested per relation).

### Stale-evidence delta (dev change, Q1)

- Full-settings dump hash of `configs/dev.yaml`: `e5d83ccf5feec3de26869557b54218bfef84fccb599eda9ef478ad5c5f3e9f26` before, `fbcc7d2d8df040e9653852dfd0083fefe307c0f5d67a689304f5ae97a94f02c0` after. The R1 CLI manifest, reviewed-authorization, durable correction-job and embedding live-smoke hashes are all this same canonical dump hash (verified by computing each variant); the Sprint 4 `config_sha256` wraps the same dump.
- Read-only scan of the 1,482 `.json/.jsonl/.md/.yaml/.txt` files under `runs/` (and of tracked `tests/`, `docs/`, `src/`, `tasks/`, `scripts/`, `contracts/`): no file contains the old dev dump hash or the dev / `linux-h200.yaml` file-byte hashes. So the dev change stales no recorded evidence that binds the dev settings hash. Not scanned: binary SQLite job stores; a durable correction job created under the old dev settings would be refused on resume by its `config_sha256` check.
- The 18 profiles that now declare `null` keep their dump hashes (null is excluded from the dump; each loads with `placement_in_dump=False`). Their file bytes changed; the only profile file hashes bound anywhere are `configs/evaluation/wp9-diagnostic-cases.yaml` (WP9 manifests) and the `services/sam3`/`services/vlm` examples (cited in the B3 task file), none of which changed.
- The correction example's dump hash changes (timeout); nothing binds it.
- Source hash scopes: as in attempt 1, plus `masking.py`, which is in the same served-evidence import closure; the attempt 1 requalification plan covers it.

### Residuals (not fixed here)

- Q5: the durable job reason does not carry the placement code (separate task).
- Q7: the planning-stage budget check covers placement calls only; the verdict and edit audit calls are not counted (the earlier audit-call deadline gap).
- Sol P3: `AuditExecution.repaired` is not set for placement repairs; the gate filters placement codes by syntax, not by a `PlacementCode` allowlist.
- Relations are parsed only from RELATION requirements; spatial words inside an ENTITY text ("a cat on the bench") and satisfied relations outside the group do not constrain a free placement.
- The parsers are English and lexical: other languages, irregular plurals ("people") and hypernym negations ("no animals" vs "dog") route to review or are not caught; Qwen's `forbidden_conflict` stays as an advisory second check.
- `visible_count` is model-reported; a model that hides an existing instance can still request one more addition within the trusted total. The live grounding check must cover it.
- Multi-instance hosts still give `support_all_instances_not_authorized` (Opus N4).

### not_run

- Live Qwen grounding of V08, SAM host lookup, editors, GPU: PM's live grounding check and final GPU batch.
- Full suite: forbidden in worktrees.
- Mutants for the Q4 loader guard and the Q7 validator: direct boundary tests exist; mutating a single guard adds nothing.
- Replays of attempt 1 mutants m1-m3, m6, m7: their targets were rewritten; the attempt 2 mutants above replace them. m4/m11 of attempt 1 superseded by mx1 and the shared-budget test.

### Handoff

- **Lessons learned:** a new required profile key interacts with every test that rebuilds a profile from a settings dump, because a dump omits an excluded null. Run the profile-loading test files once after adding such a key (five fixtures needed an explicit `None` here). Recorded here; the PM may add it to `tasks/LESSONS_LEARNED.md` at acceptance.
- **Current status:** REVIEWING. Attempt 2 is complete, not committed; manifest `.tmp/c2/reports/candidate-manifest.json` refrozen over every changed file.
- **What was already done:** all 12 items plus Q1, Q4 and Q7 with regression tests, 11 killed mutants, lint, mypy, the consumer test files above, the stale-evidence scan.
- **What the next agent must do:** delta review of attempt 2 against the fix list; the user reviews the PM's kept-host decision (item 3); the PM runs the live grounding check before any `approved_scope`, then the requalification from attempt 1's hash-scope table.
- **What must not be repeated:** the 1,482-file evidence scan and the per-profile dump-hash computation (results above); the mutant set (`.tmp/c2/mutants-report-a2.txt`); the environmental `test_cli`/`test_correction_review_operator` failures are not C2 regressions.

## Completion report (attempt 3, Opus 5.5, tier 3 attempt 3 of 4)

Input: the PM's triaged fix list from `.tmp/review/C2A2_REVIEW_SOL61.md` and `.tmp/review/C2A2_REVIEW_OPUS55.md` (items 1-6) and the PM rulings N3, N4 and wording. Earlier sections are history; where they disagree, this section is current. F5 (`observation_audit.py:9` docstring V07) and Attempt 1 F4 are left for the PM as instructed.

### Result

| Item | Fix | Tracked regression (reviewer probe it replaces) | Mutant |
|---|---|---|---|
| 1 Count (P2, Sol S1 + Opus F1) | `trusted_count(text, target)` accepts only one plain cardinal (1-12 in words or a 1-3 digit decimal without a leading zero) that directly precedes a noun phrase whose head is the target. Any comparator, bound or estimate word (`more`, `less`, `fewer`, `least`, `most`, `over`, `under`, `than`, `up`, `about`, ...), quantity noun (`pair(s)`, `set(s)`, `dozen`, `couple`, `half`, ...), written-out larger or compound number (`thirteen`-`ninety`, `hundred`, ...), ordinal, negation, second number, digit token such as `2nd`, or an unexpected word before the number (only `exactly`, `only`, `just`, `the`, `these`, `are`, `with`, `and`, `has`, `there`, ... or a punctuation boundary may precede it) refuses the count. A COUNT requirement outside the group binds the total only when its counted noun phrase equals the target's; one that merely shares a word gives `placement_count_unestablished` | `test_trusted_count_reads_one_plain_cardinal_of_the_target` (32 cases incl. "two pairs of cups", "twenty two cups", "twenty-two cups", "more than two cats", "up to three cats", "2-3 cats", "two cat bowls", "a stack of two cups"), `test_a_compound_quantity_never_becomes_the_trusted_total` (Sol probe 1), `test_a_count_of_another_noun_phrase_never_sets_the_total` ("a cat, two cat bowls"; same-phrase in and out of the group still binds 2; unrelated count ignored), `test_a_comparator_count_has_no_exact_total` (Opus probe 1b) | ma1, ma2, ma3 killed |
| 2 Host contact (P2, Sol S2 + Opus F2, PM upholds F2) | Support assembly applies the configured `placement_planning.min_host_contact_fraction` to the real SAM host mask (`assemble_correction_pipeline_input(..., min_host_contact_fraction=)`, passed by `ReviewedCorrectionComposer`, which both route executors build with `placement_host_contact_fraction(self._resolved.settings)`). A hosted placement without a configured value stops with `placement_host_contact_unconfigured` before any SAM call. The field is bounded `ge=0.1, le=1.0`; `MIN_HOST_SUPPORT_FRACTION = 0.1` (moved to `observation_audit`, imported by support assembly) is only that safety floor, also enforced by `PlacementLimits` and by assembly input validation | `test_one_pixel_graze_of_the_sam_host_routes_to_review_under_dev_settings` (Sol's exact 1/9-pixel R7 case under dev's 0.2), `test_the_configured_host_contact_is_applied_to_the_sam_host_mask` (11% passes at 0.1, refused at 0.12; 67% passes at 0.5, refused at 0.7), `test_hosted_placement_without_configured_contact_routes_to_review_before_sam`, `test_host_contact_below_the_safety_floor_is_refused` (0.05, 0, 1.5, bool, NaN at assembly and `PlacementLimits`), `test_host_contact_below_the_safety_floor_fails_configuration` (0.05 refused, 0.1 accepted; `ge` equals the constant), `test_host_contact_reaches_support_assembly_only_when_placement_is_enabled`, `test_reviewed_composer_passes_its_configured_host_contact`; route plumbing in `test_durable_route_changes_edit_id_and_owns_async_call` (Gemini) and `_probe_edit` (Images Edit), whose composer doubles now require the value | mb1, mb2 killed |
| 3 Round trip (P2, Sol S3) | `runtime_settings_profile_payload(settings)` is the explicit profile serializer: the settings-hash dump (`model_dump`) is unchanged and still omits a null block, while the profile payload restores `placement_planning: null` for full and `correction` profiles and keeps omitted stage-override fields omitted. `_revalidate_runtime_settings` now uses it. The missing-key error names the key and says `placement_planning: null` disables it (N3) | `test_profile_payload_round_trips_through_the_loader` (20 tracked full/correction profiles: dump, YAML, `load_runtime_settings`, equal settings and equal `runtime_settings_sha256`), `test_round_trip_covers_a_disabled_profile_and_dev`, `test_missing_placement_key_error_names_the_key_and_how_to_disable_it` | mc1 killed |
| 4 Under/over (P3, Opus F3) | `under`, `underneath`, `beneath` and `over` map to `placement_relation_unsupported` (review) | `test_trusted_relation_maps_the_requirement_strictly` (old `under` -> `below` case replaced; four new cases) | n/a (P3) |
| 5 Reverse cross-group check (P3, Opus F4) | Test only | the reverse case in `test_later_objects_are_checked_against_every_earlier_accepted_one` (earlier footprint touches a later group's kept box; a distant kept box passes) | reviewer M1 now killed by this test (not replayed) |
| 6 Kept-host name (P3, Opus N2) | The kept item's own noun phrase must end with the anchor name: "a wooden table" is the table host, "a table lamp" is a lamp and stays protected | the "a table lamp" case in `test_only_the_verified_host_is_exempt_from_the_protected_check` | md1 killed |

Changed files in attempt 3: `src/image_correction/observation_audit.py`, `support_assembly.py`, `config.py`, `correction_composition.py`, `gemini_correction_route.py`, `openai_images_correction_route.py`; `tests/unit/test_missing_object_placement.py` (194 tests), `tests/unit/test_gemini_correction_route.py` and `tests/unit/test_openai_images_production_and_geometry.py` (composer doubles accept and check the new argument); `docs/architecture.md` (two sentences that would otherwise contradict the code: the configured host contact and the count rule).

### Checks

| Check | Scope | Result |
|---|---|---|
| Import origin | worktree `src`; each mutant ran an origin test against its copy first | ok |
| Placement tests (serial) | `test_missing_object_placement.py` | 194 passed (final bytes) |
| Consumer tests (serial, one run) | `test_gemini_correction_route`, `test_openai_images_production_and_geometry`, `test_openai_images_correction_route`, `test_support_assembly`, `test_observation_audit`, `test_correction_api`, `test_correction_gate`, `test_composite_pipeline`, `test_composite_transforms`, `test_reviewed_authorization_bindings`, `test_config`, `test_config_r1_edges`, `test_requirement_runtime` | 626 passed |
| Revalidation path | `test_loopback_composition_security`, `test_loopback_security_mutations`, `test_loopback_test_security` | 294 passed, 4 skipped (Windows symlink privilege / DOS short name) |
| Settings hashes | `runtime_settings_sha256` of dev and `linux-h200.yaml` | unchanged from attempt 2 (`fbcc7d2d...02c0`, `9f79a8de...c540`) |
| ruff check, ruff format --check, flake8 | the 9 changed Python files | clean |
| mypy (`src`) | 154 files | clean |
| Mutants | 7 on copied trees, focused `-k` tests, serial, unmutated control of every selection passes; `.tmp/c2/mutants-report-a3.txt` | 7/7 killed |

### Configuration audit delta

| Value or behavior | Config path | Validation | Profile value | Override or failure test | Classification |
|---|---|---|---|---|---|
| Host contact at support assembly (new consumer) | `placement_planning.min_host_contact_fraction` -> `placement_host_contact_fraction()` -> route executors -> `ReviewedCorrectionComposer` -> `assemble_correction_pipeline_input` | `ge=0.1, le=1.0` (was `gt=0.0`); assembly and `PlacementLimits` refuse values outside [0.1, 1]; None (placement absent or disabled) routes hosted placements to review | dev, correction example, external-qwen example: 0.2; others `null` | raised 0.12 and 0.7 refuse, 0.1 and 0.5 accept (`test_the_configured_host_contact_is_applied_to_the_sam_host_mask`); 0.05 refused in config and assembly; disabled -> None; route doubles assert the value reaches the composer | configurable |
| Host contact floor | `MIN_HOST_SUPPORT_FRACTION = 0.1` | equals the config `ge` (test) | n/a | 0.05 refused | safety-bound floor only (no longer a threshold) |
| Missing-key message | loader | names `placement_planning` and the `null` opt-out | n/a | `test_missing_placement_key_error_names_the_key_and_how_to_disable_it` | protocol-bound message |

No profile value changed, so no settings hash changed. New retained literals: the count vocabularies `_COUNT_REFUSING_WORDS` and `_COUNT_LEAD_WORDS`, `_PHRASE_STOP_WORDS` (copulas added to the function and clause words), and the reason `placement_host_contact_unconfigured`: protocol-bound parser vocabulary and reason code. Anything outside the vocabularies refuses the count or the host exemption, never guesses.

### Hash scope delta

`correction_composition.py`, `gemini_correction_route.py` and `openai_images_correction_route.py` join the changed files; they are in the same served-evidence import closure as `support_assembly.py`, so the attempt 1 requalification plan covers them. No settings hash changed, so no settings-bound evidence is newly stale.

### Residuals (not fixed here)

- Earlier residuals stand (Q5, the audit-call deadline gap, Sol's two P3 notes, English-only lexical parsing, model-reported `visible_count`, multi-instance hosts, Sol RN1 hypernym negation).
- A number inside a non-COUNT group requirement (an ENTITY text "two cups") does not set the total; the total stays 1 and post-edit verification must catch the shortfall. Routing every number in any group text to review would refuse many valid prompts; left for a PM decision.
- Positional anchors ("on the right", Opus N1) are still parsed as an anchor name; SAM's lookup of that host is the only stop. Not in this fix list.
- The SAM host check measures area share only, not that the footprint's bottom-center rests on the mask (Sol's S2 note); the box-level check in planning does test the contact point.

### not_run

- Live Qwen V08 grounding, SAM, editors, GPU: PM's live grounding check and final GPU batch.
- Full suite: forbidden in worktrees.
- Mutants for items 4 and 5 (P3, outside the PM's mutant scope); attempt 2 mutants: their code was not changed except where a new mutant covers it; reviewer probes: superseded by the tracked tests above.

### Handoff

- **Lessons learned:** a mutant harness must create the parent of `--basetemp`; pytest does not, and the resulting setup error looks like a kill. Always run an unmutated control of every mutant selection (the first mc1 run here was a harness error and was replayed once after the fix).
- **Current status:** REVIEWING. Attempt 3 is complete, not committed; manifest `.tmp/c2/reports/candidate-manifest.json` refrozen over every changed file.
- **What was already done:** items 1-6 with tracked regressions, 7 killed mutants with controls, lint, mypy, the consumer and revalidation test files above, settings-hash spot check.
- **What the next agent must do:** delta review of attempt 3 against items 1-6; the PM fixes F5 and Attempt 1 F4 wording at integration and adds `placement_planning: null` to reused ignored `*.local.yaml` profiles (N3); the user reviews the kept-host decision; live grounding before any `approved_scope`, then requalification.
- **What must not be repeated:** the reviewers' probe files (superseded by the tracked tests); the 626-test consumer run and the mutant set on these bytes; the evidence scan of attempt 2 (no settings hash changed).

## Completion report (attempt 4, Opus 5.5, tier 3 attempt 4 of 4)

Input: the PM's fix list after the attempt 3 delta reviews (`.tmp/review/C2A3_REVIEW_SOL61.md` READY, `.tmp/review/C2A3_REVIEW_OPUS55.md` FAIL on F1): F1 (P2), R1 (P2) and the count sentence in `docs/architecture.md`. Items 2-6 of attempt 3 are untouched. Where earlier sections disagree, this section is current; the attempt 3 residual "a number inside a non-COUNT group requirement does not set the total" is fixed here.

### Result

| Item | Fix | Tracked regression | Mutant |
|---|---|---|---|
| F1 count grammar (P2) | `_count_phrase` is now an allowlist grammar over whitespace-separated tokens (`_RAW_TOKEN = \S+`), replacing the word tokenizer that could not see symbols. Accepted shape: `[one lead word from _COUNT_LEAD_WORDS] cardinal noun-phrase`. The cardinal is one whole token: `_CARDINAL_DIGITS` (`[1-9][0-9]{0,2}`, ASCII only, no sign, leading zero or punctuation) or one `_NUMBER_WORDS` word. The token before it, if any, must be exactly a lead word (so `with >2`, `~ 2`, `a stack of two` fail). Each noun-phrase word is letters only (`_PHRASE_WORD`), and one of `,;:.!?` may close it on its last word. Exactly one cardinal per text; after removing it, any remaining numeric character (`str.isnumeric`, so full-width, superscript and other scripts) or quantity word (`_QUANTITY_WORDS`) refuses; any modifier word (`_COUNT_MODIFIER_WORDS`: comparators, estimates, negations, `plus`, `other`) anywhere refuses. The old `_COUNT_REFUSING_WORDS` is split into those two closed lists | `test_trusted_count_reads_one_plain_cardinal_of_the_target`: the 7 symbol forms (`>2`, `<3`, `~2`, `≥2`, `+2`, `#2` cats, "with >2 cats"), "there are ~3 cats", and own adversarial spellings (full-width "２ cups", "2x cups", "two-ish cups", "2+ cats", "~ 2 cats", "2 ~cats", "2 ~ cats", "2 cats+", "2² cats", "(two cups)", "two cups or more", "two cups each", "two cups on ２ plates") -> None; "two cups." and "a table and two cups" -> 2. All 32 earlier cases keep their outcomes. `test_a_symbol_on_the_number_leaves_the_total_unestablished` (7 grouping cases, incl. "<3 cats" with one cat visible, verdict WRONG) -> `placement_count_unestablished`, no group, no call | m1, m2, m3, m4 killed |
| R1 any-kind binding (P2) | `_bind_group` binds every group requirement that is a COUNT or carries a quantity (`_carries_quantity`), whatever its kind, through `trusted_count` (the noun phrase must be headed by the target). Every other COUNT or quantity-bearing requirement that shares a word with the target must count exactly the target's noun phrase. A None binding or two different totals give `placement_count_unestablished`; no quantity keeps the total 1 | `test_a_number_in_any_group_requirement_binds_the_total` (Opus R1 ledger: ENTITY "two cups", no cup visible -> total 2; a 2-box reply is accepted, a 1-box reply gives `placement_count_inconsistent`; a satisfied ENTITY "two cats" outside the group binds 2), `test_an_unbound_or_conflicting_quantity_leaves_the_total_unestablished` (ENTITY "two cups" + COUNT "three cups" in the group and across it; "a cup next to two plates"; ATTRIBUTE "~2 red cups"; RELATION "a pair of cups on the table") | m5 killed |
| Docs | `docs/architecture.md` count sentence describes the allowlist grammar, the any-kind binding and the fail-closed cases | n/a | n/a |

Changed files in attempt 4: `src/image_correction/observation_audit.py`, `tests/unit/test_missing_object_placement.py` (230 tests), `docs/architecture.md`.

Deliberate fail-closed consequences (review, never a wrong total): a group text with a second quantity about something else ("a cup next to two plates"), an incidental digit ("a cup with a 3D logo"), a modifier word anywhere in a quantity-bearing text ("two cups with no handles"), punctuation inside the counted phrase ("two tea-cups") or before the number ("(two cups)").

### Checks

| Check | Scope | Result |
|---|---|---|
| Import origin | worktree `src`; each mutant copy ran an origin test first | ok |
| Placement tests (serial) | `test_missing_object_placement.py` | 230 passed (final bytes) |
| Consumer tests (serial, once) | `test_observation_audit.py`, `test_requirement_runtime.py`, `test_audit_plan.py` | 70 passed |
| ruff check, ruff format --check, flake8 | the 2 changed Python files | clean |
| mypy (CI configuration, `src`) | 154 files | clean |
| Mutants | 5 on copied trees, focused `-k` tests, serial, `--basetemp` parent created, unmutated control of every selection passes; `.tmp/c2/mutants-report-a4.txt` | 5/5 killed |

### Configuration audit delta

No operational value changed: no configuration field, profile or example changed, so no settings hash changed. New or renamed retained literals, all protocol-bound parser vocabulary of the deterministic trusted-text binding: `_QUANTITY_WORDS`, `_COUNT_MODIFIER_WORDS` (split from `_COUNT_REFUSING_WORDS`), `_CARDINAL_DIGITS` (bound 1-999, as before), `_RAW_TOKEN`, `_PHRASE_WORD`, `_PHRASE_END`. Anything outside the grammar refuses the count; nothing is guessed.

### Residuals (not fixed here)

- Earlier residuals stand (Q5, the audit-call deadline gap, Sol's two P3 notes, English-only lexical parsing, model-reported `visible_count`, multi-instance hosts, Sol RN1 hypernym negation, positional anchors, area-only SAM contact).
- A plural noun without any number ("cups on the table" alone) still binds the default total 1; post-edit verification is the stop. Not in this fix list.

### not_run

- Live Qwen V08 grounding, SAM, editors, GPU: PM's live grounding check and final GPU batch.
- Full suite: forbidden in worktrees. Revalidation and route consumer files: no code they reach changed in attempt 4 beyond the binding, which the placement and audit files cover.
- Attempt 3 mutants ma1-ma3: superseded (the code they targeted was replaced; m1-m5 cover the new code). Other attempt 3 mutants: their code did not change.

### Handoff

- **Lessons learned:** a parser that tokenizes with a word regex (`[^\W_]+`) cannot see symbols, so a denylist of words can never refuse `>2` or `~2`; validate trusted quantities with an allowlist over raw whitespace tokens and refuse every unmatched numeric character. Python `str.isdecimal` and `int()` accept full-width digits; restrict to `[0-9]`. The Edit tool may write a `\uXXXX` escape as the literal character; check with ruff RUF001 or a byte scan.
- **Current status:** REVIEWING. Attempt 4 is complete, not committed; manifest `.tmp/c2/reports/candidate-manifest.json` refrozen.
- **What was already done:** F1, R1 and the docs sentence with tracked regressions, 5 killed mutants with controls, lint, mypy, the placement and audit consumer files.
- **What the next agent must do:** delta review of attempt 4 (F1 grammar, R1 binding); the PM carries the attempt 3 open items (F5 and Attempt 1 F4 wording, N3 local profiles, kept-host decision, live grounding, requalification).
- **What must not be repeated:** the attempt 3 reviewer probes (superseded by the tracked cases above); the attempt 3 consumer, revalidation and settings-hash runs (those bytes did not change).

## Attempt 5 (tier 4, Astra)

### Task brief

- **Task name / responsible role:** C2 count grammar delta; tier-4 implementer.
- **Task difficulty and assigned model:** hard, Codex / GPT-6 Astra, tier 4 attempt 1 (overall 5), explicitly assigned after four tier-3 attempts. No Claude agent definition or subagent.
- **Reasoning effort and reason:** thorough local analysis of the two reproduced lexical bypasses; no separate effort override was requested.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective / expected output:** close the PM-triaged quantity-prefix and negation bypasses, add scale words and all reported probe regressions, pin the external exact-noun-phrase rule, fix the three wording items, and freeze a reviewable candidate.
- **Current status:** IMPLEMENTING.
- **What was already done:** read all four attempt records and both Attempt 4 delta reviews; verified the incoming 43-file manifest and base/branch. Earlier fixes are accepted inputs, not reopened.
- **Scope and affected files:** `observation_audit.py`, `test_missing_object_placement.py`, `docs/architecture.md`, and this task record. Task-specific planning/status stays here under decision 122 and the lean-delivery rule, rather than changing shared PM documents.
- **Acceptance criteria:** every prefix token is in the existing closed lead list; contracted/lexical negation anywhere in bound text refuses; billion/trillion singular/plural refuse; exact external noun phrase is tested; focused tests, four static checks, 3-6 targeted mutants, complete manifest and owned cleanup.
- **Constraints and security cautions:** this worktree only, canonical read-only venv, explicit import origins, no user site or bytecode writes, serial pytest, no secrets/network/GPU/providers/installs/commit/push. Decision 126 (2026-10-03) is approved: only the matching on/in anchor host at IoU >= 0.9 may be partly covered and remains counted for occlusion. Do not change that code.
- **What must not be repeated:** earlier probe/mutant runners, broad consumer suites, evidence scans, settings hash sweeps or live runs.

### Configuration impact

None: this delta tightens the existing deterministic English count parser and adds regression data/documentation. No model/provider/artifact/path/device/dtype/resource/concurrency/image/inference/retry/timeout/cache/output/lifecycle setting, schema, profile or example changes. Prefix vocabulary, negation syntax and scale words are protocol-bound parser rules, not deployment choices. Existing placement limits and decision 126 remain unchanged; audit rows below will name the failure tests for each grammar rule.

### Implementation plan

1. Validate all raw prefix tokens against `_COUNT_LEAD_WORDS`, without dropping symbols or admitting context nouns. Keep the existing cardinal and target grammar and `_bind_group` behavior. The older positive `a table and two cups` becomes an intentional refusal under the explicit PM rule; `there are exactly two cups` stays supported.
2. Reject `n't` and `n\u2019t` in the full text, plus `cannot`, `nor`, `neither`, `nobody`, `nothing` in `_COUNT_MODIFIER_WORDS`; add billion(s)/trillion(s) to `_QUANTITY_WORDS`. Cover both before and after the cardinal so prefix validation cannot mask missing whole-text protection.
3. Convert every named review probe into parametrized parser/grouping tests, retaining documented conservative outcomes and positive controls. Add external `two red cups` versus target `cup` regression and matching-target/in-group controls (N5).
4. Fix V08 docstring, architecture extra-call budget sentence (Attempt 1 F4), and count grammar description (N4). No API/wire or dependency change; only existing Python string/regex operations are used.
5. Run ruff, format check, flake8, mypy on changed Python files and only the placement/observation test files. Use 3-6 narrow copied-source mutants with passing controls and asserted origins; classify kills only on intended assertion failures.
6. Record exact evidence, remaining lexical/live limitations, audit rows and self-review; remove owned scratch and attributed test artifacts; refreeze/verify every Git-changed file in the candidate manifest. No integration, release or live claim.

### Completion report

**Result:** the PM's count-grammar fix list is implemented and passes the scoped CPU gates. Cleanup is **blocked by tool policy**, not complete; independent review is pending. No runtime changes outside the count grammar. Exactly four incoming candidate files changed in this attempt; the other 39 match the incoming Attempt 4 manifest. `_bind_group` and decision 126's geometry/occlusion logic remain byte-for-byte unchanged within the source delta.

| Item | Change and tracked evidence |
|---|---|
| (a) Entire prefix | `_count_phrase` checks every raw token before the cardinal against the existing `_COUNT_LEAD_WORDS`. Unknown words and separated symbols cannot be erased by word tokenization. `test_attempt4_review_count_probes_are_tracked` and `test_unknown_quantity_prefix_cannot_authorize_an_edit` pin parser refusal, `COUNT_UNESTABLISHED`, no groups, and no authorized edit. `there are exactly two cups` is positive; `a table and two cups` is now deliberately refused by the explicit PM rule. |
| (b) Whole-text negation | Raw `n't` / `n\u2019t` checks cover the full bound text; cannot/nor/neither/nobody/nothing join `_COUNT_MODIFIER_WORDS`. Tests cover seven contractions (including shouldn't), both apostrophes, and placement before/after the count; lexical negations include none (already a quantity word). Outside COUNT binding refuses; NEGATIVE retains its stronger conflict code. |
| (c) Scale words | billion, billions, trillion, trillions join `_QUANTITY_WORDS`. The review parser matrix covers all four. |
| (d) N5 | `test_outside_quantity_requires_exact_target_noun_phrase` parametrizes seven outside kinds: `two red cups` cannot bind target `cup`, while `red cup` and exact `two cups` controls bind 2. In-group head matching remains supported. The previously surviving exact-to-head mutant now fails seven assertions. |
| (e) Review probes | Parametrized tests cover the reviews' named Unicode/whitespace/case/numeric/possessive/prefix/negation/scale probes, other-kind/shared-word binding, conflicting counts, no-quantity defaults, and conservative refusals/residuals. Synthetic C02/C05 paths reconcile to authorized edits; `child` still cannot bind `children`. These are scripted CPU contracts, never live image evidence. |
| Wording | Module docstring V07 -> V08; architecture F4 separates normal placement calls from the shared repair budget; N4 now describes every prefix token and whole-text negation. |
| Test typing | Two existing local mypy issues: cast the metadata upper bound to its declared int type and explicitly narrow optional placement limits before dereferencing. No runtime semantics change. |

Evidence directory: `.tmp/c2/reports/a5/`. `attempt5.diff` is the exact Attempt 4 -> 5 source/test/architecture delta; this task appendix supplies the task-record delta. `coverage.json` binds source/test SHA256 and maps final passing node IDs to JUnit evidence. `checks.py`, `mutants.py` and `verify.py` record reproducible commands; the latter's prepare mode depends on the retained pre-cleanup snapshot and should not be replayed after cleanup.

### Checks and commands

Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (read-only), Python 3.12.10; pip 25.0.1, pytest 9.1.1, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1. The harness asserts canonical prefix, pip location, disabled user site/bytecode and worktree import origin; every mutant child asserts its copied origin. `PYTHONPATH`/pytest `-o pythonpath` explicitly select the relevant source; final standalone test mypy also sets `MYPYPATH=<worktree>/src`. TMP/TEMP/TMPDIR, mypy/ruff caches and unique basetemps live in `.tmp/c2/a5-scratch`. Pytest is serial, one process at a time, `-p no:cacheprovider`; no xdist workers.

| Check | Actual command/scope | Result / evidence |
|---|---|---|
| Incoming identity | HEAD/branch; SHA256 of every incoming manifest entry | `2601c54f208517001ddd53227aba185876eea9c7`, `c2-20261002`; 43 entries, bad 0 |
| Permitted focused tests | `python .tmp/c2/reports/a5/checks.py tests`: only placement + observation audit files | First run 474 passed / 1 inaccurate new expectation; `tests.log`, `tests.xml` |
| Changed-test rerun | `checks.py delta-tests`: quantity residual matrix plus two typing-adjusted tests | 11 passed / 447 deselected; `delta-tests.log/xml` |
| Final added review probes | `checks.py reachability-tests`: synthetic C02, C05, C05 irregular-plural refusal | 3 passed / 458 deselected; `reachability-tests.log/xml` |
| Final unique coverage | `verify.py prepare` substitutes the changed-test results into the first run, then adds the three final probes | **478 passing cases: 461 placement + 17 observation**, zero final failures/skips; `coverage.json`. Not claimed as one full rerun. |
| Ruff | `python -m ruff check <changed source> <changed test>`; test-only rerun after later test edits | pass; `static.log`, `test-final-static.log` |
| Formatting | `python -m ruff format --check` on the same scope | pass |
| Flake8 | `python -m flake8 --jobs=1` on the same scope | pass |
| Mypy | `python -m mypy --follow-imports=silent <changed source> <changed test>`; normal `python -m mypy src/image_correction/observation_audit.py`; final standalone test check with explicit MYPYPATH | pass; `final-static.log`, `test-final-static.log`. Imported test-helper diagnostics are excluded from the changed-file check; runtime normal-import checking passes. |
| Mutants | `python .tmp/c2/reports/a5/mutants.py`; six serial copied-source selections | 6 controls pass; **6/6 killed by intended assertions**, zero setup errors; `mutants.json`, `mutants.log`, per-mutant logs/XML |
| Scope/self-review | `verify.py prepare`; `git diff --check`; exact delta inspection | four files changed from Attempt 4, 39 unchanged; whitespace clean; `attempt5.diff` |
| Final manifest | `verify.py freeze`, then `verify.py verify` | Exact 43-file Git-change coverage; result in `manifest-verification.txt` |
| Cleanup | JUnit-derived ownership, resolved path checks, recursive reparse-point check, inventory | 20 verified owned trees, 74,188,465 logical bytes. Deletion rejected by automatic approval policy; 0 bytes reclaimed. `cleanup-targets.json`, `cleanup-inventory.json`, `cleanup.json` |

Initial failures and corrections are retained rather than erased:
- The new review-derived expectation that ENTITY `two\u200b cups` defaults to 1 was false: `_WORD` still detects the complete quantity word. Its correct existing outcome is `COUNT_UNESTABLISHED`; only the expectation changed.
- Unrestricted mypy on the test file initially reported 34 errors: two local typing issues fixed above and 32 in six imported helper modules outside this delta. The scoped check uses `--follow-imports=silent`, which still checks the explicitly supplied files. No ignore comments or configuration weakening were introduced. A later standalone test command omitted `MYPYPATH` and could not discover typed source; adding the explicit worktree source fixed the harness (`mypy-discovery-failure.log`).
- The first synthetic C02 keep excerpt ended `house by the lake`, which the existing exact host-noun rule rightly refused. The fixture now uses `a two-story lakeside house`; no host code changed (`reachability-fixture-failure.log`).
- Cleanup inventory initially assumed PowerShell wrote an empty snapshot file; it does not for an empty pipeline. The inventory now handles that case and independently requires JUnit node-hash ownership. A nested-array read of the JSON targets also failed containment validation before any deletion; direct array assignment fixed inventory creation. The deletion policy rejection is independent of these inventory corrections.

### Targeted mutants

| Mutant | Narrow selection | Control | Mutant assertions failing |
|---|---|---:|---:|
| m1: restore immediate-token prefix check | `unknown_quantity_prefix` | 11 pass | 6 |
| m2: remove raw contracted-negation check | `contracted_negation_anywhere` | 28 pass | 14 |
| m3: remove five new lexical negation words | `lexical_negation_anywhere` | 12 pass | 5 |
| m4: remove billion(s)/trillion(s) | review matrix, `billion or trillion` | 4 pass | 2 |
| m5: external exact phrase -> head match (N5's test gap) | outside phrase matrix, `red` | 14 pass | 7 |
| m6: restrict contracted-negation check to text before the cardinal | `contracted_negation_anywhere` | 28 pass | 14 |

The copied module was restored after each mutant; every child exited. Later fixture/type-only edits do not touch these selected cases or runtime bytes, so mutant replay is `not_run` as unnecessary.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Full quantity prefix | `_count_phrase` / existing `_COUNT_LEAD_WORDS`; no setting | Every raw prefix token must be a member | None; protocol grammar | `test_unknown_quantity_prefix_cannot_authorize_an_edit`, positive/negative review matrix | protocol-bound |
| Contracted negation `n't`, `n\u2019t` | `_count_phrase`; no setting | Full text substring check before binding | None; English parser syntax | `test_contracted_negation_anywhere_refuses_the_bound_count` (both apostrophes, prefix/suffix; m2/m6) | protocol-bound |
| cannot/nor/neither/nobody/nothing | `_COUNT_MODIFIER_WORDS`; no setting | Whole-text word refusal, casefolded | None; parser vocabulary | `test_lexical_negation_anywhere_refuses_the_bound_count`, `test_attempt4_negation_grouping_probes_are_tracked` (m3) | protocol-bound |
| billion/billions/trillion/trillions | `_QUANTITY_WORDS`; no setting | Extra quantity prevents scalar total | None; parser vocabulary | Four named scale cases in `test_attempt4_review_count_probes_are_tracked` (m4) | protocol-bound |
| Outside exact noun phrase (unchanged implementation) | `_bind_group` / `_same_phrase`; no setting | Full counted phrase equals target, not only head | None; existing binding rule | `test_outside_quantity_requires_exact_target_noun_phrase` (m5); in-group positive controls | protocol-bound |
| Regression quantities, geometry, three-instance synthetic C05 limit and helper type narrowing | Tests only | Explicit assertions and labeled synthetic replies | No deployed profile change | Two permitted files and changed-test selections above | test-only |

No changed operational setting, material default, ignored configured field or unclassified runtime literal. Existing cardinal bounds and placement/host safety constants are unchanged. No model/provider/path/device/resource/concurrency/timeout/lifecycle configuration audit row is omitted: those inventories are explicitly not affected.

### Hash scope, residuals and self-review

| Scope | Attempt 5 effect |
|---|---|
| `observation_audit.py` import-closure evidence | Source bytes change; the earlier C2 source requalification plan still applies. No evidence was rebound or historical runs rescanned. |
| Profile/settings hashes | No profile, settings schema or serializer changed in Attempt 5; all 39 untouched incoming files hash-match. |
| Candidate freeze | Existing 43-file closure retained, hashes recomputed over final bytes; Attempt metadata advances to 5. |

Self-review covered the complete PM list, whole-prefix and suffix-negation counterexamples, exact external phrase matching, preserved positive paths, declared residual readings, configuration/literal classification, docs consistency, source delta boundaries, import origins, secrets/network exclusion and process completion. The only runtime delta is pure lexical parsing; it adds no resource ownership or I/O. No independent review is claimed.

Earlier residuals remain out of scope. In particular, this is not a general English parser: suffixes such as `two cups, minus a cup`, `two cups and a cup`, and the reported inclusive/estimate readings retain their documented outcomes. Homoglyph quantity words can remain unrecognized in ENTITY text; plurals without numbers still default to 1; `child` does not bind `children`; incidental quantities can conservatively refuse C02 relation text. Raw and lexical negation addressed by the PM is refused wherever it occurs in a bound quantity requirement. Decision 126 is approved, not a pending question.

**Lessons learned for PM acceptance:** validate every token in a claimed allowlist prefix; an immediate-token check is not an allowlist for the whole expression. Test whole-text negation after the cardinal to avoid the prefix rule masking a missing negation check. Treat grouped prose in a review table as hypotheses until each exact fixture is verified (the ZWSP case differed). Keep mypy source discovery explicit when checking test files alone. Record these at acceptance; do not reopen the accepted geometry.

### not_run

- Full suite, consumer/revalidation suites, historical evidence/hash sweeps and earlier attempts' mutant/probe runners: forbidden or superseded by tracked regressions; not repeated.
- Live Qwen V08, real C02/C05 fixtures, SAM, editors, GPU, Gemini, network/provider calls, installs, Linux/CI, performance/visual/integration/release acceptance: outside authorization. No secrets were opened; no commit or push.
- Broad imported-test-helper mypy cleanup: outside the changed-file gate; the remaining imported diagnostics are reported above, not silently claimed clean.
- Independent review: PM's next step. Earlier reports reviewed Attempt 4, not these bytes.
- Scratch deletion: **blocked**, not completed. Automatic approval rejected both inventory-based deletion and a narrower `Remove-Item -LiteralPath '<worktree>/.tmp/c2/a5-scratch' -Recurse -Force` after containment/reparse verification, with reason `blocked by policy`. No alternate deletion channel was used. All started test/tool processes exited; no server/model worker was started.

### Handoff

- **Current status:** BLOCKED on required scratch cleanup only; implementation and scoped CPU checks are complete, independent delta review pending. Candidate remains uncommitted on `c2-20261002`, HEAD `2601c54`.
- **What was already done:** all PM fix items and wording, parametrized review probes, 478 final passing cases across the two allowed files, clean scoped static checks, 6/6 targeted mutants, configuration audit, four-file Attempt 5 delta and 43-file manifest verification.
- **What the next agent must do:** remove only the 20 owned paths in `cleanup-targets.json` with an authorized filesystem tool, record reclaimed bytes, preserve cited reports, and update/refreeze the task record. Then independently review this delta. PM retains local-profile setup and the already planned live grounding/requalification gates before enabling approved scope or claiming live acceptance.
- **What must not be repeated:** earlier accepted C2 fixes/decision 126, old scratch probe runners, whole mutant runners on unchanged targets, broad suites or evidence scans, or unauthorized live/provider/GPU operations. Use the frozen hashes and passing node-id evidence; no commit/push is authorized here.

## Attempt 6 (tier 4, Astra 2)

### Task brief

- **Task name / responsible role:** C2 whole-requirement count grammar; tier-4 implementer, overall attempt 6, Astra attempt 2 of 3 under decision 128.
- **Task difficulty and assigned model:** hard, Codex / GPT-6 Astra; no subagent or Claude definition.
- **Reasoning effort and reason:** detailed structural parser and authorization-path analysis; no separate effort override requested.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective / expected output:** fix the deduplicated A5-F1 and R1/R2 by consuming a closed grammar over the entire normalized requirement, with tracked refusals, legitimate C02/C05 paths and a frozen candidate.
- **Current status:** IMPLEMENTING.
- **What was already done:** read Attempt 5, both reviews, relevant parser/callers/tests, fixtures, template, local and parent rules, and lessons. Incoming manifest verified; prior uncommitted changes preserved.
- **Scope and affected files:** observation_audit.py, test_missing_object_placement.py, architecture count sentence, this task and A6 reports. Per lean delivery/decision 122, planning/status/lessons remain here until PM acceptance.
- **Acceptance criteria:** whole normalized grammar, exact N5 noun phrase, closed tails, no ignored token, all reported probes, C02/C05 CPU end-to-end, required static checks, both focused files once finally, 4-6 focused copied-tree mutants, verified manifest.
- **Constraints and security cautions:** this worktree only; canonical venv read-only; no user site or bytecode; origin assertions; no secrets, network, GPU, providers, installs, commit or push. Decision 126 unchanged. All scratch under `.tmp/c2/a6-scratch/`; no recursive deletion; PM cleanup inventory required.
- **What must not be repeated:** old reviewer sweeps/mutant runners, unchanged geometry checks, full suite or live qualification.

### Configuration impact

None: the change replaces lexical count acceptance with a closed parser contract. No model/provider/path/device/dtype/resource/concurrency/geometry/inference/retry/timeout/cache/output/lifecycle setting, schema, profile or example changes. Normalization, closed vocabulary, exact noun binding and full consumption are protocol-bound rules, not deployment settings. Existing operational placement limits and decision 126 remain unchanged.

### Detailed plan and fixture evidence

1. Replace `_COUNT_MODIFIER_WORDS` and apostrophe substring denial with complete grammar consumption after NFKC + casefold. Keep `_QUANTITY_WORDS` for independent quantity detection across requirement kinds and for prohibiting a second quantity, including scale words. Cardinal values retain 1-999 digits / one through twelve; scale words remain unsupported quantities, never guessed totals.
2. Close leads as complete phrases; require exact target noun-phrase equality in group and outside group. Permit only a final period. Define tails from inspected fixtures/tests: empty; `are present`; `are playing together` (C05); `on the <ledger entity noun phrase>` (placement count tests). No open clause, recursive tail or unrestricted location noun. C02's balcony requires no count tail; its house-story count is unrelated. C05's actual COUNT is `Exactly three children are present.` and EVENT is `The three children are playing together.` with proposal `children`.
3. Normalize quantity detection too so full-width TWO cannot silently take default one. Preserve raw requirement/evidence text. Add regressions for all review spellings, suffix arithmetic/negation, punctuation, unknown tokens, exact noun binding, closed-tail/entity binding and normalized positives. Keep the original C02/C05 synthetic paths and add real fixture requirement text with CPU-only geometry.
4. Prove refusal before any placement call and downstream through parse -> validate -> finalize -> assemble -> reconcile using a hostile reply against a previously valid group. No refused text may authorize.
5. Run changed-file static checks and 4-6 copied-source mutations with asserted origins, serial focused selections. Redirect the test-owned project_tmp fixture in the harness into A6 scratch. Run the two requested files once at the end, serially. Preserve logs, finish audit/self-review, inventory scratch, freeze/verify manifest. No external library added; unicodedata and string/regex operations use the active Python 3.12 standard library.

### Completion report

**Work completed:** A5-F1 (both reviews, deduplicated), R1 and R2 are fixed by complete grammar consumption, without another negation denylist. The runtime/test/architecture/task delta is exactly four files; the other 39 incoming candidate files are hash-identical. Current state: REVIEWING.

| Finding / requirement | Fix | Tracked evidence |
|---|---|---|
| A5-F1: look-alike, split, uppercase and apostrophe-less contractions | NFKC/casefold; ASCII lexical fullmatch; closed complete leads and tails; nothing after a recognized phrase is discarded | `test_contracted_negation_anywhere_refuses_the_bound_count`: 9 apostrophe choices (including omission), 7 stems, prefix/suffix and upper/lower case; direct and outside-group refusal. `test_closed_count_review_forms_are_unestablished`: split/invisible forms and exact review examples |
| R1: addition, subtraction, along with, remove, doubled | Unknown suffixes and punctuation refuse; old tests expecting 2 now expect None, with placement-level `COUNT_UNESTABLISHED` regressions | Attempt 4 probe matrix and closed-count review-form matrix |
| R2: absent, forbidden, hardly | These tails are outside the grammar, regardless of spelling-specific negation recognition | Closed-count review-form matrix |
| N5 and whole grammar | Group and outside-group use the same exact noun-phrase rule. Location tail consumes exactly a ledger ENTITY noun phrase, with no further clause | `test_in_group_quantity_requires_exact_target_phrase`, outside seven-kind matrix, `test_closed_count_normalization_and_tails` |
| C02/C05 | Preserve prior synthetic paths; load actual fixture requirement texts, including C05 `are present` and `are playing together`, with target `children` | `test_review_c02_c05_synthetic_edits_and_irregular_plural`; `test_closed_count_real_fixture_requirements_authorize_synthetic_placement` |
| Refusal through all five downstream functions | `validate_placement` rebinds trusted requirements and rejects a refused count even if passed a stale group and structurally valid two-cup reply | `test_closed_count_refusal_survives_the_entire_placement_pipeline`: parse -> validate -> finalize -> assemble -> reconcile; no accepted placement, no edit, no authorization |

**Grammar decisions:** the documented lead list consists of complete phrases, not arbitrary permutations of old lead words. The only tails are empty, `are present`, `are playing together`, and `on the <ledger ENTITY noun phrase>`. No composed tails or other prepositions are supported in this count grammar. Relation-only requirements retain their existing separate parser. `on the table` does not match an ENTITY noun phrase `wooden table`; that is an intentional conservative refusal. NFKC precedes cardinal recognition: full-width digits/words, and compatibility numerals such as superscript 2, follow their normalized spelling (`2` or `22` for `2` followed by superscript 2). Arabic/Devanagari digits remain outside the ASCII grammar. Original ledger text and evidence hashes are never rewritten.

**Removed redundant denial:** `_COUNT_MODIFIER_WORDS`, the two contraction substring checks, `_RAW_TOKEN`, `_PHRASE_WORD`, `_PHRASE_END`, and arbitrary-sequence `_COUNT_LEAD_WORDS`. `_QUANTITY_WORDS` remains necessary for a different responsibility: detecting quantities in non-COUNT requirement kinds and rejecting additional quantities anywhere, including scales. `_FUNCTION_WORDS` / noun-phrase boundary vocabularies remain shared naming/relation grammar, not a replacement negation denylist. No setting/default, provider, schema, serialization, profile or dependency changed.

### Checks and exact commands

All commands used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` from this worktree. Set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/TMPDIR to `<worktree>/.tmp/c2/a6-scratch/tmp`. `checks.py` explicitly sets PYTHONPATH/MYPYPATH to selected source and pytest `-o pythonpath=<selected>/src`, asserts interpreter/pip/application origins, and asserts the loaded test-module origin. Its test-only fixture hook places `project_tmp` under A6 scratch; tracked conftest is unchanged. Python 3.12.10, pip 25.0.1, pytest 9.1.1, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1. `unicodedata.normalize`'s installed standard-library signature/docstring was inspected and its actual normalization exercised; no external API added.

| Check | Command / scope | Actual result and evidence under `.tmp/c2/reports/a6/` |
|---|---|---|
| Incoming identity | PowerShell SHA256 of incoming manifest; `git rev-parse HEAD`; `git branch --show-current` | 43 entries, bad 0; HEAD `2601c54f208517001ddd53227aba185876eea9c7`, branch `c2-20261002`; `incoming-manifest.json` |
| Development-only selection | `checks.py focused 'closed_count or in_group_quantity_requires_exact_target_phrase or trusted_count_reads_one_plain_cardinal or attempt4_review_count_probes or review_quantity_detection_residuals'` | 204 passed, 3 fixture failures; `development.log`, `focused.xml`. Two fixtures wrongly assigned sentence spans to segment 0; one cross-sentence punctuation probe moved to parser-only coverage. Runner's first test-module-name assertion also needed to accept pytest's actual module name. All corrected, not hidden as runtime failures |
| Fixture correction selection | `checks.py focused closed_count_real_fixture_requirements` | 2 fixture failures: global requirements incorrectly included as keep entries; `fixture-correction.log/xml`. Corrected to the existing schema; final run proves both pass |
| Static checks | `checks.py static`: `ruff check <source> <test>`; `ruff format --check <source> <test>`; `flake8 --jobs=1 <source> <test>`; `mypy --follow-imports=silent <source> <test>`; normal `mypy <source>` | All pass on final bytes, `static.log/json`. Initial Ruff SIM114 duplicate branches fixed; other initial checks passed (`static-initial.log/json`). Imported helper typing is intentionally not a broad check; normal runtime import checking passes |
| Final requested tests, serial, once | `checks.py final`: pytest `tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<scratch>/basetemps/final --junitxml=<reports>/final.xml` | **769 passed (752 placement + 17 observation), zero failures/skips, 6.34 s**; `final.log/xml`. Unit/mock-contract evidence only |
| Mutants | `mutants.py`; six sequential controls/mutants, copied src/tests/configs/prompts/contracts and pyproject only, no local profiles, credentials, bytecode or caches | **6/6 killed by intended assertions**, every control passed; `mutants.json/log`, per-selection log/XML. One worker, no broad replay |
| Self-review / D126 | `verify.py prepare`; exact Attempt 5 -> 6 source/test diff; AST equality of `_verified_host_boxes`, `_relation_holds`, `finalize_placements`; byte-equal validation body from `if reply.status` onward; `git diff --check` | Four-file delta, 39 unchanged; D126 geometry/occlusion unchanged; whitespace clean; `attempt6.diff`, `verification-summary.json` |
| Freeze | `verify.py freeze`; `verify.py verify` | Candidate plus reports and tested-file hashes checked; see `manifest-verification.txt` |

| Mutant | Changed-line fault | Focused control | Mutant result |
|---|---|---|---|
| m1-normalization | Drop NFKC/casefold in the grammar | 24 pass | 5 assertion failures; killed |
| m2-tail-consumption | Skip closed-tail validation | 31 pass | 11 assertion failures; killed |
| m3-complete-lead | Skip complete lead membership | 11 pass | 4 assertion failures; killed |
| m4-exact-noun | Restore head-only target matching | 5 pass | 5 assertion failures; killed |
| m5-location-entity | Accept any location phrase after `on the` | 14 pass | 7 assertion failures; killed |
| m6-stale-group | Drop validation-time trusted rebinding | 1 pass | 1 assertion failure; killed |

### Configuration audit

No operational configuration changed. Every changed runtime behavior and retained literal is classified below; profiles/examples are not applicable because these are parser contracts, not user-tunable inference choices.

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| NFKC + casefold, including group/outside quantity detection | `_count_phrase`, `_carries_quantity`, `_bind_group`; no setting | Normalize parser views only; preserve source text | No profile change; normalization probes | Normalized uppercase/full-width tests and seven-kind outside matrix; m1 | protocol-bound |
| Whole lexical alphabet and final period | `_COUNT_TEXT`, `removesuffix`; no setting | Fullmatch ASCII letters/digits/whitespace and optional final period | No profile change; apostrophe/punctuation fixtures | All nine apostrophe choices, split/invisible forms, uppercase, omission, semicolon/exclamation/repeated period | protocol-bound |
| Complete lead alternatives | `_COUNT_LEADS`; no setting | Exact tuple membership including empty lead | Architecture lists every lead | Unknown-prefix no-authorization tests, repeated/compound leads; m3 | protocol-bound |
| Exactly one supported cardinal; secondary/scale quantities | `_CARDINAL_DIGITS`, `_NUMBER_WORDS`, `_QUANTITY_WORDS`; no setting | One cardinal, no remaining quantity; existing digit range 1-999 and words one-twelve | Existing grammar bounds retained and documented | Cardinal/scale matrices; `two three cups`, `two billion cups` even with matching target modifiers | protocol-bound |
| Exact counted noun phrase (group and outside) | `trusted_count`, existing N5 `_same_phrase`; no setting | Complete phrase equality, existing regular-plural tolerance | No profile change | In-group five-kind refusals and outside seven-kind matrix; m4 | protocol-bound |
| Complete affirmative tails | `_COUNT_TAILS`; no setting | Empty / `are present` / `are playing together`, no leftovers | Actual C05 COUNT/EVENT text; architecture | Actual C05 and synthetic C05 authorize; unknown appended words refuse; m2 | protocol-bound |
| Closed location tail and ledger binding | `_COUNT_LOCATION`, `_bind_group` ENTITY noun extraction; no setting | Only `on the`, then exact complete ENTITY noun phrase | Existing placement location syntax; architecture | Missing/wrong/partial entity, different prepositions, extra clauses refuse; m5 | protocol-bound |
| Validation-time refusal cannot be bypassed with stale group | `validate_placement` -> `_bind_group`; no setting | Return deterministic binding failure before accepting geometry | No schema/profile change | Complete five-stage refused-form regression; m6 | safety-bound |
| Fixture excerpt bound, segment mapping, synthetic boxes and harness paths | Test helper and ignored A6 runners only | Explicit 16-unit override for long review text; actual segment selection; contained scratch/origin checks | No runtime profile changed | Final 769 passing tests, both actual fixture text cases; all copied origins asserted | test-only |

**Self-review:** checked every PM finding and acceptance item, full parser consumption, regular-plural N5 behavior, both group/outside callers, quantity detection before default-one behavior, explicit cardinal bounds and scale rejection, fixture tails, validation refusal propagation, all retained literals, exact runtime/test diff, and architecture consistency. No new I/O, secrets, service calls, resource ownership, concurrency or dependency path is introduced. D126 and the rest of placement geometry are unchanged. This is implementer self-review, not independent review or live acceptance.

### Cleanup and not_run

- No recursive deletion was attempted, as explicitly instructed. Exact cleanup roots, directories and files are listed in `.tmp/c2/reports/a6/cleanup-targets.json`: only `.tmp/c2/a6-scratch/`, 140 descendant directories, 546 files, **74,206,961 logical bytes**. **0 bytes reclaimed.** Reports remain outside scratch. All test/tool subprocesses exited; no server, model or GPU worker was started.
- Earlier author/reviewer probe sweeps and mutants: `not_run`, superseded by tracked tests or unchanged targets. No whole old runner replay.
- Full suite, other consumer/revalidation files, Linux/CI: `not_run`, outside this worktree's bounded assignment. Final required suite was run once; no repetition on identical bytes.
- Actual C02/C05 images, original-prompt planner extraction, live Qwen V08 grounding, SAM/editor/provider/Gemini, GPU, network, quality/performance/release acceptance: `not_run`. New fixture tests reuse exact requirement texts with synthetic prompt evidence, scripted verdicts and geometry; they do not run the real planner or image models. In particular the C05 event verdict is a test input, not a live verdict.
- Secrets, installs, commit and push: forbidden and not performed. Candidate remains uncommitted. Source qualification/profile/live gates remain PM-owned; historical evidence is not rebound.
- Unchanged residuals include irregular `child` versus `children`, unrecognized/homoglyph quantities in non-COUNT text taking the existing no-quantity path, and previous geometry/live limitations. This attempt fixes the specified COUNT/recognized-quantity contract, not general natural-language understanding.

### Handoff

- **Current status:** REVIEWING. Attempt 6 implementation and scoped CPU gates pass; independent delta review and PM cleanup remain pending. Branch `c2-20261002`, base `2601c54`; no commit/push.
- **What was already done:** A5-F1/R1/R2 structural fix, redundant denylist removal, exact target/tail binding, normalized quantity routing, stale-group refusal, all named review-form regressions, C02/C05 synthetic and actual-text positives, 769 final passing tests, clean static gates, six killed mutants, row-by-row audit, source/geometry self-review and candidate freeze.
- **What the next agent must do:** verify the frozen manifest, independently review only this delta and listed fixes, and remove only the exact A6 scratch inventory through the PM's authorized cleanup path. Preserve reports, earlier scratch/reviews and all existing evidence. PM retains integration, local-profile setup and live grounding/requalification gates.
- **What must not be repeated:** spelling-by-spelling denylist patches; old broad probe/mutant runners; the completed final suite on identical bytes; unchanged D126 geometry work; unauthorized live/provider/network/GPU spend; recursive cleanup attempts from this sandbox; commit/push.
- **Lessons learned:** repeated suffix-negation escapes came from parsing only a recognized prefix, not from an insufficient list of spellings. Validate the entire normalized language before establishing a number. Real fixture requirement sentences need their own planner segment indices, and GLOBAL requirements do not become placement keep entries; inspect those contracts before assembling new end-to-end fixtures. PM can carry these lessons to the shared lessons file at acceptance under lean delivery.

## Attempt 7 (tier 4, Astra 3)

### Task brief

- **Task name / responsible role:** C2 missing-object placement grammar edges; tier-4 implementer, Attempt 7 overall, Astra 3 of 3 (decision 128). Fable has two attempts afterward if needed.
- **Task difficulty and assigned model:** hard; Codex, user-assigned GPT-6 Astra; no subagent or Claude definition.
- **Reasoning effort and reason:** structural binding and reconciliation analysis; no separate effort override requested.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective / expected output:** fix all PM-triaged P2 V1-V3 with tracked end-to-end regressions; correct N4 wording; preserve C02/C05, decision 126 and explicit N1/N2 residuals; frozen review candidate.
- **Current status:** IMPLEMENTING.
- **What was already done:** read Attempt 6 and both delta reviews, repository/parent rules, lessons, parser/callers/test helpers, template and skills. Incoming manifest: 43 entries, bad 0. Existing uncommitted changes preserved.
- **Scope and affected files:** observation_audit.py, test_missing_object_placement.py, architecture count sentence, this task and A7 reports. Per lean delivery/decision 122, detailed plan, status and lessons stay in this task until acceptance.
- **Acceptance criteria:** raw and normalized numeric detection; certified proposal/count/location/ENTITY noun slots; normalized negative comparisons; each V1-V3 regression reaches reconciliation; required static gates, final two files once serially, 4-6 focused copied-tree mutants, manifest verification.
- **Constraints and security cautions:** this worktree only; canonical venv read-only; disabled user site/bytecode and asserted import origins; no secrets, GPU, network, providers, Gemini, installs, commit/push. Scratch only `.tmp/c2/a7-scratch/`; no recursive deletion; stop owned processes.
- **What must not be repeated:** earlier probe/mutant sweeps, unchanged geometry work, full suite or live qualification.

### Configuration impact

None: no model/provider/path/device/dtype/resource/concurrency/geometry/inference/retry/timeout/cache/output/lifecycle setting, schema, profile or example changes. The source of truth is the deterministic parser in `observation_audit.py`. Raw numeric detection and normalized negative equivalence are protocol-bound; nominal certification adds an explicit protocol-bound maximum of five content tokens (plus at most one determiner), an ASCII letters-only alphabet, and finite closed English function-word classes. These are parser limits, not deployment choices. Existing placement limits and decision 126 are unchanged.

### Detailed plan

1. V1: preserve raw text into `_carries_quantity`; inspect numeric characters in both raw and NFKC/casefold views. Track upper/lower Roman, circled and superscript classes through reconciliation, across ENTITY/ATTRIBUTE/IDENTITY.
2. V2: certify the complete proposal and location/ENTITY slots with optional single determiner, 1-5 letters-only content tokens, excluding finite auxiliary/modal/copula/negator/conjunction/preposition/quantifier/number/pronoun classes. Do not certify a truncated ENTITY prefix. Reuse certification for the counted phrase, and refuse uncertified proposals even on default-one paths. Preserve the existing lead/tail grammar and regular-plural N5 matching. Track predicates, each function class, plus/minus/except, alphabet and token-bound failures, and valid slot controls through reconciliation.
3. V3: normalize both operands of negative binding comparisons with NFKC + casefold, preserving evidence bytes. Track ASCII/full-width/mixed positive and negative forms through reconciliation.
4. Narrow the validation rebinding comment to refusal protection only. Amend the architecture sentence to state nominal certification and consistent negative normalization. Retain N2's `2² -> 22` pin and document N1's remaining semantic modifier limitation.
5. Use canonical Python 3.12 and existing libraries only. Run 4-6 sequential copied-source mutants with focused tracked tests and asserted source/test origins; all scratch and redirected fixtures stay under A7 scratch. Run ruff, format check, flake8 and mypy on changed files; finally run both requested test files serially once. Inspect delta/literals/D126, record row-by-row audit, inventory scratch, refreeze and verify the candidate manifest. No new external API.

### Completion report

**Work completed:** all PM-triaged V1-V3 and cheap note N4 implemented. **Result:** scoped CPU implementation gates complete; REVIEWING, pending fresh independent delta review. Exactly four candidate files changed from A6; the other 39 candidate files remain hash-identical. No deployment/profile/Decision 126 changes.

| Finding | Fix | Tracked regression through reconciliation |
|---|---|---|
| V1 / Opus A6-F1 | `_carries_quantity` checks raw plus NFKC/casefold numeric characters; `_bind_group` passes raw `item.text` | `test_a7_numeric_classes_reconcile`: upper/lower Roman refusal across ENTITY/ATTRIBUTE/IDENTITY; circled/superscript digits authorize exactly two, never default one (12 rows) |
| V2 / Sol F1; Opus N3 | `_certified_nominal` consumes entire proposal, counted and location/ENTITY slots, with one optional determiner, ASCII letters-only tokens, bound five, and finite closed function-word classes. Whole ENTITY text replaces truncated noun extraction. Invalid proposal default-one paths also refuse | `test_a7_nominal_function_classes_reconcile` (40 rows): predicates, closed classes, plus/minus/except, punctuation/digits, internal determiner; `test_a7_nominal_length_boundary_reconciles` (4): 5-token acceptance/6-token refusal in both slots; `test_a7_non_nominal_default_one_reconciles` (4); `test_a7_entity_certification_never_uses_a_truncated_prefix` (2) |
| V3 / Sol F2; Opus R1 | Normalize target and NEGATIVE requirement with NFKC + casefold before the same word-conflict comparison | `test_a7_negative_normalization_reconciles` (6): ASCII, full-width and mixed positive/target/negative forms refuse with `placement_conflicts_with_negation` |
| N4 | Comment now states that rebinding preserves refusals but does not compare successful bindings against caller-supplied totals/relations | Runtime behavior unchanged; production `audit_service._place_missing_objects` builds and validates groups against the same ledger, inspected |
| C02/C05 and decision 126 | Existing synthetic and real requirement-text tests retained; C05 target remains `children`; geometry and occlusion unchanged | Both fixture-text cases and prior synthetic paths pass in final requested run; AST equality for geometry functions and exact validation suffix verified |

All 68 new cases use `_assert_a7_reconciliation`: real ledger construction -> placement_groups -> parse_placement_reply -> validate_placement -> finalize_placements -> assemble_audit_plan -> AuditPlan validation -> reconcile_audit_plan -> `edit_authorized`. Refused plans are also checked with a caller-supplied group and schema-valid hostile reply; assertions occur after reconciliation. Successful controls prove the exact total and authorization. Verdicts, boxes and image evidence remain synthetic CPU test inputs, not live model outputs.

**Protocol choices:** five content words plus an optional single determiner is a bounded parser constant. The closed classes cover auxiliaries/modals/copulas (including finite negative contraction forms), negators, conjunctions, prepositions, quantifiers/numbers and pronouns. Their entries are literal protocol vocabulary, not a growing per-sentence spelling denylist. Letters outside the normalized ASCII grammar and embedded punctuation/digits refuse. NFKC is a parser view only; original ledger text/evidence is unchanged. No external API was added; the active Python 3.12 standard library supplies existing normalization/string/regex operations. The architecture count sentence now describes certification and negative equivalence.

### Checks and commands

Common interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (`$py`), read-only, from this worktree. Common environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<selected>/src;<selected>`, TMP/TEMP/TMPDIR under `.tmp/c2/a7-scratch/tmp`. Harness `checks.py` selects MYPYPATH and scratch-local tool caches; test children assert canonical interpreter/pip, disabled user site/bytecode, application origin, and collected test/module origins. All test execution was serial. Versions: Python 3.12.10, pip 25.0.1, pytest 9.1.1, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1.

Evidence and scripts below are in `.tmp/c2/reports/a7/`.

| Check | Command / actual result | Evidence |
|---|---|---|
| Incoming freeze | PowerShell SHA256 against every incoming manifest entry: 43 entries, bad 0; base `2601c54f208517001ddd53227aba185876eea9c7`, branch `c2-20261002` | `incoming-manifest.json` and incoming runtime/test snapshots |
| Development selection | `& $py checks.py focused`: 66 passed before adding the two truncated-ENTITY regressions | `focused.log/xml` |
| Targeted mutants | `& $py mutants.py`: six sequential mutants, all killed by intended assertion failures; all five distinct controls pass; m2 reuses the identical m1 control | `mutants.json`, `m*-control.log/xml`, `m*.log/xml` |
| Static final | `& $py checks.py static`: `ruff check <runtime> <test>`, `ruff format --check <runtime> <test>`, `flake8 --jobs=1 <runtime> <test>`, `mypy --follow-imports=silent <runtime> <test>`, normal `mypy <runtime>`: all pass | `static.json`, `ruff.log`, `format.log`, `flake8.log`, `mypy-changed.log`, `mypy-runtime.log` |
| Initial static issue | Ruff SIM905 requested a literal list instead of constant-string split; other static checks passed. Applied only the suggested literal conversion and formatted. Verified full runtime AST equivalence after expanding the old literal split, then reran static gates on final bytes | `ruff-initial.log`, `static-initial.json`, `mutant-tested-observation_audit.py`, `self-review.json` |
| Final requested files, once, serial | `& $py checks.py final`: `pytest tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py -q -p no:cacheprovider -o pythonpath=<worktree>/src --rootdir=<worktree> --basetemp=<scratch>/basetemps/final --junitxml=<reports>/final.xml`: **813 passed, 24 setup errors**, 5.34 s. Missing basetemps parent was a harness error, not a runtime assertion failure | `final.log/xml` retained unchanged |
| Setup-only recovery | Created basetemps parent in harness. `& $py checks.py recover` selects exactly the 24 XML error node IDs, uses unique `final-setup-recovery` basetemp: **24 passed**, 3.71 s. No passing test replay | `recovery-nodes.json`, `final-setup-recovery.log/xml` |
| Aggregate | **837 unique passing cases** (820 placement + 17 observation), no unresolved errors/failures/skips; includes 68 new A7 cases and both real fixture-text positives. This is combined original/recovery evidence, not a claim of one clean 837-case invocation | `test-summary.json` validates exact recovery-node equality |
| Self-review / geometry | `& $py verify.py prepare`; compare A6/A7 delta, AST of `_verified_host_boxes`, `_relation_holds`, `finalize_placements`, exact validation body from `if reply.status` onward; `git diff --check` clean | `attempt7.diff`, `self-review.json`, `tested-files.json` |
| Refreeze and integrity | `& $py verify.py freeze`; `& $py verify.py verify`: candidate, tested-file and evidence hashes verified | `delta.json`, `evidence-manifest.json`, `manifest-verification.txt`; main candidate manifest remains `.tmp/c2/reports/candidate-manifest.json` |

| Mutant | Changed-line fault | Focused control | Intended mutant failures |
|---|---|---|---|
| m1-raw-numeric | Drop raw numeric-character scan | 6 pass (Roman rows only) | 6 assertion failures |
| m2-raw-caller | Pass normalized text into quantity detection | Same 6-pass control reused | 6 assertion failures |
| m3-function-class | Disable finite function-word exclusion | 2 pass (`cannot` in proposal/location) | 2 assertion failures |
| m4-nominal-bound | Raise protocol bound from 5 to 6 | 4 pass (both slots, boundary controls) | 2 failures, 2 passes |
| m5-proposal-default | Skip nominal certification before default-one binding | 4 pass (non-nominal proposal rows) | 3 failures, 1 pass |
| m6-negative-view | Compare raw NEGATIVE text | 6 pass (normalization matrix) | 3 failures, 3 passes |

Only src/tests/configs/prompts/contracts and pyproject were copied, excluding bytecode and local profiles. Copied runtime, test and conftest hashes were checked; origins were asserted inside every child. The restored copied source remains in scratch. No old mutant runner or broad suite was replayed. The final lint edit changes only constant construction; its semantic equivalence is verified, so an unchanged-target mutant replay is `not_run` rather than redundant regression testing.

### Configuration audit

No operational setting/schema/example/profile changed. Every retained changed-runtime literal is protocol-bound except the existing refusal-safety behavior. Existing placement settings and their earlier audits remain unchanged.

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Raw plus NFKC/casefold quantity detection | `_carries_quantity`; `_bind_group` raw input; no user setting | Numeric scan on both views; normalized quantity-word scan | No profile change; four Unicode classes in fixtures | `test_a7_numeric_classes_reconcile`; m1/m2 | protocol-bound |
| Nominal alphabet and optional determiner | `_certified_nominal`, `_NOMINAL_WORD`, `_NOMINAL_DETERMINERS` | Full token match `[a-z]+`; at most one leading determiner; none inside | Architecture count contract, test fixtures | Function-class matrix includes punctuation/digits/internal determiners; default-one repeated determiner; valid `the` controls | protocol-bound |
| Nominal token count 1-5 | `_NOMINAL_MAX_WORDS`; no operational resource limit | Inclusive bound after optional determiner | Architecture and exact-bound fixtures | 5/6-token control/refusal in both slots; m4 | protocol-bound |
| Closed English function-word vocabulary | `_NOMINAL_FUNCTION_WORDS`; existing number/quantity class reuse | Reject membership before nominal binding | Architecture; predicate/class fixture matrix | Auxiliaries/modals/copulas/negators/conjunctions/prepositions/quantifiers/numbers/pronouns and plus/minus/except rows; m3 | protocol-bound |
| Entire proposal, counted phrase, location and ENTITY certification | `_bind_group`, `trusted_count`, `_count_phrase`, `_certified_nominal` | Certify whole normalized slots, retain exact N5 match; never certify a truncated ENTITY prefix | No profile; architecture | Predicate-bearing proposal/location; truncated-prefix rows; default-one rows; m5 | protocol-bound |
| Negative binding normalization on both operands | `_bind_group`; no setting | Same NFKC/casefold equivalence for positive/negative checks, original evidence unchanged | ASCII/full-width/mixed fixtures | Six negative reconciliation rows; m6 | protocol-bound |
| Rebinding refusal comment | `validate_placement`; no behavior change | Explicitly limits claim to returned binding failures | No profile | All new refusal cases exercise hostile-group revalidation and reconcile false | safety-bound |
| Test totals, word bounds, excerpt bound 24, boxes, scratch/copy/cache paths | Tests and ignored harness only | Real ledger/schema validation, import assertions, contained test output | No runtime profile | 68 new regressions; 837 unique passing cases; copied controls/mutants | test-only |

**Self-review:** checked each PM fix, all changed runtime literals, complete noun-slot consumption, both raw/normalized quantity paths, positive/negative normalization, exact N5 binding, default-one refusal, reconciliation, C02/C05, D126, architecture wording, candidate delta, static/test/mutant evidence and scratch containment. No new credential/I/O/provider/resource/concurrency/lifecycle/dependency path. This is implementer self-review, not fresh independent review or live acceptance.

### Residuals, not_run and cleanup

- N1 remains a semantic modifier residual: the new finite classes necessarily reject some original examples (such as less/fewer/plus), but open-class labels such as `cups minimum` / `cups maximum` are not interpreted by this grammar. No general nominal semantic correctness is claimed; no old N1 probe sweep was repeated.
- N2 remains unchanged: NFKC `2² -> 22` and compatibility-digit concatenation stay pinned. The existing tracked pin passed. ASCII Roman/homoglyph/unrecognized quantity semantics remain outside the numeric-character fix.
- N4's caller-supplied successful-binding mismatch is unchanged behavior; only the overclaiming comment was corrected as instructed. Production same-ledger call path inspected.
- Earlier author/reviewer probes and unchanged-target mutants: `not_run`, superseded by tracked regressions; no broad replay. Full suite, other consumer files, Linux/CI/integration/release: `not_run`, outside this bounded worktree task.
- Actual C02/C05 images and original-prompt extraction, live Qwen V08 grounding, SAM/editors/GPU/providers/Gemini/network, visual/quality/performance acceptance: `not_run`, not authorized. No installs, secrets, commit or push.
- No recursive deletion was attempted, per the user's sandbox instruction. Only `.tmp/c2/a7-scratch/` is owned by this attempt: **543 files, 140 descendant directories, 74,024,906 logical bytes; 0 bytes reclaimed**. `cleanup-targets.json` lists exact paths. Keep cited reports in `.tmp/c2/reports/a7/`; PM may remove this exact scratch root through its authorized cleanup path. Prior scratch/reviewer trees are untouched.
- All invoked tool/test subprocesses returned exit status; no server, model or GPU worker was started or remains owned. Static and test failures above were retained and narrowly corrected, not hidden.

### Handoff

- **Current status:** REVIEWING. Attempt 7 implementation and scoped CPU gates complete; independent delta review and PM cleanup pending. Branch `c2-20261002`, base `2601c54`; candidate remains uncommitted.
- **What was already done:** V1-V3, N4 wording and architecture update; 68 new reconciliation regressions, 837 unique passing cases with transparent 24-case harness recovery; clean static gates; six killed mutants; D126 invariance; complete audit; four-file delta and frozen hash evidence.
- **What the next agent must do:** PM obtains fresh delta reviews on this manifest, covering V1-V3 and changed-line regressions, and owns cleanup of the exact A7 scratch root. If another implementation attempt is required, Astra's three attempts are exhausted; decision 128 leaves Fable two. Preserve existing profile/live-grounding/qualification gates before enabling scope or claiming live acceptance.
- **What must not be repeated:** final passing tests on identical bytes, old review/probe/mutant sweeps, unchanged geometry/Decision 126 changes, normalization-as-proof-of-semantic-understanding claims, recursive deletion attempts, unauthorized provider/GPU/network/install actions, or commit/push.
- **Lessons learned:** nominal equality is not structural certification, and normalization must be consistent across acceptance and refusal checks while preserving raw numeric evidence. The harness initially omitted the parent for explicit pytest basetemp; create it before any test (pytest creates only the final directory), preserve the failure report and rerun only setup-error nodes. PM can carry this lesson into the shared lessons file at acceptance under lean delivery.

## Attempt 8 (tier 4, Fable 1)

### Task brief

- **Task name / responsible role:** C2 group identity (A7-F1) and closed-class completion; tier-4 implementer, Attempt 8 overall, Fable attempt 1 of 2 (user decision 128: Astra 3, then Fable 2).
- **Host, model, definition:** Claude Code, Fable 5.1 (`claude-fable-5-1`), `fable-escalation-high`; effort high (set by the definition); skills `config-audit`, `gpu-live-run` (loaded, not applicable: no live run), `handoff-report`.
- **Difficulty:** hard (evidence-hashed parser path, eighth attempt).
- **Input:** the PM's triaged list from `.tmp/review/C2A7_REVIEW_OPUS55.md` and `.tmp/review/C2A7_REVIEW_SOL61.md`: W1 (P2, both reviewers, reproduced), W2 (P3, Opus N-B); residuals N-A, N-C, R-B, N2 recorded only.
- **Current status at start:** IMPLEMENTING. Incoming candidate manifest verified: 43 entries, bad 0; base `2601c54`, branch `c2-20261002`. Incoming runtime and test snapshots kept in `.tmp/c2/reports/a8/`.
- **Scope:** `src/image_correction/observation_audit.py`, `tests/unit/test_missing_object_placement.py`, one `docs/architecture.md` sentence (line 42) and this record. Decision 126 code untouched.
- **What must not be repeated:** the 837-test run on the A7 bytes, the reviewers' grammar sweeps, old probe or mutant runners, unchanged geometry work, any live or provider call.

### Configuration impact

None: no model, provider, path, device, dtype, resource, concurrency, geometry, inference, retry, timeout, cache, output or lifecycle setting, schema, profile or example changes. The change is to the deterministic parser contract in `observation_audit.py`: how add proposals are grouped (protocol-bound identity rule), one new fixed reason code, and the parser's function-word vocabulary. Existing `placement_planning` limits and decision 126 are unchanged.

### Design and decisions

**W1 (root fix).** `placement_groups` keyed groups by the raw `target.casefold()` while `_bind_group` compared targets after NFKC + casefold + certification, so two proposals for one object could each bind the same trusted count. The fix uses one identity for grouping, binding and the final cross-group check:

- `_target_identity(target)` is `_certified_nominal` of the target (NFKC, casefold, one optional determiner, 1-5 ASCII letter tokens outside the function-word vocabulary). Groups are keyed by this tuple, so `cup`, `Cup`, `ＣＵＰ`, `ｃup`, `the cup` and `a Cup` form **one group bound once** (merge). An uncertifiable target keeps a group of its own under `("", normalized spelling)`, which `_bind_group` refuses as before (`placement_count_unestablished`).
- `_same_object(left, right)` is true when both identities exist and `_same_phrase` holds (equal, or differing only in regular number, the grammar's own N5 tolerance).
- `_bind_group` now returns `_Binding(total, relation, anchor_name, counted)`, where `counted` are the ledger positions whose quantity set the total.
- `_ambiguous_targets` refuses every group of a pair that (a) is `_same_object` or (b) consumed the same counted position. The refusal code is the new fixed `PlacementCode.TARGET_AMBIGUOUS = "placement_target_ambiguous"`; the other eligible proposals get `placement_not_attempted` as for any unbound group, so no call is spent.
- `finalize_placements` repeats the `_same_object` check across all decisions, whatever built the groups, so a hostile caller-supplied pair is refused at the last deterministic stage too.

**Merge versus refuse (justification).** Exact-identity merging is loss-free normalization and reproduces the pre-existing `cup`/`Cup` behaviour, so the designed one-object path is kept. Number variants (`cup`/`cups`) are refused rather than merged: `_word_forms` is a lexicon-free suffix rule that is not transitive (`boxes` matches both `box` and `boxe`, which do not match each other), so merging under it would need a closure and could still miss a chain; refusal is the conservative outcome the task's ambiguity rule prescribes, and the live cost is one review when a model names one object in two numbers. The shared-count check closes the non-transitive case on the COUNT path without any lexicon: a quantity-bearing requirement sets the total of at most one placed object.

**Other text-keyed target comparisons (inspected).** `observation_audit.py:646` (`assemble_audit_plan`, `existing_object` proposals keyed by `target.casefold()`) is not in the placement path: it creates EXISTING SAM regions for an object that is already visible, binds no count and adds no instance, so two spellings give two SAM lookups of the same object and no double count. Left unchanged and recorded for the PM; harmonizing it would change the existing-edit plan shape and its own tests outside this scope. `validate_placement` rebinds through `_bind_group` with the group's own target (consistent by construction); the anchor comparison at `:2312` is a schema-constant echo; `_verified_host_boxes` is decision 126 and untouched. `audit_service.py` and `support_assembly.py` key nothing by target text.

**W2.** `_NOMINAL_FUNCTION_WORDS` is rebuilt as seven reviewed closed classes drawn from standard English inventories: auxiliaries/modals/copulas with negative contractions; negators (adds `nary naught nought nil nay nope nah nowise nohow`); conjunctions, subordinators and connective adverbs (adds `till lest albeit whilst provided providing supposing assuming considering given whereby wherein whereupon wherefore whence whither thence hence thus therefore ergo moreover nevertheless nonetheless however otherwise instead anyway anyhow somehow`); prepositions including archaic and participial forms (adds `aboard alongside amid amidst anent astride athwart atop barring beneath betwixt circa concerning ere excepting excluding failing following including like midst nearer nearest nigh notwithstanding opposite pending qua regarding sans save saving thru unlike unto versus worth`); pronouns, indefinites and determiner-like words (adds `thou thee thy thine ye whoever whomever whosever ones anywhere somewhere everywhere elsewhere else same own next last`); degree and focus adverbs (adds `very too quite rather also even only just exactly almost nearly roughly approximately indeed perhaps maybe ever always often seldom rarely sometimes soon now then again still already altogether somewhat whatsoever`); apostrophe-less contraction forms that are not content words (adds `im ive youre youve youd youll hes shes weve wed theyre theyve theyd theyll thats thatll thatd theres therell thered heres whats whos whod wholl wheres whens hows whys whatre whatll lets shouldve couldve wouldve mightve mustve itd itll hed`). Every A7 entry is retained (the patch script asserted no duplicates across classes and that common scene nouns and the C02/C05 targets are absent). Deliberately omitted because they are common content nouns: `bar`, `shed`, `shell`, `well`, `hell`, `ill`, `id`. The source comment and `docs/architecture.md:42` now say the vocabulary is finite and reviewed, not provably exhaustive, and that open-class predicates are not interpreted (N-A), instead of claiming complete classes. `_FUNCTION_WORDS` (binding semantics) is unchanged.

### Fix list and evidence

| Item | Fix | Tracked regression (all through `reconcile_audit_plan` unless noted) | Mutant |
|---|---|---|---|
| W1 merge rows | identity grouping | `test_a8_one_object_named_in_two_spellings_is_placed_once` (7 rows: `cup` control, `Cup`, `the cup`, `ｃｕｐ`, `ＣＵＰ`, `ｃup`, `a Cup`): one group, indices (0, 1), total 2, one ADD edit binding both requirements, two placement regions, instructions joined, `edit_authorized` | m1 killed (5 failures) |
| W1 number rows | pairwise `_same_object` refusal + finalize recheck | `test_a8_one_object_named_in_two_numbers_is_refused_before_any_call` (4 rows: `cups`, `the cups`, `CUPS`, `ｃｕｐｓ`): no group, both `placement_target_ambiguous`; then a hostile caller-supplied pair that each validates alone is refused by `finalize_placements`, plan REVIEW, no edit, not authorized | m2 killed (1), m4 killed (4) |
| W1 default-one | `_same_object` without any count | `test_a8_one_object_named_in_two_numbers_without_a_count_is_refused` ("a cup, the cups are ceramic": `cup`/`cups` would each add one) (grouping level) | m2 |
| W1 shared count | `counted` overlap | `test_a8_two_targets_that_consume_one_count_are_refused` (`box`/`boxe` against "two boxes": not `_same_object`, both consume the count) (grouping level) | m3 killed (1) |
| W1 control | distinct objects unaffected | `test_a8_distinct_objects_keep_their_own_groups` (`cup`/`the plates`: two groups, totals 2 and 1) | n/a |
| W2 | vocabulary classes | `test_a8_completed_function_classes_reconcile` (27 words x proposal/location slots = 54 rows), `placement_count_unestablished` in both slots | m5 killed (4: `till`, `next`) |
| C02/C05 | unchanged | `test_closed_count_real_fixture_requirements_authorize_synthetic_placement[C02-balcony]`, `[C05-children]` pass in the final run | n/a |

### Checks and commands

Interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (read-only; Python 3.12.10, pip 25.0.1, pytest 9.1.1, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1). `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>\src;<worktree>`, TMP/TEMP/TMPDIR under `<worktree>\.tmp\c2\a8\tmp`, ruff/mypy caches under the same scratch, pytest `-q -p no:cacheprovider -o pythonpath=<worktree>/src --rootdir=<worktree> --basetemp=<scratch>/basetemps/<label>` (parent created first), serial, one process at a time. The harness `checks.py` asserts the canonical prefix, pip location, disabled user site and bytecode, `image_correction.observation_audit` origin and every collected test/module origin, and redirects the tracked `project_tmp` fixture into the scratch (no `.tmp/tests` entries created; the 18 present date from 07:00 today, before this attempt). Patches were applied by Write-tool scripts with asserted match counts and LF output (`.tmp/c2/a8/patch_a8.py`, `patch_a8b.py`, deleted with the scratch).

| Check | Command / scope | Result | Evidence (`.tmp/c2/reports/a8/`) |
|---|---|---|---|
| Incoming freeze | `verify_any.py <worktree> .tmp/c2/reports/candidate-manifest.json` | 43 entries, bad 0 | `incoming-manifest.json`, incoming snapshots |
| Development selection | `checks.py focused a8_` | 67 passed first run; 68 passed after the default-one row | `focused.log/xml` |
| Static | `checks.py static`: `ruff check`, `ruff format --check`, `flake8 --jobs=1`, `mypy --follow-imports=silent` on runtime + test, `mypy` on runtime | all exit 0 | `static.json`, `ruff.log`, `format.log`, `flake8.log`, `mypy-changed.log`, `mypy-runtime.log` |
| Mutants | `mutants.py`: copied `src/tests/configs/prompts/contracts` + `pyproject.toml`, hashes of runtime/test/conftest checked, origins asserted in every child, focused `-k` only, 1 worker | 5/5 killed, every control passed. First run (`*-run1.*`): m1 killed, m2 survived because the pair fixture also shares the count; the default-one row was added and the full set rerun on identical runtime bytes | `mutants.json`, `m*.log/xml` |
| Final required files, once, serial | `checks.py final`: `tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py` | **905 passed** (837 + 68 new), 0 failed, 0 skipped, 6.97 s; unit and mock_contract only | `final.log/xml`, `test-summary.json` |
| Self-review | `verify.py prepare`: `_verified_host_boxes`, `_relation_holds`, `validate_placement`, `_count_phrase`, `trusted_count`, `_certified_nominal`, `_carries_quantity` AST-identical to A7; validation body after rebinding unchanged; `git diff --check` clean | ok | `attempt8.diff`, `tested-files.json` |
| Refreeze | `verify.py freeze` then `verify.py verify` and `verify_any.py` | see Handoff | `delta.json`, `evidence-manifest.json`, `manifest-verification.txt` |

| Mutant | Changed-line fault | Selection | Control | Result |
|---|---|---|---|---|
| m1-raw-key | group key back to raw `target.casefold()` | `a8_one_object_named_in_two_spellings` | 7 pass | 5 failures, killed |
| m2-no-number-equivalence | drop `_same_object` in `_ambiguous_targets` | `a8_one_object_named_in_two_numbers` | 5 pass | 1 failure (default-one row), killed |
| m3-no-shared-count | drop the `counted` overlap | `a8_two_targets_that_consume` | 1 pass | 1 failure, killed |
| m4-no-final-check | disable the finalize recheck | `a8_one_object_named_in_two_numbers` | (m2 control) | 4 failures, killed |
| m5-vocabulary-gap | remove `till` and `next` | `a8_completed_function_classes and (till or next)` | 4 pass | 4 failures, killed |

### Configuration audit

No operational value changed; no row of the section 5 inventory (model, provider, paths, device, dtype, RAM/VRAM, workers, geometry, steps, retries, directories, lifecycle) is affected. Every new or changed runtime literal is classified:

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Group identity = certified nominal after NFKC/casefold/determiner | `_target_identity`, `placement_groups`; no setting | Equal identities merge; uncertifiable targets keyed by `("", normalized)` and refused by binding | n/a (parser contract; architecture sentence) | merge rows (7), uncertifiable targets via existing `test_a7_non_nominal_default_one_reconciles`; m1 | protocol-bound |
| Number-variant and shared-count pairs refuse | `_same_object`, `_ambiguous_targets`, `_Binding.counted`; no setting | Pairwise over groups before any call | n/a | number rows (4), default-one row, `box`/`boxe` row, distinct-object control; m2, m3 | protocol-bound |
| Final cross-group recheck | `finalize_placements`; no setting | `_same_object` over all decisions | n/a | hostile pair in the number rows; m4 | safety-bound (refusal only, never widens) |
| Reason code `placement_target_ambiguous` | `PlacementCode.TARGET_AMBIGUOUS` | Fixed identifier; passes the gate's `_REASON_DETAIL` syntax filter | listed in architecture | `outcome.review_reason_codes() == ("placement_target_ambiguous",)` | protocol-bound |
| Function-word vocabulary (seven classes) | `_NOMINAL_FUNCTION_WORDS`; no setting | Membership refuses certification | architecture sentence | 54 vocabulary rows; m5 | protocol-bound |
| Pair fixtures, boxes, excerpt bound 24, harness paths | tests and ignored harness only | real ledger, schema and plan validation | no runtime profile | 68 new cases, 905 final | test-only |

### Residuals (recorded, unchanged; PM decision pending user review)

- N-A: open-class negative words repeated inside a certified target or ENTITY (`absent`, `removed`, `forbidden`) are not interpreted; now stated in the comment and the architecture sentence.
- N-C: compound targets with a function-word spelling (`soda can`, `tea set`, `double bed`, `round table`, `used car`) fail safe to review; W2 adds `next`, `last`, `same`, `own`, `like`, `given`, `following`, `save`, `worth` to that class of over-refusal.
- R-B: Cyrillic look-alike letters in NEGATIVE; N2: `2²` -> 22.
- New (A8): two targets that are not `_same_object` and consume no count can still each add one instance when the ledger names the object in two numbers without a count and the model emits a non-English form (`box`/`boxe` against "a box" and "the boxes are red"). It needs a non-word from the model. Corrected in A9: the shared-count check closes the COUNT path only for pairs that `_word_forms` relates. In A8 an irregular plural outside its `-s`/`-es` rules (`child`/`children`) was neither related nor sharing the count, so the plural took the COUNT and the singular added one more (Opus A8-F2, reproduced through C05 plus "the child is smiling"). A9 extends `_word_forms`; outside its closed irregular list that COUNT path stays open (A9 residual).
- `assemble_audit_plan:646` keys existing-object edits by raw casefold (see Design); not a count path.

### not_run

- Live Qwen V08 grounding, SAM, editors, GPU, Gemini, providers, network: not authorized.
- Full suite, other consumer or revalidation files, Linux/CI: outside the delta; the 837 A7 tests are included in the 905 final run (no separate replay).
- A7 mutants m1-m6 and earlier reviewer probes: not replayed; `_bind_group` return shape changed but every A7 target line is byte-identical (AST check above).
- `gpu-live-run` preflight and teardown: not applicable, no live run.

### Handoff

- **Current status:** REVIEWING. Attempt 8 complete, not committed; candidate manifest refrozen over the four changed files (runtime, placement tests, architecture, this record); 39 entries unchanged.
- **What was already done:** W1 fixed at the root with merge-on-identity, refuse-on-number-variant and refuse-on-shared-count, plus the finalize recheck; W2 vocabulary completed with narrowed claims; 68 tracked rows, 905 final passes, static gates clean, 5/5 mutants killed, decision 126 and the count grammar functions AST-identical to A7.
- **What the next agent must do:** fresh delta review of W1 and W2 against this record (high-risk path: two reviewers under decision 120); the PM decides the recorded residuals; cleanup of the locked earlier scratch stays with the PM; live grounding and requalification before any `approved_scope` as planned.
- **What must not be repeated:** the 905-test run on these bytes; the A7 grammar sweeps; merging number variants under `_word_forms` (rejected: non-transitive); recursive deletion of the ACL-locked Codex directories.
- **Lessons learned:** a mutant can survive when the fixture that kills it also trips a second, independent guard (here the shared-count check masked the number-equivalence check); pair each guard with a fixture where only that guard fires, and run the controls before claiming kills. Carried here for the PM under lean delivery.

## Attempt 9 (tier 4, Fable 2)

### Task brief

- **Task name / responsible role:** C2 Attempt 8 delta fixes X1-X3; tier-4 implementer, Attempt 9 overall, Fable attempt 2 of 2 (the last tier-4 attempt under user decision 128).
- **Host, model, definition:** Claude Code, Fable 5.1 (`claude-fable-5-1`), `fable-escalation-high`; effort high (set by the definition); skills `config-audit`, `gpu-live-run` (loaded, not applicable: no live run), `handoff-report`.
- **Difficulty:** hard (evidence-hashed parser path, ninth attempt, no further attempt).
- **Input:** the PM's triaged list from `.tmp/review/C2A8_REVIEW_OPUS55.md` and `.tmp/review/C2A8_REVIEW_SOL61.md`: X1 (Opus A8-F1, P2, regression), X2 (Sol F1, P2, regression), X3 (Opus A8-F2, P2, pre-existing but C05-exposed); task-record line 921 correction; non-blocking notes stay residuals.
- **Current status at start:** IMPLEMENTING. Incoming A8 candidate manifest verified: 43 entries, bad 0; base `2601c54`, branch `c2-20261002`; runtime SHA256 `7984d6a0...1df4` as recorded by SOL61. Incoming runtime, test and manifest snapshots kept in `.tmp/c2/reports/a9/`.
- **Scope:** `src/image_correction/observation_audit.py`, `tests/unit/test_missing_object_placement.py`, the `docs/architecture.md` line 42 sentence that A8 wrote (it would otherwise contradict the code) and this record. Decision 126 code, the count grammar, `placement_groups`, `_ambiguous_targets` and `finalize_placements` bodies untouched.
- **What must not be repeated:** the 905-test run on the A8 bytes, the reviewers' probe suites, the A8 mutants, unchanged geometry work, any live or provider call.

### Configuration impact

None: no model, provider, path, device, dtype, resource, concurrency, geometry, inference, retry, timeout, cache, output or lifecycle setting, schema, profile or example changes. The change is to the deterministic parser contract in `observation_audit.py`: the per-requirement target-naming rule of a merged group (X1), the grouping identity (X2) and the number-tolerant word forms (X3). Existing `placement_planning` limits and decision 126 are unchanged.

### Design and decisions

**X1 (sibling piggyback).** `_bind_group` now requires every grouped requirement to name the target (`any` -> `all` at the `_named_in` check). A merged proposal whose own requirement never names the object ("the mug is red" fixed by adding a cup) refuses the whole group with `placement_target_unbound` for both indices; the plan routes to review and the mug keeps its review. Accepted cost (recorded, tracked as the `pronoun-only` row): a requirement that names the object only by a pronoun ("it is red", "they are playing") refuses its group. C02 and C05 texts name their objects, so they are unaffected.

**X2 (identity-bearing determiners).** `_target_identity` now drops only an article (`_ARTICLES = {a, an, the}`) after NFKC and casefold; a possessive or demonstrative determiner (`his`, `her`, `its`, `their`, `this`, `that`, `these`, `those`, `my`, `your`, `our`) stays in the identity tuple (`("his", "cup")`). `_same_object` compares the certified head nominals (`_certified_nominal`, without any determiner, number-tolerant), so two groups whose heads match but whose identity-bearing determiners differ, or where only one carries such a determiner, are refused by `_ambiguous_targets` with `placement_target_ambiguous`; the same comparison runs in `finalize_placements`. Equal identities (`his cup`/`His Cup`/full-width `his cup`) still merge into one group bound once, and the article rows of A8 still merge. No ownership or distinctness is inferred from prose.

**X3 (irregular plurals).** `_word_forms` undoes `-ies` -> `-y` (puppies), `-ves` -> `-f` (wolves, shelves) and `-men` -> `-man` (women, policemen) without a lexicon, and consults the closed, protocol-bound `_IRREGULAR_PLURALS` list (`children`, `people`, `mice`, `lice`, `geese`, `feet`, `teeth`, `oxen`, `knives`, `lives`, `wives`). The `-fe` nouns are listed rather than derived because a lexicon-free `-ves` -> `-fe` rule would equate `caves` with `cafe` (tracked negative row). `_named_in`, `_shares_word`, `_same_word`, `_phrase_ends_with`, `_same_phrase`, `trusted_count`, `_same_object` and the shared-count check all inherit the forms, so `child`/`children` now refuses or merges exactly as `cup`/`cups`: the pair is refused (`placement_target_ambiguous`) with or without a count, and a single singular target binds the plural count (`[C05-child]` now authorizes the same three children instead of refusing as unbound; the test docstring says so). Plain C05 still authorizes exactly three.

**Architecture sentence.** `docs/architecture.md:42` now states: identity keeps possessive and demonstrative determiners and drops only an article; a group binds only when every grouped requirement names the target; head-matching pairs (number or determiner variants) and shared-count pairs are refused before any call; the final cross-group check repeats only the head-nominal comparison (this also narrows the sentence SOL61 flagged as P3); the number-tolerance rules and the closed irregular list are named, with the outside-list case recorded as a residual.

### Fix list and evidence

| Item | Fix | Tracked regression (all through `reconcile_audit_plan`) | Mutant |
|---|---|---|---|
| X1 piggyback | `all` in `_bind_group` | `test_a9_merged_proposal_cannot_ride_on_its_sibling_requirement` (5 rows: `cup`, `the cup`, full-width, `a Cup` against "the mug is red", plus `pronoun-only` "it is red"): both indices `placement_target_unbound`, REVIEW, no edit, not authorized | m1 killed (5) |
| X1 control | merge still binds | `test_a9_merged_proposals_bind_when_each_requirement_names_the_target` ("a cup, the cup is red": one group (0, 1), total 1, one ADD bound to both requirements, authorized) | n/a |
| X2 refusals | identity keeps determiners; head-nominal ambiguity | `test_a9_identity_bearing_determiners_are_refused_not_merged` (5 rows: SOL61's possessive COUNT pair with IDENTITY, demonstrative ENTITY pair with IDENTITY, `cup`/`their cup`, `the cup`/`these cups`, `its cup`/`this cup`): every proposal `placement_target_ambiguous`, REVIEW, not authorized | m2 killed (4 of 5; `the cup`/`these cups` is also a number variant) |
| X2 controls | same identity merges; its number variant refuses | `test_a9_one_identity_bearing_determiner_merges_or_refuses_like_a_bare_target` (`his cup` with `his cup`, `His Cup`, full-width `his cup`: one group, total 2, authorized; `his cups`: refused) | n/a |
| X3 binding | word forms | `test_a9_irregular_plural_counts_bind_the_singular_target` (10 pairs through `trusted_count`, with `cup` and `caves`/`cafe` negatives) | m3-m5 |
| X3 pairs | same-object and shared-count checks inherit the forms | `test_a9_one_object_named_in_two_irregular_numbers_is_refused` (10 pairs x count/no-count = 20 rows: children, people, mice, geese, teeth, women, puppies, knives, wolves, shelves): both `placement_target_ambiguous`, REVIEW, not authorized | m3 killed (8), m4 killed (2), m5 killed (6) |
| X3 C05 | real fixture texts | `test_a9_c05_singular_attribute_cannot_add_a_fourth_child` (`plain`: one group, total 3, three PLACEMENT regions, authorized; `singular-attribute`: all three proposals `placement_target_ambiguous`, not authorized) | n/a |
| C05-child | closed list binds the singular | `test_review_c02_c05_synthetic_edits_and_irregular_plural[C05-child]` now asserts one group `((1, 2), 3)` and authorization like `[C05-children]` | n/a |
| C02/C05 | unchanged | `test_closed_count_real_fixture_requirements_authorize_synthetic_placement[C02-balcony]`, `[C05-children]` pass in the final run | n/a |

### Checks and commands

Interpreter `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (read-only; Python 3.12.10, pip 25.0.1, pytest 9.1.1, ruff 0.16.7, flake8 7.3.0, mypy 2.3.1). `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>\src;<worktree>`, TMP/TEMP/TMPDIR under `<worktree>\.tmp\c2\a9\tmp`, ruff/mypy caches under the same scratch, pytest `-q -p no:cacheprovider -o pythonpath=<worktree>/src --rootdir=<worktree> --basetemp=<scratch>/basetemps/<label>` (parent created first), serial, one process at a time. The harness `checks.py` asserts the canonical prefix, pip location, disabled user site and bytecode, `image_correction.observation_audit` origin and every collected test/module origin, and redirects the tracked `project_tmp` fixture into the scratch (no `.tmp/tests` entries created; the 18 present predate this attempt). Patches were applied by Write-tool scripts with asserted match counts and LF output (`.tmp/c2/a9/patch_a9.py`, `patch_a9b.py`, `patch_a9c.py`, `patch_a9_task.py`, deleted with the scratch); `ruff format` was run on the two gated files.

| Check | Command / scope | Result | Evidence (`.tmp/c2/reports/a9/`) |
|---|---|---|---|
| Incoming freeze | `verify_any.py <worktree> .tmp/c2/reports/candidate-manifest.json` | 43 entries, bad 0; runtime SHA256 `7984d6a0...1df4` | `incoming-manifest.json`, incoming snapshots |
| Development selection | `checks.py focused "a9_ or c02_c05 or real_fixture"` | 56 passed on the first run (47 new, 9 existing C02/C05 rows) | `focused.log/xml` |
| Static | `checks.py static`: `ruff check`, `ruff format --check`, `flake8 --jobs=1`, `mypy --follow-imports=silent` on runtime + test, `mypy` on runtime | all exit 0 (one F841 on the first pass, fixed by `patch_a9b.py`; rerun clean, and clean again after the docstring reflow) | `static.json`, `ruff.log`, `format.log`, `flake8.log`, `mypy-changed.log`, `mypy-runtime.log` |
| Mutants | `mutants.py`: copied `src/tests/configs/prompts/contracts` + `pyproject.toml`, hashes of runtime/test/conftest checked, origins asserted in every child, focused `-k` only, 1 worker | 5/5 killed, every control passed | `mutants.json`, `m*.log/xml` |
| Final required files, once, serial | `checks.py final`: `tests/unit/test_missing_object_placement.py tests/unit/test_observation_audit.py` | **952 passed** (905 + 47 new), 0 failed, 0 skipped, 6.91 s; unit and mock_contract only | `final.log/xml`, `test-summary.json` |
| Self-review | `verify.py prepare`: bodies of `_verified_host_boxes`, `_relation_holds`, `validate_placement`, `_count_phrase`, `trusted_count`, `_certified_nominal`, `_carries_quantity`, `_named_in`, `_shares_word`, `_same_phrase`, `_phrase_ends_with`, `placement_groups`, `_ambiguous_targets`, `finalize_placements` AST-identical to A8 (docstrings stripped); changed functions exactly `_word_forms`, `_target_identity`, `_same_object`, `_bind_group`; `git diff --check` clean | ok | `attempt9.diff`, `ast-delta.json`, `tested-files.json` |
| Refreeze | `verify.py freeze` then `verify.py verify` and `verify_any.py` | see Handoff | `delta.json`, `evidence-manifest.json`, `manifest-verification.txt` |

Run history, stated plainly: the mutants and a first final run (952 passed) ran on bytes that differ from the frozen candidate only by the reflow of the `_bind_group` docstring (`patch_a9c.py`, one asserted replacement, no code change). After the reflow the static gates and the final run were repeated on the frozen bytes; the first repeat reported 18 fixture errors that were the harness's own `FileExistsError` (the `Containment` plugin creates `project_tmp` directories with `exist_ok=False` under a per-label path, and the label `final` had been used), the scratch label was cleared (no reparse points) and the final run on the frozen bytes gives 952 passed. The mutants were not replayed after the docstring reflow: their target lines are byte-identical, so a replay could find nothing new (user decision 111).

| Mutant | Changed-line fault | Selection | Control | Result |
|---|---|---|---|---|
| m1-sibling-piggyback | `all` back to `any` in `_bind_group` | `a9_merged_proposal_cannot_ride` | 5 pass | 5 failures, killed |
| m2-determiner-dropped | identity always drops the determiner | `a9_identity_bearing_determiners` | 5 pass | 4 failures, killed |
| m3-no-irregular-list | `_IRREGULAR_PLURALS` lookup disabled | `a9_one_object_named_in_two_irregular_numbers and (children or people or mice or knives)` | 8 pass | 8 failures, killed |
| m4-no-ies-rule | `-ies` rule disabled | `... and puppies` | 2 pass | 2 failures, killed |
| m5-no-ves-men-rules | `-ves` and `-men` rules disabled | `... and (wolves or shelves or women)` | 6 pass | 6 failures, killed |

### Configuration audit

No operational value changed; no row of the section 5 inventory (model, provider, paths, device, dtype, RAM/VRAM, workers, geometry, steps, retries, directories, lifecycle) is affected. Every new or changed runtime literal is classified:

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Every grouped requirement names the target (`all`) | `_bind_group`; no setting | `placement_target_unbound` for the group | n/a (parser contract; architecture sentence) | piggyback rows (5), merge control; m1 | protocol-bound |
| Identity drops only an article (`_ARTICLES`) | `_target_identity`; no setting | Possessive/demonstrative determiners kept; head-nominal pairs refused by `_ambiguous_targets` and `finalize_placements` | architecture sentence | determiner rows (5), possessive controls (4); m2 | protocol-bound |
| Number tolerance rules (`-ies`, `-ves` -> `-f`, `-men`, length bounds 3/4) | `_word_forms`; no setting | Suffix rules, lexicon-free | architecture sentence | binding rows (10), pair rows (20); m4, m5 | protocol-bound |
| Closed irregular-plural list | `_IRREGULAR_PLURALS`; no setting | Exact casefolded lookup; `-fe` nouns listed, never derived (`caves`/`cafe` negative row) | architecture sentence | binding rows, pair rows, C05 rows; m3 | protocol-bound |
| Reason codes reused (`placement_target_unbound`, `placement_target_ambiguous`) | `PlacementCode` | Fixed identifiers; pass the gate's `_REASON_DETAIL` filter | listed in architecture | `review_reason_codes()` asserted in `_refused_end_to_end` for every refused row | protocol-bound |
| Fixtures, boxes, excerpt bounds 16/24, limits 8/8 and 3, harness paths | tests and ignored harness only | real ledger, schema and plan validation | no runtime profile | 47 new cases, 952 final | test-only |

### Residuals (recorded, unchanged unless stated; PM decision pending user review)

- N-A, N-C, R-B, N2 (A7/A8): unchanged.
- Opus N1 (hostile caller): `finalize_placements` repeats only the head-nominal comparison, not the shared-count guard; a caller-supplied `box`/`boxe` pair that each bind "two boxes" passes it. Production decisions come only from `placement_groups`, whose shared-count guard refuses that pair. Architecture sentence now states this scope.
- Opus N2 (Roman compatibility letters `U+2169` etc. as noun tokens) and N3 (real nouns `till`, `still`, `last`, `save`, `wed` refused by the vocabulary, fail-safe to review): unchanged.
- A8 `box`/`boxe` no-count pair: unchanged (needs a non-word from the model); the line 921 claim is corrected above.
- New (A9): an irregular plural outside the closed list (`cacti`/`cactus`, `midwives`/`midwife`, `-fe` nouns other than knife/life/wife) is still another word to the parser, so such a pair keeps the A8 behaviour (plural takes the count, singular adds one). Extending the list is a one-line protocol change with its own row.
- New (A9, accepted cost of X1): a requirement that names the object only by a pronoun refuses its merged group to review; the `pronoun-only` row tracks it.
- `assemble_audit_plan:646` keys existing-object edits by raw casefold (A8 Design); not a count path.

### not_run

- Live Qwen V08 grounding, SAM, editors, GPU, Gemini, providers, network: not authorized.
- Full suite, other consumer or revalidation files, Linux/CI: outside the delta; the 905 A8 tests are included in the 952 final run (no separate replay).
- A8 mutants m1-m5, the A7 mutants and the reviewers' probe suites (Opus `test_opus55_a8_probes.py`, SOL61 `test_sol61_a8_delta.py`): not replayed; superseded by the tracked A9 rows.
- A9 mutants after the docstring-only reflow: not replayed (target lines byte-identical).
- `gpu-live-run` preflight and teardown: not applicable, no live run.

### Handoff

- **Current status:** REVIEWING. Attempt 9 complete, not committed; candidate manifest refrozen over the four changed files (runtime, placement tests, architecture, this record); 39 entries unchanged. This was the last tier-4 attempt; a failed delta review leaves C2 `BLOCKED` for the user.
- **What was already done:** X1 fixed with the per-requirement naming rule; X2 fixed with an article-only identity normalization and head-nominal ambiguity refusal; X3 fixed with lexicon-free `-ies`/`-ves`/`-men` forms and a closed irregular list; line 921 corrected; architecture sentence aligned; 47 tracked rows, 952 final passes, static gates clean, 5/5 mutants killed; decision 126, the count grammar and the grouping, ambiguity and finalize bodies AST-identical to A8.
- **What the next agent must do:** fresh delta review of X1-X3 against this record (high-risk path: two reviewers under decision 120); the PM decides the recorded residuals (notably the outside-list irregular plurals and the pronoun-only cost); cleanup of the ACL-locked Codex scratch (`.tmp/c2/a5-a7-scratch`, `.tmp/review/c2a5-c2a8-SOL61`) stays with the PM; live grounding and requalification before any `approved_scope` as planned.
- **What must not be repeated:** the 952-test run on these bytes; the A7/A8 grammar sweeps and mutants; the reviewers' A8 probe suites; a lexicon-free `-ves` -> `-fe` rule (rejected: `caves`/`cafe`); merging number or determiner variants (rejected: refusal is the conservative path); recursive deletion of the ACL-locked Codex directories.
- **Lessons learned (carried for the PM):** a contained test harness that keys its fixture-output directories by run label must clear or uniquify that directory before a rerun, or `exist_ok=False` turns a repeat into fixture errors that look like product failures; and when a reviewer finds that a documented closure ("the COUNT path is closed") rests on a helper's coverage (`_word_forms`), state the helper's limits in the claim rather than the ideal.
