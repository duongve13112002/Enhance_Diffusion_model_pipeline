> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP7: external Images Edit routes in durable correction, runtime profiles and test-only mocks

## Task brief

- **Task name:** R2-WP7-EXTERNAL-IMAGES-EDIT.
- **Responsible role:** Developer and AI Engineer.
- **Task difficulty and assigned model:**
  - Hard. It adds a new correction candidate executor, a data-policy classification and reference-rights projection changes.
  - Claude Code, general-purpose agent on Claude Opus 5.5 (`opus`), following `.claude/agents/opus-implementer-high.md`.
  - Independent QA follows with `.claude/agents/opus-qa-high.md`.
- **Reasoning effort and reason:**
  - high. The executor must meet the same reviewed-authorization, verification and cancel/cleanup contracts as the managed routes.
  - The data boundary decides whether private images and references leave the user's infrastructure.
  - The host does not enforce effort per call; the definition records the intent.
- **Preloaded skills:** config-audit, handoff-report.
- **Objective:** an `openai_images_edit` route pointing at a self-hosted vLLM-Omni (FLUX.2 Klein) or SGLang Diffusion (Qwen-Image-2.1) server, or at a third-party provider, works as a real durable-correction candidate route, selected by configuration only.
- **Current status:**
  - WP0-WP6 are done and pushed.
  - No real vLLM-Omni or SGLang endpoint exists (user decision, 2026-09-25), so live results stay `not_run` and behavior is proven with test-only mocks.
- **What was already done:**
  - [N030](../docs/note/N030-openai-compatible-runtime-protocols.md) with a PM addendum records the runtime protocol facts. Read it and do not redo it.
  - [N034](../docs/note/N034-external-images-edit-data-boundary.md) records the code inspection and the user decisions that define this task. Read it first.
  - The adapter already exists: `src/image_correction/openai_images_editor.py`, with factories in `external_openai_services.py` and CPU contract tests. Today nothing in the correction path constructs it.
  - The existing example profile is `configs/external-openai-images.example.yaml`.

### User decisions this task implements (2026-09-25, see N034 and `tasks/STATUS.md` items 5-10)

1. **Data boundary.**
   - Every `openai_images_edit` route declares a required `data_boundary: self_hosted | third_party`, with no default.
   - `third_party` keeps today's cloud handling: it needs `policy.allow_cloud` and uses the cloud editor and verifier projections.
   - `self_hosted` needs no `allow_cloud` and uses the normal `editor_projection` and `verifier_projection`.
   - `self_hosted` still requires HTTPS plus a service key file for any non-loopback endpoint.
   - Replace the protocol-set test at `correction_production.py:139`, `:487` and `correction_review_operator.py:233` with a single helper that reads the selected route's classification.
   - Gemini stays `third_party` by invariant. `project_editor_v1` stays project-operated, which means not cloud.
2. **Correction executor.**
   - Add a real candidate route executor for `openai_images_edit`, alongside `_RouteExecutor` and `GeminiCorrectionRouteExecutor`. It covers:
     - capability loading from the route's hash-bound evidence;
     - reviewed authorization and destination references;
     - technical verification;
     - `supports`, `execute` and `cancel_and_cleanup`.
   - Remove the protocol refusal in `correction_production_from_settings` and `candidate_routes_from_runtime` only for this executor. Keep every capability and evidence gate fail-closed.
   - A route whose evidence is absent or the all-zero example digest must fail composition exactly as today.
3. **Per-request extension fields.**
   - Each route declares an explicit allowlist, for example `seed` and `strength`.
   - A field may be sent only when it is on the list and the route's capability evidence proves it.
   - Anything else is rejected before transport: the adapter still refuses unknown fields and arbitrary backend extensions.
   - Replace the blanket `openai_images_seed_unsupported` with this rule. A seed on a route that does not allow it keeps a precise rejection code.
   - WP8 needs the same seed across editors, which is the reason for this change.
4. **Mask encoding per route: `openai_alpha`, `binary` or `none`.**
   - `openai_alpha` means a PNG whose alpha is only 0 or 255, where transparent means editable, at the same size as the source.
   - The adapter converts the project's binary support mask to the declared encoding and validates it.
   - SGLang Qwen-Image-2.1 is `none`, because its `mask` field is a no-op.
   - The evidence's `mask_transport` must agree with the declared encoding.
5. **Planned for WP12, not this task.** `editor-serve` will expose `/v1/images/edits` for SDXL, FLUX.2 Klein and Qwen-Image-2.1, and correction will then reach local editors only through this executor.
   - Design the executor and adapter so a managed local service can later be one more `self_hosted` route.
   - Do not put SGLang- or vLLM-specific branches in orchestration: runtime differences live in route configuration and evidence.

### Scope and affected files

- **Runtime:**
  - `config.py`: route fields, validation and cross-field rules;
  - `openai_images_editor.py` and `external_openai_services.py`;
  - `correction_production.py`, `correction_review_operator.py`, `candidate_coordinator.py`;
  - `correction_composition.py`, if needed;
  - `reference_pipeline.py` and `correction_runtime.py`, only if the classification needs it.
- **Example profiles:**
  - `configs/external-vllm-omni-flux2-klein.example.yaml`
  - `configs/external-sglang-qwen-image-2-1.example.yaml`
  - Update `configs/external-openai-images.example.yaml`, whose route becomes `third_party`.
  - Each carries exact provider, runtime, runtime version and model identity, plus `data_boundary`, extension allowlist, mask encoding and reference limits from N030:
    - vLLM-Omni FLUX.2 Klein: at most four input images including the source, HTTP 400 beyond that.
    - SGLang Qwen-Image-2.1: the reference cap is unconfirmed. Advertise nothing beyond what evidence supports and record why.
    - Source and references go as ordered repeated `image` parts, source first.
  - `configs/dev.yaml` keeps `editor.openai_images: null`; no endpoint exists.
- **Test-only mocks** under `tests/`, for example `tests/support/images_edit_mocks.py`. One loopback mock per runtime. Each emulates:
  - multipart source plus ordered references;
  - accepted and rejected fields, including extension fields;
  - reference limits;
  - the response schema;
  - error statuses 400, 413, 422, 429 and 5xx, with FastAPI `{"detail": ...}` bodies;
  - slow responses and timeouts;
  - truncated and oversized bodies.
  - Mocks never claim facts that N030 marks unconfirmed; a test documents each such assumption.
- **Tests:**
  1. Contract tests run the real adapter against each mock and assert the exact multipart request, including mask encoding and extension fields, and the handling of every error class.
  2. A durable-correction test drives a job through the new executor against a mock with test-owned evidence. It asserts the candidate is verified or rejected, and that the job ends in the right state on each error class, on cancel and on deadline.
  3. Data-boundary tests. `self_hosted` with `allow_cloud=false` is accepted and uses the local projections. `third_party` with `allow_cloud=false` is rejected. A missing `data_boundary` fails validation. A non-loopback `self_hosted` endpoint without HTTPS or a key file fails validation. Cover all three former protocol-set sites.
  4. Extension-allowlist tests. An allowed and proven `seed` is sent. A seed not on the list is rejected with a precise code. An unknown field is rejected.
  5. Mask-encoding tests. The `openai_alpha` conversion is exact. `binary` passes through. `none` refuses a native-mask requirement. An encoding that disagrees with the evidence fails.
  6. Profile tests. Both new examples load, and `tests/unit/test_editor_route_profiles.py` gets their rows. A test proves no profile, CLI path or factory can resolve to a mock.
- **Documentation:**
  - `docs/editors.md`: capability table rows for both external routes, with live results `not_run`, and the data-boundary rule.
  - `configs/README.md`: how to point a route at a server and choose `data_boundary`.
  - `docs/architecture.md`, where the route list is described.
  - N030 and N034 plus the note index, if facts change.
  - `implementation-notes.md` and this file's completion report.
  - The PM owns `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `tasks/LESSONS_LEARNED.md`. Report lessons in the handoff instead of editing them.

### Evidence-hash consequence (PM decision, recorded)

- `config.py`, `cli.py`, `correction_production.py`, `correction_composition.py` and `candidate_coordinator.py` are in the `IMPLEMENTATION_FILES` hash lists of `flux2_private_http.py` and `qwen21_qualification.py`. This task will therefore stale the FLUX HTTP and Qwen qualification evidence.
- WP10 and WP11 also edit `config.py`, and WP12 re-qualifies every editor. The R2 plan already accepts stale editor evidence until WP12's single re-qualification pass. The dev FLUX route cannot serve from WP7 until WP12.
- Do not re-run GPU qualification in this task.
- Do not edit `editor_service.py`, `editor_process.py`, `editor_worker*.py`, `flux2_*`, `qwen21_*` or `scripts/`. If a change there seems required, stop and report it.
- Record the exact list of reports this task stales in the completion report.

### Expected output

- The runtime changes, profiles, mocks and tests above.
- Evidence labelled `unit` and `mock_contract`; live qualification `not_run`.
- The completion report, Configuration audit and Handoff below.

### Acceptance criteria

1. Every numbered test group above passes on Windows. Every wait is bounded; mocks use loopback, OS-assigned ports and teardown that stops every server.
2. No evidence or capability gate is weakened. The all-zero example evidence still fails composition, and third-party cloud handling is unchanged.
3. Every new field has validation, an example-profile entry and a non-default override or failure test.
4. Gates:
   - `ruff check` and `ruff format --check` on src, tests and scripts;
   - `flake8 src tests`;
   - the bare `python -m mypy` (the CI scope);
   - `python -m compileall -q src tests`;
   - the full suite with branch coverage ≥ 85% (`pytest -q --cov=image_correction --cov-fail-under=85`, with TEMP and TMP under `.tmp`);
   - `cmp AGENTS.md CLAUDE.md`;
   - `git diff --check`.

### Constraints and security cautions

- Use the project `.venv` only. Caches and temp stay under the project root.
- No network, downloads, GPU or paid calls.
- Never open, display, search, copy or hash `.secrets/` contents. Tests use dummy test-owned key files inside a project temp directory.
- Write LF line endings only; use the Write tool or explicit LF bytes, never Python `write_text` on Windows.
- Never log a service key, image bytes or a full private path.
- Do not invent a shared contract between vLLM-Omni and SGLang.
- Commit nothing; the PM commits after independent QA.
- Read `tasks/LESSONS_LEARNED.md` first.

### What must not be repeated

- Do not redo the N030 research or the N034 inspection.
- Do not touch the flaky-test change set (`correction_jobs.py`, `gemini_call_ledger.py`, `knowledge_store.py`, their tests, `test_editor_service.py`, `R2_FLAKY_TIMING_TESTS_TASK.md`). It is committed separately before this task starts.

### Configuration impact

- **Route identity** (`editor.openai_images.*` and `editor.services.<id>`, `config.py` around 1458, 1581 and 2653):
  - `provider_id`, `model`, `protocol_revision`, `base_url`, `allow_remote_endpoint`, `service_api_key_file`;
  - new runtime and runtime-version identity fields.
- **New per-route fields:**
  - `data_boundary` (`self_hosted | third_party`, required);
  - an extension-field allowlist (for example `seed` and `strength`);
  - `mask_encoding` (`openai_alpha | binary | none`).
- **Existing limits:**
  - `max_reference_images`, `max_concurrent_requests`, `request_timeout_seconds`;
  - the byte, pixel and prompt limits, `transport_retries`, `backend_extension_policy`;
  - `capability_evidence_path` and `capability_evidence_sha256`;
  - route `production_eligible`, `evaluation_only` and `resource_domain`.
- **Correction budget rules:** the job budget must cover planning plus ordered routes times the candidate time (the WP5 rule), including the external route's `request_timeout_seconds` or remote deadline.
- **Profiles:** the two new examples plus `external-openai-images.example.yaml`. `configs/dev.yaml` is unchanged.
- **Mocks:** test doubles, not runtime settings. Their ports, delays and limits are test-only literals.

## Completion report

Implementer: Claude Code, Claude Opus 5.5 (`opus`) following `.claude/agents/opus-implementer-high.md`, high effort, skills config-audit and handoff-report. Nothing is committed. Evidence is `unit` and `mock_contract` only; live qualification against vLLM-Omni, SGLang Diffusion or any third-party provider is `not_run`.

**Runtime changes:**
- `config.py`:
  - `OpenAIImagesEditorSettings` gains the required fields `data_boundary`, `runtime_id`, `runtime_revision`, `mask_encoding` and `extension_fields` (`tuple[Literal["seed"], ...]`, unique, at most 8).
  - `EditorSettings.openai_images_for_route`, `route_data_boundary` and `route_uses_cloud_boundary` classify every route.
  - Correction composition rejects more than one enabled Images Edit route. It adds the route's `request_timeout_seconds` to the candidate-stage budget. (The follow-up moved the `third_party` `allow_cloud` check to `RuntimeSettings`; see below.)
- `openai_images_editor.py`:
  - Evidence revision `openai_images_edit_probe_v2` adds `runtime_id`, `mask_encoding` and `extension_fields_tested`. `none` holds exactly when the evidence's mask transport is `none`.
  - The config checks exact runtime identity, mask-encoding agreement and extension evidence.
  - `encode_route_mask` does the `openai_alpha`/`binary` conversion; the converted mask counts toward the byte budgets.
  - The allowlisted `seed` is sent via `extra_body`.
  - New precise codes: `openai_images_native_mask_unsupported` and `openai_images_seed_not_allowed`, plus the HTTP status codes listed in `docs/editors.md`.
  - `openai_images_capabilities_from_config` derives `EditorCapabilities` from evidence only.
- `external_openai_services.py` maps the new fields.
- New `openai_images_correction_route.py`: `OpenAIImagesCorrectionRouteExecutor`, modelled on the Gemini executor.
  - At construction it requires the exact identity and evidence-derived capabilities.
  - Before each call it re-checks authorization, source hash, job policy, capabilities and destination.
  - Timeouts are bounded. SAM, visual and owned-call cleanup run on success, failure, cancel and deadline.
- `correction_composition.py`: `CorrectionEditorRoute.verify_with_diagnostic_support` (default `False`); the new executor sets it.
- `correction_production.py`:
  - The protocol refusal is removed for `openai_images_edit` only, and the executor is built with a lazy `ProjectSecretCredentialProvider`.
  - Evidence errors become `CorrectionProductionError("OpenAI Images route evidence is unavailable or invalid")`.
  - Both `cloud_editor` sites use `route_uses_cloud_boundary`.
- `correction_review_operator.py`: the third site uses the same helper.
- `candidate_coordinator.py` accepts the protocol.

**Profiles:**
- New `configs/external-vllm-omni-flux2-klein.example.yaml` and `configs/external-sglang-qwen-image-2-1.example.yaml`: `self_hosted`, `allow_cloud: false`, `evaluation_only`, `mask_encoding: none`, `extension_fields: [seed]`. References: vLLM-Omni allows source + 3; SGLang allows source only (its cap is unconfirmed). Both use the all-zero digest.
- `configs/external-openai-images.example.yaml` becomes `third_party` with `openai_alpha`, no extensions and placeholder runtime identity.
- `configs/dev.yaml` is unchanged (`openai_images: null`).

**Mocks:** `tests/support/images_edit_mocks.py` provides loopback `ThreadingHTTPServer` doubles on OS-assigned ports.
- There is one profile per runtime (vLLM-Omni FLUX.2 Klein, SGLang Qwen-Image-2.1, OpenAI reference).
- They inject faults: status, delay, truncated, oversized and malformed JSON.
- Their error bodies use the FastAPI `{"detail": ...}` shape.
- Teardown is bounded, and a context manager stops every server.
- Each assumption that N030 marks unconfirmed is listed and asserted in `test_mock_assumptions_are_documented_not_invented`.

**Tests (all new files pass):**
1. Contract: `tests/unit/test_images_edit_mock_contracts.py` (27).
2. Durable correction: `tests/unit/test_openai_images_correction_route.py` (18). It covers a verified candidate waiting for review with `seed` sent, source reuse leading to `candidate_routes_exhausted`, and 400/413/422/429/500/503, timeout, truncated and oversized bodies leading to review (`candidate_outcome_not_retry_safe`). It also covers cancel leading to `CANCELLED`, deadline leading to `TIMED_OUT`, example profiles failing composition, and production composition building the executor.
3. Data boundary: `tests/unit/test_openai_images_data_boundary.py` (15). It covers all three former sites and the executor.
4. and 5. Extension allowlist and mask encoding: `tests/unit/test_openai_images_route_fields.py` (23), plus updates in `test_openai_images_editor.py` and `test_external_openai_services.py`.
6. Profiles and isolation: new rows in `tests/unit/test_editor_route_profiles.py`, and `tests/unit/test_images_edit_mock_isolation.py` (5).

**Follow-up: QA fixes and user answers (2026-09-25).** QA verdict was APPROVE WITH FIXES. Items 1-5 below are user-confirmed, including the third-party invariant (confirmed by the user later on 2026-09-25). Research is in N030 addendum C.
1. **Production eligibility.**
   - New required `editor.openai_images.production_qualification: none | live_endpoint`. The evidence gains `qualification_kind: contract_probe | live_endpoint` and `production_qualified`.
   - `production_qualified: true` requires `live_endpoint` and `self_hosted`, and the declared value must equal the evidence.
   - A route with `production_eligible: true` must be `self_hosted` and declare `live_endpoint`. This is enforced at load time (`EditorSettings.validate_openai_images_route_eligibility`), in `candidate_routes_from_runtime` and in the executor constructor, which checks the loaded evidence.
   - **Third-party routes are evaluation-only (user-confirmed invariant, 2026-09-25).** The named invariant is `EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES` (`frozenset({"third_party"})`) in `config.py`. Configuration, `candidate_routes_from_runtime` and the executor constructor all read it, and each layer has a failure test. It is not an operator setting. All four examples stay evaluation-only.
2. **Geometry.**
   - New required `source_size_multiple` (1-256; the pixel budget must admit one multiple squared), bound in evidence.
   - The executor passes `SourceGeometryBounds(min_side=multiple, max_side=max_input_pixels // multiple, max_pixels=max_input_pixels, size_multiple=multiple)` into its `CorrectionEditorRoute`. The existing preflight refuses the source with `source_geometry_unsupported` before transport, and the candidate policy advances. The adapter repeats the check (`openai_images_source_geometry_unsupported`). Nothing is resized.
   - SGLang uses 32 (N030). vLLM-Omni uses a conservative 32 with `max_input_pixels: 1048576`. Its pinned pipeline floors to `2 * vae_scale_factor`, which depends on the VAE config and is unconfirmed. A summary-level (WebFetch), untraced reading also shows it resizing condition images above 1024*1024 pixels; the lessons-learned entry on list inputs shows why that is not a confirmed threshold.
3. **FLUX.2 [klein] 4B and 9B.**
   - New required `model_variant` (`flux2-klein-4b | flux2-klein-9b | qwen-image-2.1 | operator-declared`), bound in evidence. A `self_hosted` route must name a catalogued variant; `operator-declared` is for third-party routes.
   - New `model_license_acknowledgement`, which must equal the variant's entry in `OPENAI_IMAGES_RESTRICTED_LICENSES` (`flux2-klein-9b` maps to `flux-non-commercial-license`) and be null otherwise.
   - New `configs/external-vllm-omni-flux2-klein-9b.example.yaml`. A separate profile rather than a comment block, because every tracked profile is load-tested.
   - Findings: 4B is Apache-2.0; 9B is gated under the FLUX Non-Commercial License; both use `Flux2KleinPipeline`. vLLM-Omni's pinned source does not distinguish them, so 9B support is inferred from source and not live-tested.
   - **9B production (user decision 2026-09-25, `tasks/STATUS.md` item 13a, N034 decision 7):** a self-hosted 9B route may be `production_eligible` once it has `model_license_acknowledgement` and live-endpoint evidence. The code does not forbid it, and the final round pins that behavior with a test. It supersedes, for this route type only, the older 2026-09-21 precedent in `tasks/STATUS.md` (section "paused Qwen-Image-2.1 planning addition", cited by the PM as line 605 and currently at line 609) that a non-commercially licensed route stays evaluation-only.
4. **`strength` is WP12 scope** (user decision). It needs a field in the hash-scoped `editor_contracts.py`, which WP7 must not edit.
5. **`allow_cloud`.** New `RuntimeSettings.require_cloud_policy_for_third_party_images`: any enabled third-party Images Edit route needs `policy.allow_cloud: true` at load time, even without a correction section. `external-openai-images.example.yaml` now sets it.
6. **QA P3 items.**
   - `assert images is not None` became `CorrectionProductionError("OpenAI Images route lacks its endpoint settings")`.
   - Executor guard tests now cover a gained mask or region guide, a capability change and exhausted transport capacity.
   - `configs/README.md` and the SGLang example state that SGLang ignores `model`, so only a live probe proves identity, and that `runtime_revision` must be the full 40-character commit once evidence is bound.
   - The mock's 401 body is listed in `UNCONFIRMED_ASSUMPTIONS` and asserted.
   - Revalidation was not moved: it already runs inside the transport-capacity gate immediately before the send.

**Final round: QA re-check fixes (2026-09-25).** QA re-check verdict: APPROVE WITH FIXES; P1 verified at all three layers.
- **P2-1, 9B production eligibility:** resolved by the user decision above. The behavior is kept. `test_nine_b_route_with_acknowledgement_and_live_evidence_is_production_eligible` pins it at load time, in production composition, in the coordinator and in the executor, and shows that the same route without the acknowledgement fails to load.
- **P3-1, N030 wording:** addendum C now calls `max_input_pixels: 1048576` a conservative cap from summary-level, untraced source reading, not a confirmed threshold. It cites the lessons-learned entry on the `1024 * 1024` FLUX resize not applying to list inputs. The two vLLM-Omni example comments, `docs/editors.md`, `configs/README.md` and `implementation-notes.md` match.
- **P3-2, reference geometry:**
  - `SourceGeometryBounds.max_reference_pixels` (optional, positive int) and the new route-local code `REFERENCE_GEOMETRY_UNSUPPORTED = "reference_geometry_unsupported"` live in `correction_pipeline.py`, which is in no hash list. `route_capability_preflight` checks every reference.
  - `candidate_coordinator._may_advance` admits the code next to `source_geometry_unsupported`. The file is hash-scoped but already stale, so the list is unchanged.
  - The Images executor sets the bound to `max_input_pixels`. Managed routes pass `None`. No hashed editor file was edited.
- **P3-3, source above the cap:** `test_source_above_the_pixel_cap_is_refused_and_the_next_route_runs` (end to end, scaled-down cap). `test_vllm_omni_example_geometry_refuses_inputs_above_one_megapixel` checks the vLLM-Omni example geometry itself: 1024x1024 is admitted, while 1056x1024 and a 1025x1024 reference are refused.
- **P3-4, full commit for live qualification:** with `production_qualification: live_endpoint`, `runtime_revision` must match `(<label>:)?<40 lowercase hex>`. The prefix format is kept, and the example's short SGLang revision stays valid with `none`.
- **P3-5, test leak:**
  - Cause: `tests/unit/test_gemini_multimodal_protocol_probe.py` writes `runs/multimodal-probe-test-<uuid>/source.png`. Three of its tests ran setup code before their `try`/`finally`.
  - Fix: a `make_probe_image` fixture (context manager `_probe_images`) registers each directory before writing and removes it at teardown. `test_probe_images_are_removed_when_a_test_fails_before_its_cleanup` proves it.
  - The leaked directory held one 83-byte 16x12 PNG of the fixture colour (42, 71, 98), created at 21:02, and nothing else. It matched the test's naming and content and was deleted. Nothing under `.secrets/` was opened.
  - Likely cause (inferred): the full-suite run force-stopped with `Stop-Process -Force` during this session. A killed interpreter skips `finally`, and no in-process cleanup can prevent that.

Follow-up tests: new `tests/unit/test_openai_images_production_and_geometry.py` (22 after the final round). Current counts: `test_images_edit_mock_contracts.py` 28, `test_openai_images_route_fields.py` 25, `test_openai_images_correction_route.py` 18, `test_openai_images_data_boundary.py` 15 and `test_images_edit_mock_isolation.py` 6. `test_openai_images_editor.py`, `test_external_openai_services.py` and `test_editor_route_profiles.py` were also updated.

**Stale evidence reports.** These files were current at `HEAD` `c086c1a` and are now stale. The cause is `config.py`, `correction_production.py`, `correction_composition.py` and, for Qwen, `candidate_coordinator.py`:
- `runs/r2-wp4-flux-http-dev-v2/flux2-http-qualification.json`
- `runs/r2-wp4-flux-http-eval-v2/flux2-http-qualification.json`
- `runs/r2-wp4-flux-http-reference-v2/flux2-http-qualification.json`
- `runs/r2-wp4-qwen-http-dev-v2/qwen21-http-qualification.json`
- `runs/r2-wp4-qwen-http-reference-v3/qwen21-http-qualification.json`

Method: the hash was computed offline from `flux2_private_http.implementation_sha256()` and `qwen21_qualification._files_sha256(HTTP_IMPLEMENTATION_FILES)`, on `HEAD` (`git archive` under `.tmp`, since removed) and on the working tree. No other hash list (`editor_smoke`, `editor_concurrency_smoke`, `flux2_smoke`, `flux2_service_concurrency_smoke`, `gemini_smoke`, `embedding_live_smoke`, Qwen base/service) contains a changed file. The `runs/r2-wp5-flux-http-*` reports (`866321d8…`, `0564bd4f…`) and the older WP3/WP4 FLUX and Qwen HTTP reports did not match `HEAD` either, so they were already stale before this task.

Follow-up and final-round re-check: both rounds changed only files already in this cause set (`config.py`, `correction_production.py`, `candidate_coordinator.py`) plus files outside every hash list (`correction_pipeline.py`, `openai_images_correction_route.py`, tests, docs). A working-tree comparison against every `runs/*http*/*-http-qualification.json` report matched none (final working tree: FLUX `cc9f6954…`, Qwen `863a0624…`). The list above is unchanged.

**Gates after the final round (final working tree; Windows, project `.venv`, TEMP/TMP and ruff/mypy caches under the project):**
- `ruff check`: all checks passed.
- `ruff format --check src tests scripts`: 282 files already formatted.
- `flake8 src tests`: exit 0.
- Bare `python -m mypy`: no issues in 125 source files.
- `python -m compileall -q src tests`: exit 0.
- `cmp AGENTS.md CLAUDE.md`: identical.
- `git diff --check`: clean. The untracked and modified files have no CR or trailing whitespace.
- Full `pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=85`: 3,121 passed, 17 skipped, 1 xfailed (the pinned `editor_service.py` deadline-rounding defect), 1 third-party `DeprecationWarning` from starlette. Coverage 85.80%, exit 0, 226.0 s.
- `runs/` has 160 directories before and after the full run, and no `multimodal-probe-test-*` directory remains. No `python.exe` process is left.

The earlier follow-up run (before the final round) gave 3,113 passed, 17 skipped, 1 xfailed, coverage 85.81%.

**Phase-1 gates (Windows, project `.venv`, TEMP/TMP under `.tmp`):**
- `ruff check`: all checks passed.
- `ruff format --check src tests scripts`: 281 files already formatted.
- `flake8 src tests`: exit 0.
- Bare `python -m mypy`: no issues in 125 source files.
- `python -m compileall -q src tests`: exit 0.
- `cmp AGENTS.md CLAUDE.md`: identical.
- `git diff --check`: clean. The untracked new files have no trailing whitespace or CR.
- Full `pytest -q --cov=image_correction --cov-fail-under=85`: 3,084 passed, 17 skipped, 1 xfailed, coverage 85.78%, exit 0.

An earlier full run had one timing failure in an untouched test: `tests/unit/test_correction_jobs_api.py::test_api_request_deadline_cancels_slow_async_body` measured 0.172 s against a 0.15 s bound under suite load. The test passed 5 of 5 isolated reruns and the complete rerun above. It is not caused by this change, and it is reported to the PM as a flaky timing bound.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Data boundary of an Images Edit route | `editor.openai_images.data_boundary` | Required `Literal["self_hosted","third_party"]`, no default. An enabled `third_party` route requires `policy.allow_cloud` at load time, with or without a correction section; the executor re-checks. Bound in evidence. | vLLM-Omni 4B/9B and SGLang: `self_hosted`; `external-openai-images`: `third_party` with `allow_cloud: true` | `test_self_hosted_route_needs_no_cloud_policy_and_third_party_does`; `test_third_party_route_needs_cloud_policy_even_without_correction`; `test_self_hosted_endpoint_still_requires_https_and_a_key_file` (missing); `test_third_party_executor_refuses_a_profile_without_cloud_policy`; `test_openai_images_maps_non_default_route_fields_and_rejects_unproven_ones` (evidence drift) | configurable |
| Reference projection per route (the three former protocol-set sites) | derived from `data_boundary`; Gemini and `project_editor_v1` are fixed | `route_data_boundary` raises for an unknown route or a missing endpoint block | same | `test_route_classification_is_explicit_per_protocol`; `test_authorization_registration_and_import_use_the_route_boundary`; `test_human_review_operator_uses_the_route_boundary`; `test_executor_loads_request_assets_with_the_route_boundary` | safety-bound (Gemini `third_party`, `project_editor_v1` `project_operated`) |
| Runtime identity | `editor.openai_images.runtime_id`, `runtime_revision` | Required, regex-bounded, equal to the evidence | `vllm-omni` `v0.30.0rc1:59db6a4…`; `sglang-diffusion` `main:f9c2791460b3`; operator placeholder | `test_openai_images_maps_non_default_route_fields_and_rejects_unproven_ones`; `test_openai_images_route_fields_are_required_without_defaults`; `test_executor_refuses_identity_drift_and_changed_controls` | configurable |
| Mask encoding | `editor.openai_images.mask_encoding` | Required `Literal["openai_alpha","binary","none"]`; equals the evidence; `none` iff the evidence transport is `none` | `none`, `none`, `openai_alpha` | `test_encoding_must_agree_with_evidence_and_mask_transport`; `test_openai_alpha_conversion_is_exact_rgba_with_transparent_editable_pixels`; `test_binary_encoding_passes_the_validated_project_mask_through_unchanged`; `test_none_route_refuses_a_native_mask_requirement_before_transport`; `test_binary_mask_on_an_alpha_endpoint_is_rejected_by_the_server` | configurable |
| Extension-field allowlist | `editor.openai_images.extension_fields` | Required `tuple[Literal["seed"], ...]`, unique, at most 8; each field must appear in the evidence's `extension_fields_tested` | `[seed]`, `[seed]`, `[]` | `test_allowlisted_and_proven_seed_is_sent_as_an_extension_field`; `test_seed_outside_the_allowlist_is_a_precise_pre_transport_rejection`; `test_allowlist_rejects_unknown_or_unproven_fields`; `test_seed_not_on_allowlist_and_unknown_extension_never_reach_transport` | configurable; the supported set `OPENAI_IMAGES_EXTENSION_FIELDS = {"seed"}` is protocol-bound (the only field the contract carries) |
| Endpoint, key file, remote approval | `base_url`, `service_api_key_file`, `allow_remote_endpoint` (existing) | Non-loopback must be HTTPS; a key file is always required; remote approval must be true | placeholder `https://….internal.example:8443/v1` hosts | `test_self_hosted_endpoint_still_requires_https_and_a_key_file`; `test_tracked_images_profiles_point_at_remote_https_placeholders_only` | configurable |
| Model and provider identity | `model`, `provider_id` (existing) | Equal to the evidence; `model_id` on the route must match | `flux.2-klein-4b` / `self-hosted-vllm-omni`; `qwen-image-2.1` / `self-hosted-sglang-diffusion` | `test_wrong_key_and_model_mismatch_are_server_rejections`; `test_executor_refuses_identity_drift_and_changed_controls` | configurable |
| Reference limit | `max_reference_images` (existing) | 0-16; `EditRequest` rejects more than the capability allows | vLLM-Omni 3 (N030 four-input cap); SGLang 0 (cap unconfirmed) | `test_vllm_omni_input_cap_is_enforced_by_adapter_and_mock`; `test_sglang_receives_source_only_without_mask_or_strength` | configurable |
| Concurrency | `max_concurrent_requests` (existing) | At least 2; derived `REQUEST_OVERLAP` capability | 2, 2 | `test_two_requests_overlap_on_one_mock`; `test_capabilities_are_derived_only_from_evidence` | configurable |
| Remote timeout and correction budget | `request_timeout_seconds`; `correction.service.candidate_timeout_seconds`, `job_timeout_seconds` | Candidate stage must cover support + route timeout + cleanup; job must cover planning + ordered stages | 300.0 (vLLM-Omni), 480.0 (SGLang); candidate 900, job 2,400 | `test_images_route_timeout_is_part_of_the_candidate_stage_budget`; `test_timeout_truncated_and_oversized_responses_end_for_review`; `test_candidate_deadline_cancels_the_request_and_times_the_job_out` | configurable |
| Byte, pixel and prompt limits, retries, extension policy | existing `max_*`, `transport_retries`, `backend_extension_policy` | Existing validators; the converted mask counts toward the byte limits | explicit in both examples | `test_alpha_route_sends_converted_mask_and_budgets_its_bytes`; `test_slow_truncated_malformed_and_oversized_responses_fail_closed` | configurable |
| Capability evidence binding | `capability_evidence_path`, `capability_evidence_sha256` | Path under `runs/` or `configs/`; exact SHA-256; revision `openai_images_edit_probe_v2` | all-zero digest in all three examples | `test_example_profiles_fail_composition_without_real_evidence`; `test_example_profiles_cannot_build_an_adapter_without_real_evidence`; `test_production_composition_builds_the_executor_from_bound_evidence` | configurable; the all-zero example digest is safety-bound (fail closed) |
| Route flags | `editor.services.<id>.production_eligible`, `evaluation_only`, `resource_domain` | Existing route validators | `false`/`true`, `remote-vllm-omni` / `remote-sglang-diffusion` | `tests/unit/test_editor_route_profiles.py` rows for both profiles | configurable |
| One Images Edit route per profile | n/a (schema shape) | More than one enabled route is rejected | n/a | `test_one_openai_route_per_endpoint_binding` | safety-bound (one endpoint block cannot bind two routes) |
| Diagnostic-support verification for remote candidates | `CorrectionEditorRoute.verify_with_diagnostic_support` (code; the executor sets `True`) | Strict bool | n/a | `test_verified_candidate_awaits_review_and_seed_reaches_the_server` | safety-bound (a remote mask is never certified) |
| HTTP status to reason-code map; mask part filename `000-native-mask.png`; alpha 0/255 convention; evidence ID prefix `openai-images-` | code | fixed | n/a | `test_error_statuses_map_to_fixed_redacted_reason_codes`; `test_openai_alpha_mask_is_sent_as_exact_rgba_alpha_conversion` | protocol-bound |
| Production qualification | `editor.openai_images.production_qualification`; evidence `qualification_kind`, `production_qualified` | Required `Literal["none","live_endpoint"]`; must equal the evidence; `live_endpoint` only for `self_hosted`. Evidence `production_qualified` requires `live_endpoint` + `self_hosted`. `production_eligible: true` requires `live_endpoint`, checked at load time, in the coordinator and in the executor. | `none` in all four examples | `test_load_time_production_eligibility_requires_a_live_qualification`; `test_evidence_production_flag_needs_a_live_self_hosted_qualification`; `test_declared_qualification_must_equal_the_bound_evidence`; `test_coordinator_refuses_unqualified_or_third_party_production_routes`; `test_executor_refuses_unqualified_or_third_party_production_routes`; positive `test_live_qualified_self_hosted_route_is_production_eligible_at_every_layer` | configurable |
| Third-party Images Edit routes are evaluation-only | `EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES` (code) | Load time, coordinator and executor reject a third-party route that is `production_eligible` or not `evaluation_only` | `external-openai-images`: `production_eligible: false`, `evaluation_only: true` | `test_third_party_evaluation_only_is_a_named_user_confirmed_invariant`; `test_load_time_production_eligibility_requires_a_live_qualification`; `test_coordinator_refuses_unqualified_or_third_party_production_routes`; `test_executor_refuses_unqualified_or_third_party_production_routes` | safety-bound (user-confirmed invariant, 2026-09-25) |
| Model variant | `editor.openai_images.model_variant`; evidence `model_variant` | Required `Literal["flux2-klein-4b","flux2-klein-9b","qwen-image-2.1","operator-declared"]`; `self_hosted` needs a catalogued variant; equal to the evidence; never inferred from `model` | `flux2-klein-4b`, `flux2-klein-9b`, `qwen-image-2.1`, `operator-declared` | `test_model_variant_and_production_flag_are_bound_to_evidence`; `test_example_profiles_bind_their_documented_geometry_and_variants`; cross-field cases in `test_external_openai_services.py` | configurable (the variant catalogue itself is artifact-bound) |
| Model license acknowledgement | `editor.openai_images.model_license_acknowledgement`; `OPENAI_IMAGES_RESTRICTED_LICENSES` | `Literal["flux-non-commercial-license"] \| None`; must equal the variant's restricted license, null otherwise | 9B: `flux-non-commercial-license`; others `null` | `test_nine_b_route_requires_the_exact_license_acknowledgement`; cross-field cases in `test_external_openai_services.py` | configurable (operator declaration); the license map is artifact-bound (official model cards, N030 addendum C) |
| Source size multiple | `editor.openai_images.source_size_multiple`; evidence `source_size_multiple` | Required `StrictInt` 1-256; `max_input_pixels` must admit one multiple squared; equal to the evidence; preflighted before transport via `SourceGeometryBounds`, never resized | 32 (vLLM-Omni 4B/9B, conservative), 32 (SGLang, N030), 1 (third-party placeholder) | `test_source_off_the_size_multiple_is_refused_before_transport` (route fields and correction job); `test_sglang_geometry_rule_refuses_the_source_before_transport`; `test_example_profiles_bind_their_documented_geometry_and_variants`; multiple 0/257 and budget cases in `test_external_openai_services.py`; drift to 8 in the mapping test | configurable |
| vLLM-Omni input pixel cap | `editor.openai_images.max_input_pixels` (existing) | Existing bound; also the geometry preflight's `max_pixels` for the source and `max_reference_pixels` for each reference | 1,048,576 in both vLLM-Omni examples (conservative; summary-level, untraced source reading) | `test_example_profiles_bind_their_documented_geometry_and_variants`; `test_vllm_omni_example_geometry_refuses_inputs_above_one_megapixel`; `test_source_above_the_pixel_cap_is_refused_and_the_next_route_runs` | configurable |
| Reference geometry preflight | `SourceGeometryBounds.max_reference_pixels` (set from `max_input_pixels` by the Images executor; `None` for managed routes); reason `reference_geometry_unsupported` | Positive int or `None`; each reference's pixel count is checked before transport; `_may_advance` admits the code | derived, not a separate setting | `test_oversized_reference_is_an_advanceable_refusal_before_transport` (next route runs, zero mock requests); control `test_reference_within_the_budget_still_reaches_the_server`; `test_reference_pixel_bound_is_validated` | configurable via `max_input_pixels`; the reason code is protocol-bound (route-local) |
| Full runtime commit for live qualification | `editor.openai_images.runtime_revision` with `production_qualification: live_endpoint` | Must match `(<label>:)?<40 lowercase hex>`; with `none` the existing format rule applies | examples use `none` (SGLang short revision stays valid) | `test_live_qualification_requires_a_full_runtime_commit` | configurable; the 40-hex rule is safety-bound (exact evidence identity) |
| 9B production eligibility | `model_variant: flux2-klein-9b` + `model_license_acknowledgement` + `production_qualification: live_endpoint` + route flags | Allowed only with the acknowledgement and live evidence (user decision 2026-09-25) | 9B example stays evaluation-only | `test_nine_b_route_with_acknowledgement_and_live_evidence_is_production_eligible` (positive and missing-acknowledgement failure) | configurable |
| Missing endpoint block during production composition | `correction_production.py` | Explicit `CorrectionProductionError` instead of `assert` | n/a | `test_route_without_its_endpoint_block_fails_closed_in_every_builder` (coordinator and production composition) | safety-bound (fail closed) |
| Mock ports, delays, fault sizes, dummy keys, `UNAUTHORIZED_STATUS`/`UNAUTHORIZED_BODY` (unconfirmed 401 shape) | tests only | asserted in `test_mock_assumptions_are_documented_not_invented` | n/a | the mock suites | test-only |
| Probe test image directory `runs/multimodal-probe-test-<uuid>` | tests only (`make_probe_image` fixture) | removed at teardown, even on failure | n/a | `test_probe_images_are_removed_when_a_test_fails_before_its_cleanup` | test-only |

No ignored field, no hidden material default and no unclassified runtime literal remain in the changed runtime path.

## Handoff

- **Current status:** implemented, QA follow-up and the final QA re-check fixes applied and locally gated. Not committed. Live qualification is `not_run`.
- **What was already done:**
  - All five user decisions, the executor, the two self-hosted examples plus the third-party example update, the loopback mocks and the six test groups.
  - Documentation: `docs/editors.md`, `configs/README.md`, `docs/architecture.md`, the N034 status line and the note index, and `implementation-notes.md`.
  - The stale-report list is above.
  - Follow-up: production eligibility at three layers, the third-party evaluation-only invariant, the geometry preflight, 4B/9B variants with the 9B license acknowledgement, load-time `allow_cloud`, the QA P3 items, N030 addendum C, and updates to the docs, notes and examples. The stale list was re-checked and is unchanged.
  - Final round: 9B production behavior pinned by test (user decision), N030 wording corrected, advanceable reference-geometry preflight, source-above-cap tests, the full-commit rule for live qualification, and the probe-test leak fixed and cleaned up. The stale list was re-checked again.
- **What the next agent must do:**
  - QA: review the executor against the Gemini executor, the three data-boundary sites, `encode_route_mask` and the evidence v2 schema.
  - QA: spot-check the final round, especially the reference-geometry code in `_may_advance` and the probe fixture.
  - PM: record the stale reports and the remaining open questions in `tasks/STATUS.md`:
    - the third-party evaluation-only invariant and the 9B production rule are user decisions (items 13a and N034 decisions 6-7); the 9B rule supersedes the 2026-09-21 non-commercial precedent for this route type only;
    - vLLM-Omni's real size multiple;
    - the SGLang reference cap;
    - the real served model names.
    Then commit.
  - WP12: `strength` (a field in `editor_contracts.py`) and the live endpoint probes that could produce `live_endpoint` evidence.
  - WP12: re-qualify the FLUX and Qwen HTTP evidence and plug managed editors into the same executor.
- **What must not be repeated:** the N030 research and its addendum C, the N034 inspection, GPU qualification in WP7, and the offline stale-hash computation (its result is above).
