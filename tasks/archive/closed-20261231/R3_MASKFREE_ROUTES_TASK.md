> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MASKFREE-ROUTES: global-edit routes for editor-placed ADD on FLUX.2 and Qwen-Image-2.1

## Task brief

- **Task name:** R3-MASKFREE-ROUTES
- **Responsible role:** `sonnet-maskfree-routes`, implementer (`sonnet-implementer-high`)
- **Task difficulty and assigned model:** high risk (route capability truthfulness); Claude Code, Claude Sonnet 5.5 (`claude-sonnet-5-5`); Opus + Gemini review.
- **Reasoning effort and reason:** high (set by the brief).
- **Preloaded skills:** none loaded.
- **Objective:** per-editor default ADD placement `editor_placed` for FLUX.2 and Qwen-Image-2.1 through mask-free whole-image instruction routes (decisions 298c, 299c); pass policy stays `unverified` (291a); an unqualified route refuses by name; SDXL and Gemini keep `boxes`.
- **Requirements:** R-193, R-194, R-195, R-235, R-050, R-248 (as in R3_ADD_EDITOR_PLACED_TASK.md).
- **Decisions:** 289a, 291a, 297a, 298c, 299c, 280, 283a, 130.
- **Base:** `65e41963` (worktree `.tmp/worktrees/r3-maskfree-routes`, branch `r3-maskfree-routes-20261013`).
- **User words (kept verbatim):** "Ok bạn chạy giùm tui nhưng với flux.2 và qwen image 2.1 tui thích global edit nha"; "Đúng rùi nha default cho 2 thằng này là vậy nha". Reading: ADD sends the whole image plus the instruction (no mask); the permission stays ADD-only (the editor-placed plan region, never GLOBAL); the VLM exterior check verifies the rest is unchanged.
- **Constraints:** worktree only; no `.git` writes; CPU only; no GPU, no paid call; focused tests, `-n` at most 2; docs once; parallel tasks R3-COUNT-REMOVE and R3-TOKEN-CONFIG: keep config edits localized.

## Progress log (session 1)

Read: CLAUDE.md, EDITOR_VLM_RULES, R3_ADD_EDITOR_PLACED_TASK (+ reviews), config.py `AutomaticAddSettings` (5218-5340), `_validate_editor_placed` (7467), automatic-review production check (7965), managed binding validator (3751-3840), `flux2_operations.py`, `editor_service.py` global path (1535-1610, 1885-1935), `images_edit_qualification.py`, `images_edit_capacity_one_qualification.py`, `correction_production.py` route wiring, `dev.yaml`, `linux-h200.yaml`.

Findings (source-verified, raw reads):

1. Placement mode is a deployment-wide flag (`AutomaticAddSettings.placement_mode`, property `editor_placed_mode`), read at five sites: `correction_review_operator._editor_placed_deployment`, `requirement_runtime._editor_placed_enabled`, `editor_placed_exterior.editor_placed_verification`, `reviewed_authorizations` (`_resolve_editor_placement`), config `validate_placement_planning`. A placement job runs only the first ordered route (`primary_only`), so the per-editor default can be resolved from `candidate_policy.ordered_service_ids[0]`.
2. H200 profile already defines `qwen-image-2.1-images-edit` and `flux2-klein-4b-images-edit` with `mask_encoding: none`, both `production_eligible: false`, `evaluation_only: true`, `production_qualification: none`, evidence sha placeholder `000...`. Automatic review refuses a non-production route in `ordered_service_ids` (`config.py:7964`), so they stay out of the ordered list until qualified (decision 283a note in the profile).
3. Dev FLUX route `flux2-klein-images-edit` is `openai_alpha` (native mask) on a managed listener (`127.0.0.1:8101`). The listener already serves a mask-less `/v1/images/edits` request through its global projection (`global_capabilities`, `mask_transport NONE`, CAPACITY_ONE) when `flux_global_edit.mode` is `qualified` (evidence schema `flux2-global-edit-v1`); `disabled` returns 503 `global_edit_disabled` (`editor_service.py:1895-1906`). Dev has `flux_global_edit.mode: disabled`.
4. Blockers for a dev mask-free FLUX route as a client binding: `validate_managed_images_edit_bindings` (`config.py:3804`) requires `images.mask_encoding == served.mask_encoding` and the capacity-one equality check (`3813`); the served-evidence driver `images_edit_qualification.require_fresh_service` requires the served `mask_encoding` to equal the binding, and `images_edit_capacity_one_qualification` is Qwen-only. So no existing driver produces route evidence for a mask-free binding on the FLUX native-mask listener.
5. Prompt compilers already handle `MaskTransport.NONE` (`flux_correction_prompt.flux_correction_template`).

## Configuration impact (completed before the first runtime edit)

| Value | Where it lives | Default | Override test |
|---|---|---|---|
| Per-editor ADD placement default | new `correction.review.automatic_add.placement_mode_by_route` (route id -> `boxes` or `editor_placed`); optional, omitted from dumps when empty | empty map: the profile `placement_mode` decides (frozen behaviour) | schema + resolution tests with a non-default map |
| Profile fallback mode | existing `placement_mode` (unchanged) | `boxes` | existing tests |
| `editor_placed` block (pass policy, exterior deadline) | existing block, now required exactly when the profile mode or any map entry is `editor_placed` | pass policy `unverified` (291a) | existing + new |
| Mask-free routes (FLUX.2 dev, Qwen-Image-2.1 H200) | new/edited route blocks in `dev.yaml` and `linux-h200.yaml`, `mask_encoding: none` | inert (`evaluation_only`, `production_eligible: false`) until qualified | config load tests |
| Qualification evidence per route | hash-bound evidence family per route (steps written, `not_run`) | none | n/a (GPU, `not_run`) |

Resolution is by the first ordered route (placement jobs run `primary_only`); one property decides it for all five consumers.

## Progress log (session 2): implemented

- `config.py`: `AutomaticAddSettings.placement_mode_by_route` (optional, omitted from dumps when empty, route-ID pattern, <= 64 entries), `declares_editor_placed`, `editor_placed_for(route)`; `CorrectionSettings.editor_placed_mode` (first ordered route's entry, else `placement_mode`) is the one resolver. The four consumers (`correction_review_operator`, `requirement_runtime`, `editor_placed_exterior`, `reviewed_authorizations`) call it. `RuntimeSettings.validate_placement_planning` refuses an unknown mapped route and checks the block deadline whenever the block exists; `_validate_editor_placed` owns the replan/sequential refusals for a resolved mode.
- `linux-h200.yaml`: maps `flux2-klein-4b-images-edit` and `qwen-image-2.1-images-edit` to `editor_placed` (both mask `none`, unqualified, unordered), block `unverified`, 120 s. `dev.yaml`: maps its three Qwen-Image-2.1 routes (mask `none`, unordered); FLUX.2 stays unmapped (see decision 1). `correction.example.yaml` and `configs/README.md`, `docs/note/R3-auto-add.md` updated.
- Tests: new `tests/unit/test_placement_mode_by_route.py` (18); edited `test_editor_placed_plan.py`, `test_automatic_add_config.py` for the new dev shape.
- Checks: ruff, ruff format, flake8, mypy clean on the changed files.

## Open design decisions (PM decision pending user review)

1. **No mask-free dev FLUX.2 route (blocked, evidence).** The managed 8 GB listener serves a mask-less `/v1/images/edits` only through the `flux_global_edit` projection, hard-coded `ConcurrencyMode.CAPACITY_ONE` (`flux2_operations.py:71`). The managed binding validator requires the binding's `mask_encoding` to equal the listener's and a capacity-one listener to back a capacity-one binding (`config.py` `validate_managed_images_edit_bindings`); `validate_correction_composition` never orders a capacity-one route (decision 56). So a dev FLUX.2 global route could be defined only by relaxing two binding rules, and could never be ordered; no driver qualifies it either (`images_edit_capacity_one_qualification` is Qwen-only, the micro-batch driver needs a batched round). I did not add an inert, never-orderable route. Dev therefore keeps the native-mask route on `boxes`; the FLUX.2 default is live on H200 (vLLM-Omni route, mask `none`). Question for the user: accept this, or authorize a decision-56 exception plus a FLUX-global qualification driver.
2. **Entries are keyed by the mask-free route, not by the native-mask FLUX.2 route.** Mapping `flux2-klein-images-edit` to `editor_placed` would end every dev ADD at G34 `editor_placed_route_mask_bound` (the route sends a mask). Conservative and reversible: keep dev ADD working; the default flips when a qualified mask-free route is ordered first.
3. **Unqualified routes cannot be ordered.** Automatic review refuses a non-production ordered route at load (`config.py` "automatic review cannot use non-production editor routes"), so the H200 FLUX.2 and Qwen entries are inert until their live qualification and a decision-283a chain change; at run time G34 still refuses by name.
4. **Pass policy stays `unverified`** (291a); the block's `timeout_seconds` 120.0 is an exterior-reading deadline choice (configurable).

## Research evidence

| Question | Source | Kind | Finding |
|---|---|---|---|
| Does a placement job use more than the first ordered route? | `CorrectionCandidatePolicySettings` docstring; `placement_fallback: primary_only`; `replan` refused for editor-placed | code inspection | No: only the first ordered route runs, so it alone decides the mode. |
| What makes a route mask-free? | `deterministic_composite.route_ineligibility`, `correction_production._load_route_capabilities` (`mask_free` from `mask_transport is NONE`), `openai_images_capabilities_from_config` | code inspection | The qualified, hash-bound capability, never the config key; `CandidateRoute.mask_free` defaults to False. |
| Do the H200 routes already send no mask? | `configs/linux-h200.yaml` `editor.openai_images_routes` | code inspection | Yes: both `mask_encoding: none`, `production_qualification: none`, evidence digest placeholder. |
| Can the 8 GB FLUX.2 listener back an orderable mask-free route? | `flux2_operations.global_edit_capability` (CAPACITY_ONE), `config.validate_managed_images_edit_bindings`, `validate_correction_composition` (decision 56) | code inspection | No (see decision 1 above). |
| Does an unqualified ordered route load? | `config.py` "automatic review cannot use non-production editor routes" | code inspection | Refused at load in automatic mode; G34 refuses at run time. |
| Is any live behaviour claimed? | none | n/a | No: GPU qualification is `not_run`. |

## Configuration audit

| Value | Class / owner | Validated config | Example / profile | Non-default override test | Result |
|---|---|---|---|---|---|
| Per-route ADD placement mode | configurable: `automatic_add.placement_mode_by_route` | pattern, <= 64, known route, literal values | `dev.yaml`, `linux-h200.yaml`, `correction.example.yaml` | `test_a_route_entry_overrides_the_profile_mode_in_both_directions`, `test_a_non_default_entry_reaches_the_verification` | pass |
| Profile placement mode | configurable, unchanged | existing | all profiles | existing + new | pass |
| Exterior-reading deadline | configurable: `editor_placed.timeout_seconds` (120.0 in dev/H200) | gt 0, <= 7200, <= candidate timeout (checked while inert) | dev, H200 | `test_the_block_deadline_is_checked_while_the_entry_is_inert`, existing block tests | pass |
| Pass policy | configurable, default `unverified` (291a) | literal | dev, H200 (explicit `unverified`) | `test_a_non_default_entry_reaches_the_verification[visual]` | pass |
| Route mask transport / qualification | artifact-bound: hash-bound capability evidence | existing evidence validators | H200 routes `none`, unqualified | `test_the_h200_mask_free_routes_send_no_mask_and_stay_unqualified`, `test_editor_placed_routes.py` | pass |
| Route-ID pattern `[a-z0-9][a-z0-9._-]{0,127}` | protocol-bound (same as `candidate_policy`) | field validator | n/a | `test_an_invalid_entry_is_refused_not_ignored` | pass |
| Map size cap 64 | safety-bound (mirrors the candidate list cap) | field validator | n/a | `test_the_map_is_bounded` | pass |
| Mask-free dev FLUX.2 route | blocked, see decision 1 | n/a | n/a | n/a | not delivered |
| Retained literals in the changed path | none other than the above and the test-only `TIMEOUT = 45.0` | | | | classified |

## GPU qualification steps (all `not_run`: no GPU, no paid call, no live endpoint in this task)

Per route, an own evidence family under its own `runs/<date>/<route>/` directory; never reuse another route's evidence and never relabel a staled family.
1. **H200 FLUX.2 (`flux2-klein-4b-images-edit`) and Qwen-Image-2.1 (`qwen-image-2.1-images-edit`), `not_run`:** start the external vLLM-Omni / SGLang service per its example config; run `python -m image_correction.images_edit_qualification --config configs/linux-h200.yaml --route-id <route> --source ... --source-sha256 ... --output-dir runs/<date>/<route> --prompt ... --seed ... --concurrent-rounds ... --poll-milliseconds ...` (micro-batched served round, `max_concurrent_requests: 2`); confirm the written evidence reports `mask_encoding none` and production qualification.
2. Replace the placeholder `capability_evidence_path` / `capability_evidence_sha256`, set `production_qualification: live_endpoint`, `production_eligible: true`, `evaluation_only: false` for that route only.
3. Put the route first in `candidate_policy.ordered_service_ids` (decision 283a chain; the job budget must cover every ordered candidate stage). Load the profile; the entry then resolves the mode to `editor_placed`.
4. Run the R3-E2E ADD cases with `pass_policy: unverified` (jobs end `completed_unverified`); run again with `visual` only if the user selects it.
5. 8 GB dev FLUX.2: blocked until decision 1 is answered (decision-56 exception plus a FLUX-global qualification driver); then qualify with that driver and order the route first.

## Decision 5 (PM decision pending user review): chain-wide composite rule versus decision 283a

The load-time rule "editor_placed ... cannot use a deterministic_composite route" scans the whole ordered plus fallback chain. Once a mapped route leads (decision 283a order FLUX.2, Qwen-Image-2.1, SDXL on H200), SDXL behind it is refused by name. Chosen (conservative, reversible): keep the rule, because editor-placed jobs hold no AUTOMATIC_PLACEMENT artifact and the mint treats them as traversing the whole chain. Alternative for the PM: relax the rule for non-primary routes (run-time `route_ineligibility` and G34 already skip mask-bound routes), or keep SDXL out of an editor-placed chain. Evidence: `test_fix282_bounds::test_the_h200_283a_chain_is_refused_while_its_routes_are_unqualified` asserts both refusals. An operator who orders dev Qwen first must also clear the map or drop the composite routes (`test_config::test_dev_route_order_is_flux_only_and_a_qwen_first_override_loads`).

## Evidence, mutants and checks

- **Staled hash-scoped families (none relabelled, none rerun):** all five top scopes list `config.py`, `correction_review_operator.py`, `editor_placed_exterior.py`, `requirement_runtime.py`, `reviewed_authorizations.py`: `gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`. The base and service scopes (`qwen-base/-service`, `flux-base/-service`, `sdxl-base/-service`) contain none of them and stay valid. Re-qualify under a new run directory when a GPU slot exists.
- **Golden pins re-pinned (decision 299c, attributed in the test comments):** `configs/dev.yaml` d4ab34dc... -> 854b043c...; `configs/linux-h200.yaml` d1762709... -> 1219810d.... The other seven pins and the three gate pins are unchanged.
- **Targeted mutants on `config.py` (8):** m1 ignore map, m2 drop `enabled`, m3 last route instead of first (survived once: single-route tuples; added a two-route case, now killed), m4 declaration ignores the map, m5 drop replan/sequential refusal, m6 allow unknown routes, m7 drop block deadline, m8 invert block presence. All killed; `config.py` restored byte-identical.
- **Tests (limiter, `-n 2`):** `test_placement_mode_by_route` (19), `test_editor_placed_plan`, `test_automatic_add_config`, `test_editor_placed_routes` (141 passed together); `test_native_only_routes`, `test_fix282_bounds`, `test_config`, golden, `test_placement_mode_by_route` (317 passed); `test_evidence_hash_scopes`, golden, `test_json_depth`, `test_r3_depth_attempt2/3` (301 passed). Wider run before repairs: 5658 passed, 9 failed (all repaired above). No full suite in the worktree (CI is canonical).
- **Static checks (once):** ruff check and format, flake8, mypy on the changed files: clean.
- **`not_run`:** every GPU qualification step, live endpoint and R3-E2E case; Ubuntu/Windows CI; full suite.

## Handoff

- **Current status:** implemented and self-reviewed; uncommitted in the worktree (no commit asked). The dev 8 GB mask-free FLUX.2 route is not delivered (decision 1).
- **What was already done:** per-route `placement_mode_by_route` with one resolver (`CorrectionSettings.editor_placed_mode`) replacing five mode decisions; dev and H200 profile entries; example and docs; 19 new tests; repaired tests; re-pinned golden digests; mutants; evidence inventory.
- **What the next agent must do:** the PM answers decisions 1 and 5; run the GPU qualification steps above per route into a fresh evidence directory; integrate docs once at acceptance (this task already updated `configs/README.md` and `docs/note/R3-auto-add.md`).
- **What must not be repeated:** do not relabel staled families; do not map the native-mask FLUX.2 route (every ADD would end at G34); do not order an unqualified route; do not rerun the passed checks on the same bytes.

## Attempt 2 (PM decision pending user review): the dev FLUX.2 mask-free (global-edit) route

Brief: build the dev route truthfully (decision 299c, 298d); keep attempt-1 work. Scope: (1) binding to the managed FLUX listener's global projection, (2) capacity-one ordering exception for an editor-placed primary only, with bounded client-side admission, (3) FLUX global-edit qualification driver (GPU steps `not_run`), (4) dev/8 GB defaults, (5) SDXL-behind-mapped-route stays refused (pending item), (6) evidence staleness and hash-scope lesson.

### Progress log (attempt 2, session 1: reading only, no edit yet)

Findings from code inspection (no runtime edit made yet):
- **Listener concurrency answer (verified, `editor_service.py` `images_edit_route` + `_EndpointAdmission`):** `/v1/images/edits` takes a non-blocking endpoint admission; the excess concurrent request is answered at once with HTTP 429 `overloaded` (never queued). Mask-less uploads go to the global projection only when `flux_global_edit.mode != disabled` (503 `global_edit_disabled` otherwise) and `check_global_evidence()` passes (503 `global_edit_evidence_invalid`). The projection's capability is `global_edit_capability(...)`: `mask_transport NONE`, `ConcurrencyMode.CAPACITY_ONE`, `max_concurrent_requests 1`, no concurrency evidence; its endpoint config drops `strength`. The listener's own `max_concurrent_requests` (2 in dev) still admits the second HTTP connection; the global request is keyed unique in the scheduler (`key = (key, object())`) so it never batches.
- **Binding validator (`config.py` `validate_managed_images_edit_bindings`, ~3752):** compares the binding to `local.images_edit` (mask_encoding `openai_alpha`) and demands `(images.max_concurrent_requests == 1) == (local.concurrency_mode == "capacity_one")` (dev listener is `micro_batch`). A mask `none`, capacity-one binding on the dev FLUX listener therefore fails twice. Fix: a binding with `mask_encoding none` on a managed FLUX listener that declares `flux_global_edit` (mode != disabled) is checked against the global projection (mask none, capacity one, references <= `flux_global_edit.reference_hard_limit`, extension fields minus `strength`); everything else is unchanged.
- **Ordering ban (`config.py` `validate_correction_composition`, ~7867):** any `images.max_concurrent_requests == 1` route in `route_chain` is refused. Relax only for: the primary of a chain that resolves to editor_placed, no fallback routes (`primary_only`), plus client admission.
- **Client admission:** `openai_images_correction_route._TransportGate` already waits with a deadline and `cancelled` callback, but `_TransportGate.__init__` and `OpenAIImagesCorrectionRouteExecutor.__init__` refuse capacity < 2 (`_MIN_TRANSPORT_CAPACITY`). A timeout raises a plain `TimeoutError`. Plan: allow capacity 1 for a mask-free (editor-placed) executor, make the wait a typed refusal.
- **Evidence model:** `OpenAIImagesEditCapabilityEvidence` already accepts `mask_transport NONE` + `CAPACITY_ONE` (needs `observed_concurrent_requests 1`, `capacity_rejection_observed`). The existing `images_edit_capacity_one_qualification` driver is Qwen-only (config.py:2505 "a capacity-one editor must be a managed single-GPU Qwen-Image-2.1 Images Edit"); there is no producer of `flux2-global-edit-v1` listener evidence in `src` (only the loader `require_global_edit_evidence`).

### Progress log (attempt 2, session 1, checkpoint 2: design decisions, still no runtime edit)

- **Listener answer, corrected:** the endpoint admission (`_EndpointAdmission`) and `EditorManagedService._admission` use the listener's shared `max_concurrent_requests` (2 in dev), not the global projection's capacity one. A second concurrent mask-less (global) edit on the dev FLUX listener is therefore admitted and queued behind the first (server-side serialization within the deadline); 429 `overloaded` only beyond 2 in flight. The global projection claims `CAPACITY_ONE` but nothing in the listener rejects an overlapping global edit.
- **Consequence 1 (client):** the correction side must never send a second global edit; bounded client-side admission (one in flight per route, wait bounded by the job deadline, typed refusal on timeout) is the only enforcement. It is built in `openai_images_correction_route`.
- **Consequence 2 (qualification, PM decision pending user review):** `OpenAIImagesEditCapabilityEvidence` with `CAPACITY_ONE` requires `capacity_rejection_observed`. Truthful evidence needs the listener to answer an overlapping global edit with 429, i.e. a global admission of capacity one in `editor_service.images_edit_route`. That edit would stale the service/http hash scopes of every backend (`editor_service.py` is in the sdxl-, flux- and qwen-service scopes, flux-http, qwen-http, gemini-reference, served), including the qualified SDXL production route's service evidence. Conservative, reversible choice: **do not edit `editor_service.py` in this attempt.** The driver records the observed second-request outcome (`queued` vs `rejected_429`) and fails closed when it is not a 429; the dev route stays inert (zero-digest placeholder evidence) until the PM approves the listener edit and its staleness cost. Options for the PM: (A) add the global admission now and re-qualify the stale scopes in the GPU round; (B) keep inert.
- **Driver design:** new `flux2_global_edit_qualification.py` (outside the hash roots, like the original capacity-one driver) reusing `run_images_edit_qualification` through a `ServedQualificationMode` (`listener_mode="micro_batch"`), `select_served_binding` made global-projection aware, and the capacity-one held-edit pattern; after a passed run it writes the `flux2-global-edit-v1` listener evidence (identity from served capabilities, `configuration_sha256 = json_digest(global_edit_listener_projection(local))`, `implementation_sha256 = image_generation.implementation_digest()`, deployment incl. `served_runtime_identity()`), plus route id and binding digest in its own summary. Composition-side acceptance of a new served-report kind in `images_edit_served_evidence` is a pending item (needs a real report to pin the shape).
- **Ordering predicate:** one function on `RuntimeSettings` used by the composition validator and the executor: a capacity-one route is orderable only if the chain is exactly that one route (no fallback), `placement_fallback == primary_only`, the profile resolves it to `editor_placed`, and the route is a global-projection binding. Everything else keeps the decision-56 refusal.

### Configuration impact (attempt 2; written after the first config.py edit, before any further runtime edit)

| Surface | Change | Configurable by |
| --- | --- | --- |
| `editor.openai_images_routes.<global route>` | new dev route: `mask_encoding none`, `max_concurrent_requests 1`, `max_reference_images 0`, `production_qualification none`, bound to the managed FLUX listener URL | profile YAML (dev, 8 GB examples) |
| `automatic_add.placement_mode_by_route.<global route>` | `editor_placed` | profile YAML |
| Capacity-one ordering exception | derived (no new key): chain is exactly the route, `placement_fallback primary_only`, resolved mode `editor_placed`, binding is the managed listener's global projection | existing keys `candidate_policy.route_chain`, `automatic_add.placement_fallback`, `placement_mode_by_route` |
| Client admission wait | bounded by the job deadline already passed to the executor (no new key) | job deadline |
| Qualification driver | evidence directory, listener URL, seed, deadline from CLI/profile; nothing hardcoded | CLI + profile |
| Ordered route in dev | unchanged (native mask route stays first); ordering the global route is a GPU-round step after qualification | `candidate_policy.route_chain` |

### Progress log (attempt 2, session 2: implemented so far; nothing run except focused config tests)

Done (uncommitted):
- `config.py`: `binds_flux_global_projection`, `capacity_one_route_orderable`, `EditorSettings.managed_listener_for`, global-projection-aware `validate_managed_images_edit_bindings`, `RuntimeSettings.capacity_one_ordering_allowed` (also requires the listener's `flux_global_edit.mode == "qualified"`: a disabled or qualification-only projection is never orderable), composition-ban exception. Fixed a tuple-minus-set bug found by loading `dev.yaml`.
- `correction_production._openai_images_route_config`: refusal now names the route (`OpenAI Images route 'x' evidence is unavailable or invalid`; the substring the b3 tests match is kept).
- `openai_images_correction_route.py`: `ImagesEditAdmissionTimeoutError(TimeoutError)` (typed, `reason`, `route_id`, `capacity`); `_TransportGate(capacity, allow_capacity_one=...)`; the executor admits capacity one only when `resolved.settings.capacity_one_ordering_allowed(service_id)`.
- `images_edit_qualification.select_served_binding`: global-projection aware (no mask-encoding equality, `strength` removed from the served fields, binding capacity must be one, references capped by the global policy).
- Profiles: `dev.yaml` and both `evaluation/r3-gen-8gb*.example.yaml` got the inert route `flux2-klein-global-images-edit` (mask none, capacity 1, zero-digest evidence under `runs/r3-gpu/pending/`, `production_qualification: none`, service `evaluation_only`), its technical/preservation entries, and `placement_mode_by_route: {flux2-klein-global-images-edit: editor_placed}` plus the `editor_placed` block. The ordered route stays the native-mask one. Golden dev digest re-pinned (a42a1714...). H200 profile unchanged this session.
- Listener facts for the driver: `/v1/service-info` shows `global_edit` only in `qualified` mode (and valid evidence); in `qualification` mode the projection is served but unadvertised, so the driver derives `global_edit_capability(served, reference_cap=policy.reference_hard_limit)` itself. The `flux2-global-edit-v1` evidence is exactly `{schema, evidence_type gpu_live, identity (model, provider_id, model_revision, runtime_revision), configuration_sha256 = json_digest(global_edit_listener_projection(local)), implementation_sha256 = image_generation.implementation_digest(), deployment (base_url, gpu_ids, dtype, listener_sha256 = generation_listener_digest(local)), passed true}`; the loader compares digests of the whole dict, so no extra key is allowed.

Next: driver module `flux2_global_edit_qualification.py`; tests (binding, ordering property, concurrency doubles, inert route, driver doubles); hash-scope and golden runs; mutants; ruff/flake8/mypy; audit rows, GPU steps, handoff labels; clean `.tmp`.

### Progress log (attempt 2, session 3 handoff note)

- Driver written: `src/image_correction/flux2_global_edit_qualification.py` (plan wrapper, mask-less refusal probes, held edit reusing `_held_edit_with_rejection`, `classify_second_request` -> `rejected_429` | `queued` | `other`, `build_global_edit_evidence` v5 capacity-one NONE, `listener_evidence_document` = exact `flux2-global-edit-v1` shape, `route_summary_document` binding route id, binding, configuration and implementation digests, CLI). Ruff-clean, imports from the worktree. Not imported by any hash-scope root, so no extra stale family.
- A queued second global edit fails closed (listener does not enforce capacity one today): no report/evidence, route stays inert.
- Verified scratch: dev dump flipped to {listener mode qualified, service production_eligible/evaluation_only flipped, binding live_endpoint + evidence pair, ordered=[global]} loads and `capacity_one_ordering_allowed` is True; with an evaluation-only service the load refuses "automatic review cannot use non-production editor routes".
- Next: tests (`tests/unit/test_flux_global_route.py`, `tests/unit/test_flux2_global_edit_qualification.py`), focused reruns (placement, golden, hash scopes, depth), mutants on a scratch copy, ruff/flake8/mypy once, then audit rows, section 8 statement, GPU steps, handoff labels, cleanup (`.tmp/scratch`, `.tmp/pytest`, `.tmp/mypy`, `.tmp/hypothesis`).

### Attempt 2: Research evidence

| Question | Source | Kind | Finding |
|---|---|---|---|
| Does a concurrent global edit queue or get 429? | `editor_service.images_edit_route`, `_EndpointAdmission` | code inspection (superseded by decision 300) | Before decision 300 the admission was only the listener-wide `max_concurrent_requests` (2 in dev), so a second global edit queued. Decision 300 added the global admission (see the decision-300 section): the capacity-one claim is now enforced server-side. |
| What does the listener serve for a mask-less upload? | `flux2_operations.global_edit_capability`, `FluxGlobalEditSettings` | code inspection | `MaskTransport.NONE`, `CAPACITY_ONE`, 1 request, no concurrency evidence, `strength` dropped; modes `disabled` (503), `qualification` (served, unadvertised), `qualified` (needs `flux2-global-edit-v1`). |
| What is the exact `flux2-global-edit-v1` record? | `require_global_edit_evidence` | code inspection + test | Whole-dict digest comparison; `test_the_listener_evidence_is_exactly_what_the_listener_loads` loads the driver's record through the real loader and rejects a changed GPU topology or model revision. |
| May evidence v5 describe a mask-free capacity-one route? | `OpenAIImagesEditCapabilityEvidence` validators | code inspection + test | Yes, with `observed_concurrent_requests == 1`, `capacity_rejection_observed`, 0 references, a FLUX prompt contract and the listener budget. |
| Which hash scopes does this attempt stale? | `tests/unit/test_evidence_hash_scopes.py` (passes) | experiment | Before decision 300: none beyond attempt 1. Decision 300 stales three more (listed in the decision-300 section). |
| Any live behaviour claimed? | none | n/a | No. Every endpoint, client and listener in the new tests is a labelled double. |

### Attempt 2: CLAUDE.md section 8 statement

- **Concurrent admission:** the route executor admits any number of concurrent correction jobs through a bounded client admission (`_TransportGate(1, allow_capacity_one=True)`): one call in flight, the others wait up to the job deadline, then raise the typed `ImagesEditAdmissionTimeoutError` (`reason images_edit_route_admission_timeout`, route id, capacity).
- **Real capacity, no silent serialization:** binding, evidence and job evidence say capacity one (`max_concurrent_requests 1`, `CAPACITY_ONE`, `observed_concurrent_requests 1`); the wait is bounded and typed, never an unbounded queue. Superseded by decision 300: the FLUX listener now refuses a concurrent second global edit with 429 `overloaded` (a second `_EndpointAdmission` of the projection's capacity one); the driver records `second_request_outcome` and fails closed on `queued` or `other`.
- **Eligibility:** only the sole primary of an editor-placed `primary_only` job on a qualified global projection; every other capacity-one ordering stays refused (decision 56).

### Attempt 2: Configuration audit

| Value | Class / owner | Validated config | Example / profile | Non-default override test | Result |
|---|---|---|---|---|---|
| Global route binding (`mask_encoding none`, capacity 1, 0 references, `extension_fields [seed]`) | configurable: `openai_images_routes.<id>`, checked against the listener projection | `validate_managed_images_edit_bindings` | `dev.yaml`, `r3-gen-8gb*.example.yaml` | `test_a_global_binding_claiming_more_than_the_projection_serves_fails`, `test_a_binding_that_claims_a_mask_is_no_global_route`, `test_a_mask_free_binding_without_a_global_policy_fails` | pass |
| Route ordering | configurable: `candidate_policy` ordered ids, `placement_fallback`, `placement_mode_by_route` | `capacity_one_route_orderable` (one predicate) | dev keeps the native route first | `test_the_qualified_global_primary_is_orderable_and_editor_placed`, `test_ordering_the_route_beyond_a_sole_editor_placed_primary_is_refused`, Hypothesis property | pass |
| Listener projection mode | configurable: `flux_global_edit.mode` (`disabled` in dev) | existing policy validators | `dev.yaml` | `test_an_unqualified_listener_projection_keeps_the_route_unorderable` | pass |
| Client admission wait | configurable: the job deadline | existing deadline | n/a | threaded gate test (deadline expiry, cancelled, peak 1) | pass |
| Qualification inputs (route, source, hash, output dir, prompt, seed, poll) | configurable: CLI + profile, no defaults | argparse required flags, shared plan validation | CLI | `test_the_plan_needs_the_global_binding_and_a_listener_in_qualification_mode` | pass |
| Capacity 1 and 0 references of the global projection | protocol-bound: `global_edit_capability` | binding validator | n/a | binding tamper tests | pass |
| Report/summary schema names, evidence file names, `HELD_CASE`, outcome names | protocol-bound | n/a | n/a | driver tests | pass |
| `_MIN_TRANSPORT_CAPACITY = 2` | safety-bound (decision 56), bypassed only by `capacity_one_ordering_allowed` | existing | n/a | decision-56 tests green, mutants M7/M11 | pass |
| Zero evidence digest and `runs/r3-gpu/pending/...` path | test-only placeholder, inert until the GPU round | binding validator (`production_qualification none`) | dev, 8 GB examples | `test_the_unqualified_route_refuses_by_name_and_never_falls_back_to_the_mask_route` | pass |
| Test literals (seed 11, `"a" * 64`) | test-only | n/a | n/a | n/a | classified |
| Hidden material defaults / unclassified literals | none found | | | | no `defect` |

### Attempt 2: Evidence, mutants and checks

- **Tests (limiter, `-n 2`):** `test_flux_global_route` (14), `test_flux2_global_edit_qualification` (22), `test_placement_mode_by_route`, golden, `test_openai_images_correction_route`, `test_images_edit_capacity_one_qualification`, `test_images_edit_qualification`, `test_evidence_hash_scopes`: 291 passed; after the exception rename the three route/driver files reran: 66 passed. The depth tests were not rerun (no change to their inputs since attempt 1).
- **Stale list (unchanged, nothing relabelled):** `gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`. Base/service scopes stay valid. The new driver is in no scope root, so it stales nothing; its summary binds its own and the shared runner files (`IMPLEMENTATION_FILES`).
- **Golden pins:** dev `a42a1714...` (this attempt), H200 `1219810d...` (unchanged since attempt 1).
- **Targeted mutants (11, scratch copy, focused tests, all killed):** drop `editor_placed`, drop `global_projection`, drop `primary_only`, chain membership instead of equality, drop the `qualified` requirement, binding ignores `mask none`, gate ignores `allow_capacity_one`, classifier drops `queued`, classifier accepts a 429 with any code, evidence accepts a queued second request, gate off by one. Scratch removed.
- **Static checks (once):** ruff check/format and flake8 clean (fixed N818 by naming the exception `...Error`, one import order, one format diff); mypy clean on `src`; on the new tests it reports only `import-not-found` for the sibling helper module, the same import the existing capacity-one tests use.
- **`not_run`:** every GPU step below, live endpoint, R3-E2E case, Ubuntu/Windows CI, full suite.

### Attempt 2: GPU steps (all `not_run`; supersede step 5 of the attempt-1 list)

0. **Precondition (RESOLVED by decision 300):** the listener refuses a concurrent global edit (global admission in `editor_service.images_edit_route`). The change stales the scopes listed in the decision-300 section, so every step below runs on the new bytes.
1. Set `flux_global_edit.mode: qualification` for the dev listener `flux2-klein`.
2. `python -m image_correction.flux2_global_edit_qualification --project-root . --config configs/dev.yaml --route-id flux2-klein-global-images-edit --source ... --source-sha256 ... --output-dir runs/<date>/flux2-global --prompt ... --seed ... --poll-milliseconds ...` (single 8 GB GPU, decision 280).
3. Set `flux_global_edit.mode: qualified` with `evidence_path` / `evidence_sha256` of `global-edit-listener-evidence.json`.
4. Replace the zero digest and pending path with `images-edit-capability.json` and its hash; set `production_qualification: live_endpoint`, service `production_eligible: true`, `evaluation_only: false`.
5. **Switch the dev order** (decision 300): in `configs/dev.yaml` set `candidate_policy.ordered_service_ids` to `[flux2-klein-global-images-edit]` only, so the global route is the sole primary of editor-placed ADD (`placement_fallback: primary_only`; the native-mask route is no longer ordered). The profile loads with this order only after steps 3 and 4, because the composition validator refuses a capacity-one route unless the listener is `qualified` and the route has evidence. Then run R3-E2E ADD cases with `pass_policy: unverified`.

### Attempt 2: Pending items

- SDXL `deterministic_composite` behind an editor-placed primary: DECIDED (decision 300), stays refused.
- Listener-side global admission: DONE (decision 300, option A).
- Composition acceptance of the served-report kind: DONE (decision 300). A real report is still needed to confirm the shape (GPU step 2).
- H200 mask-free routes untouched.

### Attempt 2: Handoff

- **Current status:** superseded by the decision-300 handoff at the end of this file.
- **What was already done:** global-projection binding validator; one ordering predicate used by the composition validator and the executor; bounded client admission with a typed timeout; route-naming refusal; driver with listener evidence and route summary; dev and 8 GB defaults; 36 new tests including a Hypothesis property; 11 killed mutants.
- **What the next agent must do:** the PM answers the listener-admission decision; then run the GPU steps in order; update docs once at acceptance (`configs/README.md`, `docs/note/R3-auto-add.md` hold the attempt-1 text and need the dev FLUX.2 global route, the ordering exception and the driver).
- **What must not be repeated:** do not map or order the native-mask route for ADD; do not relabel staled families; do not claim listener capacity-one enforcement; do not order the global route before the listener is `qualified` and the route evidence is real; do not rerun the passed checks on the same bytes.

## Attempt 2, continued (decision 300)

### Progress log (decision 300, session 1 checkpoint)

- Decision 300: (1) option A: global admission in the FLUX listener, reusing `_EndpointAdmission` (no fork); (2) served-report kind accepted only through the same evidence checks; (3) SDXL `deterministic_composite` behind a mapped primary stays refused (DECIDED, no longer pending); (4) driver passes on a 429 listener, fails closed on queue; (5) dev order stays native-mask until qualified; write the GPU switch step; check whether an inert declaration is possible.
- Design settled: in `editor_service.py` a second `_EndpointAdmission(service.global_capabilities.max_concurrent_requests)` acquired non-blocking in the global branch of `images_edit_route` and for global-capability requests in `/v1/edit`; 429 `overloaded`; released in `finally`. Native-mask and generation untouched.
- Nothing edited yet for decision 300 at this checkpoint.

### Progress log (decision 300, session 1 checkpoint 2)

- DONE `editor_service.py`: `global_admission = _EndpointAdmission(service.global_capabilities.max_concurrent_requests)` (None without a projection); acquired non-blocking in the global branch of `images_edit_route` after the evidence check (429 `overloaded`), released in `finally`. `/v1/edit` needs NO change: a mask-capable listener requires a mask part there, so a mask-free (global) request is refused 422 before the service (pinned by a test); I removed an unreachable admission I first added there.
- DONE tests: `tests/unit/test_flux_global_listener_admission.py` (7: 429 second global edit, first served, native-mask beside held global admitted and unchanged 429 at listener cap, native does not block global, failing request releases, `/v1/edit` cannot carry global, disabled projection, generation unaffected) and `tests/unit/test_flux2_global_edit_listener_exercise.py` (2: driver against the real app on loopback passes with 429; widened-admission double fails closed, outcome not `rejected_429`). Both file names added to the `labelled_precision_unit_ownership` list in `tests/conftest.py`. Driver docstring updated.
- (Done after this checkpoint, see the sections below.) Composition acceptance, dev-order check, reruns, mutants, static checks, audit, stale list, GPU steps and labels.

### Decision 300: composition acceptance of the global-edit served report

- `images_edit_served_evidence.py`: one new `ServedReportKind` `GLOBAL_EDIT_REPORT_KIND` (micro-batch listener mode, schema `flux2_global_edit_qualification_v1`, test `managed_flux2_global_edit_endpoint`, files = the driver + the capacity-one files) appended to `SERVED_REPORT_KINDS`. The driver now imports these constants from the module (single source). It has no TLS variant, so `TLS_SERVED_REPORT_KINDS` and `tls_report_schema_version` stay over the two TLS-capable kinds and test mode refuses it ("requires a TLS/key-aware report schema").
- `validate_served_report` gives it no exemption: same security-mode, listener-mode, current-file-hash, runtime, route-identity (binding dump), listener, budget, package-identity, served-capacity and GPU-lease checks. Two additions, both fail closed: (a) the kind must be the global kind exactly when `binds_flux_global_projection(binding, listener)`; the native kinds never stand in for it and it never stands in for them; (b) the evidence capability identity is compared on `global_edit_capability(recorded native capability, reference_cap=0)`, because the route evidence names the internal projection (`projected.capability_id`) while the report records the listener's native capability. Without (b) a genuine report would have been refused with "served capability differs from the evidence"; found while writing the acceptance test, no test composed this kind before.
- Depth inventory: the driver reads its own report through `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` (a raw `json.loads` failed `test_closed_capability_inventory`); one BOUNDED row added to `tests/fixtures/r3_depth_inventory.json`.
- Tests (`test_images_edit_served_evidence.py`, +2): accepted with its own scope; stale driver file, native capability identity and a changed served capacity each refused; wrong kind in both directions refused.

### Decision 300: dev-order switch check (item 5)

- The profile CANNOT truthfully declare the switch now. Probe on a scratch dump of `configs/dev.yaml` with `ordered_service_ids: [flux2-klein-global-images-edit]`: load fails with "candidate policy cannot order a capacity-one Images Edit route", the intended fail-closed behavior (pinned by `test_an_unqualified_listener_projection_keeps_the_route_unorderable`). An inert declaration would need either an unloadable profile or a bypass flag claiming qualification without evidence, which would be a hidden default. The dev order stays the native-mask route; GPU step 5 now carries the switch.

### Decision 300: stale list (nothing relabelled)

- Already stale since attempt 1 and still stale (also contain `editor_service.py` and `images_edit_served_evidence.py`): `gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`.
- Newly stale by the `editor_service.py` change: the service scopes `qwen-service`, `flux-service`, `sdxl-service`. Base scopes (`qwen-base`, `flux-base`, `sdxl-base`) do not contain it and are not stale.
- The global-edit report kind has its own scope (`GLOBAL_EDIT_IMPLEMENTATION_FILES`); no evidence exists for it yet, so nothing else stales. `test_evidence_hash_scopes` passes with the closure equality checks.
- Golden pins unchanged by this step (no profile touched): dev `a42a1714...`, H200 `1219810d...`.

### Decision 300: Configuration audit (rows added)

| Value | Class / owner | Validated config | Example / profile | Non-default override test | Result |
|---|---|---|---|---|---|
| Global admission capacity | protocol-bound: `service.global_capabilities.max_concurrent_requests` (1, from `global_edit_capability`), not a literal | projection builder | n/a | `test_a_concurrent_second_global_edit_is_refused_and_the_first_is_served`, mutant M2 (capacity + 1) | pass |
| Refusal contract (429 `overloaded`) | protocol-bound: the existing capacity-one listener contract, same `_EndpointAdmission` class | existing | n/a | same test, mutant M5 | pass |
| Listener-wide admission, micro-batching, generations | unchanged (configurable: `local_services.<id>.max_concurrent_requests`) | existing | dev 2 | `test_a_native_mask_edit_beside_a_held_global_edit_keeps_the_listener_admission`, `test_generations_are_not_subject_to_the_global_admission` | pass |
| Global report kind (schema, test name, file list) | protocol-bound / artifact-bound identity | `_report_kind` | n/a | acceptance tests above | pass |
| Hidden material defaults / unclassified literals | none found | | | | no `defect` |

### Decision 300: Evidence, mutants and checks

- **Tests (limiter, `-n 2`):** first full focused run 705 passed + 1 depth-inventory failure (fixed, above); second run (depth x3, driver, both listener files, served evidence, hash scopes, golden): 407 passed + 1 failure, `test_shared_json_guard_is_scoped_with_every_static_caller` (the driver now imports `json_depth`, so its file tuple must name `json_depth.py`; fixed by listing it explicitly, deduplicated, in `GLOBAL_EDIT_IMPLEMENTATION_FILES`); then hash scopes, served evidence, driver and `test_json_depth` rerun: 329 passed. The mypy, ruff and flake8 results below were taken on the final `images_edit_served_evidence.py`. Earlier in the same run: `test_flux_global_route`, `test_placement_mode_by_route`, `test_openai_images_correction_route`, `test_images_edit_capacity_one_qualification`, `test_images_edit_qualification`, `test_editor_route_profiles`, `test_b3_tls_qualifier`, `test_external_openai_services` all passed.
- **Mutants (9, scratch copy, focused tests, all killed):** M1 drop the 429 refusal, M2 capacity + 1, M3 skip release, M4 never mark held, M5 refusal status 503, M6 no global admission, M7 drop the kind/projection gate, M8 skip the projected identity, M9 native identity in place of the projection. The first harness run died with INTERNALERROR (missing scratch `.tmp/pytest`), so those kills were void; it was rerun after creating the directory and M6's pattern was fixed. Scratch removed.
- **Static checks (once):** ruff check/format and flake8 clean on the changed files after fixing one import order and one regex literal; mypy clean on `src` (274 files); on the new tests mypy reports only the import-untyped and sibling-helper `import-not-found` noise of the existing capacity-one tests, plus one `no-any-return` that I fixed by annotating.
- **`not_run`:** every GPU step, live endpoint, R3-E2E, Ubuntu/Windows CI, full suite, paid calls.

### Decision 300: Handoff

- **Current status:** items 1 to 5 are done and uncommitted. The FLUX listener refuses a concurrent second global edit (429 `overloaded`); the driver passes on such a listener and fails closed otherwise; the global report kind is accepted by composition only through the evidence checks; SDXL composite behind a mapped primary is DECIDED (stays refused); the dev order stays native-mask, with the switch written as GPU step 5.
- **What was already done:** attempt 1 (placement mode resolver), attempt 2 (binding, ordering predicate, client admission, driver), and everything above; 9 + 11 killed mutants; static checks once.
- **What the next agent must do:** PM commits and reviews (Opus, Gemini). GPU round, in order 1 to 5 of the attempt-2 GPU steps, on the new bytes (the stale list above forces re-qualifying the service scopes in the same round). Docs are already updated for this step (`configs/README.md`, `docs/note/R3-auto-add.md`); PM-owned files are untouched.
- **What must not be repeated:** do not re-add a `/v1/edit` admission (unreachable, pinned); do not declare the global order in the profile before the listener is `qualified`; do not relabel staled families; do not map or order the native-mask route for ADD; do not rerun the passed checks on the same bytes.

## Attempt 3 (`opus-maskfree-a3`, Claude Opus 5.5, effort high): F1, F3, F4

### Progress log (session 1 checkpoint, no edit yet)

- F1 design (PM decision pending user review, conservative and reversible): a capacity-one Images Edit route serves only an editor-placed ADD job (plan with EDITOR_PLACED regions; `audit_plan` admits those only in an all-ADD, all-editor-placed plan). New route fact `editor_placed_only` (config: Images Edit binding with `max_concurrent_requests == 1`), new refusal `capacity_one_route_editor_placed_only` in `route_ineligibility` (pre-call skip, zero calls), executor backstop on the authorization plan and per request.
- Non-ADD job when the global route is first: skipped with that code, served by the next eligible mask route in the order. The ordering predicate becomes "primary of the chain" (was "chain is the route alone"), `primary_only` kept; GPU step 5 orders `[global, native-mask]` so non-ADD jobs keep their mask route. Editor-placed jobs still never run a mask route (G34).
- Dispatch sites to sweep: coordinator `run` skip (522), `first_eligible_route_index` (1551), `_may_advance` backstop (2554), operator `_first_eligible_service_id` (2016) for automatic mint and reviewed authorization, support preflight (`support_assembly` 715), executor.

### Progress log (session 2 checkpoint)

- Code done: `deterministic_composite` (code, `RouteFacts.editor_placed_only`, predicate), `config` (`route_serves_editor_placed_only`, primary ordering predicate), coordinator (route fact, skip summary keys `editor_placed: False, editor_placed_only: True`, `first_eligible_route_index`, `candidate_routes_from_runtime`), operator `_first_eligible_service_id` (config fact for every route), `support_assembly` (`editor_placed_only=False`, binding not visible there), executor (`CapacityOneRouteRefusalError` with `code`, plan check in `execute`, per-request region check in `edit`).
- Stale attempt-2 tests fixed in `test_native_only_routes.py` (dev now holds the global route's native_only entry): 88 passed.
- (Done after this checkpoint, see the sections below.) New per-job tests, ordering test and property, docs, mutants, lint.

### Attempt 3: F1 decision (PM decision pending user review)

- Decision 300 is applied per job. `RuntimeSettings.route_serves_editor_placed_only(route)` (an Images Edit binding at `max_concurrent_requests == 1`) is the route fact. `route_ineligibility(..., editor_placed_only=)` returns `capacity_one_route_editor_placed_only` for any job that is not editor-placed. That job skips the route with zero calls and no authorization, and the next eligible mask route serves it.
- Ordering: `capacity_one_route_orderable` now requires the route to be the chain primary (`route_chain[:1]`), not the whole chain; `primary_only`, `editor_placed` and a `qualified` projection are still required. Every other capacity-one ordering stays refused (decision 56).
- **GPU step 5 (supersedes the attempt-2 step 5):** order `[flux2-klein-global-images-edit, flux2-klein-images-edit]`. An editor-placed ADD runs the global route, or ends at G34 and never runs a mask route. Every other job (automatic or reviewed remove, replace, attribute, count removal, a re-planned box ADD) runs the native-mask route. An F4 placement child (window `[:1]`) and a profile with no mask route after the global one fail closed with `candidate_route_unsupported`; neither is silently serialized.

### Attempt 3: dispatch sweep

| Entry | Guard | Test |
|---|---|---|
| Coordinator `run` skip (automatic, reviewed, resume from `candidate_index`, fallback, rounds) | `route_ineligibility` with `route.editor_placed_only`; the skip summary names the code | `COORDINATOR_KINDS` (7 kinds), global-only failure, mutants M1, M3 |
| `CandidateCoordinator.first_eligible_route_index` (resume cursor) | 4-field `RouteFacts` | property, mutant M4 |
| `candidate_routes_from_runtime` (production binder) | fact from config | binder test, mutant M5 |
| Operator `_first_eligible_service_id` (automatic mint, reviewed authorization, resume, placement re-plan) | config fact for every route | `OPERATOR_KINDS` (6 kinds, resume at index 1), mutant M6 |
| Support preflight (`support_assembly`) | `editor_placed_only=False`: the binding is not visible there; the coordinator, operator and executor hold it | n/a (unchanged behaviour) |
| Executor `execute` (plan) | `CapacityOneRouteRefusalError` unless the plan is all-ADD with only `EDITOR_PLACED` regions | plan refusal test, mutant M7 |
| Executor `edit` (every round's request) | refuses any non-`EDITOR_PLACED` region before the admission gate | request refusal test, mutant M8 |
| `_may_advance` backstop | unchanged: an executor refusal is `FAILED` with `editor_error:capacity_one_route_editor_placed_only`, never an advance to the next route | request refusal test |
| Composition ordering | primary-of-chain predicate | ordering tests, mutant M9 |

### Attempt 3: tests and checks

- New `tests/unit/test_capacity_one_per_job.py` (21 tests): the config fact; the binder; operator per job kind; coordinator per job kind; an editor-placed ADD running on the global route; a global-only non-ADD job failing closed; the F3 Hypothesis property; the executor plan and request refusals; and F4 (an admission timeout drives the executor to the typed error through a spy; the result is `TIMED_OUT` with `editor_timed_out`; no mock request; `_calls` stays empty; the waiter holds no slot).
  - The F3 property draws permutations of `[global, native, sdxl]` × fallback × job kind. It loads the real config and checks validity and dispatch against an independent oracle.
- `test_flux_global_route.py`: the sole-route test and its predicate-restating property were replaced by a primary-of-chain ordering test and a 7-row predicate table.
- Stale attempt-2 expectations were updated: `test_native_only_routes.py` and `test_config_preservation.py`, because dev now holds the global route's `native_only` entry. The Qwen executor double in `test_openai_images_correction_route.py` sets `_editor_placed_only`.
- **Runs (limiter, `-n 2`):**
  - First focused run: 1009 passed and 14 skipped (the Qwen processor is absent); the 9 stale failures were fixed and rerun green.
  - Final bytes: golden, `test_evidence_hash_scopes`, `test_json_depth`, both `test_r3_depth_attempt*` files, the openai route, native-only and preservation tests: **474 passed**.
  - The scratch baseline of the four per-job and editor-placed files: 65 passed.
- **Mutants:** 9, on the scratch copy `.tmp/r3-maskfree-a3/mut`, focused tests only. All 9 were killed:
  - M1: predicate clause dropped
  - M2: config fact always False
  - M3: run skip ignores the fact
  - M4: `first_eligible_route_index` ignores the fact
  - M5: the binder drops the fact. It **survived** at first; the binder test was added, and the replay killed it.
  - M6: the operator passes False
  - M7: executor plan check removed
  - M8: executor request check removed
  - M9: ordering reverted to the sole route
  - Not mutated: `_editor_placed_add_plan` dropping the ADD clause is equivalent, because `audit_plan` refuses `EDITOR_PLACED` regions on a non-ADD edit.
- **Static checks (once):**
  - ruff check: `All checks passed!`
  - ruff format --check: `11 files already formatted`. The first run reported `10 files would be reformatted, 1 file already formatted`, because the working copies had CRLF line endings; they were normalized to LF.
  - flake8: rc 0, after fixing an unused import, two long lines, an exception name and a non-raw `match=`.
  - mypy `src`: `Success: no issues found in 274 source files`. On the new tests, mypy reports only the existing `import-untyped` and sibling-helper `import-not-found` noise, and a `misc` subclass-of-Any that follows from it.
- **Stale list:** nothing new is stale and nothing was relabelled.
  - The changed modules belong to the scopes `gemini-reference`, `flux-http`, `qwen-http` and `served`, which are already stale since attempt 1.
  - `config.py` is also hashed by `embedding_live_smoke` and `gemini_smoke`. It changed in attempts 1 and 2 too, so those scopes are stale since then. The earlier stale lists omitted them; this is recorded here, not relabelled.
  - Golden pins are unchanged (F2: the PM recomputes them at merge). Identity is computed on settings, so the comment edit in `dev.yaml` does not move them; golden passes.

### Attempt 3: Configuration audit

| Value | Class / owner | Validated config | Example / profile | Non-default override test | Result |
|---|---|---|---|---|---|
| Per-job route fact | derived from the existing binding `max_concurrent_requests == 1`; no new key | binding validators | dev global route | config fact and binder tests, M2, M5 | pass |
| Refusal code `capacity_one_route_editor_placed_only` | protocol-bound (reason-code wire constant) | n/a | n/a | per-kind tests | pass |
| Ordering: primary of chain | configurable: `ordered_service_ids`, `fallback_service_ids`, `placement_fallback` | `capacity_one_route_orderable` | dev keeps the native route first; GPU step 5 above | ordering tests, property, M9 | pass |
| Test literals (deadline 4 s, gate holds 1 s) | test-only | n/a | n/a | n/a | classified |
| Hidden material defaults / unclassified literals | none found | | | | no `defect` |

### Attempt 3: Handoff

- **Current status:** F1, F3 and F4 are fixed, uncommitted, in the worktree. F2 was deliberately left for the PM. Docs are updated: `configs/README.md`, `docs/note/R3-auto-add.md` and the `dev.yaml` comment.
- **What was already done:** per-job refusal in `route_ineligibility` and in the executor; every dispatch entry swept (table above); 21 new tests; 9 killed mutants; static checks once.
- **What the next agent must do:**
  - PM: delta re-review (F1 fix only), commit, and recompute the golden pins on the merged bytes.
  - PM: rule on the F1 decision above.
  - GPU round: steps 1-4 of attempt 2, then step 5 as superseded above.
- **What must not be repeated:** do not order the global route as the sole route, or non-ADD jobs lose their mask route. Do not rerun the 474 or 65 passed tests, or mutants M1-M9, on these bytes. Do not relabel staled families.
- **`not_run`:**
  - GPU, live endpoint and R3-E2E: none authorized.
  - Full suite and Ubuntu/Windows CI: not run in worktrees.
  - Hypothesis explore profile: the reviewer's tool.
  - Paid calls.
