> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-EMBED-RENDER task file

Requirement: R-261 (H200 path stays runnable). Decisions 336, 222, 265, 315; CLAUDE.md section 8.

## Step 0 (read-only; no file outside this one changed)

Reproduced (`test_slot -n 2`, `test_vast_host.py` + `test_vast_host_runtime.py`): 22 failed, 272 passed, 3 skipped. Every failure is `render_vast_profile` (`vast_host.py:1560-1566`) not finding `"\n  embedding:\n    provider: managed_local\n"`; the four earlier blocks (vision, vlm providers, verification, artifact_hashes) still match.

Evidence (code inspection, probe `load_runtime_settings` on the worktree configs):
- `dev.yaml` `knowledge.embedding` is now `openai_embeddings` with `dtype: null`: a client of the embedding service (decision 426). It never owns a model.
- The model engine and its dtype live in the standalone top-level `embedding:` section (`EmbeddingServiceSettings.engine.dtype`), only in `configs/services/embedding.example.yaml` (float16, GPU 3, bind 0.0.0.0). `dev.yaml` and `linux-h200.yaml` have no top-level `embedding:` (`settings.embedding is None`).
- The host steps `plan-embedding-verify` / `plan-embedding-smoke` run `embedding-bootstrap` / `embedding-live-smoke --config {config}` with the dev-derived profile. Both go through `assemble_embedding_service_settings`, which reads only `settings.embedding` and raises "embedding service settings are unavailable" when it is None. The pre-loopback `dev.yaml` had no top-level `embedding:` either (`git show c1ac47f7^1:configs/dev.yaml`), so the old marker patched a block these steps never read: a latent gap, not caused by R3-EMBED-LOOPBACK (reasoned from the code; the two CLI commands were not run).

Answer: decision 222's bf16 now has to live in a host embedding service profile (`embedding.engine.dtype`), not in the dev-derived VLM/pipeline profile.

## Proposal (minimal, right layer)

1. Remove the stale marker patch from `render_vast_profile`. `knowledge.embedding` is kept byte for byte (client, no dtype); a `dtype` override there would be a dead write.
2. Add a sibling renderer `render_vast_embedding_profile(service_text, profile)` that takes `configs/services/embedding.example.yaml` and sets `engine.dtype` from `profile.embedding_dtype`, refusing when the `embedding:` / `engine:` / `dtype` marker is missing or not matched exactly once. CLI `profile` writes a second file `configs/evaluation/vast-<gpu>-embedding.local.yaml`. The host plan's two embedding steps pass it as `--config` (a new `{embedding_config}` placeholder).
3. The host does not re-introduce in-process embedding: the smoke runs the service engine standalone, which is what `embedding-live-smoke` already does.

Other pre-loopback assumptions in `vast_host.py` (sweep): exact-once keys under `vision:` (to `segmentation:`), `vlm:\n  providers:` (to `roles:`), `verification:` (to `service_profile:`), `artifact_hashes:` (to `runtime: llama_cpp`), `profile: dev_gemini_8gb` line, `_VLM_BASE_URL_PATTERN`. All match today; the sweep adds a test that renders against the committed `dev.yaml`, so any later drift fails loudly.

Evidence closure: no `IMPLEMENTATION_FILES` scope in `src` names `vast_host.py`, `vast_remote*.py` or `configs/vast/*.json` (Grep on `src`). `embedding_live_smoke.py` binds `config.py` and is unchanged. No evidence manifest needs requalification from this change; to be confirmed with `tests/unit/test_evidence_hash_scopes.py` after the edit.

## Questions (ranked)

1. Should the host embedding profile be derived from `services/embedding.example.yaml` (GPU 3, bind 0.0.0.0, TLS) with host overrides (GPU ids, bind) as profile values, or is a loopback/single-GPU variant (`embedding-b3-single-gpu.example.yaml`) the right base for a 1-GPU Vast host?
2. Is the latent gap (the host embedding steps already could not read the dev-derived profile) in scope here, or a separate task? The proposal fixes it by construction.
3. Is a second generated file acceptable, or should the second renderer's output be appended to the one `vast-l40s.local.yaml`? A standalone service profile forbids the pipeline sections, so a second file is the only valid shape (code inspection: `restrict_standalone_sections`).

## Finish line

22 tests green; test that the rendered embedding profile carries `bfloat16`; refusal tests for a missing marker/section; `ruff format --check`, `ruff check`, mypy; 3-5 mutants. Status: Step 0 only; waiting for PM approval.

Configuration impact (revised after approval): `derived_profile.embedding_dtype` moves to the embedding service profile; `derived_profile.embedding_gpu_id` and `embedding_port` are new required host-profile values (decision 315).

## Result (PM approved the proposal; Q1 loopback base, Q2 in scope, Q3 second file)

Changed: `src/image_correction/vast_host.py` (stale `managed_local` patch removed; `render_vast_embedding_profile`; `_embedding_client`; `_replace_block_values` now raises `VastHostError` for a missing block instead of a bare `ValueError`; `profile` CLI writes both files; `run-plan --embedding-config`; `{embedding_config}` placeholder; the embedding port joins the VLM-port clash check), `configs/vast/l40s-host.json` and `rtx5090-host.json` (`derived_profile.embedding_gpu_id: 0`, `embedding_port: 8093`; the two embedding steps use `{embedding_config}`), `scripts/vast/{common,bootstrap,run_plan}.sh`, `docs/note/N079-vast-gpu-host.md`, `configs/README.md`, tests `test_vast_host.py`, `test_vast_host_runtime.py`.

Checks (focused, `test_slot -n 2`):
- `test_vast_host.py` + `test_vast_host_runtime.py`: 323 passed, 3 skipped (Windows: symlinks, SIGKILL groups). The 22 red tests are green, plus the new ones.
- 7 neighbour files (kit, lifecycle, remote, audit, usd budget, `test_evidence_hash_scopes.py`, editor routes): 594 passed, 2 skipped.
- `ruff format --check`: "3 files already formatted". `ruff check`: "All checks passed!". `mypy src/image_correction/vast_host.py`: "Success: no issues found in 1 source file" (project mypy scope is `src/image_correction`). `bash -n` on the 3 changed scripts: OK.
- Mutants (scratch copy, focused tests): 6 of 6 killed (dtype override dropped, budget key not moved, client-port mismatch allowed, remote bind left on, ValueError leak, GPU-id bound off by one).
- Evidence hash scopes: no scope lists `vast_host.py`; the hash-scope test passed.

Configuration audit:
- dtype: `derived_profile.embedding_dtype`, existing; refusal test exists.
- GPU index and port: new required `derived_profile` values in both committed profiles. Refusal tests: missing, wrong type, out of range, equal to a runtime port. Non-default test: 2 GPUs, port 8094, float32.
- Retained literals: loopback `127.0.0.1`, `allow_remote_bind: false` and `tls.mode: none` (safety-bound, the documented tunnel pairing). The inbound key file is read from the dev client block, not a literal.
- `--embedding-config` / `--embedding-output` defaults mirror the existing `--config` / `--output` L40S defaults; the scripts always pass them.

Not run: the two embedding CLI commands on a host, serving the rendered profile, any GPU.

Deviation to review: the renderer also sets `allow_remote_bind`, `tls.mode`, the certificate and key files and the inbound key (the documented loopback pairing), beyond the four overrides named in the approval. Without them the profile needs TLS files a fresh Vast host lacks and does not match the dev client. Scratch `.tmp/r3-vast-embed-render/` removed.
