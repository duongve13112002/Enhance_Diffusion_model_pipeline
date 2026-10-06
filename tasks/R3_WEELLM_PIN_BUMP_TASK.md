# R3 WeeLLM pin bump to f9330d1 (user decision 158)

## Task brief

- **Task name:** R3-WEELLM-BUMP. **Role:** AI Engineer and DevOps.
- **Assignment:** Claude Code, Opus 5.5, `opus-implementer-xhigh`. Tier 3, attempt 1, Claude-only mode (Codex is unavailable until 2026-10-10).
- **Difficulty and effort:** hard. Effort xhigh: the pin is bound into the provenance gates, the profile validators, the report `Literal`s and the evidence hash scopes, so a mistake silently breaks the qualified FLUX.2 Klein and Qwen-Image-2.1 routes.
- **Skills:** `config-audit`, `handoff-report`.
- **Branch and worktree:** `r3-weellm-bump-20261006` at `.tmp/worktrees/r3-weellm-bump`, base `91177c5`.
- **User decision 158 (2026-10-06):**
  - R2 keeps `de0fa799329d24448fbdad65fcea57eaa6d653ba`. R3 moves to upstream `main` HEAD `f9330d1` (2026-10-01, "Implementing Auto Lora downloading logic From huggingface"); resolve and record the full 40-character SHA.
  - Installing `triton-windows` into the project `.venv` is approved, because WeeLLM now declares `triton-windows; sys_platform == 'win32'` and `triton; sys_platform == 'linux'`.
  - After the bump, FLUX Klein and Qwen-Image-2.1 are requalified on the GPU in the R3 batch.
- **Precedent:** [R2_WEELLM_PIN_BUMP_TASK.md](R2_WEELLM_PIN_BUMP_TASK.md) (decision 39). Reuse its site list, its rulings and its "must not be repeated" items. [N031](../docs/note/N031-r2-editor-runtime-pins.md) and its decision-39 addendum.
- **Current status:** PLANNING.

### Two phases (the shared `.venv` constraint)

Other agents are running tests from the shared canonical `.venv`, and `main` still binds `de0fa799` at runtime through the PEP 610 provenance gates (`runtime_pins.py`, `flux2_editor._verify_weellm_provenance`, `images_edit_served_evidence.py:638`). The installed package therefore must NOT change during this task.

- **Phase 1 (this attempt, CPU, no install).**
  - Research.
  - Source changes, profiles, tests and docs in the worktree.
  - The exact install commands, written as a script under `scripts/` or the task file. The PM runs them later.
  - Tests that do not need the new installed distribution.
  - Mark tests that read the installed distribution as `not_run (phase 2)`.
- **Phase 2 (PM, at the R3 batch integration, after the user-approved install):**
  - Install WeeLLM `f9330d1` with `--no-deps --no-build-isolation --force-reinstall`, plus a pinned `triton-windows`.
  - Read `direct_url.json` back, record the wheel SHA-256, and run `pip check`.
  - Run the phase-2 tests and the header-only closure checks, then the GPU requalification.

### Research required before code (the research gate)

Record a `Research evidence` table (source and commit, raw or summary, finding, class) before the first code change. Read the upstream source raw at both commits from a project-local clone under `<worktree>/.tmp/weellm-src/`; set git and any caches inside the project. The PM's comparison is `gh api repos/Jit-Roy/WeeLLM/compare/de0fa799...main`: ahead 17, behind 0, 23 files. The PM saved it at `.tmp/weellm-compare.json` in the main checkout (read-only).

1. **GGUF keymaps (highest risk).** `qwen21_component_mapping.py:330` imports `weellm.io.ggufs.keymaps`. Upstream refactored `keymaps/__init__.py` (+125 −101), added `keymaps/transformers/qwen_image.py`, and made `LongCatKeyMap` return tuples.
   - Prove whether every symbol, signature and return shape our Qwen-Image-2.1 mapping and the FLUX `Flux2KeyMap` path use is unchanged.
   - Check whether the new `qwen_image` keymap changes which map is selected for our artifacts.
   - Also check the changes to `gguf_dequant.py` and `gguf_seek.py`.
2. **Memory and offload.**
   - `weellm/io/memory.py`: `evict_module` no longer moves buffers to meta.
   - `qwen2_5_vl_for_conditional_generation.py`: the edit model no longer calls `_offload_visual_after_forward()`. Is this the text encoder that our Qwen-Image-2.1 route loads?
   - `weebasepipeline.py`: the VAE-decode defrag resets `_resident_loaded`, and pre-Ampere GPUs now disable flash SDP instead of xformers. Read the dev GPU compute capability from existing evidence; do not run a GPU.
   - Our code reads `_weellm_streamer` (`flux2_editor.py:437, 875`; `qwen21_editor.py:515, 1043, 1094, 1110`). Determine the expected VRAM and RAM effect on the 8 GB dev profile and on our lifecycle and shutdown code. State which resource-envelope evidence must be remeasured.
3. **LoRA.** `from_pretrained` pops `lora_weights` and `lora_scale` and may call `hf_hub_download` into the global HF cache.
   - Prove that our call sites never pass these keys.
   - Decide whether a guard test is needed to keep the global cache untouched.
4. **Dependencies.**
   - `huggingface_hub>=1.32.0,<2.0.0` (we pin 1.32.0).
   - `triton-windows` and `triton`: pick a `triton-windows` version compatible with torch `2.14.0+cu130` from the project's PyPI metadata, by reading only, without installing.
   - Check whether `torch` on Linux already brings `triton`.
   - Record whether the FLUX and Qwen paths import triton at all.
5. **Install mechanics.** Can a clean runner build `f9330d1`? Is the pip wheel cache key different? Does the Dockerfile, which installs `requirements-flux-private-eval.txt`, need a triton line?

If the upstream diff changes behaviour the project depends on in a way that cannot be handled by a pin, a guard or a documented requalification, stop and report instead of adapting.

### Scope (phase 1)

- Update every pin and label site from the R2 precedent:
  - `config.WEELLM_REVISION` and the runtime-label validator;
  - `requirements-flux-private-eval.txt`, with a pinned triton line using platform markers;
  - the FLUX and Qwen runtime-label `Literal`s;
  - `editor_model_packages.py`;
  - `configs/dev.yaml` and every tracked example profile that names the revision.
- Ignored local profiles: write a backup-first patch script for the PM. Do not run it on files outside the worktree.
- Tests:
  - `tests/unit/test_weellm_runtime_pin.py` must reject `de0fa799` as superseded;
  - restoring the old pin at any site fails a test;
  - a non-`weellm:` label still loads.
- Docs:
  - an N031 addendum (decision 158) with the research findings and the stale-evidence list;
  - `docs/dependencies-and-environments.md`;
  - the Dockerfile comment, if needed.
- Never edit `runs/`. List exactly which bound evidence becomes stale, using the composition and binding checkers in a read-only dry analysis. Classify each item as must-requalify on GPU or CPU-rebindable.

### Configuration impact

- The WeeLLM commit and the triton pin are artifact-bound dependency identities, not operator settings.
- Profile fields that carry `weellm_revision` or `weellm:` runtime labels: `src/image_correction/config.py` schema; `configs/dev.yaml`, `configs/linux-h200.yaml` and the example profiles under `configs/`.
- No new user setting is expected. If the research shows that one is needed (for example an attention backend switch on pre-Ampere GPUs), it must be validated, appear in every profile, have an override test, and be reported in the handoff.

### Acceptance criteria

1. The Research evidence table covers questions 1-5, with commit-pinned raw reads for every claim about code we call.
2. Delta tests pass in the worktree (at most `-n 2`); the phase-2 tests are listed precisely.
3. flake8, ruff check, ruff format --check and mypy are clean on the CI scope.
4. 3-10 targeted mutants on the changed pin and gate lines are killed, run on a copy with `-o pythonpath=<copy>/src` and an import-origin assertion.
5. Handoff contents:
   - the phase-2 command script;
   - the stale-evidence list;
   - the Configuration audit with literal classes;
   - the not_run items;
   - the four labels.

### Constraints and security cautions

- **Workspace and environment.**
  - Work only in this worktree. The main checkout and other worktrees are read-only.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Run pytest with `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider`, and `--basetemp` with TEMP/TMP under `<worktree>/.tmp/`.
- **Forbidden actions.**
  - No pip install, uninstall or download into `.venv`.
  - No GPU, model calls or commits.
  - Never run the full suite.
  - Network is allowed only for a read-only `git clone` or `fetch` of `https://github.com/Jit-Roy/WeeLLM` and read-only PyPI metadata, with every cache kept inside `<worktree>/.tmp/`.
- **Secrets.** Never open, list or print `.secrets/`.
- **Processes.** Do not kill processes you did not start.

### Handoff

Append "Attempt 1" here, then delete your `.tmp/` scratch except the small reports you cite.

### What must not be repeated

- A plain reinstall that leaves `direct_url.json` at the old commit.
- Treating a cached wheel as proof that a clean runner can build the commit.
- Reusing `de0fa799` live evidence as proof for `f9330d1`.
