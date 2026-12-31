> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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
  - **User decision 114 (2026-10-02):** the initial reference count is N = 3, with existing inputs `runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png`, if present. P4b steps it down to 2, then 1, if it thrashes.
  - The 2048 capacity-one listener keeps references disabled.
  - Leave `reference_max_pixels` null, because Qwen forbids it.
- **CPU checks.**
  - Verify that the profile's request body and worker frame limits still pass `minimum_reference_request_frame_bytes` with N = 3.
  - Inspect the pinned pipeline source in `.venv` for text-encoder truncation of image tokens. Record the answer with file:line in a research note.
- **Batching.** The service-concurrency stage adds one two-request batch with references, unless the pinned code proves that reference-bearing requests never batch. If the batch cannot be qualified, make reference-bearing requests non-batchable through a configured switch and say so.
- **Interpretation.** Option A, confirmed by user decision 114 (2026-10-02): "count reference positions in the prompt budget" means the existing RoPE-frame counting plus the evidence fields above. It does **not** change the 2,048-token text cap or the prompt contract revision (`qwen_prompt_contract.py:39`).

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

Attempt 1 (Opus 5.5, `opus-implementer-xhigh`), 2026-10-02, worktree `.tmp/worktrees/p4a-tooling-20261002` on `claude/p4a-tooling-20261002` from `a1a9aba`. Nothing was committed.

- **Work completed:**
  1. **Qwen references.**
     - `_qwen_route_budget_fits` (`correction_production.py`) now receives the bound references at all three call sites. It refuses more ordered references than the route's `max_reference_images` and counts the source plus every ordered reference with `condition_sizes=(sent, *references)`.
       - Pre-review has no reference bytes, so it counts each reference as a `condition_resolution` square. For a fixed area a square gives the fewest frames, so a plan refused there can never fit.
       - Registration and import use `_qwen_reference_sizes`. It reads each reference's exact header size from bytes whose SHA-256 equals the destination binding, bounded by `max_image_pixels`, and refuses mismatched or missing bytes.
       - A plan without references counts only the source, as before.
     - `qwen21_editor.condition_frames`, `Qwen21ReferenceEditBackend.position_budget` and `EditorProcessAdapter.qwen_position_budget` expose the counted RoPE budget.
     - The Qwen base case and HTTP candidate evidence record `position_budget` (`condition_count`, `prompt_tokens`, `text_tokens`, `condition_frames`, `target_frame`, `rope_limit`). Validators require:
       - `condition_count == 1 + references`;
       - `condition_frames` recomputed from the recorded sizes;
       - `target_frame == text_tokens + condition_frames < rope_limit`;
       - more frames for the reference case than for the instruction case.
     - `configs/dev.yaml` serves N = 3 references on the `qwen-image` listener and its Images Edit route. `worker_max_frame_bytes` is 268,435,456, because a reference batch frame needs 179,485,360 bytes. The 2048 listener stays instruction-only, and `reference_max_pixels` stays null.
     - Truncation and batching answers, with file:line, are in N052 (renumbered from N051 in the P3 follow-up).
  2. **D3 identity.**
     - New `editor_package_identity.py` defines `editor_package_identity_v1`: layout, weight format, manifest SHA-256, key convention, transformer digest, and provider, model and runtime labels.
     - FLUX.2 Klein and Qwen-Image-2.1 base, service, private HTTP, served and capacity-one reports record it.
     - Every loader recomputes the configured identity from the reviewed manifests and refuses evidence of another package, so GGUF evidence never qualifies a safetensors package or the reverse.
     - `require_package_capability` replaces the blanket `qualification_required` refusal in `editor_service.py` and `managed_service_server.py`.
     - Correction expects the configured package's model label, no longer a GGUF constant.
  3. **CLI.**
     - `sdxl-service-qualification` wraps `run_sdxl_editor_service_concurrency_smoke`, mirroring the FLUX and Qwen service CLIs.
     - `editor-live-smoke-manifest` calls `r1_cli_manifests.write_editor_live_smoke_manifest`. It writes the hash-bound request manifest and reports only the bound digests.
  4. **Checkers.** `scripts/verify_evidence_bindings.py` and `scripts/check_evidence_composition.py` are read-only, with tracked tests.
  5. **Docs, written once.**
     - `README.md`, `docs/editors.md`, `docs/deployment.md` (TLS schema names) and `scripts/README.md`.
     - `implementation-notes.md`.
     - New note N052 and its index row.
     - A `tasks/LESSONS_LEARNED.md` entry for the dev-profile capability flip.
- **Result and evidence:**

  | Check | Result |
  |---|---|
  | `ruff check src tests scripts` | pass |
  | `ruff format --check src tests scripts` | pass (383 files) |
  | `flake8 src tests` | pass |
  | `mypy --platform win32` and `--platform linux` (`src`) | pass (154 files each) |
  | Focused group 1 (routes, preflight, Qwen qualification, capacity-one, editor, package identity, checker scripts, CLI manifests, Sprint 4 CLI, editor safetensors, correction production and related) | 690 passed, 21 skipped |
  | Focused group 2 (FLUX private HTTP, smoke, service concurrency, private evaluation, served evidence, Images Edit and capacity-one qualification, B3 TLS, Gemini reference smoke, config, FLUX correction budget, editor service) | 817 passed, 4 skipped, 1 deselected (14 min 20 s) |
  | `test_qwen21_qualification.py -k untruthful_claims` (new M5 case) | pass, run with `test_editor_package_identity.py` after its new 129-character parser-bound case: 30 passed |
  | Targeted mutants (`.tmp/p4a/mutants.py`, copied tree, import origin asserted, focused tests only) | control 56 passed; 10 of 10 killed (M1-M10). The copy also needs the root `requirements*.txt` files that the served-evidence fixtures read |

  - Deselected as environment-limited: the Windows venv launcher child test, the capacity-one CLI listener test and the doctor environment test. Processor-dependent preflight tests skip in the worktree, because it has no `models/`.
  - Mutants, each run with one focused test:
    - M1 skips the reference digest check;
    - M2 removes the reference-count limit;
    - M3 drops the pre-review square references;
    - M4 removes the case `condition_count` check;
    - M5 removes the "reference frames rise" check;
    - M6 removes the weight-format refusal;
    - M7 skips the GGUF manifest-bundle check;
    - M8 removes the served package equality;
    - M9 removes the capability label check;
    - M10 skips the binding digest comparison.
- **Important changes and reasons:**
  - **No batching switch.** The service already gives each reference request a unique batch key and a per-worker reference slot (`editor_service.py:366-391`, unchanged), so a reference request never shares a micro-batch. No two-request reference batch stage was added.
  - **No served `position_budget`.** The base case and HTTP candidate already prove the counted reference request, so the served report does not repeat it.
  - **Schema versions.**
    - The served report moves to v7 and capacity-one to v4.
    - The TLS forms move to `..._v8_loopback_tls_v1` and `..._v5_loopback_tls_v1`.
    - The FLUX private HTTP report moves to 0.5.
    - The Qwen and FLUX base and service reports stay at 0.1, because their new required fields already refuse every earlier report.
  - **Unchanged.** The 2,048-token text cap and the prompt contract revision. Requests without references, and the GGUF paths, behave as before apart from the identity fields.
- **Problems, risks and remaining work:**
  - **Residual (D3).** Served Images Edit still refuses a materialized safetensors listener (`select_served_binding`). The binding's runtime label, the served runtime check and the Qwen prompt contract pin the WeeLLM GGUF runtime. D3 live and served safetensors qualification are `not_run`, because no reviewed safetensors package exists locally.
  - **Stale evidence.**
    - P4a itself stales 12 of the 13 `configs/dev.yaml` editor reports: the SDXL service-concurrency report (its scope hashes `editor_service.py` and `editor_process.py`) and the SDXL Images Edit route report (served schema v7); the FLUX.2 Klein base, service, private HTTP and Images Edit route reports; the Qwen-Image-2.1 base, service, private HTTP and Images Edit route reports; and the Qwen-Image-2.1 2048 capacity-one base and Images Edit route reports. It does not stale the SDXL base capability report, whose implementation digest covers only `editor_smoke.py` and `local_editor.py`, both unchanged; the stale inventory lists it for regeneration as a plan choice. (Corrected in the P3 follow-up; attempt 1 said all 13.)
    - The D2 Gemini reference report also becomes stale: `gemini_reference_smoke.py` itself changed, and its validator compares the recorded `implementation_sha256` with the current scope hash. A re-bind cannot make it current. It needs a budgeted `cloud_live` re-run within the user's Gemini call budget; user decision 114 schedules that two-reference experiment after the last hash-scope merge.
    - Until P4b rebinds them, the dev Qwen route refuses to serve without a current HTTP report.
  - **Risk.** N = 3 at 1536x1024 is unmeasured on the 8 GB GPU. P4b steps down to 2, then 1, if a reference edit thrashes. That is a profile change: `reference_hard_limit`, `reference_soft_limit`, `max_total_reference_pixels` and the route's `max_reference_images` together.
  - **Not run.** All GPU, live and provider work (P4b, D3 live, served safetensors), the full suite, and independent review.

### P3 review follow-up (attempt 1, 2026-10-02)

The PM triaged the Sol 6.1 and Opus 5.5 reviews (`.tmp/review/P4A_REVIEW_SOL61.md`, `.tmp/review/P4A_REVIEW_OPUS55.md`): no P0-P2 finding, and R1-R4 are P3. This follow-up fixes the whole list in one pass. It is not a new ladder attempt. One fresh cross-family reviewer checks only this delta.

| Fix | Change | Tracked tests | Mutants |
|---|---|---|---|
| R1 | `require_package_capability(resolved, settings, capabilities, package_identity)` receives the full `EditorPackageIdentity` of the validated evidence that minted the capability. `require_package_identity` compares it field by field with the configured package's recomputed identity; `require_served_labels` then checks the capability's backend, provider, model and revision labels. `editor_service_from_settings` and `editor_service_for_concurrency_qualification_from_settings` take `package_identity`, and the FLUX and Qwen service stages pass `base.package_identity`. SDXL passes none and refuses one. | `test_editor_safetensors.py::test_served_layout_requires_the_capability_of_its_own_package` (4 cases). A second package with equal labels but other transformer bytes is refused both ways. `None`, GGUF evidence or labels, and SDXL with an identity are refused, and `None` is refused before any manifest read. Also `test_default_service_factory_forwards_the_probe_and_package`, the Qwen service-stage tests (the forwarded identity is asserted), `test_editor_resource_admission.py` and `test_editor_service.py::test_flux_service_rejects_capacity_one_and_selector_mismatch`. | P1-P3 killed |
| R4 | `r1_cli_manifests._editor_max_image_pixels` (the selected `editor.local.max_image_pixels`) bounds the writer and `load_editor_live_smoke_manifest`. `_load_image_artifact` takes an explicit `pixel_bound`; the verify-replay importer keeps the correction bound. | `test_r1_cli_manifests.py::test_editor_manifest_is_bounded_by_the_selected_editor_not_correction` (4096x4096 accepted; 4097x4096 refused by the writer and the loader, although the dev correction bound admits it); `test_editor_manifest_writer_accepts_a_standalone_editor_profile` (`configs/services/editor-sdxl.example.yaml`, no correction block) | P4 killed |
| R2 | `load_profile` refuses an oversize profile from `os.fstat` on the open file before reading, then reads at most the limit plus one byte. | `test_evidence_checker_scripts.py::test_binding_checker_bounds_the_profile_read_by_its_size` | P5 killed |
| R3 | `collect_bindings` walks with an active-path cycle check, `MAX_PROFILE_DEPTH` 64 and `MAX_PROFILE_NODES` 1,000,000 (every alias use counts). A parser `RecursionError` becomes `BindingCheckError`. Every refusal exits 2 with a clear line. | `test_binding_checker_refuses_a_cyclic_alias` (mapping, sequence and root-anchor forms); `test_binding_checker_bounds_depth_and_alias_expansion` | P6 killed |
| F1 | `check_listener` validates the private HTTP report when the listener enables references (the `editor-serve` gate) or the route binds one. The script docstring and `scripts/README.md` now name the serve checks it skips. | `test_composition_checker_requires_the_http_report_when_references_are_enabled` (FLUX, Qwen and an unrouted listener); the dispatch test's doubles gained `reference_evaluation_enabled=False` | P7 killed |
| T1 | Test only | `test_qwen_prompt_preflight.py::test_registration_and_import_count_the_exact_reference_sizes`: registration and import record the exact header sizes; with a counter double that fits only square references, both refuse before the registry. It needs no processor, so it runs in the worktree. | MA and P8 (import) killed |
| T2 | Test only | `test_qwen21_qualification.py::test_position_budget_evidence_requires_the_sum_and_rope_limit` (8 cases); `test_http_runner_publishes_a_report_its_validator_accepts` gains unequal caller frames (refused) and a reference case with equal or fewer frames (refused) or 16 more (accepted) | MB and MC killed |
| T3 | Test only | `test_position_budgets_counts_with_the_real_admission_backend`: the real `_position_budgets`, with only `qwen21_editor._load_pinned_tokenizer` doubled. It checks counts 1 and 3, frames recomputed with `condition_frames`, and that a reference-disabled backend refuses. | none; MB covers the validator it builds |
| N1, D1, D2 | The exact stale list (12 of the 13 dev reports, not the SDXL base) and the D2 `cloud_live` re-run are now stated in this file, N052, `implementation-notes.md` and the handoff. The `configs/dev.yaml` comments, the brief's Scope and Interpretation, `docs/editors.md` and N052 now cite user decision 114 (2026-10-02). The comment bytes feed no compared digest: the served report only records `config_file_sha256`. | n/a | n/a |
| Audit | The rows for the D3 capability check (R1), `editor-live-smoke-manifest` (R4) and the checker bounds (R2, R3) are corrected. Rows for the F1 gate and the safetensors identity labels are added. | | |
| Renumber | The note moves from N051 to N052, because N051 is the D2 root-cause note on main. The file, title, ID, index row, `README.md`, `docs/editors.md`, `implementation-notes.md` and this file are updated. The PM merges the index. | | |

| Check | Result |
|---|---|
| `ruff check src tests scripts` | pass |
| `ruff format --check src tests scripts` | pass (383 files) |
| `flake8 src tests scripts` | pass |
| `mypy --platform win32` and `--platform linux` (`src`) | pass (154 files each) |
| Focused files: editor safetensors, service, service failure contracts, resource admission, concurrency smoke, editor smoke, FLUX service concurrency, Qwen qualification, Qwen preflight, package identity, CLI manifests, Sprint 4 CLI, managed service server, R1 local routes, WP12 service boundary, checker scripts | 421 passed, 14 skipped (the processor is absent in the worktree) |
| `test_editor_safetensors.py`, after the P2 test strengthening | 188 passed |
| Mutants (`.tmp/p4a2/mutants.py`: copied tree, import origin asserted, focused tests only, sequential) | control 20 passed; MA, MB, MC and P1-P8 killed. P2 first survived, because `require_package_identity` also refuses `None`. The test now asserts that a missing identity is refused before any manifest read, and the P2 replay was killed (control 4 passed). Results: `.tmp/p4a2/mutants-results.json` |

- **Mutants:** P1 skips the full-identity comparison; P2 accepts no identity; P3 skips the capability labels (M9's target was replaced); P4 bounds the writer by the correction service; P5 reads before the size check; P6 drops the cycle check; P7 turns the F1 `or` into `and`; P8 drops `support_request` at import.
- **not_run:** attempt-1 mutants M1-M8 and M10, whose targets did not change (M9's target was replaced and is covered by P1-P3); the full suite; GPU, live and provider work; the reviewers' probe suites, superseded by the tracked tests above.
- **Residual (non-blocking nit, unchanged):** if the writer's round-trip check fails, the exclusively created manifest stays on disk.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Qwen listener references enabled (`true`) | `editor.local_services.qwen-image.reference_evaluation_enabled` | `LocalEditorSettings` Qwen validation; the route and service must agree | `configs/dev.yaml`; the `qwen-image-2048` listener stays `false` | `test_qwen21_routes.py::test_dev_profile_defines_qwen_outside_the_production_order` (2048 keeps none); `test_images_edit_qualification.py::_qwen_instruction_only` runner tests (disabled path) | configurable |
| Reference hard and soft limit (3, 3) | `editor.local_services.qwen-image.reference_hard_limit` / `reference_soft_limit` | `LocalEditorSettings`; the route's `max_reference_images` must not exceed the managed bounds | `configs/dev.yaml` | Override N = 2 consumed: `test_qwen21_routes.py::test_qwen_route_overrides_are_consumed`. Failure: route 4 refused, `test_dev_qwen_reference_bounds_fail_closed` | configurable |
| `reference_overflow_mode` (`strict`) | `editor.local_services.qwen-image.reference_overflow_mode` | Literal enum | `configs/dev.yaml` (value unchanged) | Asserted in `test_dev_profile_defines_qwen_outside_the_production_order`; the existing served overflow case records `overflow_reference_count` | configurable |
| `max_total_reference_pixels` (4,718,592 = 3 x 1536 x 1024) | `editor.local_services.qwen-image.max_total_reference_pixels` | `LocalEditorSettings` positive bound | `configs/dev.yaml` | Override 2 x 1536 x 1024 consumed: `test_qwen_route_overrides_are_consumed` | configurable |
| `max_pixels_per_reference` (null) | `editor.local_services.qwen-image.max_pixels_per_reference` | Optional bound; Qwen resizes each reference itself | `configs/dev.yaml` (unchanged) | Asserted null in `test_dev_profile_defines_qwen_outside_the_production_order` | configurable |
| `worker_max_frame_bytes` (268,435,456) | `editor.local_services.qwen-image.worker_max_frame_bytes` | Must hold `minimum_reference_request_frame_bytes` (179,485,360) | `configs/dev.yaml` | Failure: 134,217,728 refused with "reference input batch", `test_dev_qwen_reference_bounds_fail_closed` | configurable |
| Service references enabled (`true`) | `editor.services.qwen-image.reference_evaluation_enabled` | Editor service settings | `configs/dev.yaml` | Asserted in `test_dev_profile_defines_qwen_outside_the_production_order`; disabled in `_qwen_instruction_only`; private route still refused, `test_reference_enabled_qwen_route_is_refused_for_correction` | configurable |
| Route `max_reference_images` (3) | `editor.openai_images_routes.qwen-image-images-edit.max_reference_images` | `OpenAIImagesEditorSettings`, bounded by the managed listener | `configs/dev.yaml` | Override 2 consumed: `test_qwen_route_overrides_are_consumed`. Failure: 4 refused, `test_dev_qwen_reference_bounds_fail_closed`. Exactly 3 planned: `test_the_dev_qwen_route_plans_exactly_its_three_references`. Budget limit: `test_qwen_prompt_preflight.py::test_qwen_route_budget_counts_every_ordered_reference` | configurable |
| Route `reference_max_pixels` (null) | `editor.openai_images_routes.qwen-image-images-edit.reference_max_pixels` | Refused for `qwen-image-2.1` | `configs/dev.yaml` (unchanged) | Failure: 1536 x 1024 refused with "unsupported for qwen-image-2.1", `test_dev_qwen_reference_bounds_fail_closed` | configurable |
| Pre-review reference size (`condition_resolution` square) | `qwen_prompt_contract.condition_resolution` (existing) | Existing contract validation | `configs/dev.yaml` (unchanged) | `test_qwen_route_budget_counts_every_ordered_reference` (squares at the double's 1024); override 768 consumed in `test_qwen_route_overrides_are_consumed` | configurable (existing) |
| Reference header bound at registration | `max_image_pixels` of the support request (existing) | Bounded header read | existing | `test_qwen_route_budget_counts_every_ordered_reference` (`640*320-1` refused) | configurable (existing) |
| Reference batching switch | none added | Pinned code proves no reference batch (`editor_service.py:366-391`) | none | n/a: no setting added | n/a |
| `position_budget` fields and validators | none | Pydantic report models | none | `test_qwen21_qualification.py::test_case_evidence_rejects_inconsistent_claims`, `test_report_models_reject_untruthful_claims`, `test_dev_base_runner_counts_the_three_references_in_the_position_budget`; mutants M4 and M5 | protocol-bound |
| `PACKAGE_IDENTITY_SCHEMA` `editor_package_identity_v1`; served v7; capacity-one v4; TLS `_v8_loopback_tls_v1` and `_v5_loopback_tls_v1`; FLUX private HTTP 0.5 | none | Literal schema fields | none | Schema assertions in `test_images_edit_qualification.py`, `test_images_edit_capacity_one_qualification.py`, `test_b3_tls_qualifier.py` and `test_flux2_private_http.py` | protocol-bound |
| GGUF package identity tuples (`FLUX2_GGUF_PACKAGE_ID` and the Qwen GGUF bundle) | `editor.local_services.*.model_package_id` and the `configs/artifacts` manifests | The config validates the same tuple; the manifest SHA-256 is recomputed | `configs/dev.yaml` | `test_editor_package_identity.py::test_configured_gguf_identity_fails_closed`, `test_a_gguf_identity_is_only_the_approved_bundle`, `test_evidence_must_name_the_configured_package`; mutants M6 and M7 | artifact-bound |
| `_MAX_ID` 128 (identity identifier length) | none | Report parser bound | none | `test_a_safetensors_identity_carries_only_its_adapter_labels` (a 129-character runtime revision is refused) | protocol-bound (parser limit) |
| D3 capability check (replaces `qualification_required`); corrected in the P3 follow-up (R1) | `editor.local_services.*.safetensors_package` or `transformer_artifact_manifest_path` (existing) | `require_package_capability(resolved, settings, capabilities, package_identity)`. The caller passes the full `editor_package_identity_v1` of the validated base report that minted the capability. It must equal the configured package's recomputed identity in every field (layout, weight format, manifest SHA-256s, key convention, transformer digest and runtime labels), and the capability must carry exactly that package's backend, provider, model and runtime labels. FLUX or Qwen without an identity, and SDXL with one, are `capability_mismatch`; an unverifiable configured package is `setup_required` | `configs/dev.yaml` (GGUF) | `test_editor_safetensors.py::test_served_layout_requires_the_capability_of_its_own_package` (two safetensors packages with equal labels but other transformer bytes are refused both ways; `None`, GGUF and SDXL-with-identity refused); `test_flux2_service_concurrency_smoke.py::test_default_service_factory_forwards_the_probe_and_package`; the Qwen service-stage tests assert the forwarded base identity; `test_editor_resource_admission.py`; `test_route_factories_admit_a_layout_only_through_its_route_evidence`; mutants P1-P3 (M9's target was replaced) | safety-bound |
| Served safetensors listener refusal | none | `select_served_binding` refuses it | none | `test_images_edit_qualification.py::test_binding_selection_refuses_a_keyed_or_unknown_listener` | safety-bound (residual) |
| `sdxl-service-qualification` arguments (`--project-root`, `--config` required, `--route-id`, `--base-report`, `--output-dir`, `--confirm-live`) | CLI | argparse; the route must be an SDXL route under its runtime; live needs `--confirm-live` | none | `test_sprint4_cli.py::test_sdxl_service_qualification_binds_the_sdxl_route_under_its_runtime` | configurable |
| `editor-live-smoke-manifest` arguments (`--project-root`, `--config` defaulting to `configs/dev.yaml` like `editor-live-smoke`, `--service-id`, `--source-image`, `--manifest`) | CLI | argparse; the service must be the selected managed SDXL service; the source and the manifest must lie under the configured output root; the writer enforces the selected editor's own `editor.local.max_image_bytes`; the writer and `load_editor_live_smoke_manifest` both enforce its `editor.local.max_image_pixels`; the loader verifies the descriptor's exact byte count and image hash (pixel bound corrected in the P3 follow-up, R4: attempt 1 used the correction service's pixel bound, which a standalone editor profile lacks); the file is created exclusively and re-loaded | `configs/dev.yaml`; `configs/services/editor-sdxl.example.yaml` (standalone) | `test_sprint4_cli.py::test_editor_live_smoke_manifest_command_reports_only_bound_digests`; `test_r1_cli_manifests.py::test_editor_manifest_writer_binds_the_source_and_round_trips` (outside-root refusal); `test_editor_manifest_is_bounded_by_the_selected_editor_not_correction` (4096x4096 accepted; 4097x4096 refused by the writer and the loader although the correction bound admits it); `test_editor_manifest_writer_accepts_a_standalone_editor_profile`; mutant P4 | configurable; the `smoke-source-<digest prefix>` image id is protocol-bound |
| Checker constants `PLACEHOLDER_SHA256` (64 zeros), `PASSING_STATES`, `_PATH_SUFFIX`, `_DIGEST_SUFFIX` | none | Script constants | none | `test_evidence_checker_scripts.py::test_binding_checker_reports_every_state`; mutant M10 | protocol-bound |
| Checker bounds, corrected in the P3 follow-up (R2, R3): `MAX_PROFILE_BYTES` (4 MiB, refused from the file size before any read; the read is capped at the limit plus one byte), `MAX_PROFILE_DEPTH` (64), `MAX_PROFILE_NODES` (1,000,000 visits, every alias use counted), a cyclic alias on the active path refused, a parser `RecursionError` mapped to exit 2, `_CHUNK_BYTES` (1 MiB), `_MAX_ERROR_CHARACTERS` (200) | none | Script constants; `BindingCheckError` exits 2 | none | `test_binding_checker_refuses_unreadable_profiles`; `test_binding_checker_bounds_the_profile_read_by_its_size` (no read when oversize; one read of limit + 1 when the size lies); `test_binding_checker_refuses_a_cyclic_alias` (mapping, sequence and root-anchor forms); `test_binding_checker_bounds_depth_and_alias_expansion` (63 levels pass, 64 refused, parser recursion refused, 11 visits pass and 10 refused, acyclic alias walked at each use); `test_composition_checker_reports_every_failure_and_refuses_another_source`; mutants P5, P6 | safety-bound (parser, walk and output bounds) |
| Composition checker HTTP gate (F1): validate the private HTTP report when the listener enables references or the route binds one | `editor.local_services.*.reference_evaluation_enabled`, `editor.services.*.http_evidence_path` (existing) | Same condition as `editor-serve` (`managed_service_server.py`), plus any bound report | `configs/dev.yaml` | `test_composition_checker_requires_the_http_report_when_references_are_enabled` (FLUX, Qwen and an unrouted listener); mutant P7 | configurable (existing settings) |
| Safetensors identity labels: package id `flux2-klein-4b-distilled` or `qwen-image-2.1` + `-safetensors-<snapshot or components>-v1` with `model_id == package_id`, quantization `bfloat16`, `SAFETENSORS_PROVIDER_ID`, `SAFETENSORS_RUNTIME_REVISION`, the pinned model revision, key convention `diffusers` (or `bfl_flux2` for FLUX components only) | none: derived from the selected `editor.local_services.*.safetensors_package` | `EditorPackageIdentity` refuses any other value; mirrors `editor_safetensors.package_model_id` and the D3 adapter labels | commented safetensors overrides in the example profiles | `test_editor_package_identity.py::test_a_safetensors_identity_carries_only_its_adapter_labels`; `test_served_layout_requires_the_capability_of_its_own_package` (asserts the adapter labels) | artifact-bound (the D3 adapter's fixed identity) |

## Handoff

- **Current status:** P4a attempt 1 was reviewed by Sol 6.1 and Opus 5.5 (no P0-P2). Its P3 follow-up is implemented and self-reviewed, and is ready for one fresh cross-family delta review. Nothing is committed. P4a stales 12 of the 13 dev editor reports (all but the SDXL base capability report) and the D2 Gemini reference report; P4b regenerates the 13 by plan.
- **What was already done:** Items 1-4, docs once, lint and type checks, focused groups 1 and 2, and the targeted mutants. The candidate hashes are in `.tmp/p4a/candidate-manifest.json`, and the handoff is `.tmp/p4a-final.md`. The P3 follow-up (R1-R4, F1, T1-T3, N1, D1, D2, the N052 renumber and the audit rows) is in its section above. Its candidate is `.tmp/p4a2/candidate-manifest.json`, chained to the attempt-1 manifest through `previous_manifest_sha256`, and its handoff is `.tmp/p4a2-final.md`.
- **What the next agent must do:**
  - Delta reviewer: verify the follow-up manifest hashes, then review only the files whose hashes differ from the attempt-1 manifest, in one pass with the coverage table. Run only those files' tests, sample the mutant results, and add at most 3 own mutants.
  - After acceptance, the PM integrates and runs the canonical suite once on main.
  - P4b then:
    - regenerates the 13 reports with the new CLIs;
    - runs `scripts/verify_evidence_bindings.py` and `scripts/check_evidence_composition.py` after every rebinding;
    - steps N down to 2, then 1, if a reference edit thrashes;
    - leaves the D2 Gemini report to its budgeted `cloud_live` re-run (user decision 114 schedules the two-reference experiment after the last hash-scope merge); a re-bind cannot make it current.
- **What must not be repeated:**
  - Re-deriving the P4 plan.
  - The truncation and no-batch research (N052).
  - Changing the prompt contract revision or the 2,048 cap.
  - Rerunning the author's whole focused groups or mutant runner after hash verification.
  - Downloading D3 artifacts.
