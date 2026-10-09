# R3-A3-MULTIPASS a1

## Task brief

- **Task name:** R3-A3-MULTIPASS a1.
- **Responsible role:** implementation agent under PM delegation.
- **Task difficulty and assigned model:** high-risk evidence/preservation; Codex session, brief requests Sol/high (no independent model probe performed).
- **Reasoning effort and reason:** high requested; exact authority, source and evidence boundaries.
- **Preloaded skills:** repository config-audit and handoff-report, read directly.
- **Objective:** decision 199(a-c), optional object-level reference passes; no automatic-mode change.
- **Current status:** REVIEWING (author CPU/source work complete; inherited golden failure needs PM triage).
- **What was already done:** read lessons digest, supplied pre-mortem, decisions 190/192/196/199, repository entry docs and selected execution path at base 1173d30.
- **Scope and affected files:** reference planner/execution, support assembly, correction pipeline/composition, Images Edit/Gemini route seams, configuration/profiles, directly affected CPU tests.
- **Expected output:** bounded pass execution, tracked attack table/property tests, 5-10 targeted mutants and static checks; this handoff.
- **Acceptance criteria:** user brief; disabled bytes unchanged; original-source preservation; verified intermediates and whole request; mandatory reference closure and per-object overflow refusal/subset policy.
- **Constraints and security cautions:** no installs/network/providers/models/GPU; no Git writes; no PM-owned live files; only owned scratch; CPU doubles explicitly labelled.
- **What must not be repeated:** full suite, old GPU qualification, in-place mutants, credentials inspection, treating schema validity as quality.

### Research required before code

Trace route-cap ADD refusal, candidate/provenance production, original-source preservation, gated loop seam, rights/leases at transport.

### Configuration impact

Required `CorrectionReferenceMultipassSettings` under `correction.references.multipass`: `enabled`, `max_passes`, `object_overflow_policy`, `pass_timeout_seconds`. Existing references block owns allocation bounds; every tracked correction profile declares all four with `enabled: false`. Missing keys refuse. Runtime cross-validation reserves support/cleanup and fits maximum passes plus final verification inside candidate/job deadlines. No new model/provider/path/device/resource/concurrency/inference/lifecycle settings: existing routes, bounds and cleanup remain authoritative. Test factories and resolved-profile doubles require explicit fields. Ignored live profiles are PM-owned and must add the same block before use.

### Plan and fail-closed invariant

Plan from exact reviewed ADD/entity/reference bindings. Keep full-plan placement/support admission before deriving per-object requests. Every pass edits the previous verified output, verifies preservation against the original image, and stops on any non-passed intermediate. Revalidate authority at each dispatch. Retain each raw candidate and hash-bind ordered sources, outputs and reference manifests. Final verification covers the complete original request. Disabled mode follows the existing path and excludes inert settings from identity.

PM decisions pending user review (brief-supplied): halt on unverified intermediate; deterministic composite uses original outside cumulative approved mask union with zero mismatch; one job-level extra-VLM budget shared by all passes.

## Completion report

### Process incident (PM P1, 2026-10-09)

The interrupted direct run used `python -B -m pytest -o pythonpath=<worktree>/src -o faulthandler_timeout=60 --basetemp=<scratch>/pytest-whole-direct tests/unit/test_reference_multipass.py tests/unit/test_reference_pass_execution.py -vv --tb=short`. PM observed a child started 07:19:44 crash with a Windows Application Error referencing `0x000000010000006F`, and cancelled the run. This is failed process/safety evidence, not a passing check. The timer option was my mistake; no subsequent command uses it. Never use `faulthandler_timeout`, `dump_traceback_later`, or repeating traceback timers; enable diagnostics only with `-X faulthandler`/`faulthandler.enable()`, and use ordinary test/transport deadlines.

The interrupted basetemp contained only `test_later_pass_rechecks_real_0`, identifying `test_later_pass_rechecks_real_reference_horizon_and_lease_material` as the active test. Inspected `Stored`, `attested_addition_store`, bundle construction and SQLite driver contain no child spawn; attribution to a test-owned native worker is unproven (the Windows venv launcher itself has a child interpreter). The cancelled tool session was already closed; a psutil scan of exact-worktree Python processes excluding the diagnostic process and its ancestors found none. Other worktrees' processes were not stopped.

Isolated reproduction: canonical interpreter `-B -X faulthandler -m pytest -o pythonpath=<worktree>/src -o cache_dir=.tmp/multipass/pytest-cache --basetemp=<scratch>/pytest-incident tests/unit/test_reference_pass_execution.py::test_later_pass_rechecks_real_reference_horizon_and_lease_material -vv --tb=short`: **1 passed in 20.19s**, no crash or native traceback. Python 3.12.10 / pytest 9.1.1. The timer-free test did not reproduce the crash; the PM's timer diagnosis remains PM evidence, not an independently established CPython root cause.

- **Work completed:** `reference_multipass.py` plans exact ADD/entity partitions; `reference_pass_execution.py` runs them through existing assembly, registry, transport and result gates. Both Images Edit and Gemini routes use the seam. Pipeline/composition preserve the original verification baseline, cumulative masks, raw outputs and ordered evidence; coordinator persists every intermediate before further work. VLM transports receive remaining deadlines. Four required configuration fields appear disabled in ten profiles; two new test modules cover planning, execution and configuration.
- **Result and evidence:** unit/mock_contract and static evidence only; see checks below. New behavior is covered, nine mutants killed. Existing off-mode A3/golden selection passes. One unrelated v2 pin fails identically at base and current: **acceptance remains pending PM triage**, not a clean all-golden claim.
- **Important changes and reasons:** settings belong under existing `correction.references`, which owns per-route allocation bounds. One object per pass avoids guessing a grouping policy. Unknown strength is conservatively mandatory; only exclusively SHOULD_GUIDE/CONTEXT_ONLY bindings are eligible for optional omission. Legacy automatic evidence without a bound remaining-call counter refuses enabled overflow. Final visual verification sees all retained references in one call; final identity checks share the same budget. A whole-verification carrier admission preserves exact editor allocation scope.
- **Problems, risks and remaining work:** independent high-risk review/acceptance is PM-owned. Source-resized multi-pass ADD is explicitly unsupported (`multipass_resize_unqualified`), retaining the existing F4 source-canvas restriction. Existing automatic synthesis still publishes one absent-object ADD; this change consumes an already reviewed multi-object plan and does not widen synthesis/placement approval. Live endpoint/quality/performance qualification is not_run. Source changes invalidate old served/placement implementation evidence; no historical artifact was rebound. Public docs/notes are deferred to acceptance under lean-delivery section 13; configuration and comments are current.

### Research evidence

| Question | Source at 1173d30 | Read | Finding | Class |
|---|---|---|---|---|
| Route cap / ADD refusal | auto_references.py:398-418,509-510; auto_reference_execution.py:110-118; support_assembly.py:1435-1456 | raw | Allocator records cap drops; inherited ADD refuses any allocation drop; support rejects excess inputs. | source-verified |
| Candidates / provenance | correction_pipeline.py:873-1038; editor_contracts.py:729; openai_images_correction_route.py:570-607 | raw | Compiled request, raw EditorResult and reference manifest retained; technical digest mismatch refuses. | source-verified |
| Preservation | correction_pipeline.py:1047-1090,1463-1503; visual_composition.py:531-542,610-611 | raw | Technical and visual reports require the reviewed source; composite final separately binds raw. | source-verified |
| Loop seam | correction_composition.py:405-515; support_assembly.py:695-731; correction_pipeline.py:661-795 | raw | Full reviewed-plan support/placement gate precedes exact route runner; pass derivation must retain that authority. | source-verified |
| Rights / lease | auto_reference_execution.py:94-109,204-220; reviewed_authorizations.py:885-949; openai_images_correction_route.py:345-378,454-455 | raw | Horizon refuses expiring rights; registry scopes exact allocated references; transport revalidates job/destination and dispatch lease. | source-verified |
| Mandatory semantics | references.py:151-157,372-407 | raw | MUST_MATCH / MUST_NOT_MATCH are mandatory constraints; only SHOULD_GUIDE/CONTEXT_ONLY may be omitted under the alternative policy. | source-verified |
| Current gated seam | support_assembly.py:505-516; reference_pass_execution.py:39,182; correction_pipeline.py:367,953,1441 | raw | Full original admission precedes scoped derivation; every pass and whole check bind original preservation; hash chain refuses altered references/source. | source-verified |
| Evidence persistence | reference_pass_execution.py:309; candidate_coordinator.py:1700; reviewed_authorizations.py:951 | raw | Raw/comp/mask and byte-free summaries persist before next dispatch; final carriers must have the same current authority/material and do not expand editor inputs. | source-verified |
| Deadline APIs | qwen_client.py:727; visual_verifier.py:395-435; Python 3.12.10 asyncio.wait_for signature `(fut, timeout)` | raw installed source / signature | Existing synchronous timeout and asynchronous wait bound are clamped to remaining candidate/pass time; no provider test. | source-verified |
| Model validation / pixels | installed Pydantic 2.13.5; Pillow 12.3.0; existing editor_contracts.py ImagePayload validators / deterministic_composite.py | raw + existing contracts | Required strict fields, reconstruction/hash/header checks and real tiny-image pixel verification exercised by CPU tests. | source-verified / experiment |
| Native watchdog | installed pytest 9.1.1 `_pytest/faulthandler.py:79,91-100` | raw | Positive ini timeout calls dump_traceback_later per test. Removed from all subsequent commands. Isolated no-timer test passes; CPython crash cause itself remains PM-reported. | source-verified / experiment |

### Configuration audit

| Operational value | Path | Validation | Profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| Enabled | correction.references.multipass.enabled | strict bool, required | ten profiles, false | two-object execution; explicit override; missing/invalid settings tests; missing whole block | configurable |
| Pass bound | correction.references.multipass.max_passes | strict 1..64, required; planner revalidates | ten profiles, 2 | max-pass refusal; Hypothesis varying bound; explicit override | configurable |
| Overflow | correction.references.multipass.object_overflow_policy | refuse/subset_non_mandatory, required | ten profiles, refuse | mandatory-last subset; mandatory overflow; default precise refusal; invalid policy | configurable |
| Deadline | correction.references.multipass.pass_timeout_seconds | finite strict float >0 <=7200; support + 2*max_passes*timeout + cleanup <= candidate; existing ordered-candidate/job fit | ten profiles, 60.0 | 1.0 enabled execution; cannot-fit refusal; invalid types/nonfinite; middle timeout; sync transport override | configurable |
| Existing extra-call budget | policy.max_extra_vlm_calls (unchanged contract) | shared monotonic execution counter; failed attempts debit; bound planning remainder; legacy missing counter refuses | existing request policy | shared budget exhaustion/failure; enabled-stage remainder success/failure; construction outside loops | configurable |
| Existing caps / rights / source | references limits; request policy; route capabilities; approved registry authority | min cap per pass; whole candidate rights horizon; fresh use/dispatch; exact original plan before scoping | existing profiles/approval | real later horizon/lease test; carrier/editor scope test; full admission refusal | configurable / safety-bound |
| Preservation / lifecycle | existing per-route preservation, cleanup, candidate/job deadlines | original outside cumulative mask union; zero mismatch; no unverified intermediate compounded; same owned cleanup | existing route profiles | raw drift native refusal/composite restore; cancellation; unknown halt; raw persistence before second call | configurable / safety-bound |

Profiles: `dev`, `linux-h200`, `services/correction.example`, `external-sglang-qwen-image-2-1.example`, both `external-vllm-omni-flux2-klein*.example`, `r1-white-mug-e2e.example`, `r1-c06-three-route-evaluation.example`, `r1-private-flux-evaluation.example`, `r1-gemini-planner-e2e.example`. `test_all_committed_profiles_explicitly_disable_every_multipass_setting` checks all four exact values; the existing profile/reference audit is unchanged. No new model/provider/device/storage/concurrency setting. Ignored deployment profiles require PM-owned updates before enabling.

### Retained literals

| Group in changed paths | Class | Reason |
|---|---|---|
| Four configured values, existing cap/budget/deadline/strategy choices | configurable | Values read from validated profile/policy; disabled profile values are explicit, not source fallbacks. |
| 64 inventory limits; 7200 candidate-envelope bound; enum/role/status labels; `multipass-pass-v1`, pass/whole/identity phases, reason codes, ordered manifest labels | protocol-bound | Existing bounded inventories/candidate schema and additive evidence vocabulary. Numeric bounds are parser/envelope bounds, not selected pass count or duration. |
| Zero outside mismatch; halt unless passed; mandatory closure; exact hash/material/source comparisons; positive capacity; flat chain; debit before transport; one normal identity call; 2*max_passes reservation | safety-bound | Explicit fail-closed invariants and maximum execution/final-check window accounting; operational quantities remain configured. |
| Existing artifact/model pins in qualification inventories | artifact-bound | Unchanged approved identity; only new implementation modules added to hashed closure. No frozen hash replaced. |
| Tiny pixels, fixture IDs/hashes, scripted outcomes, test time windows, Hypothesis generation ranges | test-only | Synthetic bounded fixtures and labelled doubles; no deployment authority or live inference claim. |
| Unclassified/defect literals introduced | defect: none found | Self-review of the changed paths; independent review still required. |

### Tracked pre-mortem table (attempt 1)

All entries are real tracked tests in `tests/unit/test_reference_pass_execution.py` (E) or `test_reference_multipass.py` (P). Pre-mortem names are superseded by these names, not claimed as executed separately. PM corrections override automatic-mode, placement and disjoint-mask proposals.

| Attack class | Tracked test / invariant | Evidence |
|---|---|---|
| Identity/binding pollution | E `test_final_whole_request_identity_count_negation_failure_never_passes`; `test_whole_verification_admits_same_authority_carriers_without_expanding_editor_scope` | final whole report failure refuses; real registry carrier/editor separation |
| Negation/quantity | E `test_whole_request_rechecks_quantity_and_negation` | both global mandatory checks re-enabled at final |
| Preservation/re-encoding | E `test_original_preservation_detects_or_reconstitutes_raw_background_drift` | real pixels; original baseline in native/composite variants |
| Hash chain | E `test_intermediate_source_hash_tamper_fails_closed`; `test_whole_reference_hash_tamper_fails_closed`; happy-chain technical-source tamper assertion | broken bytes, original source and reference manifest refuse |
| Rights/lease expiry | E `test_later_pass_rechecks_real_reference_horizon_and_lease_material` | real SQLite/registry, new handle and full horizon |
| Concurrency/budget | E `test_cancellation_between_passes_stops_before_second_editor`; P shared budget + outside-loop construction; E enabled stage remaining budget variants | no second dispatch; failed calls consume shared extras |
| Middle failure | E `test_middle_timeout_never_returns_completed_partial_edit`; `test_unverifiable_intermediate_halts_chain` | incomplete/unknown chain never passed; raw retained |
| Deterministic composite | E `test_two_object_chain_original_preservation_raw_provenance_and_whole_verification`; raw drift variants | cumulative approved union, original outside and zero mismatch |
| Protocol/platform | E `test_same_canvas_and_encoded_hash_are_required_for_next_source`; P property/invalid-config classes | exact in-memory geometry/hash and no per-pass disk-path conversion; Linux runtime not_run |

P `test_pass_planner_reference_closure_property`: unique one-object passes; every input reference in exactly one kept/omitted partition; all mandatory retained; cap and pass count bounded. Optional omission is explicit evidence, never silent deletion.

### Checks and commands

All test commands use canonical project Python, disabled user site/bytecode, asserted worktree/copy import origin, forward-slash source override and local TEMP/TMP/basetemp. Direct serial test execution uses the Codex sandbox exception to the shared slot lock. No installs, GPU, provider/network/model calls. Child-only ANTHROPIC_* overrides removed by **name**, with no value inspection, for Claude doubles. After the P1 incident every Python/test command enables only `-X faulthandler`.

For commands below: `PY=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `SRC=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3-multipass/src`; `SCRATCH=<worktree>/.tmp/multipass`. Common pytest command: `PY -B -X faulthandler -m pytest -o pythonpath=SRC -o cache_dir=.tmp/multipass/pytest-cache --basetemp=SCRATCH/pytest-<run> <selection> -q --tb=short`. Exact mutant argv is retained in [mutants.json](../.tmp/multipass/reports/mutants.json); report names identify other selections below.

| Check / selection | Actual result | Class / report |
|---|---|---|
| Incident isolated test, `-vv` | 1 passed in 20.19s, no timer/native crash | unit; incident section above |
| Initial A3 off golden/config/execution | 116 passed in 111.15s | unit; earlier bytes, not final blanket acceptance |
| Earlier core/new/qwen/visual/audit/Claude/evidence selection | 261 passed, 10 Claude fixture setup failures: inherited ANTHROPIC_* override environment, no transport | mock_contract; superseded Claude outcome by affected run after child-only override removal |
| New two modules before final hash tightening | 47 passed in 47.15s | unit/mock_contract; [new-final.log](../.tmp/multipass/reports/new-final.log) |
| 18 affected modules listed below | 903 passed, 7 failed in 243.01s | unit/mock_contract; [affected.log](../.tmp/multipass/reports/affected.log); six stale source bindings during author edit, one inherited pin |
| Frozen `test_auto_reference_execution.py`, off golden, happy new chain | 30 passed in 84.94s | unit/mock_contract; [a3-frozen.log](../.tmp/multipass/reports/a3-frozen.log); no subsequent off-path semantic change |
| Final new modules incl. hash tamper, profiles and planning budget | 51 passed, 1 test-message regex failure in 46.01s; required block was correctly refused | unit/mock_contract; [new-binding.log](../.tmp/multipass/reports/new-binding.log) |
| Corrected missing-block test only | 1 passed in 0.59s | unit; [missing-block.log](../.tmp/multipass/reports/missing-block.log); all 52 new cases now covered |
| Inherited v2 pin on copied base 1173d30 | same failure at byte 4906 (`qwen-requirement-planner` vs fixture `qwen-local`), 1 failed in 5.60s | unit; [base-golden.log](../.tmp/multipass/reports/base-golden.log) |
| Disabled v2 authorization bytes current vs copied base | exact same SHA256 `15218056d9e0521e0e2a9c88404264f0629c2231be9207b029697c07ac32e98b` | copied-source experiment; [disabled-v2-bytes.json](../.tmp/multipass/reports/disabled-v2-bytes.json) |
| Targeted mutants (sequential copied source) | 9/9 killed by focused test failures; no import/crash counted as kill | unit mutation; mutants.json + mutant logs |
| Ruff check, changed 28 Python files | `All checks passed!` | static; [ruff-check.log](../.tmp/multipass/reports/ruff-check.log) |
| Ruff format --check, same 28 | **`28 files already formatted`** (exact output) | static; [ruff-format.log](../.tmp/multipass/reports/ruff-format.log) |
| mypy --platform win32 / linux --cache-dir SCRATCH/mypy-<platform> src | each `Success: no issues found in 210 source files` | static, Linux is not a Linux runtime run; mypy-win32.log / mypy-linux.log |
| MYPYPATH=SRC; mypy --follow-imports=silent --cache-dir SCRATCH/mypy-tests two new modules | `Success: no issues found in 2 source files` | static; mypy-tests.log |
| git diff --check (scoped, read-only) | passed | source/static; branch r3-a3-multipass-20261009, HEAD1173d30; no Git writes/commit/push |

Affected selection (all under tests/unit): `test_auto_reference_off_golden.py`, `test_auto_reference_config.py`, `test_auto_reference_stage.py`, `test_auto_reference_execution.py`, `test_auto_references.py`, `test_support_assembly.py`, `test_correction_pipeline.py`, `test_correction_pipeline_validation.py`, `test_composite_pipeline.py`, `test_candidate_coordinator.py`, `test_openai_images_correction_route.py`, `test_gemini_correction_route.py`, `test_qwen_client.py`, `test_visual_composition.py`, `test_auto_reference_audit.py`, `test_claude_fix_round.py`, `test_evidence_hash_scopes.py`, `test_reviewed_authorizations.py`.

Mutants: default overflow refusal, mandatory subset closure, pass bound, shared debit, source chain, unknown intermediate halt, whole reference closure, deadline fit, final reference hash. Earlier eight are not replayed after the final-binding-only delta; ninth covers that delta. Initial byte-comparison probe failed to import an existing top-level test helper; corrected copied-source import path produced the comparison above, not a semantic failure or mutant kill.

### Self-review, residuals and not_run

| Dimension | Author result |
|---|---|
| Correctness/edge/failure | Whole reviewed admission, object closure, mandatory subset, unknown/timeout/cancel stop and whole request verified; property/refusal tests and mutants cover changed invariants. |
| Authority/evidence/security | Per-pass current use, full rights horizon, exact editor scope, raw provenance and ordered source/reference hashes; no expanded placement permission or historical rebinding. No credentials inspected. |
| Configuration | Four explicit/required keys, every profile, overrides/refusals, candidate/job fit and existing budget audit above. |
| Preservation | Original source throughout; raw retained; composite exception visible and zero outside mismatch; geometry changes refuse. |
| Lifecycle/platform | Existing route-owned cleanup retained; no detached work started; Windows CPU exercised, Linux typing only. |
| Tests/docs/quality | Doubles labelled; frozen pin left unchanged; no live quality/performance claim. Public documentation at PM acceptance, per lean-delivery rule. |

Residual: `test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` at test_reviewed_authorizations.py:219 expects the obsolete provider string. Reproduced unchanged at base; actual current/base byte hashes match. Do not change runtime identity or repin the fixture just to make this task green. PM must classify/resolve the inherited fixture separately; the brief's all-golden acceptance is not claimed.

`not_run`: full suite and every test outside the explicit affected/new selections (brief forbids full suite); old/unneeded mutants beyond the nine listed (no changed target); literal pre-mortem suggested names (superseded by tracked table); Hypothesis explore profile (reviewer-owned hunt; ci property ran); live Linux/CI (unavailable/unpublished); GPU/models/providers/network, visual quality and performance (not authorized); live two-object F4/editor route qualification (CPU admission/editor/VLM doubles only, real registry lease tested separately); old qualification regeneration (PM/live task); independent two-reviewer gate and Git staging/commit/push (PM-owned); public docs/notes/lesson-index publication (at acceptance, section 13 lean delivery).

Lessons for PM acceptance: (1) positive pytest faulthandler timeout armed a native watchdog and a user-visible crash dialog; use only enable-only diagnostics, never timer options. (2) Editing a hashed package during tests made cached placement fixtures stale; freeze runtime bytes until the runner exits. (3) An inherited golden mismatch must be demonstrated on copied base, never hidden by a new pin. Incident and failed commands are preserved, not counted as successful evidence.

## Handoff

- **Current status:** REVIEWING; author implementation/checks finished, acceptance pending inherited pin triage and independent review.
- **What was already done:** research/impact before edits; required disabled profiles; gated planner/chain/original preservation; all 52 new cases covered; frozen A3 selection passed; nine killed mutants; Ruff and Windows/Linux mypy; P1 no-timer reproduction passed; current/base disabled authorization bytes equal.
- **What the next agent must do:** PM triage inherited pin, arrange two independent high-risk reviews, review automatic multi-object authority/dispatch and qualification limitations, then acceptance docs and Git delivery. Requalify changed implementation closures before any live capability claim.
- **What must not be repeated:** faulthandler watchdog timers; source edits while hash-bound tests run; in-place mutants; full suite; old qualification as current evidence; fixture repinning to hide inherited identity mismatch; already passing unchanged checks without a new target.

Cleanup: [cleanup.json](../.tmp/multipass/reports/cleanup.json) records **841,294,505 bytes reclaimed**, **46,550 bytes of reports retained** before the cleanup report itself, zero owned Python processes remaining and zero links/junctions followed. Only `.tmp/multipass/reports` remains; copied sources, basetemps, caches and helper scripts were removed. No server/GPU/provider/background worker remains. [commands.json](../.tmp/multipass/reports/commands.json) preserves static argv/inventory. Final scoped `git diff --check` passed. Git status contains only the listed runtime/config/test changes and this handoff; nothing staged/committed/pushed by this agent.
