> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B2e: correction-path hash scopes, a fuller served re-check and references resized to the size multiple

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B2e. It closes the WP12-B2d review findings routed here by the PM (STATUS, 2026-09-27 WP12-B2d entry): Opus QA P2-1 (PM decision: option A), P3-1, P3-2, P3-3, P3-4, P3-5 and P3-7, and the Codex adversarial review's high (the same gap as P2-1) and medium (under-cap references whose sides are not size multiples).
- **Responsible role:** AI Engineer and Developer (delegated implementer and live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** xhigh. The task changes the evidence hash scopes, the composition check that accepts served evidence, and the reference geometry sent to every FLUX route. A mistake can silently weaken or stale qualified routes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Reviews after handoff:** Opus QA and Codex GPT-6 Astra (decisions 65 and 70).
- **Objective:**
  1. **P2-1 and Codex high (option A).** Hash every module on the executed path of the four top scopes. Keep an exclusion only with a written per-module reason, verified by trace or coverage. Correct the false "bound by their own evidence" rationale. Update `test_evidence_hash_scopes.py`, and add a test that a change to a newly scoped module invalidates the report.
  2. **P3-1.** The served re-check compares the runtime library versions, `service_base_url`, and the served `images_edit`, `capacity` and `gpu_lease`. Decide, with a written reason, whether the profile digests are compared. Failure tests.
  3. **P3-2.** Compare the report's `listener_mode` with the listener's `concurrency_mode`. Failure test.
  4. **P3-3.** Documentation and audit state what the Jinja environment mirrors, and the special-token labels agree. Implement `{% generation %}` or `strftime_now` only if the pinned template needs them.
  5. **P3-4.** The no-torch test goes through `openai_images_prompt_token_counter`.
  6. **P3-5.** The import-closure test follows `-m image_correction.<module>` entry points.
  7. **P3-7.** An audit row for the `(128, 128, 128)` probe fill.
  8. **Codex medium.** Every sent reference is resized to the route's size multiple (LANCZOS, aspect kept, rounded down, never upscaled). Provenance records the original and sent size and SHA-256. The listener refuses a non-multiple reference with a precise 422 code. Tests for 1000x1000 and 1254x1254 on correction, both harnesses and both listener endpoints. `reference_geometry_mismatch` still applies after the transform.
  - **Live round.** All code changes first, then one live round of only what is stale, one heavy model at a time. Record `nvidia-smi` and the compute processes before each heavy step and persist timings. Decision 53 bounds every generation call. Rebind by whole-value replacement and never respell a path. If another project holds VRAM, wait with a bound and report `BLOCKED`; never stop it (decision 44). Stop every process and confirm 0 MiB. Check whether candidates stay byte-identical and explain any change.
- **What was already done:** WP12-B2d (task record [R2 WP12-B2d](R2_WP12_B2D_TASK.md)) closed the WP12-B2c findings, re-ran every stale report and passed Opus QA with fixes. Its working tree is uncommitted; this task builds on it without reverting it.
- **Scope and affected files:**
  - Runtime modules: `images_edit_served_evidence.py`, `external_openai_services.py`, `images_edit_qualification.py`, `reference_downscale.py`, `private_flux_evaluation.py`, `flux2_private_http.py`, `qwen21_qualification.py`, `flux_prompt_tokens.py`.
  - Tests under `tests/unit/`.
  - Profiles: the HTTP output directories and every re-bound evidence path and digest in `configs/dev.yaml`, the tracked examples and the ignored locals.
  - Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, `tasks/STATUS.md` (a new entry only), this record, and `tasks/LESSONS_LEARNED.md` only for a recurring mistake.
- **Acceptance criteria:**
  - Every changed operational value has a non-default override or failure test; every retained literal is classified.
  - The CPU suite passes with coverage of at least 86.77 %.
  - `ruff check`, `ruff format --check` (src, tests, scripts), `flake8` (src, tests) and bare `mypy` are clean; `git diff --check` is clean and every changed file uses LF.
  - Every profile loads, every bound digest recomputes, every composition check passes, and the source snapshot is unchanged between the first bound report and the end.
  - The GPU is back at baseline and no process is left running.
- **Constraints and security cautions:**
  - PowerShell only (the Bash tool is broken on this host). `.venv\Scripts\python.exe` only; `TEMP` and `TMP` under `.tmp/wp12b2e/os-temp`; `CUDA_VISIBLE_DEVICES` is never exported.
  - No pytest while a live run holds the GPU. CLI and process tests run in the main checkout. Mutants only on an isolated `.tmp` copy with `-o pythonpath=<forward-slash path>/src` and an import-origin assertion.
  - No heredocs, here-strings or `sed -i`; files stay LF. Never read `.secrets/`. No cloud call. No commit.
  - Known timing flakes (decision 62; Opus B2c P3-6) are reported, not fixed here.
  - The VLM manifest `af347642…` is stale and owned by WP13; it is not run here.
- **What must not be repeated:** do not re-run evidence that these changes do not stale; do not add a common-canvas transform; do not refuse an under-cap reference on the client for its size (the PM decision resizes it instead).

### Configuration impact

| Setting or behaviour | Schema (source of truth) | Profiles |
|---|---|---|
| Hash-scope lists: each top scope also hashes the correction-path, planning, verification and gate modules; exclusions keep only a per-module reason | `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `CAPACITY_ONE_IMPLEMENTATION_FILES`; exclusions in `tests/unit/test_evidence_hash_scopes.py` | none (protocol-bound) |
| Served re-check: listener mode, runtime identity, listener URL, served Images Edit advertisement, capacity and GPU lease configuration | `images_edit_served_evidence.validate_served_report` | every profile that composes a managed Images Edit route (safety-bound; no new field) |
| Resize every sent reference to the route's size multiple | `reference_downscale.planned_reference_size`, derived from the binding's `source_size_multiple` | none (safety-bound, derived from the configurable multiple) |
| Listener refusal `422 reference_size_not_multiple` | `private_flux_evaluation.FluxReferenceListenerService`, multiple from `editor.local_services.<id>.source_size_multiple` | r1-private (multiple 16) |
| Served probe of that refusal | `images_edit_qualification.reference_refusal_probes` | r1-private |
| HTTP qualification output directories | `editor.services.<id>.http_qualification.output_directory` | dev, the four locals, native-mask, C06, r1-private and its 262,144 copy |
| Every re-bound evidence path and digest | route and listener evidence bindings | `configs/dev.yaml`, the tracked examples, the ignored locals |

## Completion report (2026-09-27)

Host: Windows 11, RTX 5070 Laptop GPU with 8,151 MiB, driver 616.92, `.venv` Python 3.12.10. WeeLLM pin `de0fa799329d24448fbdad65fcea57eaa6d653ba`. HEAD `e9ff47f` plus the WP12-B2d and WP12-B2e working tree; nothing committed.

### Code changes

1. **Correction-path hash scopes (P2-1 and Codex high, option A).**
   - The four top scopes (FLUX private HTTP, Qwen private HTTP, served micro-batch and served capacity one) each gained the same 41 modules. The lists grew from 64, 64, 66 and 67 files to 105, 105, 107 and 108 files. The base and service lists are unchanged (Qwen base 11, Qwen service 8 files).
   - A top scope now hashes every module whose code can run in a process of the qualified path: the qualification driver, the listener it starts, and the correction service that composes and runs the qualified route, from intake and planning through the sent request to the candidate's verification and gate.
   - The closure test follows module-level and function-level imports, `import_module` literals, and `"-m", "image_correction[.<module>]"` argument pairs (P3-5). It stops only at `SCOPE_EXCLUSIONS` (16 modules, table below). Each entry has a category (`cli_only`, `other_service` or `other_route`), the exact hashed importers and import levels, and a reason.
   - Three new guards keep the table honest:
     - `test_every_exclusion_is_imported_exactly_where_its_reason_says` pins each exclusion's importers. A new import edge to an excluded module, or a stale entry, fails before any live run.
     - `test_unhashed_modules_that_run_at_import_only_define_names` requires that every unhashed module whose top level runs when a hashed module is imported (and every unhashed module it imports at module level) only defines names: a docstring, imports, definitions, assignments to plain names and `TYPE_CHECKING` or `__main__` guards. `test_the_definitions_only_check_refuses_a_side_effect` proves the check refuses a side effect.
     - `test_top_scopes_hash_every_module_the_wp12_b2d_exclusions_withheld` requires the 41 modules in all four scopes.
   - Staleness is proven by test: `test_a_newly_scoped_module_change_stales_the_report` (served; `result_gate`, `qwen_service`, `visual_verifier`, `correction_runtime`), `test_flux_http_digest_changes_with_every_newly_scoped_file` (all 41) and `test_qwen_http_digest_changes_with_every_scoped_file` (all 105).
   - The false rationale is gone. The test module docstring, the scope comments in `flux2_private_http.py`, `qwen21_qualification.py` and `images_edit_served_evidence.py`, `docs/editors.md`, `configs/README.md` and `implementation-notes.md` state the executed-path rule and the per-module reasons instead of "their own evidence binds them".
2. **Served re-check (P3-1 and P3-2).** `images_edit_served_evidence.validate_served_report(..., project_paths=...)` now checks, in order:
   1. the bytes hash to the evidence's `report_sha256` (bounded, unique-key JSON);
   2. the report kind: `images_edit_served_qualification_v5` or `images_edit_capacity_one_qualification_v2`, with its test;
   3. **P3-2:** the kind's listener mode equals the listener's configured `concurrency_mode`;
   4. the kind's exact file list and every digest;
   5. **P3-1 runtime:** `python`, `os` and `machine`, and the versions of the 21 `SERVED_RUNTIME_DISTRIBUTIONS` (torch, torchvision, torchao, diffusers, transformers, tokenizers, accelerate, safetensors, weellm, gguf, huggingface-hub, jinja2, openai, httpx, fastapi, starlette, uvicorn, python-multipart, pydantic, pillow, numpy), equal to `served_runtime_identity()` now. A distribution that is not installed is recorded and compared as `null`. The full `platform` string is provenance only, because its OS build changes with every Windows patch;
   6. the route and the binding (apart from the binding's own evidence path and digest);
   7. the listener dump and the service ID;
   8. **P3-1 URL:** `service_base_url` equals the listener's normalized `base_url`;
   9. the WeeLLM budget;
   10. the served capability identity, now also parsed strictly as an `EditorCapabilities`;
   11. **P3-1 served configuration:** `served.images_edit` equals the listener's `images_edit` advertisement, `served.capacity` equals `asdict(editor_service_config_from_settings(...))`, and `served.gpu_lease` equals the lease configuration keys (`mode`, `lease_timeout_seconds`, `slot_gpu_ids`). The lease counters (acquired, waiting, held, timeouts, conflicts) describe the run and are not compared.
   - **Profile digests are not compared (decision 3 below).** The operator binds the evidence path and digest into the same profile after the report is written, which changes both digests, and the profile also holds services that cannot change this route. The fields that can change the served outcome are compared one by one.
   - The helpers that derive the served configuration import `editor_service` lazily; composing a route still imports no torch (checked in a fresh interpreter).
   - The served drivers record `runtime` as `{**served_runtime_identity(), "platform": ..., <WeeLLM and diffusers provenance>}`, and the served report schema moved to v5 (capacity one: v2).
3. **Jinja mirror documented (P3-3).**
   - The `flux_prompt_tokens.py` docstring now lists what the torch-free environment mirrors from transformers 5.17.0 `_compile_jinja_template`: `ImmutableSandboxedEnvironment` with `trim_blocks`, `lstrip_blocks` and `loopcontrols`, the `tojson` override and the `raise_exception` global. It leaves out the `AssistantTracker` extension (`{% generation %}`) and the `strftime_now` global.
   - Both omissions fail closed: an unknown tag is a load-time setup error, and a call to the undefined `strftime_now` makes the prompt uncountable, so it is refused, never counted.
   - The approved 4B template needs neither. `test_the_approved_template_needs_nothing_the_mirror_leaves_out` parses the approved template and requires its called globals to be a subset of `{namespace, raise_exception}` and its filters of `{length, tojson}`; it skips when the tokenizer is absent. So neither feature was implemented.
   - `_SPECIAL_TOKEN_NAMES` is now labelled artifact-bound in code, as in the audit.
4. **No-torch test through the factory (P3-4).** `test_the_guard_never_imports_torch_or_transformers` now composes the external 4B profile in a fresh interpreter over a tiny approved tokenizer set and calls `openai_images_prompt_token_counter`. It requires the pinned counter, a count, and neither torch nor transformers in `sys.modules`.
5. **Probe fill audit row (P3-7).** `_UNIFORM_PROBE_FILL = (128, 128, 128)` is named in `images_edit_qualification.py` with a comment, and has an audit row below.
6. **References resized to the size multiple (Codex medium, PM decision).**
   - `reference_downscale.planned_reference_size` now rounds a reference that fits under the cap down to the multiple on each side, as it already did for a downscaled one. It keeps the aspect ratio, never upscales and resamples with LANCZOS. A reference whose sides are already multiples is sent unchanged. A side below one multiple is still refused (`reference_downscale_unsupported`).
   - Examples at the r1-private cap of 1,048,576 with multiple 16: 1000x1000 is sent at 992x992; 1254x1254 (the C01 and C13 references) is downscaled to 1024x1024; 1536x1024 is sent at 1248x832, as before.
   - The same function drives correction, the private HTTP harness and the served harness, so all three send the same bytes. Each records the original and sent size and SHA-256, as before.
   - `reference_geometry_mismatch` is checked on the sent sizes after the transform, so 1000x1000 and 1007x1007 share 992x992 and are sent, while 1000x1000 and 1000x1008 are refused.
   - Every configured FLUX.2 Klein multiple (16 managed, 32 on the vLLM-Omni examples) is a multiple of the pinned pipeline's 16, so the pipeline's own round-down and center crop become no-ops.
   - **Listener refusal.** `FluxReferenceListenerService` takes `reference_size_multiple` (required; a positive integer whose square fits under the cap). `flux_service_from_settings` passes the route's `source_size_multiple` and fails closed when the route lacks it. `_validate_request` answers `422 reference_size_not_multiple` (not retryable) on `/v1/edit` and `/v1/images/edits`, after `reference_too_large` and before `reference_geometry_mismatch` and admission.
   - **Served probe.** A capped listener's served run now sends three refusal probes to `/v1/images/edits` and requires all three: `reference_too_large` (one square one multiple over the cap), `reference_size_not_multiple` (one `(m-1)x(m-1)` square, 15x15 at multiple 16; its area stays under the smallest valid cap m², so the cap check never answers it) and `reference_geometry_mismatch` (m x m and m x 2m). The plan refuses a capped listener without a usable multiple (below 2).
   - The private HTTP harness still probes only `reference_too_large` (its schema is unchanged). The non-multiple refusal is proven live on `/v1/images/edits`, and on both endpoints by the unit tests, which share `_validate_request`.
   - Qwen-Image-2.1 routes have no reference cap and still send references unchanged (decision 55; out of scope).

### Scope additions (41 modules, all four top scopes)

| Group | Modules | Why each can change a qualified outcome |
|---|---|---|
| Route execution, verification and gate (imported by hashed correction modules) | `result_gate`, `technical_verifier`, `verification_contracts`, `visual_composition`, `visual_verifier`, `correction_runtime`, `correction_gate`, `reviewed_authorizations`, `support_assembly`, `immutables`, `sam3_client`, `observation_audit`, `observation_verify`, `vlm_evidence`, `vlm_prompts`, `vlm_runtime`, `audit_plan`, `reference_bundles`, `reference_pipeline`, `correction_api`, `correction_jobs`, `commit_identity`, `evaluation_replay` | They run in the correction process for every Images Edit or private HTTP candidate: the technical and visual verification, the result gate, the support mask and composite, the reviewed authorization, the reviewed-plan hash (`evaluation_replay`), the durable job store and its commit identity (`correction_jobs`, `commit_identity`, imported by the hashed `candidate_coordinator`), the reviewed binding (`correction_api`) and the reference bundle that the route sends |
| Correction service composition and planning (composed by the hashed `correction_production`) | `audit_service`, `correction_jobs_api`, `orchestration`, `requirement_planner`, `requirement_ledger`, `requirement_reconciliation`, `requirement_runtime`, `qwen_requirement_provider`, `gemini_requirement_provider`, `gemini_flash_lite_planner`, `gemini_call_ledger`, `planner_schema_diagnostics`, `planner_wire_schema`, `production_prompt_formats`, `prompt_segments`, `prompts`, `qwen_service`, `reference_retrieval` | They run in the same correction process and decide the requirements, the edit instruction and the references that the qualified route receives, and they gate its result. The Gemini planner modules are planner providers selected by configuration, not another editor route, so they stay hashed (conservative reading of option A) |

Consequence: an edit to any of these modules, including the VLM modules that WP13 may change (`vlm_*`, `observation_*`, `visual_verifier`, `qwen_service`), stales the FLUX and Qwen private HTTP, served and capacity-one reports.

### Remaining exclusions (16)

| Module | Category | Hashed importers (level) | Reason it cannot change a qualified outcome |
|---|---|---|---|
| `correction_review_operator` | cli_only | `cli` (module) | Only `_correction_review_register` calls it, in its own CLI process. Route execution re-validates the registered plan through the hashed `reviewed_authorizations`. |
| `embedding_live_smoke` | cli_only | `cli` (module) | Only `embedding-live-smoke` calls it; it qualifies the embedding service, not an editor route. |
| `embedding_server` | cli_only | `cli` (module) | Only `embedding-serve` calls it; that service runs in its own process. |
| `knowledge_runtime` | cli_only | `cli` (module) | Only the embedding and knowledge commands use it. |
| `knowledge_server` | cli_only | `cli` (module) | Only `knowledge-serve` calls it; the curator service runs in its own process. |
| `llama_build` | cli_only | `cli` (module) | Only `qwen-bootstrap` calls it, to build llama.cpp before any service starts; the hashed artifact code verifies the binary. |
| `qwen21_acquisition` | cli_only | `cli` (module) | Only `qwen21-bootstrap` calls it and starts its `-m` child; the hashed Qwen-Image editor verifies the acquired artifacts. |
| `qwen_embedding_artifacts` | cli_only | `cli` (module) | Only `embedding-bootstrap` calls it. |
| `sam3_smoke` | cli_only | `cli` (module) | Only `sam3-live-smoke` calls it; it qualifies the SAM service. |
| `service_contracts` | cli_only | `cli` (module) | Only the `service-info` command calls it, to describe an unconfigured service. |
| `vlm_gateway` | cli_only | `cli` (function) | Imported only inside `_vlm_serve`; the gateway runs in its own process, and correction reaches a VLM through the hashed `qwen_client`. |
| `sam3_service` | other_service | `managed_service_server` (module) | Only `serve_sam3_service` builds or calls it; `editor-serve` names its class only in postponed annotations. Correction reaches SAM through the hashed `sam3_client`. |
| `knowledge_api` | other_service | `service_boundary` (function) | Imported only inside `GatewayKeyActorAuthorizer.__init__`, which only `knowledge_server` constructs. |
| `openai_embeddings` | other_service | `external_openai_services` (module) | Used only by the knowledge embedding factories, which no project module calls on the Images Edit path. |
| `gemini_correction_route` | other_route | `correction_production` (module) | Built only for a route whose protocol is not `openai_images_edit`; it never builds, sends or judges another route's request or candidate. |
| `gemini_editor` | other_route | `correction_production` (module) | `_load_route_capabilities` calls it only in its `gemini_interactions` branch. |

The WP12-B2d table had 68 entries. 41 moved into the scopes. The other 11 (`knowledge_contracts`, `knowledge_import`, `knowledge_index`, `knowledge_production`, `knowledge_store`, `managed_embeddings`, `qwen_embedding_backend`, `sam3_adapter`, `sam3_artifacts`, `sam3_process`, `sam3_worker_protocol`) are no longer listed, because no hashed module imports them: they are reached only through the excluded modules above. The pinned-importer test refuses an entry that no hashed module imports, so the table cannot keep stale entries.

### How the exclusions were verified

- **Import graph.** The AST closure and the pinned-importer test above: every exclusion's importers and import levels equal the observed edges from hashed modules, and every excluded module that runs at import time only defines names.
- **Execution trace.** A `sys.monitoring` `PY_START` trace (`.tmp/wp12b2e/trace_plugin.py`, output `.tmp/wp12b2e/trace-flows.json`) over 383 CPU tests of the qualification, route, coordinator, endpoint, listener, served-evidence and production-composition paths (`test_candidate_coordinator.py`, `test_correction_production.py`, `test_editor_service.py`, `test_flux2_private_http.py`, `test_flux_reference_listener.py`, `test_images_edit_capacity_one_qualification.py`, `test_images_edit_endpoint.py`, `test_images_edit_qualification.py`, `test_images_edit_served_evidence.py`, `test_openai_images_correction_route.py`, `test_qwen21_qualification.py`). 13 of the 16 exclusions ran no code. In the other three (`embedding_server`, `knowledge_runtime`, `knowledge_api`) only PEP 695 `<generic parameters of ...>` scopes ran, which Python evaluates when the module defines a generic function, not a call.
- **Call sites.** Every call site named in the reasons was read.
- **Served derivation.** `.tmp/wp12b2e/check_served_derivation.py` rebuilt `service_base_url`, `images_edit`, `capacity`, the lease configuration and `listener_mode` from the current settings for all five bound WP12-B2d served reports (dev SDXL, FLUX, Qwen 1536 and Qwen 2048; r1-private FLUX) and found 0 mismatches before the schema change, so the new comparisons describe what the listeners actually served.

### Stale evidence: what, why and what was done

`.tmp/wp12b2c/check_composition.py` on dev, r1-private, native-mask, C06 and the four locals, run after every code change and before any live run (`.tmp/wp12b2e/composition-before-live.log`), confirmed the list. It passed the SDXL listener on every profile that has it, and failed every item marked stale below.

| Evidence | Why it was stale | Action |
|---|---|---|
| Qwen base 1536x1024 `8455e723…` (dev, 4 locals) | `qwen21_qualification.py` is in the Qwen base scope, and its `HTTP_IMPLEMENTATION_FILES` gained the 41 modules ("Qwen base report is stale") | re-run and bound |
| Qwen base 2048x2048 `4afff450…` (dev) | the same file, in the same scope ("Qwen capacity-one base evidence is invalid") | re-run and bound |
| Qwen service 1536x1024 `b4b35b83…` (dev, 4 locals) | the same file is in the Qwen service scope, and the service report binds the base report | re-run against the new base and bound |
| FLUX private HTTP: r1-private `00d3f8ad…` (r1-private, 262,144 copy), dev `a6e5a6c2…` (dev, 4 locals), native-mask `22e2de9f…`, C06 `4e89b142…` | the FLUX HTTP scope gained 41 modules, and `flux2_private_http.py`, `reference_downscale.py`, `private_flux_evaluation.py`, `flux_prompt_tokens.py`, `external_openai_services.py` and `images_edit_served_evidence.py` changed ("FLUX HTTP qualification is unavailable") | output directories moved to `runs/r2-wp12b2e/`; re-run and bound |
| Qwen private HTTP dev `34be8f09…` (dev, 4 locals) | the Qwen HTTP scope gained 41 modules; it also binds the re-run Qwen base and service reports | output directory moved; re-run and bound |
| Served SDXL `29a6b7cb…`, FLUX `20d9a11b…`, Qwen 1536 `147a4983…` (dev); r1-private FLUX reference `5e9f0153…` | the served report schema moved to v5, the scope gained 41 modules, and the served modules changed. Composition refuses them ("its report kind or schema is not the current one") | re-run and bound; the r1-private run exercises all three 422 refusals live |
| Qwen 2048 capacity one `183297b4…` (dev) | the capacity-one schema moved to v2, its scope gained 41 modules, and its base report is re-run | re-run against the new 2048 base and bound |
| Stay valid (their scopes and configuration digests are unchanged; composition passes) | SDXL base `36020fa6…` and service `4c5ac5be…`; FLUX dev base `e32d8264…` and service `6ac2ba30…`; r1-private FLUX base and service; the SAM 3 and knowledge evidence | none |
| Stale and not re-run | the VLM manifest `af347642…` (WP13 owns it); `configs/qwen-image-2-1.example.yaml` (WP4 reports, stale before this task); the ignored `wp9-*` and `wp10-*` locals, which still bind `runs/r2-wp12b1/sdxl-images-edit-4` (stale before this task); the `linux-h200.yaml` SDXL placeholder; the WP12-B2b diagnostic copies and the WP12-B2c 262,144 comparison evidence (never bound) | recorded only |

### Configuration audit

| Value or behaviour | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained literal |
|---|---|---|---|---|---|
| Top-scope hash lists (+41 modules each) | none | the import-closure, pinned-importer and newly-scoped tests | none | `test_top_scope_is_closed_over_project_imports` (4), `test_top_scopes_hash_every_module_the_wp12_b2d_exclusions_withheld`, `test_flux_http_digest_changes_with_every_newly_scoped_file`, `test_qwen_http_digest_changes_with_every_scoped_file`, `test_a_newly_scoped_module_change_stales_the_report` (4 modules). Mutants killed: `served_scope_drops_result_gate`, `flux_http_scope_drops_visual_verifier` | protocol-bound |
| Scope exclusions | none | category, pinned importers and levels, a reason, definitions-only top level | none | `test_scope_exclusions_name_existing_modules_outside_every_top_scope`, `test_every_exclusion_is_imported_exactly_where_its_reason_says`, `test_unhashed_modules_that_run_at_import_only_define_names`, `test_the_definitions_only_check_refuses_a_side_effect` | `SCOPE_EXCLUSIONS` and `NEWLY_SCOPED` test-only review records |
| `-m` entry edges (P3-5) | none | `_entry_targets` in the closure | none | `test_subprocess_entry_points_are_followed` (a synthetic snippet plus the real `images_edit_qualification`, `qwen21_qualification` and `editor_process` edges), `test_served_scopes_bind_the_package_entry_point_their_listener_runs` | `_PACKAGE`, `_PACKAGE_ENTRY` test-only |
| Served report kinds | none | exact schema and test | none | the v4 and wrong-kind cases of `test_a_report_that_does_not_describe_the_current_route_is_refused` | `images_edit_served_qualification_v5`, `images_edit_capacity_one_qualification_v2` protocol-bound |
| Report listener mode equals the listener's `concurrency_mode` (P3-2) | `editor.local_services.<id>.concurrency_mode` (compared, not changed) | equality | every managed listener | `test_a_report_kind_other_than_the_listener_s_mode_is_refused` (both directions), `test_a_capacity_one_report_is_accepted_with_its_own_scope`. Mutant killed: `served_mode_unchecked` | safety-bound check |
| Runtime identity (P3-1) | none (the installed environment) | `python`, `os`, `machine` and 21 distribution versions equal `served_runtime_identity()`; the platform string is provenance only | none | 7 runtime cases of `test_a_report_that_does_not_describe_the_current_route_is_refused` (missing identity, empty or changed distribution list, changed versions, python, os and machine), `test_the_runtime_identity_names_every_compared_distribution`, `test_a_missing_distribution_is_recorded_and_compared_as_absent` (gguf), `test_a_current_report_is_accepted_and_evidence_fields_are_ignored` (a changed platform string is accepted). Mutant killed: `served_runtime_unchecked` | `SERVED_RUNTIME_DISTRIBUTIONS` and `_RUNTIME_IDENTITY_KEYS` safety-bound |
| Listener URL (P3-1) | `editor.local_services.<id>.base_url` (compared) | `validate_base_url(listener.base_url, allow_remote_endpoint=True)` equals `service_base_url` | every managed listener | the changed and missing `service_base_url` cases. Mutant killed: `served_url_unchecked` | none |
| Served Images Edit advertisement and capacity (P3-1) | the listener's `images_edit` block and service settings (compared) | equality with the listener's advertisement and `asdict(editor_service_config_from_settings(...))` | every managed listener | the `images_edit` (extra field, `None`) and `capacity` (batch size, worker count, missing) cases; `test_listener_settings_that_form_no_served_configuration_are_refused` (an external deployment). Mutants killed: `served_images_edit_unchecked`, `served_capacity_unchecked` | none |
| Served GPU lease configuration (P3-1) | the listener's GPU lease settings (compared) | the configuration keys only | every managed listener | the two lease cases (a string, a changed configuration); `test_the_gpu_lease_is_compared_by_configuration_only` (a changed counter is accepted; an unleased listener). Mutant killed: `served_lease_counters_compared` | `_GPU_LEASE_CONFIG_KEYS` protocol-bound (the snapshot's configuration keys) |
| Profile digests not compared (decision 3) | none | not compared | none | `test_a_current_report_is_accepted_and_evidence_fields_are_ignored` (changed profile digests are accepted) | none |
| Resize every sent reference to the size multiple (Codex medium) | derived from the binding's `source_size_multiple` and `reference_max_pixels` | LANCZOS, aspect kept, rounded down, never upscaled; a side below one multiple is refused | r1-private (16, 1,048,576); both vLLM-Omni examples (32) | `test_planned_size_keeps_aspect_and_multiple_and_never_upscales`, `test_the_pipeline_sends_every_reference_at_the_size_multiple` (1000→992, 1254→1024), `test_served_driver_sends_each_reference_at_the_size_multiple` and `test_http_harness_sends_each_reference_at_the_size_multiple` (both with the non-default multiple 64), the shared-size and mismatch cases in `test_reference_downscale.py`. Mutant killed: `fitting_reference_not_rounded` | none |
| Listener refusal of a non-multiple reference | `editor.local_services.<id>.source_size_multiple` (the listener's multiple) | a positive integer whose square fits under the cap; the route must set it | r1-private (16) | `test_listener_refuses_an_invalid_size_multiple` (6 invalid values; 16 valid), `test_listener_refuses_a_non_multiple_reference_before_admission` (order against the cap and mismatch checks; a multiple of 4 admits 12x12), `test_both_endpoints_refuse_a_non_multiple_reference_with_422`, `test_the_route_listener_takes_its_size_multiple_from_the_route` (16 and the non-default 32; a missing multiple or cap fails closed). Mutants killed: `listener_multiple_unchecked`, `listener_multiple_hardcoded`. Live: the r1-private served run (422 `reference_size_not_multiple` for one 15x15 reference) | `REFERENCE_SIZE_NOT_MULTIPLE = "reference_size_not_multiple"` protocol-bound code for a safety-bound refusal |
| Served non-multiple probe | derived from the listener's `max_pixels_per_reference` and `source_size_multiple` | only on a capped listener; all three refusal cases required | r1-private | `test_plan_probes_a_capped_listener_s_three_reference_refusals`, `test_native_mask_route_sends_ordered_references_with_its_mask` (multiple 8: a 7x7 probe). Mutant killed: `not_multiple_probe_not_required`. Live: the r1-private served run | `NON_MULTIPLE_PROBE_SHORTFALL_PIXELS = 1` test-only probe geometry (labelled test-fixture geometry in code, like `GEOMETRY_PROBE_MULTIPLES`) |
| Probe fill (P3-7) | none | none needed: the refusals answer on size before any pixel is used | none | the probe tests above (sizes and codes only) | `_UNIFORM_PROBE_FILL = (128, 128, 128)` test-only probe content |
| Jinja environment (P3-3) | none | the mirrored subset; an unknown tag is a setup error and an undefined `strftime_now` is uncountable | none | the `generation-tag` case of `test_the_default_counter_refuses_an_unusable_approved_file_set`, `test_an_undefined_strftime_now_call_is_uncountable_never_counted`, `test_the_approved_template_needs_nothing_the_mirror_leaves_out`. Mutant killed: `strftime_now_mirrored` | artifact-bound (mirrors the pinned transformers renderer); `_SPECIAL_TOKEN_NAMES` artifact-bound |
| No-torch guard through the factory (P3-4) | none | fresh interpreter, `openai_images_prompt_token_counter` | the external 4B example | `test_the_guard_never_imports_torch_or_transformers`. Mutant killed: `guard_imports_transformers` (run with `PYTHONPATH` on the copy, because the probe is a child interpreter) | none |
| HTTP qualification output directories | `editor.services.<id>.http_qualification.output_directory` | project-local; the harness refuses an existing directory; covered by the HTTP configuration digests | `./runs/r2-wp12b2e/{flux,qwen}-http-dev` (dev and the 4 locals), `flux-http-eval` (native-mask), `flux-http-c06` (C06), `flux-http-reference` (r1-private and its 262,144 copy) | live: each harness created its new directory, and the rebound reports recompute | none |
| Rebound evidence paths and digests | `capability_evidence_path/_sha256`, `concurrency_evidence_path/_sha256`, `http_evidence_path/_sha256` | digest and report re-check at composition | dev, r1-private, native-mask, C06, the 4 locals, the 262,144 copy; every path spelled `./runs/r2-wp12b2e/...` by whole-value replacement | `test_bound_served_evidence_refuses_a_mismatched_digest`, `test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence`, the served-report tests above; `verify_bindings.py` and `check_composition.py` (Final gates) | none |

No setting was left unconfigured, and no configured field is ignored.

### Evidence and digests

All reports are under the ignored `runs/r2-wp12b2e/`. Every step started and ended at 0 MiB with no compute process, and none had to wait for the GPU. The steps ran one at a time, in the order of the table.

**Byte identity.** Every candidate image and base output is byte-identical to its WP12-B2d run with the same inputs and seed: `.tmp/wp12b2d/compare_outputs.py` for the base, service and HTTP reports, and `.tmp/wp12b2e/compare_candidates.py` for every `candidate-*.png` of the served runs. So none of the code changes altered a computation. The resize-to-multiple change leaves every live input as it was: the 1536x1024 FLUX references were already sent at 1248x832 (both sides multiples of 16), and the other routes send no reference. The Qwen private HTTP provenance files differ only in `capability_id`, which hashes the digests of the re-run base and service reports (`.tmp/wp12b2e/diff_json.py`).

| Evidence | Report | SHA-256 | Bound in (replaces) | Key figures |
|---|---|---|---|---|
| Qwen base 1536x1024 | `qwen-base-1536x1024/qwen21-qualification.json` | `b3a84aaf9d34aefbb43ccbe563531975740d859d0ddc182b8508810b71d0d98c` | dev, 4 locals (`8455e723…`) | call 254.8 s: worker startup 12.4 s, inference 241.1 s (12.1 s per step, 20 steps), MAE 31.9; board peak 3,612 MiB; child RSS 4,482,977,792 B; output `2d1790a9…`, identical to WP12-B2d |
| Qwen base 2048x2048 | `qwen-base-2048/qwen21-qualification.json` | `2696c60d9f9e7b760dad058de50e1e20b7d31bba27e8d3c5d9097f176e8cf7a8` | dev `qwen-image-2048` (`4afff450…`) | call 588.1 s: startup 12.4 s, inference 574.4 s (28.7 s per step), MAE 47.4; 5,742 MiB; RSS 4,542,406,656 B; output `27ad4f9c…`, identical |
| Qwen service 1536x1024 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | `d062f8864bbf7edc07a8d61acce803f973494677343ca1b38a7b5ad898a80f3b` | dev, 4 locals (`b4b35b83…`) | two callers in one batch, 445.6 s (22.3 s per step); 5,738 MiB; RSS 4,574,654,464 B; both candidates identical |
| FLUX private HTTP, r1-private | `flux-http-reference/flux2-http-qualification.json` | `07dfbf11b76cf28283efc42743c4e5f83ff02271c73263583340d746b5700344` | r1-private, 262,144 copy (`00d3f8ad…`) | schema 0.4; references 1536x1024 sent at 1248x832; reference request 104.2 s; two-caller batch 94.9 s; peak 6,110 MiB; RSS 3,186,589,696 B; 1040x1040 probe 422 `reference_too_large`, admission unchanged; budget `enforced` (6,144 MiB, 16 GiB); 4 of 4 outputs identical |
| FLUX private HTTP, dev | `flux-http-dev/flux2-http-qualification.json` | `b6907c5278150f13bf54b4a4b340b0ef73e25460f4e2cb7985d733f3fa3517b9` | dev, 4 locals (`a6e5a6c2…`) | batch 89.1 s; wrong capability rejected; 6,110 MiB; RSS 3,138,715,648 B; 4 of 4 outputs identical |
| FLUX private HTTP, native-mask | `flux-http-eval/flux2-http-qualification.json` | `53746590ad6877dcd8492a1c551e9c7b5fbadf4cba80ff419b48253588257269` | native-mask (`22e2de9f…`) | batch 88.9 s; 6,110 MiB; RSS 3,133,616,128 B; 4 of 4 outputs identical |
| FLUX private HTTP, C06 | `flux-http-c06/flux2-http-qualification.json` | `4a371b62f20450750941355e39ecda0d732ac049f31074ba6a8e0b29a78ce749` | C06 (`4e89b142…`) | batch 89.3 s; 6,110 MiB; RSS 3,127,500,800 B; 4 of 4 outputs identical |
| Qwen private HTTP, dev | `qwen-http-dev/qwen21-http-qualification.json` | `daf3e6bc0837562c549c6d1298affc1b07fb0a70ebfa167da8c60ceee35eccd8` | dev, 4 locals (`34be8f09…`) | batch 429.1 s; wrong capability rejected; 5,514 MiB; RSS 4,680,478,720 B; both candidate images identical; the provenance files differ only in `capability_id`, which hashes the re-run base and service report digests |
| SDXL served, dev | `sdxl-images-edit/images-edit-capability.json` (report `f1e81f5cb2be59196ae4828a25245f6f7fbc46375b0c088ebb065beba3cb3839`) | `2f1e9dc042309d5a218012e9fa81c75975a25208137c07ea4e7988ab7931fcbf` | dev (`29a6b7cb…`) | schema v5 (runtime: Python 3.12.10, Windows, AMD64, 21 distributions); 5 refusals; full 36.6 s (10.0 s + 25.0 s, 1.25 s per step), partial 33.2 s, partial at strength 0.75 29.3 s; 5 of 5 rounds batched in 50.8-51.2 s (inference 41.9-42.2 s); gaps 16, 0, 32, 31, 31 ms; 6,414 MiB single, 7,254 MiB rounds; RSS 9,584,418,816 B; 13 of 13 candidates identical |
| FLUX served, dev | `flux-images-edit-dev/images-edit-capability.json` (report `ab4c4a0321abd2934e158675ca8aaf2f074eaf570e0cd76e648ddb59d41e7bd4`) | `e034a165a975fa4078822f64a67d479a39f4b0b8783a8cf3e3e3cd5662b454bb` | dev (`20d9a11b…`) | 5 refusals; full 61.4 s (16.2 s + 44.0 s, 11.0 s per step), partial 57.3 s, partial at 0.6 60.7 s; 3 of 3 rounds batched in 137.4, 94.2 and 95.2 s (round 0: worker startup 37.0 s, inference 98.6 s, 24.7 s per step; rounds 1-2: inference 79.0-79.1 s, 19.7-19.8 s per step); gaps 47, 15, 15 ms; 3,562-3,566 MiB single, 6,114 MiB rounds; RSS 3,362,611,200 B; 9 of 9 candidates identical |
| Qwen served, dev 1536x1024 | `qwen-images-edit-dev/images-edit-capability.json` (report `371b489a61c37a1185bee825d89d0f2c91b515b38675379897ce75481aa6b0fd`) | `3e1b3d813db8467ac63529d451ec78d9c786d88aa57319470e74612e86010bfe` | dev (`147a4983…`) | 4 refusals; instruction edit 247.4 s (startup 13.8 s, inference 231.8 s, 11.6 s per step), MAE 33.8, candidate `42830a05…`; 2 of 2 rounds batched in 410.6 and 411.1 s (inference 399.2 and 399.5 s, 20.0 s per step); gaps 15, 0 ms; 3,728 MiB single, 5,684 MiB rounds; RSS 4,761,489,408 B; 5 of 5 candidates identical |
| FLUX served, r1-private | `flux-images-edit-reference/images-edit-capability.json` (report `7ab80c754157ad6d3774ec29164851a0e2d0241e24221c3db28b0980b25958f1`) | `2be723c6dd2d66a65d58fecaa3729d1e6e5fc446b0e032eddc93841c2ce8b242` | r1-private (`5e9f0153…`) | 5 refusals, plus three live refusals from `/v1/images/edits` without a candidate (cap 1,048,576): 422 `reference_too_large` (one 1040x1040 reference), 422 `reference_size_not_multiple` (one 15x15 reference) and 422 `reference_geometry_mismatch` (16x16 and 16x32); full 61.0 s (15.2 s + 44.6 s, 11.1 s per step), partial 56.1 s, partial at 0.6 47.9 s; reference edit 104.4 s (12.8 s + 90.4 s, 22.6 s per step) at 5,988 MiB, references 1536x1024 sent at 1248x832; 3 of 3 rounds batched in 89.1-89.4 s (inference 75.1-75.3 s, 18.8 s per step); gaps 16, 16, 16 ms; 3,562-3,566 MiB single, 6,110 MiB rounds; RSS 3,361,341,440 B; 10 of 10 candidates identical |
| Qwen served, 2048x2048 capacity one | `qwen-2048-images-edit/images-edit-capability.json` (report `fb02ae23d15ef6cfad6916302bd8d3788981357fff7b73087abe9d701ea2adda`) | `8db18dcfedd6d0063f0c98dfdc8de7215710e991a21f1e701d739e1cf954d432` | dev (`183297b4…`) | schema v2; 4 refusals; held instruction edit 571.8 s (startup 12.4 s, inference 558.5 s, 27.9 s per step), MAE 47.0, candidate `ada9fdc6…`, identical; a second request sent 0.33 s into the held edit got 429 `overloaded` with no candidate; 5,390 MiB; RSS 4,722,016,256 B |

Inputs: the SDXL and FLUX source `runs/e2e-white-mug-20260923/source.png` (`61188190…`); the FLUX references `runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png` (`65dd1a61…`, `0079b741…`, `3b93a8bf…`); the Qwen sources `runs/r2-wp12b2/inputs/qwen-source-1536x1024.png` (`681b5748…`) and `qwen-source-2048x2048.png` (`37f89937…`). The prompt is "Paint the mug cobalt blue." everywhere (the Qwen service run's second caller: "Paint the mug bright red.").

Every served report records the new v5 (or capacity-one v2) fields: the listener mode (`micro_batch` or `capacity_one`), `service_base_url`, the served Images Edit advertisement, capacity and lease configuration, and the runtime (Python 3.12.10, Windows, AMD64, the WeeLLM revision `de0fa799…`, the diffusers commit `e0118ade…` and the 21 distribution versions).

### Decision 53 check

Every generation call finished within 15 minutes. The longest were at 2048x2048: the Qwen base call took 588.1 s including a fresh child, and the held capacity-one edit took 571.8 s (558.5 s of inference).

| Route | Single request, s per step | Concurrent, s per step | Ratio (limit 3) |
|---|---|---|---|
| SDXL served, dev | 1.25 (full edit) | 2.10-2.11 (rounds) | 1.68 |
| FLUX served, dev | 11.0 (full edit) | 19.7-24.7 (rounds; round 0 is the slowest) | 2.24 |
| FLUX served, r1-private | 11.1 (full edit) | 18.8 (rounds) | 1.69 |
| FLUX private HTTP (4 profiles) | 11.0 (served dev full edit) | 22.2-23.7 (whole batch time over 4 steps, worker startup included) | at most 2.16 |
| Qwen service and private HTTP, 1536x1024 | 12.1 (base) | 22.3 (service), 21.5 (HTTP, whole batch time) | at most 1.85 |
| Qwen served, 1536x1024 | 11.6 | 20.0 (rounds) | 1.72 |
| Qwen 2048 capacity one | 28.7 (base) | none: one request at a time; the held edit took 27.9 s per step | not applicable |

Per-step figures from the served reports include text encoding, VAE decoding and PNG encoding.

**Slower first round on the dev FLUX listener (recorded, not investigated).** Round 0 of the served dev FLUX run took 137.4 s (worker startup 37.0 s, inference 98.6 s), against 101.6 s (22.1 s and 78.1 s) in WP12-B2d. Rounds 1 and 2 took 94.2 and 95.2 s, as before, and the r1-private rounds on the same model took 89.1-89.4 s. The step started and ended at 0 MiB with no other compute process, its candidates are byte-identical, and the ratio stays under the limit, so the cause was not investigated. The step's wall time was 542.8 s (491.8 s in WP12-B2d).

### Windows and measured gaps

Admission gaps come from `service-info` `recent_batches`, timed by Windows `time.monotonic` (15.625 ms tick). No window changed.

| Listener | Window | Served gaps (ms) | Rounds batched |
|---|---|---|---|
| FLUX reference route (r1-private) | 100 ms | 16, 16, 16 | 3 of 3 |
| SDXL, dev | 100 ms | 16, 0, 32, 31, 31 | 5 of 5 |
| FLUX.2 Klein, dev | 100 ms | 47, 15, 15 | 3 of 3 |
| Qwen-Image-2.1, dev (1536x1024) | 500 ms | 15, 0 | 2 of 2 |
| Qwen 2048 capacity one | 0 ms (required) | none | not applicable |

### Decisions taken (implementer, pending PM review)

1. **Executed-path rule, conservatively.** The Gemini planner modules (`gemini_requirement_provider`, `gemini_flash_lite_planner`, `gemini_call_ledger`) are hashed. They are planner providers of the same correction process, selected by configuration, not another editor route, so excluding them would rest on a profile setting rather than on the code path. The Gemini editor route (`gemini_correction_route`, `gemini_editor`) stays excluded as another route type.
2. **Exclusions need verified reasons and a definitions-only top level.** An excluded module that runs at import time in a hashed process may only define names, so importing it cannot change a hashed process. The three exclusions whose trace shows code (`embedding_server`, `knowledge_runtime`, `knowledge_api`) ran only PEP 695 generic-parameter scopes at definition time.
3. **Profile digests are not compared by the served re-check.** Binding the evidence into the profile changes both profile digests, so a comparison would refuse every freshly bound report. The outcome-relevant values are compared field by field instead: the route, binding, listener, service ID, URL, budget, served capability, Images Edit advertisement, capacity, lease configuration and runtime.
4. **Provenance-only fields.** The full platform string (its OS build changes with each Windows patch) and the GPU lease counters (they describe the run) are recorded but not compared. A distribution that is not installed is recorded and compared as `null`, so installing or removing one stales the report.
5. **The distribution list** (21 names) covers the compute, tokenizer, template, wire and validation libraries that the listener, the Images Edit adapter and the driver load. A change to any other package does not stale served evidence.
6. **Non-multiple probe geometry.** The probe is one `(m-1)x(m-1)` square, not `(m+1)x(m+1)`: at the smallest valid cap (m²) an `(m+1)` square would be answered as `reference_too_large`, because the cap check runs first. A multiple below 2 admits no probe, so a capped listener with one is refused by the plan.
7. **The FLUX private HTTP harness keeps its single `reference_too_large` probe** and its report schema. The non-multiple refusal is shared code (`_validate_request`) and is proven live on `/v1/images/edits` and by unit tests on both endpoints.
8. **Qwen-Image-2.1 references are unchanged.** Qwen routes have no reference cap (decision 55), so they send references unchanged; this task does not change that.
9. **Three wording fixes after step 02 (implementer finding).** After the Qwen base reports were bound, a search found two `flux2_private_http.py` docstrings that still said a fitting reference is sent unchanged, and an `images_edit_qualification.py` comment that listed only two refusal probes. They were corrected before step 03 (`.tmp/wp12b2e/patch_http_docstrings.py`). Neither file is in the Qwen base or service scope, so the two base reports stay valid (composition re-checks them at the end). The source snapshot was re-taken as `.tmp/wp12b2e/source-before-step03.json`. The original snapshot differs from the final tree in exactly those two files; the step-03 snapshot does not differ at all (Final gates). Fixing them later would have staled every FLUX, Qwen HTTP, served and capacity-one report again.
10. **HTTP output directories moved to `runs/r2-wp12b2e/`** in dev, native-mask, C06, r1-private, its 262,144 copy and the four locals, because the harnesses refuse an existing directory.
11. **Historical locals not touched.** The ignored `configs/evaluation/wp9-*` and `wp10-*` profiles still bind `runs/r2-wp12b1/sdxl-images-edit-4` and were stale before this task.
12. **`docs/note/N042-astra-pipeline-audit-1.md` has CR line endings.** It is an untracked file written by another agent during this task (16:51); it was not edited here and is reported to the PM. Every file this task changed is LF.

### Commands

Every command used `.venv\Scripts\python.exe` with `TEMP` and `TMP` set to `.tmp\wp12b2e\os-temp`. Each live step ran through `.tmp\wp12b2e\run_step.ps1`, which records `nvidia-smi` and the compute processes before and after, and waits up to 20 x 30 s for a free GPU (exit 97 means `BLOCKED`); it never waited. The full command lines and outputs are in `runs/r2-wp12b2e/logs/`.

| Step | Command (arguments after `python -m`) | Exit, wall |
|---|---|---|
| 01 | `image_correction qwen21-live-qualification --config configs/dev.yaml --route-id qwen-image --source-image runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --seed 7 --output-dir runs/r2-wp12b2e/qwen-base-1536x1024 --confirm-live` | 0, 297.0 s |
| 02 | the same for `--route-id qwen-image-2048 --source-image runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --output-dir runs/r2-wp12b2e/qwen-base-2048` | 0, 629.1 s |
| 03 | `image_correction qwen21-service-qualification --config configs/dev.yaml --route-id qwen-image --base-report runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json --prompt-a "Paint the mug cobalt blue." --prompt-b "Paint the mug bright red." --seed-a 7 --seed-b 8 --output-dir runs/r2-wp12b2e/qwen-service-1536x1024 --confirm-live` | 0, 476.5 s |
| 04-07 | `image_correction flux2-http-qualification --config {configs/r1-private-flux-evaluation.example.yaml, configs/dev.yaml, configs/flux2-klein-native-mask.example.yaml, configs/r1-c06-three-route-evaluation.example.yaml} --route-id flux2-klein --seed-a 11 --seed-b 12 --confirm-live` | 0, 239.8 / 129.0 / 128.2 / 129.4 s |
| 08 | `image_correction qwen21-http-qualification --config configs/dev.yaml --route-id qwen-image --seed-a 7 --seed-b 8 --confirm-live` | 0, 500.9 s |
| 09 | `image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id sdxl-images-edit --source runs/e2e-white-mug-20260923/source.png --output-dir runs/r2-wp12b2e/sdxl-images-edit --strength 0.75 --concurrent-rounds 5` | 0, 391.1 s |
| 10 | the same for `flux2-klein-images-edit`, `--output-dir runs/r2-wp12b2e/flux-images-edit-dev --strength 0.6 --concurrent-rounds 3` | 0, 542.8 s |
| 11 | the same for `qwen-image-images-edit`, `--source runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --output-dir runs/r2-wp12b2e/qwen-images-edit-dev --concurrent-rounds 2` | 0, 1,138.8 s |
| 12 | the same with `--config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein-images-edit`, three `--reference runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png` (each with `--reference-sha256`), `--output-dir runs/r2-wp12b2e/flux-images-edit-reference --strength 0.6 --concurrent-rounds 3` | 0, 587.2 s |
| 13 | `image_correction.images_edit_capacity_one_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-2048-images-edit --source runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --output-dir runs/r2-wp12b2e/qwen-2048-images-edit` | 0, 636.8 s |

Every step passed `--prompt "Paint the mug cobalt blue."`; every served step passed `--seed 20260926 --poll-milliseconds 200` and the source SHA-256. After each step the matching profiles were rebound with `.tmp/wp12b2/rebind.py`, which replaces the whole value, recomputes the new digest from the file on disk, asserts the expected pair count and refuses a `././` path. The three wording fixes after step 02 used `.tmp/wp12b2e/patch_http_docstrings.py` (decision 9).

Gate commands: `pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=86.77`; `ruff check src tests scripts`; `ruff format --check src tests scripts`; `flake8 src tests`; `mypy`; `git diff --check`; `.tmp/wp12b2c/check_lf.py` over `.tmp/wp12b2c/lf_targets.py`; `.tmp/wp12b2c/load_profiles.py`; `.tmp/wp12b2/verify_bindings.py`; `.tmp/wp12b2c/check_composition.py`; `.tmp/wp12b2/source_snapshot.py check` against both snapshots; `.tmp\wp12b2e\run_mutants.ps1` and `.tmp\wp12b2e\run_mutant_one.ps1`; `nvidia-smi`.

### Final gates (after every live run; GPU idle)

| Gate | Result |
|---|---|
| Full CPU suite with coverage (`.tmp/wp12b2e/suite2.log`) | 4,635 passed, 28 skipped (platform and symlink-privilege skips), 1 warning, 530.1 s; coverage 87.52 % (required 86.77 %). The pre-live run (`suite1.log`) had exactly two failures, `test_correction_reaches_managed_editors_only_through_images_edit[configs/dev.yaml]` and `test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence`. Both compose the live-bound evidence, which the changes had staled; both pass after the rebinds. No decision-62 timing flake occurred. |
| `ruff check src tests scripts` | clean |
| `ruff format --check src tests scripts` | 343 files already formatted |
| `flake8 src tests` | clean |
| `mypy` (bare) | no issues in 145 source files |
| `git diff --check` | clean; re-run after the final documentation edits |
| LF (`check_lf.py` over every changed and untracked text file, plus the four locals and the 262,144 copy) | 44 of 45 clean; re-run after the final documentation edits. The one failure is `docs/note/N042-astra-pipeline-audit-1.md` (CR line endings), an untracked file another agent wrote during this task; it was not edited here (decision 12) |
| Profiles (`load_profiles.py`: tracked, service and ignored local profiles) | 58 of 58 load |
| Bound digests (`verify_bindings.py` over dev, r1-private, native-mask, C06, both vLLM-Omni examples, the four locals and the 262,144 copy; `.tmp/wp12b2e/verify-bindings.log`) | 82 OK, 0 failures; 3 intentional placeholders (both vLLM-Omni examples and the 262,144 copy's served route); no profile path contains `././`, `superseded-doubled-path/` or `r2-wp12b2d/` |
| Composition (`check_composition.py` over dev, r1-private, native-mask, C06 and the four locals; `.tmp/wp12b2e/composition-after-live.log`) | 26 of 26 listener and route checks OK. Every managed Images Edit route passes the fuller served-report re-check, and the two Qwen base reports bound before the decision-9 wording fix still compose. Before the live round the same check refused every stale item (`.tmp/wp12b2e/composition-before-live.log`) |
| Hash-scope snapshots (`source_snapshot.py check`) | against `.tmp/wp12b2e/source-before-step03.json`: `changed []`, so no runtime source file changed after step 02. Against `.tmp/wp12b2e/source-before-live.json` (taken before step 01): exactly `flux2_private_http.py` and `images_edit_qualification.py`, the decision-9 wording fix, neither in the Qwen base scope |
| Mutants (a fresh isolated copy under `.tmp/wp12b2e/mutant-copy` per mutant, `-o pythonpath=<copy>/src`, the import-origin test in every run) | pre-live (`mutants.log`): baseline passed, 13 of 13 killed. After the live round (`mutants-post-live.log`): baseline 69 passed, 14 of 14 killed: `served_mode_unchecked`, `served_runtime_unchecked`, `served_url_unchecked`, `served_images_edit_unchecked`, `served_capacity_unchecked`, `served_lease_counters_compared`, `served_scope_drops_result_gate`, `flux_http_scope_drops_visual_verifier`, `listener_multiple_unchecked`, `listener_multiple_hardcoded` (new: the route listener must take its multiple from the route), `fitting_reference_not_rounded`, `not_multiple_probe_not_required`, `strftime_now_mirrored`, `guard_imports_transformers` |
| GPU | 0 MiB, no compute process, no Python process left |

### Not run

- Linux and the H200 (every route).
- The external routes (vLLM-Omni FLUX.2 Klein 4B and 9B, SGLang Qwen-Image-2.1): `not_run` live. Their evidence stays hash-bound only.
- The VLM manifest re-qualification (WP13 owns it) and `configs/qwen-image-2-1.example.yaml` (WP4 reports, stale before this task).
- A live non-multiple reference through the private HTTP harness (`/v1/edit`): the refusal is shared code, proven live on `/v1/images/edits` and by unit tests on both endpoints.
- A live 1000x1000 or 1254x1254 reference edit: the transform is covered by unit tests on correction and both harnesses; the WP8 references run in WP8.
- A quality review of any candidate (see the byte-identity result).

## Handoff

### Current status

- **WP12-B2e:** `DONE` by the implementer, pending the independent reviews under decisions 65 and 70 (Opus QA and Codex GPT-6 Astra). Nothing is committed.
- **Code:** the four top hash scopes hash the correction path (105-108 files each, 16 verified exclusions); the served re-check compares the listener mode, runtime, URL, Images Edit advertisement, capacity and lease configuration (served v5, capacity one v2); every sent reference is rounded down to the route's size multiple; the managed listener refuses a non-multiple reference with 422.
- **Live:** all 13 stale reports were re-run once on the 8 GB GPU, passed and are bound; every candidate and base output is byte-identical to WP12-B2d; the three 422 refusals ran live on the r1-private served route; decision 53 held.
- **Gates:** suite 4,635 passed with 87.52 % coverage; 14 of 14 mutants killed; 58 of 58 profiles load; 82 digests recompute; 26 of 26 composition checks pass; lint, format, flake8, mypy and `git diff --check` clean; LF clean except the other agent's N042 note; GPU at 0 MiB.
- **Open for the PM:** implementer decisions 1-12; the WP13 consequence below; the N042 line endings (decision 12).

### What was already done

- **Code:** items 1-6 under "Code changes", with tests. Mutants on isolated copies: see Final gates.
- **Scope decision evidence:** the scope additions, the 16-entry exclusion table and its verification (import graph, execution trace, call sites, served derivation).
- **Live:** the stale list above, re-run once and rebound by whole-value replacement.
- **Documentation:** `docs/editors.md`, `configs/README.md`, `docs/dependencies-and-environments.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` (the recurring hash-scope lesson extended), STATUS and this record.

### What the next agent must do

- **QA (Opus, and Codex GPT-6 Astra under decision 70):** review independently. The main risks:
  - the executed-path rule and the 16 exclusions, including decision 1 (Gemini planner modules hashed);
  - `validate_served_report`: the new runtime, URL, endpoint, capacity and lease comparisons, and the fields it leaves as provenance (decisions 3 and 4);
  - the resize-to-multiple transform on correction and both harnesses, and the listener refusal order;
  - the three post-step-02 wording fixes and the re-taken source snapshot (decision 9).

  Reproduce any finding by test before acting on it.
- **PM:** review decisions 1-12, and note the consequence for WP13: an edit to any VLM, observation, visual-verifier or `qwen_service` module now stales the FLUX and Qwen private HTTP, served and capacity-one reports, so WP13 needs an editor re-run before it hands off.
- **WP8** may use every bound route. The C01 and C13 1254x1254 references will be sent at 1024x1024 on the r1-private route (decision 71).

### What must not be repeated

- **Re-runs to skip:** every report in "Evidence and digests" is current. Do not re-run one unless a file in its scope, a compared runtime distribution or a bound configuration value changes.
- **Paths:** do not respell a bound evidence path after a live round; the Qwen HTTP and served reports record those strings.
- **Settled questions:** do not re-derive the exclusion table without a new import edge (the pinned-importer test reports one); do not compare profile digests; do not add a client-side refusal for non-multiple references.
- **Hashed files:** the four top scopes now hold 105-108 files each. Run `tests/unit/test_evidence_hash_scopes.py` before any live run, and search the hashed files for statements your change invalidates before the first live step (decision 9).

## QA review (2026-09-27, agent review under user delegation)

Reviewer: Claude Code, Claude Opus 5.5 through `general-purpose` with `model: opus`, adopting `.claude/agents/opus-qa-high.md` without its preloaded skills (the Bash tool is broken; PowerShell only). Difficulty hard, effort high. Scope: WP12-B2e only, on top of `e9ff47f` plus the reviewed WP12-B2d working tree. No GPU, network or cloud call; nothing under `.secrets/` was touched; nothing committed. QA scratch files are under `.tmp/qa-wp12b2e/`.

### Verdict: PASS WITH FIXES

No P0, P1 or P2 finding. The claimed gates reproduce exactly. One P3 test gap was fixed in a test file (no `src/` or `configs/` change, so no evidence is staled). Three P3 items and one observation are left for the PM; each fix touches a hashed file, so it should ride with the next change that re-runs the affected evidence anyway.

### Findings

**P3-1 (fixed by QA): no test refused a report without a GPU lease for a leased listener.** `validate_served_report` refuses it correctly (`images_edit_served_evidence.py:515`), but a mutant that accepts a missing lease (`if recorded_lease is not None and ... != expected_lease`) passed all 55 pre-QA tests of `test_images_edit_served_evidence.py`.
- Fix: two cases added to `test_a_report_that_does_not_describe_the_current_route_is_refused`: `served.gpu_lease = None` and `served` without `gpu_lease`, both "GPU lease differs".
- Reproduction: `.tmp/qa-wp12b2e/qa_mutant.py lease_none_accepted` on an isolated copy with `-o pythonpath=<copy>/src` and the import-origin test: baseline 57 passed; mutant 2 failed (exactly the two new cases), 55 passed. The copy was removed afterwards.

**P3-2: the definitions-only guard accepts import-time side effects.** `_offending_top_level` (`tests/unit/test_evidence_hash_scopes.py:481-496`) accepts any plain-name assignment whatever its right-hand side, every decorator, every class body and every default argument. So a later edit to an excluded module, such as `_X = os.environ.setdefault(...)`, `@hashed_registry.register` or a statement in a class body, can change a hashed process at import time without staling any report. Today every excluded module passes, so no current evidence is affected; the guard is weaker than the record states ("may only define names").
- Reproduction: `.venv\Scripts\python.exe .tmp\qa-wp12b2e\probe_definitions_only.py` prints `offending: []` for a probe with all four patterns.
- Suggested fix (test-only, stales nothing): allow only literal, name, attribute and approved-constructor right-hand sides (`re.compile`, `frozenset`, `tuple`, `Field`, `TypeAdapter`, `logging.getLogger`, `Final` containers), refuse decorators outside an allowlist, and apply the same check to class bodies and default arguments. Or state the narrower guarantee in the record and the test docstring.

**P3-3: "aspect kept" is approximate; narrow references are resampled anisotropically.** `planned_reference_size` rounds each side down independently and `downscale_reference_png` resamples to that size. Distortion per axis is below one multiple over that side: under 1.6 % for a 1,000-pixel side at multiple 16, but large for a thin reference.
- Reproduction: `planned_reference_size(31, 1000, 1048576, 16)` returns `(16, 992)` (width scale 0.52, height scale 0.99); `(4000, 120)` returns `(4000, 112)` (a 6.7 % vertical squash). Command: `.venv\Scripts\python.exe -c "from image_correction.reference_downscale import planned_reference_size as p; print(p(31,1000,1048576,16), p(4000,120,1048576,16))"`.
- The WP8 inputs (1254x1254) and the live inputs (1536x1024) are unaffected. The claim "keeps the aspect ratio" appears in `docs/editors.md` (lines 294 and 347), `configs/README.md` (lines 275 and 279), `implementation-notes.md` (line 1901), `tasks/STATUS.md` and this record.
- Suggested fix: reword the documentation now ("aspect kept to within one size multiple per side"); the `reference_downscale.py` docstring is hashed, so fix it only with the next change that re-runs FLUX evidence. If thin references matter, the PM could decide to refuse a reference whose two axis scales differ by more than a stated tolerance.

**P3-4: at a valid cap below 2·m² the planned geometry-mismatch probe cannot succeed.** The probe sends `(m, m)` and `(m, 2m)`. Configuration admits a cap as small as m², and the listener checks the cap first, so it answers `reference_too_large` and the live served run fails after the listener has started. The mismatch probe comes from WP12-B2d; this task's refusal-order analysis considered the smallest cap for the non-multiple probe only. `test_plan_probes_a_capped_listener_s_three_reference_refusals` asserts this impossible probe at cap 256 with multiple 16.
- Reproduction: `.venv\Scripts\python.exe .tmp\qa-wp12b2e\probe_small_cap.py` prints `listener answered reference_too_large` for sizes `((16, 16), (16, 32))` at cap 256.
- Impact: fail closed and no bound profile is affected (the smallest bound cap is 262,144).
- Suggested fix: the plan refuses a capped listener whose cap is below the largest probe area (2·m²) with a precise error, like its "no usable size multiple" refusal, plus a failure test. `images_edit_qualification.py` is hashed, so this belongs to the next change that re-runs served evidence.

**Observation (no severity): VCS commits are provenance only.** The served re-check compares version strings. WeeLLM (`0.1.0`) and diffusers (`0.41.0.dev0`) are Git pins whose version does not identify the commit. A different commit at the same version passes composition. The compute child still fails closed at load (`flux2_editor.py:755-767`, `verify_pinned_diffusers` and `_verify_weellm_provenance`), so no wrong model can run, but the refusal comes at the first request, not at composition. Consider adding the PEP 610 `commit_id` of Git-pinned distributions to `served_runtime_identity` at the next served schema change. For future Linux evidence, the `nvidia-*` CUDA wheels and `triton` are separate distributions that the list does not name (Windows bundles CUDA inside `torch`).

### Review of the requested points

1. **Hash scopes, exclusions and PM decision 1:** reproduced.
   - The four scopes hold 105, 105, 107 and 108 files, with no duplicates; the Qwen base and service scopes hold 11 and 8 files. The 41 newly scoped modules are in all four scopes, and there are 16 exclusions.
   - 37 of the 145 package modules are unhashed. The 21 that are not in `SCOPE_EXCLUSIONS` are imported by no hashed module (for example `api`, `sam3_worker`, the knowledge store modules).
   - No hashed module uses a dynamic project import or a `module:attr` server string; the only string entry points are `-m` pairs, which the closure follows.
   - Each exclusion reason was read against its call sites. For example, `embedding_client_from_settings` is called nowhere in `src/`, and `GeminiCorrectionRouteExecutor` is built only in the non-`openai_images_edit` branch (`correction_production.py:230-256`).
   - Decision 1 (Gemini planner modules stay hashed): agreed. It is the conservative reading; the cost is that planner edits stale editor evidence.
2. **`validate_served_report`:** checked in code and by the tests.
   - Compared: kind and listener mode, the file list and digests, the runtime identity (python, os, machine and 21 versions), route and binding, listener dump, service ID, listener URL, budget, the served capability (parsed strictly), Images Edit advertisement, capacity, and the lease configuration.
   - Provenance only: the platform string, the lease counters, the WeeLLM and diffusers labels, and the profile digests.
   - Decision 3 (profile digests not compared): agreed. The only listener-process inputs outside the compared fields are the managed cache and temp paths (`managed_service_server.managed_runtime_environment`) and inbound security, neither of which changes a served outcome.
   - Decision 4: agreed, with the observation above.
   - The capacity comparison is sound because every `EditorServiceConfig` field is a scalar (no tuple against list mismatch), and the lease derivation creates no files at composition (`gpu_lease.py:278` runs only on acquire).
3. **Round-down and refusal order:**
   - `planned_reference_size` never upscales and refuses a side below one multiple. `cap_request_references` checks the planned sizes before any decode. Correction and both harnesses share the function, and `config.py:2933` keeps the binding and listener multiples equal.
   - Listener order: `_validate_request` in `private_flux_evaluation.py:109-128` checks the cap, then the multiple, then the geometry, then the base checks, and `EditorManagedService.edit` admits only after `_validate_request` (`editor_service.py:349-355`). Both endpoints call `service.edit` (`editor_service.py:1184` and `1232`).
   - "Admission" here means the service admission. The HTTP endpoint's own `endpoint_admission` is taken first, so an overloaded endpoint answers 429 before any 422. That order is correct and matches the tests.
   - The live r1-private served report records all three 422 codes with the expected sizes (`[[1040,1040]]`, `[[15,15]]`, `[[16,16],[16,32]]`).
4. **Decision 9:** verified. `source_snapshot.py check` against `source-before-step03.json` gives `changed []`, and against `source-before-live.json` it gives exactly `flux2_private_http.py` and `images_edit_qualification.py`. Neither file is in the Qwen base scope (11 files, listed by the QA run), and both Qwen base reports still compose.
5. **Implementer decisions 1-12:**
   - Decisions 1-11: no disagreement. Decision 2 carries P3-2, decisions 4 and 5 carry the observation, and decision 6 is correct but P3-4 affects its sibling probe.
   - Decision 12 is moot at review time: `docs/note/N042-astra-pipeline-audit-1.md` now has 0 CR bytes (last written 19:02), so every changed and untracked text file is LF.

### Commands run and results

All commands used `.venv\Scripts\python.exe` with `TMP` and `TEMP` set to `.tmp\qa-wp12b2e\os-temp`. No `CUDA_VISIBLE_DEVICES` was set.

| Command | Result |
|---|---|
| `pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=86.77` (full suite, collected before the QA test edit; `.tmp/qa-wp12b2e/suite.log`) | 4,635 passed, 28 skipped, 1 warning, 529.4 s; coverage 87.51 %; exit 0 |
| `pytest` on `test_images_edit_served_evidence.py`, `test_evidence_hash_scopes.py`, `test_flux_reference_listener.py`, `test_reference_downscale.py` and `test_flux_prompt_tokens.py::test_the_approved_template_needs_nothing_the_mirror_leaves_out` (after the QA edit) | 139 passed; the template test ran, not skipped |
| `.tmp/wp12b2/verify_bindings.py` over dev, r1-private, native-mask, C06, both vLLM-Omni examples, the four locals and the 262,144 copy (`.tmp/qa-wp12b2e/verify-bindings.log`) | 82 OK, 3 placeholders, 0 failures |
| `.tmp/wp12b2c/check_composition.py` over dev, r1-private, native-mask, C06 and the four locals (`.tmp/qa-wp12b2e/composition.log`) | 26 of 26 OK |
| `.tmp/wp12b2c/load_profiles.py` | 58 of 58 loaded |
| `.tmp/wp12b2/source_snapshot.py check` against both snapshots | as in point 4 |
| `Get-FileHash` over the 8 base, service and HTTP reports; `.tmp/qa-wp12b2e/inspect_reports.py` over the 5 served evidence and report pairs | every digest equals the "Evidence and digests" table; every report `report_sha256` equals the bound value; kinds v5 or capacity-one v2, 107 or 108 files, runtime Python 3.12.10, Windows, AMD64; the current `served_runtime_identity()` equals the recorded one |
| `.tmp/qa-wp12b2e/scope_counts.py` | the counts in point 1 |
| `.tmp/qa-wp12b2e/qa_mutant.py` (`none`, `lease_none_accepted`) | as in P3-1 |
| `.tmp/qa-wp12b2e/probe_definitions_only.py`, `probe_small_cap.py`, the `planned_reference_size` command | as in P3-2, P3-4 and P3-3 |
| `ruff check src tests scripts`; `ruff format --check src tests scripts`; `flake8 src tests`; `mypy`; `git diff --check`; CR scan of every changed and untracked file | all clean (343 files formatted; mypy found no issues in 145 files); 0 CR bytes |
| `nvidia-smi` | 0 MiB; the review started no process that is still running |

### Configuration audit check

- Every changed operational value in the Configuration audit has a row with a non-default override or failure test, and every retained literal is classified.
- The QA additions strengthen the "Served GPU lease configuration" row (the missing-lease cases).
- `NON_MULTIPLE_PROBE_SHORTFALL_PIXELS` and `_UNIFORM_PROBE_FILL` are classified test-only although they sit in the hashed qualification driver. This is acceptable by the `GEOMETRY_PROBE_MULTIPLES` precedent, because the driver is a live test tool.
- Gaps (no new setting, only missing failure tests): the plan refusal for a cap below 2·m² does not exist (P3-4). The "aspect kept" wording in the reference-resize row is approximate (P3-3).
- No configured field is ignored. No profile holds `././`, `r2-wp12b2d/` or `superseded-doubled-path/`.

### Changed by QA

- `tests/unit/test_images_edit_served_evidence.py`: the two parametrized cases of P3-1 (ruff, format and flake8 clean; LF).
- This section.
- Scratch scripts under `.tmp/qa-wp12b2e/` (not tracked).
