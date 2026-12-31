> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 planner binding live fix (WP10 phase B blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1 (with Codex, decision 135).
- **Difficulty:** medium-hard. The change is in the planner contract and the structured-output path, and it is not high-risk under AGENTS.md section 13.
- **Review:** Gemini 3.8 Flash high (ordinary work under decision 135), reporting all findings in a single pass (decisions 112, 130 and 138).
- **Worktree:** `.tmp/worktrees/pbfix-20261004`, branch `pbfix-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B, 2026-10-04)

- WP10 created three fresh jobs on the tags-mug prompt with the current `configs/dev.yaml`. All three ended `needs_review` / `planner_incomplete`.
- Qwen3.5-2B (llama.cpp, `thinking: false`, 211 completion tokens, `finish_reason: stop`) returned the same 581-byte response on both the normal and the repair attempt (SHA-256 `0fd844de…`).
- That response failed `payload_validation` with code `planner_binding_kind` (`src/image_correction/requirement_ledger.py`, `RequirementPlannerPayload.validate_bindings`): an item whose kind is not in `_DEPENDENT_KINDS` carries `depends_on`.
- **Source:** the per-call evidence is `runs/wp10-final/vlm-evidence/*/requirement_*.json`. The planning evidence is the `planning_evidence-*.blob` files under `runs/wp10-final/store/corrections/r2-wp10-final-20261004-a/`. The response text was not persisted; only its hash was.
- **History:** the same prompt produced a four-row plan on 2026-09-28, before the decision 106.3 binding change (`3510eb4`, "Add explicit planner attribute-to-entity bindings"). That change's own record says that real tokenizer, grammar and live-model checks were `not_run`.

## Objective

Make the real planner path able to produce a valid payload under the binding contract, without weakening the contract.

## Required behaviour

1. **Root cause first.** Inspect the exact JSON schema or grammar that the planner request sends to the llama.cpp OpenAI-compatible endpoint (`response_format` or the equivalent), the planner prompt (V11) and the repair prompt. Record:
   - whether the structured-output schema lets `depends_on` appear on every kind;
   - why the repair attempt reproduced identical bytes, for example because the repair input does not carry the specific error, or because of deterministic decoding with an identical effective prompt.
2. **Fail-closed invariant:** a payload that binds from a non-dependent kind stays invalid. Never silently drop, rewrite or reinterpret model-provided bindings.
   - Fix this at the source:
     - make the structured-output schema kind-discriminated, so that `depends_on` is only admissible on dependent kinds (verify that the llama.cpp JSON-schema-to-grammar conversion in the pinned runtime supports the construct you use; record the evidence and version, or choose a supported construct);
     - make the prompt state the rule clearly;
     - make the repair attempt carry the precise, fixed-label validation code, so it is not a byte-identical retry.
   - Keep the Gemini planner projection consistent with the change.
3. **Siblings (decision 130):** sweep every binding validator code (`planner_binding_version`, `_duplicate`, `_self`, `_range`, `_cycle`, `_kind`, `_target_kind`, `_segment`). For each one, state whether the structured-output schema can prevent it. Where it cannot, state whether the repair message names it.
   - Add a tracked test table.
   - Add a Hypothesis property test: for every payload accepted by the generated schema shape, the binding validator never raises `planner_binding_kind`. Also cover any other code that the schema now prevents.
4. **Compatibility:**
   - Payload v2 and v3 behaviour, the wire version, WP13 producer and scorer support, and frozen gold stay correct.
   - If a contract or wire version must change, explain why and update `contracts/` and its README.
5. **Hash-scope impact:** list which bound evidence scopes in `configs/dev.yaml` and in the WP10 or WP13 manifests include the files you change. Prefer a change that stays outside the editor report scopes that phase A just requalified. If a phase A editor scope is touched, say so explicitly.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from the worktree.
- Keep scratch under the worktree `.tmp/`; delete it before handoff except for the cited reports.
- No GPU, no model load, no network and no provider call. The PM runs the live check afterwards.
- No installs. No commit, push or broad `git status` in the main checkout. Never touch `.secrets/`.
- At most 2 pytest workers. Run only the delta tests: planner, ledger, the Qwen client, the Gemini planner projection, WP13 producer and scorer, and the contract tests that touch the payload. Do not run the full suite.
- Targeted mutation testing: 3-10 mutants on the changed lines only (decision 110).
- Run ruff check, ruff format check, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none. The planner schema, prompt and repair text are protocol-bound contract artifacts, not user settings.
- If you add or change any configurable value (for example a repair or structured-output toggle), it must:
  - live in validated `config.py` settings;
  - appear in `configs/dev.yaml`, `configs/linux-h200.yaml` and the examples;
  - have a non-default override test.
- If there is none, write `None` with the concrete reason.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause, with evidence;
- the diff summary;
- the sibling sweep table;
- the tests and mutants, with the commands and results;
- the hash-scope impact;
- the Configuration audit, with every retained literal classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/pbfix-final.md` in the worktree.


## Attempt 1

The AGENT_TASK_TEMPLATE.md was copied and its concrete Configuration impact completed before the first runtime edit. The filled template and evidence follow. State: REVIEWING, scoped CPU/source implementation ready for PM review; live acceptance remains not_run.

## Task brief

- **Task name:** R2 planner binding live fix, attempt 1.
- **Responsible role:** assigned implementer; PM retains integration/review/live ownership.
- **Task difficulty and assigned model:** medium-hard; Codex GPT-6.1 Sol, tier 2 attempt 1, as specified by the assignment. No model/effort override or subagent was launched.
- **Reasoning effort and reason:** high per brief; source/schema/validator compatibility and sibling analysis.
- **Preloaded skills:** applied repository `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`; no GPU skill/run.
- **Objective:** prevent grammar-admissible non-dependent bindings and transmit precise validation feedback on the existing single repair.
- **Current status:** REVIEWING; no remaining concrete wrong outcome found in the scoped CPU checks.
- **What was already done:** read authoritative rules (canonical/worktree AGENTS and CLAUDE have identical SHA-256), start docs, lessons, template, brief, source/callers/tests/profiles and authorized read-only evidence. Verified worktree import and canonical interpreter.
- **Scope and affected files:** three runtime modules, four Python test files, contract/prompt guidance, this task and worktree plan/status/context. Candidate hashes: `.tmp/pbfix-candidate.json` (nine runtime/test/guidance files).
- **Expected output:** source fix, binding sibling/property regressions, targeted mutants, hash-scope inventory and one-page `.tmp/pbfix-final.md`.
- **Acceptance criteria:** unchanged fail-closed validator; disjoint generated kind schemas; eight exact repair codes; v2/v3/WP13 compatibility; CPU delta/static evidence and complete literal audit.
- **Constraints and security cautions:** no secret-directory inspection, installs, network/provider calls, GPU/model loading, commit/push or main-checkout git status. All writes in this worktree. One pytest worker; no full suite. Canonical interpreter read-only, user site/bytecode disabled, local temp/cache redirects.
- **What must not be repeated:** do not weaken/drop/reinterpret invalid bindings or rebind old evidence to this candidate. Do not rerun unchanged tests/mutants or spend live calls without PM scope.

### Configuration impact

**None.** Changes are code-owned schema/prompt/repair artifacts expressing the existing planner contract. No new/changed setting for model family/variant/task/format, provider/endpoint/artifacts, devices/dtype/RAM/VRAM, workers/concurrency/batching, geometry/steps/guidance/strength/seed, retries/deadlines, cache/temp/output directories or lifecycle. `VisionSettings` and `RequirementPlannerSettings` in `config.py`, dev/linux-h200/examples and provider budgets are unchanged. Existing configurable atomic-unit and context/output limits remain effective and tested.

PM decision pending user review: retain payload v3 / wire v4 / prompt V11 labels. This is a stricter projection of existing semantics, not a new capability or parser contract. Exact schema/prompt/source hashes change and old evidence must not qualify this candidate. No contract/wire version bump is needed; local parsing retains historical v2/v3. Guidance documents are corrected; broader notes/index updates wait for PM acceptance under section 13's docs-once policy.

## Completion report

- **Work completed:** shared `project_planner_requirement_item_schema` builds two disjoint `anyOf` objects with closed properties. Entity/global omit bindings; six dependent kinds admit the unchanged optional bounded array. Gemini replaces its item definition with this shape, permits the documented `maximum` keyword and explicitly requires v3/stage/requirements/non_visual. V11 states omission, uniqueness, existing targets and cycle rules. `schema_validation_codes` carries the previous attempt's bounded allowlisted codes only during repair. Neither validator nor WP13 producer/scorer/gold was edited. Tests cover refused repetition and complete corrected v2/v3 ledgers. Existing test annotations/intentional invalid-input ignores were made explicit so all changed Python files pass strict mypy; runtime behavior is unchanged by those annotation changes.
- **Result and evidence:** 519 unique delta tests have passing evidence: 517 passed in the final delta run, one corrected converter assertion passed in its focused rerun, and one added complete-v3 repair regression passed. Six mutants killed, none survived/invalid. Ruff, formatting, flake8 and strict win32 mypy pass. `.tmp/pbfix-checks.json` preserves outcomes including superseded failures; environment/candidate/hash-scope/mutation reports are separate. These are unit/mock_contract/offline converter results, not inference or semantic-quality proof.
- **Important changes and reasons:** reuse the actual `_DEPENDENT_KINDS` validator set rather than duplicate the allowlist. `anyOf` is implemented in both pinned converters; no conditional keywords/new dependency. Require Gemini's advertised version to prevent absent version reverting locally to v2. Keep exact stored validation labels, add `planner_` only to binding labels when rendering the repair; never send arbitrary error messages or inputs. Shorten equivalent prompt descriptions after the stronger schema crossed the existing conservative profile byte bound; both profiles now pass without altering budgets.
- **Problems, risks and remaining work:** Phase A top-level editor scopes are touched (table below). They need fresh qualification before route use; no report/profile was overwritten or rebound. Live model ability, effective server grammar, tokenizer framing, latency and semantic quality are not established. A hash-only rejected response cannot identify its exact bad row. No remaining concrete CPU defect was found in the scoped self-review.

### Root cause and pinned-runtime evidence

1. Before this change `planner_wire_schema.py` declared `depends_on` beside all eight kinds. The local `RequirementPlannerPayload.validate_bindings` rejects nonempty bindings from entity/global with `planner_binding_kind`. Gemini's original Pydantic projection was also kind-independent. The tracked sibling table reproduces the mismatch on synthetic payloads; no failed provider binding is repaired in local code.
2. Actual transport: `QwenRequirementPlannerProvider.complete` forwards `prompt.response_schema`; `qwen_client._configured_response_format` sends `{"type":"json_schema","json_schema":{"name":"validated_response","strict":true,"schema":...}}`. Dev selects llama_cpp/json_schema, temperature 0.0 and no seed. V11 and repair are code-owned, not loaded from the guidance Markdown.
3. `_attempt` already classified the Qwen schema failure into evidence (`binding_kind`) but returned empty feedback. Before this change repair got attempt=repair, an extra system instruction and previous reply, **without the specific schema diagnosis**. Effective prompts were not identical: inspected job-a normal/repair evidence reports prompt_tokens 1004/1258, completion_tokens 211/210, same 581 visible bytes, finish_reason stop, thinking false and response SHA `0fd844de116b44d54e20ae1000b47491b68261c39d927e06f9ecec33190a4240`. Deterministic temperature plus unchanged permissive schema and missing diagnosis is consistent with repeating the same invalid output; hashes cannot prove the model's internal causal reason.
4. Read-only planning blobs for jobs a/b independently contain `needs_review`, two schema failures and `binding_kind` with that same hash. Job-a blob SHA `476f33cd4849ac1522a4992d11b5f770545b5c278825e2bee55b06d5974ec46a`; job-b `3dcad44dae75e6ddb292deb8ca58131b7a124e6a2a5a249816df9be962b90289`. Paths and exact attempt fields: `.tmp/pbfix-hash-scopes.json`. Two persisted WP10 jobs were inspected; the brief's third-job history was not reconstructed. No manifest was present under the supplied wp10-final/r2-final-b trees; do not invent one.
5. Selected runtime: **llama.cpp b10883, revision `91f6a6cf361385700bbe15981f0f39909df77498`**, recorded in dev and the pre-existing N025 provenance. Canonical cached Python converter SHA `574c9571b0200718f570a5fc702f08358c23134adaeb1ff7b1c7d214aa01b545`; C++ converter SHA `e2a1bf7024256d5e5f8a306b40512d397e2814d48751d407b994ae108b98d9e9`. Read source offline: Python visit lines 576-594 and C++ lines 922-968 select anyOf/oneOf union before object handling. The inspected constructor uses `prop_order={}, allow_fetch=False, dotall=False, raw_pattern=False`; visit returns a rule name and format_grammar returns GBNF text, with no devices/dtype/model lifecycle. Hash-checked Python conversion was executed; C++ support was inspected, not executed. `.tmp/pbfix-grammar.gbnf` shows `requirements-item ::= requirements-item-0 | requirements-item-1`, entity/global branch without a depends-on rule, and the dependent branch with the optional array. No native server/model/GBNF acceptance checker was launched. Cached-source provenance is reused offline; no upstream fetch was performed.

### Binding sibling sweep (tracked in test_planner_binding_live_fix.py)

| Validator code | Prevented by generated schema? | Precise repair label / retained authority |
|---|---|---|
| planner_binding_version | Yes: explicit v3 identity, also required in Gemini | planner_binding_version; local legacy parsing remains |
| planner_binding_duplicate | No: uniqueness is cross-array logic (no unsupported uniqueItems reliance) | planner_binding_duplicate |
| planner_binding_self | No: requires current array position | planner_binding_self |
| planner_binding_range | Partly: strict integers 0..511 and array bound; actual reply length is dynamic | planner_binding_range |
| planner_binding_cycle | No: cross-item graph; dependent-to-dependent cycles still fit the shape | planner_binding_cycle |
| planner_binding_kind | Yes: disjoint kind branches with closed properties | planner_binding_kind |
| planner_binding_target_kind | No: requires dereferencing another item | planner_binding_target_kind |
| planner_binding_segment | No: requires comparing the target's segment | planner_binding_segment |

`BINDING_SIBLINGS` drives schema-admission/local-refusal tests for both providers and bounded service repair tests for every code. Additional failure tables cover entity/global empty/null/nonempty field presence, negative/512/bool indexes, >512 entries and missing/wrong version. Hypothesis draws both generated item branches, every admitted kind, segments, optional bindings, duplicates and forward/out-of-range graph edges; accepted shapes cannot raise binding_kind or binding_version. A small independent test-only subset evaluator fails on unknown keywords; jsonschema is absent and was not installed. Existing regression validators remain untouched and authoritative for every cross-item check.

### Commands and actual results

All commands execute in this worktree. Common environment (implemented by the task-owned wrapper during this attempt, removed at cleanup):

```powershell
$py = 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$($PWD.Path)\src"
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TMP = "$($PWD.Path)\.tmp\scratch"
$env:TEMP = $env:TMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$env:TMP\hypothesis"
$env:RUFF_CACHE_DIR = "$env:TMP\ruff"
$env:MYPY_CACHE_DIR = "$env:TMP\mypy"
& $py -c "import pathlib,sys,image_correction; assert pathlib.Path(image_correction.__file__).resolve().parent == pathlib.Path.cwd()/'src'/'image_correction'; assert sys.flags.no_user_site and sys.dont_write_bytecode"
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/scratch/pytest-final tests/unit/test_planner_binding_live_fix.py tests/unit/test_planner_binding.py tests/unit/test_requirement_ledger.py tests/unit/test_requirement_planner.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_qwen_client.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py -q
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/scratch/pytest-converter tests/unit/test_planner_wire_schema.py::test_pinned_python_converter_compiles_segment_enum_and_character_class_when_available -q
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/scratch/pytest-v3 tests/unit/test_planner_binding_live_fix.py::test_precise_schema_repair_can_return_a_complete_v3_payload -q
```

The first command passed 517 with one failing **test assertion**, substring `entity` incorrectly matching `identity` in the new converter check. After changing the assertion to an exact quoted grammar token, only that test reran: 1 passed. Then the added v3 success regression: 1 passed. Thus 519 unique delta tests are accounted for, no outstanding failure and no skips; this is **not** a claim of a single 519-pass run. Logs: `.tmp/pbfix-delta-final.txt`, `.tmp/pbfix-converter-final.txt`, `.tmp/pbfix-v3-final.txt`.

Earlier runs: 204 passed / 4 new-fixture failures (a global item was still targeted by another attribute; fixture corrected); 516 passed / 2 conservative byte-budget failures (input 4438 + output 4096 > slot 8192; shortened V11). Focused budget rerun: 2 passed / 59 deselected. These are superseded in `.tmp/pbfix-checks.json`; passing final delta includes both budgets. Earlier strict-test mypy surfaced six pre-existing test annotation/invalid-input issues plus one new list-invariance annotation; all were corrected with type-only annotations/explicit intentional-input ignores. A test-file-only mypy invocation lacked source-module discovery and was superseded by the explicit seven-file run below.

```powershell
$changedPython = @('src/image_correction/planner_wire_schema.py', 'src/image_correction/requirement_planner.py', 'src/image_correction/gemini_flash_lite_planner.py', 'tests/unit/test_planner_binding_live_fix.py', 'tests/unit/test_planner_wire_schema.py', 'tests/unit/test_requirement_planner.py', 'tests/unit/test_gemini_flash_lite_planner.py')
& $py -m ruff check @changedPython
& $py -m ruff format --check @changedPython
& $py -m flake8 @changedPython
& $py -m mypy --platform win32 @changedPython
git diff --check
```

All pass; mypy: `Success: no issues found in 7 source files`. Later converter/new-v3 test edits had their lint/format/flake8 deltas checked and seven-file mypy rerun; unchanged files were not redundantly linted. Reports: `.tmp/pbfix-ruff-final.txt`, `.tmp/pbfix-format-final.txt`, `.tmp/pbfix-flake8-final.txt`, `.tmp/pbfix-mypy-final3.txt`, `.tmp/pbfix-checks.json`. Versions and executable/import origin: `.tmp/pbfix-environment.json` (Python 3.12, pytest 9.1.1, Hypothesis 6.168.3, Pydantic 2.13.5, OpenAI 3.13.0, google-genai 2.23.0).

### Changed-line mutants

The task-owned `.tmp/scratch/mutate.py` copied only this project's source `.py` files into worktree-local scratch, asserted the exact copied `image_correction` origin in each canonical-interpreter child, used `PYTHONPATH=<copy>/src` and pytest `-o pythonpath=<copy>/src`, and ran serial focused selections. No import/collection errors counted as kills. Exact commands/replacements' target modules/selections/failure summaries: `.tmp/pbfix-mutants.json`; summary `.tmp/pbfix-mutants-summary.txt`. Script/copied sources were deleted after use.

| Mutant / changed line | Focused regression | Result |
|---|---|---|
| wrong-kind-branch: invert shared dependent membership | generated schema property + sibling table | killed; 12 failed / 6 passed |
| binding-on-independent: permit binding property in both branches | sibling schema table | killed; 2 failed / 14 passed |
| no-schema-feedback: replace prior evidence codes with empty tuple | eight bounded repair refusals | killed; 8 failed |
| wrong-repair-label: omit planner_ prefix | eight bounded repair refusals | killed; 8 failed |
| gemini-version-optional: require only requirements | advertised identity regression | killed; 1 failed / 1 passed |
| gemini-unconstrained-items: omit shared projection | sibling schema table | killed; 1 failed / 15 passed |

Six killed / zero survived / zero invalid, one worker. Targets did not change after these results; old binding mutants not rerun (not_run, no target change).

### Hash-scope impact

Let P = the three runtime modules changed here. The current source closures already contain all three; the new shared-helper import does not add a module to any of these scopes. Exact configured fields, report hashes, capability-to-report links and inspected manifest keys are in `.tmp/pbfix-hash-scopes.json`.

| Bound scope | Intersection and consequence |
|---|---|
| dev `editor.openai_images_routes.{sdxl-images-edit,flux2-klein-images-edit,qwen-image-images-edit,qwen-image-2048-images-edit}.capability_evidence_path` | All P in linked `implementation_files` maps. Four wrappers' SHA-bound qualification reports under `runs/r2-final/20261003-191432/{sdxl-images-edit,flux-images-edit,qwen-images-edit,qwen-2048-images-edit}/images-edit-qualification.json` become stale. **Phase A editor scopes touched.** |
| dev `editor.services.flux2-klein.http_evidence_path` and `editor.services.qwen-image.http_evidence_path` | All P in FLUX/Qwen HTTP implementation closure; two Phase A HTTP reports become stale. |
| served/microbatch, capacity-one and Gemini-reference top scopes | All P; any existing report for these scopes is stale on integration. Gemini-reference has no active dev binding. |
| dev SDXL, FLUX and Qwen base/service-concurrency report scopes | No P in the specific base/service hash functions/lists; these component reports are not staled by this delta. This does not qualify the broader route. |
| supplied wp10-final/r2-final-b evidence | No evidence/run manifest found there. Preserve planning/hash evidence; it proves the old failure, never the new planner. Fresh job and source/prompt/schema evidence required. |
| historical WP10 `runs/wp13-vlm-requalification/evidence-manifest.json` | Manifest SHA `3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56` binds requirement_planner.py; its planner source binding is stale. No invented claim that it individually hashes the other two files. |
| WP13 producer `run-manifest.json` contract | `planner_source_sha256` binds requirement_planner.py, and rendered prompt/schema hashes change. Existing V11 evidence is historical; measure this candidate separately with exact identities. Producer/scorer sources unchanged. |
| frozen WP13 gold | Tuning `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea`; held-out `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`. Worktree/canonical bytes match; no fixture changes. |

Narrowing out of these scopes would require import/architecture refactoring beyond this brief, so the conservative choice is to disclose requalification instead of editing evidence scopes. All existing manifests, registries, profiles and immutable evidence remain untouched.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Shared kind discrimination; two boolean branches, enum/property/anyOf/type/required/additionalProperties keys | None; planner item schema and existing ledger dependent-kind allowlist | Disjoint enums; closed object branch; no entity/global field | REQUIREMENT_PLANNER.md and requirement-planner.md | test_binding_sibling_schema_and_validator_table; generated-schema Hypothesis property; pinned converter | protocol-bound |
| Reply-local optional array, zero-based strict integer index, 0..511, 512-entry maximum | None; MAX_LEDGER_REQUIREMENTS and existing payload validator | Exact integer/array bounds; no cross-item relaxation | Contract JSON example; both provider projections | test_binding_index_schema_bounds_remain_strict; binding/ledger suites | protocol-bound |
| Gemini v3 identity and four required root fields, maximum keyword | None; shared contract/provider subset projection | constant-to-enum conversion, required version, documented subset and real SDK mock serialization | Existing Gemini mode profiles unchanged | test_advertised_version_is_required_for_binding_payloads; test_real_sdk_sends_audited_json_schema_before_transport | protocol-bound |
| V11 wording/kind definitions/English-Chinese neutral examples, omission/unique/existing/cycle rules; revision labels retained | None; code-owned prompt and byte hashes | Exact source grounding/ledger validator unchanged; schemas agree with dependent rule | Prompt guidance and contract | test_schema_feedback_is_only_admissible_on_repair_and_prompt_states_omission_rule; prompt/ledger suites | protocol-bound |
| Repair schema_validation_codes key, planner_ prefix, binding_ prefix and fixed refusal/error messages | None; PlannerSchemaCode Literal and prior attempt evidence | get_args allowlist; repair-only; no arbitrary validation text | Eight-row refusal table and contract guidance | test_each_binding_failure_reaches_bounded_repair_without_rewriting; invalid-label/normal-attempt refusal tests | protocol-bound |
| Eight-code feedback bound; empty tuple means no schema labels; last attempt index -1 | None; same 8-label bound as existing attempt evidence/classifier | >8 rejected; prior attempt exists and attempt=repair | Existing bounded one-repair sequence | test_repair_schema_feedback_rejects_arbitrary_or_unbounded_labels; eight repair cases | protocol-bound |
| Existing atomic-unit/context/output/image-budget controls (no value/default changed) | RequirementPlannerSettings.max_atomic_excerpt_units; VisionSettings.context_size/max_output_tokens/server_parallel_slots/image_max_tokens | Existing validated settings still render/enforce; conservative profile byte bound remains green | dev.yaml and linux-h200.yaml unchanged | test_non_default_atomic_unit_limit_changes_the_blocking_decision; test_configured_planner_token_budget_upper_bound | configurable |
| Invalid bindings never dropped/rewritten/reinterpreted | None; unchanged local graph validator | Refused whole payload; repeated refusal yields empty non-executable needs_review ledger | Binding contract refusal table | eight bounded repair cases; legacy/v3 corrected-reply success tests | safety-bound |
| Fixture values, evaluator keywords, property sizes, synthetic provider/model/prompt strings and intentional-invalid-input type ignores | None; labelled tests only | CPU/doubles; no real credential or provider | New tracked test module and updated test files | all scoped delta tests; six mutants | test-only |

All retained runtime literals in the changed schema/helper/repair/prompt paths are covered above, including unchanged wire field keys/version strings and neutral illustrative indexes. No artifact identity is changed, no hidden platform/deployment/default literal is introduced and no retained literal is classified defect. Hash-pinned converter identities are artifact-bound **verification data**, not deployment choices. No operational settings are added or ignored.

### Self-review and not_run

Checked every acceptance criterion and the full diff: kind/source/graph invariants, backward parsing, Gemini serialization, bounded repair/fallback/resource controls, fixed-label redaction, configuration/retained literals, Windows-neutral source, failing/success paths, tests/property oracle, stale evidence and guidance. No validator edit, provider call or lifecycle expansion. Full suite, native C++ conversion/effective server grammar, tokenizer framing, GPU/model/live/cloud inference, Linux execution, quality/performance, independent Gemini review, commit and push are not_run by scope. No test-derived semantic or visual quality claim. Required fresh review belongs to the PM, not this implementer.

Cleanup: removed owned scratch/test/mutant/cache/converter-copy trees and runner; reclaimed 95,145,051 bytes (90.74 MiB); only cited small reports/grammar/handoff remain. No server was started; canonical-interpreter pytest/mutant subprocesses completed. Only cited small reports/GBNF/final handoff remain in .tmp.

Lessons for PM acceptance: schema alignment must be checked before another live retry; use exact grammar tokens (`entity` is a substring of `identity`); preserve unrelated binding targets when testing entity/global legacy-empty compatibility. These were test-authoring mistakes resolved in this attempt, not remaining runtime findings.

## Handoff

- **Current status:** REVIEWING. Scoped CPU/source fix is ready for independent review; live release acceptance is not_run. Branch pbfix-20261004, base 2de1c559b8b9eea4968239cb82a00cb02ca839b9; uncommitted, no push.
- **What was already done:** shared discriminated schemas, explicit V11 rule, precise bounded repair labels; all eight sibling classes, generated properties, v2/v3/WP13 compatibility; 519 passing unique delta cases and six killed mutants; static checks; exact hash-scope inventory, frozen gold verification and candidate reports; cleanup above.
- **What the next agent must do:** PM verifies candidate hashes and obtains fresh Gemini single-pass review, integrates within authorized scope, updates accepted research/index/decision notes once, requalifies affected Phase A top scopes and then runs the authorized fresh WP10/Phase B planner check. Bind new source/schema/prompt identities; inspect effective native grammar and tokenizer framing, then measure semantic coverage separately.
- **What must not be repeated:** no weakening or model-output surgery, no hash rebinding/overwriting prior evidence, no unchanged mutant/full-suite replay in this worktree, no secret inspection, no provider/GPU calls or commit/push under this assignment. Do not treat CPU doubles/grammar compilation as live acceptance.
