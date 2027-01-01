> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUAL-SIGNALS attempt 1: Sonnet review (decision 112)

Delta `405544a0..052e119a`, branch `r3-qual-signals-20261017`. Reviewer: fresh Sonnet 5.5 (one of two; Gemini in parallel). Read-only except this file. R-254, R-255, R-261.

**Verdict: READY.** No P0-P2. Four P3 (nonblocking) test-coverage and documentation items below.

## Checks run (once, same bytes)

| Check | Result |
|---|---|
| `test_slot` pytest, worktree `src` on `PYTHONPATH`, `-n 2`, `ANTHROPIC_*` cleared, import origin asserted (worktree `src`): `test_images_edit_signals_projection.py`, `test_b3_response_boundary.py`, `test_flux2_private_http.py`, `test_qwen21_qualification.py`, `test_images_edit_qualification.py` | 433 passed, 3 skipped (the skips are platform or checkout reasons: no worktree `.venv`, no diagnostic runs, Linux procfs) |
| `--hypothesis-profile=explore`, the 2 new property tests, once | 2 passed |
| Probe `probe_digest.py` (real `create_editor_app` with a `SignalFront`): served `capacity` vs `_json_sha256(editor_capacity_wire(config))` in the FLUX and Qwen modules | equal for both; `warm` not in the served block; served top-level keys include `signals` |
| Probe `probe_warmed.py`: a post-cold-start `signals` block built by the producers (`ColdStartRecorder` close, real `sha256`, float seconds, scope `worker_spawn_to_ready_slowest`, `closed`/`failed` states) | accepted by `project_service_info` (correct behaviour) |
| Own mutants (scratch copy, focused file only) | 2 run, both survived (findings 1 and 2); a third was `not_run` because the author's M1-M10 already cover the remaining branches |
| ruff / mypy | `not_run` by me (author ran once; no concrete suspicion) |

## Findings

No P0-P2. All four are P3: they do not fail the attempt.

| # | Sev | File:line | Probe | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| 1 | P3 | `tests/unit/test_images_edit_signals_projection.py` (no test) / `src/image_correction/images_edit_qualification.py:2204-2209` | Mutant: replace the digest and scope checks with `digest is None` and `scope is None` (refuse every non-null value). Ran the 53 tests | All 53 pass (mutant survives). Expected: a test fails. Cause: the only real document is a never-cold-started one (`cold_starts_total` 0, all readings `None`). The mid-run `fetch()` after the first request serves a warmed block (real digest, floats, scope string, `capacity.cold_start_seconds_last` float). The code accepts it today (probe), but a regression there would only show in a live window | Add a positive test: producer-built warmed block (as in `probe_warmed.py`) is accepted; mutate one field at a time and expect refusal |
| 2 | P3 | `images_edit_qualification.py:2186-2189` | Mutant: delete the `elif type(item) is float` bound in `_project_signals_capacity`. Ran the 53 tests | All pass (survives). `capacity-nan` is caught by pydantic and the property test only requires "accepted or typed refusal"; a finite 1e300 `cold_start_seconds_last` with `cold_starts_total >= 1` is never tried. Impact is nil today (the block is dropped), so this is hygiene only | Add a `capacity-huge-float` case with a consistent warmed capacity (total 1, seconds 1e300) |
| 3 | P3 | `tests/unit/test_flux2_private_http.py:1359`, `tests/unit/test_qwen21_qualification.py:2140` | Reasoned: both digest tests compare `_wire_config_digests` with `_json_sha256(editor_capacity_wire(plain))`, the same function the fix calls, and the Qwen runner double now serves that same function | The tests prove the warm policy no longer moves the digest, but not that the digest equals the hash of what the real app serves. Test plan item 2 (real `create_editor_app` body fed to the HTTP capacity comparison) was not done; the FLUX runner tests stub the digests to `"c" * 64`. My probe shows the equality holds now (served `editor_capacity_wire` at `editor_service.py:2105`), so no defect. A later change to the served capacity block that bypasses `editor_capacity_wire` would pass these tests | Add one test: serve the real app (as `_real_document_text`), assert `_json_sha256(doc["capacity"])` equals `_wire_config_digests(...)[0]` for a config equal to the served one (or assert the served `capacity` equals `editor_capacity_wire(managed.config)`) |
| 4 | P3 | `tasks/R3_QUAL_SIGNALS_TASK.md` (sweep table) | Reasoned | The task answers "where is `warm` still bound" in Step 0 only by "lifecycle residency block and configuration digest". I confirmed the second: `configuration_sha256` (`flux2_private_http.py:778`, Qwen `qwen21_qualification.py:2483`) hashes `local.edit_evidence_projection()`, which dumps all `LocalEditorSettings` fields (incl. `warm_pool`, `resource_residency`, `idle_grace_seconds`, `config.py:2605,2748`, excluded set only `images_generations`, `flux_global_edit`, `reference_generation`). The first is not checked live by either HTTP runner (no `residency` read), as before. The live comparison of the served residency mode against the config is absent | Record at acceptance that warm is bound only through `configuration_sha256`; optionally a follow-up for a live `lifecycle.residency.mode` check |

## Coverage table (decision 112 dimensions)

| Dimension | Result |
|---|---|
| 1 Digest equals what the listener serves | Clean. `editor_capacity_wire` is the function served at `editor_service.py:2105`; probe confirms equal hashes for FLUX and Qwen; any differing served key or value changes the hash, so no path where a different served capacity passes. `warm` stays bound through `configuration_sha256` (finding 4) |
| 2 Projection closed at every depth | Clean. Exact key sets at `signals` (required plus optional `demand_waiting`), `capacity` (`CapacitySnapshot.model_fields`, strict model re-validated), `cold_start` (7 keys), `demand_waiting` (`DEMAND_SERVICES`); `local_stores` against `StoreInterface`, duplicates, and the replicable/stores contradiction; bool-as-int, float-as-int, NaN/inf, negative and huge numbers refused; duplicate JSON keys decided by the surviving value; `signals` missing accepted, `null`/non-object refused (the producer omits it without a front); never persisted; refusal text names only the field; the dropped block is scanned for the credential (producer-valid text fields `replica_id`, `profile_sha256` are the only free-text reflection points). Positive warmed path correct (probe) but untested (findings 1-2) |
| 3 Readiness | Clean. `ServiceInfoShapeError` is raised only by `_refuse` and re-raised at once (`images_edit_qualification.py:3913`); non-200, truncated and transport errors stay plain `ServiceInfoRefusedError`/`httpx.HTTPError` with the bounded retry and the deadline. Residual risk (accepted): a shape violation that is transient during start-up is now final; the served document's fields are static config and counters, so I found none. The capacity-one loop (`images_edit_capacity_one_qualification.py:252`) wraps a mid-run shape error into its own fixed message and does not wait |
| 4 Siblings | Clean. All five Images Edit qualifiers read through `fetch_service_info` and share the projection; `wp8_live_process.py:496` catches broadly into an unverified-owner stop. The other service-info readers (`flux2_private_http._service_info`, Qwen, `b3_cluster_smoke`, `cold_start_harness`) pick named keys; `images_edit_served_evidence.py:1204` already compares `editor_capacity_wire`; the three `asdict` configuration digests keep `warm` on purpose. I found no other closed projection or digest of the editor service-info |
| 5 Tests, literals | Each fix has a test that fails without it (author's M1-M10; I re-ran none of them, I ran two of my own, both survived: findings 1-2). The Qwen runner double change is honest in intent but now shares the production function (finding 3). Literals: key sets and constants are imported from the producers or pinned by `closed_schema_equals_what_the_producers_serve`; `_INFO_COLD_START_KEYS` is a typed copy pinned by that test; `_MAX_INFO_*` reused. No hidden default, no new user value. Classes in the task file are consistent with decision 315 |
| Docs, secrets, lifecycle | Docs deferred to acceptance by plan. No secret read or printed. Scratch (`.tmp/r3-qual-signals-review/`) deleted; no process started or left running; no Git writes |

## Open items for the PM

Findings 1-3 are test-only additions the author or PM may add at acceptance; none changes behaviour. Finding 4 is a documentation line. The Q2 follow-up (`signals.capacity` versus top-level `capacity` overlap unchecked) stays recorded as agreed.

**READY**

## Gemini review (second reviewer, same delta `405544a0..052e119a`)

Verdict READY; P0-P3 none. Read-only, no code run. Coverage clean on: digest equals the served `editor_capacity_wire`; `warm` still bound through `configuration_sha256` (and, for Images Edit only, the served `lifecycle.residency` checked by `_check_residency`); closed projection at every depth (unknown keys, bool-as-int, NaN/inf, huge numbers, `DEMAND_SERVICES` labels, null `signals` refused, missing accepted); credential scan of the dropped block; never persisted; shape refusal ends readiness, transient errors keep the bounded retry; SDXL, capacity-one and global-edit qualifiers share the projection; decision-315 literal classes (protocol-bound, safety-bound, test-only).

## PM integration

- Sonnet P3 items 1-4 added by the author (test-only plus the task-file note); the reviewer's two surviving mutants now die. Committed by the PM (the worker's guard blocks Git writes).
- Merge tests: every test file importing a changed module (lesson from CI-FIX18).
