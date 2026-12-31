> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-READY a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `b827ac2` against `9e2324a` (Git Bash with stub interpreters, no network, no Linux, no GPU; Gemini review not read). Verdict: **FAIL** (one P1, six P2, seven P3).

## Blocking findings
| ID | Sev | Where | Finding | Evidence | Minimal fix |
|---|---|---|---|---|---|
| F1 | P1 | `scripts/vast/bootstrap.sh:256` (`"${fn}" \|\| code=$?`), `run_soft_step` `:267` | errexit is disabled inside a function called in an `\|\|` context, so only the last command decides a step's status. `--only venv` with a failing interpreter printed `bootstrap finished`, exit 0, wrote `venv.done`; `--only verify` with a failing `.venv/bin/python` also passed. Affects `step_python`, `step_venv`, `step_deps`, `step_profile`, `step_editor_deps`, `step_verify`; failed steps never retried; the verify gate can never fail. Serve scripts are fine (plain `case`). | reproduced | `set +e; ( set -e; "${fn}" ); code=$?; set -e` for hard and soft steps; failing-step test. Fix together with F3. |
| F2 | P2 | `src/image_correction/vast_host.py:27` | `from datetime import UTC` fails on Python 3.10 (Ubuntu 22.04 system `python3`); preflight accepts `(3, 10)` at `:920`; `run_plan.sh` and `serve_common.sh::host_get` also use system `python3`. | reproduced by emulation | `datetime.timezone.utc` or run preflight with 3.12; test with `UTC` removed. |
| F3 | P2 | `bootstrap.sh:150-160`, `:170-173`, `common.sh:194-208` | `PYTHONPATH=src` is only a preflight side effect; `pip install -e .` lives in the soft `editor-deps` step after `profile`. `--only profile` or resume after a dropped SSH fails with `No module named 'image_correction'`; `run_plan --phase bootstrap` fails the same way. | reproduced | install `-e .` (no deps, no build isolation) in the hard `deps` step before `profile`. |
| F4 | P2 | `scripts/vast/unpack_bundle.sh:37`, `make_bundle.sh:42`, handoff sequence | The HF token is `scp`-ed to `/workspace/huggingface.token` (remote umask, usually 0644) and copied to `.secrets/` but the original is never removed (CLAUDE.md s6, R-197). | reproduced (dummy token) | copy straight into `.secrets/` or move-and-delete with `umask 077`. |
| F5 | P2 | `scripts/vast/serve_common.sh:58-131` | No `trap`; the `setsid` server survives a step timeout, VRAM-overrun kill, Ctrl-C or SIGHUP of the script; stop, VRAM release check, log redaction, key removal and runtime record are skipped; a resident runtime blocks every later GPU step and the unredacted key stays in the log the PM copies back. | reasoned | idempotent cleanup trap on EXIT INT TERM HUP. |
| F6a | P2 | `serve_common.sh:17-22`, `serve_vllm.sh:71-79`, `serve_sglang.sh:75-87` | `--host 127.0.0.1`, `--api-key`, `--gpu-memory-utilization` passed only if `serve --help` greps positive; grouped help silently drops them and the server binds its default without a key. | reasoned | always pass host and key; let the runtime refuse. |
| F6b | P2 | `serve_sglang.sh:72-74`, `serve_common.sh:184-192` | `--model-id`, `--attention-backend torch_sdpa`, `--performance-mode`, `--omni`, `sglang[diffusion]` prerelease needs, sgl-kernel/flashinfer CUDA flavours have no cited source; `wait_http_ok` takes no PID, so a server that dies at argument parsing costs the full 900 s health timeout. | reasoned | cite or probe every flag (`--help=all`); pass the PID to the health wait. |
| F7 | P2 | `run_plan.sh --list` | Plan totals 245 min for a 4 h host with no deadline guard and no time left for dev use. | reasoned | bootstrap-first order, background runtime installs during the build, GPU order doctor/qwen-verify/vlm smoke, then SAM 3, then FLUX/Qwen live; `--deadline-minutes` marking later steps `not_run: deadline`. |

## P3 notes
- F8: the R3-E2E generation pass is neither in the plan nor in `not_run`.
- F9: kit tests only run `bash -n` and `--dry-run`; no failing-step test; the symlink-escape test is skipped on Windows.
- F10: `test_json_depth.py::test_closed_capability_inventory` fails: four new unbounded `json.loads` in `vast_host.py` (`load_host_profile`, `_manifest_bytes`, `probe_images` (256 MiB, no `RecursionError` catch), `_cmd_runtime_record`) plus six inherited rows.
- F11: `runtime-record` stores the manifest path, not its sha256, revision or verified snapshot hash.
- F12: unclassified literals: `0.98` (`vast_host.py:898`), 10 s / 5 s grace (`:1339`, `:1352`, `:1357`), `0.90` fallback (`serve_vllm.sh:70`) silently replacing a failed `runtime-memory`, `CMAKE_BUILD_PARALLEL_LEVEL:-8`, the `(3, 10)` floor.
- F13: driver minimum for CUDA 13.0 (reviewer recalls 580.65.06, unverified); Vast search filter for driver/CUDA; `nvcc` may be off PATH in a non-login shell; `.done` markers not bound to commit or host profile; bundle head logged, not compared with an expected commit.
- F14: `watch` sends SIGTERM only; `/v1/models` health fallback sent without the key; pin tests for uv, cmake, ninja check the author's own note.

## Scope truthfulness
| Claim | Basis | Request unmet? |
|---|---|---|
| SGLang example load error is a deliberate refusal | proven (`config.py:3016`, example header, `test_noncomposable_profiles.py`) | yes for Images Edit: needs an SGLang Qwen prompt contract and tokenizer path, reconcile `main:f9c27914` with v0.5.21 |
| Qwen-Image-2.1 on vLLM-Omni unsupported | note claim (N030), not checked offline | yes if it holds |
| Images Edit qualifiers Windows-bound | proven (`images_edit_qualification.py:3553`; `linux_process_ownership.py` exists, adapter feasible) | yes |
| SDXL smoke left out | disclosed | partly |
| R3-E2E pass | not disclosed (F8) | yes |

## Coverage
Fresh-host correctness F1-F3, F6, F7; artifact identity clean (two new external manifests match existing manifests at the same revisions; registry enforced via `ArtifactBootstrapper`; Hub values not re-derived); lifecycle and VRAM cap F5, F6b (cap arithmetic 45e9 vs 46068 MiB - 1024 MiB checked; VLM estimate 14.9 GB); secrets F4 (token never printed; service key `umask 077`, redacted only on clean exit, `ps`-visible); shared code clean (`qwen35-2b` identity unchanged, `dev.yaml` unchanged); config audit F12; tests F9, F10; research table weak for F6b.

## Mutants
M1 drop family/variant/quantization compare in `vlm_selection.py`: killed. M2 disable `resolve_in_root` post-resolve containment: survived locally (symlink test skipped on Windows; junction probe shows the original refuses and the mutant accepts; Linux CI should kill it). M3 `if not released:` -> `if False:`: killed.

## Commands (slot limiter, worktree `src` origin asserted)
`test_vast_host.py test_vast_kit.py`: 163 passed, 1 skipped. Model artifacts, VLM selection (a1, a2), VLM identity, noncomposable profiles, requirement pins: 195 passed. `test_cli.py -k "qwen or bootstrap"`: 13 passed. `test_json_depth.py`: 147 passed, 1 failed (F10). Ten plan commands and three bootstrap CLI commands parse; `render_vast_profile` on `dev.yaml` changes only VLM identity, Linux runtime, timeouts, GPU layers, profile name and checkpoint/projector hashes.

## not_run
Linux, GPU, network (nvidia-smi, cu130 wheels, WeeLLM, torchao, av, triton, llama.cpp CUDA build, b10883 27B load, SGLang/vLLM serving, smokes); Hub hash re-derivation; `setsid`/`flock` (absent in Git Bash, F5 reasoned); real Python 3.10; full suite, ruff, mypy; known inherited failures.

## Lesson (for LESSONS_LEARNED at acceptance)
Symptom: bootstrap printed "finished" with exit 0 after its steps failed. Root cause: a function called in an `||` context runs without errexit. Prevention: run steps as `( set -e; fn )` outside any conditional and always add a failing-step test for shell kits.
