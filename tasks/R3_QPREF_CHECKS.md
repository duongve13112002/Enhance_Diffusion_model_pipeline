# R3-QPREF CPU preflight checks (2026-10-08)

Base: `8ee25ae`, branch `r3-qpref-20261008`. No runtime/configuration/test changes.

All Python commands used the absolute canonical read-only interpreter
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`,
`CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<worktree>/src`,
`TEMP=TMP=<worktree>/.tmp/r3-qpref/temp`. No installs or live calls.

| Check | Actual command | Result |
|---|---|---|
| Interpreter/pip/import origin | `python -c` asserting resolved `image_correction.__file__ == Path.cwd()/src/image_correction/__init__.py`, printing interpreter and pip module locations | PASS: interpreter and pip under canonical `.venv`; source under this worktree |
| Evidence composition | `python scripts/check_evidence_composition.py configs/dev.yaml` | FAIL: exit 1, nine failures; raw output below |
| Ruff | `python -m ruff check --no-cache` | PASS: exit 0 |
| Format | `python -m ruff format --check --no-cache` | FAIL: exit 1, two pre-existing Markdown Python snippets in `docs/note/N025-qwen-planner-wire-schema-projection.md:34` and `docs/note/N038-vllm-sglang-gguf-multimodal.md:351`; 827 files already formatted; no formatting changes applied |
| Configured mypy scope | `python -m mypy --cache-dir <worktree>/.tmp/r3-qpref/mypy-cache` | PASS: exit 0, 174 source files |
| R3-T ancestry | `git merge-base --is-ancestor 5bf6376 HEAD` | Exit 1: accepted fix is not in this branch; source inspection confirms support deadline still reaches pipeline |
| Bound Qwen report existence | `Test-Path -LiteralPath runs/r2-final/20261006-122105/qwen-images-edit/images-edit-capability.json -PathType Leaf` | False in this worktree; canonical path exists (existence only, no validity claim) |
| Affected pytest files, 3-10 targeted mutants | not_run | Missing evidence stops implementation; there are no changed runtime/config/test lines to test or mutate |
| GPU, model, provider, network, Linux/H200, quality/performance, push | not_run | Outside authorization |

## Raw composition result

```textconfigs/dev.yaml listener sdxl FAILED ManagedServiceServerError managed editor evidence is invalid
configs/dev.yaml listener flux2-klein FAILED FluxRouteError FLUX qualification evidence is invalid
configs/dev.yaml listener qwen-image FAILED Qwen21QualificationError Qwen qualification evidence is invalid
configs/dev.yaml listener qwen-image-2048 FAILED Qwen21CapacityOneError Qwen capacity-one base evidence is invalid
configs/dev.yaml route sdxl-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route flux2-klein-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-base-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
configs/dev.yaml route qwen-image-2048-images-edit FAILED ExternalServiceConfigurationError OpenAI Images Edit capability evidence could not be loaded
failures 9

```

## Final local state

- `git diff --check`: PASS. AGENTS.md/CLAUDE.md byte-identical and unchanged.
- Cleanup: automatic approval review denied both safe PowerShell deletion forms with `blocked by policy`; reclaimed 0 bytes. Own `.tmp/r3-qpref` retained: 23 files, 180,813,129 bytes. No owned server/worker remains.
- Git: verified configured author/committer user identity; no active default hooks. `git add` failed creating canonical `.git/worktrees/r3-qpref/index.lock` (Permission denied). No staging, commit or push. Branch `r3-qpref-20261008`, HEAD `8ee25aefc177d976e927af70154396ad037dc36d`; only five documentation records changed.
