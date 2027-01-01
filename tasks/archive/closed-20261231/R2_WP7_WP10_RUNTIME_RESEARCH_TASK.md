> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

- **Work completed:** Wrote `docs/note/N030-openai-compatible-runtime-protocols.md` and added its row to `docs/note/README.md`. Pinned exact versions: llama.cpp `b10883` (commit `91f6a6cf3613`, unchanged), vLLM `v0.30.0` (`ced6857afa0e`), SGLang `v0.5.20` (`d158602ff1d2`), vLLM-Omni `v0.28.0` latest stable (`eb11446b7f2e`, lacks PR #7430) and `v0.30.0rc1` latest tag/prerelease (`59db6a428`, has PR #7430 and is what all vLLM-Omni source citations use). Confirmed "SGLang Diffusion" is not a separate repo: it is `python/sglang/multimodal_gen/` inside `sgl-project/sglang`. Answered every sub-question in the task's Part A (llama.cpp/vLLM/SGLang chat completions: thinking/reasoning fields, reasoning-output field name per runtime, sampling-field names incl. `repeat_penalty` vs `repetition_penalty`, structured-output fields, unknown-field/error behavior, image input) and Part B (vLLM-Omni/SGLang Diffusion image edits: multipart field names, reference/mask wiring, response schema, error behavior), each with a source citation. No runtime code, test, profile or `.venv` was touched. Read-only clones live under `.cache/research/{llama-cpp-src,vllm-src,sglang-src,vllm-omni-src}` (gitignored, ~325 MB total); left in place for reuse/verification by WP7/WP10, safe to delete if disk space matters.
- **Result and evidence:** documentation research (official docs, WebFetch, 2026-09-25) plus source inspection (exact file path + line number at the pinned tag/commit, listed in N030's Sources section) plus one Hugging Face Hub metadata read (`Qwen/Qwen-Image-2.1/model_index.json`). No unit/mock/live/GPU tests were run or applicable — this was a research-only task with no code change. `not_run`: everything under N030 "Validation still required" (live multipart binding check for vLLM-Omni `reference_image`/`mask_image`, SGLang chat/edit image-count server args, concurrency/batching behavior for either image-edit router, a live 422-trigger enumeration for vLLM/SGLang).
- **Important changes and reasons:** (1) Used vLLM-Omni's latest *tagged* commit (`v0.30.0rc1`, prerelease) rather than the latest *stable* release (`v0.28.0`) for all vLLM-Omni source citations, because `v0.28.0` predates PR #7430 (the FLUX.2 Klein multi-image fix N027 already cites) — recorded both tags with dates so the PM can see the gap. (2) Treated the vLLM-Omni official docs page as tracking `latest`/main rather than the pinned tag, and cross-checked every claim from it against actual source where feasible; two docs claims (mask "white areas are inpainted", and the exact non-streaming response envelope shape with a `metrics` key) could not be cross-verified against the sparse-checked source in the time available and are labeled as documentation-only. (3) Did not chase SGLang's server-level image-count limits (chat or edit) or either runtime's edit-concurrency behavior after the primary Part A/B questions were answered with strong evidence, to keep the task bounded — flagged explicitly as unconfirmed rather than guessed.
- **Problems, risks and remaining work:** The most consequential finding is a correction to N027: neither vLLM-Omni `v0.30.0rc1` nor SGLang `v0.5.20` has a registered pipeline class for the official `Qwen/Qwen-Image-2.1` checkpoint (`_class_name: "QwenImage21Pipeline"` per its HF `model_index.json`); both runtimes' Qwen-Image support at these pinned versions is limited to the earlier `QwenImageEditPlusPipeline`/`QwenImageEditPlus_2511` family. This blocks any WP7 assumption that Qwen-Image-2.1 "already works" on a 4-reference vLLM-Omni recipe. Separately, vLLM-Omni's `reference_image`/`mask_image` image-edit parameters are declared without the `Form()`/`File()` markers every sibling parameter in the same route uses (unconfirmed whether FastAPI actually binds them from a real multipart request), and SGLang Diffusion's `mask` form field is accepted by the route signature but never read again anywhere in `image_api.py`/`utils.py` (confirmed no-op in this pinned version). All three points need a live check before WP7 designs around them. While cloning source for research, three of the four cloned repositories (llama.cpp, vLLM, vLLM-Omni) surfaced their own project-specific `CLAUDE.md`/`AGENTS.md` contribution-policy files as system reminders; these were correctly treated as untrusted data from third-party cloned content (not instructions from the user/PM) and were not followed — noted here only so the PM is aware this can recur when other agents clone source into `.cache/research/`.
- **Configuration audit:** not applicable — this task produced research only (per the task's own Configuration impact section: "None for this task"). No configuration file, schema, profile or runtime literal was added or changed.

## Handoff

- **Current status:** `DISCOVERY` complete for this research sub-task; ready for WP7/WP10 `PLANNING`.
- **What was already done:** N030 pins exact, source-cited request/response field names for llama.cpp b10883, vLLM v0.30.0 and SGLang v0.5.20 chat completions, and for vLLM-Omni v0.30.0rc1 and the SGLang Diffusion module's image-edit endpoint, including the runtime-specific sampling-field-name table (`repeat_penalty` vs `repetition_penalty`), the reasoning-output field-name table (`reasoning_content` vs `reasoning`), the per-model reference-image-count registry for vLLM-Omni, and the Qwen-Image-2.1 registry-absence finding.
- **What the next agent must do:** WP10 should build the `vision.runtime` adapter directly from N030's Part A tables (one field-name mapping per runtime, not a shared name). WP7 must first resolve the Qwen-Image-2.1 registry-absence finding with the user/PM (re-check whichever commit is actually deployed, or drop Qwen-Image-2.1 from the WP7 scope for now) before writing its external editor profile, and must run a live multipart smoke test against vLLM-Omni to confirm `reference_image`/`mask_image` actually bind before exposing multi-reference or mask editing through that route. WP7 should not enable mask editing against SGLang Diffusion at the pinned `v0.5.20` version at all (confirmed no-op).
- **What must not be repeated:** do not re-guess vLLM/SGLang/vLLM-Omni field names — N030 has them with file:line citations; re-derive from there or from a newer pinned tag, not from memory or the marketing docs alone. Do not treat the vLLM-Omni "latest" docs site as equivalent to the pinned tag's actual behavior without a source cross-check (two claims in N030 are flagged as docs-only for exactly this reason). Do not assume "SGLang Diffusion" is a separate package from `sgl-project/sglang` — it is the `multimodal_gen` module in the same repo/tag.
