> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 planner binding contract extension (N044, decision 106.3)

## Task brief

- **Task name:** R2 planner binding contract extension.
- **Responsible role:** AI Engineer / Developer.
- **Task difficulty and assigned model:** Moderately hard and high risk, because it breaks a wire contract and changes evidence-hashed planner sources.
  - **Implementer:** Codex GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1, launched through the Codex CLI 0.159.3.
  - **Second tier-2 model:** Claude Sonnet 5.5 (`sonnet-implementer-high`), if Sol uses its two attempts.
  - **Review:** a fresh Sol 6.1 plus Opus 5.5 (`opus-qa-high`).
- **Reasoning effort and reason:** high. A wrong binding silently changes which edits are planned and permitted, and the planner output feeds edit permissions.
- **Preloaded skills:** `config-audit` and `handoff-report`. Read `.claude/skills/*/SKILL.md` yourself.
- **Objective:** let the first planner (Qwen3.5-2B) express explicit attribute/count/relation-to-entity bindings on the planner wire, and carry them through the requirement ledger. A standalone exact-span attribute must then be able to carry a verified entity binding.
  - Span-containment inference stays as a cross-check, not the only source of binding.
  - Qwen3.5-2B stays the first planner. No planner-quality or score gain is promised or claimed.
- **Current status:** PLANNING. User decision 106.3 approved the contract extension. N044 records the limitation:
  - the planner wire accepts only `segment`, `kind` and `excerpt`, with no `depends_on`;
  - `requirement_ledger._ledger` infers a dependency only when the dependent item contains the entity's span in the same segment;
  - the WP13 scorer therefore labels a standalone attribute's binding `unscorable`, which is correct under decision 86.
- **What was already done:**
  - WP13 phases A-C: the planner candidates V09/C/X/D, scorer and fixtures in `scripts/wp13_planner_score.py`, `tests/fixtures/planner_*_wp13.json` and `tasks/R2_WP13_PLANNER_TASK.md`.
  - The N044 diagnosis.
  - V09 remains the active planner.
- **Scope and affected files.** Inspect first and report the actual set:
  - `src/image_correction/requirement_planner.py`, `requirement_ledger.py`, `qwen_client.py` (planner wire and schema), `planner_schema_diagnostics.py`, `requirement_reconciliation.py`, `audit_plan.py`, `correction_gate.py`, `observation_audit.py`, `vlm_diagnostic.py`, `sprint4_evaluation.py`, `gemini_flash_lite_planner.py`, and every other `depends_on` consumer;
  - the planner prompt under `prompts/` and the wire contract under `contracts/`;
  - `scripts/wp13_planner_score.py` and its tests;
  - `docs/` and `docs/note/`.
- **Expected output:**
  1. A versioned planner wire extension. An item may name the entity item it binds to, by a stable item reference within the same reply.
     - The ledger validates each binding: the target exists, the target kind is an entity, there are no cycles and no self-reference, the binding is in the same segment or has an explicit cross-segment rule, and the dependent kind is compatible.
     - An invalid binding is a precise schema/ledger refusal, never silently dropped or reattached.
  2. Span inference runs as a cross-check:
     - agreement is recorded;
     - a conflict between an explicit binding and span containment is surfaced with a precise reason, using conservative fail-closed handling;
     - an item with no explicit binding keeps today's inference.
  3. The prompt asks for the binding field, with neutral multilingual examples. Exact excerpts and multilingual copying are preserved.
  4. The WP13 scorer can score an explicit binding against gold. A binding the wire still cannot express stays `unscorable`, never counted as missing (decision 86).
  5. Backward compatibility:
     - Older recorded replies and fixtures without the field still parse with today's semantics.
     - New replies are labelled with the new wire version.
     - Historical evidence is not rebound.
  6. Tests:
     - schema and ledger unit tests for every validation rule;
     - an oracle test showing that a standalone attribute with an explicit binding becomes bound and scorable;
     - a cross-check conflict test;
     - backward-compatibility tests on existing fixtures;
     - mutation tests on each new guard.
  7. A stale-evidence inventory: which evidence hash scopes, for example WP10 VLM requalification and the Sprint 4 evaluation, include the changed files. That evidence becomes stale and is requalified in P5; it is not rebound now.
- **Acceptance criteria:**
  - every expected output above is present, with tracked tests;
  - the focused suites, ruff check and format, and `mypy --platform win32` on `src` pass;
  - mutants against the new guards are killed;
  - the Configuration audit is complete;
  - fresh reviews return READY.

  No GPU or live Qwen run is part of this task. Live planner behaviour is measured later, in P5 (WP10).
- **Constraints and security cautions:**
  - English repository content.
  - Do not change the planner model, provider, endpoint or any profile default except a new explicit, validated wire-version setting, if one is genuinely needed.
  - Do not weaken exact-span, multilingual or segment-atomicity checks.
  - Do not expand edit permissions.
  - No downloads, installs, GPU, provider or network calls.
  - Never open or list `.secrets`; never run a broad `git status`.
  - No commit, push, stash or merge.
- **What must not be repeated:**
  - prompt-only fixes (N044 shows a prompt cannot carry a binding through the current wire);
  - claiming a score gain;
  - rebinding historical evidence;
  - running the full suite in the worktree (the canonical PM run is the acceptance gate after integration).

### Configuration impact

- **Planner model, provider, endpoint, timeouts, token limits, sampling and GPU/resource settings:** none change. The binding field is a wire/schema change (protocol-bound), not an operator setting.
- **Planner wire version:**
  - If a configurable selection between the old and new wire versions is genuinely needed, for example for replay of recorded evidence, it must be an explicit validated field.
  - It must appear in every planner profile and example under `configs/`.
  - It needs a non-default override test.
  - Otherwise, write `None`, give the concrete reason, and classify the version marker as protocol-bound.
- **Token-budget impact:** the prompt and the reply grow. Check the configured planner token limits (`configs/*.yaml` planner sections and their schema in `config.py`) against the new prompt, using the existing prompt-length preflight tests. Report the numbers. Change no limit silently.

### Plan (Attempt 1)

1. Add payload v3 / wire v4 with optional `depends_on`: strict zero-based indexes into the immutable requirements array in this reply. V2 (including omitted version) retains inference and refuses new fields. Require unique indexes, range, no self-reference/cycles, entity targets, same segment and a compatible dependent kind. Cross-segment bindings remain unsupported.
2. Bind referenced items to exact source spans before minting application IDs. Refuse ungrounded references, contradictory duplicate obligations and span-inference conflicts. Record agreement or absence of inference in optional ledger evidence, omitted from legacy dumps to preserve historical ledger hashes. Binding failures block the ledger and yield no executable requirements.
3. Update prompt V11 with neutral multilingual standalone examples and both Qwen grammar and Gemini projected schemas. Gemini supports v3 through the shared validator; audit/reconciliation/observation consumers retain application-owned dependency IDs and edit-permission gates.
4. Carry evidence through the WP13 normalized producer/scorer. V3 same-segment entity targets are scorable; historical structural scoring and non-entity/cross-segment unscorable outcomes remain. Never modify frozen gold or rebind evidence.
5. Add tracked schema/ledger/oracle/conflict/duplicate/legacy-fixture/scorer/producer/budget tests, plus copied-source mutations with child import-origin assertions. Run focused suites, hash scopes, Ruff and win32 mypy. Update the audit, documentation, stale inventory and handoff; freeze candidate SHA-256 values. PM owns fresh review and integration.

### Configuration impact (inspection findings)

- New operator settings: None. Reply version selects validation; new requests advertise v3. Version markers, index rules, same-segment policy and refusal codes are protocol-bound, with no deployment/replay switch.
- `RequirementPlannerSettings` and `VisionSettings` in `src/image_correction/config.py` are unchanged, as are their profiles. No model family/variant/task/format, provider/endpoint/path, device/topology/dtype, RAM/VRAM, concurrency/queue/batch, geometry/inference/sampling, retries/deadlines, cache/temp/output or lifecycle changes.
- Existing budget paths: `vision.max_output_tokens/context_size/server_parallel_slots/image_max_tokens/stage_overrides.planner` and `requirement_planner.max_atomic_excerpt_units/include_source_image/max_response_bytes`. Dev/linux-h200: output 4096, context 16384, 2 slots, image max 1024, excerpt units 4, planner image disabled. Add an offline UTF-8 byte upper-bound preflight for compact multilingual requests/replies against configured limits; report numbers. No existing planner token-count preflight was found (editor preflights use different models). Actual tokenizer/template and live repair capacity remain not_run; no ceiling is changed.
- Installed Pydantic 2.13.5 `Field` signature includes `exclude_if`; use it to omit absent binding evidence from historical ledger serialization. No dependency changes.

## Completion report

**Current status:** REVIEWING. Attempt 1 is implemented and CPU-validated on `codex/planner-binding-20261001`, base `dd75b068b842e9c968c81147bf9803b24c340367`. Fresh independent reviews and integration remain PM gates. No commit, push, stash or merge was performed.

**Changes made:** payload v3 / wire v4 accepts optional strict zero-based reply-local entity references. The ledger validates version, bounds, uniqueness, cycles, self-reference, compatible kinds and same-segment targets; checks exact grounding, conflicting duplicates and span inference; and refuses the whole graph on binding conflicts. It records v3 and explicit agreement/no-inference evidence, revalidates durable metadata, and preserves absent-field v2 serialization. Prompt V11 contains neutral English/Chinese binding examples. Gemini supports the field through its projected schema and shared validator. WP13 normalization/scoring distinguishes explicit and omitted v3 bindings from historical structural scoring; unsupported scopes stay unscorable. The standalone oracle is bound and scorable. No quality gain is claimed.

Runtime files: `requirement_ledger.py`, `requirement_planner.py`, `planner_wire_schema.py`, `planner_schema_diagnostics.py`, `gemini_flash_lite_planner.py`, `scripts/wp13_planner_score.py`, `scripts/wp13_qwen_live.py`. Tracked tests add `test_planner_binding.py` and update planner/wire/provider/Gemini/scorer/producer/diagnostic-driver tests. Documentation adds `contracts/REQUIREMENT_PLANNER.md` and `prompts/vlm/requirement-planner.md`, updates N044 and its index, README/indexes, planning/status/context, implementation notes and lessons. `audit_plan`, reconciliation, correction gate, observation audit, Qwen client, diagnostic and Sprint 4 consumers were inspected; their dependency-ID authority contracts required no runtime changes.

**Commands and results:** every Python command used the canonical project `.venv\Scripts\python.exe`, explicit worktree `PYTHONPATH`, disabled user site/bytecode, offline flags and worktree-local temp/cache directories. The initial import-origin assertion passed. These are unit/mock-contract/synthetic replay checks, not live model evidence.

```powershell
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/pb-a1/pytest-acceptance tests/unit/test_planner_binding.py tests/unit/test_requirement_ledger.py tests/unit/test_requirement_planner.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_requirement_reconciliation.py tests/unit/test_observation_audit.py tests/unit/test_correction_gate.py tests/unit/test_audit_plan.py tests/unit/test_vlm_diagnostic.py tests/unit/test_sprint4_evaluation.py tests/unit/test_wp10_requalification_script.py tests/unit/test_wp9_diagnostic_script.py -q
```

Final result: **662 passed, 1 skipped**, 118.49 s; `.tmp/pb-a1/focused-final.txt`. The skip is the specifically unavailable ignored pinned llama.cpp grammar converter. Earlier diagnostic test doubles returning v2 to advertised v3 schemas were corrected; legacy parse tests remain. Current frozen fixture hashes are tuning `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea` and held-out `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`; scoped Git comparison confirms neither changed from base.

```powershell
& $py -m ruff check src tests
& $py -m ruff format --check src tests
& $py -m ruff check scripts/wp13_planner_score.py scripts/wp13_qwen_live.py
& $py -m ruff format --check scripts/wp13_planner_score.py scripts/wp13_qwen_live.py
& $py -m mypy --platform win32 src
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/pb-a1/pytest-budget-final tests/unit/test_planner_binding.py::test_configured_planner_token_budget_upper_bound -q -s
& $py .tmp/pb-a1/mutants.py
```

Ruff check/format passed (366 src/test files and both scripts); win32 mypy passed (152 source files). Budget tests: 2 passed. Mutation harness: passing copied-source baseline, **41 killed, 0 survivors**; final results in `.tmp/pb-a1/mutation-run-complete/results.json`, with individual logs and asserted child application/script import origins. Seven final runtime/script byte hashes match that baseline. Scoped `git diff --check` passed; config, frozen fixtures, runs and AGENTS/CLAUDE diffs against base are empty. AGENTS/CLAUDE hashes match; neither needed rule changes.

**Budget numbers:** both dev/linux-h200 profiles retain validated planner output 4096, total context 16384, two slots (8192 each), no planner image and atomic limit 4. UTF-8 text byte upper bounds for `red cup plate`, `蓝色杯子`, `cốc xanh` are 3980, 3967, 3973, versus base V09 3304, 3291, 3297: growth 676 bytes each. Full bounded v3 reply sample, including stage/non_visual, is 248 bytes. Text-bound headroom after reserving output is 116, 129, 123. These checks exclude chat-template framing, repair history and image payload; they do not guarantee capacity for every prompt or measure exact tokenizer tokens. Actual tokenizer/grammar and live capacity are not_run. No limit was changed.

**Mutant table:** every named mutant below was killed in the final run; individual selectors/results are preserved in JSON.

| Mutants | Killed | Survivors |
|---|---:|---:|
| `schema-version`, `schema-duplicate`, `schema-self`, `schema-range`, `schema-kind`, `schema-target_kind`, `schema-segment`, `schema-cycle`, `strict-index` | 9 | 0 |
| `source-endpoints`, `duplicate-obligation`, `inference-conflict`, `refuse-requirements`, `agreement-marker`, `explicit-minting`, `version-propagation` | 7 | 0 |
| `legacy-serialization`, `legacy-version-field`, `legacy-item-field` | 3 | 0 |
| `durable-version`, `durable-kind`, `durable-targets`, `durable-offsets`, `durable-cross-check` | 5 | 0 |
| `blocking-binding_unbound`, `blocking-binding_duplicate_conflict`, `blocking-binding_inference_conflict` | 3 | 0 |
| `scorer-version`, `scorer-evidence`, `scorer-kind`, `scorer-unique-self`, `scorer-targets`, `scorer-cross-check`, `scorer-wire`, `scorer-span` | 8 | 0 |
| `runner-evidence`, `runner-version` | 2 | 0 |
| `binding-array-bound`, `grammar-binding-field`, `grammar-version`, `diagnostic-fixed-code` | 4 | 0 |
| **Total** | **41** | **0** |

Preliminary artifacts are preserved: the first run had 23 kills/1 survivor before an ambiguous anchor stopped the remaining 13; the next had 35 kills/2 survivors. Standalone negative controls fixed tests masked by later inference checks, and the anchor became exact. These runs are superseded, not hidden. The lesson is recorded in `LESSONS_LEARNED.md`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Payload 3 / wire v4 / prompt V11; omitted reply version means legacy 2 | Code-owned constants and `RequirementPlannerPayload.contract_version` | Only 2/3 accepted; bindings forbidden in 2 | `contracts/REQUIREMENT_PLANNER.md`; prompt guidance; no operator switch | `test_schema_binding_refusals_have_precise_redacted_codes`; `test_new_grammar_shaped_reply_has_versioned_explicit_binding`; existing prompt assertion | protocol-bound |
| Zero-based references, strict integer type, range and 512-item bound | `PlannerRequirementItem.depends_on`; reply graph validator; wire schema | Strict type, bounded tuple, actual reply range | Contract JSON example | `test_binding_indices_are_strict_integers`, `test_binding_array_protocol_bound`, range refusal tests and schema test | protocol-bound |
| Unique targets, no self-reference/cycles | Reply validator and existing durable graph validator | Duplicate, self and cycle refusals before minting | Contract refusal table | Parameterized schema refusal tests; schema/durable mutants | safety-bound |
| Compatible dependent kinds and entity targets | Existing `_DEPENDENT_KINDS`; explicit graph validation | Only supported dependent kinds may have nonempty bindings | Contract/guidance | `test_all_compatible_kinds_can_bind_standalone_spans`; kind/target-kind refusal tests | protocol-bound |
| Same-segment policy; no cross-segment binding | Reply segment indexes; durable segment-locator parser | Same segment required; locator `[` delimiter remains protocol syntax | Contract/guidance | Segment schema refusal; durable/scorer segment tests; unsupported gold remains unscorable | protocol-bound |
| Exact source grounding and duplicate-declaration checks | `resolve_planner_payload` | Both endpoints source-bound; canonical duplicate declarations agree | Contract refusal table | Unbound endpoint and conflicting duplicate tests; forward/identical duplicate positive controls | safety-bound |
| Conservative inference conflict refusal; empty executable graph | Resolver, blocking issue set, ledger constructor | Any nonempty inference must exactly agree; conflict requires review | Contract refusal table | `test_inference_conflict_refuses_entire_ledger`; refusal/blocking mutants | safety-bound |
| V3 marker, agreement/no-inference labels and omission defaults | Optional `planner_payload_version` and `binding_evidence`; Pydantic `exclude_if` | Literal labels, durable revalidation, v1 field refusal; absent metadata omitted | New contract example; old fixtures remain unchanged | Durable metadata tests, v1 refusal tests, v2 dump/hash-shape and frozen-fixture tests | protocol-bound |
| Redacted schema/domain refusal labels and repair feedback | `PlannerSchemaCode`, `_ROOT_CODES`, planner issue codes | Fixed labels and safe locations; no arbitrary provider text | Contract refusal table | Parameterized exact code assertions; `diagnostic-fixed-code` mutant; planner suites | protocol-bound |
| Gemini schema advertisement and safe `depends_on` field path | `_provider_response_json_schema`; sanitization allowlist | Advertise 3; shared local validation retains legacy parsing | Existing Gemini modes/profiles unchanged | `test_provider_projection_keeps_strict_objects_and_required_identity`; transport/projection suites | protocol-bound |
| WP13 v3 capability marker and binding score behavior | Normalized optional fields; existing run schema v1/gold schema v2 | Wrong/missing expressible binding fails; unsupported scope unscorable | Oracle and unchanged gold fixtures | Standalone oracle; v3 omitted binding, scorer evidence, unsupported scope and producer tests | protocol-bound |
| Atomic/source-image/response limits (unchanged) | `RequirementPlannerSettings.max_atomic_excerpt_units/include_source_image/max_response_bytes` in `config.py` | Existing validated ranges and invocation behavior retained | Dev/linux-h200 and existing examples unchanged | `test_non_default_atomic_unit_limit_changes_the_blocking_decision`, `test_source_image_is_described_only_when_the_profile_includes_it`, `test_non_default_response_limit_rejects_oversized_qwen_content` | configurable |
| Output/context/slot/image token budgets (unchanged) | `VisionSettings.max_output_tokens/context_size/server_parallel_slots/image_max_tokens/stage_overrides.planner` | Existing schema and `request_parameters("planner")` used by byte-bound test | Dev/linux-h200 unchanged | `test_configured_planner_token_budget_upper_bound`; exact/live framing not_run as disclosed | configurable |
| Synthetic prompts, oracle values and mutation work directories | Test/harness only | No provider/runtime model calls; create-only copies and bounded owned children | `.tmp/pb-a1/`; tracked unit fixtures | 662 focused passes and passing mutation baseline; import-origin assertions | test-only |

All changed runtime literals are represented above: version/kind/field/label strings, array/index limits, defaults `None`/empty values and locator delimiters are protocol syntax; graph/source/conflict refusals are safety invariants. Existing operator resource/provider/model/path/lifecycle values are unchanged; no new material default, ignored setting, unclassified literal or configuration defect remains in this candidate. No dependency manifest changed; installed Pydantic 2.13.5 `Field(exclude_if)` was inspected and exercised.

### Stale-evidence inventory

Let **P** be the five changed source files: `requirement_ledger.py`, `requirement_planner.py`, `planner_wire_schema.py`, `planner_schema_diagnostics.py`, `gemini_flash_lite_planner.py`.

| Evidence scope / owner | Changed bytes in the hash scope | Consequence |
|---|---|---|
| WP10 `scripts/wp10_vlm_live_requalification.py:IMPLEMENTATION_SOURCES` | Ledger and planner | Previous WP10 manifests, including WP13 VLM requalification, are stale; P5 must produce new evidence. |
| WP9 `scripts/wp9_gemini_diagnostic.py:IMPLEMENTATION_SOURCES` | Ledger, planner, Gemini planner | Historical diagnostic manifests are stale for the new implementation. No new paid call is authorized here. |
| WP13 `scripts/wp13_qwen_live.py` planner source digest and rendered prompt identity | Planner V11 and new output-schema identity; producer/scorer semantics also changed | Preserve V09/C/X/D records and old scores as historical; measure V11 separately in P5. Frozen gold stays fixed. |
| FLUX HTTP `flux2_private_http.IMPLEMENTATION_FILES` | All P | Old HTTP qualification and dependent served reports/authorizations cannot qualify current source. |
| Qwen HTTP `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | All P | Same stale-source consequence. |
| Served micro-batch `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` | All P | Existing served micro-batch evidence requires P5 requalification. |
| Capacity-one `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` | All P | Existing capacity-one evidence requires P5 requalification. |
| Direct Qwen/FLUX/SDXL base and service-only scopes in `test_evidence_hash_scopes.py:BOUND_SCOPES` | None of P | Not newly invalidated by this task's bytes alone; dependent HTTP/served scopes above are stale. Do not infer overall readiness. |
| Standalone Sprint 4 `_prompt_template_hashes` | Hashes only `prompts/vlm/base.md`, `audit-plan.md`, `schema-repair.md`; none changed | It has no planner-source hash binding, so no automatic hash invalidation is asserted. Those results do not validate v3. Sprint 4/correction evidence embedded in the HTTP/served closure is stale. |

Membership was inspected from actual scope constants and verified by `test_evidence_hash_scopes.py`; scope definitions themselves required no edits. Dev's FLUX/Qwen HTTP bindings at `runs/r2-d76-g1/20260928-093818/{flux-http-dev,qwen-http-dev}/` and served/capacity-one bindings are affected through these owners. Ignored historical reports were not opened, modified or rebound. No profile/report digest or reviewed authorization was edited.

**not_run:** full/canonical suite; Linux execution; real pinned grammar converter (artifact absent); actual Qwen tokenizer/chat-template/repair-budget measurement; CPU/GPU/cloud live inference or provider calls; performance/visual quality; independent Sol/Opus reviews; P5 requalification; Git delivery. No installs, downloads, network or GPU use occurred. All started test/mutation child processes completed; no server or model worker was started.

**What was already done:** all implementation, tracked oracle/failure/backward-compatibility tests, focused/static checks, guard mutations, configuration audit and stale inventory are complete. The review freeze is `.tmp/review/candidate-manifest.json`; it contains SHA-256 values for every changed/added candidate file plus the requested harness, final mutation results and focused log. Generated copies/caches and the manifest's own recursive hash are excluded.

**What the next agent must do:** the Claude PM obtains fresh same-family Sol and cross-family Opus reviews, verifies the frozen candidate, integrates and runs the canonical suite. Recheck the pinned converter/tokenizer framing and run separately authorized P5 live qualification for affected scopes before release. Any source revision requires new candidate hashes and relevant validation.

**What must not be repeated:** do not rebind historical evidence, modify frozen gold, claim a score gain or live success from CPU oracles, run the full suite in this worktree, inspect secrets, spend provider/GPU calls or perform Git delivery under this assignment. Preserve failed mutation artifacts; do not reuse their create-only output directories.

### Final message

Implemented payload v3 / wire v4 and prompt V11, with validated entity bindings, conservative conflict refusals, legacy compatibility, Gemini support and WP13 scoring.

**Commands and results**

- Focused pytest selection: **662 passed, 1 skipped**. The ignored pinned grammar converter was unavailable.
- `ruff check src tests`, `ruff format --check src tests`: passed; both changed scripts also passed.
- `mypy --platform win32 src`: passed, 152 source files.
- `.tmp/pb-a1/mutants.py`: passing baseline; **41 killed, 0 survivors**, with child import origins verified.
- Scoped Git checks passed; configurations, frozen gold and historical evidence remain unchanged.

Exact commands, changed files, individual mutant names and the full configuration audit are in the [completion report](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/planner-binding-20261001/tasks/R2_PLANNER_BINDING_TASK.md).

| Mutant group | Killed | Survivors |
|---|---:|---:|
| Schema/index rules | 9 | 0 |
| Grounding, conflict and minting | 7 | 0 |
| Legacy serialization/upgrades | 3 | 0 |
| Durable evidence | 5 | 0 |
| Blocking refusals | 3 | 0 |
| Scorer guards | 8 | 0 |
| Producer propagation | 2 | 0 |
| Bounds, grammar and diagnostic labels | 4 | 0 |
| **Total** | **41** | **0** |

**Configuration audit:** no operator settings or limits changed. Versions, references and evidence labels are protocol-bound; grounding/conflict refusals are safety-bound. Existing configurable limits retain override tests. Both dev/H200 profiles retain 4096 output tokens and 8192 context tokens per slot. Compact request text bounds are 3967–3980 bytes, up 676 bytes; the complete reply sample is 248 bytes. Exact tokenizer/chat framing and repair capacity remain unmeasured.

**Stale-evidence inventory:** WP9 binds changed ledger/planner/Gemini sources; WP10 binds changed ledger/planner sources. FLUX HTTP, Qwen HTTP, served and capacity-one scopes each bind all five changed planner modules. WP13’s planner/prompt identity changed. Direct base/service-only scopes contain none of these files; standalone Sprint 4 template hashes are unchanged and do not validate v3. No evidence was rebound.

**not_run:** full/canonical suite, Linux, real tokenizer/grammar qualification, GPU/provider inference, quality/performance, independent reviews, P5 requalification and Git delivery.

**Current status:** REVIEWING on `codex/planner-binding-20261001`, base `dd75b06`; no commit or push.

**What was already done:** implementation, tracked tests, mutations, documentation, configuration audit and stale inventory. SHA-256 values are frozen in [candidate-manifest.json](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/planner-binding-20261001/.tmp/review/candidate-manifest.json).

**What the next agent must do:** PM verifies the freeze, obtains fresh Sol/Opus reviews, integrates, runs canonical checks and performs authorized P5 requalification.

**What must not be repeated:** evidence rebinding, frozen-gold edits, score-gain claims from CPU oracles, full worktree testing, secrets inspection, provider/GPU calls or Git mutation.

## Handoff

- **Current status:** REVIEWING; CPU/source candidate only, fresh independent reviews pending. Branch `codex/planner-binding-20261001`, base `dd75b06`; no Git delivery.
- **What was already done:** payload v3/wire v4 and prompt V11, validated explicit bindings and conservative refusals, legacy parsing/serialization, Gemini projection, WP13 scoring, documentation/audit/stale inventory; 662 focused passes/1 artifact skip, Ruff/mypy passes, 41/41 mutants killed (that result artifact was later lost; superseded by the Attempt 2 and 3 mutant sets). Candidate freeze is `.tmp/review/candidate-manifest.json`.
- **What the next agent must do:** PM verifies the freeze, obtains fresh Sol/Opus reviews, integrates, runs canonical checks and requalifies affected scopes in P5; confirm real tokenizer/chat framing and pinned grammar support before live use.
- **What must not be repeated:** no historical evidence rebinding, gold changes, prompt-only workaround, quality claim, full worktree suite, secrets inspection, provider/GPU use or Git mutation. Preserve the two superseded mutation runs.
