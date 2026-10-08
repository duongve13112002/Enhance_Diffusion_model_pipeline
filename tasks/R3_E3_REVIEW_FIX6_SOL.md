# R3-E3 fix 6 independent Sol delta review

**VERDICT: FAIL.** Original G1 foreign-replacement deletion and G2 nested-diagnostic overwrite are fixed in the exercised class. Two new P2 classes block acceptance: native handle ownership is abandoned when closure fails before release (G3), and existing CPU tests contradict the new POSIX retention behavior (G4). No reproduced foreign-file deletion remains in fix 6.

Assignment: GPT-6.1 Sol, high effort, fresh reviewer. Commit `b882137cc7f3ef7b4fb3e3a189b3e90b49bf0fc0`, delta `20d8288..b882137`, branch `r3-a2-digest-v2-20261007`, Windows x64, 2026-10-08. The independent Claude review was not read or consulted. CPU/source/filesystem evidence only; no live embedding/release qualification. No tracked file or index changes, commit or push.

## Scope and gates

Read worktree/parent rules, start-page indexes, relevant lessons, task template, fix-5 Sol findings and fix-6 brief/handoff. Reviewed all five delta paths plus staging, failure persistence, variant/parent orchestration, scratch ownership and Ubuntu CI callers. Review plan: establish the ownership invariant; replay G1/G2; inspect ABI, identity, keeper and exceptional release; verify platform retention/evidence; run authorized tests/probes, sample author evidence and add at most three focused mutants; audit configuration/literals and clean only owned scratch when allowed.

**Configuration impact:** review-only, no runtime/schema/profile edit. The delta changes cleanup lifecycle for generated profiles/manifests and registered cache/temp/TLS scratch trees. Existing ComparisonConfig, backend profiles and knowledge.embedding.manifest_binding remain the configuration authority. No model/provider/device/resource/concurrency/inference/deadline/dependency choice is added. Win32 constants are protocol-bound; identity, liveness, sharing and refusal rules safety-bound. Full audit below.

**Research required before code:** no implementation authorized. Review author evidence for CreateFileW, GetFileInformationByHandleEx/FILE_ID_INFO, SetFileInformationByHandle/FileDispositionInfo, CloseHandle and Python 3.12 ctypes/msvcrt; distinguish documented contracts from current native controls and POSIX reasoning. No network request made.

## Research evidence

| Question | Source/version and read form | Finding | Class |
|---|---|---|---|
| Win32 access/share/reparse semantics | Fix-6 primary-source table, tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md:1082, summary of Microsoft CreateFileW docs; raw adapter at b882137 | DELETE/OPEN_EXISTING/OPEN_REPARSE_POINT; omitting FILE_SHARE_DELETE blocks scheduled replacement through disposition/close. Actual native calls/races checked. | Reused documented evidence; source-verified and Windows CPU experiment |
| Identity/disposition ABI | Same table: Microsoft GetFileInformationByHandleEx, FILE_ID_INFO, SetFileInformationByHandle, FILE_DISPOSITION_INFO and enum; raw ctypes structures | UInt64 volume plus 16-byte ID, classes 18/4, one-byte BOOLEAN disposition; verify/delete through same handle. | Reused documented evidence; source-verified/native ABI experiment |
| Python/native lifecycle | Same table: Python 3.12 ctypes/msvcrt, Microsoft CloseHandle; installed Python 3.12.10; raw code/probes | Pointer-width HANDLE, UInt32 DWORD, Int32 BOOL; get_osfhandle borrows descriptor handle. A Python integer does not automatically close an orphaned HANDLE. | Reused documented evidence; experiment |
| POSIX shared names | Same table: Python 3.12 os.unlink docs; raw RetainingFileOwner/consumers | No pathname removal. Both candidate names reported retained/refused; no successful Linux comparison. | Source-verified; retaining-adapter contracts; Linux live not_run |
| Prior failures/author evidence | Raw fix-5 Sol report, fix-6 tests, .tmp/e3fix6/reports/mutants.json, historical-8d2fd7f.txt, M3-delete-sharing.txt, M4-pathname-fallback.txt | Historical eight G1 failures plus G2 interrupt failure; author mutant assertions sampled. Current native replay passes. | Historical author experiment inspected, not rerun; independent current tests |

Primary docs were reused from the task table, not fetched or claimed newly verified upstream. Current native experiments are separately labelled.

## Findings

### G3 — P2 — Closure-before-release failure abandons live native handles

**Class:** uncertain resource ownership discarded during exceptional teardown. **Locations:** src/image_correction/e3_file_cleanup.py:158-167; consuming keeper attempt scripts/r3_e3_compare_embeddings.py:310-319; test gap tests/unit/test_e3_fix6.py:467-470. **Reproduced** with real Windows handles and a labelled interruption boundary; not a live service or actual OS CloseHandle failure.

**Steps:** run reviewer probe test_pre_release_close_interrupt_orphans_native_handle. Its 12 cases cover manifest/profile, published/partial/keeper, normal body/original KeyboardInterrupt. Record native opened handles. At one selected close, raise one KeyboardInterrupt object before invoking real CloseHandle; all other opens, identity reads, dispositions and closes remain native. After the entire staging context finishes, query the recorded handle through native FILE_ID_INFO. Reviewer finally closes it to avoid leaving a resource behind.

**Observed:** every case leaves one valid native handle after context unwind, proven by native identity read. Delete handles exist only in remove's local variable and are lost on unwind. Failed keeper closure leaves self.keeper set, but staged_input then discards its owner without retaining/recovering ownership. Keeper cases have no retained-file record describing the unresolved handle. The correct first interrupt survives, but release does not occur. Process exit later reclaims handles; it does not fulfill this completed reusable context's release contract.

**Expected:** keep authoritative ownership until release is established, attempt other owners, preserve first error, and explicitly retain unresolved ownership if safe closure cannot complete. Bare integer handles have no destructor here.

**Root cause/sibling sweep:** failed close is recorded, but no persistent pending-delete-handle owner exists. close covers only the keeper; failed keeper ownership is not transferred by the consumer. Identity failure, disposition failure, mismatch return and successful disposition all reach this finally. Capture/acquisition failure also depends on final keeper closure. Existing fault tests check close attempts/first-error order; native tests close the real handle before raising their close fault, and FakeApi does not track real release. They therefore miss the pre-release boundary.

**Minimal fix:** explicit owned-handle state with release completion/uncertainty tracking and all-owner closure. Keep/transfer any handle whose release is unestablished, with bounded identity-aware recovery where safe. Do not blindly retry a handle after possible successful close; handle integers can be reused. Track both before-release and after-release faults for delete handles/keeper, both consumers/names/body modes, asserting release or explicit retained ownership. New adapter defect, not an unchanged-code review miss.

### G4 — P2 — Changed platform behavior conflicts with existing CPU contracts

**Class:** cross-platform contract/test divergence. **Locations:** new adapter selection src/image_correction/e3_file_cleanup.py:189 and integration scripts/r3_e3_compare_embeddings.py:293-317; affected assertions tests/unit/test_e3_fix5.py:156,181,202 and tests/unit/test_embedding_comparison.py:814-815,845,872. The latter file changes in the delta. **Reproduced** with actual RetainingFileOwner selected on Windows; actual Ubuntu execution not_run, Ubuntu outcome source-reasoned.

**Steps:** reviewer autouse plugin substitutes only the factory with RetainingFileOwner, exactly the POSIX selection. It changes neither os.name nor shared Python behavior/test expectations/tracked files. Preserve single-src PYTHONPATH and origin assertions. Run existing exact-bytes/cleanup and evidence-failure controls: **3 failed**. Run siblings: 78 entry faults, two collisions, two replacement controls, frozen-input consumer and seven variant outcomes: **84 failed, 6 passed**.

**Observed vs expected:** 87 failures across 93 cases from the changed adapter, not dependencies/models/network. Normal profile exit raises refusal where success is expected; failure cases retain files where absence is asserted. Six pre-creation faults pass. Ubuntu CI chooses this adapter and runs these unskipped tests (.github/workflows/cpu-ci.yml:127-140). The five new unbound contracts correctly run without platform skips and check retention/reasons/interrupt identity, but leave existing expectations incompatible.

**Root cause/sibling sweep:** shared consumers and tests still assume Windows successful cleanup. Sweep covers both consumers, entry/body failure, success, collision, replacement, frozen-input teardown and all seven changed variant scratch outcomes. Native-only Win32 ABI/race skips on POSIX are reasonable; shared entry/failure contracts must keep running there.

**Minimal fix:** platform-aware contracts: Windows asserts released aliases; POSIX asserts refusal, bytes/paths/reason and first-error order. Keep 78-case entry coverage on Ubuntu, adapting expectations rather than skipping shared tests. Update profile/frozen-input/variant contracts and obtain bounded Ubuntu evidence at integration. No unsafe pathname deletion fallback needed. Although some assertions predate the delta, changed runtime behavior causes this regression; it is not an unchanged P2 excluded by decision 112.

## G1/G2 disposition and platform conclusions

| Item | Disposition/evidence |
|---|---|
| G1 stat-then-pathname-unlink | **Fixed.** Eight after-identity schedules cover both consumers/names and normal/KeyboardInterrupt: replacement blocked through delete-handle lifetime; foreign bytes/identity survive. Eight before-cleanup controls retain/report replacements. No pathname fallback. |
| G2 overwritten nested diagnostics | **Fixed.** Tracked inner/outer faults with/without primary preserve first exception and ordered classes; selected cleanup error metadata survives. Independent nested retaining probe keeps four records in inner-before-outer order; M3 detects dropping them. |
| POSIX retained evidence | **Fail-closed safety residual, not data loss.** Adapter has no destructive pathname operation. Both-consumer successful-body probes persist failed evidence and retain identical bytes. JSON explicitly says shared_namespace_binding_unavailable; generic top-level identity-change text does not claim supported cleanup. |
| B3 scratch removal | **Unsafe sibling detached.** E3 never calls OwnedScratch.remove/rmtree; reports zero removed bytes and retained tree paths/reason tree_cleanup_binding_unavailable. Seven Windows variant scenarios pass. Other B3 callers unchanged/outside scope. |

**Concrete Linux live E3 outcome (source-reasoned, not run):** given a valid Linux profile, approved artifacts and successful inference, initial manifest aliases and frozen evidence are staged. First Qwen-current/baseline can do its configured work because refusal occurs at teardown, not preflight. Its effective/base profiles and registered TLS/cache/temp trees remain. Profile-stack exit raises cleanup RuntimeError before run_variant returns. Variant failure.json is persisted; later variants/cooldowns and paired-summary are not reached. Parent result.json is failed with remaining/retry not_run. Input-stack teardown retains both aliases of both manifests, appending retention records; parent failure.json records accumulated diagnostics. Final evidence-hashes.json covers preserved run evidence; main reports failure and returns 2. Earlier compute/setup error stays primary with cleanup refusals secondary. No existing run evidence is deleted or Linux success claimed. G4 blocks the incompatible CI expectations, not this fail-closed design itself.

Non-blocking diagnostic residual: the non-Windows adapter reports both candidate names even on entry failure before publication; it does not prove each reported name exists. Interpret these as conservative unresolved-name records, not an existence census. B3 retention leaves disposable TLS material/cache/temp trees for separately authorized safe cleanup. No live Linux acceptance or automatic cleanup implied.

## Coverage and sibling sweep

| Dimension | Inspected/executed evidence | Result/limit |
|---|---|---|
| Delta/docs/research | All five paths, task/fix-5 findings, parent/worktree rules, CI | New behavior/classes only; no tracked edits |
| ctypes ABI | Native ABI and full CreateFileW call probes | Pointer HANDLE, DWORD/BOOL widths, enum/pointer args; 24-byte ID/one-byte disposition correct |
| Access/share/reparse | Native call and replacement boundaries | Keeper access0/share7, delete access0x10000/share3, OPEN_EXISTING3/OPEN_REPARSE_POINT0x200000; M1 killed |
| Full identity | Volume control/full-ID Hypothesis plus explore run | Full volume+128-bit ID; no truncation/fallback |
| Keeper/liveness | Descriptor capture, real two-alias lifetime and capture failures | Successful lifetime excludes ID reuse; M2 killed; failed release G3 |
| G1 consumers/names/exits | Eight after schedules/eight before controls | Foreign bytes/identity and first interrupts survive |
| Failure/handle paths | 12 adapter, 60 transaction, nine raw faults; 12 independent pre-release leaks | Other owners attempted; first-error ordering passes; ownership lost G3 |
| Error mapping | Actual missing and sharing-error probe | Missing maps missing; winerror32 raises, does not masquerade as absence |
| G2 nesting | Both primary modes, selected-error metadata, independent four-record test | Ordered class/path metadata preserved; M3 killed |
| No-clobber publication | Collisions and publish-before/after-link faults | os.link unchanged; collision bytes preserved; no cleanup authority after failed create |
| Staged input/profile/frozen consumers | Raw shared transaction, variant_profile/tracked_inputs/failure_scope/run_variant/run | Existing byte/hash gates retained; platform expectations fail G4 |
| 78 entry faults/POSIX | Windows suite and retaining-adapter sweep | Windows passes; only six pre-create cases pass retaining sweep; no skipping hides it |
| Run evidence/Linux | Both-consumer persistence probes and full unwind source | Evidence retained/failed status; native Linux not_run |
| B3 trees/lifecycle | Ownership helper inspection, removed E3 call, seven outcomes | Retain/report replaces unsafe tree removal; process/resource evidence separate |
| Configuration/dependencies | Task impact/audit, changed literals, existing override tests | No ignored setting/substitution/new operational default; lifecycle rows fail G3/G4 |
| Paths/security/secrets | Existing relative/junction tests; handle/reparse inspection | No credential/model/provider/network operations or unsafe fallback |
| Metrics/quality/performance | Existing embedding-comparison CPU contracts | Unchanged Windows contracts pass; no live/quality/performance claim |
| Author evidence | Explicit historical/mutant logs sampled | Historical 9 behavioral failures/10 controls inspected; no redundant rerun |

## Row-by-row configuration audit and literal classes

| Value/behavior | Configuration/source and validation | Example/profile | Override/failure coverage | Literal class/assessment |
|---|---|---|---|---|
| Generated profile/manifest paths | ComparisonConfig/backends[].profile, manifest_binding.path; root/configs containment/no-links, byte/hash gates | E3/both embedding profiles | Both custom-path consumers, collisions, evidence failures | configurable; Windows path contract passes |
| UUID/private name, O_CREAT/O_EXCL/O_WRONLY, 0o600, created gate | staged_input exclusive acquisition/no-clobber publication | Generated evaluation files | 78 entry faults/two collisions | safety-bound; ownership preserved |
| Partial suffix/status/schema/report keys/fixed reasons | staged_input, Removal, failure_reason, cleanup.json | Generated evidence | Replacement/nested/unbound reports | protocol-bound; no arbitrary provider/error text |
| DELETE0x10000, shares3/7, OPEN_EXISTING3, OPEN_REPARSE_POINT0x200000 | NativeWindowsApi constants and exact call validation | Windows adapter | Native call/boundary checks, M1 | protocol-bound |
| ID/disposition classes18/4, missing errors2/3 | Documented enum/error allowlist | Windows adapter | ABI/missing/error32/API faults | protocol-bound; other errors refuse |
| UInt64 volume, 16-byte ID, pointer HANDLE, UInt32 DWORD, Int32 BOOL, UInt8 BOOLEAN, disposition1 | ctypes structures/functions/full equality | Windows adapter | ABI/volume/full-ID property/native disposition | protocol-bound; no width/identity defect |
| Keeper access0, descriptor liveness/full equality/no delete sharing | Capture/remove lifecycle; cannot configure weakening | Both consumers | Capture/identity/race/keeper controls, M2 | safety-bound; normal invariant passes |
| Handle/identity/primary None state and closure | Owner/shared transaction | Both consumers | API faults/12 pre-release probes | safety-bound; **FAIL G3** |
| Automatic POSIX/other retention/refusal | file_owner, no pathname fallback | E3 cleanup unsupported on these adapters | Five tracked unbound contracts, persistence/platform sweep | safety-bound; safety passes, **FAIL G4** test integration |
| Ordered cleanup classes/retained records | append_cleanup_errors/failure_reason | failure.json | Both tracked nesting modes, independent nested records, M3 | protocol-bound; G2 fixed |
| Scratch removed bytes0, retained-tree reason/path | cache_parent/temp_parent/registered OwnedScratch.trees | E3 unchanged | Seven outcomes/forbidden remover | safety-bound zero; protocol-bound report reason |
| Family/variant/task/format/provider/model paths/endpoints | Existing schemas unchanged | E3/Qwen/Gemma examples | Existing profile/overlay/binding tests | configurable; immutable approved hashes artifact-bound |
| Topology/dtype/RAM/VRAM/workers/concurrency/batch | Existing schemas unchanged | Same profiles | Existing config/override/overlay contracts | configurable; no new hidden resource default |
| Geometry/steps/guidance/strength/seed/token budget | Embedding/comparison unchanged; editing geometry N/A | Same profiles | Existing comparison/config controls | configurable; no changed inference value |
| Retry/deadline/cache/temp/output/interpreter | Existing ComparisonConfig/environment/path validation | E3 and test-local overrides | Override/path/environment controls | configurable; retention explicit safety refusal |
| Existing bounded/redacted diagnostics | MAX_FAILURE_CHAIN and safe-message allowlist unchanged | failure.json | Existing failure/new retention/nesting tests | safety-bound; new report keys protocol-bound |
| Fixture identities/handles/bytes/paths/messages/scheduling hooks | Labelled tests/reviewer scratch | No deployment profile | Authorized tests/probes/mutants | test-only; no inference claim |

No service/backend deployment option was added. Internal lifecycle state is not a user setting. Retained changed-path literals are covered above; none is accepted as an unexplained operational default. G3/G4 are lifecycle implementation/test defects, not reasons to configure weaker safety.

## Commands, outcomes and not_run

Read-only canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe, Python 3.12.10, pip25.0.1 from that environment. Origin asserted before tests, during collection and in probes. Mutant children assert worktree package origin and the exact scratch adapter path. No install. Authorized suite used two workers; probes/mutants -n0. Basetemps/TEMP/TMP/caches all beneath worktree .tmp/review-e3fix6.

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$scratch = Join-Path $PWD.Path '.tmp/review-e3fix6'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ($PWD.Path + '/src') -replace '\\','/'
$env:TEMP = "$scratch/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$scratch/hypothesis"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
& $python -c "import sys,pathlib,pip,image_correction; assert pathlib.Path(image_correction.__file__).resolve().parent.parent == pathlib.Path('src').resolve(); print(sys.executable,sys.version,pip.__version__,pip.__file__,image_correction.__file__)"
& $python -m pytest tests/unit/test_e3_fix6.py tests/unit/test_e3_fix5.py tests/unit/test_embedding_comparison.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix6/pytest-cache -n 2 --basetemp=.tmp/review-e3fix6/selection -q
& $python -m pytest .tmp/review-e3fix6/test_review_probes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix6/pytest-cache -n 0 --basetemp=.tmp/review-e3fix6/probes -q -s
# Reviewer sharing-blocker correction only: actual GENERIC_READ instead of access0.
& $python -m pytest .tmp/review-e3fix6/test_review_probes.py::test_native_missing_and_share_errors_are_distinct -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix6/pytest-cache -n 0 --basetemp=.tmp/review-e3fix6/share-probe -q
& $python -m pytest tests/unit/test_e3_fix6.py::test_only_full_created_identity_is_deletable --hypothesis-profile=explore -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix6/pytest-cache -n 0 --basetemp=.tmp/review-e3fix6/property -q
& $python .tmp/review-e3fix6/run_mutants.py
git diff --check 20d8288..b882137
```

Retaining-adapter runs invoked `$python -c` with this bootstrap; adding the plugin on sys.path preserves single-src PYTHONPATH and -o pythonpath. Three-node selection: basetemp unbound-tests-corrected/--tb=short. Sibling selection: unbound-sweep/--tb=line. Exact selector lists:

```python
import sys, pathlib, os
sys.path.insert(0, str(pathlib.Path('.tmp/review-e3fix6').resolve()))
import pytest
# First corrected selection:
selectors = [
    'tests/unit/test_embedding_comparison.py::test_variant_profile_exact_bytes_and_cleanup',
    'tests/unit/test_embedding_comparison.py::test_variant_profile_evidence_failure_removes_config',
]
# Second, disjoint sibling selection:
sibling_selectors = [
    'tests/unit/test_e3_fix5.py::test_staging_step_faults_leave_no_owned_files',
    'tests/unit/test_e3_fix5.py::test_staging_collision_preserves_preexisting_bytes',
    'tests/unit/test_e3_fix5.py::test_staging_retains_replacement_and_cleans_private_partial',
    'tests/unit/test_e3_fix5.py::test_frozen_snapshot_consumers_never_reopen_branch_paths',
    'tests/unit/test_embedding_comparison.py::test_live_variant_request_failure_reaps_and_preserves_evidence',
]
raise SystemExit(pytest.main(selectors + [
    '-p', 'unbound_plugin', '-o', 'pythonpath='+os.environ['PYTHONPATH'],
    '-o', 'cache_dir=.tmp/review-e3fix6/pytest-cache', '-n', '0',
    '--basetemp=.tmp/review-e3fix6/unbound-tests-corrected', '-q', '--tb=short',
]))
# Second actual command uses sibling_selectors and the two substitutions above.
```

| Check | Actual outcome / .tmp/review-e3fix6/reports evidence |
|---|---|
| Authorized three-file selection | **353 passed**, no skips, 6.22s; selection.txt |
| Independent probes | **17 passed, 1 failed**, 2.41s; probes.txt. Twelve passes assert G3's wrong live-handle state; five positive controls. One reviewer control wrongly used metadata access0 as a sharing blocker. |
| Corrected sharing control only | **1 passed**, 0.70s; share-probe.txt. GENERIC_READ blocker establishes actual error32. Total 18 distinct independent probes with outcomes, no unchanged replay. |
| Initial plugin command | Collection refused origin assertion because reviewer supplied two PYTHONPATH entries; unbound-tests.txt. No tests ran. Corrected with sys.path bootstrap/single-src PYTHONPATH. |
| Existing profile controls with retaining adapter | **3 failed**, 1.65s; unbound-tests-corrected.txt; defect reproductions, not acceptance passes |
| Retaining sibling sweep | **84 failed, 6 passed**, 3.67s; unbound-sweep.txt; combined 87 failing contracts/93 cases |
| Full-ID explore property | **1 passed**, 0.94s; property.txt; additional generated values |
| M1 remove reparse flag from native call | Killed by exact native-call assertion; one focused failed assertion; M1-reparse-flag.txt |
| M2 close keeper immediately after capture | Killed by keeper-through-both-aliases assertion; one focused failed assertion; M2-early-keeper-release.txt |
| M3 discard existing retained metadata | Killed by four nested records assertion; one focused failed assertion; M3-drop-prior-retention.txt |
| Mutation provenance | Only task-owned standalone adapter copies; origin/copy assertions; mutants.json and run_mutants.py |
| Hygiene | Delta diff --check passed; HEAD/branch unchanged; empty tracked diff/index |

**not_run:** full suite; tests outside authorized three modules/reviewer probes; old G1/G2 probes superseded by tracked tests; unchanged author mutants/historical replays; Ruff/mypy/Flake8 (author evidence sampled, no concrete static suspicion); actual Ubuntu/Linux/CI; live CPU/GPU embedding/models/artifact loads/downloads/providers/network/listeners/credentials/.secrets access; quality/performance/VRAM qualification/default adoption; commit/push. CPU doubles are not live inference. Other B3 teardown callers unchanged, no redesign.

## Cleanup and repository state

All owned pytest/mutant processes completed; all 12 G3 probes explicitly released their proof handles. No server started. No-follow PowerShell metadata inventory covered 11 owned directory targets, excluding reports and small cited probe/plugin/mutant sources: **570,838 visible bytes**, zero links, **282 protected-name directories** skipped before traversal. Four basetemp roots containing protected test-owned names, including synthetic runs, were conservatively excluded. Seven eligible targets totaled **171,046 visible bytes**: hypothesis, three mutant trees, pytest-cache, share-probe, temp. Totals exclude protected contents and are not complete scratch-size claims. Inventory: reports/cleanup-inventory.json.

Automatic approval review rejected the single native PowerShell Remove-Item attempt for seven containment-checked/link-free targets as **blocked by policy**, before process creation. **No deletion ran; 0 bytes reclaimed.** No retry/alternate method/escalation. Scratch remains under .tmp/review-e3fix6; small reports and probe/plugin/mutant sources support replay. Prior/author scratch, shared .tmp/tests, canonical models/environments, real credentials, runs and ledgers were not cleaned or inspected by cleanup.

Final branch r3-a2-digest-v2-20261007, HEAD b882137cc7f3ef7b4fb3e3a189b3e90b49bf0fc0; only `?? tasks/R3_E3_REVIEW_FIX6_SOL.md`; no tracked/staged changes, commit or push.

## Handoff

- **Current status:** REVIEWING; FAIL. G1/G2 fixed; G3/G4 P2 block acceptance. POSIX/B3 retention explicit safety residuals, not successful cleanup/live qualification.
- **What was already done:** Five-path delta/class/sibling review, 353 Windows CPU passes, 12 native-handle leak reproductions and six independent positive controls, 87 retaining-adapter contract failures across 93 cases, explore property, three killed mutants, research/configuration/literal audit, scoped cleanup attempt. No tracked edit/publication.
- **What the next agent must do:** PM merge/triage with Claude review. Preserve ownership across pre-release/uncertain closure; add both close boundaries to native regression tests. Adapt shared CPU contracts to POSIX refusal/retention rather than skips; obtain bounded Ubuntu evidence at integration. Keep Linux incompleteness and retained B3 scratch explicit in acceptance/operator records.
- **What must not be repeated:** Pathname fallback, weak identity/delete sharing, nested overwrite, handle retry without release/identity evidence, broad suite/unchanged mutants, live/provider/GPU/network/secret work, protected/shared deletion, cleanup-policy bypass, tracked edit, reviewer commit/push.

VERDICT: FAIL
