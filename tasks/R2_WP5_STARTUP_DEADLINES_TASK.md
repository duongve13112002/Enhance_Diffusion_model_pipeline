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

## Completion report

- **Work completed:** pending.
- **Result and evidence:** pending.
- **Important changes and reasons:** pending.
- **Problems, risks and remaining work:** pending.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| pending | | | | | |

## Handoff

- **Current status:** pending.
- **What was already done:** pending.
- **What the next agent must do:** WP4 adds the Qwen-Image-2.1 route and must declare its startup deadline.
- **What must not be repeated:** pending.
