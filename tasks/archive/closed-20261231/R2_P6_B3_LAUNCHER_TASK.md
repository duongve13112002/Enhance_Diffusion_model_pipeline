> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 P6: B3 loopback cluster launcher (code only, no GPU)

## Task brief

- **Task name:** R2-P6 B3 launcher.
- **Responsible role:** Developer (DevOps).
- **Task difficulty and assigned model:** hard, high-risk (process lifecycle and credentials). Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1 of 2. Reviews: a fresh Sol 6.1 and a fresh Opus 5.5 (`opus-qa-high`).
- **Reasoning effort and reason:** high, because this owns child processes, dummy credentials and cleanup on every exit path.
- **Preloaded skills:** `config-audit` and `handoff-report` (Codex: follow the same checklists in AGENTS.md sections 5 and 13).
- **Objective:** implement the missing B3 driver. It must start the six standalone services (VLM, SAM 3, SDXL editor, embedding, knowledge and correction) as separate processes from their own standalone profiles, over literal-loopback HTTPS with per-service dummy keys and a generated dummy CA, under `loopback_test_security: temporary_credentials_v1`. It then proves the cross-service boundary and tears everything down. Under decision 122 the code lands now; the PM runs it live in the final GPU batch.
- **Current status:**
  - The B3 loopback-security mode is merged (`b677008`), as are the TLS- and key-aware Images Edit qualifier (`c5d3ad0`) and the CA block (`b9cef6a`).
  - `docs/deployment.md` section 10 defines the profile contract.
  - `tasks/R2_B3_WP8_PREREQUISITES.md` lists the launcher requirements (the "Process ownership and cleanup" and "GPU host lease" rows).
  - No launcher exists (`docs/deployment.md:552-553`).
- **Scope and affected files:**
  - A new module (for example `src/image_correction/b3_cluster_smoke.py`) and a CLI subcommand or script entry documented in `scripts/README.md`.
  - Tests under `tests/unit/`, plus a short addition to `docs/deployment.md` section 10.
  - Read first: the standalone profiles `configs/services/{vlm,sam3,editor-sdxl,embedding,knowledge,correction}.example.yaml`; `config.py` (loopback test security and GPU sharing); `service_boundary.py`; `gpu_lease.py`; `managed_service_server.py`; `correction_production.py`; `images_edit_qualification.py` (the keyed qualifier and its teardown); `cli.py`.
- **Required behaviour:**
  1. **Run root.**
     - Create one unique run directory as a real direct child of the canonical project `.tmp` (`.tmp/b3-<UTC>-<random>`), with no links.
     - Generate a dummy CA, per-service server certificates and private keys, and per-service dummy inbound keys under `<run>/.secrets/`, using the existing project helpers where they exist.
     - Derive per-run profile overlays from the tracked standalone examples. Never edit tracked profiles. Each overlay has literal-loopback ports, `tls.mode: service`, its inbound key, outbound keys and CA bundles, `loopback_test_security` pointing at the run, and `gpu_sharing: host_lease` with a shared lease directory under the run.
     - Never read or copy `.secrets/` at the project root.
  2. **Start order and health.**
     - Start the services as separate child processes through their existing serve CLIs.
     - Use bounded per-service startup, health and readiness deadlines, all configurable on the launcher. Poll the authenticated health or `service-info` endpoints.
     - A service that fails to become ready stops the run with its fixed reason code.
     - Heavy GPU models must never be resident at the same time beyond what the host lease allows.
  3. **Boundary checks, recorded as a JSON report with a versioned schema:**
     - for each service: the correct key passes, a wrong key gets 401, plaintext is refused, and the TLS handshake verifies against the run CA;
     - correction submits at least two concurrent durable jobs with `allow_cloud=false`;
     - `service-info` shows the lease mode and the expected device;
     - the GPU returns to baseline at the end.
     - The editor-served evidence step uses the existing keyed qualifier. If the run needs fresh keyed SDXL served evidence first, the launcher exposes that as an explicit, separately confirmed step (`--confirm-live`), never implicitly.
  4. **Ownership and teardown.**
     - The launcher records every child PID it started and stops only those: graceful stop with a deadline, then forced kill. It confirms that each child was reaped and that every port it used is free.
     - This happens on every exit path: success, failure, timeout, `KeyboardInterrupt` and exceptions.
     - Finally it deletes exactly its own run directory, including the dummy credentials, after checking that the path is that run's own directory with no junction or symlink.
     - Platform adapters cover process groups and termination on Windows and Linux.
  5. **Dry-run mode.** A CPU-only `--dry-run` writes the overlays and validates them with `load_service_settings`, starts nothing, and cleans up.
  6. **No secrets in output.** Reports, logs and failure records never contain keys, private-key material or the credential path contents. Scan them before writing, as the qualifier does.
- **Expected output:** the module, the CLI entry, the docs and the tests. The live GPU run is out of scope.
- **Acceptance criteria:**
  - CPU tests use labelled process doubles, or tiny real loopback stub servers owned by the test. They cover:
    - overlay generation and validation, including refusal of non-loopback binds and of run roots outside `.tmp`, links and full profiles;
    - startup timeout;
    - a child that crashes;
    - teardown on each exit path, including an exception raised mid-run and a child that ignores the graceful stop;
    - the PID-ownership rule (never kill a process the launcher did not start);
    - the port-free check;
    - run-directory deletion and junction refusal;
    - report schema validation;
    - secret scanning.
  - Windows and Linux behaviour is tested where the platform allows. Record OS-specific skips explicitly.
  - Configuration impact is implemented and audited. Every deadline, port range, health interval, concurrency count and job count is a validated launcher setting with a non-default override test; no hidden defaults.
  - ruff, ruff format, flake8 and mypy (`--platform win32` and `--platform linux`) are clean on the changed files. Focused tests run serially.
  - Targeted copied-tree mutants (about 4-8) cover the teardown, ownership, credential containment and secret-scan lines, with the import origin asserted.
  - Freeze the manifest at `<worktree>/.tmp/b3l/reports/candidate-manifest.json` as `{"base", "branch", "entries": {path: sha256}}`.
- **Constraints and security cautions:**
  - AGENTS.md sections 4-8.
  - Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only. Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`, and assert that `image_correction` is imported from this worktree's `src`.
  - Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/b3l/`. Run pytest with `-p no:cacheprovider` and a unique `--basetemp`. Never use `-n`; run one pytest process at a time.
  - No GPU, no model loading, no network beyond loopback, no installs, no providers and no Gemini.
  - Never touch the project `.secrets/`.
  - No broad `git status` in the main checkout. No commit or push. No `runs/` or bound `configs/` edits.
  - Never kill processes you did not start. Stop every process you start before handoff.
  - Docs once, briefly. Record your work in this file under "Attempt 1". Delete your scratch.
- **What must not be repeated:** the B3 security mode, the qualifier and the CA-block work are accepted. Do not redesign them; use them.

### Configuration impact

- **New launcher settings:**
  - the run root prefix (fixed under `.tmp`, safety-bound);
  - per-service ports or a port range, and startup, readiness, health-poll and teardown deadlines;
  - the number of concurrent correction jobs;
  - the GPU lease timeout.

  Each needs a validated source of truth: launcher CLI flags or a small settings model. Document the defaults explicitly in `scripts/README.md`, and give each a non-default override or failure test.
- **No change** to the tracked standalone profiles or to `config.py` semantics. If the launcher needs a schema change, stop and report it as `needs_PM`.
- **Hash scope:** a new module stales nothing unless a bound report imports it. List any existing module you change and the bound reports whose closure contains it.

## Required handoff

Keep the handoff to about one page. It must contain:
- the result;
- a table of checks;
- the Configuration audit, with full rows in this file;
- not_run items;
   - **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

## Attempt 1

## Attempt 1 (resumed)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R2-P6 B3 launcher, Attempt 1 resumed (PM ruling 2026-10-03; no new attempt).
- **Responsible role:** implementer, DevOps.
- **Task difficulty and assigned model:** high-risk; existing session model selection is not independently verifiable.
- **Reasoning effort and reason:** process ownership, credential containment and evidence require careful failure-path review.
- **Preloaded skills:** AGENTS.md configuration-audit and handoff checklists; no separately available config-audit/handoff-report skill.
- **Objective:** implement six standalone HTTPS services, bounded active lease observation, durable concurrent admission and owned teardown.
- **Current status:** REVIEWING; implementer CPU/source checks complete, independent review and live acceptance pending.
- **What was already done:** Attempt 1 preflight and idle-contract proof retained above/below; canonical read-only interpreter and worktree source reconfirmed.
- **Scope and affected files:** new launcher module, focused unit tests and copied-tree mutation runner; brief docs and planning/status updates; no existing runtime changes.
- **Expected output:** complete CPU/source candidate and frozen manifest, not live qualification.
- **Acceptance criteria:** task criteria above plus explicit observed/not_observed device outcomes and sampling-setting override tests.
- **Constraints and security cautions:** no GPU/model/provider/install, canonical secret access, commits/pushes, bound-profile/report changes or broad suites. Child logs suppressed. Test doubles explicitly labelled.
- **What must not be repeated:** accepted B3 security/CA/qualifier redesign, old unrelated mutants, failed idle device comparisons.

### Configuration impact

Source of truth: new `LauncherSettings` and CLI settings JSON, documented in scripts/README.md. Inventory: literal-loopback bind; six service ports plus private VLM port base; startup/readiness/request/poll/graceful/kill/port-release/job/GPU-return/GPU-probe deadlines; job count/concurrency; lease timeout; active-observation window and interval; GPU-return memory tolerance; six standalone input profile paths; report path; explicit qualifier source/hash/prompt/seed/strength/rounds/poll/output settings; correction source/hash and request-envelope paths. Configured GPU IDs, model identity, precision, inference/resource/lifecycle budgets remain authoritative in each supplied standalone profile, never inferred from discovery. Overlays preserve those values, switch sharing to host_lease and wire dummy TLS/keys and scoped paths. No config.py or service-info contract changes. Run prefix and no-link containment are safety-bound. Temporary unbound configs overlays are necessary because load_service_settings only accepts configs/; cache/store/output paths retain their existing approved roots in uniquely owned trees, removed after teardown. Qualifier evidence, when explicitly requested and confirmed, remains in its operator-selected runs/ output per the accepted qualifier contract.

### Detailed implementation plan

1. Validate settings and all six standalone profiles before spawning. Own a unique direct .tmp/b3-* run and unique unbound configs/cache/data/output scratch; refuse links and unsafe roots.
2. Generate CA and six leaf/key pairs plus distinct dummy service tokens; validate every overlay using load_service_settings; preserve profile device/model/resource identity and disable cloud/downloads.
3. Start via existing serve CLIs with Windows Job/Linux guardian adapters. Poll public liveness separately from authenticated protected readiness; check correct/wrong keys, verified TLS and plaintext refusal.
4. Expose separately confirmed keyed Images Edit qualification before editor/correction start. Bind only newly qualified evidence. Submit at least two concurrent durable jobs; sample active lease IDs within a configurable window (never wrong IDs); use a dedicated real embedding probe when correction does not exercise embedding. Existing gpu_lease API exposes no read-only cross-process holders: record this limitation rather than acquire locks as a read operation.
5. Every exit stops/reaps only owned children, verifies ports and live GPU baseline, scans typed reports, then deletes identity-checked scratch. Retain cleanup failure outcomes rather than claim pass.
6. Serial labelled CPU/TLS/process tests, targeted 4-8 copied-source mutants with origins, lint/format/typing on both platforms; self-review all acceptance/audit rows, document once and refreeze manifest.

### Completion report

- **Work completed:** six-service launcher module and module CLI, explicit settings example, serial CPU regressions, targeted copied-source mutant runner, and the already-present brief documentation edits. PM's active-observation ruling is implemented without a service-info producer/schema change. The host restart did not consume another attempt.
- **Result and evidence:** implementer candidate ready for independent CPU/source review, not integrated or live-qualified. Branch `b3l-20261003`, unchanged HEAD/base `5083f0c6d2f0cdd630fbf8a1e6d7822b989ac32a`; changes remain uncommitted. Final source SHA-256 `317e79b60f95217d73851ea57e455fb6ac2eeb76a531221b64d809e49acdfe10`. The refrozen `.tmp/b3l/reports/candidate-manifest.json` covers every changed/new Git candidate file and the retained cited reports; it excludes itself to avoid a self-hash cycle.
- **Restart delta:** exactly two blank lines before multiline Runtime Protocol methods `request` and `qualify`. Reversing these blanks reproduces source `1bbd341750f8970e44f056f62a11559f31176ed5e8b7a35c91b38b130f72776d`; AST equality proves no behavior change. Replacing its Windows socket-option lookup with the prior spelling reproduces `df41d2b4d5b6ef1c40974e36f9702a68a945fb5483c6a234d97e15c2dad679e5`, the mutant source. Prior reports are retained with their actual lineage, not relabelled as final-byte runs.
- **Important changes and reasons:** six independently served, dummy-keyed loopback TLS boundaries; private VLM listener; fresh explicitly confirmed SDXL service/keyed Images Edit qualification; embedding probe before knowledge startup; concurrent durable correction submission; bounded active lease sampling; owned Windows Job/Linux guardian teardown and port/GPU-return checks. `not_observed` remains incomplete. Admission does not certify execution overlap or image quality. Live ledgers and runs evidence remain preserved.
- **Hash scope:** no existing runtime module, tracked service profile or bound report is changed. Only the new launcher imports existing modules; no accepted qualification closure is rewritten or rebound. The prior idle-contract JSON remains historical evidence, superseded for acceptance by the PM ruling.
- **Problems, risks and remaining work:** fresh Sol 6.1 and Opus 5.5 reviews are PM-owned and have not run. Native Linux execution and the six-service model-backed Windows/GPU run remain unqualified. The existing keyed qualifier's Windows-only live restriction remains. The lease API has no read-only cross-process holder interface; the report uses `not_available_read_only_api`, never lock acquisition disguised as observation.

### Configuration audit

Source of truth: `LauncherSettings`, `QualificationSettings` and `JobInput` in `src/image_correction/b3_cluster_smoke.py`; all operational fields are required. In the table, **E** means `scripts/b3-launcher.example.json` plus its documented defaults in `scripts/README.md`; **P** means the six `configs/services/*.example.yaml` standalone profiles selected by E; **T** means `tests/unit/test_b3_cluster_smoke.py`. Test names below refer to T. These checks were included in the retained 63-pass CPU report; the restart adds no setting.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Public bind | `bind_host` | Only literal IPv4/IPv6 loopback; no remote bind | E: `127.0.0.1` | `test_settings_refuse_unsafe_values` refuses localhost/all interfaces | configurable |
| Six public ports | `ports.<service>` | Exact service keys; distinct unprivileged ports, private collision check | E: six explicit ports | `test_ports_counts_and_tolerance_overrides`: 19000-based ports; duplicate refusal | configurable |
| Private VLM port range | `vlm_private_port_base`; P topology | Valid port base; derived range cannot overflow/collide | E: 18080 | `test_ports_counts_and_tolerance_overrides`: 19020 | configurable |
| Six profile inputs | `profile_paths.<service>` | Project-local no-link configs; exact standalone kind; `load_service_settings` | E/P | `test_full_profile_refused_and_scratch_removed`; `test_overlay_identity_devices_and_shared_lease` | configurable |
| Spawn/startup deadline | `startup_seconds` | Required finite float, (0, 3600] | E: 30.0 | `test_every_deadline_interval_override_and_failure`; `test_startup_deadline_override_is_applied_after_owned_spawn` | configurable |
| Readiness deadline | `readiness_seconds` | Required finite float, (0, 3600] | E: 180.0 | Deadline override test; `test_failure_exit_paths_teardown` startup timeout | configurable |
| Request deadline | `request_seconds` | Required finite float, (0, 3600]; remaining budget bounds calls | E: 10.0 | Deadline override test; non-default process-double settings | configurable |
| Health/mailbox/port polling | `health_poll_seconds` | (0, 60]; fits readiness and port-release deadlines | E: 0.1 | Deadline override test; `test_serve_child_uses_existing_cli_and_graceful_mailbox` | configurable |
| Graceful stop deadline | `graceful_seconds` | (0, 600]; forwarded to owned adapter | E: 30.0 | Deadline override test; `test_system_spawn_platform_adapters_propagate_bounds_and_isolation` | configurable |
| Forced-kill/reap deadline | `kill_seconds` | (0, 600]; forced kill only for registered owned handle | E: 10.0 | Deadline override test; `test_success_is_boundary_only_and_all_children_reaped` | configurable |
| Port-release deadline | `port_release_seconds` | (0, 600]; bounded poll | E: 30.0 | Deadline override test; busy-port failure and real TLS port-release test | configurable |
| Job/probe completion deadline | `jobs_seconds` | (0, 14400]; bounds job and embedding request budgets | E: 2400.0 | Deadline override test; process-double jobs use 0.25 | configurable |
| GPU-return deadline | `gpu_return_seconds` | (0, 600]; bounded baseline polling | E: 30.0 | Deadline override test; GPU-leak double refuses | configurable |
| GPU snapshot command deadline | `gpu_probe_seconds` | (0, 60]; bounded prerequisite subprocess | E: 5.0 | Deadline override test; labelled GPU snapshot double | configurable |
| GPU memory return tolerance | `gpu_memory_tolerance_mib` | Integer [0, 1024] | E: 32 | `test_gpu_tolerance_override_changes_return_verdict`: 7 passes / 6 refuses | configurable |
| Host lease acquisition timeout | `lease_timeout_seconds` | (0, 3600]; same setting in each GPU overlay | E: 30.0; P sharing validators | Deadline override test; `test_overlay_identity_devices_and_shared_lease` | configurable |
| Active observation window | `observation_window_seconds` | (0, 14400]; no pass for missed lease | E: 300.0 | Deadline override test; `test_sampling_window_and_interval_change_sample_count`: 0.06 / 0.09 | configurable |
| Active observation interval | `observation_interval_seconds` | (0, 60]; cannot exceed window | E: 0.05 | Deadline override test; sample-count test: 0.02 / 0.01 | configurable |
| Submission/correction concurrency | `concurrency` | Integer [2, 32], at most job_count; forwarded to correction overlay/pool | E: 2 | `test_ports_counts_and_tolerance_overrides`: 3; overlay and pool assertions | configurable |
| Durable job count | `job_count` | Integer [2, 64]; exact live input count | E: 2 | Counts override: 4; `test_job_input_failures_precede_startup` count refusal | configurable |
| Correction source input | `jobs[].source_path` | Allowed project-local no-link file; size, byte count and source hash match | E: empty only for dry-run; live operator inputs documented | `test_job_input_failures_precede_startup`: outside/hash/size refusal | configurable |
| Correction request envelope | `jobs[].envelope_path` | Configs/tmp no-link file; strict envelope, no cloud or bundle | E: dry-run empty; live envelope documented | Same failure test: malformed/cloud/count; two-job durable success | configurable |
| Optional qualifier selection | `qualification`; CLI `--confirm-live`, `--qualify-editor` | Both confirmations and explicit qualifier object required for live work | E: null only for dry-run | `test_unconfirmed_live_and_missing_qualification_start_nothing` | configurable |
| Qualifier source path | `qualification.source_path` | Existing qualifier checks project-local source | Live operator input in scripts README/P | `test_explicit_qualification_calls_service_then_keyed_qualifier`: explicit source forwarded | configurable |
| Qualifier source identity | `qualification.source_sha256` | Exactly 64 lowercase hex; accepted qualifier binds source | Live operator input documented | Explicit-qualification test forwards dummy hash; no live claim | configurable |
| Keyed served-evidence output | `qualification.output_directory` | Existing qualifier project-local/create-only runs contract | Live operator input documented | Explicit-qualification test uses `runs/cpu/http` and binds resulting digest | configurable |
| Service-concurrency evidence output | `qualification.service_output_directory` | Existing service qualifier resolves project-local runs path | Live operator input documented | Explicit-qualification test uses `runs/cpu/service` and verifies binding | configurable |
| Qualifier edit prompt | `qualification.prompt` | Required nonempty, maximum 16384 characters, hidden repr | Live operator input documented | `test_qualification_settings_overrides_and_invalid_strength`; explicit wiring test | configurable |
| Qualifier seed | `qualification.seed` | Strict integer [0, 2147483647] | README example 7 | Qualification settings/wiring tests assert 7 forwarded | configurable |
| Qualifier strength | `qualification.strength` | Finite (0, 1) | README example 0.8 | Qualification tests forward 0.8 and refuse 1.0 | configurable |
| Qualifier rounds | `qualification.rounds` | Strict integer [1, 8] | README example 2 | Qualification settings/wiring tests assert 2 | configurable |
| Qualifier poll period | `qualification.poll_milliseconds` | Strict integer [50, 5000] | README example 100 | Qualification settings/wiring tests assert 100; boundary tests cover 50/5000 and refuse 49/5001 | configurable |
| Report destination | `report_path` | Project-local `.tmp`, no links, create-only; strict schema and secret scan | E: `.tmp/b3l/reports/dry-run.json` | Non-default `.tmp/report.json` in dry-run/CLI tests; report/private-material refusal tests | configurable |
| Model family/variant/format/artifact/device/dtype/resources/inference/lifecycle | P, unchanged existing service schemas | Load each P and each overlay; never discover a replacement model/device | P retains exact model/device/resource identity | `test_overlay_identity_devices_and_shared_lease`; `test_configured_gpu_override_comes_from_overlay_profile` changes selected GPUs | configurable |
| Temporary roots and disposable runtime stores | P paths/store fields rewritten under unique owned run identity | Existing root allowlists plus no-link and directory-identity checks | E/P; approved configs/cache/build/wheelhouse/data/runs roots | Dry-run removal, outside-root/credential-write refusal, junction and ownership tests | safety-bound |
| TLS/key wiring and loopback test mode | Overlay security/TLS/client fields | Generated per-service dummy keys; accepted temporary_credentials_v1/service TLS validators | P overlay contract | Real owned CPU TLS test: correct/wrong key, plaintext and port release | safety-bound |
| Offline/cloud refusal and log suppression | Overlay model_setup/policy/Gemini/listener fields; owned process stdout/stderr | Force offline/no cloud/downloads/access logs/proxy headers; no raw exception persistence | E/P smoke contract | Job cloud refusal; spawn-adapter isolation test; secret/private-material report tests | safety-bound |
| Idle/active topology observation and holder API limit | P configured devices; report outcomes | Idle host_lease/empty set; exact active IDs or incomplete; no read-only holder API | PM ruling `.tmp/b3l/prompt2.md` | Idle, missed observation, wrong-device and sample-window tests | protocol-bound |
| Preserve live ledger/evidence; delete only verified disposable trees | OwnedScratch; live retention policy | PID/handle ownership, reaped tree and no links before removal; preserve data/runs live | scripts README lifecycle contract | Foreign-child refusal, stuck-child preservation, run-deletion and junction tests | safety-bound |

### Retained-literal classification

- **configurable:** all operational values in the audit above. Their example values live in E or operator-selected P. The restart added no operational literal/default.
- **protocol-bound:** service names/start order/serve command names, route IDs and versioned endpoint/JSON/report/outcome/reason/CLI spellings; HTTP methods/statuses 200/202/400/401/404, multipart framing/media types, UTF-8, schema hash width 64, Windows CREATE_NO_WINDOW (`0x08000000`), platform adapter/socket option names and enable flag 1, POSIX signals and interpreter suffixes only inside adapters. `MAX_RESPONSE_BYTES=16777216` and the plaintext 16-byte prefix read bound parsing; ports 1024..65535 reflect the unprivileged wire range. Numeric 0/1 and indices are arithmetic, empty-state and return-code protocol values; CLI exits 0/2/3 report success/failure/incomplete. Field/count/prompt/seed/deadline maxima and minima are explicit schema admission bounds, not hidden operational defaults. The dedicated embedding challenge is fixed qualification-protocol input, not a user correction prompt or fabricated output.
- **safety-bound:** 48-byte disposable key entropy; 8-byte random run suffix and 16-byte multipart nonce; `.tmp/b3-<UTC>-<random>` identity grammar; private modes 0700/0600 (AST decimal 448/384); disposable CA/leaf validity 24 hours with one-minute clock skew; certificate algorithm P-256/SHA-256, dummy/wrong-key markers, no-links and approved-root containment; explicit loopback/host_lease/service TLS/offline/no-cloud/log-suppression constants. These enforce the assigned smoke boundary rather than choose inference quality or deployment resources.
- **artifact-bound:** no new hardcoded artifact identity. Approved artifact identities are inherited from P and their existing validators, not inferred from names.
- **test-only:** synthetic image bytes, dummy prompts/IDs/GPU snapshots, tiny timeouts, process/qualifier/network doubles, mutation anchors and copied-tree runner limits in T and `scripts/b3_launcher_mutations.py`; all are labelled CPU/test evidence.
- **defect:** none identified within this resumption's formatting, audit and evidence-lineage scope. This is implementer self-review, not an independent review verdict.

### Checks and exact command scope

Interpreter: canonical read-only `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; `TMP/TEMP/TMPDIR=<worktree>/.tmp/b3l/env`. Interpreter prefix, pip containment, disabled user site and module origin are asserted in `resumed-checks.json`. Mypy uses `MYPYPATH=<worktree>/src;<worktree>/tests/unit` for the existing `wp12_tls_material` helper; no imports are suppressed. Changed Python file list: launcher module, T and mutation runner.

| Check | Result and retained report |
|---|---|
| Restart branch/base/source and prior report verification | PASS; branch/base above; prior `1bbd3417...` source verified, stale blocked manifest identified; original `flake8.txt` records exactly the two E301 findings |
| Flake8 on three changed Python files | PASS, exit 0; `flake8-resumed.txt` |
| Ruff check / format --check, `--no-cache` on same files | PASS; `ruff-resumed.txt`, `ruff-format-resumed.txt` |
| Mypy `--platform win32` / `--platform linux` on same files | PASS, three files each; separate worktree caches; `mypy-win32-resumed.txt`, `mypy-linux-resumed.txt` |
| Serial formatting-delta regression | PASS: 1; `pytest-format-delta.txt`; exact node `T::test_success_is_boundary_only_and_all_children_reaped`, `-p no:cacheprovider --basetemp=.tmp/b3l/pytest-format-delta -q`; no sockets/models/OS signals |
| Earlier serial launcher CPU regressions | REUSED: 63 passed, 2 skipped; `pytest-final.txt`, before final Windows socket spelling change; not represented as a rerun on final bytes |
| Earlier port/platform/TLS delta tests | REUSED: 3 passed, 62 deselected; `pytest-port-delta.txt`, after socket spelling change |
| Copied-source mutants | REUSED: six killed on `df41d2b4...`; `mutations.json` and six `mutant-*.txt` logs; copied origins asserted |
| Hash/AST lineage and replay decision | PASS; `resumed-checks.json`, `environment-and-lineage.json`; reversible blanks and Windows socket spelling reconstruct both earlier hashes |
| AGENTS/CLAUDE synchronization | PASS, identical worktree bytes; parent release 0.16 read, no rules file rewritten |
| Whitespace / candidate coverage and hashes | PASS; `diff-check.json`, `candidate-manifest.json`; verification outcome in final handoff |
| Owned scratch/process cleanup | PASS; `cleanup-report.json`; measured bytes and retained PM control inputs recorded there; every validation child waited/reaped; no persistent server started in resumption |

Six mutation targets and focused tests: forced-kill / success teardown; ownership / foreign-child refusal; credential-containment / outside-owned-run write; secret-scan / report scan; device-mismatch / bounded sampler; run-deletion / dry-run cleanup. Each log is retained and checked for its expected assertion failure; none is merely an import-error kill.

During resumption, an initial spacing check caught a blank placed before the wrong stub; it was moved before `qualify`. Initial typing commands omitted `tests/unit` from MYPYPATH and failed on the existing helper import; correcting the tool environment made both platforms pass. No runtime fix, dependency change or broad test rerun was used. Final-byte lint passes were reused while resolving that typing environment.

### not_run

- Whole launcher file and full suite: `not_run` on resumption; only two blank lines changed, AST unchanged. The prior CPU suite and socket-delta tests remain cited.
- Six mutant replays and unrelated/old mutants: `not_run`; neither formatting nor the preceding socket spelling change touches a mutant target. Source reconstruction verifies the exact lineage. No new formatting mutant is meaningful.
- Historical idle topology probe replay: `not_run`; PM ruled on the finding. Its scratch helper/finalizer are deleted, its small JSON retained. It does not certify configured idle device identity.
- Native Linux ownership and POSIX symlink execution: `not_run` on this Windows host (the retained suite has the two explicit skips). Linux mypy and labelled adapter doubles are separate evidence.
- GPU discovery/inference/baseline, model loads, actual six-service cluster, live editor/embedding qualification, provider/network calls, visual quality and execution-overlap/performance: `not_run`, outside this code-only lane. No GPU or socket/network operation ran during resumption.
- Installs, independent reviews, CI, integration, commit and push: `not_run`; reviews/integration/approved live batch are PM-owned; installs/publication are prohibited here.

### Handoff

- **Current status:** REVIEWING; implementer CPU/source candidate complete and frozen, uncommitted; independent/live acceptance pending.
- **What was already done:** preserved launcher/tests/docs; fixed exactly two E301 blank-line findings; final lint/typing pass and one focused CPU regression pass; reconciled audit, prior reports and hashes; cleaned owned scratch and verified manifest coverage/hashes.
- **What the next agent must do:** verify the manifest first; PM dispatches fresh Sol 6.1 and Opus 5.5 CPU/source reviews with these audit/not_run boundaries, then handles approved integration and the final GPU batch with current profiles and explicit live/editor confirmation.
- **What must not be repeated:** accepted B3 security/CA/qualifier redesign, idle device identity claims, canonical secret access, broad suite/mutant replay, GPU/network/provider/install work or commit/push in this worktree.

## Attempt 1 preflight (historical; superseded by PM ruling and resumed completion)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R2-P6 B3 launcher, Attempt 1.
- **Responsible role:** implementer, DevOps.
- **Task difficulty and assigned model:** high-risk; requested GPT-6.1 Sol. Host does not expose independently verifiable model/effort selection for this already-running session.
- **Reasoning effort and reason:** lifecycle, credential containment and evidence boundaries require careful source inspection.
- **Preloaded skills:** equivalent config-audit and handoff-report checklists in AGENTS.md 5/13; no separate catalog entries are available.
- **Objective:** six owned standalone loopback HTTPS services, explicit keyed editor qualification, concurrent durable correction admission and verified cleanup.
- **Current status:** BLOCKED / `needs_PM`; clean branch/base verified as b3l-20261003 / 5083f0c. No runtime implementation is retained.
- **What was already done:** inspected accepted security/qualifier, profiles, serve CLIs, process owners and job API. Canonical read-only Python imports this worktree source; cryptography 50.0.1, Pydantic 2.13.5, PyYAML 6.0.3, pytest 9.1.1 available.
- **Scope and affected files:** this task plus short planning/status checkpoint; a small CPU probe and its report under `.tmp/b3l/reports`. No existing runtime module changes. The unqualified launcher prototype was removed before handoff.
- **Expected output / acceptance criteria:** task criteria above, serial CPU tests, platform typing/lint, targeted copied-source mutants and frozen manifest.
- **Constraints and security cautions:** no GPU/model/provider/install, canonical secret access, commits/pushes or bound configuration/evidence edits. Logs are suppressed rather than retaining child stderr.
- **What must not be repeated:** accepted security mode, qualifier and CA implementation; full-suite and old mutant replays.

### Configuration impact

No retained runtime settings changed. The proposed launcher settings would cover bind host, base port (six listeners plus private VLM ports), startup/readiness/request/poll/graceful/kill/port-release/job/GPU-return deadlines, concurrent/job counts, lease timeout, GPU IDs, memory-return tolerance and GPU probe timeout. Profiles would remain the tracked standalone examples. Inspection showed that the existing embedding `service-info` has no configured device/topology field. Satisfying the mandatory expected-device check at idle therefore needs a PM-authorized contract addition, or a clarified acceptance criterion for a separately scoped active embedding observation. This assignment explicitly requires stopping for a needed schema change. No such change was made.

### Detailed implementation plan

The following is an unimplemented proposal, retained for PM continuity; the schema gate below blocks it.

1. Add a module CLI to avoid changing main CLI evidence closures. Validate explicit launcher settings and create a capability-owned direct `.tmp/b3-*` run with identity/link checks.
2. Generate throwaway CA/server material and distinct keys; publish only the CA outside private material. Deep-copy standalone profiles, wire loopback clients/listeners and shared host lease, scope stores/runtime scratch to the run and validate all overlays with `load_service_settings`.
3. Reuse Windows Job atomic ownership and Linux guardian custody. Record only owned PIDs, bound startup/readiness and authenticated protected endpoint checks; public health is liveness only. Suppress process output.
4. Require separately selected/confirmed keyed editor qualification before fresh evidence acquisition. Preserve its existing verification and teardown. Admit independent allow_cloud=false envelopes concurrently and read their durable receipts; never equate admission/review with correct editing.
5. On every exit, stop/reap each owned tree, check ports, compare GPU baseline (live only), scan typed reports and delete only identity-verified own scratch. Refuse unsafe cleanup rather than following links.
6. Track CPU doubles/TLS, negative policy and lifecycle regressions, 4-8 focused copied-tree mutants with origins, lint/typing for both platforms. Complete audit/self-review and freeze candidate; no publication/live claims.

Risk: fresh run keys make keyed served evidence run-specific. Live qualification is Windows-only in the accepted qualifier; Linux cluster qualification cannot be inferred. Missing model/base/concurrency evidence must fail closed. CLI serve commands require the live project root's own environment; CPU tests use explicitly labelled doubles.

### Blocking contract finding: `needs_PM`

Required behavior 3 asks for `service-info` showing the lease mode and expected device. The embedding producer advertises mode and **currently held** GPU IDs only (`embedding_server.py:258-272`, `gpu_lease.py:281-292`). Unlike the VLM/slot producers, it has no configured-device or slot mapping. Idle unloading is mandatory under AGENTS.md 8. An unloaded embedding service on `cuda:0` and one on `cuda:3` consequently return identical `service-info`, with `held_gpu_ids: []`.

Concrete wrong results for a launcher using that readiness document:
- comparing the returned IDs to the configured selection refuses a correctly configured idle service;
- treating an empty held set as a match cannot distinguish a service configured for the wrong GPU;
- copying IDs from the overlay into the report would claim producer evidence the endpoint did not provide.

The CPU probe constructs the real managed service and ASGI endpoint with a labelled never-load backend factory and the existing host-lease snapshot. It checks two different validated managed topologies, both idle. Both respond HTTP 200 with identical documents; mode is `host_lease`, held IDs are empty, and backend calls are zero. It performs no GPU discovery, model load, real credential load, socket call or child-process launch. This is a contract observation, not live inference or B3 evidence.

PM choices (proposals, not approved requirements): authorize an additive configured-device/topology field and its consumer/hash-scope review; or clarify whether an explicitly bounded active embedding workload and observed held IDs may satisfy the requirement. Active held IDs can identify devices while leases are held, but do not expose the configured idle topology. The implementer has not expanded the workload or changed the schema to resolve this ambiguity.

Related non-blocking implementation constraints: configuration loading permits profiles only under `configs/`; `.tmp` is not an allowed cache root; external vision/SAM/embedding schemas require remote-endpoint approval even with literal-loopback URLs. These are existing contracts to preserve, not requests to redesign B3. Temporary unbound profiles were deleted and tracked profiles remain unchanged.

### Completion report

- **Work completed:** source/interface preflight, explicit configuration-impact proposal, isolated CPU contract proof and owned scratch cleanup.
- **Result and evidence at preflight:** BLOCKED / `needs_PM`; [probe report](../.tmp/b3l/reports/embedding-idle-topology.json). The scratch probe helper was deleted at resumed completion. The then-blocked manifest has since been replaced by the completed candidate manifest above.
- **Important changes and reasons:** retain no incomplete production module or success-shaped launcher; stop at the task's schema gate. No main CLI/source closure changes or bound-report invalidation.
- **Problems, risks and remaining work:** PM resolves the expected-device contract; implementation and all acceptance checks remain pending. The accepted qualifier's Windows-only live ownership remains a separate platform limitation.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Runtime operational values | None: no runtime change is retained | Existing producer contract inspected | Tracked profiles unchanged | CPU probe contrasts `cuda:0` / `cuda:3`; identical idle responses | No retained runtime literal |
| CPU probe inputs | Test-owned helper settings and host-lease policy | Existing ManagedEmbeddingSettings / ManagedEmbeddingApiSettings / GpuLeasePolicy validators | Existing embedding example used for schema parsing only; credential files never loaded | HTTP 200, empty held IDs, equal documents and zero backend calls asserted | test-only |

### Checks and not_run

| Check | Result |
|---|---|
| Branch/base and initial clean worktree | PASS: b3l-20261003 / 5083f0c6d2f0cdd630fbf8a1e6d7822b989ac32a |
| Interpreter/pip/source isolation | PASS: canonical read-only `.venv`; worktree source origin asserted; no user site or bytecode writes |
| CPU idle embedding contract | PASS: two configurations, equal 200 responses, zero backend calls; no live topology claim |
| Runtime/profile preservation | PASS: no retained source/profile changes; discarded prototype and generated overlays removed |
| Whitespace and frozen evidence | See `.tmp/b3l/reports/candidate-manifest.json`; final `git diff --check` recorded in reports |
| Launcher tests, Ruff/format/Flake8/mypy, copied-tree mutants | `not_run`: no retained launcher implementation after schema gate; prior unrelated mutants not replayed |
| Linux runtime, TLS cluster, GPU/model/provider/quality/full-suite/CI | `not_run`: outside this CPU preflight / blocked implementation |
| Commit/push | `not_run`: expressly prohibited |

Historical command: canonical Python executed the now-deleted scratch probe with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH=src`, and `TMP/TEMP/TMPDIR=.tmp/b3l/env`. No pytest process, development server or child was started during preflight. The JSON proof remains; transient helper/probe/environment scratch has been removed. Current cleanup evidence is in the resumed completion report; earlier transient credential-tree sizes were not recorded.

### Handoff

- **Current status:** BLOCKED / `needs_PM`, not a completed launcher or review-ready implementation.
- **What was already done:** verified source contracts and proved that idle embedding service-info cannot distinguish two configured GPU selections; preserved accepted runtime/profile/evidence bytes.
- **What the next agent must do:** PM resolves the expected-device criterion or authorizes the additive producer contract change, then resumes launcher implementation and all acceptance gates. Fresh Sol/Opus reviews remain PM-owned.
- **What must not be repeated:** accepted B3 security/CA/qualifier work, canonical credential access, discarded prototype promotion, unqualified topology claims, full-suite/GPU/provider runs or publication in this worktree.

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R2-P6 B3 launcher, tier 2 Attempt 2.
- **Responsible role:** implementer (DevOps), Codex; user assigned GPT-6.1 Sol; no delegation.
- **Task difficulty and assigned model:** high-risk process ownership and credentials.
- **Reasoning effort and reason:** careful failure-path analysis for interrupted cleanup and concurrent requests.
- **Preloaded skills:** AGENTS.md configuration-audit and handoff checklists; separate named skills unavailable.
- **Objective:** fix the PM deduplicated T1-T7 and cheap notes on the existing uncommitted candidate.
- **Current status:** implementing; both reviews read; reviewer probes become tracked regressions.
- **What was already done:** Attempt 1 candidate/evidence retained; accepted boundaries unchanged.
- **Scope and affected files:** launcher, CPU tests, mutation runner, launcher example, ignore rules and matching documentation; task/plan/status records.
- **Expected output:** refrozen CPU/source candidate, one-page handoff, independent delta review pending.
- **Acceptance criteria:** T1-T7 tracked tests, changed-file lean gates, one final serial suite, 4-6 changed-line mutants.
- **Constraints and security cautions:** worktree only; canonical read-only venv; explicit import origin; no user site/bytecode; no project secrets, GPU, real services/providers, installs, commit or push.
- **What must not be repeated:** old broad/reviewer probes, six old mutants and accepted security/qualifier work.

### Configuration impact

Source of truth: LauncherSettings in b3_cluster_smoke.py and scripts/b3-launcher.example.json. Add required sam_probe/editor_probe request count, width, height and deadline settings; SAM query text and editor prompt/seed/strength are explicit inputs. Synthetic source/mask geometry follows configuration. Model identity, device topology, quality and resource budgets remain authoritative in standalone profiles. Requests use existing /v1/segment and /v1/images/edits during sampling behind --confirm-live. No correction authorization/resume call, config.py, service contract, dependency or bound evidence change. Teardown uses existing graceful_seconds/kill_seconds/request_seconds; shared abort cancels queued jobs and pools shut down without waiting.

### Detailed implementation plan

1. T1/T2: retain first error; attempt forced owned-tree termination/reap after mailbox failure, interruption or leader exit. Prove tree before closing; retain scratch if unproven; preserve original run reason.
2. T3/T4: allow subsets without claiming observation; abort jobs/probes and cancel futures without executor context-manager waits; stop children promptly.
3. T5: configured bounded SAM/editor multipart probes and response validation; per-service request-active doubles; preserve correction review pauses and missed-window incomplete results.
4. T6/T7: ignore generated data/config trees; tracked regressions for wrong-key 401, retained live data/runs and unverified-launch scratch.
5. Classify cheap literals, move permission adapter check, record Opus residuals; lean gates, focused mutants, final serial suite, scratch cleanup and manifest refreeze/verification.

### Finding-to-fix and regression map

All entries below are tracked in `tests/unit/test_b3_cluster_smoke.py`; reviewer probes are superseded, not acceptance evidence for Attempt 2.

| PM finding | Fix | Tracked regression / superseded probe |
|---|---|---|
| T1 / Sol F1 | Retain first mailbox/wait error or interruption; still force owned tree, bounded wait, capture proof before close; close failures cannot replace first error | `test_mailbox_failure_forces_reap_before_linux_close` (write/wait x I/O/interruption, actual `LinuxOwnedProcess.close` method); `test_mailbox_failure_keeps_first_error_and_unproven_scratch`; Sol mailbox probe superseded |
| T2 / Opus F3 + Sol F4 | Registered Windows Job terminates regardless of leader state, polls to empty before close; Linux guardian kill/wait proof equivalent; first run reason retained; delete credentials/overlays only after proof | `test_exited_leader_live_descendant_is_escalated_and_deleted` (Windows/Linux faithful doubles, actual Windows leader-conditional kill method); updated `test_cleanup_failure_preserves_run_for_still_running_child`; Windows orphan probe superseded |
| T3 / Opus F2 + Sol F2 | Foreign IDs alone fail; exact configured set establishes observation; permitted subsets/empty preserve prior state | `test_device_exact_subset_history` (exact/subset/empty, subset-only, subset-before-exact), `test_device_foreign_id_refused_after_exact`; both subset probes superseded; matching docs corrected |
| T4 / Opus F1 | Shared Event checked before submission/between polls and embedding exchanges; failure latches abort; nonwaiting cancel_futures pool shutdown; queued work cannot issue requests | `test_abort_stops_children_promptly_and_no_queued_submission` (blocked never-terminal jobs; first stop bound < request_seconds; mismatch/interrupt), `test_embedding_abort_does_not_wait_for_probe` (failure/interrupt); teardown-delay probes superseded |
| T5 / Sol F3 | Real public SAM and Images Edit multipart probe waves inside device window, configured bounds, generated image/mask bytes, response validation; correction review remains paused | `test_planning_pause_observes_only_actual_service_requests`, `test_probe_setting_override_applied`, `test_editor_probe_quality_override_applied`, `test_probe_setting_invalid_refused`, `test_probe_remaining_timeout_clamped`; planning-only idle probe superseded. Double holds IDs per service only during its actual request |
| T6 / Opus F4 | Ignore exact generated `data/b3-*/` and `configs/b3-*/` paths | `test_generated_data_and_configs_are_ignored`; git-ignore probe superseded |
| T7 / Opus F5 | Pin all three already-correct safety guards | `test_wrong_key_accepted_is_boundary_refused`, `test_live_data_and_runs_retained`, `test_unverified_launch_preserves_scratch`; three surviving reviewer mutants superseded by tracked tests, not replayed |

### Configuration audit (Attempt 2 delta)

The complete unchanged settings inventory remains in Attempt 1. Every added field is required, with no source default. **E** = `scripts/b3-launcher.example.json`, **T** = the tracked test file, **P** = existing validated standalone profiles. Changed lifecycle and device semantics are audited here as well.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| SAM probe wave count / workers | `sam_probe.request_count` | Strict int 1..32; concurrent wave count owns worker count | E: 1; P SAM capacity remains authoritative | T `test_probe_setting_override_applied`: 2 actual POSTs; invalid count refusal | configurable |
| SAM width | `sam_probe.width` | Strict int 64..1536, multiple of 8; profile image/payload limits checked | E: 512 | Override: 80; actual PNG and metadata checked; invalid 65 refused | configurable |
| SAM height | `sam_probe.height` | Same validation and profile limits | E: 512 | Override: 96; actual PNG checked; invalid 0 refused | configurable |
| SAM total wave/request deadline | `sam_probe.deadline_seconds` | Strict finite float (0,600]; one absolute wave deadline; remaining request bound clamped | E: 180.0 | Override: 0.15; forwarded metadata/transport bounds; zero/inf refusal; deterministic clamp test | configurable |
| SAM concept | `sam_probe.prompt` | Required bounded nonempty string, max 512; SamQuery validates wire metadata | E: `object` | Override: `A blue sphere`; actual metadata checked; empty refused | configurable |
| Editor probe wave count / workers | `editor_probe.request_count` | Strict int 1..32; worker count derived from explicit per-service waves | E: 1; P editor capacity remains authoritative | Override: 2 actual POSTs; invalid count refused | configurable |
| Editor width | `editor_probe.width` | Strict int 64..1536, multiple of 8; local source min/max/pixel/multiple limits enforced | E: 512 | Override: 80; PNG/size/mask checked; invalid 65 refused | configurable |
| Editor height | `editor_probe.height` | Same validation and local/profile payload limits | E: 512 | Override: 96; PNG/size/mask checked; invalid 0 refused | configurable |
| Editor total wave/request deadline | `editor_probe.deadline_seconds` | Strict finite float (0,600]; absolute wave deadline; request bound clamped | E: 300.0 | Override: 0.15; forwarded timeout bound checked; zero/inf refused; deterministic clamp test | configurable |
| Editor instruction | `editor_probe.prompt` | Required nonempty bounded string, max 512 | E: `A red cube on a plain white background` | Override: `A blue sphere`; actual multipart text checked; empty refused | configurable |
| Editor seed | `editor_probe.seed` | Strict int 0..2147483647; endpoint extension must be advertised by profile | E: 7 | T `test_editor_probe_quality_override_applied`: 123 in actual multipart | configurable |
| Editor strength | `editor_probe.strength` | Strict finite float (0,1); declared profile extension required | E: 0.8 | Same tracked test: 0.6 in actual multipart | configurable |
| Probe model / quality / GPU topology | Existing P local model and `editor-images-edit` binding, inference fields, GPU IDs | Existing load_service_settings; no model inferred/substituted; source geometry and declared extensions cross-checked | P; no new model or device setting | Existing overlay identity test plus real-request observation test; no live inference claimed | configurable |
| Graceful failure then force/reap | Existing `graceful_seconds`, `kill_seconds`, `health_poll_seconds` | Registered handle identity; first error retained; force and bounded wait/poll before close | E / P unchanged | Actual Linux close-contract test; both descendant adapter tests; unreapable tree stays on disk | configurable deadlines; safety-bound ownership/proof |
| First run failure retained | Existing fixed Reason/report and child cleanup fields | Never replace child_crashed with cleanup_failed; snapshot tree proof before closing Job | Existing report-v1 contract | Both descendant cases and deliberate failed-cleanup test preserve crash reason | protocol-bound reason; safety-bound proof |
| Device observation history | P configured GPU IDs; existing observation window/interval | Only foreign IDs fail; exact match once; subset/empty history preserved | E/P unchanged | Three sample histories and foreign-ID regression | configurable IDs/timing; safety-bound acceptance |
| Abort/cancel lifecycle | Existing `request_seconds`, `jobs_seconds`; shared Event | Check before POST/poll; cancel queued futures without waiting; client closes in worker finally | E unchanged | Blocked correction/embedding mismatch and interruption bounds; no queued submission after abort | configurable bounds; safety-bound cancellation |
| Live runs/data retention and unverified launch | Existing owned per-run paths and proof gate | Keep live evidence; never remove scratch for unverified launch | P owned `runs/b3-*`, `data/b3-*`, `configs/b3-*` | Three T7 tracked guard tests and exact git-ignore path test | safety-bound |

### Retained literal classifications and external API evidence

- `127.0.0.1` in the private VLM HTTP listener: **protocol-bound**, existing Qwen gateway/private-child loopback contract (`qwen_service.py`), not a public deployment bind default. Public bind/ports remain configured.
- `sdxl` as the local service/registry selector: **protocol-bound**, the approved SDXL-only launcher/serve routing identity; model identity still comes from the validated profile/binding. Other model families are outside this task.
- `/v1/segment`, schema `0.1`, multipart `metadata`/`image`; `/v1/images/edits`, `image[]`/`mask`, textual `n=1`, `stream=false`, `b64_json`, `png`: **protocol-bound**. Correction (Attempt 3): Attempt 2 said these were "inspected locally"; that was inaccurate, because the wire was never run against the real producers and two defects followed (Opus review F1/F2). The contracts are now taken from the producer code and pinned by tracked tests that drive the real `SystemRuntime.request` path and the real probe into the real service apps: `editor_service.create_editor_app` (`authorize(request, bearer=True)` on `/v1/images/edits`, raw key on the other editor routes), `images_edit_endpoint.read_images_edit_upload` (text fields carry no Content-Type) and `sam3_service._read_multipart_request` (raw key, two file parts with Content-Type). See "Attempt 3 (Sonnet 5.5)". Request count, dimensions, deadlines, prompt, seed and strength are configured.
- One SAM query with `selection=one`, `max_candidates=1`: **safety-bound**, this diagnostic probe intentionally bounds returned mask fanout; it is not correction quality policy. The full editable mask covers only the launcher-generated synthetic canvas, **safety-bound** probe permission; no user source permissions are changed.
- Event abort, `wait=False`, `cancel_futures=True`, initial false proof, proof-before-close and first-error retention: **safety-bound** lifecycle/ownership invariants, never optional deployment switches.
- Probe field bounds (32 requests, 64..1536 multiple-of-8 geometry, 600 s deadline, 512-character prompt, seed int range) are **safety-bound** diagnostic resource/parser limits; operational values remain configured and also obey producer profile limits. Mask/wire construction uses **protocol-bound** offsets/status/encoding values.
- `posix` permission check moved into `restrict_file_permissions`, a platform adapter; restrictive mode `0o600` remains **safety-bound**. No shared credential write logic branches on posix now.
- CPU-double IDs, waits, synthetic provenance and copied-tree replacements: **test-only**.
- Python 3.12.10 `ThreadPoolExecutor.shutdown(self, wait=True, *, cancel_futures=False)` and installed package versions are recorded in `.tmp/b3l/reports/attempt2-checks.json`. Local SAM contracts/client response validator, multipart parser, Images Edit parser and PNG/mask helpers were inspected; no new dependency/function was assumed or installed.

### Self-review, residuals and test lineage

Self-review covers all seven PM findings, configuration rows, generated credential/path containment, public endpoint shapes, abort/ownership proof, first-error semantics, no auto-approval, conservative observation, explicit live gating, ignored live data and report scanning. Existing accepted runtime/config/profile/evidence files remain unchanged. Literal table above complements the Attempt 1 table; there is no identified unclassified changed operational value.

Other Opus notes remain residuals: lax `QualificationSettings.strength` coercion; TLS/CA readiness failures reported as startup_timeout; child environment inherits operator variables; Linux read-only cross-process lease cross-check absent; additional interrupts outside guarded cleanup remain unqualified; PM reconciles STATUS/PROJECT_CONTEXT at integration. No scope expansion for these notes.

Attempt 2 had two focused development checks (not full-suite runs). The first exposed an incorrect lookup in the probe wire binding; the second exposed floating-point remaining-time overshoot on this Windows monotonic clock. Both were fixed. The eight timeout-bound assertions remain strict; a deterministic coarse-clock clamp regression was added. Only affected code was changed; the full tracked launcher file is run once at the end.

Six new copied-tree mutants target changed T1-T5 lines only, serially (one worker), with package/module import origins asserted and focused tests. Five were immediately classified killed; the mailbox mutant also failed all four intended kills==1 assertions, but its log used pytest `E assert` rendering. Runner classification was corrected from that retained log without replay. The original six mutants and reviewer survivors are `not_run`: narrower new mutants cover changed targets and T7 tracked regressions supersede the three reviewer mutations. No broad regression replay occurred.

### Completion report (Attempt 2)

- **Work completed:** all PM T1-T7 fixes and cheap notes, tracked regressions, full delta configuration audit, matched device/probe documentation, six changed-line mutants, lean gates and the one final serial launcher suite.
- **Result and evidence:** implementer CPU/source candidate is READY for independent delta review; not integrated or live-qualified. Branch `b3l-20261003`, unchanged base/HEAD `5083f0c6d2f0cdd630fbf8a1e6d7822b989ac32a`; no commit/push. Final launcher SHA-256 `15a128465d2de95c173bc5f199ba50e077fef7a2e9b4b255da2cf4f9153db59b` matches mutation and final-suite evidence.
- **Important changes and reasons:** graceful-delivery faults no longer bypass forced cleanup; orphan descendants receive whole-tree escalation; original failures survive cleanup; exact-once device observation allows valid subsets; prompt abort cancels queued work; actual SAM/editor probes replace unexercised service activity without auto-approval.
- **Problems, risks and remaining work:** the Opus residuals above remain recorded, not silently resolved. CPU doubles/native tiny ownership/TLS do not qualify GPU inference, external providers, image quality or deployment. Independent delta reviewers and PM own acceptance/integration/live execution.

| Check | Result | Retained report |
|---|---|---|
| Ruff, Ruff format --check, flake8; changed 3 Python files | PASS | `attempt2-ruff.txt`, `attempt2-ruff-format.txt`, `attempt2-flake8.txt` |
| mypy --platform win32 and linux; changed 3 Python files | PASS / both report no issues | `attempt2-mypy-win32.txt`, `attempt2-mypy-linux.txt`, `attempt2-checks.json` |
| Whole tracked launcher file, serial, exactly once at end | 109 passed, 2 skipped; exit 0 | `attempt2-pytest-final.txt`, `attempt2-pytest-final.json` |
| Targeted T1-T5 copied-tree mutations, serial | 6/6 killed by expected assertions; origins asserted; mailbox classification corrected from log without replay | `attempt2-mutations.json`, six `mutant-a2-*.txt` logs |
| Development delta checks | Failures superseded by final passing suite; lookup/clamp repairs recorded above | `attempt2-targeted.txt` is historical failed development output only |
| Import/interpreter/API versions | Canonical read-only .venv, worktree src; copied origins asserted; no user site/bytecode | `attempt2-checks.json`; mutation/final-suite JSON |
| Diff and AGENTS/CLAUDE synchronization | git diff --check PASS; both instruction files unchanged and byte-identical | Final manifest/integrity record |

### not_run (Attempt 2)

- Native Linux process ownership and POSIX symlink probe: unavailable on Windows (2 explicit skips). Linux typing and faithful Linux adapter doubles are separate passing evidence.
- GPU discovery/model loads/inference, six real services, actual SAM/editor/embedding or keyed qualification, GPU baseline, providers, image quality, execution overlap/performance and cloud: forbidden; not_run.
- Full repository suite, CI and independent Attempt 2 delta reviews: not_run; outside implementer lane, PM-owned.
- Old six mutants and three reviewer survivors: not_run for economical reasons recorded above; no broad/probe replays. Accepted security/CA/qualifier redesign and bound profile/report edits: not_run/out of scope.
- Installs, publication, commit and push: not_run/prohibited. All changes stay uncommitted.

### Handoff

- **Current status:** REVIEWING / ready for independent Attempt 2 CPU/source delta review, with T1-T7 fixed and tracked. No live acceptance claim.
- **What was already done:** lean gates and final serial 109-pass suite; six killed focused mutants; full required-setting audit and literal classifications; docs corrected; generated-tree ignore guards pinned. Own scratch cleanup and manifest verification follow below.
- **What the next agent must do:** verify the refrozen manifest, review only T1-T7/changed-line regressions and audit rows, then return a scoped verdict. PM decides integration and the later explicitly confirmed GPU batch; retain Opus residuals as residuals.
- **What must not be repeated:** accepted B3 security/CA/qualifier work, reviewer probes now tracked/superseded, old/surviving mutant replays, broad suites or unauthorized GPU/services/providers/installs; no credential inspection, auto-approval of correction plans, silent observation success, commit or push.

### Final cleanup and freeze

Own `.tmp/b3l/attempt2` removed after absolute containment/no-link preflight: **367,173,258 file bytes (350.16 MiB), 1,281 files** reclaimed, including pytest trees, diagnostics/helpers, generated dummy credentials and per-run tool caches. Mutant copies were already deleted by their runner (additional bytes not measured). Only cited reports remain from this attempt. Preexisting PM prompt/control/log files were not this attempt's scratch and remain untouched. All command/test subprocesses returned; the native owned-child test verifies reaping; no persistent server or worker remains from this attempt. See `attempt2-cleanup.json`.

The manifest is refrozen after this record and the STATUS/PROJECT_CONTEXT updates. It includes every changed/new Git candidate file plus retained reports, excluding itself and the post-freeze verification record to avoid a hash cycle. Verification reads each entry independently, checks current branch/base and complete candidate coverage; `attempt2-manifest-verification.json` records the result. No further source/doc mutation follows freeze.

## Attempt 3 (Sonnet 5.5)

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R2-P6 B3 launcher, tier 2 Attempt 3.
- **Responsible role:** implementer (DevOps), Claude Sonnet 5.5 (`claude-sonnet-5-5`), delegated by the PM; GPT-6.1 Sol used attempts 1-2. Reviews of this attempt are PM-owned.
- **Reasoning effort and reason:** the effort setting of the host session is not independently verifiable from inside the task. The work needed careful reading of three producer wire contracts and a lifecycle ordering fix.
- **Preloaded skills:** `config-audit` and `handoff-report` (loaded for this task).
- **Objective:** fix the PM-triaged U1, U2 and U3 plus the record correction on the existing uncommitted candidate (base `5083f0c`). Everything else in B3 is verified and was not redesigned.
- **Scope and affected files:** `src/image_correction/b3_cluster_smoke.py`, `tests/unit/test_b3_cluster_smoke.py`, `scripts/b3_launcher_mutations.py` (Attempt 3 mutant set), this task file.
- **Constraints and security cautions:** worktree only; canonical read-only `.venv`; `PYTHONPATH=<worktree>/src`, user site and bytecode off; no project `.secrets/`, GPU, real services, providers, installs, commit or push. Tests use only generated dummy credentials, in-process ASGI apps with labelled fakes and no sockets.
- **What must not be repeated:** accepted B3 security/CA/qualifier work, Attempt 2 mutants and reviewer probes (now tracked tests or superseded).

### Configuration impact

None of the launcher settings changes: no field is added, removed or re-validated, and `scripts/b3-launcher.example.json`, the standalone profiles and `config.py` are untouched. The U3 monitor reuses existing `health_poll_seconds`, `jobs_seconds` and `sam_probe`/`editor_probe.deadline_seconds`; U1 and U2 are protocol-bound wire fixes with no operator choice. The Configuration audit below therefore lists behaviours, not new settings.

### Finding-to-fix and regression map

| PM finding | Fix | Tracked regression (all in `tests/unit/test_b3_cluster_smoke.py`) |
|---|---|---|
| U1 / Opus F1 (P2): editor `/v1/images/edits` requires `Bearer <key>`, the launcher sent the raw key | New `authorization_value(service, path, token)`; `BEARER_ROUTES = {("editor", IMAGES_EDIT_PATH)}`, `RAW_KEY_SERVICES = {sam3, editor}` keep the raw key on every other SAM and editor route; `SystemRuntime.request` uses it | `test_authorization_scheme_follows_the_producer_route` (9 service/path pairs); `test_editor_probe_is_accepted_by_the_real_images_edit_route` drives the real `SystemRuntime.request` and `run_service_probe` into the real `create_editor_app` through an in-process ASGI forwarder (labelled fake backend, real boundary transport, no socket, no model, no GPU), asserts the raw key gets 401 and the probe reaches the backend with the configured prompt, seed, strength and a native mask |
| U2 / Opus F2 (P2): text parts carried `Content-Type: text/plain`, refused by the real parser | `probe_multipart` writes a Content-Type only for parts with a media type; text parts pass `None`; Images Edit path uses `IMAGES_EDIT_PATH` | `test_probe_multipart_text_parts_carry_no_content_type` (wire shape, real `read_images_edit_upload` accepts the body and rejects a typed text part with `invalid_text_part`); the double now uses the real parser `images_edit_parts` instead of `email.parser` for the editor; the real-route test above reaches request building. SAM check: `test_sam_probe_is_accepted_by_the_real_segment_route` runs the same real path into the real `create_sam3_app` (labelled adapter) and the batch is processed |
| U3 / Sol F1 (P2): after sampling, an earlier SAM future blocked the surfacing of a later failure; first stop took 0.437 s against 0.05 s | `exercise` now monitors all outstanding probe and job futures together after the sampling window: it raises the retained `worker_error` first, the shared abort Event wakes the bounded wait (`abort.wait(min(health_poll_seconds, remaining))`), and wave/job deadlines map to `probe_refused` / `jobs_timeout` only when no earlier worker error exists | `test_late_worker_failure_starts_teardown_promptly[editor_probe]` and `[job]` (earlier request blocked, later worker fails after the window, first stop within `request_seconds` of the failure, reason kept, scratch removed); `test_stuck_probe_is_refused_at_its_wave_deadline` pins the deadline mapping; `test_sampling_window_and_interval_change_sample_count` double updated so futures complete when the fake clock reaches the window |
| Record fix | Row in the Attempt 2 literal classification corrected (see above) | n/a |

Other Attempt 2 reviewer residuals are unchanged. One new residual: after the sampling window the monitor does not re-poll `child.process.poll()`; a child crash in that window is still detected by teardown or the next request, as before (not a regression; Sol and Opus did not report it).

### Configuration audit (Attempt 3 delta)

No operational setting changed. Rows are for changed behaviour. **T** = the tracked test file.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Credential header scheme per route | none (producer wire contract) | `authorization_value` over `RAW_KEY_SERVICES` and `BEARER_ROUTES` | n/a | T scheme table (9 pairs) and real editor and SAM route tests | protocol-bound |
| Text-part Content-Type absent in the Images Edit probe | none (producer parser contract) | `probe_multipart` media `None` | n/a | T multipart test with the real parser, mutant a3-text-part-content-type | protocol-bound |
| Images Edit route path `IMAGES_EDIT_PATH` | none (imported constant) | shared with the producer | n/a | T real-route test | protocol-bound |
| Post-window wait cadence and bounds | existing `health_poll_seconds`, `jobs_seconds`, `sam_probe.deadline_seconds`, `editor_probe.deadline_seconds` | existing validators unchanged | example JSON unchanged | T late-failure tests (non-default 0.8 s probe deadlines, 1.0 s jobs, 0.3 s request); T stuck-probe test (0.15 s deadline); existing deadline override test | configurable |
| Abort wakeup of the monitor | shared Event (no setting) | first error retained | n/a | T late-failure tests, mutant a3-late-failure-ignored | safety-bound |

Literal scan of the runtime diff: new strings are the route and service-name constants above (protocol-bound) and `"probe_refused"`/`"jobs_timeout"` Reason spellings (protocol-bound, existing). No unclassified literal; no defect.

### Self-review

Checked against the single-pass dimensions: correctness (three producer contracts read in code: `editor_service.create_editor_app`, `images_edit_endpoint.read_images_edit_upload`, `sam3_service._read_multipart_request`; the real-route tests failed under the matching mutants), edge paths (error precedence: the first worker error is raised before any timeout remapping; no future is cancelled before the final shutdown), security (tests use generated dummy credentials only; the real boundary transport still scans responses; nothing is persisted), lifecycle (non-waiting pool shutdown unchanged; teardown starts within the bound), configuration (no setting added or changed), tests and docs (docs unchanged, by the docs-once rule; code comments are current). The mutation runner copies the whole `tests/` tree because the real-route tests import sibling test helpers dynamically (`importlib`, because those modules are untyped and would otherwise be pulled into this file's strict type check).

### Checks

Environment: canonical read-only `.venv` (Python 3.12.10), `PYTHONPATH=<worktree>/src` (origin asserted), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `<worktree>/.tmp/b3l/a3/env`, pytest `-p no:cacheprovider` with unique basetemps, `MYPYPATH=<worktree>/src;<worktree>/tests/unit`.

| Check | Result | Report |
|---|---|---|
| ruff format --check, ruff check, flake8 on the 3 changed Python files | PASS | `attempt3-checks.json` |
| mypy `--platform win32` and `--platform linux`, same 3 files | PASS, no issues, separate caches | `attempt3-checks.json` |
| Whole `test_b3_cluster_smoke.py`, serial, once, at the end | 124 passed, 2 skipped (POSIX symlink; native Linux), exit 0 | `attempt3-pytest-final.txt` |
| Copied-tree mutants (5, serial, origin asserted, focused tests) | 5/5 killed by assertion | `attempt3-mutations.json`, five `mutant-a3-*.txt` |
| Cleanup | own scratch removed (below) | `attempt3-cleanup.json` |

Mutants: `a3-editor-route-raw-key` (U1, killed by the scheme table and the real editor route), `a3-sam-bearer-key` (U1 scope guard, killed by the scheme table and the real SAM route), `a3-text-part-content-type` (U2, killed by the wire test and the real editor route), `a3-late-failure-ignored` (U3, killed in both parametrizations), `a3-probe-deadline-ignored` (U3 deadline mapping, killed by the stuck-probe test). Development note: the first typing run failed because importing the untyped sibling test modules statically dragged them into mypy; they are now loaded with `importlib`, no `type: ignore` or import suppression.

### not_run (Attempt 3)

- Native Linux process ownership and POSIX symlink probe (Windows host); Linux typing and the labelled adapter doubles stand as before.
- GPU discovery, model loads, inference, the six real services, real SAM/editor/embedding exchanges, the keyed qualifier, providers, network beyond in-process: forbidden, `not_run`. The new route tests are in-process unit/mock_contract evidence against the real request parsers and handlers with labelled fake backends, not live inference.
- Attempt 2 mutants and reviewer probes: `not_run` (target lines unchanged or superseded by tracked tests). Full repository suite, CI, independent Attempt 3 delta reviews, integration, commit and push: `not_run`, PM-owned.

### Completion report (Attempt 3)

- **Work completed:** U1, U2, U3 and the record correction, each with tracked regressions; mutation runner repointed to the Attempt 3 mutant set.
- **Result and evidence:** CPU/source candidate READY for the PM's delta review, not integrated or live-qualified. Base and HEAD unchanged at `5083f0c6d2f0cdd630fbf8a1e6d7822b989ac32a`; nothing committed or pushed. Final hashes are in `attempt3-checks.json` and the refrozen manifest.
- **Important changes and reasons:** the launcher now presents the credential in the scheme each real producer accepts, sends text multipart parts as the real Images Edit parser requires, and surfaces a late worker failure at once instead of waiting behind an earlier request. The earlier doubles hid U1 and U2 (they replaced `SystemRuntime.request` and used a lenient MIME parser); the new tests close that gap for the editor and SAM probes.
- **Problems, risks and remaining work:** the correction, embedding, VLM and knowledge routes still rely on the Bearer default and are exercised against the real services only in the final GPU batch (no in-process contract test was in scope). Opus residuals from Attempt 2 are unchanged. `DeprecationWarning` from the installed starlette `TestClient` (anyio alias) appears once and does not fail the suite.

### Handoff (Attempt 3)

- **Current status:** REVIEWING; ready for the PM's delta review of U1-U3.
- **What was already done:** the three fixes and their tracked regressions, lint/format/typing on both platforms, one serial 124-pass suite, five killed mutants, own scratch removed (350.8 MiB, 1,308 files), manifest refrozen and verified.
- **What the next agent must do:** verify the manifest; review only the U1-U3 delta and the new tests; PM decides integration and the confirmed live batch.
- **What must not be repeated:** the Attempt 2 and Attempt 3 mutants and the reviewer probes of this round (tracked tests now); broad suites; any GPU, provider or credential access.
