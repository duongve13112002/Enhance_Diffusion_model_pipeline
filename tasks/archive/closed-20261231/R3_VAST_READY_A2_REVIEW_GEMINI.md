> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-READY Attempt a2 Delta Review Report

## Opened files

1. `notes/R3_VAST_READY_A1_REVIEW_CLAUDE.md` (a1 review findings by Claude Sonnet 5.5)
2. `notes/R3_VAST_READY_A1_REVIEW_GEMINI.md` (a1 review findings by Gemini)
3. `notes/R3_VAST_READY_TASK.md` (Attempt a2 section: fix list, audit rows, research table, mutants, handoff)
4. `src/a2-scripts-configs.diff` (Delta for bash scripts and host profiles)
5. `src/a2-src.diff` (Delta for Python codebase, host helper, and prompt contracts)
6. `src/a2-tests.diff` (Delta for unit, lifecycle, and contract test suites)

---

## Verdict

**FAIL**

### Summary of Verdict
While Attempt a2 comprehensively resolved almost all findings from Attempt a1 across both Claude (F1–F14) and Gemini (D1–D6) reviews—implementing robust bash lifecycle controls, strict errexit scoping, commit/profile marker hashing, token delivery via SSH stdin, loopback binding verification, PID-aware health checks, and Python 3.10 compatibility—it failed to address finding **D7** (P2 severity). 

Finding D7 was explicitly accepted during PM triage on 2026-10-09, but was omitted from the a2 fix list. Specifically, `run_plan.sh` hardcodes default `PHASE="plan"` and unconditionally passes `--phase plan` to the underlying CLI runner. In `select_steps`, filtering is applied conjunctively on both phase and step ID without flag precedence. Consequently, running `run_plan.sh --only <id>` for any step outside the `plan` phase (such as `serve-sglang`, `serve-vllm-flux`, `serve-vllm-qwen`, or any bootstrap step) selects exactly 0 steps and exits silently without executing the requested step. This directly breaks the operational handoff instruction documented in `notes/R3_VAST_READY_TASK.md:321` ("rerun a step with --only <id>").

---

## Findings table

| ID | Sev | Location | Concrete Input | Observed vs Expected | Bug Class & Minimal Fix |
|---|---|---|---|---|---|
| D7 | P2 | `scripts/vast/run_plan.sh:16,49` (`src/a2-scripts-configs.diff:1609,1649`); `src/image_correction/vast_host.py:1579` (`src/a2-src.diff:1579`) | `bash scripts/vast/run_plan.sh --only serve-sglang` | **Observed:** `run_plan.sh` forwards `--phase plan --only serve-sglang`. In `select_steps`, `step.phase == "plan"` fails for `serve-sglang` (which has phase `"serve"`). Exactly 0 steps are selected, and the runner terminates with 0 steps executed.<br>**Expected:** The specified step `serve-sglang` is selected and executed, either because `--only` takes precedence over the default phase or because the phase filter is bypassed when `--only` is specified. | **Bug class:** Flag precedence / command option interaction defect.<br>**Reasoned full code path:**<br>1. `scripts/vast/run_plan.sh:16` sets `PHASE="plan"`.<br>2. When `--only <id>` is provided without `--phase`, `ONLY_ARGS` captures `--only <id>`, but `PHASE` remains `"plan"`.<br>3. `scripts/vast/run_plan.sh:49` constructs `RUN_ARGS=(run-plan --project-root "${ROOT}" --host-profile "${HOST_PROFILE}" --phase "${PHASE}" ...)`.<br>4. Execution invokes `image_correction.vast_host run-plan ... --phase plan --only <id>`.<br>5. `vast_host.py:1579` calls `select_steps(profile, phase=args.phase, only=args.only or ())`.<br>6. In `select_steps`, every step is evaluated against `if phase is not None and step.phase != phase: continue`. Because any step in phase `"serve"` or `"bootstrap"` does not match `"plan"`, it is discarded.<br>7. `select_steps` returns an empty sequence, and `run_plan` executes 0 steps.<br>**Minimal fix:**<br>In `src/image_correction/vast_host.py:1232` (`select_steps`), bypass the phase filter when `only` is populated:<br>`if only: phase = None`<br>Alternatively, in `scripts/vast/run_plan.sh:49`, omit `--phase "${PHASE}"` when `${#ONLY_ARGS[@]} -gt 0` unless `--phase` was explicitly passed by the caller. |

---

## Notes

### 1. a1 Finding Status Review (Class-by-Class)

Every finding from Claude and Gemini a1 reviews was evaluated:

* **F1 (errexit in bash functions) [FIXED]:** In `common.sh:1348`, `run_step` runs `set +e; ( set -euo pipefail; "${fn}" ); STEP_CODE=$?; set -e`. `run_step` is called as a plain statement in all scripts and never inside an `if`, `||`, or `&&` conditional. A failing step exits the subshell, sets `STEP_CODE`, records failure, and prevents marker creation. Verified by `test_vast_kit_lifecycle.py:test_a_failing_command_stops_the_step_and_leaves_no_marker`.
* **F2 / D1 (Python 3.10 `datetime.UTC` crash) [FIXED]:** `vast_host.py:594` defines `UTC = timezone.utc`. `test_vast_host_runtime.py:test_helper_sources_use_no_python_311_plus_names` validates AST of helper files against post-3.10 stdlib names. Preflight floor is set to `(3, 10)`.
* **F3 (Package not installed before profile step) [FIXED]:** `bootstrap.sh:926` installs `pip install --no-build-isolation --no-deps -e .` with an explicit import-origin assertion in `step_deps` prior to `step_profile`.
* **F4 (Hugging Face token file exposure on disk) [FIXED]:** Token is transferred strictly through SSH stdin (`make_bundle.sh:1581`, `unpack_bundle.sh:2537`) directly to `vast_host store-token`, writing directly to the private token file under the project secrets directory with file mode 0600 and directory mode 0700. Token is never copied via `scp`, never logged, and never placed on a command line.
* **F5 / F14 (Process group cleanup traps & signal handling) [FIXED]:** `serve_common.sh:1803` installs idempotent `trap lc_cleanup EXIT INT TERM`. `lc_cleanup` stops process groups using SIGTERM, waits the configured grace period, issues SIGKILL if stubborn, removes PID files, and redacts service keys from logs.
* **F6a / D5 (Loopback binding fail-open & authentication enforcement) [FIXED]:** SGLang is deployed behind a dedicated Python loopback reverse proxy (`make_key_proxy`) binding to 127.0.0.1, with the upstream server bound to 127.0.0.1. vLLM passes its key via `VLLM_API_KEY` in environment variables. `verify-bind` inspects `/proc/net/tcp` to ensure all server ports and all open process group sockets are bound exclusively to loopback addresses. `check-auth` executes active probes verifying that unauthenticated/wrong-key requests yield 401/403 and authenticated requests yield 200.
* **F6b (Uncited flags & blind health polling) [FIXED]:** Flags are cited in script headers and validated against runtime help via `help_requires`. `wait_for_http_ok` takes `pid` and terminates immediately with `process_exited` if the process dies.
* **F7 / R-210 (Plan duration & missing deadline guards) [FIXED]:** Configured 360-minute rental session (`session.deadline_minutes`), `--session-start` marker, `--cut N`, and `DeadlineGuard` checking whether remaining time accommodates each step's estimate before execution.
* **F8 (R3-E2E generation pass) [ADDRESSED]:** Disclosed truthfully in handoff as `not_run`.
* **F9 (Missing lifecycle tests) [FIXED]:** Implemented comprehensive lifecycle test suite in `tests/unit/test_vast_kit_lifecycle.py`.
* **F10 (Unbounded JSON depth) [FIXED]:** `vast_host.py` routes all JSON parsing through `_loads_guarded` with nesting depth ceiling `MAX_JSON_DEPTH = 64`. Registered in `tests/fixtures/r3_depth_inventory.json`.
* **F11 (Runtime record missing digests) [FIXED]:** `vast-runtime-record-v2` records `model_manifest_sha256`, `model_repository`, `model_revision`, `model_files_digest_sha256`, and verification reports.
* **F12 (Unclassified literals) [FIXED]:** Converted literals into validated config fields (`gpu.min_reported_fraction`, `vram.terminate_grace_seconds`, etc.) and classified constants.
* **F13 (Driver & commit binding) [FIXED]:** Pinned driver floor `580.65.06`, added `find_tool_dir` searching `host.cuda_bin_dirs`, bound completion markers to commit hash and profile digest, and added `--expect-commit` check in `unpack_bundle.sh`.
* **D2 (Missing pip on fresh image) [FIXED]:** `bootstrap.sh:837` downloads standalone `uv` release binary and validates sha256 checksum `23bf5552...` before use.
* **D3 (Missing python3-venv on Ubuntu 24.04) [FIXED]:** `prereqs` installs `host.apt_packages` (including `python3-venv`) when `host.allow_apt_install` is true.
* **D4 (Absent HF token causes exit 4/1) [FIXED]:** Missing token triggers exit 3 (`not_run`), handled non-fatally for soft steps in `bootstrap.sh`.
* **D6 (`bootstrap.sh --only venv` string sentinel) [FIXED]:** `python312_path` verifies file existence and executable bit, terminating cleanly with an explanatory error if absent.
* **D7 (`run_plan.sh --only` phase mismatch) [NOT FIXED]:** See Findings table above.

### 2. Implementation Residuals & Scope Truthfulness

* **SGLang Qwen Edit Contract:** Implemented `qwen21-raw-template-rope-sglang-v1` derived from SGLang v0.5.21 (`condition_dimensions_for_area` with area-based condition sizing and null scalar). The allowlist in `require_supported_qwen_prompt_mapping` permits exactly two triples. Handled truthfully: the example profile in `configs/external-sglang-qwen-image-2-1.example.yaml` retains an all-zero placeholder capability evidence hash, ensuring composition fails closed until live qualification occurs.
* **Qwen-Image-2.1 Turbo Variant (Decision 223):** Recorded in both host profiles with `enabled: false`, `manifest: null`, `revision: null`, `sha256: null`, and `runtime_support: {"weellm": "unverified", "sglang": "unsupported", "vllm_omni": "unsupported"}`. Complete pin and a supported runtime are enforced before enabling.
* **vLLM-Omni Qwen Variant (R-215):** Pinned to unmerged pull request head `d9bb1c9158a6e5769f7c742e305d1796e07b9272` (PR #7759). Recorded truthfully as unreleased and dev-only. GGUF format for Qwen is rejected because `vllm-gguf-plugin` lacks an adapter for Qwen-Image-2.1.
* **Platform Independence:** Platform ownership for Images Edit qualification in `images_edit_qualification.py` accepts both Windows Job and Linux subreaper (`LinuxOwnedProcess`) with lease custody. Shared code remains platform-neutral.

---

## Coverage table

| Req # | Requirement Area | Status | Evidence / Analysis |
|---|---|---|---|
| 1 | Every a1 finding fixed as a class | **PARTIAL** | F1–F14 and D1–D6 are fixed as complete classes with associated unit/contract tests. Finding D7 was accepted in PM triage but omitted from the a2 fix list and remains unfixed in `run_plan.sh` and `select_steps`. |
| 2 | Bash lifecycle & secrets hygiene | **PASS** | `common.sh` sets `set -euo pipefail`. `run_step` isolates step execution in subshells outside conditional contexts; failing commands suppress marker creation. Completion markers bind `commit=<sha> profile=<digest>`. Traps on EXIT, INT, TERM execute idempotent cleanup (`lc_cleanup`). Tokens arrive via SSH stdin to private files with mode 0600 (directory 0700). Runtime keys are passed via environment (`VLLM_API_KEY`) or loopback proxy; no secrets appear on command lines, in `ps` output, or in logs (redaction verified). |
| 3 | Loopback binding, key checks & VRAM cap | **PASS** | SGLang runs behind `make_key_proxy` (127.0.0.1); vLLM uses `VLLM_API_KEY`. `verify-bind` inspects `/proc/net/tcp` ensuring all listener ports and process group socket inodes are loopback-only. `check-auth` asserts 401/403 without key/with bad key and 200 with valid key. Silent `0.90` memory fallback removed; VRAM watcher enforces cap with SIGTERM, grace period, and SIGKILL. |
| 4 | Placeholder substitution & Python 3.10 | **PASS** | `_PLACEHOLDER_PATTERN` updated to `\{([a-z][a-z0-9_]*)\}`, successfully resolving placeholders with digits (`{reference_image_0}`, `{sam3_fixture_dir}`). Python 3.10 compatibility verified via AST scanner denylist (`test_helper_sources_use_no_python_311_plus_names`) and `UTC = timezone.utc`. |
| 5 | SGLang edit contract & Turbo variant truthfulness | **PASS** | SGLang prompt contract (`qwen21-raw-template-rope-sglang-v1`) accurately models SGLang v0.5.21 output-area sizing (`condition_dimensions_for_area`). Turbo variant is disabled by default with null pin fields and verified verdicts (`unverified`/`unsupported`). No pins invented. |
| 6 | Tests, config audit & platform neutrality | **PASS** | 750 unit/lifecycle/contract tests executed with real assertions (including Hypothesis property tests and mutant testing). Configuration audit rows and literal classes are complete. Platform-specific process logic is cleanly abstracted behind platform guards (`sys.platform == "linux"` vs `"win32"`). |

---

## not_run

Static review was conducted from diffs and repository notes on Windows CPU without live Linux or GPU execution. The following items could not be executed or verified dynamically:

1. **Live Linux OS and GPU Execution:** `preflight` on real Vast.ai host, `nvidia-smi` queries, CUDA 13.0 compilation of llama.cpp b10883, and real PyTorch sm_89/sm_120 kernel execution.
2. **Network Downloads & Builds:** Live fetching of Hugging Face weights (Qwen3.8-27B, SAM 3, FLUX.2, SDXL), uv binary archive, SGLang wheels, or vLLM-Omni PR #7759 source clone.
3. **Live Process Group Management:** Execution of `setsid`, `killpg`, or Linux subreaper lifecycle (`test_stop_group_terminates_then_kills_a_stubborn_group` was skipped on Windows).
4. **Live Serving & Inference:** Live serving of SGLang Diffusion and vLLM-Omni, live generation and edit HTTP probes, and VRAM watcher under physical hardware memory pressure.
5. **Live Images Edit Qualification:** Ported Linux runner was verified using test doubles; live qualification against a serving endpoint was not executed.
6. **Pre-existing Repository Failures:** Known scanner-parser capability inventory discrepancies in `automatic_review.py`, `b3_cluster_smoke.py`, and `wp8_live_io.py` originating in the base branch were not investigated.

## PM triage (2026-10-10)
- D7 (P2) accepted: it was triaged in a1 but omitted from the a2 brief (PM brief omission). Fixed by the PM: run-plan --phase defaults to plan only without --only; an --only id outside an explicit phase is refused (select_steps); run_plan.sh passes --phase only when given. Test in test_vast_host.py; 343 vast tests pass. Needs one fresh delta reviewer.
