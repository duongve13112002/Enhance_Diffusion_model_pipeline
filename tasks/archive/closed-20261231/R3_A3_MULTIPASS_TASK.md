> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

Decision 201 confirms the choices that the a1 brief labelled pending: halt on unverified intermediate; default semantic preservation, with original outside cumulative-mask zero mismatch only for selected deterministic_composite; one job-level extra-VLM budget shared by all passes.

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

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name / role:** R3-A3-MULTIPASS a2; delegated implementation agent.
- **Difficulty / model / effort:** high-risk; fresh Sol/high requested by brief; session identity not independently probed.
- **Preloaded skills:** project task-template and audit rules; no external skill needed.
- **Objective / scope:** fix PM-triaged B1-B7 and named non-blocking gaps in runtime paths and directly affected CPU tests; docs only here.
- **Current status:** REVIEWING; author CPU/source checks complete, fresh PM review pending.
- **What was already done:** read original brief, a1 handoff, both reviews, requirements R-031..R-035/R-054/R-058, entry docs, template, lessons digest and parent rules; confirmed HEAD 2b1ed1c and clean starting status.
- **Expected output / acceptance:** complete class fixes, sibling regression tests, 5-10 copied-tree mutants, scoped Ruff/mypy and tests, audit and handoff.
- **Constraints / security:** no Git writes, PM-owned file edits, installs, network/providers/models/GPU, full suite, credential inspection, or forbidden faulthandler timers.
- **What must not be repeated:** a1 native false-positive drift assertion, per-candidate budget ownership, unscoped automatic finalization, full suite or historical evidence repinning.

### Research required before code / evidence

All changed APIs are project-owned at HEAD 2b1ed1c; no new external API. Installed Python/SQLite usage follows the existing store transaction adapter.

| Question / root cause | Source at 2b1ed1c | Read | Finding | Evidence class |
|---|---|---|---|---|
| B1 native preservation | correction_pipeline.py:963-982,1174-1181; correction_composition.py:149-165 | raw | Composite argument is unconditional in pass mode; native requires diagnostic mask instead. | source-verified |
| B2 pending obligations and final regions | support_assembly.py:1592-1632; reference_pass_execution.py:174-190,252-278; visual_composition.py:619-627 | raw | Full requirements enter scoped editor prompts; whole verifier retains terminal regions only. | source-verified |
| B3 dormant cap | reference_pass_execution.py:83-89; auto_references.py:399-404 | raw | Automatic total limit pollutes off-mode route/policy capacity. | source-verified |
| B4 finalization scope | auto_references.py:329-339,405-409,648-662; reviewed_authorizations.py:940-971 | raw | Allocator scopes edits but finalizer reads immutable whole evidence; carry a separate explicit scope and prove union. | source-verified |
| B5 Gemini ledger identity | gemini_editor.py:389-400; gemini_call_ledger.py:724-849; support_assembly.py:1712 | raw | Ledger reserves by role+hashed logical ID; settled same-ID transport is refused. Derive ID from reviewed ID, ordinal/scope and predecessor hash, identically at exact-placement gate. | source-verified |
| B6 legitimate early exits | auto_reference_stage.py:193-209,318-326,452-471 | raw | Explicit-reference and negation early exits omit the planning remainder. Bind at creation only when enabled; legacy missing counters still refuse. | source-verified |
| B7 ownership / dispatch | reference_pass_execution.py:118-131; auto_reference_audit.py:340-368; correction_jobs.py:3395-3403 | raw | Pool is recreated per candidate; identity groups debit before judge. Job-store atomic accounting can survive route continuation and failed/cancelled dispatches. | source-verified |
| Disabled validation | config.py:5056-5069 | raw | Envelope-fit check runs even disabled; type/range remains in the unconditional schema. | source-verified |

### Configuration impact

No new keys or profile changes. Existing `correction.references.multipass` remains explicit and disabled in every committed profile. Change enabled-only deadline-fit validation, off-mode cap interpretation, and job ownership of `policy.max_extra_vlm_calls`; add override/refusal tests. No model/provider/device/storage directory/worker/inference/lifecycle choice changes. The existing job SQLite store owns durable execution budget counters, with atomic debit before transport and no refundable failed/cancelled attempts.

Decision 201(i-iii) is confirmed: halt unverified intermediates; semantic preservation by default, zero outside-mask mismatch only for selected deterministic_composite; one job-level extra pool. PM accounting interpretation **pending user review**: required visual and own-object identity confirmation per pass plus final verification are normal calls bounded by max_passes; repairs, re-evaluations and retries beyond required calls consume shared extras. Repeated normal-call identities across route attempts consume extras; failed attempts are spent before dispatch.

Plan: separate native/composite verifier arguments; remove pending obligations only from transmitted editor requests while retaining verification obligations; union whole region descriptions; carry scoped identity metadata with immutable evidence; derive stable pass IDs; bind every enabled planning exit; implement atomic job-owned normal/extra accounting; add focused class/sibling tests and copied-tree mutants. Timeout residual: an enabling profile sizes pass/candidate/job windows from measured route times; rejected F4 minimum-route-time validation and separate final-window key are not implemented.

### Completion report / finding-by-finding sweep

**Author result: CPU/source PASS; READY for fresh PM delta review, not release qualification.** Sources below are under `src/image_correction/`. Test aliases: **A2** = `tests/unit/test_reference_multipass_a2.py`; **E** = `tests/unit/test_reference_pass_execution.py`; **P** = `tests/unit/test_reference_multipass.py`.

| Finding / class | Fix and source | Sibling sweep / tracked evidence |
|---|---|---|
| B1 composite-only argument leakage | `correction_pipeline.py:1196-1208`, `correction_composition.py:137-164`: cumulative diagnostic mask on native routes; composite support argument only when selected; original source retained. | A2 native semantic happy chain; E drift now asserts `technical_candidate_rejected` and failed `outside_support_changes`, rather than a verifier crash; composite restore/zero-mismatch, both passes and final original-source checks. |
| B2 pending content / terminal-only region metadata | `reference_multipass.py:64-123`: remove pending requirements and identical preservation obligations only from the transmitted request; retain prior ADD protection. `reference_pass_execution.py:189-222,339-353`: defer global/dependent obligations while future objects remain, restore them for the last pass, union whole regions. `visual_composition.py:487-496`: diagnostic region union without expanding the editor allocation. | A2 asserts first/second transmitted prompts for future/prior ADDs, relation/count/negation; E whole quantity/negation checks; A2 real visual-adapter region-union capture. Full reviewed obligations remain in verification. |
| B3 dormant automatic cap | `reference_pass_execution.py:83-91`: route/policy cap in off mode; auto total cap only in auto; ReferenceSupport.NONE has zero capacity. | A2 route cap 2 with dormant limits 0 and 1 returns the single-pass seam with no pass dispatch; both-mode allocation/closure tests in unchanged A3 suite. |
| B4 immutable evidence / explicit pass identity scope | `auto_references.py:340,625,650-656`: carry selected edit IDs independently from full evidence. `reference_pass_execution.py:300-335`: require union coverage before whole identity verification; existing current-authority whole-carrier binding remains. | A2 real scoped allocation/finalization, both object orders; enabled two-object execution with real allocator/finalizer, four identity calls and immutable evidence. Admission/lease seams in that chain are labelled doubles; unchanged A3 real-registry horizon, allocation, carrier/editor-scope tests pass. |
| B5 logical-call aliasing | `reference_multipass.py:84-95`: SHA256 of original reviewed request ID, ordinal, object/edit/reference scope and predecessor hash; `correction_composition.py:495` uses the same derivation at exact-placement gate. `correction_pipeline.py:1075-1082` keeps original verification source and the current call ID, including composite verification. | A2 stable/distinct IDs, real GeminiCallLedger permits both passes and refuses settled same-pass replay (no credentials/SDK needed by the ledger); Hypothesis binding property checks stable retry IDs and distinct predecessor/ordinal IDs. |
| B6 planning-exit budget holes / legacy fallback | `auto_reference_stage.py:178-209,462-482`: enabled explicit/negation exits bind untouched remainder; normal exit retains failed audit/placement debits. `reference_pass_execution.py:123-130`: refuse missing material or counter, or counter above policy. No blanket fallback. | A2 real explicit planning exit through allocation/finalization; missing-counter and missing-material refusals before editor; E regular planning success/failed-call debit variants. Disabled evidence bytes unchanged. |
| B7 per-candidate pool / charge-after-dispatch | `correction_jobs.py:725-778,3523-3532`: additive job-owned SQLite budget and normal-call markers; atomic pre-dispatch claim, monotonic extras, unchanged seed on reopening; no refund after failure/cancellation. `reference_pass_execution.py:131-142,244-247,261,368`; pipeline visual calls claim before invocation. | A2 zero-extra automatic happy chain (required normal categories); policy extra overrides 0/2 across candidate continuation; real store reopen, failed/cancelled attempts, two-worker contention (one of four retries admitted for one remaining extra), changed-seed refusal and separate-job isolation. One-record transaction override succeeds; each claim writes at most one row. Old local-counter/AST tests replaced by execution/ownership tests. |
| F5 / S-N1 / N2 / N3 | Tracked original-source tamper, unknown-strength mandatory, execution subset/pass/deadline/budget refusals; enabled-only deadline fit with unconditional schema bounds; decision 201 confirmed; halted result adds `multipass_partial_candidate` and retains latest available candidate. | A2 named regression tests; E unknown/timeout/cancellation retention; P missing/invalid keys, explicit disabled profiles and planner closure property. All three surviving Claude mutant classes killed. |

### Research evidence supplement

The pre-code root-cause table above is authoritative (base 2b1ed1c). Gemini claim predicate permits only `reserved`/`retryable` with attempts below the configured cap (`gemini_call_ledger.py:786-812`); `completed` same-ID reservation cannot dispatch. Existing store `_write_transaction` uses BEGIN IMMEDIATE/commit/rollback (`correction_jobs.py:3449-3457`), and the real-store concurrency probe exercises its debit contract. Installed metadata: Python 3.12.10, stdlib SQLite 3.49.1, Pydantic 2.13.5, Pillow 12.3.0; no production driver/SDK/GPU compatibility claim. Evidence class: source-verified plus CPU experiment; no new external API was introduced.

### Configuration audit delta (row by row)

No new keys; every committed multipass profile remains explicitly disabled. Model family/variant/task/format, provider/endpoints/artifact paths, device/dtype/RAM/VRAM, workers/batches/concurrency, generation geometry/steps/guidance/strength/seed and cache/output/lifecycle settings are unchanged: this task changes orchestration and accounting, not a backend inventory.

| Operational value / behavior | Configuration / validation | Existing example/profile | Override / refusal test | Literal class |
|---|---|---|---|---|
| Enabled | `correction.references.multipass.enabled`, required strict bool; only enabled envelopes fit deadlines | ten profiles, false (P profile inventory) | A2 enabled chain and disabled 400-second timeout; P missing/invalid keys | configurable |
| Pass limit | `...max_passes`, required strict 1..64; planner revalidates | ten profiles, 2 | P override 4/closure property; A2 execution limit 1 refuses two objects | configurable |
| Object overflow | `...object_overflow_policy`, required enum; only known non-mandatory references may be omitted | ten profiles, refuse | A2 actual subset dispatch/omission, default refusal, unknown-strength mandatory overflow; P invalid enum/mandatory closure | configurable |
| Pass deadline | `...pass_timeout_seconds`, finite >0 <=7200; enabled fit reserves execution plus final windows inside candidate/job deadline; range checks unconditional | ten profiles, 60.0, disabled | P override 17/enabled cannot-fit; A2 disabled 400 accepted/negative refused; execution 3-second horizon refuses final-window deficit; E middle timeout | configurable |
| Extra-call allowance | `policy.max_extra_vlm_calls`, strict 0..100; enabled planning remainder required; exact seed binding; normal markers once per job category/scope; extras atomically debited before dispatch | existing request policy, no profile change | A2 policy 0/2 continuation, store 3/reopen/contention/failure/cancellation, zero-extra normal identities, changed seed refusal and legacy absence refusals | configurable |
| Identity grouping | `correction.references.max_identity_reference_images` and existing per-keyword bound; first own-scope identity call normal, additional groups/retries extra | existing auto profiles | A2 enabled auto chain uses group bound 1 and four normal identity calls; unchanged A3 split/unconfirmed tests | configurable |
| Effective reference capacity | route `max_reference_images` / `reference_support`, policy cap, auto-only total limit; mandatory strengths and exact bindings unchanged | existing routes/references profiles | A2 off route cap 2 and auto limits 0/1; real scoped auto allocation both orders; E rights horizon/carrier tests | configurable |
| Preservation strategy / mode | existing route strategy and request `policy.preservation_mode`; semantic route diagnostic mask vs selected composite zero-mismatch contract; original-source binding | existing profiles (unchanged) | A2 semantic override happy chain; E selected composite/native drift; A2 whole-source tamper; original tests retain selected pixel-exact behavior | configurable |
| Store path / transaction capacity | `correction.store` paths/driver/busy bounds unchanged; `max_transaction_records` strict positive; each claim needs one written record | correction.example store block | A2 max_transaction_records=1 override and exhausted-call refusal; unchanged store limits/recovery tests | configurable |

Retained literal inventory: configured caps/timeouts/budgets/modes are **configurable**; enum/phase/reason/call-ID prefixes, schema/table/column names, JSON separators and SHA256 identity vocabulary plus existing 64/7200 parser bounds are **protocol-bound**; zero/one comparisons, decrement one, once-only normal marker, scope union, source/hash/geometry equality, mandatory closure, pass halt and final-window reservation are **safety-bound** (bounded execution/verification accounting, not selected deployment durations); unchanged approved model/artifact pins are **artifact-bound**; fixture colors, IDs, time windows, enum test cases, two contention workers/four attempts and Hypothesis ranges are **test-only**. No newly retained **defect** literal. Global R-058 default migration is inherited and separate (`contracts.py:83` still defaults pixel_exact); a2 honors explicit modes and does not change disabled bytes or claim that migration complete.

### Checks / exact command families

`PY=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `WT=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3-multipass`; `SRC=WT/src`; `SCRATCH=WT/.tmp/multipass-a2`. Interpreter/pip and worktree/copy origins asserted. Environment: PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=SRC, TEMP=TMP=SCRATCH, HYPOTHESIS_STORAGE_DIRECTORY=SCRATCH/hypothesis (copy uses hypothesis-mut). Serial tests use the Codex shared-slot sandbox exception; no xdist or timers. Common actual command: `PY -B -X faulthandler -m pytest -o pythonpath=SRC -o cache_dir=.tmp/multipass-a2/cache --basetemp=SCRATCH/pytest-RUN SELECTION -q --tb=short`. Exact copied argv, replacements and assertion traces: [mutants.json](../.tmp/multipass-a2/reports/mutants.json); [byte-preserving harness](../.tmp/multipass-a2/reports/mutation_harness.py). Static command: `PY -B -m ruff check FILES`, `ruff format --check FILES`; `PY -B -m mypy --follow-imports=silent --cache-dir SCRATCH/mypy FILES`, MYPYPATH=SRC.

| Selection / check | Result | Report under SCRATCH/reports |
|---|---|---|
| A2 + E + P | 74 passed in 52.50s | new-final.log |
| Directly affected ten modules listed below, existing A3 tests unmodified | 374 passed, 1 skipped in 209.33s | affected.log; directory links unavailable on host |
| Budget/continuation/auto-chain delta | 6 passed, 20 deselected | budget-delta.log |
| A2 plus E whole quantity/negation after pending-phase correction | 28 passed | scope-final.log |
| Explicit-auto legacy/missing-material and both-order auto chain delta | 5 passed, 22 deselected | legacy-final.log |
| A2 binding property, `--hypothesis-profile=explore` | 1 passed in 5.94s | property.log |
| Byte-preserving copied baseline, focused mutation selections plus continuation/capacity | 17 passed | mutant-baseline.log; origin and 210 exact restored source hashes in mutant-origin.log/final-mutant-source-binding.json |
| Ten unique mutation classes (each only its focused tests) | 10/10 killed by intended assertions; M8/M9/M10 are Claude survivor classes | mutants.json and M1..M10 logs; no import/crash counted as kill |
| Ruff check/format, twelve Python files then only changed deltas | PASS; exact format outputs: `12 files already formatted`, `2 files already formatted`, `3 files already formatted`, `1 file already formatted` | ruff-check.log / ruff-format.log and delta/scope/legacy/property/doc logs |
| mypy, twelve Python files then only changed deltas | Success: no issues found in 12 source files; later 2, 3, 2, 1 source files | mypy-second.log / mypy-delta.log / mypy-scope-final.log / mypy-legacy-final.log / mypy-property.log |
| Read-only diff / Git state | branch r3-a3-multipass-20261009, HEAD 2b1ed1c; 9 runtime modules, 3 test files (one new), task file; no staged changes or Git writes | git diff --check passes |

Affected selection, all `tests/unit/`: test_auto_reference_off_golden.py, test_auto_reference_config.py, test_auto_reference_stage.py, test_auto_reference_execution.py, test_auto_references.py, test_correction_jobs.py, test_visual_composition.py, test_correction_pipeline.py, test_composite_pipeline.py, test_evidence_hash_scopes.py. Twelve checked Python files: the nine runtime modules in Git status plus E/P/A2. Static/test repeats followed source/test corrections only. Later missing-material guard and property addition do not alter any mutated target; [delta binding](../.tmp/multipass-a2/reports/mutant-final-delta.json) records this, so unchanged targets were not replayed.

Initial diagnostics are retained, not counted as acceptance: collection stale SharedVlmCallBudget import; drift-reason/negation applicability fixture corrections; missing blob attribute/overlay in the automatic-chain fixture; initial SQLite handle WinError 32 teardown; initial mypy typing failures. The first mutation harness also changed six files' line endings during restore and missed plain `E assert` spelling. Its initial-mutants.json is diagnostic only; the accepted rerun preserves bytes and all 210 restored files match. Prevention: close sqlite connections explicitly, keep authority seams labelled, assert exact mutation byte replacement/restoration, inspect every assertion trace. This task-file record obeys the docs-only brief; PM may reconcile the recurring harness lesson at acceptance.

### Self-review and not_run

| Dimension | Author check |
|---|---|
| Correctness / inputs / API | All B1-B7 classes and the listed non-blocking gaps mapped above; stable ledger identity and original-source verification bindings inspected. |
| Edge / failure / deadlines | Unknown intermediate halt, middle timeout/cancellation, explicit partial retention, missing counters/material, cap/overflow/pass/final-window refusals exercised. |
| Authority / security / secrets | Full-plan admission stays before derivation; exact-placement derivation matches editor request; original evidence remains immutable; existing real-registry lease/carrier tests pass. No credential inspection, installs or calls. |
| Configuration / literals | Every operational row audited; no new settings/profiles/defaults; one-record capacity respected; R-058 migration not misreported. |
| Concurrency / lifecycle | Real SQLite atomic contention/reopen and irreversible failed/cancelled claim tests; no runtime servers/SDKs/workers started; all command/subprocess sessions finished. |
| Evidence / quality | CPU tiny-image/editor/VLM doubles and real SQLite/ledger contracts only; hash-chain/whole original source/manifest tests pass. No quality or performance acceptance inferred. |
| Tests / docs / scope | Tracked regressions/properties and ten mutants; public docs/PM-owned files untouched; a2 task handoff only; no authorization-pin repin. |

**not_run:** full suite/all unnamed modules (forbidden); GPU/model/provider/network/production SDK or endpoint qualification, visual quality/performance (unauthorized); Linux runtime and CI (unavailable/no push); inherited v2 authorization pin reproduction (unchanged, already evidenced by both reviews); old a1/reviewer mutants outside these ten targets (unchanged targets/no redundant replay); forbidden native watchdog reproduction. F4's minimum-route-time validation and separate final-window setting remain rejected: enabling profiles must size measured route/candidate/job windows. PM accounting interpretation remains pending user review as stated in Configuration impact; decision 201 itself is confirmed.

### Handoff

- **Current status:** REVIEWING; author CPU/source PASS / READY for two fresh PM delta reviewers. No release/GPU/provider claim.
- **What was already done:** B1-B7 class fixes, named non-blocking gaps, configuration audit, tracked tests/properties, byte-preserving ten-mutant pass and static checks; no Git writes.
- **What the next agent must do:** review this delta against 2b1ed1c, reconcile accounting interpretation/profile timing and the separate R-058 default task; PM owns staging/commit/integration/public docs and shared scratch removal.
- **What must not be repeated:** full suite, unchanged targets/probes, a1 pin reproduction, in-place mutants, forbidden timers, live models/providers/GPU, reviewer scratch deletion or PM-owned file edits. Review only necessary delta checks.

### Cleanup

[cleanup.json](../.tmp/multipass-a2/reports/cleanup.json): removed **227,624,413 file bytes (217.1 MiB)** from owned copied-source, mutant/baseline temp, pytest/Hypothesis/mypy/Ruff caches and helper scripts; followed zero links. Only approximately 246 KB of cited reports and archived harness source remain under `.tmp/multipass-a2/reports`. All started sessions and synchronous subprocesses completed.

PM cleanup residuals: the initial failed SQLite teardown left `.tmp/tests/e7e240899fed-34a40d4e` ([ownership note](../.tmp/multipass-a2/reports/shared-fixture-residual.json)); connection handling is fixed and all subsequent teardown checks passed. The pre-existing root `.ruff_cache` (created 2026-10-08 23:34:45 UTC) was reused by initial Ruff commands and retained rather than deleting a shared cache; final Ruff used owned cache. Reviewers' `.tmp/sol-multipass-review`, `.tmp/hypothesis` and shared `.tmp/tests` were not deleted, per the brief. No approval rejection occurred, no processes were detached, and no Git writes/commit/push were performed.
