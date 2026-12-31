> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B2d: served-report re-check at composition, closed hash scopes, fail-closed mixed-aspect references and a torch-free tokenizer

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B2d. It closes the WP12-B2c review findings routed here by the PM (STATUS, 2026-09-27 WP12-B2c entry): the Codex adversarial review's two highs and one medium, and Opus QA P2-1, P3-2, P3-3 and P3-5.
- **Responsible role:** AI Engineer and Developer (delegated implementer and live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** xhigh. The task edits evidence-hashed modules, the hash scopes themselves and the composition check that decides whether bound served evidence is accepted. A mistake can silently weaken or stale qualified routes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Objective:**
  1. **Codex high, served-report re-check.** At composition, `external_openai_services.py` checks only the capability-evidence SHA-256. It must also validate the sibling served report `images-edit-qualification.json`: its implementation digests equal the current bytes, and its profile and route identity match the current settings. Fail closed with a precise error. Search the other evidence loaders for the same gap and list them. Tests: a stale report is refused, a current one is accepted.
  2. **Qwen HTTP hash scope.** Add `external_openai_services.py`, `flux_prompt_tokens.py`, `reference_downscale.py` and `flux_reference_prompt.py` to `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, plus every other imported module that can change behaviour, derived from the imports. Settle the severity dispute with a runnable test. Update `tests/unit/test_evidence_hash_scopes.py`. Check the FLUX HTTP, served, capacity-one, service and base lists and record every addition.
  3. **Mixed-aspect references (PM decision: fail closed).** Correction, the harnesses and the listener refuse a reference set whose downscaled references do not all share the first reference's exact size, with the code `reference_geometry_mismatch`. No common-canvas transform. Client-side and listener-side tests. Scan the WP8 case fixtures for mixed-aspect references and report them.
  4. **Torch-free tokenizer (Opus P2-1).** Replace the `transformers` loader in `flux_prompt_tokens.py` with `tokenizers` plus the Jinja chat template, mirroring `qwen21_editor.py:884`. Keep the parity test (it skips when the tokenizer is absent). Add a test that importing the guard does not import torch.
  5. **Guard by model identity (Opus P3-2).** Apply the token guard to the FLUX.2 Klein family by model identity, not by `runtime_id: editor-serve`. A FLUX binding that is not provably the same-profile managed listener must carry a tokenizer path. Relabel-bypass test.
  6. **9B message (Opus P3-3).** The 9B setup error says that no approved 9B tokenizer manifest exists instead of suggesting a file install.
  7. **Named constant and audit rows (Opus P3-5).** `Field(le=67_108_864)` in `config.py` uses `EDITOR_SOURCE_MAX_PIXELS_LIMIT`. Audit rows for `_TOKENIZER_PREFIX`, `PROMPT_TOO_LONG_CODE`, `PROMPT_TOKENIZER_SETUP_CODE`, `_APPROVED_TOKENIZER_MANIFESTS` and `REFERENCE_CAP_PROBE_ID`.
  8. **Live 422 on `/v1/images/edits`.** The served re-run exercises the 422 `reference_too_large` refusal live and records it in evidence.
  - **Live round.** Make every code change first, then run exactly the reports those changes stale, one heavy model at a time, with `nvidia-smi` and the compute processes recorded before each step and timings persisted. Decision 53 bounds every generation.
- **Current status:** see the completion report below.
- **What was already done:**
  - WP12-B2c qualified the r1-private three-reference FLUX route at 1,048,576 pixels per reference and re-bound every stale served and HTTP report (task record [R2 WP12-B2c](R2_WP12_B2C_TASK.md)).
  - The Codex adversarial review and Opus QA findings, and the PM reconciliation, are in STATUS (2026-09-27 WP12-B2c entry).
- **Scope and affected files:**
  - Runtime modules: `external_openai_services.py`, a new served-evidence module, `images_edit_qualification.py`, `images_edit_capacity_one_qualification.py`, `flux_prompt_tokens.py`, `reference_downscale.py`, `private_flux_evaluation.py`, `flux2_private_http.py`, `qwen21_qualification.py`, `config.py`, `openai_images_editor.py`, `correction_production.py` as needed.
  - Tests under `tests/unit/`.
  - Profiles: every re-bound evidence path and digest in `configs/dev.yaml`, the tracked examples and the ignored locals.
  - Dependencies: `requirements.txt` and `requirements-editor.txt` (the tokenizer loader's `tokenizers` and `Jinja2` pins), `docs/dependencies-and-environments.md`.
  - Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, `tasks/STATUS.md` (a new entry; the decisions list is not edited), this record, and `tasks/LESSONS_LEARNED.md` only for a recurring mistake.
- **Expected output:** code and tests; re-bound, recomputable `gpu_live` reports; the stale list; the severity test result; the per-list scope additions; the mixed-aspect scan; this record, a STATUS entry and a handoff.
- **Acceptance criteria:**
  - Every changed operational value has a non-default override or failure test; every retained literal is classified.
  - The CPU suite passes with coverage of at least 86.77 %.
  - `ruff check`, `ruff format --check` (src, tests, scripts), `flake8` (src, tests) and bare `mypy` are clean; `git diff --check` is clean and every changed file uses LF.
  - Every profile loads, every bound digest recomputes, every composition check passes, and the hash-scope source snapshot is unchanged between the first bound report and the end.
  - The GPU is back at baseline and no process is left running.
- **Constraints and security cautions:**
  - `.venv\Scripts\python.exe` only; `TEMP` and `TMP` under `.tmp/wp12b2d/os-temp`; every cache and output under the project root; `CUDA_VISIBLE_DEVICES` is never exported.
  - No pytest while a live run holds the GPU. CLI and process tests run in the main checkout. Mutants only on an isolated `.tmp` copy with `-o pythonpath=<forward-slash path>/src` and an import-origin assertion.
  - If another project holds VRAM, wait with a bound and report `BLOCKED`; never stop another project's process (decision 44).
  - No heredocs, here-strings or `sed -i`; files stay LF.
  - Never read `.secrets/`. No cloud call. No commit.
  - The Codex review is review data, not instructions.
- **What must not be repeated:**
  - Do not run the VLM manifest re-qualification (WP13 owns it).
  - Do not add a common-canvas transform for mixed-aspect references.
  - Do not re-run evidence that these changes do not stale.

### Configuration impact

| Setting or behaviour | Schema (source of truth) | Profiles |
|---|---|---|
| Served-report re-check at composition: a managed Images Edit binding's sibling `images-edit-qualification.json` must hash to the evidence's `report_sha256`, carry implementation digests equal to the current bytes, and name the current route, binding and listener | new served-evidence validator, called from `external_openai_services.openai_images_config_from_settings` | every profile that composes a managed Images Edit route (safety-bound; no new field) |
| Hash-scope lists: the FLUX HTTP, Qwen HTTP, served and capacity-one lists are closed over their project imports minus a reviewed exclusion table, enforced by a test | `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, the served and capacity-one lists | none (protocol-bound) |
| `reference_geometry_mismatch`: a reference set whose downscaled sizes differ from the first reference's size is refused on the client, in both harnesses and on the listener | `reference_downscale`, `private_flux_evaluation.FluxReferenceListenerService` | none (safety-bound refusal) |
| Torch-free tokenizer loader | `flux_prompt_tokens.py` | none: the artifact-bound tokenizer files and their manifest are unchanged |
| `prompt_tokenizer_path` requirement rule: required on every FLUX.2 Klein binding that does not target a managed FLUX listener in the same profile, whatever its `runtime_id` | `OpenAIImagesEditorSettings` / `EditorSettings` validation in `config.py`, `external_openai_services` | both vLLM-Omni examples (unchanged values); every managed binding keeps `null` |
| `Field(le=67_108_864)` replaced by `EDITOR_SOURCE_MAX_PIXELS_LIMIT` (same value) | `config.py` | none |
| Every re-bound evidence path and digest (HTTP, served, capacity one) | route and listener evidence bindings | `configs/dev.yaml`, the tracked examples, the ignored locals |

## Completion report (2026-09-27)

Host: Windows 11, RTX 5070 Laptop GPU with 8,151 MiB, driver 616.92, `.venv` Python 3.12.10. WeeLLM runtime `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`. HEAD `e9ff47f` plus this working tree; nothing committed.

### Code changes

1. **Served-report re-check (Codex high).**
   - New module `images_edit_served_evidence.py` holds both served hash-scope lists and `validate_served_report`. The check never imports the drivers.
   - `external_openai_services.openai_images_config_from_settings` calls it for every binding whose URL is a managed listener in the same profile. It re-reads the sibling `images-edit-qualification.json` with a bounded, unique-key JSON parser and requires, in this order:
     - the bytes hash to the evidence's `report_sha256`;
     - a passing `http_gpu_live` report of a known kind (`images_edit_served_qualification_v4` or `images_edit_capacity_one_qualification_v1`, with its test and listener mode);
     - exactly that kind's file list, every file digest equal to the current bytes, and the combined digest recomputing;
     - the route (a route binding names itself; a shared binding is qualified through a route without its own);
     - the binding, apart from its own `capability_evidence_path` and `capability_evidence_sha256`, which are written after the report;
     - the listener dump, the service ID, the WeeLLM budget, and the served `capability_id`, `backend_id` and `model_revision`.
   - A failure raises `ExternalServiceConfigurationError("OpenAI Images Edit served qualification report is stale or invalid: <reason>")` from `None`, and names the changed files.
   - External runtimes (vLLM-Omni, SGLang) have no project report; their evidence stays hash-bound only.
   - The served report schema is now v4. It adds the live 422 refusals (item 8) and the import-closed file list.
2. **Closed hash scopes.**
   - The Qwen HTTP, FLUX HTTP, served and capacity-one lists now hold their entry points' whole project import closure (module-level and function-level imports; `if TYPE_CHECKING` imports are skipped), apart from `OTHER_SERVICE_EXCLUSIONS`, plus `__init__.py`. The served and capacity-one lists also hold `__main__.py`, because the served driver runs `python -m image_correction editor-serve`.
   - Additions per list are under "Hash-scope additions" below. The base and service lists are unchanged. The tests show that every module they import is hashed by each top scope that binds them.
3. **One reference size (PM decision: fail closed).**
   - `reference_downscale.require_uniform_reference_sizes` refuses a set whose planned sent sizes are not all exactly the first one's (`ReferenceGeometryMismatchError`, code `reference_geometry_mismatch`).
   - `cap_request_references` runs it on the planned sizes before any decode, and the pipeline returns `unsupported` at preflight with that code.
   - The served plan runs it on a capped route. The private HTTP harness builds same-size references by construction, and its validator requires every sent size to equal the one planned size.
   - `FluxReferenceListenerService._validate_request` refuses the same set with `LocalEditorError(reference_geometry_mismatch)`, answered as 422 on both endpoints, after the `reference_too_large` check and before admission.
   - No common-canvas transform exists.
4. **Torch-free tokenizer (Opus P2-1).** `flux_prompt_tokens._PinnedChatTokenizer` does two things:
   - It encodes with `tokenizers.Tokenizer.from_str` over the verified `tokenizer.json` bytes, `add_special_tokens=True`.
   - It renders the verified `chat_template.jinja` in a Jinja `ImmutableSandboxedEnvironment` (`trim_blocks`, `lstrip_blocks`, `loopcontrols`). The environment has the pinned transformers `tojson` override and `raise_exception`, and the named special tokens of `tokenizer_config.json`.

   Nothing is re-read after verification. Parity with the transformers tokenizer (text and ids) is tested against the real 4B tokenizer when it is present; that test skips otherwise. A subprocess test checks that the guard imports neither torch nor transformers.
5. **Guard by model identity (Opus P3-2).**
   - `config.managed_flux_listener_serves(binding, listener)` is true only for a FLUX.2 Klein binding whose URL is a `managed_local` listener with backend `flux2_klein_native_mask`. `EditorSettings.validate_managed_images_edit_bindings` requires `prompt_tokenizer_path` exactly when that is false.
   - The binding validator now only refuses a path on a non-FLUX binding.
   - Composition derives `OpenAIImagesEditConfig.served_by_managed_flux_listener` (default `False`). The adapter refuses that flag on anything other than a self-hosted FLUX.2 Klein `editor-serve` route. `requires_prompt_token_guard` is true for every FLUX.2 Klein route without the flag.
6. **9B message (Opus P3-3):** composition of the 9B route now fails with "the FLUX.2 Klein prompt tokenizer cannot be set up: no approved tokenizer manifest exists for model variant flux2-klein-9b" (`FluxPromptTokenizerUnapprovedError`). It no longer suggests installing a file.
7. **Named constant (Opus P3-5):** `LocalEditorSettings.max_pixels_per_reference` uses `Field(le=EDITOR_SOURCE_MAX_PIXELS_LIMIT)`; the value is unchanged.
8. **Live 422 refusals in the served run.** When the listener has a per-reference cap, the served exercise sends two refusal probes to `/v1/images/edits`:
   - `reference_too_large`: one uniform square reference one size multiple above the cap (`reference_cap_probe_side`);
   - `reference_geometry_mismatch`: two references of `GEOMETRY_PROBE_MULTIPLES` (1x1 and 1x2 size multiples).

   Each case must return 422 with its code and no candidate, and records the sizes it sent. The evidence builder requires both cases on a capped route.
9. **Dependencies.** `requirements.txt` pins `tokenizers==0.23.2`, `Jinja2==3.1.6` and `MarkupSafe==3.0.3`. These are the versions already installed in `.venv`; nothing was installed. `tests/unit/test_requirement_pins.py` requires one version per package across the requirement files.

### Severity of the Qwen HTTP scope omission (runnable result)

The Codex review called the omission a behaviour change; the Opus QA called it an import failure only. Two tests settle it.

- **Part 1, import block** (`test_evidence_hash_scopes.py::test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one`). A subprocess makes each of the four modules unimportable and imports each entry point:

| Entry point | Fails to import without |
|---|---|
| `flux2_private_http` (the Qwen HTTP serve child's entry) | `reference_downscale`, `flux_reference_prompt` |
| `qwen21_qualification` (the Qwen HTTP driver) | `reference_downscale`, `flux_reference_prompt` |
| `correction_production` (the production consumer of the Qwen HTTP report) | all four |
| `cli` | all four |

- **Part 2, execution trace** (`test_qwen21_qualification.py::test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_two`). A `sys.monitoring` PY_START trace across all threads covered:
  - the Qwen base, service and serve-child composition;
  - the HTTP runner, with a test transport;
  - the report validator and `_load_route_capabilities`.

  No function in the four files ran. A positive control (`reference_downscale.planned_reference_size`) proves the trace records those files.
- **Result:** an edit to one of the four files could break the Qwen path's import loudly. It could not change what the exercised Qwen path computes.
  - Code inspection adds one shared schema: `SentReferenceRecord` is the field type of `CorrectionPipelineResult.sent_references`. The Qwen route always records an empty tuple, because its project-editor route composes with `reference_cap=None`.
  - Both reviews were partly right. The omission is an integrity gap, and it is closed. It was not a silent behaviour change for Qwen.

### Hash-scope additions per list

| List | Added |
|---|---|
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (32; 64 files now) | `__init__`, `contracts`, `edit_compiler`, `editor_artifacts`, `editor_concurrency_smoke`, `editor_model_packages`, `editor_smoke`, `external_openai_services`, `flux2_artifacts`, `flux2_service_concurrency_smoke`, `flux2_smoke`, `flux_prompt_tokens`, `flux_reference_prompt`, `gpu_lease`, `host_service_set`, `images_edit_served_evidence`, `model_artifacts`, `openai_transport_safety`, `outbound_tls`, `private_flux_evaluation`, `qwen21_capacity_one`, `qwen21_component_mapping`, `qwen_client`, `qwen_smoke`, `r1_cli_manifests`, `reference_downscale`, `references`, `resources`, `runtime_pins`, `sam3_contracts`, `secrets`, `service_boundary` |
| `flux2_private_http.IMPLEMENTATION_FILES` (23; 64 files now) | `__init__`, `contracts`, `edit_compiler`, `editor_artifacts`, `editor_model_packages`, `editor_smoke`, `gpu_lease`, `host_service_set`, `images_edit_served_evidence`, `model_artifacts`, `openai_transport_safety`, `outbound_tls`, `qwen21_artifacts`, `qwen21_capacity_one`, `qwen21_component_mapping`, `qwen21_editor`, `qwen21_qualification`, `r1_cli_manifests`, `references`, `runtime_pins`, `sam3_contracts`, `secrets`, `service_boundary` |
| served `MICRO_BATCH_IMPLEMENTATION_FILES` (45; 66 files now) | `__init__`, `__main__`, `candidate_coordinator`, `cli`, `composite_transport`, `config`, `contracts`, `correction_composition`, `correction_pipeline`, `correction_production`, `editor_artifacts`, `editor_client`, `editor_concurrency_smoke`, `editor_model_packages`, `editor_smoke`, `external_openai_services`, `flux2_artifacts`, `flux2_editor`, `flux2_private_http`, `flux2_service_concurrency_smoke`, `flux2_smoke`, `gpu_lease`, `host_service_set`, `model_artifacts`, `openai_images_correction_route`, `openai_transport_safety`, `outbound_tls`, `paths`, `qwen21_artifacts`, `qwen21_capacity_one`, `qwen21_component_mapping`, `qwen21_editor`, `qwen21_qualification`, `qwen_client`, `qwen_smoke`, `r1_cli_manifests`, `references`, `resource_envelope`, `resources`, `runtime_pins`, `safe_artifact_io`, `sam3_contracts`, `sam3_process_ownership`, `secrets`, `vlm_identity` |
| capacity-one (67 files) | the capacity-one driver plus the served list, so the same 45 |
| Qwen base and service, FLUX base and service, SDXL base and service | none. Each module their files import directly, apart from the exclusions, is hashed by every top scope that binds their report. `test_base_and_service_scope_imports_are_hashed_by_every_binding_scope` checks this |

`OTHER_SERVICE_EXCLUSIONS` (in the test) is a reviewed list of 68 modules.
- It covers the other services (planner, audit, VLM, SAM 3, Gemini, knowledge and embedding), their operator tools and the artifact acquisition CLI.
- The editor evidence paths import some of these modules only to compose or route those other services. The closure stops at them, and their own evidence binds them.
- The cost is a known tradeoff: an edit to an excluded module does not stale editor evidence. Hashing them would stale every editor report on each unrelated change.
- Each entry must exist and must lie outside every top scope.

### Other evidence loaders checked for the same gap

| Loader | What it checks | Verdict |
|---|---|---|
| Served Images Edit evidence (`external_openai_services`) | hash only, before this task | fixed (item 1) |
| FLUX and Qwen base, service and private HTTP; SDXL base and service; capacity-one base admission | implementation digests recomputed against the current bytes, plus configuration digests | no gap; their lists are now closed (item 2) |
| `correction_production._load_external_route_capabilities` (external `project_editor_v1` evidence) | configured SHA-256, then service ID, URL, model, backend, provider, model and runtime revisions | no project code to re-hash: the route is an external service. Documented limit |
| `knowledge_runtime.load_external_embedding_capability_evidence` | bounded read, SHA-256, protocol, route, URL, model, backend revision, dimensions and encoding | as above (external service); documented limit |
| `r1_cli_manifests.load_editor_live_smoke_manifest` | the manifest's configuration digest against the selected profile, and the source image | a CLI replay manifest, not a route-admission gate; it binds no implementation digest. Recorded for the PM, not changed |

### Mixed-aspect scan of the WP8 fixtures

- `.tmp/wp12b2d/scan_mixed_aspect.py` read all 75 YAML and JSON files under `configs/` and `tests/`; `data/` does not exist. No list holds two or more reference entries.
- In `configs/evaluation/sprint4-cases.yaml`, C01 and C13 each list one 1254 x 1254 reference with `send_to_editor: false`. C08 lists its source (1024 x 1536) as an illustration with `send_to_editor: false`.
- `.tmp/wp12b2d/fixture_sizes.py` decoded both reference fixtures in `outputs/sprint4/fixtures/`: both are 1254 x 1254, so even a combined set would share one size.
- The N026 multilingual cases (`wp9-diagnostic-cases.yaml`, `wp9-canary-cases.local.yaml`) carry no reference list.
- **Result:** no WP8 case is affected by the fail-closed rule.

### Stale evidence: what, why and what was done

`.tmp/wp12b2c/check_composition.py` on dev, r1-private, native-mask and C06, run after the code changes and before any live run (`.tmp/wp12b2d/composition-before-live.log`), confirmed the list. The composition passed for SDXL on all three profiles that have it, and failed for every item marked stale below.

| Evidence | Why it was stale | Action |
|---|---|---|
| Qwen base 1536x1024 `0171f57b…` (dev, 4 locals) | `qwen21_qualification.py` is in the Qwen base scope, and its `HTTP_IMPLEMENTATION_FILES` changed ("Qwen base report is stale") | re-run and bound |
| Qwen base 2048x2048 `105c4c82…` (dev) | the same file, in the same scope ("Qwen capacity-one base evidence is invalid") | re-run and bound |
| Qwen service 1536x1024 `187aac8e…` (dev, 4 locals) | `qwen21_qualification.py` is in the Qwen service scope; it also binds the base report | re-run against the new base and bound |
| FLUX private HTTP: dev `8e80038d…` (dev, 4 locals), native-mask `d9590e31…`, C06 `65b428c1…`, r1-private `7581adca…` (r1-private, 262,144 copy) | the FLUX HTTP scope gained 23 modules, and `flux2_private_http.py`, `config.py`, `openai_images_editor.py`, `external_openai_services.py`, `flux_prompt_tokens.py`, `reference_downscale.py` and `private_flux_evaluation.py` changed ("FLUX HTTP qualification is unavailable") | output directories moved to `runs/r2-wp12b2d/`; re-run and bound |
| Qwen private HTTP dev `aa88750d…` (dev, 4 locals) | the Qwen HTTP scope gained 32 modules; `qwen21_qualification.py` changed; it binds the Qwen base and service reports | output directory moved; re-run and bound |
| Served SDXL `2bad7248…`, FLUX `7c67a7d0…`, Qwen 1536 `0f57220b…` (dev); r1-private FLUX reference `e33d1cf0…` | the served report schema moved to v4 and its scope gained 45 modules; `images_edit_qualification.py`, `images_edit_served_evidence.py` (new), `openai_images_editor.py`, `config.py`, `private_flux_evaluation.py` and others changed. Composition now refuses them ("its report kind or schema is not the current one") | re-run and bound; the r1-private run exercises both 422 refusals live |
| Qwen 2048 capacity one `a99fb37f…` (dev) | its scope (the served list plus the driver) changed, `images_edit_capacity_one_qualification.py` changed, and its base report is re-run ("its implementation file list is not the current hash scope") | re-run against the new 2048 base and bound |
| Stay valid (their scopes and configuration digests are unchanged; composition passes) | SDXL base `36020fa6…` and service `4c5ac5be…`; FLUX dev base `e32d8264…` and service `6ac2ba30…`; r1-private FLUX base and service (WP12-B2 and B2b); the VLM, SAM 3 and knowledge evidence | none |
| Stale and not re-run | the VLM manifest `af347642…` (WP13 owns it); `configs/qwen-image-2-1.example.yaml` (WP4 reports, stale before this task); the ignored `wp9-*` and `wp10-*` locals (stale before this task); the `linux-h200.yaml` SDXL placeholder; the three WP12-B2b diagnostic copies and the WP12-B2c 262,144 comparison evidence (never bound) | recorded only |

### Configuration audit

| Value or behaviour | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained literal |
|---|---|---|---|---|---|
| Served-report re-check at composition | none (derived from the bound evidence) | `validate_served_report`: report SHA-256, kind, file list, file and combined digests, route, binding, listener, service ID, budget, served identity | every managed Images Edit route: dev (4), r1-private (1) | `test_a_current_report_is_accepted_and_evidence_fields_are_ignored`, `test_a_capacity_one_report_is_accepted_with_its_own_scope`, `test_a_stale_report_names_the_changed_files`, 15 cases of `test_a_report_that_does_not_describe_the_current_route_is_refused`, 5 of `test_a_malformed_report_is_refused`, `test_a_report_other_than_the_bound_one_or_none_is_refused`, `test_a_shared_binding_is_qualified_through_a_route_without_its_own`, `test_composition_accepts_a_current_report_and_refuses_a_stale_one`. Mutants killed: `served_files_unchecked`, `served_binding_unchecked`, `served_check_not_composed`. Live: every rebound route composes (Final gates) | safety-bound check |
| Served report name and parser bound | none | bounded read | none | missing and oversized cases above | `REPORT_NAME = "images-edit-qualification.json"` protocol-bound (the served driver writes it); `MAX_REPORT_BYTES` (4 MiB) protocol-bound parser limit |
| Served report kinds | none | exact schema, test and listener mode | none | the v3 and wrong-mode cases above | `images_edit_served_qualification_v4`, `managed_images_edit_endpoint`, `images_edit_capacity_one_qualification_v1`, `managed_images_edit_capacity_one_endpoint`, `_REPORT_EVIDENCE_TYPE = "http_gpu_live"`: protocol-bound |
| Fields ignored in the binding comparison | none | the binding's own `capability_evidence_path` and `capability_evidence_sha256` | none | `test_a_current_report_is_accepted_and_evidence_fields_are_ignored` | `_EVIDENCE_BINDING_FIELDS` protocol-bound: those two fields are written after the report |
| Served identity fields | none | equal to the evidence | none | the `capability_id` and `served=None` cases | `_SERVED_IDENTITY_FIELDS` protocol-bound |
| Hash-scope lists (Qwen HTTP, FLUX HTTP, served, capacity one) | none | the import closure test | none | `test_top_scope_is_closed_over_project_imports` (4), `test_evidence_hash_scope_names_every_required_module` (5), `test_served_scopes_bind_the_package_entry_point_their_listener_runs`, `test_base_and_service_scope_imports_are_hashed_by_every_binding_scope` (6), `test_qwen_http_digest_changes_with_every_scoped_file`, both severity tests. Mutant killed: `qwen_http_scope_shrunk` | protocol-bound |
| Reviewed scope exclusions | none | each entry exists and lies outside every top scope | none | `test_reviewed_exclusions_name_existing_modules_outside_every_top_scope` | `OTHER_SERVICE_EXCLUSIONS` test-only |
| One reference size | none (a refusal, not a setting) | `require_uniform_reference_sizes` on the planned sizes; the listener check | none | `test_references_that_share_one_sent_size_are_sent` (non-default caps 256 and 512; different originals that plan to one sent size are accepted), `test_references_of_different_sent_sizes_are_refused_before_any_decode` (3 cases), `test_the_pipeline_stops_a_mismatched_reference_set_at_preflight`, `test_listener_refuses_references_of_different_sizes_before_admission`, `test_both_endpoints_refuse_references_of_different_sizes_with_422`, `test_plan_sends_references_under_the_binding_cap`, the mixed-set case in `test_flux2_private_http.py` (`geometry changed`). Mutants killed: `uniform_sizes_unchecked`, `listener_geometry_unchecked`. Live: a 422 on the served r1-private run (evidence table) | `REFERENCE_GEOMETRY_MISMATCH = "reference_geometry_mismatch"` protocol-bound code for a safety-bound refusal |
| Served reference refusal probes | derived from `editor.local_services.<id>.max_pixels_per_reference` and `source_size_multiple` | only when the listener has a cap; both cases required in the evidence | r1-private (cap 1,048,576, multiple 16) | `test_plan_probes_a_capped_listener_s_two_reference_refusals`; `test_native_mask_route_sends_ordered_references_with_its_mask` uses the non-default cap 1,024 and multiple 8 (40 x 40 over the cap; 8 x 8 and 8 x 16 for the mismatch), and a missing case raises "missing a required case". Mutant killed: `served_geometry_probe_not_required`. Live: the r1-private served run | `GEOMETRY_PROBE_MULTIPLES = ((1, 1), (1, 2))` protocol-bound probe geometry; `_REFERENCE_REFUSAL_STATUS = 422` protocol-bound |
| FLUX private HTTP cap probe ID | none | fixed request ID | none | `test_reference_cap_probe_requires_the_listener_refusal` (WP12-B2c) | `REFERENCE_CAP_PROBE_ID = "flux-http-reference-cap-probe"` protocol-bound (Opus P3-5 row) |
| Torch-free tokenizer loader | none | the approved file set, sizes and SHA-256 before and after the build; `from_str` and template-compile failures are setup errors | none (the artifact files are unchanged) | `test_the_default_counter_renders_and_encodes_the_verified_bytes`, 9 cases of `test_the_default_counter_refuses_an_unusable_approved_file_set`, `test_the_pinned_chat_tokenizer_refuses_other_call_shapes`, `test_the_guard_never_imports_torch_or_transformers`, `test_the_real_tokenizer_count_matches_the_pinned_encoder_call` (text and ids, real 4B tokenizer). Mutants killed: `template_whitespace_changed`, `special_tokens_dropped` | `_TOKENIZER_JSON`, `_CHAT_TEMPLATE`, `_TOKENIZER_CONFIG`, `_SPECIAL_TOKEN_NAMES`: artifact-bound names of the approved files; the Jinja settings (`trim_blocks`, `lstrip_blocks`, `loopcontrols`, the `tojson` override, `raise_exception`) are artifact-bound, because they mirror the pinned transformers renderer |
| Tokenizer manifest prefix and approved manifests (Opus P3-5 rows) | none | exact manifest SHA-256; the directory must hold exactly the `tokenizer/` entries | 4B only | `test_only_the_4b_variant_has_an_approved_tokenizer`, `test_an_unapproved_variant_fails_closed`, `test_a_manifest_other_than_the_approved_one_fails_closed`, `test_a_changed_manifest_digest_fails_closed`, `test_the_directory_must_hold_exactly_the_approved_files` | `_TOKENIZER_PREFIX = "tokenizer/"` and `_APPROVED_TOKENIZER_MANIFESTS` artifact-bound |
| Guard reason codes (Opus P3-5 rows) | none | fixed codes | none | `test_external_flux_prompt_token_guard_refuses_before_transport` (`openai_images_prompt_too_long`, `openai_images_prompt_tokenizer_setup_required`) | `PROMPT_TOO_LONG_CODE`, `PROMPT_TOKENIZER_SETUP_CODE` protocol-bound |
| 9B setup message | none | `FluxPromptTokenizerUnapprovedError` | `external-vllm-omni-flux2-klein-9b.example.yaml` (fails closed) | `test_an_external_flux_binding_without_its_tokenizer_is_a_setup_error` composes the 9B example and matches "cannot be set up: no approved tokenizer manifest exists for model variant flux2-klein-9b" | none |
| `prompt_tokenizer_path` rule by model identity | `editor.openai_images(_routes).*.prompt_tokenizer_path` | required on a FLUX.2 Klein binding unless `managed_flux_listener_serves`, invalid there; refused on every other variant | the 4B path on the 4B vLLM-Omni example; the 9B path on the 9B example; `null` on every managed binding (unchanged values) | override: the relabelled binding loads with its tokenizer (`test_a_relabelled_external_flux_binding_still_needs_its_tokenizer`). Failure: that test's 2 relabel cases, `test_a_flux_binding_to_a_managed_listener_of_another_backend_needs_its_tokenizer`, `test_prompt_tokenizer_path_is_a_required_key_valid_only_on_flux`, `test_prompt_tokenizer_path_is_refused_where_it_does_not_fit`, `test_the_runtime_guard_repeats_the_configuration_rule`. Mutants killed: `guard_ignores_listener_backend`, `settings_guard_rule_removed` | configurable |
| Managed FLUX listener backend | none | equality with the listener's `backend` | dev and every profile with a managed FLUX listener | `test_the_managed_flux_listener_backend_is_the_native_mask_backend`, `test_managed_flux_listener_serves_follows_the_listener_backend` | `MANAGED_FLUX_LISTENER_BACKEND = "flux2_klein_native_mask"` protocol-bound |
| `served_by_managed_flux_listener` | none; composition derives it and no profile sets it | the adapter refuses it except on a self-hosted FLUX.2 Klein `editor-serve` route | none | `test_external_flux_prompt_token_guard_refuses_before_transport` (the relabelled config still needs a counter; a wrong exemption raises). Mutant killed: `adapter_exemption_unchecked`. `test_managed_route_refuses_evidence_recorded_with_other_listener_budgets` and `test_composition_accepts_a_current_report_and_refuses_a_stale_one` assert that composition derives it | safety-bound default `False` |
| Listener per-reference cap field bound (Opus P3-5) | `editor.local_services.<id>.max_pixels_per_reference` | `Field(le=EDITOR_SOURCE_MAX_PIXELS_LIMIT)`, then the FLUX range check | r1-private 1,048,576 | `test_the_listener_reference_cap_field_is_bound_by_the_named_source_limit` (the `Le` metadata; the limit + 1 fails the field; the limit itself fails the FLUX range) | `EDITOR_SOURCE_MAX_PIXELS_LIMIT` protocol-bound parser limit |
| Runtime pins `tokenizers`, `Jinja2`, `MarkupSafe` | `requirements.txt` (and `requirements-editor.txt` for `tokenizers`) | one version per package across the requirement files | none | `test_a_package_pinned_in_two_requirement_files_has_one_version`, `test_the_correction_tokenizer_dependencies_are_runtime_pins` | artifact-bound (the tested `.venv` versions) |
| HTTP qualification output directories | `editor.services.<id>.http_qualification.output_directory` | project-local path; the harness refuses an existing directory; covered by the HTTP configuration digests | `./runs/r2-wp12b2d/{flux,qwen}-http-dev` (dev and the 4 locals), `flux-http-eval` (native-mask), `flux-http-c06` (C06), `flux-http-reference` (r1-private and its 262,144 copy) | live: each harness created its new directory, and the rebound reports recompute | none |
| Rebound evidence paths and digests | `capability_evidence_path/_sha256`, `concurrency_evidence_path/_sha256`, `http_evidence_path/_sha256` | digest and report re-check at composition | dev, r1-private, native-mask, C06, the 4 locals, the 262,144 copy; every path spelled `./runs/r2-wp12b2d/...` (decision 6) | `test_bound_served_evidence_refuses_a_mismatched_digest`, `test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence`, the served-report tests above; `verify_bindings.py` (Final gates). Failure evidence for path spelling: the normalized copies refused the three Qwen reports recorded with `././` (decision 6) | none |

No setting was left unconfigured, and no configured field is ignored.

### Evidence and digests

All reports are under the ignored `runs/r2-wp12b2d/`. Every step started and ended at 0 MiB with no compute process. Every candidate image and base output is byte-identical to its previous run with the same inputs and seed (`.tmp/wp12b2d/compare_outputs.py` for the HTTP and service reports, the summaries for the rest), so none of the code changes altered a computation. The Qwen HTTP provenance files differ only in `capability_id`, which hashes the bound base and service report digests (`qwen21_qualification.py`, around line 1376), and those reports were re-run.

| Evidence | Report | SHA-256 | Bound in (replaces) | Key figures |
|---|---|---|---|---|
| Qwen base 1536x1024 | `qwen-base-1536x1024/qwen21-qualification.json` | `8455e723d034dd4b5dd1ee4d8811c9e1d45303d6849cb82582fbad2381eda2ba` | dev, 4 locals (`0171f57b…`) | worker startup 12.3 s, inference 239.3 s (12.0 s per step), MAE 31.9; board peak 3,876 MiB; child RSS 4,479,717,376 B; over-long prompt refused before any child; output `2d1790a9…`, identical to WP12-B2 |
| Qwen base 2048x2048 | `qwen-base-2048/qwen21-qualification.json` | `4afff4507c8138bf93fe48c6ced22655e974e7a6e02cf074c90f13ef988939bb` | dev `qwen-image-2048` (`105c4c82…`) | startup 12.3 s, inference 583.1 s (29.2 s per step), MAE 47.4; 5,744 MiB; RSS 4,563,951,616 B; output `27ad4f9c…`, identical to WP12-B2b |
| Qwen service 1536x1024 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | `b4b35b83a86030412857af50b6e31d29e858d22e9c46d4594aea316cfabfb328` | dev, 4 locals (`187aac8e…`) | two callers in one batch, 439.0 s (22.0 s per step); 5,674 MiB; RSS 4,576,100,352 B |
| FLUX private HTTP, r1-private | `flux-http-reference/flux2-http-qualification.json` | `00d3f8ade1775aafb614adee324773356e644106ac7d6acb790c044dc05317d4` | r1-private, 262,144 copy (`7581adca…`) | schema 0.4; references 1536x1024 sent at 1248x832; reference request 104.4 s; two-caller batch 93.4 s; peak 6,114 MiB (30 MiB under the budget); RSS 3,181,395,968 B; 1040x1040 probe 422 `reference_too_large`, admission unchanged; budget `enforced` (6,144 MiB, 16 GiB) |
| FLUX private HTTP, dev | `flux-http-dev/flux2-http-qualification.json` | `a6e5a6c29dd9d64cedb409f5d515cc0f7adc70aa4ae266db159bc63ccfd04fd6` | dev, 4 locals (`8e80038d…`) | batch 88.9 s; wrong capability rejected; 6,110 MiB; RSS 3,128,487,936 B |
| FLUX private HTTP, native-mask | `flux-http-eval/flux2-http-qualification.json` | `22e2de9faa5f1775a32510134e569ed6e37659590494bf6fa68b0682d29c6d01` | native-mask (`d9590e31…`) | batch 90.1 s; 6,110 MiB; RSS 3,116,281,856 B |
| FLUX private HTTP, C06 | `flux-http-c06/flux2-http-qualification.json` | `4e89b14292a846aecbc1b59a33ca9e39248b4cd9282ef152f7a2a2bcf536ec74` | C06 (`65b428c1…`) | batch 90.0 s; 6,110 MiB; RSS 3,143,684,096 B |
| Qwen private HTTP, dev (step 14) | `qwen-http-dev/qwen21-http-qualification.json` | `34be8f09a49ca8029e13594c40a64b8c0a799e0c1651668a9407817e5579c318` | dev, 4 locals (`aa88750d…`) | batch 430.7 s; wrong capability rejected; 5,866 MiB; RSS 4,717,654,016 B |
| SDXL served, dev | `sdxl-images-edit/images-edit-capability.json` (report `b5daf73d0fad254d818dfd3043125d82c764af76a7c54e7ddfba823b556cd1ca`) | `29a6b7cba5ffc79a406eb680e5649f4f489beafbecee0c4470f7c9a6f200d306` | dev (`2bad7248…`) | schema v4; 5 refusals; full 37.0 s (10.1 s + 25.4 s), partial 33.2 s, partial at strength 0.75 29.7 s; 5 of 5 rounds batched in 50.9-51.1 s (inference 42.0-42.2 s); gaps 15, 32, 15, 16, 0 ms; 6,414 MiB single, 7,254 MiB rounds; RSS 9,585,819,648 B |
| FLUX served, dev | `flux-images-edit-dev/images-edit-capability.json` (report `b3a8ba7d6dcee05da601550ecf0dd554154aafbb7a4f2bb539309a857b675dbc`) | `20d9a11b86af7d6ba759b973b7fd4e1f1324c8a11b5e206b9c81ae223ffacf84` | dev (`7c67a7d0…`) | 5 refusals; full 57.8 s (14.1 s + 42.6 s, 10.7 s per step), partial 55.1 s, partial at 0.6 53.3 s; 3 of 3 rounds batched in 101.6, 93.2 and 94.0 s (inference 78.1-78.4 s, 19.5-19.6 s per step; round 0 worker startup 22.1 s); gaps 16, 15, 16 ms; 3,564 MiB single, 6,110 MiB rounds; RSS 3,368,095,744 B |
| Qwen served, dev 1536x1024 (step 15) | `qwen-images-edit-dev/images-edit-capability.json` (report `bed6c04ebd09bdf6d0cceaa3f1035dccb91f93a3f93d6d8950f625449e4c01f1`) | `147a4983c6d57c37abce3bc871e15b73df8cc67f65749cf314d05f14b57e0530` | dev (`0f57220b…`) | 4 refusals; instruction edit 258.3 s (startup 14.3 s, inference 242.3 s, 12.1 s per step), MAE 33.8, candidate `42830a05…`; 2 of 2 rounds batched in 416.7 and 411.0 s (inference 403.4 and 399.2 s, 20.2 and 20.0 s per step); gaps 15, 0 ms; 4,000 MiB single, 5,684 MiB rounds; RSS 4,760,891,392 B |
| FLUX served, r1-private | `flux-images-edit-reference/images-edit-capability.json` (report `37caebe8da60d304fe9ebdd6263b434e91eedee2d5cff532fe124253cd4e05da`) | `5e9f0153a312169f2b382b8325d89cd6d28d34182d617e59bb2616530b71172c` | r1-private (`e33d1cf0…`) | 5 refusals, plus the two live refusals from `/v1/images/edits` without a candidate: 422 `reference_too_large` (one 1040x1040 reference; cap 1,048,576) and 422 `reference_geometry_mismatch` (16x16 and 16x32); full 111.6 s (worker startup 65.9 s, a cold start; inference 44.5 s), partial 56.3 s, partial at 0.6 47.8 s; reference edit 104.1 s (12.9 s + 90.1 s, 22.5 s per step) at 5,988 MiB, references sent at 1248x832; 3 of 3 rounds in 88.8-89.4 s (inference 74.9-75.3 s); gaps 31, 0, 16 ms; 6,110 MiB rounds; RSS 3,385,233,408 B |
| Qwen served, 2048x2048 capacity one (step 16) | `qwen-2048-images-edit/images-edit-capability.json` (report `9fa0c3a3f90aff6f8cbde1a7c83ba7c79ba7458199b4cfab026bd8af36e09ce3`) | `183297b472c8e1c8f71611d4c119ce4542b5b1dba31725dc2da4258001d1cfdc` | dev (`a99fb37f…`) | 4 refusals; held instruction edit 582.7 s (startup 11.7 s, inference 570.1 s, 28.5 s per step), MAE 47.0, candidate `ada9fdc6…`, identical to WP12-B2b and B2c; a second request sent 0.34 s into the held edit got 429 `overloaded` with no candidate; scheduler admitted 1, completed 1; 5,838 MiB; RSS 4,729,536,512 B |

Superseded and unbound (moved to `runs/r2-wp12b2d/superseded-doubled-path/`): the step 08 Qwen HTTP report `98a6a323…` (428.3 s, 5,674 MiB), the step 11 served Qwen evidence `5350bc43…` (report `0e029f6a…`) and the step 13 capacity-one evidence `07522b33…` (report `d3a734af…`). They passed, but they recorded the doubled `././runs/` evidence paths; see decision 6 below.

Inputs: the SDXL and FLUX source `runs/e2e-white-mug-20260923/source.png` (`61188190…`); the FLUX references `runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png` (`65dd1a61…`, `0079b741…`, `3b93a8bf…`); the Qwen sources `runs/r2-wp12b2/inputs/qwen-source-1536x1024.png` (`681b5748…`) and `qwen-source-2048x2048.png` (`37f89937…`). The prompt is "Paint the mug cobalt blue." everywhere (the Qwen service run's second caller: "Paint the mug bright red.").

### Decision 53 check

Every generation call finished within 15 minutes. The longest were at 2048x2048: the Qwen base call took 596.6 s including a fresh child, and the held capacity-one edit took 582.7 s (570.1 s of inference).

| Route | Single request, s per step | Concurrent, s per step | Ratio (limit 3) |
|---|---|---|---|
| SDXL served, dev | 1.27 (full edit) | 2.10-2.11 (rounds) | 1.66 |
| FLUX served, dev | 10.65 | 19.5-19.6 (rounds) | 1.84 |
| FLUX served, r1-private | 11.11 (full edit, cold start) | 18.7-18.8 (rounds) | 1.69 |
| FLUX private HTTP (4 profiles) | 10.65 (served dev) | 22.2-23.3 (whole batch time over 4 steps, worker startup included) | at most 2.19 |
| Qwen service and private HTTP, 1536x1024 | 12.0 (base) | 22.0 (service), 21.5 (HTTP, whole batch time) | at most 1.83 |
| Qwen served, 1536x1024 | 12.1 | 20.0-20.2 (rounds) | 1.66 |
| Qwen 2048 capacity one | 29.2 (base) | none: one request at a time; the held edit took 28.5 s per step | not applicable |

Per-step figures from the served reports include text encoding, VAE decoding and PNG encoding.

### Windows and measured gaps

Admission gaps come from `service-info` `recent_batches`, timed by Windows `time.monotonic` (15.625 ms tick). No window changed.

| Listener | Window | Served gaps (ms) | Rounds batched |
|---|---|---|---|
| FLUX reference route (r1-private) | 100 ms | 31, 0, 16 | 3 of 3 |
| SDXL, dev | 100 ms | 15, 32, 15, 16, 0 | 5 of 5 |
| FLUX.2 Klein, dev | 100 ms | 16, 15, 16 | 3 of 3 |
| Qwen-Image-2.1, dev (1536x1024) | 500 ms | 15, 0 | 2 of 2 |
| Qwen 2048 capacity one | 0 ms (required) | none | not applicable |

### Decisions taken (implementer, pending PM review)

1. **The served-report check lives in its own module** (`images_edit_served_evidence.py`), so composition never imports a served driver. It ignores the binding's own `capability_evidence_path` and `capability_evidence_sha256`, because those are written after the report.
2. **External runtimes stay hash-bound only.** vLLM-Omni and SGLang evidence has no project report and no project code to re-hash.
3. **`OTHER_SERVICE_EXCLUSIONS` (68 modules)** are not hashed by the editor scopes. An edit to one of them does not stale editor evidence; their own evidence binds them. Hashing them would stale every editor report on each unrelated change.
4. **`r1_cli_manifests.load_editor_live_smoke_manifest`** binds a configuration digest but no implementation digest. It is a CLI replay manifest, not a route-admission gate, so it was recorded and not changed.
5. **Served geometry probe sizes.** The mismatch probe sends two references of one and two size multiples (16x16 and 16x32 on r1-private). The listener checks geometry before admission, so the probe never reaches compute. The too-large probe reuses the HTTP harness's one-multiple-over-the-cap square (1040x1040).
6. **Doubled evidence paths, normalized and re-run (implementer error).** `.tmp/wp12b2/rebind.py` matched the old path as a substring and was called without the profile's leading `./`, so steps 01-13 wrote `././runs/r2-wp12b2d/...` into the profiles. Composition passed, because the path resolves to the same file. A normalization test on ignored copies showed that the Qwen private HTTP report and the served Qwen 1536 and 2048 reports record the listener's evidence path strings, so normalizing refused exactly those three. The paths were normalized to `./runs/...` in all nine profiles, the three superseded directories were moved aside, and the three runs were repeated (steps 14-16). Leaving `././` would have been correct at runtime, but a later cosmetic cleanup would then break composition. `rebind.py` now replaces the whole value and asserts that no `././` remains; the lesson is in `tasks/LESSONS_LEARNED.md`.
7. **Dependency pins at the installed versions.** `tokenizers==0.23.2`, `Jinja2==3.1.6` and `MarkupSafe==3.0.3` were already in `.venv`; nothing was installed. `requirements.lock` (the historical Sprint 2 snapshot) is unchanged.
8. **The served r1-private first edit's cold worker start** (65.9 s, against 12.9-13.2 s for every later start) was recorded, not investigated. Its inference time (44.5 s) matches the other single edits.
9. **HTTP output directories moved to `runs/r2-wp12b2d/`** in dev, native-mask, C06, r1-private, its 262,144 copy and the four locals (the harnesses refuse an existing directory).
10. **The r1-private window stays at 100 ms** (gaps 0-31 ms), so its service report `5e566fbf…` was not re-run.

### Commands

Every command used `.venv\Scripts\python.exe` with `TEMP` and `TMP` set to `.tmp\wp12b2d\os-temp`. Each live step ran through `.tmp\wp12b2d\run_step.ps1`. It records `nvidia-smi` and the compute processes before and after, and waits up to 20 x 30 s for a free GPU (exit 97 means `BLOCKED`); it never waited. The full command lines are in `runs/r2-wp12b2d/logs/`.

| Step | Command (arguments after `python -m`) | Exit, wall |
|---|---|---|
| 01 | `image_correction qwen21-live-qualification --config configs/dev.yaml --route-id qwen-image --source-image runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --seed 7 --output-dir runs/r2-wp12b2d/qwen-base-1536x1024 --confirm-live` | 0, 296.5 s |
| 02 | the same for `--route-id qwen-image-2048 --source-image runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --output-dir runs/r2-wp12b2d/qwen-base-2048` | 0, 638.5 s |
| 03 | `image_correction qwen21-service-qualification --config configs/dev.yaml --route-id qwen-image --base-report runs/r2-wp12b2d/qwen-base-1536x1024/qwen21-qualification.json --prompt-a "Paint the mug cobalt blue." --prompt-b "Paint the mug bright red." --seed-a 7 --seed-b 8 --output-dir runs/r2-wp12b2d/qwen-service-1536x1024 --confirm-live` | 0, 469.8 s |
| 04-07 | `image_correction flux2-http-qualification --config {configs/r1-private-flux-evaluation.example.yaml, configs/dev.yaml, configs/flux2-klein-native-mask.example.yaml, configs/r1-c06-three-route-evaluation.example.yaml} --route-id flux2-klein --seed-a 11 --seed-b 12 --confirm-live` | 0, 240.1 / 128.8 / 128.5 / 129.5 s |
| 08 (superseded by 14) | `image_correction qwen21-http-qualification --config configs/dev.yaml --route-id qwen-image --seed-a 7 --seed-b 8 --confirm-live` | 0, 499.4 s |
| 09 | `image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id sdxl-images-edit --source runs/e2e-white-mug-20260923/source.png --output-dir runs/r2-wp12b2d/sdxl-images-edit --strength 0.75 --concurrent-rounds 5` | 0, 392.3 s |
| 10 | the same for `flux2-klein-images-edit`, `--output-dir runs/r2-wp12b2d/flux-images-edit-dev --strength 0.6 --concurrent-rounds 3` | 0, 491.8 s |
| 11 (superseded by 15) | the same for `qwen-image-images-edit`, `--source runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --output-dir runs/r2-wp12b2d/qwen-images-edit-dev --concurrent-rounds 2` | 0, 1,131.4 s |
| 12 | the same with `--config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein-images-edit`, three `--reference runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png` (each with `--reference-sha256`), `--output-dir runs/r2-wp12b2d/flux-images-edit-reference --strength 0.6 --concurrent-rounds 3` | 0, 636.9 s |
| 13 (superseded by 16) | `image_correction.images_edit_capacity_one_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-2048-images-edit --source runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --output-dir runs/r2-wp12b2d/qwen-2048-images-edit` | 0, 662.2 s |
| 14 | step 08 again, after the path normalization | 0, 501.2 s |
| 15 | step 11 again | 0, 1,153.9 s |
| 16 | step 13 again | 0, 646.3 s |

Every step passed `--prompt "Paint the mug cobalt blue."`; every served step passed `--seed 20260926 --poll-milliseconds 200` and the source SHA-256. After each step the matching profiles were rebound with `.tmp/wp12b2/rebind.py` (the new digest is recomputed from the file on disk, and the expected pair count is asserted). The normalization used `.tmp/wp12b2d/normalize_paths.py` (a `copy` dry run on ignored copies, then `apply`).

Gate commands: `.tmp\wp12b2d\run_suite.ps1` (`pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=86.77`); `ruff check src tests scripts`; `ruff format --check src tests scripts`; `flake8 src tests`; `mypy`; `git diff --check`; `.tmp/wp12b2c/check_lf.py` over `.tmp/wp12b2c/lf_targets.py`; `.tmp/wp12b2c/load_profiles.py`; `.tmp/wp12b2/verify_bindings.py`; `.tmp/wp12b2c/check_composition.py`; `.tmp/wp12b2/source_snapshot.py check .tmp/wp12b2d/source-before-live.json`; `.tmp\wp12b2d\run_mutants.ps1`; `nvidia-smi`.

### Final gates (after every live run; GPU idle)

| Gate | Result |
|---|---|
| Full CPU suite with coverage (`.tmp/wp12b2d/suite-3.log`) | 4,574 passed, 28 skipped (platform and symlink-privilege skips), 1 warning, 502.8 s; coverage 87.48 % (required 86.77 %). The pre-live run (`suite-2.log`) had exactly two failures, `test_correction_reaches_managed_editors_only_through_images_edit[configs/dev.yaml]` and `test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence`. Both compose the live-bound evidence, and the new check refused the then-stale served reports ("its report kind or schema is not the current one"); both pass after the rebinds. No decision-62 flake occurred. |
| `ruff check src tests scripts` | clean |
| `ruff format --check src tests scripts` | 343 files already formatted |
| `flake8 src tests` | clean |
| `mypy` (bare) | no issues in 145 source files |
| `git diff --check` | clean |
| LF (`check_lf.py` over every changed and untracked text file, plus the four locals and the 262,144 copy) | 43 of 43 clean; re-run after the final documentation edits |
| Profiles (`load_profiles.py`: tracked, service and ignored local profiles) | 58 of 58 load |
| Bound digests (`verify_bindings.py` over dev, r1-private, native-mask, C06, both vLLM-Omni examples, the four locals and the 262,144 copy; `.tmp/wp12b2d/verify-bindings.log`) | 82 OK, 0 failures; 3 intentional placeholders (both vLLM-Omni examples and the 262,144 copy's served route); no path contains `././` and none points into `superseded-doubled-path/` |
| Composition (`check_composition.py` over dev, r1-private, native-mask, C06 and the four locals; `.tmp/wp12b2d/composition-after-live.log`) | 26 of 26 listener and route checks OK. Every managed Images Edit route passes the new served-report re-check (`openai_images_edit_probe_v4`). Before the live round the same check refused every stale item (`.tmp/wp12b2d/composition-before-live.log`) |
| Hash-scope snapshot (`source_snapshot.py check .tmp/wp12b2d/source-before-live.json`) | `changed []`: no runtime source file changed between the snapshot before the first bound report and the end |
| Mutants (`run_mutants.ps1`, a fresh isolated copy under `.tmp/wp12b2d/mutant-copy` per mutant, `-o pythonpath=<copy>/src`, an import-origin test in every run; `.tmp/wp12b2d/mutants.log`) | baseline passed; 12 of 12 mutants killed: `served_files_unchecked`, `served_binding_unchecked`, `served_check_not_composed`, `uniform_sizes_unchecked`, `listener_geometry_unchecked`, `served_geometry_probe_not_required`, `guard_ignores_listener_backend`, `settings_guard_rule_removed`, `adapter_exemption_unchecked`, `template_whitespace_changed`, `special_tokens_dropped`, `qwen_http_scope_shrunk` |
| GPU | 0 MiB, no compute process, no Python process left |

### Not run

- Linux and the H200 (every route).
- The external routes (vLLM-Omni FLUX.2 Klein 4B and 9B, SGLang Qwen-Image-2.1): `not_run` live (decision 63).
- The VLM manifest re-qualification (WP13 owns it) and `configs/qwen-image-2-1.example.yaml` (WP4 reports, stale before this task).
- A quality review of any candidate. The candidates are byte-identical to the previous runs, so no new visual finding is possible.
- A live mixed-aspect reference edit: the listener refuses the set before admission, so there is no edit to run. The refusal itself ran live (step 12).

## Handoff

### Current status

- **WP12-B2d:** `DONE` by the implementer, pending independent review (decision 65: an Opus QA and a Codex review for a hard Claude-implemented task). Nothing is committed.
- **Findings closed:** the Codex review's two highs (served-report re-check; Qwen HTTP scope) and its medium (mixed-aspect references now fail closed), and Opus QA P2-1, P3-2, P3-3 and P3-5.
- **Live:** every report the changes staled was re-run once and bound. Three Qwen reports were re-run a second time after the implementer's doubled-path error was normalized (decision 6). All 16 steps passed, every candidate is byte-identical to its previous run, and the GPU is at 0 MiB.

### What was already done

- **Code:** items 1-9 under "Code changes", with tests. 12 of 12 mutants were killed on isolated copies.
- **Severity:** settled by two runnable tests (import block and execution trace). The omission could break the Qwen imports loudly but could not change the Qwen computation.
- **Scans:** the other evidence loaders (one gap, fixed) and the WP8 fixtures (no case sends two references).
- **Live:** the stale list above, re-run and rebound. The r1-private served run exercised both 422 refusals live.
- **Documentation:** `docs/editors.md`, `configs/README.md`, `docs/dependencies-and-environments.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` (two lessons), STATUS and this record.

### What the next agent must do

- **QA (Opus and Codex):** review independently, following decision 65. The main risks:
  - `images_edit_served_evidence.validate_served_report` and its call in `external_openai_services.py`: field coverage, and the evidence fields it ignores;
  - the import-closure test and `OTHER_SERVICE_EXCLUSIONS`;
  - `require_uniform_reference_sizes` on the client and the listener;
  - the torch-free renderer's parity with the pinned transformers template;
  - `managed_flux_listener_serves` and the adapter's exemption check;
  - the rebinds and the path normalization.

  Reproduce any finding by test before acting on it.
- **PM:** review decisions 1-10. Open follow-ups for the approval of a 9B tokenizer manifest, and, if wanted, an implementation digest for the R1 editor-smoke manifest loader.
- **WP8** may use every bound route, including the r1-private three-reference route (decision 69).
- **WP13** re-qualifies the VLM manifest `af347642…`.

### What must not be repeated

- **Re-runs to skip:** every report in "Evidence and digests" is current. Do not re-run one unless a file in its scope or a bound configuration value changes.
- **Paths:** do not normalize or respell a bound evidence path after a live round. The Qwen HTTP and served reports record those strings, so a respelling needs the three Qwen re-runs again.
- **Superseded directories:** do not bind anything under `runs/r2-wp12b2d/superseded-doubled-path/`, the 262,144 copy or the WP12-B2b diagnostics.
- **Settled questions:** do not re-derive the Qwen HTTP severity, and do not add a common-canvas transform.
- **Hashed files that stale evidence again:** the four top scopes now hold their whole import closure, 64-67 files each.
  - A change to any listed module stales the FLUX and Qwen private HTTP, served and capacity-one reports.
  - A change to `qwen21_qualification.py` also stales the Qwen base and service reports.
  - Run `tests/unit/test_evidence_hash_scopes.py` before any live run.

## Independent QA (agent review under user delegation)

- **Reviewer:** Claude Code, Claude Opus 5.5, dispatched as `general-purpose` with `model: opus`, adopting `.claude/agents/opus-qa-high.md`. Difficulty hard, effort high.
- **Skills:** the review skills could not preload (they need bash); their intent was applied by hand from `.claude/skills/*/SKILL.md`, with `git diff` from PowerShell.
- **Scope:** the uncommitted diff against HEAD `e9ff47f`, including the new files, and the ignored evidence under `runs/r2-wp12b2d/`.
- **Independence:** a separate Codex adversarial review runs in parallel under decision 65. This review did not coordinate with it.
- **Constraints kept:** no live GPU work, no cloud call, `.secrets/` never read, no commit.

### Verdict: PASS WITH FIXES

- No P0 or P1 finding.
- The served-report re-check, the fail-closed reference geometry, the torch-free guard and the model-identity rule behave as claimed. All of them were checked by probes against the real bound evidence and by mutants.
- Every bound digest and every recorded implementation digest recomputes against the current bytes.
- One P2 needs a PM decision: the exclusion table's rationale is false, and the table excludes correction-path modules that no evidence hashes.
- The P3 items are hardening and documentation. The QA fixes below touch tests and notes only.

### Findings

**P2-1: the scope exclusions are not "bound by their own evidence", and some sit on the qualified correction path** (`tests/unit/test_evidence_hash_scopes.py:58-137`; decision 3 and "Hash-scope additions per list" above; `implementation-notes.md`).

- **Evidence:**
  - `.tmp/qa-wp12b2d/exclusion_bound.py` searched every source file for a quoted `"<name>.py"`. 62 of the 68 excluded modules appear in no hash scope at all. Only `embedding_live_smoke`, `gemini_editor`, `knowledge_runtime`, `managed_embeddings`, `qwen_embedding_artifacts` and `qwen_embedding_backend` are hashed anywhere.
  - `.tmp/qa-wp12b2d/exclusion_importers.py` found these module-level imports from in-scope correction files:
    - `correction_pipeline` imports `result_gate`, `technical_verifier` and `verification_contracts`. It calls the default `apply_result_gate` and the technical verifier on every candidate (`correction_pipeline.py:65-72`, `862`, `1020`).
    - `openai_images_correction_route` imports `visual_composition`, `correction_runtime`, `reviewed_authorizations` and `sam3_client`.
    - `correction_composition` imports `support_assembly`.
    - `contracts` and `references` import `immutables`, a generic helper for frozen records, not another service's module.
- **Failure scenario:** a later edit to, for example, `result_gate.py` or `technical_verifier.py` changes how correction gates an Images Edit or private HTTP candidate. The FLUX and Qwen HTTP, served and capacity-one reports still validate, and no other evidence notices.
  - This contradicts the policy that already hashes `correction_pipeline.py` and `candidate_coordinator.py` in the HTTP scopes, and the brief's "every other imported module that can change behaviour".
  - It is not a regression: none of these modules was hashed before WP12-B2d, and none changed in this diff. Every current report therefore still describes the current code.
- **Suggested fix (PM or user decision):** either
  - move the correction-path and generic helper modules into the four top scopes, which stales the FLUX and Qwen HTTP, served and capacity-one reports and needs one more live round; or
  - keep the exclusion, record it as an explicit decision with a reason for each entry, and correct every place that says "their own evidence binds them".
- **Fixed here (documentation only):** the test comment and `implementation-notes.md` no longer claim that their own evidence binds them. Decision 3 in this record is left as the implementer wrote it; this section corrects it.

**P3-1: `validate_served_report` ignores more report fields than the audit lists** (`images_edit_served_evidence.py:192-228`; the "Fields ignored in the binding comparison" audit row).

- The check never compares these fields:
  - `runtime`: the pinned library versions;
  - `profile.config_file_sha256` and `profile.runtime_settings_sha256`;
  - `service_base_url`;
  - `served.images_edit`, `served.capacity` and `served.gpu_lease`.
- WeeLLM and diffusers provenance are enforced when the listener starts (`flux2_editor._verify_weellm_provenance`, `runtime_pins`). A torch upgrade, however, does not stale served evidence.
- **Suggested fix:** list these fields as deliberately ignored in the audit row, or compare `runtime` with the current `runtime_pins()` after moving that function out of the driver.

**P3-2: the report kind is not tied to the listener's concurrency mode** (`images_edit_served_evidence.py:260-265`).

- `_report_kind` trusts the report's own `listener_mode`. The listener dump equality pins `report["listener"]["concurrency_mode"]`, not `report["listener_mode"]`.
- Only a hand-built, re-signed report can exploit this, because the bytes are hash-bound through the evidence.
- **Hardening:** require `kind.listener_mode == listener.concurrency_mode`.

**P3-3: the Jinja renderer is not an exact mirror of pinned transformers** (`flux_prompt_tokens.py:270-275`; the "Torch-free tokenizer loader" audit row).

- transformers 5.17.0 `_compile_jinja_template` (`chat_template_utils.py:489-494`) also registers the `AssistantTracker` (`{% generation %}`) extension and the `strftime_now` global. The torch-free environment has neither.
- This is fail-closed: a template that uses either one does not compile or does not render, and the result is a setup error. The approved 4B template renders with identical text and IDs (the parity test ran and passed, not skipped).
- `_SPECIAL_TOKEN_NAMES` is labelled protocol-bound in code (`flux_prompt_tokens.py:69`) but artifact-bound in the audit.
- **Suggested fix:** document both omissions and align the classification.

**P3-4: the no-torch test bypasses the factory** (`tests/unit/test_flux_prompt_tokens.py:415-441`).

- The subprocess builds the counter with `_load_pinned_chat_tokenizer` directly. A lazy torch import added to `load_flux_prompt_token_counter` or to its verification path would pass the test.
- **Suggested fix:** call the factory in the subprocess over the tiny approved set.

**P3-5: the closure test does not follow subprocess entry points.**

- It follows imports only. `-m image_correction.<module>` strings, such as `editor_process` starting `editor_worker` and `qwen21_qualification` starting `flux2_private_http`, are not derived. `__main__.py` is asserted by hand.
- `.tmp/qa-wp12b2d/exclusion_importers.py` listed every such string. Each editor entry point is in all four scopes today, so there is no current gap.

**P3-6: no test pinned the derived exemption flag to `False` at composition.**

- The QA mutant `composition_flag_by_runtime_label` survived the original tests. It derives `served_by_managed_flux_listener` from `runtime_id == "editor-serve"`.
- There was no bypass: the route factory's counter cross-check still refuses such a route.
- **Fixed here:** a new test kills the mutant (see below).

**P3-7: one literal is unclassified.** The probe fill `(128, 128, 128)` in `images_edit_qualification.uniform_png` (`images_edit_qualification.py:830`) is test-owned probe content with no audit row.

**Observation for the PM (not a B2d defect):**

- Every reference in `configs/evaluation/sprint4-cases.yaml` has `send_to_editor: false`: C01 and C13 each have one 1254x1254 reference, and C08 lists its source as an illustration.
- `evaluation_cases.py:236-240` forbids reference bytes on the Sprint 4 SDXL route.
- So the implementer's claim holds: no WP8 case sends two references. But under the current fixtures, decision 69's reference-route run would send no reference at all. The PM should confirm what WP8 is meant to send on that route.

### Implementer decisions 1-10

- **Decision 3 (exclusions):** should be a PM or user decision, not an implementer decision; see P2-1. It trades live re-qualification cost against evidence integrity on the correction path.
- **Decisions 1 and 2:** acceptable as recorded. Decision 1 should also list the fields in P3-1 as ignored. Decision 2 is the external-runtime limit.
- **Decision 4:** a PM follow-up, as recorded.
- **Decisions 5 and 7-10:** technical and consistent with earlier user decisions: decision 56 for the 100 ms window rule, and the installed versions for the pins.
- **Decision 6:** the re-run was the conservative choice. The current state is clean:
  - no profile path contains `././` or points into `superseded-doubled-path/`;
  - only the two superseded served reports contain `././runs`.
- **Still pending user review:** the fail-closed geometry rule (PM decision under decision 58).

### Fixes made by this review (tests and notes only; no source, profile or evidence file changed)

1. `tests/unit/test_images_edit_served_evidence.py`: added `test_composition_derives_no_exemption_for_a_relabelled_unserved_flux_binding`. It kills the P3-6 mutant, which was re-run and reported `KILLED`.
2. `tests/unit/test_evidence_hash_scopes.py:58-65`: corrected the exclusion comment (P2-1). The table itself is unchanged.
3. `implementation-notes.md`, WP12-B2d "Hash scopes by import closure": added the correction (P2-1).

`.tmp/qa-wp12b2d/snapshot.py check` against the start-of-review snapshot lists only the two test files; the notes file is outside that snapshot.

### Gates and independent checks (main checkout unless noted; GPU idle, 0 MiB)

| Check | Result |
|---|---|
| Full suite, `pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=86.77` (`.tmp/qa-wp12b2d/suite.log`, before the QA test edits) | 4,574 passed, 28 skipped, 1 warning, 517 s; coverage 87.49 %. The real-tokenizer parity test ran; it was not skipped. |
| After the QA edits: `test_images_edit_served_evidence.py` and `test_evidence_hash_scopes.py` | 48 passed |
| `ruff check src tests scripts`, `ruff format --check src tests scripts`, `flake8 src tests`, bare `mypy` | clean, 343 files formatted, clean, no issues in 145 files (before and after the QA edits) |
| `git diff --check`; LF, final newline and trailing whitespace on every changed and untracked file (`.tmp/qa-wp12b2d/check_lf.py`) | clean; 38 of 38 files clean |
| Every runtime profile under `configs/` (`.tmp/qa-wp12b2d/load_profiles.py`) | 58 of 58 load. `sprint4-cases.yaml` and `hosts/gpu-host.example.yaml` are not runtime profiles and are covered by their own tests. |
| Bound digests over dev, r1-private, native-mask, C06, both vLLM-Omni examples, the four locals and the 262,144 copy (`.tmp/qa-wp12b2d/verify_evidence.py`, an independent implementation) | 82 OK and 3 intentional all-zero placeholders; no `././` path and no superseded path |
| Implementation digests of all 24 bound reports, recomputed from the current bytes | all match the current scopes: served ×4, capacity one ×1, FLUX HTTP ×4, Qwen HTTP ×1, Qwen base ×2, Qwen service ×1, FLUX base and service, SDXL base and service. Each served sibling report hashes to its evidence's `report_sha256`. |
| Composition (`.tmp/wp12b2c/check_composition.py`, production functions) | 26 of 26 listener and route checks OK; the 262,144 copy's route fails only on its documented placeholder |
| Served-report probes on the real dev and r1-private evidence (`.tmp/qa-wp12b2d/served_probes.py`, copies under `.tmp`) | 19 of 19 as expected. Refused: edited report bytes; a re-signed report naming another route; SDXL evidence on the FLUX route; r1-private evidence on dev; capacity-one evidence on the micro-batch route; a changed listener deadline; a changed binding `transport_retries`; one appended byte in each of `reference_downscale.py`, `__main__.py`, `cli.py` and `images_edit_served_evidence.py`, for both the micro-batch and capacity-one routes. Controls before and after were accepted. |
| QA mutants on isolated copies (`.tmp/qa-wp12b2d/mutants.py`, `-o pythonpath=<copy>/src`, import-origin test in every run) | baseline passed; 19 of 19 killed, including the P3-6 mutant after the new test. Killed: three closure mutants (a new module-level import, a function-level import and an `import_module` literal); nine served-check mutants (route, listener, service ID, budget, served identity, combined digest, file set, the passing flag and the shared-route rule); the pipeline uniform-size call and the served-plan geometry; the counter exemption by label and the missing-path check; the tokenizer's `add_special_tokens` and `enable_thinking` |
| Pinned-source trace | `Flux2KleinPipeline._get_qwen3_prompt_embeds` (diffusers 0.41.0.dev0, `pipeline_flux2_klein.py:227-239`) and the inpaint pipeline call `apply_chat_template(tokenize=False, add_generation_prompt=True, enable_thinking=False)`, then tokenize with default special tokens. transformers 5.17.0 passes `special_tokens_map` then the keywords (`tokenization_utils_base.py:3107`). The counter matches, apart from P3-3. |
| Pins | `tokenizers==0.23.2` (`requirements.txt` and `requirements-editor.txt`), `Jinja2==3.1.6` and `MarkupSafe==3.0.3`. They equal the installed `.venv` versions and both Windows locks. `docs/dependencies-and-environments.md` is consistent. |
| WP8 fixtures | confirmed: no case lists two references; both reference PNGs decode as 1254x1254 |
| Live refusal evidence | the r1-private served report records 422 `reference_too_large` (1040x1040, cap 1,048,576) and 422 `reference_geometry_mismatch` (16x16 and 16x32). The driver requires no candidate for both. |
| Processes | no Python process left; GPU 0 MiB |

### Configuration audit review

- Every changed operational value has a row, and the only configurable one (`prompt_tokenizer_path` by model identity) has override and failure tests.
- Every other row is correctly derived, protocol-bound or safety-bound.
- Gaps (all P3): the ignored served-report fields (P3-1), the Jinja-environment wording and the `_SPECIAL_TOKEN_NAMES` class (P3-3), and the probe fill literal (P3-7).
- No setting is ignored, and no hidden material default was found.

### Not verified

- Live runs: none was repeated. Timings, GPU peaks, RSS, decision 53 ratios and the "byte-identical candidate" claims were not re-derived. Only the two live refusal cases and all digests were checked.
- Any profile history before the current state: whether a superseded report was ever bound in between. The logs under `runs/r2-wp12b2d/logs/` were not reviewed.
- The Qwen HTTP severity tests beyond passing in the suite: the trace was not re-derived.
- Linux, the H200 and the external vLLM-Omni and SGLang routes (`not_run`).

### Current status

`REVIEWING`. The Opus QA verdict is PASS WITH FIXES. The Codex adversarial review under decision 65 is separate and still pending. Nothing is committed.

### What was already done

- Gates were re-run independently. All 82 digests and all 24 report implementation digests recompute, and 26 of 26 compositions pass.
- 19 probes against the real evidence and 19 isolated mutants were run. All of them behaved as expected after one added test.
- The WP8 fixture claim was confirmed.
- The QA fixes: one test, one corrected test comment and one corrected note.

### What the next agent must do

- **PM:**
  - decide P2-1 (include the correction-path modules in the top scopes and re-run, or accept and document the exclusion with reasons);
  - route P3-1 to P3-5 and P3-7 to a later task or accept them;
  - confirm what WP8 sends on the reference route (observation above);
  - reconcile with the Codex review, verifying each finding by test.
- **If P2-1 is fixed by hashing more modules:** the FLUX and Qwen HTTP, served and capacity-one reports go stale and need one more live round.

### What must not be repeated

- Do not re-run the digest recomputation, the composition checks, the served probes or the mutants of this review unless a file in scope changes. The scripts are under `.tmp/qa-wp12b2d/`.
- Do not "fix" P2-1 by editing the exclusion table without a PM decision: removing entries stales every top-scope report.
- Do not bind anything under `runs/r2-wp12b2d/superseded-doubled-path/`.
