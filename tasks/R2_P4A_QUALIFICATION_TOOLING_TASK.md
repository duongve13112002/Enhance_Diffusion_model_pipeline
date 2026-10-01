# R2 P4a: qualification tooling before the P4 GPU run

## Task brief

- **Task name:** P4a, the CPU-side qualification tooling for P4.
- **Responsible role:** implementer.
- **Task difficulty and assigned model:**
  - Hard.
  - Host: Claude Code.
  - Model: Opus 5.5, tier 3, attempt 1 of 4.
  - Agent definition: `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** `xhigh`. Every file this task touches is inside the evidence hash scopes. A silent mistake would invalidate the P4 GPU run, which takes about 3 hours with cool-down, or would advertise an unqualified capability.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** land, in one frozen source change, every code change that the P4 live requalification needs. The 13 regenerated reports must then stay current. The P4 plan (agent research, 2026-10-02) is summarized in [R2_STALE_EVIDENCE_INVENTORY.md](R2_STALE_EVIDENCE_INVENTORY.md) and in the sections below.
- **Current status:** PLANNING → IMPLEMENTING. Main `af9fae1` holds the D1/D4, D3, D5, TLS, planner and CA merges. All 13 `configs/dev.yaml` editor reports are stale.
- **What was already done:**
  - The stale inventory exists.
  - The read-only P4 plan cited the code below:
    - `qwen_prompt_tokens.py:80-113`: the RoPE frame counting;
    - `qwen21_editor.py:552-582`, `openai_images_editor.py:1069-1082` and `openai_images_correction_route.py:463-493`: counting with references;
    - `correction_production.py:514-519`: correction refuses references;
    - `qwen21_qualification.py:401`: only `prompt_tokens_checked: True` is recorded;
    - `editor_service.py:779-794`: the blanket D3 refusal;
    - SDXL service concurrency has no CLI (`editor_concurrency_smoke.py:325`).

### Scope

**1. Qwen-Image-2.1 references (user decision 105 item 2; decision 73's deferral ends after live qualification).**

- **Correction budget.** `_qwen_route_budget_fits` (`correction_production.py:514-519`) must stop refusing whenever references exist.
  - Pass the bound, verified references at all three call sites (around lines 184, 357 and 471).
  - Compile with them, using `condition_sizes=(source, *references)`.
  - Refuse precisely when the budget is exceeded.
  - A request without references behaves exactly as today.
- **Evidence fields.** Add a `position_budget` record to the Qwen case evidence and to the HTTP candidate evidence. Add it to the served evidence only if that is needed to prove the reference request.
  - Fields: `condition_count`, `prompt_tokens`, `text_tokens`, `condition_frames`, `target_frame`, `rope_limit`.
  - Validators require `condition_count == 1 + references` and internal consistency.
  - A CPU test proves that references raise the counted frames.
- **Configuration.** Bound the Qwen reference keys in configuration only; no source defaults:
  - the listener's `reference_evaluation_enabled`, `reference_hard_limit`, `reference_soft_limit`, `reference_overflow_mode`, `max_total_reference_pixels` and `max_pixels_per_reference`;
  - the service's `reference_evaluation_enabled`;
  - the route's `max_reference_images`.
- **`configs/dev.yaml`.**
  - **PM decision pending user review:** the initial reference count is N = 3, with existing inputs `runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png`, if present. P4b steps it down to 2, then 1, if it thrashes.
  - The 2048 capacity-one listener keeps references disabled.
  - Leave `reference_max_pixels` null, because Qwen forbids it.
- **CPU checks.**
  - Verify that the profile's request body and worker frame limits still pass `minimum_reference_request_frame_bytes` with N = 3.
  - Inspect the pinned pipeline source in `.venv` for text-encoder truncation of image tokens. Record the answer with file:line in a research note.
- **Batching.** The service-concurrency stage adds one two-request batch with references, unless the pinned code proves that reference-bearing requests never batch. If the batch cannot be qualified, make reference-bearing requests non-batchable through a configured switch and say so.
- **Interpretation.** PM decision pending user review, chosen because it is reversible: "count reference positions in the prompt budget" means the existing RoPE-frame counting plus the evidence fields above. It does **not** change the 2,048-token text cap or the prompt contract revision (`qwen_prompt_contract.py:39`).

**2. D3 identity qualification.**
- Replace the blanket `qualification_required` refusal (`editor_service.py:779-794`; called at 706 and 756, and at `managed_service_server.py:216`) with an identity check.
- The base, service, HTTP and served reports record the package identity:
  - layout;
  - manifest SHA-256;
  - key convention;
  - transformer digest, plus the runtime identity for safetensors.
- Loaders refuse a GGUF-versus-safetensors mismatch.
- No new-layout artifact exists locally, so the live run is `not_run`. CPU tests reuse the synthetic D3 fixtures. The GGUF routes that are qualified today must compose again once P4b regenerates their reports.

**3. CLI gaps.**
- Add an `sdxl-service-qualification` CLI that wraps `run_sdxl_editor_service_concurrency_smoke` (`editor_concurrency_smoke.py:325`), mirroring the FLUX and Qwen service CLIs.
- Add a helper that writes the `editor-live-smoke` request manifest (`r1_cli_manifests.py:187-211`), so P4b does not hand-write settings hashes.

**4. Checkers.** Promote `.tmp/wp12b2/verify_bindings.py` and `.tmp/wp12b2c/check_composition.py` into `scripts/`, with tests. P4b runs them after every rebinding.

### Out of scope
- GPU or live runs. Those are P4b, run by the PM's live agent after this source is merged and frozen.
- Downloads, providers, Gemini and real secrets.
- Rebinding evidence.
- Editing anything under `runs/`.
- The TLS-mode served runs, which belong to P6.

### Expected output
- Code, tests, configuration, docs and the filled sections below.
- `.tmp/p4a/candidate-manifest.json`: SHA-256 hashes of every changed file, written without a BOM.
- A handoff of about one page in `.tmp/p4a-final.md`.

### Acceptance criteria
- Every item in Scope is implemented and covered by a tracked test, including an override test and a failure test for each changed setting.
- Requests without references and the current GGUF paths behave as before, apart from the intended identity fields.
- Mutants: about 3-10, targeted at the changed lines, run with focused tests only.
- `flake8 src tests`, `ruff check src tests scripts`, `ruff format --check src tests scripts`, and `mypy --platform win32` plus `--platform linux` all pass.
- The focused test files pass. No full suite.
- The stale-evidence effect is stated. Expected: all 13 reports stay stale until P4b. Say if anything else becomes stale, for example the D2 Gemini report through `gemini_reference_smoke.py`'s scope.

### Constraints and security cautions
- **Environment.** Use the canonical `.venv` read-only. Set `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`, and assert the import origin. Put `TMP`, `TEMP` and `TMPDIR` under `<worktree>\.tmp\p4a\`. Run pytest with `-p no:cacheprovider` and a unique `--basetemp`. Never use `-n`. Run at most one pytest process at a time, because the laptop overheats.
- **Forbidden:**
  - opening or listing `.secrets/`;
  - installs and network access;
  - GPU, model loading and provider calls;
  - commit, push and changes to main;
  - a broad `git status`;
  - edits under `runs/`.
- Delete temporary trees before handoff.

### What must not be repeated
- Re-deriving the P4 plan.
- Changing the prompt contract revision.
- Downloading artifacts to exercise D3 live.

### Configuration impact

| Setting | Schema / source of truth | Profiles |
|---|---|---|
| Qwen listener reference keys (`reference_evaluation_enabled`, `reference_hard_limit`, `reference_soft_limit`, `reference_overflow_mode`, `max_total_reference_pixels`, `max_pixels_per_reference`) | `config.py`, `LocalEditorSettings` and its Qwen validation (around 2052, 2118-2122, 2382-2389, 2690-2695) | `configs/dev.yaml` listener `qwen-image` (around 742-747); the 2048 listener stays disabled; `qwen-image-2-1.example.yaml` |
| `editor.services.qwen-image.reference_evaluation_enabled` | `config.py`, editor service settings | `configs/dev.yaml` |
| Route `max_reference_images` (`qwen-image-images-edit`) | `config.py`, `OpenAIImagesEditorSettings` | `configs/dev.yaml` (around 316) |
| Reference batching switch (only if needed) | `config.py`, Qwen listener settings | `configs/dev.yaml` |
| Evidence schemas: `position_budget` and the D3 identity fields | protocol-bound; `qwen21_qualification.py`, `openai_images_editor.py`, `images_edit_served_evidence.py` | none |
| New CLI arguments (`sdxl-service-qualification`, manifest writer) | `cli.py` | none |

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
