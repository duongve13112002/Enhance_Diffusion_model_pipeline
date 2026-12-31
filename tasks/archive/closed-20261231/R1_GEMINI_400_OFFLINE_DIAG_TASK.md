> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Gemini Flash-Lite HTTP 400 offline diagnostic

## Task brief

- **Task name:** R1-GEMINI-400-OFFLINE-DIAG.
- **Responsible role:** AI Engineer/Developer (GPT-6 Sol); PM decides implementation and budget afterward.
- **Task difficulty and assigned model:** Hard protocol/source investigation; GPT-6 Sol.
- **Reasoning effort and reason:** High; three real HTTP 400 outcomes used all planner allowance, and guessing another field is unacceptable.
- **Objective:** Compare the exact pinned SDK-generated `generateContent` request shape (dummy key/mock transport, test-owned data) with current official Gemini 3.1 Flash-Lite API requirements and installed SDK source. Identify provable local defects or bounded hypotheses, with a no-paid-call verification plan.
- **Current status:** `DISCOVERY`; no generation budget remains (planner 6 failed/6 authorized; image 4 completed/5 authorized). The latest request removed `candidate_count` and omitted temperature but still received HTTP 400. Real API error body was deliberately not retained; do not infer its contents.
- **What was already done:** Key/model `models.get` metadata read succeeded, local `t_schema` conversion and real-SDK mock-wire tests passed, config profiles explicitly declare sampling temperature. Qwen first ran normal+repair in each live case. Services/models stopped, GPU 0 MiB. Google official docs establish that Flash-Lite accepts image input and structured output and that Gemini 3 rejects `candidate_count`; removing that parameter was insufficient.
- **Scope and affected files:** Read-only pinned SDK source, `gemini_flash_lite_planner.py`, `RequirementPlannerPayload`, tests and official primary docs. Return findings in this task file only if useful; no runtime changes without a new configuration-impact brief approved by PM. No secret contents, real provider generation, account/billing UI or image editor call.
- **Expected output:** Exact field-by-field emitted request inventory; distinguish documented invalid field, locally testable incompatibility, plausible server rejection and unknown; propose minimal safe diagnostic path that does not consume a planner slot if possible. Specify whether a non-generative `countTokens` probe could validate the full config and whether it is documented free/chargeable; do not execute it.
- **Acceptance criteria:** Every claim source-linked (official doc or installed source line) or measured by dummy-key mock transport. No assumption that previous HTTP 400 was caused by a specific field without retained server error. No real user key access or service process.
- **Constraints/security:** Keep all outputs English/project-local; no raw private prompt/image, key or provider body in task note. If error detail requires a new paid call, say so; the PM must ask the user for renewed limit.
- **What must not be repeated:** Do not re-run a Gemini planner, reset ledger, simply remove another parameter on intuition, or claim Qwen Image 2.1/full E2E ready.

### Configuration impact

None: read-only investigation, no runtime operational value changes. Existing provider/model/endpoint/credentials, temperature, response schema, deadline/retry, budgets and lifecycle remain unchanged. Any later proposed fix needs its own pre-edit Configuration impact and row-by-row audit.

## Completion report

- **Work completed:** Inspected the application transport, Pydantic planner model, installed `google-genai 2.23.0` source and current Google primary documentation. Captured one synthetic request at `httpx.MockTransport` using the actual planner provider, a dummy key and test-owned text/image bytes. Ran `.venv/Scripts/python.exe -m pytest -q tests/unit/test_gemini_flash_lite_planner.py`: **27 passed**. No provider endpoint, real key, private prompt/image, service or GPU was used.
- **Result and evidence:** The measured wire contains `responseSchema.additional_properties: false` at both the root and nested requirement object. Google's published `Schema` field list for `responseSchema` does not include `additionalProperties`, while the installed SDK's Developer API guard rejects only *truthy* `additionalProperties` and therefore lets `false` through. This is a demonstrable local request/documented-API mismatch and a strong candidate for HTTP 400, **not proof of the historical server reason**: the real error body was not retained. The prior `candidateCount` removal and omitted temperature were verified on this wire but did not clear the live 400.
- **Important changes and reasons:** This research-only completion report; no runtime, configuration, test or budget change.
- **Problems, risks and remaining work:** No offline check can establish how the service parsed the prior real request or whether a different rejection also exists. Preserve the exhausted 6/6 planner ceiling. Before any future generation, separately scope a provider-schema projection that omits unsupported fields while retaining application-side validation, and mock-test the full wire. Do not switch to raw `response_json_schema=RequirementPlannerPayload.model_json_schema()` without an explicit subset audit; that raw schema includes fields such as `pattern` and length limits that the current API's JSON-schema subset does not list.

### Exact synthetic wire inventory and classification

The provider construction is at [`gemini_flash_lite_planner.py`](../src/image_correction/gemini_flash_lite_planner.py) (`complete`, `_http_options`); the shared Pydantic model and `extra="forbid"` base are at [`requirement_ledger.py`](../src/image_correction/requirement_ledger.py). The measurement used the fixture in [`test_gemini_flash_lite_planner.py`](../tests/unit/test_gemini_flash_lite_planner.py) and intercepted the installed SDK's real async HTTP transport. The table gives values or shapes only; it does not include prompt, image, credential or response bodies.

| Emitted request field | Exact measured shape | Assessment |
|---|---|---|
| Method/path/query | `POST /v1beta/models/gemini-3.1-flash-lite:generateContent`; no query fields | Matches the [GenerateContent endpoint](https://ai.google.dev/api/generate-content) and the [model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite). |
| Headers | Includes `x-goog-api-key`, `x-goog-api-client`, `x-server-timeout`, `content-type` and ordinary HTTP headers; values not retained here | SDK transport shape; no conclusion about key authorization from a mock. |
| `contents` | One `role: user` content with two ordered parts: `text`, then `inlineData` containing `mimeType: image/png` and base64 data | The [model card](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite) supports image input. Synthetic fixture bytes are not a real PNG, so this mock does not validate actual image decode; the live input was a separate real image. |
| `systemInstruction` | Content object with `role: user` and one text `parts` entry | Documented [GenerateContent request field](https://ai.google.dev/api/generate-content); exact private instruction is excluded. |
| `generationConfig.responseMimeType` | `application/json` | Required compatible MIME for `responseSchema` in [Google's GenerationConfig reference](https://ai.google.dev/api/generate-content). |
| `generationConfig.responseSchema` | SDK `Schema` object: root OBJECT with five named properties; nested `requirements.items` OBJECT with seven named properties; enum STRING, INTEGER, BOOLEAN, ARRAY, nullable INTEGER, required/order metadata, bounds, pattern and defaults | SDK [`t_schema`](../.venv/Lib/site-packages/google/genai/_transformers.py) inlines Pydantic references and converts literals. Most emitted field categories are listed in Google's [Schema reference](https://ai.google.dev/api/generate-content); this local conversion reaching transport is not provider acceptance. |
| `responseSchema.additional_properties` | `false` at root and `requirements.items` | **Documented mismatch.** `additionalProperties` is absent from Google's [`Schema` JSON representation](https://ai.google.dev/api/generate-content) for `responseSchema`. It belongs to the separate [JSON-schema format](https://ai.google.dev/gemini-api/docs/structured-output). Installed [SDK guard](../.venv/Lib/site-packages/google/genai/_transformers.py) checks truthiness, so `false` passes and is emitted as `additional_properties`. Whether this was the exact live 400 remains unknown. |
| `responseSchema.default` | `"1"`, `"requirement_planning"` and `[]` on optional/defaulted fields | The current [Schema reference](https://ai.google.dev/api/generate-content) explicitly lists `default` and says it is ignored for validation; not a demonstrated invalid field. |
| `generationConfig.temperature`, `candidateCount` | Both absent under the active `sampling_temperature: null` setting; existing focused test verifies nondefault `0.8` emits `temperature: 0.8` | Removes the earlier documented Gemini 3 `candidateCount` incompatibility; absence was measured, not inferred from Python `None`. |
| `tools`, `toolConfig`, `cachedContent`, `responseJsonSchema`, response modalities and other generation knobs | Absent | `automatic_function_calling.disable=True` is client-only and does not add a wire field. No evidence these absent fields caused the 400. |
| Transport policy | SDK `HttpOptions` uses 120,000 ms timeout, one retry attempt, redirects disabled; one synthetic HTTP request observed | Client-side options are not generation body fields. |

Installed-source anchors: `models.py:1214-1294,1615-1649,6856-6912,8289+` convert and dispatch the request; `_transformers.py:643-654,657-760,869-906` guard and transform the schema; `types.py:2907-2970` defines the SDK schema. The real HTTP 400 body was intentionally unavailable. A successful `models.get` verifies neither this schema nor `generateContent` authorization.

The root schema properties are `contract_version`, `stage`, `requirements`, `coverage_complete` and `unresolved_reasons`; the nested requirement properties are `kind`, `text`, `source_excerpt`, `source_start`, `source_end`, `source_locator` and `depends_on_indices`. Their wire required lists are respectively `[requirements, coverage_complete]` and `[kind, text, source_excerpt, source_locator]`; the other fields have documented local defaults or nullable types. Emitted constraints include `max_items: 512`, `min_length`/`max_length` on strings, `minimum: 0.0` on offsets, `pattern` on unresolved-reason IDs, and `property_ordering`. The exact enum values are from `RequirementKind` in the model, not user content. There are no `$defs`, `$ref`, `const` or `responseJsonSchema` fields on this SDK wire.

### No-paid-call next check and countTokens limit

1. Before changing runtime, write a separate configuration-impact brief. In an offline synthetic test, compare every emitted `responseSchema` key recursively with Google's published `Schema` field set and assert no `additional_properties` at either object. Keep `RequirementPlannerPayload` as the local post-response validator. Use the pinned SDK mock transport to verify the proposed wire, omission of `candidateCount`/default temperature, one physical request and redacted failure reporting.
2. `models.countTokens` is a different endpoint. Google's [CountTokens API](https://ai.google.dev/api/tokens) can receive a `generateContentRequest` in raw REST, but the installed SDK's `count_tokens` implementation maps `contents` and rejects `system_instruction` and `generation_config` for Gemini Developer API (`models.py:386-407,448-469,7979+`). Thus the pinned SDK cannot submit this planner's full configuration through `count_tokens`. Even a raw REST count probe is documented as tokenization, not validation of `generateContent` response schema or generation authorization; success would not clear the defect. The [token guide](https://ai.google.dev/gemini-api/docs/tokens) recommends it for input size, while the [pricing page](https://ai.google.dev/gemini-api/docs/pricing) does not explicitly guarantee a no-charge `countTokens` call. **No countTokens call was made.**
3. After the offline wire issue is corrected and reviewed, the only conclusive service check is a newly authorized, bounded `generateContent` attempt with sanitized provider error category/field path retained. That requires a new user-approved planner allowance; none remains under the current 6/6 ceiling.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime setting changed | N/A | Read-only source/mock audit | N/A | No provider call | Research-only |

## Handoff

- **Current status:** Offline diagnosis complete; planner budget exhausted; exact live 400 cause remains unproved.
- **What was already done:** Field-by-field pinned-SDK mock capture, official REST/schema comparison, installed-source inspection and 27 no-network tests. The two `additional_properties: false` wire fields are a concrete compatibility finding.
- **What the next agent must do:** PM should assign a separately scoped schema-wire repair with Configuration impact, recursive mock-wire test, local schema validation and independent review. Keep the live gate closed pending renewed user allowance.
- **What must not be repeated:** No speculative generation call, countTokens-as-full-validation claim, ledger reset or conclusion that the observed schema field certainly caused the historical 400.
