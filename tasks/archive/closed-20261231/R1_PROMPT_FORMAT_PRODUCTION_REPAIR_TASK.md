> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 production prompt-format repair

## Task brief

- **Task name:** R1-PRODUCTION-PROMPT-FORMAT.
- **Responsible role:** AI Engineer.
- **Task difficulty and assigned model:** Hard; delegated by the PM to the current agent.
- **Reasoning effort and reason:** High; prompt parsing affects authoritative requirement coverage and safe-stop behavior.
- **Objective:** Stop declaring every durable original/enhanced prompt opaque. Preserve exact prompt content and select a safe per-prompt parser path for natural language, typed tags, JSON and XML.
- **Current status:** Implemented and CPU-qualified; independent QA caught a JSON duplicate-key defect, now fixed and retested.
- **What was already done:** The first fresh matched-source Qwen-first job stopped at review with `source_not_losslessly_parsed`. Production `_planning_invocation` hardcodes `PromptFormat.OPAQUE`. The existing prompt parser and requirement ledger already handle all four declared formats.
- **Scope and affected files:** Isolated prompt-format selection helper, narrow production invocation integration, a duplicate-key fail-closed fix in the existing JSON prompt parser, and focused unit tests. No wire-contract, runtime-store, configuration, provider, model or service changes.
- **Expected output:** Exact raw prompt preservation; JSON/XML-looking malformed input remains a parser review; fully recognized typed tag sequences use structured parsing; other content uses bounded natural-language planning. Original and enhanced prompts are classified separately.
- **Acceptance criteria:** No blanket opaque declaration; both wire 0.5 and projected 0.6 retain their current request fields and authority semantics; valid examples of all four formats select the expected parser; malformed/ambiguous input and JSON duplicate keys do not fabricate or drop structured requirements; focused tests and lint pass.
- **Constraints and security cautions:** No model/GPU/cloud calls, secret access, large downloads, shared task/status edits or hidden format override. Do not infer a format from a filename, provider or profile. Do not change 0.5/0.6 wire payloads or trust unverified prompt-evidence claims as parser results.
- **What must not be repeated:** Do not rerun the paid live case, old C06 case or previous model qualifications; this patch establishes parser routing only, not Qwen semantic completeness.

### Configuration impact

None. Prompt-format selection and duplicate-key rejection are bounded protocol parsing rules over each exact request prompt, not deployment, model, resource or user quality choices. The 0.5 schema has no format field; 0.6 evidence identity is projected to the same 0.5 planning request and must not be silently reinterpreted as authoritative proof. Existing parser limits and Qwen/Gemini budgets remain unchanged. The helper will classify leading structured syntax conservatively and send ambiguous untyped text through the existing natural-language planner.

## Completion report

- **Work completed:** Added conservative 0.5 syntax routing and a 0.6 evidence-reparse path. Production reloads the hash-verified durable request, checks it projects exactly to the queued planning request, and rejects any declared parser identity mismatch. Original and enhanced prompts are handled independently. JSON object parsing now rejects duplicate decoded keys at every nesting level, rather than silently retaining only the last value.
- **Result and evidence:** 111 CPU tests passed across production, parser, ledger and runtime suites. Ruff, Flake8 and strict mypy passed for changed source. No model, GPU, paid API or live job was run.
- **Important changes and reasons:** A leading JSON/XML sigil selects that bounded parser even when malformed, so invalid structured input cannot be silently treated as prose. Duplicate JSON keys can otherwise erase authoritative obligations while still looking parsed; nested and escaped-equivalent duplicates now produce `json_malformed` and review. Only fully recognized typed tag sequences are tags in 0.5; all other untyped/mixed text goes through bounded natural-language planning. A 0.6 declaration is honored only after durable request integrity, projection equality and computed parser identity checks.
- **Problems, risks and remaining work:** 0.5 has no explicit format field, so ambiguous comma-separated tags remain natural language by design. Correct parser routing does not prove Qwen semantic completeness. A fresh independent live case is needed for end-to-end evaluation; the earlier failed case is not retroactively repaired.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Legacy 0.5 format selection | No new setting; exact `original_prompt` and `enhanced_prompt` strings | Contract length and safe parser bounds; only recognized leading syntax/typed tags select structured modes | Existing wire 0.5 examples | `test_legacy_format_selection_is_conservative`, natural-language and malformed-structure tests | Protocol-bound grammar/safety rule |
| Wire 0.6 declared format and parser identity | `prompt_evidence.original` / `.enhanced` in versioned request artifact | Contract SHA binding; hash-verified artifact read; exact queued 0.5 projection; reconstructed parser identity equality | Existing wire 0.6 contract examples | `test_planning_invocation_honors_verified_v06_format_and_rejects_mismatch`, helper mismatch test | Protocol-bound, explicitly supplied value |
| Prompt parsing limits | Existing `PromptParseLimits`; unchanged | Existing bounds remain active for all selected formats | Existing parser tests | `test_prompts.py` plus malformed-structure test | Existing validated parser bounds, unchanged |
| Duplicate JSON object key safety | No setting; lossless JSON object parser rule | Reject repeated decoded keys at every object nesting level | Existing JSON parser path | `test_duplicate_json_keys_cannot_drop_original_obligations` covers top-level, nested and escape-equivalent keys | Safety-bound |
| Planner/provider/model budgets and lifecycle | Existing configuration; unchanged | No changed setting or fallback | Existing runtime profiles | `test_correction_production.py` and `test_correction_runtime.py` | Configurable, unchanged |

## Handoff

- **Current status:** CPU-qualified; awaits independent QA and a separate live evaluation decision.
- **What was already done:** Conservative routing, 0.6 durable evidence verification, duplicate-key fail-closed JSON parsing and 111 no-model tests.
- **What the next agent must do:** Independently review the authority boundary and, only after acceptance, use a fresh authorized case to evaluate live planner behavior.
- **What must not be repeated:** Do not relabel the previous safe stop as a pass or use paid/model calls to validate this parser patch.
