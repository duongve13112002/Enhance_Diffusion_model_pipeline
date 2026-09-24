# N029 VLM multilingual weakness and runtime settings coverage

Status: code inspection and analysis of recorded N026 evidence (2026-09-24). No runtime code changed and no new live run. Owner: Claude (user-delegated). Follow-up work is R2 WP9 and WP10 in [R2 task](../../tasks/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md).

## Question and purpose

The user asked why the Vietnamese and structured-prompt cases went wrong in the N026 live runs, and whether the VLM service already supports thinking, reasoning effort, temperature, top-k and similar settings. The user may deploy the VLM with llama.cpp, vLLM or SGLang behind an OpenAI-compatible API. This note lets the next agent or developer start WP9/WP10 without repeating the inspection.

## Findings: the failures are semantic, not parsing

1. Parsing is application-owned (`prompt_segments.py`) and handled tags, JSON string leaves, XML text/attributes, prose and CJK punctuation correctly. The N026 planner produced complete ledgers for C06, vi-mug (after one repair), en-umbrella, xml-umbrella, json-lake and tags-mug.
2. xml-umbrella was correct end to end at plan level. The user's phrase "Vietnamese XML parsed wrong" actually refers to vi-mug and json-lake.
3. json-lake: the observation audit detected the sky violation but the edit instruction described the current sky rather than the target state.
4. vi-mug: the mug recolor was correct, but the audit added spurious table edits that the prompt did not request.
5. zh-mug: the planner could not split the Chinese sentence into atomic excerpts and returned one catch-all excerpt after repair, so it fails closed.
6. Every live run used `thinking: false` with greedy or near-greedy sampling on Qwen3.5-2B UD-Q2_K_XL. Whether the cause is model capacity or prompt/schema design is unproven. WP9 decides it by running Gemini on identical schemas.

## Findings: Gemini wiring

Gemini exists only as the planner fallback (`requirement_planner.gemini_fallback`, `GeminiPlannerFallbackSettings`, model `gemini-3.1-flash-lite`) and as an editor route. `audit_service.py`, `observation_audit.py`, `visual_verifier.py` and `observation_verify.py` call only the configured Qwen vision service. A Gemini comparison of the audit and verifier stages therefore needs a new, explicitly labelled per-stage diagnostic provider. It must not be a hidden fallback.

## Findings: VLM settings coverage (`config.py` `VisionSettings`, `qwen_service.py`, `qwen_client.py`)

| Setting | Current support |
|---|---|
| `thinking`, `reasoning_budget_tokens` | llama.cpp launch flags `--reasoning on/off` and `--reasoning-budget` (`qwen_service.py` command builder); server-wide, needs a restart; validation forces budget 0 when thinking is off and more than 0 when on; nothing is sent to an external endpoint |
| Reasoning effort levels | None for Qwen; only token budget. Gemini editor has `thinking_level: minimal/high` |
| `sampling_temperature`, `sampling_top_p`, `sampling_presence_penalty` | Sent per request through the `openai` SDK (`chat.completions.create`) |
| `sampling_top_k`, `sampling_min_p` | Sent in `extra_body` only for managed llama.cpp; `qwen_client.py` rejects them for external endpoints as "unqualified" |
| Seed, repetition/frequency penalty, stop sequences | Not supported |
| Per-stage settings (planner, audit, verifier) | None; all stages share `vision` |
| Output/context/image tokens, structured output mode, timeouts | Supported and validated |

Current profiles: `configs/dev.yaml` (temperature 0, top-p 0.95, top-k 40, min-p 0.05) and the ignored `configs/evaluation/r1-claude-greedy.local.yaml` (top-k 1, top-p 1.0), both with thinking off.

## Decision impact

- WP10 adds a `vision.runtime` identity (`llama_cpp` | `vllm` | `sglang`) with a runtime adapter. It also adds per-request thinking and budget, seed, penalties, stop sequences and per-stage overrides. Unsupported fields fail at startup. Exact parameter names per runtime must come from official docs and pinned source, never from memory.
- WP9 then compares Qwen with thinking off, Qwen with thinking on and Gemini on vi-mug, json-lake, zh-mug plus the xml-umbrella and tags-mug controls. The cap of about 15 logical Gemini calls is confirmed with the user right before the run.

## Validation still required

The per-runtime parameter support for llama.cpp b10883, vLLM and SGLang is not yet researched. The effect of thinking on Qwen3.5-2B audit quality is not measured. None of the Gemini comparisons has run.
