# Virtual Environments and Dependency Manifests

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

Windows and Linux are both supported targets for the entire project. Shared Python code, schemas and service protocols must be platform-neutral. Platform-specific adapters own executable naming, virtual-environment paths, process signals, permissions, native runtime archives and accelerator discovery. Never infer Linux compatibility from a Windows run or vice versa.

The CPU contract suite runs in a Windows/Linux CI matrix. Native runtime manifests include operating system, architecture and accelerator/runtime identity; loading the wrong platform artifact is a hard error. Maintain separate generated locks or evidence reports when dependency resolution differs by platform rather than pretending one wheelhouse is portable. Current live hardware evidence comes from Windows/RTX 5070; later Linux/H200 validation remains a separate gate.

## Dependency ownership

The implementation must create and maintain `requirements.txt` alongside the actual package setup. If an existing project intentionally uses `requirement.txt`, inspect that convention and either preserve it or explicitly document a migration; do not create two divergent runtime lists. If pyproject/extras/lock tooling is already authoritative, define how requirements files are generated or maintained without drift.

The project uses `requirements.txt` for pinned foundation runtime dependencies and `requirements-dev.txt` for the development/build profile by including the runtime file plus the pinned build backend and test tools. After installing that profile, install the package with the project interpreter and `--no-build-isolation -e .` so editable build staging remains controlled by the active project environment. `requirements.lock` preserves the mechanically generated Sprint 2 Windows development snapshot. Service-specific direct profiles and platform locks extend that base without pretending one platform wheel closure is portable. Downloaded Windows wheels are staged under ignored project wheelhouses; Linux CI resolves compatible direct pins into its own isolated `.venv`.

Release 0.9 added `openai==3.13.0`, `huggingface-hub==1.31.0` and direct `httpx==0.28.1` for Qwen transport and explicit artifact acquisition. Its `requirements.lock` and original wheelhouse remain the 49-package Sprint 2 foundation snapshot; llama.cpp is a separately pinned native runtime under `models/`.

Sprint 3 reuses the root `.venv`, per user decision, because exact dependency resolution and `pip check` passed without an ABI/version conflict. `requirements-sam3.txt` holds the platform-neutral direct SAM additions; `requirements-sam3-cu130.txt` holds the CUDA wheel pins; `requirements-sam3-windows-cu130.lock` records the tested Windows runtime closure. The ignored `wheelhouse/sam3/` contains 52 Windows/Python 3.12 wheels. Installed versions are Transformers 5.17.0, PyTorch 2.14.0+cu130 and TorchVision 0.29.0+cu130. Split to `services/sam3/.venv` only if a future exact conflict, independent package or security boundary requires it. Linux resolves its own platform wheels and remains a separate CI/live evidence target. `requirements-sam3-cpu-ci.txt` is a narrow test-only profile installed from the [official PyTorch CPU index](https://download.pytorch.org/whl/cpu/torch/) in a separate command; it gives clean Windows and Linux jobs the real tensor operations used by the adapter tests without installing CUDA wheels or silently skipping those tests. The index was rechecked on 2026-09-12 for CPython 3.12 Windows AMD64 and manylinux 2.28 x86-64 wheels at the pinned version.

Sprint 4 continues to reuse the shared root `.venv` after a clean resolver dry-run and `pip check`. `requirements-editor.txt` pins Google GenAI 2.23.0, Diffusers 0.40.0 and Accelerate 1.15.0; install it only after the selected platform Torch profile so it cannot silently choose an unrelated accelerator build. CPU CI installs the same direct editor profile after exact CPU Torch. The Windows CUDA environment retains Torch 2.14.0+cu130. Installed-source inspection verified the Google Interactions create boundary, SDXL inpainting batch-capable source/mask signature, model CPU offload and VAE-level tiling/slicing methods. `requirements-editor-windows-cu130.lock` records the exact verified Windows runtime closure; Linux resolves its own wheels and remains separately evidenced.

Sprint 5 still reuses this compatible root `.venv`. `requirements-flux-private-eval.txt` includes the editor profile (which now pins `gguf==0.19.0`, also needed by the Qwen-Image package verifier and its CPU tests) and installs WeeLLM from exact Git revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` with `--no-build-isolation --no-deps`. It is a private-evaluation profile only because that upstream revision has package metadata claiming MIT but no repository license text. The installed Windows environment passes `pip check`; this does not establish Linux compatibility, native-mask correctness or production redistribution rights.

Sprint 6 adds `requirements-knowledge-embedding.txt` for the managed Qwen3 embedding adapter. Install it only after the selected platform Torch profile; it pins Accelerate 1.15.0, Safetensors 0.8.0 and Transformers 5.17.0 while leaving platform-specific Torch selection to the existing CPU/CUDA profiles. The shared `.venv` passed API inspection, CPU contracts and the bounded Windows/RTX 5070 live smoke for the exact pinned checkpoint. That four-case smoke is not the corpus-level Vietnamese retrieval benchmark and does not imply Linux/H200 or physical multi-GPU qualification. See [N015](note/N015-qwen3-embedding-managed-backend.md).

Verify exact classes, arguments and returned structures before pinning versions. Record actual Python, library, server, driver/runtime and checkpoint revisions in research/implementation notes. A documentation URL ending in main is not a production version pin. A successful import is not an inference benchmark.

## CPU and GPU profiles

Default agent tests must be CPU-bounded and runnable without model downloads, CUDA or paid API access. Optional GPU environments are still isolated virtual environments. Installing or testing a GPU build does not grant permission to run heavy workloads or expose secrets.

Treat system drivers and externally installed runtimes as inspected prerequisites, not packages to modify globally. If privileged setup is required, document it for the user rather than performing it without approval. Dependency resolution problems must not trigger silent model/backend substitutions.

## Reporting

Record the environment path, interpreter identity, dependency command, effective versions, test categories and limitations. Do not expose credentials. Keep virtualenvs, caches, temporary trees, wheels and build outputs out of Git. Update README and agent rules if the supported setup changes.
