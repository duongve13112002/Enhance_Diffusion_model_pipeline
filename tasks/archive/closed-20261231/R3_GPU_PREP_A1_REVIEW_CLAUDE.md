> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-PREP a1 review (single pass, decision 112)

- **Reviewer:** `opus-review-gpuprep`, QA (`opus-qa-high`), Claude Opus 5.5, effort high. Diff `619924fb..3ee261e5`, branch `r3-gpu-prep-20261011`.
- **Mode:** CPU only. No GPU, model, Gemini or Claude call. The author's tests were not rerun (no suspicion; they are `not_run`, superseded by the author's record). I ran 2 own probes and 2 read-only digest scripts.

## Verdict

**FAIL: runbook only.** The driver code is sound. Its record keys, API calls, budget guard, exclusive-create evidence, no-retry rule and no-quality-claim rule all match `619924fb`, and the driver has only P3 items. The runbook has one P1 and one P2: run as written, the 8 GB e2e (section 5) produces no FLUX image, and the requalification chain (section 3) stops at a rebind after a successful GPU run. Both are document fixes; no code attempt is needed for them.

## Findings

| # | Sev | file:line | Input / command | Observed vs expected | Minimal fix | Proof | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P1 | `tasks/R3_GPU_BATCH_RUNBOOK.md:102-123` (section 5), `:123` (section 6) | Section 5 as written: derive the e2e profile, then `run_generation_e2e.py ... --confirm-live` | **Observed:** nothing starts the FLUX listener. The profile's generator is `kind: openai_images`, `runtime: managed_weellm`, `base_url: http://127.0.0.1:8101/v1` (canonical `r3-gen-8gb.local.yaml:1657-1663`). `build_production_stages` "composes ... without starting anything" (`generation_pipeline_runtime.py:899-905`). `AsyncImageGenerationClient` only connects; it launches no process. R3-READY started `editor-serve --service-id flux2-klein-editor` by hand (`R3_READY_8GB_TASK.md` step 1). So every FLUX case fails at generation, after the VLM planning and enhancement stages have used GPU time, and the batch's main deliverable has no images. Section 6 says "the driver ... closes the managed WeeLLM generator itself", which is false. **Expected:** start the listener, run a health check, run the e2e, stop the listener by PID, check VRAM. | Add the R3-READY listener start (PID recorded, `/health` wait, `service-info` recorded) before the e2e and a PID stop after it. Correct section 6. Apply the sibling fixes below. | reasoned (full path cited) | **Class:** the runbook assumes an in-process driver owns services that are separate processes. **Sweep:** (a) `retrieval.mode: auto` needs a running knowledge-v1 service with its embedding backend and a populated store (`config.py:5533-5561`; the client only connects, `generation_pipeline_runtime.py` composition lines 67-76). Without it every job is capped `retrieval_unavailable` and generates text-only (`generation_pipeline.py:2459-2470`), so "references on" is never exercised. (b) Turning references on needs the listener's `editor.local_services.flux2-klein.reference_generation.enabled` plus frame bounds (`config.py:2275-2310`), not only the client flag; the profile keeps it `false` (lines 633-636). Listener-side refusal is reasoned, not traced. (c) FLUX evidence for this profile: my probe shows the `runs/r3-ready-8gb/flux-service` report is **stale** at `619924fb` (service digest `ccf6f4cd…` now vs `e64d740f…` bound), while `flux-base` is fresh (`8e72327f…`). Section 3 rebinds only `configs/dev.yaml` (rows 4-5 run with `--config configs/dev.yaml`), so this profile keeps the stale binding. Rerun R3-READY step A with `--config configs/evaluation/r3-gen-8gb.local.yaml`. Its digest regex only replaces all-zero digests, so it needs a whole-value rebind. (d) Managed VLM: owned in-process by the requirement runtime and closed by `runtime.close()`; no finding. (e) DINO is `null`, Gemini is hosted; no finding. |
| F2 | P2 | `tasks/R3_GPU_BATCH_RUNBOOK.md:73-78` | "Copy [chain.ps1], set `$OLD` to the previous stamp" | **Observed:** `chain.ps1` uses one `$OLD`, and `rebind.py` asserts `count == 1`. Canonical `configs/dev.yaml` binds three stamps: `20261003-191432` (SDXL and FLUX base/service, lines 579-582 and 716-719), `20261005-071500` (Qwen base/service 1536 and 2048, lines 870-873 and 1019), and `20261006-122105` (images-edit and HTTP, lines 227-448 and 1036-1069). Whichever stamp is set, the first row under another stamp fails "FAILED rebind" after its GPU run succeeded, and the chain stops. Rows 1, 2, 4, 5 and 14 have no command (they point at the R2 task file). The copied chain also hardcodes `.tmp\gpu-requal-1005\stamp.txt` and a row 11c with `requal1005-wp8-qwen.local.yaml`, which the runbook does not mention. `rebind.py` hardcodes `configs/dev.yaml`, so "the profiles that cite them the same way" (line 76) has no tool. The table header says `-m image_correction ...`, but rows 3, 7, 11, 11b and 13 are modules (`-m image_correction.images_edit_qualification`, `...capacity_one_qualification`). **Expected:** "exact PowerShell commands ... in order" (brief scope 3). | Write the chain in the runbook: one `Step` line per row with its own literal old evidence path, rows 1, 2, 4, 5 and 14 spelled out, the stamp file and 11c settled, and a `rebind.py` copy that takes the profile path. | reasoned (file:line cited; `rebind.py` lines 11-28 read) | **Class:** a template presented as an executable runbook. **Sweep:** `setdir.py` (also hardcodes dev.yaml, asserts count 1: fine for rows 6 and 10 only); `step.ps1` hardcodes `runs\r2-final\$Stamp` (the runbook mentions this); section 2 commands (all exist with those arguments: `doctor`, `verify_evidence_bindings.py`, `check_evidence_composition.py`, `gemini_reference_smoke --host-check`). |
| F3 | P3 | `scripts/r3_e2e/run_generation_e2e.py:457-471` | Probe `test_cancel_grace_does_not_bound_a_blocking_cancel`: `cancel` blocks 1,200 s, job deadline 20 s, grace 5 s, run deadline 60 s | **Observed:** case wall time 1,225 s, run wall time 1,225 s. **Expected (README, handoff):** bounded by deadline plus grace, and the run deadline enforced. The real `cancel` awaits the runner (`generation_pipeline.py:1467,1475`), and the runner awaits a `_blocking` thread until the thread's own client bound expires (`:2120-2134`). The test double's `cancel` returns at once, so `deadline_not_terminal` is reachable only through the stranded-write path. | Wrap the call: `asyncio.wait_for(asyncio.shield(service.cancel(...)), plan.cancel_grace_seconds)`; on timeout, take the `deadline_not_terminal` path. Add a test with a blocking cancel. | reproduced (probe) | **Class:** a deadline that bounds polling but not the awaited call. **Sweep:** `service.get` and `candidate_bytes` (store reads, bounded by the SQLite busy timeout: fine); `service.aclose` in the `finally` (waits for runners; acceptable on shutdown, note only); `service.start` (store recovery; bounded). |
| F4 | P3 | `scripts/r3_e2e/run_generation_e2e.py:942-949` | Store open fails (`GenerationJobStoreError`, a `RuntimeError`), or `service.get` raises `GenerationPipelineError` mid-run | **Observed:** uncaught, so a traceback, exit code 1 and no `run-summary.json`. The runbook reads exit 1 as "some job was not completed or was skipped" (runbook line 117). **Expected:** setup errors exit 2 with a JSON reason, and a mid-run crash is not reported as a normal finish. | Catch `RuntimeError` at the setup boundary (exit 2, reason = class name), and write a partial summary in a `finally`. | reasoned | **Class:** exit-code taxonomy. **Sweep:** `StageFailureError` from `start()` (same path); `E2EError` from `paths.resolve` at `:664` (caught: fine). |
| F5 | P3 | `run_generation_e2e.py:71-72,564` | `--run-id` of 64 characters plus a `case_id` of 64 characters | **Observed:** key `run-case` is 129 characters; the store allows at most 128 (`generation_jobs.py:65`), so the case is `submit_refused` / `identifier_invalid` (probe reproduced). No paid call, so it fails closed. **Expected:** refused when the plan or CLI is parsed. | Limit `len(run_id) + 1 + len(case_id) <= 128` in `run_plan` before the first submission. | reproduced (probe) | **Class:** composed-identifier length. **Sweep:** actor id `r3-e2e-driver` (fine); evidence file names (short: fine). |
| F6 | P3 (doc) | `R3_GPU_BATCH_RUNBOOK.md:47`, `R3_GPU_PREP_TASK.md:51` | "B1 (WeeLLM pin `f9330d1edf9c` versus installed `de0fa799`)" | **Observed:** canonical `.venv/.../weellm-0.1.0.dist-info/direct_url.json` has `commit_id f9330d1edf9c…`, and the run-5 reports bind `weellm-0.1.0-f9330d1edf9c-diffusers-0.41.0.dev0-e0118ade2f60` (25 occurrences). B1 is already resolved. B2 is half true (see F1c). | Replace B1 with a check (`served_runtime_identity()` print), and restate B2 as "flux-service stale". | reproduced (read) | Stale facts copied from R3-READY. |
| F7 | P3 (doc) | `R3_GPU_BATCH_RUNBOOK.md:45`, `:93` | Precondition 1, section 4 | **Observed:** (a) the runbook merges only `r3-integration-20261008`, but the driver and plans live on `r3-gpu-prep-20261011`, so the canonical root would not have `scripts/r3_e2e/run_generation_e2e.py`. (b) The Gemini overlay sets `generation_pipeline.enabled: false`; a naive merge disables the pipeline (the driver then exits 2, `generation_pipeline_disabled`; fails closed). (c) Line 100: "Two more successful calls remain" after one call, against a budget of 5. (d) The Gemini ledger counts every reservation, failures included (`gemini_call_ledger.py:751-759`), so `max_calls_total: 5` can stop before 5 successes (stricter than decision 252; fails closed). | State each point in the runbook. | reasoned | Profile-derivation completeness. |

Notes (not findings): `registered_set` is a free label. The 6 prompts in the two plans are verbatim from `.tmp/pm-input/r3-e2e/E2E_PROMPTS.json` (sha256 `470faa90…`, which matches STATUS). Binding that hash in the plan would make this checkable. `ClaudeCallLedger` is constructed but never closed (`:878`).

## Coverage

| Dimension | Result |
|---|---|
| API correctness vs `619924fb` (`submit`, `get`, `cancel`, `candidate_bytes`, `start`, `aclose`, `GenerationJob` fields, `load_runtime_settings`, `generation_service_from_runtime`, `runtime_config_sha256`) | verified, no finding |
| Record keys (`cloud_generation[].provider_response_ids`, `dispatched_calls`, `generation.produced`, `result.selected_candidate`, `prompt.lineage.timing`) | verified (`generation_pipeline_runtime.py:740-805`, `generation_pipeline.py:2602,3518`); candidate indexes are contiguous |
| Gemini budget (pre-check of worst case n, post-count by response ids, overspend abort, no regeneration rounds, per-job cloud opt-in at `generation_pipeline.py:1315`) | sound; ledger strictness noted (F7d); cross-run budget relies on one ledger file |
| No paid retry | holds (one idempotency key per case; a replay returns the same job; transport retries only on HTTP 429 inside the ledger) |
| Deadlines and cancel | F3 |
| Lifecycle (service `aclose`, `runtime.close` on every path, Ctrl-C through `asyncio.run` cancel, then `finally`) | sound for in-process objects; external listener not owned (F1) |
| Evidence binding and containment (`xb` exclusive create, `runs/` resolve, plan hash, config hash, no quality claim) | sound |
| Exit codes | F4 |
| Configuration audit and literal classes | rows complete; one addition: combined-key limit (F5) |
| Security and secrets (no `.secrets` read by the driver; the knowledge key is loaded by project Python) | no finding |
| Runbook commands exist with those arguments | yes (all `cli.py` subcommands and modules present); executability fails (F1, F2) |
| Requalification inventory vs scopes | Rows 1-13 justified: the base scopes are stale too (my probe: `sdxl-base` `531ee342…` vs bound `251184a0…`; `flux-base` R2 `3db6491c…` vs `8e72327f…`). The handoff's stale list omits the base and service scopes, but the runbook covers them. The R3-READY generation qualification (F1c) is missing from the table. |
| One heavy model at a time, no push, no `.secrets` from the shell | holds, except that section 5 must add the listener as an explicit heavy process |
| Tests | the doubles do not model a blocking cancel (F3); otherwise adequate |

## Recommendations

- **B1:** Resolved. Run 5 (2026-10-10) ran and bound WeeLLM `f9330d1edf9c`, which is what the canonical `.venv` now holds. Keep the pin at `f9330d1` (decision 158 approved the R3 bump). Nothing needs installing. Moving the pin back to `de0fa799` would contradict decision 158 and invalidate run 5, and every managed route would refuse (`flux2_editor.py` pin check). Remove B1 from the runbook and keep only the `served_runtime_identity()` check.
- **`correction_not_wired`:** Correct. Generate-then-correct is wired only inside `correction-serve`: `generation_entry._corrector` builds `InProcessGenerationCorrector` over that app's dispatcher and store, and `GenerationPipelineService.__init__` refuses `after_generation` without a corrector. It is in-process inside the correction listener, not a separate HTTP correction call.
  - **Minimal runnable setup:** `correction-serve` on loopback with `generation_pipeline.enabled`, `correction.mode: after_generation` and a `provider_profile_id` for the FLUX images-edit route. The same 8101 listener serves both generation and editing, so no second editor model is resident. Jobs go to `POST /v1/generation/jobs`.
  - **Assumption, unverified:** that the correction stage's SAM 3 and VLM fit beside FLUX only through load-on-demand and the GPU lease. Check this in a dry run before relying on it.
  - **The driver cannot target this path:** it is in-process only. It would need a `GenerationServiceLike` HTTP adapter (submit, get, cancel, candidate download, service key). Keep correction off for this batch, record it as `not_run`, and schedule the adapter as a small follow-up task.
- **Gemini budget split:** I recommend spending it on the `gemini_reference_smoke` matrix (5 calls) rather than the generation smoke.
  - Decision 252 granted live Gemini *to requalify the qualified scopes*. `gemini-reference` is a bound, stale scope. The Gemini generation smoke is new capability evidence with no qualifier binding (`gemini-smoke` has no CLI).
  - With failures not counted, the matrix's reserve is not a success. Run it with `--max-calls 6`, and the PM stops after 5 successes.
  - Before that, verify whether `--max-calls` counts reservations or successes. That is an unverified assumption.
  - If the user prefers the generation smoke, record `gemini-reference` as `not_run (user choice)`, not as a budget limit.
  - The user is away, so this is "PM decision pending user review".
- **Main merge without push:**
  - **The risk:** once INT is merged into local `main`, the next docs-only push (the routine `[skip ci]` STATUS commits) publishes all the R3 code before the batch. That breaks decision 166 (R3 code pushed once, at the batch merge), and `[skip ci]` means code reaches the remote with no CI run.
  - **Safest way:** in the canonical root, check out the integration branch (after merging `r3-gpu-prep-20261011` into it) instead of merging into `main`. Ignored profiles, models, `runs/` and `.venv` stay in place, and evidence binds source hashes, not the git commit (`commit_identity.py` is SQLite tokens only).
  - Make any docs-only commits during the batch from a separate `main` worktree, which is free because the canonical root is not on `main`.
  - After the batch: merge into `main` and push once, with the user present.
  - If the PM merges into `main` anyway, freeze every push until the batch merge and record that freeze in STATUS.

## not_run

- Author tests, ruff and mypy: superseded by the author's record; no suspicion.
- Mutants: none added; no code is changed by the findings.
- All live steps.
- The Qwen base, service and HTTP digest probes: inferred stale from the git diff (`qwen21_qualification.py` changed `main..619924fb`), not hashed.
- The listener-side refusal of a client-only `reference_generation` request (F1b): reasoned.
- The meaning of `gemini_reference_smoke --max-calls`: unverified.
- Probe file and digest scripts: deleted after use; outputs quoted above.

## Delta re-review (a2)

- **Reviewer:** `opus-review-gpuprep` (Claude Opus 5.5, effort high). Delta `27a2b9c8..c33d2863`. CPU only; no live call.
- **Scope:** each a1 finding, the changed lines, `rebind_evidence.py`, the reference plan, and the three questions.
- **Not rerun:** the author's tests, ruff, mypy and mutants (`not_run`, superseded by the author's record; no suspicion on those lines).
- **Own work:** 5 probes (below). Scratch removed.

### Verdict

**FAIL: one new P1 in the runbook.** Profile E, as built by the five exact-once flips, does not load, so FLUX requalification (rows 4-5 run under E) and the whole section 7 e2e stop at setup.
- **Fixed:** F2, the a1 P3s (F3-F7) and most of F1.
- **Fix needed:** one document fix (drop two flips). No driver change is needed.

### a1 findings

| a1 | Status | Evidence |
|---|---|---|
| F1 listener and services | **fixed in text, but blocked by R1** | Section 7 starts and health-checks the 8101 listener and stops it by PID; the false "driver closes the generator" claim is gone; knowledge and embedding services are described for arm B, with residency stated as unverified and sampled. The stale `r3r/flux-service` is rebound in E. |
| F2 requal chain | fixed | My probe: every row's old path (stamps `20261003-191432`, `20261005-071500`, `20261006-122105`, and `r3r` for E rows 4-5) occurs exactly once in D (`configs/dev.yaml` at `c33d2863`) and in the derived E. Both `output_directory` redirects match once in each. Rows 1, 2, 4, 5 and 14 are spelled out. Residual (R4): rows 3 and 6-13 are still composed by hand from `chain.ps1` ArgLines. |
| F3 cancel bound | fixed | `wait_for(shield(cancel_task), grace)`; on timeout `deadline_not_terminal` and the run aborts; the abandoned task's outcome is consumed. Correct under Ctrl-C (the shield keeps the cancel alive; the partial summary is written). Sibling: R3 below. |
| F4 exit codes | fixed | `RuntimeError` gives exit 3 with the class name only. `BaseException` writes a partial `run-summary.json` (`abort_code: unexpected_error`, `incomplete`) and re-raises. A setup-time store error now exits 3 rather than 2; acceptable (it is reported as a defect, never as a finished run). |
| F5 key length | fixed | Refused before the run folder exists (`idempotency_key_too_long`, exit 2). |
| F6/F7 docs | fixed | B1 removed, pin check added; B2 restated; branch layout; overlay pitfall; ledger strictness; prompt-file sha256. |

### New findings

| # | Sev | file:line | Input / command | Observed vs expected | Minimal fix | Proof | Class and sibling sweep |
|---|---|---|---|---|---|---|---|
| R1 | **P1** | `tasks/R3_GPU_BATCH_RUNBOOK.md:101-113` (flips 1 and 4) | The five flips applied to `configs/evaluation/r3-gen-8gb.example.yaml` at `c33d2863`, then `load_runtime_settings` | **Observed:** `ConfigurationError`, caused by `editor.local_services.flux2-klein: editor worker frame cannot contain a reference generation request` (`config.py:2275-2310`). The listener has `worker_max_frame_bytes` 134,217,728; reference generation needs ≥ 179,485,360 (`minimum_reference_request_frame_bytes(body 67,108,864, batch 2)`). So `doctor --config $cfgE` fails; the PM may read it as the "expected" stale-binding report. Row 4 (`flux2-live-qualification --config $cfgE`) then fails after rows 1-3 (~45 min of GPU), the chain throws, and section 7 cannot start: no e2e images and no decision-250b timing. **Control:** without flips 1 and 4's `reference_generation` parts, E loads (`pipeline True`, `enhancement vlm`). **Expected:** E loads. | Arm A is text-only and arm B is `not_run`, so drop the two `reference_generation` flips from E. Keep `images_generations.mode: qualification`, `generation_pipeline.enabled`, client `request.mode`, enhancement `vlm`. This also narrows the "D accepts E-qualified reports" assumption to one switch. Move both reference flips plus `worker_max_frame_bytes: 179485360` (or more) into profile B. Add a tracked test that applies the runbook flips to the example and calls `load_runtime_settings`; that would have caught this. | reproduced (probe) | **Class:** a derived configuration checked by anchor match, never by load. **Sweep:** the other three flips load (control); profile B inherits the same defect (fixed by the move); the Gemini-overlay derivation (section 6) is also unloaded. Add it to the same test if D1 is ever approved. |
| R2 | P3 | `scripts/r3_e2e/rebind_evidence.py:115-162` | Dummy project tree (test-owned files only): (a) `--old <sdxl-base report> --new runs/new/flux-base/flux2-qualification.json --target configs/a.yaml=1`; (b) `--target src/code.py=0 --target .secrets/dummy.key=0`; (c) second profile read-only | (a) exit 0: a FLUX report is bound into an SDXL slot. (b) exit 0: both files are read and rewritten unchanged, including a file under `.secrets/`. (c) exit 2, but `configs/a.yaml` is already rewritten and `b` is not, so "all or nothing" fails on I/O. Never outside the root (resolve plus `is_relative_to`; my run confirmed). A wrong binding fails closed downstream (`verify_evidence_bindings` / route loaders compare package, backend and report digests), so this is not wrong authorization. | Require `basename(new) == basename(old)`. Restrict `--target` to `configs/**.yaml` with count ≥ 1. Write each file to a temp file and `os.replace` after all are prepared, restoring the originals on failure. | reproduced (probe) | **Class:** the helper trusts operator-composed arguments. **Sweep:** directory mode has the same target rule (same fix); old and new path traversal, backslashes and CRLF are refused (tested). |
| R3 | P3 | `run_generation_e2e.py:470-477`, `_run_case` | A cloud case that reaches the job deadline and whose cancel exceeds the grace | **Observed:** the case is counted from the still-running job's stored record, so `gemini_successful_calls` can under-report calls that finish while the service closes; `calls.json` says `call_record: readable`. **Expected:** counts for a non-terminal job are marked unknown, or re-read after `aclose`. No impact this batch (D1: no cloud case), and the ledger stays authoritative. | Set `call_record: "job_not_terminal"` for `deadline_not_terminal`, and tell the PM to read the ledger for that run. | reasoned | Totals read before the state settles. **Sweep:** `candidate_bytes` of a non-terminal job is refused (`job_has_no_result`) and recorded; fine. |
| R4 | P3 | `R3_GPU_BATCH_RUNBOOK.md:156,166-179` | Rows 3 and 6-13 | They are comments; the PM copies ArgLines and source variables from `runs/r2-final/20261005-071500/tools/chain.ps1`. Old paths and timeouts are now given and correct, so this is a residual risk, not a wrong result. With R2's helper unfixed, a pasting slip could bind the wrong report (caught only at verify). | Paste the 9 `Step`/`Rebind` lines explicitly, or fix R2(a). | reasoned | Template residue (a1 F2 class). |

### Questions

1. **Profile E by five exact-once flips:** the method is right: it derives from the tracked INT example, refuses on any non-unique anchor, and builds only one ignored file. My probe confirms each anchor matches exactly once. **But the result does not load (R1).** With the two reference flips removed it loads.
   - The "D accepts E-qualified FLUX reports" assumption is plausible from code: `private_flux_evaluation.load_flux_route_binding` compares package identity, backend, revisions, topology and the base-report digest, not the listener's generation or reference switches.
   - It is still unverified for other consumers. The runbook's contingency (rerun 4-5 under D) is adequate.
2. **Arm B needs an approved, activated index: confirmed from code.**
   - The index projects only records with `lifecycle_state ACTIVE` and `review.state APPROVED` (`knowledge_index._is_active_approved`, `:803-807`).
   - A ready build must be activated before another can start (`knowledge_production.py:715-718`, `index_candidate_pending`).
   - Curator routes require a trusted curator identity, and the service principal is refused (`knowledge_api.py:772-778`, `:1939`).
   - Without an index, retrieval is capped `retrieval_unavailable` and the job generates text-only (`generation_pipeline.py:2459-2470`).
   - Canonical `data/knowledge/` holds only `candidates/`; the import set is `data/private/r3-e2e/knowledge-import/` (285 records, plus `knowledge-assets.zip`).
   - **What the user must do (as curator):**
     - In the curator SPA or API: validate and import that set, review and approve the records to use (at least the Basenji, hoopoe and Nyckelharpa concepts for e2e-041/042/044), start an index build, and activate it.
     - Provision the `generation_retrieval` service key as a direct child of `.secrets/`.
     - Then the PM builds profile B (with the R1 fix: the reference flips plus a larger `worker_max_frame_bytes`) and starts `knowledge-serve` and `embedding-serve`.
3. **D1:** the reference requalification cannot finish within 5 successful calls, and it cannot even start. Five calls would not fix this.
   - **The matrix needs a fresh reference role:** `gemini_reference_smoke.py:793-794` raises "reference matrix must start with a fresh reference role" unless `ledger_used_before == 0`.
   - **The canonical ledger is already spent:** my read-only query of `.tmp/gemini-call-ledger.sqlite3` shows `reference_evidence completed: 3`.
   - **The role is hard-capped:** `GEMINI_REFERENCE_EVIDENCE_CALL_LIMIT = 6` (`gemini_call_ledger.py:40`), and the 3 spent calls are already counted against it.
   - **Re-provisioning is refused:** first provisioning refuses a spent role ("reference role already spent") and an existing namespace (`.tmp/gemini-reference-evidence-v2/` exists).
   - **No new ledger can be minted:** `docs/editors.md` says provisioning never creates a ledger and the allocation is not renewable.
   - The matrix is 5 sequential calls, every reservation counts (failures included), and `--max-calls` caps the cumulative ledger count.
   - So renewing needs a new budget decision **and** a new ledger allocation path that the code does not offer today. User approval of N calls alone is not enough.
   - The runbook's "If the user approves ... `--provision-ledger` then `--max-calls 5`" would be refused at provisioning, before any call (fails closed, zero cost). Reword it as "needs a new allocation mechanism and decision".
   - The Gemini generation smoke has no such block. It is a valid use of the 5 successes if the user wants it, but it is not a requalification.

### Coverage (delta)

| Dimension | Result |
|---|---|
| Driver changes (cancel bound, exit 3 and partial summary, key limit) | correct; R3 |
| Rebind helper (containment, counts, modes, atomicity, wrong-report binding, `.secrets`) | R2; never writes outside the root |
| Runbook commands vs files (old paths, redirects, flips, chain rows, pin check) | verified by probe; R1, R4 |
| Reference plan | 3 cases verbatim from `E2E_PROMPTS.json` (sha256 `470faa90…`), all `needs_reference: true`, `allow_cloud: false` |
| Lifecycle (listener and sampler PIDs, release checks) | adequate; arm B services are named but have no command lines (`not_run` anyway) |
| Security and secrets | no `.secrets` read by the runbook; R2(b) |
| Configuration audit (delta rows) | complete; add a row for profile E's derivation test (R1 fix) |

### not_run

- Author tests, ruff, mypy and mutants: superseded by the author's record.
- A live check of D accepting E-qualified reports, and listener behaviour on a client-only reference request: both live, so not checkable on CPU.
- Probes run (all deleted afterwards): E load and variant; per-row path counts; three rebind edge cases; ledger counts, read-only (`immutable=1`).
