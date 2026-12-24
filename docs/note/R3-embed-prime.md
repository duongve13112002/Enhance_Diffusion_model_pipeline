# R3-EMBED-PRIME: start-up self-test and per-load cost of the embedding service (R-261, R-236)

Purpose: demo706 r6c lost its references (`knowledge_timeout`, 61 s) because the first embedding
request of a fresh embed-serve process paid every first-load cost inside the 60 s client read
timeout. Task file: `.tmp/kt706/TASK.md` (measurements, scripts, rejected options).

## Facts (measured, 8 GB RTX 5070 laptop, embedding service alone, 2-text query, `.tmp/kt706`)
- Old code (branch r3-cifix-1126): every embed 41-44 s (full SHA-256 of the 4.26 GB checkpoint on
  each load, `unload: on_drain`), cold 71 s.
- HEAD 195f91ae (in-process checkpoint memo, `model_artifacts._verify_file(reuse_verified)`):
  warm and post-drain 21.9-24.9 s, cold 64.4 s (hash ~8 s + first forward ~19-22 s + load).
- Per load at HEAD: `core_model_loading._materialize_copy` (weight read + host-to-device copy)
  ~95 % of the busy samples. Raw checkpoint read 9.5-11.0 s (0.4 GB/s, page cache not retained);
  `safetensors.load_file(device="cuda:0")` 10.7 s; real `from_pretrained` 17.6-28.3 s
  (`HF_DEACTIVATE_ASYNC_LOAD=1` no better); pinned vs pageable host-to-device copy is not the
  limit once the pages are resident (3.6 s for 4.26 GB). The read speed is the floor on this
  machine; why it is 0.4 GB/s is `unmeasured` (disk or on-access scan).
- `nvidia-smi` inventory probe 0.1-1.2 s per load.

## Design (what changed)
- Required profile key `embedding.startup_priming_timeout_seconds` (float > 0 or explicit `null`;
  no default; missing, string, bool, 0, negative, NaN and inf are refused). Committed profiles:
  Qwen3-VL example `180.0`, the other four `null`.
- `ManagedEmbeddingService.prime(timeout_seconds)`: one normal admitted request (input `"x"`,
  protocol-bound test input) under the given deadline instead of `request_timeout_seconds`, then,
  for a zero idle timeout, waits until the worker finished its unload; a cleanup fault raises.
- `create_managed_embedding_app(..., startup_priming_timeout_seconds=...)` runs it in the
  lifespan startup, so the listener answers `/health` only afterwards; a failure logs the code and
  aborts the start (no lazy fallback). It uses the same lease/lifecycle path as a request; nothing
  stays resident (not a warm pool; a warm pool still needs the user's approved profile).
- `Qwen3VLEmbeddingBackendFactory._load`: the live inventory probe now runs in a one-worker pool
  overlapping the artifact verification; it still runs once per load, reads the live free VRAM and
  is joined before admission and before any weight is touched. The probe is not cached: its value
  is live VRAM shared with other services (safety-bound).
- Not built: a custom sequential/pinned loader (c2). The read is the floor; an alternative loader
  would save at most the ~8-12 s from_pretrained overhead and adds a numerics and identity risk.
- `backend_revision` is a profile string and is NOT bumped: the weights, dtype, attention
  implementation and prompts are unchanged, so no served-evidence digest moves and no
  requalification is needed (vector equality is checked in the task file, M7).

## Same rule for the concept pool's restorer (KNOWPRIME)
`knowledge.concept_pool.restorer_priming_timeout_seconds` runs one restorer self-test in the knowledge
listener's start-up ([configs](../../configs/README.md)); committed profiles keep `null`, and nothing
about it is measured on a GPU.

## Verification status
CPU tests (`tests/unit/test_embedding_prime.py`; restorer: `tests/unit/test_knowledge_restorer_prime.py`,
doubles); embedding GPU numbers in the task file (M6, M1-M5, M7).
