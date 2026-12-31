> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EDIT-BATCHING: bounded edits per editor request, balanced chained passes (decision 301d, R-252)

## Task brief

- **Task name:** R3-EDIT-BATCHING
- **Responsible role:** `opus-edit-batching`, implementer
- **Task difficulty and assigned model:** high risk (authorization widening across passes, pixel integrity); Claude Code, Claude Opus 5.5 (`claude-opus-5-5`); Opus + Gemini review.
- **Reasoning effort and reason:** xhigh (set by the brief).
- **Preloaded skills:** none loaded.
- **Objective:** a per-editor maximum of plan edits per editor request (default 5); more edits run as balanced chained passes (fewest passes, 6 -> 3+3, 11 -> 4+4+3); coupled edits share a pass, an oversized coupled group refuses by name; per-pass verification plus a whole verification against the original source; rounds re-edit only the failed edits of their pass; a counted removal is one plan edit that may share a request (decision 302b); an editor-placed ADD is never batched; the new default for every editor and edit kind (`sequential`, `one_pass` stay selectable).
- **Requirements:** R-252, R-032, R-050, R-073, R-195. **Decisions:** 278, 282, 287-291, 295, 299c, 300, 301d.
- **Base:** `115ffb0e` (worktree `.tmp/worktrees/r3-edit-batching`, branch `r3-edit-batching-20261013`).
- **Constraints:** worktree only; no `.git` writes; CPU only; labelled doubles; focused tests `-n` <= 2 via test_slot; ruff/flake8/mypy once; R3-COUNT-READING a3 runs in parallel (keep config edits localized).

### Research required before code

Project-owned code only (no new external API, model or algorithm beyond a balanced partition). Questions, answered from installed project source in Research evidence:
1. How does the existing pass machinery scope a pass (regions, references, requirements, masks) and verify the whole?
2. Where do `multi_kind_mode`, `max_edit_rounds`, multipass settings live and how are they validated/budgeted?
3. How do count removal (`count_removal_mixed_edit`) and editor-placed ADD (decision 300 route) constrain pass composition?
4. Which hash scopes, golden pins and depth inventories does a change to these modules touch?

### Configuration impact

New optional block `correction.edit_batching` (`config.py`, beside `CorrectionReferenceSettings`; precedent: `correction.references`, optional, omitted from dumps when absent, so digests of profiles without it stay unchanged):

| Field | Type / bound | Profiles | Class |
|---|---|---|---|
| `mode` | `batched` \| `one_pass` \| `sequential` (required in the block) | `batched` in every tracked profile/example | configurable |
| `max_edits_per_request_by_route` | route ID -> StrictInt 1..64; keys must be exactly the verified routes, the `technical_verification` keys, as for `preservation` (so every route a chain may order has its own maximum; no missing entry = no hidden default; no extra entry = no ignored setting) | 5 per route | configurable (64 = protocol-bound, as `multipass.max_passes`) |
| `max_passes` | StrictInt 1..64 | sized to the candidate deadline | configurable (64 protocol-bound) |
| `pass_timeout_seconds` | float (0, 7200] | per profile | configurable (7200 protocol-bound, as multipass) |

- Budget validator (as `validate_multipass_deadlines`): `support + 2 * max_passes * pass_timeout + cleanup <= candidate_timeout` when the block is present.
- Absent block = pre-301d behaviour (one request, no per-request bound), documented; a test asserts every tracked profile and example declares the block (as for `references`).
- `automatic_add.multi_kind_mode` consistency when both are declared: `sequential` iff `edit_batching.mode == sequential` (no contradictory or ignored value); with the block present the legacy `_sequential_add` path is superseded and `multi_kind_mode: sequential` no longer needs `references.multipass.enabled` (the batching block owns the pass budget).
- Runtime literals: `PARTITION_SEARCH_NODE_LIMIT` (protocol-bound search bound, named refusal `edit_batch_partition_search_exhausted`); edit-kind pass order rank (GLOBAL, REMOVE, other, ADD; safety-neutral ordering, documented).
- Touched settings read, not changed: `references.multipass.object_overflow_policy` (per-group reference trimming in batched passes), `execution.max_edit_rounds`, `correction.service.candidate_timeout_seconds`.

### PM decisions pending user review (conservative, reversible)

1. Config shape above (a correction-level block, not a new `multi_kind_mode` value), since 301d covers every edit kind and `multi_kind_mode` is ADD-only.
2. Absent block keeps legacy single-pass behaviour (no hidden source default of 5); every shipped profile declares 5.
3. Pass order: bins filled in (GLOBAL, REMOVE, other, ADD; then plan order) order, so removals run before additions; dependencies are coupled into one pass, so order never carries a dependency.
4. A batched (multi-pass) result with an edit that needs a final count still ends G17 (`_count_attested` refuses multipass results, unchanged): fail closed; admitting a whole-verified chain to F4 attestation is a separate authorization change.
5. Mid-chain route fallback: none. A failed chain on route A restarts from the original source on the next route with that route's own maximum and partition (each route record binds its own partition digest).
6. Profile timings (`pass_timeout_seconds`, `max_passes`): 1400 s candidate profiles 2 x 270 s, 900 s profiles 2 x 145 s, H200 3 x 195 s, each at or under the candidate deadline. Risk: dev 270 s is below the FLUX Images Edit transport bound (480 s); a slower pass ends TIMED_OUT (fail closed). Calibrate on the GPU round.
7. A chained ("pass") result is not reviewable on its own (`_has_bound_raw_candidate` keeps it unbound, fail closed); only a whole-verified chain is.
8. Rounds narrow to the coupling closure of the failed edits inside their own pass (`narrow_pass`); a violated requirement owned by no edit in the pass (must-keep) ends `edit_round_scope_unsupported`.
9. At most one counted removal per plan (two go to REVIEW at the audit); 302b dropped only the single-edit rule.
10. N <= M with the references above the cap keeps the legacy reference multipass (unchanged); batching splits only by edit count, coupling and the reference cap.

### PM addendum (decision 302b, 2026-10-13) replaces brief item 4

- A counted removal is one plan edit; it may share a batched request with other edits up to the maximum; no overlap guard; coupled edits stay together.
- Drop `count_removal_mixed_edit` (observation_audit l.729-740, audit_plan l.879-882, support_assembly l.716-719); keep refusals where the removal cannot be built (`count_removal_mask_unsupported`, `count_removal_dilation_forbidden`, selection mismatches, G29).
- Verification: the pass with the removal verifies its COUNT (F1/T1) and keep requirements (PROTECT); the whole verification against the original repeats the count; T2 still ends `completed_unverified` (302c).
- Tests: mixed plan in one pass incl. overlapping regions; removal fails while others pass -> only the removal re-edited in its pass; a kept instance changed by another edit caught by the keep/count verification.

### Fail-closed allowlist invariant

A plan edit reaches an editor only inside one pass of a partition that is (a) computed deterministically from the reviewed plan, the route's configured maximum and reference cap, (b) bound by digest into every pass report, (c) keeps every coupling group whole, (d) has at most M edits and at most the route's reference cap per pass. Pass k edits C(k-1) only inside its own support (composite and technical verification against C(k-1) with its own mask); the chain passes only if every pass passed and one whole verification of the delivered final against the ORIGINAL source (technical over the union of pass supports plus visual over every requirement and region) passes. Anything else (oversized group, pass limit, deadline, search bound, editor-placed plan above M, unscoped round, cancellation) ends with a named refusal or a non-passing chain; never a partial pass, a silent split, a cumulative mask or a re-inserted source pixel.

### Design (session 3)

- New module `edit_batching.py`: coupling closure (union-find over shared target entity, shared region, parent_region links, requirement `depends_on` closure, shared requirement); 2D first-fit DFS (groups in rank/plan order, bins in order, symmetry break, node bound); K minimal from ceil(N/M) up to `max_passes`, then the least max load L; partition digest. Returns `ReferencePass` scopes (object_id `batch-<k>`).
- `run_reference_passes`: when `edit_batching` is present: `one_pass` and N > M -> refuse `edit_batch_size_exceeded`; `batched` and N > M, or `sequential` with > 1 group -> batched chain; else the existing path. Editor-placed plan needing a chain -> `editor_placed_batching_unsupported`.
- `ReferencePassExecution.own_support: bool` (batched chain only): `_run_sent` uses only the pass mask and retargets the verification/composite request to C(k-1); `verify_multipass_whole` re-runs the technical verifier against S0 over the union of pass supports (composite: `final_candidate` + zero outside tolerance; else the raw candidate with the diagnostic union mask).
- Rounds in a batched pass: scope narrowed to the failing edits of that pass (`round_scope` owners within the pass), from the round's previous candidate, own support.
- Deadline windows use `edit_batching.pass_timeout_seconds`; whole check needs a window.
- Result validators (`correction_pipeline.py` l.531-534, l.574-579) require technical/composite source == S0. New `CorrectionPipelineResult.chained_support: Literal["pass","whole"] | None` (excluded when None, so no existing family stales): "pass" -> technical and composite source == compiled `images[0]` (C(k-1)); "whole" -> technical source == S0; multipass chain: all-or-none chained, a passing chained chain needs final verifications with technical source == S0. Rejected: a `ReferencePass` field (stales all multipass evidence), an object_id prefix (forgeable).
- `_run_sent` own support: `request`/`reviewed_request` retargeted to C(k-1) with `retarget_pass_source(request, previous)` (no execution: requirements kept for the gate, pending marked N/A); masks not replaced (own `sent.support_mask_png` / own diagnostic mask).
- `verify_multipass_whole` own support: `technical_verifier(S0 request, terminal editor result, final_candidate=composite.final, composite_support_mask_png=union)` on composite routes, else `diagnostic_support_mask_png=union`; the new report feeds the visual call and the gate. The technical verifier reads only `request.source` and the candidate (`correction_composition.py:143-247`), not editor provenance.
- Pending requirements computed from the FULL pass scope in rounds (a round verifies every requirement of its pass); round scope = `ReferencePass(batch-k, failing owners, their refs, ())` (same object_id, so `_re_edited` holds).
- Resume: production multipass gets no `PipelineReplayRecord` (`replay=` only at `r1_cli_manifests.py:371`); a chain is in-process within one candidate attempt; the partition is a pure function of (plan, M, cap, mandatory refs) and its digest is bound into every pass report.
- 302a: dev chain `[flux2-klein-global-images-edit, flux2-klein-images-edit]`; per-route max keyed by the route chain (route IDs = editor service IDs, `self._service_id` at both route callers).

## Progress log

- Session 1 (reading, no edit): CLAUDE.md, brief, pre-mortem (whole), template, LESSONS digest, decision 301d and R-252 text, `reference_multipass.py` (whole), `reference_pass_execution.py` (whole), `edit_rounds.py` (whole), `R3_COUNT_REMOVE_TASK.md`, `R3_MASKFREE_ROUTES_TASK.md`.
- Facts so far (source-verified):
  - `run_reference_passes` (`reference_pass_execution.py:41`) runs only when `correction.references.multipass.enabled`; passes come from `objects_from_plan` (ADD-only, one ENTITY owner per edit) + `plan_reference_passes` (one pass per object). Sequential mode (`_sequential_add`, l.470) = `automatic_add.multi_kind_mode == "sequential"` with >1 ADD edits.
  - Per pass: `prepare_auto_reference_support(... reference_pass=scope)` + `composer.compose(..., reference_pass=ReferencePassExecution(scope, ordinal, previous, pending, tuple(masks), claim))`; `retarget_pass_source` swaps the source, drops pending requirements/preservations; the scoping of edits/regions per pass happens in support assembly (to read).
  - Deadline gate per pass: `2 * (passes left) + len(results)` windows of `multipass.pass_timeout_seconds` (l.198). Rounds per pass up to `effective_edit_rounds`; a whole verification (`terminal_binding.whole_verifier`) over all regions/references; `_chain` marks `multipass_whole_verified`.
  - Editor-placed plans refuse multipass (`editor_placed_multipass_unsupported`, l.121).
  - `config.py`: `AutomaticAddSettings.multi_kind_mode: Literal["one_pass","sequential"]` (l.5363), `CorrectionReferenceMultipassSettings` (l.5898, `pass_timeout_seconds`, `max_passes`), budget term l.6318, `execution.max_edit_rounds` (l.6986).
- Next: read support-assembly pass scoping, composition (`compose` with `reference_pass`), whole verifier, config multipass block and its profiles, count-removal preflight; then write Configuration impact and the invariant.
- Session 2 (reading, no edit) facts:
  - Support assembly runs on the ORIGINAL source S0 for every pass (hash check vs plan provenance); `_reference_bindings`, `_edit_request` and the diagnostic mask filter edits/regions by `reference_pass.edit_ids` (`support_assembly.py:518-601, 1592-1598, 1734-1745`); `_preflight` checks the FULL plan (`count_removal_mixed_edit` at l.718 is plan-wide).
  - `compose` (`correction_composition.py:475-540`): work.edit_request keeps S0; the editor gets `retarget_pass_source(..., previous_source)`.
  - `correction_pipeline._run_sent` (l.1085-1115): a pass composites/verifies with the CUMULATIVE mask (prior pass masks + own) against S0 (`reviewed_request`, l.1192-1197, 1368-1370). So today pass k may redraw earlier passes' support undetected (pre-mortem 1.2/2.2).
  - Count removal: refused mixed at `observation_audit.py:729-740` (plan -> review), `audit_plan._validate_count_regions` l.879-882, `support_assembly._preflight` l.716-719; automatic authorization refuses count + placement job (G29, `correction_review_operator.py:1577-1583`); `count_removal._requested_k` works per region (owner edit unique) and needs no single-edit plan.
  - "capacity one" (decision 300) is CONCURRENCY capacity (`concurrency_mode: capacity_one`), not edits per request.
  - Per-route config precedent: `automatic_add.placement_mode_by_route` (route-id pattern, <=64 entries); routes = `correction.candidate_policy.route_chain`.
- Session 3 (design, no runtime edit): config impact, PM decisions, addendum, invariant, design written; EDITOR_VLM_RULES and PLATFORM_GPU_RULES read (no conflict: no model/endpoint change); recall searched (301d, 302a-c). Next: implement config block -> `edit_batching.py` + Hypothesis tests -> execution (`run_reference_passes` batched branch, own support, whole S0 technical, `chained_support`) -> count relaxation (302b) -> tests, mutants, lint.
- Session 4 (implementation started):
  - DONE `config.py`: `MAX_EDITS_PER_EDITOR_REQUEST = 64`, `CorrectionEditBatchingSettings` (mode, `max_edits_per_request_by_route` 1..64 per route, `max_passes`, `pass_timeout_seconds`, `max_edits_for`), `CorrectionSettings.edit_batching` (optional, excluded when None), `validate_edit_batching` (keys == route chain, budget, multi_kind iff), RuntimeSettings sequential check relaxed when the block exists.
  - DONE 12 tracked profiles declare the block (all load): 1400 s candidate profiles 2 x 270 s; 900 s profiles 2 x 145 s; H200 3 x 195 s (sized from docs/editors.md timings: FLUX.2 8 GB 58-104 s per edit, SDXL 31-59 s; PM decision pending user review). Dev chain in this base is `[flux2-klein-images-edit]` (302a chain not in base); keys follow the actual chain.
  - Coordinator design: `_has_bound_raw_candidate` / `_has_automatic_composite_evidence` get a strict chained branch (every pass composite zero-outside on its own technical; whole technical outside 0; visual source S0, candidate = final composite).
  - Next: `edit_batching.py` (coupling + partition + digest) -> pipeline own support -> batched branch -> coordinator -> 302b -> tests.
- Session 5:
  - DONE `edit_batching.py` (coupling_groups, partition_passes, partition_digest; ruff-formatted).
  - Facts: global regions get a full-canvas support mask (`support_assembly.py:1162-1170`, `masking.build_edit_support(allow_global=True)`), so the union of pass masks covers a global pass. Region bindings must name only request edits (`editor_contracts.py:636-642`), so the whole technical cannot take `whole_regions` in an `EditRequest`; it uses the terminal S0 request plus `diagnostic_support_mask_png=union` (raw path) or `final_candidate`+`composite_support_mask_png=union` (composite path).
  - Coordinator impact (composite routes only; dev FLUX.2 routes are `native_only`): `_has_bound_raw_candidate` (composite source == S0), `_has_automatic_composite_evidence` (metrics vs own-mask pixels, visual source == composite source) and `_has_durable_composite_integrity` (composite source must be a SOURCE_IMAGE artifact; callers l.1268, 1756, 2130) all assume S0-sourced composites. A chained composite (source C(K-1)) needs a strict chained branch: C(K-1) bound as the previous entry's stored COMPOSITE_CANDIDATE/RAW_CANDIDATE, whole technical support = recomputed union. Without it a composite-route chain fails closed (G21).
- Session 6 (pipeline own support done):
  - DONE `reference_multipass.ReferencePassExecution.own_support` / `whole_support_masks`; `retarget_pass_source(request, source)` without execution keeps every requirement.
  - DONE `correction_pipeline`: `_run_sent` own support (request/reviewed request retargeted to C(k-1), no cumulative mask); `CorrectionPipelineResult.chained_support` ("pass" set by `_result`, "whole" by the whole check) with validators (all-or-none per chain; chained pass technical source = its compiled source; chained composite source = compiled `images[0]`; "whole" technical source = S0; passing chain needs "whole" top level and final verifications); `verify_multipass_whole` own support runs `_verify_chain_whole_technical` (S0 vs final over the union of every support; composite zero outside) -> `multipass_whole_technical_failed` (FAILED) when unbound; visual only when that technical passed; `_editor_placed_refusal` also refuses own-support passes.
  - Next: batched branch in `run_reference_passes` (batching present: `one_pass` N>M -> `edit_batch_size_exceeded`; `batched` N>M or `sequential` >1 coupled group -> chain; `_sequential_add` off when batching is configured), coordinator chained branch, 302b, tests.

### Session 7 note (2026-10-13)

- Done: `run_reference_passes` batched loop (`pass_timeout`, `run_scope` narrowed by `narrow_pass` on rounds, `own_support`, masks appended once per carried-forward result, `multipass_whole_support_unavailable` when a batched mask is missing, `whole_support_masks`, partition digest key `edit_batch_partition_sha256` in every pass report). `_pass_retryable` -> `_retry_owners` (returns owner edit ids).
- Done: coordinator chained branch: `_has_bound_raw_candidate` (composite source = compiled source when chained; technical vs S0 keeps chained "pass" results unbound -> not reviewable, fail-closed, PM decision pending), `_has_automatic_composite_evidence` (chained needs "whole", union support area from every pass composite, visual vs S0), `_has_durable_composite_integrity` and `verify_stored_composite` (stored chain linkage `_stored_chain_origin`; source is a COMPOSITE_CANDIDATE), `_result_summary` `chained_support` key.
- Next: ruff/mypy on touched files; 302b count relaxation; hash-scope lists; doubles/config_factories; tests; task-file sections.

### Session 8 note (ctx-nudge)

- 302b done in src: removed `count_removal_mixed_edit` (support_assembly), the single-edit rule (audit_plan `_validate_count_regions` + docstring) and the observation_audit mixed REVIEW; kept "at most one count selection per plan" (two counted removals -> REVIEW "one plan carries at most one counted removal"; PM decision pending). Must-keep = SATISFIED keep requirements are never pending, so every pass and the whole check verify them; COUNT items use typed F1 `observe_count`. `_count_attested` still refuses multipass (G17 holds for chains with N > M; PM decision pending).
- Tests updated: test_audit_plan_count (mixed local plan validates), test_count_removal (shares plan; two counted -> review), test_count_removal_support (unapproved second edit refuses by own name; approved overlapping mixed request READY with native mask = removed union + other support; `PerQuerySam` double).
- Found: chain-rewriting test doubles (23 files) fail `validate_edit_batching` (keys must equal route_chain). Next: re-key the map by the verified routes (`technical_verification`, like `preservation`) so every chain route has its own maximum; update profiles/examples; then hash-scope lists, doubles, new tests, audit.

### Session 9 note (stale-double sweep)

- Kept both validators (exact verified-route keys; `support + 2*max_passes*pass + cleanup <= candidate`), fail-closed like `preservation`/multipass. Fixed stale doubles: route-narrowing helpers now narrow `edit_batching.max_edits_per_request_by_route` (auto_reference_placement_fixture, test_fix282_bounds, test_r1_local_routes, test_wp12_a2_profiles, test_wp8_evaluation, test_b3_tls_qualifier, test_wp12_b2b_settings, test_config_r1_edges x2); `edit_batching=None` in legacy multipass SimpleNamespace doubles (test_reference_pass_execution, test_auto_reference_execution); deadline-masking tests lower `pass_timeout_seconds` (test_correction_review_operator 265 s, test_qwen21_routes 260 s) or pop the block (test_config cold start, test_automatic_add_config legacy sequential).
- Pre-existing on base 115ffb0e (git-archive snapshot run): test_r1_local_routes x2 (placement_mode_by_route unknown route), test_vlm_selection_a2::test_verification_needs_the_planner_profile_at_load (automatic_count_removal fires first). Not this task.
- Open risk for GPU round: dev `pass_timeout_seconds` 270 s < FLUX Images Edit transport bound 480 s; a slower pass ends TIMED_OUT (fail-closed). PM decision pending user review.
- Next: placement_mode_by_route sequential test, mixed count SAM double, goldens (stale family), then new batching tests, hash-scope lists, docs AUDIT_PLAN/N087, checks.

### Session 10 note (ctx-nudge)

- Done: `edit_batching.py` added to the 4 evidence hash-scope lists; docs de-contradicted for 302b (`contracts/AUDIT_PLAN.md` count paragraph, N087 Plan bullet, `docs/note/README.md` N087 index entry). Rerun of 23 previously failing files: 1329 passed, 3 failed = the 3 base failures only (stale-double sweep complete).
- Fix in final write-up: Configuration impact still says keys = `candidate_policy.route_chain`; the code keys by the verified routes (`technical_verification`). Objective line still says count removal isolated (302b: not isolated).
- Next: new tests. `test_edit_batching.py` (real AuditPlan builder validated by probe: attribute/remove/add/host_subregion edits; brute-force oracle for minimal/balanced; coupling oracle; refusals; narrow_pass; digest). Execution: add `edit_batching` kwarg to `execute` in test_reference_pass_execution and a 2-entity variant of `support_request` (both fixture edits target e1, so they couple); own-support drift property via `pytest.MonkeyPatch.context()`; whole-union tamper via a wrapped `ReferencePassExecution`; count 302b chain via `mixed_count_request` (test_count_removal_support) with M=1 if the edits do not couple.

### Session 11 note (in progress)

- Done: `tests/unit/test_edit_batching_config.py` (53 passed: 12 profiles, overrides, refusals, deadline bound, sequential match, absent block).
- Harness: `test_reference_pass_execution.py` got `edit_batching` kwarg, `EditorDouble.paint` hook, `VisualDouble.PIXELS` map (behaviour unchanged).
- `tests/unit/test_edit_batching_execution.py` written: 16/20 pass. Open: `_chain` appends `multipass_partial_candidate` to the whole-technical / whole-support codes (tests to assert membership); coupled-group fixture refuses `edit_batch_reference_limit_exceeded` first (two mandatory refs > cap 1) -> use a 2-ref route for the oversized-group case.
- Next: fix those 4, add 302b count-removal execution tests if the fixtures allow, then task-file sections, mutants, lint, cleanup.

### Session 12 note (ctx-nudge)

- Done: the 4 execution fixes plus 3 decision-302b tests (mixed count plan: one shared pass at M=5 and the removal ranked first at M=1; a failed removal or other edit narrows its round to itself; a kept instance violated -> `edit_round_scope_unsupported`). Focused run 475 passed (execution, rounds, multipass a2, partition, config, hash scopes, json depth, golden, a9).
- Mutants (scratch copy, focused tests): 10 of 11 killed; m6 (pipeline cumulative-mask guard alone) is equivalent because the runner passes no prior masks in own-support mode; the combined two-site m6b was killed.
- Lint: the first ruff run found 5 check and 3 format findings (fixed); final: ruff check "All checks passed!", ruff format --check "35 files already formatted", flake8 exit 0; mypy (configured `src/image_correction` scope) "Success: no issues found in 276 source files". Re-run after the fixes: 381 passed.
- Next: fix the R3-auto-add.md sequential sentence (contradiction), then the final task-file sections (Configuration impact keys, objective, research, pre-mortem map, tests/mutants, audit, stale list, not_run, labels), then clean the scratch.
- Done after the note: `docs/note/R3-auto-add.md` sequential sentence now matches the code (the only contradiction found); final sections below.

## Research evidence

All rows read raw from the worktree at base `115ffb0e` plus this diff; no external API, model or library behaviour is new.

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Pass scoping | `support_assembly.py:518-601, 1592-1598, 1734-1745` | raw | Every pass assembles on S0; edits, regions, references and the diagnostic mask are filtered by `reference_pass.edit_ids` | source-verified |
| Base mask per pass | `correction_pipeline._run_sent` (base l.1085-1115, 1192-1197) | raw | Base pass k composited and verified over prior masks plus its own against S0, so a later pass could redraw earlier support undetected; hence own support against C(k-1) | source-verified |
| Whole-check inputs | `correction_composition.py:143-247` | raw | The technical verifier reads only `request.source` and the candidate, so S0 vs final over the union is a valid check | source-verified |
| Global edits in the union | `support_assembly.py:1162-1170`, `masking.build_edit_support(allow_global=True)` | raw | A global region gets a full-canvas mask, so the union covers a global pass | source-verified |
| Whole request shape | `editor_contracts.py:636-642` | raw | Region bindings must name request edits, so the whole check uses the terminal S0 request plus the union mask, not a synthetic request | source-verified |
| Existing settings | `config.py` `multi_kind_mode`, `CorrectionReferenceMultipassSettings`, budget validator, `execution.max_edit_rounds` | raw | The batching block follows the multipass bounds (64, 7200 s) and budget formula | source-verified |
| Count removal | `observation_audit.py:729-740`, `audit_plan.py:879-882`, `support_assembly.py:716-719` (base), G29 `correction_review_operator.py:1577-1583`, `count_removal._requested_k` | raw | The single-edit rule was a plan-wide refusal (dropped by 302b); `_requested_k` is per region and needs no single-edit plan | source-verified |
| Editor-placed ADD | base `reference_pass_execution.py:121`; decision 300 profiles | raw | Editor-placed plans refuse multipass; "capacity one" is concurrency (`concurrency_mode: capacity_one`), not edits per request | source-verified |
| Resume | `r1_cli_manifests.py:371` (only `replay=` caller) | raw | Production multipass has no replay record; the partition is a pure function of (plan, M, cap, mandatory refs), its digest in every pass report | source-verified |
| Hash scopes and pins | `test_evidence_hash_scopes.py`, `test_auto_reference_off_golden.py`, `test_json_depth.py` | raw + run | `edit_batching.py` joined the 4 scope lists; profile digests re-pinned (old digests in comments); json depth unchanged | experiment (tests pass) |
| Pass timeouts | `docs/editors.md` timings (FLUX.2 8 GB 58-104 s per edit, SDXL 31-59 s) | raw | Profile values sized at or under the candidate deadline; multi-edit pass time unmeasured | documented + assumption |
| Pillow pixel read | Pillow 12.3.0 installed; deprecation warning observed | run | `get_flattened_data` replaces deprecated `getdata` in the new test helper | experiment |

## Pre-mortem mapping (Gemini, classes 1-7)

| Item | Verdict | Tracked test(s) / reason |
|---|---|---|
| 1.1 pass edits outside its support | covered | `test_a_chain_edits_each_pass_in_its_own_support_and_checks_the_whole_against_the_source` (requests `[["ed1"],["ed2"]]`, each pass mask = its own box), `test_no_pass_changes_a_pixel_outside_its_own_support` (Hypothesis) |
| 1.2 cumulative masks | covered | same chain test; mutant m6b killed |
| 1.3 cross-pass approval reuse | not applicable | One reviewed plan and authorization cover every pass by design; each pass request is scoped by `reference_pass.edit_ids` (chain test) and its digest-bound partition |
| 1.4 count removal / editor-placed mixed masks | changed by 302b / covered | Counted removal shares a pass: `test_a_counted_removal_shares_a_pass_with_an_overlapping_edit`, `test_a_mixed_count_plan_edits_the_count_union_and_an_overlapping_region`; editor-placed: `test_an_editor_placed_plan_is_never_batched` (m5 killed) |
| 1.5 reference leak | covered | `test_reference_trimming_follows_the_overflow_policy_per_group`, `test_a_reference_trimmed_by_one_group_but_kept_by_another_is_sent`; assembly filters references by pass edits (unchanged) |
| 2.1 drift of earlier pixels | covered | `test_a_native_pass_redrawing_an_earlier_support_fails_its_own_check`, Hypothesis drift property |
| 2.2 source reinsertion | covered | `test_a_composite_pass_keeps_the_previous_candidate_outside_its_own_support` (composite base C(k-1), raw keeps the redraw) |
| 2.3 whole baseline | covered | chain test (whole technical source = S0), `test_a_whole_union_missing_a_pass_support_fails_closed`, `test_a_raw_final_outside_the_tampered_union_never_passes` (m7 killed) |
| 2.4 overlapping composite masks | covered, different design | Overlap is not coupled; a later pass changing an earlier object fails verification: `test_a_kept_requirement_changed_inside_the_pass_support_stops_the_chain` |
| 3.1 balanced split | covered | `test_the_fewest_balanced_passes_for_independent_edits` (6 -> 3+3, 11 -> 4+4+3), property `test_the_partition_is_minimal_balanced_whole_and_deterministic` (brute-force oracle; m1 killed) |
| 3.2 coupling closure | covered | `test_coupling_is_the_closure_of_shared_entities_and_dependencies` (property), `test_dependencies_and_region_families_couple_but_shared_references_do_not` (m2 killed) |
| 3.3 oversized coupled group | covered | `test_a_coupled_group_shares_one_pass_and_an_oversized_one_refuses_by_name`, execution refusal `coupled_group_exceeds_editor_capacity` |
| 3.4 dependency order | covered | Dependencies couple into one pass, so no cross-pass dependency exists; removals first: `test_removals_run_first_and_additions_last_in_plan_order_otherwise` (m3 killed) |
| 3.5 deterministic on resume | covered | property (determinism), `test_the_same_plan_replays_the_same_partition_digest`, `test_the_digest_is_the_canonical_partition_document` |
| 4.1 round across a pass boundary | covered | `test_a_round_re_edits_only_the_failed_edit_of_its_pass`, `test_a_round_narrows_to_the_failed_coupled_groups_of_its_own_pass`, `test_a_kept_requirement_changed_inside_the_pass_support_stops_the_chain` (m4 killed) |
| 4.2 mid-chain fallback | verdict (reasoned) | No mid-chain fallback exists: a route attempt runs the whole chain from S0 with its own partition (PM decision 5); no new test |
| 4.3 deadline | covered | `test_the_chain_refuses_without_deadline_budget_and_stops_on_cancellation`; config deadline bound tests (m9 killed) |
| 4.4 resume after a crash | verdict | In-process chain within one candidate attempt; no resume record exists (research row "Resume"); the digest binds the partition |
| 4.5 idempotent evidence | covered | every pass report carries the same partition digest (chain test); artifact storage unchanged |
| 5.1 per-editor maximums | covered | `test_a_non_default_override_reaches_the_settings` (1..4 per route), unconfigured route refusal, `test_a_route_without_a_maximum_gets_no_default` (m10 killed) |
| 5.2 mask-free routes | covered, different design | Editor-placed plans needing a chain refuse by name (`editor_placed_batching_unsupported`), not unit passes: they have no support mask to verify a chained pass |
| 5.3 Gemini soft masks | verdict | No Gemini-specific path: every pass gets the same own-support technical check as native routes (2.1 tests) |
| 5.4 reference limit | covered | refusals `edit_batch_reference_limit_exceeded`, 2D partition property (cap per pass) |
| 6.1 REMOVE before ADD | covered | 3.4 test; 302b test (removal ranked first at M=1) |
| 6.2 negation violated later | covered | whole visual over every requirement against S0 (chain test visual sources), kept-requirement test |
| 6.3 final count only at the end | covered + verdict | The removal's pass verifies its count (pending requirement) and the whole check repeats it; a failed removal re-edits alone (`test_a_failed_removal_is_the_only_edit_its_round_re_edits`); a kept instance violated stops (`test_a_kept_instance_changed_by_another_edit_gets_no_round`); attempt 2 (303a): a chained count result passes only through its whole verification against S0 with every must-keep held, else G17 |
| 7.1 bound validation | covered | config refusal tests (0, -1, True, 5.0, "5", None, 65) |
| 7.2 default 5 | covered | every one of 12 profiles: 5 per verified route; absent block = legacy, no hidden source default |
| 7.3 64-edit bound | covered | `MAX_EDITS_PER_EDITOR_REQUEST` 64 accepted, 65 refused; attempt 2 (F4): no pass cap, a chain its deadline cannot hold refuses `edit_batch_deadline_exceeded` |

## Tests and checks (actual)

- New: `test_edit_batching.py` (15 functions, 2 Hypothesis properties), `test_edit_batching_config.py` (14 functions, 53 cases), `test_edit_batching_execution.py` (19 functions, 1 Hypothesis property; 3 for 302b). Harness: `test_reference_pass_execution.py` (`edit_batching` kwarg, `EditorDouble.paint`, `VisualDouble.PIXELS`; behaviour unchanged). Doubles are labelled, CPU only.
- Focused run (test_slot, `-n 2`): execution, `test_fix282_edit_rounds`, `test_reference_multipass_a2`, partition, config, `test_evidence_hash_scopes`, `test_json_depth`, `test_auto_reference_off_golden`, `test_auto_reference_a9`: 475 passed. After the lint fixes: execution, harness, partition, config, `test_count_removal_support`, `test_config`: 381 passed.
- Stale-double sweep (session 10): 23 previously failing files, 1329 passed, 3 failed = the 3 base failures (`test_r1_local_routes` x2, `test_vlm_selection_a2::test_verification_needs_the_planner_profile_at_load`), failing identically on base `115ffb0e`.
- `ruff check`: "All checks passed!"; `ruff format --check`: "35 files already formatted"; flake8: exit 0 (35 changed Python files). mypy (configured scope `src/image_correction`): "Success: no issues found in 276 source files". An earlier mypy run on the changed test files reported pre-existing strict errors in the test tree, outside the configured scope.
- Attempt 2 new files: `test_edit_batching_evidence.py` (F1: real 3-pass chain through the real coordinator and SQLite store), `test_edit_batching_counts.py` (303a: 2 positive shapes, 19 forgeries), `test_count_removal_pairs.py` (303b, 8). Changed: `test_edit_batching.py`, `test_edit_batching_execution.py`, `test_edit_batching_config.py`, `test_auto_reference_off_golden.py`, `test_count_removal.py`, `test_audit_plan_count.py`.
- Attempt 2 runs (test_slot, `-n 2`): coordinator regression after the `_summary_bytes` fix (every `tests/unit` file naming `CandidateCoordinator|_result_summary|verify_stored_composite`, plus execution, `-m "not serial_lifecycle"`): 2106 passed, 14 skipped (missing Qwen processor). Focused suites after formatting: 341 passed. The four test files changed after the sweep (`test_edit_batching`, `_counts`, `_execution`, `_evidence`), on final bytes: 101 passed.
- Attempt 2 lint: first run found RUF001, B905, 3 E501 and 8 unformatted files (fixed). Final: `ruff check` "All checks passed!"; `ruff format --check` "18 files already formatted" (the 18 changed Python files), then "4 files already formatted" for the 4 test files edited after it; flake8 exit 0 both times. mypy win32 and `--platform linux`: "Success: no issues found in 276 source files" (no `src` change since).

## Mutants (scratch copy, focused tests, `-n 2`)

| ID | Change | Result |
|---|---|---|
| m1 | partition starts at the maximum load (no balancing) | killed |
| m2 | no `depends_on` closure | killed |
| m3 | no operation rank | killed |
| m4 | round not narrowed | killed |
| m5 | editor-placed refusal removed | killed |
| m6 | pipeline cumulative-mask guard alone | survived: equivalent (runner sends no prior masks in own-support mode) |
| m6b | both cumulative-mask guards | killed |
| m7 | whole union = last pass mask | killed |
| m8 | missing pass mask ignored | killed |
| m9 | deadline `>` -> `>=` | killed |
| m10 | route keys may be a superset | killed |

Attempt 2 (scratch runner, deleted at cleanup; mutated lines are summarised below; scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` only, focused group per mutant, `-x -n 2`; rc 2 with "1 failed" = killed under `-x` xdist; report `mutants.txt`): 69 mutants, 57 killed, 12 survived; 10 survivors got tests and were killed on a fresh scratch copy; 2 are equivalent.

| Group (count) | Target | Survivors -> resolution |
|---|---|---|
| X (17) F1 + siblings | `_chain_support_pixels` (X1-X1f incl. review X1), `_stored_chain_origin` links (X2-X2e incl. review X2), pipeline `"whole"` validators and technical sources (X3-X3f incl. review X3) | X2b, X2c (composite source/final not bound to the last pass) -> tamper cases `composite_source`, `composite_final`; X3d, X3e (`"whole"` label on result/final) -> `test_a_passed_chain_is_labelled_whole_at_every_final_check`; all killed |
| C (7) coordinator | chained branches, visual source, support pixels, `expected_result` compare, `composite_source`, `chained`, canonical bytes | C4 (`expected_result` compare off) -> positive test asserts a different result does not bind; C7 (`sort_keys` dropped) -> canonical-bytes assertion; killed |
| A (14) 303a | `_whole_verified_chain` conditions, `_count_attested` chained gate, must-keep | A11 (`chained` from passes only) -> forgery `finals_without_passes`; killed |
| B2 (6) F2 | `max_mixed`, phase, order, `operations`, spent order budget | B2d (`operations` empty) -> groups record removes/adds; B2e (spent budget not reset) -> spent bound across balance levels; killed |
| D (6) F4 | needed x2, refusal, `>`, evidence, shortest chain, load check | D3 (`>` -> `>=`) -> `test_a_chain_its_deadline_holds_exactly_runs` (frozen whole-second clock, test-only); killed |
| R (19) 303b | name elements and folding, validator, audit, keep list, selection guards, kept sets, mint and assembly calls | R13 (own region in `other_regions`): equivalent, a validated count edit carries exactly one requirement (`audit_plan` l.905) and `item.id != requirement_id` drops it. R14 (own kept set in the cross check): equivalent at both call sites, `bind_selection` (l.513) refuses a set's own kept-instance overlap with the same code before `check_removals_disjoint` runs (operator l.1666 before l.1700; assembly l.1030 before l.1110) |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Batching mode | `correction.edit_batching.mode` | required Literal `batched`/`one_pass`/`sequential`; sequential must match `automatic_add.multi_kind_mode` | `batched` in all 12 correction profiles/examples | override all 3 modes; refusals `parallel`, None, 3 mismatches | configurable |
| Edits per request per editor | `...max_edits_per_request_by_route` | StrictInt 1..64; keys exactly the verified routes; route ID pattern; 1..64 entries | 5 per verified route | override 1/2/3/4; refusals 0, -1, True, 5.0, "5", None, 65, missing, unknown, invalid ID, empty, 65 entries | configurable (64 protocol-bound) |
| Pass count (attempt 2, F4) | none: `max_passes` removed (R-248, decision 278: no product cap); `max_passes` key now refused as extra | runtime: `2 x passes x pass_timeout > remaining deadline` refuses `edit_batch_deadline_exceeded` before any editor call; evidence `edit-batch-deadline-v1` FINAL_REPORT (needed, available seconds, passes, partition digest) | key absent in all 12 profiles; timings unchanged | 40-pass partition without cap; 3-pass chain with a 5.5 s deadline refused with evidence; stray `max_passes` refused | deadline-derived (configurable via timeouts) |
| Pass timeout | `...pass_timeout_seconds` | finite StrictFloat (0, 7200] + budget | 270 / 145 / 195 s | override 180; refusals 0, -1, 7200.5, inf, nan, "270", 270.001 | configurable |
| Chain deadline | `correction.service.candidate_timeout_seconds` (existing) | load: `support + 2 x 2 x pass + cleanup <= candidate` (shortest batched chain); runtime: the real remaining deadline per chain | dev exact bound 1400 | exact-bound accept, refusals; runtime `edit_batch_deadline_exceeded`, rounds `multipass_deadline_budget_unavailable` (F5: no round window reserved, documented in the settings docstring) | configurable (`SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2` protocol-bound: the fewest passes a batched chain has) |
| Counted removals per plan (303b) | none (plan content) | pairwise distinct targets (`count_removal_names`); kept-instance cross check at mint and assembly | n/a | pair READY, same-target refusals x4, cross overlap both ways, mint G29 | `COUNT_REMOVAL_SAME_ENTITY` protocol-bound (reason code) |
| Batched count pass (303a) | existing `automatic_count_pass` | whole-verified chain only (`_whole_verified_chain`) + must-keep | existing | 2 positive, 18 forgeries (`test_edit_batching_counts.py`) | none new |
| Editor route / reference cap | existing `route_chain`, editor capability `max_reference_images` | existing | existing | `edit_batch_route_unconfigured`, reference-limit refusals | configurable / capability (existing) |
| Reference trimming | existing `references.multipass.object_overflow_policy` | existing | existing | per-group trimming tests | configurable (existing) |
| Rounds | existing `execution.max_edit_rounds` | existing | existing | round narrowing tests | configurable (existing) |
| Model, provider, endpoint, device, dtype, VRAM, workers, cache/temp/output paths, lifecycle | unchanged | n/a | n/a | n/a | None: passes reuse the existing editor client within one candidate attempt |

Retained literals in the changed path: `MAX_EDITS_PER_EDITOR_REQUEST = 64` protocol-bound; `PARTITION_SEARCH_NODE_LIMIT = 200_000` protocol-bound (search bound, named refusal `edit_batch_partition_search_exhausted`); `PARTITION_DIGEST_VERSION` protocol-bound; `_OPERATION_RANK`/`_OTHER_RANK` protocol-bound (part of the digested partition rule; PM decision 3); `batch-<k>` object IDs, reason codes and `edit_batch_partition_sha256` protocol-bound; 7200 s bound protocol-bound (as multipass); test values test-only. No defect.
Attempt 2 literals: `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2` protocol-bound (the fewest passes of a batched chain; load check); the deadline factor 2 (pass window plus whole-check window per pass) protocol-bound (the runner's window structure); `max_mixed=1` protocol-bound (the F2 order rule, inside the digested partition rule); `PARTITION_DIGEST_VERSION = "edit-batch-partition-v2"`, `EDIT_BATCH_DEADLINE_SCHEMA = "edit-batch-deadline-v1"`, `EDIT_BATCH_DEADLINE_EXCEEDED`, `COUNT_REMOVAL_SAME_ENTITY`, `count_removal_kept_instance_overlap` and `automatic_count_removal_kept_instance_overlap` protocol-bound (wire/schema names and reason codes); the frozen clock, `FOREIGN` digest and fixture counts test-only. No defect; `max_passes` removed (was configurable).

## Stale evidence families (never relabelled)

- Every correction profile configuration digest (12 profiles; `test_auto_reference_off_golden` re-pinned, old digests in comments): run evidence bound to those profiles, including R3-E2E 8 GB runs, is stale for the new configuration.
- Source-hash families through the 4 hash-scope roots (closures include `config.py`, `correction_pipeline.py`, `reference_pass_execution.py`, `reference_multipass.py`, `support_assembly.py`, `audit_plan.py`, `observation_audit.py`, `candidate_coordinator.py`, new `edit_batching.py`): FLUX.2 private evaluation (`flux2_private_http`), Gemini reference smoke, served Images Edit evidence (`images_edit_served_evidence`), Qwen-Image-2.1 qualification; plus the decision-257 R3 requalification that hashes `config.py`.
- Not staled by schema: legacy multipass results and summaries (`chained_support` omitted when None; no digest key in legacy pass reports; test asserts).
- Attempt 2 delta: 9 profile configuration digests re-pinned again (`max_passes` removed; old digests in comments); `edit_batch_partition_sha256` values change with digest v2 (attempt-1 chain evidence is stale); the stored candidate report and its integrity check share one canonical encoding (`_summary_bytes`); under attempt 1 no `reference_pass` result ever bound automatically (session 14 defect, fail-closed), so no attempt-1 automatic acceptance of such a result exists to relabel; request digests of plans with several counted removals are new (single-removal plan bytes unchanged); the same source-hash families as above through `candidate_coordinator.py`, `count_removal.py`, `audit_plan.py`, `observation_audit.py`, `support_assembly.py`, `correction_review_operator.py`, `edit_batching.py`, `reference_pass_execution.py`, `config.py`.

## Documents to update at acceptance

`docs/editors.md` (batching behaviour, reason codes), `contracts/DATA_MODEL.md` (`chained_support`, pass-report digest key), the correction configuration reference, `docs/note/N067`, `N068`, `N075`, `N084` (rounds within batched passes), a docs/note entry with index, `implementation-notes.md` (PM decisions 1-10), `tasks/REQUIREMENTS.md` R-252 status (PM-owned). Attempt 2 adds: `docs/note/R3-auto-add.md` (edit-batch reason codes; `max_passes` gone, `edit_batch_deadline_exceeded`), `docs/note/N087-count-surplus-deficit-support.md` l.67 (stale after 303b: "At most one counted removal per plan: two go to review at the audit" -> several, refused by name on one target, cross kept-instance check), `contracts/AUDIT_PLAN.md` (count-selection rules: several COUNT regions, `count_removal_same_entity`), `docs/note/README.md` N087 entry, the correction configuration reference (`max_passes` removed; rounds reserve no window, F5), docs for 303a (a whole-verified batched chain may pass a count edit; legacy and partial chains stay G17). Sibling for the PM (R-248, decision 278): the legacy `references.multipass.max_passes` is still a pass cap.

## not_run

- Live GPU, editor, VLM and Gemini runs: out of scope (CPU only, no paid calls); every chain claim here rests on labelled doubles.
- Full suite and Windows/Ubuntu CI: worktrees never run the full suite; the PM's push CI is canonical.
- Hypothesis `explore` profile: not run (reviewer hunt).
- Full T1 count-verification inside a batched `execute()` chain: not run (fixture too heavy); covered at round-scope, partition and support-assembly level, with the real mixed count plan.
- mypy on the test tree: outside the configured scope.
- Attempt 2: Hypothesis `explore` profile not run (F6 makes it raise counts; reviewer hunt); the mint's consistent two-removal success path is not run end to end (the mint test swaps the stored bundle; the consistent pair is covered at assembly and unit level); a real T1 count inside a batched `execute()` chain is still covered by doubles only (303a forgeries rewrite the whole report); the full suite and CI (PM).

## Handoff

Attempt 2 (supersedes the attempt-1 handoff, verbatim in Git at `c3249f66`):
- **Current status:** attempt 2 complete in the worktree (F1, F2, F4, F5, F6, Gemini 1, decision 303a/303b); tests, mutants and lint above; not committed (PM commits); awaiting delta re-review (decision 112).
- **What was already done:** F1 tests and sweep (69 mutants; two real defects found and fixed: the canonical-bytes summary compare and the stored chain's origin binding); F2 order tie-break (`max_mixed=1`, digest v2, oracle property); F4 `max_passes` removed, runtime `edit_batch_deadline_exceeded` with `edit-batch-deadline-v1` evidence, load check on the shortest chain; F5 documented (no round window reserved); F6 `examples()` scales with the profile; 303a `_whole_verified_chain` + must-keep in `_count_attested`; 303b several counted removals, same-target refusal, cross kept-instance check at mint and assembly; minimal doc contradiction fixes (N087 l.67, R3-auto-add).
- **PM decisions pending user review (conservative, reversible):** 303b two removals of one target are refused by name (`count_removal_same_entity`), not coupled; near-synonyms rely on the cross kept-instance check. 303a: legacy chains (`chained_support` None) stay G17; must-keep requires every stored requirement SATISFIED and every preservation check PASSED in the whole report. F5: no round reservation (it would cut dev to one pass). F4: the runtime check uses the real remaining deadline, not a static capacity.
- **What the next agent must do:** re-review the delta (high risk: evidence binding, count authorization); update the acceptance documents listed above once; flag the legacy `references.multipass.max_passes` pass cap (R-248 sibling); requalify the stale families on GPU.
- **What must not be repeated:** the runs, lint, mypy and the 69 + 10 mutants above on unchanged bytes; the base-failure triage (3 failures pre-exist on `115ffb0e`).

## Attempt 2 (fix round, decision 112; reviews `R3_EDIT_BATCHING_REVIEW_CLAUDE.md` RETURN, `..._GEMINI.md` ACCEPT; base HEAD `c126f080`)

Unchanged by brief (pending user review): PM decision 4 (chained count result ends G17), PM decision 9 (one counted removal per plan). Superseded by decision 303 (session 15 note).

Plan (session 13 note):
- F1: tracked coordinator tests on a real `execute()` composite chain persisted through a store double: positive (bound, automatic evidence, durable integrity, `verify_stored_composite`), negatives killing X1 (pass composite outside mismatch), X2 (stored pass source not the previous final), X3 (`"whole"` technical source not S0). Sibling sweep: mutate every chained acceptance/binding branch added in attempt 1 (pipeline validators l.468-481, 550-558, 564-576, 608-615; coordinator 2088-2095, 2112, 2195-2210, 2477-2485, `_chain_support_pixels`, `_stored_chain_origin`, `verify_stored_composite` 2641-2645, `_result_summary` 2850) and add a test per survivor.
- F2: keep the balance optimum; tie-break inside each balanced level: first search with at most one pass mixing a removal and an addition (own node budget; exhausted means not found), else the unconstrained search; order passes no-addition, then mixed, then addition-only; digest version v2; Hypothesis oracle property.
- F4: remove `max_passes`; the pass capacity is derived as floor((candidate - support - cleanup) / (2 x pass_timeout)), at least 1 at load; the partition runs without a count cap; more passes than the capacity refuse `edit_batch_deadline_exceeded` with needed and available seconds in the evidence. Profiles keep their timings; golden re-pinned.
- F5: document the truth (round inside a pass on dev usually stops `multipass_deadline_budget_unavailable`); no round reservation (it would cut dev to one pass).
- F6: example counts scale with the loaded profile (`ci` keeps today's counts).

Progress (session 14 note):
- F1 tests: new `tests/unit/test_edit_batching_evidence.py`. It covers a real 3-pass `BoxEditor` composite chain through the real `CandidateCoordinator` and SQLite store: one positive test plus inexact-pass, whole-label, original-missing, stored-link-tamper and whole-source cases.
- **Defect found by the F1 positive test (attempt-1 path, fail-closed):** a valid chain never reached automatic acceptance (`composite_evidence_unbound`).
  - Cause: `_has_durable_composite_integrity` compared the parsed stored summary with the in-memory `_result_summary`, whose `asdict(reference_pass)` holds tuples, so every result carrying `reference_pass` compared unequal.
  - Fix: the check now compares the canonical bytes; new `_summary_bytes` is shared with `_persist_candidate`.
- **Binding sibling found:** `verify_stored_composite` did not require a chain's origin to be the job's one stored SOURCE_IMAGE (a consistently forged chain from a foreign origin re-verified). Fixed; tested as `foreign_origin`.
- Next: rerun the evidence tests, then the X1/X2/X3 and sibling mutant sweep on scratch, then F4, F2, F6, F5.

Progress (session 15 note):
- The coordinator regression run after the `_summary_bytes` fix passed: every `tests/unit` file naming `CandidateCoordinator|_result_summary|verify_stored_composite`, plus `test_edit_batching_execution`, `-m "not serial_lifecycle"`, gave 2106 passed and 14 skipped (missing Qwen processor) in 742 s.
- **PM addendum (decision 303, user answer 2026-10-13 "1. b nha 2. b nha") replaces "Unchanged by brief" above; build both in this attempt:**
  - 303a: a whole-verified batched chain may pass a count edit automatically, through the F4 attestation path (`_count_attested`, `_requires_final_count`). It needs the whole check's typed, entity-bound count to equal the requirement, every must-keep item held, and every pass passed. A `pass` result, a partial chain or an untyped count stays G17. No T2 M - k.
  - 303b: several counted removals per plan. Each has its own selection, approved k-set union mask, and count/keep verification. Each must-keep includes the other removals' kept instances. Drop the audit's "two go to REVIEW" rule, and batch them like other edits. Two removals on the same entity: couple them or refuse by name; choose and record.
  - The tests listed in the addendum are required, with mutants on the new gates.
- F4 decision (session 15): the runtime check uses the real remaining deadline, not a static capacity, because the coordinator's work deadline is `min(candidate, job remaining) - cleanup` and support time is already spent. `edit_batch_deadline_exceeded` fires before any editor call when `2 x passes x pass_timeout` exceeds the remaining seconds. Its evidence is an `edit-batch-deadline-v1` FINAL_REPORT document holding the needed and available seconds. The config validator requires the shortest batched chain (2 passes) to fit, and every profile already does.

Map for 303 (session 15, ctx-nudge):
- 303a hook: `_count_attested` (candidate_coordinator ~l.1428) returns False on any `result.multipass`.
  - Plan: allow only when all of these hold: `chained_support == "whole"`, `multipass_whole_verified`, top-level `visual_report` equals the last `multipass_final_verifications` item's report, that report's source is S0 and its candidate is the retained final, every final verification is `"whole"` and passed, and every pass passed or was re-edited (as in the pipeline validator).
  - Legacy chains (`chained_support None`) stay G17. This is the conservative choice, recorded.
  - The `_chain` top-level result is the last identity-checked `whole` result (reference_pass_execution l.497-524).
- 303b one-removal points:
  - `observation_audit.py` ~l.729 (`len(counted) > 1` leads to REVIEW);
  - `audit_plan._validate_count_regions` l.861 (`len(count_regions) != 1`).
- 303b already per region:
  - the mint `register_automatic_plan` loop (correction_review_operator l.1651-1676 calls `_count_selection_approval` per COUNT region);
  - `support_assembly._count_selection_problem` and l.1028-1037;
  - `count_removal.removal_task` (its keep list already includes the other COUNT items and the other entities).
- 303b plan:
  - Allow N counted regions with pairwise distinct targets. Two on the same entity (shared target entity id, or equal NFKC-casefolded SAM text) refuse by name at plan validation, and the audit sends them to REVIEW with a named question.
  - Add a cross-removal kept-instance check: one removal's union must not touch another removal's kept (unselected) instance mask. Run it at the mint and again at support assembly.
- Next: 303a, then 303b, then F4 code (design above), F2, F6, mutants, checks.

Progress (session 16 note, ctx-nudge):
- Done F2+F4 code:
  - `edit_batching.partition_passes` has no `max_passes`. The order tie-break `_search(max_mixed=1)` has its own node budget (once spent, balance alone decides). `_pass_order`/`_numbered` order passes by phase: no addition, then the mixed pass, then additions only. Digest v2. `EditGroup.operations`.
  - `reference_pass_execution`: `edit_batch_deadline_exceeded` plus an `edit-batch-deadline-v1` FINAL_REPORT, before any editor call.
  - `config`: `max_passes` removed; the validator requires `SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2` to fit.
  - The 12 profiles no longer have `max_passes`; comments in dev, services/correction and h200 updated.
- Tests: `test_edit_batching.py` is updated and green (29). It covers: no cap (40 passes), the F2 order tests (`MIXED` groups from a probe), the spent order bound, the oracle property with operation kinds plus `examples()` (F6).
- In progress: `test_edit_batching_execution.py`. `max_passes` is gone; still to replace the pass-limit param case (l.336-340) with a deadline test (`execute(deadline_seconds=5.5)`, 3 passes x 2 x 1 s = 6 s), and to import `examples` from `test_edit_batching`. Then `test_edit_batching_config.py`, the golden, then 303a, 303b.

Progress (session 17 note, ctx-nudge):
- Done: the execution, config and golden tests. The golden has 9 profile digests re-pinned, each with a provenance comment. The focused suites are green: `test_edit_batching*.py` plus the golden, 135 passed.
- Sibling recorded, out of scope: the legacy `references.multipass.max_passes` (config.py ~l.5903, 12 profiles) is still a pass cap. Flag it to the PM under R-248 / decision 278.
- F5 decision: document the truth. There is no round reservation, because reserving would cut dev to one pass. A round can still stop at `multipass_deadline_budget_unavailable`.
- 303a code is in `candidate_coordinator`:
  - new module-level `_whole_verified_chain`;
  - `_count_attested` calls it when the result is chained;
  - for a chain, every stored requirement must be SATISFIED in the whole report, and every preservation check PASSED (the must-keep check).
  - `_re_edited` is imported from correction_pipeline.
- Next:
  - 303a tests in the new file `tests/unit/test_edit_batching_counts.py`. Base: the real `chain(monkeypatch)`. Stored stand-in plan: q2 entity "apples", q1 count "2 apples" bound to q2, q3 keep item, one ADD naming q1. The count reading and the V04 provenance go on the top-level report and every final report. Route and settings: `composite_route` + `replace(settings("sdxl", review_mode=AUTOMATIC), automatic_count_pass="count_verified")`. Forgeries: wrong count, untyped, keep violated or unchecked, preservation failed, failed pass, pass-level result, legacy chain, partial chain, short finals, failed final entry, top report not the final's, report source not S0, count only on pass reports. Positive cases: the plain chain, and a re-edited pass (`execute(... edit_rounds=2, BoxEditor(skip_first={"ed2"}))`).
  - Then 303b, then mutants and checks.

Progress (session 18 note, ctx-nudge):
- 303a tests done: `tests/unit/test_edit_batching_counts.py`, 20 passed (2 positive, 18 forgeries). Legacy chains (`chained_support` None) stay G17.
- 303b code done, tests pending:
  - `audit_plan`: `COUNT_REMOVAL_SAME_ENTITY`, `count_removal_names`, and `_validate_count_regions` loops over N count regions with a pairwise same-target refusal.
  - `observation_audit`: the two-removals REVIEW is replaced by a named same-target REVIEW question.
  - `count_removal`: the keep list includes every other counted removal's item; new `check_removals_disjoint`.
  - The `check_removals_disjoint` call is wired into the mint (`correction_review_operator`, after the region loop) and into support assembly (after the region loop).
- Choice (PM decision pending user review): same-target removals are refused by name, not coupled. Near-synonym targets ("cup"/"cups") are not caught by name. They rely on the cross kept-instance check, which refuses any inconsistent pair.
- Next:
  - 303b tests: audit_plan N regions and the same-target refusal; observation_audit; keep list; `check_removals_disjoint`; support assembly with two removals READY and a cross overlap refused; the two-removal batched pass; one failed removal re-edited.
  - Then mutants, checks and the write-up.

Progress (session 19 note, ctx-nudge):
- 303b tests done and green:
  - `test_count_removal.py`: `pair_ledger`, `pair_plan`, the keep lists (including a GLOBAL removal), the same-target REVIEW cases (text, shared entity), only the conflicting ones named, `check_removals_disjoint` cases and a property. 125 passed together with `test_audit_plan_count.py`.
  - `test_audit_plan_count.py`: "twice" updated, the pair validates, four same-target refusals (text, dependency, requirement, entity) and a names property.
  - New `test_count_removal_pairs.py` (8 passed): assembly READY with both unions; cross overlap NEEDS_REVIEW both ways; a consistent shared instance READY; the mint refusal G29 `automatic_count_removal_kept_instance_overlap` (two-removal bundle swap, `UniqueSam`); one pass; only the failed removal re-edited.
- Next: the mutant sweep (F1 X1-X3 and siblings, F2, F4, 303a, 303b), the lint and type checks, the Attempt 2 write-up, cleanup.

Progress (session 20 note, ctx-nudge):
- Lint: first run found RUF001 (fullwidth literals, now `\uff..` escapes as in the repo), B905 (`zip(strict=True)`), 3 E501 and 8 unformatted files (`ruff format` applied). Rerun: ruff "All checks passed!", format "18 files already formatted", flake8 exit 0; mypy win32 and linux "Success: no issues found in 276 source files". Focused suites after formatting: 341 passed.
- F5 truth now in the `CorrectionEditBatchingSettings` docstring (no round window reserved; dev rounds run only when support plus the first pass take at most 30 s: 1380 - s - t1 >= 5 x 270).
- Sweep runner `.tmp/r3-edit-batching/mutants.py` (64 mutants, results in `mutants.txt`; rc 2 with "N failed" = killed under `-x`). So far survivors: X2b, X2c (`_stored_chain_origin` final links) -> new tamper cases `composite_source`, `composite_final`; X3d, X3e (validator `"whole"` labels; tests used `model_copy`) -> new `test_a_passed_chain_is_labelled_whole_at_every_final_check`; C4 (`expected_result` summary compare in `_has_durable_composite_integrity`) -> test pending. Rerun survivors on a fresh scratch after the sweep ends.

Progress (session 21 note, ctx-nudge):
- Sweep done; Mutants section above holds the attempt-2 table: 69 mutants, 57 killed, 12 survived; 10 got tests and are killed on a fresh scratch copy (`A11` via forgery `finals_without_passes`, `B2d`/`B2e` in `test_edit_batching.py`, `D3` via the exact-deadline test); R13 and R14 are equivalent (reasons in the table). The four changed test files pass on final bytes (101); lint for them is clean.
- Pre-mortem rows 6.3 and 7.3 updated for 303a and F4.
- Next: the literal classification, the stale-evidence delta, not_run and the Handoff for attempt 2; then delete scratch (`mut/`, `pt/`, `pt2/`, probe and repin scripts, `mutants.py`), keeping `mutants.txt`.
