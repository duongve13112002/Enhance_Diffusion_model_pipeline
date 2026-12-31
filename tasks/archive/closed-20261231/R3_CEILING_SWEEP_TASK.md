> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CEILING-SWEEP task (decision 315 / N088; R-135; CLAUDE.md section 5)

Branch `r3-ceiling-sweep-20261017`, base `13673972`. Step 0 only (decision 336): no source edit. Full row table: [R3_CEILING_SWEEP_INVENTORY.md](R3_CEILING_SWEEP_INVENTORY.md).

## Brief header

- **Goal:** no user or deployment choice is capped, pinned or clamped in `src/`. Each remaining `le=`/`lt=`/single-value `Literal`/`min(..., CONST)` is `protocol-bound`, `artifact-bound` or `safety-bound` with a written reason; every other ceiling is gone and its floor stays.
- **Done check:** (1) a tracked registry test fails on any `le=`/`lt=` in `src/image_correction` that is not on the classified keep-list; (2) per changed field a large-value acceptance test, the existing refusal tests and a NaN/inf refusal test pass; (3) every removed ceiling that reaches a wait, sleep, socket, int conversion or SQLite bind has its use-site cap and a test at the cap; (4) the 130 ceiling-pinning tests found below are rewritten, not deleted; (5) Ruff/mypy clean, `ruff format --check` quoted.
- **Scope:** the 53 files with a REMOVE/RIPPLE/READ row (inventory), a new `wait_limits.py`, new tests, `tests/` pins, `configs/README.md`, `docs/editors.md`, `implementation-notes.md`, `docs/note/`. Not: `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md` (PM-owned).
- **Run limit:** CPU only, no GPU, no network, no paid call. Full suite never in the worktree (Ubuntu CI is canonical).
- **Trivial:** no.

## Task brief

- **Task name:** R3-CEILING-SWEEP. **Role:** dev-large implementer. **Model/effort:** Sonnet 5.5 (`claude-sonnet-5-5`), high (set by the dispatcher; not changed by me). **Skills:** config-audit.
- **Current status:** Step 0 written; waiting for plan approval.
- **What was already done:** inventory, classification, ceiling-stripped scratch probe of the tests, stdlib overflow probes, evidence-scope intersection (all below). No tracked file except this task file and the inventory file was written.
- **Constraints:** `.secrets/` untouched; no `.git` writes; scratch `.tmp/ceiling-s0/` (deleted at handoff, nothing running).
- **What must not be repeated:** the probe below; re-deriving the inventory (re-run `rg "\b(le|lt)\s*=" src/image_correction`: 830 lines at the base commit).
- **Ignored evidence paths:** None. The verdict depends on tracked sources and `tests/` only; `runs/` evidence was not read.

## Step 0

### 0.1 Method and reconciliation

`rg "\b(le|lt)\s*=" src/image_correction` = 830 lines. An AST walk found 813 `AnnAssign` fields with a `le`/`lt` keyword plus 17 other bounded calls (`Annotated` aliases, `Query(...)`, dict values), after removing 2 duplicates of nested rows: **830 inventory rows** (config.py 367, wp8_contracts.py 46, b3_cluster_smoke.py 27, 52 more files). Separate sweeps: 654 single-value `Literal[...]` (46 sit in settings-like classes), 44 `min/max(..., CONST)` against a constant. The earlier S5 count (~88 timeout-style, ~199 limit/size fields) matches: 139 wait-tagged and 86 byte-tagged removable rows.

### 0.2 Classification rule

Mechanism test: a bound stays only if I can name what breaks at value+1 (fixed-width wire/storage field, parser recursion or numeric-conversion guard, library or provider documented range, artifact property, domain of the quantity, security invariant). A round number with no mechanism (`3_600`, `65_536`, `10_000`, `86_400`) is a deployment choice. Source comments that call a constant "protocol-bound" without a mechanism were not trusted.

| Code | Class | Reason |
|---|---|---|
| C1 | configurable | remove the ceiling, keep `gt/ge` floor |
| C2 | configurable (echo) | a record, receipt or wire request re-validates a value a profile sets; its ceiling goes with the source value |
| P1 | protocol-bound | TCP port (16 bit) |
| P2 | protocol-bound | integer width: SQLite signed 64-bit (decision 315 precedent), u64 capacity counters, u32 worker frame prefix (`editor_worker_protocol.py:105,133`, `!I`) |
| P3 | protocol-bound | domain of the quantity: probability, fraction, weight, normalised coordinate, cosine, 8-bit channel |
| P4 | protocol-bound | documented library or provider range (PIL/zlib/libwebp, diffusers `strength`, Anthropic/Gemini/OpenAI sampling, Gemini limits); citation recorded in Step 1 |
| P5 | protocol-bound | RNG seed width |
| P6 | protocol-bound | grammar or structural bound with a named mechanism (`COUNT_VALUE_MAX` numeral guard, JSON/prompt nesting depth, candidate index digits, list indices) |
| Q2 | protocol-bound, provisional | constant the source calls wire-bound without a mechanism; ruling Q2 |
| A1 | artifact-bound | fixed shape of a pre-registered experiment or rubric scale |
| A2 | artifact-bound | pinned model property (Qwen RoPE 8192, 9 condition images, FLUX reference 1 MP) |
| S1 | safety-bound | brute-force bound of the curator PIN |
| Q3 | ruling | one-shot retry/repair caps and `ge=1 le=1` pins |

### 0.3 Counts (830 rows)

| Class | Rows | Action |
|---|---|---|
| configurable C1 | 440 | remove ceiling |
| configurable C2 (echo) | 85 | remove with the source value |
| protocol-bound, kept | 261 (P1 8, P2 42 incl. 4 worker-frame rows that take the u32 width instead of 512 MiB, P3 98, P4 26, P5 19, P6 43, Q2 25 provisional) | keep, reason in a source comment |
| artifact-bound | 32 (A1 24, A2 8) | keep |
| safety-bound | 1 | keep |
| undecided (READ) | 11: 8 retry/repair caps, 2 `ge=1 le=1` call pins, 1 `guidance_scale ge=1.0 le=1.0` (needs the FLUX.2 klein model card) | after Q3 / Research |
| test-only / defect | 0 / 0 | |

440+85+261+32+1+11 = 830. Removal touches 53 source files (27 with direct C1 rows). Overflow tags on removable rows: W wait 139, M ms-int 13, I32 C-int 17, I64 SQLite/JSON 26, F frame/allocation 86, float rows 127 (108 without a finite guard).

### 0.4 Findings that change the plan

1. **Removing `le` opens NaN/inf.** In the scratch probe `test_managed_editor_worker_startup_deadline_rejects_missing_or_invalid_values[nan-...]` failed because `nan` was accepted: `nan <= 1800` was the only refusal. 108 removable float rows have no `allow_inf_nan=False` (list built by AST scan). Each gets the guard plus a test; this is a precondition of every float removal.
2. **Echo ceilings.** 85 record/receipt/wire rows (`elapsed_seconds le=3_600`, `width le=32_768`, `byte_count le=...`, `device_id le=63`, `SamRequest.timeout_seconds le=600`) would reject a legal run after the source ceiling is raised. They go in the same change. `batch_size le=8` in `editor_smoke.py:177` echoes `max_batch_size` and moved from A1 to C2.
3. **Clamps with the same value:** `count_source.py:518` and `sam_count_route.py:640` `min(remaining, 600.0)`, `SAM_COUNT_TIMEOUT_MAX`, and `SamRequest.timeout_seconds le=600` are one ceiling in four places.
4. **Published schemas:** `correction_api.py:356` publishes `ReviewedCorrectionExecutionEnvelope.model_json_schema()`; removing `maximum` on `timeout_seconds`/`byte_count` changes it. Step 1 checks for a hashed schema or prompt identity before editing.
5. **Wire constants worth a ruling** (Q2): the source marks 13 constants protocol-bound with no mechanism.

### 0.5 Tests that pin current ceilings

Probe: scratch copy (`.tmp/ceiling-s0/probe/`), upper bound of 559 early-classified rows replaced by `10**100`/`1e300`, 403 candidate files from a static name search, tests filtered by `-k "ceiling or above or exceed or ... or over"`, `-n 2` via `test_slot`, import origin asserted to be the scratch `src`. Result: **16046 passed, 130 failed, 49 skipped, 361 errors** in 1441 s. The 361 errors are scratch-environment gaps (`requirements-flux-private-eval.txt`, `deploy/docker/` absent); not ceiling evidence. Baseline rerun of the 58 failing files on the unmodified worktree: 1 failure (`test_wp12_vlm.py::test_signals_stay_outside_the_admission_cap_and_refusals_carry_retry_after`, pre-existing, not a pin). Failing cases per file: `test_generation_pipeline_config` 18, `test_generation_retrieval_config` 9, `test_gemini_generator` 8, `test_correction_api` 7, `test_generation_acceptance_config` 5, `test_config` 5 (6 in the full file; `test_b3_acl_all_tracked_runtime_profiles_still_load` is a scratch git gap), `test_wp8_contracts` 4, `test_wp12_vlm` 4, `test_vlm_diagnostic_config` 4, `test_generation_correction_config` 4, `test_editor_smoke_report_edges` 4, 3 each `test_token_limit_config`, `test_image_generation`, `test_h200_profile`, `test_count_routes`, `test_auto_reference_config`, 2 each in 9 more files, 1 each in 24 more (51 files; `.tmp/ceiling-s0/failed_files.txt` before cleanup). `test_h200_profile`, `test_r3_a0_scripts`, `test_ci_stall_diagnostics`, `test_sqlite_driver` and `test_wp12_vlm` need triage for scratch noise. Limits: name filter and heuristic file list miss pins with other names; `tests/config_factories.py` (56 candidate hits) is a shared helper. Step 1 reruns every touched settings test file unfiltered on the real change.

### 0.6 Profile hashes and evidence scopes

- **Profile bytes and digests:** no value moves, so `configs/*.yaml`/`*.example.yaml` and the listener digest material (`managed_service_server.py` hashes `model_dump` values) stay byte-identical. A removed ceiling changes no dump.
- **Hashed-source scopes (import-time check of the tuples):** the edit set (53 files incl. `config.py`) lies inside the 293-295-file scopes of `gemini_reference_smoke.IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, served micro-batch, capacity-one and global-edit; STATUS already lists these as stale. Newly touched small scopes: `qwen21_qualification` BASE (5 edited files), SERVICE (6), `editor_concurrency_smoke` SERVICE (6), `embedding_live_smoke` (5: `config.py`, `embedding_families.py`, `embedding_live_smoke.py`, `managed_embeddings.py`, `resource_envelope.py`), `flux2_service_concurrency_smoke` SERVICE (6). They cannot be avoided because `config.py` is in the embedding scope; the PM requalifies them with the final GPU batch.
- Docs with ceiling text: `configs/README.md` (18 matches), `docs/editors.md` (11).

### 0.7 Overflow sweep plan (a removed ceiling must not open an overflow)

Stdlib probes (Windows 11, CPython 3.12.10, `threading.TIMEOUT_MAX` = 4294967.0; scripts in `.tmp/ceiling-s0/overflow_probe*.py`):

| Sink | Observed |
|---|---|
| `Event.wait`, `Queue.get`, `Condition.wait_for`, `Thread.join` while blocking | `OverflowError` above 4294967.0 (1e7: "timeout value is too large"; 1e12: "timestamp out of range for platform time_t") |
| `Lock.acquire(timeout=)` | `OverflowError` at 1e9 |
| `time.sleep` | 1e7 accepted, 1e12 `OverflowError` |
| `socket.settimeout` | 2_147_483.0 accepted; 4_294_967.0 `OverflowError` ("doesn't fit into C timeval"): lower than `TIMEOUT_MAX` |
| `Popen.wait(timeout=1e300)` | returns `TimeoutExpired` at once: silent wrong result, not an error |
| `asyncio.wait_for`, `asyncio.timeout`, `sqlite3.connect(timeout=)` | accepted up to 1e300 |
| `socket.listen(2**31)` | `OverflowError` (65535 and 2**31-1 accepted) |

Not run: Linux (Ubuntu CI is the verifier; each cap test asserts against the live `threading.TIMEOUT_MAX` instead of a literal).

Plan per sink class:
1. **W (139 rows):** new `src/image_correction/wait_limits.py` with `WAIT_PLATFORM_MAX_SECONDS = min(threading.TIMEOUT_MAX, SOCKET_TIMEOUT_MAX)` (socket bound measured by a startup probe, not a literal) and `bounded_wait(seconds)`; classified protocol-bound. Same pattern as `vlm_backend.py:475,486`. An AST ledger of every sink with a non-literal timeout argument (`.wait(` 129, `sleep(` 78, `wait_for(` 47, `asyncio.timeout(` 24, `settimeout(` 12, `.join(timeout` 32, `Timeout(` 19, `timeout=` 260 kwargs) records guarded, literal or needs-cap. Deadline objects (`monotonic() + seconds`) are float-safe; only the final `remaining` fed to a sink is capped.
2. **M (13) and int conversions:** `gemini_flash_lite_planner.py:448` and `vlm_diagnostic.py:1017` (`int(timeout_seconds * 1000)`), `correction_gate.py:1252` (`round(seconds * 1000)` overflows to inf near 1e306), `correction_production.py:1458` (`int(graceful_shutdown_seconds)` into uvicorn), SQLite `busy_timeout` PRAGMA and `sqlite3.connect(timeout=)`: cap at the int32 millisecond range at the use site; the Gemini SDK `HttpOptions.timeout` limit is read in Step 1 (Research).
3. **I32 (17):** `server_backlog` into `socket.listen`/uvicorn, `max_open_connections`, `server_main_gpu`, `keep_alive_timeout_seconds`: cap at 2**31-1 at the bind.
4. **I64 (26):** SQLite binds and epoch arithmetic (`retention_seconds`, TTLs, `max_records`, `LIMIT ?`): cap or reject at 2**63-1 at the store, precedent `GEMINI_CALL_LIMIT_STORAGE_BOUND`.
5. **F (86):** values that become `read(n)`, `bytearray(n)` or a frame length: the 4 frame rows use the u32 prefix; HTTP/body readers already read in chunks (`_BOUNDED_READ_CHUNK_BYTES`); Step 1 lists each reader that preallocates.
6. **N (float):** `allow_inf_nan=False` on every removable float row (finding 1).
7. A parametrised test per sink class passes `platform max` and `platform max + 1` through the real use site, never only through the model.

### 0.8 Test plan

- **Registry test** (new): walks the pydantic `model_fields` metadata and AST of `src/image_correction`, fails on any `Le`/`Lt` or `le=`/`lt=` not on the classified keep-list (keep-list = the inventory's P/A/S rows with reason code). Guards future regressions.
- **Per changed field:** large-value acceptance (`1e18`, `10**18`, platform max), floor refusal (`0`, negative), NaN/inf refusal for floats, existing refusal tests kept. A field-metadata driven generic test covers the C1 families that share a validator (seconds, bytes, counts, tokens, pixels) with Hypothesis strategies (default `ci` profile, `explore` for hunting); family tests do not replace the model-level tests the 130 pinned cases become.
- **Override and refusal rows** for the Configuration audit come from these tests.
- **Mutants:** about 3-10 on changed lines (e.g. restore one `le`, drop one `allow_inf_nan`, drop one `bounded_wait`), focused tests only, on a scratch copy.
- **Pinned tests:** each of the 130 cases is rewritten to assert the new behaviour (acceptance above the old ceiling), not removed.

### 0.9 Residual items folded in

1. SDXL setup error (`local_editor.py:580`, `"SDXL runtime setup failed."` chained from `error`): include `type(error).__name__` in the message; the existing test asserts the chain.
2. `managed_service_server.py:624-625` comment says the digest keeps recorded listener evidence bytes, but B3 changed all 4 listener digests (R3-CI-FIX16 review P3-3): reword to say what holds (removed constants are bound under their old names; the bytes changed with B3). Comment only.
3. LESSONS "None live;": already fixed at the base commit (`tasks/LESSONS_LEARNED.md:68` reads "Archived: ..."; the phrase only occurs under `tasks/archive/`). No edit, recorded here.

### 0.10 Unknowns and failure modes

- Pins hidden in helper factories (`tests/config_factories.py`) surface only on rerun.
- A model-level validator or cross-check may rely on a ceiling (`config.py:5960` compares `public_request_timeout_ms` with `request_timeout_seconds * 1_000`: float overflow to inf is fine but must be tested).
- Pydantic `Annotated` aliases and `Query(...)` bounds in FastAPI routes feed OpenAPI output.
- Linux sink limits differ from Windows (`time_t`, `timeval`): Ubuntu CI only.
- Collection caps and identifier-length caps (765 `max_length=` occurrences in `src/image_correction`, not classified) are outside the `le/lt` scope (Q5).
- `min_host_contact_fraction ge=0.1` and other raised floors are hidden clamps on a choice; the brief keeps floors, so they stay and are listed in the audit.

### 0.11 Questions (ranked, with proposed answers)

1. **Standard for protocol-bound P3/P4/P6.** Accept domain bounds (probabilities, fractions, normalised coordinates, cosine, 8-bit) and documented library/provider ranges (OpenAI-compatible temperature 0-2 and penalties -2..2, Claude temperature <=1, Gemini temperature <=2 and its image/inline/token limits, PIL/libwebp/zlib levels, diffusers `strength`) as protocol-bound, each with a primary-source citation in Step 1; a range the document does not state becomes configurable. *Proposed: yes.*
2. **25 rows on 13 asserted wire constants** (`MAX_REFERENCES` 64, `SamQuery.max_candidates` 128 and `SAM_COUNT_MAX` 127, `_MAX_PAGE_SIZE` 100, `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS`, `MAX_REGIONS_PER_ASSET`, `MAX_REGION_LINKS`, `MAX_CONFLICT_*`, `MAX_EDITS_PER_EDITOR_REQUEST`, `PIN_MIN_LENGTH_CEILING`). *Proposed:* keep the cross-service versioned fields (editor reference list, SAM query, knowledge contract and public page size) as protocol-bound with the mechanism written next to the constant; make `MAX_EDITS_PER_EDITOR_REQUEST` (no mechanism) and `PIN_MIN_LENGTH_CEILING` configurable. The profile cap then follows the wire bound, never the reverse.
3. **Retry and repair caps** (`repair_attempts`, `max_schema_repairs`, `local_attempts`, planner attempts: `le=1` or `le=2` because the loop is one-shot, e.g. `claude_merged_escalation.py:95`; `calls_per_request ge=1 le=1`). *Proposed:* keep as capability-bound (artifact-bound) with the code location in the comment; generalising a loop is a behaviour change, not part of this sweep. Counts that already drive a generic loop (`handoff_max_attempts`, `transport_retries`, `generator_busy_retries`) are C1.
4. **Single-value pins in settings-like classes (46).** *Proposed:* keep wire/identity pins (`provider`, `protocol`, `endpoint_route`, `protocol_revision`, `backend: transformers_sam3`, algorithm ids, `contract`), safety pins (`backend_extension_policy`, `purpose`, `data_boundary`, `allow_download`, `enabled`), and the pre-registered WP8 design pins (`max_resident_heavy_models`, `quality_generations_per_row`, `images_edit_retries`, `initial_placement_policy`) as A1/S1; turn `PlacementSemanticGuardSettings.supported_languages: tuple[Literal["en"], ...]` (`config.py:8497`) into a validated language-code list checked against `configs/languages/` (the rule names "language list"), profile value `["en"]` unchanged.
5. **Scope edge:** keep `max_length=`/collection caps and floors out of this task and file them as R3-CEILING-SWEEP-2. *Proposed: yes.*

### 0.12 Plan and finish checks

| Step | Work | Check |
|---|---|---|
| 1 | Research rows (provider/library ranges, Gemini SDK `HttpOptions.timeout`, uvicorn `timeout_*` types, SQLite int binds, Anthropic SDK timeout); `wait_limits.py`; registry test; generic field tests; sink ledger script | registry fails on a seeded `le=`; ledger lists every sink |
| 2 | `config.py` C1/C2 rows with `allow_inf_nan=False`, use-site caps, pinned tests rewritten | focused tests per touched file, `-n 2` |
| 3 | The other settings modules (gemini_*, generation_*, managed_embeddings, visual_verifier, claude_settings, prompts, wp8_contracts, preservation_metric, reference_*, knowledge_*, b3_cluster_smoke) | same |
| 4 | Echo records and wire requests (85 rows), schema checks, the four `min(..., 600)` clamps | schema identity test |
| 5 | Residuals 0.9, docs (`configs/README.md`, `docs/editors.md`, `implementation-notes.md`, note index), mutants | Ruff/mypy once, `ruff format --check` quoted, mutants focused |
| 6 | Configuration audit, handoff | every row has override + refusal test |

### PM answers (user away, decision 315 reading)

Step 0 approved. Q1 yes: domain bounds and documented library/provider ranges stay protocol-bound with a primary-source citation (Step 1 research table); an undocumented range becomes configurable. Q2 yes as proposed: cross-service versioned wire fields stay protocol-bound with the mechanism written next to the constant; `MAX_EDITS_PER_EDITOR_REQUEST` and `PIN_MIN_LENGTH_CEILING` become configurable (PIN attempts stay safety-bound); the profile cap follows the wire bound. Q3 yes: one-shot retry/repair caps stay `artifact-bound` with the loop location in the comment; generic loops are C1. Q4 yes as proposed, `supported_languages` becomes a validated language-code list, profile value `["en"]` unchanged. Q5 yes: `max_length`/collection caps and floors go to R3-CEILING-SWEEP-2.

Delivery: three commits on this branch, one attempt chain. C-A: removable floats (`allow_inf_nan=False` first, NaN/inf refusal test per family) plus the int/ms conversion guards and the SQLite timeout sinks. C-B: int limits with their sink caps (I32 binds, I64 store values, preallocating readers), echo bounds in the same commit as their source. C-C: Q2 wire constants, Q4 pins, residuals, docs. The PM commits; this branch merges only after the 8 GB window and is not rebased onto the batch.

### R3-CEILING-SWEEP-2 (stub, not started)

Scope: collection and length caps (`max_length=` on 765 declarations in `src/image_correction`) classified with the same mechanism test as 0.2, the raised floors of 0.10 (`min_host_contact_fraction ge=0.1`), and the validator-comparison ceilings found during C-A (a hand-written `<= 3_600` or `> 600` in a runtime config class that does not come from a `le=` field, e.g. `model_artifacts.py:965` GitHub download timeout, `llama_build.py:68` build timeout 30..7200, `gpu_lease.py:259` poll `<= 1.0`, the `vast_host.py`/`vast_remote.py`/`vast_remote_session.py` validators and their `min(10.0, max(1.0, poll))` clamp, and the other untied sites listed under "C-B progress"). Output: inventory, classification, then the removals and tests of this task's pattern.

## Steps

Per-step two-line summaries are appended per commit below.

### C-A progress (in the worktree, uncommitted; PM commits)

- **Done:** (1) `allow_inf_nan=False` added to 108 float fields, then `le`/`lt` removed from 126 float rows (C1 + C2) with `.tmp/sweep/fields.py` (AST rewrite, `ruff format` after). (2) New `src/image_correction/wait_limits.py`: `WAIT_PLATFORM_MAX_SECONDS = min(2_147_483.0, threading.TIMEOUT_MAX)`, `bounded_wait`, `bounded_offset` (datetime range). (3) 239 sink sites wrapped (threading waits, sleeps, joins, Popen waits, sockets, httpx/OpenAI/Anthropic clients, sqlite `connect(timeout=)`, `timedelta`, `select`, `Timer`); the three rental-host modules `vast_host.py`, `vast_remote.py`, `vast_remote_session.py` are exempt (own validators, no inventory row). (4) Int/ms guards: `gemini_flash_lite_planner._http_options`, `vlm_diagnostic._http_options` (`int(bounded_wait(t) * 1000)`), `correction_production` uvicorn `timeout_graceful_shutdown`. `correction_gate._milliseconds` is fed only by clock differences (`hook.clock() - started`), so it gets no guard (reclassified, not an overflow). (5) Hidden comparison ceilings that echoed removed rows were removed: `correction_api.CorrectionApiLimits` (job deadline `MAX_CORRECTION_JOB_TIMEOUT_SECONDS`, cleanup `<= 30`), `correction_jobs_api` retention interval `<= 60`, `editor_client`/`sam3_client`/`qwen_client`/`openai_embeddings`/`openai_images_editor`/`requirement_planner` timeout `<= 3_600`, `sam3_service` and `editor_service` deadline/startup/shutdown, `config.py` SAM and editor end-to-end checks and their constants, `count_removal.MAX_REQUEST_TIMEOUT_SECONDS`, `observation_audit` request timeout and scale ratio, `qwen_service` failure cooldown, `support_assembly`/`correction_review_operator` SAM timeout, `local_editor`/`flux2_editor` guidance `<= 30`, `count_source`/`sam_count_route` `min(remaining, 600.0)`.
- **Measured:** SQLite `busy_timeout` above 2_147_483 s silently stops waiting (`database is locked` in 0.02 s; Windows, CPython 3.12.10; 2_147_483.0 waits correctly): the cap is a real mechanism, not a guess.
- **New tests:** `tests/unit/test_float_ceilings.py` (261 cases: per-field floor/finite/no-ceiling over 126 fields, Hypothesis floor-exactness per field, cap behaviour at every stdlib sink, SQLite busy wait honoured, AST ledger failing on any unwrapped sink). Passed 261/261.
- **Finding for the PM:** the `le=` scan missed hand-written validator ceilings (`<= 3_600`, `> 600`, ...) in runtime config classes; those that echo a removed row are fixed here (list above); untied ones go to R3-CEILING-SWEEP-2 (stub above).
- **Process note:** mechanical rewrites (`fields.py`, `sinks_apply.py`) wrote tracked files from scratch scripts under `.tmp/sweep/` (the shell guard allowed it); hand edits used Edit. Reviewable with `git diff`.
- **Pinned tests rewritten** (28 failures of the 125-file focused run): `test_config`, `test_config_r1_edges`, `test_correction_api` (schema no longer has `maximum`), `test_count_removal*`, `test_gemini_generator`, `test_generation_pipeline_config`, `test_image_generation`, `test_method_comparison`, `test_managed_embeddings`, `test_vlm_diagnostic_config`, `test_support_assembly`, `test_vlm_selection_a2`, `test_wp8_contracts`. New acceptance tests in `test_config` (SAM startup and editor startup plus request have no source ceiling; the remaining refusals are profile relations: support/candidate/job ordering, `scaling.drain_deadline_seconds`, Images Edit binding timeout). `scaling.drain_deadline_seconds` is an int row (C-B).
- **Checks (each once, same bytes):** 125 + 16 related files via `test_slot` (`-n 2`): 8542 + 2119 passed; final changed set (`test_config`, `test_float_ceilings`, `test_correction_production`, `test_vlm_diagnostic_config`) 639 passed. `ruff check src tests`: All checks passed. `ruff format --check src tests`: 1207 files already formatted. `mypy --platform win32` and `--platform linux` on `src/image_correction`: Success, 383 files. Linux run, the full suite and the other ~440 test files that import a touched module: `not_run` (Ubuntu CI).
- **Mutants (10, scratch copy, focused tests, all killed):** `job_timeout_seconds` without `allow_inf_nan`; with `le=86400`; `bounded_wait` without `min`; `bounded_offset` without `min`; the ms guard removed in `vlm_diagnostic`, in `gemini_flash_lite_planner`, and the uvicorn shutdown guard in `correction_production`; a `bounded_wait` removed from `reference_retrieval` (sqlite), `images_edit_qualification` (socket) and `resources` (`Event.wait`). Two survived at first (the ms guards had no test; the ledger scanned the checkout instead of the imported package): added `test_sdk_millisecond_timeout_is_an_integer_the_platform_can_honour`, `test_graceful_shutdown_beyond_the_platform_wait_limit_reaches_the_listener_capped`, and pointed the ledger at `image_correction.__file__`.
- **Open:** `concurrency.py:196`, `editor_service.py:359`, `sam3_service.py:235` (`batch_window <= 1`) belong to C-B (int ms rows). `test_gemini_reference_smoke[attempts-False]` failed once in the 125-file run and passed in two later runs (flaky, not investigated).

### C-B progress (in the worktree, uncommitted; C-A is committed as 5544d64d)

PM go for C-B: int limits with sink caps, echo/record bounds with their sources, `scaling.drain_deadline_seconds`, `batch_window` checks; add the untied hand-written ceilings to the Sweep-2 stub; list scratch-script rewrites here; note the `test_gemini_reference_smoke[attempts-False]` flake (`not_run`, separate).

- **Decisions (mine, for review):** (1) 396 C/REMOVE and C/RIPPLE int rows lose `le`/`lt` (AST rewrite `.tmp/sweep/strip_le.py`, rows from `rows_cb.json`); the 8 C/READ retry rows stay (Q3, C-C). (2) **C-A defect found and fixed:** `bounded_offset` capped at year 9999 minus 2100, which is right for `now + x` but underflows `now - x` (`correction_jobs.py` retention cutoff, `reviewed_authorizations` margin); the cap is now 1000 years (`1_000 * 366 * 86_400` s) in both directions. (3) Integer widths in `wait_limits.py`: `INT32_MAX`, `bounded_int32`, `milliseconds_to_seconds` (caps first so an enormous `int` cannot overflow `int / int`), `SQLITE_COUNT_LIMIT_MAX = 2**62` (a count that reaches a SQLite bind keeps one bit of headroom for `limit + 1`; field-level bound, precedent `GEMINI_CALL_LIMIT_STORAGE_BOUND`, classified P2). (4) Measured: `PRAGMA busy_timeout = N` above `2**31 - 1` reads back 0 and the busy handler stops waiting ("database is locked" after 0.03 s; `probe_pragma.py`); `2**31 - 1` waits correctly. (5) Listener sinks: `backlog=bounded_int32(...)`, `timeout_keep_alive` and `timeout_graceful_shutdown` through `int(bounded_wait(...))` at all eight uvicorn call sites. `limit_concurrency` is a Python compare, no cap. (6) Hidden validator ceilings tied to removed rows are removed together (list below). (7) `server_main_gpu` gets `le=INT32_MAX` (llama-server parses `--main-gpu` as int; an identity, not a quantity, so no silent clamp). (8) `context_size` and image token budgets lose their ceilings per the inventory although `qwen_service.py` called 262_144 artifact-bound: the pinned GGUF is identified by hash, a different VLM is a different profile, and llama.cpp accepts a larger context (quality, not a break).
- **Done so far:** strip of 396 rows; `wait_limits.py` helpers; listeners (8 sites); `PRAGMA busy_timeout` (5 sites) and 21 ms-to-seconds conversions through helpers; `gemini_call_ledger` ctor, `concurrency`/`editor_service`/`sam3_service` batch-window `<= 1`; hidden ceilings in `correction_composition`, `correction_runtime`, `editor_client`, `editor_contracts` (`_ROLE_BYTE_LIMITS` keeps only guide and mask; side `<= 32_768` gone; constants `MAX_SOURCE/REFERENCE/CANDIDATE_IMAGE_BYTES` deleted), `editor_service`, `flux2_editor`, `local_editor`, `qwen21_editor`, `qwen_prompt_contract`, `openai_images_editor`, `openai_embeddings` (`MAX_EMBEDDING_DIMENSIONS` deleted), `qwen_client`, `qwen_service`, `sam3_client`, `requirement_planner` (`MAX_PLANNER_RESPONSE_BYTES` deleted), `vlm_evidence` (two constants deleted), `images_edit_qualification` (`MAX_POLL_MILLISECONDS` deleted), `reference_generation` (three constants deleted).
- **Done in the continuation session (trusting the diff):** `deterministic_composite` constants gone (feather and dilation cost is bounded by `max_feather_pixel_passes`), `count_qualification.MAX_CONCURRENCY`, `resource_envelope.MAX_GPU_DEVICE_COUNT` and its `device_id` echoes, `generation_registry.MAX_PARALLEL_CALLS`, `MAX_TOP_K = INT32_MAX` (llama.cpp C int, protocol-bound), `server_main_gpu le=INT32_MAX`, `SQLITE_COUNT_LIMIT_MAX` on the seven SQLite-bound counts (`max_read_records`, `record_scan_limit`, `candidate_limit` x2, `max_recovery_jobs` x3; the other counts reach only Python slices or comparisons), `safe_artifact_io.read_at_most` at 21 `read(limit + 1)` sites plus `claude_audit` (`knowledge_import` reads a `ZipExtFile`, which is bounded by the member), the four worker-frame rows take the u32 prefix (`UINT32_MAX` in `wait_limits`; `MAX_FRAME_BYTES` of the editor, SAM and OCR protocols follow). New in this session: `EDITOR_SOURCE_MAX_SIDE_LIMIT` and `EDITOR_SOURCE_MAX_PIXELS_LIMIT` deleted with the hidden `max_raw_reference_pixels <= EDITOR_SOURCE_MAX_PIXELS_LIMIT` checks (`config.py`, `openai_images_editor.py`); `qwen_condition_size.build_sizing_plan` and `prompt_sizing_plan` take `None` for a geometry bound that the route enforces, and `correction_production` passes `None` instead of the deleted constants; int-to-float overflow sites capped: `generation_pipeline` (`asyncio.timeout`, `_sleep`, job deadline, selection timers, reseed share), `generation_pipeline_runtime` stage end, `auto_reference_negation_judge`, `cold_start_harness.owned_bounds`, `vlm_evidence` prune cutoff, `config.py` reseed share uses `Fraction`; scripts `count_verifier_qualification.py` and `r3_e2e/generate_count_sets.py` lost their deleted-constant imports.
- **Left on purpose (to R3-CEILING-SWEEP-2 with the stub list):** `wp8_evaluation.MAX_SOURCE_IMAGE_BYTES` and `MAX_SOURCE_IMAGE_PIXELS` (WP8 harness reads of its own inputs, no `le` row left), `preservation_label_kit.MAX_INDEX_RECORDS` and `count_qualification` `max_length=MAX_COUNT_QUALIFICATION_CASES` (collection caps), `editor_process` cpu threads and RSS, `sam3_adapter` response budget. Validator-level int-to-float sums in `config.py` (for example `planner.cleanup + int seconds`) can still raise `OverflowError` for an integer above about 1.8e308 at profile load; that fails closed before any job exists and is not a runtime overflow.
- **Untied hand-written ceilings (not tied to a removed row; to R3-CEILING-SWEEP-2, with the earlier ones):** `model_artifacts.py:965` GitHub download timeout `> 3_600`, `llama_build.py:68` build timeout 30..7_200, `gpu_lease.py:259` poll `<= 1.0`, the `vast_*` modules (own validators, ledger-exempt), `requirement_planner.py` atomic excerpt units and blocking run units `<= 64`, `images_edit_qualification.MAX_CONCURRENT_ROUNDS`, `sam3_adapter.py:129` response budget `<= 512 MiB`, `qwen_service` `parallel_slots (2, 16)`, `editor_process`/`editor_worker_protocol` `MAX_BATCH_ITEMS`, `editor_process.py:169-173` cpu threads and RSS.
- **Scratch-script rewrites of tracked files (all under `.tmp/sweep/`, deleted before handoff; `git diff` shows the result):** `strip_le.py` (396 keyword removals), `edit_lib.py` plus `edit_listeners.py`, `edit_ms.py`, `edit_editor_client.py`, `edit_editors.py`, `edit_openai_editor.py`, `edit_embeddings.py`, `edit_qwen.py`, `edit_sam3.py`, `edit_misc2.py` (exact-string replacements, each fails unless the old text matches the expected number of times). All other edits used the Edit tool.
- **Results (C-B, `test_slot -n 2`, focused files, each once on the final bytes):** 28 files in run3 and 9 files in run4 (`test_generation_pipeline_config`, `test_count_qualification`, `test_config`, `test_config_r1_edges`, `test_sam3_client`, `test_editor_contracts`, `test_sam3_process`, `test_b3_cluster_smoke`, `test_wp12_vlm`) plus `test_int_ceilings`, `test_float_ceilings`, `test_ocr_settings`, `test_cold_start_harness`, `test_qwen_condition_size`: all pass except 10 `test_wp12_vlm` gateway tests, which fail on HEAD too (the `_FakePool` double lacks `load_reading`, which the HEAD gateway calls; out of scope, **PM to decide**). `test_sam3_process::test_service_short_deadline_cannot_kill_valid_sibling_and_drain_is_reaped` failed once in run3 (`['expired','expired'] == ['expired','request-2']`) and passed in run4: flaky timing, not investigated, separate from this task. `ruff check src tests scripts`: "All checks passed!"; `ruff format --check src tests scripts`: "1276 files already formatted"; mypy `--platform win32` and `--platform linux` on `src/image_correction`: "Success: no issues found in 383 source files" both. `import_check`: 0 unresolved.
- **Mutants (scratch copy under `.tmp/ceiling-cb/mut`, focused tests, 8, all KILLED):** M1 `claude_audit` plain `stream.read` (test_int_ceilings), M2 OCR `MAX_FRAME_BYTES` back to 512 MiB (test_int_ceilings), M3 `_within_stage` without `bounded_wait` (test_int_ceilings), M4 evidence cutoff without `bounded_offset` (test_int_ceilings), M5 `SQLITE_COUNT_LIMIT_MAX = 2**63` (test_int_ceilings), M6 `le` restored on `max_pixels_per_reference` (test_int_ceilings), M7 drain deadline without `bounded_wait` (test_cold_start_harness), M8 OCR server backlog without `bounded_int32` (test_int_ceilings). Runner `.tmp/ceiling-cb/mutants.py` (scratch copy only, never in place; deleted).
- **Rewritten pinned tests:** `config_factories` (literals for the deleted editor and planner constants), `test_config_preservation`, `test_deterministic_composite`, `test_resource_envelope`, `test_reference_generation`, `test_wp12_b2c_settings`, `test_wp12_b2d_settings`, `test_ocr_settings` (u32), `test_cold_start_harness` (drain deadline `10**400`), `test_qwen_condition_size` (`None` bounds), `test_float_ceilings` (offset both directions), `test_wp12_vlm` (sampler ranges, repeat penalty); via `.tmp/ceiling-cb/edit_pins.py` (exact-string edits, deleted): `test_generation_pipeline_config`, `test_count_qualification`, `test_config`, `test_config_r1_edges`, `test_sam3_client`, `test_editor_contracts`, `test_b3_cluster_smoke`. New: `tests/unit/test_int_ceilings.py` with `tests/unit/ceiling_free_int_fields.py` (generated by `.tmp/sweep/gen_int_table.py`, 384 ceiling-free and 14 width-capped fields).
- **Flake, `not_run` and separate:** `tests/unit/test_gemini_reference_smoke.py::...[attempts-False]` failed once in the C-A 125-file run and passed in two later runs; not investigated here.

### C-C progress (in the worktree, uncommitted; C-A is 5544d64d, C-B is ab4d78bc)

- **Done:** (1) Q2: `MAX_EDITS_PER_EDITOR_REQUEST` deleted (`max_edits_per_request_by_route` keeps `ge=1`); `PIN_MIN_LENGTH_CEILING` deleted, `pin_min_length` is bounded by the vault parser bound `PIN_MAX_CHARS` (128, was a hidden 64); the cross-service wire constants stay with the mechanism written next to them (`editor_contracts.MAX_REFERENCES`, `sam3_contracts.SamQuery.max_candidates`, `knowledge_api._MAX_PAGE_SIZE`, `knowledge_contracts` record parsers; `SAM_COUNT_MAX` and `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` already carried theirs). (2) Q3: comments name the one-shot loop for `max_schema_repairs` (x2), `repair_attempts` (planner) and `vlm_selection.calls_per_request`; the `claude_settings` repair rows already said capability-bound. (3) Q4: `supported_languages` is a unique list of codes (`^[a-z]{2,3}$`), checked against `configs/languages/keyword_gate.json` when the language data root is configured (the profile loader configures it); the single-value pins (provider, protocol, ...) stay as ruled. (4) Residuals 0.9: SDXL setup error names `type(error).__name__`; the listener digest comment rewritten; item 3 needed no edit. (5) `wait_limits.py` added to the `IMPLEMENTATION_FILES` of `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` (micro-batch; capacity-one and the others derive from it), `qwen21_qualification` (HTTP) and to the inline file list of `gemini_smoke`. `test_evidence_hash_scopes` had 23 failures from the C-A module; now green. (6) Docs: `configs/README.md` (ranges of `inner_feather_px`, `max_feather_pixel_passes`, `mask_dilation_px`, `max_resolution`, `max_open_connections`, the `max_images_per_request`/`max_image_pixels`/`max_json_schema_bytes` rows, the `supported_languages` row), `docs/editors.md` (raw reference ceiling, editor schema bound), `implementation-notes.md` section, new note [docs/note/R3-CEILING-SWEEP.md](../docs/note/R3-CEILING-SWEEP.md) and its index row.
- **Pinned tests missed by C-A/C-B, fixed here:** `test_edit_batching_config` (route maximum 65 and `pass_timeout_seconds` 7200.5 are now accepted by the field; the deadline relation `cannot fit candidate deadline` is the only refusal), `test_images_edit_qualification` (`batch_window_milliseconds` 1001 accepted, poll 5001 no longer refused), `test_knowledge_curator_review` (`pin_min_length` 65 accepted, 129 refused), `test_r3_semantic_attestation` (language list), `test_local_editor` (message). Risk: other pinned tests in files outside the focused lists may remain; Ubuntu CI is the canonical run.
- **Checks (each once, same bytes, `test_slot -n 2`):** 10 files (`test_r3_semantic_attestation`, `test_edit_batching_config`, `test_knowledge_curator_review`, `test_local_editor`, `test_int_ceilings`, `test_editor_contracts`, `test_config`, `test_sam3_contracts`, `test_knowledge_api`, `test_evidence_hash_scopes`): 1587 passed, 23 failed (22 hash-scope, 1 pass-timeout pin; fixed and rerun below); then `test_evidence_hash_scopes`, `test_edit_batching_config`, the scope-owning qualification tests (`flux2_global_edit`, `flux2_private_http`, `gemini_reference_smoke`, `gemini_smoke`, `images_edit_capacity_one`, `images_edit_qualification`, `images_edit_served_evidence`, `qwen21_qualification`): 782 passed, 3 skipped, 2 failed (the two pins above; fixed), `test_images_edit_qualification` rerun 115 passed; language/guard tests rerun after the last message edit 77 passed. `ruff check src tests scripts`: "All checks passed!"; `ruff format --check src tests scripts`: "1276 files already formatted"; mypy `--platform win32` and `--platform linux`: "Success: no issues found in 383 source files" each (run before one error-string edit in `config.py`). `test_wp12_vlm` `_FakePool.load_reading`: no action here (fixed on the batch by CI-FIX18). `test_sam3_process` short-deadline flake: observed once in C-B, investigation `not_run` (the PM tracks it).
- **Mutants (6, scratch copy `.tmp/cc/mut`, focused tests, all KILLED):** `pin_min_length` bound back to 64; language table check dropped; language code pattern dropped; route edit maximum `le=64` restored; `wait_limits.py` dropped from the served scope; SDXL error without the class.
- **Scratch scripts that edited tracked files (under `.tmp/` and `.tmp/cc/`, deleted):** `edit_cc1.py` ... `edit_cc8.py`, `edit_t2.py`, `edit_r.py`, `edit_docs1.py` ... `edit_docs4.py`, `edit_task.py` (exact-string replacements that fail unless the old text matches once). Everything else used Edit or Write.
- **Hash scopes: bound qualifications whose `IMPLEMENTATION_FILES` contain a file changed in this sweep** (143 changed `src/image_correction` files since 13673972; computed by importing each tuple and intersecting; the PM plans requalification; `wait_limits.py` joining changed these hashes too): `gemini_reference_smoke` (294 files, 112 changed), `flux2_private_http` (294, 112), `qwen21_qualification` HTTP (294, 112), `images_edit_served_evidence` micro-batch and `images_edit_qualification` served (294, 112), `images_edit_capacity_one_qualification` (295, 113), `flux2_global_edit_qualification` (296, 113); smaller scopes: `qwen21_qualification` BASE (24, 15) and SERVICE (22, 15), `editor_concurrency_smoke` SERVICE (21, 16), `flux2_service_concurrency_smoke` SERVICE (23, 16), `embedding_live_smoke` (10, 6: `config.py`, `embedding_families.py`, `embedding_live_smoke.py`, `managed_embeddings.py`, `resource_envelope.py`, `resources.py`), plus `gemini_smoke` (inline list, `wait_limits.py` added). Note for the PM: `config.py` and `resources.py` now import `wait_limits.py`, but the small hand scopes (`embedding_live_smoke`, the BASE/SERVICE tuples) do not list it; `test_evidence_hash_scopes` accepts that because the top scopes bind it, so I left them unchanged (adding it would change four more hashes).

### Fix round 1 (Gemini review F1-F5; worktree, uncommitted; brief gave the plan, so no new Step 0)

- **F1 (P2, fixed as a class):** `MAX_PROMPT_CHARACTERS` deleted from `gemini_generator.py`; the request gate and `gemini_prompt_limit` use `settings.max_prompt_characters` directly (no wire mechanism names 65,536: the profile already ties characters x ratio to `max_input_tokens`). Sweep `min(CONST, settings.x)` / `min(settings.x, CONST)`: no sibling left; the remaining `min(setting, CONST)` sites are the C-C wire-bound rows (Q2). Tests: `test_a_profile_character_bound_above_65_536_is_used_unclamped`, `test_the_character_budget_follows_a_profile_ceiling_above_65_536`; the over-65,536 refusal case was removed.
- **F2 (P2):** `ocr_worker_wire._read_exact` reads `min(remaining, 1 MiB)`. Sweep of `read(n)` on wire/worker streams: editor and SAM protocols already chunked; `vast_host.py` (`rfile.read(length)` up to `sglang_proxy_max_body_bytes`, a pre-existing `_positive_int` cap of 10**13, file untouched by this sweep) left as a **sibling for the PM** (not changed: hashed standalone host script). Tests: `test_a_huge_declared_frame_is_read_in_bounded_chunks_and_fails_cleanly` (2e9 and 2**32-1), `test_a_frame_larger_than_one_chunk_is_reassembled`.
- **New finding, fixed (P2, review miss of C-B):** `ocr_worker_wire.py` imported `image_correction.wait_limits`, which broke its stdlib-only rule (reader venvs hold no package; `test_worker_modules_import_nothing_from_the_front[ocr_worker_wire.py]` failed on the branch head). `MAX_FRAME_BYTES` is now the literal `2**32 - 1` with the reason, pinned by `test_the_frame_width_is_the_u32_length_prefix`. Editor and SAM protocols import the package by design.
- **F3 (P2):** `vlm_gateway.py` `limit_concurrency=bounded_int32(service.max_open_connections)`. Sweep: it was the only uvicorn `limit_concurrency=`; every `backlog=` / `timeout_*=` is capped. The AST ledger `_LISTENER_KEYWORDS` in `test_int_ceilings.py` now includes `limit_concurrency`; `test_serve_gateway_passes_every_listener_value_and_stops_the_pool` is parametrized with `max_open_connections=10**18` (expects `INT32_MAX`).
- **F4 (P3):** `read_at_most` added to `safe_artifact_io.__all__`. **F5 (P3):** no code change; the sub-scope note stays for the PM's requalification batch.
- **Stale rows fixed (branch-head failures):** `test_gemini_generator.VALUE_ROWS` still listed above-old-ceiling values for `max_candidate_bytes`, `max_output_pixels`, `max_total_reference_bytes`, `max_concurrent_requests`; removed.
- **Not mine, pre-existing at base 13673972:** 10 failures in `tests/unit/test_wp12_vlm.py` (`_FakePool` has no `load_reading`, which `vlm_gateway.py` calls; `/health` answers 503 `service_failed`). Not fixed here.
- **Checks (once, `test_slot -n 2`):** `test_ocr_worker_wire`, `test_gemini_generator`, `test_generation_pipeline_gemini`, `test_int_ceilings`, `test_wp12_vlm`, `test_ocr_worker_core`, `test_evidence_hash_scopes`: 1370 passed, 10 failed (the pre-existing ones above). Ruff check and format clean; mypy on the five changed `src` files reports nothing for them (the tests were not type-checked cleanly with a bare `mypy` call: `import-untyped` noise from the invocation).
- **Mutants (6, scratch `.tmp/r3-ceiling-fix1/mut`, focused tests, all KILLED):** generator clamp back; budget clamp back; OCR `read(remaining)`; `MAX_FRAME_BYTES = 2**32`; `limit_concurrency` uncapped (value test and AST ledger).
- **Hashed files changed this round (PM requalification list):** `gemini_generator.py`, `generation_prompt_budget.py`, `ocr_worker_wire.py`, `vlm_gateway.py`, `safe_artifact_io.py`. No module added or removed. Docs: `configs/README.md`, `docs/note/R3-CEILING-SWEEP.md`, `tasks/R3_CEILING_SWEEP_INVENTORY.md` row.

## Research required before code

Primary sources, not yet read: Gemini Developer API (temperature range, input image count, inline request size, token window, `HttpOptions.timeout` unit and range); OpenAI Chat Completions parameter ranges and llama.cpp server sampling parameters; Anthropic Messages `temperature` range; PIL/zlib/libwebp quality and level ranges; diffusers `strength`; uvicorn `timeout_keep_alive`/`timeout_graceful_shutdown`/`backlog` types; SQLite `busy_timeout` and integer binding limits; the FLUX.2 klein model card for guidance 1.0; the existing notes `docs/note/N086-model-capability-vs-guardrails.md` and `N069-claude-api-provider.md` are reused.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which waits reject a huge finite timeout? | `.tmp/ceiling-s0/overflow_probe.py`, `overflow_probe2.py`, `overflow_probe3.py`, CPython 3.12.10, Windows 11 | ran raw | table in 0.7 | experiment (Windows only) |
| Does removing `le` change NaN handling? | scratch probe, `test_config.py::...worker_startup_deadline...[nan-...]`, pydantic 2.13 | ran raw | `nan` accepted without the ceiling | experiment |
| Worker frame width | `editor_worker_protocol.py:105,133` | read raw | `struct.pack("!I")`: u32 length prefix | source-verified |
| Which tests pin ceilings? | scratch probe 16046 passed / 130 failed | ran raw | 0.5 | experiment |
| Which evidence scopes hash edited files? | `scopes.py` importing the `*_IMPLEMENTATION_FILES` tuples | ran raw | 0.6 | source-verified |
| Provider/library ranges (Q1) | listed under Research required | not read | | assumption until Step 1 |

## Configuration impact

Every changed row is a validated profile value whose schema is the pydantic model in the inventory and whose profile source is the committed `configs/*.yaml` (values do not move). Affected families: timeouts, deadlines, intervals and TTLs; byte, pixel, character and token limits; counts, concurrency, queue depth, batch size, retries and call budgets; GPU index and topology; geometry, steps and guidance; sampling. New protocol-bound constants: platform wait cap, int32 and int64 caps, u32 frame width.

## Configuration audit (plan)

| Family (rows) | Config path | Validation after change | Profile | Override and refusal test | Retained literal |
|---|---|---|---|---|---|
| seconds/deadlines/intervals (139 W) | each `*_seconds` field | `gt=0`, finite | committed profiles | `1e18` accepted, `0`/`nan`/`inf` refused | platform wait cap: protocol-bound |
| byte/pixel/char/token limits (86 F+) | each `max_*` field | `ge` floor | committed profiles | `10**18` accepted, `0` refused | u32 frame: protocol-bound |
| counts/concurrency/queue/batch/jobs | each field | `ge` floor | committed profiles | large accepted, below floor refused | int32 bind cap: protocol-bound |
| store ms/TTL/retention (13 M, 26 I64) | store settings | `ge`/`gt` | committed profiles | large accepted, use-site cap tested | int32 ms, int64: protocol-bound |
| GPU index/topology | `server_main_gpu`, `device_id`, `worker_count` | `ge=0` | committed profiles | large accepted | none |
| geometry/steps/guidance/sampling | local editor, generation, vision | `gt/ge` | committed profiles | large accepted; domain rows keep P3/P4 | documented ranges: protocol-bound |
| echo records (85) | follow their source field | `ge` floor | n/a | accepts the source field's maximum | none |

### Configuration audit, C-A (floats, wait sinks, ms guards)

| Family | Config path | Validation after change | Profile | Override and refusal test | Retained literal |
|---|---|---|---|---|---|
| 126 float rows (timeouts, deadlines, intervals, TTLs, thresholds, guidance, 65 in `config.py`, 61 in 23 other modules) | each field in `CEILING_FREE_FLOAT_FIELDS` | floor kept (`gt`/`ge`), `allow_inf_nan=False`, no `le`/`lt` | committed `configs/*.yaml`, values unchanged | `test_float_ceilings.py`: `1e18`, platform cap and `1e300` accepted; NaN, inf, -inf and below-floor refused; Hypothesis floor exactness | none |
| Hidden validator ceilings tied to removed rows (about 30 sites, list above) | the same fields | `math.isfinite` and `> 0` only | unchanged | `test_config`, `test_correction_api`, `test_count_removal*`, service-config tests accept large values, refuse NaN, inf, 0 | none |
| Wait sinks (239 sites) | n/a, use site | `bounded_wait` at the last hop, never in the settings model | n/a | AST ledger test, per-sink cap test, SQLite busy-wait test | `WAIT_PLATFORM_MAX_SECONDS`: protocol-bound (measured) |
| `timedelta` additions | n/a | `bounded_offset` | n/a | range test, Hypothesis | `DATETIME_OFFSET_MAX_SECONDS`: protocol-bound (`datetime.max`) |
| Int/ms conversions (3 sites) | `timeout_seconds` of the SDK options, `graceful_shutdown_seconds` | `int(bounded_wait(x) * 1000)` | unchanged | two new tests, mutants killed | the factor 1000: protocol-bound (SDK milliseconds) |
| Removed constants (`MAX_CORRECTION_JOB_TIMEOUT_SECONDS`, `SAM_COUNT_TIMEOUT_MAX`, `_SAM_REQUEST_TIMEOUT_MAX`, `SAM3_REQUEST_TIMEOUT_LIMIT_SECONDS`, `EDITOR_END_TO_END_LIMIT_SECONDS`, `count_removal.MAX_REQUEST_TIMEOUT_SECONDS`) | n/a | gone | n/a | no import left (ruff, mypy) | none |
| Kept domain/documented float bounds | probabilities, fractions, cosines, temperatures, `webp_quality`, `max_colour_offset` | unchanged | unchanged | existing tests | protocol-bound; Q1 citations in Step 1 |
| Rental-host modules | `vast_*` | own validators | n/a | ledger-exempt, no inventory row | `defect` candidate for R3-CEILING-SWEEP-2 |

### Configuration audit, C-B (ints, widths, readers) - tested, mutants killed

| Family | Config path | Validation after change | Profile | Override and refusal test | Retained literal |
|---|---|---|---|---|---|
| 384 int fields (counts, bytes, pixels, tokens, ms, seconds, GPU index and count, composite widths, echoes) | each field in `CEILING_FREE_INT_FIELDS` | floor kept (`ge`/`gt`), no `le`/`lt`, strict int | committed `configs/*.yaml`, values unchanged | `test_int_ceilings`: `10**18`, `2**63`, `10**400` accepted; below floor, exclusive floor and wrong `None` refused; Hypothesis floor exactness | none |
| SQLite-bound counts (7: `max_read_records`, `record_scan_limit`, `candidate_limit` x2, `max_recovery_jobs` x3) | same | `le=SQLITE_COUNT_LIMIT_MAX` (2**62) | unchanged | bound accepted, bound + 1 refused; sqlite binds `limit + 1` and refuses `2**63` | `SQLITE_COUNT_LIMIT_MAX`: protocol-bound (P2) |
| C-int fields (`sampling_top_k` x2, `server_main_gpu`) | same | `le=INT32_MAX` | unchanged | same test | `INT32_MAX`: protocol-bound (llama.cpp int arguments) |
| Worker frame and response limits (4 fields; editor, SAM, OCR protocol `MAX_FRAME_BYTES`) | same | `le=UINT32_MAX` | unchanged | same test; `test_ocr_settings` refuses `2**32` | `UINT32_MAX`: protocol-bound (`!I` prefix) |
| Listener and busy-timeout int sinks (7 uvicorn sites, 5 PRAGMA sites) | n/a, use site | `bounded_int32`, `int(bounded_wait(...))` | n/a | ledger test over all sources | the caps: protocol-bound |
| Int-to-float conversions (generation pipeline, stage end, negation judge, drain deadline, evidence cutoff, reseed share) | use site | `bounded_wait`, `bounded_offset`, `Fraction` | n/a | `test_int_ceilings` stage and evidence tests, `test_cold_start_harness` drain test | caps: protocol-bound |
| Readers `read(limit + 1)` (21 sites + `claude_audit`) | use site | `safe_artifact_io.read_at_most` (1 MiB chunks) | n/a | huge-size, prefix property and AST ledger tests | `_BOUNDED_READ_CHUNK_BYTES`: protocol-bound |
| Deleted constants (composite, concurrency, GPU count, parallel calls, editor source side and pixels, editor and reference byte and pixel limits, evidence, retention, planner response, poll ms, embedding dimensions) | n/a | gone | n/a | `import_check.py`: no unresolved import in src, scripts, tools, tests | none |
| Sizing plan limits | `build_sizing_plan(max_side, max_pixels, max_reference_pixels)` | `None` means the route enforces | n/a | `test_qwen_condition_size` | none |
| Kept (Q3, to C-C) | 8 retry and repair caps | unchanged | unchanged | existing tests | `artifact-bound` |
| Left for Sweep-2 | see "Left on purpose" above | unchanged | unchanged | n/a | `defect` candidates |

### Configuration audit, C-C (wire constants, pins, languages, residuals)

| Family | Config path | Validation after change | Profile | Override and refusal test | Retained literal |
|---|---|---|---|---|---|
| Edit count per editor request | `correction.edit_batching.max_edits_per_request_by_route.*` | `ge=1`, no `le` | unchanged | `test_a_route_maximum_has_no_source_ceiling` (64, 65, 10**9, 10**400), `test_a_route_maximum_below_its_floor_is_refused`, deadline-relation test | none (route set size `max_length=64`: Sweep-2) |
| Curator PIN length | `knowledge_curator_import.pin_min_length` | `ge=6`, `le=PIN_MAX_CHARS` | unchanged (8) | `test_pin_min_length_is_a_profile_value_up_to_the_vault_parser_bound` (65, 128), refusal 5 and 129 | `PIN_MAX_CHARS` 128: `artifact-bound` (vault parser); `PIN_MIN_LENGTH_FLOOR`: `safety-bound`; `PIN_ATTEMPTS_CEILING`: `safety-bound` (ruled) |
| Language list | `placement_semantic_guard.supported_languages` | unique codes `^[a-z]{2,3}$`, each in `keyword_gate.json` when the root is configured | `[en]` unchanged | `test_r3_supported_languages_are_a_list_checked_against_the_language_tables` (en+es accepted, zz refused), refusals `EN`, `english`, `e`, empty string, string, empty list, duplicates | `REQUIRED_GATE_LANGUAGE`: unchanged |
| Cross-service wire constants | n/a | `MAX_REFERENCES`, `SamQuery.max_candidates` 128, `SAM_COUNT_MAX`, `_MAX_PAGE_SIZE`, knowledge-v1 record parsers, `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | n/a | existing contract tests | `protocol-bound`, mechanism next to each |
| One-shot repair caps | `repair_attempts`, `max_schema_repairs`, `calls_per_request` | `le=1` kept | unchanged | existing tests | `artifact-bound`, loop location in the comment |
| SDXL setup error | n/a | message names the class | n/a | `test_sdxl_allocator_cap_failures_are_typed_editor_errors` | none |
| Evidence scopes | n/a | `wait_limits.py` in six scope lists | n/a | `test_evidence_hash_scopes` | none |

## Fix round 2 (review 2, Sonnet RETURN; uncommitted on `f96a317b`)

Class (130): a now-unbounded int or float reaches a Python or C sink with a narrower domain. Sink cap by mechanism, never a profile ceiling.

| Finding | Fix | Test (fails without it) |
|---|---|---|
| F1 P2 `islice` stop at `managed_embeddings` (texts, images), `openai_embeddings`; P3 `knowledge_infor_import` x2 | `wait_limits.bounded_ssize` (`sys.maxsize`) around every `limit + 1` stop; `rg "islice\(" src` swept: 5 sites, all fixed | `test_sink_caps_round2` behavioural at `2**63 - 1`, `2**63`, `10**400` plus an AST ledger over `src` (M1, M2, M8 killed) |
| P3 `ZipExtFile.read(max_asset_bytes + 1)` | same helper; sweep of `.read(x + 1)`: the other four are `vast_host` module constants (`MAX_*`, ledger-exempt, not profile values) | the `knowledge_import.py` ledger exemption in `test_int_ceilings` is removed (M3 killed by the ledger); zip test at `2**63`, `10**400` |
| P3 huge int in a float field -> raw `OverflowError` | root cause is `float(value)` in `claude_settings._usd_amount` (12 USD price and credit fields in `dev.yaml`, reproduced by a load fuzz of `dev.yaml`/`linux-h200.yaml` float leaves); pydantic float fields already give `ValidationError`. Fixed there and in `load_runtime_settings` (`OverflowError` joins `ValueError`, `TypeError`) | `_usd_amount(10**400)`, a `dev.yaml` copy with `10**400` price -> `ConfigurationError`, loader mapping test (M4, M5 killed) |
| P3 DINO `rgb_mean`/`rgb_std` accept inf and NaN | `config._FiniteFloat` (`allow_inf_nan=False`) | nan, inf, -inf at each position (M6 killed) |
| P3 `cpu_threads` into `torch.set_num_threads` | `bounded_int32` at 11 call sites in `dino_backend`, `editor_worker` (3x2), `sam3_worker` (2), both embedding backends; `ocr_worker_core` inline `min(..., 2**31 - 1)` (no package imports); the review named 1 site, the sweep found 8 files | AST ledger over `src` (M7 killed) |
| P3 wait-style `inf` | documented as `configurable` (`bounded_wait` caps it): `wait_limits.bounded_wait` docstring and the note table | n/a |
| Stale test found while running focused files | `test_openai_embeddings` still asserted the `65_536` dimension ceiling that the sweep removed; it now asserts a 65,537 vector passes within `max_response_bytes` | itself |
| `preservation_mode` failure on `configs/evaluation/*.yaml` | pre-existing, not a sweep regression: the gate in `load_runtime_settings` (`"policy" in raw or service_profile in {None, "correction"}`) is byte-identical at `13673972`, no `configs/evaluation` file changed, and those files are experiment descriptions, not runtime profiles. The base load itself is `not_run` (`git archive` is denied for workers) | n/a |

Checks: new file 29 tests; focused set (`test_sink_caps_round2`, `test_int_ceilings`, `test_float_ceilings`, `test_claude_config`, `test_config`, DINO, editor/SAM/OCR worker, embedding backends, knowledge import/infor, managed and OpenAI embeddings) 1894 passed after the stale-test fix, then the 4 touched files re-run 1002 passed. Ruff check and format: clean; mypy on the 13 changed `src` files plus the new test: no issues. Mutants 8 of 8 killed (M5 only by the loader-mapping test: the `claude_settings` fix covers the price path on its own).

Changed `src` (requalification list): `wait_limits.py`, `knowledge_infor_import.py`, `managed_embeddings.py`, `openai_embeddings.py`, `knowledge_import.py`, `claude_settings.py`, `config.py`, `dino_backend.py`, `editor_worker.py`, `sam3_worker.py`, `ocr_worker_core.py`, `embedding_gemma2_backend.py`, `qwen_embedding_backend.py`. Tests: new `tests/unit/test_sink_caps_round2.py`; edited `test_int_ceilings.py`, `test_openai_embeddings.py`. Docs: `docs/note/R3-CEILING-SWEEP.md` table.

Configuration audit delta: no new profile field; the sink caps are `protocol-bound` (`sys.maxsize`, C `int`), the `_FiniteFloat` refusal is a validation tightening with a refusal test, wait-style `inf` is `configurable`.

## Handoff

- **Current status:** C-A (5544d64d) and C-B (ab4d78bc) committed; C-C done in the worktree, uncommitted, for the PM to commit; nothing running, scratch deleted.
- **What was already done:** section 0, C-A, C-B, C-C (see the progress sections and audits).
- **What the next agent must do:** the PM commits C-C and requalifies the evidence scopes listed under C-C progress; R3-CEILING-SWEEP-2 (stub above) takes the collection and length caps, raised floors and the untied hand-written ceilings listed under C-B ("Left on purpose" and "Untied hand-written ceilings"), plus `images_edit_qualification.MAX_CONCURRENT_ROUNDS` (still `<= 8`).
- **What must not be repeated:** the ceiling-stripped probe, the stdlib overflow probes, the scope intersection, the C-A/C-B/C-C test, mutant, ruff and mypy runs on these bytes.
