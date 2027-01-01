> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP1 dependency migration (WeeLLM + Diffusers)

## Task brief

- **Task name:** R2-WP1-DEPENDENCY-MIGRATION.
- **Responsible role:** AI Engineer / DevOps (delegated implementer), PM review, independent QA afterwards.
- **Task difficulty and assigned model:** Hard. Host Claude Code, model Claude Opus 5.5 through the general-purpose agent with `model: opus` (planned definition `opus-implementer-xhigh`; not loaded in this PM session, see R2 decision 17).
- **Reasoning effort and reason:** planned `xhigh` because an unreleased Diffusers pin can silently break SDXL, FLUX and the CPU CI install. Constraint: this session cannot set per-agent effort; the agent inherits the session effort.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (the agent reads `.claude/skills/<name>/SKILL.md` first because preload is unavailable in this session).
- **Objective:** move the project editor runtime to an exact WeeLLM commit with current GGUF support and an exact Diffusers identity that exports the Qwen-Image-2.1 and `Flux2KleinInpaintPipeline` classes, without breaking SDXL, SAM, CPU CI or the rule that nothing is installed outside the project `.venv`.
- **Current status:** `IMPLEMENTING` once dispatched. WP0 baseline is recorded in `runs/r2-baseline/` (`pip-freeze.txt`, `gates.log`).
- **What was already done:** research in [N027](../docs/note/N027-configurable-editor-backends-flux-default.md) (WeeLLM latest `9ba38ac8f578` on 2026-09-24; project pins `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a`; WeeLLM's requirements list unpinned `diffusers @ git+https://github.com/huggingface/diffusers`, `transformers>=5.14.1`, `huggingface_hub>=1.32.0`, `torchao>=0.18.0`, `av`, `peft`; Diffusers 0.40.0 on PyPI lacks Qwen-Image-2.1 classes). Current `.venv`: Python 3.12.10, torch 2.14.0+cu130, diffusers 0.40.0, transformers 5.17.0, accelerate 1.15.0, gguf 0.19.0, huggingface-hub 1.31.0.
- **Scope and affected files:** `requirements.txt` (only if `huggingface-hub` must move), `requirements-editor.txt`, `requirements-flux-private-eval.txt`, `requirements-editor-windows-cu130.lock`, `requirements.lock` only if the foundation pin changes (document why), a new CI-install profile if needed, `.github/workflows/cpu-ci.yml` only if the CI install must change, `docs/dependencies-and-environments.md`, the Diffusers version gates in `src/image_correction/local_editor.py` (line ~398), `flux2_editor.py` (`_EXPECTED_DIFFUSERS_VERSION`), `editor_smoke.py` (`diffusers_version: Literal["0.40.0"]`), `flux2_smoke.py` (lines ~97 and ~1126), any other exact-version gate you find, `weellm_revision` values in every profile that has one, and tests for all of these. Do not change SAM behavior, WP3 license gates or WP4 Qwen-Image code.
- **Expected output:** exact pins with recorded SHA, date and reason; installed and `pip check`-clean `.venv`; version gates that bind the pinned identity; CPU CI still installable on Windows and Ubuntu; updated docs; evidence that SDXL, FLUX.2 Klein and Qwen-Image-2.1 classes import from the installed packages.
- **Acceptance criteria:** `pip check` passes; `python -m image_correction doctor --project-root . --config configs/dev.yaml` passes; the required classes import from the installed Diffusers (prove it with a command, not docs); full Windows suite with `--cov-fail-under=85` plus Flake8, Ruff check/format, strict mypy, compileall and the rule-sync check pass; the CI install commands still succeed locally in a throwaway project-local venv or you explain precisely why they cannot and what replaces them; rollback recipe recorded.
- **Constraints and security cautions:** install only with `.venv\Scripts\python.exe -m pip`, with `TEMP`, `TMP`, `PIP_CACHE_DIR` and any build/wheel directories under the project root (`.tmp`, `.cache/pip`, `wheelhouse/`, `build/`); never install globally or from an unpinned branch; no `.secrets/` access; no model download in this task; no runtime network access added to application code. Keep torch 2.14.0+cu130 unless a pinned dependency forces a change (then stop and report). Keep Transformers 5.17.0 unless WeeLLM or Diffusers forces a change (then stop and report, because SAM parity evidence binds it).
- **What must not be repeated:** installing unpinned `diffusers @ main`; claiming a class exists from documentation; reusing old SDXL/FLUX evidence as proof after the dependency change (it becomes stale; WP2/WP3 regenerate it).

### Configuration impact

- Dependency identities (not runtime settings, classified artifact-bound): exact WeeLLM commit, exact Diffusers identity (prefer a PyPI release if one now exports the needed classes; otherwise an exact git commit), exact `huggingface_hub`, `torchao`, `av`, `peft` versions.
- Runtime gates (artifact-bound constants): the Diffusers identity checks in the SDXL and FLUX adapters and in the smoke-report schemas. If the identity needs the Git commit, read it from the installed distribution metadata (`direct_url.json`) rather than trusting a version string.
- Profile field `weellm_revision` (and any other field that names the WeeLLM or Diffusers identity) in `configs/dev.yaml`, `configs/linux-h200.yaml`, every `configs/*.example.yaml` and ignored `configs/evaluation/*.local.yaml` that declare it. Each changed value needs a validation or failure test (wrong revision rejected).
- CI install profile: if the Diffusers pin cannot be installed with `--only-binary=:all:`, split a CI profile from the runtime profile and record why; tests must not silently lose coverage of the adapter gates.

## Instructions for the delegated agent

1. Read `CLAUDE.md`, `tasks/LESSONS_LEARNED.md`, `.claude/skills/config-audit/SKILL.md`, `.claude/skills/gpu-live-run/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`, this file, the R2 task and N027.
2. Research first, without changing `.venv`: current WeeLLM `main` commit and date (GitHub API through `gh api` is available), its `pyproject.toml`/requirements, every `from diffusers import ...` and `transformers` use in WeeLLM; Diffusers releases on PyPI after 0.40.0 and whether any exports the Qwen-Image-2.1 classes WeeLLM needs and `Flux2KleinInpaintPipeline`; otherwise choose the Diffusers commit WeeLLM was tested against or the newest commit that satisfies it. Check Windows cp312 wheel availability for `torchao`, `av`, `peft` and torchao compatibility with torch 2.14. Put any cloned or downloaded source only under `.cache/research/`.
3. Before the first change to `.venv`, confirm `runs/r2-baseline/gates.log` contains a line starting with `END`. If it does not, stop and report your research; the PM will resume you.
4. Install with exact pins; build any git wheel into `wheelhouse/` with project-local temp/build paths; `pip check`.
5. Update gates, profiles, requirement files, lock files, docs and tests. Run the acceptance gates.
6. Fill the Completion report, Configuration audit and Handoff below, and report to the PM with the `handoff-report` format. Do not commit or push.

## Completion report

- **Work completed:** The delegated implementer did the following (agent work under user delegation, 2026-09-25):
  - Pinned WeeLLM `df785ea5ed87b6bc3ef070e528ce1442157b9e35` (`main` at 2026-09-24T14:27:38Z) and Diffusers `0.41.0.dev0` at Git commit `e0118ade2f60234c41bacf40330a7e2f61108849` (2026-09-24T03:03:09Z). The PyPI latest release is still 0.40.0 and it lacks the Qwen-Image-2.1 classes.
  - Pinned `huggingface-hub==1.32.0`, the minimum both need, plus `torchao==0.18.0` and `av==18.1.0`, which WeeLLM requires.
  - Left `peft` uninstalled: it is not in WeeLLM package metadata or imports, only LoRA uses it, and the brief took it from N027's repository-requirements list.
  - Built the Git wheels into `wheelhouse/r2-wp1/` and installed them into `.venv` with project-local `TEMP`/`TMP`/`PIP_CACHE_DIR`.
  - Added `src/image_correction/runtime_pins.py` and wired it into the SDXL loader, the FLUX loader and both smoke identity captures.
  - Updated the runtime labels and report `Literal` values, `config.WEELLM_REVISION`, the three FLUX profiles, the requirement and lock files, the CPU CI editor install, the docs, N031, the note index, `implementation-notes.md` and `HANDOFF_STATUS.md`.
  - Added `tests/unit/test_runtime_pins.py` and extended `test_config.py`, `test_flux2_editor.py` and `test_editor_smoke_validation.py`.
- **Result and evidence:** The logs are under `runs/r2-wp1/`, which is ignored.
  - **Install:**
    - `08-pip-check.log` shows `pip check` reports "No broken requirements found".
    - `pip-freeze-after.txt` differs from `runs/r2-baseline/pip-freeze.txt` only by av, diffusers, huggingface_hub, torchao and weellm, plus the editable-install line.
    - Torch 2.14.0+cu130 and Transformers 5.17.0 are unchanged.
  - **Class proof:** a command, not documentation.
    - `09-verify-imports.json` imports the classes from the installed distributions and records their site-packages file paths:
      - `AutoPipelineForInpainting`, `StableDiffusionXLInpaintPipeline` and `Flux2KleinInpaintPipeline`;
      - `Flux2Transformer2DModel` and `QwenImage21Pipeline`;
      - `QwenImage21Transformer2DModel` and `AutoencoderKLQwenImage21`;
      - the WeeLLM streamers.
    - It also records the `__call__` signatures.
    - `10-flux-keymap-probe.json` is a header-only GGUF key-map probe with no model construction.
  - **Project `.venv` gates** (`13-gates.log`): Flake8 0, Ruff check 0, Ruff format check 0, strict mypy 0 (121 files), and pytest 2,716 passed, 17 skipped, 85.37% branch-aware coverage (fail-under 85; baseline 85.26%). Compileall 0, rule sync 0, `python -m image_correction doctor --project-root . --config configs/dev.yaml` 0, and `pip check` 0.
  - **CPU CI replica on Windows only** (`11-ci-replica.log`):
    - Setup: a copy of the tracked and new files, with that copy's own `<root>/.venv` created from base Python 3.12.10.
    - Install: CPU Torch 2.14.0+cpu from the PyTorch index, the dev profile, then the new editor command with `--no-cache-dir`, which cloned and built the commit.
    - Checks: `-e .`, `pip check`, the full suite, compileall and the rule sync. Pytest gave 2,715 passed, 18 skipped, 85.37%.
  - **Label check:** the old SDXL report `runs/sprint4-sdxl-live/qualification-v4/sdxl-editor-qualification.json` is now rejected by `SdxlQualificationReport` on `runtime_revision` and `runtime.diffusers_version`, as intended.
- **Important changes and reasons:**
  - The Diffusers identity is a Git commit, so its version string is ambiguous. The gate therefore reads `direct_url.json` and requires the imported module to be that distribution.
  - The runtime labels include both short SHAs, so every report produced on the old stack is stale by construction.
  - The FLUX tensor contract ID keeps its `diffusers-0.40.0` text because `transformer_flux2.py` is byte-identical between v0.40.0 and the pin. Renaming it would falsely imply a new tensor review.
  - CI adds `--no-build-isolation` to the editor install. pip applies `--only-binary=:all:` only to index candidates, and Diffusers has no `[build-system]` table, so isolation would fetch a floating setuptools.
  - `requirements.lock` changes only its `huggingface_hub` line, with a header note. A fresh dev resolution also drifts nine transitive packages (for example `filelock` 4.0.3), which is pre-existing and not re-locked (`12-dev-lock-venv.log`).
  - `requirements-editor-windows-cu130.lock` was checked entry by entry against the installed `.venv`, and it now also records the previously missing `gguf==0.19.0`.
- **Problems, risks and remaining work:**
  1. WeeLLM `df785ea5` maps BFL `time_in` directly to `time_guidance_embed`, a change from `0a60b4d`. The FLUX alias bridge in `flux2_editor.py` will therefore fail closed with `unsupported_runtime`, and WP3's "keep the time_in bridge" constraint no longer holds.
  2. The upstream SDXL-inpaint and FLUX-Klein-inpaint sources changed device placement for offloaded modules, so SDXL, SAM and FLUX live evidence is stale. WP2 and WP3 must regenerate it.
  3. torchao is now imported on any Diffusers pipeline access in the shared `.venv`, including SDXL. It extends the `torch.load` safe globals, logs "Unable to import `torchao` Tensor objects" and adds cold-start time.
  4. WeeLLM declares an unpinned `diffusers @ git+` dependency, so the private FLUX profile must be installed with `--no-deps`.
  5. `qwen21_artifacts.QWEN21_WEELLM_REVISION = "d833211e…"` (WP4, unused) is stale and was left unchanged, as the brief requires.
  6. `QwenImage21Pipeline.__call__` has no `mask_image`.
  7. Git wheel builds are not byte-reproducible (`f98a49c9…` vs `552b4884…` for the same commit), so the gate binds the commit, not a wheel hash.
  8. `not_run`: the Ubuntu CPU job, Linux wheel resolution for `av` and `torchao`, and any GPU, model-load or live test.
- **Rollback:** set `TEMP`, `TMP` and `PIP_CACHE_DIR` under the project root, then run:
  - `.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall diffusers==0.40.0 huggingface-hub==1.31.0`;
  - `.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall --no-build-isolation "weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@0a60b4d1335d4d79f11bc56d6c17d36be068dc5a"`;
  - `.venv\Scripts\python.exe -m pip uninstall -y torchao av`;
  - `.venv\Scripts\python.exe -m pip check`.

  Then restore the changed files from Git and compare `pip freeze --all` with `runs/r2-baseline/pip-freeze.txt`. The editable-install line is the only expected difference.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Diffusers runtime identity: version `0.41.0.dev0`, Git URL, commit `e0118ade…` | None (dependency identity). `runtime_pins.py` constants; `requirements-editor.txt` | `verify_pinned_diffusers` checks the version, PEP 610 `direct_url.json` (`vcs=git`, URL, `commit_id`, `requested_revision`) and the imported `__file__` | `requirements-editor.txt`; `requirements-editor-windows-cu130.lock` | `test_runtime_pins.py`: wrong version, empty or malformed `direct_url`, archive install, non-dict payload and `vcs_info`, fork URL, `hg`, v0.40.0 tag commit, later `main` commit, `requested_revision=main`, shadowed module, missing `__file__`, distribution not installed; installed-distribution check | artifact-bound |
| SDXL loader gate before `from_pretrained` | Gate in `local_editor.SdxlDiffusersBackend._load`; `SdxlBackendConfig` unchanged | Unpinned build gives `setup_required` and no loader call | `configs/dev.yaml` and other local SDXL profiles | `test_sdxl_loader_refuses_an_unpinned_diffusers_before_model_load`, `test_sdxl_loader_uses_the_verified_diffusers_offline` | artifact-bound |
| FLUX loader gate: WeeLLM version, then Diffusers pin, then WeeLLM provenance | `_load_pinned_weellm_pipeline`; `Flux2BackendConfig` unchanged | `unsupported_runtime` before model construction | FLUX profiles | `test_flux_loader_rejects_diffusers_that_is_not_the_pinned_commit`, `test_flux_loader_rejects_unpinned_weellm_before_model_construction` (version 0.2.0; old commit), `test_flux_loader_reaches_class_checks_only_after_all_pins_pass` | artifact-bound |
| WeeLLM revision `df785ea5ed87b6bc3ef070e528ce1442157b9e35` | `editor.local.weellm_revision` and `editor.local_services.<id>.weellm_revision`; source of truth `config.WEELLM_REVISION` | Must equal `WEELLM_REVISION` for a FLUX backend ("approved GGUF artifact bundle") | `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`; all other profiles, including `configs/evaluation/*.local.yaml`, are `null` | `test_config.py::test_flux_profiles_bind_only_the_approved_weellm_commit` (3 profiles × `0a60b4d…`, `df785ea5ed87`, `main`, `None`); `test_weellm_provenance_rejects_the_superseded_pre_r2_commit` | artifact-bound. The pre-existing field default `WEELLM_REVISION` is the only accepted identity, not a deployment choice |
| SDXL runtime label `diffusers-0.41.0.dev0-e0118ade2f60` and `SdxlRuntimeIdentity.diffusers_version` | Report schemas in `editor_smoke.py` and `editor_concurrency_smoke.py` | Pydantic `Literal` | SDXL evidence reports | `test_report_schemas_bind_exactly_the_pinned_labels`, `test_runtime_identity_rejects_a_diffusers_version_other_than_the_pin` (0.40.0, 0.41.0, 0.41.0.dev1, empty), `test_sdxl_smoke_identity_refuses_an_unpinned_diffusers` | artifact-bound |
| FLUX runtime labels `weellm-0.1.0-df785ea5ed87-diffusers-0.41.0.dev0-e0118ade2f60[-private-evaluation]` | `flux2_editor` constants and `Flux2PrivateEvaluationRuntimeRevision`; descriptor `AdapterBinding.runtime_revision` | Pydantic `Literal`; derived-label test | FLUX evidence reports | `test_flux_runtime_labels_bind_the_pinned_weellm_and_diffusers_commits`, `test_report_schemas_bind_exactly_the_pinned_labels`, `test_flux_smoke_identity_refuses_an_unpinned_diffusers` | artifact-bound |
| FLUX tensor contract ID `…diffusers-0.40.0-transformer-169-bfl-time-in-v1` (retained) | `editor_model_packages._FLUX2_TRANSFORMER_CONTRACT` | Existing inventory tests | n/a | Existing `test_editor_model_packages.py`; retained because `transformer_flux2.py` is byte-identical | artifact-bound (retained) |
| huggingface-hub 1.32.0, torchao 0.18.0, av 18.1.0 | `requirements.txt`, `requirements-flux-private-eval.txt`, lock files | `pip check` | Requirement and lock files | `08-pip-check.log`, the CI replica `pip check`, a lock-to-installed comparison with zero mismatches | artifact-bound |
| CPU CI editor install `--only-binary=:all: --no-build-isolation` | `.github/workflows/cpu-ci.yml` | pip exit code, then `pip check` | CI workflow | Windows replica with `--no-cache-dir` (clone and build) passed; Ubuntu `not_run` | protocol-bound (build procedure) |
| WeeLLM provenance: exact source URL `https://github.com/Jit-Roy/WeeLLM` and the imported module's location (PM fix after QA) | `flux2_editor._verify_weellm_provenance` and `_load_pinned_weellm_pipeline`; shared `runtime_pins.normalized_source_url` and `module_is_from_distribution` | Exact normalized URL match (substring match removed); imported `weellm.__file__` must be the distribution's own `weellm/__init__.py` | FLUX profiles | `test_weellm_provenance_requires_the_exact_source_url` (lookalike host, `-x` suffix, fork, ssh), `test_flux_loader_rejects_weellm_imported_from_outside_its_distribution` | artifact-bound |
| FLUX `time_in` bridge fails closed on WeeLLM `df785ea5`, which already emits `time_guidance_embed` names | `flux2_editor._load_flux2_klein_gguf_aliases` (no setting) | `unsupported_runtime` ("exactly cover"); no tensor read or apply | FLUX profiles | `test_flux2_gguf_alias_bridge_fails_closed_when_weellm_emits_target_names` | protocol-bound (checks an upstream key map); WP3 re-qualifies |

No new user-controlled setting was added. The changed literals are artifact identities or fail-closed error messages.

### Independent QA (agent review under user delegation, 2026-09-25)

- **Reviewer:** Claude Opus 5.5, a general-purpose agent separate from the implementer (planned definition `opus-qa-high`; per-agent effort not settable in this session).
- **Verdict:** approve with fixes; no blocker. The reviewer confirmed:
  - both pins upstream and in `.venv`;
  - the lock files against `pip freeze`;
  - Linux wheels for `av` and `torchao`;
  - the CI order on both OSes (`setuptools==84.0.0` is installed before the `--no-build-isolation` step, and `git` is present);
  - the `runtime_pins` refusal cases;
  - that every Diffusers import site gates before model construction.
- **PM fixes applied:**
  1. A test proves that the FLUX `time_in` bridge fails closed on WeeLLM `df785ea5`.
  2. The WeeLLM provenance check uses an exact URL match (the substring check accepted lookalike hosts and forks) and checks where the imported module came from.
  3. N031 and `docs/dependencies-and-environments.md` state that installing a built wheel file is refused by design.
  4. The stale `QWEN21_WEELLM_REVISION` is marked superseded.
  5. The installed-distribution test also checks the imported module location.
  6. One more `runs/` leak in `test_r1_cli_manifests.py` is fixed.
- **Notes not acted on:**
  - CI does not pin pip.
  - `RECORD` hash verification is optional hardening.
  - The CI Diffusers build adds about 150 s.
- **PM gates after the fixes (Windows):**
  - Ruff check and format, Flake8, strict mypy (121 files), compileall, rule sync and `pip check` all pass.
  - Full suite: 2,722 passed, 17 skipped, with `--cov-fail-under=85` passing.
  - `test_editor_service.py::test_multi_device_dynamic_workers_overlap_uneven_jobs[2]` failed once, in a run stopped with `-x`, and passed 3 of 3 alone and in the full run. It is a timing-sensitive test to watch (see lessons learned).

## Handoff

- **Current status:** `REVIEWING`. The WP1 implementation is complete in the working tree, not committed, awaiting PM review and independent QA. All Windows acceptance gates pass. Ubuntu CI is `not_run`.
- **What was already done:**
  - The exact WeeLLM and Diffusers pins are installed and `pip check` is clean.
  - The runtime pin gate is wired into the SDXL and FLUX loaders and the smoke identities.
  - The profiles, requirement and lock files, CI command, docs, N031, `implementation-notes.md` and `HANDOFF_STATUS.md` are updated.
  - Class-import proof, a CI replica, gate logs and a rollback recipe are in `runs/r2-wp1/` and above.
- **What the next agent must do:**
  - WP2 re-qualifies SDXL and SAM on the new stack. Expect torchao import noise at cold start.
  - WP3 re-qualifies FLUX.2 Klein on WeeLLM `df785ea5`: the `time_in` alias bridge fails closed because WeeLLM now emits `time_guidance_embed` directly.
  - WP4 re-derives `QWEN21_WEELLM_REVISION` and accounts for `QwenImage21Pipeline` having no `mask_image`.
  - The PM commits, pushes and confirms the Ubuntu CI job.
- **What must not be repeated:**
  - Do not install unpinned `diffusers @ main`, or WeeLLM with dependency resolution; use `--no-deps`.
  - Do not trust a plain `pip install` to move a same-version VCS pin; use `--force-reinstall --no-deps` and read `direct_url.json` back.
  - Do not reuse the old SDXL, SAM or FLUX reports.
  - Do not re-research the pins; see N031.
  - Do not replicate CI with a venv outside `<root>/.venv`, because the CLI and SAM worker tests require that prefix.
