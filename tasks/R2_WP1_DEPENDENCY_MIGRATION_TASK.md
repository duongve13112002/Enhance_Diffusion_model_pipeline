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
- **What the next agent must do:** WP2 re-qualifies SDXL and SAM on the new stack.
- **What must not be repeated:** pending.
