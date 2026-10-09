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
