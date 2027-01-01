> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-TOKEN-CONFIG: every model's output-token limit and the planner attempt count are configurable (decisions 298a, 299a)

Implementer `sonnet-token-config` (`sonnet-implementer-high`, Claude Sonnet 5.5, effort high), worktree `.tmp/worktrees/r3-token-config`, branch `r3-token-config-20261013` from `65e41963`. Requirements: R3-E2E generation pipeline (cites the planner and VLM requirements of [tasks/REQUIREMENTS.md](REQUIREMENTS.md)); user words in the brief (Vietnamese kept in the brief; summary: every model's max new tokens set by config, all 8192; planner attempts 4 is fine but configurable).

## Task brief

- **Objective:** (1) inventory every model call with an output or new-token limit; (2) make each a validated config value, 8192 in every committed profile and example, with a context check that fails instead of clamping; (3) `MAX_PLANNER_ATTEMPTS` becomes validated config `requirement_planner.max_attempts` (default 4) bounded by a protocol limit; (4) list the stale evidence families.
- **Research required before code:** (a) does the installed `google-genai` `GenerateContentConfig` accept `max_output_tokens`? (b) how does llama.cpp split `--ctx-size` across `--parallel` slots (already encoded in `config.py`; cite)? (c) is the planner attempt sequence bounded at 4 by structure? Answers in `Research evidence` below.

### Configuration impact

| Setting | Schema | Profile source | Change |
|---|---|---|---|
| `vision.max_output_tokens` (+ `vision.stage_overrides.*.max_output_tokens`) | `VisionSettings`, `VisionStageOverrides` (`config.py`), already validated 1..65536 | every profile with a `vision` block | 4096 (planner override 6144) -> 8192 |
| `vlm.enhancement.max_output_tokens` (enhancer role) | `vlm_selection.py:230` | every profile with a `vlm` block | 2048 -> 8192 |
| `claude.max_output_tokens` (all Claude roles) | `claude_settings.py:344` | dev, linux-h200 (4096) and the examples (8192) | all 8192 |
| `vlm_diagnostic.max_output_tokens` (Gemini diagnostic) | `config.py:4073` | dev | already 8192 |
| `requirement_planner.gemini_fallback.max_output_tokens` (Gemini planner fallback) | NEW required field, `GeminiPlannerFallbackSettings` | every profile with `requirement_planner` | NEW (the call sent no limit) |
| `wp8` thinking `max_output_tokens` (evaluation) | `wp8_contracts.py:570` | `configs/evaluation/wp8.example.yaml` | 4096 -> 8192 |
| `requirement_planner.max_attempts` | NEW required field, `RequirementPlannerSettings`, `1 <= n <= PLANNER_ATTEMPT_PROTOCOL_LIMIT (4)` | every profile with `requirement_planner` | NEW, 4 |
| `vision.context_size` | existing, `config.py:992` | managed-local profiles | raised where the existing fit checks fail with 8192 (reported below, never silent) |

Not changed (input limits, not output): FLUX `flux_prompt_contract.max_tokens` 512 and `generation.*.max_prompt_tokens` (text-encoder `max_sequence_length`, artifact/qualification-bound, `flux_prompt_tokens.py:66` "raising it requires separate GPU qualification").

## Progress notes (context handoff)

- Done (src): `contracts.PLANNER_ATTEMPT_PROTOCOL_LIMIT`; `requirement_ledger.MAX_PLANNER_ATTEMPTS` aliases it; `RequirementPlannerSettings.max_attempts` (1..4); `GeminiPlannerFallbackSettings.max_output_tokens` (1..65536); `GeminiFlashLitePlannerSettings.max_output_tokens` sent in `GenerateContentConfig`; `RequirementPlannerService(max_attempts=...)` guards before every non-first attempt (local retry, Claude escalation, its repair, Gemini fallback, window-route-then-cap). `ruff format` clean (two files had CRLF from my rewrite; fixed to LF).
- Done (configs): scripted rewrite (`.tmp/token-config/rewrite_profiles.py`) set every `vision`/stage-override/`vlm.enhancement`/`claude`/wp8 `max_output_tokens` to 8192, added `requirement_planner.max_attempts: 4` and `gemini_fallback.max_output_tokens: 8192` (20 profiles), and raised `vision.context_size` 16384 -> 28672 in every managed profile (2 slots: per-slot 14336 keeps the old prompt+image room and the five-reference enhancer boundary; 24576 was tried and failed the shipped four-reference enhancer fit). All runtime profiles load (`.tmp/token-config/load_all.py`).
- Done (tests): `test_token_limit_config.py`, `test_planner_attempt_cap.py`, Gemini planner tests, `max_attempts=4` added to ~49 service constructions, `config_factories` 8192.
- Open: digest pins in `test_auto_reference_off_golden.py`; run wider focused set (background run started before test edits is stale); depth + hash-scope tests; docs; mutants; ruff/flake8/mypy once; audit rows, Research evidence, stale list, context-raise report, handoff labels below.

## Inventory (file:line, value, configurable?)

| Call | Where the limit is sent | Value before | Configurable before |
|---|---|---|---|
| Local VLM planner, audit, verifier, exterior check (uses the audit/verification stage client) | `vlm_runtime.py:231` from `VisionSettings.request_parameters` (`config.py:1117`), `qwen_client.py:822,853,1062` | 4096 (vlm-* examples: planner 6144) | yes, per stage override |
| Local VLM enhancer | `qwen_client.py:1355` from `vlm.enhancement.max_output_tokens` | 2048 | yes |
| Claude (planner primary/fallback/escalation/repair, audit, verification, enhancement) | `claude_client.py:604` from `claude.max_output_tokens` | dev, h200 4096; examples 8192 | yes (one shared value) |
| Gemini diagnostic (evaluation only) | `vlm_diagnostic.py:1276` | 8192 | yes |
| Gemini planner fallback | `gemini_flash_lite_planner.py:204` (`GenerateContentConfig`) | none sent | NO -> added |
| Gemini editor / generator (image output) | `gemini_editor.py:215`, `gemini_generator.py:603` send only `thinking_level` | none | not a text-token call; unchanged, PM question |
| FLUX.2 / Qwen-Image prompt encoders | `flux2_editor.py:438`, `flux2_image_backend.py:346` `max_sequence_length` | 512 | yes (`flux_prompt_contract.max_tokens`), an input limit, unchanged |
| WP8 thinking evaluation | `wp8_evaluation.py:1756` | 4096 | yes |

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does `GenerateContentConfig` accept `max_output_tokens`? | installed `google-genai` 2.23.0, `types.GenerateContentConfig` (wire name `maxOutputTokens`) | raw (library source in `.venv`) | Field exists, int; a `MAX_TOKENS` finish reason is already mapped to `RESPONSE_FAILURE` by the planner provider, so a too-small limit fails closed | source-verified |
| How does llama.cpp split `--ctx-size` over `--parallel`? | existing encoding in `config.py:1230-1244, 7633, 7701, 8313-8325`; [N024](../docs/note/N024-qwen-vlm-inference-config-boundary.md) (observed 16384/2 = 8192 per slot) | summary (existing note, not re-researched) | Per-slot context = `context_size // server_parallel_slots`; the repo rule is `largest_output + images * image_max_tokens < per-slot context`; prompt text is not in that guard | source-verified (code) + experiment (N024 observation) |
| Is the planner attempt sequence bounded at 4 by structure? | `requirement_planner.py` (`plan`, `_primary_repair_due`, escalation and repair branches) and `requirement_ledger.py` evidence schema (`planner_attempts` max `MAX_PLANNER_ATTEMPTS`) | raw (code inspection) | Local normal + local retry + one Claude escalation + its one repair = 4; a service with escalation allows no further fallback. The cap is guard-only: a blocked attempt records nothing | source-verified |
| Do Claude roles accept 8192 output tokens? | `claude_client.py:604` sends it as `max_tokens`; [N069](../docs/note/N069-claude-api-provider.md) says `1..snapshot max_tokens` | summary | `claude_settings.py:344` enforces `ge=1`; `claude_capabilities.py:137` refuses a value above the model snapshot's `max_output_tokens` before any reserve (pre-existing, unchanged) | source-verified (code); the live snapshot value for the pinned Haiku was not re-read (`not_run`) |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Local VLM output tokens, all stages (planner, audit, verifier, exterior) | `vision.max_output_tokens`, `vision.stage_overrides.*.max_output_tokens` (`config.py:993`) | strict int 1..65536; managed context must hold it (`config.py:1230`, 7633, 7701, 8313) | every `vision` profile: 8192 | `test_token_limit_config.py::test_vision_output_limit_override_and_refusals`, `test_undersized_context_fails_validation_instead_of_clamping` | configurable (65536 = protocol-bound sanity bound) |
| Enhancer output tokens | `vlm.enhancement.max_output_tokens` (`vlm_selection.py:230`) | strict int 1..65536; same fit rule via `vlm_selection.py:380` | every `vlm` profile: 8192 | `test_enhancer_output_limit_override_and_refusals` | configurable |
| Claude output tokens (all roles) | `claude.max_output_tokens` (`claude_settings.py:344`) | strict int >= 1; thinking budget must stay below it | dev, h200, all examples: 8192 | `test_claude_output_limit_override_and_refusals`, existing `test_haiku_escalation` | configurable (model cap enforced by `claude_capabilities.py:137`) |
| Gemini diagnostic output tokens | `vlm_diagnostic.max_output_tokens` (`config.py:4078`) | strict int 1..65536 | dev: 8192 (unchanged) | existing `test_vlm_diagnostic_config.py` | configurable |
| Gemini planner fallback output tokens | NEW `requirement_planner.gemini_fallback.max_output_tokens` (`config.py:3898`) -> `requirement_runtime.py:285` -> `gemini_flash_lite_planner.py:98,221` | strict int 1..65536, required in every profile | 20 profiles: 8192 | `test_gemini_planner_fallback_output_limit_override_and_refusals`; `test_gemini_flash_lite_planner.py` (value reaches `GenerateContentConfig`, required-field refusal) | configurable |
| WP8 thinking evaluation output tokens | `thinking.max_output_tokens` (`wp8_contracts.py:570`) | strict int 2..65536; budget below it | `wp8.example.yaml`: 8192 | existing `test_wp8_contracts.py` | configurable |
| Planner attempt cap | NEW `requirement_planner.max_attempts` (`config.py:3991`) -> `requirement_runtime.py:341` -> `RequirementPlannerService` (`requirement_planner.py:477`, guards 635, 696, 774, 811, 832, 890) | strict int 1..`PLANNER_ATTEMPT_PROTOCOL_LIMIT`; service re-validates `type is int` | 20 profiles: 4 | `test_planner_attempt_cap.py` (caps 1/2/3/4, window-routed, refusals), `test_planner_attempt_cap_override_and_refusals` | configurable; the limit 4 is protocol-bound (`contracts.py:33`, evidence schema `MAX_PLANNER_ATTEMPTS`) |
| Per-slot context that holds output plus images | `vision.context_size` (`config.py:992`) | existing fit checks above, failure not clamp | managed profiles 16384 -> 28672 | `test_managed_profiles_hold_the_limit_in_the_per_slot_context`, `test_undersized_context_fails_validation_instead_of_clamping` | configurable (raise reported below) |
| Text-encoder `max_sequence_length` (FLUX 512, Qwen-Image) | `flux_prompt_contract.max_tokens`, `generation.*.max_prompt_tokens` | existing | unchanged | existing | artifact-bound (input limit, not an output limit) |
| Gemini editor / generator (image output) | none sent | n/a | unchanged | n/a | not a text-token call; open PM question |
| 65_536 upper bounds on new fields | `Field(le=65_536)` | strict | n/a | refusal tests above | protocol-bound (same bound as the sibling fields) |
| `max_attempts=4` in test constructions | test fixtures | n/a | n/a | n/a | test-only |

## Context-raise report (never silent)

- Raised `vision.context_size` **16384 -> 28672** in the 18 managed-local profiles: `dev`, `linux-h200`, `evaluation/r3-gen-8gb*` (2), `external-editor`, `external-sam3`, `external-sglang-qwen-image-2-1`, `external-vllm-omni-flux2-klein*` (2), `flux2-klein-native-mask`, `qwen-image-2-1`, `r1-*` (4), `services/vlm*` (3). With 2 slots this is 14336 per slot, which keeps the former prompt-plus-image room after an 8192 output (the enhancer still fits five reference images, not six). Without the raise, load fails with `fit below per-slot context` (the refusal is tested). This is a **PM decision pending user review**: VRAM/KV-cache cost on the 8 GB card is `not_run` (no GPU); H200 needs no memory change.
- Models affected: the Qwen3.5-2B GGUF managed VLM (planner, audit, verifier, exterior, enhancer) in every managed profile.
- Not raised, cannot be checked in config: profiles with `context_size: null` (`external-qwen`, `vlm-llamacpp`, `vlm-sglang`, `vlm-vllm`, `services/correction`; the remote server owns the context and 8192 is sent unchecked). `configs/vast/*.json` (`qwen38-27b`) are raised 16384 -> 28672 because they render over `dev.yaml` and failed the same fit check; `test_vast_host.py` KV arithmetic (1,879,048,192 B) and VLM total (15,726,052,960 B) and `docs/note/N079-vast-gpu-host.md` follow; the L40S/5090 residency plan fits are asserted unchanged by `test_residency_plan_on_the_l40s_and_the_secondary_5090`, measured peak VRAM is `not_run`.

## Progress notes 2 (context handoff)

- Done: all src, config, test and doc edits; ruff check clean, `ruff format --check` "26 files already formatted", flake8 clean on the changed files, project `mypy` "Success: no issues found in 273 source files" (mypy config scans `src` only).
- Research evidence, Configuration audit and Context-raise report written above. Still missing: Stale-evidence list, Checks, Mutants, `not_run`, four handoff labels, scratch cleanup.
- Test run state: the first wide run (about 175 files) reached about 66% with roughly 40 failures that were not named (output was `-q`); it was stopped (own PID tree). The test machine is contended (other agents hold the 4 test slots; files that took 40 s alone take many minutes). Current run: `.tmp/token-config/target.sh` (76 targeted files, `-v`, log `.tmp/token-config/target.log`, grep ` FAILED`). Targets list: `.tmp/token-config/target.txt`. A full-suite run is `not_run`; the Ubuntu CI of the push is canonical.
- Next: read FAILED lines from `target.log`, fix those caused by 8192 / context 28672 / `max_attempts`, re-run only the failed tests; then `test_evidence_hash_scopes`, golden (nine re-pinned), depth tests (inside the target list); then 3-10 mutants on a scratch copy; then the stale-evidence list from `test_evidence_hash_scopes` and the pins; clean `.tmp/token-config/`.

## Stale-evidence list (never relabelled)

Computed by importing each evidence family's implementation tuple (`.tmp/token-config/stale.py`, closures already proven complete by `tests/unit/test_evidence_hash_scopes.py`) and intersecting it with the changed sources (`config.py`, `contracts.py`, `gemini_flash_lite_planner.py`, `requirement_ledger.py`, `requirement_planner.py`, `requirement_runtime.py`) and the changed YAML profiles.

| Evidence family (tuple) | Changed files in its closure | Status |
| --- | --- | --- |
| `flux2_private_http.IMPLEMENTATION_FILES` (213 files) | all six | stale |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` (213) | all six | stale |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (213) and `images_edit_qualification.IMPLEMENTATION_FILES` (213) | all six | stale |
| `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` (214) / `images_edit_capacity_one_qualification` | all six | stale |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (213) | all six | stale |
| `embedding_live_smoke._IMPLEMENTATION_FILES` (10) | `config.py` | stale |
| `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` (21), `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` (23), `qwen21_qualification.BASE_/SERVICE_IMPLEMENTATION_FILES` (24/22) | none | **not stale** (closures do not reach the changed files) |

Config-bound evidence: any report that binds `runtime_config_sha256` of `configs/dev.yaml`, `linux-h200`, `services/correction.example`, `external-vllm-omni-flux2-klein-9b`, `external-vllm-omni-flux2-klein`, `r1-c06-three-route`, `r1-gemini-planner-e2e`, `r1-private-flux`, `r1-white-mug-e2e` is stale: the pins in `tests/unit/test_auto_reference_off_golden.py` changed (prefixes in the Progress notes of this file and in the pin comment). Reports for the other profiles bind the profile file hash and are stale for the same reason (every committed profile changed). Planner-ledger records written under the old attempt bound are unaffected (the evidence bound is unchanged: 4).

## Progress notes 3 (context handoff)

- Targeted run (76 files, `.tmp/token-config/target.log`) found, and I fixed in files (not yet re-run): `test_auto_reference_config` (boundary 5 images at ctx 28672), `test_config` (max_output 14_336), `test_planner_contract_v3` (`_primary_repair_due` takes `attempts`), `test_qwen_client`/`test_vlm_runtime`/`test_wp9_diagnostic_script` (factory/profile limit 8192), `test_vlm_runtime` payload pins (8192, planner thinking budget bound 8192, slot-fit case 13_312), `test_wp8_contracts` (budget 8192), `configs/vast/l40s-host.json` + `rtx5090-host.json` (ctx 16384 -> 28672; they render over dev.yaml) with `test_vast_host.py` arithmetic and `docs/note/N079-vast-gpu-host.md`.
- Added: `RequirementPlannerService.max_attempts` property; `test_requirement_runtime.py` tests for the cap and the Gemini fallback output limit reaching the runtime (kills "constant instead of config" mutants).
- Stale-evidence list written above. ruff check clean, `ruff format --check` "31 files already formatted", flake8 clean, mypy "Success: no issues found in 273 source files" (before the last few test edits; they are tests only, re-run ruff on the test files at the end).
- Next: wait for the main run to end, re-run only the failed/edited test files (via test_slot, `-n 2`), then mutants with `.tmp/token-config/mut.py` (10 mutants, names `m1_...`..`m10_...`, run `python .tmp/token-config/mut.py m1_lt_to_le ...`), then Checks / Mutants / `not_run` / four labels in this file, clean `.tmp/token-config/`.

## Checks (each run once on the final bytes)

All pytest runs went through `tools/agent-workflow/test_slot.py`, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, `-n 2`, no GPU, no paid call.

| Check | Result |
| --- | --- |
| Targeted run, 76 files (changed-file closure, incl. `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2/3`) | 4871 passed, 21 skipped, 32 failed in 445 s; all 32 were stale numbers in tests (4096/16384/24576-era pins), fixed afterwards. The evidence-scope, golden and depth tests: 301 passed, 0 failed |
| Re-run of the 12 edited/failed files (`test_auto_reference_config`, `test_config`, `test_planner_contract_v3`, `test_qwen_client`, `test_vast_host`, `test_vlm_runtime`, `test_vlm_selection`, `test_wp8_contracts`, `test_wp9_diagnostic_script`, `test_requirement_runtime`, `test_token_limit_config`, `test_planner_attempt_cap`) | 957 passed, 1 skipped, 2 failed (`test_host_profile_override_changes_the_derived_numbers`: override ctx 32768 -> 57344 = 2x the new base; `test_run_refuses_a_bad_budget...`: thinking budget 4096 -> 8192); both then re-run: `198 passed, 1 skipped` |
| `ruff check` on the 34 changed Python files | `All checks passed!` |
| `ruff format --check` on the same 34 files | `34 files already formatted` |
| `flake8` on the same files | clean |
| `mypy` (project config, scans `src`) | `Success: no issues found in 273 source files` (run after the last `src` edit) |

## Mutants (scratch copy `.tmp/token-config/mut/`, focused tests, `-n 2`)

| Mutant | Site | Result |
| --- | --- | --- |
| m1 | `_attempt_allowed`: `<` -> `<=` | KILLED (2 failed) |
| m2 | drop the retry guard | KILLED |
| m3 | drop the escalation guard | KILLED |
| m4 | drop the escalation-repair guard | KILLED |
| m5 | constructor bound `limit` -> `limit + 1` | KILLED |
| m6 | `config.py` `max_attempts` `le` removed | KILLED |
| m7 | runtime passes constant 4 instead of `planner_settings.max_attempts` | KILLED |
| m8 | runtime passes constant 8192 for the Gemini fallback limit | KILLED |
| m9 | Gemini planner stops sending `max_output_tokens` | KILLED (2 failed) |
| m10 | `dev.yaml` enhancement 8192 -> 4096 | KILLED |

10/10 killed, 0 survivors; no extra test needed.

## not_run

- Full suite (worktree rule; Ubuntu CI of the push is canonical), Windows/Ubuntu dispatch.
- GPU/VRAM: KV-cache and peak VRAM at ctx 28672 on the 8 GB card and on the vast L40S/5090 hosts (no GPU here).
- Live Claude/Gemini/llama.cpp calls: no value was sent to a real provider (no paid calls); the live Claude model's own output ceiling at 8192 was not re-read from the provider.
- Profiles with `context_size: null`: the remote server's context cannot be validated in config.

## Open items for the PM

1. **Context raise 16384 -> 28672** (18 managed profiles + `configs/vast/l40s-host.json`, `rtx5090-host.json`) is needed so prompt + images + 8192 fits per slot; "PM decision pending user review" (VRAM cost unmeasured).
2. Gemini editor/generator (image output) has no text-token limit: unchanged. FLUX/Qwen-Image `max_sequence_length` is an input limit: unchanged.
3. Stale-evidence list above; no report was relabelled.

## Handoff

- **Current status:** implementation, tests, docs, task file complete in the worktree `r3-token-config` (branch `r3-token-config-20261013`); uncommitted, for the PM to commit. Lint/type clean, 10/10 mutants killed.
- **What was already done:** inventory; 8192 in every committed profile and example; validated config for the Gemini planner-fallback limit and `requirement_planner.max_attempts` (1..`PLANNER_ATTEMPT_PROTOCOL_LIMIT`=4, default 4); runtime and service wiring; context raise with fail-closed fit validation; nine golden digests re-pinned; new tests `test_token_limit_config.py`, `test_planner_attempt_cap.py`, two runtime tests; docs and notes.
- **What the next agent must do:** PM reviews the context-raise decision, commits, lets Ubuntu CI run the full suite, and regenerates the stale evidence families listed above when those reports are next needed.
- **What must not be repeated:** the targeted 76-file run, the re-runs, the mutants, ruff/flake8/mypy; do not relabel stale evidence; do not clamp output tokens silently or lower the limit to make a context fit.

## Acceptance follow-up (review ACCEPT; F1-F3, docs once per decision 113)

- **F1 (done):** `tests/unit/test_planner_attempt_cap.py` gained `test_cap_of_two_blocks_the_gemini_fallback_after_the_local_retry`, `test_cap_of_three_runs_the_gemini_fallback_once` and `test_cap_gates_the_claude_primary_repair[1-0]/[2-1]` (a scripted Claude primary with `primary_repair_attempts=1`). Mutants on a scratch copy (`src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` only; `test_planner_attempt_cap.py` + `test_requirement_planner.py`, `-n 2`): m1 (drop `_attempt_allowed` in `_primary_repair_due`) **KILLED** (1 failed, 67 passed); m2 (drop it at the Gemini fallback) **KILLED** (1 failed, 67 passed).
- **F2 (done):** `docs/dev-8gb.md` (28,672 context, its VRAM figures marked as measured at 16,384 and re-measured in the GPU round, `not_run`; no new numbers), `N070` (8192), `N029` (8192, noting 4096 at writing time). Grep of live docs (excluding `tasks/` history): remaining hits are historical records (`N024`, `implementation-notes.md` 636-648, tasks), unrelated limits (`N038`, `N069`, `N080`, `N081`, `R3-auto-add` placement bytes, `knowledge-platform`) or artifact sizes; left unchanged. `configs/README.md` now states the 8192 limits, the fit rule and the 28672 context for all committed profiles and the vast JSONs; the stale "8192 in the 8 GB examples" wording is fixed.
- **F3 (done):** audit row below. The reviewer's "about USD 0.02" does not match the committed prices; computed from `configs/dev.yaml` (`prices_usd_per_mtok.claude-haiku-5-5`: output 0.5 USD/MTok standard, 2.5 long prompt, `us_inference_multiplier` 1.1): +4096 tokens = +0.002 USD (standard) or +0.010 USD (long prompt; +0.011 with the multiplier) per call. Profile prices are not a live price read.

| Setting | Source | Change | Test | Class |
| --- | --- | --- | --- | --- |
| Claude worst-case USD reservation (output share) | `claude_usd_budget.py:166-177` `worst_case_cost` = `input_upper * dearest_input + max_output_tokens * output`; settlement by `settled_cost` (`:144`) uses real usage | output share of each reservation doubles with `claude.max_output_tokens` 4096 -> 8192; `claude.escalation.budget.usd` and call caps unchanged, so fewer calls fit the same reservation window; actual spend unchanged | existing budget tests; the limit's override and refusal tests are in `test_token_limit_config.py` | configurable (budget values stay operator config) |

- **Item 4:** `configs/README.md` and `implementation-notes.md` (R3-TOKEN-CONFIG section: change, decision, rejected, unchanged, vast hosts, cost) are complete.
- **Not for this task (F4):** golden-pin merge conflict with R3-MASKFREE-ROUTES; whoever merges second recomputes the digests and records the pre-change digest for all nine pins.
