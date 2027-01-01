# Virtual Environments and Dependency Manifests

The base correction environment uses the Surya OCR wheel pin for
`opencv-python-headless`. The CPU restoration step also uses the base NumPy and Pillow pins.

The [offline multimodal embedding comparison](../configs/evaluation/m833-multimodal-comparison.example.yaml) uses `opencv-python-headless==4.11.0.86` for its shipped Mistral `keep_ratio` preset. Install that direct pin with the project interpreter and `--no-deps` after the project's Torch and Transformers setup to preserve the existing NumPy pin. Check `cv2.resize` before scheduling the GPU comparison. The separately labelled bicubic arm sets `use_cv2_resize: false`. Reports are written to a new `attempt-*/comparison.json` under the configured output directory and distinguish hit-rate at k from the fraction of relevant items retrieved at k.

DINO standalone runtime: install the selected platform Torch/torchvision profile, then `requirements-dino.txt` (shared Transformers 5.17.0/safetensors profile plus NumPy). CUDA reuses `requirements-sam3-cu130.txt`; `requirements-dino-cpu.txt` declares CPU Torch/torchvision counterparts, whose target wheel availability is not qualified by this attempt. No installation was performed. Installed Windows source inspected: torch 2.14.0+cu130, torchvision 0.29.0+cu130, transformers 5.17.0, safetensors 0.8.0. The real processor CPU test explicitly skips if optional torchvision is absent; it is not a successful processor test. See [N065](note/N065-dino-service.md) and the [attempt report](../tasks/archive/closed-20261231/R3_DINO_SERVICE_TASK.md).

## Mandatory isolation

All project implementation and test commands must use a project virtual environment under the project root. A monorepo may use one compatible root environment or explicitly isolated service environments such as `services/<service>/.venv/`. Check interpreter identity before installing anything or running tests. Do not inherit system/user site-packages or install packages into system/base Python, global user site-packages, or another project's environment. Do not use sudo or a package-manager flag to bypass isolation.

Environment setup examples below are generic Python environment commands, not commands proving the correction package already exists:

```bash
python -m venv .venv
.venv/bin/python -c "import sys; print(sys.executable); print(sys.prefix != sys.base_prefix)"
.venv/bin/python -m pip --version
```

On Windows, use `.venv\Scripts\python.exe` instead of `.venv/bin/python`. For installation, call the environment interpreter with `-m pip` and the actual dependency manifest. Stop if the check indicates base/system Python.

Before any install or build, configure the selected package/build tools and subprocesses to use project-local cache, temporary, build-isolation, wheel and compiled-output locations such as `.cache/`, `.tmp/`, `wheelhouse/` and `build/`. Verify effective paths. If a required tool cannot prevent writes to a system temporary directory, user-home cache, shared cache or outside build tree, stop and report the blocker.

## Required operating systems

R3-A3 attempt 8 requires release qualification on a SQLite runtime with the WAL-reset
fix (3.50.7 or a later fixed 3.50 maintenance build, or 3.51.3+). Record the actual
`sqlite3.sqlite_version` and build provenance on each platform; a Python version alone
is not evidence of the linked SQLite version. N061 has not qualified a replacement
runtime. This is a release gate, not an added runtime refusal or permission to install
a dependency. Store schema 8 requires stopping every old process before migrating
schema 7; a hot rolling upgrade is unsupported. See
[N061](note/N061-sqlite-wal-reset-runtime.md).

Windows and Linux are both supported targets for the entire project. Shared Python code, schemas and service protocols must be platform-neutral. Platform-specific adapters own executable naming, virtual-environment paths, process signals, permissions, native runtime archives and accelerator discovery. Never infer Linux compatibility from a Windows run or vice versa.

The CPU contract suite runs in a Windows/Linux CI matrix. Native runtime manifests include operating system, architecture and accelerator/runtime identity; loading the wrong platform artifact is a hard error. Maintain separate generated locks or evidence reports when dependency resolution differs by platform rather than pretending one wheelhouse is portable. Current live hardware evidence comes from Windows/RTX 5070; later Linux/H200 validation remains a separate gate.

## Dependency ownership

The implementation must create and maintain `requirements.txt` alongside the actual package setup. If an existing project intentionally uses `requirement.txt`, inspect that convention and either preserve it or explicitly document a migration; do not create two divergent runtime lists. If pyproject/extras/lock tooling is already authoritative, define how requirements files are generated or maintained without drift.

The project uses `requirements.txt` for pinned foundation runtime dependencies and `requirements-dev.txt` for the development/build profile by including the runtime file plus the pinned build backend and test tools. After installing that profile, install the package with the project interpreter and `--no-build-isolation -e .` so editable build staging remains controlled by the active project environment. `requirements.lock` preserves the mechanically generated Sprint 2 Windows development snapshot. Service-specific direct profiles and platform locks extend that base without pretending one platform wheel closure is portable. Downloaded Windows wheels are staged under ignored project wheelhouses; Linux CI resolves compatible direct pins into its own isolated `.venv`.

Release 0.9 added `openai==3.13.0`, `huggingface-hub==1.31.0` and direct `httpx==0.28.1` for Qwen transport and explicit artifact acquisition. Its `requirements.lock` and original wheelhouse remain the 49-package Sprint 2 foundation snapshot; llama.cpp is a separately pinned native runtime under `models/`.

Sprint 3 reuses the root `.venv`, per user decision, because exact dependency resolution and `pip check` passed without an ABI/version conflict. `requirements-sam3.txt` holds the platform-neutral direct SAM additions; `requirements-sam3-cu130.txt` holds the CUDA wheel pins; `requirements-sam3-windows-cu130.lock` records the tested Windows runtime closure. The ignored `wheelhouse/sam3/` contains 52 Windows/Python 3.12 wheels. Installed versions are Transformers 5.17.0, PyTorch 2.14.0+cu130 and TorchVision 0.29.0+cu130. Split to `services/sam3/.venv` only if a future exact conflict, independent package or security boundary requires it. Linux resolves its own platform wheels and remains a separate CI/live evidence target. `requirements-sam3-cpu-ci.txt` is a narrow test-only profile installed from the [official PyTorch CPU index](https://download.pytorch.org/whl/cpu/torch/) in a separate command; it gives clean Windows and Linux jobs the real tensor operations used by the adapter tests without installing CUDA wheels or silently skipping those tests. The index was rechecked on 2026-09-12 for CPython 3.12 Windows AMD64 and manylinux 2.28 x86-64 wheels at the pinned version.

Sprint 4 continues to reuse the shared root `.venv` after a clean resolver dry-run and `pip check`. `requirements-editor.txt` pinned Google GenAI 2.23.0, Diffusers 0.40.0 (replaced by an exact Git commit in R2 WP1, below) and Accelerate 1.15.0; install it only after the selected platform Torch profile so it cannot silently choose an unrelated accelerator build. CPU CI installs the same direct editor profile after exact CPU Torch. The Windows CUDA environment retains Torch 2.14.0+cu130. Installed-source inspection verified the Google Interactions create boundary, SDXL inpainting batch-capable source/mask signature, model CPU offload and VAE-level tiling/slicing methods. `requirements-editor-windows-cu130.lock` records the exact verified Windows runtime closure; Linux resolves its own wheels and remains separately evidenced.

Sprint 5 still reuses this compatible root `.venv`. `requirements-flux-private-eval.txt` includes the editor profile (which now pins `gguf==0.19.0`, also needed by the Qwen-Image package verifier and its CPU tests) and installed WeeLLM from exact Git revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` (moved to `df785ea5` in R2 WP1, to `de0fa799` by R2 decision 39 and to `f9330d1` by R3 user decision 158) with `--no-build-isolation --no-deps`. Sprint 5 treated it as a private-evaluation profile, because the upstream package metadata declared MIT while the repository had no license text; the file keeps that name. R2 user decision 2 (2026-09-24) settled the question: "WeeLLM is accepted as MIT (its `pyproject.toml` declares MIT; the repository has no LICENSE text file)." The pinned `f9330d1` still has no LICENSE file and still declares MIT. The editor loaders refuse an installed WeeLLM whose package metadata does not declare MIT (the file's header and N031). The installed Windows environment passes `pip check`; this does not establish Linux compatibility or native-mask correctness.

R2 WP1 (2026-09-25) moves the shared `.venv` to exact editor runtime identities because no Diffusers release exports the Qwen-Image-2.1 classes. Diffusers is `git+https://github.com/huggingface/diffusers.git@e0118ade2f60234c41bacf40330a7e2f61108849` (`0.41.0.dev0`). WeeLLM was `df785ea5ed87b6bc3ef070e528ce1442157b9e35`. On 2026-09-26, R2 decision 39 moved it to `main` at `de0fa799329d24448fbdad65fcea57eaa6d653ba`. That commit changes only the MiniMax H3 video code and a Hub download helper the project never reaches, so no FLUX or Qwen-Image-2.1 adapter changed. The runtime labels moved with the pin, and the earlier live FLUX and Qwen-Image-2.1 reports are stale ([N031 addendum](note/N031-r2-editor-runtime-pins.md#addendum-2026-09-26-weellm-de0fa799-r2-decision-39)). `huggingface-hub` moves to 1.32.0 in `requirements.txt` because Diffusers requires it. The private FLUX profile adds `torchao==0.18.0` and `av==18.1.0`, which WeeLLM needs. Torch, Transformers and Accelerate are unchanged.

R3 user decision 158 (2026-10-06) moves WeeLLM to `main` at `f9330d1edf9c93424ba156b278245f153abd6cf7` (committed 2026-10-01, 17 commits after `de0fa799`). On the pinned FLUX.2 Klein and Qwen-Image-2.1 artifacts, its key-map registry refactor and raw-tensor `postprocess_tensor` hook select the same key maps and produce the same tensors, its buffer-eviction change keeps under 1 KiB of buffers resident per model, and its LoRA download path is unreachable from the project loaders, which tests pin. It newly declares `triton-windows` on win32 and `triton` on linux. `requirements-flux-private-eval.txt` pins `triton-windows==3.8.0.post29` and `triton==3.8.0`, the release that torch 2.14.0 requires on Linux; no FLUX or Qwen-Image-2.1 route imports triton itself, but the Diffusers torchao quantizer import loads it once it is installed. The runtime labels moved again, so every FLUX, Qwen-Image-2.1 and served Images Edit report produced on `de0fa799` is stale until the R3 GPU requalification ([N031 decision-158 addendum](note/N031-r2-editor-runtime-pins.md#addendum-2026-10-06-weellm-f9330d1-r3-user-decision-158)). The shared `.venv` keeps `de0fa799` until the PM's phase-2 install, and until then the WeeLLM provenance gate refuses the installed build.

Install the profiles in this order, with `TEMP`, `TMP` and `PIP_CACHE_DIR` under the project root:
1. the platform Torch profile;
2. `requirements-dev.txt`;
3. `requirements-editor.txt` with `--no-build-isolation`, so the pinned setuptools builds the Git commit and no floating build backend is fetched;
4. for the private FLUX profile only, `requirements-flux-private-eval.txt` (`av==18.1.0`, `torchao==0.18.0`, the platform's triton pin and `"weellm @ git+...@f9330d1..."`) with `--no-deps --no-build-isolation`, because WeeLLM declares an unpinned `diffusers @ git+...` that pip cannot reconcile with the exact commit. Add `--force-reinstall` when another WeeLLM commit is installed: every WeeLLM commit so far is version 0.1.0;
5. `pip check`.

pip keeps an installed VCS distribution whose version string is unchanged. When a Git pin moves, use `--force-reinstall --no-deps` and read `direct_url.json` back. `runtime_pins.py` checks that PEP 610 record at runtime and refuses any other Diffusers build. Install Diffusers and WeeLLM from their Git URL requirements, which needs network access or a warm project pip cache. Installing a built wheel file directly (for example from `wheelhouse/`) records an `archive_info` source instead of `vcs_info`. `runtime_pins.py` and the WeeLLM check then refuse it by design, and SDXL reports `setup_required` while FLUX reports `unsupported_runtime`. The check also refuses a lookalike or forked source URL, and a module imported from outside the verified distribution.

With torchao installed, touching a Diffusers pipeline imports torchao and extends the `torch.load` safe-globals allow-list in every process, SDXL included. The project loads only safetensors and GGUF, so that path is not exercised.

SDXL, SAM 3 and FLUX live evidence from the earlier stack is stale until R2 WP2 and WP3 re-qualify it. See [N031](note/N031-r2-editor-runtime-pins.md).

Sprint 6 adds `requirements-knowledge-embedding.txt` for the managed Qwen3 embedding adapter. Install it only after the selected platform Torch profile; it pins Accelerate 1.15.0, Safetensors 0.8.0 and Transformers 5.17.0 while leaving platform-specific Torch selection to the existing CPU/CUDA profiles. The shared `.venv` passed API inspection, CPU contracts and the bounded Windows/RTX 5070 live smoke for the exact pinned checkpoint. That four-case smoke is not the corpus-level Vietnamese retrieval benchmark and does not imply Linux/H200 or physical multi-GPU qualification. See [N015](note/N015-qwen3-embedding-managed-backend.md). Decision 560 (T-VL-EMBED) adds `qwen-vl-utils==0.0.14` to the same profile (wheel sha256 `5e28657bfd031e56bd447c5901b58ddfc3835285ed100f4c56580e0ade054e96`): the Qwen3-VL-Embedding-2B model card requires `>=0.0.14` and only the image-parity check imports it; it was installed into the project `.venv` only with `python -m pip install --no-deps --no-index` from the hash-verified wheel, `pip check` clean. Decision 839 (Mistral-Multimodal-Embed-1B) runs in the same `.venv` and the same profile (it requires Transformers 5.17.0, checked at load); bootstrap verifies the pinned snapshot offline only and refuses `--download`.

R2 WP12-A1 (2026-09-26) declares `cryptography==50.0.1` in `requirements-dev.txt`. The WP12 TLS tests use it to generate throwaway CA, server certificate and key material under `.tmp`. It was already installed transitively through `google-auth` at that version; the declaration only stops the tests from depending on a transitive pin. The runtime does not import it.

R2 WP12-C follow-up (2026-09-26) splits the build-backend bootstrap pin (`setuptools==84.0.0`) out of `requirements-dev.txt` into a dedicated `requirements-build.txt`, so the single source of truth for that pin exists in one file instead of being duplicated. `requirements-dev.txt` now includes it with `-r requirements-build.txt` instead of repeating the pin; `pip install -r requirements-dev.txt --dry-run` in the project `.venv` confirmed the resolved set is unchanged. Every per-service Dockerfile under `deploy/docker/` installs `-r requirements-build.txt` only where it genuinely runs a `--no-build-isolation` install (a source build), never the full `requirements-dev.txt` test/lint profile: `editor.Dockerfile` needs it before `requirements-editor.txt` and `requirements-flux-private-eval.txt` (both source builds of Git-pinned packages) as well as before the final local-package build; every other service Dockerfile needs it only for that final `pip install --no-build-isolation .` step, because their own service-specific requirement files install prebuilt wheels only. See [docs/deployment-containers.md](deployment-containers.md).

R2 WP12-B2d (2026-09-27) adds `tokenizers==0.23.2`, `Jinja2==3.1.6` and `MarkupSafe==3.0.3` to `requirements.txt`. Correction counts the prompt tokens of an external FLUX.2 Klein route in `flux_prompt_tokens.py`. It uses the approved `tokenizer.json` through `tokenizers.Tokenizer.from_str`, and renders the approved chat template with a sandboxed Jinja environment. It never imports torch or transformers; a subprocess test checks that. The versions are the ones already installed in the project `.venv`, where they came in transitively. `requirements-editor.txt` keeps its own `tokenizers==0.23.2` pin because the editor image installs it before `requirements.txt`. `tests/unit/test_requirement_pins.py` fails if the two pins differ. `requirements.lock` is unchanged: it is the historical Sprint 2 foundation snapshot, not the current runtime closure.

R2 WP12-B2e (2026-09-27) makes a dependency change stale served Images Edit evidence. A served qualification report records the interpreter version, operating system, machine and the installed versions of 21 distributions (`images_edit_served_evidence.SERVED_RUNTIME_DISTRIBUTIONS`: torch, torchvision, torchao, diffusers, transformers, tokenizers, accelerate, safetensors, weellm, gguf, huggingface-hub, jinja2, openai, httpx, fastapi, starlette, uvicorn, python-multipart, pydantic, pillow and numpy). Composition compares them with the current `.venv` and refuses a managed Images Edit route whose report differs, so upgrading, downgrading, installing or removing any of them needs a new served run for every managed route. A change to any other package does not stale served evidence. The full platform string is recorded as provenance only, because its OS build changes with every Windows patch.

Verify exact classes, arguments and returned structures before pinning versions. Record actual Python, library, server, driver/runtime and checkpoint revisions in research/implementation notes. A documentation URL ending in main is not a production version pin. A successful import is not an inference benchmark.

`tzdata` (pinned in `requirements.txt`) supplies the IANA zone data on Windows, which has no system database; the Claude USD budget resolves `usd.time_zone` (for example `Asia/Ho_Chi_Minh`) with `zoneinfo` and fails closed when the zone is unknown.

## CPU and GPU profiles

Default agent tests must be CPU-bounded and runnable without model downloads, CUDA or paid API access. Optional GPU environments are still isolated virtual environments. Installing or testing a GPU build does not grant permission to run heavy workloads or expose secrets.

Treat system drivers and externally installed runtimes as inspected prerequisites, not packages to modify globally. If privileged setup is required, document it for the user rather than performing it without approval. Dependency resolution problems must not trigger silent model/backend substitutions.

## Reporting

Record the environment path, interpreter identity, dependency command, effective versions, test categories and limitations. Do not expose credentials. Keep virtualenvs, caches, temporary trees, wheels and build outputs out of Git. Update README and agent rules if the supported setup changes.

## CPU CI schedule and parallelism (user decision 118, 2026-10-02)

`.github/workflows/cpu-ci.yml` runs on Ubuntu for every code push and pull request. The Windows leg runs, together with Ubuntu, only through a manual `workflow_dispatch`. The PM triggers it whenever a feature is complete and before a release. The repository is private, so its hosted runners have two cores, and Windows minutes cost more of the monthly quota than Linux minutes. On 2026-10-02 a serial run took about 20 minutes of tests on Ubuntu and about 47 on Windows.

- **Parallelism:** the suite runs on two `pytest-xdist` workers (`pytest-xdist==3.8.0` in `requirements-dev.txt`) and prints the 30 slowest tests.
- **Coverage:** the 85% gate is measured on Ubuntu only. The Windows leg runs the same tests without coverage tracing.
- **Local runs:** local full suites on the development laptop stay serial unless the PM chooses at most two workers, to limit heat.

The `gemini` VLM provider (R3-VLMN-R3, [note](note/R3-gemini-vlm-provider.md)) adds no dependency: it uses the `google-genai==2.23.0` already pinned in `requirements-editor.txt`, and the adapter refuses another installed version (`vlm_gemini_sdk_unavailable`). Every Gemini client is built by `gemini_client_pin.pinned_gemini_client`, because that SDK version lets `GOOGLE_GEMINI_BASE_URL` redirect a client that names no `base_url`; a new SDK version needs the pin re-checked (`test_gemini_client_pin.py` runs the real SDK under a hostile environment). Checked on the installed source only; no compatibility lock and no live call.

Claude VLM roles use `anthropic==1.12.1`, pinned beside google-genai in `requirements-editor.txt` (the existing cloud/editor dependency profile). Attempt 1 used the PM-installed canonical environment read-only; no installation or compatibility lock was produced. SDK behavior was checked against installed source, and CPU doubles remain distinct from live provider acceptance. See [N070](note/N070-claude-provider-implementation.md).

## R3 OCR reader venvs (decisions 363, 364)

The OCR readers run in two separate project-local venvs, `.venv-ocr-surya` (`requirements-ocr-surya.txt`, Surya 0.17.1, transformers 4.57.6) and `.venv-ocr-paddle` (`requirements-ocr-paddle.txt`, PaddleOCR-VL 1.6), because their pins conflict with each other and with the root `.venv`. Install the platform Torch profile first (Torch 2.14.0 `+cu130` from the PyTorch index), then the requirements file, whose closure is the pip freeze of the tested environment. Worker scripts import neither `image_correction`, FastAPI nor Pydantic. The front resolves the venv interpreter and refuses one that resolves (links, junctions, case) into `.venv`, `models`, `.cache`, `.tmp`, `runs` or `.secrets`. Nothing was installed by the O5 fix round; GPU qualification of the installed set was O4 (8 GB, Windows).

## R3 SQLite driver wheels (decisions 176b/177)

The base runtime `requirements.txt` pins `pysqlite3==0.6.1` for CPython 3.12 on Windows AMD64 and Linux x86_64. Other platforms receive no guessed wheel or fallback: a profile selecting an unavailable driver fails setup. `requirements-dev.txt` includes the base requirements; Ubuntu/Windows CPU CI therefore installs pysqlite3 and the parametrized driver tests exercise both it and stdlib.

Approved project-local `wheelhouse/pysqlite3/` artifacts:

| Wheel platform | SHA-256 | Measured SQLite |
|---|---|---|
| Windows cp312 win_amd64 | 03fad0784c151480c2c489af4832221a4685f21f229ce94723e7e5bfb4d94340 | 3.53.4 (Windows CPU live) |
| Linux cp312 manylinux_2_28_x86_64 | 0665dae735a06b78ef608d316c0f1664bb89b607270c716e2f91b3b0a40bf29f | 3.53.4 (user artifact decision; wheel hash verified, Linux execution not_run) |

For an authorized setup, verify the selected wheel's hash against the table, set TEMP/TMP/PIP_CACHE_DIR below the project, and use the canonical project interpreter:
`python -m pip install --no-index --only-binary=:all: --no-deps --find-links=wheelhouse/pysqlite3 pysqlite3==0.6.1`.
The user already installed the Windows wheel; this task installs nothing. The wheelhouse is ignored and must not be committed. CI fetches the selected pinned wheel into its project wheelhouse, checks the approved platform hash, and installs it before the normal requirements. The live adapter checks SQLite version/source ID separately; a Python patch version or package name does not prove the fixed engine ran.

Policy owners, accepted risk, part-2 limits and bounded mixed-WAL conclusion: [SQLite driver part 1](note/sqlite-driver-part1.md).
