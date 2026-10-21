# R3-WINDOW-D7D8: FLUX global-edit planning and the external embedding probe

Requirements: R-254, R-255, R-258, R-261. Decisions 299c, 336, 364(3), 424. Status: code and CPU tests built; **live steps `not_run`** (below).

## What it is

- **D7.** `plan_images_edit_qualification` no longer demands a `strength` for a binding that is the FLUX global projection, even when the shared listener lists `strength` for the native route (`images_edit_qualification.py`, rule of `config.py` `binds_flux_global_projection`). The native route still demands a float strength that differs from the profile default.
- **D8.** `image_correction embedding-probe` produces the capability evidence that `knowledge-serve` loads for an `openai_embeddings` knowledge embedding. Usage and behaviour: [knowledge-platform.md](../knowledge-platform.md#producing-the-external-embedding-evidence).

## Prompt owner for the window (Q1, settled by code reading)

The service treats a request without the role header as `embedding.api.default_input_kind` (`embedding_server.py:546-561`; every tracked service profile says `query`) and applies the Qwen instruction to every `query` text (`managed_embeddings.py:664-671`). `prompt_owner: client` + `forbid` therefore embeds documents as instructed queries and wraps queries twice. The window knowledge profile uses `prompt_owner: server`, `backend_extension_policy: input_kind_header_v1`, `instruction: null`; the evidence is then the role probe. The tracked `external-knowledge.example.yaml` still says `client` + `forbid` (follow-up task).

## Window re-run steps (after the PM merges and the window worker rebases)

D7, step `07g` (RAM gate 16,000 MB as before):

1. Hand edit in the arm profile: `flux_global_edit.mode: qualification`.
2. Run `07g-flux-global` (the global-edit qualifier through `tools/chain-flux5.ps1`, same command as the failed run).
3. On a pass: rebind the `flux2-klein-global-images-edit` evidence path and sha in the three arm profiles with `rebind_evidence.py`, then set the listener `flux_global_edit.mode` to the value the report prescribes.
4. Composition check: the global route is no longer FAILED.

D8, in order:

1. User or PM: create the owned dummy `.secrets/embedding-service.api-key` (the loader accepts only a direct `.secrets/` child; agents never touch `.secrets/`).
2. Window worker: write the external `knowledge.embedding` block (server owner, `input_kind_header_v1`, `instruction: null`, endpoint `http://127.0.0.1:8093/v1`, placeholder 64-hex sha, evidence path under `runs/`) into the arm profiles, and a keyless loopback embedding service profile on port 8093 (`default_input_kind: query`).
3. Start `embedding-serve --project-root . --config <8093 profile>` (RAM gate 10,240 MB); record its PID.
4. `embedding-probe --project-root . --config <arm profile> --output-dir runs/r3-gpu4/20261017-w4/knowledge-embedding --probe-text "<one sentence>" --confirm-live`; record the printed `sha256`.
5. Rebind `capability_evidence_path/sha256` in every arm profile (the CLI never does).
6. Start `knowledge-serve` (8092); `POST /knowledge-v1/index/builds` (Idempotency-Key), poll ready, expect `indexedRecords 70`; `GET /index/status` etag; `POST …/activate` with `If-Match`; curator calls carry no service key.
7. Stop `knowledge-serve`; each arm starts `embedding-serve` + `knowledge-serve` + the FLUX listener + VLM; teardown stops every recorded PID, ports 8092/8093 free, VRAM 0.

## Verification status

| Claim | Class |
| --- | --- |
| D7 fix, probe module and CLI behave as described | CPU tests with a labelled loopback double and unmocked plan calls (see the task file for the exact run); not live |
| A keyless embedding listener ignores the client's bearer key | read-only code evidence only (`service_boundary.py:128-133`); **unverified live** |
| The probe proves retrieval quality | **No**; transport, identity and shape only |
| Embedding service VRAM sharing with the FLUX listener and VLM during arms | **unmeasured** (GPU lease only) |

## Known limits

- **Resolved by R3-EMBED-LOOPBACK (decision 426; branch `r3-embed-loopback-20261018`, merge after the GPU window):** `config.py` no longer demands `allow_remote_endpoint` for a literal loopback embedding endpoint (non-loopback keeps flag + HTTPS + key), and `dev.yaml`, `linux-h200.yaml`, `evaluation/r3-gen-8gb*.example.yaml`, `external-knowledge.example.yaml` and `services/knowledge.example.yaml` carry the server-owned external block with an unqualified evidence placeholder. The window may keep `allow_remote_endpoint: true`. Evidence: CPU tests only (`tests/unit/test_knowledge_embedding_loopback.py`); nothing live.
- The key file must exist under `.secrets/`; a dummy elsewhere is refused by design.
