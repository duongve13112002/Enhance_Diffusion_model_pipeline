> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VLM-SELECT a1

## Task brief

- **Responsible role / assignment:** implementer; Codex Sol, high effort (brief assignment); architecture and evidence identity are high risk. No delegated agents or extra skills.
- **Objective:** explicit planner/verifier/prompt_enhancer selection; optional Images Generations enhancement; preserve decisions 185/186/196/202c/204 and PM corrections.
- **Base:** ca68ebdfbfa2e059171fbf7eeae6334f4e67ac7a; branch r3-vlm-select-20261009.
- **Scope:** configuration/profile migration, selected Qwen clients, role evidence, generation enhancement, resource refusal, affected contract tests. Haiku evaluation, draft_rater, verifier independence logic and H200 qualification values remain outside this assignment.
- **Constraints:** canonical read-only .venv; CPU labelled doubles; no installations, network/provider/GPU/model calls or Git writes. Only this task document is edited. PM-owned files and historical evidence are preserved.
- **Acceptance:** explicit/refused configuration; ATK-01..22 tracked tests; Hypothesis; 3–10 copied-source mutants; affected tests, Ruff and mypy; unchanged gate BASE digests; cleanup. Full suite prohibited.

### Research required before code

Locate actual planner/verifier wiring and the spec's literals; generation prompt/tokenizer authority; role-call lineage; installed OpenAI SDK fields and pinned llama.cpp multimodal protocol. Answers were recorded before runtime edits in this file.

### Configuration impact

- New `vlm.providers.<id>` descriptors explicitly declare provider_id, family, variant, task, format, quantization, model_id, artifact_repository, artifact_revision, artifact_hashes, runtime, runtime_revision, endpoint_mode and connection.
- New `vlm.roles`: planner, verifier, prompt_enhancer. Named `vlm.connections` use complete existing VisionSettings; `vision` is an explicit primary connection.
- New `vlm.enhancement`: enabled, calls_per_request, timeout_seconds, max_output_tokens. Every committed profile sets false / 1 / 30.0 / 512. This budget is separate from correction extra calls; no repair.
- `requirement_planner.qwen_provider` becomes `provider`; `vlm_diagnostic.stage_providers` becomes `stage_routes`. Old keys are refused with migration messages, never translated.
- All 21 profiles declaring vision migrate. Existing endpoint/path/device/memory/scheduler/inference/lifecycle values retain their complete VisionSettings validation. Named connections resolve the same local-root constraints.
- Profile digest changes are intentional selection/disabled-enhancement additions and key renames. Physical model identity is explicit, separate from a transport alias. The three gate-fixture BASE constants must remain byte-identical.
- No new devices, worker counts, generator limits, cache directories, idle policy or H200 model choice. No requirement-ledger cache currently exists; a binding key contract does not claim cache purging.

## Completion report

Implemented explicit structural descriptors with setup eligibility restricted to the approved Qwen3.5-2B GGUF/projector + llama.cpp tuple. Other families/formats/quantizations/runtimes validate structurally and return precise unsupported setup results before transport/process construction. External roles require explicit HTTPS and a configured project credential. Managed role topologies cannot silently start another heavy model.

Planner/verifier identities use the approved physical model ID `qwen3.5-2b`; server aliases and registry names cannot manufacture model/provider independence. Existing independence calculations and trust_all default are untouched. Every configured role completion records descriptor/artifact/runtime identities, descriptor/connection/config digests and observed wire model. External hashes are configured expectations, not remote artifact attestations.

Enhancement shares an identical caller-owned planner pool, owns one separately bounded call and drains its wrapper cleanup. It never owns a second managed heavyweight pool. Cancellation remains cancellation. Plain generation and precise fallback lineage cover disabled, unavailable ledger/tokenizer/instance, unsupported setup, refusal, timeout, invalid output, unproven preservation and token overflow. Caller-supplied enhanced text cannot bypass the configured role; it falls back as `enhancement_origin_unverified`.

**PM decision pending user review:** use only the existing original-prompt ledger and validators. Accept enhanced text only when they prove preservation of every count, negation, entity binding and original language. Unavailable/unproven checks mean no enhanced prompt: generation uses the plain prompt and records a precise reason. No validation model call. Today those validators do not prove equivalence of arbitrary rewrites; exact original-text equality is the only accepted preservation proof. No rewrite-quality benefit is claimed. The production generation client has no qualified tokenizer contract; absent an explicitly bound selected-generator tokenizer, it falls back before calling the enhancer. Enhancement remains disabled in every committed profile. The spec's 70% usable gate is removed.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Planner/audit wiring | base ca68ebd requirement_runtime.py:210–258,476–491; current _qwen_descriptor:479; qwen_client.py:1296 | raw | Resolve planner descriptor before client/pool; audit shares planner role. | source-verified |
| Verifier wiring | visual_composition.py:260,667–697 | raw | Resolve verification connection; transport wire alias differs from semantic physical model ID. | source-verified |
| Installed SDK | canonical .venv openai 3.13.0, .venv/Lib/site-packages/openai/resources/chat/completions/completions.py:2882 (unwrapped AsyncCompletions.create) | raw installed source | messages/model/max_tokens/response_format/extra_body/timeout are supported; existing official SDK transport retained. max_retries=0 is explicit existing bounded transport policy. | source-verified |
| Multimodal wire / runtime pin | docs/note/N030-openai-compatible-runtime-protocols.md:13,24,76–82; model_artifacts.py:59–74 | existing primary-source research summary and raw project pins | llama.cpp b10883, 91f6a6cf361385700bbe15981f0f39909df77498; image_url content parts with base64 data URLs. Per-runtime thinking/sampler keys are not interchangeable. No network refresh allowed. | documented / source-verified |
| Artifact eligibility | model_artifacts.py approved repository/revision/checkpoint/projector SHA constants; vlm_selection.py:105 | raw | Only approved pair/runtime tuple eligible; filenames provide no family/format authority. vLLM/SGLang examples remain unsupported through role setup. | source-verified |
| Generation input/token ceiling | image_generation_client.py:243–329; qwen21_editor.py:481–505 | raw | Client sends chosen prompt. Generator worker uses its real tokenizer and route max_prompt_tokens; client has no equivalent tokenizer authority. Missing proof falls back. | source-verified |
| Stage lineage | qwen_client.py:1116–1228; vlm_evidence.py:128–185; audit_service.py receipt construction | raw | Completion evidence binds descriptor/hashes/runtime and canonical config; receipt semantic model ID is separate from observed wire alias. | source-verified |
| Existing cache | requirement/planner/store inventory; vlm_selection.py ledger_cache_key | raw | No implemented requirement-ledger cache found; key contract binds prompt, planner descriptor and config digests. | source-verified |
| Validation/lifecycle libraries | Pydantic 2.13.5 installed; Python 3.12.10 asyncio.timeout/timeout_at; Hypothesis 6.168.3 | installed API/source and CPU contracts | Explicit strict frozen extra-forbid models; bounded JSON reparsing; timeout/cancellation cleanup; generated property cases. | source-verified / experiment |
| Environment | canonical Python 3.12.10, pip25.0.1, PyYAML6.0.3, Ruff0.16.7, mypy2.3.1 | raw version outputs | Worktree and copied-tree import origins asserted; no install or live inference. | experiment |

### Re-located spec section 6 literal inventory

| Literal/wiring | Actual location | Treatment / class |
|---|---|---|
| qwen_provider/configured_vision | config.py RequirementPlannerSettings (~3660); legacy-load refusal (~7130) | new provider reference; legacy text protocol-bound migration error |
| gemini_fallback | config.py:3680; requirement_runtime.py _gemini_descriptor | existing explicit evaluation/fallback policy unchanged; protocol-bound provider kind |
| stage_providers | config.py:3771–3804; vlm_diagnostic.py stage_routes access | rename only; diagnostic role routes remain configuration |
| GEMINI_FLASH_LITE | requirement_planner.py:71,319 | existing supported provider-kind dispatch, not selected VLM identity; protocol-bound |
| fixed stage tuple | vlm_runtime.py:20–33 | prompt_enhancer added; protocol-bound role names |
| binary independence claim | verification_contracts.py:341 and existing relation/trust helpers | spec stale; decision196 already implemented; unchanged |
| qwen-requirement-planner/qwen | requirement_ledger.py:39; requirement_runtime.py:489,496; visual verifier existing provider-kind normalization | protocol-bound provider kinds; arbitrary registry alias is not an independent producer |
| Qwen approved identity/tuple | vlm_selection.py:43,105–145; model_artifacts.py pins | artifact-bound physical identity and qualified tuple, never a filename inference |

### Configuration audit

In the table, `D` means all migrated profiles, listed in [profile-files.txt](../.tmp/r3-vlm-select/reports/profile-files.txt). Test names abbreviated below all resolve to tracked `tests/unit/test_vlm_selection.py`, unless a file is named. Every descriptor/enhancement key has an individual missing-key case; each role has missing/unknown/override cases.

| Value | Configuration path | Validation | Profile value | Override / refusal evidence | Literal class |
|---|---|---|---|---|---|
| Registry ID | vlm.providers.*.provider_id | bounded explicit identity; key equality | qwen-requirement-planner (D) | descriptor_nondefault_values; wire_alias_and_registry_name; each_descriptor_key | configurable |
| Family | *.family | strict grammar; qualified tuple setup gate | qwen3.5 (D) | unknown_family property; unqualified_tuple; missing-key | configurable |
| Variant | *.variant | strict grammar; qualified tuple | 2b (D) | unqualified_tuple 27b; missing-key | configurable |
| Task | *.task | strict grammar; qualified tuple | vision_chat (D) | unqualified_tuple text_chat; missing-key | configurable |
| Format | *.format | explicit identity; tuple/connection binding | gguf (D; alternate examples retain their explicit format) | unqualified_tuple safetensors; filename_never_supplies_identity; missing-key | configurable |
| Quantization | *.quantization | explicit identity; tuple/connection binding | UD-Q2_K_XL; alternate examples explicit | unqualified_tuple fp8; missing-key | configurable |
| Physical model ID | *.model_id | canonical approved tuple ID; separate wire alias | qwen3.5-2b (D) | identity_mismatch; wire_alias_and_registry_name; missing-key | configurable |
| Repository | *.artifact_repository | owner/repository grammar and exact approved pin | existing approved repository | descriptor_nondefault_values; remote_artifact_expectation; missing-key | configurable |
| Artifact revision | *.artifact_revision | 40 lowercase hex and approved pin | existing revision | descriptor_nondefault_values; missing-key | configurable |
| Checkpoint hash | *.artifact_hashes.checkpoint | explicit SHA-256 map and exact approved pair | existing approved hash | remote_artifact_expectation; projector_pairing; missing-key map | configurable |
| Projector hash | *.artifact_hashes.projector | same, no extra/missing approved components | existing approved hash | projector_pairing; missing-key map | configurable |
| Runtime | *.runtime | strict identity; exact eligible implementation | existing llama_cpp / explicitly unqualified examples | unqualified_tuple runtime; runtime_thinking_sampling; missing-key | configurable |
| Runtime revision | *.runtime_revision | 40 hex; exact runtime pin/connection binding | existing pinned revision | identity_mismatch; descriptor_nondefault_values; missing-key | configurable |
| Endpoint mode | *.endpoint_mode | managed_local/external, matches connection | existing profile deployment mode | role_specific_external; plaintext_loopback_refusal; missing-key | configurable |
| Connection reference | *.connection | explicit primary or registered named connection | vision (D) | role_specific_external; managed_multiple_topologies; missing-key | configurable |
| Planner role | vlm.roles.planner | registered ID, matches requirement_planner.provider | qwen-requirement-planner (D) | each_role_missing_unknown_nondefault; alias identity test | configurable |
| Verifier role | vlm.roles.verifier | registered ID; independent selected connection | same (D) | each_role; role_specific_external | configurable |
| Enhancer role | vlm.roles.prompt_enhancer | registered ID; no implicit heavy owner | same (D) | each_role; generation_factory_forwards_owned_pool | configurable |
| Connection registry | vlm.connections | explicit mapping, no vision shadow; full VisionSettings parse/root containment | {} (D) | role_specific_external; missing_selection_key; source mutation | configurable |
| Enable | vlm.enhancement.enabled | StrictBool, required | false (D) | enabled=True contract; disabled zero calls; missing-key | configurable |
| Call budget | *.calls_per_request | strict integer; supported capacity exactly 1; no repair | 1 (D) | 2 refused; missing-key; calls=0/1 lineage | configurable |
| Timeout | *.timeout_seconds | strict finite float >0, <=600; outer deadline | 30.0 (D) | 17.0 forwarded; timeout fallback; missing-key | configurable |
| Output tokens | *.max_output_tokens | strict integer1..65536; runtime and slot preflight | 512 (D) | 256 forwarded; enhancer_context_output_budget; missing-key | configurable |
| Planner selection rename | requirement_planner.provider | explicit nonempty bounded ID; role match | qwen-requirement-planner (planner profiles) | legacy_keys; each_role; test_requirement_runtime/config | configurable |
| Diagnostic rename | vlm_diagnostic.stage_routes | existing three explicit diagnostic routes | dev existing routes | legacy_keys; test_vlm_diagnostic_config | configurable |
| Endpoint/TLS/credential | vision or named connections | inherited complete VisionSettings + external role HTTPS/credential gate | retained explicit profiles | role_specific_external; plaintext_loopback_refusal; existing external contracts | configurable |
| Artifact/runtime paths | same | project-root normalization/resolution; selected connection paths resolved | retained explicit profiles | named-connection resolution; test_config existing containment cases | configurable |
| Devices/memory/workers/queue/batching/inference/cleanup | same | existing resource/topology/sampler/context validation, reused | retained explicit profiles | ATK07/08 startup bounds; test_wp12_vlm pool/admission/lease cases | configurable |
| Generator token limit/tokenizer identity | selected generation.request.max_prompt_tokens / generator identity | own matching tokenizer identity+limit, positive int count <= limit | existing route value, never enhancer512 reused as generator cap | selected_generator_token_budget; unavailable/mismatch/overflow fallbacks | configurable |
| Request/source snapshot and digests | internal captured role config | bounded reparse; later config/connection mutation refused | no deployment default | source_snapshot; provenance_config_digest; cache_key | protocol-bound |
| Output schema/reason codes/JSON/parser bounds | enhancement output, lineage, existing MAX_STORED_JSON_DEPTH | one prompt string; local semantic proof; bounded decoders | wire schema | output_locally_validated; changed_evidence property; parser inventory | protocol-bound |
| Identity proof / one heavy topology / lease refusal | internal admission invariants | no alias corroboration; no second managed model; failed stop refused | no hidden profile choice | alias independence; managed_multiple_topologies; interrupted_unload | safety-bound |

Retained literals: schema/stage/provider-kind strings, SHA-256 lengths, identity grammar lengths and JSON/schema constants are protocol-bound; approved model/tuple/repository/revisions/hashes are artifact-bound; semantic equality, HTTPS, shared ownership and supported one-call/no-repair capacity are safety-bound. Profile values and operational ceilings are configurable validated values. Test fixtures, fake transports, synthetic hashes and dummy credentials are test-only. No retained defect literal is claimed acceptable. Existing unmodified deployment settings are not reclassified as safety constants.

### Attack coverage

All rows are CPU/static/contract evidence with labelled transports/resources/tokenizers; none proves live model quality, VRAM, throughput or remote identity.

| ATK | Tracked test / proof |
|---|---|
| 01 | projector_pairing_mismatch_refused |
| 02 | unqualified_tuple: unknown family rejected before Qwen template/transport |
| 03 | unqualified_tuple: unsupported runtime/format/quantization refused |
| 04 | filename_never_supplies_missing_identity |
| 05 | output_locally_validated_even_if_http_schema_is_ignored |
| 06 | runtime_thinking_and_sampling_allowlists |
| 07 | managed_image_and_slot_context_bounds: existing startup bounds |
| 08 | same startup/slot bounds plus enhancer_context_output_budget; dynamic full multimodal token accounting remains inherited runtime responsibility, not newly qualified |
| 09 | runtime_thinking_and_sampling_allowlists |
| 10 | every_descriptor_key / every_enhancement_key / selection_missing_key / each_role |
| 11 | unqualified_tuple + structural-validation property; unsupported identities are not inferred |
| 12 | identity_mismatch + remote_artifact_expectation + config/connection mutation refusal |
| 13 | tampered record + owned_response physical identity + alias independence |
| 14 | cache_key binds original prompt/planner/entire config; no existing cache purge claimed |
| 15 | ledger_and_verifier_authority_remain_original |
| 16 | same; verifier requirement authority still original ledger |
| 17 | unproven_counts_negation_binding_language_fallback + changed-evidence property |
| 18 | same, multilingual/raw Unicode cases |
| 19 | selected_generator_token_budget: unavailable/mismatch/overflow fail closed |
| 20 | unqualified oversized model refused before load; managed_multiple_role_topologies |
| 21 | test_wp12_vlm: failed_replica_stop_keeps_lease, interrupted_unload_preserves_cancellation/refuses_reuse; gateway 503 gpu_lease_stranded |
| 22 | test_wp12_vlm: gateway_overlaps_admitted_requests_and_rejects_beyond_admission; enhancer concurrent admission/cancellation contracts |
| 23 | not_run: R3-E2E quality evaluation requires authorized live generation/user judgment. Enhancement disabled; no 70% gate. |
| 24 | not_run: randomized blinded matched-seed comparison is evaluation protocol; no live pair artifacts or new protocol claim. |

### Checks and evidence

Environment prefix for all checks: canonical interpreter; PYTHONNOUSERSITE=1; PYTHONDONTWRITEBYTECODE=1; worktree-only forward-slash PYTHONPATH; TEMP/TMP, caches and basetemps under .tmp/r3-vlm-select. Import origin asserted first, including copied-source runs. Sandbox cannot write the machine-wide slot lock: user footer exception used; one pytest/mutant command at a time, no xdist. No repeating faulthandler timer.

| Check | Actual result |
|---|---|
| Affected integration groups, 17 files (earlier implementation checkpoint) | 1385 passed, 1 Starlette deprecation warning, 237.61s; not claimed as final-byte results |
| Decoder/scope/resource/client delta checkpoint | 465 passed, 1 warning, 177.94s |
| Final physical identity + receipt/review/fork/verifier + golden profiles | 334 passed, 54.09s |
| Final parser inventory and implementation scope closure | 230 passed, 1 Starlette warning, 152.26s |
| Final enhancement/client delta | 239 passed, 1 failed (old factory double signature), 56.82s; signature fixed and focused test 1 passed, 165 deselected, 2.68s. No source changes during these runs. |
| Final typed constructor/role connections | 24 passed, 345 deselected, 1 warning, 5.58s |
| Final late-exit/lease/gateway siblings | 7 passed, 101 deselected, 1 warning, 1.30s |
| Ruff check / format --check | All checks passed!; exact format output: `33 files already formatted`. After the final lease-guard move, its two changed files: `2 files already formatted`; All checks passed! |
| Strict mypy changed production | `Success: no issues found in 21 source files`; final lease-guard delta: `Success: no issues found in 1 source file` |
| Mypy all changed Python including test files | candidate: 358 errors in 11 files (33 explicit files); copied ca68ebd base: 359 in 11 (30 explicit files). New test has zero errors; no new semantic error fingerprint after accounting for rendered stage-Literal addition. Full test-file typing remains FAIL. See mypy-all.txt, mypy-base-tests.txt and mypy-test-delta.json. |
| Git diff --check | passed; protected PM files/AGENTS/CLAUDE unchanged; all candidate runtime/config/test files LF |
| Mutants | M01–M10 killed; exact commands, origins and source hashes in [mutants.json](../.tmp/r3-vlm-select/reports/mutants.json) and M01.txt–M10.txt. M08 replayed and killed after its admission guard moved ahead of the running check; previous record retained in M08-previous.json. Other mutant target statements unchanged; their replay not_run. |

Mutants: M01 eligible family bypass; M02 artifact pair bypass; M03 role forced planner; M04 cache ignores model; M05 semantic equality bypass; M06 generator overflow bypass; M07 output budget ignored; M08 failed-unload admission guard bypass; M09 registry name masquerades as independent provider; M10 observed wire alias masquerades as physical model identity. Each ran serially on copied sources, with copied origin assertion; no in-place mutants.

Profiles: [profile-digests.json](../.tmp/r3-vlm-select/reports/profile-digests.json) records old/new canonical digests for 20 profiles and field-level reasons. The external-sglang-qwen-image profile has an inherited settings refusal at both base and candidate; no fabricated digest. [parser-inventory-delta.json](../.tmp/r3-vlm-select/reports/parser-inventory-delta.json) records seven bounded decoder additions; generation receipt inventory moved to _generate_admitted. Historical qualification hashes remain historical and must be requalified before reuse.

Gate BASE values remain unchanged: edit bundle e4bdfdcb036e5655ee13e00ba231bda5d59714cd6ac529e91013e94910535820; edit outcome d7eaaf40ea66f8c2d3a6b70fd20dc0228fed9c4e2044440c2d52a61ed5e07812; no-op b4984302cfcf74433c79f069776544a56ae7b457b4a2201ba3e45838a36e8dd0.

### Failures, self-review and not_run

- Initial regression failures exposed old constructor keys, incomplete test selection profiles, identity-alias fixtures, missing scope entries and test-double factory signatures; fixed without rebasing gate BASE outputs. Late process exit after failed unload also remains refused until explicit cleanup releases the lease.
- Tool/probe errors: apply_patch could not write in this environment; PowerShell quoting stripped Python literals; switched to bounded base64 Python writes with asserted matches. An audit-test path did not exist; superseded by actual observation_audit tests. The new normalizer probe initially used the wrong installed/project signature; corrected after source inspection.
- A source-hash evidence test ran while a typing-only source edit was made: that result is invalid as same-byte evidence. Final source edits and test runs are now sequential. No worker crash, access violation, native dialog or ignored hang was observed.
- Self-review covered configuration/identity sibling forms, unsupported setup, external boundary, original-ledger authority, output/token proof, admission/cancellation/cleanup, decoder depth and qualification import closure. Caller-supplied enhancement bypass found and closed in this pass.
- not_run: full suite (prohibited); installations/network/providers/models/GPU/live quality/performance/multi-GPU/Linux/CI (unauthorized or unavailable); ATK23/24 evaluation; H200 profile qualification (separate task); independent two-reviewer acceptance (PM schedules); additional mutants beyond10 (targeted budget); repeats of unchanged checks (decision111).
- External identity is declared expectation; server-reported alias alone does not attest checkpoint bytes. No remote qualification or rewritten-prompt quality claim.
- Generation enhancement awaits an available selected-generator tokenizer contract and a ledger proof; it fails closed until those exist. This is a functioning recorded fallback, not a success-shaped enhancement stub.

## Handoff

- **Current status:** READY FOR PM REVIEW on Windows CPU/source evidence. Full changed-test typing remains inherited FAIL; no release/live acceptance.
- **What was already done:** explicit per-role schema/profile migration, selected clients and identity binding, conservative enhancement/fallback lineage, heavy-model reuse/refusal, tracked attacks/properties and ten killed mutants.
- **What the next agent must do:** PM reviews this delta with two fresh high-risk reviewers; triage residual test typing and inherited invalid profile; separately qualify any new model/H200 value and live quality/throughput.
- **What must not be repeated:** no full suite in worktree, no live calls/downloads, no gate BASE changes, no rewriting historical evidence, no legacy-key mapping or arbitrary enhanced-text acceptance, no Git writes by implementer.

### Exact command record

Final commands and checkpoint results are in [checks.json](../.tmp/r3-vlm-select/reports/checks.json); mutant commands in mutants.json and typing commands in mypy-all-command.json/mypy-base-command.json. Pytest file arguments in the earlier worktree runs were relative to the asserted worktree cwd; interpreter, source-root, basetemp and mutant file arguments were absolute. This argv deviation is recorded rather than disguised as an absolute-path run. No unchanged tests were rerun solely to change argv spelling. Earlier checkpoint full argv was not preserved; those counts are contextual, not final-byte certification.

Candidate bytes: [candidate-files.json](../.tmp/r3-vlm-select/reports/candidate-files.json) lists SHA-256 for all 55 changed runtime/config/test files. [cleanup.json](../.tmp/r3-vlm-select/reports/cleanup.json): 27 owned top-level scratch entries removed, at least 864,507,427 bytes reclaimed (824.5 MiB); only small reports remain. Every started command completed; no detached server/process was started.

### Single-pass self-review coverage

| Dimension | Outcome |
|---|---|
| Requirement authority / semantics | Original ledger only; unproven rewrites and caller-supplied enhancement fall back; no extra validation call |
| Model/provider/evidence identity | Physical ID distinct from aliases; hashes/runtime/config bound; remote expectations labelled honestly |
| Configuration / sibling profiles | 21 profiles; explicit/missing/override/refusal tests; no legacy mapping; 20 digest pairs and one inherited refusal |
| Security / paths / external transport | Existing containment/credential handling reused; selected external HTTPS required; no public fallback or credential inspection |
| Admission / lifecycle / cancellation | Existing pool shared; incompatible second managed topology refused; failed unload/late exit retain lease and refuse reuse |
| Protocol / decoder / qualification scope | Seven bounded decoder additions and full scope closure checked; no unsupported family advertised by role setup |
| Tests / properties / mutants | Tracked attacks0122, two Hypothesis invariants, ten killed mutants; M08 replay justified by changed guard; evaluation23/24 not_run |
| Documentation / Git / cleanup | Task-only docs; protected files/BASE intact; no Git writes; owned scratch removed; historical evidence not rewritten |
| Residuals / acceptance boundary | Existing test-tree mypy failure (358 vs base359), inherited invalid external-SGLang profile, no arbitrary-rewrite proof/client tokenizer/live quality or remote attestation. PM owns two independent reviews and release decision. |

Documentation outside this task is intentionally deferred to PM acceptance per the brief; no claim that setup docs have already been migrated. No committed H200 value or evaluation-only Haiku role was changed.


---

# R3-VLM-SELECT a2

Implementer: Claude Sonnet 5.5 (`sonnet-implementer-high`). Base: merge `aca96f8` (a1 + accepted integration head). Changes are uncommitted in this worktree. Brief: `.tmp/codex-prompts/r3-vlm-select-a2-sonnet.md`. Decisions: 210b, 211, 212, 214 (D-V1: canonical model id `qwen35-2b`).

## Four labels

- **Current status:** Step 0 (merge) and Step 1 (findings 1-11, R-187, R-188, `roles.verifier` removal) are implemented and self-reviewed; uncommitted. Ready for two fresh high-risk reviews (Opus + Gemini).
- **What was already done:** the fix table, tests, ten killed mutants and nine recomputed golden digests below; the 21 committed profiles keep `vlm.enhancement.mode: "off"`.
- **What the next agent must do:** review the delta only (table below). PM at acceptance: update `docs/note/N067-feature-configuration-matrix.md:33` (still says `requirement_planner.qwen_provider`), the R-184 row of `tasks/REQUIREMENTS.md` (still says `enabled: false`; the key is now `mode`), `docs/`, `implementation-notes.md`; decide the "PM decision pending" items.
- **What must not be repeated:** no full suite in the worktree; no legacy-key mapping; no `verification.provider_id/model_id`; do not recompute the golden pins unless a profile or schema changes again; do not re-fix the inherited failures listed under "Inherited".

## User requirements (quoted from `tasks/REQUIREMENTS.md`; `.tmp/pm-input/REQUIREMENTS.md` does not exist, so the tracked register was read)

- **R-184 (210b):** "Prompt enhancement (186): `enabled: false` in committed profiles; on failure use the plain prompt and record the cause; its own call budget (default 1, no repair); legacy keys refused with a migration message; an enhanced prompt is used only when existing validators prove the original requirements are preserved, with no extra model call; `draft_rater` out of scope."
- **R-187 (211):** "Amends R-184: prompt enhancement may make one extra VLM verification call that extracts a requirement ledger from the enhanced prompt with the existing ledger contract; the enhanced prompt is used only when that ledger is trusted and matches the original ledger on every requirement (objects, counts, attributes, identity, relations, negation, global context; raw spans excluded); any mismatch, invalid output, timeout or budget exhaustion falls back to the plain prompt with the cause recorded. Rewrite plus verification draw on the enhancement budget, with no repair call; enhancement stays `enabled: false` in committed profiles; verifiers keep judging against the original prompt's ledger."
- **R-188 (212):** "Prompt enhancement mode is a validated configuration value: `off`, `caller_supplied` or `vlm`; committed profiles keep it off. The configuration chooses; a request cannot change the mode, and a request that sends an enhanced prompt when the mode is not `caller_supplied` is refused with a precise reason (never silently ignored). In `vlm` mode R-187 applies. In `caller_supplied` mode the request carries the plain prompt and the enhanced prompt; by default the enhanced prompt is trusted as is, and a configuration option (default: trust) can require the R-187 ledger-match verification instead. Evidence records the mode, the origin and both prompt hashes; verifiers always judge against the plain prompt's ledger."

## Fix table (class fix and sibling sweep)

| # | Finding / bug class | Fix | Sibling sweep and proof |
|---|---|---|---|
| F1 + D-V1 | Several model-identity sources (descriptor id, wire alias, dotted literal); class: duplicated identity authority | `APPROVED_QWEN_MODEL_ID = "qwen35-2b"` in `model_artifacts.py`, derived from the artifact manifest; `configured_planner_identity(resolved)[1]` (descriptor id) is the only source; `is_configured_planner_model` accepts descriptor id or alias but recording always uses the descriptor id; the 21 profiles use `qwen35-2b` | Consumers swept: planner, audit, placement proposal, `wp8_live_process` facts, reviewed ledger, enhancer lineage. Tests: `test_vlm_selection_a2` (manifest id, one source with default and wire alias, placement binding, stored `qwen35-2b` evidence accepted and `qwen3.5-2b` refused), `test_wp8_live_process` (alias `transport-alias` never recorded). Reviewed-ledger fixtures moved to a `QWEN_MODEL_ID` constant (alias is transport only) |
| F2 | Renamed keys not migrated in scripts/tests/docs; class: rename without consumer sweep | `scripts/wp9_gemini_diagnostic.py` (`stage_routes`, 3 sites), `scripts/wp13_qwen_live.py` (`_no_gemini` checks `requirement_planner.provider == vlm.roles.planner`), `configs/README.md`, `test_wp13_qwen_live.py`, `test_wp9_diagnostic_script.py` | Sweep over src/scripts/tests/configs/docs for `stage_providers`, `qwen_provider`, `enhancement.enabled`, `roles.verifier`, `ledger_cache_key`, `preserved_prompt`, `APPROVED_QWEN_VLM_MODEL_ID`, `enhancement_origin_unverified`, dotted model id: remaining hits are refusal messages with tests, archived task files, `qwen_provider` kwargs of the unrelated reviewed-ledger API, arbitrary non-config fixtures `planner_model_id="qwen3.5-2b"`, and `docs/note/N067:33` (docs deferred) |
| F3 | Service key and loopback destinations checked for primary connections only; class: partial coverage of a collection | `RuntimeSettings.validate_outbound_service_key_files` and `_loopback_outbound_destinations` iterate every `vlm.connections` entry; key ownership is per `(scheme, host, port)` listener; inbound key per connection | `test_connection_cannot_share_a_key_with_another_listener`, `test_connection_inbound_key_is_owned_per_connection`, `test_external_connections_join_the_loopback_destination_inventory`; mutant F |
| F4 | Enhancement deadline and cleanup budgets unrelated; class: cross-field relation unchecked | `timeout_seconds >= (calls + verification calls) * call_timeout_seconds`; enhancer cleanup reserve must stay below the planner `cleanup_timeout_seconds` (`enhancer_cleanup_budget_insufficient`); the lease window leaves the cleanup reserve | `test_enhancement_deadline_must_cover_every_call`, `test_enhancer_cleanup_reserve_must_fit_the_planner_cleanup_budget` (25/5 ready; 25/25 and 25/40 refused), `test_the_window_covers_both_calls_and_reserves_cleanup`; mutant I |
| F5 | `requirement_planner.provider != vlm.roles.planner` refusal had no tracked test | Test added | `test_requirement_planner_provider_must_match_the_planner_role`; mutant C (reviewer's C) |
| verifier | `vlm.roles.verifier` and `STAGE_TO_ROLE["verification"]` | Removed; verification stays a pass-through to the primary vision connection with no descriptor and `call_identity_json=None`; `role_call_identity("verification")` raises `verifier_identity_not_owned_by_role_selection`; no `verification.provider_id/model_id` added; a profile with `roles.verifier` is refused with a migration message at role selection and at load | `test_verification_stage_passes_through_the_primary_connection`, `test_verification_pool_stage_selects_the_primary_connection`, `test_role_selection_refuses_a_verifier_with_the_migration_message`, `test_load_refuses_legacy_verifier_role_and_enabled_flag`; mutant J; `test_visual_composition` external factory now asserts the verifier is not role-selected |
| R-188 | Enhanced prompt silently dropped or accepted in any mode | Modes `off`/`caller_supplied`/`vlm` (`vlm.enhancement.mode`, strict string; legacy `enabled` refused; non-string mode refused with a quoting hint because unquoted YAML `off` is boolean false); the request cannot set the mode; an enhanced prompt while mode is not `caller_supplied` is refused before admission (`enhanced_prompt_refused_mode_off` / `_mode_vlm`, no slot consumed); evidence records mode, origin and both prompt hashes; verifiers judge the plain ledger | `test_prompt_enhancement_modes` (modes, request cannot change mode, refusals before admission, both hashes), `test_image_generation` (both enhanced-prompt tests now expect the refusal, `sent == []`), `test_unquoted_off_in_yaml_loads_as_a_boolean_and_is_refused`; mutant D |
| R-187 | Rewrite accepted on structural checks only | `PromptEnhancer.enhance`: one rewrite call plus, for natural language, one ledger-extraction call (planner prompt, `RequirementPlannerPayload`, `ledger_from_planner_payload`) inside one lease and one window; no repair; strict comparison `ledger_mismatch` (both ledgers complete and trusted; COUNT/NEGATIVE multisets, all `(kind, NFKC-casefolded value)` multisets, binding structure, script set); every mismatch, invalid or untrusted ledger, rejected call, timeout, lease failure or cancellation falls back to the plain prompt with the cause and both ledger hashes; an identical rewrite needs no ledger call; tags-format originals use the trusted structured ledger without a model call | `test_prompt_enhancement_modes` (modes, four drift classes, partial and untrusted ledgers, no repair, shared deadline, cancellation) plus a Hypothesis property (`test_property_value_changes_are_never_equivalent`); mutants A, E |
| Gemini P3 | Mode `vlm`/`caller_supplied` against a managed WeeLLM listener lacking `enhanced_prompt` failed only at runtime | `_require_enhancement_generation_support` at load: reads the qualification evidence (under `runs/`, at most 1 MiB, sha256 match, `strict_generation_json`) and requires `enhanced_prompt` in `supported_fields`; managed_weellm with `request.mode != "disabled"` only | `test_enhancement_mode_requires_enhanced_prompt_in_the_qualification`, `..._is_accepted_when_the_qualification_lists_it`, `test_generation_gate_refuses_changed_unreadable_or_unqualified_evidence`; mutant H |
| P3 notes | (a) no test for `response_model == expected_model`; (b) enhancer prompt unregistered; (c) `runtime_revision` missing from `_qwen_descriptor`; (d) `generate()` validated after admission; (e) `ledger_cache_key` unused | (a) `test_model_mismatch_response_carries_no_model_identity` (mutant B = reviewer's B); (b) `prompts/vlm/prompt-enhancer.md`, id `PROMPT_ENHANCER_V06`, revision `V06`, sha256 equals the template file hash, `test_enhancer_prompt_is_a_registered_template_with_provenance`; (c) `test_qwen_descriptor_records_the_runtime_revision_of_both_deployments`; (d) `test_refusals_happen_before_admission_and_never_consume_a_slot`; (e) removed with ATK-14 (there is no ledger cache) | greps clean |
| extra | Inherited a1 fixture breaks fixed because they exercise the changed identity/role contract | `test_wp12_outbound_tls` builds `RuntimeSettings` through `dataclasses.replace` of a loaded profile; `test_qwen_smoke` supplies the dev profile's explicit `vlm` block (vision now requires explicit role descriptors; 7 tests failed at `aca96f8`, now 12 pass) | `test_qwen_smoke` 12 passed |

## Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Canonical model id and manifest identity | `model_artifacts.py` (worktree), decision 214 | raw | One approved id `qwen35-2b`; descriptor `model_id` and wire `model_alias` are separate and both default to it | source-verified |
| Ledger machinery reuse | `requirement_planner.py`, `requirement_ledger.py`, `vlm_prompts.py` | raw | Tags format is trusted and complete without a model; natural language is `needs_review` and needs the planner ledger call | source-verified |
| Lease and cleanup budget | `qwen_service.py` `AsyncManagedQwenClientPool.lease`, `PromptEnhancer.from_resolved` | raw | `deadline - work_deadline` must exceed `cleanup_reserve_seconds`; reserve must be below the planner cleanup budget | source-verified |
| YAML 1.1 `off` | PyYAML in `.venv` via `test_unquoted_off_in_yaml_loads_as_a_boolean_and_is_refused` | experiment | Unquoted `off` loads as `False`; profiles quote the value | experiment |
| Qualification evidence shape | `config.py` `_require_enhancement_generation_support`, existing generation qualification files | raw | `supported_fields` list gates `enhanced_prompt`; evidence is hash-bound | source-verified |
| Unicode comparison | `ledger_mismatch` tests with code-point constants | experiment | NFKC + casefold + whitespace collapse; Kelvin sign and full-width Latin differ by script and fall back (conservative) | experiment |

No new external library API was used; no network, download or live model call.

## Configuration audit

Test files: A2 = `tests/unit/test_vlm_selection_a2.py`, M = `tests/unit/test_prompt_enhancement_modes.py`, S = `tests/unit/test_vlm_selection.py`, G = `tests/unit/test_image_generation.py`. All 21 profiles carry the `vlm` block (`mode: "off"`).

| Config path / value | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `vlm.enhancement.mode` (`off`/`caller_supplied`/`vlm`) | strict string literal; legacy `enabled` and non-string refused | all 21 profiles `"off"` | A2 non-string/unquoted-off/legacy-enabled; M all three modes; G refusals | configurable |
| `vlm.enhancement.verify_caller_supplied` | StrictBool, requires `caller_supplied` | all profiles `false` | M optional verification, A2 requires-mode | configurable |
| `vlm.enhancement.calls_per_request`, `verification_calls_per_request` | `ge=1, le=1` | all profiles `1` | S refusal of 0 and 2 (no non-default value exists by design: no repair, R-187) | safety-bound |
| `vlm.enhancement.call_timeout_seconds`, `timeout_seconds` | positive, ceilings 600/1800, deadline relation | all profiles | S override (17.0/40.0), A2 deadline relation, M exhausted window | configurable |
| `vlm.enhancement.max_output_tokens` | `1..65536`, applies to rewrite and ledger call | all profiles | S override 256, 8192 | configurable |
| `vlm.roles.{planner,audit,prompt_enhancer}` | known provider ids; `verifier` refused | all profiles | A2 verifier refusals, S role cases | configurable |
| `vlm.providers.*.model_id` | descriptor id from manifest | all profiles `qwen35-2b` | A2 one-source tests, S missing/unknown/override | artifact-bound |
| `vlm.connections.*` keys/hosts/ports | per-listener key ownership, loopback inventory | external example profiles | A2 F3 tests | configurable |
| Enhancer cleanup reserve (planner `cleanup_timeout_seconds`) | must exceed reserve | dev 25.0 | A2 25/5, 25/25, 25/40 | configurable |
| `APPROVED_QWEN_MODEL_ID = "qwen35-2b"` | manifest-derived | n/a | A2 manifest test | artifact-bound |
| `PROMPT_ENHANCER_V06` / `V06` template id and revision, sha256 | registry + file hash | `prompts/vlm/prompt-enhancer.md` | A2 provenance | artifact-bound |
| `REWRITE_STAGE`, `LEDGER_STAGE` lineage keys; reason codes `enhanced_prompt_refused_mode_*` | named constants | n/a | M lineage | protocol-bound |
| Qualification evidence cap 1 MiB, `supported_fields` name `enhanced_prompt` | bounded parser | n/a | A2 changed/unreadable evidence | protocol-bound |
| Test fixtures `QWEN_MODEL_ID`, alias `qwen-operator-test`, `transport-alias` | n/a | tests only | n/a | test-only |
| Retained defects | none | | | `defect`: none |

## Mutants (copied tree, focused tests, 2 workers; baseline 311 passed)

| Id | Mutation | Focused tests | Result |
|---|---|---|---|
| A | `ledger_mismatch` drops the requirement-value comparison | M, S | killed |
| B | drops `response_model == config.expected_model` (reviewer's B) | A2 mismatch test | killed |
| C | drops the `requirement_planner.provider` refusal (reviewer's C) | A2 F5 test | killed |
| D | accepts an enhanced prompt in any mode | M, S, G | killed |
| E | skips the mismatch result | M | killed |
| F | drops connection key bindings | A2 F3 test | killed |
| G | identity from the wire alias | A2 one-source test | killed |
| H | drops the `enhanced_prompt` qualification check | A2 P3 test | killed |
| I | drops the deadline relation | A2 deadline test | killed |
| J | drops the verifier-role load refusal | A2 load test | killed |

No survivors. Script: `.tmp/vlm-a2/mutants.py` (scratch, removed at cleanup).

## Checks

| Check | Result |
|---|---|
| `ruff format --check` (28 changed `.py` files + `test_qwen_smoke.py` after one import-order autofix) | `28 files already formatted`; `test_qwen_smoke.py` `1 file already formatted` after `ruff check --fix` |
| `ruff check` | `All checks passed!` (28 files); `test_qwen_smoke.py` one `I001` fixed |
| `mypy` on the 13 changed `src` files | `Success: no issues found in 13 source files` |
| Group 1: a2, modes, selection, golden, image_generation, wp13/wp9 scripts, wp8_live_process, wp12_outbound_tls, visual_composition, reviewed_fork/attempt2/simulation | 696 passed |
| Group 3: observation_verify, qwen_service, wp12_vlm, golden, all `test_wp9*` and `test_wp10..13*` | 232 passed |
| `test_qwen_smoke` after the fix | 12 passed |
| Golden profile digests | nine pins recomputed with the test's own procedure (`runtime_config_sha256(load_runtime_settings(profile, ROOT))`) and replaced in `tests/unit/test_auto_reference_off_golden.py`; gate BASE values unchanged; test passes |
| Earlier batches (config, diagnostics, noncomposable, reviewed families, qwen, vlm, wp12, b3, visual, flux) | passed except the inherited items below |

Inherited at `aca96f8` (verified by running the same files on a `git archive` copy of HEAD; the failing set in my tree is a subset of the failing set at HEAD, and no test fails only in my tree):

- `test_vlm_diagnostic_config::test_enabled_block_requires_the_vision_profile` ("policy.preservation_mode is required explicitly").
- `test_qwen_condition_size` (about 40) and the two `test_qwen_prompt_preflight` budget tests, the precision-baseline family (`unsupported_precision_baseline: process does not own this policy`) and a processor-absent family.
- `test_qwen21_acquisition` (5 plus 2 errors) and `test_qwen21_capacity_one` (1): `ProjectPathError: Required project path does not exist`.
- mypy errors in `scripts/wp13_qwen_live.py` (also present at HEAD at shifted lines).
- Profile-smoke refusals by design: sglang qwen-image, `services/vlm*` ("unrelated sections: ['execution']"), unqualified vlm-sglang/vlm-vllm.

## not_run

- Full unit suite (Ubuntu CI is canonical; worktrees do not run it).
- Windows/Ubuntu manual-dispatch CI; any live GPU, live VLM, WeeLLM or H200 run; quality evaluation of enhancement.
- Mutant replay beyond the ten above; reviewer-added mutants.
- `qwen_condition_size`, `qwen21_*`, `prompt_preflight` failures were classified by comparison with HEAD, not diagnosed one by one.

## Residuals and "PM decision pending user review"

- R-187 comparison is stricter than the reviewer's kinds/binding/COUNT+NEGATIVE list: it compares every requirement value, so a paraphrase or an addition falls back to the plain prompt (conservative: the reviewer's list would pass cat to dog).
- One `max_output_tokens` covers both enhancer calls.
- Gemini P3 gate scope: managed_weellm with `request.mode != "disabled"`, reading `supported_fields` only; runtime still performs the full check.
- No production caller passes `original_ledger` or `generator_prompt_budget`, and `original_prompt_format` defaults to natural language; wiring the correction/generation orchestrators is outside this brief.
- The planner `cleanup_timeout_seconds` is reused as the enhancer cleanup budget.
- Docs deferred to acceptance: `docs/note/N067-feature-configuration-matrix.md:33`, R-184 text in `tasks/REQUIREMENTS.md`, `configs/README.md` beyond `stage_routes`, `implementation-notes.md`.
