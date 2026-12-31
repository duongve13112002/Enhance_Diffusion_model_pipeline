> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review of R3-VAST-READY Attempt a1

Files opened: notes/requirements-217-218.md, notes/brief.md (task brief), notes/handoff.md (implementer handoff with open questions), notes/N079.md (research and inventory note), src/scripts-configs.diff (bash scripts and host profiles), src/python-src.diff (Python changes incl. vast_host.py and the VLM identity registry), src/tests.diff.

## 1. Verdict: FAIL
The kit cannot bootstrap a fresh Vast.ai host by scripts alone without manual host intervention. Python 3.10 crashes at preflight import, base Ubuntu 24.04 lacks venv packages, apt dependencies are unhandled, fail-open logic exposes runtime ports if `--host` flag check fails, and an absent HF token causes exit 4 failures.

## 2. Fresh-Host Failure Modes (`bootstrap.sh`)
| Step / Feature | Fresh Ubuntu 22.04 / 24.04 Status | Evidence / Hunk | Failure Mode & Impact |
|---|---|---|---|
| `preflight` | FAIL on 22.04 (3.10); PASS on 24.04 (3.12) | `python-src.diff:189` | `from datetime import UTC` crashes Python 3.10 with `ImportError`. Preflight fails immediately. |
| APT packages | FAIL on standard base images | `scripts-configs.diff:25-38` | No `apt` install logic. Missing `gcc`, `g++`, `make`, `curl` causes preflight refusal. |
| `python` | FAIL on 22.04; PASS on 24.04 | `scripts-configs.diff:469` | Assumes `python3 -m pip` exists; base Ubuntu lacks pip. On 24.04, PEP 668 blocks pip. |
| `venv` | FAIL on standard 24.04 | `scripts-configs.diff:495` | `python3.12 -m venv` fails without `python3.12-venv` apt package (missing ensurepip). |
| CUDA toolkit | PASS only on `devel` images | `scripts-configs.diff:817` | No CUDA toolkit install; base runtime images lack `nvcc`. Preflight fails closed. |
| `nvidia-smi` | PASS | `python-src.diff:240-255` | Strict CSV parser; validates 6 fields, numeric memory/indexes, and driver version format. |
| Dropped SSH | PASS (in tmux) | `scripts-configs.diff:840` | Resumable via `.tmp/vast/state/*.done`. Interrupted steps do not write marker. |
| `--only` / `--skip` | PARTIAL / DEFECT | `scripts-configs.diff:483,686` | `--only venv` uses `<python3.12>` string. Background download failures trigger exit 4. |

## 3. Artifact Identity
| Artifact | Repo @ Revision | Files & Size | SHA256 Pinned | Verified Before Use | Substitutable? |
|---|---|---|---|---|---|
| VLM weights/proj | `unsloth/Qwen3.8-27B-GGUF`@`4ca72078` | 2 files (10.76 GB) | `fd4730dd...`, `cbb841a9...` | Yes (`model_artifacts.py:70`) | No (registry locked) |
| llama.cpp | `ggml-org/llama.cpp`@`b10883` (`91f6a6cf`) | Source build (~1 GB) | Tag commit pinned | Yes (`common.sh` build) | No |
| SAM 3 | `facebook/sam3`@`3c879f39` | 10 files (3.45 GB) | LFS manifest hashes | Yes (`ArtifactBootstrapper`) | No (token gated) |
| FLUX.2 Klein | 3 repos (BFL, Unsloth) pinned | 14 files + 2 GGUF (5.67 GB) | Manifest hashes | Yes (`acquire_flux`) | No |
| Qwen-Image-2.1 | `abenzerps/...` & `Qwen/...` pinned | 3 files + meta (15.3 GB) | Manifest hashes | Yes (`qwen21-bootstrap`) | No (3rd party GGUF) |
| SGLang / vLLM | Diffusers snapshots (Qwen, FLUX) | 43 files (49.1 GB) | LFS hashes in JSON | Yes (`acquire-manifest`) | No |
| Wheel deps | `pysqlite3` 0.6.1 wheel | 1 wheel | `0665dae7...` | Yes (`bootstrap.sh:527`) | No |
| PyTorch / uv | `torch` 2.14, `uv` 0.12.19, cmake, ninja | Wheels from index | Version pinned | No wheel sha256 (pip check) | Version-locked only |

## 4. Lifecycle & Runtime Management
| Requirement | Status | Evidence / Hunk | Evaluation |
|---|---|---|---|
| Loopback binding | WARN (Fail-open) | `scripts-configs.diff:1249,1362` | If `--host` not in `--help`, omits flag and defaults to `0.0.0.0` (public bind on Vast). |
| Service key | PASS | `scripts-configs.diff:1078,1091` | Generated `secrets.token_urlsafe(32)` (mode 0600), redacted in log, deleted on stop. |
| Recorded identity | PASS | `python-src.diff:2003-2015` | `runtime-record.json` logs versions, manifest, flags, cap, peak VRAM, probe status. |
| Process-group stop | PASS | `scripts-configs.diff:881-894` | `setsid` session; `kill -TERM -- -${pid}`, 30s grace, then `SIGKILL`. PID file cleaned. |
| VRAM release check | PASS | `python-src.diff:1333-1348` | `wait_gpu_free` checks `<=600 MiB` with 90s timeout; blocks subsequent GPU jobs on failure. |
| One heavy model | PASS | `scripts-configs.diff:1062` | `flock -n .tmp/vast/heavy-runtime.lock` prevents concurrent heavy runtime execution. |
| 45 GB cap enforcement | PASS | `python-src.diff:825,1295` | Cap = min(45GB, physical - 1GB). `VramWatcher` samples every 2s, terminates on breach. |

## 5. Secrets Hygiene
- **HF Token exposure:** Token content is never echoed, passed on CLI, or logged. `sam3-bootstrap` consumes it in-memory via `SecretLoader`.
- **Bundle hygiene:** `make_bundle.sh:960` runs `git bundle create` on committed Git refs only; untracked directories (secret directories, `models/`, `.venv*`, `runs/`) are excluded.
- **Process listing leak:** Runtime service keys are passed as CLI args (`--api-key`) in `start_group`, visible via `ps aux` during execution (`N079:174`). Token file itself is not exposed.

## 6. Scope Truthfulness
| Omitted / Unsupported Item | Proven by Diff/Note? | User Request Unmet? | What Would Close It |
|---|---|---|---|
| SGLang Qwen Edit | Yes (`N079:121`) | Yes (Edit missing) | Derive/qualify SGLang-specific prompt contract in `qwen_prompt_contract.py`. |
| Qwen-Image on vLLM-Omni | Yes (`N079:25,117`) | No (Upstream limit) | Await upstream vLLM-Omni release with Qwen pipeline support. |
| Linux Images Edit Qualifier | Yes (`handoff.md:140`) | Yes (Unqualified edit) | Port Windows runner paths in `images_edit_qualification` to platform-neutral. |
| SDXL Inpaint Smoke | Yes (`handoff.md:141`) | Yes (Brief requested) | Download `sdxl-inpaint` manifest (~7 GB) and add smoke test step to plan. |
| FLUX.2 Klein 9B | Yes (`N079:50`) | No (Out of scope) | Confirm excluded; `dev.yaml` targets Klein 4B. 9B is non-commercial/gated. |

## 7. Time Budget Realism (245-min Plan)
- **Realism:** Tight/Unrealistic for a 4-hour rental. Downloading ~84 GB weights + 25 GB venvs + llama.cpp compile (~15-20m) leaves zero margin for network fluctuations.
- **Recommended Cut Order:**
  1. `serve-vllm-install` & `serve-vllm-run` (saves 34m: vLLM FLUX edit unsupported, generation only).
  2. `serve-sglang-install` & `serve-sglang-run` (saves 38m: Qwen edit unsupported, generation only).
  3. `plan-qwen-service` & `plan-flux-service` coalescing steps (saves 22m: base qualifications suffice).
  *Cutting SGLang and vLLM serve steps reclaims 72 minutes, bringing execution safely to ~155 min.*

## 8. Defects in Changed Lines (P0–P2)
| ID | Sev | Location | Concrete Input | Observed vs Expected | Bug Class & Minimal Fix |
|---|---|---|---|---|---|---|
| D1 | P0 | `python-src.diff:189` | Ubuntu 22.04 (`python3` is 3.10) | `ImportError: cannot import name 'UTC'` vs clean preflight. | Stdlib version drift. Fix: `from datetime import datetime, timezone; UTC = timezone.utc`. |
| D2 | P1 | `scripts-configs.diff:469` | Fresh Ubuntu image without pip | `python3: No module named pip` vs installing uv. | Missing host dep. Fix: Fetch standalone `uv` binary via `curl` tarball into `.cache`. |
| D3 | P1 | `scripts-configs.diff:495` | Fresh Ubuntu 24.04 (no `python3-venv`) | `python3.12 -m venv` fails (no ensurepip) vs creating venv. | Missing distro package. Fix: Require `python3-venv` in preflight or use `uv venv`. |
| D4 | P1 | `scripts-configs.diff:686` | Bootstrap without HF token | Subshell exits 1; `bootstrap.sh` exits 4 vs exiting 0. | Exit code aggregation. Fix: In subshell, treat exit 3 (`not_run`) as success. |
| D5 | P1 | `scripts-configs.diff:1249` | SGLang `--help` without `--host` | Binds `0.0.0.0` publicly on Vast vs loopback only. | Security fail-open. Fix: `die` if `--host` is unsupported, or enforce via firewall/env. |
| D6 | P2 | `scripts-configs.diff:483` | `bootstrap.sh --only venv` | Tries executing `<python3.12>` string vs error. | Unchecked sentinel string. Fix: `die` if `python312.path` does not exist. |
| D7 | P2 | `python-src.diff:1386` | `run_plan.sh --only serve-sglang-run` | Returns empty steps (phase mismatch) vs running step. | Flag precedence logic. Fix: In `select_steps`, ignore phase filter if `only` is set. |

## 9. Recommendations for Handoff Open Questions
1. **45 GB cap:** Keep decimal 45,000,000,000 B. Binary 45 GiB (48.32 GB) exceeds usable L40S memory (47.23 GB after 1024 MiB headroom).
2. **SGLang Qwen edit:** Schedule follow-up task. Deriving a prompt contract on a 4-hour rental host is infeasible.
3. **vLLM-Omni Qwen:** Accept omission. Upstream lacks Qwen pipeline; do not block.
4. **Windows-bound qualifiers:** Schedule follow-up task to port runner paths.
5. **Plan inputs:** PM should copy fixtures from local `tests/fixtures/` (`vlm-fox.png`, `vlm-car.png`, `reference_*.png`). Missing inputs safely trigger `not_run`.
6. **SDXL inpaint:** Leave out. Downloading 7 GB extra risks exceeding the 4-hour rental limit.
7. **Third-party GGUF repo:** Acceptable for dev qualification; revision and hashes are strictly pinned.
8. **Note N079:** PM will renumber at integration if branch collisions occur.
9. **FLUX.2 Klein 9B:** Confirm excluded. Gated/non-commercial; dev profile qualifies Klein 4B.

## 10. Verification Limits
- No live Linux host or GPU testing: execution was reviewed statically from diffs on Windows CPU.
- Could not measure real Vast datacenter network bandwidth or live PyTorch sm_89 wheel compilation latency.
- llama.cpp b10883 compilation compatibility with host GCC/nvcc versions could not be verified.
- Secret directory contents were never read or inspected, complying with security rules.

## PM triage (2026-10-09)
- D1-D7 accepted as findings for a2 (D1 P0 only for a 3.10 interpreter: preflight must run under a guaranteed interpreter or refuse cleanly; D5 is a real fail-open: refuse when loopback binding cannot be enforced).
- Cut-order advice superseded by user decision 221 (about 6 h, SDXL included); SGLang and vLLM stay in the plan (user: deploy them properly).
- User 2026-10-09 (later): vLLM supports Qwen-Image-2.1 through a nightly recipe (recipes.vllm.ai/Qwen/Qwen-Image-2.1): a2 must re-research and pin an exact nightly build, not mark it unsupported. User also requires GGUF for Qwen-Image-2.1, FLUX.2 and Qwen3.8 and bf16 for embedding and SAM, i.e. the same model versions and formats as the dev machine.
