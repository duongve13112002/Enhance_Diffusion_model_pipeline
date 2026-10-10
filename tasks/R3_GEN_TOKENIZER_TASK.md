# R3-GEN-TOKENIZER task (R-245, decision 247)

## Task brief

- **Role / model:** AI Engineer researcher, Sonnet 5.5, effort medium (research attempt). Implementation attempt: to be assigned by the PM.
- **Objective:** the generator prompt budget uses the selected generator's real tokenizer from its local snapshot (user: "Cần tokenizer thật ngay") before the 8 GB end-to-end run. No UTF-8 byte proxy.
- **Current status:** research done, note [N080](../docs/note/N080-generator-prompt-tokenizer.md). No runtime code written.
- **What was already done:** read GEN-PIPELINE (`Utf8UpperBoundBudget`, `GeneratorPromptBudget` protocol in `prompt_enhancement.py:259`), installed diffusers pipelines, local tokenizer files, existing torch-free counters.
- **What the next agent must do:** implement the plan below on top of the merged GEN-PIPELINE branch (`r3-gen-pipeline-20261010`); this base does not contain `generation_pipeline_runtime.py`.
- **What must not be repeated:** the template and truncation research (N080); do not reintroduce a byte estimate, a `transformers` import, or a network fetch.

### Research required before code

Answered in N080 (questions 1-4). Open: vLLM-Omni Qwen-Image-2.1 text template and truncation (trace source before enabling that route); confirm the Gemini limit by opening the model page.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Class |
|---|---|---|---|---|
| FLUX.2 Klein encoder, template, limit, overflow | diffusers 0.41.0.dev0 `pipeline_flux2_klein.py:208-243`; local `model_index.json` | raw | Qwen3 chat template, `truncation=True`, 512, silent truncation | source-verified |
| Template tokens, FLUX | `tokenizers` 0.23.2 on local `tokenizer.json` | raw | empty prompt = 12 tokens | experiment |
| Qwen-Image-2.1 template and limit | `pipeline_qwenimage21.py:208-285`; N052; `qwen21_editor.py:492-516` | raw | raw template, no truncation, 14-token system drop, empty = 22, RoPE < 8192, listener limit on bare count | source-verified |
| Byte bound validity | experiment, 1000 digits | raw | 1000 bytes = 1012 FLUX tokens: the "special tokens add nothing" assumption fails; bytes also over-reject non-ASCII 4x | experiment |
| Tokenizer artifacts | `sha256sum` of local files | raw | FLUX and Qwen `tokenizer.json` identical (`aeb13307…`); config and template differ | experiment |
| Tokenizer-only load | `Tokenizer.from_file`, repo loaders | raw | 0.22 s, torch-free, offline; verified loaders exist (4B FLUX, Qwen processor) | experiment, code-verified |
| External FLUX / SGLang Qwen | N041, N079 | summary | vLLM-Omni FLUX truncates at 512; SGLang Qwen same template | source-verified (prior notes) |
| External vLLM-Omni Qwen | none | none | untraced | unverified |
| Gemini limit | Google Cloud model page for `gemini-3.1-flash-lite-image` | summary (search result) | 65,536 input tokens | documented |

### Configuration impact

| Item | Source | Notes |
|---|---|---|
| `generation_pipeline.generators.<id>.client.prompt_budget` (new, required for `openai_images` generators) | `GenerationClientSettings` in `image_generation_client.py`, `configs/*.yaml`, examples | fields: `rule` (`flux2_klein_chat` or `qwen_image21_t2i`), `tokenizer_path` (under `models/`), `tokenizer_manifest_sha256`; the limit stays `request.max_prompt_tokens` |
| Gemini `max_input_tokens` (new) | `GeminiGeneratorSettings` | documented limit with a source note; no tokenizer |
| Profiles | all five (dev, h200, vast, examples) | dev: FLUX 4B tokenizer dir and Qwen processor dir already on disk; hosts without them keep the generator disabled |

### Implementation plan (later attempt)

1. New `generation_prompt_budget.py`: `GeneratorTokenizerBudget` (`identity`, `limit`, `count`) with two rules. FLUX: wrap `load_flux_prompt_token_counter`; `count` is the templated count. Qwen: add a text-only count to `qwen_prompt_tokens` (reuse `load_qwen_prompt_counter`'s verified-file path, `system_drop_tokens`, `reserved_tokens`): bare count against the limit, template-minus-drop below 8192, reserved token refusal.
2. Identity: tokenizer manifest sha256, per-file digests, rule id, template id, limit; recorded in the pipeline evidence.
3. Replace `Utf8UpperBoundBudget` in `generation_pipeline_runtime.prepare_prompt`; no fallback. Setup error maps to the existing prompt-budget refusal path, with a distinct code `prompt_tokenizer_setup_required`.
4. Config validation: every enabled `openai_images` generator needs `prompt_budget`; `vllm_omni` + Qwen refused until traced; 9B FLUX refused; path containment under `models/`; build the counter once per generator and keep it for the process (thread-safe, serialized).
5. Gemini: character and documented-token gate; never labelled a token count.
6. Docs once at acceptance: README, example profiles, `implementation-notes.md`, lesson on the false assumption (finding 5).

### Tests

Per N080 "Tests required", plus: config override and refusal per new field; sibling sweep for Unicode (CJK, emoji, Vietnamese, NUL, lone surrogate, control-token text); mutants limited to the changed lines (rule selection, limit comparison, drop count).

### Configuration audit (plan)

| Value | Path | Validation | Profile | Test | Literal class |
|---|---|---|---|---|---|
| prompt rule | `client.prompt_budget.rule` | enum | all | override and refusal | configurable |
| tokenizer dir | `client.prompt_budget.tokenizer_path` | under `models/`, links resolved | dev, h200, vast | outside-path refusal | configurable |
| manifest hash | `client.prompt_budget.tokenizer_manifest_sha256` | 64 hex, equals approved manifest | all | mismatch refusal | artifact-bound |
| limit | `request.max_prompt_tokens` (existing) | FLUX <= 512 | all | existing and boundary test | configurable |
| Gemini limit | `gemini.max_input_tokens` | 1..1048576 | dev | override, refusal | configurable |
| 512 ceiling, 8192 RoPE, system prompt text | existing constants | n/a | n/a | existing | artifact-bound / protocol-bound |

### Not run

No mutants, no tests (research only). GPU, vLLM-Omni Qwen trace and Windows/Ubuntu: `not_run`.
