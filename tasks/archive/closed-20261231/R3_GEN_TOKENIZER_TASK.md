> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Implementation attempt 1 (sonnet-gentok2) - progress note

- Gemini limit CLOSED: `https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image` fetched 2026-10-10: "Input token limit 65,536", "Output token limit 4,096" (documented, primary).
- Scope fact (experiment, closure probe of `test_evidence_hash_scopes` helpers): `config`, `image_generation(_client)`, `generation_registry`, `qwen_prompt_tokens`, `flux_prompt_tokens`, `prompt_enhancement`, `model_artifacts` are inside every qualified closure; `generation_pipeline_runtime`, `gemini_generator` are not. So: no in-closure file may import the new module (it would widen a scope); the settings model lives in `generation_registry.py` (already in closure), the budget module `generation_prompt_budget.py` is imported only by `generation_pipeline_runtime`.
- Decision: `prompt_budget` sits on `GeneratorSettings` (sibling of `client`), not in `GenerationClientSettings`, so the client `deployment()` bytes stay unchanged.

## Implementation attempt 1 (sonnet-gentok2) - result

### Implemented

- `generation_registry.py`: `GeneratorSettings.prompt_budget` (`rule`, `tokenizer_path` under `models/`, `tokenizer_manifest_sha256`) with validator `prompt_budget_binds_the_route`: an enabled generator needs a budget; the rule matches the family; Qwen on `vllm_omni` is refused (`generator_prompt_budget_unsupported`); the manifest equals the approved one; FLUX `max_prompt_tokens <= 512`. `GeminiGeneratorSettings.max_input_tokens` and `max_prompt_characters` (characters never exceed the documented token limit; a character gate, not a token count).
- New `generation_prompt_budget.py` (imported only by `generation_pipeline_runtime`, so no evidence-hash scope widens): `GeneratorTokenizerBudget` over the verified torch-free loaders (`flux_prompt_tokens`, new `qwen_prompt_tokens.load_verified_qwen_tokenizer`). FLUX counts the chat-templated prompt (12 template tokens) and refuses above the limit (no silent truncation). Qwen counts the bare prompt against the listener limit, refuses a template frame at or above 8192 and refuses reserved control text. A lone surrogate gives `prompt_not_encodable`. The build refuses a missing budget, an unapproved manifest, another model revision, and an absent or changed tokenizer; nothing is estimated.
- `generation_pipeline_runtime.py`: `Utf8UpperBoundBudget` removed; the per-generator budget is built once (a failure is not cached); `prepare_prompt` measures the final prompt and records `lineage["prompt_budget"]` (rule, template, manifest sha, limit, tokens); `generate_call` re-checks before the client call (closes the enhancement-timeout fallback).
- `gemini_generator.py`: gate `len(prompt) > min(65,536 constant, max_prompt_characters)`.
- `config.py` (prompt-budget block only): `generation_prompt_tokenizer_<name>` component under `models`.
- Profiles: `prompt_budget` in dev (2), h200 (FLUX only; the vllm_omni Qwen has a comment, no key), qwen and sglang examples, r3-gen-8gb example (2); Gemini overlay `max_input_tokens: 65536`, `max_prompt_characters: 8192`.

### Research evidence (closed this attempt)

| Question | Source | Class | Finding |
|---|---|---|---|
| Gemini limit | `https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image`, fetched 2026-10-10 | documented (primary) | input 65,536, output 4,096 |
| vLLM-Omni Qwen-Image-2.1 template and truncation | none | unverified | untraced; route refused by config (`generator_prompt_budget_unsupported`), no estimate |
| Real tokenizer vs `Qwen2TokenizerFast` | test run | experiment | counts equal on the bounded corpus |
| Vietnamese | self-built 1,590-byte prompt (the original N080 text was not recorded) | experiment | FLUX 372 / Qwen 360 tokens; the byte bound over-rejected it |

### Configuration audit

| Value | Config path | Validation | Profile | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| rule | `generators.<id>.prompt_budget.rule` | Literal; matches family; Qwen+vllm_omni refused | dev, h200, examples | config tests in `test_generation_prompt_budget.py` | configurable |
| tokenizer dir | `prompt_budget.tokenizer_path` | under `models/`, no `..`, links resolved | dev, h200, examples | outside-path and missing-dir refusals | configurable |
| manifest sha | `prompt_budget.tokenizer_manifest_sha256` | 64 lowercase hex, equals approved | all | mismatch and tamper refusals | artifact-bound |
| model revision | existing `client.identity` | equals approved revision (at build) | all | wrong-revision refusal | artifact-bound |
| prompt limit | `request.max_prompt_tokens` (existing) | FLUX <= 512 | all | 512/513 boundary, non-default override, above-ceiling refusal | configurable |
| Gemini token limit | `gemini.max_input_tokens` | 1..1,048,576 | gemini overlay | VALUE_ROWS override, cross-field refusal | configurable |
| Gemini char bound | `gemini.max_prompt_characters` | 1..1,048,576, <= `max_input_tokens` | gemini overlay | gate test, refusal | configurable |
| 512 ceiling | `FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS` | n/a | n/a | ceiling test | artifact-bound |
| 8192 positions | `_QWEN_ROPE_POSITIONS` | n/a | n/a | 8191/8192 double test (unreachable at dev limit 2048) | protocol-bound |
| template text and ids | `_QWEN_TEMPLATE_*`, `_FLUX_TEMPLATE_ID`, `_QWEN_TEMPLATE_ID` | n/a | n/a | golden counts 12 and 22 | artifact-bound |
| `prompt_not_encodable`, `generator_token_budget_identity_mismatch` | failure codes | match the code regex | n/a | tests | protocol-bound |
| `MAX_PROMPT_CHARACTERS` 65,536 | existing constant | n/a | n/a | existing | protocol-bound |
| `WordTokenizer` double | tests only | n/a | n/a | n/a | test-only |

### Tests and mutants

- New `tests/unit/test_generation_prompt_budget.py` (50 tests; the real-tokenizer ones skip cleanly when files are absent and, from a worktree, read the canonical root `models/` read-only): golden counts, 512 boundary, Vietnamese/CJK/emoji/NUL/surrogate sweep, reserved tokens, tamper/missing/extra file, parity with `Qwen2TokenizerFast`, Hypothesis (monotone under append; `check` refuses iff `count > limit`; FLUX ceiling), config override and refusal, profile sweep. Wiring tests added to `test_generation_pipeline_runtime.py` and `test_gemini_generator.py`; `test_generation_registry.py`, `test_image_generation.py` and `test_auto_reference_off_golden.py` (digests re-pinned) updated. `test_evidence_hash_scopes.py` is unchanged and passes.
- Delta run (`-n 2`): 693 passed, 25 skipped (existing Qwen/FLUX tests that look for models inside the worktree).
- ruff check: "All checks passed". `ruff format --check`: "14 files already formatted". mypy: "Success: no issues found in 252 source files".
- Mutants, 11 of 11 killed on a copied tree (focused tests, `-x`): M1 rule selection `==` to `!=`; M2 `check` `>` to `>=`; M3 RoPE `>=` to `>`; M4 drop count removed; M5 reserved-token check off; M6 runtime identity check off; M7 `generate_call` fit removed; M8 `final` to `candidate`; M9 blank `" "` substitution removed; M10 registry FLUX ceiling off; M11 Gemini bound replaced by the constant.

### Not run

GPU or live generation; vLLM-Omni Qwen source trace; Windows and Ubuntu CI; full suite (PM at integration); FLUX 9B (no approved manifest, refused); real-tokenizer tests in an environment without any `models/` (they skip); the Qwen 8192 rule against the real tokenizer (unreachable at limit 2048, double only).

### Residuals

The negative prompt is not budgeted. The Gemini gate counts characters, not tokens. The first budget build is a ~0.3 s load run through `asyncio.to_thread`. Docs, README, `implementation-notes.md` and the lesson on finding 5 are left to acceptance (decision 113).

### Handoff labels

- **Current status:** implemented, self-reviewed, delta tests green, 11 of 11 mutants killed, staged with `git add`, not committed.
- **What was already done:** everything above.
- **What the next agent must do:** review (`opus-qa-high`); at acceptance update README, example docs, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` (byte-proxy false assumption) and the N080 Gemini row to "documented, primary"; trace vLLM-Omni Qwen before enabling that route.
- **What must not be repeated:** the N080 research; any byte or character estimate for the generator; a `transformers` import in the counting path; re-running the killed mutants.

## Implementation attempt 2 (sonnet-gentok2) - result

Fixes the Opus review (`tasks/R3_GEN_TOKENIZER_A1_REVIEW_CLAUDE.md`) as bug classes. Changes are unstaged.

### Bug classes and sibling sweeps

| Finding | Class | Fix | Sibling sweep |
|---|---|---|---|
| F1 P2 | Denylist of untraced routes (a new pair silently got a budget) | `TRACED_PROMPT_BUDGET_ROUTES` allowlist (rule -> runtimes) and `prompt_budget_route_refusal`, used by the config validator (budget present or required) and by `build_generator_budget`; every other pair is `generator_prompt_budget_unsupported` with a reason | All 2 rules x 3 runtimes at build and at config load, unknown rule and runtime strings, disabled-with-budget, profile sweep now uses the allowlist, Hypothesis: a pair yields no refusal iff it is in the allowlist |
| F2 P3 | Unsound bound (a character cap is not a token bound) | `gemini.max_tokens_per_character` (1..16, default 4 in the overlay); validator rejects `max_prompt_characters * ratio > max_input_tokens` | Boundary equal/over, ratio 0/17/bool/str/float rows, real-tokenizer Tangut `U+17000` check (<= 4 tokens/char on both tokenizers), fake-Gemini `chr(0x17000)` input stays within the limit |
| F3 P3 | Surviving mutant: load-time tokenizer containment untested | Link-escape test: a junction/symlink under `models/` that leaves the root is refused by `resolve_runtime_settings`; positive control inside the root | Same block for FLUX and Qwen shares one `components` key pattern; mutant M6 killed |
| Question | Chat-control text in a FLUX prompt (template injection) | `_PinnedChatTokenizer.reserved_tokens()` from the verified `tokenizer.json` added tokens plus named tokens of `tokenizer_config.json`; `GeneratorTokenizerBudget` refuses on both routes with `prompt_reserved_token`; unreadable list is a setup refusal | 5 control strings x 2 routes x `count`/`check`; every derived token; lookalikes are counted, not refused (spaced, truncated, upper case, fullwidth) |

### Configuration audit (attempt 2 rows)

| Value | Config path | Validation | Profile | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| tokens per character | `gemini.max_tokens_per_character` | strict int 1..16; `chars * ratio <= max_input_tokens` | gemini overlay (4) and `gemini_generator_payload` | VALUE_ROWS (0, 17, True, "4", 1.5) and the cross-field refusal | configurable (an assumption, labelled) |
| traced routes | `TRACED_PROMPT_BUDGET_ROUTES` | allowlist, unknown rule or runtime refused | n/a | per-pair refusal tests, property test, N080 | artifact-bound (N080 findings 1, 3, 9, 10; N041; N079) |
| control-text list | derived from the verified tokenizer files | non-empty tuple of non-empty strings | n/a | derived-list test, unreadable-list refusal | artifact-bound |
| `prompt_reserved_token` | failure code | reuses the Qwen code | n/a | both routes tested | protocol-bound |
| `FLUX_TEMPLATE_TOKENS` 12, `4 * 100` | tests | n/a | n/a | n/a | test-only |

### Tests and mutants

- `-n 2`: the three core files (`test_generation_prompt_budget.py`, `test_gemini_generator.py`, `test_evidence_hash_scopes.py`) 378 passed. The 26 other files that touch the registry, pipeline or FLUX tokenizer (including `test_auto_reference_off_golden.py`, no digest change needed): 1559 passed, 6 skipped (existing FLUX tokenizer tests that look for `models/` in the worktree). `test_evidence_hash_scopes.py` unchanged.
- ruff check: "All checks passed". `ruff format --check` on the working copy (CRLF checkout, `line-ending = "lf"`) reports "5 files would be reformatted, 1 file already formatted" because of line endings only; on LF-normalised copies the output is "6 files already formatted". mypy over `src`: no errors (tests are outside the mypy scope).
- Mutants, 6 of 6 killed: M1 FLUX allowlist gains `sglang_diffusion`; M2 route refusal skipped at build; M3 Gemini ratio `*` to `+`; M4 FLUX skips the reserved check; M5 reserved-list dedupe removed (the first M5 variant, dropping the named tokens, survived because the named tokens are a subset of the added tokens in the approved files, equivalent); M6 config containment block removed (the F3 mutant).

### Not run

GPU or live generation; Windows and Ubuntu CI; the full suite (PM); Gemini live token measurement (the ratio stays an assumption); a Linux run of the symlink branch of the link test.

### Residuals

The budget does not bind `client.identity.runtime_revision`. The Gemini gate excludes reference-image tokens. vLLM-Omni Qwen, SGLang FLUX and FLUX 9B routes stay refused. Reviewer notes N1 and N3 are not acted on. N080 and its index are updated; README, `implementation-notes.md` and lessons are left to acceptance.

### Handoff labels

- **Current status:** attempt 2 implemented, tests green, 6 of 6 mutants killed, unstaged.
- **What was already done:** F1, F2, F3 and the control-text refusal, with tests, N080 and this section.
- **What the next agent must do:** re-review the delta only (the four classes above); at acceptance update README, `implementation-notes.md`, lessons.
- **What must not be repeated:** the N080 research; the killed mutants.
