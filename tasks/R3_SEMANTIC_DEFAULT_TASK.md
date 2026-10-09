# R3-SEMANTIC-DEFAULT a1

Base: 1173d30a7f61446e7870881e5a9afa369f92bb78; branch r3-semantic-default-20261009.
Role: implementer; assigned Sol/high. CPU/source scope. No delegated review claimed.

## Task brief
- Current status: REVIEWING (ready for independent review).
- What was already done: spec/PM corrections, Gemini pre-mortem, N068 and source inspected; interpreter/import origin verified.
- Objective: explicit semantic profiles, global allowlist, reusable M6 approval and bound R8 raw-global exception.
- Constraints: no Git writes, PM-owned files, historical evidence edits, installs, network, GPU or provider calls.
- What must not be repeated: independence changes, automatic plan admission, gate BASE digest changes.

### Configuration impact (completed before runtime edits)
| Setting | Schema/source | Profiles/change |
|---|---|---|
| policy.preservation_mode | config.PolicySettings/YAML load | Required explicit semantic in policy profiles; pixel_exact selectable. Source/request default semantic; historical pixel-exact replays explicit. |
| policy.allow_global_edit | config.PolicySettings; runtime A1; allowlist | Required explicit; true dev/H200; false source default. |
| correction.technical_verification[route].outside_support_mode | config; correction_composition; technical_verifier | Explicit off/report/gate; off committed; uncalibrated gate refused. |
| correction.technical_verification[route].max_outside_support_change_ratio | existing strict finite [0,1] | Existing explicit 0.02; report override tested. |

No model/provider/artifact/endpoint/device/resource/concurrency/inference/deadline/storage/lifecycle changes.

### Research evidence (before code)
All project sources raw-read at base 1173d30; paths under src/image_correction/.
| Question | Source/version | Finding | Class |
|---|---|---|---|
| M4/T9 | support_assembly.py:681-690; result_gate.py:106-111 | Already conditional on pixel_exact; retain. | source-verified |
| P7/M7/M6 | observation_audit.py:240-241,415-443; support_assembly.py:693-694,727-728 | P7 offers every kind; M6 exact IDs and earlier plan/source/config/policy binding. | source-verified |
| T4 | technical_verifier.py:430-487; config.py:4678-4699; correction_composition.py:166-185,252-281 | Threshold always gates local raw edits. | source-verified |
| R8 | candidate_coordinator.py:664-714,1084-1157 | Composite automatic acceptance requires composite even for raw global output. | source-verified |
| A1/S8 | correction_runtime.py:1510-1536; config.py:4475-4483 | Request flags bounded by deployment; exact false integrity literals. | source-verified |
| T1-T3/T8 | technical_verifier.py:350-416; deterministic_composite.py:164-217; correction_composition.py:188-223 | Decode/canvas/nonidentity and composite checks mandatory. | source-verified |
| P8/M3; P9/P10/M5/I1 | audit_plan.py:644-686; support_assembly.py:453-547,695-726; placement_authority.py:43-84 | Pose/layout and attested introduction restrictions retained. | source-verified |
| R4/R5 | result_gate.py:141-180,240-254 | Mandatory coverage/preservation; independence untouched. | source-verified |
| Policy load/propagation | config.py:4467-4483,5488,6829; correction_runtime.py:1510-1536,1657; contracts.py:75-95 | Profile policy bounds requests at admission; request retained, never expanded. | source-verified |
| Pins | tests/unit/test_auto_reference_off_golden.py:29-61; test_auto_reference_a9.py:312-338 | Nine resolved-profile digests; three immutable gate BASE pins. | source-verified |
| GL wire representation | audit_plan.py:39-49,101-110,304-316,357-360; requirement_ledger.py:224-231 | GLOBAL kind = GL; GLOBAL operation = scene-wide; ledger dependencies carry target binding. | source-verified |
| Automatic plan scope | correction_runtime.py:1145-1195; PM reply this session | Reusable M6 only; AUTO-MODE owns automatic plan admission. | documented/source-verified |
| Libraries | canonical .venv pip 25.0.1/Pydantic 2.13.5 | Existing strict model-validator patterns reused; no new external API. | experiment |

## Completion report
Implemented; focused CPU/source checks complete; independent/live qualification not_run.

### Configuration audit
Completed rows below.

## Handoff
- Current status: REVIEWING (ready for independent review).
- What was already done: discovery/configuration impact.
- What the next agent must do: independent reviews; AUTO-MODE consumes M6 API.
- What must not be repeated: historical evidence or independence edits.

## Completed configuration audit
| Setting | Validated path / validation | Profile | Override / refusal tests (test_semantic_default.py) | Literal class |
|---|---|---|---|---|
| Preservation | policy.preservation_mode; required YAML/PolicySettings enum | Explicit semantic in full/policy examples; source/request default semantic | test_profile_overrides_propagate_to_selected_route: pixel_exact; missing-policy and missing-schema keys; existing native/global/composite pixel_exact controls | configurable |
| Global permission | policy.allow_global_edit; required StrictBool; unchanged A1 bounds request; shared GL/GLOBAL/empty-target allowlist | true dev/H200; explicit false other migrated full examples | global_allowlist_property; global_permission_false_returns_precise_refusal; missing/schema keys; M6/R8 drift matrix | configurable |
| Outside mode | correction.technical_verification[route].outside_support_mode; required enum; uncalibrated gate refused in schema and loader | quoted 'off' every route (dev 3 / H200 1) | report override/propagation; mode controls leakage; missing/invalid keys; both uncalibrated-gate tests | configurable |
| Outside ratio | correction.technical_verification[route].max_outside_support_change_ratio; required StrictFloat finite [0,1] | explicit existing 0.02 every route | 0.73 override propagated; report records leak; missing/NaN/infinite/negative/bool refusals | configurable |

Unchanged: model/provider/artifact/endpoint, topology/dtype/memory, workers/batching, inference/seed, retries/deadlines, directories/lifecycle. CandidateCoordinatorSettings.allow_global_edit mirrors the same configured policy field.

### Literal classification
- Configurable: semantic/pixel_exact default/profile values, false source global permission, true dev/H200 flags, off/report/gate and explicit ratios. Profiles cannot fall back on omitted policy/mode defaults.
- Safety-bound: exact-true permission checks; GL/GLOBAL and empty local/unresolved dependency bindings and edit/region targets; global-only R8 exception; source/plan/config/policy/raw/report bindings. Composite final retains gate with zero outside-pixel tolerance independent of raw route mode. The trusted low-level TechnicalVerificationRequest defaults to the strict primitive; deployments always pass a mode and cannot select uncalibrated gate.
- Protocol-bound: field names, automatic approval label, existing statuses/reasons, canonical UTF-8 JSON and artifact bindings.
- Artifact-bound: unchanged three BASE hashes and historical v2 replay bytes/provider identity; updated profile pins.
- Test-only: synthetic images/judge/store doubles, IDs/identities, changed hashes, 0.73 override, Unicode/enum siblings and mutant substitutions.
- Defect: none retained in changed runtime paths.

## Changed gates and bug-class sweep (final source)
| Gate | Real path:line under src/image_correction/ | Sweep |
|---|---|---|
| M4/T9 | support_assembly.py:686; result_gate.py:106 | Unchanged mode conditions; semantic and explicit pixel_exact native/global/composite controls pass. |
| P7 | observation_audit.py:245,452 | Grammar AND parser, every kind, targeted/untargeted, disabled permission, operation:none. Exact enum checks exclude Unicode/spelling lookalikes. |
| M7 | support_assembly.py:694-703,738 | Shared allowlist before approval IDs; false -> global_edit_not_permitted; non-GL plans refused. A1 remains correction_runtime.py:1510-1536. |
| M6 | reviewed_authorizations.py:510; support_assembly.py:641-654,704-705 | Exact job/actor/bundle/plan/source/policy/config and region IDs; actor/hash/config drift refused. |
| T4 | config.py:4690,4699,6865-6889; technical_verifier.py:433,482; correction_composition.py:177,218,274 | Mode/enum/type/missing/finite-ratio sweep; explicit overrides propagated; composite zero leakage retained. |
| R8 | candidate_coordinator.py:698-700,1088 | Registry-resolved semantic global-only plan; both permissions, replay/capability/source/raw/report and full trusted goals. Coherent forged reports isolate coverage defects; durable coordinator completion tested. |

Invariant research above gives base lines. A1/S8/T1-T3/T8, pose/layout P8/M3, attested placement P9/P10/M5/I1 and mandatory R4/R5 behavior are retained. Independence code is untouched.

## Tracked pre-mortem table (attempt 1)
Visual defect inputs are labelled judge reports; these tests prove gate behavior, not live detection.
| Catalogue vector | Tracked tests | Expected |
|---|---|---|
| Untouched identity, text/logo, collateral removal, unedited count | semantic_preservation_attack_report_cannot_pass (four labels) | NOT_COMPLETED: mandatory_preservation_failed |
| Layout/background drift | semantic_unauthorized_layout_attack_report_cannot_pass | blocking_new_issue |
| Implicit global | global_permission_false_returns_precise_refusal; global_allowlist_property | global_edit_not_permitted |
| Missing global approval | test_support_assembly.test_placement_and_global_require_exact_support_evidence | global_evidence_missing |
| Whole-image laundering / negation / quantity / event / relation / reference siblings | planner kind/target matrix; global_plan_laundering_is_refused | non-GL/targeted never admitted |
| Mislabelling / missing goal | missing_preservation_coverage_cannot_pass; R8 coherent coverage attacks | verification_preservation_coverage_invalid / refusal |
| Same-model verifier (PM correction) | test_result_gate.test_same_model_trust_policy_never_claims_independent_evidence | trust_all passes and records same_model; model/provider refuse |
| Profile/source mismatch / silent legacy switch | required-key and pixel_exact override tests; test_config.test_b3_acl_all_tracked_runtime_profiles_still_load | missing fields refuse; stricter pixel_exact keeps M4/T9 |
| Composite bypass | test_composite_pipeline.test_local_composite_keeps_raw_and_delivers_exact_outside_pixels; pixel_exact controls | zero decoded outside mismatch |
| Stale automatic approval / raw-global forgery | M6 binding/config tests; R8 attack matrix and durable integration | only bound complete global output completes |

## AUTO-MODE consumption
Full API contract: [owning note](../docs/note/R3-semantic-default.md#auto-mode-integration-contract).
PM confirmed M6 global-region approval only. AUTO-MODE calls the registry API after persisting the exact bundle with resolved deployment settings; copies all recipe bindings to explicitly automatic-labelled support/provenance; independently establishes protected evidence and other support decisions; registers/resolves the ordinary execution authorization. Recompute after any change. The recipe grants neither plan admission, placement nor pixel copying; never label it human review.
Plan-admission states and mode defaults remain unchanged. R8's exception covers automatic acceptance, not new human-review waivers.

## Checks
Canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe; pip 25.0.1/Pydantic 2.13.5.
Environment: PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1; PYTHONPATH=<absolute worktree>/src; TEMP/TMP=<worktree>/.tmp/semantic-default.
All pytest: -B -m pytest -q -n 0 -o pythonpath=<absolute worktree or copied src> -o faulthandler_timeout=60 --basetemp=<worktree>/.tmp/semantic-default/<run>. Initial discovery lacked the pytest timeout option but enabled environment faulthandler. Sandbox exception to shared slot locks; every test/mutant ran serially. Every copied-source mutant asserted import origin.
Reports below are under .tmp/semantic-default/.
| Check | Actual output/result | Report |
|---|---|---|
| Initial discovery | Interrupted at 95% after unquoted off parsed false and configuration/property failures; no acceptance claim; fixed and rerun | discovery-tests.txt |
| New/observation/support/plan/technical/candidate/composite/transforms/Gemini/Images/placement/Sprint4/registry/gate selection | 502 passed, then one dictionary-built technical fixture missing mode; fixed. Preceding files completed | targeted-tests.txt |
| New/Sprint4/registry/gate/contracts/golden/A9/config selection | 155 passed, then historical provider pin mismatch; fixed fixture, retained pin | late-tests.txt |
| Registry/gate/contracts/A9/config remainder | 199 passed, then another full example omitted policy; all full examples migrated. Registry/gate/contracts/A9 completed | remaining-tests.txt |
| Config + semantic after full profile sweep | 244 passed, including known noncomposable profile refusal | config-tests.txt |
| Strengthened semantic file | 59 passed, then durable fixture setup failed; tuple interface/state sequence/cleanup corrected | new-final-tests.txt |
| Durable R8 integration | 1 passed, 59 deselected; no warning | durable-final-tests.txt |
| Final pins / unchanged BASE gates | 11 passed | pins-final-tests.txt |
| Historical gate selection | 43 passed | golden-tests.txt |
| Ruff check | All checks passed! | ruff-check.txt |
| Ruff format --check (exact output) | 22 files already formatted | ruff-format.txt |
| Mypy runtime (configured scope) | Success: no issues found in 10 source files | mypy-runtime.txt |
| New test mypy (follow-imports=silent, ignore-missing-imports for existing helpers) | Success: no issues found in 1 source file | mypy-new-test.txt |
| Broad strict changed-test mypy | FAIL: 631 errors in 26 files, including inherited untyped helpers/imports/index assignments. New test typing corrected separately; existing test typing outside runtime acceptance scope | mypy-existing-test-summary.txt |
| Ten copied-source gate mutants | Initial 7 killed/3 survived sparse property; strengthen each conjunct and rerun only survivors; final 10/10 killed | mutants-initial.json, mutants.json, run_mutants.py |
| Diff check / AGENTS-CLAUDE identical | pass, both unchanged | final-static.txt |

Do not sum overlapping/partial counts. Each failed exploratory check has a diagnosed focused replacement. No crash/access violation was ignored. A setup-failure cleanup warning was fixed by immediate fixture ownership; final durable test is clean.

## Profile digest attribution
Pins are resolved runtime_config_sha256, not raw YAML hashes. Historical runs unchanged.
| Profile | Old digest | New digest | Field reason |
|---|---|---|---|
| configs/dev.yaml | 89451288d8159339670b0a8cefcf21a658bb25c80731eed86ad71a191fcac489 | 0bbde077bb9f1f9b4322ab2f30a64c3185ee0143510af53586dd615b4ecd93fc | explicit outside_support_mode off per route; pixel_exact -> semantic; global false -> true |
| configs/linux-h200.yaml | f4dc9f617bc572275f7d114d7e2a956d86ac3e30a0c57478f36fbaf81bf28135 | 49678ab2a1335ca5945ebdb36e6b6f3d7cd000a2d42af7c44d4c657c298fc1c5 | explicit outside_support_mode off per route; explicit semantic replaces implicit pixel_exact; global false -> true |
| configs/services/correction.example.yaml | 663bcfd9984a719a04ac241aed5ebb56a57a451fe244ca280a6b33b85e8d2152 | 0a681d3e9ea05bdbebcf668d208003b606ba28948e28d8f6b26b5029c0635add | explicit outside_support_mode off per route; pixel_exact -> semantic |
| configs/external-vllm-omni-flux2-klein-9b.example.yaml | ca7ea287046b1ce15a739f9f737834572a50175abd183fb18790aaa1edbc2d54 | 711b5842654c71f65ce56c2782c153edd82727a7d4ceee474dbe8e05ad4fdacb | explicit outside_support_mode off per route |
| configs/external-vllm-omni-flux2-klein.example.yaml | 6a0cd939e40b6cfef53d0156e093c63e6028ef244ef3c7458b0fc98266c34871 | 7063bc8d2bb7ce2a11b3ee9715cc3acca3f082b493df06515e24f22df3e06269 | explicit outside_support_mode off per route |
| configs/r1-c06-three-route-evaluation.example.yaml | 70e19ba53bcdc819dd92ff39c5ffab76a92545916d4fd61fa0f5a41d2b531142 | b3515dc543e53afca8bc0bad129619fd7606820bc632846579e95acc66de3e5a | explicit outside_support_mode off per route |
| configs/r1-gemini-planner-e2e.example.yaml | c6975402d7289bad279397a757e16e1be572158744f578b7a01ddc7a3ac34506 | 730494d3533d41003b8ab8dff6f5a983b9c71b6295ad2dc44236cc7aa6bef29c | explicit outside_support_mode off per route |
| configs/r1-private-flux-evaluation.example.yaml | 3721753df54e8dc846ecd839929662258a3ae10856d5d96f62d543b499536fe5 | 36bf8b2ba53ee405cfa5d5081eee371a6eee2df09a171cdca6c26c092eb99324 | explicit outside_support_mode off per route |
| configs/r1-white-mug-e2e.example.yaml | 041492e0a3d2d720d0e7e7e3e54eabaea41ffb6dd61af278591b09290b0861e3 | c4266882b601c21987eab7d43494ac0493263f57aa92ff192c36de3c09850a77 | explicit outside_support_mode off per route |

Additional formerly implicit full profiles now declare semantic/false: claude-vlm, external-editor/embeddings/knowledge/sam3, flux2-klein-native-mask, qwen-image-2-1, vlm-llamacpp/sglang/vllm. External-qwen and external-openai-images add both required keys. Existing evaluation cases/WP8 already explicitly inherit/select semantic. No committed pixel_exact-purpose profile remains; historical gate fixtures explicitly select pixel_exact. The v2 authorization replay explicitly retains its original qwen-local identity (unchanged base helper already used qwen-requirement-planner).
Three BASE pins remain:
- BASE_EDIT_BUNDLE: e4bdfdcb036e5655ee13e00ba231bda5d59714cd6ac529e91013e94910535820
- BASE_EDIT_OUTCOME: d7eaaf40ea66f8c2d3a6b70fd20dc0228fed9c4e2044440c2d52a61ed5e07812
- BASE_NO_OP_OUTCOME: b4984302cfcf74433c79f069776544a56ae7b457b4a2201ba3e45838a36e8dd0

## Self-review coverage
| Dimension | Evidence/result |
|---|---|
| Correctness/authorization/binding | Shared allowlist at grammar/parser/plan/support; unchanged request <= deployment; M6 recipe and R8 durable-bound exception probed |
| Failure/edge/sibling cases | Every kind, dependency/target, missing/malformed key, finite-ratio, actor/config/plan/source/raw/report/coverage drift covered |
| Integrity/placement/layout | Existing gates retained; zero-outside composite and attested placement regressions pass; no fallback introduced |
| Configuration/literals | Four audit rows, explicit profiles, source global false preserved; unchanged model/device/resource/settings inventoried |
| Lifecycle/platform | No lifecycle changes or servers started; durable fixture owned/closed; serial CPU checks; Linux/GPU not_run |
| Security/secrets | No credentials inspected, provider/network/model/GPU calls, Git writes or historical evidence edits |
| Tests/mutations | Doubles vs durable store distinguished; 10 gate mutants killed; exploratory failures and broad test-mypy limitation disclosed |
| Documentation/history | Owning note/index and config/verifier/contract docs updated once; replay/pin bytes preserved; lessons recorded |
| Git/release | Base/branch verified; unstaged/uncommitted changes only. PM files untouched; independent acceptance pending |

## not_run
- Full suite: prohibited in worktree; PM batch/CI owns it.
- Independent high-risk reviews: PM dispatches fresh reviewers; only self-review claimed.
- Linux/H200/multi-GPU, live GPU/model/provider/network inference, quality judging/performance/requalification: not authorized; CPU/doubles do not establish them.
- Further mutants/old replays: not_run; ten changed-line mutants sufficient; only initial three survivors rerun.
- Commit/push: prohibited; PM owns Git.
- Automatic plan admission/default mode: R3-AUTO-MODE scope, intentionally not implemented.

## Final handoff
- Current status: REVIEWING (ready for independent review), Windows CPU/source scope; not release/GPU/quality-qualified.
- What was already done: explicit policy/route profiles, shared global allowlist, reusable M6 recipe, bound R8 exception, regressions/mutants/docs.
- What the next agent must do: fresh high-risk reviews; AUTO-MODE consumes the API; PM integrates/requalifies and owns publication.
- What must not be repeated: independence/admission-default changes, historical runs/pin rewriting, full-suite/worktree Git writes, successful unchanged mutant replays.

## Cleanup result
Removed all task-owned pytest/mutant/copy/cache directories and unused logs: 238,176,814 bytes reclaimed. Kept only the small cited reports and mutation replay script under .tmp/semantic-default. No reparse paths followed. All owned command sessions completed; no server/worker/background task was started. Other agents' processes and shared/preexisting paths were untouched.

## Final dependency refinement
Self-review removed an over-restriction: a resolved global requirement may depend on other global requirements without acquiring an entity target. global_edits.global_scope_targets resolves chains iteratively, refusing local/unknown/cyclic bindings; planner grammar/parser and plan/support use that resolution. Hypothesis test_global_dependency_chain_property covers global/local, known/unknown, cyclic/acyclic chains and the offered grammar. New traversal states are safety-bound graph bookkeeping, not configuration.
Final affected selection (test_semantic_default.py, test_observation_audit.py, test_support_assembly.py, test_audit_plan.py): 162 passed in 7.55s; report .tmp/semantic-default/dependency-tests.txt. Existing ten mutant target statements remained unchanged by this refinement; unchanged successful mutation replays are not_run.

Final cache cleanup after dependency/type checks: 222,466,624 additional bytes reclaimed; total 460,643,438 bytes. Only 21 small cited reports/replay script retained. Final source mypy: no issues in 10 files; new-test mypy: no issues in 1 file. Final Git inventory: 54 modified/untracked files; branch r3-semantic-default-20261009; no staging/commit/push.

## G-03 / R-058 / R-027 / decision 153b: research before code
Same attempt follow-up, checkpoint HEAD 65248d3b5772e5fc84bcfa9e8a20b3e56c02bfa3. PM quote: "global edits may auto-pass if structure is unchanged".
Current status: REVIEWING. Fresh continuation completed 153b at checkpoint e82c1b2 plus the evidence-manifest fix. The authoritative timer-free checks and audit are below; earlier pytest/mutation results are superseded. Independent review remains pending.

### Configuration impact (before runtime edits)
No tunable threshold or new deployment choice. The requirement is an invariant: complete source and candidate inventories; exactly unchanged object counts; protected identity and layout affirmatively preserved. Equality permits neither loss nor addition and cannot be relaxed by a profile.
Existing dev/H200 policy and technical-verification settings remain unchanged; comments will document the structural invariant. Existing VLM response/prompt/image budgets bound this extended single verifier call. New object-list limit reuses MAX_VERIFICATION_ITEMS as a protocol/parser bound. No additional VLM/provider call, model, timeout, hardware or lifecycle setting.

### Research evidence
Raw project sources at checkpoint HEAD; paths under src/image_correction/.
| Signal/question | Actual source | Finding / trust boundary | Class |
|---|---|---|---|
| Observation audit inventory | observation_audit.py:195-225,566-585; placement visible counts:3187-3206 | Requirements/source observations and placement-specific counts, not exhaustive before/after scene inventory. Insufficient to establish no loss/addition. | source-verified |
| VLM requirement/preservation checks | verification_contracts.py:47-89,150-219; result_gate.py:156-178,240-254 | Exact frozen-ID coverage but only enumerated requirements/goals; generic preservation and no-damage answers do not establish complete inventory/identity/layout. | source-verified |
| Observation verifier | observation_verify.py:61-76,117-158,212-285 | SOURCE/CANDIDATE comparison exists for pN/other; no exhaustive typed structural comparison. Add explicit comparison in the same call. | source-verified |
| Image and trust binding | visual_verifier.py:174-208,393-477,725-726; visual_composition.py:562-608; result_gate.py:145-154,217-234 | Real labelled source/candidate byte attachments, immutable hashes, configured verifier trust. Reuse; schemas and trust flags alone are not live detection-quality proof. Independence policy unchanged. | source-verified |
| SAM masks | sam3_contracts.py:192; support_assembly.py:1000-1035 | Selected query/source support and provenance, not complete source/candidate object inventory or identity. Cannot certify unchanged global structure. | source-verified |
| Preservation/pixel metrics | technical_verifier.py:433-450,480-526; deterministic_composite.py:164-217 | Global outside-support not applicable; pixel changes distinguish neither style from object edits nor object identities. Local exact composite invariant remains. | source-verified |
| Result evidence | correction_pipeline.py:301-375,1195-1203; candidate_coordinator.py:1789-1790 | Final decision and visual report already serialized; add raw comparison and bound structural verdict there. | source-verified |
| Unverified terminal | result_gate.py:25-31; correction_pipeline.py:126-135,1735-1741; correction_jobs.py:165-195,468-485,3458 | No completed_unverified state exists. Add truthful non-pass result/job status, terminality and running-to-terminal edge; SQLite stores state as TEXT, no check constraint or schema migration. | source-verified |
| Qualification | prior task checks / decision 196 | Configured VLM evidence may satisfy the new typed condition, including trust_all; no measured exhaustive-inventory/identity accuracy exists here. New gate is source/CPU only, not live qualification or automatic-mode enablement. | source-verified / unqualified |

### Fail-closed design / attack classes
- Explicit per-object source/candidate counts and complete-inventory flags; any loss/addition refuses pass.
- Protected identity and layout each require passed status and bounded comparison evidence; missing, unknown, incomplete or untrusted/misbound evidence is unverified.
- Revalidate nested comparison models before using them; copied/constructed malformed data cannot grant a pass.
- Preserve known technical/mandatory failures; complete-but-unverified globals in automatic mode finish completed_unverified with a structural reason.
- Extend both observation-first and full-payload verifier paths; unchanged/non-global paths retain their prior behavior.


## Continuation research: implementation hash closure
Before the manifest edit: the timer-free affected selection reproduced 15 failures in test_evidence_hash_scopes, all caused by missing global_edits.py; 1265 passed and one Windows directory-link test skipped. This is an a1 sibling omission found during whole-task validation, fixed within this attempt.

| Question | Source/version (e82c1b2; raw read) | Finding | Class |
|---|---|---|---|
| Required hash closure | tests/unit/test_evidence_hash_scopes.py:222-238,394-410 | Five top-level manifests must equal the complete import closure, including function-level imports. | source-verified / reproduced |
| Missing module dependency | src/image_correction/observation_audit.py:45; audit_plan.py:687; support_assembly.py:694; candidate_coordinator.py:1162 | All global admission/approval consumers import global_edits.py; no scope exemption is valid. | source-verified |
| Manifest owners | src/image_correction/flux2_private_http.py:155; gemini_reference_smoke.py:179; qwen21_qualification.py:265; images_edit_served_evidence.py:154,361; images_edit_capacity_one_qualification.py:95 | Four owned tuples cover all five failing scopes; capacity-one inherits the served scope. Add global_edits.py to each tuple once. | source-verified |
| Pydantic APIs | installed Pydantic 2.13.5 fields.py:133,264; config.py:495-529 | exclude_if controls serialization; model instances are not revalidated by default. Explicit dump-and-model_validate rebuilds nested structural evidence. No new dependency/API assumed. | source-verified / CPU tests |

Configuration impact: no user choice/default/threshold changes. Hash manifests are protocol-bound implementation inventories, not deployment settings; new global_edits.py entries bind the real imported code. Profiles and three BASE digests remain unchanged. Historical reports are not rebound and all affected live evidence requires requalification by the PM.


## 153b continuation completion

**Result: PASS (Windows CPU/source); READY for independent review.** This section supersedes prior timer-based pytest and mutation claims; it does not grant release or live qualification. Checkpoint e82c1b25a43022d557a5a71fb08fb564682053d1 plus unstaged continuation changes on r3-semantic-default-20261009. No Git write/commit/push.

- **Current status:** REVIEWING.
- **What was already done:** finished 153b research/validation, typed pairwise inventory and hash-bound structural verdict, both verifier protocols, pipeline/non-pass terminal state, durable native/composite acceptance, schema sibling tests, evidence-manifest class fix, configuration/literal audit, timer-free affected checks and mutations.
- **What the next agent must do:** fresh high-risk reviews of the complete a1 delta from 1173d30; PM integrates locally and qualifies changed source/profile identities. AUTO-MODE consumes M6 without changing the scope here.
- **What must not be repeated:** historical evidence edits/rebinding, BASE pin changes, independence/admission-default edits, full suite in this worktree, old timer-based commands, successful unchanged mutant replays or any Git writes by the implementer.

### Structural condition and evidence
Both inventories must be affirmatively complete; every per-object count equal; protected identity and layout each passed. Distinct lost/added identities cannot cancel through aggregate counts. None, incomplete inventories, malformed constructed/copied evidence or unverifiable identity/layout never establish unchanged structure. The result carries the validated comparison, verdict/reason and exact source/candidate hashes. Missing/unverifiable bound global results finish completed_unverified in automatic mode; known technical/schema/mandatory failures keep their existing non-pass result. A forged passed callback becomes needs_review. Both request/deployment permissions and registry/durable artifact bindings remain mandatory.

No new threshold is introduced. Exact count equality and affirmative preservation are safety invariants, not tuneable quality/resource defaults. Dev/H200 comments document the invariant. VLM judgments remain unqualified for live exhaustive inventory/identity/layout accuracy; these tests use explicitly labelled judge/transport doubles. Existing verifier independence policy is unchanged.

### Completed configuration audit (153b)
Original four configurable rows and their override/refusal tests above remain applicable and were rerun timer-free.

| Operational value/behavior | Validated path / enforcement | Profile/example | Override/refusal evidence | Literal class |
|---|---|---|---|---|
| Global-only structural obligation | ResultGateInput.require_global_structure, derived from actual EditRequest regions at correction_pipeline.py:1202; durable plan rechecked by candidate_coordinator.py:1032,1257 | dev.yaml/linux-h200.yaml policy comments; no user override for invariant | Both verifier protocols; durable native/composite matrix; forged callback refusal; local unchanged controls | safety-bound |
| Complete source AND candidate inventory | StructuralComparison.source_inventory_complete/candidate_inventory_complete; required StrictBool; evaluator rejects either false | Same invariant comments; no configurable completeness relaxation | each required key, explicit-boolean refusals, incomplete cases, property conjunct tests | safety-bound |
| Paired object counts and identity keys | StructuralObjectCount.source_count/candidate_count required StrictInt >=0; unique IDs; zero/zero row refused; evaluator checks loss and addition separately | Same invariant comments; no loss/addition tolerance | equal/lost/added, sum-equal replacement, duplicate/empty rows, invalid counts, both properties | safety-bound |
| Protected identity | StructuralComparison.protected_identity required enum; only passed admits | Same invariant comments | failed/unverifiable/lookalike refusals; each conjunct property; durable identity case | safety-bound |
| Layout | StructuralComparison.layout required enum; only passed admits | Same invariant comments | failed/unverifiable/lookalike refusals; each conjunct property; durable layout case | safety-bound |
| Bounded comparison observations | Required nonblank inventory_evidence/identity_evidence/layout_evidence; MAX_EVIDENCE_TEXT, objects <= existing MAX_VERIFICATION_ITEMS | Existing verifier budgets in both profiles bound the same call; no new call/threshold | blank/missing fields; protocol overflow refusal; malformed nested copy; actual labelled attachments in both protocol tests | protocol-bound |
| Result image/trust binding | StructuralVerificationRecord source/candidate digests and validated comparison; gate checks report provenance against technical hashes and existing trust | Existing configured trust remains unchanged | stale candidate/untrusted report refuses; durable stored result compares image hashes/comparison/verdict; forged status refuses | safety-bound |
| Non-pass terminal behavior | completed_unverified pipeline/job state; terminal allowlist and candidate_running edge | Automatic-mode choice remains separate and unchanged | terminal/nonpass test; durable missing/incomplete matrix; test_unverified_completion_retains_terminal_reference_guards | protocol-bound |
| Terminal revocation/cleanup | completed_unverified reuses transactional purge-marker refusal and terminal reference cleanup | Existing retention/lifecycle configuration unchanged | test_unverified_completion_retains_terminal_reference_guards: normal completion purges; revoked completion becomes failed | safety-bound |
| Prompt/schema extension | global-structure-v1; global observation OBSERVATION_VERIFY_V03; local V02 unchanged; optional evidence omitted from old serialized non-global results | Both configured verifier protocols use their existing budgets | both protocols capture structure and treat omission as unknown; golden BASE controls unchanged | protocol-bound |
| Implementation hash closure | Four manifest owners include global_edits.py and structural_verification.py; capacity-one inherits served scope | No profile identity changes in 153b; no historical report rebinding | test_evidence_hash_scopes: all five closures, drop/add controls and digest invalidation; 6 focused consumer tests | protocol-bound |

No model family/variant/task/format, provider/endpoint/artifact, topology/device/dtype/memory, worker/concurrency/batch, geometry/inference/seed, retry/deadline or storage/lifecycle configuration changes. 153b introduces no field requiring a non-default deployment override. Existing operational settings retain the original audited rows, explicit profiles and tests.

### Literal classification and bug-class sweep
- **configurable:** only the original four settings; 153b does not change their values or add a hidden default.
- **safety-bound:** exact completeness/passed/equality allowlist, nonnegative/observed rows, unique per-object identity, nested revalidation, bound hashes/trust, durable permission/plan checks and internal route-obligation condition; no loss/addition allowance.
- **protocol-bound:** schema/revision/field/status/reason names; reused bounded parser/evidence limits and implementation manifest filenames; completed_unverified terminal edge.
- **artifact-bound:** existing immutable replay identities and three BASE digests; none changed. Profile digest table above remains current (nine pin tests rerun).
- **test-only:** synthetic counts/images/doubles, copied-source substitutions, enum confusables and overflow boundary.
- **defect:** none retained in the changed path.

Sibling sweep: both inventories and count directions; separate identities with equal totals; identity/layout failure and uncertainty; missing/blank/duplicate/negative/bool/float/string/overflow/lookalike inputs; malformed nested models; same-model configured trust and image drift; both verifier protocols; native/composite routes; missing/incomplete/forged evidence; local and explicit pixel_exact controls; all five hash-scope owners. Empty lists can establish object-free scenes only with affirmative complete observations and identity/layout evidence; schema shape alone does not establish visual truth.

### Checks (unit/mock_contract/source evidence)
Canonical Python 3.12.10, pip 25.0.1, Pydantic 2.13.5; worktree import origin asserted. PYTHONNOUSERSITE=1 and PYTHONDONTWRITEBYTECODE=1; PYTHONPATH and pytest pythonpath exactly the worktree/copy src in forward-slash form. TEMP/TMP and basetemps under .tmp/semantic-default-continuation. All tests serial, -n 0, sandbox shared-lock exception. Every new test invocation uses -B -X faulthandler; no pytest timer or repeating faulthandler timer. Default Hypothesis ci profile is derandomized, no example database.

Reports under `.tmp/semantic-default-continuation/`. Exact argument arrays/origins/exit codes for scripted checks are in commands.json; original-mutant arrays are in mutants-replay.json. First two manual test selections used the same canonical interpreter/environment and arguments: `-B -X faulthandler -m pytest -q -n 0 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-semantic-default/src --basetemp=<scratch>/pytest-structure|pytest-affected` followed by the files below.

| Check | Actual result | Report |
|---|---|---|
| Initial structural + semantic checkpoint | 112 passed in 21.70s | structure-tests.txt |
| Affected selection (27 files, listed below) | 1265 passed, 1 skipped, 15 failed in 371.77s; every failure is the missing global_edits.py closure entry | affected-tests.txt |
| Expanded structural file | 51 passed in 0.87s | structure-final.txt |
| Corrected manifest scope tests | 81 passed in 111.02s; fixes all 15 failures and validates sibling scopes | hash-scopes-final.txt |
| Copied-source baseline after test/static fixes | 127 passed in 16.01s; copy import origin asserted | copied-baseline.txt |
| Focused manifest consumers | 6 passed in 6.49s; synthetic/no-network | manifest-consumers.txt |
| Final terminal-state cleanup/revocation addition | 2 passed, 51 deselected in 2.75s; ordinary unverified completion purges and revoked completion becomes failed | terminal-guards.txt |
| Five structural mutants | 5/5 killed at the intended status assertions: completeness, loss, addition, identity/layout and missing-evidence gate bypass | structural-mutants.json; mutant-*.txt; commands.json |
| Original ten gate mutants, required timer-free rerun | 10/10 killed; assertions at semantic test lines 72/75/78/81/87/107/186/357 and refusal contexts 434/461 | mutants-replay.json; original-mutants.txt; run_original_mutants.py |
| Ruff complete task runtime/test delta | All checks passed!; exact format output: `35 files already formatted` | ruff-check.txt; ruff-format.txt |
| Final manifest/test delta | Four manifest files already passed original Ruff; refreshed format output `5 files already formatted`. New test confusable spelling lint failed, corrected to Unicode escape; final check `All checks passed!`, exact format `1 file already formatted` | ruff-delta-format.txt; ruff-test-final.txt; ruff-test-format-final.txt |
| Full source mypy, win32 and linux | `Success: no issues found in 210 source files`, each platform | mypy-win32.txt; mypy-linux.txt |
| Post-fix manifest typing, win32 and linux | `Success: no issues found in 4 source files`, each platform | mypy-manifests-win32.txt; mypy-manifests-linux.txt |
| New structural + semantic test mypy | Initial unused inherited suppression failed; removed. Final `Success: no issues found in 2 source files` (follow-imports=silent, ignore-missing-imports for existing helpers) | mypy-new-tests-final.txt |
| Final terminal-test static delta | `All checks passed!`; exact Ruff format output `1 file already formatted`; mypy `Success: no issues found in 1 source file` | ruff-terminal-check.txt; ruff-terminal-format.txt; mypy-terminal-test.txt |

Affected files: test_observation_audit, test_support_assembly, test_audit_plan, test_technical_verifier, test_candidate_coordinator, test_composite_pipeline, test_composite_transforms, test_gemini_correction_route, test_openai_images_correction_route, test_reviewed_placement_authority, test_sprint4_failure_contracts, test_reviewed_authorizations, test_result_gate, test_verification_contracts, test_auto_reference_off_golden, test_auto_reference_a9, test_config, test_correction_gate, test_observation_verify, test_visual_verifier, test_visual_composition, test_correction_pipeline, test_correction_pipeline_validation, test_correction_jobs, test_correction_jobs_api, test_evidence_hash_scopes, test_images_edit_served_evidence (all under tests/unit, .py). The 27-file command is retained in manual-commands.json. Including semantic/structural, terminal guards and 6 consumer cases, 1415 distinct affected test cases pass; one host link case skipped. Overlapping reruns/copy/mutant cases are not added to this count.

Exploratory harness issues: an asserted patch anchor named a nonexistent manifest entry; no source was changed before correcting it to the inspected gpu_lease.py entry. A mistakenly launched unfixed hash run was interrupted and superseded by the corrected 81-pass run. A validation-helper import hit its unguarded CLI branch before any test started; fixed __main__ guard, then baseline/mutations passed. No worker crash, access violation or application dialog occurred or was retried away. No new external API, install, GPU/model/provider/network call was used.

### Self-review coverage / limits
| Dimension | Result |
|---|---|
| Correctness and scope authorization | Original gates + structural allowlist, durable binding and both permission flags tested; no automatic-mode/admission change |
| Edge/failure/grammar/configuration | All audit rows and sibling classes above tested; known hard failures retain non-pass; enum/strict-type/overflow coverage |
| Evidence/security | Source/candidate/trust/registry/report/raw-byte binding; complete imported implementation manifest closure fixed; no credentials inspected or history rebound |
| Lifecycle/platform | New status is terminal; revocation remains transactional; no new process lifecycle implementation; test cleanup completes; Windows CPU only |
| Tests/docs | Properties, copied baseline, 15 mutants; original 10 revalidated without timer; owning note/index and handoff current |
| Git/release | Unstaged changes only, no publication; independent review/live qualification pending |

### not_run
- Full suite / CI: prohibited in worktree; PM freeze/batch/CI owns it.
- Linux execution, GPU/H200, model inference, real provider/cloud/network, structural detection quality, E2E false-pass calibration and performance: outside authorization; Linux mypy is static evidence only.
- Fresh independent reviews: PM owns dispatch; this is implementer self-review.
- Windows directory-link case test_correction_jobs.py:172: skipped by the host because directory links are unavailable.
- Old broad strict existing-test mypy: not rerun; the earlier 631 inherited test/helper typing errors are not acceptance evidence. Configured full source and the two task test files pass separately.
- Extra mutants, unchanged successful mutation replays and the old timer-based command variants: not_run; unnecessary/prohibited. All ten prior gate mutants were rerun only because the timer invalidated their earlier run provenance.
- Historical/live evidence requalification: not_run; changed source/profile hash identities require the PM's fresh authorized qualification, never a rewrite of runs evidence.

Lesson: the a1 module addition reached five hash scopes through lazy imports, but was omitted from their manifests. Run closure equality whenever an admission/gate module is introduced; inspect all owner/inherited tuples before handoff. The existing hash-scope tests are the tracked regression, including drop/add controls.

Cleanup and final scoped Git checks are appended after report verification. Setup needs: no dependency changes; existing configured verifier must emit the typed global comparison, otherwise bound global jobs remain unverified. Automatic-mode qualification and default selection remain separate.


### Continuation cleanup / final Git
Removed continuation-owned basetemps, source copies, caches and one-use writer scripts: 218,376,609 bytes reclaimed, no reparse path followed. Retained only the cited small reports, command arrays and replay/cleanup scripts; details in .tmp/semantic-default-continuation/cleanup.json. Earlier small a1 reports stay as superseded history. All owned tool sessions/test commands completed; no server or detached process was started.

Final scoped Git inventory: branch r3-semantic-default-20261009, HEAD e82c1b25a43022d557a5a71fb08fb564682053d1; unstaged continuation delta only, no commit/push. Four evidence-manifest files, test_global_structure.py, owning note/index, implementation-notes.md and the task handoff changed. Configuration profiles, historical runs, PM-owned files, AGENTS.md/CLAUDE.md and gate BASE pins are unchanged by this continuation. Final static/diff checks: .tmp/semantic-default-continuation/final-static.txt.
