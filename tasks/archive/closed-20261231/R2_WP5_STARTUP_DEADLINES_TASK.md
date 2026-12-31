> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP5 SAM 3 and editor worker startup deadlines

## Task brief

- **Task name:** R2-WP5-STARTUP-DEADLINES.
- **Responsible role:** Developer (delegated implementer), independent QA afterwards.
- **Task difficulty and assigned model:** Hard. Host Claude Code, Claude Opus 5.5 through the general-purpose agent with `model: opus` (planned definition `opus-implementer-high`; not loaded in this PM session, R2 decision 17).
- **Reasoning effort and reason:** planned `high`: worker IPC and Windows Job object / Linux process-group lifecycle changes can leak processes or hang. Constraint: per-agent effort cannot be set in this session.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (read `.claude/skills/<name>/SKILL.md` first).
- **Objective:** bound worker startup separately from inference for SAM 3 and every managed editor worker, with configurable values and distinct failure codes (R2 WP5 and user decisions 5 and 12).
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:** diagnosis in [N028](../docs/note/N028-sam3-cold-start-deadline.md): the first SAM request spent about 100 s in cold library import before a 2.5 s weight load and hit the 120 s `segmentation.request_deadline_seconds`. The managed Qwen VLM service already has `vision.startup_timeout_seconds`.
- **Scope and affected files:** `sam3_worker_protocol.py`, `sam3_worker.py`, `sam3_process.py`, `sam3_service.py`, `sam3_client.py`, `support_assembly.py`, `editor_worker.py`, `editor_process.py`, `editor_service.py`, `editor_client.py`, the FLUX worker paths in `flux2_editor.py`/`flux2_private_http.py` if they own a child, `config.py`, every profile with a `segmentation` or managed `editor` block, docs (`docs/sam3-transformers.md`, `docs/editors.md`, `configs/README.md`, N028), tests.
- **Expected output:** a `ready` frame emitted after import, model load and device placement; spawn-to-ready bounded by the startup deadline and ready-to-result by the existing inference deadline; `startup_timed_out` reported separately from `deadline_exceeded`; client/HTTP/support-assembly timeouts that cover startup plus inference, validated for consistency at startup.
- **Acceptance criteria:** CPU tests for both timeout paths on SAM and on the editor worker (including child teardown after a startup timeout); non-default override tests and inconsistent-timeout failure tests; every profile declares the new values; full Windows suite with `--cov-fail-under=85` plus static gates pass; a live SAM run and a live SDXL editor run record separate startup and inference durations and return GPU memory to baseline.
- **Constraints and security cautions:** keep the atomic Windows Job launch helper (N019) for every child; no hidden source default for the new values; no model download; no cloud call.
- **What must not be repeated:** blaming the SAM loader or disk speed (N028); sleep-based timing tests (see `tasks/LESSONS_LEARNED.md`).

- **Carried from WP3 QA (fold into this package's FLUX re-qualification, because these files are evidence-hashed):**
  - Make the `flux2_editor.py` key-map proof count each (raw, slice) pair.
  - Normalize the extra GGUF header exceptions to `unsupported_runtime`.
  - Reject a conflicting WeeLLM `License` field.
  - Check that reference digests are distinct in `flux2_private_http._validate_reference_case`.

  Add a negative test for each. See the QA section of `tasks/R2_WP3_FLUX_DEFAULT_ROUTE_TASK.md`.

- **FLUX geometry, required for WP3 acceptance (PM decision, 2026-09-25):**
  - **Problem:** the upstream generator emits 1536x1024 (1.57 MP) images. A hard 1,048,576-pixel ceiling in `config.py` (`source_max_pixels > 1_048_576`) and in `flux2_editor.py` makes FLUX skip every real case, including C06 and tags-mug.
  - **Ceiling:** replace that literal with a ceiling tied to evidence. The route's `source_max_pixels`/`source_max_side` must not exceed the largest geometry that its current base qualification actually exercised. Any remaining adapter maximum must be justified from the FLUX.2 Klein model card or pinned source (artifact-bound) and documented.
  - **Qualification:** re-qualify FLUX at 1536x1024 (and the other upstream aspect ratios the profile allows) on the 8 GB GPU, recording time per image and peak VRAM/RAM.
  - **Profiles:** raise the development and local evaluation profile limits only as far as that evidence goes.
  - **Tests:** a failure test for a profile limit above the exercised geometry.
  - **Hand back to the PM:** once done, the PM re-runs the durable C06 and tags-mug E2E with FLUX.

### Configuration impact

- `segmentation.worker_startup_timeout_seconds`: strict float, finite bounds, declared in every profile with a `segmentation` block; development value chosen to cover the observed ~100 s cold import (for example 180 s).
- Per-route editor worker startup deadline for every managed editor route (SDXL, FLUX.2 Klein, and later Qwen-Image-2.1): choose the exact field path consistent with existing editor route settings and record it; strict float, finite bounds, declared in every profile with a managed editor route.
- Derived or validated timeouts: SAM HTTP deadline, `Sam3ExternalClient` timeout, support-assembly `sam_timeout_seconds`, editor client/HTTP/candidate timeouts must be at least startup plus inference where both apply; validated at load with a precise error.
- Failure identity: `startup_timed_out` (protocol-bound code).

#### Implementer completion of the Configuration impact (before runtime edits, 2026-09-25)

Schema source of truth: `src/image_correction/config.py`. Profiles touched: `configs/dev.yaml`, `configs/linux-h200.yaml`, every `configs/*.example.yaml` with a `segmentation` or `editor.local*` block, and the ignored `configs/evaluation/*.local.yaml` runtime profiles.

| Setting | Schema | Validation | Profile values |
|---|---|---|---|
| `segmentation.worker_startup_timeout_seconds` | `SegmentationSettings`, `StrictFloat \| None`, no source default | finite, `(0, 600]`; required for `managed_local`, must be `null` for `external`; `worker_startup_timeout_seconds + request_deadline_seconds <= 600` (the `SamRequest.timeout_seconds` wire bound, protocol-bound) | 180.0 in every managed profile (covers the ~100 s cold import in N028); `null` in `external-sam3.example.yaml` |
| `editor.local.worker_startup_timeout_seconds` and `editor.local_services.<id>.worker_startup_timeout_seconds` (SDXL, FLUX, and the WP4 Qwen-Image route through the same per-route `LocalEditorSettings`) | `LocalEditorSettings`, `StrictFloat \| None`; already covered by `require_explicit_profile`, so every block must declare it | finite, `(0, 1800]`; part of the managed-local execution tuple (required when managed, `null` when external); startup + `request_deadline_seconds <= 3600` (client/process bound) | 180.0 for managed SDXL and FLUX; `null` for external editor blocks |
| Derived end-to-end deadline | `SegmentationSettings.end_to_end_deadline_seconds`, `LocalEditorSettings.end_to_end_deadline_seconds` (read-only properties; startup + inference when managed, inference only when external) | one source of truth; no second copy in profiles | consumed by the SAM/editor HTTP endpoint deadline, `Sam3ManagedService.segment` / `EditorManagedService.edit` admission, the process adapters' batch deadline bound, `Sam3ExternalClient` / `EditorExternalClient` timeouts built from settings, support assembly SAM timeouts, the SAM smoke/parity and editor/FLUX qualification clients |
| Correction stage consistency | `RuntimeSettings.validate_correction_composition` | `correction.service.support_timeout_seconds >= segmentation.end_to_end_deadline_seconds`; `candidate_timeout_seconds >= support_timeout_seconds + max(route end-to-end) + cleanup_timeout_seconds` over ordered `project_editor_v1` routes | dev/local eval/examples: `support_timeout_seconds` 180 → 300, `candidate_timeout_seconds` 600 → 900 (job 1200 unchanged); `linux-h200.yaml` already satisfies it (600 / 1800) |
| Process-level startup deadline | `Sam3ProcessConfig.startup_timeout_seconds`, `EditorProcessConfig.startup_timeout_seconds` (required dataclass fields, no default) | finite, `(0, 3600]` | built from the settings above |
| Failure identity | `startup_timed_out` (HTTP 504 code for SAM and editor services), `WorkerStartupTimeoutError`, support reason `sam_startup_timed_out` | protocol-bound constants | — |
| FLUX absolute source ceiling | Planned as `FLUX2_NATIVE_MAX_SOURCE_PIXELS = 1_048_576`, artifact-bound. **Superseded during implementation:** a live diagnostic showed the pinned pre-resize is a no-op for the adapter's list inputs (N032). Replaced by the parser-bound `EDITOR_SOURCE_MAX_SIDE_LIMIT = 8_192` and `EDITOR_SOURCE_MAX_PIXELS_LIMIT = 67_108_864` in `config.py`, shared by `LocalEditorSettings`, `Flux2BackendConfig` and the FLUX report schema. | parser bound, not a capability | — |
| FLUX evidence-bound geometry | `editor.local_services.<flux>.source_max_side` / `source_max_pixels` (legacy `editor.local` in the FLUX example) | `validate_flux2_qualification_report` rejects a profile whose `source_max_side` exceeds the base report's larger side or whose `source_max_pixels` exceeds its pixel count. `flux2-live-qualification` fails before GPU work when the source does not reach both profile limits. | Re-qualified at 1536x1024: `source_max_pixels` 1,048,576 → 1,572,864 in seven FLUX profiles (`source_max_side` stays 1536). The reference example goes 1536 → 1024 (pixels stay 1,048,576) with its own 1024x1024 base. |
| Evidence bindings | `…capability_evidence_*`, `…concurrency_evidence_*`, `editor.services.flux2-klein.http_evidence_*`, `http_qualification.output_directory` | existing hash/staleness checks | rebound to new `runs/r2-wp5-*` reports |

No other model, provider, device, dtype, VRAM/RAM, concurrency, step/guidance/strength or lifecycle setting changes.

#### Implementation plan (implementer)

1. Config fields, derived properties and cross-validators; profiles updated and checked with `doctor` before any test run.
2. SAM: worker `load()` then `ready` frame; parent two-phase wait (spawn → ready bounded by startup, ready → result bounded by inference, both also bounded by the caller's end-to-end deadline); `startup_timed_out` through service, HTTP, client and support assembly; per-generation startup/inference durations in the process snapshot and the SAM smoke evidence.
3. Editor: the same for SDXL and FLUX (`load()` on both backends), with the RAM watchdog active in both phases; HTTP `504 startup_timed_out`, client allowlist entry.
4. WP3 QA items (2a, 2b, 3, 6) with negative tests.
5. FLUX geometry: named artifact-bound constant, evidence-bound profile rule, qualification preflight, a live diagnostic at 1536x1024 through the pinned pipeline, and re-qualification at the largest admissible geometry.
6. Re-run the stale evidence (FLUX base/service/HTTP, SDXL base/service, SAM smoke), rebind profiles, record timings, run all gates.

## Completion report

- **Work completed (2026-09-25, Claude Opus 5.5, general-purpose agent; effort not settable in this session):**
  - **Startup deadlines, SAM and editors:**
    - SAM and every managed editor child (SDXL and FLUX; the WP4 Qwen-Image route uses the same `LocalEditorSettings`) send `ready` after import, `load()` and device placement.
    - The parent waits in two phases: spawn → ready is bounded by `worker_startup_timeout_seconds` and ready → result by the request deadline, both inside the caller's absolute deadline. The RSS watchdog stays active in both phases.
    - A startup overrun raises `WorkerStartupTimeoutError`, reported as `startup_timed_out` / HTTP 504 and, for SAM in the support stage, `sam_startup_timed_out`. An inference overrun stays `deadline_exceeded`. A result without `ready` is a protocol error.
    - Snapshots and service evidence record `last_startup_seconds` and `last_inference_seconds`.
    - Clients, endpoints, admission and qualification clients use the derived `end_to_end_deadline_seconds`.
    - Load-time validators enforce the 600 s SAM wire bound, the 3,600 s editor bound, the support ≥ SAM end-to-end rule, and the candidate ≥ support + max route end-to-end + cleanup rule.
    - `SupportAssemblyRequest.sam_timeout_seconds` lost its hidden 120 s default.
  - **WP3 QA items:**
    - 2a: exact (raw, slice) pair count in the GGUF key-map proof.
    - 2b: `IndexError`/`KeyError`/`struct.error`/`NotImplementedError` from the GGUF header map to `unsupported_runtime`.
    - 3: a conflicting WeeLLM `License` field or classifier is rejected.
    - 6: reference digests must be distinct and must differ from the source.
    - Each item has a negative test.
  - **FLUX geometry:**
    - The 1 MP literal is removed. It is replaced by parser-bound schema limits plus the evidence-bound profile rule and a qualification preflight that the source reaches the profile limits.
    - FLUX was re-qualified at 1536x1024. The reference example has its own 1024x1024 base.
  - **Re-qualified and rebound evidence:**
    - FLUX: base, reference base, service, reference service, and HTTP dev, eval and reference.
    - SDXL: base and service.
    - SAM: live smoke.
- **Result and evidence** (all on Windows 11, RTX 5070 Laptop 8 GB; every run started and ended at 0 MiB board use):

  | Run | Evidence | SHA-256 | Key figures |
  |---|---|---|---|
  | FLUX 1536x1024 diagnostic | `runs/r2-wp5-flux-1536-diagnostic-c/diagnostic.json` | `0c7e98f64e18ef5b2d1a692caee891c813eb8578afe49e3e88b970c9f8c8ca1e` | returned 1536x1024; load 15.5 s, inference 44.6 s; torch peak 2,274 MiB; board peak 3,560 MiB |
  | FLUX 1024x1536 diagnostic | `runs/r2-wp5-flux-1536-diagnostic-portrait/diagnostic.json` | `0f81f51506758cea4def7944d909a35a49ec5ca8d098ed15c6bd75a4be8e5982` | returned 1024x1536; load 13.6 s, inference 41.9 s |
  | FLUX base (7 profiles) | `runs/r2-wp5-flux-base-v2/flux2-qualification.json` | `572886e4269078e1e222b6b851eef8bd24d1b50763b5804f538e0e6de053db6d` | 1536x1024; full/partial/empty 50.0/50.0/49.8 s per child call; two-item batch 83.2 s; board peak 6,110 MiB; child RSS 3,225,096,192 B |
  | FLUX reference base | `runs/r2-wp5-flux-base-reference-v2/flux2-qualification.json` | `51ebc37cd4483061666c7cb7329719395b652ff28de7fde01aa0dd02a25eb2da` | 1024x1024; 36.3/36.7/36.2 s; batch 57.2 s; board peak 4,480 MiB |
  | FLUX service (7) | `runs/r2-wp5-flux-service-v2/flux2-service-concurrency.json` | `8736df04d89e0b3bd1c375c4f7b444828a2fefc96994294de201d11d830c877c` | two callers coalesced; startup 14.3 s, inference 75.9 s |
  | FLUX reference service | `runs/r2-wp5-flux-service-reference-v2/flux2-service-concurrency.json` | `0f565bfb70ea587f06e45d5807c3bc22811cff1361ccd24692054c46d138a760` | startup 14.6 s, inference 49.6 s |
  | FLUX HTTP dev (5) | `runs/r2-wp5-flux-http-dev-v2/flux2-http-qualification.json` | `662ea92fc618a078b693fcb597389f0c0dac2434a199ed8b69ed62ba65daa99e` | two HTTP callers in one batch; board peak 6,110 MiB |
  | FLUX HTTP eval (2) | `runs/r2-wp5-flux-http-eval-v3/flux2-http-qualification.json` | `90628044a656087a3faba7086698a93458eec6e9582aa5e0f527b4276df04a51` | passed on retry; the `-v2` attempt failed its scheduler/idle check (see risks) |
  | FLUX HTTP reference (1) | `runs/r2-wp5-flux-http-reference-v2/flux2-http-qualification.json` | `ed60f0c4901fafcda71fccc438d16de6dcde956859f0a19ea67518fdb5a5a2f6` | three ordered references exercised at 1024x1024 |
  | SDXL base (9) | `runs/r2-wp5-sdxl-requal/qualification/sdxl-editor-qualification.json` | `e49234b845ed827ba4459102fff210429fb5e3bdc4d1097d10d9ac8b8b8667bf` | 1536x1024; single calls 28.8/21.9/21.8 s; batch 40.0 s; board peak 7,254 MiB |
  | SDXL service (9) | `runs/r2-wp5-sdxl-service/sdxl-editor-service-concurrency.json` | `4bb62da88cd9bed4a64e8378ccf632ff5297093f0576d8bddcda2353a55c8373` | startup 7.9 s, inference 24.6 s |
  | SAM live smoke | `runs/r2-wp5-sam3-smoke/sam3-live-smoke.json` | `e6818bd0d774ad32a8bd12d523fbf5a57bd8cd34805855f4fb06854a30a08e28` | 7 cases; worker startup 8.3-9.5 s; worker inference 1.5-2.7 s; board peak 2,994 MiB |

  Superseded attempts are kept but bound nowhere:
  - `runs/r2-wp5-flux-{base,base-reference,service,service-reference,http-dev,http-eval,http-reference}/` were produced while `flux2_smoke.py` had CRLF line endings, so they are stale after LF normalization.
  - `runs/r2-wp5-flux-http-eval-v2/` is the failed attempt.
  - `runs/r2-wp5-flux-1536-diagnostic{,-b}/` failed before GPU work because the scratch environment was not offline.
- **Gates:**
  - `ruff check`, `ruff format --check`, `flake8`, strict `mypy` (121 files), `compileall`, `cmp CLAUDE.md AGENTS.md` and `pip check`: all clean.
  - Full suite: 2,828 passed, 17 skipped, coverage 85.47%. The `runs/` count was 135 before and 135 after.
  - All three known flakes passed in the full run and again when run alone (2 + 1 + 1 passed).
  - `doctor` is ok for all 17 profiles, including `linux-h200.yaml`.
  - Production capabilities load for every ordered route of the 10 changed correction profiles: FLUX then SDXL, plus Gemini in C06. The reference example refuses FLUX by design ("FLUX reference inputs are not approved for correction routing").
  - GPU board use was 0 MiB and no python/uvicorn process remained at handoff.
- **Important changes and reasons:**
  - **FLUX ceiling:** the 1 MP value is no longer a ceiling (N032). It was first labelled artifact-bound from source reading; the live diagnostic disproved that, because the adapter's list inputs bypass the pinned pre-resize. The profile limit is now tied to exercised evidence.
  - **Reference example at 1024:** it stays at 1024 because three references at 1536x1024 exceed its unchanged 3,145,728-pixel aggregate reference limit.
  - **Stage timeouts:** support and candidate timeouts were raised so that a cold SAM start and a cold editor start both fit.
- **Problems, risks and remaining work:**
  - **FLUX eval HTTP failure:** one eval HTTP run failed "FLUX HTTP scheduler or idle cleanup differs" after both callers returned. The retry passed. The failure record does not say which sub-condition failed. A two-caller batch that did not coalesce (10 ms window, larger 1536x1024 uploads) is suspected, not proven. Diagnosing it needs a change to `flux2_private_http.py`, which would stale all FLUX evidence again.
  - **SAM cold case:** the SAM live run was warm, so the cold 100 s case was not reproduced.
  - **Quality:** FLUX 1536x1024 edit quality is not reviewed or certified.
  - **Not run:**
    - Linux and `configs/linux-h200.yaml` live runs (the profile declares the new startup values; its evidence stays a fail-closed placeholder).
    - A reference request at 1536x1024.
    - The durable correction E2E, which is left to the PM.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| SAM worker startup deadline | `segmentation.worker_startup_timeout_seconds` | strict float, finite, `(0, 600]`; required when managed, `null` when external; startup + request ≤ 600 | 180.0 in dev, linux-h200, all managed examples and local evaluation profiles; `null` in `external-sam3.example.yaml` | `test_config.py::test_sam_worker_startup_deadline_is_a_validated_non_default_override` (45.0 reaches the service/process config), `::test_managed_sam_worker_startup_deadline_rejects_missing_or_invalid_values`, `::test_external_sam_rejects_a_worker_startup_deadline` | configurable |
| Editor worker startup deadline (SDXL, FLUX, future Qwen-Image) | `editor.local.worker_startup_timeout_seconds`, `editor.local_services.<id>.worker_startup_timeout_seconds` | strict float, finite, `(0, 1800]`; in the managed execution tuple; `null` when external; startup + request ≤ 3,600 | 180.0 for managed SDXL/FLUX in every profile; `null` in `external-editor.example.yaml` | `test_config.py::test_editor_worker_startup_deadline_is_a_validated_non_default_override` (45.0), `::test_managed_editor_worker_startup_deadline_rejects_missing_or_invalid_values`, `::test_editor_startup_plus_request_deadline_is_bounded`; `test_r1_local_routes.py` 45.0 override | configurable |
| Process startup budget | `Sam3ProcessConfig.startup_timeout_seconds`, `EditorProcessConfig.startup_timeout_seconds` (required, built from settings) | finite, `(0, 3600]`, bool rejected | derived | `test_editor_process.py::test_editor_process_config_rejects_invalid_startup_budget`, `test_sprint4_failure_contracts.py` invalid-startup cases | configurable (derived) |
| Startup vs inference timeout behavior | derived from the two deadlines | two-phase wait, result-before-ready rejected | — | SAM: `test_sam3_process.py::test_startup_budget_expiry_is_startup_timed_out_and_child_is_reaped`, `::test_inference_budget_after_ready_is_deadline_exceeded_not_startup`, `::test_caller_deadline_during_startup_is_deadline_exceeded`, `::test_result_without_ready_frame_is_a_protocol_error`, `::test_completed_batch_records_separate_startup_and_inference_durations`; editor: the matching `test_editor_process.py::test_editor_*` tests; `test_sam3_worker.py::test_child_load_failure_reports_error_without_readiness` | — |
| End-to-end deadline used by clients/HTTP/admission | `end_to_end_deadline_seconds` properties (no profile copy) | derived | — | `test_editor_service.py::test_endpoint_reports_worker_startup_timeout_separately`, `tests/integration/test_sam3_asgi_service.py::test_asgi_reports_worker_startup_timeout_separately_from_deadline`, `test_editor_client.py` (timeout 30.0 from e2e), `test_flux2_private_http.py` (client timeout = request + startup), `test_flux2_service_concurrency_smoke.py` (22.025/5.0) | — |
| Support stage covers SAM | `correction.service.support_timeout_seconds` | ≥ SAM end-to-end | 180 → 300 in dev, examples and local evaluation profiles (linux-h200 600 unchanged) | `test_config.py::test_correction_support_stage_must_cover_sam_startup_plus_request`; `test_correction_runtime.py`/`test_correction_review_operator.py` 320.0 override | configurable |
| Candidate stage covers a cold editor | `correction.service.candidate_timeout_seconds` | ≥ support + max ordered route end-to-end + cleanup | 600 → 900 in the same profiles (linux-h200 1800 unchanged) | `test_config.py::test_correction_candidate_stage_must_cover_a_cold_editor_start` | configurable |
| Job budget covers fallback routes (QA fix 4) | `correction.service.job_timeout_seconds` | existing `(0, 86400]` and ≥ each stage; the rule job ≥ planning + routes × candidate is deferred to the next FLUX re-qualification | 1,200 → 2,400 in dev, `r1-*` examples and local evaluation profiles; 3,600 → 4,800 in linux-h200 | all 17 profiles load; existing `test_config.py` stage-ordering tests; the rule's own test is deferred (open item in `tasks/STATUS.md`) | configurable |
| External remote end-to-end budget (QA fix 1) | `segmentation.request_deadline_seconds`, `editor.local_services.<external>.request_deadline_seconds` with startup `null` | existing bounds | 120 → 300 in `external-sam3.example.yaml`; 300 → 480 in `external-editor.example.yaml` | both examples load; existing external-startup `null` tests | configurable |
| SAM process request timeout (QA fix 2) | `Sam3ProcessConfig.request_timeout_seconds` (now required; hidden 120 s default removed) and the trusted worker launch key | finite, bounded, exact launch key set | derived from `segmentation.request_deadline_seconds` | `test_sam3_process.py::test_fixed_production_command_binds_root_venv_and_no_user_metadata`; `test_sam3_worker.py` launch fixture (45.0); `::test_process_configuration_rejects_unbounded_limits` (inf) | configurable (derived) |
| Support-assembly SAM timeout | `SupportAssemblyRequest.sam_timeout_seconds` (required; hidden 120 s default removed) | positive, supplied by production from SAM end-to-end | — | `test_support_assembly.py::test_sam_worker_startup_timeout_has_its_own_support_reason`; call sites pass it explicitly | configurable (derived) |
| Failure identity | `startup_timed_out` (HTTP 504), `sam_startup_timed_out` | client allowlists | — | `test_editor_client.py` allowlist case, `test_sam3_client.py::test_external_client_reports_only_allowlisted_deadline_codes` | protocol-bound |
| FLUX source envelope | `editor.local_services.<flux>.source_max_side` / `source_max_pixels` | ≤ base report geometry; qualification source must reach both limits | 1536 / 1,572,864 in 7 FLUX profiles; 1024 / 1,048,576 in the reference example | `test_flux2_smoke.py::test_flux_run_writes_and_revalidates_private_evidence` (profile above exercised geometry → "exceeds the qualified base evidence"), `::test_flux_qualification_source_must_exercise_the_profile_geometry`; `test_config.py` asserts the 1,572,864 example value | configurable, evidence-bound |
| Editor source schema limits | `EDITOR_SOURCE_MAX_SIDE_LIMIT = 8_192`, `EDITOR_SOURCE_MAX_PIXELS_LIMIT = 67_108_864` | Field bounds, `Flux2BackendConfig`, FLUX report schema | — | `test_flux2_smoke.py::test_flux_backend_geometry_is_bounded_by_the_schema_not_a_1mp_literal`, report 8,208-side rejection | parser-bound |
| SAM wire bound | `SAM3_REQUEST_TIMEOUT_LIMIT_SECONDS = 600.0` | `SamRequest.timeout_seconds` | — | SAM e2e > 600 case in `test_config.py` | protocol-bound |
| Editor end-to-end bound | `EDITOR_END_TO_END_LIMIT_SECONDS = 3_600.0`; `EditorServiceConfig` "exceeds 3600 seconds" | client/process bound | — | `test_config.py::test_editor_startup_plus_request_deadline_is_bounded`; `test_sprint4_failure_contracts.py` e2e > 3600 case | protocol-bound |
| GGUF slice-pair proof, header errors, WeeLLM License, reference digests | code invariants (QA 2a/2b/3/6) | fail closed | — | `test_flux2_editor.py::test_flux2_gguf_key_map_consumes_each_raw_slice_pair_exactly_once`, `::test_gguf_header_parser_errors_are_unsupported_runtime`, `::test_weellm_provenance_rejects_any_other_declared_license` (new cases); `test_flux2_private_http.py::test_reference_case_is_sent_through_the_owned_client_and_rebound` (duplicate and source-as-reference) | safety invariant |
| Evidence bindings | FLUX `capability_evidence_*`, `concurrency_evidence_*`, `http_evidence_*`, `http_qualification.output_directory`; SDXL `capability_evidence_*`, `concurrency_evidence_*` | existing hash/staleness checks | rebound to the `runs/r2-wp5-*` reports above | existing stale-evidence tests; live capability load of every ordered route | configurable |

Pre-existing source defaults that this package did not change are recorded here, not hidden. They include several `SegmentationSettings` field defaults, and `LocalEditorSettings` `source_*` defaults. Every production factory and profile sets these values explicitly. The QA fix below removed the former `Sam3ProcessConfig.request_timeout_seconds=120.0` default.

## Independent QA and PM follow-up (2026-09-25)

Independent QA was an agent review under user delegation: a separate Claude Opus 5.5 general-purpose agent that did not implement the package. Verdict: **APPROVE WITH FIXES**, with no blocking defect. The PM applied four fixes directly. The first three do not touch any evidence-hashed file.

1. **External deadlines.** An external route has a `null` startup deadline, so its `request_deadline_seconds` is the whole remote end-to-end budget and must include the remote service's cold start. `configs/external-sam3.example.yaml` changed from 120 to 300 s and `configs/external-editor.example.yaml` from 300 to 480 s. This is documented in `configs/README.md`, `docs/sam3-transformers.md` and `docs/editors.md`.
2. **Hidden SAM request timeout.** `Sam3ProcessConfig.request_timeout_seconds` is now required. It is carried in the trusted worker launch JSON, and `sam3_worker.py` requires it in the exact launch key set. Tests: `test_sam3_process.py::test_fixed_production_command_binds_root_venv_and_no_user_metadata` (launch carries the configured 2.0 s) and the `test_sam3_worker.py` launch fixture (45.0 s).
3. **RAM watchdog during startup.** New test `test_editor_process.py::test_editor_ram_watchdog_during_startup_is_resource_limited_and_child_is_reaped`. A `hang_startup` child with a watchdog breach ends as `resource_limited`, not `startup_timed_out`, before the startup budget expires. The child is reaped and no startup duration is recorded.
4. **Job budget for fallback routes.**
   - `correction.service.job_timeout_seconds` changed from 1,200 to 2,400 s in `dev.yaml`, the four `r1-*.example.yaml` profiles and the local evaluation profiles. This covers 240 s planning plus two 900 s candidate stages plus margin.
   - `linux-h200.yaml` changed from 3,600 to 4,800 s (600 s planning plus two 1,800 s candidate stages).
   - The load-time rule (job ≥ planning + ordered routes × candidate) is **deferred** to the next FLUX re-qualification, because changing `config.py` stales the bound FLUX HTTP evidence. This is recorded as an open item in `tasks/STATUS.md`.

Accepted and not changed: the FLUX evaluation HTTP qualification passed on retry. Sub-condition diagnostics for the intermittent scheduler/idle check are requested at the next FLUX re-qualification.

### PM durable E2E on the WP5 tree (FLUX at 1536x1024, no cloud)

- **tags-mug** (`r2-tags-mug-20260925044605`):
  - FLUX recolored the handle red, and the result looks well preserved.
  - The gate rejected it with `outside_support_changes`: outside-support change ratio 0.982 with a 34,186 px support.
  - The cause is the full-frame VAE round trip, not an editing error. This is the case WP11 (`deterministic_composite`) addresses.
  - The earlier SDXL candidate kept the handle white.
- **C06** (`r2-c06-20260925044907`):
  - FLUX produced a twilight relighting that keeps the house, mountains, lake and trees (PM visual inspection).
  - The Qwen3.5-2B verifier falsely reported the mountains, lake and sky as replaced, which gave `mandatory_visual_failure`.
  - The job was left in `awaiting_candidate_review` without an override. This is verifier-quality evidence for WP8.
- All services were stopped afterwards, and GPU memory returned to 0 MiB.

## Handoff

- **Current status:** `READY TO RELEASE` after independent QA (approve with fixes) and the PM fixes above; see `tasks/STATUS.md` for the commit.
- **What was already done:**
  - Startup deadlines for SAM and all managed editors, with a distinct `startup_timed_out`.
  - Derived end-to-end deadlines and composition validation.
  - WP3 QA items 2a, 2b, 3 and 6.
  - The FLUX 1 MP literal replaced by evidence-bound geometry, with FLUX re-qualified at 1536x1024.
  - All FLUX/SDXL evidence regenerated and rebound. SAM live smoke with separate timings.
  - Docs: `docs/editors.md`, `docs/sam3-transformers.md`, `configs/README.md`, N028, new N032 with its index row, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, `tasks/STATUS.md`.
- **What the next agent must do:**
  - Add the job-budget load rule and FLUX HTTP sub-condition diagnostics at the next FLUX re-qualification.
  - PM decision: whether to raise the reference example's aggregate reference limit and qualify three references at 1536x1024.
  - Optional: diagnose the intermittent FLUX HTTP scheduler/idle failure by recording which sub-condition failed. This touches evidence-hashed `flux2_private_http.py` and re-qualifies FLUX.
  - WP4 adds the Qwen-Image-2.1 route and must declare its `worker_startup_timeout_seconds`.
- **What must not be repeated:**
  - Claiming a 1 MP FLUX artifact ceiling on this adapter (N032).
  - Editing hash-scoped source with CRLF-producing writers.
  - Binding any `runs/r2-wp5-flux-*` directory without a `-v2`/`-v3` suffix (they are stale).
  - Sleep-based timing tests.
  - Blaming the SAM loader for cold starts (N028).
