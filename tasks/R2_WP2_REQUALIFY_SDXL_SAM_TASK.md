# R2 WP2 re-qualify SDXL and SAM 3 on the WP1 stack

## Task brief

- **Task name:** R2-WP2-REQUALIFY-SDXL-SAM.
- **Responsible role:** QA / AI Engineer (delegated live runner), PM review.
- **Task difficulty and assigned model:** Medium. Host Claude Code, Claude Sonnet 5 through the general-purpose agent with `model: sonnet` (planned definition `sonnet-implementer-medium`; not loaded in this PM session, R2 decision 17).
- **Reasoning effort and reason:** planned `medium`: documented live procedures already exist. Constraint: per-agent effort cannot be set in this session.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (read `.claude/skills/<name>/SKILL.md` first).
- **Objective:** regenerate SDXL capability and service-concurrency evidence and SAM 3 live evidence on the dependency stack installed by WP1, and point every profile at the new evidence.
- **Current status:** `TESTING` once dispatched.
- **What was already done:** WP1 pinned the new WeeLLM/Diffusers stack (see `tasks/R2_WP1_DEPENDENCY_MIGRATION_TASK.md`). Earlier SDXL re-qualification (N026) used: `.venv\Scripts\python.exe -m image_correction editor-live-smoke --config configs/evaluation/r1-claude-greedy.local.yaml --request-manifest runs/claude-e2e/sdxl-requal/request.json --output-dir <new dir> --confirm-live`, then the SDXL service-concurrency harness `run_sdxl_editor_service_concurrency_smoke` (module `image_correction.editor_concurrency_smoke`). SAM uses `sam3-live-smoke --fixture-dir <runs/...> --output-dir <runs/...>` and `python -m image_correction.sam3_parity`.
- **Scope and affected files:** evidence under new ignored `runs/r2-wp2-*` directories; `capability_evidence_path/sha256` and `concurrency_evidence_path/sha256` in every profile that references SDXL evidence (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/r1-*.example.yaml`, ignored `configs/evaluation/*.local.yaml`); SAM evidence fields if any profile binds them; tests that pin those hashes, if any. No runtime code change unless a live run exposes a real defect; then stop and report instead of patching.
- **Expected output:** fresh SDXL capability report, fresh SDXL two-request service-concurrency report, fresh SAM live-smoke report (and parity if Transformers changed in WP1), profiles updated, all services stopped with GPU back at baseline.
- **Acceptance criteria:** each harness passes on this machine; `editor-serve --service-id sdxl-editor --config configs/dev.yaml` composes with the new evidence (start it, check readiness, stop it); board memory returns to baseline after each run; full Windows suite and static gates still pass after the profile edits.
- **Constraints and security cautions:** one heavy model at a time on 8 GB; outputs only below `runs/`; no download; no cloud call; no `.secrets/` access; do not change OS security settings.
- **What must not be repeated:** reusing pre-WP1 evidence; claiming quality or `pixel_exact` from these harnesses.

### Configuration impact

Changed values are evidence bindings only: SDXL `capability_evidence_path`, `capability_evidence_sha256`, `concurrency_evidence_path`, `concurrency_evidence_sha256` in each profile listed above, plus any SAM evidence binding. They are validated by the existing hash/implementation-identity checks at service composition; the failure test is the existing stale-evidence rejection (name it in the audit). No new setting.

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
- **What the next agent must do:** WP3 (FLUX default route) and WP5 (startup deadlines).
- **What must not be repeated:** pending.
