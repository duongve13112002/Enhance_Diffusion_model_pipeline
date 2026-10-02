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
