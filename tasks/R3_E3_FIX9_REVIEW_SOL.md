# R3-E3 fix 9 independent Sol review

**VERDICT: PASS** for the requested delta in CPU/source scope. No P0-P2 findings. Real inference, numerical precision, resource usage and process/VRAM return on hardware remain unqualified.

- Reviewed commit: `7bf7d52f1d24098820039e9c4f0fe1f4ff5f28a5`.
- Base: `00eb3c5ddaafdd68edf08dd8b998ad07fc4e25de`; branch: `r3-a2-digest-v2-20261007`.
- Assignment: fresh GPT-6.1 Sol reviewer, high effort; subsequent Claude review is separately owned.
- Scope: all seven changed paths, their service/backend/lifecycle callers, the fix-9 brief/research/audit and updated live command. No tracked edits, commit, push, GPU discovery, model load, network/provider calls or credential inspection. This requested report is a new untracked file.
- Evidence: **692 allowed tracked tests passed**, **69 fresh behavior probes passed**, and **one corrected runtime-only hash probe passed**. Three reviewer mutants were killed by focused invariant failures, not collection errors.

## Findings

### Blocking findings

None. The sibling sweeps and limitations below apply to this delta; PASS does not qualify a live run.

### P3: saved test-file hash is stale (nonblocking)

- **Class:** acceptance-report metadata drift.
- **Location:** `.tmp/e3fix9/reports/accepted-source-hashes.json:5`, referenced by the handoff's evidence description at `tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md:1741`.
- **Steps:** read the saved six-file hash inventory; hash each corresponding current file; independently hash `git show 7bf7d52:<path>`. No tracked file was changed by this review.
- **Observed:** `tests/unit/test_embedding_comparison.py` is saved as `e365c14711ca1b1c8b66869d26453190ee0873b0bf8b834e86a6a06db32e451b`, but its committed/current SHA-256 is `d74cca458c287e8e34afa6a740beef6bcec54075ca35c2abf4ff93db77da5558`. LF normalization does not explain the difference.
- **Expected:** any report claiming exact final tested-file binding names the bytes actually reviewed/tested.
- **Evidence:** reproduced by the first fresh hash probe. All five sibling entries match current and committed bytes, including all runtime/config entries. The current test file was rerun in the 692-test review suite; no runtime evidence was rebound. The stale report does not invalidate this review's independent tests.
- **Root cause / minimal fix:** the saved manifest predates the final test-file bytes; the precise editing sequence was not inferred. PM should append a separate corrected manifest for the committed candidate and qualify the old report's binding. Preserve the existing historical report rather than rewriting it.
- **Sibling sweep:** all six manifest entries, Git blobs, raw/LF hashes. Runtime hash reuse passed; do not reuse the old test-file hash as final acceptance evidence.

## Precision and lifecycle trace

The checked-in reference explicitly selects enabled/CUDA/float32/TF32=false. `measure_variants` calls `run_variant` with `reference=True` and `cpu=False` (`scripts/r3_e3_compare_embeddings.py:1530`). `overlay` selects `cfg.reference.dtype` and retains the GPU budget/host-lease path (`:1079`). The parent sends `--allow-tf32 false` and removes `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE` from that child's environment (`:1264`).

Inside the service child, `_child` reads the validated, hash-bound profile, imports torch, calls `tf32_policy` and records selected device/IDs/dtype plus both readbacks (`:953`). Both setters run before `compose_managed_embedding_service` (`:977`), before any lazy embedding model request. `tf32_policy` refuses an ineffective setter (`:538`). This is the child that owns the ASGI composition and embedding service, not the parent or a separate TF32-only process.

Production composition selects the Gemma factory and wraps it with the lease (`embedding_server.py:548`, `:559`). The scheduler uses asyncio tasks, the Gemma loader uses `asyncio.to_thread` (`embedding_gemma2_backend.py:166`), and inference uses its `ThreadPoolExecutor` (`:321`, `:353`): these do not spawn a second model process with different backend flags. `_load` resolves the selected torch dtype and passes it to `AutoModel.from_pretrained(dtype=...)` (`:196`, `:233`); `_encode_sync` uses that dtype for floating inputs and executes under inference mode, with no added autocast (`:400`, `:412`). Float32 admission doubles the approved weight floor before RAM/VRAM checks (`:775-802`). No precision/budget fallback was found.

The parent compares served identity dtype against the overlay, then requires the child's selected device/IDs/dtype and all three requested/observed TF32 fields to agree before the first embedding (`runner:1333-1346`, `reference_precision_evidence:553`). The record is retained in `child-environment.json`, `precision.json`, and successful `result.json.variants`. These are child policy/configuration evidence; actual tensors, GPU kernels and numerical drift still need the authorized live run. Child tests deliberately do not load a model.

The GPU reference goes fifth, after cooldown ordinal 4. All variants complete synchronous `run_variant` teardown before the next cooldown/launch. A fresh five-position failure probe proves any previous variant failure stops the schedule. Lease acquire precedes inner backend load; successful release follows backend close (`gpu_lease.py:496`, `:541`). The reference uses the same lease machinery as the other GPU variants. Lease directories remain variant-private, as before this delta; this review does not claim a shared lock namespace with unrelated external services.

Fix-8 reaping and deletion guards remain intact: uncertain Popen/reaper ownership retains scratch; only proven process closure authorizes owned scratch deletion; forced/nonzero exit, sampler, port and VRAM-return failures still refuse success. Handle-bound staging cleanup and first-error aggregation are unchanged. The standard/reference fault matrix exercises the changed call path with requests, timeout, interrupt, start failure, missing/nonzero closure evidence and secondary cleanup faults.

## Coverage table and sibling sweeps

| Dimension / class swept | Evidence examined or exercised | Result |
|---|---|---|
| Child float32/TF32 policy placement | `_child` through composition/factory/inference; eight child device/dtype/flag cases; R1 | PASS in source/CPU contract scope; no live numerical claim |
| Both TF32 flags and override exclusion | Both setters/readbacks; ineffective setter refusal; parent launch assertions; author M3/M4 logs | PASS |
| Evidence identity and precision mismatch | Eight parent mismatch cases including integer 0/null flags; eight fresh positive projections; R2 | PASS; wrong device, IDs, dtype or TF32 fails before first request |
| Float32 resource admission | Real overlay/assembler and `_admit_resources`; float32/bfloat16 floor-minus-one/exact-floor inventory doubles | PASS; no budget inflation; hardware headroom unmeasured |
| Cooldown/lease ordering | Three schedule cases; five fresh failing positions; wrapper acquire/load/close/release trace; author M5 | PASS; CUDA reference gets ordinal 4; no later launch after failed closure |
| Truthful directories/result/drift keys | Reference name property; schedule keys; regular dtype preservation; unsafe dtype-name rejection | PASS; CPU/bfloat16 are not labelled CUDA/float32 |
| CPU reference | Real schema/assembler; VRAM=0, CPU device, no GPU sharing; real scheduler/HTTP adapter with admission/model doubles | PASS in contract scope; actual CPU inference not_run |
| Reference validation | Each required field/block; legacy key; strict booleans; extra keys; aliases; float16; enabled/disabled fresh matrix | PASS; missing/invalid fields refuse even when disabled |
| CPU with allow_tf32 | CPU float32/bfloat16 and true/false child/overlay matrices | Accepted explicitly; flags set/recorded as requested; CPU computation does not use TF32. No requirement to reject CPU+true is recorded in decisions 178a/179 |
| Non-default overrides | enabled=false, device=cpu, dtype=bfloat16, allow_tf32=true; runtime projection/schedule controls | PASS |
| Disabled reference | Four-variant schedule; no absent result lookup; drift not_run; invalid-disabled controls | PASS |
| Safe HTTP evidence | Actual httpx 0.28.1 source; 400/503/504 tests; fresh 301/400/503/599 causes | PASS; numeric status plus exact code allowlist only |
| Hostile HTTP shapes / data disclosure | Malformed/deep/oversized/unread bodies, invalid encodings, nested/numeric/bool codes, aliases/NUL, private body/header/URL markers; Hypothesis exact-code property; R3 | PASS; no arbitrary HTTP body/message/header/URL persisted |
| Failure chaining / fixed messages | Cause/context, closure fixed reason, bounded cycles/depth, failure writer refusal and primary error preservation | PASS; new fixed messages are project-authored; old CPU wording updated |
| Fix-8 reaper/uncertain ownership | Standard/reference lifecycle matrix and reaper tests | PASS; missing/nonzero closure evidence retains scratch |
| Fix-5/6/7 staging/deletion | Handle/identity/replacement/permission/fault regressions; frozen-byte consumers and real Git bindings | PASS; no tracked cleanup implementation changed |
| Hash scopes / immutable authority | `test_evidence_hash_scopes.py`, tracked-input tests; `source_hashes` includes every package module and separate runner SHA-256 | PASS; historical run was not rebound |
| Research and configuration gate | Fix-9 tables, source APIs and row audit below; actual selected Gemma torch source | PASS; explicit profile defaults, no new production service setting |
| Docs/operator command | Task:1641 onward, profile, command:1799-1807, parent decisions 178/179 | PASS for this attempt; PM owns integration docs and live rerun |
| Security / scope / platform | Offline environment, origin checks, synthetic boundaries, Windows execution; no secrets access | PASS; Linux live/CI/hardware not_run |

## Research evidence

Primary evidence is installed source or project-owned source; no external lookup/network was performed. The author recorded its research before runtime edits at task lines 1660 and 1678.

| Question | Source/version | Read form / finding | Evidence class |
|---|---|---|---|
| Why did run 5 fail? | Named immutable run's CPU `profile.yaml`, `failure.json`, `child-lifecycle.json` | Raw, selected public fields only: CPU/float32 retains 3,221,225,472 VRAM bytes; HTTPStatusError has no numeric status field; admitted/completed=1, observed inputs=1, closed workers=0 | Existing live artifact; root cause supported by source |
| How are selected TF32 flags applied? | Gemma environment `torch/version.py` and cuda/cudnn backend source, torch 2.14.0+cu130, Git version `08187d9e0fba026dc8217405802ab5381dc88d90` | Raw: boolean cublas/cuDNN setters/getters exist in the environment actually chosen for the Gemma child | Source-verified; setters not exercised against CUDA |
| How is embedding precision selected? | `embedding_gemma2_backend.py:166-256,321-416`, reviewed commit; task's N060 source research | Raw: selected dtype supplied to loader and floating inputs; same-process threads; float32 admission multiplier | Source-verified; no model load |
| How do leases wrap compute? | `embedding_server.py:543-560`, `gpu_lease.py:486-556`, reviewed commit | Raw: acquire before load, release after close, failed close strands/refuses; CPU has no lease | Source-verified |
| How can HTTP failures be projected safely? | Canonical httpx 0.28.1 `_models.py:636,794,831`, `_exceptions.py:258,297,340` | Raw: messages may contain URL/redirect header; content may raise StreamError; JSON parsing is bounded by the new projection | Source-verified plus labelled CPU experiments |
| What are the user decisions? | Parent `tasks/STATUS.md:285-286` | Raw: decision 178 GPU float32 with TF32 disabled; decision 179 selectable precision, no unreviewed Qwen baseline switch | Recorded user decision; not a new reviewer assumption |

## Configuration audit

All four reference fields are required. Float32/false are explicit example values, not missing-field fallbacks. Existing profile values are retained unless derivation is listed. Test names refer to `test_embedding_comparison.py` except where specified.

| Operational value/behavior | Authority/configuration path | Validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|---|
| Reference enable | `reference.enabled` | Required StrictBool | E3 enabled=true | nondefault override; disabled schedule; fresh invalid-disabled cases | configurable |
| Reference device | `reference.device` | Required cuda/cpu literal | E3 cuda | CPU/cuda overlay/child; fresh gpu/CUDA/cuda:0/CPU aliases refused | configurable |
| Reference dtype | `reference.dtype` | Required float32/bfloat16; no float16 | E3 float32 | bf16 override; float16/aliases refused including disabled; admission floors | configurable |
| Reference TF32 | `reference.allow_tf32` | Required StrictBool | E3 false | true override; integer/string/null refusal; child matrix/R1 | configurable |
| Old reference boolean | `ComparisonConfig` extra=forbid | No legacy fallback | Removed from E3 | legacy key/block absence controls | protocol-bound |
| Regular model dtype | `knowledge.embedding.dtype` | Existing family/service schema | Existing Qwen fp16/Gemma bf16 | regular variants preserve five permitted family/dtype combinations | configurable |
| CPU device IDs | Derived from reference.device | Validated service/managed settings | CPU overlay [cpu] | real overlay/child matrix | protocol-bound |
| CPU VRAM reservation | Derived CPU invariant | Exactly zero; backend rejects nonzero | CPU overlay | first request with inherited 1 byte/3 GiB; author M1 | safety-bound |
| CPU GPU-sharing field | Derived from reference.device | None for CPU | CPU overlay | CPU/cuda matrix | safety-bound |
| GPU lease mode | Existing `gpu_sharing` derivation | host_lease via production factory | E3 overlay | real assembler; composition source trace | protocol-bound |
| Lease directory | Derived owned run directory | Contained project-local scratch | E3 overlay | path/ownership regressions | safety-bound |
| Lease timeout | `lease_seconds` | Positive, less than request deadline | E3 30.0 | existing nondefault roundtrip/overlay tests | configurable |
| Child TF32 argument | Reference policy -> `--allow-tf32` | CLI true/false vocabulary | command.json | Popen boundary and child matrix; author M4/R1 | protocol-bound |
| Inherited forced TF32 override | Explicit reference policy | Remove override only for reference/legacy CPU | Child environment | Popen env assertion | safety-bound |
| Non-reference TF32 absence | Child option absent | Observe without setter | Regular variants | None control and no-option launch assertion | protocol-bound |
| Matmul TF32 flag | `reference.allow_tf32` | Setter and exact boolean readback | Child precision record | policy tests, child matrix, ineffective setter | configurable |
| cuDNN TF32 flag | `reference.allow_tf32` | Same exact readback | Child precision record | policy tests, child matrix, author M3 | configurable |
| Parent precision acceptance | Overlay plus child evidence | Device/IDs/dtype equality; three exact booleans | precision.json | eight refusal cases/eight fresh matches; R2 | safety-bound |
| Cooldown duration | Existing `cooldown_seconds` | Finite >=300 seconds | E3 300.0 | nondefault cooldown test | configurable |
| Reference cooldown ordinal | Existing variant order | Extra CUDA cooldown only | Fifth variant | schedule and five fail-stop positions; author M5 | protocol-bound |
| Variant/result/drift names | Selected and verified device/dtype | Enumerated dtype before path construction; reference key equality | E3 evidence names | property/schedule/unsafe-name refusal | protocol-bound |
| Disabled drift evidence | `reference.enabled` | No indexing missing reference | paired-summary.json | disabled schedule | protocol-bound |
| HTTP status field | HTTPStatusError response | Numeric library status preserved at causal node | failure.json | status matrices/real scheduler 503 | protocol-bound |
| HTTP service code vocabulary | `SAFE_SERVICE_ERROR_CODES` | Exact project code allowlist | failure.json | Hypothesis/hostile controls/R3 | protocol-bound |
| Unknown-code marker | Diagnostic projection | Fixed unrecognized_service_error | failure.json | malformed/unknown/unread/overbound cases | protocol-bound |
| Diagnostic body parse bound | `MAX_FAILURE_BODY_BYTES` | <=4096 before JSON parsing; no stream read | Diagnostic protocol | oversized/deep/unread controls | safety-bound |
| Failure-message retention | `SAFE_FAILURE_MESSAGES` | Fixed project strings only | failure.json | private-marker, closure and precision controls | safety-bound |
| Family/variant/task/format/provider/model paths | Existing bound profiles/manifests, unchanged | Existing identity/artifact/path closure | Qwen/Gemma profiles | tracked inputs and hash scopes; no new substitution | artifact-bound |
| Device/RAM/VRAM topology and weight floor | Existing resource settings; explicit reference dtype | Float32 doubled floor, existing budgets, CPU zero invariant | Same service profiles | real admission doubles and overlay preservation | configurable |
| Workers/concurrency/batch/capacity | Existing E3/service settings, unchanged | Existing one-worker/capacity checks | Same profiles | nondefault settings/overlay/lifecycle tests | configurable |
| Request/start/stop/poll/resource/sample deadlines | Existing E3/service settings, unchanged | Existing finite/deadline/capacity validators | E3 example | setting overrides and lifecycle fault matrix | configurable |
| Cache/temp/output directories | Existing E3 paths, unchanged | Containment and owned cleanup | E3 example | paths/tracked-input/fix-5/6/7 tests | configurable |
| Lifecycle unload/closure/VRAM return | Existing explicit profile and configured gates | Warm residency refused; closure required | Same profiles | standard/reference fault matrix; no new warm default | safety-bound |
| Calibration/repetitions/seeds/inference limits | Existing E3 configuration, unchanged | Existing ordered/finite/statistical validators | E3 example | nondefault calibration/settings tests | configurable |
| Synthetic inventories/process/model/HTTP objects | Labelled tests/probes only | No live backend or hidden success endpoint | Test-owned fixtures | reviewer suite/probes/mutants | test-only |

There is no new editor geometry, guidance, steps, strength, training, model format, endpoint or deployment setting in this delta. Retained internal device/dtype/flag/variant/evidence tokens are protocol-bound; parser/closure/root/CPU-VRAM/override/readback restrictions are safety-bound; selected profile values are configurable; immutable approved weight identities are artifact-bound; doubles are test-only. No unclassified or hidden material runtime default was found.

## Commands and results

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python 3.12.10, pip 25.0.1, pytest 9.1.1, pydantic 2.13.5, httpx 0.28.1. Both canonical/Gemma torch source versions were checked without importing a live model or querying hardware.

All test invocations used `-B -s`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH=WT/src` and `-o pythonpath=WT/src`, `-n 2`, and reviewer-local TEMP/TMP/TMPDIR/basetemps/cache/Hypothesis paths. CUDA visibility was disabled and Hugging Face/Transformers offline flags set. Parent and worker imports assert this worktree's `image_correction` origin. A reviewer fixture hook redirected the shared `project_tmp` fixture into reviewer scratch so hash tests did not populate the unrelated `.tmp/tests` area.

Here WT denotes `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2`, R denotes `WT/.tmp/review-e3fix9-sol`, and PY denotes the canonical interpreter above. The invoked PowerShell wrapper sets the environment and runs `PY -B -s R/run_tests.py`; archived wrapper/pytest sources and probe definitions remain under R/reports.

```powershell
& ./.tmp/review-e3fix9-sol/run_tests.ps1 -TestArgs @(
  'tests/unit/test_embedding_comparison.py',
  'tests/unit/test_embedding_comparison_child.py',
  'tests/unit/test_e3_fix5.py', 'tests/unit/test_e3_fix6.py',
  'tests/unit/test_e3_fix7.py', 'tests/unit/test_e3_tracked_inputs.py',
  'tests/unit/test_evidence_hash_scopes.py', '-q')
& ./.tmp/review-e3fix9-sol/run_tests.ps1 -TestArgs @(
  '.tmp/review-e3fix9-sol/test_review_probes.py', '-q')
& ./.tmp/review-e3fix9-sol/run_tests.ps1 -TestArgs @(
  '.tmp/review-e3fix9-sol/test_review_probes.py', '-k',
  'test_author_accepted_runtime_hashes_match_reviewed_bytes',
  '--basetemp=.tmp/review-e3fix9-sol/hash-basetemp', '-q')
```

The Python wrapper calls pytest with `-p review_plugin -n 2 -o pythonpath=WT/src -o cache_dir=R/pytest-cache --basetemp=R/basetemp` plus these arguments. A per-mutant basetemp overrides the common basetemp. The runtime-only correction excludes test entries after the original broader hash check disclosed P3; the other 69 probe bodies were unchanged and not unnecessarily rerun.

| Check | Actual outcome / retained evidence |
|---|---|
| Allowed seven test modules | 692 passed, one Starlette/AnyIO deprecation warning; R/reports/e3-tests.txt |
| Fresh probes | Initially 69 passed, one saved-manifest test mismatch; R/reports/probes.txt. Corrected runtime-only scope: one passed; runtime-hash-check.txt |
| Author five mutants | Read all five descriptions and invariant failure tails; runtime hashes match. Not replayed; current committed tests independently rerun |
| R1: child ignores selected TF32 policy | Eight child assertions failed, exit 1; R/reports/R1-child-policy.txt |
| R2: parent bypasses child precision evidence | Eight expected-refusal tests failed, exit 1; R/reports/R2-parent-precision-gate.txt |
| R3: accept arbitrary HTTP code strings | Three invariant tests failed, nine controls passed, exit 1; R/reports/R3-http-code-projection.txt |
| Mutant command provenance | reviewer-mutants.json and per-mutant *-args.json; archived source generator |
| Initial mutant orchestration correction | Initial argument-list construction selected no tests (exit 5), so no kill claimed. Corrected the reviewer-owned argument grouping and reran the same three mutants once |
| Git/bytes | Read-only branch/HEAD/diff/status checks; all reviewed runtime/config hashes match the author manifest and commit. No tracked diff |
| Historical diagnosis | Only selected fields from three named run-5 files read; historical-diagnosis-summary.json. No writes/rebinding |

## not_run

- Actual GPU/CPU embedding inference, CUDA initialization/resource discovery, tensor/kernel dtype observation, TF32 numerical drift, throughput/latency/quality, live memory headroom and GPU VRAM return: prohibited by this review assignment. Contract doubles do not qualify them.
- Provider/network calls, model/artifact downloads, real credentials, environment/dependency installation: prohibited/unneeded.
- Full repository suite, non-E3 service/config suites, CI and Linux/POSIX execution: outside allowed test scope. Existing POSIX live-cleanup refusal is retained; Windows CPU results do not imply Linux live acceptance.
- Ruff/mypy/format reruns: author/PM-owned checks; no new runtime syntax/type suspicion. Reviewed retained author command/results and verified runtime bytes; P3 prevents treating the old test hash as exact binding.
- Old author/reviewer mutant replay beyond the three fresh mutants: unchanged targets are covered by existing regression tests and reviewed author evidence; not needed.
- Claude review, PM acceptance/integration, central documentation update and authorized live command at task lines 1799-1807: separately owned. The command runs from canonical root with selected worktree source/config and explicit CUDA float32/TF32=false example; it must preserve the stated fix-7 offline cache/TEMP setup and operator preflight. A resource refusal does not authorize a budget/precision/cooldown workaround.
- Commit/push: explicitly prohibited; neither attempted.

## Scratch disposition and Git

Only reviewer-owned scratch under R was eligible for cleanup. A no-follow inventory identified **228 eligible files / 531,255 bytes**, excluding the small cited reports and **24 protected/reparse roots**. Protected models, environments, credentials, runs and ledger names were not traversed or selected for deletion, including test-created protected names.

**Automatic approval review rejected the native PowerShell deletion command as "blocked by policy" before execution. Zero bytes reclaimed; all reviewer scratch and reports remain.** The request used checked absolute containment, reparse/protected-name checks and nonrecursive `Remove-Item -LiteralPath` calls. No retry, alternate deletion mechanism or escalation was attempted. See R/reports/cleanup-inventory.json; no cleanup-success record exists. Author scratch and historical evidence are untouched.

Final Git state: HEAD remains `7bf7d52f1d24098820039e9c4f0fe1f4ff5f28a5` on `r3-a2-digest-v2-20261007`; no tracked diff. The only visible untracked path is this requested review report. No commit/push.

## Handoff

- **Current status:** PASS in CPU/source review scope; no blocking findings; P3 test-manifest drift recorded. Claude/live/CI acceptance not_run.
- **What was already done:** reviewed all changed paths and relevant service/backend/lease/fix-8 callers; checked research and each configuration row; 692 tracked tests, 70 passing behavior/runtime-hash probes in total, three focused mutant kills; verified runtime/config bytes and immutable run-5 diagnosis.
- **What the next agent must do:** perform the separate Claude review; PM reconcile both reviews and append corrected final test-hash evidence, then run the authorized live command and verify real selected dtype, both false child TF32 flags, float32 admission, ordinal-4 cooldown, process closure and VRAM return. Integrate documentation only at PM acceptance.
- **What must not be repeated:** rewriting historical runs/reports, rebinding old evidence to new source, broad/full suites or old mutants, inspecting credentials, GPU/model/provider/network activity in this CPU review, tracked edits/commit/push, or a hidden precision/budget/lifecycle fallback.
