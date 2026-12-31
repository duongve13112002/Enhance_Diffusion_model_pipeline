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
| Journal | `safe_artifact_io.py:49–74,112–199` | A create-only claim precedes transport. A canonical completed reply is published after roster and digest validation. A claim without a reply requires reconciliation. |

Implementation and tests use CPU and labelled doubles. Live provider, GPU, PIN and
visual quality measurements are pending.
