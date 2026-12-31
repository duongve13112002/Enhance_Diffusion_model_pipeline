> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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


## a2

### Task brief / Configuration impact

- Role: implementer; user-assigned Sol/high, high-risk authorization/evidence. No delegation or skill applied.
- Objective: F1-F6 and D1 class fixes, durable regressions, complete audit, copied mutants and scoped static checks.
- Current status: BLOCKED before runtime edits under F4's explicit stop-on-undetermined-cell instruction.
- Already done: read both a1 reviews, handoff, task template and lessons digest; inspected admission, pause order, structural overrides and terminal consumers.
- Configuration impact: project policy.preservation_mode into runtime settings; resolve omitted requests from deployment and honor either explicit request value (208); record effective mode/source in job/result. Profiles/digest pins unchanged. No new setting selected. No runtime edit made.
- Constraints: supplied brief/footer; no Git writes, PM-owned edits, credential inspection, installs, provider/network/model/GPU calls, full suite or faulthandler timers.

### Research evidence

Raw reads at HEAD fd49458acf2c48ae9e2942502197452d9fcc6f70; a1 reviewed commit 34f51eb. Source-verified evidence only. Source paths below are under src/image_correction/.

| Question | Source / finding |
|---|---|
| Policy projection | correction_runtime.py:1509-1535,1651-1659: execution budgets and cloud/pose/layout/global/placement/same-size project and bound admission; preservation does not. contracts.py:75-105: paste/reinsertion fixed false; partial-result/reference-count not in this projection. |
| Omission/binding | contracts.py:83; correction_runtime.py:356-438; config.py:6866-6874: source semantic default serializes before storage; loader already requires profile key. Resolve omission before durable binding. |
| Pauses | candidate_coordinator.py:699-721,756-775,1010-1030: unverified terminal precedes relation and durable ADD/placement-child final-count pauses. |
| Durable global authority | candidate_coordinator.py:1032-1059,1153-1265: stored plan, registry, semantic policy, route eligibility and fresh gate replay bind acceptance. Unreadable-plan verdict is fail-closed. |
| Vacuity/reasons | structural_verification.py:53-81; result_gate.py:143-155,202-317: empty rows reach unchanged; overrides drop reasons; unchanged retains base review while missing structure completes when technical passed. |
| Decision 202 | .tmp/pm-input/DECISIONS_INDEX-main.md ends at 200. .tmp/pm-input/REQUIREMENTS.md:84,148,151 records R-072 'the job never waits for a reviewer', R-160/202a 'unverifiable results return completed_unverified, never passed', and future automatic ADD handling. Current brief explicitly preserves 148. |
| Missing mode context | result_gate.py:48-65,110-155; candidate_coordinator.py:699-701,1251-1265: gate has no review mode; coordinator applies mode later and replays same gate. |
| Terminal allowlists | correction_jobs.py:171-190,473-489,1184,1241-1248: terminal/edge/revocation include new state, placement proof omits it. wp8_contracts.py:1460-1480 omits terminal/outcome; wp8_live.py:1305,2272 consume those. candidate_coordinator.py:1625 and correction_pipeline.py:1741 include result status. |
| Other COMPLETED sites | correction_jobs.py:441,488; correction_runtime.py:1152; candidate_coordinator.py:784,917: no-op/human/transition paths require specific sweep. orchestration, editor, scheduler, sprint4 evaluation and call-ledger states are separate protocols. |
| Reviewer mutants | .tmp/review-claude/mutants.json and run_mutants.py:25-41: three a1 survivors delete semantic binding, unreadable-plan refusal and production/evaluation eligibility. No a2 replay. |

### F4 table / required decision

B = ordered base reasons; B+S = ordered deduplication with structural reason. Research table only, not approved implementation.

| Base / technical outcome | UNCHANGED | CHANGED | UNVERIFIED | Decision basis |
|---|---|---|---|---|
| PASSED / PASSED | PASSED, B | NOT_COMPLETED, B+S | COMPLETED_UNVERIFIED, B+S, subject to durable automatic gates | 153b verified target/structure; 191/202a never pass unverifiable evidence. |
| NEEDS_REVIEW / PASSED | UNRESOLVED: review or automatic unverified completion, B | NOT_COMPLETED, B+S | UNRESOLVED: review or automatic unverified completion, B+S | 202a describes automatic outcome; gate has no mode. Retaining review only for unchanged violates supplied monotonicity rule. |
| NEEDS_REVIEW / NEEDS_REVIEW | UNRESOLVED | UNRESOLVED | UNRESOLVED | Current wrapper retains technical review. Brief forbids relaxed verification gates; 202a does not define acceptable unresolved technical evidence here. |
| NOT_COMPLETED | NOT_COMPLETED, B | NOT_COMPLETED, B | NOT_COMPLETED, B | Preserve known failure under 153b and unchanged verification gates. |
| FAILED | FAILED, B | FAILED, B | FAILED, B | Preserve execution/schema/provenance/technical failure; 191 and unchanged gates. |
| UNSUPPORTED | UNSUPPORTED, B | UNSUPPORTED, B | UNSUPPORTED, B | Selected mode cannot relax capability/verification gates (brief). |

Base COMPLETED_UNVERIFIED is unreachable in _apply_result_gate. Non-ready execution has no technical report and bypasses structural wrapper.

Question: with base NEEDS_REVIEW and passed technical checks (mandatory unverifiable, verifier uncertainty, etc.), should unchanged and missing structure both yield COMPLETED_UNVERIFIED only in automatic mode, with mode propagated through pipeline and durable gate replay; or retain NEEDS_REVIEW for both here and defer conversion to R3-AUTO-MODE? Must unresolved technical checks remain nonterminal at this boundary?

### Configuration audit / checks / handoff

No runtime/configuration/test/prompt edits or changed operational literals. All F1-F6/D1 remain.

| Planned behavior | Configuration/validation/profile | Required tests | Class |
|---|---|---|---|
| preservation_mode | policy -> runtime admission; required key already validated; dev/H200 unchanged | not_run: omitted and explicit both ways, mode/source record, missing key | configurable |
| Pause/inventory/reasons/terminal/proof/eligibility | existing policy/internal contracts; F4 context undecided | not_run: real mixed plan, vacuity/property, base reasons/table cells, WP8/proof, three conjuncts | safety-bound predicates; protocol-bound states/reasons |

- Tests, copied baseline, reviewer three/new mutants, Ruff format/check and mypy: not_run; stopped before edits under F4. No format-check output claimed.
- Full suite/CI/Linux/GPU/H200/provider/model/live structural qualification/prompt measurement: not_run; prohibited or out of scope/PM-owned.
- Git: r3-semantic-default-20261009, HEAD fd49458acf2c48ae9e2942502197452d9fcc6f70. Initial scoped src/tests/prompts/task status clean. No Git writes/commit/push.
- Cleanup: no scratch or subprocess/server/test runner started; zero bytes reclaimed, nothing owned running.
- Current status: BLOCKED, not PASS/READY.
- What was already done: reviews/source research and configuration impact before runtime edits.
- What next agent must do: obtain F4 table/mode-context decision, implement every supplied fix, complete audit and targeted checks/copied mutations.
- What must not be repeated: infer status semantics or expand AUTO-MODE silently; claim a2 fixes/tests; change PM files/history or run broad/timer checks.

### a2 continuation task brief (AGENT_TASK_TEMPLATE)
- Task name / role: R3-SEMANTIC-DEFAULT a2 / implementer.
- Difficulty / model / effort: high-risk; user-assigned fresh Sol/high; no subagents or skills.
- Objective / scope / output: F1-F6 and D1 in admission, durable jobs/results, coordinator, structural gate, WP8 and affected tests; complete audit and handoff.
- Current status: IMPLEMENTING. Earlier BLOCKED checkpoint is superseded by the PM answer in this brief.
- Already done / Research required before code: reuse the a2 Research evidence above; PM answered F4. No repeated research or new external API.
- Acceptance: request override both ways and durable mode/source; all pauses first; non-vacuous structure; ordered complete reasons; approved table cells; terminal/proof consumers; reviewer mutants killed.
- Constraints / security / must not repeat: supplied brief/footer; no PM files or Git writes, secrets/network/model/GPU/full suite/timers; do not broaden AUTO-MODE.
- Configuration impact (before edits): required policy.preservation_mode -> CorrectionRuntimeSettings -> admission before binding/storage. Explicit request value retained; omitted uses deployment. Job/result record effective mode/source. Additive nullable durable metadata preserves legacy records without inferred defaults. No profile bytes/digests or other settings change; no model/provider/device/resource/batch/inference/deadline/path/lifecycle change.
- Plan: resolve/store policy; fix gate/vacuity; move pauses before conversion; terminal consumers; tracked table/conjunct/sibling tests, copied mutants, scoped Ruff/mypy, audit/cleanup.

### Approved F4 table (supersedes the question table)
B = ordered base reasons; B+S = append structural reason, deduplicate in order. Mode-free gate. Each cell has a tracked parameterized test.

| Base / technical | UNCHANGED | CHANGED | UNVERIFIED | Decision text / basis |
|---|---|---|---|---|
| PASSED / PASSED | PASSED, B | NOT_COMPLETED, B+S | NEEDS_REVIEW, B+S | 153b confirmed target and non-vacuous structure; 191/202 never pass unverifiable; PM answer 1. |
| NEEDS_REVIEW / PASSED | NEEDS_REVIEW, B | NOT_COMPLETED, B+S | NEEDS_REVIEW, B+S | PM answer 1: every unproven combination emits review with all reasons; CHANGED gives not completed. |
| NEEDS_REVIEW / NEEDS_REVIEW | NEEDS_REVIEW, B | NEEDS_REVIEW, B+S | NEEDS_REVIEW, B+S | PM answer 3: technical review stays nonterminal in both modes, B+S. |
| NOT_COMPLETED | NOT_COMPLETED, B | NOT_COMPLETED, B | NOT_COMPLETED, B | PM answer 1: keep known rejection/B; unchanged 153b failure gates. |
| FAILED | FAILED, B | FAILED, B | FAILED, B | PM answer 1: keep failure/B; 191 never promote failed evidence. |
| UNSUPPORTED | UNSUPPORTED, B | UNSUPPORTED, B | UNSUPPORTED, B | PM answer 1: keep unsupported/B; mode cannot relax capability gates. |

Coordinator: relation/148 pauses run first in BOTH modes. Production-eligible/non-evaluation global NEEDS_REVIEW with technical PASSED and identical durable gate replay -> COMPLETED_UNVERIFIED only in automatic mode, retaining all reasons in the immutable candidate report. Review mode and technical NEEDS_REVIEW stay NEEDS_REVIEW. PM answers 2-3 scope 202a/R-072 'the job never waits for a reviewer' and R-160 'unverifiable results return completed_unverified, never passed'. 202d deferred. Weaker evidence cannot pass or become more final than stronger evidence in the same mode.

### F4 durable-mode projection (before this delta)
Source detail: a1 applied `_settings.review_mode`; no durable job mode existed (recorded Research evidence: Missing mode context). To implement the PM's explicit durable-mode requirement, schema 9 also records the existing `correction.review.mode` choice at ordinary submission. The coordinator consumes it; nullable legacy records preserve a1's existing configured-mode behavior. This is projection of an existing validated/profiled setting, not a new setting or default. Job ETags/idempotency bind it. Placement children inherit the exact parent policy provenance and mode (their contract preserves exact parent intent); no old record is rebound. Tests cover both disagreement directions between recorded and current mode, invalid mode, ordinary submission and placement inheritance. Configuration impact: this existing mode's immutable projection is added; profile bytes/digests unchanged.

### a2 completion / Configuration audit
Result: **PASS for implemented CPU/source behavior; READY for fresh independent review.** Full changed-file strict mypy is **FAIL on 154 inherited test diagnostics**, with **zero new diagnostics**, runtime errors or new-test errors against the same-scope HEAD baseline (161 diagnostics). This is a recorded residual, not a clean full-test-typing claim. All F1-F6 and D1 are implemented. No deployment/live qualification claimed.

Research supplement: reuse the a2 raw/source-verified table above. PM F4 answer is the authoritative documented decision for the approved table. Installed Pydantic 2.13.5 `BaseModel.model_fields_set` identifies explicitly supplied fields, and `model_copy(update=...)` adds update keys to that set; raw installed `pydantic/main.py` inspected and the behavior exercised by both wire schemas. SQLite 3.49.1 additive schema migration is exercised by the schema-8 regression. Evidence: `.tmp/semantic-default-a2/library-evidence.txt`; no new library or external API dependency.

| Operational value / behavior | Configuration / validation | Profile / example | Override or refusal test | Literal class |
|---|---|---|---|---|
| Effective preservation mode | `policy.preservation_mode` -> `CorrectionRuntimeSettings.preservation_mode` -> submit, before request digest/reference binding; required enum, no runtime default | dev/H200 remain explicit semantic; pixel_exact selectable; profiles unchanged | `test_a2_preservation_admission_controls_execution_and_records_source`: omission + explicit directions, both profile values and schemas; actual pixel gate effect; `test_profile_overrides_propagate_to_selected_route`; existing missing-key/schema tests | configurable |
| Mode provenance | immutable job columns, request bytes and result/API metadata; paired enums, ETag and idempotency binding; recovery checks the stored policy agrees | derived from the explicit request or existing deployment default, no setting/default added | admission/recovery/idempotence case above; `test_a2_result_records_durable_preservation_choice`; invalid/unpaired provenance and runtime mode refusal cases | protocol-bound |
| Frozen review mode | existing `correction.review.mode` -> coordinator property -> job at admission; validated enum and ETag/idempotency; consumed from job in candidate run | existing dev/H200 policy_selectable unchanged; legacy null uses unchanged a1 configured behavior | `test_a2_recorded_review_mode_controls_completion` both mismatch directions; invalid recorded mode; admission records configured mode | configurable |
| Legacy/storage projection | schema 9, accepts/migrates schemas 4-8; new columns nullable without historical inference; no old request, artifact or ETag rewrite; placement child inherits exact parent choices | no profile/storage-path change | `test_a2_schema_eight_migrates_without_rebinding_historical_job`; existing schema/token/unknown-version tests; `test_a2_placement_inherits_exact_parent_choices` | protocol-bound |
| Existing permission bounds | cloud/pose/layout/global/placement/same-size/budgets unchanged; mode resolution updates only preservation | existing profiles, source global false; required global key unchanged | affected runtime policy-refusal tests and existing global permission tests | safety-bound |
| Relation / decision-148 pause | both modes, before every new completion branch; all-global raw exception restored for unverified evidence | no new setting or permission | `test_a2_real_stored_mixed_global_add_and_relation_pause_first`: complete validated GL+ADD payload in real store, actual predicates, global-only ordinary control; relation double labelled; M5 killed after strengthening | safety-bound |
| Non-vacuous structure | empty objects -> inventory_empty; identity passed without any source entity row -> protected_entities_missing; existing completeness/count/identity/layout gates retained | no relaxed gate or tolerance | vacuity tests; updated structural property oracle; independent conjunct/count/invalid-evidence cases | safety-bound |
| F4 status/reasons | approved mode-free table; B or ordered deduplicated B+S; coordinator converts only production-eligible/non-evaluation global review with technical PASSED after identical durable replay | no automatic-default or technical-review conversion added | every `test_a2_gate_table` cell; every base review reason; `test_a2_coordinator_table_both_modes`; eligibility refusals; existing forged-gate/durable R8 cases | safety-bound predicates; protocol-bound statuses/reason tags |
| Terminal consumers / proof | WP8 terminal/stable allowlists include completed_unverified and map to REVIEW; both placement completion states require existing bound proof | no new completion permission | WP8 nonpass test; both placement completion proofs, corrupt real lineage read, allowed CANDIDATE_RUNNING transition; M8 killed | safety-bound proof; protocol-bound state map |
| Fail-closed authority conjuncts | semantic policy, malformed/unreadable stored plan, eligibility before conversion | existing configured global flag/route policy | semantic refusal isolates other conjuncts with labelled registry-read double; five unreadable plan forms; production/evaluation cases; reviewer M1-M3 all killed | safety-bound |
| D1 registry | V02 local / V03 global applicability | requested registry correction only | active identifiers matched to code; both protocol tests remain green | protocol-bound |

Unchanged inventory: model family/variant/task/format, provider/artifact/endpoint, topology/device/dtype/RAM/VRAM, workers/concurrency/batch, geometry/steps/guidance/strength/seed, retries/deadlines, cache/temp/output deployment directories and service lifecycle. No new setting. Profile bytes and digest pins unchanged: dev old=new `0bbde077bb9f1f9b4322ab2f30a64c3185ee0143510af53586dd615b4ecd93fc`; H200 old=new `49678ab2a1335ca5945ebdb36e6b6f3d7cd000a2d42af7c44d4c657c298fc1c5`. Goldens pass; no historical evidence or BASE pins edited.

Literal inventory: user-selected semantic/pixel_exact/review-mode domains are configurable; omission-source tags, JSON keys, schema 9/prior 8, status/reason names and legacy-null representation are protocol-bound. Exact gate predicates, nonempty/source-positive inventory, count equality, pause ordering, all-global/semantic eligibility and bound proof are safety-bound. Unchanged frozen hashes are artifact-bound; fixtures, dummy reports, counts and mutation substitutions are test-only. No retained defect literal or hidden deployment default. Literal categories in the combined audit row distinguish predicates from serialized labels, not a dual classification of one occurrence.

### Terminal-state sibling sweep
- `correction_jobs.py`: terminal property and CANDIDATE_RUNNING/revocation sets already included unverified; placement proof now includes both. PLANNING -> COMPLETED is the no-op-specific edge; AWAITING_CANDIDATE_REVIEW -> COMPLETED is the attested human acceptance edge and remains specific.
- `candidate_coordinator.py`: reviewable result set already included unverified; ordinary automatic/human completion sites remain specific; new conversion is after relation/count pauses and gate replay.
- `correction_runtime.py`: planning no-op completion remains specific. `correction_pipeline.py`: final-status mapping already includes unverified.
- `wp8_contracts.py`: terminal/state outcomes fixed; `wp8_live.py` consumes exported stable/terminal sets. WP8 report/evaluation/live outcome comparisons concern accepted/rejected outcomes; unverified maps REVIEW and is never accepted.
- Orchestration `JobState`, editor results, scheduler, Sprint4 evaluation and call-ledger COMPLETED values are independent protocols, not durable correction-job allowlists. Full named-match inventory: `.tmp/semantic-default-a2/terminal-sweep.txt`.

### Checks / exact commands
All CPU unit/contract tests, with labelled image/registry/route doubles and real stores where stated. Canonical Python 3.12.10, pip 25.0.1, Pydantic 2.13.5. No installs/network/provider/model/GPU calls. Every pytest serial `-n 0`, direct under the sandbox shared-lock exception; no timer/watchdog/faulthandler_timeout. Worktree and copied import origins asserted; PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, exact forward-slash src PYTHONPATH/pythonpath; owned TEMP/TMP/basetemps. Exact argv, origin, cwd and exit codes are in `.tmp/semantic-default-a2/commands.jsonl` and the retained check scripts. Each test command uses the absolute canonical interpreter, `-B -X faulthandler -m pytest -q -n 0 -p no:cacheprovider -o pythonpath=<absolute selected src> --basetemp=<owned task/copy path>` plus its recorded selection.

| Check | Result / report under `.tmp/semantic-default-a2/` |
|---|---|
| Initial/new regressions | Fixture failures (schema-06 missing prompt evidence, reused helper automatic-only expectation, impossible production+evaluation route, corrupted proposal before proof boundary) diagnosed; corrected inputs/allowed transition. 232 passed + one obsolete sum-reason assertion failed; assertion fixed, focused replacement passed. `initial.txt`, `new-tests.txt`, `coordinator-tests.txt`, `remaining-tests.txt`, `new-final.txt` are exploratory, not complete acceptance runs. |
| Affected selection before durable-mode extension | 630 passed, 1 skipped; `affected.txt` |
| Final mode/store/API/runtime/candidate/placement/semantic/composite/golden selection | 620 passed, 1 skipped in 181.93s; `final-mode-affected.txt` |
| Copied-source baseline | 240 passed in 67.38s; `copied-baseline.txt` |
| Stronger complete mixed plan + negative-type fixture delta | 20 passed; `stronger-mixed.txt`; copied mixed delta 4 passed, `copied-mixed-final.txt` |
| Mutants | Reviewer M1 semantic, M2 unreadable plan, M3 route eligibility; new M4 profile default, M5 count pause, M6 vacuity, M7 reason loss, M8 completion proof, M9 frozen mode: **9/9 killed at intended assertions**. `mutants.json` and corresponding named reports. Only M5 replayed after strengthening its tracked plan fixture; killed again, `a2-M5-count-pause-strong.txt`. |
| Ruff | Final checks pass; exact full format-check output `16 files already formatted`; subsequent corrected deltas: `3 files already formatted`, `1 file already formatted`, `2 files already formatted`. `ruff-format-check.txt`, `ruff-final-format.txt`, `ruff-fixture-format-check.txt`, `ruff-self-review-format-check.txt`; matching final check reports say `All checks passed!`. Initial import-order/SQL line-length findings fixed. |
| Mypy changed 16 files | Initial 164 diagnostics included new test/fixture typing issues; fixed. Final **154 inherited test diagnostics in four existing test files**, zero new diagnostics or runtime/new-test errors against identical-scope HEAD baseline **161**. `mypy-final-comparable.txt`, `mypy-head-comparable.txt`, `typing-residual.json`; new test separately `Success: no issues found in 1 source file`, `mypy-new-final.txt`. No clean broad-test-mypy claim. |
| Invalid attribution probes | First four-target baseline and solo-fixture diagnostic comparison changed type visibility, so not acceptance/attribution evidence; replaced by equal sixteen-target/options baseline. No behavioral tests rerun for this correction. |

Do not sum overlapping counts. Static reruns covered actual fixes or invalid baseline attribution, not unchanged acceptance checks. Guarded authoring scripts encountered non-unique anchors in partially applied edits; resumed only unexecuted tails, inspected final diff. Prevention: scope anchors to owning class/function and stop the shell on helper failure; match static baseline target/options exactly. No native crash/hang/access violation was ignored or retried.

### Self-review / not_run / handoff
| Dimension | Result |
|---|---|
| Correctness / authorization / evidence | All requested gates and table cells tracked; mode resolved before durable binding, permission fields retained; pauses first; fresh global decision identical; no automatic technical-review conversion. |
| Edge / failure / sibling classes | Both schemas/modes/override directions, complete mixed plan vs ordinary global control, empty/candidate-only inventory, malformed/duplicate stored data, eligibility, base reasons and proof states covered. |
| Configuration / literals | Row-by-row audit above; no ignored/new deployment choice, no profile edits; nullable legacy projection preserves history. |
| Security / lifecycle / platform | No credential inspection, Git writes or historical changes; no server started; bounded serial CPU commands complete. No lifecycle implementation change. |
| Tests / documentation | Nine killed mutants; labelled doubles vs real storage; exact format output and inherited typing residual disclosed; requested D1 registry updated. Other acceptance docs deferred to PM. |
| Release | CPU/source implementation ready for independent review; release/model/quality qualification not established. |

- not_run: full suite/CI (PM freeze/batch owns); Linux execution, GPU/H200, live VLM/editor/provider/cloud/network, structural-verifier quality qualification, image quality/false-pass calibration/performance, prompt-size measurement (unauthorized/out of scope).
- not_run: fresh independent high-risk reviews (PM dispatch); unrelated/unchanged old mutants and additional probes (no new target/need). Windows directory-link case skipped by host, not inferred.
- Residual: inherited strict typing in `test_candidate_coordinator`, `test_correction_runtime`, `test_composite_pipeline`, `test_correction_jobs`; 154 diagnostics proven inherited by equal-scope comparison. General AUTO-MODE technical-unresolved conversion, 202d ADD/HTML behavior, default mode and structural qualification remain PM-owned/out of scope.
- Setup: no dependency/profile change; opening a schema-4..8 store performs the additive schema-9 migration; legacy metadata stays null. Candidate FINAL_REPORT retains the original mode-free gate decision and every reason for replay; durable job receipt carries converted completed_unverified status.
- **Current status:** REVIEWING / READY for fresh review, not release. Full strict existing-test typing remains FAIL as recorded.
- **What was already done:** F1-F6/D1, approved table, audit, affected/copy tests, mutations/static checks and self-review.
- **What the next agent must do:** PM obtains delta reviews, triages the typing residual, updates acceptance docs, coordinates integration and authorized qualification.
- **What must not be repeated:** research, unrelated broad tests/mutants, historical evidence/pin rebinding, PM-file/Git writes, timer commands, or conversion of technical review/ADD pauses beyond this brief.

Cleanup and final scoped Git/source manifest follow below.

### a2 cleanup / final Git
Removed agent-owned basetemps, copied source, Hypothesis/mypy scratch caches and one-use authoring scripts without following reparse paths: **448709837 bytes reclaimed**. Only small cited reports, command arrays and replay/check scripts remain under .tmp/semantic-default-a2; details in cleanup.json. Pre-existing project Ruff/Hypothesis cache trees date to 2026-10-08 and are retained as unowned trees. All owned tool/test processes completed; no server or detached process started.

Final branch: r3-semantic-default-20261009; HEAD fd49458acf2c48ae9e2942502197452d9fcc6f70; changes unstaged/uncommitted, no Git writes/commit/push. Final scope: eight runtime modules, eight test/fixture modules, requested prompt registry and this task file. PM files, configuration profiles, historical runs, AGENTS/CLAUDE and BASE pins unchanged. final-static.txt and source-manifest.json bind the final scoped files. Ready for fresh independent review; live/release qualification and inherited test typing remain explicitly limited above.
