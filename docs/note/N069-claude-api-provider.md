# N069 Anthropic Claude as a config-selectable cloud VLM provider

Date: 2026-10-08. Scope: research only; no code edited, no API call made, nothing installed. Code read at `r3-integration` worktree commit `eee5738` (paths under `src/image_correction/`). Nothing under `.secrets/` was opened; the key file name `.secrets/claude.api-key` comes from the task brief.

Evidence classes: `doc` = official page at https://platform.claude.com/docs (read 2026-10-08; most pages came back raw, structured-outputs, prompt-caching, stop-reasons, PyPI, README and httpx2 pages came back as tool summaries); `source` = `anthropic==1.12.1` wheel unpacked under `.cache/research/n069-anthropic-sdk/` (deleted after inspection; re-download to re-check; sha256 `1c1469bb3f4118291756816b7850cc839f17b2be5cdc99c8fde3890a61a49ca2`, uploaded 2026-10-08); `code` = repo reading; `assumption` = not confirmed.

## 1. Question and project need

Add Claude (Anthropic Messages API) as a cloud VLM option for planner fallback, audit, verification, prompt enhancement, R3-E2E comparison and a draft rater (user decisions 188c, 189, 190b, 191 as given in the brief). Off by default, needs `policy.allow_cloud`, any validated Claude model id, key at `.secrets/claude.api-key`, durable call ledger, at most 60 successful calls in PM evaluation. Mirrors Gemini wiring.

## 2. Answers from primary sources

### Q1 SDK

| Fact | Value | Class |
|---|---|---|
| Latest `anthropic` | 1.12.1, released 2026-10-08 (1.12.0 on 2026-10-07); `requires_python >=3.10` | doc (PyPI), source `_version.py` |
| Dependencies | `anyio>=4.1,<5`, `docstring-parser>=0.15,<1`, `httpx2>=2.0,<3`, `jiter>=0.4,<1`, `pydantic>=1.10,<3`, `sniffio`, `typing-extensions>=4.14`; extras aiohttp, aws, bedrock, vertex, mcp, webhooks | doc (PyPI JSON) |
| HTTP stack | `httpx2` (fork of httpx; SDK rejects a plain `httpx` client with `TypeError`); httpx2 2.13.1 needs `httpcore2==2.13.1`, `anyio>=4.10`, `idna>=3.18`, `truststore>=0.10` | doc (SDK page, PyPI httpx2) |
| Explicit key | `Anthropic(api_key=...)`/`AsyncAnthropic`; an explicit credential argument stops credential env reads (`_client.py:188-224`) | source |
| Env leaks even with explicit key | `base_url` falls back to `ANTHROPIC_BASE_URL` (`_client.py:233-234`); `ANTHROPIC_CUSTOM_HEADERS` is merged into default headers unconditionally (`:243-250`) | source |
| Retries and timeout | `max_retries` default 2 (retries 408/409/429/>=500/connection errors, honours `retry-after`, `retry-after-ms`, `x-should-retry`); default timeout 600 s, connect 5 s; `max_retries=0` disables retries | doc + source `_constants.py`, `_base_client.py:806-872` |
| Proxy | `base_url=` plus `http_client=DefaultHttpxClient(proxy=..., follow_redirects=...)`; default client sets `follow_redirects=True` and TCP keep-alive (`_base_client.py:930-932`) | doc + source |
| Disk writes | Only the credential-file/profile providers (`lib/credentials/_providers.py:468-473`, home config dir) and the optional tool helpers write files; both are skipped with an explicit `api_key` and no tools. No SDK cache dir found. | source (grep), not a runtime proof |
| Errors | `APIStatusError.status_code`, `.request_id` (from `request-id` header); classes `BadRequestError 400, AuthenticationError 401, PermissionDeniedError 403, NotFoundError 404, ConflictError 409, RequestTooLargeError 413, UnprocessableEntityError 422, RateLimitError 429, InternalServerError, ServiceUnavailableError 503, OverloadedError 529, DeadlineExceededError 504`; `APIConnectionError`, `APITimeoutError` | source `_exceptions.py` |
| Helpers | `anthropic.transform_schema` exported (`__init__.py:47`); `messages.parse` exists; `client.models.retrieve(model_id)` and `.list()` exist; `message._request_id` | source |

### Q2 Images

| Fact | Value | Class |
|---|---|---|
| Block | `{"type":"image","source":{"type":"base64","media_type":...,"data":...}}`; also `url` and `file_id` sources | doc vision |
| Media types | `image/jpeg`, `image/png`, `image/gif`, `image/webp`; the project's png/jpeg/webp set (`requirement_planner.py:150`) needs no conversion | doc |
| Limits | 8000x8000 px; 10 MB base64 per image (direct API); request body 32 MB (413 above); 100 images per request on 200k-context models, 600 on others (Haiku 5.5 is 1M context); above 20 images in one request a stricter per-image pixel limit applies (resize to <=2000 px or keep <=20) | doc vision, errors |
| Resize and tokens | tokens = `ceil(w/28)*ceil(h/28)`; standard tier long edge 1568 px / 1568 tokens; "Claude 4.7 and later" high-res tier 2576 px / 4784 tokens. Haiku 5.5 is later than 4.7, so high-res is an inference, not stated for it | doc; inference |
| Order and labels | Images before text recommended; with several images introduce each with a short text label (`Image 1:`). Gemini code does `IMAGE_LABEL: <label>` before each image then user text (`vlm_diagnostic.py:1018-1026`); reuse that layout | doc; code |
| Metadata | Claude reads no image metadata; images are not stored beyond the request | doc FAQ |

### Q3 Structured output

| Fact | Value | Class |
|---|---|---|
| Parameter | GA: `output_config={"format":{"type":"json_schema","schema":{...}}}`, no beta header. Deprecated `output_format` needs beta header `structured-outputs-2025-11-13` and 400s without it | doc structured-outputs |
| Models | Listed: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-fable-5-1`, `claude-haiku-4-5-20251001`, `claude-sonnet-4-5-20250929`, `claude-opus-4-5-20251101`, 4.6/4.7/4.8 Opus, 4.6 Sonnet, others. Models API has `capabilities.structured_outputs` per model | doc |
| Supported | object/array/string/integer/number/boolean/null, `enum` (scalars), `const`, `anyOf`, `allOf` (limited), `$ref/$defs` (internal), `default`, `required`, `additionalProperties:false` (mandatory), `minItems` 0 or 1 only, simple regex `pattern` (classes, groups, simple quantifiers) | doc |
| Rejected (400) | recursion, `minimum/maximum/multipleOf`, `minLength/maxLength`, `minItems>1`, `additionalProperties` other than false, backreferences, lookaround, `\b`, big `{n,m}`. `maxItems` is not mentioned (treat as unsupported until probed) | doc; assumption for `maxItems` |
| Complexity | 16 union-typed params, 24 optional params, 20 strict tools; compile timeout 180 s; first use of a schema adds latency, grammar cached 24 h from last use | doc |
| Failure modes | `stop_reason` `refusal` (HTTP 200, may not match schema) and `max_tokens` (incomplete) | doc |
| Fit with `planner_wire_schema.py` | Uses `anyOf`, `const`, integer `enum`, `additionalProperties:false`, `minItems:1` (fit); `maxItems` (`:139`, `:92`), `minimum/maximum` (`:94`), `pattern` character class (`:128`, simple class, fit). So a Claude projection must drop `maxItems/minimum/maximum` and re-check them locally, exactly as `project_gemini_response_schema` drops local-only keywords (`vlm_diagnostic.py:150-163`, `:357-386`) | code vs doc |
| Per-request schema | The wire schema embeds per-request segment indices and a per-request character pattern (`planner_wire_schema.py:126-128`), so every request is a new schema: expect compile latency each call; no cache hit | code; reasoned |
| Alternatives | Strict tool use (`strict:true`) also validates; Opus 5.5/Sonnet 5.5/Fable 5.1 reject forced `tool_choice`, so JSON via `output_config.format` is the path. `anthropic.transform_schema` moves dropped constraints into descriptions (differs from our local re-check; use own projection, SDK helper only as a cross-check) | doc; source |

### Q4 Thinking, effort, sampling, stop reasons

| Model | No `thinking` | `adaptive` | `enabled`+budget | `disabled` | `temperature` / `top_p` / `top_k` |
|---|---|---|---|---|---|
| claude-haiku-5-5 | adaptive | ok | 400 | ok at effort <=high, 400 at xhigh/max | temperature only 1, top_p only 0.99, top_k never, else 400 (migration guide) |
| claude-sonnet-5-5 | adaptive | ok | 400 | 400 (use `between_tools`) | "models after Opus 4.6" reject (API ref); Sonnet 5.5 itself not stated |
| claude-opus-5-5, claude-fable-5-1 | adaptive | ok | 400 | 400 | same API-ref rule |
| claude-haiku-4-5 | off | 400 | ok | ok | accepted (0.0 to 1.0) |

All `doc` (thinking table, migration guide, API ref). Further rules (doc): `output_config.effort` in low/medium/high/xhigh/max (default medium on Haiku 5.5 and Opus 5.5, high elsewhere; `xhigh` not on every model); default `thinking.display` is `omitted` on 5.x (empty thinking blocks), so the answer is the `text` block, never `content[0]`; thinking tokens are billed output and count toward `max_tokens` (a small cap can end with `max_tokens` before any text); assistant prefill returns 400 on Haiku 5.5; Priority Tier is not supported on Haiku 5.5; Haiku 5.5 has no server-side refusal fallback. Stop reasons (doc): `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal` (200, `stop_details.category` cyber/bio/frontier_llm/reasoning_extraction/general_harms or null), `model_context_window_exceeded`. Fail-closed rule: only `end_turn` with exactly one non-empty `text` block is usable; every other stop reason is a response failure, `refusal` maps to the safety-blocked outcome and is never retried on the same model (doc: usually refuses again).

### Q5 Errors and limits

| Item | Fact | Class |
|---|---|---|
| Codes | 400 invalid_request, 401 authentication, 402 billing, 403 permission, 404 not_found, 413 request_too_large, 429 rate_limit, 500 api_error, 504 timeout, 529 overloaded; body `{"type":"error","error":{type,message},"request_id"}`; header `request-id` | doc errors |
| Spend limits | tier cap reached: 429 with `error.details.error_code == "enforced_spend_limit_reached"` and no `retry-after` (retry never helps); self-set limit: 400 `invalid_request_error` | doc rate-limits |
| Rate headers | `retry-after`, `anthropic-ratelimit-{requests,tokens,input-tokens,output-tokens}-{limit,remaining,reset}`; only uncached input counts toward ITPM; token bucket | doc |
| Billing of failures | not stated for 4xx/5xx; a refusal is a 200 with usage; whether a refusal is billed depends on timing and category (doc) | unconfirmed |
| Counting proposal | success = a 200 `Message` (any stop reason, usage recorded); typed 4xx/5xx with `request_id` = API error, not counted; timeout or connection error after dispatch = ambiguous, counted (same conservatism as `gemini_call_ledger.py:23`/settle states) | proposal |

### Q6 Capability discovery

`GET /v1/models/{id}` (SDK `client.models.retrieve`) and `GET /v1/models` return per model: `id`, `display_name`, `created_at`, `lifecycle` (active/deprecated/retired), `deprecated_at`, `retires_at`, `line`, `max_input_tokens`, `max_tokens`, and `capabilities` with `image_input`, `structured_outputs`, `effort` (low..max, `xhigh` nullable), `thinking.types.{adaptive,enabled,disabled}`, `batch`, `citations`, `pdf_input`, `context_management`, `server_tools`, `code_execution` (doc, models/list). Not returned: accepted sampling parameters, image count/size/pixel limits, tokenizer, default effort, schema limits, `between_tools`. So config validation can verify id, lifecycle, vision, structured output, thinking mode, effort level, `max_tokens` and context from the API, but sampling and image facts need an operator-declared table with source URL and date (assumption: the Models API call is free; the page does not state a price or limit; retrieve accepts an alias and resolves it to a model id).

### Q7 Caching and usage

Caching is explicit (`cache_control` on a block, up to 4) or automatic (top-level `cache_control`); minimum 512 tokens on Haiku/Sonnet/Opus 5.5 (4096 on Haiku 4.5); 5 min default TTL, 1 h at 2x write price; images in the prompt invalidate the messages level only; effort/thinking changes invalidate messages; whether `output_config.format` invalidates was not stated (doc, summary). Our planner system text is small and the user turn embeds a per-request schema, so caching gains are expected to be minor: default off, record usage anyway. Response `usage`: `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`, `cache_creation.{ephemeral_5m,ephemeral_1h}_input_tokens`, `output_tokens_details.thinking_tokens`, `service_tier`, `inference_geo`; `message.id`, `message.model`, `_request_id` (doc, API ref, source). Ledger stores token counts and ids, no prices (prices in docs change; Haiku 5.5 listed $0.10/$0.50 per MTok up to 100k prompt tokens, doc). Token counting (`/v1/messages/count_tokens`) is free, rate-limited separately, base64 images only (doc).

### Q8 Data handling (document only)

Default API retention: prompts and outputs not retained by default except Covered Models (Fable 5.1, Mythos 5.1, Fable 5, Mythos 5: 30-day retention; Haiku 5.5 not listed). ZDR is an organization-level arrangement through sales, not a request parameter; structured-output schemas are cached up to 24 h; Anthropic states it does not train on uploaded images. Request-level knobs: `inference_geo` ("us" or "global", rate-limit pool shared, price effect unconfirmed), `metadata.user_id` (opaque, never send PII). Everything else is account policy, so the profile exposes only `inference_geo` (doc: api-and-data-retention, vision FAQ, rate-limits).

## 3. How Gemini is wired today (code)

| Piece | Location | Note |
|---|---|---|
| Planner fallback provider | `gemini_flash_lite_planner.py:125-258` | one no-retry `generate_content`, `PlannerProvider.complete` (`requirement_planner.py:239-250`), single text part rule (`:417-439`), HTTP code to outcome (`:442-460`), key via `SecretLoader.load` (`:180`), injectable `client_factory` (`:116-122`) |
| Ledger wrapper | `gemini_requirement_provider.py:27-148` | reserve, claim attempt, settle in `finally`; fallback attempt only (`:58`); kind check `:37` |
| Ledger | `gemini_call_ledger.py:29-47, 123-147, 696-756` | SQLite, project-contained, roles with hard ceilings; every reservation counts toward the ceiling including failures; schema and table names are `gemini_*` |
| Planner service | `requirement_planner.py:288-390, 481-587` | Qwen normal then one repair or re-evaluation, then fallback only if `invocation.allow_cloud`, `fallback_enabled`, deadline left (`:548-553`); fallback kind hardcoded Gemini (`:311-315`, `:560`); enums `PlannerProviderKind` (`:69-72`) and `ExtractionMethod.GEMINI_FLASH_LITE` (`requirement_ledger.py:90`) are closed |
| Composition | `requirement_runtime.py:249-279, 453-461` | builds ledger, provider, descriptor `PlannerDeploymentMode.CLOUD_HOSTED`, `credential_ref` |
| Audit and verification | `requirement_runtime.py:290-294` | `QwenAuditService` takes only a Qwen `client_context`; no cloud seam in production |
| Evaluation arm | `vlm_diagnostic.py:1050-1377`, `VlmStageRequest` `:250-344` | closest neutral shape: ordered labelled images, canonical schema JSON, validator, local precondition checks before reserve, evidence writer; stages planner/audit/verification only (`:267`, `VlmStageRole` in `vlm_runtime.py:20`) |
| Config | `config.py:3405-3471` (fallback and planner block), `:3474-3579` (diagnostic: `max_paid_calls<=25`, retries `Literal[0]`, `api_key_file` direct `.secrets` child via `:319-329`, explicit profile), `:5916-5920` (one owner per key file), `:6029-6036` (fallback needs `allow_cloud`), `:5376-5388` (loopback test security excludes Gemini) | every setting declared explicitly (`require_explicit_profile`) |
| `vlm_gateway.py`, `vlm_identity.py` | server-side Qwen gateway and Qwen weight identity | not client abstractions; nothing to reuse |
| Independence | `verification_contracts.py:255-267` derives `is_independent_from_planner` from `(provider_id, model_id)` inequality; replay/simulation is never independent; `result_gate.py:206-226` adds `visual_evidence_not_independent` to review | a Claude verifier with provider id `claude-api` and any Claude model id differs from the Qwen planner pair, so it counts as independent; Claude planner plus Claude verifier of the same model id does not; a different Claude model also counts as independent (pair rule, see Q-open 3) |
| Not found | no prompt-enhancement module in this tree (grep) | role has no home yet |

## 4. Proposed design (PM proposal, not approved)

Modules (all new; a Claude path must not import `google.genai`):

| Module | Content |
|---|---|
| `claude_settings.py` or a `config.py` section | frozen pydantic models below; model id is a validated string, never `Literal` |
| `claude_capabilities.py` | `ClaudeCapabilitySnapshot` (Models API fields above plus operator-declared `sampling_params_accepted`, `max_images`, `max_image_bytes`, each with `source_url`, `checked_on`); loader from a hash-bound JSON file; `validate_request_against(snapshot, settings)` refuses vision/structured/thinking/effort/max_tokens mismatches before any reserve |
| `claude_schema.py` | `project_claude_response_schema(schema, omit)` returning `ProjectedSchema`-style result; drops `maxItems`, `minimum`, `maximum`, `minLength`, `maxLength`, `minItems>1`, `default` handling per doc; keeps `additionalProperties:false`; local re-check via the existing `evaluate_reply` path |
| `claude_call_ledger.py` | sibling of the Gemini ledger (reuse `commit_identity`, `paths`, `resources` imports), own table `claude_call_reservations`, roles `planner, audit, verification, enhancement, comparison, draft_rater`; states `reserved, dispatch_started, succeeded, api_error, ambiguous, cancelled`; ceiling counts `succeeded + ambiguous + in-flight`; separate `max_api_errors` safety ceiling; stores `request_id`, `stop_reason`, token counts, SDK revision, never content |
| `claude_client.py` | `ClaudeStageClient` (async `anthropic.AsyncAnthropic`, injectable `client_factory`), request builder, reply parser, error mapper, `aclose` in `finally` |
| `claude_requirement_provider.py` | `ClaudeRequirementPlannerProvider` implementing `PlannerProvider` plus a ledger wrapper mirroring `GeminiLedgerPlannerProvider` |
| `vlm_stage_provider.py` | new `Protocol VlmStageProvider.complete(request: VlmStageRequest, *, case_id, validator) -> StageResult` extracted from the diagnostic shape; Claude implements it for audit, verification, enhancement, comparison and draft rater; Qwen and Gemini diagnostic can adopt it later |
| `scripts/claude_vlm_smoke.py` | bounded live script (below), not run |

Changes to existing code (high risk, evidence-hashed shared code; PM to route as `opus-implementer-xhigh` plus two reviewers): add `PlannerProviderKind.CLAUDE` and `ExtractionMethod.CLAUDE`; replace the hardcoded Gemini kind check at `requirement_planner.py:311-315` and the `extraction_method` at `:560` with the injected descriptor; add an audit/verification provider seam beside `QwenAuditService`; extend key-owner check (`config.py:5916-5920`) with `("provider","claude")`; extend `allow_cloud` and loopback rules (`:5376-5388`, `:5611-5614`, `:6029-6036`); at most one cloud planner fallback enabled.

Configuration keys (proposal; every key declared in the profile, no hidden source default for cost or quality):

| Key (`claude.*`) | Type and validation | Proposed profile value | Notes |
|---|---|---|---|
| `enabled` | bool | `false` | `true` needs `policy.allow_cloud` |
| `model_id` | str `^claude-[a-z0-9.-]{3,64}$`, checked against snapshot (`lifecycle != retired`) | `claude-haiku-5-5` | alias resolved once to a pinned id; response `model` must equal it, else response failure |
| `api_key_file` | direct child of `.secrets` | `.secrets/claude.api-key` | name only; owner `("provider","claude")` |
| `base_url` | `null` or HTTPS origin without credentials/query | `null` | always passed explicitly (protocol-bound literal `https://api.anthropic.com` when null) |
| `request_timeout_seconds` | float (0,600] | profile | passed as SDK `timeout`; also bounded by planner work deadline |
| `sdk_max_retries` | int >= 0 (decision 321(2)) | `0` | SDK default is 2, which would add hidden billed attempts; the ledger reserves 1 + retries calls and worst cases per call |
| (removed) `max_attempts_per_call` | refused | none | restated 1 + `sdk_max_retries` (R3-CONFIG-EFFECT-FOLLOWUP); the code reads `ClaudeSettings.attempts_per_call` |
| `max_output_tokens` | int 1..snapshot `max_tokens` | profile | must leave room for thinking |
| `role_inference.<role>.thinking_mode` | `default / adaptive / disabled / enabled` checked against snapshot `thinking.types`; one row per call role, all 12 required (decision 540; the global key is refused) | `adaptive` | `enabled` needs `thinking_budget_tokens` (>=1024, < max) |
| `role_inference.<role>.thinking_display` | `omitted / summarized / null` | `omitted` | `summarized` needs `claude.thinking_evidence.enabled`, and the reverse; the text goes to `claude-<commit_token>.thinking.json` only |
| `role_inference.<role>.effort` | `low..max / null` checked against snapshot | `null` (model default) | `xhigh/max` with `disabled` refused |
| `thinking_evidence` | `enabled`, `max_bytes_per_call` (>= 1) | off, 32768 | the summary is hash-bound to the request and answer; none for a rejected stop |
| `sampling_temperature` | float or `null` | `null` | refused unless the declared table says the model accepts it; `top_p/top_k` not exposed |
| `response_format_mode` | `json_schema / prompt_only` | `json_schema` | needs `structured_outputs` |
| `max_images`, `max_total_image_bytes` | ints, <= snapshot and <= 32 MB request | 20 / profile | keeps below the many-image pixel rule |
| `inference_geo` | `us / global / null` | `null` | document-only |
| `prompt_cache` | `off / system` | `off` | usage fields recorded either way |
| `capability_snapshot_path` + `_sha256` | project-contained file, paired | profile | pattern of `gemini_*_evidence_path/sha256` (`config.py:2989-2993`) |
| `ledger.path`, `ledger.busy_timeout_ms` | as Gemini | `./.tmp/claude-call-ledger.sqlite3` | own file, never the Gemini ledger |
| `ledger.max_successful_calls` | required int at least 1 (profile value, no source ceiling; decisions 312c, 315; committed 60) | profile | global across roles |
| `ledger.role_limits.{role}` | ints, sum may exceed global; each <= global | profile | |
| `ledger.max_api_errors` | int | profile | stops a failing loop |
| `roles.{planner_fallback,audit,verification,enhancement,comparison,draft_rater}.enabled` | bool, per role | all `false` | like `VlmDiagnosticStageProviders` (`config.py:3486-3512`) |
| `evidence_directory` | project-contained | `runs/claude-vlm/` | request ids, usage, hashes; no payloads |

Startup refusals (fail closed): any process env `ANTHROPIC_*` set (the source shows `ANTHROPIC_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS` still apply); installed SDK not equal to the pinned `CLAUDE_SDK_REVISION` (artifact-bound, `anthropic-1.12.1`, same pattern as `GEMINI_PLANNER_RUNTIME_REVISION`); snapshot hash mismatch; model lifecycle retired; role enabled without `allow_cloud`; loopback test security with Claude enabled.

Request construction: system text in `system`; one user message with, per image in order, a text block `IMAGE_LABEL: <label>` then the base64 image block, then the user text; `output_config.format` when `json_schema`; no assistant turn last; no `tools`; `max_tokens` from config; `metadata` omitted; `http_client=DefaultHttpxClient(follow_redirects=False)` (assumption: kwargs override works, `_base_client.py:930-932` uses `setdefault`); `max_retries=0`; client closed in `finally`.

Failure handling: map as in Q4/Q5. Planner outcomes reuse `PlannerAttemptOutcome` (rate limited, deadline exceeded, safety blocked, response failure, provider failure); response parser takes the single `text` block and ignores `thinking`/`redacted_thinking`; byte cap per `max_response_bytes`; `refusal` never retried; spend-cap 429 is a hard stop with no retry. Every local precondition (schema projection, image bytes, snapshot check, credential load) runs before `reserve`, as in `vlm_diagnostic.py:1163-1215`. Cloud use never falls back silently (CLAUDE.md s10): Claude runs only when its role flag, `allow_cloud` and, for planning, the per-request `invocation.allow_cloud` are true.

Identity: descriptor `provider_id="claude-api"` (planner: `claude-api-planner`), `model_id` = pinned id, `credential_ref="claude-api-key"`, `deployment_mode=CLOUD_HOSTED`. `VerificationProvenance` has no revision field, so SDK version, requested id, resolved id, `request_id` go into the ledger and evidence record (`runtime_revision`), labelled `cloud_live`, never `luna_agent_simulation`. A draft rater writes only to a `draft_label` field and never to the human label.

CPU tests (labelled doubles): fake `client_factory` returning objects shaped like `Message` and `ModelInfo`; table test for every stop reason, content-block layout (thinking+text, two text, empty), usage parsing, each exception class (built with httpx2 responses, `importorskip("anthropic")` for SDK-typed cases); request-shape tests (no `temperature/top_p/top_k`, no prefill, label/image order, `output_config`, `max_retries=0`, explicit `base_url`, env refusal); schema projection plus Hypothesis property (projected instance accepted implies local re-check equivalence); real SQLite ledger tests for ceilings, idempotent reserve, API-error exclusion, ambiguous counting, crash after dispatch, 60-call cap; one non-default override test per config key; independence tests against `is_independent_from_planner`; Windows and Linux path cases for the key file and ledger.

Bounded live smoke (`scripts/claude_vlm_smoke.py`, not run): step 0 `models.retrieve` (no Messages call, writes snapshot, counted separately); step 1 one text-only schema call; step 2 one image plus planner-shaped schema call; step 3 one two-image labelled call (source plus reference); `--max-calls` default 3, hard cap from the ledger, requires `--confirm-paid-calls`, writes `request_id`, stop reason, usage, latency, projected-schema hash, no payload; stops on first refusal or 400.

Dependency install (not done): inside the project `.venv` only, with `PIP_CACHE_DIR`, `TEMP`, `TMP` under `.cache/` and `.tmp/` and `PYTHONDONTWRITEBYTECODE=1` (docs/dependencies-and-environments.md:17, 52); `python -m pip install anthropic==1.12.1`; new transitive packages vs `requirements.txt`: `httpx2`, `httpcore2`, `jiter`, `docstring-parser`, `truststore`, possibly `idna>=3.18`; `httpx==0.28.1` stays (separate package). Needs a `pip install --dry-run` conflict check by the PM first (`anyio` bounds against fastapi unverified). Import `anthropic` lazily inside the client factory so CPU suites without it run; pin placement (`requirements.txt` vs a new profile file, cf. `google-genai` in `requirements-editor.txt:12`) is a PM decision.

## 5. Unconfirmed items

| Item | State |
|---|---|
| `maxItems` under `output_config.format` | not mentioned by the page; probe in smoke step 2 |
| Structured output together with adaptive thinking | not stated; Haiku page says nothing against it |
| Billing of 4xx/5xx and of refusals | not stated or timing dependent |
| Whether 529/5xx are safe to retry (not processed) | not stated; treated ambiguous, no retry |
| Haiku 5.5 high-res image tier | inferred from "4.7 and later" |
| Temperature acceptance of Sonnet 5.5, Opus 5.5 | API ref says models after Opus 4.6 reject; only Haiku 5.5 rule is explicit |
| `DefaultHttpxClient(follow_redirects=False)` effect | source suggests yes; not run |
| Compile cost of a per-request grammar with a large character class | not measured |
| Whether `frontier_llm` refusals trigger on diffusion-evaluation prompts | not measured; risk noted |
| SDK behaviour at runtime (no import was run) | source read only |

## 6. Open questions for the PM and user

1. Budget meaning: is "successful call" any HTTP 200 (including refusal, `max_tokens`, schema-invalid), with timeouts counted as ambiguous? Proposed yes.
2. Retry: keep one attempt, or allow up to three after 429 with `retry-after` as the Gemini ledger does (`requirement_provider.py:89-99`)? Proposed one.
3. Independence: keep the exact `(provider_id, model_id)` pair rule, or also treat two Claude models as one family? Today Gemini behaves the same way.
4. Where does prompt enhancement run, and which `VlmStageRole` does it use (`vlm_runtime.py:20` has no such role)?
5. Capability source: committed hash-bound snapshot (proposed) versus a live Models API call at each start.
6. Default thinking and effort for the planner (adaptive+model default proposed; JSON-only runs with thinking disabled risk reasoning text per the Haiku page).
7. Sibling ledger (proposed) versus refactoring `GeminiCallLedger` into a provider-neutral class.
8. Where the `anthropic` pin lives and whether Windows and Linux locks are regenerated.
9. Is the `claude.*` block evaluation-only (like `vlm_diagnostic`, refused beside a correction service) or a production option? The brief says "option"; the Gemini diagnostic precedent says evaluation-only until qualified.

## Errata after review (Gemini code-claim review, 2026-10-08)

- Ambiguous-settle citation: terminal states are at `gemini_call_ledger.py:91` and settle logic at `:827` (not `:23`).
- Wire-schema keywords: `maxItems` at `planner_wire_schema.py:90, 139, 144`; `minimum` at `:93`, `maximum` at `:94`.
- The retry citation is `gemini_requirement_provider.py:89-99`.
- `cloud_live` is not a `VerificationEvidenceSource` value (closed: `live_service`, `reviewed_replay`, `luna_agent_simulation`; `verification_contracts.py:225-228`); the implementation must extend it explicitly or record the provider identity so cloud and local evidence stay distinguishable.
- The Claude ledger must live in a durable project directory, not under `.tmp/` (temp trees are deleted at handoff, decision 109).
- Dropped schema bounds can produce a paid response that fails local validation; count it as a successful call and report it as `RESPONSE_FAILURE`.
- Independence: PM decision (pending user review) requires a different provider, so two Claude models are not independent.
