> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3-FOLLOWUP a1

## Task brief

- **Task name:** R3-A3-FOLLOWUP a1; implementer, assigned Sol / medium.
- **Objective:** fix consumer-versus-owner failure recording; correct the synthesis docstring; cover rejected-proposal retention; repair eight inherited test fixtures without changing validators.
- **Current status:** BLOCKED on final scratch cleanup only; implementation ready for delta review. Base `d44fb75` is `415b9b7` plus the cited review only; clean at start.
- **What was already done:** read review R1/notes, lessons digest, task template, startup indexes, and relevant implementation/fixtures.
- **Scope and affected files:** `correction_jobs.py`, `config.py`, `test_a3_synthesized_placement.py`, `test_support_deadline_completion.py`, `test_correction_runtime.py`, this handoff.
- **Expected output:** one PM-owned commit; CPU/source evidence only.
- **Acceptance criteria:** parent reason/ETag untouched by child-own failure, real parent revocation still refuses; rejection ends retention; eight inherited nodes pass; 3–6 copied-source mutants, scoped tests, ruff/mypy.
- **Constraints and security cautions:** no Git writes, PM-owned file edits, installs, network, providers, GPU or model loading. One pytest command at a time under the explicit Codex sandbox slot-limiter exception (shared lock directory is outside writable root).
- **What must not be repeated:** full suite, prior broad review selection, unchanged reviewer mutants MA/MD.

### Research required before code

No external research: project-owned failure recording, retention, configuration documentation and test fixtures only. No new library API.

### Configuration impact

No new or changed runtime setting, key, validator, profile or default. Failure recording separates the checked storage owner from the consumer outcome subject. The docstring describes existing decision-190c behavior. Candidate/job timeout changes are test overrides only; placement fixture gains real F4/registry authority rather than relaxing admission.

## Completion report

### Disposition and sibling sweep

| Item | Root cause / fix | Sibling sweep |
|---|---|---|
| R1 | Storage owner was also the post-error outcome subject. Bound lease now forwards the validated grant's `authorization.job_id`; only outcome recording uses it. Direct same-job uses retain their default subject. | Child cancellation, child terminal transition, and editor-only failure tracked. Child expiry/claim/lineage recheck failures reach the same corrected branch (source trace). Registry dispatch owner, image `lease.job_id`, owner purge-state check and `_auto_reference_lease` remain parent-bound. Coordinator transitions already use the consumer job. Explicit parent rights revocation and parent purge writes are intended owner events, not child failures. No other child-failure-to-parent writer found in `src`. |
| Stale docstring | Absent synthesis now publishes an F4 proposal, requires guard/review_required, and executes only in an attested child with parent-bound references. | Mismatch REPLACE/ATTRIBUTE description stays accurate; no validators/settings changed. |
| Rejection retention gap | Existing decision gate was correct but untested. Real synthesis fixture now also supports an immutable reject decision; test checks retention false, completed purge and image files absent. | Existing acceptance/child-end tests retained; no runtime retention change. |
| Eight inherited failures | Candidate override 1120 < 1420 minimum; placement fixture lacked decision-148 authority. Test budgets now 1440/4560; deadline fixture uses a real F4 fork and registry-resolved request/authority. | Current dev has three routes; stale two-route assertion repaired to check configured order, with SDXL's resource domain checked on its actual final route. Seven placement clock nodes include boundary/property variants. Runtime validators unchanged byte-for-byte except unrelated docstring bytes. |

### Development findings (corrected)

- Baseline copied-source R1: **2 failed, 1 passed**, 61.81 s; cancellation and completed child falsely changed the parent reason, editor-only control passed.
- First post-fix selection: **19 passed, 1 failed, 17 errors**, 280.40 s. All 17 A3 tests other than rejection passed, including R1 and existing 190c attacks; configuration node passed. Rejection test used the publication instead of the separate decision accessor (corrected). Deadline fixture resolved with an actor borrowed from a different fixture; now obtains the actor from the actual child (corrected). No validator relaxation.
- One shell quoting SyntaxError prevented a scripted test edit; no files changed by that command. Replaced it with `apply_patch`.

### Self-review and residuals

Checked owner/consumer identities, all production revocation-record callers, default same-job compatibility, cancellation/interrupt propagation, owner lease and purge-drain binding, real F4 authority admission before the deadline hook, configuration mapping and validator preservation, fixture teardown and source freeze. No network/provider/GPU evidence is claimed. Review notes N3 (rights TTL must cover review latency plus preparation horizon), N4 (any inherited allocation drop refuses) and N5 (generic authority-refusal label) remain unchanged and outside this follow-up.

### Commit scope (PM owns Git)

1. `src/image_correction/correction_jobs.py`
2. `src/image_correction/config.py`
3. `tests/unit/test_a3_synthesized_placement.py`
4. `tests/unit/test_support_deadline_completion.py`
5. `tests/unit/test_correction_runtime.py`
6. `tasks/R3_A3_FOLLOWUP_TASK.md`

### Research evidence

| Question | Source at `d44fb75` | Read | Finding | Class |
|---|---|---|---|---|
| R1 root cause | `tasks/R3_A3_FIX_REVIEW_CLAUDE.md`; `correction_jobs.py:1688,1944`; `reviewed_authorizations.py` dispatch | raw | Post-error recheck writes to owner; registry grant independently identifies consumer | source-verified |
| Retention | `test_a3_synthesized_placement.py`; `correction_jobs.py` retention helper | raw | Existing real synthesis/F4 fixture can stop before decision; rejection must end retention | source-verified |
| Deadline test admission | `test_support_deadline_completion.py`; `test_reviewed_placement.py::integrated`; `support_assembly.py:701` | raw | Placement requires registry-resolved authority before tail hook | source-verified |
| Override minimum | `config.py:5770`; `configs/dev.yaml`; configuration factory test | raw | Candidate minimum 1420 s; job must cover planning plus three ordered candidates | source-verified |
| Process/check conventions | `tasks/LESSONS_LEARNED.md` digest; `pyproject.toml`; `tasks/AGENT_TASK_TEMPLATE.md` | raw | Scoped tests, strict project mypy, owned temp, frozen source for hash-bound fixtures | source-verified |

### Configuration audit

| Value/behavior | Configuration path | Validation | Profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Failure outcome subject | None: authority identity, no user choice | registry-bound consumer, owner lease unchanged | N/A | R1 regression / existing parent attacks | safety-bound |
| Absent ADD docstring | existing `correction.references.synthesize_absent_add` | unchanged | unchanged false default | existing proposal tests | configurable (unchanged) |
| Candidate/job test budgets | `correction.service.candidate_timeout_seconds`, `job_timeout_seconds` | unchanged runtime cross-field validator | dev unchanged | configuration factory override | test-only |
| Placement test authority | no setting | real F4 fork and registry resolution | N/A | seven deadline nodes / property | test-only |
| Rejection retention | no new setting; existing bounded retention | existing decision gate | unchanged | rejection regression | safety-bound |

### Checks

Environment: canonical read-only `.venv` Python **3.12.10**, interpreter/pip locations verified; user site and bytecode writes disabled, faulthandler enabled. Initial worktree import origin asserted, then copied-source origin asserted in pytest controller/workers by `origin_guard`. Every pytest used explicit forward-slash `-o pythonpath=<wt>/.tmp/a3followup1/src-copy`; TEMP/TMP/basetemps stayed under this task scratch. Used the explicit Codex sandbox limiter exception: **one test command at a time**, at most two workers. No installs, models, GPU, providers or network calls.

| Check | Actual result |
|---|---|
| Before-fix R1, copied source, `-n 0` | 2 failed / 1 passed; expected wrong-parent failures, 61.81 s |
| A3 module after fix (first selection) | 17 passed; new rejection node failed on its test accessor and was corrected; existing 190c attacks and all R1 cases passed |
| Final affected selection, copied source, `-n 2` | **219 passed, 1 skipped**, 2383.64 s; rejection node plus complete `test_support_deadline_completion`, `test_correction_runtime`, `test_correction_jobs`, `test_auto_reference_revocation`, `test_auto_reference_use_guard` |
| Eight inherited nodes | All pass: runtime override node plus seven placement deadline variants (included in final affected selection) |
| Per-file affected counts | Runtime 64; rejection 1; deadline 18; jobs 38 + 1 skip; revocation 23; use guard 75. JSON report below |
| Combined final coverage | **236 distinct passed, 1 skipped**: 17 successful A3 nodes from the first selection plus final affected selection |
| Skip | `test_correction_jobs.py:172`: `directory links are unavailable on this test host` |
| Ruff check, all five changed Python files | `All checks passed!` |
| Ruff format --check, all five changed Python files | Exact output: `5 files already formatted` |
| Mypy, project strict config, both changed runtime files | `Success: no issues found in 2 source files` |
| Source freeze | All **196** package Python files match copied source; source-manifest report |
| Git diff --check | Pass; no Git writes |

The long final properties were diagnosed rather than retried: local process CPU inspection via `Get-CimInstance` returned `Access denied`; a targeted count of the owned interleaving fixture's example directories advanced **21 → 24**, followed by successful pytest completion. No crash, access violation or hang observed. No servers were started outside test-owned fixtures.

Commands used the absolute interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B`:

```text
-X faulthandler -m pytest -p origin_guard -o pythonpath=<wt>/.tmp/a3followup1/src-copy -n 0 --basetemp=.tmp/a3followup1/before -q tests/unit/test_a3_synthesized_placement.py::test_child_own_editor_failure_never_revokes_parent
-X faulthandler -m pytest -p origin_guard -o pythonpath=<wt>/.tmp/a3followup1/src-copy -n 0 --basetemp=.tmp/a3followup1/focused -q tests/unit/test_a3_synthesized_placement.py tests/unit/test_support_deadline_completion.py tests/unit/test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values --junitxml=.tmp/a3followup1/focused.xml
-X faulthandler -m pytest -p origin_guard -o pythonpath=<wt>/.tmp/a3followup1/src-copy -n 2 --basetemp=.tmp/a3followup1/affected -q tests/unit/test_a3_synthesized_placement.py::test_rejecting_proposal_ends_parent_image_retention tests/unit/test_support_deadline_completion.py tests/unit/test_correction_runtime.py tests/unit/test_correction_jobs.py tests/unit/test_auto_reference_revocation.py tests/unit/test_auto_reference_use_guard.py --junitxml=.tmp/a3followup1/affected.xml
-m ruff check src/image_correction/correction_jobs.py src/image_correction/config.py tests/unit/test_a3_synthesized_placement.py tests/unit/test_support_deadline_completion.py tests/unit/test_correction_runtime.py
-m ruff format --check src/image_correction/correction_jobs.py src/image_correction/config.py tests/unit/test_a3_synthesized_placement.py tests/unit/test_support_deadline_completion.py tests/unit/test_correction_runtime.py
-m mypy --config-file pyproject.toml --cache-dir .tmp/a3followup1/mypy src/image_correction/correction_jobs.py src/image_correction/config.py
```

`<wt>` is `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-integration`. CPU/unit/mock-contract evidence only; test-owned human attestation and editors are labelled doubles, not live evidence.

### Mutants

**3/3 killed**, copied-source changed lines only. Each uses only the R1 `[cancel_requested]` node, `-n 0`, a 300 s subprocess cap and faulthandler diagnostics at 120 s (test-only driver bounds). Each exited 1 with exactly one test-body assertion failure and **zero fixture/import errors**. Every mutated file was restored after its run; all 196 copied package files matched the saved source manifest afterwards.

| Mutant | Changed target | Killing assertion |
|---|---|---|
| M1-owner-outcome | Record on storage owner instead of consumer | Parent reason changed to revoked |
| M2-missing-consumer-binding | Delete `consumer_job_id=grant.authorization.job_id` forwarding | Parent reason changed to revoked |
| M3-lost-consumer-outcome | Delete corrected failure-record call | Child reason stayed `None` instead of recording authority refusal |

Exact interpreter/test commands are preserved in `reports/mutants.json`; failure messages in `reports/mutant-failures.json`, with one small log per mutant.

### Reports and cleanup

Small cited reports under `.tmp/a3followup1/reports/`: `affected-counts.json`, `affected.xml`, `source-manifest.json`, `mutants.json`, `mutant-failures.json`, `M1-owner-outcome.log`, `M2-missing-consumer-binding.log`, `M3-lost-consumer-outcome.log`.

**Cleanup blocked:** automatic approval review rejected the guarded PowerShell removal of this task's `.tmp/a3followup1` children (keeping `reports`) with exact reason **`blocked by policy`**. Process creation was rejected before the guard/removal ran. No alternate deletion method, permission bypass or escalation attempted. **0 bytes reclaimed by final cleanup**; source copy, pytest/mutant basetemps, driver, tool caches and small reports remain under this one owned task root. PM must remove its non-report children. Nothing remains running: all six pytest invocations, mypy and the sequential mutant driver completed; no detached process was started. Independent process CPU inspection was unavailable (sandbox `Access denied`), as recorded above.

### not_run

| not_run | Reason |
|---|---|
| All other test files, full suite, CI, Linux native, live provider/GPU/model/network tests | Outside changed/directly affected scope or unauthorized |
| Original eight-node baseline | Already reproduced and source-classified in the cited review; final corrected nodes ran |
| Previous review MA/MD mutants | Unchanged targets; equivalent at current callers and redundant |
| Reviewer MB retention mutant replay | Runtime target unchanged; tracked real rejection/retention regression added and run instead |
| Mutants beyond the three changed-line targets | Bounded scope; no broad mutation campaign |
| Docstring text tests | Documentation-only correction |
| Mypy on test modules / flake8 | Tests are outside project-configured mypy source inputs; Ruff covered all changed Python; flake8 not requested in this follow-up |

## Handoff

- **Current status:** BLOCKED on final scratch cleanup; code/test delta complete and ready for independent review. Full handoff cannot satisfy footer rule 8 until PM cleanup.
- **What was already done:** all four requested items fixed; sibling sweep, configuration audit and self-review complete; 236 distinct passes / 1 host skip, Ruff and project-scope strict mypy pass, 3/3 changed-line mutants killed and copies restored.
- **What the next agent must do:** PM removes this task's non-report scratch after verifying no processes are using it; obtain fresh delta review, then stage/commit exactly the six listed paths. No Git write was performed here.
- **What must not be repeated:** the successful selections on the same bytes, prior broad review suite, unchanged reviewer MA/MD mutants, or a workaround for the rejected cleanup command.

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.
10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.
