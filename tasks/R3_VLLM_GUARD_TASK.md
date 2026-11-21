# R3 vLLM guard: CPU contract test for local structured-output schemas

R-IDs: R-261. Kind: code (tests only). Trivial: no. Source: `.tmp/vllm-schema/report.md` (proposal steps 1-2), decision 638 notes.

## Step 0 (decision 336)

### Unknowns and failure modes

- Seam: `qwen_client._configured_response_format` (qwen_client.py:365) builds `{type: json_schema, json_schema: {name, strict, schema}}`; SDK calls at ~:579/:641. Not yet verified: the cheapest place to capture the final `response_format` without a network call (fake `openai` client injected into the client class vs. monkeypatching the function). Prefer the injected fake client, so the real code path runs.
- Producers (about 25 families in the report table) have different call signatures; several are only reachable through a service object. A producer that needs models, images or a provider will be skipped in the matrix and listed `not_run` with the reason; none is faked into a green row.
- Four local profiles carry `structured_output: json_schema`: `vlm-vllm`, `vlm-vllm-served-model`, `vlm-sglang`, `vlm-llamacpp`. Whether they load offline in a test (artifact and path checks) is unverified; the transport seam may not depend on the profile beyond `structured_output`.
- Risk: a "keyword blacklist" would repeat the report's own warning. The walker must visit schema nodes only (dict-valued keywords such as `properties` values, `items`, `anyOf`, `$defs`), never treat property names or enum/const/default strings as keywords.
- Risk: a digest pinned over Pydantic output can change with the Pydantic version (2.13.5 in the report). Mitigation: digest over canonical JSON (sorted keys), pins stored in a test-owned table, and a mismatch message that says "schema revision changed, review then re-pin".
- Hooks/CI: tests under `tests/unit/` are collected by the whole suite; no network, no GPU, no files outside `.tmp/`.

### Questions (ranked)

1. Is "intended schema revision" = a SHA-256 over canonical JSON of each producer's schema, pinned in a test-owned table? Proposed: yes; the digest is also recorded in a small committed JSON in `tests/unit/` only if you want it. Default: inline in the test module.
2. Is an optional small test seam allowed if the fake SDK client cannot reach the seam? Proposed: no seam unless the first step proves it is needed; I would then ask again.
3. Producers needing heavy inputs: skip with an explicit `not_run` id (reason in the id) rather than build fixtures. Proposed: yes.
4. Does "each local profile in scope" mean the four `configs/vlm-*.yaml` profiles? Proposed: yes, as parametrize ids crossed with the producers (the seam only reads `structured_output` from the profile).
5. Which structural checks does the walker assert? Proposed: root is an object schema; every `$ref` resolves inside `$defs`; no recursive `$ref` cycle (reported in the proposal as observed, so assertion only as a recorded count, not a failure); `anyOf`+`null` counted and recorded, not refused (no runtime source proves refusal).

### Plan

What exists: the real producers, `_configured_response_format`, four local example profiles, the report with the producer table. Missing: any test pinning the final schema per producer or per profile.

Steps:
1. Read the producer entry points and the transport call path (qwen_client.py ~:560-650); decide the fake-client capture. (Done check 1)
2. Add `tests/unit/test_vllm_local_schema_guard.py`: producer registry (id, builder callable, expected digest), crossed with the four profile ids; capture the `response_format` through the real transport with a fake SDK client; assert `type`, `strict`, schema equals the producer's own output; the node walker; digest vs. pin. (Done checks 1, 2)
3. Produce the digests by running the producers once, record them as pins, and verify the failure message.
4. Run the module through `test_slot.py`, then `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, with at most 2 workers. Ruff format/check and mypy once on the new file.
5. Mutant: on a scratch copy, change one producer's schema (for example drop one `required` entry) and confirm the test fails. (Done check 3)
6. Report with the four labels. Steps 3-5 of the proposal (pinned vLLM/xgrammar compile, unsupported fixtures, recursion/nullable expectations) are `not_run`: vLLM, xgrammar and SGLang are not installed, and the refusal behaviour is not proven from pinned source.

Configuration impact: None. New tests only; no runtime value, default, profile or path changes (no producer, validator or profile edit). Literals retained in the test are `test-only` (digests) classified in the file's header.

Budget: about 60 tool calls after approval.

Approved by PM (answers 1-5 as proposed).

## Steps

1. Seam: real `_OfficialOpenAITransport.create_completion` with its SDK object swapped for a labelled fake; no `src/` seam. Profiles load via `stage="verification"` (other stages refuse vLLM/SGLang profiles: unqualified role identity), with an owned dummy credential provider.
2. `tests/unit/test_vllm_local_schema_guard.py`: 37 producers x 4 profiles (ids `<profile>-<producer>`), node-only walker, canonical SHA-256 pins, planner wire revision assertion, walker opacity/refusal tests.
3. Mutant (scratch copy of src, one `required` entry dropped in `fold_order_check`): 4 failed (one per profile), 145 passed. Scratch removed.
4. Checks: module 149 passed; with `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`: 419 passed. `ruff format --check`: "1 file already formatted"; `ruff check` clean; mypy (MYPYPATH=src) 0 errors in the new file.

`not_run`: proposal steps 3-5 (pinned vLLM/xgrammar compile, unsupported fixtures, recursion/nullable expectations): packages absent, no pinned source proof. Producers not covered: `count_removal.selection_schema` (needs SAM candidates), merged equivalence reply schema, `placement_call_schema` batch form, async transport variant; cloud projections have their own tests.
Notes: merged `edit` and `generate` modes yield identical schemas; planner `count_noun`/`relation` apply only with `language_fields`.
