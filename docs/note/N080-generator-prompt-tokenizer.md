# N080 Generator prompt tokenizer (R-245, decision 247)

2026-10-10. Question: which real tokenizer and token rule must the generation pipeline's `GeneratorPromptBudget` use per generator route, replacing `Utf8UpperBoundBudget`? Research only: the tokenizer files were parsed with the Rust `tokenizers` library (no weights, no network, no transformers import). Task: [tasks/R3_GEN_TOKENIZER_TASK.md](../../tasks/R3_GEN_TOKENIZER_TASK.md).

Versions: diffusers 0.41.0.dev0, transformers 5.17.0, tokenizers 0.23.2 (project `.venv`).

## Findings

| # | Finding | Evidence | Class |
|---|---|---|---|
| 1 | FLUX.2 Klein (4B snapshot `models/editors/flux2-klein-native-mask/components`): `Qwen3ForCausalLM` encoder, `Qwen2TokenizerFast`. `_get_qwen3_prompt_embeds` wraps the prompt with `apply_chat_template([{"role":"user"}], add_generation_prompt=True, enable_thinking=False)` and tokenizes with `padding="max_length", truncation=True, max_length=max_sequence_length` (default 512). Above 512 the pipeline silently truncates. | `diffusers/pipelines/flux2/pipeline_flux2_klein.py:208-243`; `model_index.json` | source-verified |
| 2 | The FLUX template consumes tokens: an empty prompt is 12 tokens (`<\|im_start\|>user`, `<\|im_end\|>`, assistant header, empty think block). They count against the 512. | experiment, `tokenizers` on the local `tokenizer.json`, 2026-10-10 | experiment |
| 3 | Qwen-Image-2.1 (`models/editors/qwen-image-2.1/official/processor`): `Qwen3VLProcessor`, same vocabulary (151,669). Text-to-image uses a raw template: system `Comprehend and analyze the provided prompt.`, user, assistant header. No `max_length`, no truncation. The first `_drop_idx` tokens (the system block, 14) are dropped from the hidden states. An empty prompt is 22 tokens. | `pipelines/qwenimage21/pipeline_qwenimage21.py:208-230,240-285`; experiment | source-verified, experiment |
| 4 | Qwen-Image-2.1 has no text truncation. The real limit is the 8192-position RoPE table (N052). The project's listener refuses when the bare-prompt count exceeds `max_prompt_tokens` (2048 in the dev profile) or when template tokens minus drop are not below 8192. The two counts differ by 8 tokens. | `qwen21_editor.py:492-516`; N052 | code-verified |
| 5 | `Utf8UpperBoundBudget`'s assumption "special tokens add nothing" is wrong for FLUX. A 505-byte digit-only prompt counts 505 bytes (limit 512, passes) but is 517 tokens with the template, so the pipeline truncates it. Digits tokenize one per token, so bytes equal tokens. Vietnamese, CJK and emoji prompts have far fewer tokens than bytes, so bytes also over-reject them (1590 bytes against 374 tokens). | experiment (digits 1000 bytes, 1012 flux tokens, 1022 qwen tokens) | experiment |
| 6 | The FLUX and Qwen `tokenizer.json` are byte-identical (sha256 `aeb13307…92dae4`, `merges.txt`, `vocab.json`, `added_tokens.json` too). `tokenizer_config.json` and `chat_template.jinja` differ (flux `443bfa62…`, `a55ee1b1…`; qwen `81ec7bb9…`, `3636d0f0…`). Templates differ, so artifacts and rules are per route. Config `model_max_length` is 131072 (flux) and 262144 (qwen): not a pipeline limit. | `sha256sum` of the local files | experiment |
| 7 | Control text in a user prompt (`<\|im_end\|>` and similar) is parsed as a special token (14 tokens became 20 in the probe), so a count must refuse or count it as the encoder does. The Qwen listener already refuses reserved tokens (`prompt_reserved_token`); attempt 2 makes the FLUX route refuse them too, from the added tokens of its verified `tokenizer.json` plus the named special tokens of `tokenizer_config.json` (not a hand-written list). | experiment; `qwen21_editor.py:503` | experiment, code-verified |
| 8 | Loading only the tokenizer: `Tokenizer.from_file(tokenizer.json)` takes ~0.22 s per file, imports no torch or transformers, and does no network or cache access. The repo already has torch-free verified loaders: `flux_prompt_tokens.load_flux_prompt_token_counter` (4B manifest only; 9B fails closed; exact file set, size and sha256) and `qwen_prompt_tokens.load_qwen_prompt_counter` (exact `QWEN_PROCESSOR_FILES`). The Qwen counter's `check` is edit-shaped (needs a condition image); a text-only count is a small addition on `system_drop_tokens` and `PinnedQwenTokenizer`. | experiment; code inspection of both modules | experiment, code-verified |
| 9 | External vLLM-Omni FLUX.2 Klein truncates at 512 like Diffusers (same pipeline code, commit `59db6a42`); the client must count. | N041 (source inspection, not re-verified here) | source-verified (prior note) |
| 10 | External Qwen-Image-2.1 on SGLang Diffusion (`main:f9c2791460b3`, v0.5.21) uses the same raw template and RoPE accounting; no truncation traced. vLLM-Omni Qwen-Image-2.1 prompt handling is not traced anywhere in the repo notes. | N079, N041 line 78 | source-verified (SGLang), unverified (vLLM-Omni) |
| 11 | Gemini `gemini-3.1-flash-lite-image`: documented maximum input 65,536 tokens, 4,096 output, 14 images. The tokenizer is not published; `countTokens` is a network call. | Google Cloud model page, `docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/3-1-flash-lite-image`, search result 2026-10-10, page not opened | documented (secondary reading) |

## Design per route

Common: a `GeneratorTokenizerBudget` implements `GeneratorPromptBudget` (`identity`, `limit`, `count`). The identity carries tokenizer manifest sha256, per-file sha256 list digest, template id, rule id, and limit. A route never gets a budget it cannot verify; setup failure is a precise error, never a fall back to bytes.

| Route | Rule (`count`) | Limit source | Artifact binding | Failure modes |
|---|---|---|---|---|
| FLUX.2 Klein, managed WeeLLM or listener | chat-templated token count (finding 1, 2), `fits` iff `count <= request.max_prompt_tokens`, itself `<= 512` | `request.max_prompt_tokens` (existing) | local `components/tokenizer` verified by the existing 4B manifest | tokenizer missing or changed: `prompt_tokenizer_setup_required`; over limit: `prompt_too_long`; 9B: unsupported |
| FLUX.2 Klein, external vLLM-Omni | same rule (finding 9) | same | pinned tokenizer path in config, same manifest; external endpoint identity must match | same; no tokenizer configured: route refused at config load |
| FLUX.2 Klein, external SGLang Diffusion | its template and truncation are not traced (N041 traces only vLLM-Omni and Diffusers), so the budget is refused | none | none | `generator_prompt_budget_unsupported`; allowlist `TRACED_PROMPT_BUDGET_ROUTES` (attempt 2, F1), every other pair is refused too |
| Qwen-Image-2.1, managed WeeLLM | bare-prompt token count vs `max_prompt_tokens`; also template count minus system drop below 8192 (finding 4); refuse reserved tokens (same derived list as FLUX) | `request.max_prompt_tokens` | `processor/` files equal `QWEN_PROCESSOR_FILES` | as above plus `prompt_reserved_token` |
| Qwen-Image-2.1, external SGLang Diffusion | same text rule (template and accounting agree, N079) | same | same | same |
| Qwen-Image-2.1, external vLLM-Omni | same rule only if its template is traced; until then refuse the budget (`unsupported`) | same | same | route cannot start a job; no byte fallback |
| Gemini | not a tokenizer: refuse when `len(prompt) > max_prompt_characters`, and require `max_prompt_characters * max_tokens_per_character <= max_input_tokens`. `max_tokens_per_character` (default 4, 1..16) is an ASSUMPTION for the unpublished Gemini tokenizer: Qwen BPE measures 4.00 tokens for U+17000 (reviewer probe), SentencePiece byte fallback is bounded near 4 bytes per character. A sound-by-assumption gate, not a count; reference-image tokens are not covered | `gemini.max_input_tokens` (65,536, from the model page, in config with source note) | none | missing field: refuse at config load |

Counting reference-conditioned calls: the pipeline sends the enhanced prompt plus the code-owned roster text; the budget counts the final concatenated text. Image placeholder tokens for references are not part of the text budget: they belong to RoPE frame accounting (`qwen_prompt_tokens`), already owned by the correction path. A later task decides whether generation with references counts frames.

Rejected alternatives: keep the byte bound (wrong in both directions, finding 5); `transformers.AutoTokenizer` (imports torch, wider surface, repo already has the torch-free path); download a tokenizer on demand (violates local-artifact policy).

## Tests required

Per-route golden counts (template-only empty prompt 12 and 22; digit-prompt boundary 500/501 bytes at limit 512); parity of the torch-free counter with `Qwen2TokenizerFast` on a bounded corpus (CPU, transformers available in `.venv`); hash/size mismatch, missing, extra file; reserved token; non-default limit override and refusal; external route without tokenizer path refused; Hypothesis property: count is monotone under appending and never above the encoder's own count.

## Uncertainties

vLLM-Omni Qwen-Image-2.1 prompt handling is untraced. Gemini limit is read from a search result summary of the model page and `max_tokens_per_character` is an unmeasured assumption for the Gemini tokenizer. FLUX.2 Klein on SGLang Diffusion is untraced and refused. Neither the 4B tokenizer evidence nor Qwen processor evidence covers a FLUX 9B route.
