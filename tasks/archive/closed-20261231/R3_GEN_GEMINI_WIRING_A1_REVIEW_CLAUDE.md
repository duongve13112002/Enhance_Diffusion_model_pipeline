> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-GEMINI-PIPELINE-WIRING a1 review (Claude)

Reviewer `opus-review-gengemwire` (QA, `opus-qa-high`, Claude Opus 5.5, effort high). Diff `16d7c258..a38b6a59`, branch `r3-gen-gemwire-20261010`. Single pass (decision 112). No code edited.

## Verdict

**FAIL** on F1 (P2, evidence binding). F2-F6 are P3 or notes and do not block. Choice for the PM: either fix F1 in a2, or accept it as a recorded residual. Acceptance also requires correcting the residual's wording (task file line 139), because the wording is false.

No false pass was found:
- Every failure, overrun, cancel and deadline path ends `failed`, `cancelled` or `timed_out`, never `completed`.
- No fallback in either direction (`local_clients == []` on every probe).

## Findings

| ID | Sev | File:line | Input / command | Observed vs expected | Minimal fix | Proof | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/generation_pipeline_runtime.py:650-653`; `src/image_correction/generation_pipeline.py:1371,1384,1787-1791`; `src/image_correction/gemini_generator.py:386-392` | Probe `test_probe_overrun_rights_checked_refs_sent`: `cloud_references: rights_checked`, granted refs, `FakeInteractions(delay=5.0)`, `deadlines.generation_seconds=0.3`, n=1. | **Observed:** `failed generation_timeout`. Three reference images went to the provider. The budget shows 1 call used. The job record has no `cloud_generation` and no `generator_errors`. Nothing in it says that references or the prompt left the machine, how many calls were reserved or dispatched, or which rights ids applied. The egress record exists only as a note on the `CancelledError`. `_stage`/`_within_stage` replace that error with `raise _StageOverrunError(name) from None`, and nothing logs the note.<br>**Expected:** every charged cloud dispatch leaves a durable egress record in the job (provider, model, reserved and dispatched counts, sent and withheld hashes, rights ids), whatever the outcome.<br>**Why it matters:** this is the evidence-binding gap of R-222 and R-232. A rights_checked upload of licensed bytes cannot be audited. The task residual says the record is in "the exception note", which is false. The `GeneratorCallError` docstring (`generation_pipeline.py:162`) claims the egress is always named. | Before awaiting `generator.generate`, write a `cloud_generation` entry: `status: dispatching`, reserved n, staged hashes, rights ids, provider, model. Amend it on success or failure. Overrun, cancel and deadline then keep the pre-dispatch entry. Alternative: catch `CancelledError` in `_generate_hosted`, stash the note's record on the run, and let the overrun, deadline and cancel handlers copy it. | **reproduced**: 4 paths, see the checks table | **Class:** termination paths that cannot carry a payload (cancellation-borne evidence).<br>**Sweep:** generation-stage overrun (rights_checked and forbidden), caller cancel, job deadline and service shutdown are all reproduced; each loses the record while the budget stays charged. `GeneratorCallError` paths (block, empty, 429, timeout inside the generator) do keep the record. The enhancement-stage overrun happens before any cloud dispatch, so it is not affected. |
| F2 | P3, PM/user decision | `src/image_correction/gemini_generator.py:311-430`; `src/image_correction/generation_pipeline.py:1722-1805` | Probe `test_probe_partial_n_block`: n=3, two calls succeed, the third is blocked, `max_concurrent_requests=1`. | **Observed:** `failed gemini_provider_blocked`. Used 3. `generation.candidates: []`, `failed_seeds [0,1,2]`. The two paid, valid images are thrown away. Local generators keep partial candidates and cap the job `n_incomplete`, so the pipeline's partial-n rule differs by generator. The same discard happens on overrun after k<n calls finish.<br>**Expected:** either keep the k valid candidates and cap `n_incomplete` (verified later, so never a false pass), or document all-or-nothing as an approved deviation. | Decide the policy. If kept, record it in implementation-notes and add an audit row. If changed, return the per-call results from `generate` and map failed slots to `failed_seeds`. | reproduced | **Class:** different semantics for the same contract across adapters.<br>**Sweep:** block, overrun and partial deadline all discard; no wrong pass. Pre-mortem FP-03 asked for all-or-nothing, so this is a policy question, not a defect. |
| F3 | P3 | `src/image_correction/generation_pipeline_runtime.py:272`; `src/image_correction/generation_pipeline.py:769` | Reasoned. rights_checked; a granted reference larger than `max_output_pixels` (4,194,304 px) but within the byte limit. | **Observed (reasoned):** `_binding` derives `reference_max_pixels` from the generator's `max_output_pixels` without a configuration-audit row. Staging does not check pixels. The reference is uploaded and the call charged. Afterwards, `reference_items` → `read_encoded_image_header(..., max_image_pixels=...)` raises an unwrapped `ValueError`, and the job ends `internal_error`.<br>**Expected:** check the bound before sending, either text-only and capped or a precise refusal. Also add an audit row for the derived bound. | Check pixels in `_stage_cloud_references` with the same header reader; drop to text-only with a cap. Add an audit row (`derived`, `artifact-bound`). | reasoned (code path `_binding` → `_stage_cloud_references` → `generate` → `reference_items:769`) | **Class:** limit checked after egress instead of before.<br>**Sweep:** the byte limit is checked before reservation: the reference ends `gemini_reference_bytes_exceeded`, uncharged (fine). Pixels are the only bound checked after egress. |
| F4 | P3 note | `src/image_correction/generation_pipeline_runtime.py:668` | Any Gemini job. | **Observed:** `seeds=tuple(call.seed + index ...)` writes 0..n-1 as candidate seeds, but Gemini takes no seed and the plan refuses one. The record does not mark them as synthetic slot ids.<br>**Expected:** a label such as `seed_kind: slot_index` (or no seeds) so replay or analysis never treats them as reproducible seeds. | Add a label to the record. | reasoned | **Class:** a placeholder value without a label.<br>**Sweep:** `failed_seeds` uses the same ids. |
| F5 | P3 docs | `configs/overlays/gemini-generator.example.yaml:20-21`; `tasks/R3_GEN_GEMINI_WIRING_TASK.md:139` | Read. | The overlay says "Retrieval itself must also run for the cloud destination"; rights_checked now retrieves on the local route and checks the grant tuple at staging. The task residual 2 says the overrun record stays in the exception note; F1 shows the note is discarded. | Fix both sentences at integration (no attempt cost, decision 111). | reasoned | **Class:** documents that describe the old behaviour.<br>**Sweep:** no stale `GEMINI_PIPELINE_UNSUPPORTED` remains in src, docs or configs. |
| F6 | P3 test gap | `src/image_correction/generation_pipeline_runtime.py:646,468` | Reviewer mutants on a copied tree, focused on `tests/unit/test_generation_pipeline_gemini.py` only. | R1 `sent = staged if references else ()` → `sent = staged`: **survived** (50 passed). R2 grant tuple check at :468 disabled: **survived** (50 passed). No test stages references and then forces text-only (roster over budget or enhancement overrun) to assert 0 images sent. No test covers a grant whose policy, version or payload hash does not match. The code is correct today, but these lines guard pixel egress. | Add two tests: (a) staged rights_checked refs → forced text-only → assert `IMAGES_SENT == 0` and `sent_images == []`; (b) grant tuple mismatch → refs withheld and capped. | reproduced (mutants) | **Class:** egress guard that no test kills.<br>**Sweep:** the all-or-nothing staging, missing grant and expired rights paths are covered and killed by the author's mutants. |

### Non-blocking notes
- In forbidden mode, `dropped_cloud_destination` is capped `cloud_references_forbidden` only for the top of a mandatory keyword (`generation_references.py:100,460`). This is pre-existing allocation behaviour that an earlier review already raised.
- In rights_checked mode, retrieval runs with a local destination. The cloud retention threshold is therefore the generator's `require_cloud_retention`, not the knowledge service's. This is safe (the generator check is stricter), but documentation should say so.
- If rights expire between staging and the call, the job ends `failed gemini_prompt_references_mismatch`. This is fail-closed and acceptable.
- `allow_cloud` is checked in three places: submission at admission (`generation_pipeline.py:1096-1103`), policy at config load, and the generator constructor and `from_resolved`. No call-time re-check of a mutable policy exists, but the policy is immutable after load.
- The enhancer template `PROMPT_ENHANCER_GEN_GEMINI_V01` is enforced by config: `prompt_ids` must name every family (`vlm_prompts.py:24`), so a missing template is refused at load.

## Checks

All runs used the project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, the import origin asserted as the worktree `src`, and the slot limiter.

| Check | Result |
|---|---|
| Baseline `test_generation_pipeline_gemini.py` + `test_gemini_generator.py` | 267 passed |
| Probe: overrun, forbidden mode | `failed generation_timeout`; no `cloud_generation`; `generator_errors` None; used 1, calls 1 |
| Probe: overrun, rights_checked | `failed generation_timeout`; 3 images sent; no `cloud_generation` (F1) |
| Probe: caller cancel, `max_concurrent_requests=1` | `cancelled cancelled_by_caller`; no `cloud_generation`; used 1. A second job then `completed` (used 2), so the slot was released |
| Probe: budget race (two jobs of n=2, total 3) | one `completed`, one `failed cloud_budget_exhausted`; used 2, calls 2 (atomic, no overrun) |
| Probe: partial n (2 OK, 1 blocked) | `failed gemini_provider_blocked`; used 3; candidates `[]` (F2) |
| Probe: shutdown during a call | `failed interrupted`; used 1; transport active 0; no `cloud_generation` |
| Probe: job deadline 0.6 s | `timed_out deadline_exceeded`; no `cloud_generation`; used 1 |
| Reviewer mutants R1, R2 (focused file only, copied tree) | both survived (F6); the file was restored and checked with `diff -q` |
| Cause mapping (static plus the author's tests) | the block, empty, 429 and timeout codes are distinct `GeneratorCallError` codes, and each keeps the record |
| GPU lease | `_stage(heavy=not limits.cloud)`: the Gemini call takes no lease; verification still takes it (static plus the author's test) |
| Resume (decision 246) | a re-run of a job that already dispatched is refused (author's test, reviewed) |
| `tests/unit/test_evidence_hash_scopes.py` | unchanged (`git diff` quiet); closure not grown (the runtime is imported only lazily by `generation_entry`) |
| Committed profiles (R-233) | the pipeline stays off; `gemini: image_n` in the 5 `roster_style` profiles is consistent |

### not_run
- ruff and mypy: the author ran them, and the PM reruns them at integration (decision 111).
- Full suite: Ubuntu CI is canonical, and worktrees never run it.
- `test_evidence_hash_scopes.py` rerun: same bytes, unchanged.
- Live Gemini, GPU and Linux runs: not authorized or unavailable.
- Known INT failures: excluded per the brief.

## Coverage

| Dimension | Covered | Findings |
|---|---|---|
| No false pass (refs withheld by default, rights_checked, partial, foreign or stale rights) | yes: probes plus static | none blocking; F6 test gap |
| Budget atomicity, `cloud_budget_exhausted` with no fallback, counted calls | yes: race probe | none |
| Overrun recording | yes: 4 probes | F1 |
| Cause mapping (block, empty, 429, timeout) | static plus author's tests | none |
| Partial-n semantics | yes: probe | F2 |
| Concurrency (no lease, semaphore bound, release on cancel and shutdown) | yes: cancel and shutdown probes | none |
| `allow_cloud` at admission and call time | static | note |
| Evidence binding of provider, model, kind | static plus probes | F1, F4 |
| No silent substitution in either direction | probes (`local_clients == []`) | none |
| Enhancer template, missing-template refusal | static | none |
| Resume (decision 246) | static plus author's test | none |
| Hash-scope test and closure | git diff plus import check | none |
| Configuration audit and literal classes | static | F3 (missing derived row) |
| Profiles keep the pipeline off (R-233) | static | none |
| Security and secrets | static (no secrets touched; no new egress outside the generator) | none |
| Lifecycle and cleanup (`release` drops rights and staged refs) | static plus shutdown probe | none |
| Tests and mutants | 2 reviewer mutants | F6 |
| Docs truthfulness | static | F5 |

## Attempt 2 delta re-review

Diff `79d60663..16a1d05c`, reviewed for the delta only (decision 112, step 5). No code was edited.

### Verdict

**FAIL** on N1 (P2, a regression in the changed lines). F1-F6 are all fixed. The fix for N1 is a single-line move. A re-review then covers only that move and its test.

### Per-finding status

| ID | Status | Concrete scenario checked |
|---|---|---|
| F1 | **fixed** | `_generate_hosted` registers a live `cloud_generation` entry through `StageContext.cloud_record` before the request (`generation_pipeline_runtime.py:661-678`). It fills the entry from `GeminiProgress` in `finally` (`:699`). `progress.lineage` is set before reservation (`gemini_generator.py:392`).<br>The author's tests cover overrun ×2 modes ×{0,1} finished, caller cancel ×2 modes, shutdown ×2 modes, and deadline ×2 modes ×{0,1}. All pass.<br>My probe (overrun, n=2, one slot finished, forbidden mode) found `outcome: interrupted`, reserved 2, dispatched 2, `images_completed` 1, one response id, lineage present, used 2.<br>Reviewer mutant M1 (drop `_sync_cloud_entry`) was killed: 13 failed. |
| F2 | **fixed** | With `allow_partial`, the finished slots are returned. `ingest` (`generation_pipeline.py:1779-1826`) checks a partial chunk: equal lengths, `1 <= len <= call.n`, seeds inside `[call.seed, call.seed+n)` and strictly increasing. It records the missing seeds as `failed_seeds`. Each image is digest- and header-checked, as before.<br>Partial results end `completed_unverified` with cap `n_incomplete` and `automatic_passes == []` (author's FP-03 test). My overrun probe found `completed_unverified candidate_unverified`, caps `['n_incomplete']`, `failed_seeds [1]`.<br>On the deadline path, `salvage()` runs and `CAP_DEADLINE` plus `CAP_N_INCOMPLETE` are added (`:1875-1877`).<br>On cancel and shutdown, `run.salvaged` is filled but `salvage()` is never called, so the images are dropped; the author's cancel test asserts this. No pass is possible: the kept candidates still go through verification, and the cap blocks an automatic pass.<br>Mutant M2 (`inside` forced True) was killed: 1 failed. |
| F3 | **fixed** | `_stage_cloud_references` (`generation_pipeline_runtime.py:479-486`) reads the header against `binding.reference_max_pixels` before any reservation and raises `gemini_reference_pixels_exceeded`. The author's tests check over the bound (uncharged) and at the bound (sent). The audit row is in the task file.<br>Note (not blocking): any header `ValueError` (for example, an unreadable header) gets this same code. The bytes are already validated upstream, so the case is reasoned to be unreachable. |
| F4 | **fixed** | `seed_kind: slot_index` is present in both the `cloud_generation` entry and the `generation` document (`generation_pipeline.py:2690`). The probe confirmed it. |
| F5 | **fixed** | The overlay comment (`gemini-generator.example.yaml:20-22`) now describes local-route retrieval and grant re-checks at staging. The `GeneratorCallError` docstring was updated. |
| F6 | **fixed** | The `test_f6_r1_*` and `test_f6_r2_*` tests (×3 fields) are present. The author reports R1 and R2 killed. I did not replay them (decision 110: their targets did not change). |
| Gemini P3 (admission pre-check) | **fixed, with a regression (N1)** | The read is advisory, and the reservation stays authoritative (race test). An unreadable budget defers to the reservation. M3 (`<` → `<=`) was killed: 3 failed. See N1. |
| Extra `parse_stored_bundle` | ok | Errors map to `AutoReferenceClientError`, so the rights are not recovered and the references are withheld (fail-closed). |

### New findings

| ID | Sev | File:line | Input | Observed vs expected | Minimal fix | Proof | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| N1 | P2 | `src/image_correction/generation_pipeline.py:1176` (call), with the replay lookup at `:1183-1191` | `max_calls_per_job=2`, `max_calls_total=2`. `submit(key="k", n=2)` completes (used 2). Then `submit(key="k", n=2)` again with the same idempotency key and the same submission. A second case sends the same replay while the first job is still running and holding its 2 reserved slots. | **Observed:** `GenerationPipelineError cloud_budget_exhausted 400` in both cases.<br>**Expected:** the stored job comes back with `created=False`, as it did before a2 and as it still does for local generators.<br>**Why it matters:** the pre-check runs before `lookup_replay`, so the job's own spending makes its idempotent retry fail. A client whose first response was lost can no longer learn its job id. This breaks the brief's rule "never refuse a job that the reservation would have admitted": a replay needs no reservation. | Call `_check_cloud_budget(resolved)` only on the create branch, after `lookup_replay` returns `None` (inside the same admission section). Add a test: spend the budget, replay the same key, assert the same job id and `created=False`. | **reproduced**: probes `test_probe_replay_after_budget_spent` and `test_probe_replay_while_running` | **Class:** a state-dependent admission check placed ahead of the idempotency lookup.<br>**Sweep:** the other checks before the lookup are `_closing` and `_resolve`. `_resolve` is deterministic for the same submission, so a replay is refused only when the original would have been. `_closing` is a service-wide state, so it is correct there. The budget read is the only check whose result the job itself changes. |

### Regression checks on the changed lines

| Dimension | Result |
|---|---|
| Budget accounting | used, reserved and dispatched match on every probe. Partial-n slots stay spent (FP-03 used 2). The reservation is unchanged and atomic. |
| Slot release | The semaphore path is unchanged. The cancel and shutdown tests pass with `transport.active == 0`. |
| `allow_cloud` | Unchanged: admission check plus the generator constructor. |
| Evidence binding | The entry binds `generator_kind`, `provider_id` and `model` from the binding identity. The partial chunk carries `binding.identity`, and `ingest` checks it against the expected identity. |
| No fallback | `local_clients == []` in every Gemini test. The partial path never starts another generator. |
| Hash-scope test (`test_evidence_hash_scopes.py`) | No change to it or to its closure in this diff. |

### Checks

All commands used a copied allowlisted tree, the slot limiter and `-n` ≤ 2. The import origin was asserted as the copied `src`.

| Check | Result |
|---|---|
| `test_generation_pipeline_gemini.py` + `test_generation_pipeline_gemini_evidence.py` + `test_gemini_generator.py` | 293 passed |
| Probes (3) | N1 reproduced in 2 probes; overrun partial record confirmed |
| Reviewer mutants M1, M2, M3 (focused files only) | all killed (13, 1 and 3 failures); sources restored and checked with `diff -q` |

**not_run:**
- ruff and mypy: the author ran them, and the PM reruns them at integration (decision 111).
- Full suite: CI is canonical.
- Mutant replay of R1 and R2: targets unchanged; the author reports them killed.
- Live Gemini, GPU and Linux runs: not authorized or unavailable.
- Known INT failures: excluded per the brief.
