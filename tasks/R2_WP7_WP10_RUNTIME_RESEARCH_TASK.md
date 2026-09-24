# R2 WP7/WP10 runtime protocol research (vLLM, vLLM-Omni, SGLang, llama.cpp)

## Task brief

- **Task name:** R2-WP7-WP10-RUNTIME-RESEARCH.
- **Responsible role:** Researcher (delegated), PM review.
- **Task difficulty and assigned model:** Medium. Host Claude Code, model Claude Sonnet 5 through the general-purpose agent with `model: sonnet` (planned definition `sonnet-researcher-medium`; not loaded in this PM session, see R2 decision 17).
- **Reasoning effort and reason:** planned `medium`: documentation and pinned-source reading with a written note. Constraint: this session cannot set per-agent effort; the agent inherits the session effort.
- **Preloaded skills:** `handoff-report` (read `.claude/skills/handoff-report/SKILL.md` first).
- **Objective:** produce the exact, version-pinned protocol facts that WP7 (external image-edit profiles and test-only mock servers) and WP10 (provider-aware VLM settings and test-only mock servers) will implement, so no parameter name is guessed.
- **Current status:** `DISCOVERY`.
- **What was already done:** N027 cites vLLM-Omni `/v1/images/edits` (multi-image limited to four references for FLUX.2 Klein, PR 7430) and SGLang Diffusion's OpenAI-compatible API with Qwen-Image-2.1 support; N029 lists current VLM settings support. Managed llama.cpp is pinned at b10883.
- **Scope and affected files:** new note `docs/note/N030-openai-compatible-runtime-protocols.md`, its row in `docs/note/README.md`. Research copies only under `.cache/research/`. No runtime code, test, profile or `.venv` change.
- **Expected output:** one note with tables per runtime and version.
- **Acceptance criteria:** every field has a source (official doc URL with access date, or file path and line in the pinned source at an exact tag/commit); unconfirmed items are marked unconfirmed; no invented names.
- **Constraints and security cautions:** no installs into `.venv`; no credentials; no calls to any paid API; read-only network access to documentation, GitHub and PyPI is allowed.
- **What must not be repeated:** guessing vLLM/SGLang parameter names (R2 handoff); treating a documentation claim as project qualification.

### Configuration impact

None for this task: it produces research only. The findings feed WP7/WP10 configuration (`vision.runtime`, per-runtime field mapping, external editor provider/runtime identity), which those tasks will audit.

## Questions to answer

Pin the runtime versions first: the latest stable release of vLLM, vLLM-Omni, SGLang (and SGLang Diffusion if versioned separately) as of the access date, with release tag and commit. Keep llama.cpp at b10883 (and note which behaviors differ in the latest release, if relevant).

### A. VLM chat completions (WP10) for llama.cpp b10883 server, vLLM and SGLang

For `POST /v1/chat/completions` with image input, per runtime and version: supported per-request fields and exact names/locations (top-level vs `extra_body`) for:
1. thinking on/off for Qwen3/Qwen3.5-family chat templates (for example `chat_template_kwargs.enable_thinking`), and whether a thinking token budget exists per request;
2. how reasoning output is returned (`reasoning_content` or other), and whether reasoning tokens count against `max_tokens`/`max_completion_tokens`;
3. `temperature`, `top_p`, `top_k`, `min_p`, `presence_penalty`, `frequency_penalty`, `repetition_penalty` (or `repeat_penalty`), `seed`, `stop`;
4. structured output: `response_format` with `json_schema` and `json_object`, grammar backends, any other guided-decoding field names;
5. what happens with an unknown or unsupported field (ignored, 400, 422) and the error body shape;
6. image input limits and formats (data URL, multiple images).

### B. Image editing (WP7) for vLLM-Omni and SGLang Diffusion

For `POST /v1/images/edits` (or the documented equivalent) with FLUX.2 Klein and Qwen-Image-2.1, per runtime and version:
1. request encoding (multipart field names for the source image, ordered references and mask; JSON alternative if any);
2. supported fields (prompt, `n`, `size`, `seed`, steps, guidance, strength, `response_format`, output format) and exact names;
3. reference-image limits per model and what happens when exceeded;
4. mask support and mask semantics (which color means edit), if any;
5. response schema (`data[].b64_json`, `url`, usage, timing) and error statuses/body shape;
6. concurrency or batching behavior that is documented.

## Completion report

- **Work completed:** pending.
- **Result and evidence:** pending.
- **Important changes and reasons:** pending.
- **Problems, risks and remaining work:** pending.

## Handoff

- **Current status:** pending.
- **What was already done:** pending.
- **What the next agent must do:** WP7 and WP10 implement from N030.
- **What must not be repeated:** pending.
