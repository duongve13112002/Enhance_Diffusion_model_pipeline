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

## Dependency ownership

The implementation must create and maintain `requirements.txt` alongside the actual package setup. If an existing project intentionally uses `requirement.txt`, inspect that convention and either preserve it or explicitly document a migration; do not create two divergent runtime lists. If pyproject/extras/lock tooling is already authoritative, define how requirements files are generated or maintained without drift.

This documentation-only repository has no tested runtime requirements to install. Do not invent a pinned list and call it validated. Keep CPU development/test dependencies separate from optional SAM, Gemini, local-editor, GPU and training profiles when useful. Do not install training stacks merely because general rules mention DDP/FSDP.

Verify exact classes, arguments and returned structures before pinning versions. Record actual Python, library, server, driver/runtime and checkpoint revisions in research/implementation notes. A documentation URL ending in main is not a production version pin. A successful import is not an inference benchmark.

## CPU and GPU profiles

Default agent tests must be CPU-bounded and runnable without model downloads, CUDA or paid API access. Optional GPU environments are still isolated virtual environments. Installing or testing a GPU build does not grant permission to run heavy workloads or expose secrets.

Treat system drivers and externally installed runtimes as inspected prerequisites, not packages to modify globally. If privileged setup is required, document it for the user rather than performing it without approval. Dependency resolution problems must not trigger silent model/backend substitutions.

## Reporting

Record the environment path, interpreter identity, dependency command, effective versions, test categories and limitations. Do not expose credentials. Keep virtualenvs, caches, temporary trees, wheels and build outputs out of Git. Update README and agent rules if the supported setup changes.
