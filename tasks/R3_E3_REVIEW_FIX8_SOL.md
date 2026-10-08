# R3-E3 fix 8 independent Sol review

**VERDICT: PASS.** G5 is fixed in `b2e0ae5..af8d4f2`. No proven blocking delta defect or changed-line regression was found. The four requested failed-reap schedules and uncertain-launch control retain every registered tree; successful closure and pre-start failures still remove owned scratch. This verdict covers CPU/source and Windows filesystem contracts, not live process-containment or inference qualification.

Fresh reviewer assignment: GPT-6.1 Sol, high effort, round 1 of the new attempt chain; 2026-10-08. Reviewed HEAD at start: `af8d4f27afdc42507fbfb093c2fbaa458f57e9cc`; branch: `r3-a2-digest-v2-20261007`. The parallel Claude report contents were not read and the reviews were not coordinated. No existing tracked file, index, commit or push was changed; this new report is the requested deliverable.

## Scope and review plan

Reviewed all three delta paths, fix-7 Sol G5 report, fix-8 handoff/research/audit, relevant E3 callers, B3 identity/removal code, configuration, scoped tests and finalizers. Plan executed: inspect launch/closure state and unwind order; replay the specified schedules through the authorized suite; probe additional lifecycle/evidence boundaries; audit every E3 removal/finalizer and all cleanup fields; check preservation of fix-7 items; run three targeted mutants; inventory only reviewer-owned scratch.

The worktree rules are release 0.21 and its AGENTS.md/CLAUDE.md are byte-identical. Parent-workspace release 0.22 rules were read and reconciled; their lean-record/no-redundant-verification requirements apply. This assignment authorizes only the new review report, so central tracked plans/status/lessons were not edited. No skills or additional agents were invoked.

**Configuration impact:** review only; no implementation or configuration edits. The delta adds mandatory lifecycle state and cleanup diagnostics, not deployment choices. Existing `ComparisonConfig` in `src/image_correction/embedding_comparison.py`, `configs/evaluation/r3-e3.example.yaml`, embedding service schemas/profiles, backend interpreter/profile/port and manifest bindings remain authoritative. Configuration and literal rows appear below.

**Research required before code:** no runtime edit authorized. Verify the project-owned reaper contract, launch uncertainty, error precedence, tree authority and sibling cleanup consumers; reuse recorded primary-source evidence without network research.

| Research evidence | Source/version and read form | Finding | Evidence class |
|---|---|---|---|
| Closure and launch contract | Raw E3 script at af8d4f2:484-530, 1155-1178 | Reaper waits for parent and sampled descendants, raises on remaining descendants; wrapper accepts closure only after returned zero-descendant evidence. Launch attempt is recorded before Popen. | source-verified |
| Destructive authority | Raw `b3_cluster_smoke.py:729-826` at af8d4f2; decision 170b in handoff | Registered private-tree identity/containment/link preflight is separate from process-user closure. The new gate covers B3, cache and temp trees together. | source-verified / user decision |
| Exception and shared-file lifecycle | Raw failure_scope/staged_input/ExitStack/owned_process at af8d4f2; task fix-6/7 Win32/Python tables, Python 3.12.10 | Preserve the exception reaching variant finalization; append ordered secondaries; shared aliases retain their existing ownership-bound removal semantics. | source-verified / documented reuse |
| Independent boundary evidence | Authorized suite and reviewer probes below; psutil 7.2.2 | Failed/interrupted reap and uncertain launch retain bytes; successful real-reaper control removes all trees; evidence-write faults preserve primary identity. | experiment with labelled process/resource/HTTP doubles |

The handoff has the required pre-code research and Configuration impact sections and a completed Configuration audit. Existing upstream documentation was reused, not newly fetched. No new external API, version or argument was introduced by the delta.

## Findings and class disposition

**Findings: none.** No P0-P3 defect is asserted. There is consequently no defect reproduction/minimal-fix request.

| Class / location | Exact schedule and observed versus expected | Disposition |
|---|---|---|
| G5: removal before owned-process closure; script:1155-1165, 1346-1357 | Tracked `reap_runtime`, `reap_permission`, `reap_interrupt`: the reaching RuntimeError/PermissionError/KeyboardInterrupt object survives; all three child-byte payloads remain identical, counter is zero, three retention paths/reasons are recorded, processes_closed=false. Free port and returned VRAM do not authorize removal. | Reproduced fixed |
| Same class, native reaper remaining branch; script:484-515 | `reap_remaining` calls actual reap_tree with labelled psutil/child doubles; descendant remains after kill and actual remaining-descendant branch raises. All three trees survive and no exit/forced/descendant success metadata is fabricated. | Reproduced fixed |
| Launch uncertainty; script:1167-1178 | Tracked `start` PermissionError plus reviewer KeyboardInterrupt/CancelledError constructor faults: attempted=true, started=false, closed=false; no pid/exit/descendant result, real error class, zero removal and three retained trees. | Reproduced fixed |
| Affirmative closure / no-start controls; script:1346-1347 | Tracked success/request/timeout/interrupt/child_exit/configuration/doctor controls and reviewer successful actual-reaper control remove registered trees. Reviewer nested dummy TLS files disappear with an exact measured byte count, including when stop or resource finalization fails. | Reproduced fixed; no new success-path leak |
| Diagnostic accuracy / precedence; script:1066-1070, 1155-1178, 1298-1381 | Missing/nonzero returned descendant evidence refuses closure; exceptional remover omits unknown removed-byte count. Reaper plus resource plus post-write evidence error keeps primary identity and ordered OSError, ValueError secondaries. Reviewer pre-write PermissionError/KeyboardInterrupt leaves cleanup.json absent, preserves the same reaper primary, and records the write class in failure.json. | Reproduced fixed |

Tracked schedules run in the suite command below, including the four G5 cases and start; no superseded original fix-7 probe was redundantly replayed. Reviewer probes extend the tracked harness through interception of labelled boundaries and call production run_variant, staging and OwnedScratch.remove. Their TLS-shaped bytes are dummy test data under `dummy-tls/`; they create/read no `.secrets` directory and do not qualify TLS cryptography or live services.

## Sibling removal/finalizer sweep

Inventory: `rg --files scripts -g '*e3*'` finds comparison and dataset-builder scripts. `rg -n 'finally|remove\(|unlink\(|rmtree|close|Popen'` and raw context inspection identify:

| Owner/path | Gate / result |
|---|---|
| run_variant / OwnedScratch.remove, script:1347 | Sole E3 recursive tree removal. No launch attempt or affirmative reaper completion required. The same gate covers B3 disposable material/leases, configured private cache and configured temp. No other tree-removal bypass found. |
| staged_input / variant_profile / tracked_inputs, script:196-395 | File aliases use the unchanged handle-bound adapter and all-owner finalization, not the private-tree remover. Retained input/profile snapshots remain evidence. Failed process closure can leave a late child unable to reopen a removed alias; this unchanged fail-closed behavior is distinct from private-tree deletion and was explicitly disclosed in the author handoff. |
| owned_process / stop / reap_tree, script:484-530 | Reap is still attempted when stop fails. Closure is recorded after the returned evidence check. Existing owned_process exception selection can replace the body error with a reaper error; unchanged and disclosed. The new finalizer preserves that reaching error, as assigned. |
| Sampler/resource finalizer, script:1073-1090, 1298-1340 | Sampler stops/joins independently and writes retained output evidence. Port/VRAM, sampling and exit-status observations do not set closure or bypass the removal gate. Successful closure still permits deletion if resource validation fails. |
| Child serving/service close/lifecycle/allocator writers, script:927-947 | No scratch tree removal; service close and child evidence remain separate acceptance gates. Parent process closure does not fabricate a successful child-lifecycle record. |
| Parent evidence-hashes finalization, script:1546 onward | Writes/hashes retained run evidence; does not delete trees. |
| Dataset builder | Writes deterministic synthetic fixture files; no process launch or cleanup deletion. Not executed. |

**cleanup.json audit:** attempted/started/closed are distinct; pid is observed only for a returned process; exit_code/forced/descendants_remaining require accepted reaper evidence; start/closure error fields reflect actual exceptions. Port/VRAM may truthfully be true with closed=false. Resource observations are absent when probing fails before assignment. Zero scratch_removed_bytes means removal was not attempted; successful remover return records its measured count; remover exception leaves the count absent. `scratch_cleanup_failed` lists conservative candidate paths, including paths already removed before a partial failure, as disclosed; it does not certify that all still exist. Evidence persistence failure does not claim that cleanup.json was saved.

## Fix-7 preservation and coverage

| Dimension | Evidence / disposition |
|---|---|
| G3 handle retention, uncertain release, no blind retry | fix7 native and labelled release schedules passed; adapter bytes unchanged. |
| G4/F1 unsupported platform preflight/shared contracts | fix7 parent/variant forbidden-operation preflight and platform contracts passed. New state/removal code remains behind require_removal_support. Actual Ubuntu/POSIX execution not_run. |
| F2 portable typing/ABI | No adapter/type/ABI byte changed; author's dual-platform checks reused. No suspicion warranting a redundant static rerun. |
| F3 tracked_inputs evidence scope and derived capacity scope | Authorized hash-scope suite passed; scope declarations and production digests unchanged by fix8. No evidence rebinding. |
| Decision 170b private-tree identity/link authority | fix7 scratch contracts plus actual remover in reviewer probes; registration, preflight and containment unchanged. Closure gate adds no namespace authority. |
| Prior surviving-mutant controls / ignore grammar | fix7 capture/flags/registry/native controls and generated-name checks passed; those bytes unchanged. |
| Correctness / exception / cancellation / partial setup | All tracked variant modes plus seven extra reviewer schedules passed; primary identity and ordered secondary errors checked. |
| Security / secrets / evidence / directories | No actual secrets, model/provider/network/GPU calls. Canonical venv read-only; origin asserted in workers/probe/mutant drivers; private paths and evidence snapshots retain existing admission/binding. |
| Configuration / retained literals | Audit below passes; no hidden material default or ignored new setting. |
| Algorithm/model/provider/device/concurrency/quality/performance | Delta changes no selection, algorithm, topology or admission budget. Authorized CPU comparison/child contracts passed. No live/quality/performance claim. |
| Documentation / scope / Git | All delta lines and handoff checked; docs accurately disclose uncertain launch, reaper evidence and partial-removal semantics. Initial working tree clean; only requested new report untracked at completion. |

## Row-by-row Configuration audit

All unchanged rows below refer to `ComparisonConfig`, the E3 example and existing embedding service profiles; they are inventoried to establish that the mandatory safety repair introduces no deployment choice.

| Value or behavior | Configuration/source and validation | Example/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|
| Model family/variant/task/format | Existing backends/embedding schemas; unchanged | E3 / Qwen / Gemma examples | Profile/overlay/identity contracts | configurable |
| Approved artifact identity | Existing manifest_binding and verified hashes | Existing manifests/profiles | Binding/bootstrap/verified-buffer contracts | artifact-bound |
| Provider/endpoints/port/profile/interpreter/model paths | Existing root/endpoint/path admission | Same examples | Non-default roundtrip/overlay/path contracts | configurable |
| Device/dtype/RAM/VRAM | Existing topology and resource bounds | Same examples | CPU-reference/overlay/baseline/return controls | configurable |
| Workers/concurrency/batch | Existing service and comparison capacity fields | Same examples | Non-default roundtrip/latency/child/capacity controls | configurable |
| Geometry/steps/guidance/strength/seed | Editor settings N/A; existing embedding/calibration settings unchanged | E3 calibration | Roundtrip/calibration/ranking contracts | configurable |
| Retry/deadline/shutdown/poll/sample/lease | Existing positive/cross-field validation | E3 example | Timeout/non-default settings; reaper 7.0-second override | configurable |
| Source/cache/temp/output directories | Existing resolve_paths containment under configured root/.cache/.tmp/runs | E3 example | Paths/overlay/environment/three-tree schedules | configurable |
| process_start_attempted false/true | script:1067,1168; set before constructor | cleanup.json in configured output | Pre-start configuration/doctor; permission/interrupt/cancellation launch faults | safety-bound |
| process_started false/true | script:1068,1176; set after Popen returns | cleanup.json | Start faults versus known-child schedules | safety-bound |
| pid | script:1177; returned process pid | cleanup.json | Missing on uncertain start; exact labelled pid on started child | protocol-bound |
| processes_closed false/true | script:1069,1161; only after accepted reap | cleanup.json | Four G5 failures; missing/nonzero evidence; successful real reaper | safety-bound |
| descendants_remaining zero requirement | script:1158; no closure without explicit zero | Existing reap_tree evidence | Real remaining branch; missing/nonzero controls | safety-bound |
| start/closure error-class fields | script:1163,1174; actual exception classes, only applicable failures | cleanup.json | Runtime/permission/interrupt/cancellation launch/reap schedules | protocol-bound |
| Closure-refusal message / owned_process_closure_unconfirmed | script:1159,1353; mandatory diagnostic, no configurable bypass | cleanup/failure.json | Exact tracked error/path/reason assertions | protocol-bound |
| Removal authorization | script:1346; no attempt OR affirmative closure | All existing E3 profiles | Pre-start/success/reap/start/resource/stop controls | safety-bound |
| scratch_removed_bytes zero / successful / omitted | script:1347,1349; no-removal zero, accepted remover return, absence on partial uncertainty | cleanup.json | Failed reap/start; successful measured dummy TLS count; scratch_before/after/request_scratch | protocol-bound |
| scratch_retained tree paths/reasons | script:1350-1366; registered-tree inventory | cleanup.json | Three byte-identical payloads, exact paths; partial-removal diagnostics | safety-bound |
| Port/VRAM/exit evidence separate from closure | Existing resource/reap fields; no new resource setting | cleanup.json | Free/baseline failed-reap schedules; resource error after successful closure | safety-bound |
| Test fault classes/messages/PIDs/bytes/mutant booleans | Labelled tests/reviewer-only scratch | No deployment profile | CPU schedule/probe/mutant oracles | test-only |

Field names/messages/counter representation are protocol-bound; state booleans and zero-descendant/removal requirements are safety-bound. No unclassified retained runtime literal or defect category was found. No new configurable value requires a new example/profile override.

## Commands and evidence

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python 3.12.10 x64, pip 25.0.1, psutil 7.2.2, pytest 9.1.1. `WT` is this worktree; `R=WT/.tmp/review-e3fix8`. Every pytest command uses forward-slash `PYTHONPATH=WT/src` and `-o pythonpath=WT/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP/TMPDIR=`R/temp`; Hypothesis storage and pytest caches are under R. CUDA_VISIBLE_DEVICES=-1 and HF/Transformers/dataset offline flags are set. No environment install or mutation.

```powershell
. .tmp/review-e3fix8/environment.ps1
& $reviewPython .tmp/review-e3fix8/origin.py
& $reviewPython -m pytest tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_e3_fix7.py tests/unit/test_e3_fix6.py tests/unit/test_e3_fix5.py tests/unit/test_evidence_hash_scopes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix8/pytest-cache -n 2 --basetemp=.tmp/review-e3fix8/pytest-suite -q
& $reviewPython -m pytest .tmp/review-e3fix8/test_review_probes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix8/pytest-cache -n 0 --basetemp=.tmp/review-e3fix8/pytest-probes-final -q
& $reviewPython .tmp/review-e3fix8/mutants.py
git diff --check b2e0ae5..af8d4f2
```

Reports/sources under `R/reports/`:

| Check | Actual result |
|---|---|
| Authorized six-module suite, suite.txt | **558 passed**, 59.83 s |
| Added probes, probes-final.txt | **7 passed**, 3.08 s |
| M1-unconditional: delete without closure gate | **Killed**, 5 failures on lost child bytes: RuntimeError, PermissionError, KeyboardInterrupt, actual remaining branch, uncertain launch |
| M2-resource-proof: authorize via port/VRAM | **Killed**, 1 failure on deleted child bytes despite failed reap |
| M3-never-remove: disable all removal | **Killed**, 1 failure on existing tree after successful closure |
| Mutation provenance, mutants.json / M*.txt | Exact selected-script paths, hashes, commands and exit 1; no collection/import failure counted as kill. Only script copies changed; package source remained WT/src. |
| Probe reproduction, probe-sources.txt | Environment, origin assert, final probe and mutant driver sources archived |
| Reviewed-byte binding, reviewed-hashes.json | SHA256 of all three delta files saved; no tracked edits |
| Diff / Git checks | Reviewed delta diff --check passed; branch verified; initial status clean. External HEAD advance to 1b2eafa31b8ffb7a7bd17e81479b406bbad074b2 adds only the Claude report; all three reviewed-file SHA256 values remain unchanged. No reviewer commit/index/push operation. |

One initial reviewer probe invocation reversed the existing harness's config/tmp_path arguments and failed before exercising runtime behavior. `probes.txt` is setup failure only; the corrected call's seven passing probes are the acceptance evidence. Two apply_patch attempts could not create the reviewer-only file; native Set-Content created it. A PowerShell generic SequenceEqual comparison had a parser error; a byte-string comparison subsequently verified worktree rule equality and identified the newer parent rules. These tool/setup failures are not product defects or test/mutant evidence.

**not_run:** live E3/service/process-containment qualification, actual model inference, GPU/hardware/VRAM discovery, provider/network/paid calls, downloads, artifact loads, real credential inspection, dependency/driver work, Ubuntu/POSIX runtime/CI, full repository suite, lint/type reruns (author evidence reused; no suspicion), new retaining-platform full simulation (unchanged preflight), original superseded G5 probes/historical replay (now tracked; author's replay inspected), unrelated old mutants, evidence rebinding, central records, commit and push. The CPU doubles and real Windows filesystem contracts do not establish live GPU, quality, throughput or orphan-containment results. Broader reaper containment redesign is outside this delta.

## Scratch disposition and handoff

All reviewer test/static/mutant subprocesses completed; no service was launched. `scratch-inventory.json` excludes any top-level tree containing models/.venv/.secrets/runs or a link/reparse barrier; protected directories were not traversed. Five test/mutant trees have 335 protected barriers and remain outside authorized deletion. Eligible scratch totals 156,434 known bytes; the small cited reports are retained.

A single native PowerShell Remove-Item request validated absolute workspace/reviewer-root containment and preflighted every eligible target for links/protected names. **Automatic approval review rejected the deletion as "blocked by policy" before execution. Zero bytes reclaimed; all reviewer scratch remains.** No retry, alternate deletion mechanism or escalation was attempted. PM cleanup remains conditional on policy, ownership and absence of running users.

- **Current status:** DONE for this independent review; **PASS** for fix8 delta in CPU/source/Windows filesystem scope. PM acceptance and the parallel Claude result remain separate.
- **What was already done:** reviewed every delta dimension and sibling cleanup path; replayed four G5 schedules and uncertain launch; 558 authorized tests plus seven added probes passed; three mutants killed; configuration/research/diagnostic audits completed; scratch inventoried.
- **What the next agent must do:** PM reconciles the two independent reviews, updates acceptance records and handles separately authorized integration/live qualification; remove only eligible reviewer scratch when policy allows. No runtime fix is requested by this review.
- **What must not be repeated:** use port/VRAM as closure proof, remove scratch after uncertain launch/reap, fabricate successful cleanup fields, discard the reaching primary, weaken fix7 native/file/evidence authority, inspect actual .secrets, run unauthorized live/GPU/model/provider/network work, rebind historical evidence, delete foreign/protected scratch, commit/push or redundantly replay unchanged checks.


