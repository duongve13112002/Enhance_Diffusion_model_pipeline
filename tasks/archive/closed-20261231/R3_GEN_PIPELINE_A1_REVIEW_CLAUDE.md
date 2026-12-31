> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-PIPELINE attempt 1: first review (Claude)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), effort high, QA role. I did not write this code. A Gemini review runs in parallel.
- **Scope:** `git diff 101b3d1 HEAD` (commits `026bb67`, `f55961f`) in `.tmp/worktrees/r3-gen-pipeline`. I read the task file, both pre-mortems, split section 10, decisions 245/236/240/229/188/231, and all changed source files.
- **Verdict: RETURN.** The fail-closed core holds: `completed` has one writer, the store refuses `completed` without a proof, the terminal set is a closed allowlist enforced by DB triggers, and an unknown error ends `failed`. No false pass was found. Five P2 findings block. F1 and F2 are reproduced. F3, F4 and F5 are reasoned through the full code path or a missing user-decided feature.

## Checks run

| Check | Result |
|---|---|
| Import origin | `image_correction` from worktree `src`; `no_user_site=1` |
| Delta tests, slot limiter, `-n 2`, `--hypothesis-profile=explore` (12 files: `test_generation_{jobs,jobs_api,pipeline,pipeline_config,pipeline_failures,pipeline_properties,pipeline_runtime,pipeline_wiring,registry,run}.py`, `test_auto_reference_off_golden.py`, `test_correction_production.py`) | `504 passed in 40.01s` (golden digests verified by the golden test) |
| Probes P1-P3 (copied allowlist tree, scratch `test_review_probes.py`, slot limiter) | P1, P2 and P3 reproduce F1 and F2 (output below) |
| Mutants (3, copied tree, focused tests `test_generation_pipeline{,_failures,_properties}.py`, `-n 2`) | M1 survived, M2 killed, M3 survived (F8) |
| ruff, mypy | not_run: no suspicion (author ran them; decision 111) |
| `test_auto_reference_authority`, `test_auto_reference_use_guard` | not_run (brief: known hang) |
| Full suite, CI, live/GPU | not_run (policy; no GPU, network or credentials) |

## Findings (P0-P2 block)

### F1 (P2, reproduced): a stage overrunning its own seconds is treated as the job deadline. Retrieval loses the R-229 text-only fallback, and generation skips verification.

- **Where:** `generation_pipeline.py:889-899` (`_stage`), `:1115-1116` (`_retrieve` re-raises), `:1234-1237`, `:926-928`, `:377-380`; also `_blocking` `:910-915`, which sets `run.cancel` on any timeout.
- **Root cause:** one `asyncio.timeout(min(stage_seconds, job_remaining))` scope. `scope.expired()` is true whichever bound fired, so an expired stage budget raises `_DeadlineExceededError`. `{name}_timeout` is reachable only for an inner `TimeoutError`.
- **Steps:**
  - P1: `retrieval_setup()`, `deadlines=short_deadlines(job_seconds=60)` (retrieval 1 s), retrieval double sleeps 1.5 s. Output: `STATE timed_out deadline_exceeded None ['deadline_exceeded']`, `NAMES ['plan','retrieve','release']`, `deadline_at` 58 s after `terminal_at`.
  - P2: same settings, the second generator call hangs, `n=4`. Output: `completed_unverified deadline_exceeded`, `accept` not called, about 55 s of job time unused.
- **Observed vs expected:**
  - A slow knowledge service ends the job with no image and a false reason (the job deadline was not reached). R-229 and pre-mortem FT-06 require text-only generation capped `retrieval_unavailable`.
  - A generation stage overrun skips verification although `verification_seconds` is reserved inside `job_seconds` (config `stages_fit_in_job`). Pre-mortem DL-03 says to verify the kept candidates when time remains; they are verified, then capped `deadline_exceeded`/`n_incomplete`.
  - Design row "generator error or timeout -> failed" becomes `timed_out`.
- **Why it matters:** this is not a false pass. It does lose results the user target needs (an image, or verified candidates), and it records `deadline_exceeded` where the job deadline was never reached.
- **Minimal fix:**
  - Use two scopes, the outer at the job deadline and the inner at the stage seconds. Only the outer expiry is `_DeadlineExceededError`. An inner expiry is a stage failure with the stage's own mapping: retrieval gives `retrieval_unavailable` (capped, text-only); generation keeps the candidates, caps `n_incomplete` and proceeds to verification; planning, enhancement and verification keep their existing failure or fallback rows.
  - In `_blocking`, do not set `run.cancel` on a stage timeout. Use a per-call stop flag so later stages are not seen as cancelled.
  - Rename or adjust `test_a_stage_that_overruns_its_own_deadline_ends_the_job_without_a_pass` and DL-03 accordingly.
- **Class:** deadline-scope conflation (protocol/lifecycle). **Sibling sweep:**
  - All five `_stage` call sites (planning, retrieval, enhancement, generation, verification) share the defect.
  - The inner client timeouts (`request_timeout_seconds`) map through `{name}_timeout` -> `failed`. For retrieval that also bypasses R-229, if a client raises a builtin `TimeoutError`.
  - `_selection_timer` is unaffected.

### F2 (P2, reproduced): a job whose record exceeds `MAX_RECORD_BYTES` is never finalized. It stays open, with no runner, and consumes admission capacity.

- **Where:** `generation_pipeline.py:754` (`run.record["request"]` stores both prompts in full), `:842-866` (`_advance`), `:1401-1403` (`_finalize` swallows every store exception); `generation_jobs.py:229-233` (`record_too_large`). Admission allows prompts of up to 1,048,576 characters (`:97`, `:175`), and `enhanced_prompt` skips the envelope check (`:665-666`). Dev `max_metadata_bytes: 2097152` lets such a body through HTTP. The CLI reads a 1 MiB `--enhanced-prompt-file`.
- **Steps (P3):** set enhancement mode to `caller_supplied` and submit `enhanced_prompt="ả" * 400_000` (1.2 MB UTF-8). Output: `STATE accepted False None open 1`, `RUNS [] TASKS []`, and after `aclose` still `accepted False`.
- **Observed vs expected:** the job is stuck in a non-terminal state until a restart, `count_open` counts it, and the API reports `accepted` forever. Repeating the request (an authenticated caller, up to `max_concurrent_jobs + max_queue_jobs` jobs) turns every later submit into 429 `generation_queue_full` for all actors. Expected: a refusal at admission, or a terminal `failed` with a precise code.
- **Minimal fix:**
  - Bound both prompts at admission so the record provably fits. Store prompt digests in `record`; the request bytes stay in their own artifact if needed.
  - In `_finalize`, if the full update fails, retry with a minimal update (`failure` plus reason), so the terminal write cannot fail on record size.
  - Add a test that an oversized request never leaves an open job.
- **Class:** terminal-write liveness (fail-open liveness, not pass). **Sibling sweep:**
  - Other `_finalize` failures leave the same open job: a busy timeout (`database is locked`), `artifact_publish_failed`, or a disk-full error inside finalize.
  - `_advance` failures already route to `_finalize_incident` and hit the same swallow.
  - GET can return 500 `generation_response_too_large` forever once the record exceeds `max_response_bytes` (1 MiB).

### F3 (P2, reasoned): decision 245(a) is not implemented. There is no interruption-policy setting (`fail` default, `resume` refused as unsupported).

- **Where:** `config.py` `GenerationPipelineSettings` and its sections have no interruption key (grep `interrupt|resume` in `config.py` and `generation_*.py` finds only the hard-coded `recover_interrupted`); `generation_jobs.py:606-653`.
- **Observed vs expected:** recovery is hard-coded. Decision 245(a) (user, 2026-10-10) requires two options in configuration, with `fail` as the default and resume optional; the brief allows resume to be refused as unsupported until GEN-RESUME. Today a profile that states `interruption: fail` is refused as an unknown field (`FrozenConfigModel` `extra="forbid"`, `config.py:434`). `resume` gets the same generic error instead of a precise `resume_unsupported_until_gen_resume`.
- **Minimal fix:**
  - Add `generation_pipeline.recovery.on_interrupt: Literal["fail","resume"]`, explicit in every profile and the factories, with `fail` committed.
  - A validator refuses `resume` with a precise message until GEN-RESUME.
  - `recover_interrupted` reads the setting.
  - Add override and refusal tests and a golden re-pin.
- **Also for PM triage:** a restart in `awaiting_selection` ends `needs_review` (PM decision 4). Decision 245(a) says "default fail (terminal non-pass on restart)". Both are non-pass. Confirm `needs_review` is the intended form of "fail", or map it to `failed: interrupted`.
- **Class:** user decision not wired into configuration. **Sibling sweep:**
  - 245(b), the shared 3-call cap: the same `escalation_job_id` reaches planner, caller keywords and enhancer (`generation_pipeline_runtime.py:245,272,367`). The cap lives in the escalation ledger.
  - 245(d), the selection wait: it is outside the deadline and holds no lease, because `release` runs in `_run`'s `finally` before the wait (`:945-948`).
  - 245(c) applies to editing, not here.

### F4 (P2, reasoned): configured Claude verification escalation is silently ignored on the generation path.

- **Where:** `generation_pipeline_runtime.py:527-530` builds one shared `VisualVerifier` with no `escalation`/`escalation_job_id`. Correction composes them through `visual_verifier_from_settings(..., allow_cloud, escalation_job_id)` (`visual_composition.py:796-862`). `_validate_generation_pipeline_enabled` (`config.py`, new) does not refuse `claude.escalation.roles.verification.enabled` with an enabled pipeline.
- **Observed vs expected:** in a user profile with `claude.escalation.enabled: true` and `roles.verification.enabled: true` (allowed in local and Vast profiles by R-236), take a generation job with `allow_cloud: true` whose local Qwen verdict is unverifiable. It ends `completed_unverified` with no escalation attempt, and nothing records that the configured role was skipped.
  - R-236 says escalation covers "all four roles (planner, prompt enhancement, verification, correction audit)".
  - CLAUDE.md s5 says an ignored field blocks release.
  - The author lists this as a residual, not as a PM decision pending user review. R-236/R-240 do not allow dropping a role.
- **Minimal fix:** either build the verifier per job through `visual_verifier_from_settings(resolved, allow_cloud=submission.allow_cloud, escalation_job_id=job_id)`, under the shared per-job cap with the R-240 merge, or refuse the combination at config load with a precise reason until the wiring task lands. Record the decision.
- **Class:** configured capability dropped on one path. **Sibling sweep:**
  - Planner and enhancer escalation are wired (ES-01 test).
  - The identity judge (`qwen_inline_judge`) is a local-only role, outside the four.
  - Generator clients have no escalation.

### F5 (P2, reasoned): PM-1 changes the knowledge-service wire bundle `auto_reference_bundle_v2` without a version bump. The change also reaches correction.

- **Where:** `knowledge_auto_bundles.py:300-…`. `AutoBundleRights` gains required `license_id`, `rights_holder` and `attribution_duties` (no default; `_AutoModel` `extra="forbid"`, `:159-160`). `AutoBundleEntry.rights` is inside `AutoReferenceBundleBody` (`contract_version: Literal["auto_reference_bundle_v2"]`), whose digest covers the body (`:432-439`). Correction consumes the same body (`auto_references.py`, `auto_reference_artifacts.py`, `reviewed_authorizations.py`).
- **Observed vs expected:**
  - Bundles from a knowledge service at the previous build lack the fields. Services deploy independently (CLAUDE.md s8), and both builds label their bundles `auto_reference_bundle_v2`. The new correction and generation clients fail to parse them, so every auto-reference retrieval degrades to `retrieval_unavailable` (generation) or an auto-reference failure (correction), with no version diagnosis. The reverse skew fails the same way through `extra="forbid"`.
  - Stored v2 bundles from earlier runs no longer parse when re-verified.
  - The task file says "changes the generation bundle digests only"; that is inaccurate for the wire bundle.
  - Expected: a new `contract_version` (for example `auto_reference_bundle_v3`) that both sides refuse precisely, plus a recorded hash-scope change for correction. Alternatively, the digest-bound registry lookup that Gemini proposed, which keeps v2 unchanged.
- **Minimal fix:** bump the contract version on both sides, add a refusal test for the old version, and correct the task file's hash-scope statement. Or choose the lookup option (a PM-1 decision).
- **Class:** silent wire-schema change (protocol/binding). **Sibling sweep:**
  - `GenerationReferenceRecord` (generation-only, not on the wire): its digest change is fine, since no run recorded one.
  - Check whether any committed reviewed authorization or fixture pins a correction bundle digest. Not checked: no such pin was found in the delta tests, which passed.

## P3 and notes (non-blocking)

- **F6 (P3, PM decision): ownership answer.** A foreign job gets 404 `generation_job_not_found` (`generation_pipeline.py:762-766`, tested in `test_dl11_dl12…:806-813`). The Gemini correction shows that correction answers 403 `correction_job_forbidden` (`correction_jobs_api.py:1328-1331`). 404 leaks less and is consistent within generation, but one listener now gives two answers to the same condition. The PM should pick one and record it. Same-key replay across actors is scoped per actor (`generation_jobs.py:453`), which is safer than IR-03's 409.
- **F7 (P3): pre-mortem rows neither pinned nor listed.**
  - CL-16 (unconfigured family): the enhancer `ValueError` ends `failed: internal_error`. It fails closed, but there is no test and no precise code.
  - ID-12 (caller-enhanced keywords never mandatory): owned by the retrieval keyword set, but not listed.
  - PP-07 (Windows handle before rename): `_read_file` uses a context manager, but nothing is pinned.
  - FT-25 is listed as "not tested here". The actual behaviour is that every chunk fails, giving `failed: generator_failed`, not Gemini's text-only capped. It is unreachable at the committed values (4 x 16,777,216 = `max_total_pixels` 67,108,864).
  - Every other Claude or Gemini row is either pinned (I spot-checked CL-01/02/04/05/06/12, DL-01-04/09/11/12/14, FT-01/03/04/06/10-12/15-18, ID-01-04/06/09-11, RT-01/02/04-06, LC-01-03, IR via the store tests, N2) or listed with a reason.
- **F8 (P3): mutants.**
  - M1 survived: `reference_items` source filter `== "original"` replaced by `True` (`generation_pipeline.py:460`). It is either equivalent under the fixture ids or unpinned. Add a case where the caller-enhanced ledger reuses an original requirement id.
  - M3 survived: the `_retrieve` binding check `bundle.ledger_sha256 == plan.keyword_set.ledger_sha256` replaced by `True` (`:1135`). ID-04 pins only `job_id`; add a ledger-mismatch case.
  - M2 was killed (removing the enhanced-ledger guard at `:967`).
- **F9 (P3): retention 0.** The residual says the CLI "may" find candidates purged. That is certain: `_finalize` calls `sweep_expired(now)` right after setting `purge_at = now + 0` (`generation_pipeline.py:1407-1408`, `generation_jobs.py:583-589`). Every candidate route returns 410, and `candidate_files` is always empty. The committed value is 604800, so the impact is limited. Document it, or keep bytes until the first read.
- **Notes:**
  - `_update` stamps `updated_at` with `datetime.now(UTC)` instead of the injected clock (`generation_jobs.py:683`).
  - `_generate` holds the heavy slot during the busy backoff sleeps (`:1263-1265`).
  - The `qwen-image-2-1.example.yaml` heavy-stage value is 4. It relies on the host GPU lease for residency, and the pipeline is disabled there.

## Coverage table

| Dimension | Result |
|---|---|
| Fail-closed invariant (single `completed` writer, allowlist, unknown error -> `failed`, store proof guard, DB triggers) | holds; property tests pass under `explore`; no finding |
| Pre-mortem rows (Claude + Gemini) | F7 (P3); otherwise pinned or listed |
| Stage order; lease release on success, failure, cancel, deadline | order is correct; `release` is always called in `finally` (CL-06 x4, CL-12); F1 for the deadline semantics |
| Retrieval unavailable vs no match (R-229) | correct for client, setup, principal and binding errors (FT-06, RT-01/02/05); broken for a stage overrun (F1) |
| Enhancement priority (R-188/R-231, Q-4) and trusted original ledger | caller prompt first, else VLM, else plain; the original ledger goes to acceptance; an enhanced ledger is refused (M2 killed); no finding |
| SELECT-ACCEPT wiring | `resolve_selection` automatic, manual and deadline_default; manual never upgrades; the selection wait holds no lease; no finding |
| Escalation job id and shared cap | one id for planner, keywords and enhancer; F4 (verification role ignored) |
| Licence duties (R-238, PM-1, Q-2) | generator and `enhancer_only` duties come from the frozen bundle; nothing is added when there is no duty; F5 (wire version) |
| Durable jobs, idempotency, restart (decision 245) | CAS, TTL and per-actor keys are correct; F3 (policy key missing); F2 (stuck job) |
| API/CLI auth and ownership | shared authorizer, fails closed; strict closed body; F6 (404 vs 403) |
| Configuration audit (validation, profiles, overrides, literals, `max_concurrent_heavy_stages` 1/1/4/4/4) | new keys are validated and explicit, golden re-pins verified; F3 (missing key), F4 (ignored key) |
| Concurrency measured | CL-01/02 peak counter with doubles (1 vs 2 heavy slots); measured, not claimed; no finding |
| Golden digests | the golden test passes on the recomputed pins |
| Author PM decisions and residuals | decision 1 (enhanced-only ref capped) is sound; decision 4 under F3; the "no verification escalation" residual is F4; the retention residual is F9 |
| Security and secrets | no secret read or logged; exception text not logged; path containment re-resolved; no finding |
| Docs | not reviewed beyond `configs/README.md` (docs are updated at acceptance per decision 113) |

## not_run

- ruff and mypy (no suspicion). Full suite and CI (policy). Live, GPU and network runs (not allowed).
- `test_auto_reference_authority` and `test_auto_reference_use_guard` (brief).
- Mutants beyond the 3 above (cap of 3).

## Handoff

- **Current status:** review written; verdict RETURN with five P2 findings (F1-F5) and four P3 findings (F6-F9). Not staged, not committed. Scratch removed.
- **What was already done:** a full single-pass review, 504 delta tests under `explore`, 3 probes, 3 mutants.
- **What the next agent must do:** the PM merges this review with Gemini's and triages. F3 and F4 may need a user or PM ruling (resume refusal wording; wire verification escalation or refuse it). The implementer then fixes F1-F5 as classes in one attempt.
- **What must not be repeated:** the delta run and P1-P3 on these bytes; re-deriving the integration map.
