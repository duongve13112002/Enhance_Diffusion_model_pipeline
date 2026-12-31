> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WeeLLM pin bump to de0fa799329d (user decision 39)

## Task brief

- **Task name:** R2-WEELLM-PIN-BUMP (user decision 39).
- **Responsible role:** AI Engineer / DevOps (delegated implementer). The PM reviews and owns Git delivery.
- **Task difficulty and assigned model:** Hard. Host Claude Code, model Claude Opus 5.5, agent definition `opus-implementer-xhigh`.
- **Reasoning effort and reason:** `xhigh`. A dependency pin that is bound into report schemas, evidence hash scopes and profile validators can silently break qualified FLUX.2 Klein and Qwen-Image-2.1 routes and their bound evidence.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** move the WeeLLM pin from `df785ea5ed87b6bc3ef070e528ce1442157b9e35` (R2 WP1) to upstream `main` at `de0fa799329d24448fbdad65fcea57eaa6d653ba`, the user's decision 39 of 2026-09-26.
- **Current status at dispatch:** base commit `b2b640e` on `main`, clean tree. The PM recorded that upstream is five commits ahead, touching only the MiniMax H3 video code, `weellm/io/utils.py::resolve_model_path` and the README.
- **What was already done:** R2 WP1 pinned `df785ea5` ([N031](../docs/note/N031-r2-editor-runtime-pins.md)). WP3 and WP4 qualified FLUX.2 Klein and Qwen-Image-2.1 live on it ([N033](../docs/note/N033-qwen21-weellm-runtime-closure.md)).
- **Scope and affected files:**
  1. Verify the upstream diff and confirm that nothing the project uses changed: `Flux2KeyMap`, the Qwen-Image-2.1 GGUF key map and ConvRot, the Qwen3-VL text streamer, `WeeImageToImagePipeline` and the VRAM/RAM budgets. Check whether `resolve_model_path` is reachable. Record the findings as an N031 addendum.
  2. Install into `.venv` only, with every cache, temporary, build and wheel path (and the pip build tracker) under the project. Use `--no-deps --no-build-isolation --force-reinstall`, read `direct_url.json` back, record the new wheel SHA-256 and run `pip check`.
  3. Update every pin and label:
     - `requirements-flux-private-eval.txt`;
     - `config.WEELLM_REVISION` and the provenance fail-closed gate;
     - the `flux2_editor` label and `Literal`;
     - `editor_model_packages.py:609`;
     - `configs/dev.yaml` (four sites) and the four example profiles;
     - the ten ignored local profiles, patched by a script with a backup;
     - the tests.

     Also re-derive or remove `QWEN21_WEELLM_REVISION`, with a test, and update the docs. Never edit `runs/`; state which evidence becomes stale or unparseable.
  4. Run CPU-only checks: an import smoke, the pinned-source tests, and the header-only FLUX 169-tensor and Qwen-Image-2.1 closure checks.
- **Expected output:**
  - the pinned, installed and `pip check`-clean `.venv`;
  - updated pins, labels, profiles, tests and docs;
  - this task record with the Configuration audit;
  - a `handoff-report`.
- **Acceptance criteria:**
  - full CPU pytest with coverage of at least 86.77%, with `TEMP`/`TMP` under `.tmp`;
  - Ruff check, Ruff format check, Flake8 and mypy clean;
  - all profiles load: 26 tracked and 10 local;
  - `git diff --check` clean, no CR in changed files, and `AGENTS.md` and `CLAUDE.md` byte-identical;
  - the `runs/` entry count unchanged at 162;
  - restoring the old pin at a site must fail a test.
- **Constraints and security cautions:**
  - Do not commit or push. Use PowerShell. Use no heredocs, here-strings or `sed -i`; write patch scripts under `.tmp/weellm-bump/`.
  - Never read `.secrets/`. Install nothing globally and keep every cache inside the project.
  - No GPU compute, no model downloads, no paid calls.
  - Do not touch another project's processes, and stop anything you start.
  - If the upstream diff changes behavior the project depends on, stop and report instead of adapting.
- **What must not be repeated:** a plain reinstall that leaves `direct_url.json` at the old commit; treating a cached wheel as proof that a clean runner can build the commit; reusing `df785ea5` live evidence as proof for `de0fa799`.
- **PM rulings on the first handoff** (2026-09-26, PM decisions pending user review, fail-closed away policy):
  - **Finding 2:** add a load-time rule to profile validation. Any route whose `runtime_revision` uses the `weellm:` prefix must name exactly `config.WEELLM_REVISION` or be refused with a clear error. Other runtime prefixes are unaffected. Add failure tests (the old `df785ea5` label, a malformed or short label) and a test that a non-`weellm:` label still loads. Confirm that all 36 profiles load; update any local profile that carries an old label by script, with a backup. Add a Configuration audit row and a mutant check.
  - **Finding 5:** make the header comment of `requirements-flux-private-eval.txt` match user decision 2, quoted accurately, with the WeeLLM line byte-identical. The WP12-C agent is making `deploy/docker/editor.Dockerfile` install this file, so it must stay installable exactly as it is.
- **QA verdict on the second handoff** (2026-09-26, "APPROVE WITH FIXES"; do not commit):
  - **Mutant rule** (now in `tasks/LESSONS_LEARNED.md`): never mutate tracked files in place. Run mutants on a copy under `.tmp/`, pass `-o pythonpath=<forward-slash path to the copy's src>`, and include an import-origin assertion.
  - **P3-1:** the docs said the MiniMax VAE module is never imported, but `weellm/__init__.py:105` imports it. Reword: the package imports it, but the decode path that sets `torch._dynamo.config.suppress_errors` is never called.
  - **P3-2:** `docs/dependencies-and-environments.md` still called the profile private-evaluation because of the missing license text. Make it consistent. Fix the same stale comment in `deploy/docker/editor.Dockerfile` (that comment only; WP12-C owns the file), then run `tests/unit/test_wp12c_docker_compose.py`.
  - **P3-3:** the `commit_id` refusal in `flux2_editor._verify_weellm_provenance` was not proven, because `FakeDistribution` always set `requested_revision` equal to the commit. Add a case with `requested_revision` null or absent and a superseded `commit_id`, show that it is refused, mutant-check it on an isolated copy, and correct audit row 2 if needed.
  - **Gates:** the affected test files, the full CPU suite at 86.77% or more, Ruff check and format, Flake8, `git diff --check` and LF.

### Configuration impact

- WeeLLM Git commit: `config.WEELLM_REVISION`, the PEP 610 provenance gate in `flux2_editor._verify_weellm_provenance`, which the Qwen-Image-2.1 loader reuses, and `requirements-flux-private-eval.txt`. This is an artifact-bound pinned dependency identity, not an operator setting.
- Runtime labels derived from it: `FLUX2_RUNTIME_REVISION` and the `Flux2RuntimeRevision` report `Literal`, the `QWEN21_RUNTIME_REVISION` alias, and the FLUX descriptor label in `editor_model_packages.py`. Artifact-bound.
- Profile fields, schema in `src/image_correction/config.py`:
  - `weellm_revision` in the FLUX (`flux2_klein_native_mask`) and Qwen-Image-2.1 (`qwen_image_2_1`) editor blocks, in `configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml` and the ten ignored `configs/evaluation/*.local.yaml`;
  - the served Images Edit route labels `runtime_revision: weellm:<commit>` in `configs/dev.yaml`.

  These are artifact-bound. No new operator setting is added, and each needs a failure test proving that `df785ea5` is refused.
- After the finding 2 ruling: a load-time rule on `OpenAIImagesEditorSettings.runtime_revision` (`editor.openai_images` and `editor.openai_images_routes.*`) and on `EditorServiceSelectionSettings.expected_runtime_revision` (`editor.services.*`). The rule uses the protocol-bound prefix constant `config.WEELLM_RUNTIME_LABEL_PREFIX` and the artifact-bound `config.WEELLM_REVISION`.
  - Profiles checked: every tracked profile and the ten local profiles.
  - Only `configs/dev.yaml` carries `weellm:` labels, and both are already current, so no profile value changed.
  - No new operator setting.

## Completion report

- **Work completed** (agent work under user delegation, 2026-09-26):
  - **Upstream verification.** `gh api repos/Jit-Roy/WeeLLM/compare/df785ea5ed87…main` returned `status=ahead`, five commits ahead and none behind (`e32c669f`, `1df39477`, `0a1b0aef`, `d23cfb06`, `de0fa799`, all from 2026-09-25).
    - Snapshots of the installed distribution before and after (`.tmp/weellm-bump/installed-diff.json`) show 88 files each: 85 byte-identical, three changed, none added or removed. The version (0.1.0) and `Requires-Dist` are identical.
    - Every project-used module is byte-identical: the key maps, the GGUF seeker and dequantizer, ConvRot `comfy_dequant.py`, the safetensors seekers, `memory.py`, the streamers, `WeeImageToImagePipeline` and `WeeBasePipeline`.
    - The `resolve_model_path` change (`len(value) == 2` to `>= 2`) runs only after a Hub `snapshot_download`. The project passes an existing verified local directory with the offline variables set, so the function returns earlier.
    - The MiniMax H3 VAE now sets the process-global `torch._dynamo.config.suppress_errors = True` inside `AutoencoderKLMiniMaxH3Streamer._stream_decode`. The package imports that module whenever `weellm` is imported (`weellm/__init__.py:105`), but the project never calls the decode path that sets the flag. An import smoke that imports `weellm` showed the flag still `False`. The first handoff wrongly said the module is never imported; QA P3-1 corrected this.
    - No behavior the project depends on changed, so no adapter was changed.
  - **Install.**
    - The wheel was built with `pip wheel --no-deps --no-build-isolation` into `wheelhouse/r2-weellm-de0fa799/`: `weellm-0.1.0-py3-none-any.whl`, 230,877 bytes, SHA-256 `2d6b38e241d42a04b523feecadcb575d35ea12565bb1fa397eeced6d0632eaa3`. It replaces the WP1 wheel `3db1ef5a…f656`.
    - It was installed with `pip install --no-deps --force-reinstall --no-build-isolation "weellm @ git+…@de0fa799…"`. `TEMP`, `TMP`, `TMPDIR`, `PIP_CACHE_DIR` and `PIP_BUILD_TRACKER` were all under the project.
    - `direct_url.json` reads back as `git`, `https://github.com/Jit-Roy/WeeLLM.git`, with `commit_id` and `requested_revision` both `de0fa799…`.
    - `pip check` reports "No broken requirements found".
  - **Pins and labels.**
    - `requirements-flux-private-eval.txt` and `config.WEELLM_REVISION`.
    - `FLUX2_RUNTIME_REVISION` and `Flux2RuntimeRevision`, now `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`. `QWEN21_RUNTIME_REVISION` follows through its alias.
    - The FLUX descriptor label at `editor_model_packages.py:609`. The brief called it the Qwen-Image-2.1 label; it is the FLUX Klein descriptor.
    - `configs/dev.yaml`: two Images Edit route labels and two local-service `weellm_revision` values.
    - One `weellm_revision` in each of the four examples. The FLUX and Qwen examples repeat it through a YAML alias.
    - The ten ignored local profiles, two sites each, patched by `.tmp/weellm-bump/patch_local_profiles.py`. Backups are in `.tmp/weellm-bump/local-backup/`.
  - **`QWEN21_WEELLM_REVISION`.** It was already removed by R2 WP4 (commit `cfca8a0`). `test_qwen_image_route_has_no_separate_weellm_revision` now guards that removal and the shared provenance gate, and rejects any superseded full commit in `src/image_correction`.
  - **Tests.**
    - New module `tests/unit/test_weellm_runtime_pin.py` (13 tests).
    - `tests/unit/test_config.py`: `_REFUSED_WEELLM_REVISIONS` now includes `df785ea5`, an abbreviated current commit, a branch name and `None`. The FLUX guard gained the dev profile, and a Qwen-Image-2.1 guard was added.
    - `tests/unit/test_flux2_editor.py`: every superseded commit is refused by the provenance gate and by the loader.
    - `tests/unit/test_runtime_pins.py`: the pin assertion.
  - **Docs.**
    - The N031 addendum and its revised current-state statements, and the N031 index row.
    - `docs/dependencies-and-environments.md`, `docs/editors.md` and `HANDOFF_STATUS.md`.
    - A new `implementation-notes.md` entry, plus the resolved-note fix to the WP1 entry.
    - A `tasks/LESSONS_LEARNED.md` entry on `CUDA_VISIBLE_DEVICES` and the CPU suite.
  - **PM rulings, after the first handoff.**
    - **Finding 2.** `src/image_correction/config.py` adds `WEELLM_RUNTIME_LABEL_PREFIX` and `validate_weellm_runtime_label`, called from `OpenAIImagesEditorSettings.validate_endpoint_and_bounds` and from a new `EditorServiceSelectionSettings.bind_weellm_runtime_label` field validator on `expected_runtime_revision`.
      - Only `configs/dev.yaml` carries `weellm:` labels, and both are current. No tracked or local profile needed a scripted update, so no backup was made.
      - `tests/unit/test_weellm_runtime_pin.py` grew to 45 tests.
      - Docs: the N031 addendum paragraph, the `configs/README.md` identity rule and the `implementation-notes.md` decision.
    - **Finding 5.** The header of `requirements-flux-private-eval.txt` quotes R2 user decision 2 verbatim from `tasks/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md`, which `tasks/STATUS.md` records unnumbered as "WeeLLM accepted as MIT".
      - It states that the pinned commit still has no LICENSE file: the `de0fa799` tree root has `.gitignore`, `README.md`, `main.py`, `pyproject.toml` and `requirements.txt`. It also states that the loaders refuse an installed WeeLLM whose metadata does not declare MIT.
      - Patched by `.tmp/weellm-bump/patch_requirements_header.py`, with a backup in `.tmp/weellm-bump/requirements-flux-private-eval.txt.before-header`.
      - The script asserted that every non-comment line is byte-identical. pip's offline parser (`parse_requirements_check.py`) reads the same eight requirements, with the WeeLLM line unchanged.
  - **QA fixes, after the second handoff.**
    - **P3-1.** The N031 addendum, the `implementation-notes.md` entry and the verification bullet above now say that the package imports the MiniMax VAE module (`weellm/__init__.py:105`), but the project never calls `AutoencoderKLMiniMaxH3Streamer._stream_decode`, which sets the flag.
    - **P3-2.** `docs/dependencies-and-environments.md` (Sprint 5 paragraph) now says that Sprint 5 treated the profile as private evaluation and that the file keeps that name. It then quotes R2 user decision 2, notes that `de0fa799` still has no LICENSE file, and says the loaders refuse metadata that does not declare MIT.
      - In `deploy/docker/editor.Dockerfile`, only the WeeLLM license comment (old lines 57-60) was replaced with the same statement. No instruction changed.
      - The file's SHA-256 went from `fd82839a…2833` (5,005 bytes) to `fbad6bdd…aa04` (5,047 bytes), LF.
    - **P3-3.** In `tests/unit/test_flux2_editor.py`, `FakeDistribution` takes a `requested_revision` argument:
      - it repeats the commit by default, as before;
      - `REQUESTED_ABSENT` leaves the key out;
      - any other value, including `None`, is written as given.

      Two tests were added:
      - `test_weellm_provenance_refuses_a_superseded_commit_id_on_its_own`: `0a60b4d1…` and `df785ea5…`, each with `requested_revision` absent, null or equal to the current commit. The same `requested_revision` beside the approved commit is accepted, so only the `commit_id` check can refuse.
      - `test_weellm_provenance_refuses_another_requested_revision_on_its_own`: the approved `commit_id` with `requested_revision` set to either superseded commit, `main` or the abbreviated `de0fa799329d`.

      No runtime code changed.
    - **Mutants on an isolated copy.** `.tmp/weellm-bump/isolated_mutants.py` copies the tracked and untracked-unignored files, never `.secrets/`, into `.tmp/weellm-bump/iso-<timestamp>/`. It adds an import-origin test to the copy only and runs pytest from the copy with `-o pythonpath=<copy>/src` in forward slashes. A verdict counts only when that run's junit report shows the import-origin test passed. The 12 pin mutants and 5 rule mutants were re-run this way. Five P3-3 runs were added: three mutants, plus two probes that run two of them against the pre-P3-3 tests only. The in-place runs listed under "After the PM rulings" are superseded.
- **Result and evidence.** The scratch evidence is under `.tmp/weellm-bump/`, which is ignored and not `runs/` evidence.
  - **Header-only probes** (`header-probes.json`: CUDA hidden, meta-device models, headers and bounded ConvRot marker bytes only).
    - FLUX: `Flux2KeyMap` maps 149 GGUF tensors to 169 targets with an exact cover. The key-set SHA-256 `85e31406…a25f` equals WP3. The shipped verifier passes, and a negative control fails with `unsupported_runtime`.
    - Qwen-Image-2.1 closure:
      - transformer 297 of 297 through `QwenImage21KeyMap` (Q4_K 165, Q6_K 64, BF16 68);
      - text encoder 750 expected and 748 loaded;
      - 254 int8 ConvRot layers with group size 256;
      - VAE 238 of 238.

      All values equal N033. The shipped transformer verifier passes, and its negative control is rejected.
  - **Import smoke:** `post-pin-update-import-smoke.json`.
  - **Evidence parse check** (`evidence-parse-check.json`). Thirteen profile-bound FLUX and Qwen-Image-2.1 reports now fail validation, on `runtime_revision` only:
    - `r2-wp5-flux-base-v2` and `r2-wp5-flux-base-reference-v2`;
    - `r2-wp4-flux-service` and `r2-wp4-flux-service-reference`;
    - `r2-wp4-flux-http-{dev,eval,reference}-v2`;
    - `r2-wp4-qwen-base-v3` and `r2-wp4-qwen-base-reference-v2`;
    - `r2-wp4-qwen-service-v3` and `r2-wp4-qwen-service-reference-v2`;
    - `r2-wp4-qwen-http-dev-v2` and `r2-wp4-qwen-http-reference-v3`.

    The two SDXL bound reports still parse.
  - **Profiles** (`profile-load-final.log`): 26 tracked and 10 local profiles load with no failures. All ten pre-bump local backups are refused with "approved GGUF artifact bundle".
  - **Full CPU suite** (`04-full-pytest.log`): 3,965 passed, 28 skipped, 86.86% branch-aware coverage against the 86.77% gate, in 294.5 s. `TEMP`/`TMP` were under `.tmp/weellm-bump/tmp`, with a private basetemp and coverage file.
    - The only warning is a third-party starlette `BlockingPortal` deprecation.
    - An earlier run with `CUDA_VISIBLE_DEVICES=-1` exported failed 56 managed-worker tests (`04a-full-pytest-with-cuda-visible-devices.log`). That failure is by design (`validate_managed_cuda_environment`) and is not caused by this change. The lesson is recorded in `tasks/LESSONS_LEARNED.md`.
  - **Static gates**, CI-scoped as in `cpu-ci.yml`, all exit 0:
    - `flake8 src tests`;
    - `ruff check src tests scripts`;
    - `ruff format --check src tests scripts` (318 files);
    - mypy (137 source files);
    - `compileall -q src tests`.

    An unscoped `ruff format --check .` flags only the embedded code blocks of two notes this task did not touch (N025 and N038).
  - **Tree checks:**
    - `git diff --check` is clean;
    - no CR or BOM in any changed or new file, including the ten local profiles;
    - `AGENTS.md` and `CLAUDE.md` are byte-identical;
    - `runs/` still has 162 entries and `models/editors` 4.
  - **Mutants** (`mutants.json`, `05-mutants.log`): the unmutated selection passes first (281 passed). Then the old `df785ea5` pin or label was restored at each of 12 sites, one at a time. All 12 were killed, and every file was restored byte-identical:
    - the requirement line;
    - `WEELLM_REVISION`;
    - the FLUX label and `Literal`;
    - the descriptor label;
    - both dev route labels and both dev local services;
    - all four examples.
  - **Processes:** the header probes, smokes, suites and mutants ran as foreground or awaited processes. None is left running. The other project's `llama-server` was not touched, and no GPU compute was used.
  - **After the PM rulings** (CPU only; `CUDA_VISIBLE_DEVICES` unset):
    - **Pin tests** (`tests/unit/test_weellm_runtime_pin.py`): 45 passed.
    - **Full CPU suite** (`07-full-pytest-after-rulings.log`): 3,998 passed, 28 skipped, 86.85% branch-aware coverage against the 86.77% gate, in 300.5 s. The only warning is the same starlette deprecation.
    - **Static gates**, CI-scoped, all exit 0: `flake8 src tests`, `ruff check src tests scripts`, `ruff format --check src tests scripts` (318 files), mypy (137 source files) and `compileall -q src tests`.
    - **Profiles** (`profile-load-after-rulings.log`): 26 tracked and 10 local load with no failures, and the 10 pre-bump backups are refused.
    - **Rule mutants** (`mutants-label-rule.json`): the unmutated module passes first (45 passed). All 5 mutants were killed, and `config.py` was restored byte-identical:
      - rule is a no-op: 27 tests fail;
      - prefix compared with case: 3 fail;
      - rule also binds other prefixes: 28 fail;
      - Images Edit call site removed: 24 fail;
      - external route call site removed: 2 fail.
    - **Pin mutants re-run** (`05b-mutants-rerun.log`): baseline 313 passed, and all 12 were killed and restored.
    - **Requirements parse:** pip's offline parser reads the same eight requirements.
    - **Tree:** `git diff --check` is clean; changed files have no CR, BOM or trailing whitespace; `AGENTS.md` and `CLAUDE.md` are identical; `runs/` has 162 entries and `models/editors` 4.
    - **Caution for concurrent agents:** the mutant scripts edit tracked files in place, each file restored in `finally` and hash-checked. The windows were 14:30:22-14:31:06, 14:36:44-14:37:10 and 14:37:20-14:38:06 local time on 2026-09-26. A pytest that another agent started at 14:42:49 did not overlap them. A failure that another agent saw inside those windows should be re-run before it is trusted.
    - These in-place mutant runs break the QA mutant rule, so they are superseded by the isolated re-run below and are not evidence.
  - **After the QA fixes** (CPU only; `CUDA_VISIBLE_DEVICES` and `NVIDIA_VISIBLE_DEVICES` unset):
    - **Affected test files:** `tests/unit/test_flux2_editor.py`, `tests/unit/test_weellm_runtime_pin.py` and `tests/unit/test_wp12c_docker_compose.py`, 167 passed.
    - **Isolated mutants** (`isolated-mutants.json`, `08b-isolated-mutants.log`; copy `iso-20260926-151142`, 685 files, 15:11:42-15:14:20). No tracked file was edited: the 9 working-tree mutant targets have identical SHA-256 before and after. The baseline passed 323 tests with 1 skipped, and the import-origin test passed there and in every mutant run. All 22 behaved as expected:
      - the 12 pin mutants, all killed (from 1 to 69 failing tests each);
      - the 5 label-rule mutants, all killed (27, 3, 28, 24 and 2 failing tests, as before);
      - "commit_id check weakened to presence only" (`or not vcs.get("commit_id")`): it survives the pre-P3-3 tests (124 passed, the new tests deselected) and is killed with them (6 failing, all six cases of the new `commit_id` test);
      - "commit_id check removed": killed by 7 tests. An existing test, `test_weellm_coverage_metadata_and_provenance_failures_are_redacted`, already refused a record with no `commit_id`, so the pre-P3-3 suite also killed this mutant (first isolated run, `isolated-mutants-run1.json`). No pre-P3-3 test covered a superseded `commit_id` without a matching `requested_revision`; the presence-only mutant shows that gap;
      - "requested_revision check removed": no pre-P3-3 test caught it either (124 passed, informational probe). The new `requested_revision` test kills it with 4 failing.
    - **Full CPU suite** (`09-full-pytest-after-qa-fixes.log`): 4,008 passed, 28 skipped, 86.87% branch-aware coverage against the 86.77% gate, in 305.2 s. The only warning is the same starlette deprecation.
    - **Static gates**, CI-scoped, all exit 0: `ruff check src tests scripts`, `ruff format --check src tests scripts` (318 files), `flake8 src tests` and mypy (137 source files).
- **Important changes and reasons:**
  - Every WeeLLM label derives from, or is asserted equal to, `config.WEELLM_REVISION`, so the next pin move fails tests at every site that it leaves stale.
  - The served Images Edit route label is operator-declared. The first handoff found that the profile loader checked it only against its capability evidence, which cannot catch a profile and its evidence that both name an old build.
  - The PM ruling added a load-time rule. It compares the prefix without case, so `WeeLLM:<commit>` cannot bypass it; the ruling did not specify this, and it is an agent choice.
  - A WeeLLM label without the colon prefix (for example `weellm-0.1.0-<commit>-…`) is outside the rule, as the ruling's wording ("the `weellm:` prefix") implies.
  - The rule's error text names the approved label, so an operator sees the fix.
- **Problems, risks and remaining work:**
  - No live evidence exists on `de0fa799`. FLUX.2 Klein and Qwen-Image-2.1 need live re-qualification: base, service, HTTP and served Images Edit.
  - 74 JSON files under the R2 WP3/WP4/WP5/WP11-live FLUX and Qwen-Image-2.1 runs carry the old label.
  - The served Images Edit capability evidence under `runs/capability-evidence/` does not exist yet. WP12-B must produce it with `weellm:de0fa799…` labels.
  - Linux and a clean-runner build of this commit were not run.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| WeeLLM install identity | `requirements-flux-private-eval.txt` (`weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@de0fa799…`) | PEP 610 `direct_url.json` read back after install; `pip check` | private editor install profile | `test_private_editor_requirements_install_the_pinned_weellm_commit` (exactly one WeeLLM line equal to `WEELLM_REVISION`; no superseded commit); `test_installed_weellm_distribution_is_the_pinned_git_build` (skips when WeeLLM is absent, as on CPU CI); mutant "requirements pin" killed | artifact-bound |
| Approved WeeLLM commit | `config.WEELLM_REVISION` (source constant) | `_verify_weellm_provenance` refuses, with `unsupported_runtime`: any `commit_id` other than `WEELLM_REVISION`, whatever the `requested_revision` (absent, null or current); any `requested_revision` other than null or `WEELLM_REVISION`; another URL or VCS; a record without `vcs_info` (archive or wheel install) | n/a (one source of truth) | `test_weellm_provenance_refuses_a_superseded_commit_id_on_its_own` (QA P3-3: `0a60b4d1…`, `df785ea5…` x `requested_revision` absent, null or current; the same values beside the approved commit are accepted); `test_weellm_provenance_refuses_another_requested_revision_on_its_own` (approved `commit_id` with a superseded commit, `main` or abbreviated `de0fa799329d` requested); `test_every_superseded_weellm_commit_is_refused_by_the_provenance_gate` (`0a60b4d1…`, `df785ea5…`, `d833211e…`); `test_weellm_provenance_rejects_every_superseded_commit`; `test_flux_loader_rejects_unpinned_weellm_before_model_construction[df785ea5…]`; `test_qwen_image_loader_checks_the_weellm_commit_before_model_construction`. Before P3-3, those superseded-commit tests set `requested_revision` equal to the commit, so they did not isolate the `commit_id` check. Isolated mutants killed: "config.WEELLM_REVISION", "commit_id check weakened to presence only" (it survives the pre-P3-3 tests), "commit_id check removed" and "requested_revision check removed" | artifact-bound |
| FLUX runtime label and report `Literal` | `flux2_editor.FLUX2_RUNTIME_REVISION` / `Flux2RuntimeRevision` | report schemas validate the label as a `Literal`; old reports are refused | n/a | `test_weellm_pin_is_the_decision_39_commit_and_every_label_derives_from_it` (label equals `weellm-0.1.0-{WEELLM_REVISION[:12]}-{DIFFUSERS_RUNTIME_LABEL}`); the evidence parse check refuses 13 old reports; mutant "FLUX runtime label and Literal" killed | artifact-bound |
| Qwen-Image-2.1 runtime label | `qwen21_editor.QWEN21_RUNTIME_REVISION` (alias of the FLUX label; code unchanged) | Qwen report schemas | n/a | the same label test asserts alias equality | artifact-bound |
| FLUX package descriptor label | `editor_model_packages.flux2_klein_gguf_descriptor(...).adapter.runtime_revision` | descriptor model validation | n/a | label test asserts equality with `FLUX2_RUNTIME_REVISION`; mutant "FLUX descriptor label" killed | artifact-bound |
| FLUX local editor WeeLLM commit | `editor.local.weellm_revision` / `editor.local_services.flux2-klein.weellm_revision` (`flux2_klein_native_mask` block) | validator refuses any value other than `WEELLM_REVISION` ("approved GGUF artifact bundle") | `configs/dev.yaml`, `flux2-klein-native-mask.example.yaml`, `r1-c06-three-route-evaluation.example.yaml`, `r1-private-flux-evaluation.example.yaml`, ten ignored local profiles | `test_flux_profiles_bind_only_the_approved_weellm_commit` (4 profiles x `0a60b4d1…`, `df785ea5…`, abbreviated `de0fa799329d`, `main`, `None`); `test_tracked_profiles_name_only_the_current_runtime_pins`; ten pre-bump local backups refused; mutants for dev (both sites) and three examples killed | artifact-bound |
| Qwen-Image-2.1 local editor WeeLLM commit | `editor.local.weellm_revision` / `editor.local_services.qwen-image.weellm_revision` (`qwen_image_2_1` block) | validator refuses any value other than `WEELLM_REVISION` ("approved component package") | `configs/dev.yaml`, `qwen-image-2-1.example.yaml` | `test_qwen_image_profiles_bind_only_the_approved_weellm_commit` (2 profiles x 5 refused values); mutant "Qwen example weellm_revision" killed | artifact-bound |
| Served Images Edit route WeeLLM label | `editor.openai_images_routes.{flux2-klein-images-edit,qwen-image-images-edit}.runtime_revision: weellm:<commit>` (also `editor.openai_images`) | format check; since the finding 2 ruling, `validate_weellm_runtime_label` refuses any `weellm:` label (prefix compared without case) other than `weellm:<WEELLM_REVISION>` at load time; equality with the route's capability evidence (`OpenAIImagesEditConfig`) | `configs/dev.yaml` (the only profile with `weellm:` labels; both current) | `test_images_edit_profile_refuses_a_weellm_label_other_than_the_pin` (2 routes x 8 labels: old `df785ea5`, old `0a60b4d1`, short commit, empty commit, branch name, uppercase commit, trailing segment, respelled prefix); `test_unqualified_images_edit_route_also_refuses_a_stale_weellm_label` (same 8 with `production_qualification: none`); `test_images_edit_profile_keeps_other_runtime_prefixes_and_the_pinned_label` (`diffusers:`, `v0.30.0rc1:`, `weellmx:` load; the pinned label loads); `test_images_edit_route_with_a_superseded_weellm_label_is_refused_by_its_evidence`; `test_tracked_profiles_name_only_the_current_runtime_pins`; pin mutants for both dev route labels and rule mutants "Images Edit call site removed", "rule is a no-op", "prefix compared with case" and "rule also binds other prefixes" killed | artifact-bound (operator-declared endpoint identity, bound to the pin and to its evidence) |
| External project-editor expected WeeLLM label | `editor.services.<id>.expected_runtime_revision` (external `project_editor_v1` route) | the same `validate_weellm_runtime_label` rule, after the identifier format check; other labels are unaffected | `configs/external-editor.example.yaml` (`operator-qualified-runtime-revision`, unaffected) | `test_external_project_editor_expected_weellm_label_is_bound_to_the_pin` (`weellm:df785ea5…` and `weellm:de0fa799329d` refused; the pinned label and the example's value load); rule mutant "external route call site removed" killed | artifact-bound |
| WeeLLM runtime label prefix | `config.WEELLM_RUNTIME_LABEL_PREFIX = "weellm"` (source constant) | compared without case against the text before the first `:` | n/a | `test_weellm_runtime_label_rule_binds_only_the_weellm_prefix` (the exact error text; `diffusers:`, `v0.30.0rc1:`, `main:`, unprefixed and bare-commit labels pass); respelled-prefix cases above | protocol-bound |
| Separate Qwen-Image-2.1 WeeLLM constant | removed in R2 WP4 (`cfca8a0`); no value retained | n/a | n/a | `test_qwen_image_route_has_no_separate_weellm_revision` | none retained |
| Superseded commit and refused label lists | `SUPERSEDED_WEELLM_COMMITS`, `_REFUSED_WEELLM_REVISIONS`, `REFUSED_WEELLM_ROUTE_LABELS` | n/a | n/a | used by the failure tests above | test-only |

Every mutant cited in this table was re-run on an isolated copy after the QA verdict (`isolated-mutants.json`), with the import-origin test passing in each run. The earlier in-place runs are superseded.

No new operator setting, default or platform-specific value was added. The QA fixes changed tests, docs and one Dockerfile comment only, and no runtime value. The retained literals in the changed runtime path are classified above:
- the commit and the two derived label strings;
- the protocol-bound label prefix;
- the rule's error text, which names the approved label.

The `requirements-flux-private-eval.txt` header change (finding 5) touches comment lines only. No operational value changed, and pip parses the same eight requirements.

## Handoff

- **Current status:** `REVIEWING`. The implementation, including both PM rulings and the QA fixes P3-1 to P3-3, is complete on CPU, and every acceptance gate above passes. Nothing was committed or pushed; the PM owns Git delivery. Live FLUX.2 Klein and Qwen-Image-2.1 evidence on `de0fa799` is `not_run`. Both rulings are PM decisions pending user review.
- **What was already done:** the upstream verification, the `.venv` install, every pin and label, the profiles, tests and docs, the CPU header probes and the acceptance gates, all listed above.
- **What the next agent must do:** re-qualify FLUX.2 Klein and Qwen-Image-2.1 live on `de0fa799` (WP12-B or a dedicated task), and produce the served Images Edit capability evidence with `weellm:de0fa799…` labels.
- **What must not be repeated:** re-verifying the upstream diff or rebuilding the wheel; editing any report under `runs/` to change its label; treating the CPU header probes as live evidence; running mutants on tracked files in place (use `.tmp/weellm-bump/isolated_mutants.py` or the same pattern).
