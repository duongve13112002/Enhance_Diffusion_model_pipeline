> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3_TEST_UI review B: UI package, flows, profiles (R-267, R-261; decisions 542, 567, 568)

Reviewer: Sonnet 5.5, read-only single pass (decision 112), diff `20d1f568..cca0c299` in `r3-test-ui`. Nothing was edited except this file.

## Step 0 (read-only role, atop the report)
Unknowns: whether the page can drive all three flows with every input the services need; whether labels/prompt-text ids stay inside the root on Windows; whether the page script matches the route schemas; which profiles now fail; whether the docs give a runnable start. Plan: read the page, app, runs, labels, ids, prompt_texts, settings, paid_gate, the glue and both clients; run the named test sets; drive the entry once on loopback with no service behind it; probe ids, profiles and the user's local profiles. Finish line: every item 1-5 answered with a probe or a file:line.

## Verdict: FAIL (1 P1, 3 P2, 6 P3)
The P1 is that generate+edit cannot do what R-267 / the Step 0 plan describe. The P2s are R-267 details missing for generation, a paid gate that is hand-declared, and a start recipe that cannot reach a running flow.

## Findings

### P1-1 Generate+edit sends the generation prompt to the edit stage; the page has no field for the edit instruction
- `src/image_correction/test_ui/runs.py:400` (`self._edit(profile, record, prompt, source)` in `_generate_then_edit`); `page.html:22` (one prompt textarea); `app.py:49` (`run` keys have no second prompt). Step 0 (`tasks/R3_TEST_UI_TASK.md` plan) said "the user then types the edit prompt". `rg "edit_prompt|second prompt"` in the package, glue, config and tests: no hit.
- Probe: `test_generate_then_edit_edits_the_digest_checked_generated_bytes` asserts only ids/digests. In the flow the edit stage receives e.g. "a red cup" as its instruction for the just-generated red cup.
- Observed: the edit step edits with the generation prompt, so the user cannot test "generate, then edit with an instruction" (the real flow R-267 names). Expected: a separate edit prompt (field on the page, key `edit_prompt` in the `run` body, required for `generate_edit`, bound into the flow record by hash), or an explicit two-step page (generation finishes, user types the edit prompt, a second request starts the edit stage).
- Impact: one of the three flows the user wants to test is not testable as intended; results would be labelled against a wrong instruction.
- Root cause: the flow was modelled as one request with one prompt; the second stage reuses the only prompt variable.
- Sibling sweep: `RunRecord` stores one `prompt_sha256` (`runs.py:107`); `flow` record has no edit prompt hash; `_edit` is also called from `_run` for the plain edit flow (correct there); README line 618 describes the flow without stating the prompt reuse. The label/export path is unaffected (per stage run id).
- Minimal fix: add `edit_prompt` (optional key, required and validated for `generate_edit` with the same bounds), pass it to `_edit` in `_generate_then_edit`, store its hash in the record, add a page input shown for `generate_edit`, and a test asserting the edit backend call gets the second prompt.

### P2-1 Generation results show no planner requirement list, verifier verdict or per-step timings
- `page.html:131-142`: the verdict / requirements / preservation / timings block renders only when `stage.details` exists; `test_ui_serve.py:423 _write_details` writes `details.json` for edit only. `runs.py:502-515` reads only `terminal.json`, `details.json` and the prompt text; `timing.json`, `job.json`, `calls.json` (written by the driver per case) are never read.
- Observed (code + live drive with no service): a generation stage shows the raw `terminal.json` row as one JSON line (`driver_wall_seconds`, `planner_attribution`, `reference_trim`, `caps`, `result` are inside it) and the rewritten prompt, but no requirement list, no verdict slot and no timing slot; a missing part is not marked "not exposed" either. R-267: "Each result shows ... planner requirement list, verifier verdict and per-step timings".
- Impact: for generation (and the generation half of generate+edit) the user cannot see the details R-267 lists; "references sent" is only inside the unformatted terminal row.
- Root cause: details were built for the edit route only; the generation side relies on the driver's evidence files that the view never opens.
- Sibling sweep: edit has all four slots; `kv()` prints "not exposed by the service" for null but generation never reaches it; `timing.json` holds only enhancement timing plus wall seconds (`run_generation_e2e.py:715-731`), so "per-step timings" for generation needs the job record (`job.json`) or a service part.
- Minimal fix: have `_case_view` also return a bounded projection of `job.json` / `timing.json` (planner ledger ids, verifier verdict from `result`, `reference_trim`, timings) and render each slot with "not exposed by the service" when absent; render `<details>` blocks (R-267 says "expandable"; today only a fieldset and one-line JSON.stringify).

### P2-2 The paid gate depends on a hand-declared `paid` block; `allow_cloud: true` with `paid: null` runs unconfirmed
- `settings.py:108-118` (`validate_profile` has no cross rule); Step 0 plan promised "paid surfaces are derived from the validated settings, never hand-declared; unclassifiable = treated as paid". `test_ui_serve.py` never inspects the runtime profile for Claude/Gemini (only the window reader does).
- Probe (`probe_cloud.py`, reproduced): the shipped `local-8gb` entry with `allow_cloud: true`, or with `edit_policy.allow_cloud: true`, and `paid: null` validates and is accepted; a start then needs no token. The shipped runtime profile has `claude.enabled: true`, `escalation.enabled: true`, `roles.planner: true` (probe_paid.py); `local-8gb` is free only because its plan says `allow_cloud: false` (escalation needs `allow_cloud`, `claude_escalation.py:64`).
- Impact: S05 "paid run = per-run go" holds only for entries someone declared paid. One flipped boolean (or a user's local runtime profile with the Haiku arm under a `paid: null` entry) spends without a click. Failure is silent.
- Root cause: paid-ness is declared in the UI config instead of derived from the services' effective profile.
- Sibling sweep: `generation_plan_document` (`allow_cloud`), `edit_plan_document` (`policy.allow_cloud`), `make_window_reader` (claude only: a `paid.provider` other than `claude` is always refused, so a Gemini entry cannot run at all, not documented), runtime `claude.primary_vlm_arm` (not read by the UI at run time). The shipped Haiku entry itself is correct: `window_decision: null` gives 403 `paid_window_not_granted` (live drive).
- Minimal fix: at load, refuse `allow_cloud` / `edit_policy.allow_cloud` true unless `paid` is set; in the backend, before a stage, refuse when the resolved runtime profile has an enabled Claude arm/role beyond escalation-off or a Gemini generator/VLM and `profile.paid is None`.

### P2-3 No runnable path from the shipped files to a working run; docs give one sentence
- Live drive: the documented command starts and serves (`GET /` 200, Host `evil` gives 421, Haiku gate gives 403). A generation start on `local-8gb` ends `failed` / `generation_pipeline_disabled` at once because `r3-gen-8gb-correction.example.yaml` keeps `generation_pipeline.enabled: false` (`line 1806`). The Haiku entry names `configs/local/r3-test-ui-haiku.local.yaml`, which does not exist. In the worktree the command cannot run at all (no `.venv`: `project_venv_missing`); it runs from the canonical root.
- `scripts/r3_e2e/README.md:631` says only "use a local copy". Missing: the `correction-serve` command and profile for the pair (the runtime digest the UI computes must equal the server's), a UI config copy under `configs/local/` that names it, ports (8765 UI, 8070 service), the SSH tunnel rule (browser port must equal `port`, because Host/Origin lists are exact), and that edit identity is by service id only.
- Impact: the user's goal (test the flows themselves) cannot be reached from the docs; first click gives a fixed code with no hint.
- Root cause: examples ship with the pipeline disabled and docs stop at the UI side.
- Sibling sweep: `configs/README.md:646` and `docs/generation-pipeline.md` describe keys only; `docs/generation-pipeline.md` has no mention of `POST /v1/correction/edit-jobs` or the correction details route (they are in the README only).
- Minimal fix: a short "first run" list in `scripts/r3_e2e/README.md` (copy runtime profile, set `enabled: true`, start `correction-serve --config <copy>`, copy UI config, run the entry, tunnel mapping).

### P3-1 Reserved Windows device name as id gives HTTP 500
- `ids.py:61` (`current.exists()`), probe `probe_nul.py` and live drive: `GET /api/stages/nul/images/0` gives 500 `internal_error` (OSError WinError 87); the same raise happens in `labels.latest`, `labels.add` (via `_terminal_bytes`), `labels.export` for run id `nul`. `con`, `aux`, `prn`, `com1`, `lpt1`, `conin` are handled (404/409). Nothing is created or escapes the root.
- Root cause: grammar `[a-z0-9][a-z0-9-]*` admits reserved names and `contained_child` does not map OSError to `IdRefusedError`.
- Sibling sweep: `PromptTextStore.read` already catches OSError (safe); `PromptTextStore.write` is not reachable by a request (ids come from the manager; the probe, which passed `aux`/`com1`, created such directories only because the probe called it directly); `runs.view`/`list_runs` use the flows file and are safe.
- Fix: catch `OSError` in `contained_child` and raise `IdRefusedError("path_refused")`.

### P3-2 Images are listed without captions; final image not marked
- `page.html:143-146`, `runs.py:517-532`: all image files under the case (candidates and deliverable) are shown in sorted path order with only an `alt`. The terminal row names `deliverable_file`, unused. With n>1 or an unverified result the user cannot tell the delivered image from a candidate.
- Fix: return `{name, role}` pairs (role from `deliverable_file`) and show a caption.

### P3-3 Page error handling
- `page.html:179` (cancel), `:184` (poll timer), `:101` after `refreshRuns` are un-awaited or uncaught: a failed poll or cancel stops updating silently; `api()` (`:49`) calls `response.json()` on non-JSON bodies. `confirmToken` is cleared before the request (`:99`), so a refused start (for example `too_many_runs`) needs a new confirm click. No XSS found: every service string goes through `textContent` / `JSON.stringify`, the image `src` uses `encodeURIComponent`, the CSP is nonce-only.
- Fix: wrap the timer and cancel in try/catch showing the fixed code.

### P3-4 A run killed with the UI stays "running" forever
- `runs.py:485-492`: after a crash the persisted flow record says `running`; the page polls it and offers Cancel, which returns 404 `run_unknown`. Graceful shutdown is correct (`cancelled`).
- Fix: on start, mark any persisted `running` record without a live task as `interrupted`.

### P3-5 Mask and reference inputs, and the manual "edit this image" path, are not offered
- The edit request carries image + prompt only (`edit_plan_document`, `app.py:49`), matching R-267's wording ("uploaded image + prompt"), so not a defect against R-267. When generation does not pass, the edit is skipped (`runs.py:392-395`) and the user cannot choose that image as the edit source. Declared limitation; list it in the README.

### P3-6 Docs say the user's `*.local.yaml` need the three keys; none of them can load anyway
- Probe `probe_local_profiles.py` (scratch copy, nothing edited; base-vs-head cause by patching the three keys in): all 21 `*.local.yaml` files in the user's `configs/evaluation/` that carry `generation_pipeline:` now lack the three keys (this diff adds the requirement), and none loads even after adding them: they already fail on earlier schema drift (`policy.change_kind_ceiling` required in 8; `vlm.enhancement` / `reference_verification` not declaring every setting in 13). List: `r3-gen-8gb-w4-{edit-haiku-global,edit-haiku,edit-merged,edit,gen,global-q-none-439,global-q,haiku-439,haiku-verify,haiku,qwen}`, `r3-smoke517-{edit,gen,q,qe,src}`, `r3-w4-s6-flux2`, `zz-fold-risks-haiku-{e2e-v03,probe-3,probe-4}`, `zz-planner-remeasure` (all `.local.yaml`). The README line "need the three keys" is true but incomplete; a user copying an old local profile for the UI will hit other errors first. Say: start from the tracked example.
- No `configs/local/` directory exists in the main checkout.

## Checks answered (items 1-5)
1. Flows: generation OK (prompt, profile); edit OK (upload + prompt; upload bounded by bytes and pixels; digest bound); generate+edit P1-1. Service answers shown: state, error code, stage reason, passed, exit code, terminal row (unformatted), images, details (edit), prompt text or "not available". Missing: generation details (P2-1).
2. Labels/export: label dir `labels/<run>/<case>/user-label.N.json`, prompt text `prompt-texts/<run>/<case>.json`, the same `check_run_id` / `check_case_id`; export builds `judging-user-verdicts/1` from verdict, criteria, note only (no prompt text, `labels.py:180-187`). Odd ids probed live and in-process: `..`, `a/b`, `a\b`, `é`, 65 chars, trailing newline, `%2e%2e`, `..%2f..` all refused (404); `con`/`prn`/`com1`/`lpt1` refused (409/404); `nul` 500 (P3-1). Path length: worst label path under the worktree root is about 212 characters (below 260). Windows and Linux: ids are lowercase ASCII, so case-insensitive collisions cannot occur.
3. Page script: field names match the routes (`profiles`, `limits`, `paid-gate` reply, `runs` body keys, `stage` keys, `details` keys against `_DETAILS_KEYS`, `labels` body/reply); no unescaped HTML (no `innerHTML`); error handling gaps P3-3.
4. Profiles: all 6 tracked generation profiles and `tests/config_factories.py` carry 32 / 4194304 / 3600.0 (no overlay has an `admission:` block); the Haiku entry sets every key and is refused without a window (live: 403 `paid_window_not_granted`); gate weakness P2-2; user local profiles P3-6.
5. Docs: key text matches code for hold keys, paths and guards; start command works from a root with `.venv`; gaps P2-3, P1-1 (flow described without the prompt reuse), P3-5.

## Tests run (foreground, `test_slot.py`, absolute venv interpreter, `-n 2`, private basetemp)
| Set | Result |
|---|---|
| `test_test_ui_app`, `_core`, `_prompt_texts`, `_serve` (all files with `test_ui`) | 221 passed, 3 skipped (symlinks, privilege) |
| `test_config_key_effect`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` | 1053 passed, 1 warning (starlette/anyio deprecation) |
| local-profile load probe, id probes, live loopback drive (profiles, Host refusal, paid gate, one generation start, label and image id probes) | as above; server stopped by recorded PID |

`not_run` (with reason): `test_evidence_hash_scopes` (no suspicion: the diff adds no import to a pinned closure per the task file), the `configs/` sweep (no profile effect suspected beyond the passed pin suites), importers of changed modules (no concrete suspicion in my half), own mutants (no mutant: findings are about missing behaviour, not mutated lines), the page script in a browser (none available; read statically and its routes driven over HTTP), symlink tests (skipped on this host), live services, GPU, paid and network calls.

## Cleanup
Scratch under `.tmp/r3-test-ui-reviewB/` removed at the end; the UI server (PID in `serve.pid`) was terminated and port 8765 checked.
