# N025 — Qwen planner wire-schema projection research

Status: implemented and CPU-tested wire projection; pinned b10883 server grammar qualified synthetically; C06 editing quality unqualified. Owner: Sprint 5/6 AI engineering. Created/updated: 2026-09-24. Related: [N021](N021-qwen-planner-private-failure-capture.md) and [the read-only wire audit](../../tasks/archive/closed-20261231/R1_QWEN_SCHEMA_WIRE_READONLY_AUDIT.md).

## Question and purpose

Can a versioned, provider-neutral JSON Schema make the existing `RequirementPlannerPayload` complete/incomplete coverage rule visible to pinned llama.cpp grammar conversion, without weakening Pydantic validation or treating a local rejection as model incapacity? This matters because the V04 `coverage_complete=false` plus empty `unresolved_reasons` outcome satisfies the currently transmitted JSON Schema but fails the local after-validator. The V05 prompt repair has not been tested live.

## Sources and evidence boundary

- Project source inspected on 2026-09-24: `src/image_correction/requirement_ledger.py` (`RequirementDraft`, `RequirementPlannerPayload`), `src/image_correction/requirement_planner.py` (prompt/schema renderer), `src/image_correction/gemini_flash_lite_planner.py` (independent provider-schema projection), and `src/image_correction/qwen_requirement_provider.py` (Qwen route).
- Exact pinned llama.cpp b10883 Python converter: project-local ignored `.cache/research/llama-b10883/json_schema_to_grammar.py`, SHA256 `574c9571b0200718f570a5fc702f08358c23134adaeb1ff7b1c7d214aa01b545`; synthetic offline converter experiment, not a model call. Exact pinned C++ source: `.cache/research/llama-b10883/json-schema-to-grammar.cpp`; source inspection only. The [pinned grammar guide](https://github.com/ggml-org/llama.cpp/blob/91f6a6cf361385700bbe15981f0f39909df77498/grammars/README.md#json-schemas--gbnf) warns about unsupported conditional keywords, broken nested references and silent skips.
- No C++ converter binary, GBNF acceptance checker, running llama.cpp server, effective live grammar, model, GPU or paid service was used in this design task. Python converter output is structural evidence, not live qualification.

## Existing contract gap

`RequirementPlannerPayload.model_json_schema()` requires only `requirements` and `coverage_complete` at the root. `unresolved_reasons` defaults to an optional empty array. It has independent boolean `coverage_complete`; neither `minItems` nor conditional/union constraints express the local rule. `requirements.items` references `RequirementDraft`, which in turn references `RequirementKind`. Local validation additionally enforces nonblank text, offset pairing and order, unique dependencies and reasons, complete/nonempty requirements/no reasons, incomplete/nonempty reasons, and valid dependency indices. The proposed wire schema addresses only predicates representable safely at the schema boundary; all local validators remain mandatory.

## Candidate versioned projection (not runtime code)

Deep-copy the Pydantic-generated schema and recursively inline only known, local `#/$defs/...` references into the wire copy. Reject external or unknown references, cycles and ambiguous `$ref` siblings; do not alter the Pydantic model or old-ledger parser. Construct a new named wire revision with top-level `oneOf` containing **two complete object branches**. Both branches declare all five fields in `required`: `contract_version`, `stage`, `requirements`, `coverage_complete`, `unresolved_reasons`; both set `additionalProperties:false`. Retain the inlined `RequirementDraft` item schema and existing length/item upper bounds. Branch-specific predicates are:

| Branch | `coverage_complete` | `requirements` | `unresolved_reasons` |
|---|---|---|---|
| Complete | `const:true` | `minItems:1`, `maxItems:512` | `minItems:0`, `maxItems:0` |
| Incomplete | `const:false` | `minItems:0`, `maxItems:512` | `minItems:1`, `maxItems:512` |

`contract_version` and `stage` remain their current constants (`"1"` and `"requirement_planning"`). This is a *wire-schema revision*, not a semantic ledger-version change; the implementation must assign a stable wire revision/hash and bind it in prompt/evidence identity before use. The two branches are disjoint on the boolean const, so a converter that emits a union of alternatives has the same acceptance set for this particular `oneOf` discriminator. Do not generalize that equivalence to arbitrary overlapping `oneOf` branches. The complete branch's empty reasons and incomplete branch's nonempty reasons preserve the current local rule while permitting an incomplete payload with zero requirements.

The synthetic schema used the current Pydantic root's five property objects, preserving generated titles, defaults and nested item constraints. The exact transformations were local-reference inlining, one pattern replacement, and these two branches (the actual experiment used a recursive deep-copy inliner, not the abbreviated function body below):

```python
base = RequirementPlannerPayload.model_json_schema()
COMMON = {name: inline_local_defs(value, base["$defs"])
          for name, value in base["properties"].items()}
COMMON["unresolved_reasons"]["items"]["pattern"] = (
    "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
)
REQUIRED = list(COMMON)
WIRE_SCHEMA = {
    "oneOf": [
        {
            "type": "object", "additionalProperties": False,
            "properties": {
                **COMMON,
                "requirements": {**COMMON["requirements"], "minItems": 1},
                "coverage_complete": {**COMMON["coverage_complete"], "const": True},
                "unresolved_reasons": {**COMMON["unresolved_reasons"], "minItems": 0, "maxItems": 0},
            },
            "required": REQUIRED,
        },
        {
            "type": "object", "additionalProperties": False,
            "properties": {
                **COMMON,
                "requirements": {**COMMON["requirements"], "minItems": 0},
                "coverage_complete": {**COMMON["coverage_complete"], "const": False},
                "unresolved_reasons": {**COMMON["unresolved_reasons"], "minItems": 1},
            },
            "required": REQUIRED,
        },
    ]
}
```

This is an evidence description, not production code: `inline_local_defs` denotes recursive replacement of known `#/$defs/...` objects with cycle/ref-sibling rejection. A production projector should assert expected generated shape instead of allowing schema drift to pass silently.

### Exact synthetic converter result

The pinned Python converter accepted the current Pydantic schema (40 grammar rules, 3,652 grammar bytes; compact schema 1,852 bytes) and the inlined two-branch candidate (70 rules, 7,953 grammar bytes; compact schema 3,324 bytes). Representative generated rules were:

```gbnf
alternative-0-coverage-complete ::= "true"
alternative-0-requirements ::= "[" space alternative-0-requirements-item ("," space alternative-0-requirements-item){0,511} space "]"
alternative-0-unresolved-reasons ::= "[" space  space "]"
alternative-1-coverage-complete ::= "false"
alternative-1-requirements ::= "[" space (alternative-1-requirements-item ("," space alternative-1-requirements-item){0,511})? space "]"
alternative-1-unresolved-reasons ::= "[" space alternative-1-unresolved-reasons-item ("," space alternative-1-unresolved-reasons-item){0,511} space "]"
root ::= alternative-0 | alternative-1
```

The present `RegistryId` schema has `pattern: ^[A-Za-z0-9][A-Za-z0-9._:-]*$`, `minLength:1`, `maxLength:128`. Both pinned converters visit `pattern` before the generic string-length constraints, so the current pattern-derived grammar permits unbounded repetition despite the Pydantic max. The candidate uses the equivalent bounded anchored wire pattern `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`; the Python converter emitted the bounded `{0,127}` repetition for both branches. The pinned C++ source contains `oneOf`/`anyOf` alternative construction, `const`, array `minItems`/`maxItems`, and bounded pattern parser paths. Those source paths make the candidate plausible for pinned C++, but do **not** establish that the selected server actually accepts or enforces it. Keep the local `RegistryId` validator regardless.

## Provider divergence and config interaction

Qwen managed and external routes use the renderer's same schema today; neither route should silently receive a different semantic contract. The Gemini provider's `_provider_response_json_schema()` independently projects `RequirementPlannerPayload.model_json_schema()` and currently admits `anyOf`, not `oneOf`, in its keyword allowlist. Therefore changing the shared Pydantic schema to top-level `oneOf` would not safely update Gemini and could break provider-schema mode. Keep the Pydantic model stable; either implement and test a disjoint-branch `oneOf` to `anyOf` Gemini projection, or keep a separately versioned Gemini wire projection with the same local validation. Gemini prompt-only mode also embeds the renderer's `output_schema`, so prompt revision and capacity effects require review even without provider-schema mode.

The earlier `vision.structured_output: capability_checked` profile value was an unconsumed capability claim at the time of the read-only audit. The PM is separately repairing response-format configuration; this research does not edit that setting or assume the repair is complete. A future schema task must coordinate with the actual response-format mode and explicitly test schema-vs-JSON-object behavior, not treat a profile label as a probe.

## Decision impact and limits

Recommendation: implement the candidate as a **new deterministic wire projection**, not as a changed local model, after a separate pre-edit brief and configuration audit. Never coerce/drop unresolved reasons, weaken local validation, promote old failed evidence or claim edited E2E success. Grammar text/schema bytes are roughly doubled; this matters in the managed 8,192-token-per-slot context with a 5,120-token output cap. Static byte counts are not token counts. Test exact prompt/image/template capacity before any live call, with no silent output-cap increase. Keep JSON-object fallback an explicit configured capability mode rather than an automatic response to schema failure. No live quality conclusion follows from offline conversion.

## Validation plan and remaining gaps

1. Implemented focused deterministic tests for projection revision/hash, local-ref inlining, unknown/cyclic/ref-sibling rejection, five required fields, disjoint complete/incomplete branches, and bounded reason IDs. Additional schema-drift cases remain possible.
2. Implemented synthetic acceptance/rejection pairs for `true + nonempty requirements + []`, `false + [] + nonempty reasons`, `false + [] + []`, `true + [] + []`, and `true + nonempty requirements + nonempty reasons`, plus reason-code boundaries. Existing local/old-ledger tests remain authoritative for Pydantic-only invariants; do not claim grammar enforces them.
3. Pinned Python converter test completed when the ignored research asset is present. Built C++ converter/GBNF smoke, effective server response-format inspection and selected-runtime compatibility remain. Tests should catch silent unsupported-keyword skips.
4. Gemini projection and prompt-only contract tests and Qwen provider forwarding completed offline. PM's separate structured-output mode repair, managed/external integration, response identity/cache review and privacy-safe diagnostics need independent QA.
5. Only after offline qualification and admission, one explicitly authorized bounded live Qwen request. Until then, no model- or edited-E2E claim.

## Implementation and CPU evidence (2026-09-24)

The pure [`planner_wire_schema.py`](../../src/image_correction/planner_wire_schema.py) projector now binds the exact current Pydantic source-schema SHA256, rejects drift and malformed local references, recursively inlines the two current local definitions, applies the bounded reason pattern, and emits two complete disjoint object branches. It does not modify `RequirementPlannerPayload` or any local validator. The projector's `requirement-planner-wire-v1` revision and deterministic schema SHA256 are included in the Qwen user payload; `requirement_planner.py` uses the exact same projected object for `output_schema` and `response_schema` and advances its prompt revision to `REQUIREMENT_LEDGER_V06`. The Gemini provider-specific `_provider_response_json_schema()` is unchanged; prompt-only and provider-schema CPU tests verify that the new prompt schema is present while the Gemini provider's separately projected schema remains distinct.

The exact implemented compact schema is 3,414 bytes, compared with 1,852 bytes for the Pydantic source schema. The pinned Python converter produced 70 rules / 7,953 grammar bytes for the implemented projection, compared with 40 rules / 3,652 grammar bytes for the existing schema. The earlier 3,324-byte design scratch figure used a reduced synthetic property representation; it is not the implemented byte count. These are bytes, not context tokens, and no live capacity admission was performed in this task. The converter test runs only when the ignored, SHA-pinned project-local research asset is present; it is not a production dependency or a portable CI guarantee.

Focused CPU tests cover cross-field pairs, 1/128/129-character and invalid reason codes, deterministic digest, preserved local schema, malformed references and schema drift, exact Qwen prompt/wire equality, and Gemini prompt-only/provider-schema compatibility. The response-format `json_object` non-default tests belong to the PM's separate configuration repair. The pinned server qualification below supersedes this implementation-time C++ caveat; it still does not establish edited E2E quality.

## Subsequent pinned server and C06 evidence (2026-09-24)

After independent QA and the Windows 2,648-pass/17-skip/85.21%-coverage suite, PM used the exact pinned `llama.cpp` b10883 managed process and project-local Qwen3.5-2B 2-bit artifacts for one test-owned text-only request. The server's ignored `.tmp/r1-qwen-synthetic-grammar.log` shows an effective `response-format ::= response-format-0 | response-format-1` grammar, with `coverage_complete` bound to `true` and `false` in the respective branches and a nonempty bounded unresolved-reason array in the false branch. The request finished `stop` and passed local `RequirementPlannerPayload` validation with `coverage_complete=false`, no requirements and one test-owned reason. This proves that selected server accepted and applied this structural grammar on a synthetic request; it does not test image understanding or the correction pipeline. The owned process exited, ports were free and board memory returned to 14 MiB.

One subsequent exact registered C06 cloud-denied durable correction job used the same pinned runtime and the V06 prompt. HTTP 202 admitted it, but normal and repair both failed local payload validation at fixed root code `self_dependency`; the terminal state was `needs_review/planning_requires_review` with zero trusted requirements and no candidate. The wire grammar cannot express the dynamic prohibition on a requirement depending on its own list index, and V06 did not describe `depends_on_indices` semantics in words. This is a prompt/local-contract omission, not evidence that Qwen violated the delivered grammar or that its 2-bit weights are inadequate. The next V07 prompt-contract task explains zero-based ordering, in-range unique dependencies and self-exclusion without changing validator or wire schema; its live effect remains untested. No Gemini call was made, and owned services/GPU allocations were released. See [the scoped task](../../tasks/archive/closed-20261231/R1_QWEN_DEPENDENCY_PROMPT_CONTRACT_TASK.md) and [the live report](../../tests/R1_E2E_LIVE_TEST_REPORT.md).

After independent QA/full gates, one V07 exact C06 rerun stopped at fixed `requirements.item/source_offset_pair` in both Qwen attempts. That is another wire/local mismatch: the present item schema allows each offset independently optional and nullable, while `RequirementDraft.validate_offsets` requires both or neither. V07 wording describes paired offsets, but the grammar does not. The missing `self_dependency` code in this one run is not a general dependency-quality result. Preserve the strict provenance validator and stop prompt-only retests; compare structural pair-safe wire shapes against the pinned converter and per-slot capacity before another request. No editor candidate or paid call was produced.
