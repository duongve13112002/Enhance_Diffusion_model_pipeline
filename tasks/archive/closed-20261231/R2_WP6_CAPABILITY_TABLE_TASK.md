> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP6 editor capability table and switching recipe

## Task brief

- **Task name:** R2-WP6-CAPABILITY-TABLE-SWITCHING-RECIPE.
- **Responsible role:** Developer (delegated implementer), with an independent QA review afterwards.
- **Task difficulty and assigned model:**
  - Difficulty: easy.
  - Host and model: Claude Code, Claude Sonnet 5, agent definition `.claude/agents/sonnet-implementer-low.md`.
  - Dispatch: through the general-purpose agent with `model: sonnet`. The definition is not loaded as an agent type in this PM session, so the host does not enforce effort.
- **Reasoning effort and reason:** `low`. The work is documentation plus one CPU test that reads existing, validated profiles. Every fact already exists in the task records and notes.
- **Preloaded skills:** `config-audit`, `handoff-report`. Read `.claude/skills/<name>/SKILL.md` first.
- **Objective:** an operator can see what each editor backend can do and switch the managed editor route with configuration only, backed by a test proving that every example profile selects its intended route and backend without code changes.
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:**
  - WP3 made FLUX.2 Klein the default managed route. Evidence: `R2_WP3_FLUX_DEFAULT_ROUTE_TASK.md`, N027, N032.
  - WP2 re-qualified SDXL and SAM 3.
  - WP4 added the Qwen-Image-2.1 WeeLLM route (N033). It advertises instruction/reference editing only, with no native mask.
  - PM decision, pending user confirmation: Qwen stays out of the dev production order until WP11.
  - WP5 added per-route worker startup deadlines.
  - `docs/editors.md` already has per-backend prose sections (Gemini, local, external OpenAI Images Edit, FLUX, Qwen).
  - `configs/README.md` already lists the profiles.
  - External server routes (vLLM-Omni, SGLang) are WP7 and are not qualified.
- **Scope and affected files:**
  - `docs/editors.md`: add one capability table covering every backend.
  - `configs/README.md`: add the switching recipe.
  - A new test file `tests/unit/test_editor_route_profiles.py`, or an extension of an existing profile test if one already covers this.
  - `tasks/STATUS.md` and `implementation-notes.md`.
  - Do not edit any file under `src/`, and do not edit any evidence-bound profile value.
- **Expected output:**
  1. **Capability table** in `docs/editors.md`, one row per backend: Gemini (cloud), SDXL inpainting (managed), FLUX.2 Klein (managed), FLUX.2 Klein ordered-reference evaluation route, Qwen-Image-2.1 (managed, WeeLLM), and external OpenAI Images Edit. Columns:
     - backend ID and runtime/pins;
     - license;
     - mask support (native hard mask, soft guide or none);
     - references (hard/soft limits actually exercised);
     - source geometry envelope;
     - measured VRAM peak and time per image on the 8 GB machine;
     - evidence report path in the dev profile, or `not_run`;
     - production status in dev (ordered / not ordered / evaluation only / external `not_run`).
     Take every number from the recorded evidence (task records, notes, `tasks/STATUS.md`); never estimate. Mark unmeasured cells `not_run` and give the source of each figure.
  2. **Switching recipe** in `configs/README.md`, as exact steps:
     - which field selects the managed backend for `editor-serve` (`editor.local.backend` versus `editor.local_services.<id>`);
     - how to reorder or remove routes in `correction.candidate_policy.ordered_service_ids`;
     - which evidence bindings must be current for a route to be accepted;
     - which settings must stay consistent after a switch: stage budgets, `job_timeout_seconds` ≥ planning + ordered routes × candidate, startup/request deadlines;
     - restarting `editor-serve --service-id <id> --config <profile>`;
     - running `doctor` and `service-info` to confirm.
     Include the concrete example of putting Qwen back into the dev order. State that it is a PM decision pending user confirmation and that the job and candidate budgets must be recomputed.
  3. **CPU test:** load every tracked `configs/*.yaml` example and dev profile through the real loader, without reading any credential. Assert each profile's expected ordered route IDs and each route's backend. Also cover one negative case: removing a route that `ordered_service_ids` references fails validation with the existing message. Use the existing test helpers, for example `tests/config_factories.py` or `_profile_payload`, where they fit.
- **Acceptance criteria:**
  - Every table cell is traceable to recorded evidence or is `not_run`.
  - The recipe matches the current schema field names (verify them in `src/image_correction/config.py`).
  - The new test passes.
  - The full gates pass:
    - `ruff check` and `ruff format --check` on src, tests and scripts;
    - `flake8` on src and tests;
    - strict `mypy`;
    - full `pytest -q --cov=image_correction --cov-fail-under=85`, with TEMP and TMP set to `<project_root>/.tmp`;
    - `compileall -q src tests`;
    - `cmp AGENTS.md CLAUDE.md`.
- **Constraints and security cautions:**
  - No GPU work, no downloads and no network calls.
  - Never open, print, hash or copy anything under `.secrets/`.
  - Write with LF line endings only.
  - Do not rename modules or profile files. The `private` naming debt (`flux2_private_http.py`, `private_flux_evaluation.py`, `r1-private-flux-evaluation.example.yaml`) is deferred to the next package that re-qualifies FLUX HTTP anyway, because the module is in the FLUX HTTP evidence hash scope.
  - Bound every wait loop, and stop every process you start.
  - Do not commit or push.
- **What must not be repeated:**
  - Estimating performance numbers.
  - Calling a route qualified without its bound report.
  - Running `python -m image_correction.cli doctor`: it exits silently. Use the console script or `cli.main`.

### Configuration impact

None for runtime values. This task changes documentation and adds a test that reads the existing, validated profiles; no schema field, profile value or source default changes. The settings the recipe documents are `editor.local.backend`, `editor.local_services.<id>` (backend, `production_eligible`, `evaluation_only`, evidence bindings, `worker_startup_timeout_seconds`, `request_deadline_seconds`) and `correction.candidate_policy.ordered_service_ids`, together with `correction.service` budgets. The source of truth for all of them is `src/image_correction/config.py`, and the profiles concerned are `configs/dev.yaml`, `configs/linux-h200.yaml` and `configs/*.example.yaml`. The Configuration audit must still state that no operational value changed and name the new test.

## Completion report

- **Work completed:**
  - Added a "Capability table" section to `docs/editors.md` (right after the intro paragraph, before "## Gemini"): one row each for Gemini, SDXL inpainting, FLUX.2 Klein (default route), the FLUX.2 Klein ordered-reference evaluation route, Qwen-Image-2.1 and External OpenAI Images Edit, with the columns the brief specifies.
  - Added a "Switching recipe" section to `configs/README.md` (end of file): the `editor.local.backend` vs `editor.local_services.<id>` distinction, `editor-serve --service-id` selecting the nested `service.service_id` (not the route key), reordering/removing routes in `ordered_service_ids` with the two exact failure messages, which evidence bindings gate `editor-serve` vs durable correction, the four budget inequalities that must stay consistent, restart/confirm steps (`doctor`, `service-info`), and the concrete Qwen-restoration example with its exact field values.
  - Added `tests/unit/test_editor_route_profiles.py`: loads every one of the 14 tracked `configs/*.yaml` profiles (`dev.yaml`, `linux-h200.yaml`, all 12 `*.example.yaml` files) through `load_runtime_settings`, asserts each profile's `correction.candidate_policy.ordered_service_ids` (or that it has no `correction` section) and each ordered route's `backend`, plus one negative case removing `sdxl` from `editor.services` while `ordered_service_ids` still names it, asserting the existing `RuntimeSettings` message "candidate policy references an unknown editor service". A guard test also fails if a future new tracked profile is added without extending the table in this file, so the check cannot silently go stale.
  - Updated `tasks/STATUS.md` and `implementation-notes.md` (see below).
- **Result and evidence:** see "Result and evidence" below; all commands and results are exact, not estimated.
- **Important changes and reasons:**
  - Every capability-table cell was traced to either a currently bound `configs/dev.yaml` evidence path (read directly, e.g. `capability_evidence_path`/`_sha256`) or the exact on-disk `gpu_live`/`http_gpu_live` JSON report it points at (read directly with a scratch Python script, not copied from prose), so the cited numbers are the reports actually bound today, not superseded ones. Two cases needed this care:
    - SDXL's currently bound base-capability report is `runs/r2-wp5-sdxl-requal/qualification/sdxl-editor-qualification.json` (not the older WP2 report at a different path); its `resources.peak_board_used_mib` is `7254`, matching the WP2 figure by coincidence, but the WP2 report is not the one `configs/dev.yaml` binds today.
    - SDXL's currently bound concurrency report is `runs/r2-wp4-sdxl-service/sdxl-editor-service-concurrency.json` (WP4's re-qualification after WP4 changed shared `editor_service.py`), not WP5's earlier `4bb62da8…` report; its `last_startup_seconds`/`last_inference_seconds` are `8.219`/`28.765`, matching the "8.2 s and 28.8 s" figure in `docs/editors.md`'s existing prose.
  - The SDXL model license is reported as "not recorded in project evidence" rather than a researched public fact, because the hard constraints forbid network calls and no existing project note (`docs/note/N008-sprint4-editor-and-correction-planning.md`) records an explicit license term for `diffusers/stable-diffusion-xl-1.0-inpainting-0.1`, only its technical model-card content. This is flagged as an open research item, not filled from outside knowledge.
  - The "FLUX.2 Klein ordered-reference evaluation route" row is bound to `configs/r1-private-flux-evaluation.example.yaml`, not `configs/flux2-klein-native-mask.example.yaml`: the latter has `reference_hard_limit: 0` (a plain non-reference evaluation route), and only the former carries the hard-3/soft-1/warning-overflow reference contract the brief describes.
  - The negative test deletes only `payload["editor"]["services"]["sdxl"]` (not also `local_services`/`technical_verification`), because `RuntimeSettings.validate_correction_composition` checks `ordered_service_ids` against `editor.services` first and raises before any other cross-check runs; this keeps the test minimal and exactly targeted at the message it asserts.
- **Problems, risks and remaining work:**
  - None found. All expected output items and acceptance criteria are met; no defect was left open.
  - `sdxl`'s model license and Gemini's precise license terms remain open research items (marked "not recorded in project evidence" / "proprietary hosted API, no separate license term recorded" in the table) rather than filled from general knowledge, per the no-network-calls constraint on this task.

### Configuration audit

No operational value, schema field, source default or profile value changed. This task is documentation (`docs/editors.md`, `configs/README.md`) plus one new CPU test (`tests/unit/test_editor_route_profiles.py`) that reads the existing, already-validated profiles through the unmodified loader; `git diff --stat` confirms no file under `src/` changed and no tracked `configs/*.yaml` value changed. The audit is reduced to naming the new test and the settings the documentation describes:

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No change: which route(s) durable correction tries and in what order | `correction.candidate_policy.ordered_service_ids` | `RuntimeSettings.validate_correction_composition` (existing) | Every tracked `configs/*.yaml` | `tests/unit/test_editor_route_profiles.py::test_profile_orders_its_intended_routes_and_backends` (positive, all 14 profiles); `test_removing_an_ordered_route_fails_with_the_existing_message` (failure: removing a referenced route raises `ValueError` matching "candidate policy references an unknown editor service") | test-only (documents existing behavior; no literal added) |
| No change: which backend a named route uses | `editor.services.<id>.backend`, `editor.local_services.<id>.backend` | `EditorServiceSelectionSettings`/`LocalEditorSettings` validators (existing) | `configs/dev.yaml` (`flux2-klein`, `sdxl`, `qwen-image`) | Same `test_profile_orders_its_intended_routes_and_backends`, which asserts each ordered route's exact `backend` string per profile | test-only |
| No change: Qwen defined but excluded from the dev production order | `correction.candidate_policy.ordered_service_ids` (dev.yaml keeps `[flux2-klein, sdxl]`) | Existing composition validator | `configs/dev.yaml` | New `test_dev_profile_qwen_route_is_defined_but_not_ordered`; the pre-existing `tests/unit/test_qwen21_routes.py::test_qwen_production_order_is_restorable_by_config_only` already covers the config-only reversal | test-only |

This task retained no new runtime literal of any class (configurable, protocol-bound, artifact-bound, safety-bound). No row is incomplete or deferred.

## Independent QA (2026-09-25)

Agent review under user delegation: a separate Claude Sonnet 5 reviewer using `.claude/agents/sonnet-qa-medium.md`. Verdict: **APPROVE**, with no P0-P2 findings.
- Every table figure was traced to the exact field of the bound JSON report.
- The recipe's field names, quoted validation messages and budget inequalities match `config.py`.
- The Qwen-restoration example loads at the exact validated boundary: candidate 1,099 s and job 3,539 s each fail with the quoted message.
- The route-coverage guard test catches an uncovered new profile.
- Gates: 2,981 passed, 17 skipped, 85.67% coverage.
- The PM fixed the P3 wording in `configs/README.md` step 6, which named a non-runnable `-m` form. The other P3 (85.67% versus 85.68% coverage) is rounding noise and needs no action.


- **Current status:** `DONE` after independent QA (APPROVE); the PM committed it (see `tasks/STATUS.md`).
- **What was already done:**
  - `docs/editors.md` has a new "Capability table" section (one row per backend, every cell traced to a cited evidence path or `not_run`).
  - `configs/README.md` has a new "Switching recipe" section (route/backend selection, reordering, evidence gates, budget invariants, restart/confirm steps, and the concrete Qwen-restoration example).
  - `tests/unit/test_editor_route_profiles.py` is new: 17 tests (1 coverage guard, 14 parametrized profile checks, 1 Qwen-specific check, 1 negative case), all passing, LF-only, `ruff`/`flake8`/`mypy`-clean.
  - Full gates all pass on this change set: `ruff check src tests scripts` clean; `ruff format --check src tests scripts` clean (273 files); `flake8 src tests` clean; `python -m mypy` (the CI-scoped invocation, `files = ["src/image_correction"]` from `pyproject.toml`) reports "Success: no issues found in 124 source files"; `python -m compileall -q src tests` clean; `cmp AGENTS.md CLAUDE.md` reports no difference; `pytest -q --cov=image_correction --cov-fail-under=85` reports **2,981 passed, 17 skipped, 85.68% coverage** (up from the WP4 baseline of 2,964 passed/85.67%, i.e. exactly the 17 new tests added, nothing else changed or broke).
  - `git status --short` after the full run shows only the 4 intended paths changed/added; `runs/` still has 160 entries (unchanged) — the new test never writes under `runs/`.
- **What the next agent must do:** WP7 — external server routes (vLLM-Omni / SGLang example profiles and test-only mocks), per `tasks/PROJECT_CONTEXT.md`'s work-package order.
- **What must not be repeated:**
  - Do not cite a table figure from `docs/editors.md`/`tasks/STATUS.md` prose alone when a `configs/dev.yaml` evidence path is available; read the actual bound JSON report, because a later work package can rebind a route to a newer report whose figures were never restated in the older prose (this happened for SDXL's concurrency report between WP5 and WP4).
  - Do not confuse `configs/flux2-klein-native-mask.example.yaml` (plain evaluation route, 0 references) with `configs/r1-private-flux-evaluation.example.yaml` (the ordered-reference evaluation route, hard limit 3) — they are easy to conflate by name.
  - Do not run `python -m image_correction.cli doctor` directly (it exits silently); use `image-correction doctor` or `image_correction.cli.main`.
  - Do not run `python -m mypy --strict src tests` and treat its result as the project gate — that overrides the pinned `pyproject.toml` scope (`files = ["src/image_correction"]`) and surfaces roughly 1,650 pre-existing, out-of-scope errors across `tests/`. The actual CI gate is a bare `python -m mypy` (see `.github/workflows/*.yml`), which is clean at 124 source files.
