> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-ADD + R3-ADD-REVIEW-PAGE, attempt 1 (sonnet-autoadd)

Requirements: R-163, R-189, R-190, R-193, R-194, R-195. Decisions 202d, 215, 216, 264.
Worktree `.tmp/worktrees/r3-autoadd`, branch `r3-autoadd-20261011` at `08bd7b62`. State: READY FOR REVIEW (see Handoff). Docs updated once: `docs/note/R3-auto-add.md`, `docs/note/README.md`, `README.md`, `implementation-notes.md`. `tasks/LESSONS_LEARNED.md` is at its 20000-character budget (19981), so the lesson is proposed here for the PM to condense and add: *symptom* the production mint of an automatic ADD was refused although every unit test passed; *root cause* hand-built doubles skipped the operator mint and the bundle/receipt binding; *prevention* every new authority path gets one test through the real mint with only the external reads doubled.

## Progress note 1 (source-verified findings, before any edit)

- Today an automatic ADD parent ends FAILED at G02 (`correction_runtime.py:1218-1229`, `_settle_planning_outcome`), reason `placement_attestation_unavailable_automatic`; the human F4 fork (`correction_review_operator.py:_fork_accepted_placement`, 2624-2881) refuses a parent whose mode is automatic (`AUTOMATIC_REVIEWED_FORK_UNAVAILABLE`, 2665-2668) and needs a stored human `PlacementAttestationRecord` (`resolve_attested_decision`, `reviewed_placement.py:1654`).
- C2 (`observation_audit.py`) already validates the VLM placement reply for hosted AND un-hosted (`group.relation is None`) cases: strict wire model (`_reply_model`, ints 0..1000, `extra=forbid`, strict), `required_total` bound from trusted ledger text (`_bind_group`), `to_add = required_total - visible_count`, `len(new_boxes) == to_add` (COUNT_INCONSISTENT), `max_added_instances` (COUNT_EXCEEDS_LIMIT), `min/max_box_area_fraction` (SIZE_OUT_OF_BOUNDS), keep-box intersection > 0 (TOUCHES_PROTECTED), occlusion, scale. NOT present: aspect-ratio bounds, zero pairwise overlap among new boxes (only occlusion fraction), pixel-mask protected overlap (keep boxes are VLM boxes, not a mask), a source-image-bounds check beyond 0..1000, an approved-edit-region containment check for un-hosted boxes.
- Gemini pre-mortem line citations are approximate; verify each against source before accepting a row.
- Evidence binding check still to do: `placement_implementation_sha256()` hashes the whole `image_correction` package, so every src edit changes it (by design: new proposal needed, no historical rebinding). `tests/unit/test_evidence_hash_scopes.py` and qualification reports still to be checked per changed file.

## PM decisions pending user review (from the brief; all are config values, never source defaults)

1. Count cap: profile value 3 (dev, H200).
2. Un-hosted geometry: area fraction 0.002..0.25; aspect 0.25..4.0; zero overlap with protected mask (any non-zero pixel, incl. anti-aliased edges); proposal inside approved edit region and image bounds; no margin rule in v1.
3. Unquantified plural ("add apples"): terminal per R-190 with a specific reason code; never guess a count.
4. Review page: in the job's configured run output directory; static offline HTML, no scripts/external assets/forms; every text HTML-escaped; images as data URIs with SHA-256 shown and matching bound hashes; prominent `completed_unverified` banner; shows the existing review command, executes nothing.
5. Reason codes: fine-grained per failure.
6. Recording: automatic selections recorded with actor automatic, proposal and bound hashes (job, plan, source, config); never as `PlacementSourceAttestation`, final-count attestation or any human attestation; candidate jobs end `completed_unverified`, never passed.

## Evidence binding check (brief gate): STOPPED FOR THE PM, no source or test edited

Rule from the brief: if a file I change is hash-scoped by a qualification report or golden pin, list the stale reports and stop, unless the file is in the approved requal set (`requirement_planner.py`, `requirement_ledger.py`, `knowledge_api.py`).

Method: imported the five top-scope manifests from the worktree (`image_correction` origin asserted as `.tmp/worktrees/r3-autoadd/src`): `gemini_reference_smoke.IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `CAPACITY_ONE_IMPLEMENTATION_FILES`. Membership tested per file; result below (code inspection of live manifests, not a hash recomputation of every report).

Files the design must change, each listed by all five scopes (gemini-reference, flux-http, qwen-http, served, capacity-one): `correction_runtime.py` (G02 site, `_settle_planning_outcome`), `correction_review_operator.py` (automatic fork), `reviewed_placement.py` and `placement_authority.py` (attestation/authority; `F4_REQUIRED` in `test_evidence_hash_scopes.py:235`), `reviewed_authorizations.py` (`resolve_placement`), `automatic_review.py` (gate table), `candidate_coordinator.py`, `config.py`, `observation_audit.py`, `correction_jobs.py`, `result_gate.py`, `support_preview.py`. None is in the approved requal set. No smaller design avoids them: the only G02 branch is in `correction_runtime.py`, and the count cap / geometry / page settings must live in `config.py`.

Reports (ignored `runs/` tree, main checkout) that bind these digests and go stale on any edit of the files above, by report file name (count of files carrying an implementation digest): `images-edit-qualification.json` (82), `flux2-http-qualification.json` (55), `sdxl-editor-service-concurrency.json` (27), `qwen21-qualification.json` (25), `qwen21-http-qualification.json` (20), `flux2-service-concurrency.json` (19), `qwen21-service-concurrency.json` (14), `flux2-qualification.json` (14), `sdxl-editor-qualification.json` (9), `flux2-private-*` (r1 refresh set), `gemini-flash-lite-live-qualification.json` (16), `embedding-live-smoke-v3.json`, `evidence-manifest.json` (wp10). Which of these are the current accepted ones is a PM call; precedent is `tasks/R3_ENHANCE_WIRING_TASK.md` "Hash scopes changed" (PM schedules requalification, `not_run` here). Tracked golden pins: `placement_implementation_sha256()` in `tests/unit/reviewed_placement_fixtures.py:232` is recomputed live (no pin to update); `test_evidence_hash_scopes.py` checks closure equality, not digest values.

Decision requested from the PM: (a) approve the edit and a later requalification of the scopes above, or (b) name a narrower file set. Until then no runtime edit is made (CLAUDE.md gate).

**PM decision pending user review (answer to the gate, user words: decision 264, "Tui nên làm cả 4"): option (a).** Edit the hash-scoped files; the listed manifests are already stale on the planner/knowledge requal batch and are regenerated once in the GPU requalification window, where these files join. Constraints: do not regenerate, edit, re-pin or fake any report, manifest or golden digest; keep the stale list exact (report path, manifest, changed files per scope; filled in at handoff from the final diff); touch only the files the design needs; automatic placement gets its own decision record and resolver branch, never writes or accepts a human attestation type, and the human fork keeps refusing automatic parents.

## Design notes recorded so far (for the next agent; source-verified)

- G17 already settles an automatic placement child as `completed_unverified`: `candidate_coordinator.py:845-848` (`_requires_final_count` is true for any child with a placement publication, `:1310-1319`). No change is needed there for R-193/R-195's outcome.
- Missing piece is authority: `reviewed_authorizations.py:604-711` (`_resolve_placement`) requires a stored accepted decision plus claim and calls `resolve_attested_decision` (human attestation). `correction_review_operator.py:_fork_accepted_placement` (2624-2881) refuses an automatic parent (2665-2668) and stores a `PlacementAttestationRecord`. An automatic path needs its own decision record (actor `automatic-mode`, proposal, hashes) and a parallel resolver branch that returns the same process-local `RegistryResolvedPlacement` only for that record; it must never write `PlacementAttestationRecord`, `PlacementSourceAttestation` or `PlacementFinalCountAttestation`.
- G02 stays the pre-candidate terminal for: invalid JSON, count mismatch, count over cap, unquantified plural, out of region/image/host, area/aspect, protected overlap. Each gets its own reason code in the grammar `^[a-z][a-z0-9_.:-]{0,127}$`.
- C2 gaps to close with new code: aspect bounds, pairwise-disjoint new boxes, pixel protected-mask overlap, approved-region/image containment for un-hosted boxes, specific unquantified-plural code (verify `COUNT_UNESTABLISHED` first).

## Progress note 2 (design findings after PM answer (a); source-verified)

- Fork design (reuse F4 tables) is REJECTED for automatic mode: `correction_jobs.py:_placement_parent` (1136-1161) requires the parent to rest in NEEDS_REVIEW with an unchanged etag at decision, claim and again at the child's COMPLETED/COMPLETED_UNVERIFIED transition (`_placement_transition` 1263 + `_require_completion_proof` 1202-1234, which calls `resolve_attested_decision`, i.e. a human attestation). A resting NEEDS_REVIEW parent is itself a human exit (R-070/R-074), and the completion proof is the human attestation that must never be minted.
- Chosen design B (single job, no fork): the planning outcome's `placement_proposal` (stopped ADD plan, ledger, proposal_id) is validated by new automatic checks in the runtime; on success an automatic placement record (actor `automatic-mode`, proposal sha256, plan/source/config/policy hashes, selected boxes) is stored as an artifact of the SAME job; the job continues through the existing automatic plan-review/authorization path (G03 PROCEED, `register_automatic_plan`) with a process-local `RegistryResolvedPlacement` issued by a new registry method that resolves ONLY that automatic record. The job has no `correction_placement_publications` row, so the store's F4 completion proof is not applied; `candidate_coordinator._requires_final_count` is true for a plan that introduces content (`authorization_requires_final_count`), so G17 settles `completed_unverified` (never passed).
- Still to read: `register_automatic_plan` (`correction_review_operator.py:1319-1574`), what the planner outcome carries (`PreEditorOutcome.placement_proposal`), `PlacementProposal` fields (boxes, plan_payload, protected masks), `placement_support_masks`, the automatic authorizer's G31 site, and the existing HTML helpers in `reviewed_placement.py`.

## Progress note 3 (source-verified integration map for design B; read-only so far)

- Planner already does the C2 work: `PreEditorOutcome(NEEDS_REVIEW, placement_proposal=PendingPlacementEvidence)` carries `reply_payload`, `candidate_plan_payload`, `placement_receipt`; `PlacementCode` failures (COUNT_UNESTABLISHED, COUNT_EXCEEDS_LIMIT, ...) arrive as `reason_codes` of a G01 outcome. Plural = ONE ADD edit with N `placement` regions (`observation_audit.py:785-816`), so `placement_authorizes_plan` (exactly one ADD edit) already admits plural.
- Hosted plan has an `existing` host region (selection `all`); human flow passes no preview/plural approval for it (SAM runs at assembly, `_resolve_regions`). `register_automatic_plan` G29 (`ALL` selection) and G31 (any PLACEMENT region) refusals must therefore exempt the placement host and approve the placement region for a job that holds an automatic record.
- All authority consumers funnel through `registry.resolve_placement` (operator 1219/1229/2435, routes, reference_pass_execution, authorizations 472/1140/1263/1370/1479/1492/1793): ONE new automatic branch there covers them.
- No SQL kind CHECK: a new `CorrectionArtifactKind` (automatic placement record) is an enum add; `add_artifact` only special-cases the F4 kinds.
- Receipt problem: `_validate_bundle_integrity` (correction_gate.py:834-841) requires `receipt.plan_sha256 == bundle.audit_plan_sha256`; the placement receipt binds the STOPPED plan, so the placement-plan bundle carries `qwen_live_receipt=None` and `register_human_reviewed_plan` (operator:1118 `_verify_qwen_live_receipt`) needs an automatic-record branch that verifies the receipt from the stored PLANNING_EVIDENCE instead.
- New modules imported by hash-scoped modules must be added to the manifests (`test_evidence_hash_scopes`, closure equality): four literal lists (`gemini_reference_smoke.py:302`, `flux2_private_http.py:305`, `images_edit_served_evidence.py:305`, `qwen21_qualification.py:419`). Keep new modules to the minimum (two: automatic placement, review page).
- Protected masks in the F4 flow = rasterized C2 `decision.protected` boxes (`placement_support_masks`, reviewed_placement.py:948). The new pixel check rasterizes each selected box the same way and requires zero overlap.

## Progress note 4 (concrete design decisions; source-verified)

- Hook: new optional runtime callable `automatic_placement_acceptor(job, outcome)` (injected in `correction_production.py` only when `correction.review.automatic_add` is configured). At the G02 site of `_settle_planning_outcome` it validates, stores the record (new artifact kind `AUTOMATIC_PLACEMENT`, own media type and schema) and the PLAN_REVIEW_BUNDLE (bundle plan = placement plan validated with the registry authority; `qwen_live_receipt=None`, as `_fork_accepted_placement`), then the runtime moves the job to AWAITING_PLAN_REVIEW; an `AutomaticRefusal` settles via `settle_automatic_exit` (G02, fine-grained reason). Without `automatic_add` G02 is unchanged.
- C2 refusals (G01, no `placement_proposal`) carry `PlacementCode` values in `outcome.reason_codes`; with `automatic_add` configured the G01 exit uses the mapped fine-grained code (COUNT_UNESTABLISHED -> unquantified plural, COUNT_EXCEEDS_LIMIT -> count above cap, COUNT_INCONSISTENT -> count mismatch, SIZE_OUT_OF_BOUNDS -> area out of range, TOUCHES_PROTECTED -> protected overlap, RESPONSE_INVALID/UNRESOLVED -> invalid proposal, RELATION_UNSATISFIED/BOX_INVALID -> out of host/box) instead of `planning_requires_review`.
- Registry: one automatic branch in `ReviewedExecutionRegistry.resolve_placement` (only when no F4 publication exists): exactly one AUTOMATIC_PLACEMENT artifact, hashes re-derived from the stored PLANNING_EVIDENCE, selection revalidated, then the same process-local `RegistryResolvedPlacement`. It never reads or writes F4 attestation tables.
- Operator: `register_automatic_plan` and `register_human_reviewed_plan` (automatic key only) treat a job holding the record as a placement route (single route `ordered[:1]`), approve its PLACEMENT region ids, pass the rasterized C2 protected boxes as `protected_masks`, exempt the placement host `existing`/ALL region from G29 and the PLACEMENT region from G31, and verify the planning receipt from the stored PLANNING_EVIDENCE instead of the bundle receipt.
- Coordinator: a job holding the record uses the single-route window (as `placement_for_child`) and `_requires_final_count` is true, so G17 settles `completed_unverified`.
- Modules: `automatic_placement.py` (settings-independent validator, record, codes, masks) and `automatic_add_review_page.py` (R-163 page); both added to the four manifest lists.

## Progress note 5 (implementation log; update as work lands)

- DONE: gate sections (Research evidence, assumptions A1-A4, pre-mortem rows 1-10, invariant, Configuration impact) written BEFORE the first src edit.
- DONE: `config.py` `AutomaticAddSettings` + `CorrectionReviewSettings.automatic_add` (optional, exclude_if None, only in mode automatic) + cross-checks in `RuntimeSettings.validate_placement_planning` (needs enabled placement; cap <= `max_added_instances`; area inside planning bounds). Profiles dev/H200/correction.example/r3-gen-8gb.example carry `automatic_add` (cap 3, area .002..0.25, aspect .25..4.0, page add-review.html) and `max_added_instances: 3`. Existing tests adjusted: `test_automatic_config.py` (pop `automatic_add` when leaving automatic mode), `test_missing_object_placement.py` (pins 2 -> 3; override loop pops `automatic_add`).
- Helper: `.tmp/autoadd/run.sh <pytest args>` wraps `test_slot.py` with the required env/basetemp (scratch, deleted at handoff).
- Boxes in a C2 `PlacementReply` are normalized floats (ints/1000); `normalized_box_to_pixels` (masking.py:99) rounds outward; `masks_overlap` = any shared pixel. Pixel overlap is therefore computed on outward-rounded pixel boxes (equal to mask rasterization).
- NEXT: `automatic_placement.py` (record, validator, codes), `AUTOMATIC_PLACEMENT` kind, registry branch, operator extension, runtime acceptor (G02/G01 mapping), production wiring, coordinator single route/final count, page module, manifests, tests, docs.

## Progress note 6 (source-verified integration facts; read-only, before writing automatic_placement.py)

- Registry: every consumer calls `registry.resolve_placement(job_id)`; `_stored_review_binding_uncached` calls it BEFORE the bundle plan validates, so the automatic branch must derive only from REQUEST + PLANNING_EVIDENCE + AUTOMATIC_PLACEMENT artifacts (never the bundle). `_validate_support_evidence` (reviewed_authorizations ~1495-1520) reads F4 `validate_stored_proposal` when an authority exists: add an automatic branch there (masks equal the automatic record's protected masks).
- Route: a placement child runs only `ordered_service_ids[0]` (`_route_window(placement=True)`, coordinator `_eligible_routes`); authority carries ONE service_id/capability_id/editor_seed. Automatic ADD mints exactly that route; `_requires_final_count` already returns True for an authorization whose plan introduces content (verify by test).
- Hosted placement (`region_host_N`, `existing`/ALL, location constraint only): registry demands a frozen preview when any ALL region exists, and support assembly then demands a `PluralCandidateApproval` per ALL region. Existing `_fork_accepted_placement` passes no preview, so a hosted human F4 child looks unregisterable today (pre-existing; report as observation, not fixed here). Automatic hosted path (PM decision pending user review): run the existing `preview_reviewed_support` for the host and bind its candidate set as a plural approval with `approve_envelope=False` (candidate-set binding only, no envelope approval); un-hosted needs no SAM. Live hosted SAM run is `not_run`.
- C2 area limits come from `placement_planning`; the automatic range is stricter and has its own codes. C2 `to_add` cap uses `placement_planning.max_added_instances` (3 in the profiles).

## Progress note 7 (implementation log, continued)

- DONE: `CorrectionArtifactKind.AUTOMATIC_PLACEMENT` (correction_jobs.py). DONE: `src/image_correction/automatic_placement.py` (imports OK): constants (`correction-automatic-placement-v1`, own media type, reason codes `automatic_add_*`), `AutomaticPlacementError(reason_code)`, `reason_for_placement_code`, `AutomaticPlacementRecord` (strict, actor `automatic-mode`, binds job/actor/request/planning-evidence/stopped-plan/plan/reply/source sha+size/config/policy/ledger, int boxes on 0..1000 grid, host_region_id, embedded `AutomaticAddSettings` limits), `encode_record/decode_record/record_sha256/proposal_id_for`, `check_selection` (count, cap, image bounds, area, pixel aspect, pairwise disjoint, pixel protected overlap, equality with plan PLACEMENT regions), `derive_selection` (re-runs C2 groups/parse/validate/finalize/assemble from stored evidence), `protected_mask_pngs`, `build_record`, `planning_inputs(planning_evidence_bytes)`.
- NEXT (in order): registry automatic branch (`reviewed_authorizations._resolve_placement` + `_validate_support_evidence`), operator (`register_automatic_plan`/`register_human_reviewed_plan`), runtime acceptor + G01 mapping + terminal page observer, production wiring, coordinator single route/final count, page module, manifests, tests, docs.

## Progress note 8 (implementation log, continued)

Done: `automatic_placement.py` now has record fields service_id/capability_id/editor_seed, `AUTOMATIC_PROPOSAL_PREFIX`, `verify_stored_record`, `automatic_reason_for_codes`, `accept_automatic_placement` (stores AUTOMATIC_PLACEMENT, resolves authority, returns the review bundle with `qwen_live_receipt=outcome.placement_receipt`). `reviewed_authorizations.py`: `_resolve_automatic_placement` (+ `_request_digest`, `_stored_request_without_references`, `_validate_automatic_support`), dispatch-row exemption keyed on the `automatic-` proposal id, support-recipe branch. Both modules import.
NEXT (in order): operator (`register_human_reviewed_plan` automatic placement flag, `register_automatic_plan` single route + PLACEMENT/host-ALL exemption + hosted preview/plural approval), runtime acceptor hook + G01 mapping + terminal page observer, production wiring, coordinator `_eligible_routes[:1]` + `_requires_final_count`, `automatic_add_review_page.py`, manifests (both new modules in 4 lists), tests, lint/mypy, mutants, audit rows, stale list, docs, handoff, delete `.tmp/autoadd/`.

## Progress note 9 (implementation log, continued)

Done (all import; hash-scope test `tests/unit/test_evidence_hash_scopes.py` 82 passed with both new modules in the 4 lists): operator (`register_human_reviewed_plan` refuses non-automatic mint on a job holding AUTOMATIC_PLACEMENT; `register_automatic_plan` single route, PLACEMENT/host-ALL handling, plural approval, protected masks, seed), runtime (`automatic_placement_acceptor`, `terminal_observer` constructor args; `_settle_planning_outcome` G02 site calls the acceptor, `AutomaticRefusal` -> `settle_automatic_exit`; G01 reason via `automatic_reason_for_codes` only when the acceptor is wired; `_await_plan_review` shared; `run_candidates` wraps `_run_candidates` and calls the observer for COMPLETED_UNVERIFIED, errors only logged), production wiring (`_accept_automatic_placement`, `_automatic_add_enabled`, observer lambda), coordinator (`_is_placement_job`: F4 child OR AUTOMATIC_PLACEMENT artifact -> one route, final count, candidate_index=ordinal), `automatic_add_review_page.py` (`render_review_page`, `build_review_view`, `write_review_page`, `observe_terminal_job`).
Background focused regression run of 16 existing test files was started (result below once known).
NEXT: tracked tests (`tests/unit/test_automatic_add_*.py`, fixtures from `tests/unit/reviewed_placement_fixtures.py::placement_fixture("A3"|"C02"|"C05")`), Hypothesis properties, config override tests, integration test (runtime acceptor -> registry -> operator mint), ruff/format/flake8/mypy once, 3-10 mutants on a scratch copy, Configuration audit rows, assumptions A5 (G28 skipped for placement jobs) and A6 (no existing review command applies to a terminal automatic job; page shows the read-only status request), exact stale list from the final diff, `not_run`, sweep, docs once, handoff rewrite, `lf.py` line-ending normalisation (files must be LF), delete `.tmp/autoadd/`.

## Progress note 10 (tests landed; source-verified)

- Source fixes found by tests: `loads_bounded` needs `max_depth=MAX_STORED_JSON_DEPTH`; strict `PendingPlacementEvidence` is re-validated with `model_validate_json(canonical_data(...))`; the stored-plan check compares the regenerated plan with `evidence.candidate_plan_payload` (not the stopped-plan hash); region boxes are tuples; `accept_automatic_placement` builds the bundle with `qwen_live_receipt=None`, exactly as the human child bundle does (`correction_review_operator.py` ~1820, ~2800), because the placement receipt binds the stopped plan and stays in PLANNING_EVIDENCE (the bundle validator requires receipt.plan_sha256 == bundle plan hash).
- Test edits to existing files: `automatic_add` popped where a test switches the mode away from automatic (`test_config.py`, `test_correction_review_operator.py`, `test_wp12_a2_profiles.py`, `test_wp8_evaluation.py`, `test_automatic_config.py`); `test_config.py::test_language_neutral_planner_settings...[audit_protocol]` also disables `automatic_add` because it disables placement planning; `test_missing_object_placement.py` expects `max_added_instances` 3 (A3).
- New tracked tests green: `test_automatic_add_selection.py` (39), `test_automatic_add_review_page.py` (18), `test_automatic_add_record.py` (20), `test_automatic_add_runtime.py` (10), `test_automatic_add_config.py` (44).
- Still to do: operator mint test for a placement job, real `write_review_page` test, fresh-process import-order check, full regression re-run, lint, mutants, audit rows, stale list, docs, handoff.

## Progress note 11 (final regression, lint, mint tests, mutants)

- Regression over 54 files (config, profiles, automatic_*, coordinator, runtime, production, reviewed_*, evidence-hash scopes, r3 semantic): 7042 passed, 24 skipped (pre-existing skips: no directory links on this host; profile without editor section). 60 earlier failures were test doubles that predate `review.automatic_add`; fixed in tests only (`test_config_r1_edges`, `test_auto_reference_config`, `test_vlm_selection_a2`, `test_correction_production`, `test_reviewed_authorizations`).
- REAL DEFECT found by `test_automatic_add_mint.py` and fixed in `correction_review_operator.py`: the production mint of an automatic ADD would have been refused. The automatic bundle has no `qwen_live_receipt` and the job has no lineage record, so `register_human_reviewed_plan` fell into the live-receipt path and refused. New `_verify_automatic_placement_receipt` reads the one PLANNING_EVIDENCE artifact, validates `raw["placement_receipt"]` against request, source, prompt and the stopped plan sha (`raw["audit_plan_sha256"]`), then runs the same on-disk planner-response reread (`_verify_planner_receipt`) as every live plan. Also: `register_automatic_plan` refuses with G28 when `automatic_protected_evidence` is unset (mypy finding, fail-closed).
- Chain test `test_the_real_mint_chains_to_a_queued_candidate_without_a_person` was first a harness issue (the shared runtime fixture's coordinator kept its own store and a placeholder config digest); aligned in the test only.

## Research evidence

Evidence classes: `code` = source inspection of this worktree at `08bd7b62`; `doc` = checked-in project document; `exp` = experiment (none yet). No external library behaviour is relied on beyond Pillow `Image.getexif`/`ImageOps.exif_transpose` already used by the repo and stdlib `html.escape`.

| Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|
| `observation_audit.py:validate_placement` (3168) | raw read | Order: ledger rebind, `to_add = required_total - visible_count`, `to_add < 1` or box/visible mismatch -> `COUNT_INCONSISTENT`, `> max_added_instances` -> `COUNT_EXCEEDS_LIMIT`, `len(new_boxes) != to_add` -> `COUNT_INCONSISTENT`, area bounds -> `SIZE_OUT_OF_BOUNDS`, new vs keep boxes intersection -> `TOUCHES_PROTECTED`, occlusion, scale. No aspect bound, no pairwise check among `new_boxes`, no image-bounds beyond the 0..1000 wire grid, no pixel mask. | code |
| `observation_audit.py:PlacementCode` (1487), `parse_placement_reply` | raw | Wire is strict ints on `PLACEMENT_COORDINATE_SCALE=1000`, `extra=forbid`; C2 failures arrive as `PlacementCode` strings. `COUNT_UNESTABLISHED` is the unquantified-plural / untrusted-count code (ledger text only, never the VLM). | code |
| `observation_audit.py:assemble_audit_plan` (740-816) | raw | Plural = ONE ADD edit with N `placement` regions (`box_xyxy_norm`); a hosted plan adds an `existing` host region (selection `all`, location constraint only). Un-hosted placement has `parent_region_id=None`. | code |
| `reviewed_placement.py:revalidate_proposal`, `publish_pending_placement`, `placement_support_masks` (337, 764, 948) | raw | Revalidation = groups -> `parse_placement_reply` -> `validate_placement` -> `finalize_placements` -> `assemble_audit_plan` must equal the stopped plan; protected masks are the rasterized C2 `decision.protected` boxes (`build_edit_support`, `PlacementGuide`). Inputs live on the planner outcome (`ledger`, `placement_proposal`, `placement_receipt`, hashes). | code |
| `contracts.py:ImageSize`, `CorrectionPolicy` | raw | `ImageSize` is documented "Canonical, EXIF-normalized"; policy has no region field, so "approved edit region" has no existing schema. | code |
| `correction_runtime.py:_settle_planning_outcome` (1196-1265) | raw | G02 `settle_automatic_exit` is the only automatic ADD terminal; G01 `planning_requires_review` for C2 failures; PLAN_REVIEW_BUNDLE store + AWAITING_PLAN_REVIEW afterwards. | code |
| `automatic_review.py` (`AutomaticRefusal`, `settle_automatic_exit`, `write_disposition`, G17) | raw | Pre-candidate refusal ends FAILED with a gate/reason; G17 settles `completed_unverified` for a candidate whose plan introduces content; disposition has `passed_automated_checks` False unless COMPLETED. Reason grammar `^[a-z][a-z0-9_.:-]{0,127}$`. | code |
| `correction_jobs.py:_placement_parent`, `_require_completion_proof` | raw | The F4 fork needs a resting NEEDS_REVIEW parent and a human attestation at completion; a same-job automatic record never goes through that path. Design B (single job) chosen. | code |
| `reviewed_authorizations.py:_resolve_placement` (604-711), `placement_authority.py` | raw | `RegistryResolvedPlacement` is process-local, non-serializable, minted only inside the registry; every consumer funnels through `registry.resolve_placement`. | code |
| `tests/unit/test_evidence_hash_scopes.py` | raw | Closure equality over four literal manifests: a new module imported by a scoped module must be added to all four lists. | code |
| `scripts/r3_e2e/generate_label_page.py` | summary | Offline HTML precedent (static, no network). | code |
| `docs/` + `tasks/REQUIREMENTS.md` R-163, R-189..R-195 | summary | Requirement text as in the brief; "existing review command" = the documented `GET /v1/correction/jobs/{job_id}` status route (no CLI review command applies to a terminal job). Assumption A2 below. | doc |
| Live VLM proposal, GPU edit, SAM host-mask quality | - | Not exercised. | not_run |

## Assumptions needing the PM (PM decision pending user review)

- A1. "Approved edit region" for an un-hosted placement = the PLACEMENT regions of the validated, regenerated plan (`assemble_audit_plan` output); the selected boxes must equal exactly that set, nothing outside it is ever selected. The policy/request schema has no separate region field.
- A2. "Existing review command" shown on the page = `GET /v1/correction/jobs/{job_id}` (documented status route). The page executes nothing.
- A3. Dev/H200/example profiles raise `placement_planning.max_added_instances` from 2 to 3 so the PM cap 3 is reachable; `automatic_add.max_placements <= placement_planning.max_added_instances` is validated.
- A4. An automatic job with auto-reference evidence (`outcome.auto_references`) is refused with its own code; the automatic ADD path does not extend decision 190c.
- A5. The G28 `automatic_protected_evidence` check is skipped for placement jobs: their protected evidence comes from the C2 keep boxes rasterized by `protected_mask_pngs`, which the registry re-derives and binds in `_validate_automatic_support`.
- A6. No existing review command applies to a terminal automatic job, so the page shows only the read-only `GET /v1/correction/jobs/{job_id}` request (see A2).
- A7. Ordinal requests ("add the second mug") and an unquantified plural ("add apples") end terminal (`automatic_add_count_unquantified`): C2 `trusted_count` cannot establish a count from either, and a count is never guessed. This is a gap against R-195's ordinal wording, reported to the PM, not a silent narrowing.

## Pre-mortem rows (accepted -> tracked test; reject only with evidence)

| # | Row | Verdict | Evidence / tracked test (`tests/unit/test_automatic_add_*.py`) |
|---|---|---|---|
| 1 | Replay of an automatic record as a human attestation (or as another job's authority) | ACCEPT | Own artifact kind, media type and schema literal; F4 decoders reject its bytes; the registry automatic branch binds job, actor, request, config, plan and evidence hashes; the human fork keeps refusing automatic parents. Tests: `test_automatic_record_is_not_decodable_as_a_human_attestation`, `test_record_replayed_on_another_job_fails_closed`, `test_the_automatic_selection_is_never_an_f4_publication`, `test_registry_resolves_an_automatic_id_that_cannot_be_an_f4_id`, `test_a_wrong_actor_cannot_resolve_the_automatic_record`, `test_a_person_cannot_register_a_plan_for_an_automatic_add`, `test_a_record_bound_to_another_route_fails_closed`, existing `test_the_operator_refuses_a_reviewed_fork_under_an_automatic_profile` |
| 2 | Normalized vs pixel units | ACCEPT | Boxes are normalized (0..1000 grid); aspect is computed in pixels with the bound source size; rasterization at the source size. Tests: `test_aspect_uses_pixels_not_normalized_units`, `test_mask_is_rasterized_at_the_source_size_of_a_non_square_image`, `test_non_square_source_size_changes_the_aspect_verdict` |
| 3 | EXIF orientation | ACCEPT (no EXIF read in new code) | The size is the EXIF-normalized bound `source_size`; the validator never re-opens image metadata. Tests: `test_portrait_and_landscape_sizes_are_not_swapped`, `test_record_binds_source_size_and_hashes` |
| 4 | Duplicate / overlapping boxes | ACCEPT | C2 never compares new boxes among themselves; new pairwise-disjoint check in outward-rounded pixels. Tests: `test_identical_boxes_are_refused`, `test_overlapping_boxes_are_refused`, `test_touching_boxes_do_not_overlap`, property `test_accepted_selections_are_pairwise_disjoint_in_pixels_property` |
| 5 | Counted, plural and ordinal requests | ACCEPT (ordinal narrowed, A7) | A counted plural proposes exactly `required_total - visible`; a lower cap, a wrong count or a bool count is terminal. "the second mug" and an unquantified plural cannot establish a count (C2 `trusted_count`), so they end `automatic_add_count_unquantified`, never a guessed count. Tests: `test_counted_plural_request_derives_exactly_the_requested_number`, `test_two_mugs_with_one_visible_adds_one_and_two_visible_is_refused`, `test_ordinal_request_is_terminal_not_guessed`, `test_unquantified_plural_is_terminal`, `test_quantified_or_singular_requests_are_not_plural_holes`, `test_count_must_equal_the_expected_number`, `test_count_above_the_cap_is_a_distinct_reason`, `test_bool_count_is_refused`, property `test_count_binding_property` |
| 6 | Prompt injection in the user prompt | ACCEPT | Prompt text reaches only the ledger/VLM; the reply is strict (`extra=forbid`); reason codes are fixed constants. Tests: `test_injected_extra_fields_are_refused`, `test_the_prompt_cannot_raise_the_cap`, `test_reason_codes_are_closed_constants_without_prompt_text` |
| 7 | XSS in the page | ACCEPT | Every dynamic text is `html.escape`d; no script, form, external asset or event attribute; images are data URIs whose digest is checked. Tests: `test_page_escapes_every_text_value`, `test_page_has_no_script_form_or_external_reference`, `test_page_refuses_an_image_whose_digest_differs_from_the_bound_hash`, `test_page_refuses_a_non_raster_media_type`, property `test_html_escaping_property` |
| 8 | Unquantified plural guessed | ACCEPT | Terminal with its own code. Tests: `test_unquantified_plural_is_terminal`, `test_a_refused_selection_ends_terminal_with_its_own_reason` |
| 9 | Page failure un-completes a job / page for non-ADD jobs | ACCEPT | Observer only on COMPLETED_UNVERIFIED with a record; errors logged by class only. Tests: `test_page_failure_keeps_the_job_unchanged_and_is_only_logged`, `test_no_page_without_an_automatic_record`, `test_the_terminal_observer_sees_only_unverified_completions`, `test_a_failing_observer_never_changes_the_settled_job`, `test_a_page_name_that_leaves_the_run_directory_is_refused`, `test_a_run_directory_outside_the_project_is_refused` |
| 10 | Record tampered between planning and authority | ACCEPT | The registry re-derives hashes from stored PLANNING_EVIDENCE and the live config. Tests: `test_tampered_record_fails_closed`, `test_changed_limits_in_live_configuration_fail_closed`, `test_a_receipt_for_another_stopped_plan_refuses_the_mint` |

## Fail-closed allowlist invariant

An automatic ADD placement authority is issued only if ALL hold; anything else is a pre-candidate FAILED with a gate-specific reason (never `completed_unverified`, never waiting, never passed):
1. `review.mode == automatic` and `review.automatic_add` is configured and enabled; otherwise G02 is unchanged.
2. One placement group, `k` selected boxes with `1 <= k <= automatic_add.max_placements`, `k == required_total - visible_count` derived from the trusted ledger (never from the reply or prompt).
3. Each box: ints `0 <= x0 < x1 <= 1000`, `0 <= y0 < y1 <= 1000`; area fraction in `[min_area, max_area]`; pixel aspect (using `source_size`) in `[min_aspect, max_aspect]`.
4. Boxes equal the PLACEMENT regions of the regenerated plan; hosted boxes pass the C2 host relation; un-hosted boxes lie inside the image.
5. Pairwise disjoint (zero shared area); zero overlap with every rasterized protected mask pixel.
6. The reply is the strict wire object that C2 already parses; extra keys, duplicates, non-ints fail.
7. The record has actor `automatic-mode`, its own kind/media type/schema, binds job, plan, source, config and evidence hashes, and is never a `PlacementSourceAttestation`, `PlacementFinalCountAttestation`, `PlacementAttestationRecord` or any human attestation.
8. A candidate only ever settles `completed_unverified` (G17) with reasons; the page states it and executes nothing.

## Configuration impact

| Value | Schema (`config.py`) | Profiles | Notes |
|---|---|---|---|
| Enable + all automatic ADD limits | new `AutomaticAddSettings` as `correction.review.automatic_add` (optional, `exclude_if` None, legal only in `mode: automatic`) | `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml` | r1 examples keep it null (feature off) |
| Count cap `max_placements` | same, `StrictInt` 1..`MAX_ADDED_INSTANCES`; cross-check `<= placement_planning.max_added_instances` | all four, value 3 | `max_added_instances` raised 2 -> 3 in the same profiles (A3) |
| Area fraction range | same, `StrictFloat` 0 < min < max <= 1 | 0.002..0.25 | stays inside `placement_planning` area bounds (validated) |
| Pixel aspect range | same, `StrictFloat` 0 < min <= max | 0.25..4.0 | |
| Review-page enable + file name | same, `StrictBool`, name pattern `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.html$` | enabled, `add-review.html` | written under the job's run output directory (`request.output_dir`, project-contained) |
| Reason codes, record media type/schema, artifact kind | named protocol constants | - | protocol-bound |

Audit rows with test names are in `### Configuration audit` at handoff.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Automatic ADD on/off | `correction.review.automatic_add.enabled` (block optional) | `StrictBool`; block only legal with `mode: automatic`; enabled requires enabled `placement_planning` | four profiles: enabled | `test_acceptance_refuses_when_automatic_add_is_not_enabled`, `test_profiles_without_the_block_keep_automatic_add_off`, `test_automatic_add_requires_review_mode_automatic`, `test_enabled_automatic_add_requires_enabled_placement_planning` | configurable |
| Every value declared (no hidden default) | same block | `must declare every setting explicitly`; unknown key refused | four profiles declare all 8 fields | `test_a_missing_value_is_refused_not_defaulted`, `test_an_unknown_value_is_refused`, `test_committed_profiles_declare_every_automatic_add_value` | configurable |
| Count cap | `...automatic_add.max_placements` | `StrictInt` 1..8; `<= placement_planning.max_added_instances` | 3 | `test_count_cap_override_refuses_a_lower_cap`, `test_count_cap_override_accepts_a_higher_cap_than_the_profile`, `test_the_count_cap_cannot_exceed_the_planned_instance_limit`, `test_invalid_values_are_refused` | configurable |
| Planned instance limit | `placement_planning.max_added_instances` | existing `StrictInt` 1..8 | raised 2 to 3 in four profiles (A3) | `test_missing_object_placement.py` (expects 3), `test_committed_profiles_declare_every_automatic_add_value` | configurable |
| Area fraction range | `...automatic_add.min_area_fraction`, `max_area_fraction` | `StrictFloat`, 0 < min < max <= 1; inside the `placement_planning` area bounds | 0.002 .. 0.25 | `test_area_fraction_override_changes_the_outcome`, `test_the_minimum_area_must_stay_below_the_maximum`, `test_area_bounds_cannot_widen_the_placement_planning_bounds` | configurable |
| Pixel aspect range | `...automatic_add.min_aspect`, `max_aspect` | `StrictFloat`, 0 < min <= 1 <= max <= 1000 | 0.25 .. 4.0 | `test_aspect_override_lower_bound`, `test_non_square_source_size_changes_the_aspect_verdict`, `test_invalid_values_are_refused` | configurable |
| Zero protected overlap | none (safety invariant: any non-zero pixel) | fixed check in `check_selection` | n/a (PM decision 2) | `test_protected_overlap_of_any_pixel_is_refused`, `test_protected_edge_touch_is_allowed` | safety-bound |
| Review page on/off and name | `...automatic_add.review_page_enabled`, `review_page_name` | `StrictBool`; name pattern `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.html$`; resolved inside the run directory | enabled, `add-review.html` | `test_observer_writes_the_configured_name_and_reports_the_path`, `test_observer_writes_nothing_when_the_page_is_disabled`, `test_a_page_name_that_leaves_the_run_directory_is_refused`, `test_invalid_values_are_refused` | configurable |
| Page location | job `request.output_dir` (existing, project-contained) | path guard | n/a | `test_the_page_is_written_atomically_under_the_run_directory`, `test_a_run_directory_outside_the_project_is_refused` | configurable (existing) |
| Route of the automatic ADD | `correction.candidate_policy.ordered_service_ids[0]`, capability from the composed routes | existing | profiles unchanged | `test_a_record_bound_to_another_route_fails_closed`, `test_the_mint_authorizes_one_route_for_an_automatic_add` | configurable (existing); `routes[:1]` is safety-bound (a placement job runs route 0 only, like an F4 child) |
| Editor seed of the placement | `correction.review.placement_editor_seed` (existing) | existing | unchanged | `test_acceptance_stores_one_automatic_record_and_returns_a_bundle` (seed bound in the record) | configurable (existing) |
| Gate ids G01/G02/G28/G31/G36, reason-code strings, `AUTOMATIC_REVIEWER_ID`, `AUTOMATIC_PROPOSAL_PREFIX` | none | closed set `AUTOMATIC_ADD_REASONS` | n/a | `test_reason_codes_are_closed_constants_without_prompt_text` | protocol-bound |
| Record schema literal, media type, domain tag, `AUTOMATIC_PLACEMENT_MAX_BYTES` 262144 | none | strict decode, byte cap | n/a | `test_automatic_record_is_not_decodable_as_a_human_attestation`, `test_injected_extra_fields_are_refused` | protocol-bound |
| Wire grid 1000, `max_placements` upper bound 8 | `PLACEMENT_COORDINATE_SCALE` / `MAX_ADDED_INSTANCES` (existing constants) | existing | n/a | `test_boxes_outside_the_image_or_degenerate_are_refused` | protocol-bound |
| Singular leads, irregular plurals, `ss`/`us`/`is` endings (closed English lexicon) | none | a doubtful noun ends terminal, never a guessed count | n/a | `test_unquantified_plural_is_terminal`, `test_quantified_or_singular_requests_are_not_plural_holes` | protocol-bound (conservative; non-English plurals are a known gap, see Observations) |
| Page raster media types, 64 MiB image cap, CSP, inline style, status route string, banner text | none | `ReviewPageError` on any other type, size or digest | n/a | `test_page_refuses_a_non_raster_media_type`, `test_page_refuses_an_image_whose_digest_differs_from_the_bound_hash` | safety-bound (status route: protocol-bound) |
| Test fixtures (hostile strings, PNG stubs, Hypothesis bounds) | tests only | n/a | n/a | n/a | test-only |

No literal is classified `defect`. The literal scan of the diff (`git diff -U0 -- src/`) shows only the rows above plus the manifest file names.

## Tests, mutants and checks

- New tracked tests: `test_automatic_add_selection.py`, `_record.py`, `_runtime.py`, `_review_page.py`, `_page_write.py`, `_config.py`, `_mint.py`. Hypothesis properties: `test_accepted_selections_are_pairwise_disjoint_in_pixels_property`, `test_count_binding_property`, `test_html_escaping_property`.
- Labelled doubles: stopped planning evidence and SAM (`SamDouble`) in the mint tests, the planner-response re-read (`_verify_planner_receipt`; the fixture has no on-disk artifact), and the acceptor in the runtime tests. The store, settle path, registry, `accept_automatic_placement` and `register_automatic_plan` are the real code. The real mint chains to `CANDIDATE_QUEUED` without a person (`test_the_real_mint_chains_to_a_queued_candidate_without_a_person`).
- Regression: `bash .tmp/autoadd/run.sh -q -n 2 --no-header <54 test files>` gave `7042 passed, 24 skipped in 582.52s`. After it, only tests were added (`test_a_receipt_for_another_stopped_plan_refuses_the_mint`, `test_a_record_bound_to_another_route_fails_closed`); `test_automatic_add_mint.py` and `test_automatic_add_record.py` pass (27 tests).
- Lint on the final bytes: `ruff check src tests` -> `All checks passed!`; `ruff format --check src tests` -> `726 files already formatted`; `flake8 src tests` -> exit 0; `mypy` (configured scope) -> `Success: no issues found in 259 source files`. Each of 8 touched modules imports in a fresh process.
- Mutants (scratch copy of `src`, focused tests; 11 run, 2 survived at first):

| # | Mutant | Result |
|---|---|---|
| M1 | cap check `>` to `>=` | killed |
| M2 | minimum area check dropped | killed |
| M3 | protected overlap ignored | killed |
| M4 | pairwise overlap ignored | killed |
| M5 | plural never unquantified | killed |
| M6 | receipt plan sha unchecked | survived; added `test_a_receipt_for_another_stopped_plan_refuses_the_mint`; killed |
| M7 | automatic job takes the human receipt path | killed |
| M8 | person may register an automatic ADD | killed |
| M9 | registry skips the route binding | survived; added `test_a_record_bound_to_another_route_fails_closed`; killed |
| M10 | page observer fires for any state | killed |
| M11 | cap may exceed planned instances | killed |

## Bug-class sibling sweep

- Replay and binding (record reused as another kind, job, actor, route, config, plan): rows 1 and 10. Probed forms: other job, other actor, other route (found the M9 gap), changed live limits, tampered evidence, stopped-plan mismatch (found the M6 gap).
- Units and geometry (grid vs pixel, non-square, EXIF, touching edges, degenerate, out of image): rows 2-4; edge-touch and one-pixel-overlap tests both ways.
- Count semantics (cap, mismatch, bool, ordinal, plural, already visible): row 5.
- Lifecycle (page failure, observer on other states, cancel or deadline before and during the mint, idempotent mint): row 9, `test_the_mint_is_idempotent_for_an_automatic_add`, existing cancel tests in `test_automatic_mint.py`.
- Output encoding (XSS, data-URI media type, path escape): row 7 and the page-write tests.
- Process lifecycle: no server, worker or subprocess is started by new code; no GPU use.

## Observations (reported, not fixed)

- Ordinal ("the second mug") and unquantified plural requests end terminal (A7); this narrows R-195's ordinal wording until C2 can total them. The plural lexicon is English only.
- The out-of-image refusal in `check_selection` is defensive (the strict wire parse already bounds boxes).
- A hosted human F4 child looks unregisterable today because it passes no preview (pre-existing, untouched).
- `accept_automatic_placement` stores the AUTOMATIC_PLACEMENT artifact before the registry verifies it; on refusal the job ends FAILED and the registry re-verifies on every read, so an orphan record carries no authority.
- `max_added_instances` 2 to 3 changes the planner limit in four profiles (A3).
- The `automatic_protected_evidence` None guard in `register_automatic_plan` has no test: config validation makes it unreachable in automatic mode (defensive, fail-closed).

## Stale evidence (option (a); nothing regenerated, edited, re-pinned or faked)

All 13 changed `src/image_correction` files are in every scope below (checked by importing each manifest in the worktree): `automatic_add_review_page.py` (new), `automatic_placement.py` (new), `candidate_coordinator.py`, `config.py`, `correction_jobs.py`, `correction_production.py`, `correction_review_operator.py`, `correction_runtime.py`, `reviewed_authorizations.py`, and the four manifest files `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`. The two new modules were added to the manifest lists so `test_evidence_hash_scopes.py` (closure equality) stays green.

| Manifest constant (file) | Reports bound (ignored `runs/` tree, main checkout) |
|---|---|
| `gemini_reference_smoke.IMPLEMENTATION_FILES` | Gemini reference smoke reports and the capability evidence suffix that binds them (`gemini-flash-lite-live-qualification.json` family) |
| `flux2_private_http.IMPLEMENTATION_FILES` | `flux2-http-qualification.json`, `flux2-private-*` |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | `qwen21-http-qualification.json` (BASE and SERVICE lists do not contain these files, so `qwen21-qualification.json` and `qwen21-service-concurrency.json` are not made stale by this change) |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` | served micro-batch evidence (`images-edit-qualification.json` family) |
| `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` | served capacity-one evidence (same family) |

Report counts per file are in the evidence-binding section above. Golden pins: none changed; `placement_implementation_sha256()` is computed live.

## Not run

Live VLM proposal; GPU edit; hosted SAM preview for a plural host (SAM double only, and the A3 fixture has no hosted region, so SAM is never called); the on-disk planner-response re-read in the mint tests (stubbed; a live run needs the artifact under `runs/<out>/vlm/`); GitHub Actions; the full suite (Ubuntu CI is canonical); Windows/Linux dispatch.

## Handoff

- **Current status:** implemented and self-reviewed; READY FOR REVIEW. Design B (single job, `AUTOMATIC_PLACEMENT` artifact, registry automatic branch). All checks above are green on the final bytes. Open PM items: A1-A7 and the stale-scope requalification.
- **What was already done:** `automatic_placement.py` (validators, record, acceptor), `automatic_add_review_page.py` (static page and observer), `AutomaticAddSettings` and cross-checks in `config.py`, the four profiles, runtime/coordinator/operator/registry/production wiring, the receipt-verification fix for the production mint, seven new test files, 11 mutants, regression 7042 passed.
- **What the next agent must do:** review the diff once (bindings, fail-closed order of checks, config audit, lifecycle, page escaping); the PM decides A1-A7 and schedules the GPU requalification of the five scopes; a live run needs the real VLM proposal and the on-disk planner-response artifact.
- **What must not be repeated:** the evidence-scope check; the regression above (re-run only the delta); do not mint any human attestation type for an automatic selection; do not regenerate any report or digest here.

# Attempt 2 (sonnet-autoadd2, Sonnet 5.5, effort high): fixes for the deduplicated review findings

Requirements: R-190, R-193, R-194, R-195. Decisions: 264, 215/216, 273 (limits provisional). This section supersedes the attempt 1 row on the plural lexicon (Configuration audit, "Singular leads, irregular plurals") and the "ordinals are terminal" statement; everything else above still holds.

## Findings

| Id | Fix (as a class) | Bug class | Siblings probed | Tests |
|---|---|---|---|---|
| F1 (P2) | Fail-closed allowlist `_total_established` (`automatic_placement.py`): total 1 proceeds only when a ledger requirement has a `trusted_count`, or every group requirement is a `trusted_singular` (nominal present, no quantity carrier, own-NP determiner in `{a, an}`). The model-named target is never an input. A closed-grammar failure of non-ASCII text ends `automatic_add_text_unsupported`; closed non-matching text ends `automatic_add_count_unestablished`. No word list for other languages | Number decided from model-named data or a lexical guess instead of the trusted requirement text | apples/apple, the cats/cat, candles, glasses, dice/die, sheep, cacti/cactus, children/child, "the hat", "my hat", bare "hat", "this/that hat" (C2 grouping refuses them), quantity-carrying text, Vietnamese accented and ASCII-unaccented | `test_unestablished_total_is_terminal_whatever_the_model_named` (12), `test_certified_singular_determiner_establishes_one`, `test_total_established_is_false_for_number_neutral_text`, `test_text_outside_the_english_grammar_is_terminal_with_a_specific_reason`, `test_non_ascii_requirement_never_yields_a_guessed_count`, Hypothesis `test_total_one_is_used_only_when_the_text_certifies_it_property` |
| F2 (P2) | Closed ordinal form "second".."twelfth", "2nd".."12th" read from trusted ledger text only (`_ORDINAL_WORDS`, `_ORDINAL_LEADS`, `_ordinal`), gated by `correction.review.automatic_add.ordinal_requests` and reaching only the automatic planner and `derive_selection` limits. "add a second mug" = final total n: visible count must be n-1, exactly one placement, n <= `max_placements`; otherwise `automatic_add_ordinal_count_mismatch` or `automatic_add_count_above_cap`. C2 rejects a group whose flag differs from the trusted text (COUNT_UNESTABLISHED) or whose `to_add != 1` (COUNT_INCONSISTENT) | Quantity grammar that has no closed positive form for a count word, so it either refuses or is guessed around | 0, 1, 2 visible; n above cap; "a first/thirteenth/13th mug"; "the second mug"; flag off; human F4 path not widened (`proposal_limits` keeps `ordinal_requests=False`, `revalidate_proposal` refuses the ORD proposal) | `test_ordinal_with_one_visible_places_exactly_one`, two-visible and zero-visible terminal tests, `test_ordinal_above_the_cap_is_terminal`, `test_ordinal_flag_off_leaves_ordinal_text_unestablished`, Hypothesis `test_ordinal_places_one_only_with_exactly_n_minus_one_visible_property`, `test_ordinal_planner_stage_mismatch_maps_to_the_ordinal_reason` (asserts one reason), closed-form (22) and out-of-set tests, the human-path refusal test, `test_c2_validation_rebinds_the_ordinal_flag_from_the_trusted_text`, `test_c2_ordinal_group_places_exactly_one_even_when_more_would_fit`, `_ordinal_requests_enabled` tests |
| F3 (Gemini F2) | `len(data.edits) != 1 or len(host_ids) != 1` gives `AutomaticPlacementError(REASON_PROPOSAL_INVALID)` instead of `next(iter(...))` | Unchecked cardinality assumption on a validated structure | zero edits, zero regions, two regions | `test_plan_without_placement_regions_is_a_proposal_failure` |
| F4 (P3) | Tests that kill the two surviving mutants (registry automatic-mode check, receipt `source_sha256`); `configs/README.md` cap 3; test rename in `test_reviewed_placement_properties.py`. The `capability_id` re-check in `_verified_automatic` is intentionally not added: the stored id is compared with the live capabilities at `reviewed_authorizations.py:1636` and `:1732` when the authorization is used, and the configuration holds no capability id to compare earlier | Missing negative test for a security check | each tampered receipt field, both bundle mismatches | `test_registry_refuses_a_stored_record_on_a_non_automatic_job`, `test_registry_resolves_the_same_record_on_an_automatic_job`, `tests/unit/test_automatic_add_receipt.py` (baseline, 4 tampered fields, 2 bundle mismatches) |

Gemini's claim that C2 accepts "thêm những quả táo vào đĩa" is wrong for the accented text: `_closed_alphabet` (`observation_audit.py`) rejects non-ASCII letters, so grouping fails before any VLM call. ASCII-unaccented text ("them nhung qua tao vao dia") passes the alphabet and was the real F1 hole; the allowlist now ends it terminal. Both are tracked by tests.

## Configuration audit (rows added or changed)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Class |
|---|---|---|---|---|---|
| Ordinal requests on/off | `correction.review.automatic_add.ordinal_requests` | `StrictBool`, required (a missing value is refused, no default) | `dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `evaluation/r3-gen-8gb.example.yaml`: `true`; `external-qwen.example.yaml` has no automatic_add block | `tests/unit/test_automatic_add_config.py` (field declared, invalid values, override), `test_ordinal_flag_off_leaves_ordinal_text_unestablished`, `test_ordinal_requests_flag_reaches_only_the_automatic_planner_limits` | configurable |
| Ordinal cap | existing `max_placements` | existing | 3 | `test_ordinal_above_the_cap_is_terminal` (cap 4 override places) | configurable; PM decision pending user review (with cap 3, "fourth" is terminal) |
| Singular determiners `{a, an}` | none | the only unquantified form C2 grouping accepts as singular; every other form is number-neutral | n/a | `test_certified_singular_determiner_establishes_one`, `test_total_established_is_false_for_number_neutral_text` | safety-bound |
| Ordinal words and numerals, ordinal leads | none | closed set, 2..12 | n/a | closed-form (22) and out-of-set tests | protocol-bound |
| New reason strings (`automatic_add_text_unsupported`, `automatic_add_count_unestablished`, `automatic_add_ordinal_count_mismatch`) | none | members of `AUTOMATIC_ADD_REASONS` | n/a | `test_reason_codes_are_closed_constants_without_prompt_text` | protocol-bound |
| Hypothesis `max_examples`, fixture strings | tests only | n/a | n/a | n/a | test-only |

No literal is classified `defect`. `PlacementCode` gained no member; `PLACEMENT_REVISION` is not bumped.

## Stale evidence

Changed source files: `observation_audit.py`, `automatic_placement.py`, `config.py`, `requirement_runtime.py`, `correction_runtime.py`. Each lies in the import closure of all five top scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`; computed with the closure helper of `test_evidence_hash_scopes.py`), so the five report families listed under attempt 1 stay stale and no new family is added. `placement_implementation_sha256()` is computed live (no golden pin). Nothing was regenerated, edited or re-pinned. `reviewed_authorizations.py` and `correction_review_operator.py` were not changed in attempt 2.

## Checks and mutants

- ruff check and format: pass. flake8: clean. mypy over `src`: success, 259 files.
- Final focused run (selection, record, receipt, config, runtime, missing-object placement, requirement runtime, reviewed-placement properties, evidence hash scopes): 3910 passed (`-n 2`).
- Mutants on a scratch copy (confirmed loaded from it), focused tests only:

| Id | Change | Result |
|---|---|---|
| M1 | host check `!= 1` to `> 1` | killed |
| M2 | add "the" to `_SINGULAR_DETERMINERS` | killed |
| M3 | drop the n-1 visible check | killed |
| M4 | cap check `>` to `>=` | killed |
| M5 | drop the closed-text check | killed |
| M6 | ordinal group no longer established | killed |
| M7 | drop the ordinal flag rebind in C2 | killed |
| M8 | drop `to_add == 1` for ordinals | killed |
| M9 | drop `_carries_quantity` in `_certify_subject` | survived; equivalent (`_certify_subject` already returns None for quantity text), pinned by a test |
| M10 | drop receipt `source_sha256` binding | killed |
| M11 | drop registry automatic-mode check | killed |
| M12 | drop ordinal mapping in `automatic_reason_for_codes` | killed |

## Residuals

- The closed grammar is English only; non-English text is terminal, never guessed. No word list for other languages was added.
- "the mug" and bare "mug" are terminal (number-neutral); the user can say "a mug".
- The ordinal cap policy and the narrowing of R-195 to ordinals 2..12 are PM decisions pending user review.
- The VLM observation step may judge "a second mug" as already present; out of scope here.

## Not run

Live VLM proposal, GPU edit and hosted SAM (no GPU, network or model calls); the full suite (Ubuntu CI is canonical); GitHub Actions; Hypothesis `explore` profile; mypy over tests (not configured). `tests/unit/test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields` fails at HEAD independently of this change (dev.yaml evidence paths differ from the example) and was not touched.

## Handoff

- **Current status:** attempt 2 implemented and self-reviewed; READY FOR REVIEW. All checks above are green on the final bytes.
- **What was already done:** F1 allowlist, F2 closed ordinal form behind `ordinal_requests`, F3 cardinality guard, F4 tests, README and rename fixes; `docs/note/R3-auto-add.md` updated; config in four profiles plus the example.
- **What the next agent must do:** review the delta once (the C2 ordinal rebinding in `observation_audit.py`, `_total_established`, the config row); the PM decides the ordinal cap and the R-195 narrowing, and schedules the five-scope requalification and the live VLM run.
- **What must not be repeated:** the stale-scope computation and the mutant pass; the full suite; do not widen the human F4 path to ordinals; do not add language word lists; do not regenerate reports or digests here.

## Attempt 2, PM residual fixes (after round 2 of 2; decision 130)

- Reviews: Gemini ACCEPT, Opus ACCEPT with residual N1 and P3-A/B/C (`R3_AUTO_ADD_A2_REREVIEW_*.md`).
- N1 (PM decision pending user review, 2026-10-11): `derive_selection` no longer refuses an ordinal whose n exceeds `max_placements`. An ordinal adds exactly one object; the cap bounds that placement in `check_selection`. "a fourth mug" with three visible places one, matching "exactly 4 mugs". Test: `test_ordinal_beyond_the_cap_still_places_exactly_one[4,9,12]`; the ordinal property now runs under the default cap.
- P3-A: the non-ASCII derive test asserts `automatic_add_text_unsupported` exactly.
- P3-B: `test_a_group_mixing_a_certified_singular_and_a_bare_plural_is_unestablished` kills MX1 (`all` to `any`), checked.
- P3-C: `test_an_before_a_vowel_ordinal_is_read` ("an eighth mug", "an 11th mug") kills MX2 (drop `("an",)`), checked.
- Checks: ruff check and format clean; mypy clean on `automatic_placement.py`; selection, runtime, record and receipt tests 141 passed (`-n 2`, basetemp inside the worktree; a basetemp outside the project root fails the store containment check by design).
