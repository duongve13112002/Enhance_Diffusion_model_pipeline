# N029 VLM multilingual weakness and runtime settings coverage

Status: code inspection and analysis of recorded N026 evidence (2026-09-24). No runtime code changed and no new live run. Owner: Claude (user-delegated). Follow-up work is R2 WP9 and WP10 in [R2 task](../../tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md).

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

## Addendum 2026-09-26: WP9-A diagnostic arm implemented (CPU only)

The Gemini wiring finding above is resolved for evaluation only. `vlm_diagnostic` is a new profile section, `src/image_correction/vlm_diagnostic.py` is the stage client, and `scripts/wp9_gemini_diagnostic.py` is the driver.

- **Parity:** one `VlmStageRequest` holds the prompt revision, system and user text, ordered images and schema. It is sent unchanged to Qwen and to Gemini, and every arm uses the same parse-and-validate function. A CPU test captures both wire bodies and compares them.
- **Schema projection:** Gemini receives the stage schema projected onto its documented subset (checked against google-genai 2.23.0 and the structured-output docs). `const` becomes a one-value `enum`, and `pattern`/`minLength`/`maxLength` are dropped from the provider schema. Every arm's reply is re-checked against those original constraints (`check_schema_constraints`), because the stage validators alone accept, for example, audit evidence with a double quote, a newline or a backslash. Whether the live API accepts every projected schema is unverified; N010 recorded HTTP 400 on 8 of 9 schema-bearing Flash-Lite planner requests.
- **Runbook (QA fix rounds):** run a one-call canary first (a local one-case file and `--gemini-stages planner`, dry run planning exactly one call) and continue only when it returns a model reply. The driver stops at the first systemic rejection (4xx, rate limit, credential failure, exhausted budget, deterministic local failure) and records the unspent slots. After the canary, user decision 42 applies: The canary is one planner call with `provider_json_schema`. If it returns a model reply, run the full plan with `provider_json_schema`. If it returns `http_400` or another schema-type 4xx, run the full plan with `--response-format prompt_only` (1 + 10 = 11 of the 15 slots). On `rate_limited` (429), `http_401`/`http_403` or `credential_failure`, stop and report to the user: changing the format cannot help. The driver prints this as `canary next step: ...` and records it as `next_step` in the canary manifest.
- **Parity caveats:** the arms keep their own output caps (Gemini `vlm_diagnostic.max_output_tokens` 8192 in `dev.yaml`; Qwen `vision.max_output_tokens` 8192 (4096 when this note was written; R3-TOKEN-CONFIG), with the thinking-on budget spent inside it) and their own `max_response_bytes`. A truncation in one arm only can be a cap difference, not a model difference. Whether Gemini counts thinking tokens against `max_output_tokens` was not verified. The plan and manifest record these values under `parity_caveats`.
- **Budget:** the durable `diagnostic` role of `GeminiCallLedger` enforces `max_paid_calls`. The ceiling was at most 15 until user decisions 47 and 48 raised it to 25. One attempt per call; no retry.
- **Scope:** the five tracked cases have no verification candidate, so the plan has at most 10 Gemini calls: planner and audit per case. Which stored candidates to verify is a PM decision approved, decision 159.
- **Manifest:** a live run writes `runs/<root>/<label>/wp9-manifest.json`. It binds per-arm, per-stage outcomes, evidence-record hashes, token usage and latency, and records ledger counts before and after. Record the live comparison result here from that manifest.

Status: CPU tests with test doubles only (`mock_contract`). No Gemini or Qwen live call has run.

## Addendum 2026-09-26: WP9 live runs and the schema rejection (cloud live, GPU live)

The evidence is under `runs/wp9-gemini-diagnostic/<label>/`, which is ignored. The Gemini model is gemini-3.1-flash-lite (google-genai 2.23.0, `thinking_level: minimal`). Qwen3.5-2B ran through the managed llama.cpp with thinking off and on (budget 1024).

- **`canary`** (1 call, `provider_json_schema`):
  - The vi-mug planner request got HTTP 400.
  - At that point the driver kept only the status code, so its "schema rejected" label was an inference.
- **`full-prompt-only`** (10 calls; decision 42):
  - All 30 stage results were valid against the full original schema: planner and audit for 5 cases, with the arms Qwen off, Qwen on and Gemini.
  - This ruled out the key and `thinking_level` as the cause.
  - The per-case comparison is in its `wp9-manifest.json`.
- **Diagnosis (user decision 47, 4 calls).** Google's error status and message are now recorded.
  - **`schema-probe`:** `INVALID_ARGUMENT`, with only "Request contains an invalid argument.", so Google gave no field detail.
  - **`probe-int-enum`**, integer `enum` left out: still 400.
  - **`probe-array-bounds`**, integer `enum` and `minItems`/`maxItems` left out: a valid reply.
  - **`probe-bounds-only`**, only `minItems`/`maxItems` left out: a valid reply.
- **Finding:** gemini-3.1-flash-lite rejects the planner schema's array bounds (`minItems: 1` and `maxItems: 512`) with a generic `INVALID_ARGUMENT`.
  - The structured-output documentation lists both keywords as supported.
  - Integer `enum` and `additionalProperties: false` are accepted.
  - Which of the two bounds, or which size of `maxItems`, triggers the rejection was not isolated.
  - This probably also explains N010's 400s on schema-bearing Flash-Lite planner requests. That is not re-verified.
- **Fix:** `minItems`/`maxItems` are now local-only in the Gemini projection. They are re-checked on every arm after its stage validator (`check_structural_constraints`).
- **Ledger:** 15 of 15 slots were used after these runs. The schema-arm re-run uses the raised ceiling of 25 (15 + 10).

### Schema-arm re-run with the fix (`full-schema-fixed`, commit `66f46bc`, 10 calls, ledger 25 of 25)

- **Live fix check:** all 10 Gemini calls with `provider_json_schema` returned valid replies. That is planner and audit for 5 cases, with no HTTP error.
- **Planner requirement ledger complete**, identical in the `prompt_only` and fixed-schema runs:

| Case | Qwen thinking off | Qwen thinking on (budget 1024) | Gemini Flash-Lite |
|---|---|---|---|
| vi-mug | no (`segment_not_atomic`) | yes | yes |
| json-lake | yes | no (`segment_uncovered`) | yes |
| zh-mug | no (`segment_not_atomic`) | no (`segment_not_atomic`) | yes |
| xml-umbrella | yes | yes | yes |
| tags-mug | yes | yes | yes |
| **Total** | **3/5** | **3/5** | **5/5** |

- **Audit stage:** every arm is schema-valid on every case. Whether the audit verdicts are correct was not scored by this driver.
- **Cost of thinking:** Qwen with thinking on used about 1,080 to 1,150 output tokens, against 70 to 190 with thinking off.
  - Planner latency rose from about 0.8–1.5 s to about 6.4–7.2 s, and audit latency from about 3.9 s to about 9.5 s.
  - Thinking fixed vi-mug but broke json-lake, so it is not a reliable fix for the multilingual planner weakness.
- **Gemini:** 1.3–2.3 s per planner call, 99–360 output tokens.
- **Determinism:** the Qwen arms produced identical outcomes and output-token counts in both runs.
- **Conclusion (evaluation only; Gemini is not a production fallback):**
  - The multilingual planner weakness from N026 reproduces on Qwen3.5-2B: vi-mug and zh-mug are not atomic.
  - A stronger model resolves it on these 5 cases. Thinking on Qwen does not.
  - Qwen remains the first VLM (CLAUDE.md section 10). Any change of planner model or prompt is a user decision.
