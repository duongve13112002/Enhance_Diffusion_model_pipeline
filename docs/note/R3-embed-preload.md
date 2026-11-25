# R3-EMBED-PRELOAD: import the embedding libraries at embed-serve start (R-261)

Purpose: the first embedding request of a fresh embed-serve process imported `transformers` inside its
60 s engine deadline (504 in the demo706 r2 smoke). R-261 sets a per-step hard limit of 1 min, so
the deadline stays and the import moves to start-up.

## Facts (measured or read)
- Lazy cost before the change: 56.0 s cold, 11.4 s and 20.8 s warm (`timing/import-runs.jsonl`,
  demo706 scout, main root `.tmp/pm-state/demo706/`); M1 first request about 57 s, second about 5 s.
- Start-up already imports torch (`initialize_owned_torch_precision`, `resources.py:1217-1219`), so
  the moved part is `import transformers` plus `AutoConfig`, `AutoModel`, `AutoProcessor`.
- Unknown 1 (CPU probe, `CUDA_VISIBLE_DEVICES=-1`, torch 2.14.0+cu130, transformers 5.17.0, this
  worktree's `src`): `torch.cuda._lazy_init` was called 0 times and `torch.cuda.is_initialized()`
  stayed False after `import torch`, `initialize_owned_torch_precision`, the real
  `TransformersQwen3VLEmbeddingBackendFactory().preload_libraries()` (8.322 s warm) and the
  `Qwen3VLModel` attribute access. With a GPU visible the same probe is `unmeasured`; the earlier
  scout's `is_initialized() == True` is therefore not reproduced and stays unexplained. The M1 poll
  (`timing/M1-20261125T143215.poll.jsonl`) shows 0 MiB from start-up to the first load.

## Design
- Profile key `embedding.preload_libraries_at_startup` (bool, required, no default) on the
  standalone `embedding` section; all five `configs/services/embedding*.example.yaml` say `true`.
  Kept off `knowledge.embedding` because only embed-serve has a start-up phase.
- `preload_libraries()` on the qwen, qwen3-vl and gemma2 factories; the leased wrapper forwards it
  without a lease; the first load reuses the result.
- `serve_managed_embedding_service` preloads before `run_listener`, so `/health` cannot answer
  early; a failure exits non-zero with no lazy fallback; `true` for a factory without
  `preload_libraries` is refused.

## Verification status
CPU tests only (see the task file for counts). The GPU check (board 0 MiB until the first request,
first request <= 60 s, unload <= 152 MiB) is `not_run`.
