# Implementation Roadmap and Planning Contract

## 2026-10-08 N4 precision selection

1. Required task-template brief and configuration impact precede runtime edits; inspect N064, pre-mortem and exact installed APIs offline.
2. Require canonical dtype and explicit TF32 in N4 profiles; CLI overrides are validated, applied identically to seal/run, and do not alter committed profile bytes. Resource defaults must match unless explicitly overridden.
3. Scale conservative weight and per-batch workspace reserves by dtype width; giant float32 must refuse insufficient free memory before load. Set/read back both TF32 flags before warm-up/load; refuse unsupported native bfloat16 without substitution.
4. Bind precision into seal/report/pilot identity and verify it at every consumer; retain warm-up v1 if only its existing dtype parameter and provenance change. Label PM worktree/log/output with variant/dtype, one invocation per choice.
5. Track canonical/absent/alias, override, admission, TF32, identity, loader and PM tests; run bounded CPU checks plus 3-5 changed-line mutants, requested static checks, self-review, audit and cleanup. PM owns independent review, Git delivery and GPU reruns.

## 2026-10-07 R3-P preservation label-page v3 fix

1. Read each row's report/job-bound reviewed authorization for edit instructions; retain missing-request items explicitly and fail on corrupt or mismatched recorded evidence.
2. Extend LabelItem/CSV/manifest with request evidence, global scope and stable question IDs. Generate approved-mask outlines and unscaled absolute RGB differences from digest-checked bytes, bounded by the CLI pixel budget.
3. Render source/output side by side with matching outlines, one scope-specific question and optional note. Isolate v3 browser storage, validate saved digest/question/answer shapes, and export package/question binding. Preserve hostile text as data.
4. Test metadata, masks including holes/frame edges, signed differences, global/missing request paths, v2 exclusion and export behaviour. Run affected CPU tests and static checks; run 3-10 changed-line mutants with copied-source origin assertions.
5. Build the 36-item package create-only under the writable worktree `.tmp/r3p-labels-v3/`, verify its identities and hashes, record the configuration audit and handoff, clean owned scratch, and attempt the explicitly requested local commit. PM owns independent high-risk review and ingestion/calibration.

## 2026-10-03 R2 WP8 code accepted (CPU scope)

Attempt 3 code is accepted in CPU/source scope after Sol and Gemini READY delta reviews and the single final Opus review; its one integration finding (the N1 placement code missing from the WP8 wire-code copy) was fixed in the merge commit. See [acceptance and residuals](R2_P7_WP8_HARNESS_TASK.md#acceptance). Under decision 113 the documentation update is made once here; no runtime/test/config changes or new configuration impact are introduced.

Next steps: the pending WP8 GPU live run in the final batch using the [operator sequence](../tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run). GPU live, Linux live and CI are `not_run`; quality/performance and private publication remain unestablished. Retain F4 verification/per-stage measurement, F6 reference-width and recovered lifecycle/timing residuals. Do not repeat closed F1-F7 repairs or unchanged mutation tests; do not treat a sealed/delivered report as complete without all four receipt-derived gates.

## 2026-10-03 R2 C2R accepted

PM accepted Attempt 6 after Sol 6.1 and Gemini returned READY; central documentation is updated once under decision 113, with residuals and integration handoff in [C2R Acceptance](R2_C2R_RESIDUALS_TASK.md#acceptance).

## 2026-10-03 R2 P6 B3 launcher: completed implementer plan

PM resolved the preflight blocker without changing the producer contract: check empty holders at idle and observe exact profile-selected IDs during a bounded active request window. The six-service launcher, required settings, CPU tests, targeted mutants and documentation are complete for independent CPU/source review. The [resumed task](R2_P6_B3_LAUNCHER_TASK.md#attempt-1-resumed) holds the detailed implementation plan, configuration audit, hash lineage and checks. At host-restart continuation, fix only two Protocol blank lines, validate the formatting delta, clean scratch and refreeze every changed/new candidate file. Independent reviews, integration and the approved final GPU batch remain PM-owned; no commit/push in this lane.

## 2026-10-02 R2 pre-P4b residuals Attempt 2

1. Apply the single PM-triaged list; completed Configuration impact is in `.tmp/resid2/task-brief.md`. Preserve Attempt 1 and both review reports.
2. In candidate_coordinator.review_candidate, infer native_only only for an absent strategy key and null composite. Keep present invalid strategies and all composite integrity obligations fail-closed; add the Opus legacy regression and provenance controls.
3. Inspect Qwen/FLUX budget contracts and narrow production.pre_review_check and RequirementAuditCoordinator.run to TypeError/ValueError/FluxPromptTokenizerError input failures (QwenPromptError inherits ValueError). Track the real production callback and downstream gate programming/error controls.
4. Preserve DurableCorrectionRuntime.run_candidates generic recovery exactly; add one structured event carrying only the exception class if no log exists. Track the Sol runtime probe with PM-approved settlement and cleanup assertions plus log redaction.
5. Correct overstated propagation and HTTP/native-report wording in the task and contradictory docs. No configuration, API/refusal code, dependency, module or lifecycle changes.
6. Grep tests for every changed symbol, run discovered files plus evidence_hash_scopes serially; Flake8, Ruff check/format and win32/linux mypy use local caches. Run 3-6 focused sequential changed-line copied-source mutants with both import-path settings and asserted origins.
7. Self-review every acceptance/audit dimension, record fix table and configuration audit delta, freeze base-4c19808 manifest chained to Attempt 1, write short handoff and remove only owned scratch. No publication or live/P4b qualification.

## 2026-10-02 R2 pre-P4b residuals Attempt 1

1. Read the persisted, hash-bound final report at ACCEPT to identify preservation strategy and composite provenance; retain the shared D6 integrity guard independently of live routes.
2. Bounds-check the current eligible route and compare its service and strategy with the stored candidate before any acceptance transition. Refuse with fixed candidate_review_route_mismatch; REJECT remains independent of live routes. Invalid durable reports retain composite_evidence_unbound.
3. Remove AttributeError from the composite persistence and Qwen budget input-error handlers; retain existing documented store/input exceptions. No interfaces, configuration keys, defaults, profiles, modules, library APIs or resources are added.
4. Add existing-file regressions for lowered max_edit_rounds, switched service/strategy, stored composite identification, unchanged refusal state/ETag and REJECT, and both programming-exception paths. Prove failure on copied base source with origin assertions.
5. Grep every changed symbol plus max_edit_rounds/review_candidate across tests; run all discovered files and D6/runtime/production/hash-scope files serially. Run required Flake8/Ruff and both platform mypy checks; use 3-6 changed-line copied-source mutants with focused tests and asserted origins.
6. Self-review every dimension, update editor behavior documentation once, complete the task audit and short handoff, freeze SHA-256 manifest against 4c19808, and attempt containment-checked owned scratch cleanup. Leave uncommitted. Existing live evidence is not rebound; independent review and PM qualification remain pending.

## 2026-10-02 R2 D6 Attempt 1 plan

1. Bind each configured preservation strategy to CandidateRoute; lift only the
   automatic/composite configuration refusal (user decision 114).
2. Gate automatic completion on explicit existing zero mismatch measurements,
   source/mask/raw/final hashes, final-bound technical/visual/decision evidence,
   and the persisted candidate report and artifacts. Missing/mismatched evidence
   pauses with composite_evidence_unbound; native acceptance and no-op pause stay.
3. Add focused positive and individual failure regressions plus an example override.
4. Run bounded focused CPU tests, 3-8 copied-source mutants with import-origin
   assertions, flake8/Ruff and both mypy platforms; no full suite or live calls.
5. Update requested docs once, finish configuration audit and self-review, freeze
   changed tracked bytes against b35d2ab, remove scratch and hand off uncommitted.

Risk: composites measure final preservation, never editor preservation. Served evidence
becomes stale; requalification/rebinding and independent review remain PM-owned.

## 2026-10-02 R2 D7b SPA attempt 2

Fix the single PM-triaged list over ba9b3b5. In OperationsPages preserve the complete pending region-create tuple across ambiguous failures, clear it on edits/new-attempt/success/fixed 4xx refusal, and own pin-read cancellation. In errors.ts add ten backend-confirmed fixed messages and sanitize unknown 404s. Add tracked page/client regressions for both reviewers' findings, version-only mismatch, pin invalidation and whitespace validation. Restore the base browser-containment test and exclude its junction-writing execution locally. Update behavior/browser evidence docs once. Run serial eslint, tsc, Vitest, build, E2E and 3-6 focused copied-source mutants; write chained manifest and handoff, then remove owned scratch. Configuration impact: none; existing RuntimeConfig, profiles and protected source remain byte-unchanged. Main risk: replay must retain the old ETag as well as key/body; mock/browser checks do not qualify a live store.

## 2026-10-02 R2 D7b SPA attempt 1

The detailed modules, contracts, configuration impact, failure handling, tests, risks and delivery steps are recorded in [the D7b task plan](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-1-d7b). Extend only the curator SPA over frozen D7a ba9b3b5; preserve backend, profiles and hash-scope bytes. Deliver serial frontend checks, focused copied-source mutation evidence and an uncommitted manifest for PM review. No live backend or model acceptance is implied.

## 2026-10-01 R2 D2 Gemini reference evidence (CPU implementer)

1. Add paired route evidence fields to `EditorServiceSelectionSettings`, resolve reports under `runs/`, and leave every checked-in Gemini route explicitly unbound. Preserve the configured reference ceiling and all provider/resource/timeout settings.
2. Add a focused `gemini_reference_smoke` module and module CLI. Generate a versioned, test-owned four-quadrant source and ordered color references. Run the baseline plus one single-slot intervention per reference (Attempt 3; Attempts 1 and 2 used A/B pairs that cannot attribute a slot); retain raw candidates and input bytes. Use a dedicated durable ledger role capped at six, require explicit cloud allowance, permit at most two reason-labelled diagnostic calls, and prohibit transport retries.
3. Bind the strict report to model/runtime/SDK, relevant settings, implementation source, regenerated request identities, ordered input hashes and raw output hashes. Recompute a documented color-following metric inside each approved quadrant. Metric thresholds are validated CLI settings, recorded in the report; visual review is separately agent-reviewed and cannot mint automatic capability.
4. Gate Gemini capabilities at zero without a configured SHA-bound report. For a valid report advertise only the exercised count, capped by the configured maximum; reject tampering, stale source/settings/runtime, wrong model and unsuccessful metrics. Production resolves/verifies the report beside concurrency evidence.
5. Add no-network test doubles for the full harness, ledger ceiling, route configuration and production composition; adjust older settings-only capability expectations intentionally. Run focused suites, Ruff check/format, configured mypy and one complete CPU pytest run. Update docs, task audit, status and continuity records, then freeze every changed/added file against `0cd0099` in `.tmp/review/candidate-manifest.json`. No Git publication or live call.

Risks: synthetic palette influence does not establish arbitrary reference quality, pixel preservation or general E2E acceptance. Existing Gemini concurrency reports become stale when their source hash scope changes and must not be rebound. Linux and cloud validation remain PM-owned `not_run` here.

Author checkpoint: implementation, row-by-row configuration audit, documentation and candidate freeze are complete for independent review. Final focused CPU selection is 199 passed/one skip; Ruff and mypy pass. The single full run is red (5,268 passed/45 skipped/65 failed/14 errors), with representative base/environment failures reproduced on copied `0cd0099` source. PM must reconcile worktree-local subprocess environment checks, missing Qwen processor metadata and the pre-D1/D4 Qwen text assertion before full release acceptance. See the task handoff; no live call or Git delivery was performed.

## 2026-10-01 B3 TLS qualifier Attempt 4 plan (supersedes the Attempt 3 logging layers)

1. Remove the process-global logging guard. Put one boundary transport under the SDK and the
   service-info clients: allowlisted response head, grammar-checked request id, fixed refusals for
   redirects, malformed heads and error statuses, a fixed SDK error body with an allowlisted
   code, and the verifying TLS context on the inner transport.
2. Replace raw service-info and lifecycle snapshots in the report with a strict typed projection
   (`project_service_info`, `served_report_views`) and scan the report and failure record for
   every credential spelling before writing. Keep hash formulas and schemas identical.
3. Refuse keyed runs read-only while `httpcore`/`httpcore2` DEBUG tracing would log the raw head.
4. Add tracked regressions (real HTTPS 302, percent-encoded body through the real runner, active-scope
   factory replacement, late child DEBUG logger, `extra`, unrelated-thread INFO, concurrent operator
   level change), new and refreshed mutants, probes; correct the audit and deployment claims.
5. No full suite, evidence rebinding or Git delivery here.

## 2026-10-01 B3 TLS qualifier Attempt 3 plan

1. Keep a loaded service credential out of every log record: response hook for SDK
   responses, reference-counted record-factory redaction, SDK and transport loggers held at
   WARNING for the request extent, recursive service-info redaction, and a fixed batch
   outcome allowlist. Test with reflecting TLS endpoints at DEBUG (single, concurrent) and
   disable each layer in turn.
2. Name the test mode in the evidence the B3 qualifier publishes (optional
   `loopback_test_security_schema`) and make both consumers refuse the other mode from that
   digest-bound evidence; test through the real `serve_correction_jobs` composition.
3. Compare unique DER sets for the CA bundle; refuse omitted anchors, added certificates and
   malformed PEM.
4. Add rehashed-tamper composition tests for the external consumer's listener-budget and
   `managed_local` checks; assert the `::1` port probe returns `accepted`.
5. Run the eleven focused suites, Ruff, win32 mypy, reviewers' probes and mutants once and new
   mutants per fix; update docs, audit and manifest. No full suite, evidence rebinding or Git
   delivery here.

## 2026-10-01 B3 TLS qualifier Attempt 2 plan

1. Sanitize SDK error codes through a named protocol allowlist before cases, exceptions
   or failure JSON retain them; test reflected dummy tokens for single/concurrent failures.
2. Add B3-only external consumer validation in `external_openai_services.py` and
   `images_edit_served_evidence.py`: load the evidence-bound sibling report, strictly
   decode its listener, compare consumer route/URL/key/CA and both identity roles, then
   run the existing source/runtime/budget/served checks. Never load producer private
   files on the correction host. Test via the actual `serve_correction_jobs` composition.
3. Reject CA bundles whose PEM count differs from the verifying context's CA count;
   document the producer trust field as qualifier trust, checked by the live handshake.
   Classify token grammar, label B3 failures and probe the configured loopback host.
4. Add SDK wrong-CA, plan-transport, service-info HTTPS and IPv6 regressions. Preserve
   v6/v3 formula bytes and prior evidence; record PM's conservative P1-1 decision.
5. Run the nine Opus-focused suites, Ruff/format, win32 mypy and reviewers' probes and
   copied-source mutants with fresh project-local outputs. Report legacy defect-probe
   failures as expected closures only when tracked regressions prove the new behavior.
6. Update N049/index, deployment/editor examples, notes/status/context and the task's
   complete audit/handoff; refreeze every candidate SHA-256. Full suite is not run here:
   PM's canonical post-integration suite remains an acceptance gate. No Git delivery.

Risks: external listener settings are report provenance, not a locally owned service;
strict decoding and evidence digest binding precede use. Source edits stale dependent
served/HTTP/reviewed evidence; no rebinding. No new dependencies or deployment defaults.

## R2 planner binding Attempt 1 (2026-10-01)

Implement the inspected [binding task plan](R2_PLANNER_BINDING_TASK.md#plan-attempt-1): payload v3 indexed same-segment entity dependencies, precise schema/domain refusals, source grounding and conservative inference cross-checks; legacy v2 serialization/inference; prompt V11/wire v4; shared Gemini validation; WP13 producer/scorer evidence support. Configuration changes: none; existing budgets remain validated/profile-owned. Tests cover every new guard, oracle, legacy fixtures and budgets with copied-source mutations. Focused suites, evidence scopes, Ruff and win32 mypy only. Document stale hash scopes, preserve evidence, freeze candidate hashes, hand off in REVIEWING for PM reviews/integration. No network/GPU/provider/Git mutation.

## 2026-09-29 continuation checkpoint (no scope change)

Use [HANDOFF_20260929_P3_CHECKPOINT.md](HANDOFF_20260929_P3_CHECKPOINT.md) for the latest state and the ordered recovery steps. Qwen is independently CPU/source-reviewed but unmerged; B3 author is complete and awaits independent security QA. Retain the approved delivery order and finish all hash-affecting source changes, including any necessary TLS-aware B3 qualifier, before combined GPU qualification. This update records handoff state only; it does not implement or authorize a new runtime capability.

## R2 P3 addition: user-approved loopback-test credential mode

Before the common GPU freeze, implement [R2_B3_LOOPBACK_SECURITY_TASK.md](R2_B3_LOOPBACK_SECURITY_TASK.md) in a separate Sol/high worktree and obtain fresh security QA. Keep normal `.secrets` behavior, use an explicit standalone test context for dummy credentials under `.tmp`, enforce loopback/TLS/provider/path constraints and exercise all service consumers. Model/artifact roots and inference settings remain unchanged. PM integrates Qwen first, reconciles credential/configuration overlaps, and runs combined canonical gates; P4 cannot begin with either reviewed source patch pending. No B3 launcher or live run is included in this boundary task.

## R2 P3: Qwen early exact preflight (prepared after FLUX delivery)

FLUX baseline `ec1e31c` passed independent QA and canonical full gates and was pushed to `origin/main`. The user-approved next task is [R2_QWEN21_PREFLIGHT_TASK.md](R2_QWEN21_PREFLIGHT_TASK.md): factor the exact existing Qwen tokenizer/position algorithm, bind explicit route/listener/evidence settings, count real sent-image geometry before review and selected authorization, repeat before transport, preserve external capability boundaries, and update profiles/closure inventory before any GPU rerun. [N047](../docs/note/N047-qwen21-preauthorization-prompt-budget.md) records the source evidence. This is a prepared runtime assignment, not an inference or qualification claim.

## R2 FLUX prompt-budget Attempt 3: accepted source integration

- **Acceptance and interfaces:** Keep existing FLUX projection identifiers. Render reference edits' validated requirement text and optional markers beside their change, region and ordered-reference image numbers; keep global preservation and V06 reference preflight. Check A and final transport share exact compilation.
- **Affected paths and configuration:** `flux_reference_prompt.py`, `correction_production.py` and `openai_images_correction_route.py`; carry existing validated `max_prompt_characters` alongside the token contract through review, selected registration/import and predispatch. No new user setting or operational default.
- **Failure behavior:** Compiler/tokenizer/character/token refusal remains fail-closed; equality passes, overflow refuses without registration/network side effects. Mixed-route review does not bypass the selected FLUX recheck. No truncation, retry or fallback.
- **Validation/delivery:** Independent QA3 accepted source and audit. PM integrated the exact bytes and added the separately reviewed native/no-mask parity parametrization; targeted and static gates pass, full canonical suite is running. GPU requalification waits for the approved Qwen preflight task and final source freeze. See `R2_FLUX_ATTEMPT3_TASK.md` and `R2_PM_WORKTREE_DELIVERY_PLAN.md`.

## 2026-09-28 PM-controlled worktree continuation (started)

The user requested Codex PM leadership, explicit agent guidance and a separate worktree per delegated agent, with PM integration; GitHub Actions quota is exhausted. [The continuation plan](R2_PM_WORKTREE_DELIVERY_PLAN.md) defines preservation of the uncommitted FLUX Attempt 2 baseline, fresh QA2, task branches/environments, merge gates, pre-GPU hash-scope freeze, combined qualification, WP10, B3, WP8 and final audit. The user confirmed Qwen-Image early-token checks in this batch and Codex PM approval of an agent-prepared WP10 packet after independent QA, with truthful agent attribution, then explicitly started execution. P0 is complete; QA2 is NOT READY with two reproduced gaps, now assigned to [Sol Attempt 3](R2_FLUX_ATTEMPT3_TASK.md) in another isolated checkout. Local Windows checks do not replace unrun Ubuntu CI.

## 2026-09-28 R2 decision-76/78 Attempt 3 QA repairs

- **Inputs and output:** Use the Attempt 2 handoff and independent QA2 as the bounded defect list. Emit visual verification inputs only when a separately supplied, hash-bound `ReviewedPlanReplay` agrees with both context kind maps and provenance. Decode legacy records only through explicit v1 schemas and a marked review-only upgrade.
- **Affected interfaces:** `ReviewedVisualContext.model_validate` requires the reviewed plan as validation context; `build_visual_verification_request`, `PipelineVisualVerifier` and its factory require that plan. Correction routes and the WP10 requalification script pass the authorization's reviewed plan. Ledger, authorization decode, gate, audit and reconciliation guards retain upgraded records at review.
- **Configuration impact:** No operational setting changes. The deployed `min_blocking_uncovered_run_units: 1` and fraction `0.34` remain in the tracked profiles and schema. Test constructors that model deployment use `1`; a separate original WP9 natural-language fixture tests the expected review outcome without blocking downstream test doubles.
- **Failure handling and tests:** Refuse absent or mismatched plan authority, upgraded trust relabels, v2 fields relabelled v1, and unknown v1 fields. Keep old records and hashes unchanged. Use copied-source mutation probes for external kinds, upgraded trust, and both v1 decoders; verify the saved WP10 authorization upgrade, inventory all historical `runs/corrections` records, then run the full CPU suite with fresh project-local temp, Ruff check/format and configured source mypy. Do not edit `runs/`, `tasks/STATUS.md`, secrets or Git state.

## 2026-09-28 R2 decision-76/78 Attempt 2 QA repairs

- **Objective and interfaces:** Require review for any uncovered content unit while keeping the configured fraction rule. Bind visual requirement kinds to the reviewed plan and saved ledger at authorization import and before verification. Write requirement ledgers and reviewed execution authorizations as v2 records; decode v1 deterministically with an explicit upgrade marker. Keep the WP10 stored v1 authorization usable without creating a new approval.
- **Configuration impact:** `requirement_planner.min_blocking_uncovered_run_units` changes from 2 to 1 in every tracked planner profile. `max_uncovered_unit_fraction` remains 0.34. Both fields remain required and validated in `RequirementPlannerSettings`; the v2 contract and kind validation add no deployment choice.
- **Failure handling:** A single uncovered content unit routes to review; punctuation and structured wrapper syntax are excluded by the segmenter. Changed kind bindings or unsupported schema versions fail closed. A v1 ledger upgrades with `coverage_verdict=needs_review` and must not authorize automatic action.
- **Tests and delivery:** Cover punctuation/JSON/XML/tag syntax, the single missing spoon, copied-source single-unit mutation, entity-to-negative tampering, old-version decoding and the saved WP10 authorization. Recalculate the 47 saved A01 rows, run the full CPU suite with a fresh project-local base temp and changed-file Ruff, format and mypy, then record stale evidence and the four-part handoff in the task file. No evidence rebind or Git publication.

## 2026-09-27 WP13 Phase C1 candidate D (Sol attempt 1)

Diagnose the five tuning cases across V09/C/X from the saved source-bound run and score files before editing runtime code. If the scorer or runner is defective, stop and report evidence. Otherwise change only the planner prompt and revision to request exact, individually typed entity heads, attributes, counts, relations, and scene-wide items. Preserve the existing segment/excerpt wire schema, source-span derivation, `max_atomic_excerpt_units`, and exact multilingual excerpts. Current wire and ledger can derive `depends_on` only through same-segment span containment, so standalone attributes have an explicit binding limitation; record its disposition before editing.

Freeze the planner-only diff at `.tmp/wp13/candidate-D.patch`, SHA-256 bind it in the task and a Phase C addendum, and use the existing Phase B helpers and tuning gate with D as the sole candidate. Add a frozen-hash CPU test without patch application. Apply D for focused planner/ledger CPU tests and for one `v10d-tune` local Qwen run, reversing it in `finally` each time. Use a fresh `configs/dev.yaml`-derived profile, seed 73, 64 MiB GPU cleanup tolerance, and the existing V09 tuning score as comparator. Save a selection JSON even if D fails. Stop before held-out or WP10. Keep project-local TMP/TEMP before every Python command, use `.venv`, and make no install, network, Gemini/cloud, Git publication, or `.secrets/` read.

**Configuration impact:** Prompt wording and protocol revision only; no new operational setting. Existing validated `requirement_planner.max_atomic_excerpt_units` remains rendered from `configs/dev.yaml`. The fresh evaluation profile carries model/provider/path/device/resource/concurrency/quality/timeout/lifecycle values and the seed override; runbook CLI supplies output root and GPU tolerance. The runtime patch has no new fallback or default.

## 2026-09-27 WP12-B2f Attempt 4 (Astra 2)

**PM decision pending user review:** retire definitions-only exemptions after QA3's class-creation-hook P1; do not patch the AST safety policy again. This supersedes Attempt 3's allowlist plan.

1. Capture ordered manifests and production-computed digests for the four current top scopes before edits. Verify each is already exactly the full project-import closure from its qualification entry root, including package initialization, conditional/function imports and subprocess entries.
2. Change only `tests/unit/test_evidence_hash_scopes.py` and B2f documentation: remove exclusion types, tables, traversal branches, definition-safety helpers and allowlist tests. Retain the 16 withdrawn names solely as historical membership fixtures. Replace manifest-seeded subset checking with entry-root equality, reporting missing and extra files; retain duplicate/existence checks and bound-scope propagation.
3. Prove the real equality regression rejects copied manifests with one removed entry and one spurious existing project module. Inspect tracked references before deleting obsolete ignored mutation artifacts; keep historical results explicitly superseded.
4. Compare ordered file lists and all four digests against the captured baseline. Any difference blocks work and must be reported; do not edit runtime manifests or rebind evidence. The Attempt 3/QA3 inventory remains exactly 13 newly stale reports.
5. Run focused tests, changed-file Ruff check/format and source-backed mypy, then the full CPU suite with a fresh project-local base directory. Update the note/index, task audit/handoff, lessons, status/context and implementation notes with actual results and limits. No new external API, dependency or operational setting is needed.

**Configuration impact:** None: test-only closure enforcement and documentation; no runtime settings, profiles, schemas, resource/lifecycle choices or source manifests change. All retained roots/module names are test-only graph/membership fixtures. Main-checkout user changes and protected WP13 files are preserved. No secrets, installs, network, GPU, commit, push or stash.

## 2026-09-27 WP12-B2f Attempt 3 (Astra 1)

PM decision pending user review: replace the definitions-only blacklist with an explicit AST allowlist. Scope: `tests/unit/test_evidence_hash_scopes.py` and B2f handoff/status records. Resolve imported callable/decorator origins without trusting shadowed names; validate assignment expressions, definition-time defaults/annotations, class bodies and exact guarded exemptions. Reject all other forms. Add regressions for every reported bypass and positive controls. Check every exclusion and its import-time dependencies; if any fails the rules, move it into the applicable hash scopes and record affected evidence instead of widening the rules. Configuration impact: None for test-only enforcement; any required scope manifest change is protocol-bound and must be audited before editing runtime files. Preserve evidence bindings and protected WP13 files. Prove a removed rule admits a probe on copied source, run focused/static checks, then the full CPU suite with project-local TMP/TEMP. No installs, network, GPU or Git delivery.

## 2026-09-24 APPROVED: configurable editor backends, FLUX.2 Klein default

Research: [N027](../docs/note/N027-configurable-editor-backends-flux-default.md). User decisions on 2026-09-24: plan approved; WeeLLM accepted as MIT; Qwen-Image-2.1 download and the Qwen Research License accepted for this research project (code stays production quality; revisit before commercial use); switching is config plus restart; SAM option A, a separate worker startup deadline. Detailed work packages, order, acceptance and handoff: [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md). Implementation not started; it starts on the user's explicit command.

1. Pin WeeLLM `9ba38ac8f578` plus an exact Diffusers main commit with Qwen-Image-2.1; install into `.venv` with project-local caches; update `requirements-editor.txt`/`requirements-flux-private-eval.txt`; replace the SDXL `diffusers == 0.40.0` gate with the pinned identity; re-qualify SDXL, FLUX and SAM.
2. Promote FLUX.2 Klein 4B to a normal managed route under the user's MIT decision (remove only the license-ambiguity gate); qualify native mask, ordered references, service concurrency and HTTP; list it first in `ordered_service_ids` of the development profiles.
3. Add a `qwen_image_2_1` WeeLLM backend behind `project_editor_v1` with VRAM/RAM budgets and a capability-bound reference limit; needs about 14.6 GB of downloads (approved with the Qwen Research License).
4. Keep vLLM-Omni/SGLang on the existing `openai_images_edit` external route with per-endpoint qualification.
5. SAM option A: new `segmentation.worker_startup_timeout_seconds`, a worker `ready` frame, separate `startup_timed_out` result, client/support timeouts covering startup plus inference ([N028](../docs/note/N028-sam3-cold-start-deadline.md)).

Configuration impact (planned): `editor.local.backend` gains `qwen_image_2_1`; WeeLLM budgets become per-backend settings for FLUX and Qwen; route `production_eligible`/`evaluation_only` for FLUX change by profile; `correction…ordered_service_ids` defaults to FLUX first; new required `segmentation.worker_startup_timeout_seconds`. Every changed value needs a non-default override test.

## 2026-09-24 language-neutral planner and observation-first audit/verification (implemented)

Plan and scope as delivered: [task brief, configuration impact and audit](R1_LANGUAGE_NEUTRAL_PLANNER_AUDIT_TASK.md), research [N026](../docs/note/N026-language-neutral-planner-observation-audit.md).

- **Affected modules:** new `prompt_segments.py`, `observation_audit.py` and `observation_verify.py`; `requirement_ledger.py`, `requirement_planner.py`, `planner_wire_schema.py`, `planner_schema_diagnostics.py`, `qwen_requirement_provider.py`, `qwen_client.py`, `gemini_flash_lite_planner.py`, `audit_service.py`, `correction_gate.py`, `correction_pipeline.py`, `support_assembly.py`, `visual_verifier.py`, `visual_composition.py`, `verification_contracts.py`, `r1_cli_manifests.py`, `local_editor.py`, `config.py`, `requirement_runtime.py` and every planner/vision profile.
- **Interfaces:** planner wire `requirement-planner-wire-v3` and prompt `REQUIREMENT_LEDGER_V09`; `QwenAuditService(protocol=...)`; `VisualVerifierSettings.protocol`; `VerificationProvenance.prompt_revision` admits `OBSERVATION_VERIFY_V01`; `sdxl_native_prompt(request)`. `AuditPlan`, `VerificationPayload`, review bundle, authorization and editor contracts are unchanged.
- **Failure handling:** a segment without an atomic requirement blocks (one repair attempt with precise feedback); invalid observation replies fail closed with retained raw evidence; an over-long SDXL prompt fails with `prompt_too_long`; swallowed audit/editor/verifier failures carry redacted detail codes.
- **Next delivery steps:** qualify an instruction-capable editor route with explicit permission; implement the queued pixel-exact task; decide the SAM cold-start deadline; run Linux CI; extend multilingual evaluation.

## 2026-09-24 V06 C06 self-dependency safe-stop and prompt contract

The pinned b10883 synthetic server logged an effective two-branch `response-format` grammar and returned one locally valid, test-owned incomplete planner object; independent QA and the full Windows 2,648-pass/17-skip gate passed. One exact C06 cloud-denied durable rerun still stopped before editor: Qwen normal and repair both failed the retained fixed `self_dependency` validator code. The renderer does not explain `depends_on_indices` ordering, range, uniqueness or self-exclusion even though local Pydantic enforces these rules; do not blame model capacity or weaken the validator from this evidence. Under the [bounded pre-edit task and Configuration impact](R1_QWEN_DEPENDENCY_PROMPT_CONTRACT_TASK.md), clarify only the versioned normal/repair prompt and tests, obtain independent QA/full gates, then consider one separately labelled same-case live rerun. If another rule fails, classify it honestly; no automatic Gemini, manual plan or threshold relaxation.

## 2026-09-24 pinned Qwen grammar qualification gate

After the versioned wire projector passes focused/independent/full gates, execute the [bounded synthetic pinned-server qualification task and Configuration impact](R1_PINNED_QWEN_GRAMMAR_LIVE_QUALIFICATION_TASK.md). Use the actual selected managed Qwen/runtime profile and supervisor ownership, but only test-owned text and project-local verbose logs; do not expose C06 or secrets to diagnostic logging. Verify the server's schema conversion/grammar behavior and stop/release all resources. Treat this as a prerequisite, not an edited E2E pass. If the selected server cannot demonstrably enforce the projected contract, fix the project integration before another C06/Gemini attempt.

## 2026-09-24 Qwen planner wire-schema projection implementation

After [N025's pinned-converter design](../docs/note/N025-qwen-planner-wire-schema-projection.md), delegate the [scoped hard task and Configuration impact](R1_QWEN_WIRE_SCHEMA_PROJECTION_IMPLEMENTATION_TASK.md) to Sol/high. Implement a fail-closed deterministic top-level two-branch `oneOf` wire projection with local refs inlined, 1–128-character reason pattern, explicit revision/hash and matching Qwen prompt/wire schema. Preserve the Pydantic ledger and semantic gate. Keep Gemini provider-schema projection separate and test both Gemini modes offline; do not call a paid endpoint. PM integrates with the independently repaired `vision.structured_output` mode, obtains independent QA and full Windows/static gates, then performs a single bounded exact C06 Qwen-first request only after the effective pinned-runtime schema and resource-admission checks are satisfied. Report the first failing stage, not a synthetic pass.

## 2026-09-24 explicit Qwen response-format mode repair

The [independent wire audit](R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md) found that `vision.structured_output: capability_checked` is never consumed and no capability probe runs. Under the [pre-edit task and Configuration impact](R1_QWEN_RESPONSE_FORMAT_CONFIG_REPAIR_TASK.md), replace this false claim with required `json_schema`/`json_object` request modes, explicitly selected in every Qwen profile and forwarded to both OpenAI transports. The current R1 profile continues to send its schema; `json_object` is a tested opt-in compatibility mode, not an automatic fallback or E2E qualification. Preserve all local validators, image bytes, model identity and resource settings. Add actual installed-SDK serialization and override/failure tests, independent QA, then full Windows/static gates. Keep the separate top-level oneOf/projection design under offline research before another model run.

## 2026-09-24 Qwen wire/schema parity correction before another live request

The user reports that their Qwen3.5-2B 2-bit setup obeys schemas, and the V04 `incomplete_without_reason` evidence only proves rejection by a project-local rule absent from the transmitted Pydantic JSON Schema. The planned V05 service was stopped before submitting a request. Under the [read-only Sol/high parity audit](R1_QWEN_WIRE_SCHEMA_PARITY_AUDIT_TASK.md), inspect the real SDK HTTP serialization, pinned llama.cpp response-format handling, schema projection, local-only validators, nested references and the apparently unused `vision.structured_output: capability_checked` configuration. Do not run another model/paid call or infer GGUF weakness from local rejection. A later fix needs a separate pre-edit Configuration impact, wire/grammar tests, independent QA and a precisely bounded C06 run. Preserve strict semantic gates and disclose unsupported grammar features instead of fabricating a success.

## 2026-09-24 V05 coverage/reason pair clarification

The independently reviewed fixed root codes and full 2,619-pass/17-skip Windows gate preceded one exact C06 Qwen-only observation under the same official-VL profile. Both normal and repair attempts failed the existing whole-payload predicate `incomplete_without_reason`: `coverage_complete=false` cannot have an empty reason array. No editor candidate was produced; Gemini budget and resource ownership were unchanged. Under the [separate pre-edit task and Configuration impact](R1_V05_COVERAGE_PAIR_PROMPT_TASK.md), state this existing bidirectional coverage/reason requirement explicitly in the V05 planner instruction, with strict validator/schema/route unchanged and prompt-contract tests plus independent QA. Only a bounded same-profile live request after gates may show whether Qwen now passes the planner. Continue to require trusted semantic coverage, audit, review, real editing and verification for E2E pass.

## 2026-09-24 safe root-failure taxonomy after V04 C06

The first bounded V04 Qwen-only C06 run moved from invalid `unresolved_reasons.item` to a generic whole-payload `root/other_validation` failure on both normal and repair attempts. It still yielded no trusted ledger, editor call or candidate; Gemini budgets and resource ownership were unchanged. Do not guess which consistency predicate failed. Under the [separate pre-edit task and Configuration impact](R1_PLANNER_ROOT_FAILURE_SAFE_CODES_TASK.md), give the six existing whole-payload rejection branches stable allowlisted error identities, map them to fixed safe codes, test every branch and obtain independent privacy QA. Only then consider one bounded local observation under the exact same profile/source/policy. No threshold relaxation, manually frozen plan, paid cloud call or E2E pass claim is authorized by this diagnostic.

## 2026-09-24 reason-item safe diagnostic and prompt contract

The [read-only diagnosis](R1_UNRESOLVED_REASONS_ITEM_DIAG_TASK.md) proved that several distinct invalid `unresolved_reasons` item shapes collapse to the same retained `field_invalid` code. Its schema already requires a short ASCII `RegistryId`, while the planner instruction does not state that format; this is a prompt clarity defect but not a proven private live subtype. Under the [separate pre-edit task and Configuration impact](R1_UNRESOLVED_REASON_SAFE_DIAGNOSTIC_TASK.md), add fixed allowlisted reason-item subtype codes and one accurate code-format instruction without altering validation or inference settings. Test privacy, old evidence, mixed errors and bounds; obtain independent QA before one bounded Qwen-only C06 observation under the exact selected profile. Report the first real gate and release owned resources. Do not use Gemini, weaken the ledger or claim an edited E2E pass without a raw candidate and review.

## 2026-09-24 offline repeated unresolved-reason item diagnosis

Both source-backed 5,120-cap C06 jobs failed normal and repair at the exact fixed `unresolved_reasons.item` / `field_invalid` location, before any trusted ledger/editor candidate. Stop tuning sampler/output values. Assign a bounded [read-only Sol/high diagnosis with Configuration impact None](R1_UNRESOLVED_REASONS_ITEM_DIAG_TASK.md) to inspect the actual `RegistryId` constraint, planner prompt wording, generated JSON schema, pinned runtime schema support and safe classifier mapping. Synthetic payloads may identify which causes collapse to the retained code, but must not be represented as the private live value. Only an evidence-backed narrow prompt/schema/diagnostic change with separate pre-edit Configuration impact, privacy QA and full gates may precede another local C06 call. The separate product choices for stronger Qwen or a newly budgeted Gemini fallback remain with the user.

## 2026-09-24 one source-backed Qwen VL sampler evaluation

The bounded 5,120-only C06 attempt reached Qwen twice without `truncated_response` but both outputs failed strict `unresolved_reasons.item` validation, so planning still stopped before editing. Under [this separate live task and Configuration impact](R1_QWEN_OFFICIAL_VL_SAMPLING_C06_LIVE_TASK.md), run at most one more exact cloud-denied full correction job with the official Qwen3.5-2B non-thinking VL sampling values, while preserving the 5,120 output cap and every other profile/request choice. This is an evidence-backed local evaluation, not a claim that sampling fixes structured JSON or visual truth. Stop after the first terminal state, release all owned resources, keep ledger accounting unchanged and report the first failed gate. If planning still fails, do not continue arbitrary hyperparameter search; surface the Qwen2-bit planner capability and the separately pending user decisions on stronger audit/fallback/no-op review.

**Result:** The one official-VL job was run and also stopped at `unresolved_reasons.item` on normal and repair. No ledger/editor/candidate was produced; Gemini budgets were unchanged and resources released. Stop this parameter-search lane. The next lane is privacy-safe contract diagnosis and an explicit stronger-model/provider decision, not another sampler guess.

## 2026-09-24 bounded 5,120-token Qwen-first C06 live evaluation

After profile-level VLM configurability, independent QA and the full Windows/coverage/static gates, run one fresh exact C06 Qwen-only durable correction job under [the live task and Configuration impact](R1_QWEN_5120_C06_LIVE_TASK.md). Use an ignored project-local copy of the R1 profile with only `vision.max_output_tokens: 5120`, which fits the observed 8,192-token slot after the configured 1,024-token image budget but does not prove complete prompt/template admission. Keep the tracked R1 baseline at 4,096 and all other model/sampler/route/policy settings unchanged. Reverify source/artifacts/store/ledger/ports/GPU before starting, preserve immutable response and candidate evidence, stop owned services afterward, and report the first failing stage if no reviewed raw edit reaches verification/human review. No paid Gemini call, manual plan, ID rewrite or no-op promotion is authorized by this local evaluation.

## 2026-09-24 R1 VLM inference configuration correction

The user correctly identified a configuration-rule violation: `vision.max_output_tokens` is configurable and reaches `max_tokens`, but `vision.thinking` is locked to `false`, managed llama.cpp startup always forces reasoning off/budget zero, and both Qwen request transports force temperature zero. See [the scoped task and Configuration impact](R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md). The old non-thinking choice has live CUDA stability evidence, so retain it as an explicit safe R1 profile value rather than an immutable schema rule. Inspect pinned runtime/model capabilities and the request/server split before implementing profile and any per-request overrides. Keep named reasoning effort distinct from a numeric reasoning budget; do not claim that the model honors tier labels without a model/runtime test. Add validated sampling and reasoning controls only where their wire behavior is verified, with non-default and invalid tests across sync/async managed/external paths. Then obtain [independent read-only QA](R1_QWEN_INFERENCE_CONFIG_INDEPENDENT_QA_TASK.md), full Windows/static gates and resource preflight. A follow-up bounded live Qwen-only C06 test may occur only after those gates; it remains a negative result unless the full reviewed edit and verification actually complete.

## 2026-09-24 R1 Qwen-first recovery after negative slot-twelve attempt

**Goal and evidence:** The latest exact C06 request has a complete Gemini-origin requirement ledger but no executable reviewed audit. Qwen planner normal/reevaluation returned broad `response_failure`; Qwen audit JSON collided across the global ID namespace and, more seriously, falsely marked the visibly daytime SOURCE's `twilight_lighting` as satisfied with `unchanged`. Planner 12/12 is exhausted; no cloud request is allowed. Preserve the live artifacts and failed job as immutable evidence.

1. **Failure taxonomy without private capture.** Add only bounded allowlisted Qwen failure-code evidence to the planner attempt contract and provider bridge, distinguishing truncation, unsupported finish, model mismatch, oversized/invalid completion and service failure while keeping raw response text and secrets out of durable evidence. Do not change output token budgets, model, endpoint, retries or fallback trigger. Test every code, unknown-code redaction, idempotent serialization, concurrent calls, no file persistence and stored old-ledger compatibility. The affected modules are `qwen_requirement_provider.py`, `requirement_ledger.py`, `requirement_planner.py` and focused tests. Configuration impact is **None**: fixed redacted diagnostic vocabulary is protocol/safety-bound, not a deployment choice. [Task brief](R1_QWEN_RESPONSE_FAILURE_TAXONOMY_TASK.md).
2. **Audit-quality diagnosis, no ID-only bypass.** Inspect the retained raw audit response only through bounded local projections and exact trusted validation, compare its statuses to the registered SOURCE and prompt, inspect V06 renderer/schema/repair boundary and model/runtime settings. Record whether any deterministic safety rule can reject false no-op without hardcoding C06 answers. Do not rewrite model IDs, weaken global uniqueness, retry a nonrepairable semantic error as structure, paste source pixels or call a paid service. If evidence points to the 2-bit model's visual limitation, document that and propose a pinned 4-bit Qwen evaluation or a separately budgeted Gemini audit fallback rather than claiming a prompt tweak solved it.
3. **Independent QA and gates.** Review the diagnostics for private-content leakage and backwards compatibility, run focused Windows CPU tests, Ruff/Flake8/mypy, full Windows coverage and Ubuntu CPU CI when code stabilizes. Report Linux as `not_run` until it executes; mock success is not model-quality evidence.
4. **One bounded live Qwen-only C06 full-flow retest after evidence-backed changes.** Use a new immutable matched-source job with `allow_cloud=false`, verified local artifacts and profile, Qwen normal plus at most one configured repair/reevaluation, exact route/ledger/store preflight, and owned resource teardown. Continue to reviewed authorization and raw SDXL candidate only if Qwen planning and audit both pass and the twilight miss is correctly flagged. Inspect the candidate and verify mandatory preservation/naturalness; do not promote an unchanged or invalid plan. If the model still fails, stop and report the exact fixed reason codes, not a fabricated E2E pass. No Gemini planner or image-edit call can be consumed as a substitute.

**Risks/decision gate:** The actual 2-bit Qwen may not meet visual-semantic quality even with valid JSON. A stronger model/provider or new paid audit budget is a material user decision after diagnostic evidence. Sprint 5/6 remain `TESTING`; Sprint 6 corpus and Linux/H200/multi-GPU release gates are separate and not closed by C06.

## 2026-09-24 next critical path after the final authorized C06 planner call

The tag repair passed independent QA and the full Windows gate. A fresh real Qwen-first C06 job consumed the one approved planner slot twelve: Qwen normal/reevaluation returned `response_failure`, Gemini returned a complete five-requirement ledger, and the live tag gate passed. Qwen audit then failed strict validation because its JSON reused an ID across the requirement/entity/region/edit namespace. No review bundle, editor candidate, image verification or human naturalness review exists. Planner 12/12 is exhausted, image-edit remains 4/5, and both sprints stay `TESTING`. See [the exact live handoff](R1_GEMINI12_C06_FULL_QWEN_FIRST_TASK.md).

Next, perform a bounded offline Qwen failure analysis: inspect the exact selected GGUF/projector/runtime/version and Qwen planner response-failure taxonomy without exposing raw private output; assess the retained Qwen audit JSON against its trusted context and versioned prompt/schema, preserving the global-ID uniqueness safety invariant. Any runtime change needs a new task template, Configuration impact/audit, focused adversarial tests, independent QA and full Windows/Linux gates. A fresh **Qwen-only** matched-source end-to-end attempt may follow only after evidence-backed repair and preflight, with at most normal plus one re-evaluation and no cloud fallback. Do not remap IDs after generation, author a plan manually, reuse an old Gemini ledger or count downstream-only editing as full E2E. If a new Gemini fallback is genuinely required, request an explicit additional allowance before any call; the unused image-edit slot cannot be reassigned.

## 2026-09-24 C06 tag-coverage blocker and one final authorized verification

The full Qwen-first C06 job with Gemini `prompt_only` used planner slot eleven and **eliminated HTTP 400**. Qwen normal/repair failed schema; Gemini produced a structurally valid five-requirement payload, but the local semantic/source gate returned `incomplete_coverage`, so no review bundle or editor candidate exists. Read-only replay of retained spans proves the current gate rejects this exact comma-delimited tag list: wire 0.5 inferred `natural_language`, and the suffix heuristic labels `twilight_lighting` as an event rather than the retained attribute. The user chose automatic recognition of clear untyped tag lists in 0.5 and authorized at most one additional paid planner call, cumulative twelve, **after** repair and QA. This is a local parser/coverage defect, not proof of Gemini reasoning failure; do not rewrite the immutable slot-eleven job as a pass.

Under [the tag-coverage task](R1_UNTYPED_TAG_COVERAGE_FIX_TASK.md), define a narrow lossless tag grammar, route clear wire-0.5 lists through it, and make provider-authored semantic coverage format-aware while retaining strict prose/JSON/XML, source, negation, count and ambiguity gates. Sol/high owns the hard implementation; independent QA must test hard negatives and privacy. In parallel [the one-call extension](R1_GEMINI_ONE_CALL_12_EXTENSION_TASK.md) raises only R1 planner capacity to twelve, preserving the same real ledger and image-edit 4/5; Luna/medium owns bounded config/accounting tests. PM runs full Windows/static/coverage gates, read-only ledger/asset/route preflight and one fresh full Qwen-first C06 job only after both QA passes. A candidate still requires reviewed authorization, actual editor output, automated preservation and human naturalness review. If planning again fails, report the negative result and stop; no silent extra call.

## 2026-09-24 Gemini multimodal diagnostic and bounded full-flow retry

The user deferred Qwen 4-bit evaluation for now and authorized **at most two additional paid Flash-Lite planner calls**, cumulative eleven; Gemini image-edit remains four of five. The prior text-only slot eight succeeded, while eight full planner requests, including C06 slot nine, returned HTTP 400 before a model answer. First perform an official-documentation and pinned-SDK offline request-shape audit; do not equate HTTP 400 with model reasoning failure. Under [the two-call extension task](R1_GEMINI_TWO_CALL_EXTENSION_TASK.md), raise only the explicit R1 planner evaluation profile/safety maximum to eleven with test-owned accounting, full configuration audit and independent QA. Preserve the existing ledger and every old reservation.

After offline diagnosis and gates, build a separately scoped, opt-in slot-ten **image + text only** probe using the exact configured Flash-Lite model, opaque project-local secret loading, atomic expected sequence, one physical attempt, safe fixed-vocabulary result and client teardown. It must omit planner system instruction and response schema to isolate multimodal acceptance; no raw provider content or image is retained. Slot ten **succeeded** in one request on 2026-09-24, proving image transport for this key/model but not full planning. Under [the prompt-only full-request task](R1_GEMINI_PROMPT_ONLY_FULL_REQUEST_TASK.md), explicitly omit provider-side schema/MIME in only the R1 planner profile while retaining the full versioned prompt, image and strict local validation; mock-wire/full gates and independent QA must pass. Only then may slot eleven run as a fresh, explicitly labelled **full Qwen-first** C06 correction job, with normal Qwen/at most one repair before a single Gemini fallback. If planning still fails, stop before editor; if a validated plan emerges, require actual review authorization, SDXL candidate, automated verification and human naturalness review. Never run a manually authored downstream-only plan or silently consume the separate image-edit allowance. Update status, research index, test report and context after each milestone; neither sprint passes solely from a diagnostic response.

## R1 Qwen requirement-item repair and downstream E2E audit

The 2026-09-23 bounded C06 Qwen-only run completed with exact local artifacts and request-level cloud denial. Both normal and one repair returned the same hash and `payload_validation` at `requirements.item`; the job stopped before editor, with planner 9/9 and image-edit 4/5 unchanged. Under [the narrow repair task](R1_QWEN_REQUIREMENT_ITEM_REPAIR_TASK.md), inspect the pinned Qwen response-schema wire and strict item validator, implement only an evidence-backed contract/prompt defect with focused privacy, invalid-item and coverage regressions, and complete the configuration audit. PM then obtains independent QA/full Windows and Ubuntu gates before one bounded local retest. In parallel, [the downstream read-only audit](R1_DOWNSTREAM_E2E_READINESS_AUDIT_TASK.md) identifies exact reviewed-plan/route/verification blockers. Neither lane may fabricate a plan, call Gemini, persist raw Qwen text or mark full E2E from a component result.

The read-only repair diagnosis found that distinct invalid items collapse to the same live `requirements.item` location; no item-specific fix is justified yet. The downstream audit found no reusable C06 reviewed plan and confirmed that private FLUX is evaluation-only and absent from the active dev route. [The fixed-code diagnostic task](R1_QWEN_FIXED_ERROR_CODE_TASK.md) is the next narrow runtime slice: stable Pydantic validator identities, bounded fixed-vocabulary evidence, privacy tests and independent review, then one cloud-denied local Qwen observation. This is not a planner-success or editor-quality claim.

The user explicitly rejected a manually authored/frozen downstream-only shortcut on 2026-09-23. The acceptance path must be **full Qwen-first**: a new matched prompt/image request, bounded real Qwen normal/at most one repair, complete validated planner/semantic ledger, exact reviewed authorization, SDXL candidate, automated checks and actual visual review. If Qwen remains invalid, stop at planning and report the failure; do not run editor alone or count it as E2E. Gemini planner 9/9 is exhausted and cannot be called without separate approval.

After independent privacy re-review and stable full Windows gates, execute [the bounded full C06 service task](R1_C06_FULL_QWEN_FIRST_E2E_TASK.md). It is an explicitly labelled rerun, not a new generation case or a standalone planner probe. Continue beyond planning only with an actual validated Qwen-origin bundle and reviewer authorization; otherwise preserve the exact safe stop and use fixed codes to scope a separate repair.

That full service attempt stopped safely at planning. Both local Qwen attempts identified the same fixed `source_offset_pair` error, with no Gemini/editor call or candidate and complete teardown. [The scoped prompt task](R1_QWEN_OFFSET_PAIR_PROMPT_TASK.md) now makes the source-span pair/null and one bounded repair instruction explicit without altering validators, schema, model choice or budgets. After focused/full tests and independent QA, run one newly labelled full Qwen-first C06 attempt; a repeated failure remains `needs_review`, not an editor result.

## R1 C06 Qwen-only local classification after P1 rollback

After the [classifier-only P1 task](R1_QWEN_CLASSIFIER_ONLY_P1_TASK.md) removes unsafe private raw storage and passes QA/full gates, execute [one bounded C06 Qwen-only diagnostic](R1_C06_QWEN_CLASSIFIER_LIVE_TASK.md). Reuse the registered C06 source/prompt, explicitly label the rerun and set request `allow_cloud=false` so the exhausted Gemini planner ledger is never touched. The same R1 deployment profile permits global lighting but no layout change. Capture at most normal and one repair attempt, retain only fixed JSON-versus-payload category/allowlisted field labels and hashes, stop at review if no valid plan, and prove Qwen/service/GPU teardown. Use the resulting category to propose a narrow offline fix; do not claim a raw-response replay or editor E2E.

## R1 Qwen P1 privacy reduction before any local live run

Independent QA found two P1 blockers in the opt-in raw planner capture: Windows file modes do not establish a private DACL, and path checks followed by open/link/read permit a concurrent reparse swap. A per-instance cap and crash-left raw `.part` files add P2 retention risks. **Do not run or ship raw capture.** Under [the scoped P1 task](R1_QWEN_CLASSIFIER_ONLY_P1_TASK.md), remove the raw writer/replay and all capture configuration/profiles, retain only the in-memory fixed-label `json_structure` versus `payload_validation` classifier and bounded allowlisted field locations in normal evidence, preserving strict parser/validation and Qwen-first behavior. Test privacy, malformed cases, config rejection and no artifact creation; full suite and independent QA precede one Qwen-only local C06 diagnostic. If classification alone is insufficient, design a separate handle/ACL-safe capture later rather than re-enabling this writer.

## R1 opt-in private Qwen planner failure capture

The [read-only Qwen diagnosis](R1_QWEN_PLANNER_SCHEMA_DIAG_TASK.md) proved that the C06 normal/repair responses were stop-finished, nonempty and hashed identically, but raw planner text and the validation exception category were discarded before durable evidence. Under [the scoped implementation task](R1_QWEN_PLANNER_PRIVATE_CAPTURE_TASK.md), add explicit validated enablement/path/retention/size controls only to the R1 local diagnostic profile, a project-contained ignored atomic private artifact, exact request/attempt/model/prompt/source/response binding and redacted parser/validator category. Keep normal profiles disabled and their behavior identical. Add failure, privacy, concurrency and offline-replay tests; independent QA/full Windows/Ubuntu CPU gates precede one bounded local Qwen GPU run with verified unload. The captured text may diagnose a specific schema fix; it is not itself a valid plan. Do not call Gemini or alter the 9/9 planner ledger.

## R1 local Qwen planner schema-failure diagnosis (no cloud budget)

With all nine Gemini planner calls exhausted and the full-request HTTP 400 unresolved, investigate the first provider rather than spending the separate image-edit allowance. Under [the read-only scoped task](R1_QWEN_PLANNER_SCHEMA_DIAG_TASK.md), inspect the real Qwen planner source, rendered request/response-validation path and C06 planning evidence to locate where `schema_failure` arises and whether raw failed content was retained. Do not infer content from response hashes. Propose a bounded project-local Qwen-only capture if necessary, with explicit artifact privacy and teardown; any runtime edit gets its own configuration impact/audit before implementation. Keep Qwen-first ordering, no Gemini calls/downloads, and Sprint 5/6 `TESTING`.

## R1 final slot-nine C06 Qwen-first rerun (after schema QA)

[The scoped C06 task](R1_GEMINI9_C06_QWEN_FIRST_TASK.md) completed as a negative live test after JSON-schema QA/full Windows gates. C06 was the previously registered **same** source and exact original prompt, explicitly labelled a rerun. The R1 evaluation profile/request allowed the approved twilight global edit without layout change; config override tests, doctor, metadata/source hash, current SDXL capability and read-only ledger preflight passed. The fresh job ran Qwen normal and one repair, then exactly one Gemini fallback on slot nine. Both Qwen attempts failed schema and Gemini still returned sanitized HTTP 400; it stopped `planning_requires_review` with no plan, SAM/editor candidate or edited image. Ledger is planner 9/9, image 4/5; all owned compute stopped. No further planner call is authorized without user approval. Continue offline full-request diagnosis and local/planned downstream qualification without pretending this was an E2E pass. Sprint 5 stays `TESTING`.

## R1 Gemini JSON-schema wire compatibility (offline implementation)

Following the successful text-only slot-eight diagnostic, implement [the scoped compatibility task](R1_GEMINI_JSON_SCHEMA_COMPAT_TASK.md) before using the final planner allowance. Official Gemini 3.1 Flash-Lite documentation demonstrates `response_json_schema` and the REST API marks `responseSchema` deprecated, but pinned SDK mock capture shows raw Pydantic JSON Schema contains unsupported keywords. Project only the provider-facing schema into the documented subset with explicit, fail-closed keyword accounting; retain the complete strict local `RequirementPlannerPayload` validation after generation. Preserve the original image/system prompt, Qwen-first order, same ledger, one attempt, cloud consent and all validated profile values. Test actual pinned-SDK wire, nested `$defs`/`$ref`, enums, unknown keyword failure, local rejection and no-retry behavior with synthetic data. Independent QA, full deterministic gates and PM review precede any single slot-nine live Qwen-first case. Neither schema migration nor the slot-eight minimal success proves the HTTP 400 cause.

## R1 minimal Gemini generation diagnostic (user selected, 2026-09-23)

The user assigned planner slot **eight** to a minimal `gemini-3.1-flash-lite` text-only `generateContent` probe and reserved slot **nine** for a later Qwen-first pipeline job. [The scoped task](R1_GEMINI_MINIMAL_GENERATE_PROBE_TASK.md) implemented a project-Python, opt-in, same-ledger diagnostic using the pinned SDK, validated nine-call R1 profile, project `SecretLoader` and one physical attempt. The request has no source image, system instruction or response schema and returns only redacted status/identity metadata. CPU mock-transport tests verified exact wire, seven-to-eight accounting, 400/429/cancellation behavior, client teardown and no cloud retry. Independent QA found and PM fixed an atomic reservation issue that could have spent slot nine. Full Windows deterministic gates passed; the single real slot-eight call **generated** text. This proves only basic key/model `generateContent` access. Next, compare the full multimodal/structured planner wire to official API semantics and pinned SDK serialization **offline**; identify an evidence-backed fix before the one remaining Qwen-first pipeline call. Never use the fifth image-edit call or claim correction E2E from this diagnostic.

## R1 Gemini HTTP 400 safe message classifier (active 2026-09-23)

Planner slot seven still returned HTTP 400 after the REST-Schema projection, and the structured `BadRequest.fieldViolations` diagnostic was `unavailable`. Two authorized Sprint 5 planner slots remain held. Under [the scoped task](R1_GEMINI400_SAFE_MESSAGE_CLASSIFIER_TASK.md), inspect only the pinned SDK's in-memory error message against a bounded, fixed-token protobuf unknown-field grammar, emit only allowlisted rejection categories/names, and never log raw provider text/body. Tests must include malicious prompt/credential sentinels, unknown field/path, overlong input and existing HTTP outcomes. If the provider does not use that documented shape, return `unavailable` and stop; the classifier is not proof of the previous 400. Independent privacy QA and full deterministic gates precede any further paid probe.

## R1 shared-ledger inactive-profile startup repair (P1, 2026-09-23)

After the first newly authorized planner call, the real shared history has seven planner reservations. Independent QA reproduced that a standard profile with fallback disabled and local limit six cannot start because `requirement_audit_runtime_from_settings` always constructs `GeminiCallLedger`, which currently rejects historical usage above its selected limit. Under [the scoped P1 brief](R1_GEMINI_INACTIVE_HISTORY_TASK.md), permit only an explicitly inactive planner profile to open a valid history up to the approved global maximum nine while keeping its **new-call admission limit six** and all image-role and SQLite integrity checks strict. Active fallback profiles with an undersized limit must still reject startup; the explicit R1 evaluation profile at nine is unaffected. Test against a test-owned seven-row ledger, invalid ten-row history, image-role isolation and concurrent reservation, then rerun static/Windows coverage gates and independent QA. No provider call is needed for this repair.

## R1 Sprint 5 planner-only three-call extension (approved 2026-09-23)

The user explicitly authorized three additional Gemini Flash-Lite **planner** calls, separate from the one remaining Gemini image-edit call. The cumulative planner ceiling becomes nine for the bounded Sprint 5 evaluation only; the six historical failed reservations stay in the same project-local ledger. Implement [the scoped task](R1_GEMINI_THREE_CALL_EXTENSION_TASK.md) with a nine-call validated safety maximum but retain six as the default and in every non-evaluation profile. Only the explicit Sprint 5 planner E2E profile is raised to nine. Preserve Qwen-first triggering, per-job one logical fallback, one physical attempt, consent, separate image budget, idempotency and fail-closed startup if another profile's limit is below durable usage.

Before any new provider call, complete the offline REST-Schema patch review, safe structured error-field redaction, focused budget/security/concurrency tests, full Windows/static gates and independent QA. Then inspect the same real ledger identity/counts and execute at most **one** new job on the frozen, genuinely matching blue-handle prompt/source pair. This is a controlled compatibility regression against the previous HTTP 400, **not** an independent quality case or a forced edit. A 400 remains a failure; only a locally validated complete plan may proceed to human review and the actual editor. Reserve the remaining two calls for evidence-based next actions; never retry merely because allowance remains. Ubuntu CI and end-to-end image-quality gates remain separate and must not be inferred from this budget change.

## R1 Gemini planner REST Schema projection (active 2026-09-23)

The [offline HTTP 400 diagnostic](R1_GEMINI_400_OFFLINE_DIAG_TASK.md) captured `additional_properties: false` in the pinned SDK's Gemini Developer API `responseSchema` at the root and nested requirement object. Google's published REST `Schema` field list omits `additionalProperties`; the pinned SDK guard rejects only truthy values. This is a documented wire mismatch, not proof of the three historical HTTP 400 causes. Under [the scoped repair brief](R1_GEMINI_SCHEMA_WIRE_REPAIR_TASK.md), project the existing strict Pydantic response model into a provider schema that removes only `additionalProperties: false` recursively, rejects unexpected values, and keeps all other schema constraints. Keep the original Pydantic model for local response validation. Verify the exact request through the installed `google-genai 2.23.0` mock transport, including nested schema, single physical attempt, absent `candidateCount` and nullable/non-default temperature. Add a local extra-field rejection regression, focused lint/type checks, research note and configuration audit. Do not consume a real planner call or change the exhausted 6/6 ledger. A future live request needs a separately authorized allowance and must retain a sanitized error field path if the server rejects it again.

## R1 cumulative Gemini planner allowance update (approved 2026-09-23)

The user approved three additional `gemini-3.1-flash-lite` planner logical calls after the original 3/3 ceiling was spent. The cumulative authorized planner maximum is now **six**, retaining the three charged historical attempts and the separate five-image-edit ceiling (four used). This is a cost limit, not a target. Qwen3.5-2B remains first, at most one schema repair/re-evaluation is allowed, and a distinct logical case may use at most one Flash-Lite fallback only after its configured Qwen failure trigger; no automatic retry or provider switch is authorized. Before any paid call, inspect and update the durable ledger/configuration so an expanded ceiling preserves all prior reservations, crashes and idempotency keys, has explicit validated profile values and override/failure/concurrency tests, and does not reset or fork accounting. [The exact preflight brief](GEMINI_PLANNER_CEILING_EXPANSION_TASK.md) found three historical failed planner rows plus four completed image-edit rows in the legacy v1 ledger and separates code/profile tests from controlled real-ledger migration. Do not confuse this allowance with the remaining one of five Gemini image-edit calls or claim C06 has a reusable frozen plan.

## R1 private FLUX named-route evidence validation (active 2026-09-23)

The [named-route brief](R1_FLUX_NAMED_ROUTE_EVIDENCE_TASK.md) records a direct two-route R1 HTTP qualification failure: `editor.local` is SDXL and the private binding loader passes it to FLUX base/service validators, while the requested `editor.local_services.flux2-klein` is valid. Server startup and durable correction already project the named route; only the direct HTTP CLI path lacks this view. A first loader fix revealed one remaining repeated base-validator call in `flux2_private_http.py`; the second CLI attempt failed there before server launch. Keep original resolved paths for same-open evidence verification, project the selected named local settings only for those report validators, preserve exact route identity and fail closed on wrong/stale evidence. The next bounded diagnostic found a distinct Windows venv-launcher topology: `os.getppid()` in the real interpreter identifies the intermediate venv wrapper, while the runner passed its own PID. Remove only that Windows direct-parent equality, retain positive PID input and the parent runner's exact Job membership check on the real service PID before edit calls; keep Linux parent-death unchanged. The real HTTP v3 attempt subsequently produced two raw candidates but failed publication because the report schema required distinct masks while the approved base runner uses identical mask bytes for a compatible two-item batch. Accept equal approved mask hashes while preserving independent caller IDs, overlapping intervals, exact two-item batch, one shared source, separate raw outputs and each caller's exact base-mask binding. Add named-route success/failure, CLI-to-owned-launch, no-model wrapper/Job teardown, foreign-PID-before-edit and same-mask/negative-invariant tests. Fresh base/service evidence is unaffected; generate a fresh HTTP report after this source edit, then separately measure reference-bearing HTTP behavior.

## R1 private FLUX reference-enabled qualification bridge (active 2026-09-23)

The [scoped bridge brief](R1_FLUX_REFERENCE_QUALIFICATION_BRIDGE_TASK.md) records a reproduced pre-GPU failure: the existing n=0 two-caller service qualification presents its exact private capacity-one, no-reference base capability, while the selected R1 FLUX service profile enables ordered references. The normal `EditorManagedService` reference guard rejects that deliberate qualification-only combination before a model loads. Amend only `editor_service.py` so `_concurrency_qualification` can accept that exact private base identity and the approved hard ceiling, while ordinary private service construction still requires the exact reference-experiment capability. Add non-default/failure CPU regressions, run focused static/config checks, then regenerate the current in-process service and HTTP reports. The reference-bearing HTTP trial is a separate real-service gate; the n=0 HTTP report must not certify it. No configuration field or operational default is added.

## R1 Windows extended-drive path containment (active 2026-09-23)

The [PM task](R1_PM_WINDOWS_EXTENDED_PATH_TASK.md) addresses a traced concurrent artifact-bootstrap false escape: Windows sometimes resolves the same drive-local project path as `\\?\D:\...` while the root is `D:\...`. Change only the comparison form in `src/image_correction/paths.py`; keep the original real path for use and preserve symlink/junction, foreign-drive, device-namespace and traversal rejection. Add equivalent-spelling and adversarial path tests plus concurrent bootstrap repeats. No configuration field changes; classify the namespace form as a safety invariant and complete the audit. Re-run the unchanged 85% full suite and Windows/Ubuntu CI before accepting the live-probe diff. No model/GPU/cloud activity is needed.

## R1 private FLUX ordered-reference live probe (active 2026-09-23)

The [bounded live task](R1_FLUX_MULTIREFERENCE_LIVE_TASK.md) follows the green CPU implementation and Windows/Ubuntu CI. Add `src/image_correction/flux2_reference_smoke.py` as an opt-in, project-local probe for the exact managed private FLUX.2 Klein GGUF native-mask adapter, with `tests/unit/test_flux2_reference_smoke.py` covering validation and teardown. Resolve the explicit private route/profile, verify the pinned local package, enforce its resource envelope, and run three same-seed single-call transient children using real role-distinct images: reference A, reference B, and ordered A+B. Preserve each raw candidate and input/output hash; separately record visual influence and quality without turning output variation alone into a capability claim. The parent must own/monitor each child, enforce configured RAM, VRAM and deadline bounds, reap it after success/failure, and check post-run GPU return. Windows Job ownership is the currently qualified probe mechanism; Linux GPU live probe fails before model setup until complete process containment is demonstrated. The script and profile remain offline; no secret, model download or cloud call is involved. Add validation/failure tests and a configuration audit. Keep old mask-only reports and production capability untouched. PM will update central STATUS/context after independent handoff.

## R1 cross-platform CI closure (active 2026-09-23)

Keep the private FLUX Linux live HTTP process-containment gate closed. Exercise the test-owned Windows fake-runner branches on Linux through a module-local platform surrogate while retaining the dedicated real Linux fail-closed and process-identity tests; never claim this simulation is Linux live qualification. The Gemini SQLite ledger's seven-process cold-start error was opaque in the first run and did not recur in diagnostic CI, so no runtime fix is justified yet. Retain bounded exception class/message evidence for recurrence, then implement only an evidence-backed, configured startup remedy without weakening the durable five-call ceiling, generation/identity checks or cancellation behavior. Any future ledger runtime task must use [the task template](AGENT_TASK_TEMPLATE.md), complete Configuration impact/audit and non-default/failure/concurrency tests before acceptance. Obtain fresh Windows/Ubuntu CI at the unchanged 85% branch threshold. No provider call, model, GPU or secret is needed.

## R1 FLUX ordered reference CPU milestone (reviewing 2026-09-23)

Implement [R1-FLUX-MULTIREF-CPU](R1_FLUX_MULTIREFERENCE_IMPLEMENTATION_TASK.md) against the exact pinned FLUX.2 Klein native-mask WeeLLM/Diffusers source inspected in [N018](../docs/note/N018-editor-reference-limits-and-evidence.md). Carry source, mask and every ordered reference through a versioned multipart contract and the FLUX backend's `image_reference` list. Reject mismatched hashes, roles, rights, sizes, geometry and unsupported runtime signatures before inference; never truncate references or filter an unknown runtime kwarg. Keep SDXL reference requests unsupported.

Validated soft/hard extra-reference and strict/warning policy are implemented in explicit route/local profiles. Normal capability discovery remains zero. A separately configured, exact-identity private-evaluation reference mode exposes a positive *experimental* capability solely for later real qualification, with a distinct capability ID and no production eligibility. Existing resource, queue, batch, deadline and unload constraints remain, with aggregate reference bytes/pixels and worker-frame validation. CPU tests cover ordered call-spy arguments, v1 rejection, strict/warning/hard boundaries, tamper/role/size failures, SDXL rejection, provenance replay and non-default configuration. Local full Windows and static gates pass; feature-diff Windows/Ubuntu CI, fresh reports and real image/reference trials remain mandatory before any positive live capability claim. No model download, live GPU/cloud inference or capability qualification occurred in this CPU task.

## Approved R1 production-reachability remediation

Approval status: explicitly authorized by the user on 2026-09-20 and resumed by the user on 2026-09-23. Execution state: `TESTING`. Sprint 5 and Sprint 6 remain `TESTING`; this remediation closes audited runtime reachability and configuration-consumption defects before any further quality claim.

- Build a durable asynchronous `correction-serve` composition root with SQLite WAL job/review/audit state, immutable artifacts, idempotency, optimistic concurrency, cancellation, restart recovery and bounded concurrent admission.
- Keep `CorrectionPipeline` atomic and single-editor. Add a configured coordinator above it for `single`, `ordered` and `capability_aware` policies. The approved C06 route is SDXL, then FLUX, then evaluation-only Gemini. A verified failure or unsupported result may advance; pass/review pauses for review; accept terminates; reject resumes without rerunning completed stages.
- Preserve Qwen-first planning with at most one repair. Evaluation-only Gemini planning may run only after the configured Qwen failure trigger and must produce both the complete requirement ledger and `AuditPlan`. Cloud attempt accounting follows the durable ledger: one logical planner and one logical image call, each with at most three safe transport attempts; ambiguous timeout/disconnect is charged and never retried.
- Bind schema 0.6 reference bundles in the production request path. Schema 0.5 never enables retrieval implicitly. Technical, rights, provenance, canvas and provider-identity failures remain non-overridable.
- Add independently deployable `sam3-serve` and `editor-serve --service-id` commands and replace empty installed smoke/replay hooks with real config-driven paths.
- Compose the concrete knowledge production service into `knowledge-serve`; make managed/external embedding selection operational, and test external compatibility through two real loopback processes rather than an in-process double.
- Reconcile ignored/duplicated configuration before release. PM owns configuration design approval and final profile integration; one scoped implementation owner at a time may edit shared settings under a pre-edit task brief and must return the mandatory row-by-row audit.
- Use independent jobs concurrently, compatible micro-batching per service and dynamic per-device scheduling. Do not co-reside incompatible heavy models on one constrained GPU. Release all owned workers/models/processes when queues drain.
- After CPU/static/configuration gates pass, generate ordinary and adversarial source images, run bounded local full-flow cases, and retain raw outputs. Sprint 5 closes only from a production-eligible Qwen-led local-editor result that passes automated checks plus PM and independent QA review. Gemini-only success proves orchestration but does not close Sprint 5.

Task briefs: [correction runtime](R1_CORRECTION_RUNTIME_TASK.md), [service and CLI](R1_SERVICE_CLI_TASK.md), and [knowledge production](R1_KNOWLEDGE_PRODUCTION_TASK.md).

Resume briefs: [Python runtime and coverage](R1_RESUME_RUNTIME_TASK.md) and [frontend Playwright](R1_RESUME_FRONTEND_TASK.md). The PM independently reviews both results, validates integrated configuration and performs real full-pipeline qualification after the deterministic gates pass.

After R1 acceptance, use the [real-image E2E brief](REAL_FLOW_E2E_TASK.md) for bounded service-level qualification and truthful case-by-case evidence; hard defects receive their own runtime task instead of being hidden in a test script.

### R1 route-reachability correction after green deterministic CI

The Windows/Ubuntu deterministic matrix passed in Actions run `35803745999` at commit `988533e`, but this is not R1 or Sprint 5 acceptance. The independent [route audit](R1_ROUTE_REACHABILITY_AUDIT_TASK.md) found that the durable composition and managed capability loader admit SDXL only, a single `editor.local` cannot describe SDXL and FLUX together, `CandidateCoordinator` rejects cloud routes, and the durable executor always uses the project-editor client. FLUX private reports do not grant normal production capability. The approved C06 SDXL -> FLUX -> evaluation-only Gemini route is therefore not reachable; prior failed C06 images remain negative evidence.

Repair in reviewed, configuration-audited slices without spending a cloud call during deterministic development:

1. Add an explicit per-named-service editor binding for managed/external `project_editor_v1` routes and bind endpoint, backend, model/package identity, evidence, transport limits and resource domain to the same service ID. Preserve existing SDXL-only profile behavior. FLUX may be admitted only through an exact private-evaluation capability/evidence contract that cannot advertise production eligibility or `pixel_exact`; if the current service cannot expose that safely, return a setup/unsupported result rather than minting normal capability.
2. Add a distinct Gemini route executor that uses the existing adapter and durable call ledger, exact destination-rights authorization, route-specific reviewed instruction-only/soft-guide capability and request-owned cancellation/cleanup. Cloud routes remain evaluation-only, with one approved logical image call remaining in the Sprint 5 budget; ambiguous outcomes are charged and do not retry or advance automatically. External OpenAI Images Edit remains outside the C06 route until explicitly configured and qualified.
3. Make route progression deterministic: missing/stale authorization pauses, confirmed pre-call unsupported may skip with an immutable zero-call record if policy permits, and ambiguous/provider-blocked/budget/rights/cleanup failures do not silently advance. Preserve provider provenance and approved support-mask diagnostics without claiming that soft guides are native masks. No raw candidate repair by source-pixel reinsertion.
4. Add exact three-route CPU contract/negative tests, per-route override/failure tests and concurrency/lifecycle checks, then rerun the Windows/Linux CI matrix. Only after those gates pass, run bounded live C06 local candidates and seek human naturalness review. Do not repeat Qwen embedding qualification or spend the remaining Gemini call merely to make a test pass.

The implementation owner must receive a new task brief with **Configuration impact** before runtime edits and return a row-by-row audit. The [named local editor routes](R1_LOCAL_EDITOR_ROUTES_TASK.md) and [candidate progression/evidence safety](R1_CANDIDATE_PROGRESS_TASK.md) were integrated and independently reviewed; PM fixed two P2 configuration defects and a request-deadline race. Commit `14b4532` passed all Windows/Ubuntu Python/frontend jobs in Actions run `35808703939`, closing only that deterministic baseline. The [private FLUX evaluation service](R1_PRIVATE_FLUX_EVAL_TASK.md) now has a local 2,219-pass/85.1005000961723%-coverage CPU handoff; [independent QA](R1_PRIVATE_FLUX_INDEPENDENT_QA_TASK.md) completed with one P2 correction-admission finding. Its old two-caller report is stale, and fresh GPU plus two-HTTP-caller qualification is required. A different GPT-6 Sol/high agent is implementing the [Gemini evaluation route](R1_GEMINI_ROUTE_TASK.md) without a paid call. PM owns the plan, profile approval, integration review and final status. None of these CPU results grants FLUX production eligibility, Gemini quality acceptance or Qwen-Image-2.1 capability.

Independent QA subsequently identified a P2 correction-admission defect: the two component FLUX reports would admit a durable candidate before the new HTTP route passes its own two-caller gate. The [HTTP qualification and correction-only gate](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md) is now in CPU implementation after Gemini's shared-file handoff. Keep private service startup possible for qualification but require a third current, route-bound HTTP report before correction composition can use FLUX; do not relabel an in-process report as HTTP evidence. The Gemini slice passed 218 focused CPU tests/static checks and is under separate [independent cloud/ledger QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md), with no paid call.

The Gemini independent QA completed with a P1 near-dispatch rights-expiry race and P2 concurrency-report second-read substitution and suppressed double SDK-close failure. The [Gemini QA-fix task](R1_GEMINI_QA_FIX_TASK.md) is active in non-overlapping files while the FLUX HTTP owner edits the shared correction gate. Recheck destination permission immediately before provider dispatch, bind the parsed report to the configured hash, and prevent a clean candidate when SDK cleanup is unverified; preserve the charged ledger attempt and raw evidence. No remaining paid call may be spent before these fixes and independent recheck.

### Agent assignment for future work

The user changed the model assignment policy on 2026-09-23. For newly delegated easy or medium tasks, use GPT-6 Luna; for hard tasks, use GPT-6 Sol. Select reasoning effort per task from its actual uncertainty, risk and acceptance depth, and record the chosen effort with a short reason; do not assume one effort for every task on a given model. Escalate a specific task to GPT-6 Astra only after Sol has attempted it and recorded concrete failure/blocker evidence. Historical GPT-5.6 task rows and evaluation artifacts retain their original model identity; already-running assignments without an explicit effort override are not relabelled. The PM handles short low-risk updates directly and records model, difficulty, effort, scope, Configuration impact and four-part handoff in every new delegated task.

- R1 resume: PM owns the plan, state, configuration audit and delivery. GPT-6 Luna may handle bounded coverage tests, frontend E2E setup or focused QA. GPT-6 Sol owns any hard runtime, concurrency, lifecycle, security or cross-service defect that remains after inspection. Independent review must remain independent of the implementation owner.
- Qwen-Image-2.1 and `pixel_exact`: GPT-6 Sol owns model-package compatibility, managed service/concurrency and exact-pixel contract changes; GPT-6 Luna may handle bounded profiles, fixtures, API contract tests and documentation. The PM coordinates candidate policy, evidence and final review.
- Sprint 6 remaining corpus/retrieval gates: GPT-6 Luna may prepare bounded source records, benchmark fixtures and curator workflows; GPT-6 Sol owns difficult provenance/rights, retrieval or external-provider integration defects. Human curator approval and live qualification are still required.
- GPT-6 Luna/medium completed the bounded [Sprint 6 corpus source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) without download, import or activation. The actual local corpus is zero. The user confirmed on 2026-09-23 that the target is 400 curator-facing catalog reference items, excluding supporting graph nodes, and the team will collect candidates from internet sources. Primary-source verification, per-asset rights screening, curator review and measured retrieval quality remain mandatory; no unsupported category quota is assigned.
- First, run the bounded [40-60-item catalog acquisition pilot](S6_CATALOG_ACQUISITION_PILOT_TASK.md) across all expanded domains, using direct official citations and separate fact/asset rights. PM reviews item identity, selectors, dedup and rights metadata before authorizing a bounded scale-up to 400. Draft candidate rows are not imported active records or retrieval-quality evidence.

The user explicitly resumed implementation on 2026-09-23. R1 runtime and frontend closure is active; new Qwen-Image-2.1/`pixel_exact` runtime assignments wait for the separate R1 baseline and their own configuration-impact briefs, not for another `start` command.

R1 CPU test stabilization discovered under the combined suite: `test_absolute_deadline_starts_before_planner_queue_wait` currently signals first-provider entry then sleeps, so hosted scheduling can finish the sleep before the second caller is admitted and make its 20 ms queue-wait assertion false. PM will make this test-only path deterministic with an explicit first-call release event and second-admission observation, retain the deadline/remaining-budget assertion, and verify focused repetitions plus the unchanged full coverage/static gates. **Configuration impact: none** because only a test fixture changes; production planner timeout, concurrency and cleanup settings remain unchanged. The separate artifact-bootstrap concurrency test passed ten focused repetitions after one aggregate timeout and is not being relaxed without a reproducible cause.

## Approved queued additions: pixel-exact output and Qwen-Image-2.1 validation

Approval status: product direction confirmed by the user on 2026-09-21 and execution authorized on 2026-09-23. Execution state: `PLANNING`; source/API/package re-verification may start at the next suitable Sol slot, while shared runtime edits wait for the R1 editor/HTTP gate and Gemini QA handoff. This does not wait for 400-item corpus completion or C06 human acceptance. This section extends the approved R1/Sprint 5/Sprint 6 plan; dependency installation, artifact acquisition, service startup, GPU work and provider calls must follow its explicit validation and resource gates.

### Objective and ordering

- Add Qwen-Image-2.1 as an additional real editor candidate for checking whether the correction pipeline produces a valid, natural result after the existing deterministic gates. It must not replace retained SDXL/FLUX/Gemini evidence or turn an evaluation result into a release claim.
- Stabilize the shared R1 editor/HTTP code and Gemini QA before changing this runtime path; independent source/API/package preflight may proceed sooner without touching shared code. Implement the Qwen route and the previously approved `pixel_exact` work as separate reviewed changes so baseline defects cannot be hidden by a new model.
- Candidate selection remains explicit and authorization-bound. A new reviewed evaluation policy may place Qwen-Image-2.1 after local FLUX and before paid Gemini, but the existing C06 authorization is not silently rewritten and no route is an implicit fallback.
- The Qwen Research License permits this selected path only for private non-commercial research/evaluation unless separate commercial rights are recorded. The WeeLLM repository's missing license text also keeps the managed route evaluation-only. It cannot close a production-eligibility gate under the current evidence.

### Immutable package and runtime identity

The Q21 package closure is an independent first step under [QWEN21_PACKAGE_CLOSURE_TASK.md](QWEN21_PACKAGE_CLOSURE_TASK.md): (1) pin and hash the selected official non-weight closure and community components, (2) acquire only small official metadata through the existing local-first bootstrap, (3) inspect bounded local GGUF/safetensors tensor headers and compare each name/shape against an explicit expected state contract, (4) reject the current ComfyUI encoder/VAE package if a proven WeeLLM/Diffusers conversion map is absent, and (5) test offline, path, integrity and malformed-header failures before the managed service route is enabled. This step does not alter FLUX editor code or install a new Qwen dependency set. Large component acquisition follows only after the exact loader closure is established; the Qwen service/full-flow gates below remain mandatory.

- Use official base `Qwen/Qwen-Image-2.1` revision `b3179ad355be050328e483a9dfdd9e60cd62adfa` for `model_index.json`, processor, scheduler and architecture configuration.
- Use `abenzerps/Qwen-Image-2.1-Uncensored-GGUF` revision `9413f0d899d055df39504a93561ca4671d11e3b6` only as the approved component source. The label `Uncensored` is repository naming; the model card describes an original-upstream quantization without an added safety checker, not a separately trained uncensored model.
- Select only `qwen-image-2.1-Q4_K_M.gguf` (`4,604,557,984` bytes, SHA-256 `833439e91bc1152d28f37aa198c7f6f4218b7de95754c2f7a318a2422ab4b2f8`), `text_encoders/qwen3vl_8b_int8_convrot.safetensors` (`9,350,798,360` bytes, SHA-256 `8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f`) and `vae/qwen_image_2.1_vae_bf16.safetensors` (`675,509,688` bytes, SHA-256 `bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9`). Do not acquire Q4_0 or the other quantizations.
- Pin WeeLLM revision `d833211e8f307282db2147dc2c9a92bf4363bf5b` for the first compatibility evaluation. Build an architecture-component package under `models/editors/qwen-image-2.1/`; a bare GGUF file is not a complete runnable model.
- Reuse the project `.venv` unless a documented dependency/ABI conflict proves isolation necessary. Every model, dependency, cache, temporary file, build artifact and output remains under the project root.

### Service and reference contract

- The [per-model/runtime reference-limit research](EDITOR_REFERENCE_LIMIT_RESEARCH_TASK.md) distinguishes official model/API limits, current project adapter consumption and live qualification. No current route has live-tested `n>0`; managed SDXL/FLUX currently reject extra references, Qwen is not implemented, Gemini's configured four extra references are not live-qualified and external caps are deployment-specific. The user chose to leave native SDXL inpainting explicitly `unsupported` for `n>0` and asked to verify FLUX.2 Klein. [Pinned-source FLUX audit](FLUX2_KLEIN_MULTIREF_SOURCE_AUDIT_TASK.md) found a same-call `image_reference` list path alongside source and mask in installed Diffusers/WeeLLM, but the project adapter omits it and the selected GGUF/reference count remains untested. The FLUX adapter/wire/config must be implemented and qualified before advertising a positive count; neither path may accept-and-ignore.
- To avoid invalidating expensive live FLUX reports twice, finish the HTTP safety/QA/CI gate, then implement and CPU-review the genuine FLUX ordered-reference path before generating its fresh native-mask, in-process and HTTP live qualification reports. Recompute all report source/config digests after the final adapter changes. This may move the reviewed three-route C06 run later than the earlier best-case estimate; the PM will report actual gate status rather than reuse old evidence.
- Add a managed `qwen_image_21_weellm` image-edit microservice with the same provider-neutral editor semantics as the existing service boundary. Its network facade must support the versioned multipart OpenAI Images Edit shape used for SGLang Diffusion and vLLM-Omni, without shared filesystem paths.
- The correction pipeline must call managed WeeLLM, external SGLang Diffusion, or external vLLM-Omni Qwen-Image-2.1 through the configured OpenAI-compatible Images Edit endpoint (`POST /v1/images/edits`), not through a managed-only private editor wire. The managed service must expose that endpoint; retain provider-specific runtime implementations and separately evidenced capabilities behind it. Source and each ordered reference are uploaded as image parts, and the response supplies the raw base64 candidate. Any SGLang-specific field or wire difference requires source inspection, an explicit adapter/profile and a live contract probe; do not silently assume it matches vLLM-Omni.
- Preserve separate provider profiles for managed WeeLLM, external SGLang Diffusion and external vLLM-Omni. Each profile binds exact runtime/model revisions, supported fields, output/canvas behavior, concurrency evidence and the number of images actually exercised. No provider is silently aliased to another.
- For every diffusion editor service, including external API deployments, advertised reference support must mean the exact ordered image bytes reach the real backend and the resulting edit demonstrably uses the intended reference content. Transport/HTTP success alone is insufficient. Never accept and silently ignore, drop, truncate, substitute or fake a reference; an unqualified capability must fail before compute with an explicit unsupported result. Whether all existing model families must gain multi-reference editing, rather than truthfully reject it, is pending the user's explicit choice.
- Keep the application contract ceiling of 64 references as a vendor-neutral safety bound, not a fixed per-request count. The user selects `n` references on each request and validated per-route configuration sets its hard and soft limits. Qwen-Image-2.1's ten total condition-image positions include the mandatory correction source, so its route can advertise at most nine additional references, and only as many as the selected runtime has actually qualified. The hard admission limit is `min(configured route hard maximum, application safety ceiling, model/runtime evidence, byte budget, pixel budget)`; other backends retain their own evidenced limits. Reject an over-hard-limit request explicitly rather than truncating, dropping or silently changing `n`.
- Research and record each model/variant/provider runtime's documented input-image maximum and its separately qualified effective maximum; unknown runtime capacity stays unsupported until tested. Expose a validated per-route **soft reference limit** and overflow mode (`strict` or `warning`) without hiding the evidenced hard maximum. If `n` exceeds the hard maximum, always return `unsupported`. If only the soft limit is exceeded, `strict` returns `unsupported`; `warning` emits a structured warning and executes with **all** `n` references unchanged, but only while `n` stays within the evidenced hard maximum and all byte/pixel/rights budgets. Below the soft limit, execute normally. Never treat warning mode as permission to drop or truncate images.
- A runtime limit counts all condition images. For example, a four-input vLLM-Omni qualification yields one source plus at most three additional references. Fifteen references are rejected unless a different future model and exact runtime evidence establish that capability.
- Preserve the ordered mapping `source`, then `reference 1..N`; prompt labels, hashes and roles must bind to that order. Reject duplicate identities, missing bytes, ambiguous role bindings, unsupported media, excessive aggregate pixels/bytes and any capability mismatch before model work.
- Start with semantic, instruction/multi-reference editing. Native mask, transparent RGBA, fixed/source canvas and `pixel_exact` are separate capabilities and remain disabled for this route until each has direct evidence.

### Concurrency, resources and lifecycle

- The managed service must use validated configuration for model/package paths, endpoint, device/GPU IDs, dtype, resolution, steps, guidance, seed, reference/image budgets, VRAM/RAM budgets, workers, batch/concurrency limits, deadlines and lifecycle. The development starting envelope remains the existing 6 GiB total VRAM and 16 GiB process-tree RAM profile, subject to the configurable lower/upper admission rules and live calibration.
- On one RTX 5070, prove either safe overlap or compatible micro-batching for at least two independent callers. A queue that accepts both and runs them strictly one after another does not pass. If the pinned WeeLLM/Diffusers path cannot batch distinct reference sets or overlap safely, report capacity rejection and keep the route disabled rather than claiming compliant concurrency.
- On multiple selected GPUs, assign independent compatible batches dynamically to one isolated worker per device. Do not split one edit across masks merely to occupy GPUs. SGLang/vLLM model sharding is an external advertised capability and needs separate topology evidence.
- Load on demand and unload/terminate immediately when the owned queue drains. Success, validation failure, timeout, cancellation, worker crash and test teardown must release child processes, file handles, RAM, pinned memory and GPU allocations.

### Pixel-exact extension

- Implement two explicit strategies: `native_only` and `deterministic_composite`. Never silently fall back between them.
- Canonicalize the source after EXIF handling to RGBA8 and produce a lossless PNG. Exact acceptance requires zero decoded-pixel mismatch outside the final approved binary support mask.
- `native_only` retains the backend candidate as the final candidate and is enabled only for an exact runtime/model/topology that passes the strict test. Qwen-Image-2.1 does not receive this claim from editing quality, mask support or HTTP success.
- `deterministic_composite` retains the raw backend candidate separately, composites only inside the approved support mask and records source, mask, raw and final hashes. Source-pixel reuse is permitted only through this user-selected, provenance-visible strategy; it remains forbidden as a hidden repair that conceals backend leakage.
- Wrong canvas, implicit crop/resize, missing provenance or any outside-mask mismatch fails. Empty mask is a verified no-op; a full/global mask is unsupported because no protected outside region remains.

### Validation and release gates

- CPU/contract tests cover immutable manifests and complete package closure, local-first acquisition, hash/size/license failures, offline startup, ordered multi-reference transport, all configured limits, unsupported field rejection, request cancellation and full cleanup.
- Bounded Windows/RTX 5070 qualification progresses through total input counts `1, 2, 4, 8, 10` rather than jumping to the maximum. It records raw candidates, latency, disk activity, process-tree RAM, board VRAM, teardown and whether output quality degrades with more references.
- Real-image cases cover single-source correction, person/product identity, uniform/component transfer, multi-object composition, food, landmark/context references, mixed aspect ratios, alpha input, duplicate/conflicting references, prompt ordering, fine text, protected regions and adversarial oversized/malformed inputs.
- Multi-reference live cases must vary one reference at a time while holding the source/prompt/other inputs fixed, verify ordered identity and the expected output dependency, and record when the backend ignores or confuses a reference. Repeat this for each advertised managed or external API profile and tested `n`; an API that merely forwards bytes without demonstrated model use cannot advertise that `n` as qualified.
- The Qwen-Image-2.1 route must be tested through the **complete real durable workflow**, not only package loading, an editor smoke or HTTP 200: original prompt and generated source image (optional enhanced prompt) → Qwen-first requirement planning → reviewed ledger and applicable explicit/frozen references with rights → SAM support where needed → durable candidate authorization → actual Qwen editing service → unchanged raw candidate/provenance → technical and visual verification → human naturalness review. Include no-reference and progressive multi-reference runs plus wrong rights, unsupported capabilities, provider failure, cancellation/restart, concurrent requests and teardown. Record pass/fail/review per case; a failed canvas or preservation gate remains a failure even if the image looks natural. If the first Qwen VLM/planner stage fails, separately label any human-reviewed frozen-plan downstream continuation and do not count it as an automatically successful full workflow. CPU doubles prove contracts only and never replace real model flow evidence.
- Before Qwen-Image-2.1 weights or service are ready, execute one new, bounded, genuine correction E2E through the existing Qwen-first planner and currently qualified local editor route. This is an urgent orchestration diagnostic, not a substitute for later Qwen-Image-2.1 E2E. Record the exact terminal state and first failing gate even if no image passes; do not relabel a planner safe stop, HTTP acceptance or editor smoke as full-flow success. Reuse neither failed C06 plan nor stale editor evidence. Windows Job ownership, fresh route evidence and immutable Gemini-ledger accounting must pass before the run; no paid image call is implied.
- The one-call Gemini Flash-Lite planner fallback evaluation additionally requires deployment **and exact-request** cloud consent, unchanged cumulative-ledger identity, one physical attempt and local-SDXL-only candidate routing. Independent QA found the request-level planner consent gate missing despite profile-level validation. Complete [the request-bound gate and regression task](R1_PLANNER_REQUEST_CLOUD_CONSENT_TASK.md) before any paid planner dispatch; do not bypass it for schedule pressure.
- Current 2026-09-23 evidence supersedes that pre-call gate: request-level consent is fixed/independently QA-checked and three newly approved planner slots were used in separately labelled Qwen-first matched prompt/image jobs, each one physical Gemini fallback and each a safe planning stop. The last two surfaced HTTP 400, including after removing Gemini 3-unsupported `candidate_count`; planner ledger is now **6/6 failed**, image ledger **4/5 completed**. No reviewed plan, SAM call, raw editor candidate or human-approved edit exists. The user rejected a constructed mismatched source/target pair for E2E; only a true matching generation prompt and image may be used. Preserve this evidence, diagnose HTTP 400 offline first, and request renewed planner authorization before any further paid generation. Do not silently switch to the remaining image-edit call or relabel a no-op/HTTP 202 as full-flow completion.
- At least two independent requests must prove non-sequential execution or compatible batching. External SGLang and vLLM-Omni profiles repeat protocol, reference-limit, concurrency and topology qualification instead of inheriting WeeLLM evidence.
- Automated requirement/preservation verification and PM plus independent human naturalness review are both required. A useful Qwen candidate may demonstrate orchestration and quality, but under the current licenses it remains private evaluation evidence and cannot by itself close the production release gate.
- The `pixel_exact` matrix uses real raster images for native and deterministic-composite paths and requires zero outside-mask mismatch, valid hashes/provenance, no seam/halo/distortion, human naturalness approval and complete cleanup.

### Configuration impact

- Planning/documentation only in this change; the queued runtime work must first close R1 and issue its own pre-edit configuration-impact brief.
- The future runtime task must add explicit model/package identity, project-local component paths, provider/deployment mode, OpenAI Images Edit endpoint/profile, reference/image budgets, inference controls, resource topology, concurrency/deadline/lifecycle settings and `pixel_exact` strategy/evidence settings to validated schema and example profiles.
- Every future operational field requires a non-default override or failure test and a row in the applicable configuration audit. Unpinned Git dependencies, hidden model downloads, ignored reference limits and unclassified literals block handoff.

Research basis: [N016](../docs/note/N016-qwen-image-2-1-weellm-service-planning.md).

Queued runtime briefs: [Qwen-Image-2.1 editor](QWEN21_EDITOR_TASK.md) and [pixel-exact preservation](PIXEL_EXACT_TASK.md). The [Qwen source/package preflight](QWEN21_PREFLIGHT_TASK.md) has completed read-only; a bounded [ordered reference-byte wire design](QWEN21_WIRE_DESIGN_TASK.md) proceeds in parallel with R1 closeout without editing shared code. Runtime edits still require a precise Configuration impact amendment after the shared R1 editor/HTTP path stabilizes and fresh installed-source verification. Neither corpus completion nor human C06 acceptance is a prerequisite for the independent Qwen design lane.

This is a detailed starting roadmap for the coding agent, not completed implementation. Before code changes, adapt it to the actual repository after requirements analysis, clarification, code inspection and necessary research. Keep [status](STATUS.md), [research index](../docs/note/README.md), and [implementation notes](../implementation-notes.md) current.

## Confirmed discovery context for the next implementation command

- Upstream is a separate generation service. The correction request requires the original prompt and generated image; the enhanced prompt is optional and non-authoritative.
- Prompt representations may be natural language, tags, JSON, XML or another caption format. Preserve raw data and add safe parsing diagnostics/source locators.
- Qwen VLM, SAM 3, embedding and editor are provider-neutral service boundaries. Each stage may use a project-managed process or any explicitly configured compatible external service; localhost/self-deployment is not required. Managed artifacts remain under this project root, external infrastructure remains externally owned, and both modes use the same versioned wire contract without shared paths or silent fallback.
- Development target: Windows 11, 32 GB RAM and one RTX 5070 with 8 GB VRAM. Deployment target currently described: one H200 GPU.
- Preservation is user-selectable and includes strict `pixel_exact`; unsupported backends must fail or request review honestly.
- The local editor and embedding model are evaluation decisions, not approved selections. See [N003](../docs/note/N003-reference-knowledge-architecture.md), [N004](../docs/note/N004-service-runtime-and-quality-gates.md) and the [project snapshot](PROJECT_CONTEXT.md).
- Do not start code, install dependencies or download models until the user gives the implementation command.

## Approved Sprint 1: Foundation and Contracts

Approval status: approved by the user on 2026-09-11. Execution status: complete and delivered. State path: `PLANNING` to `IMPLEMENTING` to `TESTING` to `REVIEWING` to `READY TO RELEASE` to `PLANNING` for the next sprint.

### Sprint objective

Build the safe, CPU-testable foundation that accepts and validates a correction request, owns every project artifact, represents reference applicability, discovers service capabilities and reports truthful states. Sprint 1 does not download or run Qwen, SAM 3, an embedding model, Gemini or a local editor.

### Work packages and ownership

| Work package | Primary role | Required result |
|---|---|---|
| S1-01 repository and environment bootstrap | Developer + DevOps | Python package/service layout; project-local virtual environment strategy; validated cache/temp/wheel/build/model/run roots. |
| S1-02 request and prompt contracts | BA + Developer | `CorrectionRequest`, exact raw prompt preservation, optional enhanced prompt, safe multi-format prompt representation and a reviewed wire 0.5 compatibility/migration strategy. |
| S1-03 reference foundation | AI Engineer + BA | Typed reference/assertion/binding/rights records and deterministic three-state applicability gates without an embedding dependency. |
| S1-04 service and capability contracts | Developer + AI Engineer | Liveness, readiness, service-info, immutable model/runtime evidence, deadlines, idempotency and error taxonomy. |
| S1-05 orchestrator state and resource lifecycle | Developer + DevOps | State machine, artifact ownership, capability gating, one-worker CPU queue, explicit result paths and unload/stop-on-idle resource ownership. |
| S1-06 security and secret loading | Developer + DevOps + QA | Opaque project-local secret-file loader contract, least-privilege service access, redacted errors/logs and failure tests. |
| S1-07 verification and handoff | QA + PM | CPU tests, documentation, decision log, project snapshot and release evidence. |

### Required modules and interfaces

Map names to the created package during implementation; do not create empty production stubs merely to match these suggestions.

- Configuration and project-root discovery with symlink/junction-aware containment checks.
- Artifact registry for `.cache/`, `.tmp/`, `wheelhouse/`, `build/`, `models/`, `runs/` and service-local environments.
- `CorrectionRequest`, policy, prompt record/envelope, registry IDs and canonical source-image metadata.
- Reference concepts, typed edges, assertions, immutable versions, rights actions, bindings and default-deny transfer rules.
- Provider-neutral service-info and domain capability records.
- Orchestrator state transition validator, bounded task queue and result status model.
- Resource manager that starts/loads project services on demand, tracks leases/in-flight work and unloads/stops owned models, workers and servers when the queue drains.
- Secret path configuration and Python-only runtime loader described in [the secret policy](../.secrets/README.md).

### Secret handling within Sprint 1

The user creates the actual files locally; agents and shell tools must never open or display their contents:

```text
<project_root>/.secrets/huggingface.token
<project_root>/.secrets/gemini.api-key
```

Only a Python component reads the appropriate file at runtime. The authorized model-bootstrap component receives the Hugging Face token only while acquiring a gated snapshot; normal SAM inference uses the completed project-local snapshot with `local_files_only` and does not receive that token. The Gemini adapter receives only the Gemini key when an authorized cloud operation runs. The loader passes the Hugging Face value directly through supported `token=` arguments and the Gemini value directly to `genai.Client(api_key=...)`. It must not call a login flow that persists the Hugging Face token into a global cache or Git credential store. It must not export either value globally, include it in exceptions, logs, traces, manifests, command lines, subprocess arguments or object representations.

The secret directory and files are Git-ignored. Configuration stores only validated project-local paths. Tests use dummy values in test-owned project-local temporary files and never inspect the user's real secret files. Missing, empty, unreadable or over-permissioned files fail with a redacted configuration error.

### Acceptance criteria

- The implementation runs only through a confirmed project virtual environment and declares real dependencies without using system/user site-packages.
- Every environment, model, cache, temporary, wheel, build, secret-path and output location is contained under the resolved project root; traversal and symlink/junction escapes fail.
- Mandatory original prompt and generated-image metadata validate; optional enhanced prompt remains non-authoritative.
- Natural-language, tag, JSON, XML and opaque caption strings remain lossless. Malformed structured input and disabled XML external entities produce deterministic diagnostics.
- A reference with a false mandatory applicability fact is rejected; an unknown mandatory fact returns review. Similarity cannot bypass this gate.
- Reference transfer is default-deny and rights are evaluated per action.
- Service liveness, readiness, capability and quality evidence are distinct. Missing capability returns `unsupported` or review without a production mock.
- The orchestrator state machine, bounded one-worker queue, ownership and failure paths pass CPU tests.
- Success, failure, timeout, cancellation and test teardown release all project-owned CPU workers, RAM-heavy model objects, GPU leases and service processes. Default configuration keeps no warm pool; any future warm residency requires explicit user approval, bounded resource budgets and an idle timeout.
- Secret contents never appear in test output, logs, exception text, snapshots, Git diff or the release manifest. Tests prove redaction with dummy secrets.
- Default tests perform no network call, model download, GPU inference or paid Gemini request.
- Documentation, implementation notes, status and the project snapshot are updated; AGENTS.md and CLAUDE.md remain byte-identical.

### Explicitly out of Sprint 1

- Downloading or live-serving the Qwen GGUF/projector pair.
- Live SAM 3 loading or segmentation.
- Selecting or building the embedding index/model.
- Selecting, running or benchmarking a local editor.
- Calling Gemini with the real key.
- RTX 5070 or H200 quality/performance claims.

### Sprint handoff

- **Current status:** Sprint 1 Foundation and Contracts is implemented, CPU-tested and delivered.
- **What was already done:** Environment/bootstrap, contracts, prompt/reference models, path/secret/resource controls, service/API/state foundation, dependency evidence and CPU QA are complete.
- **What the next agent must do:** Use the project snapshot and Sprint 1 test report to plan the next user-authorized sprint without assuming AI runtime readiness.
- **What must not be repeated:** Do not redo foundation contracts, read real secret files, install globally, write outside the project, download models without policy, leave owned processes/models idle or replace missing AI adapters with success-shaped mocks.

## Approved Sprint 2: Local Qwen Vision Audit Service

Approval status: baseline and implementation authorized by the user on 2026-09-11, including controlled project-local downloads and bounded RTX 5070 live smoke. Execution status: delivered in implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805`; project state returned to `PLANNING`. Immutable revisions/hashes, the Windows runtime, image-bearing transport, a minimal validated AuditPlan, stop-on-idle behavior and independent local QA passed; Linux/H200 live and broad human-reviewed quality remain separate gates. See [N006](../docs/note/N006-qwen35-2b-gguf-service-planning.md).

### Sprint objective

Implement a complete, production-oriented Qwen3.5-2B GGUF vision audit service and application adapter. It must render the V06 audit prompt, transmit the generated source image as real multimodal input, validate a full `AuditPlan`, expose truthful capability evidence, handle bounded structural repair, and stop all owned server/RAM/VRAM resources when idle. Sprint 2 must not implement SAM, retrieval embeddings or either editor.

### Approved baseline decisions

- Model baseline: non-MTP `unsloth/Qwen3.5-2B-GGUF`, `Qwen3.5-2B-UD-Q2_K_XL.gguf`, with `mmproj-F16.gguf` from immutable revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`; local size/hash verification passed.
- Runtime baseline: official llama.cpp b10883/`91f6a6cf361385700bbe15981f0f39909df77498`, stored or built below the project root and bound only to loopback in managed mode. Windows release artifacts are verified; Linux source-build support is implemented but not live-run.
- Transport: pinned `openai` Python client using an explicit validated loopback `base_url`; Chat Completions is the compatibility baseline until the selected server proves another supported contract.
- Stage scope: implement `audit_plan` plus at most one unambiguous `schema_repair` call sharing the existing extra-call budget. Reuse-ready transport is required; edited-image verification remains a later sprint.
- Dev execution: one worker, full 25-layer GPU offload, GPU projector, reasoning disabled and 1,024 image tokens on the RTX 5070 8 GB profile. CPU/projector fallback is explicit. No simultaneous SAM/editor residency; the process terminates when the owned task ends.
- Global platform invariant: all shared project code/contracts support Windows and Linux. Sprint 2 provides platform-aware native runtime manifests, Windows and Linux configuration/smoke entrypoints and CPU CI on both operating systems; only Windows/RTX 5070 live evidence is available in the current host.

### Work packages and agent assignments

| Work package | Primary role | Required result |
|---|---|---|
| S3-00 cross-service concurrency contract and Qwen retrofit | Architect + Developer + QA | Common bounded-concurrency evidence contract; Qwen parallel slots, shared lifecycle leases and concurrent-request tests/live gate. No service may claim compliance from queue acceptance followed by strict serialization. |
| S2-01 decision closure and version pinning | PM + AI Engineer | User decisions recorded; immutable model/projector/runtime/library revisions, hashes, licenses and compatibility evidence selected. |
| S2-02 dependency and artifact profiles | DevOps + Developer | Separate pinned Qwen/client profile, project-local wheel/runtime staging, complete artifact manifest and atomic bootstrap with lock/recovery. |
| S2-03 AuditPlan domain contracts | BA + Developer | Deeply immutable typed AuditPlan models and cross-field validators for sources, IDs, dependency graphs, observation/visibility, regions, edits, policy and references. |
| S2-04 prompt rendering and input manifest | BA + AI Engineer | Deterministic V06 renderer, exact original-prompt authority, safe JSON embedding, ordered source/reference images, hashes and bounded context accounting. |
| S2-05 OpenAI-compatible Qwen client | Developer | Explicit local-only endpoint, image data transfer, model identity binding, finite timeout/output/retry budgets, raw-response ownership and redacted failures. |
| S2-06 llama.cpp service supervisor | DevOps + Developer | Project-local executable/model paths, loopback launch, readiness probe, process ownership, crash/timeout/cancel handling and stop-on-idle teardown. |
| S2-07 response validation and repair | Developer + AI Engineer | Strict JSON extraction, truncation/finish-state handling, one bounded structural repair, semantic validation and honest review/unsupported/failure outcomes. |
| S2-08 CPU contract and adversarial QA | QA | No-network fake-transport tests for prompt injection, malformed/truncated JSON, invented IDs, cycles, policy escalation, retry/idempotency and cleanup. |
| S2-09 optional live vision smoke | AI Engineer + QA | If authorized, real paired-artifact image-dependence, no-op/negation/count/relation/missing-object/ambiguity tests plus RAM/VRAM and lifecycle evidence. |
| S2-10 documentation and Git delivery | PM + QA | Research/API note, setup/smoke instructions, truthful test report, snapshot/status, manifest, review, commit and normal `origin/main` push. |

### Planned modules and interfaces

- Add a reusable concurrent admission/batching/worker primitive and concurrency evidence fields shared by Qwen, SAM and later embedding/editor services. Record admission limit, batch size/window, active work, queue depth, worker/device ownership, overload result and measured overlap.
- Retrofit Qwen configuration from the current hard-coded one slot/request to bounded configurable concurrency. Share one owned llama-server through reference-counted leases while requests are active, pass concurrent calls to verified llama.cpp parallel slots, and stop only after the last in-flight request completes and the queue drains.
- Add `src/image_correction/audit_plan.py` for strict domain models and deterministic cross-field validation. Do not trust model-supplied paths, permissions, mandatory flags or provider settings.
- Add `src/image_correction/vlm_prompts.py` for versioned V06 template loading/rendering, prompt-template hashes, JSON-safe substitutions and context-budget accounting.
- Add `src/image_correction/qwen_client.py` for the OpenAI-compatible request/response adapter, explicit local endpoint validation, image encoding, deadlines, bounded retries and finish-state inspection.
- Add `src/image_correction/qwen_service.py` for owned llama.cpp process configuration, start/readiness/stop behavior and capability evidence.
- Add `src/image_correction/model_artifacts.py` for immutable repository/revision/file/hash manifests, download policy, staging locks, interrupted-download cleanup and atomic promotion.
- Extend configuration with separate artifact repository/revision/files, runtime executable/build identity, loopback host/port, context/output/image budgets, retry/deadline settings, GPU layers/device choice and explicit CPU fallback.
- Add platform-aware runtime selection for Windows/Linux, x86-64 architecture and CUDA/CPU variants; reject a runtime bundle selected for another operating system or accelerator.
- Extend CLI with read-only artifact/service doctor checks and explicit bootstrap/live-smoke commands. Bootstrap and smoke must never run as side effects of import, ordinary tests or the existing doctor.
- Add CPU unit/contract/integration tests plus a separately labelled user-run GPU smoke script and report.

### Control flow

1. Validate the Sprint 1 `CorrectionRequest`, prompt envelopes, policy and reference bindings.
2. Resolve a complete, hash-verified local model/projector/runtime manifest; otherwise return setup-required without starting the server.
3. Acquire the owned Qwen service lease and start llama-server on the configured loopback endpoint only.
4. Verify liveness, readiness, expected model/runtime revisions and multimodal capability evidence.
5. Render only VLM base + audit supplement + minimal schema/data; attach SOURCE and the approved reference subset with an ordered image manifest.
6. Call the local endpoint with finite deadline, output-token limit and zero automatic semantic retry.
7. Retain the raw private response under the owning run, parse strict JSON and validate AuditPlan structure plus cross-field semantics.
8. If and only if the failure is unambiguous structure and budget remains, perform one schema-repair call; otherwise return review/failure without inventing data.
9. Register redacted result/provenance artifacts, release the lease and confirm llama-server terminates when no work remains.

### Acceptance criteria

- Exact model, projector, llama.cpp and Python dependency revisions/hashes are recorded; readiness fails on a missing, mixed, changed or incomplete artifact set.
- All environments, executables, models, caches, staging, temp, logs and run outputs remain below the project root. No global installer/cache/login is used.
- The client cannot omit or redirect the local base URL, follow a redirect to another origin, submit a remote image URL, silently change model alias or retry an unknown completion unsafely.
- The source image reaches the model with the matching projector. When live smoke is authorized, the same question over materially different images produces image-dependent evidence.
- AuditPlan covers entity, attribute, count, identity, relation, event, global and negative requirements without making enhanced-only details mandatory.
- Validators reject invented source spans/IDs/references, cycles, invalid regions, edits without violated requirements, absent-object SAM queries, unauthorized placement/global/pose changes and hidden no-op edits.
- JSON extraction rejects prose/fences/multiple objects, non-finite values, oversized/truncated output and unsupported finish states. Repair occurs at most once and cannot change semantic meaning.
- Success, invalid output, server crash, timeout, cancellation and test teardown all stop the owned service and release RAM/VRAM. No warm pool is enabled.
- Default suite is CPU-bounded and network/model-free. Live model/GPU evidence is reported separately and never inferred from mocks.
- Documentation, notes, status, snapshot, synchronized AGENTS/CLAUDE validation, manifest and Git delivery evidence are current.

### Planned test matrix

| Category | Minimum cases | Evidence label |
|---|---|---|
| Contract/unit | All AuditPlan variants, valid no-op/edit/review, duplicate/unknown IDs, source-span mismatch, graph cycles, geometry/policy conflicts. | CPU unit |
| Transport | Exact URL/model/image order, base64 image payload, no redirects, timeout, connection error, retry/unknown-completion behavior, response-size bound. | CPU contract with fake transport |
| Service lifecycle | Start only on lease, readiness mismatch, crash, timeout, cancellation, concurrent requests, queue drain and forced teardown. | CPU process-double/integration |
| Bootstrap | Download disabled, anonymous/auth-required policy, expected hashes, partial/mixed revision, lock contention, interrupted staging and atomic promotion. | CPU mocked download; no model claim |
| Prompt/security | Arbitrary caption formats, multilingual spans, prompt injection in image/reference text, redacted logs/errors and context overflow without silent truncation. | CPU prompt/security regression |
| Live vision, if authorized | Two-image dependence, projector mismatch failure, no-op, attribute violation, negation, count, relation, missing object and ambiguous/occluded content. | GPU live + human review |
| Resource measurement, if authorized | Peak process RAM/VRAM, startup/shutdown, tokens/second, timeout/cancel cleanup on one RTX 5070. | Dev GPU performance observation |

### Explicitly out of Sprint 2

- SAM 3 download/inference or mask composition.
- Embedding model/index selection and reference-corpus construction.
- Gemini or local editor calls and any edited-image quality claim.
- Full `VERIFY_V06` acceptance of edited candidates.
- H200 throughput/SLA or multi-GPU live claims.
- Linux/H200 live success claims without an actual Linux/H200 run; Linux CPU CI and user-run smoke support remain required.
- Fine-tuning/training and automatic cloud fallback.

### Risks and stop conditions

- Do not download until the user accepts the artifact publisher/variant and live scope. Do not use the Hugging Face token for a public artifact unless authentication is actually required and authorized.
- Stop if the exact projector pairing, artifact license/provenance, hash, local cache containment or llama.cpp multimodal support cannot be verified.
- A 2-bit VLM may not meet audit precision. Keep quality as an explicit live gate and propose a higher quantization/model only with evidence and user approval; never substitute silently.
- Long prompts/references may exceed the measured context budget. Return review or use a validated coverage-preserving grouping strategy; never truncate obligations silently.
- The same small VLM is not independent verification. Sprint 2 validates audit capability only.

### Sprint 2 handoff contract

- **Current status:** Sprint 2 implementation and its bounded Ubuntu mypy hotfix are delivered with green Windows/Ubuntu CI.
- **What was already done:** Every planned code package and command is implemented. Image-dependence and one minimal no-op AuditPlan passed on the RTX 5070 with measured teardown; Windows CI also passed every step.
- **What the next agent must do:** Treat the delivered Sprint 2 evidence as historical context and continue only from the current project snapshot after explicit user authorization.
- **What must not be repeated:** Do not redownload artifacts, rerun the known automatic-reasoning CUDA failure, read credentials, call Gemini, rebuild Sprint 1 or infer Linux/H200/broad semantic quality from Windows smoke evidence.

### Post-delivery CI portability hotfix

Purpose: repair the Ubuntu static-analysis failure observed in GitHub Actions run `34629159276` without changing runtime behavior. The Linux mypy environment correctly rejects direct `ctypes.windll` attribute access even though the function has an `os.name == "nt"` runtime guard.

Affected scope: replace direct Windows-loader access in `qwen_smoke.py` with a capability-checked lookup, add a unit failure-path case for an unavailable Windows loader, run all local CPU/static gates, update status/evidence, push normally and observe both matrix jobs. Acceptance passed in hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` and Actions run `34629947969`; no model, GPU, credential file or cloud provider was needed.

## Proposed Sprint 3: SAM 3 Segmentation and Edit-Support Service

Approval status: approved by the user on 2026-09-12, including gated-model acquisition, bounded RTX 5070 live tests, external service support, concurrent request handling and conservative instance selection. Current state: `DONE`; implementation, review, Windows live gates, Git delivery and Windows/Ubuntu CPU CI pass. Research evidence: [N007](../docs/note/N007-sprint3-sam3-transformers-planning.md).

### Sprint objective

Implement a production-oriented image concept-segmentation service using Hugging Face Transformers `Sam3Model` and `Sam3Processor`. It must convert validated AuditPlan region requests into original-canvas instance masks and deterministic edit-support artifacts, preserve ambiguity/review paths, reuse image features safely within one job and release every owned CPU/RAM/VRAM/service resource immediately after work completes.

Sprint 3 establishes grounding and support geometry. It does not perform generative editing, retrieval embedding, Qwen planner replacement, edited-image verification, video tracking or training.

### Proposed technical baseline

- Model repository: gated `facebook/sam3`, planning-time revision `3c879f39826c281e95690f02c7821c4de09afae7`; reverify immediately before download and pin the complete Transformers-compatible file set.
- Weight format: `model.safetensors` plus exact config/processor/tokenizer/license files. Exclude the separate native `sam3.pt` because the required backend is Transformers and duplicate weights waste storage.
- Environment: use the existing root `.venv` while the exact dependency resolver and ABI checks pass, as requested by the user to avoid duplicate packages. Keep a separate SAM dependency profile and platform wheel evidence, but split to `services/sam3/.venv` only if a real conflict is demonstrated. All cache, temp, wheelhouse and build outputs remain under the project root.
- Candidate versions for compatibility testing: Python 3.12, Transformers 5.17.0, PyTorch 2.14.0 and TorchVision 0.29.0. Final manifests must distinguish Windows/Linux and CPU/CUDA wheels and record their actual sources/hashes.
- Initial correctness profile: 1008-pixel processor/model configuration, eager `torch.inference_mode()`, SDPA, batch size one, BF16 candidate on RTX 5070/H200, configurable FP16/FP32 fallback and no default `torch.compile` or custom-resolution optimization.
- Query surface: text concepts, positive boxes, negative boxes and documented text/box combinations. Point prompts, native predictor APIs, tracker/video APIs and generic pipeline substitution are excluded.
- Output surface: original-canvas binary instance masks, absolute/normalized XYXY boxes, scores, stable candidate/query IDs, model/processor/config provenance and lossless application-owned mask artifacts.

These are proposals, not tested pins. User approval and installed/live evidence are required before they become runtime claims.

### Work packages and agent assignments

| Work package | Primary role | Required result |
|---|---|---|
| S3-01 decision, license and immutable pins | PM + AI Engineer | User decisions recorded; gated access verified without exposing the token; model revision/files/license and exact candidate dependency sources approved. |
| S3-02 isolated service environment and bootstrap | DevOps + Developer | Dedicated project-local environment/cache/temp/wheel/build layout; platform-specific dependency manifests; gated atomic snapshot acquisition and offline verification. |
| S3-03 segmentation request/result contracts | BA + Developer | Strict image/query/candidate/mask/provenance schemas with bounded sizes, stable IDs, canonical coordinates and no model-owned paths or permissions. |
| S3-04 Transformers SAM adapter | AI Engineer + Developer | Real `Sam3Model`/`Sam3Processor` loading, dtype/device handling, text/box/combined prompts, inference mode, official postprocessing and explicit failures. |
| S3-05 geometry, instance selection and edit support | Developer + BA | Normalized-to-pixel conversion, original-canvas masks, one/all ambiguity handling, host intersection, placement/global support and protected-region conflict gates. |
| S3-06 managed/external service boundary | Developer + DevOps | Versioned local worker lifecycle and HTTPS remote client using the same protocol without shared-path assumptions or public fallback. |
| S3-07 feature reuse and scheduling | AI Engineer + Developer | Job-scoped `Sam3VisionEncoderOutput` reuse, deterministic cache keys/invalidation, concurrent admission, compatible dynamic micro-batching and one/multi-GPU worker dispatch. |
| S3-08 CPU contract/adversarial QA | QA | Network/model-free tests for contracts, geometry, masks, ambiguity, cache, policy, malformed results, timeouts, cancellation and cleanup on Windows/Linux. |
| S3-09 bounded RTX 5070 live evaluation | AI Engineer + QA | If approved: real text/box/combined/no-detection/multi-instance runs, cached parity, RAM/VRAM/timing evidence and verified teardown. |
| S3-10 documentation, review and Git delivery | PM + QA | Updated notes/config/setup/test evidence/snapshot, independent review, secret/artifact staging audit, normal push and observed dual-platform CI. |

### Planned modules and interfaces

- Extend `model_artifacts.py` or add a SAM-specific manifest adapter for exact gated Hugging Face snapshots. Bootstrap may load the project token through `SecretLoader` only when access requires it; ordinary service startup is offline-only.
- Add `sam3_contracts.py` for bounded service requests/results, query types, candidate IDs and backend provenance. Reject arbitrary file paths, URLs, dtypes, devices and output destinations from callers/model output.
- Add `geometry.py` and/or `masking.py` for canonical source-normalized XYXY to half-open pixel XYXY conversion, binary-mask validation, intersections/unions/halos and protected-region conflicts.
- Add `sam3_adapter.py` for the installed Transformers boundary. Move tensors without converting integer token/label tensors to floating point; validate structured vision features and postprocessor results explicitly.
- Add `sam3_service.py` for concurrent admission, bounded backpressure, compatible dynamic micro-batching, job-scoped features and request-scoped deadlines. The lightweight parent uses a transient process-backed compute adapter: start one child for an eligible batch/generation, use the shared model once for siblings, then stop, kill if necessary and reap it immediately after the batch/drain. A single 8 GB GPU batches compatible work rather than serially processing calls; configured multi-GPU supervisors execute independent batches in parallel. No warm idle model pool is enabled.
- Add a versioned bounded internal worker protocol and cross-platform supervisor. The parent launches the exact project `.venv` interpreter with project-local cache/temp/JIT paths and offline model settings. Windows requires an owned kill-on-close Job Object; Linux requires a parent-death/process-group guard. OOM, corrupt IPC, timeout and crash invalidate the worker generation. Preserve the owned handle until exit/reaping is proven.
- Add `sam3_client.py` for external HTTPS deployment using binary image upload plus versioned JSON metadata and bounded lossless mask payloads, zero unsafe retry and no public/provider fallback.
- Add `sam3_smoke.py` and CLI commands such as `sam3-bootstrap` and `sam3-live-smoke`; names remain provisional until implementation inspection confirms the cleanest integration.
- Extend validated configs with deployment mode, artifact revision/path, endpoint/credential path, device/GPU IDs, dtype, attention backend, resolution, thresholds, query/batch budgets, deadlines, cache policy and output root.

### Request-to-mask control flow

1. Accept only a validated source image identity/hash/size plus trusted AuditPlan region/query IDs and policy.
2. Resolve an exact offline snapshot and compatible service environment; otherwise return setup-required without starting a worker.
3. Start/load one owned SAM worker on the configured device and verify actual model/processor/runtime identity.
4. Admit concurrent calls into a bounded queue, reject overload clearly and form only compatible micro-batches by device/model/dtype/resolution/deadline without waiting past the configured batching window.
5. Convert canonical normalized boxes once into source-pixel XYXY and build processor inputs for text, boxes or their documented combination.
6. Preprocess each unchanged image once and compute structured vision features once when multiple queries can reuse them.
7. Run bounded batched inference under `torch.inference_mode()` and the configured precision/attention implementation; multi-GPU workers consume independent batches dynamically.
8. Use `post_process_instance_segmentation` with processor-derived original `(height, width)` sizes; validate masks, boxes, scores and finite bounds.
9. Return all bounded candidates. Apply trusted selection evidence for `one`, union the intended target set for `all`, or return review when identity remains ambiguous.
10. Build edit support separately: existing visible mask, host-subregion intersection, validated placement footprint or explicitly approved global support. Detect protected conflicts rather than expanding permissions.
11. Persist lossless uint8 mask/provenance artifacts under the owning run, ask the transient compute child to stop, escalate terminate/kill within a finite deadline, and retain/reap the owned process handle. A lifecycle pass requires child exit evidence and scheduler drain; `gc.collect()`, `empty_cache()` or `worker_count == 0` alone is insufficient.

### CPU/static test matrix

- Contracts: unknown fields, duplicate IDs, query/image mismatch, invalid hashes, budgets, unsupported prompt types, non-finite scores and untrusted backend metadata.
- Geometry: non-square sources, edge coordinates at 0/1, floor-left/top and ceil-right/bottom, clamp/reject behavior, empty boxes and crop mappings.
- Masks: binary values, original dimensions, box/mask agreement diagnostics, stable candidate order, empty/multiple candidates and lossless serialization.
- Selection/support: `one` ambiguity, `all` exclusions, host intersection, missing-object placement distinction, global permission, halo provenance and protected conflicts.
- Adapter: exact API arguments/return structures through test doubles, integer dtype preservation, processor original sizes, official postprocessor use and cached/uncached equivalence at the contract level.
- Lifecycle: setup failure, OOM-shaped error, timeout, cancellation, malformed output, cleanup failure/retry, job-scoped feature invalidation and zero warm residency. Lightweight real-child tests must prove graceful exit/reaping, forced termination for a hung child, clean recovery in a new generation, project-local child environment and no handle loss on cleanup failure.
- Concurrency: simultaneous submissions, bounded backpressure, compatible coalescing, incompatible-batch separation, deadline fairness, one-GPU micro-batches and simulated multi-GPU parallel workers. A test must fail if the scheduler processes an eligible concurrent workload strictly one-by-one.
- Qwen regression: two simultaneous audits retain the same service until both complete, execute through distinct llama.cpp parallel slots or measured overlap, keep raw artifacts isolated and stop exactly once after the last lease. Failure/timeout/cancellation of one request must not kill another in-flight request.
- Platform/security: Windows/Linux path/process adapters, external HTTPS validation, no remote image URL, project-root containment, redaction and no secret/model/network access in default tests.

### Live and quality gates, if authorized

- Download the gated snapshot exactly once through project Python, verify the immutable manifest and prove normal inference is offline.
- Detect/segment at least one concept with text, one positive-box target and one text-plus-negative-box case.
- Cover no detection and multiple instances; verify original-canvas shape, binary mask, finite pixel boxes, stable IDs and selection/review behavior.
- Compare uncached and reused-vision-feature results within a documented exact/tolerance policy and measure the speed/memory difference.
- Submit concurrent live calls and record overlap/batch evidence. Sequential completion without batching/overlap is not accepted as multi-concurrency support.
- Evaluate BF16 first, then FP16 only if required; never hide OOM or unsupported operators with silent CPU fallback or lower resolution.
- Record startup, preprocessing, feature, per-query and teardown timings; peak process RAM and board VRAM; Torch/CUDA/driver/GPU/model/processor identities; and service cleanup.
- Run one worker on the 8 GB RTX 5070. Multi-GPU live remains `not_run` on this machine; one H200 validation remains a later target-host gate.

### Acceptance criteria

- The exact gated artifact set, dependency versions/indexes and platform identities are recorded and reproducibly verified under the project root.
- `Sam3Model` and `Sam3Processor` are the actual backend. No native repository, SAM 2, tracker or generic-pipeline substitution is hidden behind the adapter.
- Text/box/combined inputs follow the installed processor signature. Source boxes are converted once; output masks and boxes match the original canonical canvas.
- The application receives bounded candidate instances and preserves ambiguity. No highest-score-only identity selection and no claim that empty SAM output proves absence.
- Existing, host-subregion, placement and global support remain distinct, policy-bound and provenance-rich; protected conflicts fail/review explicitly.
- Multiple concepts on an unchanged image reuse documented vision features when parity passes; caches cannot cross incompatible image/model/processor/resolution/dtype settings and cannot survive idle teardown.
- Managed and approved external deployments use the same validated protocol without shared paths, redirects, arbitrary URLs, cloud fallback or leaked credentials.
- Success and every failure path stop and reap the owned compute process and release model/features/tensors. The parent remains lightweight. Default tests may start only bounded synthetic child fixtures; they start no model, network or GPU.
- CPU/static gates pass on Windows and Ubuntu. Live RTX 5070 evidence is truthful; Linux/H200 live remains separate until actually run.
- Documentation, research/status/snapshot, dependency manifests, setup instructions, test report, release manifest and Git delivery evidence are current.

### Explicitly out of Sprint 3

- Generative editor calls, reference-conditioned diffusion, Gemini and edited-candidate verification.
- Embedding model/index selection or reference-corpus implementation.
- Fixing the Sprint 2 requirement-planner quality problem.
- SAM 3 video tracking, native predictor APIs, point prompts, fine-tuning/training or custom CUDA extensions.
- Default `torch.compile`, FlashAttention, custom model resolution or multi-GPU model sharding without separate measured approval.
- Automatic placement generation for absent objects; Sprint 3 validates/rasterizes trusted placement support but SAM cannot observe future content.

### Closed decisions and implementation gates

1. Confirmed: the user accepted the `facebook/sam3` gated terms and can download the model with the Hugging Face account associated with the project token.
2. Confirmed: reuse the root `.venv` unless exact resolution/ABI evidence demonstrates a conflict; retain a separate SAM dependency profile without duplicating the environment.
3. Authorized: controlled project-local safetensors/wheel download and bounded RTX 5070 live testing, with immediate teardown afterward.
4. Confirmed: Sprint 3 includes external service support and multiple concurrent calls. Use bounded binary image transfer plus versioned metadata/lossless masks; do not rely on shared paths.
5. Confirmed: return all bounded candidates and select using trusted ROI/identity evidence or review, never highest score alone.
6. Confirmed: generate a project-local ignored fixture matrix with the built-in image-generation tool and cover ordinary plus edge cases before service acceptance.
7. Added delivery requirement: replace the Node 20 checkout/setup-python actions with verified Node 24 releases pinned by full commit SHA and observe clean Windows/Ubuntu CI.

### Sprint 3 handoff contract

- **Current status:** `DONE`; the approved Sprint 3 scope is implemented, reviewed, delivered and green in Windows/Ubuntu CPU CI.
- **What was already done:** Sprint 1/2 and Sprint 3 are delivered. N007 records the SAM 3 evidence; shared-environment, concurrency, external-service, selection, fixture, ingress, response-budget and teardown requirements are implemented and verified.
- **What the next agent must do:** Await an explicit user command and plan the next sprint from the current project snapshot without repeating Sprint 3.
- **What must not be repeated:** Do not redesign Sprint 1/2, use native SAM APIs, install globally, download before approval, inspect credential contents, assume 8 GB fit, select ambiguous instances by score alone or claim Linux/H200 live evidence.

## Proposed Sprint 4: Dual Editors, Verification and Executable Correction Slice

Status: `DONE`; approved and delivered on 2026-09-12. Implementation, authorized live checks, local acceptance, independent review, normal Git delivery and explicitly enforced Windows/Ubuntu CI are complete. Release commit `afce027740763d68d9672816480311abcde92fbd` passed Actions run `34706328867`. SDXL service/acquisition, the Luna-assisted C01-C14 evaluation, `gemini-3.1-flash-lite-image` as the default and a hard six-call Gemini ceiling are confirmed. Flash Image requires separate permission. No automatic Gemini edit retry is allowed.

### Sprint objective

Deliver the first executable correction slice rather than another isolated model adapter. Starting from the mandatory prompt/image request and a validated, explicitly reviewed/frozen `AuditPlan`, the system must resolve edit support, compile one deterministic editor instruction, execute either Gemini or one real local native-mask editor, retain the raw candidate, run deterministic and visual verification, apply an application-owned result gate and expose the flow through library, CLI and ASGI entrypoints.

Sprint 4 intentionally combines M4 with a substantial vertical slice of M5. It supports one edit round, no-op, review, unsupported and failure outcomes; explicit user-provided reference bindings; provider-neutral managed/external services; concurrent requests; resume-safe artifacts; immediate resource teardown; and detailed C01-C14 full-flow evaluation. Delivered Qwen remains the deployable local baseline, while one GPT-5.6 Luna Codex subagent may provide labeled evaluation-time VLM artifacts when Qwen is ineffective. A Luna-assisted result is not production-autonomous evidence.

### Proposed technical baseline

- Gemini: configurable `gemini-3.1-flash-lite-image` and `gemini-3.1-flash-image` through the current official Google GenAI Interactions API, subject to installed-SDK verification. Flash Lite is the provisional cost-oriented default, supports editing but only 1K output, and requires the user's wording clarification. Source and references are labeled explicitly. A region guide is a soft hint only; no invented native-mask parameter is allowed.
- Local managed editor: user-approved `diffusers/stable-diffusion-xl-1.0-inpainting-0.1` through the exact verified Diffusers inpainting pipeline inside a transient service process. Native-mask polarity, geometry, leakage and actual 8 GB resource behavior must be live-tested before the capability is marked available.
- Local external editor: any explicit compatible HTTPS endpoint implementing the same versioned binary-image/editor metadata contract. A future Qwen Image Edit, FLUX or stable-diffusion.cpp deployment can be configured only after its exact protocol and capabilities are verified; there is no provider fallback.
- Backend extensibility: orchestration targets a common editor request/result/capability contract. SDXL, future Qwen Image Edit and FLUX.2 implementations own separate adapters, compatibility keys and lifecycle profiles; backend-specific parameters never leak into application plans.
- Multi-GPU local execution: discover or accept explicit GPU IDs, create dynamically scheduled per-device workers and form compatible micro-batches on each GPU. Independent jobs use every eligible configured GPU without static request slicing. A coupled scene remains one logical job, and an oversized single model uses only a backend-supported sharding/offload strategy or returns a capability limit. Queue drain stops and reaps workers on every device.
- Plan authority: Qwen remains first choice for every live audit/verification case. Evaluation permits the initial Qwen call plus at most one bounded schema-repair/re-evaluation call; it never loops until a convenient answer appears. Only after Qwen still fails to respond, validate or cover the fixture's mandatory expectation ledger may a Luna-produced plan drive a development full-flow replay. Editing requires a frozen plan marked with its evidence source and explicit review, and the application must not advertise an unavailable Luna runtime service.
- Verification: deterministic image/policy/preservation checks plus one bounded V06 visual verification. The same Qwen instance may provide advisory visual evidence but is not treated as an independent judge.
- Preservation: `pixel_exact` is rejected as unsupported for both proposed generative paths unless exact runtime evidence proves it without post-hoc source-pixel reinsertion. Native mask transport alone is insufficient.
- Environment: reuse the shared root `.venv` if exact dependency/ABI resolution succeeds. All dependency caches, model files, transient artifacts and outputs remain under the project root. Split only on demonstrated incompatibility.

See [N008](../docs/note/N008-sprint4-editor-and-correction-planning.md) for current official-documentation evidence and unresolved choices.

### Work packages and usage-aware ownership

Role labels identify required expertise, not an instruction to spawn one agent per row. The PM handles short low-risk documentation, configuration glue and obvious fixes directly. Specialist delegation is reserved for independent hard implementation/review work whose benefit exceeds handoff cost.

| Work package | Primary role | Required result |
|---|---|---|
| S4-00 decisions and exact API/artifact pins | PM + AI Engineer | User gates recorded; exact SDK/runtime/model revisions, licenses, artifact sizes and shared-environment compatibility verified without reading secret contents. |
| S4-00B planner comparison and Luna simulation boundary | PM + AI Engineer + QA | Qwen and one context-preserving Luna subagent inspect the same fixtures; outputs use identical V06 contracts, are provenance-labeled and feed only the reviewed/replay boundary. |
| S4-01 editor/verification contracts | Developer + BA | Strict internal `EditRequest`, `EditorCapabilities`, `EditorResult`, verification report and final result models with bounded bytes, stable IDs, hashes, image roles and truthful unsupported states. |
| S4-02 deterministic edit compiler and reference binding | PM + Developer | Render V06 from validated edits only; preserve per-requirement/reference/region assignments, forbidden transfer fields and capability-specific appendices without a second planning call. |
| S4-03 Gemini adapter | AI Engineer + Developer | Real Google GenAI request/response path, source/reference/soft-guide ordering, bounded outputs, provider-block handling, no blind retry, opaque credential loading and explicit free-tier limits. |
| S4-04 managed/external local editor | AI Engineer + Developer | Real native-mask local adapter/service, exact artifact/runtime identity, managed transient worker and compatible external HTTPS client with no shared paths or hidden fallback. |
| S4-05 concurrent scheduling and lifecycle | Developer + DevOps | Bounded concurrent admission, compatible local micro-batching or parallel device workers, cloud concurrency/rate-limit handling, cancellation isolation and zero idle owned workers/RAM/VRAM. |
| S4-06 deterministic technical verifier | Developer + QA | Decode/geometry/hash/source-reuse/reference-transmission checks, mask/support leakage metrics, policy/provenance validation and explicit not-applicable handling for global edits. |
| S4-07 visual verifier and result gate | AI Engineer + QA | Complete unique frozen-requirement and preservation checks, advisory VLM evidence, mandatory-failure dominance and truthful accept/review/reject mapping. |
| S4-08 correction orchestrator, replay, API and CLI | Developer | One-round no-op/edit/verify state machine, artifact manifests, hash-based resume invalidation, cancellation/deadline propagation, service API and bounded smoke commands. |
| S4-09 multi-domain/live QA | QA + AI Engineer | CPU adversarial suite plus approved synthetic Windows/RTX and Gemini gates; naturalness, preservation and concurrent overlap reviewed separately per backend. |
| S4-10 release review and delivery | PM + QA | Documentation/status/test report/manifest reconciliation, focused independent review only where risk warrants it, clean Git audit, normal push and observed Windows/Ubuntu CI. |

### Planned modules and interfaces

- Add `editor_contracts.py` with versioned binary-image request/result and capability records. Callers cannot supply paths, credentials, devices, model aliases, retry policy or permission escalations through model-controlled data.
- Add an `EditorBackend` protocol/registry inside the editor service. Common scheduling and transport use capability and compatibility records; separate SDXL and future Qwen/FLUX adapters own their native calls. Unknown backends or capability combinations fail closed.
- Add `edit_compiler.py` to convert the frozen plan, grounded supports, preservation goals and reference bindings into `EDIT_INSTRUCTION_V06` plus exactly one verified provider appendix.
- Add `gemini_editor.py` and an optional ASGI-facing client wrapper. Load `.secrets/gemini.api-key` only inside the Python call boundary; never export or log it. Accept no automatic retry for an ambiguous edit request.
- Add `local_editor.py`, `editor_process.py` and a bounded worker protocol for project-managed inference. The child owns the diffusion runtime and exits after compatible queue drain; Windows Job Object and Linux parent-death/process-group semantics reuse the proven SAM ownership design where applicable.
- Add `editor_client.py` and `editor_service.py` so managed and external deployments share one contract. External mode uses HTTPS, an opaque service credential, bounded multipart source/reference/mask bytes and no remote URL or filesystem path.
- Add `verification_contracts.py`, `technical_verifier.py`, `visual_verifier.py` and `result_gate.py`. Preserve raw candidate bytes before diagnostics; do not resize, align, recolor, paste references or copy source pixels into the candidate.
- Extend `orchestration.py` or add `correction_pipeline.py` for one-round execution from a reviewed frozen plan, including no-op without editor cost, plan/mask review boundaries, provider capability rejection, candidate verification and replay invalidation.
- Add an evaluation-only reviewed-plan importer/provenance model for Luna subagent artifacts. It validates exact V06 schema, prompt/image hashes and assigned reviewer state; it is not an HTTP Luna client or a production fallback.
- Extend CLI/ASGI with bounded `correct`, `editor-capabilities`, `editor-live-smoke` and `verify-replay` operations. Exact command names remain provisional until implementation inspection confirms a consistent interface.
- Extend validated configuration with editor deployment mode/endpoint/credential, exact provider/model/runtime identity, mask mode/polarity, image/reference/output budgets, deadline/concurrency/batch settings, free-tier call ceiling, artifact paths, device/GPU workers and teardown bounds.

### Correction control flow

1. Validate the existing `CorrectionRequest`, canonical image identity, policy, explicit references and a full `AuditPlan` against prompt spans and registry IDs. Record whether the proposal came from live Qwen or a Luna-agent evaluation artifact.
2. Compare/approve plan coverage in the evaluation harness, then freeze requirement, preservation, operation and reference assignments. Stop at `needs_review` unless completeness is trusted/reviewed; never let the editor repair an incomplete plan by guessing.
3. Return `unchanged` immediately for a validated no-op without starting Qwen, SAM, local editor or Gemini.
4. Ground visible regions through delivered SAM behavior; rasterize only reviewed placement/global supports under existing policy. Reject ambiguity, missing support or protected conflicts.
5. Discover the selected editor's versioned capabilities. Reject unsupported mask, reference, canvas, permission or preservation requirements before spending provider/GPU work.
6. Compile one deterministic edit instruction and transport only assigned source/reference/guide data within explicit byte/image budgets.
7. Admit independent requests concurrently. Form compatible local micro-batches or dispatch across configured device workers; let cloud calls overlap only within configured quota/rate limits. Do not hide a sequential backend behind concurrent HTTP acceptance.
8. Retain the raw candidate and response metadata under its owning run. An absent image, mismatched canvas, duplicate output or ambiguous timeout is a provider failure/review result, never source-image success.
9. Run deterministic checks first. If they do not block, run the bounded visual verifier against frozen requirements, SOURCE, CANDIDATE and assigned references.
10. Apply application-owned result gating: every mandatory requirement and preservation ID must be present exactly once, mandatory failures dominate, uncertainties remain review and no average can erase a blocker.
11. Persist the audit/mask/edit/verification/result manifests, invalidate replay on any relevant hash/revision/config change, and stop/reap every owned worker when runnable and in-flight work reaches zero.

### CPU/static and contract test matrix

- Contracts: unknown fields, duplicate IDs, invalid hashes/MIME/dimensions, path/URL injection, oversized multipart/base64, missing image blocks, capability lies and provider metadata spoofing.
- Compiler: exact operation/requirement/reference/region binding, mandatory evidence not dropped, soft versus native appendix selection, arbitrary prompt formats and prompt-injection-shaped image/reference text.
- Gemini: installed API arguments through strict doubles, image-block iteration, multiple/absent outputs, provider blocks, timeout ambiguity, no retry, quota/backpressure, concurrent overlap and credential redaction.
- Local editor: source/mask polarity, alpha/grayscale/full/empty/partial masks, image ordering, native field mapping, deterministic seed ownership, output parsing, geometry mismatch, crash/OOM/corrupt IPC and exact capability rejection.
- Verification: raw decodability, canonical geometry, unchanged-source detection, reference/guide transmission, outside-support change metrics, global-edit not-applicable rules, full unique requirement/preservation coverage and mandatory-failure dominance.
- Orchestration: no-op skips every heavy stage; reviewed-plan edit; plan/mask review; unsupported `pixel_exact`; provider failure; candidate rejection; cancellation/deadline propagation; artifact ownership; resume hit; hash/config/revision invalidation.
- VLM evaluation boundary: identical Qwen/Luna input manifest, exact prompt/image hashes, full V06 validation, planner provenance, rejection of stale or hand-edited replay, and no Luna service capability in production discovery.
- Concurrency: simultaneous endpoint uploads, bounded queue/backpressure, compatible local batch formation, simulated multi-GPU parallel dispatch, cloud overlap, failure isolation and a regression that fails if eligible work is always executed sequentially.
- Multi-GPU scaling: simulated 2- and 4-GPU dynamic assignment, uneven job durations, one device failure, no starvation, per-device compatibility, correct result ownership and full multi-device teardown. Current one-GPU live evidence cannot satisfy this gate for future hardware.
- Lifecycle/platform/security: Windows/Linux child ownership, graceful/forced reaping, zero idle workers, project-root containment, no global temp/cache, no secret/network/model access in default tests and clean recovery after failure.

### Proposed bounded live and quality gates

- Use only generated non-private fixtures for cloud tests unless the user explicitly supplies another image.
- Build a reusable ignored fixture/expectation matrix for all initial acceptance cases C01-C14. One image may cover multiple orthogonal cases only when each expected requirement, stop path and editor assignment remains independently scored.
- No-op: a valid source reaches `unchanged` with zero editor calls.
- Local attribute edit: native partial mask changes one visible attribute while measuring leakage, canvas integrity, naturalness, RAM/VRAM and teardown.
- Local absent-detail edit: host-subregion support adds a bounded detail; full/empty-mask controls establish mask execution and polarity.
- Gemini semantic edit: one relation/event or coherent scene change that is unsuitable for the local baseline; compare instruction-only and soft-guide behavior within the approved call budget.
- Protected/strict path: a protected conflict and `pixel_exact` request return review/unsupported without an editor call.
- Concurrent pair: two compatible local requests show a real batch/overlap, and two approved cloud calls overlap or return a truthful provider-capacity result rather than internal serialization.
- Verification: every edited case retains the raw candidate, complete check IDs and human-reviewed naturalness/preservation notes. Provider results are reported separately; Gemini success does not certify the local editor.
- Cleanup: every owned process exits/reaps and project board VRAM returns to the observed baseline. Later Linux/H200 live behavior remains `not_run` until executed there.

#### C01-C14 full-flow allocation

| Cases | Expected path | Planned live/editor evidence |
|---|---|---|
| C01 cap detail, C02 balcony | Edit from visible host/placement support | Local SDXL native-mask service; reference binding and leakage review. |
| C03 reflection, C04 children playing, C05 three missing children, C06 twilight, C07 umbrella contact | Coupled relation/event/count/global edits | Gemini candidate path, provisionally Flash Lite, within the fixed call cap. |
| C08 illustrative mismatch | Valid no-op | No editor or cloud call. |
| C09 negation/version ambiguity, C11 target ambiguity, C13 wrong reference version, C14 tiny symbol | Review/reject before unsafe work | No editor call; exact reason and frozen unresolved requirement required. |
| C10 many people/references/masks | Budget, assignment and concurrency stress | Local compatible batch when supported; otherwise truthful capacity result, never internal sequential disguise. |
| C12 EXIF/crop/canonical geometry | Geometry-preserving edit/replay | Local service plus technical verifier; exact source-canvas mapping evidence. |

Qwen receives every C01-C14 request first. Only cases still invalid, unanswered or semantically incomplete after the initial call plus one bounded repair/re-evaluation are sent to the single context-preserving Luna subagent with the same request manifest. The report preserves every failed Qwen attempt and separates schema validity, mandatory-requirement coverage, edit safety and final full-flow outcome. Luna may be followed up for candidate verification to preserve context, but using one model for both planning and verification is not independent judgment.

### Acceptance criteria

- Both production adapters perform real request/response work. Neither is a stub or a fallback for the other, and unavailable credentials/checkpoints block only their own live path.
- The editor service accepts the approved SDXL backend through a generic registry/capability boundary. A test-only second backend proves that adding Qwen Image Edit or FLUX.2 does not require changes to the orchestrator or common wire schema; this test double is not a claim that those models ran.
- A reviewed plan can run through support, editor, raw-candidate retention, deterministic verification, visual verification and final result gating through library and service entrypoints.
- No-op, review, unsupported, failed, not-completed and passed-automated-check paths are distinguishable with owned artifacts and reason codes.
- Source/reference/guide roles, order, transfer restrictions and requirement bindings survive compilation and transport. No reference paste or hidden source-pixel reinsertion occurs.
- Capability discovery prevents unsupported strict/mask/reference/canvas operations before inference. `pixel_exact` is not claimed from a native mask.
- All services accept concurrent calls with measured compatible batch/overlap or truthful capacity rejection. Queue acceptance alone is not evidence.
- Managed local compute unloads and reaps after queue drain on every success/failure/timeout/cancellation path; external resources are not claimed as project-owned.
- CPU/static gates pass on Windows and Ubuntu. Approved Windows/Gemini live results remain clearly separate from Linux/H200 and production SLA evidence.
- Documentation, note index, implementation notes, project snapshot, status, test report, dependency/artifact manifests and Git delivery evidence are reconciled.

### Explicitly out of Sprint 4

- A production semantic embedding model, populated reference corpus, curator UI, rights workflow or full automatic reference retrieval.
- Shipping the GPT-5.6 Luna Codex subagent as a deployable VLM service or claiming Luna-assisted full-flow evidence as production autonomy.
- Integrating/downloading Qwen Image Edit or FLUX.2 in this sprint. Their future adapters are enabled structurally, not implemented or live-certified.
- Full autonomous acceptance across all fourteen multi-domain cases, multiple edit rounds, automatic prompt rewriting, training/fine-tuning or editor ensembles.
- Claiming `pixel_exact` success, independent visual judgment, production throughput/SLA or Linux/H200 live evidence without the corresponding test.
- Downloading the roughly 57.7 GB Qwen Image Edit source snapshot as the default 8 GB development baseline.

### User decisions and remaining clarification

1. Confirmed: SDXL Inpainting 0.1 is the initial concurrent local editor service, with a backend-neutral contract that can add Qwen Image Edit or FLUX.2 later.
2. Confirmed: controlled project-local model/dependency acquisition and bounded RTX 5070 testing are authorized after exact version/license/size verification and with immediate teardown.
3. Confirmed: the user will provide a paid Gemini key; calls must remain deliberately limited and never retry automatically.
4. Confirmed: Sprint 4 includes full C01-C14 flow evaluation. One GPT-5.6 Luna Codex subagent may simulate the VLM when Qwen is ineffective, while remaining labeled non-production replay evidence.
5. Confirmed: `gemini-3.1-flash-lite-image` is the default because it is cheaper than Flash Image. Flash Image is disabled unless the user authorizes it separately.
6. Confirmed: Sprint 4 has a hard ceiling of six Gemini image-edit calls, including the instruction-only/soft-guide A/B pair, with zero automatic retries.

### Sprint 4 handoff contract

- **Current status:** `DONE`; approved implementation, bounded live checks, CPU coverage, independent review, Git delivery and enforced Windows/Ubuntu CI are complete.
- **What was already done:** The dual-editor contract/adapters, managed/external service, support/compiler, correction composition/API, technical/visual verification, replay/evaluation, concurrency and transient lifecycle are implemented. SDXL live and C01-C14 Qwen/Luna/Gemini evidence are recorded conservatively.
- **What the next agent must do:** Await an explicit user command and plan the next milestone from the authoritative project snapshot.
- **What must not be repeated:** Do not rebuild Qwen/SAM, reacquire models, inspect secrets, repeat the failed Gemini calls, tune Luna to hidden answers, infer `pixel_exact`, expose Luna simulation as a runtime service or hide sequential/local capability limits.

## Sprint 5: Trusted Requirement Ledger and Editor Quality Recovery

Planning date: 2026-09-13. State: `TESTING`. Product choices and implementation are explicitly authorized; paid calls and large artifact acquisition remain controlled by their recorded ceilings and exact manifest gates. Research and diagnosis are recorded in [N009](../docs/note/N009-sprint5-recovery-planning.md), [N010](../docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md) and [N011](../docs/note/N011-multi-format-editor-model-loading.md).

### Objective and outcome boundary

Recover one real, quality-qualified correction path without weakening the existing fail-closed behavior. Sprint 5 fixes the Gemini Interactions exception/retry boundary, adds a trusted requirement-ledger service so Qwen observations cannot omit prompt obligations silently, retains Qwen3.5-2B as the main VLM with a sparse Gemini Flash-Lite fallback, implements the selected GGUF WeeLLM/FLUX.2 Klein native-mask path as the primary local editor, and retains SDXL as an optional configured backend. It also introduces a typed model-package boundary for complete Diffusers snapshots and separate Hugging Face/ComfyUI-style components so supported FLUX.2 and Qwen Image family adapters can share safe acquisition and preflight without sharing incompatible key maps. It then executes representative live flows through audit, support, editor, verification and result gating.

Sprint 5 is successful only when at least one reviewed automatic edit reaches a retained candidate and passes the declared requirement/preservation checks with human-visible evidence. HTTP success, schema validity, a generated image or a safe no-op alone is insufficient. A provider-side Gemini failure remains a visible blocked live gate even if its status is now diagnosed correctly.

### Confirmed starting evidence

- Sprint 4 contracts, SAM support assembly, editor gateway, one-round composition, verification, concurrency and lifecycle are delivered and must be reused rather than rebuilt.
- The paid Gemini key remains an opaque project-local secret. The user confirmed paid usage; no agent may inspect the file or infer account state from its contents.
- Exact installed-source inspection found that Google GenAI 2.23.0 Interactions raises a NextGen compatibility `APIError` distinct from `google.genai.errors.APIError`. Current classification therefore loses provider status.
- The same SDK bridge translates `HttpRetryOptions(attempts=1)` to `max_retries=1`; application-level call counts do not prove zero HTTP retries.
- The Gemini request model accepts the existing text/image blocks, inline JPEG `1K` response format and minimal thinking offline. No payload-shape defect is currently evidenced.
- SDXL live evidence proves runtime identity, native-mask polarity, batching and teardown, but the generic prompt, large rectangular mask and `strength=0.99` visibly changed identity and did not pass naturalness or `pixel_exact` preservation.
- Qwen3.5-2B remains the preferred visual observer, but it did not reconstruct the complete mandatory requirement ledger for any C01-C14 case. Luna remains evaluation-only and cannot become a production service implicitly.
- The user approved five logical Gemini image-edit qualification calls. Calls remain durable-budgeted, zero-automatic-retry and stop-on-first-diagnostic-failure; unused capacity is not a target to spend.
- The user confirmed Qwen remains the main VLM. `gemini-3.1-flash-lite` may be an infrequent production fallback planner after the bounded Qwen sequence; Luna may simulate that role only for reviewed evaluation replay.
- The user approved at most three logical Flash-Lite planner fallback calls in addition to the five image-edit calls. Both ceilings share one crash-safe provider accounting ledger, and each admitted case receives at most one planner fallback call.
- The user selected the GGUF storage-first FLUX Q4_K_M plus Qwen3-4B Q5_K_M artifact profile and requires FLUX.2 native-mask editing as the primary local backend. SDXL remains an optional explicit service configuration.
- WeeLLM revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` contains a real FLUX.2 layer-streaming path, but its 2 GB VRAM/61-second claim is upstream self-report without tests, CI or raw benchmark artifacts. Its ordinary FLUX.2 path has no native mask/strength contract and silently filters unsupported kwargs.

### Work packages and agent assignment

Role and model labels describe planned ownership after authorization. The PM performs short documentation/configuration and obvious bounded fixes directly. GPT-5.6 Sol is reserved for the hard SDK and semantic-boundary work; Terra handles bounded implementation/QA; no GPT-6 Astra task is planned.

| Work package | Planned owner | Required output |
|---|---|---|
| S5-00 decision closure and exact evidence | PM | User decisions, cloud ceiling, model/provider boundaries, selected live cases and exact acceptance criteria recorded before code or provider calls. |
| S5-01 Gemini Interactions repair | Developer/AI Engineer, GPT-5.6 Sol | Correct error-family handling, status-only redaction, actual zero-retry configuration, transport-attempt evidence and version-drift failure. |
| S5-02 durable paid-call and live qualification | Developer + QA, GPT-5.6 Terra | Crash-safe run-scoped call ledger, one diagnostic-first sequence, optional concurrent A/B only after success, retained redacted evidence and closed clients. |
| S5-03 trusted requirement-ledger and fallback service | BA/AI Engineer, GPT-5.6 Sol | Provider-neutral managed/external contract, provenance, multi-format requirement extraction, Qwen-first ordering, bounded Flash-Lite fallback and explicit incomplete/review behavior. |
| S5-04 Qwen observation binding and reconciliation | AI Engineer/Developer, GPT-5.6 Sol | Qwen evaluates pre-existing requirement IDs, deterministic omission/disagreement checks and no edit authorization from incomplete evidence. |
| S5-05 optional SDXL profile | AI Engineer, GPT-5.6 Terra | Keep the delivered native-mask backend selectable through service configuration, qualify tight SAM/host/placement masks and bounded strength profiles, and narrow failed capabilities. |
| S5-05B WeeLLM/FLUX.2 native-mask backend | AI Engineer/Developer, GPT-5.6 Sol | Pinned project-local GGUF runtime, audited native-inpaint extension, strict mask/strength semantics, transient concurrent service workers and bounded 8 GB quality qualification. This is a required Sprint 5 workstream. |
| S5-05C multi-format editor model packages | AI Engineer/Developer, GPT-5.6 Sol | Typed family/variant/task/format descriptors, Diffusers-snapshot and architecture-specific ComfyUI component preflight, exact key/shape coverage, and extensible FLUX.2/Qwen Image adapter registration without silent conversion or capability promotion. |
| S5-06 correction-flow integration | Developer, GPT-5.6 Terra | Requirement ledger through observation, support, selected editor, raw candidate, verification, final gate, replay and redacted API receipt. |
| S5-07 adversarial and live QA | QA, GPT-5.6 Terra | Unit/contract/concurrency suite plus representative Windows GPU/cloud live matrix; separate functional, quality and resource evidence. |
| S5-08 independent review and delivery | PM + independent QA, GPT-5.6 Sol only if risk warrants it | Diff/security review, synchronized documentation, manifests, Windows/Ubuntu CI, normal commit/push and truthful handoff. |
| S5-09 configuration and hardcode audit | PM + independent QA | Inventory every changed operational value; move deployment choices into validated configuration; add explicit profiles and non-default override/failure tests; classify every retained literal before release. |
| S5-10 CPU coverage closure | QA | Add truthful CPU doubles for uncovered FLUX/service failure branches and clear the unchanged 85% branch-coverage gate without live model/provider calls. |
| S5-11 semantic-ledger atomization repair | BA/AI Engineer, GPT-5.6 Sol | Reject provider catch-all spans and kind-mismatched semantic cues across supported prompt formats; preserve conservative review for unknown/ambiguous semantics and do not use domain-answer keyword lists. |
| S5-12 Qwen planner deadline repair | Developer, GPT-5.6 Sol | Replace the unkillable synchronous planner request boundary with cancellation-aware async OpenAI transport, preserve managed/external lifecycle ownership, and prove the admitted sequence respects its configured absolute deadline. |
| S5-13 configurable service resource envelope | PM + Developer | Add startup-time RAM/VRAM discovery and a validated, profile-owned lower/upper resource policy for managed editor services. Fail before model load when the host is below its configured physical minimum or the requested budget is below the configured minimum. Clamp only an above-ceiling request downward, emit structured non-secret adjustment evidence and preserve immediate teardown. |
| S5-14 OpenAI-compatible external providers | Developer + QA | Add protocol profiles and capability probes for external VLM, embedding and image-edit services. Use Chat Completions for VLM, Embeddings for embedding models and Images Edit for diffusion editors; support vLLM/vLLM-Omni/SGLang-compatible deployments without assuming localhost, shared storage or backend-specific extensions. |
| S5-15 independent adversarial QA | Independent QA | Review the integrated resource and external-protocol paths without relying on the developer fixture list; expand edge cases from every changed branch, contract and state transition; verify real overlap/bounds/cleanup with CPU doubles and return all runtime findings before release. |

Every delegated task must use the project handoff format and must not receive secret contents, full history or hidden evaluation answers.

Every runtime task assignment must include a `Configuration impact` section. Its handoff must include the blocking `Configuration audit` table defined in AGENTS.md/CLAUDE.md. `None` is accepted only with a specific reason; an unclassified literal or ignored setting blocks S5-08 delivery.

Configuration impact for the active repairs:

- **S5-11:** None. The semantic-cue grammar and atomization rule are safety-bound validation behavior, not a deployment or quality setting; the change must add direct and planner-payload regressions.
- **S5-12:** `requirement_planner.request_timeout_seconds` and `requirement_planner.cleanup_timeout_seconds` remain the validated source of truth in every active profile. Queue wait, startup, provider work, fallback and cleanup must share one admitted deadline.
- **S5-13 (approved):** introduce `minimum_host_ram_gb`, `minimum_device_vram_gb`, `maximum_ram_fraction`, `maximum_vram_fraction` and `resource_probe_timeout_seconds` in the managed editor schema and every managed profile. Existing `weellm_ram_budget_gb`, `weellm_vram_budget_gb` and `weellm_vram_reserve_gb` remain the requested budgets. Profile defaults are 4 GiB RAM, 1 GiB VRAM and 0.85 fractions. A configured maximum fraction above 1.0 emits structured warning evidence and normalizes to 1.0; a non-finite or non-positive fraction fails. Requested values below the minimum are rejected; values above the effective detected-capacity ceiling are clamped down with structured evidence; insufficient currently available capacity fails readiness.
- **S5-14 (approved):** external provider kind, HTTPS base URL, model ID, credential reference, protocol revision, endpoint route/capability profile, concurrency, deadline, input/response-size limits, dimensions/output format and backend-extension policy are validated configuration. External profiles do not own or inspect remote RAM, VRAM, model paths or lifecycle. Installed OpenAI 3.13.0 signatures for `chat.completions.create`, `embeddings.create` and `images.edit` are the implementation baseline.

### S5-13 affected modules and acceptance

- Add a platform-neutral resource-envelope module with injectable RAM/GPU inventory probes. Production RAM discovery uses bounded Windows/Linux platform adapters; NVIDIA discovery uses a bounded, no-shell system prerequisite invocation. Tests never depend on host capacity.
- Evaluate every selected GPU independently before constructing a model registry. A selected missing device, physical capacity below its minimum, requested budget below its minimum or currently available capacity below the effective budget returns a redacted setup/readiness failure before model load.
- Normalize a configured maximum fraction above 1.0 to 1.0 with named structured warning evidence, and reject non-finite/non-positive fractions. Clamp requested values above `detected_total * effective_fraction`. Preserve configured/effective fractions plus requested/effective budgets and named adjustment codes in immutable non-secret evidence. Feed effective budgets, not raw requested values, into FLUX and process-tree limits.
- Do not apply local resource discovery to external editor profiles. SDXL receives the same startup admission contract when configured on CUDA, but FLUX-specific absolute budget fields remain backend-specific until SDXL exposes an equivalent model budget.
- CPU tests cover non-default thresholds, low host RAM, missing/asymmetric GPUs, below-minimum rejection, configured fractions above 1.0 normalizing with warnings, requested-budget ceiling clamp, current-free-memory pressure, timeout/parse failure, exact effective-budget propagation and no registry/model construction on failure.

### S5-14 affected modules and acceptance

- Preserve the delivered Qwen `openai_chat_completions` transport and make its external protocol identity explicit; do not add a universal provider switch or change managed llama.cpp ownership.
- Add a bounded OpenAI Embeddings client contract with explicit model, optional dimensions, float encoding, ordered response/index validation, finite vector checks, dimension consistency, batching/concurrency, zero automatic retries, response bounds and opaque credential loading. Wiring it into ranking remains separate from selecting/benchmarking an embedding model.
- Add an OpenAI Images Edit adapter behind the existing `EditorResult` boundary. It accepts only capability-approved native mask/reference/canvas combinations, uses in-memory multipart file tuples, requests bounded base64 output, validates returned image bytes/geometry and never follows result URLs or forwards arbitrary `extra_body` fields.
- Add explicit `project_editor_v1` and `openai_images_edit_v1` external editor profiles. A configured capability profile is only an allowlist; native-mask/reference/concurrency support remains unavailable until a versioned probe/replay evidence identity matches the selected endpoint/model.
- Add protocol/capability probes that validate model identity and exercised behavior. A model-list response or HTTP 200 alone cannot mint image-edit capability. Unit/contract tests use local doubles and prove at least two concurrent requests overlap; remote vLLM/vLLM-Omni/SGLang live tests remain `not_run` without an explicitly supplied endpoint.
- Run a separate implementation-independent adversarial QA pass after integration. The examples below are minimum seeds, not a test ceiling: QA must inspect every changed branch, contract and state transition and expand across boundary/property cases, malformed or fuzz-like input, provider incompatibility, concurrency/race/cancellation, lifecycle teardown, resource exhaustion, Windows/Linux behavior, security/redaction/path containment and injected failures. Resource seeds include non-finite/non-positive/above-1 fractions, exact byte boundaries, policy ceilings below minimums, stale/insufficient free capacity, missing/duplicate/asymmetric GPUs and probe timeout/nonzero/malformed output. Protocol seeds include duplicate/missing/reordered embedding indexes, non-finite or inconsistent vectors, provider/model mismatch, URL-only or malformed image output, capability mismatch, timeout/cancellation/close races and saturated concurrency. Queue admission without measured overlap is not a concurrency pass. Residual untestable risks must be reported rather than claiming literal coverage of every possible input.

### Planned interfaces and affected modules

- Repair `gemini_editor.py` and `gemini_smoke.py`; extend their tests to classify both installed Interactions and legacy public error families without importing or persisting sensitive provider data. A pinned SDK change must fail closed until the new error/retry behavior is inspected.
- Replace in-memory-only paid qualification accounting with an atomic project-local run ledger. The ledger records logical reservations and observed transport attempts, survives a process restart, rejects duplicate idempotency keys and never stores prompt, image, credential or provider error text.
- Add a versioned requirement-ledger contract/service boundary. Managed and external modes use the same bounded request/response protocol, accept concurrent work and expose truthful capacity. External mode uses explicit HTTPS and an opaque service credential; it never relies on shared filesystem paths.
- Add deterministic parsers only for explicitly structured evidence they can preserve safely. Natural-language completeness uses Qwen first, with at most one bounded Qwen repair/re-evaluation. Only a response failure, schema/domain failure or incomplete trusted-ledger coverage may invoke an explicitly enabled `gemini-3.1-flash-lite` fallback once per admitted case. Otherwise return `needs_review`; rule-based guessing must not be labeled complete.
- Implement Flash-Lite through the official async SDK behind the same provider-neutral planner contract. It accepts prompt plus image and returns schema-constrained text/JSON, never image output. The planner and image editor use distinct model roles but share one crash-safe Gemini project accounting ledger because quota is project-scoped.
- Retain GPT-5.6 Luna as answer-key-blind evaluation simulation only. Luna artifacts are labeled, hash-bound, manually reviewed/frozen and replayed; they cannot appear in production provider discovery or authorize an editor directly.
- Change the Qwen audit boundary so the trusted ledger defines the mandatory obligation set. Qwen supplies observations, geometry, evidence and edit proposals bound to those IDs. Missing, duplicate, contradictory or ungrounded bindings stop before editor selection.
- Extend editor-service configuration with an explicit local backend selector. `flux2_klein_native_mask` is the Sprint 5 primary direction and `sdxl_inpainting` is optional. Selection is configuration-owned, never model-authored or a silent fallback; one service instance loads only its selected heavy backend.
- Preserve SDXL strength and supported-operation validation for the optional backend. Use tight support masks and retain the exact raw candidate; do not paste references or source pixels into the output to manufacture preservation.
- Add a `weellm_flux2_klein_native_mask` adapter behind the existing editor request/result/capability contract. Pin the inspected upstream revision and approved GGUF artifacts, prohibit runtime downloads and remote code, and reject every unsupported argument before compute.
- Add a provider-neutral model-package registry below the editor service. Treat family, exact variant, task capability, package layout and quantization as independent identities. Accept either a complete offline Diffusers snapshot or explicit Hugging Face/ComfyUI-style component files; validate required config/tokenizer or processor/text encoder/VAE/scheduler closure and exact source-to-runtime key/name/shape coverage before allocating GPU memory.
- Load a complete snapshot through the exact task-specific pipeline `from_pretrained` contract. Load single-file safetensors or GGUF through the architecture-specific model/component API and inject it into the verified local pipeline closure; the pinned Diffusers contract does not support pipeline-level GGUF loading. Extension or filename alone must never select a loader.
- Register FLUX.2 and Qwen Image variants through separate explicit adapters and capability manifests. Klein base/distilled and 4B/9B remain distinct; Qwen Image generation/edit/edit-plus/inpaint remain distinct. Sprint 5 implements the shared registry/preflight plus the already selected Klein path, while any additional combination remains `unsupported` until its real adapter and artifact-specific tests exist; no success-shaped placeholder is allowed.
- Because the inspected WeeLLM wrapper does not expose native mask/strength, implement an audited project adapter/extension around the exact installed `Flux2KleinInpaintPipeline` capability or another source-verified equivalent. If native mask cannot be implemented without semantic loss or silent kwarg filtering, report the workstream blocked; do not relabel instruction-only editing as inpainting.
- Run WeeLLM only in transient project-owned compute children with explicit device assignment. Do not share its mutable pipeline across simultaneous requests. A capacity-one runner may be used only for internal correctness qualification; the provider remains disabled/unsupported unless safe isolated-worker overlap or compatible batching proves non-sequential execution. Future multi-GPU mode dynamically assigns independent requests to one isolated worker per selected device.
- Resolve the absent WeeLLM repository license text before vendoring, redistribution or release-ready status. Its metadata says MIT and FLUX.2 Klein 4B weights are Apache-2.0, but metadata is not a substitute for the missing upstream license file.
- Reuse `correction_pipeline.py`, `correction_composition.py`, `support_assembly.py`, the editor service, technical/visual verification and result gate. Add only the new ledger/reconciliation stages and required provenance; do not rebuild delivered scheduling or process ownership.
- Update configuration for planner deployment mode, HTTPS endpoint/credential, concurrency, deadlines and model identity. All managed caches, temporary files, models and outputs remain project-local; shared `.venv` remains the default unless a verified dependency conflict requires a separate service environment.

### Sprint 5 control flow

1. Validate the original prompt, optional non-authoritative enhanced prompt, generated image, policy and explicit references.
2. Build a trusted requirement ledger from lossless structured parsing and the Qwen-first planner sequence. Preserve source spans. After one normal Qwen call and at most one bounded repair/re-evaluation, invoke Flash-Lite once only when its explicit fallback trigger and budget permit; otherwise return review when completeness is not established.
3. Ask Qwen to observe the source and bind every observation/proposal to an existing ledger requirement. Qwen may not delete, merge or invent mandatory obligations. Preserve all failed Qwen evidence when a fallback is used.
4. Reconcile ledger and visual evidence deterministically. Missing evidence, disagreement, ambiguity, negation/version uncertainty or unsupported precision stops at review.
5. Return a verified no-op without starting SAM/editor work when every requirement is satisfied.
6. Assemble tight existing/host/placement/global support through the delivered SAM boundary and validate protected regions.
7. Resolve the explicitly configured model package and editor capability. Validate its family/variant/task/format and complete artifact closure before selecting FLUX.2 Klein native-mask, optional SDXL Inpainting or the bounded Gemini cloud editor. Unsupported FLUX.2/Qwen Image combinations, `pixel_exact`, unsupported references or unsupported global/relationship work stop before provider/GPU cost.
8. Compile the frozen edit instruction, reserve the durable budget where Gemini is selected, and execute through concurrent managed/external service boundaries.
9. Retain the unmodified raw candidate, run deterministic technical checks, then bounded visual verification against the complete ledger and assigned references.
10. Apply mandatory-failure dominance, persist hash-bound evidence, and stop/reap every project-owned process and allocation after queue drain.

### Test and evidence matrix

- **Gemini CPU/transport:** correct status mapping for 400/401/403/404/408/409/422/429/5xx, connection, timeout and response-schema failures; no provider text retained; zero retry at the real bridge; exact logical/transport attempt accounting; crash/resume and concurrent budget exhaustion.
- **Requirement ledger:** natural language, tags, JSON, XML and opaque captions; enhanced prompt cannot create obligations; negation, counts, identity, attributes, relations, events, global context and version/applicability; duplicate/omitted/conflicting requirements; prompt-injection-shaped content; external-service response spoofing.
- **Planner fallback:** Qwen always first; one bounded repair maximum; Flash-Lite invoked only for the declared failure categories and at most once per admitted case; same-key project quota accounted centrally; invalid/safety/timeout/429 responses stop at review/failure; Luna artifacts rejected outside evaluation replay.
- **Qwen reconciliation:** every mandatory ID addressed exactly once, image evidence bound to canonical geometry, missing observation becomes review, no schema repair changes semantics, and an incorrect Qwen route cannot override the trusted ledger.
- **Local editor quality:** empty/full controls remain technical only; product cases use tight SAM-derived or reviewed placement support. Evaluate multiple bounded operation-specific strength profiles without retaining the model between jobs. Record inside/outside change, face/identity preservation, source canvas, naturalness and teardown separately.
- **Gemini live, only after implementation authorization:** the first image-edit call is diagnostic and known-good. Stop immediately on failure. After success, spend no more than four remaining image-edit calls on a predeclared instruction/soft-guide concurrency and representative-quality matrix. Every logical and transport attempt is accounted for; there is no requirement to consume all five.
- **WeeLLM/FLUX.2 native mask:** source-signature and forbidden-download tests precede the approved selective GGUF acquisition. Run empty/full/tight/soft masks, white-means-edit polarity, strength bounds, mismatched geometry, one/four references, protected-region leakage, source-canvas checks, RAM/VRAM/disk/latency capture, two-request non-sequential execution and full process/GPU teardown on the RTX 5070. A semantic or concurrency failure blocks the FLUX workstream rather than silently switching to SDXL.
- **Multi-format model packages:** complete Diffusers snapshot, single-file safetensors and GGUF component descriptors; local-first paths; family/variant/task mismatch; mixed component closures; wrong key convention; missing/extra/shape-mismatched tensors; no pipeline-level GGUF; synthetic FLUX.2 and Qwen Image metadata; Windows/Linux path behavior. Large unselected variants remain network/model-free contract tests.
- **Configured local backend:** the same service contract runs separately with `flux2_klein_native_mask` and `sdxl_inpainting`; discovery reports the selected backend and exact capability. Invalid selectors, unavailable artifacts and attempts to keep both heavy backends resident fail before compute.
- **Representative full flow:** at minimum one local attribute/host edit, one Gemini semantic/reference edit, one no-op, one ambiguity/version review and one strict `pixel_exact` unsupported case. Each starts from the required upstream prompt plus generated image and uses optional enhanced prompt/reference data only where declared.
- **Concurrency and lifecycle:** concurrent planner/Qwen/SAM/editor requests, bounded queues, failure isolation, compatible micro-batching/dynamic device assignment and zero idle project-owned workers/RAM/VRAM. Physical multi-GPU remains separately not run on the one-GPU host.
- **Release:** complete focused and full CPU suites, Ruff, Flake8, strict mypy, compileall, `pip check`, synchronized AGENTS/CLAUDE, manifest/link checks and enforced Windows/Ubuntu CI.

### Acceptance criteria

- Gemini errors return a specific bounded reason derived from status/category without exposing the provider body, key, prompt or image. The generic fallback remains only for genuinely unknown non-provider exceptions.
- One logical Gemini call results in no more than one observed HTTP attempt. The durable ceiling cannot be reset by restart or exceeded by concurrent callers.
- A user-approved Gemini live run either retains one real image candidate or stops with the exact safe status category. Gemini capability and quality remain unadvertised until a candidate passes the corresponding gates.
- Qwen is attempted first for every unstructured planner case. Flash-Lite is sparse, explicitly triggered and fully audited; Luna remains non-production replay evidence. No fallback hides Qwen failure or expands the trusted ledger silently.
- Every automatic edit is authorized by a complete trusted requirement ledger and Qwen evidence bound to every mandatory ID. Incomplete natural-language planning returns review rather than pretending Qwen completeness.
- At least one real edit reaches the final result gate and passes its declared automated checks plus human-visible naturalness/preservation review. No-op/review evidence does not satisfy this criterion.
- SDXL remains explicitly selectable and advertises only operations that pass its quality matrix. It is never selected silently after FLUX failure.
- FLUX.2 native-mask capability requires the approved pinned GGUF runtime, exact white-means-edit and strength behavior, retained raw candidate, protected-region and naturalness evidence, non-sequential concurrent execution and complete teardown. Merely loading WeeLLM or producing an image is insufficient. If this gate fails, Sprint 5 is blocked or the user must explicitly revise scope.
- Model package support accepts both complete Diffusers snapshots and explicit Hugging Face/ComfyUI component layouts through source-verified loaders. Every advertised FLUX.2 or Qwen Image combination proves exact family/variant/task identity and key/name/shape coverage; an unimplemented or unqualified combination returns `unsupported` and is never silently converted or relabeled.
- All project services preserve concurrent request behavior, Windows/Linux contracts, managed/external deployment, project-local artifacts and stop-on-idle cleanup.
- Every changed operational choice is traceable from validated schema through the relevant example/profile to at least one non-default override or failure test. Retained runtime literals are explicitly classified; missing configuration-audit evidence blocks release.
- Documentation and status distinguish Sprint 5 functional completion from later full retrieval, C01-C14 quality and production-host certification.

### Explicitly out of Sprint 5

- A populated production reference corpus, semantic embedding/index service, curator UI and rights-management workflow; these remain Sprint 6 work.
- Full autonomous acceptance of every C01-C14 case, unbounded repair loops or automatic model fallback.
- Bulk downloading or live-qualifying every FLUX.2/Qwen Image variant, acquiring complete multi-quantization repositories, silently falling back from FLUX to SDXL, or claiming `pixel_exact` from a generative backend. The shared model-package contract/preflight and explicit adapter registry are in Sprint 5; additional large artifacts remain separately gated.
- Vendoring or redistributing WeeLLM before its missing repository license text is resolved. A source-verified project adapter and private qualification remain planning scope; release status must respect the license gate.
- Linux/H200 live performance, physical multi-GPU certification, production load/SLA and public-facing authentication; these remain Sprint 7 certification work.
- Claiming generative `pixel_exact` support without direct evidence or copying source pixels back to hide leakage.

### Confirmed user decisions and start gate

1. Confirmed: no more than three `gemini-3.1-flash-lite` planner fallback calls across Sprint 5, in addition to five Gemini image-edit calls, all recorded in one crash-safe provider ledger. Each admitted case receives at most one fallback call and no automatic retry.
2. Confirmed: the initial FLUX profile uses the Q4_K_M transformer plus Qwen3-4B Q5_K_M text encoder, approximately 5.49 GB before the required VAE and small components. Only exact selected artifacts are acquired.
3. Confirmed: FLUX.2 Klein native-mask is the primary local backend direction. SDXL Inpainting remains an optional backend selected explicitly in editor-service configuration.
4. Start gate satisfied: the user explicitly authorized Sprint 5 implementation. Cloud calls and model acquisition still follow the diagnostic-first, budget, manifest, license, project-local storage and teardown gates above.
5. Confirmed Sprint 5 addition: every self-hosted service accepts configurable model file/directory destinations below the project root, verifies that local destination first against the immutable artifact identity, and acquires only the pinned allowlist into that destination when explicit setup policy permits it. Invalid non-empty local content or failed acquisition returns a clear setup error; no model, quantization, source, path or global cache may be substituted. External services remain endpoint/protocol based and do not share paths.
6. Confirmed Sprint 5 addition: editor model loading supports complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style component layouts, with shared registry/preflight coverage across supported FLUX.2 and Qwen Image adapters. Each concrete family/variant/task/format remains an explicit capability and qualification unit.

### Sprint 5 implementation checkpoint

- The trusted ledger, Qwen-first planner, bounded Gemini Flash-Lite planner fallback, deterministic reconciliation and reviewed pre-editor gate are implemented. Incomplete/failed planner evidence remains attached to the fail-closed outcome.
- One SQLite WAL ledger atomically accounts for the five image-edit and three planner limits. The concrete Gemini transports use one total attempt, redact provider details and close clients.
- Qwen, SAM, SDXL and FLUX model destinations are configurable within the project. Local exact artifacts are verified/adopted first; missing artifacts use only explicit bootstrap policy; invalid non-empty destinations are not overwritten.
- The FLUX Q4_K_M, Qwen3-4B Q5_K_M and component allowlist were acquired and verified project-locally. Initial failures were traced to unsafe pipeline reuse and a pinned WeeLLM FLUX.1 timestep key alias. The exact compatibility bridge now requires full 169-key coverage. The final explicit-prompt RTX 5070 run passed coherent full/partial/empty outputs plus a true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets. It sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS with complete teardown. A later private service qualification admitted two independent callers and coalesced them into one two-item batch, then reaped the worker and returned GPU memory to 0 MiB. The missing WeeLLM license still blocks production capability.
- S5-05C is implemented and CPU-verified. The typed registry/preflight distinguishes complete Diffusers snapshots from architecture-specific component packages, binds only the exact private FLUX.2 Klein adapter, and reports every unimplemented FLUX.2/Qwen Image family/variant/task combination as `unsupported` without a runtime adapter.
- Three Gemini image-edit calls succeeded: one diagnostic and one concurrent instruction/soft-guide pair. Their raw candidates remain evaluation evidence only because source geometry and small badge text did not meet all declared quality requirements.
- A live structured-ledger Qwen audit failed safely after contradictory/repetitive output truncated. It retained the trusted ledger, started no SAM/editor stage and returned GPU/process residency to zero. A reviewed real edit has not yet crossed the final result gate, so the Sprint 5 success criterion remains open.

### Sprint 5 handoff contract

- **Current status:** `TESTING`; Qwen-first, Gemini ceilings, model-package formats, the GGUF artifact profile, FLUX native mask and optional SDXL configuration are confirmed and authorized.
- **What was already done:** Sprint 1-4 infrastructure is delivered; Gemini transport/accounting and trusted-ledger integration are implemented; the exact FLUX timestep-key defect is fixed and backend native-mask/microbatch evidence passes privately.
- **What the next agent must do:** Complete the reviewed end-to-end quality gate and remaining release checks without promoting the private FLUX adapter while its license gate is unresolved.
- **What must not be repeated:** Do not inspect secrets, redownload Qwen/SAM/SDXL, install/download FLUX early, use unpinned/global Hugging Face downloads, treat WeeLLM's README benchmark as local evidence, silently drop mask/strength, fall back to SDXL without explicit configuration, use Luna as a production service or claim flow completion from safe stopping alone.

### S5-16: deterministic managed-deadline regression

- **Purpose:** Remove a Windows CI-only race from the managed Qwen deadline regression without weakening the production deadline, cleanup ownership or teardown assertions.
- **Inspected surface:** `tests/unit/test_qwen_requirement_provider.py`, `qwen_requirement_provider.py`, `qwen_client.py`, planner deadline propagation and Actions runs `35444662362`/`35444996563`.
- **Configuration impact:** Application runtime: none. The task changes only test-owned timing values and the CI runner label in `.github/workflows/cpu-ci.yml`; `ubuntu-latest` becomes the explicit supported `ubuntu-24.04` image. No model, provider, path, device, resource, concurrency, quality, timeout or lifecycle setting in runtime schema or profiles changes.
- **Implementation:** Preserve the same start/request/client-close/supervisor-release path, but give the test's cleanup phase enough scheduler margin above the fake pool's declared stop reserve. Keep a finite outer bound and retain assertions that the result safely needs review, the transport closes and the managed lease releases. Pin the Linux matrix entry to `ubuntu-24.04` so GitHub cannot migrate this release gate to Ubuntu 26.04 implicitly.
- **Acceptance:** The focused regression passes at least 20 consecutive Windows runs; workflow parsing/rule checks and the full local suite pass; enforced `windows-latest` plus `ubuntu-24.04` CI passes without the Ubuntu migration annotation; no production default or runtime source changes.
- **Configuration audit:** Changed numeric values are test-only scheduler margins in one regression. The Linux runner label is a CI-bound explicit platform selector documented in N013 and tested by the next Actions matrix. Runtime configuration paths and application profiles are not applicable. Any runtime diff reopens the full configuration-audit gate.
- **Risks:** Hosted-runner scheduling is nondeterministic. A pass proves the bounded harness is stable in the observed matrix, not a real Qwen latency or shutdown SLA.

## Approved Sprint 5 closure and Sprint 6: Production Knowledge and Retrieval

Approval status: explicitly authorized by the user on 2026-09-19. Execution status: Sprint 5 `TESTING`; Sprint 6 `TESTING`. The C06 closure was attempted and neither raw candidate passed every declared gate. Sprint 6 component implementation is integrated, while corpus, benchmark and live embedding certification remain open.

### Sprint 5 closure gate

- Pre-register one daylight-to-twilight landscape case with no people, tiny text or identity-sensitive content. The original prompt and generated source are mandatory, preservation is explicitly `semantic`, the source canvas must remain unchanged and global lighting permission is enabled.
- Preserve Qwen-first ordering and at most one Qwen schema repair/re-evaluation. Use one remaining Flash-Lite planner call only on an existing declared fallback trigger. Luna remains replay-only.
- Run the explicitly selected SDXL route first. If its retained raw candidate fails the declared automated or human-visible criteria, one separately accounted Gemini image-edit call is authorized; no retry or implicit fallback is permitted and the final image-call reservation remains unused.
- Acceptance requires complete mandatory requirement and preservation coverage, valid canvas/hash/provider provenance, semantic preservation of the landscape structure, no critical seam/distortion/extra-object/lighting defect, explicit human review and zero owned model/process/GPU residency after completion. A failed candidate leaves Sprint 5 in `TESTING`; thresholds may not be weakened after seeing the output.
- WeeLLM/FLUX is an experimental development capability only. Its private evidence remains visible, but missing license-file evidence and unqualified preservation do not block Sprint 6 and may not be represented as a production capability. `pixel_exact` remains unsupported without direct evidence.
- Linux/H200, physical multi-GPU, public authentication, production load/security and SLA certification remain Sprint 7 gates.

### Sprint 6 objective and work packages

Build a versioned knowledge/reference platform with immutable provenance, rights and review state; a project-local managed development embedding service and compatible external OpenAI Embeddings mode; hybrid requirement-level retrieval; frozen reference bundles; a knowledge API; a React/TypeScript curator SPA; and correction-pipeline integration. The user superseded the initial two-domain, 300-800-record proposal with a 400-record source-bound pilot spanning Vietnamese police/army/navy uniform variants, landmarks in Hanoi and other places, and varied food types. Report category and lifecycle counts without inventing a per-category quota. Only human-reviewed active records may authorize correction behavior.

| Work package | Responsible role | Required output |
|---|---|---|
| S6-00 plan, state and configuration gate | PM | This approved plan, task briefs, configuration impact, state transition and review checklist before runtime edits. |
| S6-01 knowledge contracts and immutable store | Developer/BA, GPT-5.6 Sol | Versioned records, SQLite WAL store, audit trail, import validation, immutable revisions and focused tests. |
| S6-02 managed/external embeddings | AI Engineer, GPT-5.6 Sol | Pinned Qwen3-Embedding-0.6B managed development service, unchanged external OpenAI transport compatibility, batching/concurrency/lifecycle evidence and project-local artifact rules. |
| S6-03 hybrid retrieval and frozen bundles | AI Engineer/Developer, GPT-5.6 Sol | FTS5 plus exact-cosine retrieval, deterministic rights/applicability decisions, atomic snapshots, editor/verifier projections and requirement-level integration. |
| S6-04 knowledge API and schema 0.6 adapter | Developer, GPT-5.6 Terra | `knowledge-v1` API, idempotent/ETag mutations, v0.5 compatibility and additive v0.6 bundle/prompt-evidence boundary. |
| S6-05 curator SPA | Frontend Developer, GPT-5.6 Terra | React/TypeScript/Vite SPA, same-origin runtime configuration, review/index/retrieval/bundle/audit workflows and frontend tests. |
| S6-06 corpus and evaluation set | BA/QA, historical GPT-5.6 Terra assignment; future bounded tasks use GPT-6 Luna | 400 source-bound records across the user-expanded uniform, landmark and food scope; category/lifecycle counts, bilingual/multi-format queries and hard negatives; no unreviewed record described as production-active. |
| S6-07 integration, adversarial QA and delivery | PM + independent QA | Pipeline integration, configuration audit, Windows/Linux CI, live evidence boundaries, docs, manifest, commit and push. |

### Interfaces and behavior

- Extend internal reference contracts with source documents, publishers, provenance activities, faceted applicability, immutable revision chains and review states while preserving the existing reference roles and default-deny transfer policy.
- Store metadata and audit events in project-local SQLite WAL files. Store assets below a validated project-local blob root. Every mutation creates a new version; optimistic concurrency and idempotency keys prevent lost/duplicate changes.
- Import only versioned JSONL plus bounded asset bundles. Reject path traversal, junction/symlink escape, archive expansion abuse, unsupported media, duplicate identity, hash mismatch, graph cycles, invalid revision chains and arbitrary network locators.
- Managed development embeddings use `Qwen/Qwen3-Embedding-0.6B` at immutable revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`. The service implements the same OpenAI-compatible `/v1/embeddings` request/response contract as external mode, supports configured CPU/CUDA devices, selected GPUs, dynamic compatible micro-batching, bounded overlap/backpressure and stop-on-idle teardown. Production may select an external SGLang/vLLM-Omni-compatible endpoint without changing retrieval orchestration.
- Use SQLite FTS5 for lexical candidates and exact float32 cosine search for the 400-record pilot. Query per requirement, never once for the entire prompt. Similarity proposes candidates only; deterministic provenance, lifecycle, applicability, negation, identity, version and rights gates decide eligibility.
- Build an immutable staging index and atomically activate it. Cache embeddings by model/revision/dimension/instruction-template/text hashes. Concurrent queries retain their original snapshot.
- Freeze decisions into a hash-bound `ReferenceBundle` with accepted/rejected/review candidates, matched/conflicting/unknown facts, scores, reason codes, index/model/template revisions and distinct editor-visible versus verification/context projections. Missing cloud rights prevents cloud projection.
- Add a separate `knowledge-v1` API for imports, versioned records/assets, reviews/rights, index build/status, retrieval, bundles and audit events. Add an explicit schema 0.6 adapter without changing v0.5 semantics; legacy requests never enable retrieval silently.
- Add a React/TypeScript/Vite SPA for dashboard, graph, source/assertion editing, asset/region inspection, rights matrix, review queue, conflict/supersession, index status, retrieval playground, bundle inspection and audit history. Serve safe runtime settings from same origin; never compile endpoints or credentials into the bundle.

### Configuration impact

- Add validated knowledge settings for database/blob/index/audit paths; import, archive, record, asset, transaction, API body and result bounds; write/read concurrency; request/build/cleanup deadlines; bind/origin/gateway policy; lexical/dense/fusion/per-requirement/bundle limits; and index lifecycle.
- Extend retrieval settings with explicit managed/external provider selection, embedding artifact identity/path/download policy, model/revision/dimensions/query instruction, CPU/CUDA and selected GPU topology, dtype, batch/microbatch/workers/concurrency, RAM/VRAM budgets, provider deadline, idle lifecycle and cache/temp paths. External profiles continue to reject local model/device claims.
- Add explicit development, Linux/H200 and external-embedding examples. Every active field must be declared. All paths resolve inside the project root. No environment variable, machine path, frontend endpoint, model selector or quality threshold is embedded in source.
- Frontend uses a pinned package manager and lockfile. `node_modules`, pnpm/npm/Playwright caches, temporary trees and build output stay below the project root and remain ignored. CI pins Node 24; the supported engine range also permits the current Node 26 host.
- Every runtime assignment copies this section and returns a row-by-row configuration audit with a non-default override or failure test. Missing rows, ignored settings or unclassified literals block S6-07.

### Acceptance and evidence

- Ingest 400 non-dummy, source/version/provenance-bound records across Vietnamese police/army/navy uniforms, Hanoi and non-Hanoi landmarks, and diverse foods. Report counts by category and by `active`, `draft`, `rejected`, `superseded` and `withdrawn` state; no per-category minimum is inferred without source-feasibility research. Only active human-reviewed records enter production retrieval metrics.
- The bilingual/multi-format evaluation set must include hard negatives from every pilot category and achieve candidate Recall@20 of at least 95% and all-mandatory-covered@20 of at least 90%, with per-category results reported separately. Unsafe automatic acceptance of wrong-version, denied-rights, negated or wrong-identity candidates must be zero; mandatory unknown facts return review.
- At least two embedding requests and two retrieval requests demonstrate real overlap or compatible micro-batching. Concurrent index activation is atomic. Overload, timeout, cancellation, worker failure and shutdown are bounded, and managed model/worker/GPU residency returns to zero after queue drain.
- Unit/property/security tests cover record/version/graph/rights/import boundaries, prompt-injection-shaped data, poisoned graphs, hostile collections, path containment, stale ETags, idempotency, snapshot races and every changed configuration value. Windows/Linux CPU CI must pass without inferring unavailable live hardware.
- Vitest/React Testing Library and Playwright cover import -> review -> activate -> index -> retrieve -> freeze, stale edits, rejected rights, gateway failure, keyboard navigation and secret non-disclosure. All frontend caches and browser artifacts remain project-local.
- End-to-end integration covers an accepted binding standard, context-only evidence, a wrong-variant review, cloud-rights denial, explicit-reference bypass of search without bypassing gates and a no-reference flow.
- Finish with the full Python suite at the existing branch-coverage gate, Ruff, Flake8, strict mypy, compileall, `pip check`, frontend lint/type/test/build/e2e, synchronized rules, link/manifest/staging audit and enforced Windows plus Ubuntu 24.04 CI. Live managed-embedding GPU evidence and external endpoint evidence are reported separately and never inferred from doubles.

### Handoff contract

- **Current status:** Sprint 5 and Sprint 6 are both `TESTING`; C06 failed honestly, and Sprint 6 component code is under final verification from the clean `7eb579d` baseline.
- **What was already done:** Sprint 1-4 are delivered. Sprint 6 implements immutable knowledge/store/import, embedding boundaries, retrieval/index, frozen bundles, schema 0.6 integration, the curator API/service and SPA. No corpus record was auto-approved.
- **What the next agent must do:** Finish final gates and delivery, then produce the reviewed corpus/evaluation set and run the quality/live certification without changing accepted thresholds.
- **What must not be repeated:** Do not inspect secrets, reacquire existing Qwen/SAM/SDXL/FLUX artifacts, rerun C06 automatically, represent WeeLLM as production, silently enable retrieval/fallback, activate unreviewed corpus data, write outside the project root or infer Linux/H200/physical multi-GPU evidence.

## M0: Understand, inspect and prepare

Break down requirements, identify ambiguities, and ask before dependent work. Inspect the actual codebase, upstream interfaces, existing tests and dependency conventions. Identify the CPU-only agent environment separately from the 8GB user GPU and H200 server.

Create/select the project virtualenv and verify interpreter ownership before installation or testing. Validate actual library symbols/arguments against the selected versions. Create research notes with purpose, usage, sources and evidence status. Confirm the project-root/model-path strategy and configurable execution profiles. Record a file/module-level implementation plan and test matrix.

Completion evidence: environment check, codebase mapping, clarified decisions, research index, detailed plan and explicit remaining blockers. No speculative compatibility claims.

## M1: Contracts and boundary tests

Implement typed request/policy/result schemas, registry IDs, hashes, canonical coordinates, configuration validation, model path resolution, capability gates and truthful no-op/review/failure statuses. Add English test descriptions and tiny clearly labeled fixtures.

Test ambiguity rejection, invalid sources/IDs, defaults/overrides, project-local download control, forbidden global caches, policy escalation attempts, malformed geometry and no-op without editor execution. Implement dynamic-queue control flow with one-worker and simulated multiple-worker tests on CPU; do not claim actual multi-GPU inference.

## M2: Real VLM adapter

Implement Qwen3.5-2B GGUF vision through the OpenAI client and local endpoint, correct projector, finite token/time/retry budgets, schema validation and stage prompts. Implement complete request/response handling even if live weights/server are unavailable.

When prerequisites are present and a bounded live test is authorized, ask the same question about different images to verify image dependence. Test negation, ambiguity and no-op, not just JSON syntax. If hardware/models prevent live testing, provide the user-run smoke command and record `not_run` or `blocked`, not pass.

## M3: SAM 3 Transformers and edit-support composition

Implement the actual Sam3Model/Sam3Processor snapshot path, text/box prompts, native-size postprocessing, instance selection, host-subregion/placement/global support and mask provenance. Test non-square images, EXIF/crop mappings, empty and multi-instance results, and cached/uncached feature consistency when supported.

Verify imports/API contracts in the isolated environment. Provide a real GPU smoke script with configurable one/multiple GPUs and output artifacts. Do not fall back to the native repository or SAM 2 to disguise an integration failure. Do not make heavy live inference mandatory in the CPU test suite.

## M4: Real editing adapters with known-good plans

Implement both Gemini and a configured local editor, their distinct capabilities, mask modes, image ordering and raw output handling. Contract tests may use explicit doubles; required production adapters may not be stubs.

Run authorized small live tests with a reviewed plan/reference to separate editor errors from planner errors. Report Gemini and local evidence separately. Check returned geometry, mask semantics and leakage. No secret cloud fallback, reference paste, or hidden crop reinsertion. An unavailable key/checkpoint blocks only the corresponding live test.

## M5: End-to-end orchestration and multiple domains

Connect retrieval, audit, validation, grounding/support, editing, technical checks and visual verification. Implement resume/replay with hash invalidation, owned worker lifecycle, logs, CLI and library entrypoints, bounded queues and configuration-based Single-GPU/Multi-GPU operation.

Exercise the multi-domain cases, no-op, missing objects, protected conflicts, ambiguous instances and failures. A manual plan is not autonomous planning. Independent image jobs may run dynamically across workers; coupled editing remains one coordinated logical task.

## M6: Review, documentation, acceptance and Git delivery

Self-review as if an external coding agent will audit the changes. Update README, synchronized AGENTS/CLAUDE, dependencies, setup documentation, runtime prompt versions, research index, implementation notes and test reports. No TODO-shaped required functions, hardcoded deployment settings, decorative comments or fabricated evidence.

Run the CPU-bounded suite in the virtualenv and provide user-run GPU smoke scripts. Distinguish functional completion, task quality and server SLA. User-device live integration precedes H200 performance acceptance; missing hardware must remain a visible pending gate, not a fake test pass.

When the actual GitHub destination/branch and credentials are confirmed, commit reviewed changes with English messages without a Co-Authored-By trailer, then push normally. Do not publish to an unspecified repository or force-push. Record branch/commit/push evidence or the exact blocker. See [delivery checklist](DELIVERY_CHECKLIST.md).

## Per-task plan format

## R2 WP13 Phase B Sol attempt 2: CPU repair before live comparison

The authorized input is the Phase B runbook and attempt 1's manifest-field failure. First inspect `VlmRequestParameters`, `VisionSettings.request_parameters`, loaded config and all runner attribute reads. Correct only the manifest's effective seed access and add a CPU contract test that derives a fresh profile from `configs/dev.yaml`, loads the real settings, exercises `command_run` through manifest creation with a faked model boundary and GPU probe, and asserts both request and manifest seeds. Mutation-check the old access in copied source under `.tmp/`. Run scoped Ruff check/format and mypy, the runbook CPU list, then the full suite with a fresh project-local pytest base. Any failed gate prevents GPU work. After all pass, execute the runbook with `runs/wp13-planner-a2`, preserving attempt 1 artifacts and existing create-only profile; stop on its first failure. Record commands, exit codes, resource evidence, scores, selection, held-out/adoption/WP10 outcomes, diff state and configuration audit in the new task section. No PM-owned STATUS/PROJECT_CONTEXT/implementation-notes edit, secrets, installation, network, cloud, commit, push, stash or WP12-B2f.

**Configuration impact:** Only manifest reporting of the existing effective planner seed changes: `vision.sampling_seed` in `configs/dev.yaml` and generated evaluation profile maps through `VisionSettings.request_parameters("planner")` to `VlmRequestParameters.seed`. The test checks a non-default seed 73 and the failure mutant. No new setting/default or backend lifecycle is introduced.

## R2 WP13 phase A Attempt 2 (QA correction)

- **Purpose and acceptance:** Repair the independent QA's gold, scorer, manifest, candidate-fidelity and runnable phase B findings without applying a prompt revision or making a live provider call.
- **Inspected interfaces:** `prompt_segments.segment_prompt`/`excerpt_units`, ledger `source`/`depends_on` and blocking issue codes, planner service Qwen-first repair path, `requirement_audit_runtime_from_settings`, WP10 manifest construction, current dev profile and WP9 case file.
- **Files:** Revise held-out annotations once; add tuning annotations; rewrite scorer and move its tests into `tests/unit/`; bind planner sources in WP10; regenerate C/X patch files; add Qwen-only driver and CPU doubles; update runbook, note index, task report and project status.
- **Configuration:** No new model or service schema. Derive every live profile freshly from `configs/dev.yaml`, require an explicit seed, validate managed llama.cpp/Qwen and Gemini-off, use configured timeout with the approved ceiling, keep evidence under the project root. See `R2_WP13_PLANNER_TASK.md` Attempt 2 impact/audit.
- **Failure behavior:** Refuse altered held-out digest, repeated revision, reused label, stale profile, secret/outside paths, existing score output, Gemini route, more than one Qwen repair and unsupported model/runtime. Preserve partial run records and stop owned runtime on every exit.
- **Tests and delivery:** Run scorer, runner, WP10 and planner/ledger/segment CPU tests, then Ruff check and format. Apply/test/reverse each candidate patch. No GPU, network, install, commit, push or stash in this worktree. Live Qwen, semantic quality and downstream requalification remain phase B gates.

For each concrete task, record purpose, acceptance criteria, inspected files/callers, affected modules, verified APIs, configuration changes, failure behavior, CPU tests, GPU tests, documentation updates, risks/tradeoffs, estimates only when justified, and prerequisites. Update the plan when scope changes rather than silently implementing a different task.

Check the latest user-rule coverage in [USER_RULES_TRACEABILITY.md](USER_RULES_TRACEABILITY.md) before delivery.
# R2 WP12-B2f CPU follow-up (2026-09-27)

Implement the reviewed reference aspect bound in the shared sizing helper and carry its required setting through the profile schema, resolved route contract, correction adapter, and both qualification harnesses. Keep the managed listener's existing multiple check: it never resizes. Extend served runtime identity with PEP 610 Git commit and editable status for the requirement-pinned WeeLLM and Diffusers distributions, then bump both served report kinds so older reports fail closed. Preflight the capped geometry probe at two size-multiple squares and strengthen the excluded-module AST check. Update examples and reference documentation, test the failure and non-default paths on CPU, run copied-source mutants, and compute the stale report list with the existing composition and binding scripts. No live qualification or evidence rebinding occurs in this phase.

## R2 WP12-B2f Attempt 2 CPU acceptance (2026-09-27)

Close the independent QA findings before the GPU handoff. Keep the required aspect setting explicit in all test fixtures, resolve definitions-only calls to reviewed imports and exact main guards, reject mixed/editable PEP 610 provenance, and enforce the aspect refusal code/record in both directions. Add a local HTTP non-default tolerance test and a larger-adjacent-rounding case, with copied-source mutants for each defect. Make the two profile tests assert that the intentionally old served schema fails closed. Run focused tests, static checks and the full CPU suite with a unique project-local pytest base; report the exact final line. The GPU agent then stages five distinct fresh HTTP output directories and re-qualifies the ten stale reports after WP13 is final. No CPU-phase evidence rebind or live inference is authorized.
# R2 decision-76/78 WP (2026-09-28, attempt 1)

- **Objective:** Repair A01 trusted source coverage, A03 instance-selection authorization, A08 negative verification, and A12 current documentation before WP8. V09 remains the active planner; no model, provider, or wire `depends_on` change is implied.
- **Interfaces:** Add an explicit coverage verdict to the ledger while preserving `LedgerStatus` meanings. Carry two required validated planner thresholds from `RequirementPlannerSettings` through planner service and ledger construction. Make correction/no-op authorization inspect the verdict. Guard `all` at the support boundary where SAM candidate count is known, using only explicit requirement authorization or a single candidate. Give negative verification kind-aware prompt labels and mapping.
- **Configuration:** Every tracked planner profile declares `min_blocking_uncovered_run_units` and `max_uncovered_unit_fraction`; test factories and relevant doubles follow. Measure the proposed 2 and 0.34 on V09 and available WP9/WP10 saved ledgers before finalizing.
- **Failure handling:** Untrusted coverage and ambiguous multi-instance selection route to review. Do not silently narrow or broaden masks. Keep same-model verification independence gate.
- **Tests:** A01 examples, structural/status separation, profile missing/invalid/non-default overrides; A03 one versus multiple candidate and explicit authorization; A08 both `no spoon` directions. Run copied-source mutations, focused tests, full CPU suite, changed-file Ruff/format/mypy.
- **Documentation and evidence:** Compact `PROJECT_CONTEXT` to one current snapshot plus dated history; correct prompt registry wording; record measurements and decisions in implementation notes and task handoff. Recompute stale WP12-B2f reports and WP10 manifest with their existing scripts; do not rebind.
- **Risks:** Language-neutral units cannot prove semantic completeness. Compound planner requirements and missing wire dependencies remain a separate unresolved limitation. Saved run artifacts may omit information needed for a full recomputation; report such rows honestly. The docs snapshot must retain history and user changes in other files must be left intact.
- **Delivery:** Self-review and report results; no commit/push/stash or STATUS edit in this assignment.

## R2 decision-76/78 Attempt 4 (Astra 1)

Require the existing reviewed execution authorization or stored review bundle alongside ReviewedPlanReplay at both visual entry points. Compare the canonical plan hash to that independent binding before using kinds. Thread the authority through the review operator, Gemini, Images Edit, WP10 and visual adapter/factory. Decode authorizations in two phases so the complete decoded authority validates its visual context before return; preserve strict legacy decoding and the registry stored-review checks. Test missing authority and QA3's fully validated negative-kind alternate plan with matching caller hashes at both entry points, plus unchanged-authority positive controls and copied-source mutations. Search all tests for deployed threshold 2, use 1, and either cover real fixture prompt units or assert review; retain explicitly labelled overrides. Run focused CPU tests, a fresh full-suite basetemp, Ruff/format and configured mypy. Update the task audit, stale inventory and four-part handoff without rebinding or STATUS edits. Risk: circular authorization/context construction must not expose an unvalidated decoded result; historical approvals remain historical. No new dependency or external API is introduced.

## R2 decision-76/78 Attempt 6 (Astra 3)

Decode durable bundle JSON with duplicate/non-finite rejection, explicitly validate its SkipValidation ledger, audit plan (against the existing request context), and reconciliation, then use CorrectionReviewBundle's complete gate validator. Reject legacy/upgraded and needs_review ledgers with precise registry errors; recompute the validated plan hash and bind it to the stored bundle declaration and authorization replay. Derive kinds only from the validated ledger. Thread the context into pre-registration bundle resolution in the operator, preserving the authority class and all downstream registry callers. Replace partial test bundles with complete synthetic bundles. Add real-resolver store tests for QA5 alternate negative plans and v1 ledgers, current/upgraded coverage refusal, plan-hash and kind mismatch, malformed nested fields and positive resolution. Mutation copies must assert import origins and kill recomputation, version and coverage removals; retain positive controls. Run targeted tests, unchanged WP10 stale refusal and read-only stale inventory, then a fresh full CPU suite followed by Ruff check, Ruff format --check and configured mypy. Record exact results, audit and four-part handoff; no STATUS, runs, evidence, dependency or Git writes. Risk: gate fields use SkipValidation, so merely validating the outer bundle is insufficient. The REVIEWED_PLAN runtime artifact is a post-registration authorization receipt, not a separate plan payload; the stored plan bytes to validate are the bundle audit_plan and authorization replay.

## R2 decision-76/78 Attempt 5 (Astra 2)

Separate parsed visual data from registry-resolved review authority. Add a non-Pydantic, guarded-construction immutable binding produced only by registry resolution. Require it at context and builder. Revalidate persisted bundle/job/config/plan/kinds on authorization resolution, retaining destination-right checks before transport. The operator resolves its stored bundle before constructing context; editor routes resolve their authorization binding; WP10 uses the configured registry and refuses unresolved stored manifests with the exact error. The decoder remains a strict parser and returns no authority. Use test-owned registries for positive fixtures and QA4 self-consistent negative-plan/forged-manifest regressions. Prove entry type and registry revalidation guards with copied-source mutations and origin assertions. Run fresh full CPU suite, Ruff/format and configured mypy; record WP10 refusal or success, unchanged stale scopes, audit and four-part handoff. No evidence rebinding or STATUS/Git delivery. Risk: avoid circular decoder/context construction by sharing a private data validator rather than minting authority during parsing.

## R2 decision-76/78 Attempt 7 (Astra 4)

Close QA6's defect class across all durable authorization fields. Inventory both dataclasses and trace each index field to payload, artifact metadata, current config or job. Share index construction between registration and full-record verification, including the existing version-specific ETag over exact stored bytes and created_at equality. Validate index shape/times and artifact ownership/kind/digest. Use a strict versioned wire model for encode and decode, with strict nested validation, explicit legacy projection, no unknown fields, coercion, invalid upgrade markers or timezone-less timestamps. Preserve registry-only authority construction, nested bundle gate validation and every production resolver caller. Add table-driven mutations for every root index/payload field, plus scalar/container/enum/nested failures, unknown/version-specific fields and valid controls. Run copied-source full-index-guard and strict-decoder removals with asserted import origins; require test failures. Verify stored WP10 refusal and unchanged stale inventory read-only. Finish with a fresh full CPU suite, repository-wide Ruff check and format check, configured mypy, field/audit tables and four-part handoff. Risk: strict Python validation rejects legitimate JSON enum/tuple encodings; use strict JSON semantics while retaining exact byte-marker decoding and context-aware replay validation. No STATUS/runs/secrets/Git writes, installs or external services.

## 2026-09-28 decision-76/78 Attempt 8 (Astra 5): cross-artifact bindings

1. Inventory all authorization/support/visual/audit fields and independent request, source, reviewed plan/ledger, reference and SAM counterparts in the task table. Preserve strict codec, full index comparison and opaque authority constructor.
2. In registry resolution, recompute source bytes; retain and compare bundle source ID; validate stored request/source/reference artifact integrity and original submission digest. Bind prompt/policy/dimensions to request and review before token construction. Recheck support evidence identities and approved region sets against the canonical reviewed plan. Validate frozen reference destinations and actual image hashes before token construction.
3. Use synthetic complete stores with refreshed artifact digests/index ETags for table-driven per-field mutants, positive control and named QA7 probes. Document fields without independent durable counterparts; test invariance or downstream refusal without provider calls.
4. Run copied-source source-byte/source-ID guard removals with import-origin assertions; preserve prior regressions. Run full CPU suite with fresh .tmp/astra5 basetemp, then repository Ruff check/format and configured mypy. No GPU/network/install/secret access.
5. Read-only WP10 stale refusal and inventory; final task Configuration audit, precise limitations, four-part handoff and context/contract/lessons updates. No STATUS/runs edits or Git publication. Return BLOCKED if this final authorized attempt fails.
# R2 FLUX correction prompt budget, decision 100 (2026-09-28)

1. Use the diagnosis in `.tmp/flux-prompt-diag/REPORT.md` and the existing SDXL/FLUX reference projections to define a separate compact correction revision. Render each reviewed change, requirement, preservation item, region and reference cue without opaque editor-inert IDs. Keep the V06 compiled instruction as provenance and bind the exact projected transport prompt hash.
2. Add a FLUX-specific plan preflight before a review bundle is stored and repeat the exact token count immediately before Images Edit dispatch. Use the verified project-local tokenizer with the listener's chat-template arguments and no truncation. Return a redacted `needs_review` outcome at the planning gate and an `unsupported` editor result at dispatch when the budget cannot fit.
3. Make the model-bound maximum and selected lower token ceiling, projection revision and exact tokenizer/template repository, revision, manifest and file hashes explicit in FLUX route and listener settings. Advertise the same descriptor in capability evidence and reject mismatch. Update each FLUX-bearing example/profile; historical qualification remains stale and is not rebound.
4. Add CPU tests for job-f fit, complete mandatory coverage, overlong check A and B, descriptor mismatch, non-default override and missing/changed artifact. Run copied-source mutations of the early refusal and preservation guard, then the full suite with a fresh project-local basetemp, Ruff check/format and configured mypy.
5. Update N046 and its index, editor/prompt/contract documents, and the task's row-by-row configuration audit, stale inventory and four-part handoff. Self-review the diff and report without editing protected state or publishing.

## R2 D3 Attempt 1 (2026-10-01): offline safetensors layouts

### Attempt 2 repair plan

1. Derive canonical serialized shapes and optional aliases from pinned Transformers `all_tied_weights_keys`, validated companion tie metadata and actual parameter identity on meta. Require canonical keys; check stored aliases for shape/dtype; count unique materialized storage once. Test both FLUX layouts with tiny real pinned classes, both serialization forms and missing canonical/undeclared-tie failures.
2. Add independent RAM, VRAM and reserve admission tests before loader/device calls, and tracked negative tests for unsafe links, foreign repository/revision, companion identity at `_expected_shapes`, and every offline flag. Rerun copied-source reviewer mutants/probes with import-origin assertions and unique output directories.
3. Fail served startup precisely for new identities pending P4 qualification support; restore GGUF capability gates. Mirror discarded Qwen logits before device transfer, refuse unsupported dtypes precisely and document retained wire names and parent-process import cost.
4. Inventory every affected hash scope, report and dependent authorization from tracked profiles. Preserve historical bytes. Explain official-only Qwen single-file provenance and no current qualified served route.
5. Run D3/evidence scope, the 18 reviewer regression files, Ruff check/format and win32 mypy. No full suite, download, live load, GPU/provider call or Git mutation. Update notes/index, configuration audit, state/handoff and refreeze all candidate hashes. Fresh independent review and P4 live requalification remain PM work.

1. Add explicit optional safetensors package settings to LocalEditorSettings. Preserve existing GGUF profiles and identities. Require layout, component paths, key convention and immutable manifest identity; validate both supported family/task combinations and reject mixed legacy bindings.
2. Add header-only package preflight and registered descriptors. Use the existing artifact-manifest schema for source, revision, file size/hash and project containment. Check complete tokenizer/processor, scheduler, model configuration and weight closure. Derive exact tensor shapes with pinned classes on meta; use the pinned single-file converters on meta tensors to prove remapping without reading payloads.
3. Carry the selection through the service and private worker. Load snapshots with task-specific Diffusers from_pretrained and component files with transformer from_single_file plus a local companion pipeline. Enforce configured materialized-weight RAM/VRAM budgets, retain finite checks, VAE controls and teardown, and give these paths distinct model/provider/runtime identities. No existing evidence is rebound.
4. Test all four family/layout combinations with tiny CPU safetensors fixtures: pass, companion/key convention/shape/missing/extra/format failures, immutable manifest failures, containment, non-default configuration, loader calls and worker transport. Retain GGUF regressions.
5. Record pinned API evidence in N011 and its index; update editor/storage docs, implementation notes, status and context. Run focused suites, Ruff check/format, configured mypy, and one full suite. Complete the task audit/handoff and freeze every changed/added file against b677008. No Git delivery, network, installation, GPU or live model loading.

Risks: snapshot sharding must bind every shard and its index; converters may silently leave unknown names, so exact post-map coverage and original-key convention are both mandatory. CPU synthetic validation does not qualify hardware fit, concurrency, image quality or new capability evidence.

## R2 D5 Attempt 1 implementation plan (2026-10-01)

- Add `linux_process_ownership.py`: a single-threaded dedicated subreaper per
  owned tree, enabled and verified before launching any work. A private socket
  detects caller death; workers cannot inherit its supervisor endpoint.
- Adopt orphaned/session-escaping descendants. Signal only unreaped direct
  children, whose PIDs cannot be reused; reap repeatedly until `ECHILD`, with
  configured TERM and KILL deadlines. Report proof over bounded internal IPC.
  Missing Linux primitives/procfs, malformed IPC or incomplete cleanup fail closed.
- Route `editor_process.py`, FLUX HTTP and Qwen HTTP through this adapter on Linux;
  preserve Windows Job creation, signalling and cleanup. Include the new module
  in each affected qualification hash scope and import-closure test inventory.
- Reuse validated startup/shutdown/kill/HTTP teardown settings; no mechanism
  selector or cgroup path is necessary for a mandatory safety boundary.
- Add Windows-runnable mock-contract failure/configuration tests and skip-guarded
  Linux real-process tests for setsid, double fork, SIGTERM refusal and caller death.
- Run focused ownership/editor/qualifier suites, Ruff check/format, strict mypy
  for win32 and Linux, then one full CPU suite. Linux real-process/GPU validation
  is `not_run` locally and remains a CI/host gate.
- Update design evidence, documentation, status/context and the brief audit;
  freeze every difference from `b677008` in `.tmp/review/candidate-manifest.json`.
  PM owns independent review and Git delivery; do not commit or push.

## R2 D5 Attempt 2 plan (2026-10-01)

1. Preserve failed-launch handles; half-close owner writes and require done/reaped
   plus guardian exit zero. Pin unhealthy adapter state and refusal of reuse.
2. Keep the guardian alive on enumeration, signalling and deadline failures;
   enforce an absolute initial TERM/KILL window, emit unverified, continue owning
   and SIGKILL/reaping direct children until ECHILD. Record D-state limits.
3. Carry bounded prerequisite codes and test real handshake error mapping through
   both qualifier preflight paths. Bound all stop blocking steps by one deadline.
4. Pin negative completeness/proof/argv/fd/parser/bound guards, both HTTP runner
   configuration call sites, and nested Linux guardians. Keep Windows branches.
5. Run the four requested focused files (retain known native launcher failure),
   Ruff check/format, flake8 and both mypy platforms; rerun/adapt reviewer harness
   anchors to the new code and tracked tests, preserving original artifacts.
6. Update N050/docs/context/stale path inventory/configuration audit and report;
   refreeze exact candidate SHA-256. Full suite, Linux real processes, GPU,
   providers, installs and Git publication are not_run or prohibited here.

## Attempt 4 repair plan (2026-10-01)

State: REVIEWING. Repairs for both Attempt 3 reviews (Sol 6.1 NOT READY, Opus 5.5 READY with P3s) and the PM adjudication completed on CPU, without provider calls, installs, GPU work, canonical-ledger access or Git delivery. Everything that touches hashed source landed before the freeze.

1. P1-A: derive each slot's baseline and intervention colour from a per-run nonce over eight vetted RGB-cube corners (levels 25 and 230, at least 205 units apart); bind the nonce and palettes in report schema 4 (fixture/metric v4); regenerate requests and recompute the metric from the nonce in the loader; raise the tolerance cap to 0.2; add ordinal/length/hash proxy and equal-pixel/different-encoding controls; state the threat model.
2. P1-B and Opus P3-B: bind per-call facts (logical-call digest, sequence, state, attempt count) in the report and the witness; the loader requires the exact ledger row per call without any file identity; the witness is written only after the harness sees that row in the `dispatch_started` state; correct the witness wording; document that wholesale forgery by an administrator is out of scope.
3. P2-C: validated project-relative POSIX ledger path in reports and bindings; refuse absolute, drive and traversal forms.
4. Opus P3-A: preflight also constructs and closes one client (`GeminiEditorAdapter.preflight_client`) and probes the accounting namespace; document the remaining claim window.
5. Opus P3-C/D: tracked tests that kill v2 and v10; state the assumptions of the influence claim.
6. Validate with the requested focused suites, Ruff, Windows mypy and one run each of the adapted mutant and probe scripts on project copies; refreeze the manifest (the 140-module closure is unchanged because no project import was added).

## Attempt 3 repair plan (2026-10-01)

State: REVIEWING. Repairs for both Attempt 2 re-reviews (Sol 6.1, Opus 5.5) and the PM's P2-2 decision completed on CPU, without provider calls, installs, GPU work, canonical-ledger access or Git delivery.

1. P1: replace the A/B matrix with one baseline call (four ordered references) plus one intervention per slot that changes only that slot (5 calls, 1 reserved diagnostic, 6 total under decision 106). A slot passes only if its quadrant follows the new reference, loses the baseline colour and every other quadrant keeps the baseline colour. Fixture/metric v3, report schema 3 with per-slot comparisons the loader re-derives from retained bytes; first failure ends the run; `exercised_reference_count` is 0 or 4. Withdraw the overstated four-slot claim in N018 and the task audit.
2. P2-1: zero-cost preconditions (key load, `GeminiEditorAdapter.preflight` of every request) before any durable state; each witness is written in the adapter's `pre_dispatch_validate` hook after the reservation; a restart needs zero reservations and zero witnesses.
3. P2-2 (PM decision, conservative and reversible, pending user review): the loader checks only portable facts (ledger path, instance ID, minimum call count, witness digests when present); OS file identity is kept only on the execution path. Document that nearly any later commit to scoped modules stales a report and that renewal needs a new budget decision.
4. P3-1/P3-2: provisioning refuses when the canonical ledger is missing, validates everything first, creates the namespace atomically (staging plus rename) and prints the instance ID for `tasks/STATUS.md`. P3-3: tracked tests for the surviving Opus mutants, three lock messages (concurrent, stale after crash, unprovisioned; never auto-clean) and the margin comment.
5. Validate with the requested focused suites, Ruff, Windows mypy and one run each of the adapted reviewer mutant/probe scripts on project copies; refreeze the manifest.

## Attempt 2 repair plan (2026-10-01)

State: REVIEWING. Repairs and requested CPU validation completed for both independent NOT READY reviews without provider calls, installs, GPU work, shared-ledger access or Git delivery.

1. Bind D2 to `requirement_planner.gemini_call_ledger_path`. Add explicit, create-only first provisioning of a fixed project-local D2 binding directory; ordinary execution requires it, validates ledger instance/file identity, and preserves immutable invocation/call witnesses across restarts. Serialize D2 invocations with exclusive ownership. Loader reads the existing ledger without bootstrap and checks instance and count.
2. Version the fixture/report to v2. Vary every ordered slot between A and B, retain per-slot expected/alternate fractions, and require all slots to pass. Stop after a failed first pair. Bind mask transport and grant only the exercised profile.
3. Derive the frozen D2 implementation inventory from the exact project-import closure; add independent completeness and mutation tests. Derive tolerance/margin bounds from fixture colours and enforce them in strict options parsing at producer and consumer.
4. Add adversarial budget, ignored-slot, duplicated/order-confused slot, same-length candidate swap, threshold-only and early retry-refusal tests. Re-run the requested focused suites, Ruff, Windows mypy and both reviewers' probes/mutants, preserving honest obsolete-script outcomes.
5. Update Attempt 1 documentation, staleness inventory and completion/audit/handoff; refreeze the manifest after validation. PM handles integration and fresh independent reviews before live allocation.

## D2 Attempt 8 narrow plan (2026-10-01)

1. Preserve Attempt 7 freeze; audit exception ownership and SQL-row versus filesystem effects.
2. In gemini_reference_smoke.py, contain secondary BaseException in recording while draining owned count work; explicitly chain cancellation and re-raise the primary. Protect single-attempt invocation-lock cleanup; refuse D2 report directories with failure.json. Correct row/token wording without immutable SQLite reads.
3. Add tracked event-driven cancellation, count/witness/write failure, lock teardown, sidecar and contradictory-report regressions. Keep shared gemini_smoke.py unchanged.
4. Run eleven focused CPU files, manifest-file Ruff checks, win32 mypy, A7 replay at parallel 2 and narrow new mutants, and one host check. Preserve logs, audit every changed behavior/literal, correct A7 audit rows, refreeze and delete owned temporary trees. No provider/network/GPU/Git delivery. P3-3 remains a documented residual; independent review belongs to PM.

D2 Attempt 8 plan outcome: scoped implementation, 537-pass focused validation, static checks, 76 killed mutation checks plus two documented equivalents, unchanged host fingerprint and documentation/audit complete. REVIEWING pending PM-owned independent review; P3-3 deferred. Freeze/cleanup follow the task report; no Git delivery.

## 2026-10-01 B3 TLS qualifier Attempt 1

State: IMPLEMENTING. Follow the authoritative scope and detailed plan in
[R2_B3_TLS_QUALIFIER_TASK.md](R2_B3_TLS_QUALIFIER_TASK.md), including its completed Configuration impact.
Use existing endpoint/key/CA/listener settings; add test-only served schema versions with separate
path-independent producer/consumer identities. Preserve normal schema/hash formulas and all historical bytes.
Validate TLS/key use through CPU loopback endpoints, per-identity adversarial and copied-source mutations;
then focused suites, import closure, Ruff, mypy and one full suite. Update documentation and freeze a manifest.
Risks: changed implementation bytes stale existing live qualification; no rebind, GPU, providers or Git delivery.

### B3 qualifier author gate outcome

BLOCKED at full-suite acceptance: 267 focused tests and static gates pass, but the one
full run failed on unavailable worktree root-venv and Qwen processor prerequisites.
The source implementation is ready for a frozen-candidate review, not for release.
Follow the task handoff and manifest; PM resolves environment/scope, then full gates
and fresh security reviews before integration and live requalification.
## P3-A2-3 CA block (2026-10-02)

1. Use existing validated B3 context as the only scope switch. Compare both the absolute, lexically normalized configured path and its resolved target against canonical project `.secrets`, the active run private root and each `.tmp/<run>/.secrets`; reject device namespace path spellings with the fixed TLS CA unavailable error.
2. Keep the same checks on initial location validation and the required-file recheck before stat/TLS parsing. Preserve normal-mode behavior, public CA acceptance elsewhere under the project root, and existing hash formulas/schemas.
3. Add generated-dummy-CA regressions for active-run public acceptance, direct other-run refusal, traversal, inward and outward junctions, host-conditional outward symlink, both Windows device prefixes and fixed-message redaction.
4. Run the two focused loopback files once, changed-file Flake8, `ruff check` and `ruff format --check` over `src tests`, and mypy once using the canonical read-only venv and worktree-local temporary paths. Run 3-6 mutants for changed lines only; no full suite.
5. Complete the configuration audit and handoff; write `.tmp/ca2/candidate-manifest.json` with `.tmp/ca/candidate-manifest.json` as its previous manifest; delete generated scratch trees and report remaining `not_run` items. No Git publication.

## P3-A2-3 Attempt 3 (2026-10-02)

IMPLEMENTING: follow the completed Configuration impact and detailed plan in
`.tmp/ca3/task-brief.md` and `R2_P3A23_CA_BLOCK_TASK.md`. Centralize conservative
component identity, preserve Windows short-name lexical identity, reject streams,
and track outward junctions for project/active/other-run private roots. Run only
the requested focused tests/static checks and 3-6 new-line mutants. Keep prior
candidate evidence intact; no real secrets, installs/network, GPU/provider or Git delivery.

Attempt 3 author outcome: shared equivalent-component identity, native Windows
long-name adapter and stream refusal implemented; project/active/other outward
junction coverage added. Required CPU/static gates and six new-line mutants pass.
REVIEWING; see task audit and `.tmp/ca3-final.md`. Cleanup is policy-blocked; no
full suite, network/install/provider/GPU or Git publication occurred.

## P3-A2-3 Attempt 4 (2026-10-02)

IMPLEMENTING: narrow PM fix list only. Completed Configuration impact and detailed
plan: .tmp/ca4/task-brief.md and R2_P3A23_CA_BLOCK_TASK.md. Add mypy-narrowable
Windows guards, normalize extended drive prefixes in private comparisons, track
regressions, document F2 residual. Run required checks once and three focused
new-line mutants; preserve prior evidence and clean ca4 scratch. No publication.

Attempt 4 author outcome: REVIEWING. All PM fixes implemented/recorded; full
Configuration audit, check failures/corrections and mutant evidence are in the
task file and .tmp/ca4-final.md. Both mypy platforms pass. Cleanup policy-blocked.

## R2 D6 Attempt 2 (2026-10-02)

Implement the PM-triaged persistence, reviewer integrity and serialized measurement fixes only. Configuration impact: .tmp/d6a2/task-brief.md. Extract shared durable integrity; require it at human ACCEPT without automated quality checks. Settle persistence/non-reviewable records in NEEDS_REVIEW. Preserve absent measurement counts and require explicit measured-verification identity after replay. Convert both reviews' probes into tracked regressions; old probes superseded. Run focused coordinator/primitive/pipeline/runtime/hash-scope tests, required static checks, both mypy platforms and 3-8 sequential changed-line copied-source mutants with origin assertions. Self-review every dimension, complete the audit, correct contradicting docs, chain manifest, hand off and clean owned scratch. No new module, dev profile change, native/mixed/non-production/no-op semantic change, credentials, runs, installs, network, GPU/provider, commit or push. Risks: legacy zero summaries must pause; human quality acceptance must still reject corrupt bytes.

D6 Attempt 2 author outcome: REVIEWING. One PM list fixed; 288 tracked cases covered by passing evidence, all required static checks and eight changed-line mutants pass. See task file audit/self-review and .tmp/d6a2-final.md. No full suite, provider/GPU or publication; fresh delta review next.

## R2 D7a attempt 1 (2026-10-02)
Backend execution plan: see [task brief, Configuration impact and implementation plan](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-1-d7a). Additive contracts, schema-4 migration/head guards, bounded curator routes, index filtering and conflict freeze gate; focused tests and static/mutation checks precede uncommitted handoff. SPA remains D7b.

## R2 D7a attempt 2 (2026-10-02)

Implement the PM-triaged fixes only; detailed modules, interfaces, configuration impact, transaction/error handling, tests, docs, risks and delivery steps are in [Attempt 2](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-2-d7a). No cascade, model/hash change, new runtime module or publication. Validate graph inside the write transaction and snapshot evidence before new freezes, promote probes to regressions, run serial focused/static checks and targeted copied mutants, clean owned scratch and chain the manifest.

## R2-D2 diagonal-two revision (2026-10-02)
Implement the final two-reference specification in R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md, Attempt 1 implementation plan. Scope: existing smoke module, isolated tests and docs. Preserve four-reference requests and qualification gates. Use a distinct report and create-only accounting namespace bound to the canonical ledger offset; reuse preflight, locking, witnesses and failure recording. Validate options, serial CPU tests, static checks and targeted copied-source mutants before uncommitted review handoff.

## R2-D2 Attempt 2 (2026-10-02)
Close only F1-F3 and PM wording notes; detailed scope, configuration impact, failure handling, tests, risks and delivery are in the task's Attempt 2 section. Serial CPU and three targeted mutants; no live calls or publication.
# R2-P6 B3 launcher: Attempt 1 resumed, 2026-10-03

PM selected bounded active lease observation without a producer/schema change. The detailed module/interface/settings/failure-path/test/delivery plan and pre-edit Configuration impact are in [the task brief](R2_P6_B3_LAUNCHER_TASK.md#attempt-1-resumed). Implement new launcher/CLI module only; preserve existing runtime evidence closures and tracked profiles. Complete serial CPU tests, platform lint/typing, targeted mutants, owned cleanup and manifest before PM-owned review/live integration.

### B3 launcher Attempt 2 delta plan (2026-10-03)

Execute T1-T7 as mapped in tasks/R2_P6_B3_LAUNCHER_TASK.md: owned-tree cleanup with first-error retention; correct subset device semantics; shared abort and nonwaiting pool cancellation; configured public SAM/editor probes; generated-tree ignore rules and reviewer-mutant regressions. No contract, dependency, correction authorization or bound-profile changes. Finish with lean changed-file gates, focused changed-line mutants, one final serial suite, scratch cleanup and manifest refreeze. Independent delta review and live acceptance remain PM-owned.

N1 accepted at Attempt 8 (decision 137); capability cost recorded in [N1 acceptance](R2_C2R_RESIDUALS_TASK.md#n1-acceptance). F4 Attempt 1 code is accepted in CPU/source scope under decisions 137 and 138 after Sol 6.1 READY and Gemini READY, with PM fix `6283edd`; the single final Opus integration review returned READY and F4 was merged into main as `eb2c0e4`. See [F4 acceptance and configuration audit](R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance). Exact proposals execute only through the existing registry/W2 child; `review_required` stays unchanged. GPU live, Linux live, CI and quality/performance are `not_run`. All seven affected top evidence scopes requalify in the final GPU batch; historical evidence is not rebound.

### F4 acceptance documentation plan (2026-10-04)

Read the accepted plan/task, both READY reviews and actual proposal/authority/operator/store/registry/CLI/profile paths. Update only behavior affected by F4 in architecture, operator and configuration docs, the historical placement audit/index and PM records; retain prompt/agent-rule contracts. Record G1–G5, rejected alternatives, residuals and the unchanged-caller typing lesson. Validate all relative links in changed documents with an owned scratch script, remove that script/tree, refreeze the manifest including all docs and three PM fix files, require `bad 0`, and check the final docs-only diff. No runtime/test/config edits, network, installs, commit or push. Final Opus review, integration and live requalification remain PM-owned.
