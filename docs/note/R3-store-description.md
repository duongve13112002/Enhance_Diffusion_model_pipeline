# Pre-PIN store descriptions (R-206, R-258, R-267)

The curator seals source bytes in `knowledge_curator_manifest.prepare_folder_manifest`.
The description planner reads project-local vector-cache frames and passes picture hashes,
concept assertions and those vectors to `reference_representatives.select_representatives`.
The cache identity is formed from the embedding identity, soft token setting and served
preprocessing in `knowledge_production._build_image_projection`. The plan and the review use
the same prepared source. [Operator workflow](../knowledge-platform.md#folder-curation-at-scale)

| Boundary | Primary source | Checked behavior |
|---|---|---|
| Local | `qwen_client.py:974–1053,1747–1785,2098–2123` and installed OpenAI SDK 3.13.0, `resources/chat/completions/completions.py:1875` | Ordered inline pictures, one completion, served-model check and bounded response. Managed leases release through the existing pool. |
| Claude | `claude_client.py:226–265,1099–1250,1325–1647,1927–1956` and installed Anthropic SDK 1.12.1, `resources/messages/messages.py:1603` | Messages accepts the existing image blocks and response mode. The adapter rejects a different model, refusal and truncated output. The named reader ledger holds counts and worst-case USD. |
| OpenAI | `openai_vlm_provider.py:384–471,982–1223`, `openai_vlm_ledger.py:336–384` and installed SDK 3.13.0, `resources/responses/responses.py:2016` | Static ordered transfer receipts, strict role codec, one send, and existing preflight/dispatch count and USD enforcement. The current profile vision contract admits JPEG and PNG. |
| Journal | `knowledge_store_description_run.py`, `os_file_locks.py` | A local journal lock excludes concurrent runs and operator resolutions. Create-only claims precede transport. Validated replies are keyed by request digest, provider and model. A held claim needs an explicit release or skip. |
| Vector fill | `knowledge_store_description_vectors.py`, `managed_embeddings.py:331–370,445–458,519–548` | The local command fills the existing vector cache format with the same serving identity and preprocessing. It owns the bounded queue and closes its workers. |
| Review capacity | `knowledge_store_description.py`, `knowledge_curator_manifest.py` | Each concept shares one character budget. A four-byte UTF-8 character gives the canonical text upper bound. The manifest also budgets evidence, guard heads and chunk digests. |

Implementation checks use synthetic CPU inputs and offline transports. GPU memory and
throughput for the configured image embedding engine are unmeasured. The committed
`configs/services/embedding-qwen3-vl.example.yaml` pins Qwen3-VL-Embedding-2B,
GPU 0, a 6 GiB VRAM budget and a 1 GiB reserve. Live provider, GPU, PIN and visual quality
measurements are pending.
