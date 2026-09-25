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

_To be filled by the implementer._

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
