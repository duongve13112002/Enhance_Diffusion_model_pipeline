> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 requalification after the CI fix 2 merge

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host, following exactly the procedure of `tasks/R2_HARNESS_REQUAL_TASK.md` (Attempt 1), which follows `tasks/R2_CODEC_REQUAL_TASK.md`.
- **Difficulty:** medium. Effort is medium because the procedure, tools and stale-set method already exist and were used twice.
- **Main commit:** the commit that adds this file (on top of merge `9a4e30e`). At the start, confirm that `git diff --quiet 9a4e30e HEAD -- src scripts configs` is clean. If it is not, stop and report.

## Why

CI run `37446467035` on `de33caf` failed on Windows real-ACL tests. CI fix 2 (`tasks/R2_CI_FIX2_TASK.md`, merge `9a4e30e`) changed `secrets.py` and `windows_acl_adapter.py`, which sit in the FLUX HTTP, Qwen HTTP, served Images Edit and Gemini reference-influence hash scopes. On `9a4e30e`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures (the same set as last time):
- the flux2-klein and qwen-image listeners (HTTP qualification unavailable or invalid);
- the 5 served Images Edit routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048 ("implementation files changed since it ran: secrets.py, windows_acl_adapter.py").

`scripts/verify_evidence_bindings.py` exits 0.

## Configuration impact

None for settings. Only evidence paths, their `_sha256` lines and the HTTP `output_directory` values in `configs/dev.yaml` change; these are artifact-bound. No source, test, contract, schema or profile value changes.

## Required behaviour

1. **Stale set.** Confirm with the per-stage probe (copy the tools of `runs/r2-final/20261006-031449/tools/` into the new root) that exactly these 7 are stale and that SDXL base and service, FLUX base and service, Qwen 1536 base and service and Qwen 2048 base still validate. Regenerate only what is stale: steps 03, 06, 07, 10, 11, 11b and 13 of the last attempt.
   - **Skip 11c** (the unbound WP8-ID refs-0 report). No further WP8 run happens in R2; record it as `not_run` (reason: unbound, WP8 runs sealed).
   - Gemini reference reports in the stale scopes: `not_run` (cloud budget). Never call Gemini.
2. **Procedure.** Same order and settings as the last attempt: Qwen 1536 at N = 2; one heavy model at a time; about 300 s cool-down between heavy runs; free-RAM gate 17.5 GB (refuse rather than proceed); VRAM, process and port baseline before and after; launch the chain detached (not through the tool shell) and wait with a background waiter. Use distinct PowerShell variable names when patching copied tools (variables are case-insensitive).
3. **Records.** New evidence root `runs/r2-final/<UTC stamp>/`. Rebind `configs/dev.yaml`, touching only the lines named in Configuration impact. Both checkers must exit 0 on the final `configs/dev.yaml`.
4. **Tests.** Only the dev-profile reader, evidence-hash-scope, served-evidence and Qwen/FLUX route tests that read `configs/dev.yaml` (the same 10 files as last time); at most 2 workers, `--no-cov -p no:cacheprovider`, basetemp under `.tmp/cifix2-requal/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP and TMP under `.tmp/cifix2-requal/os`.
- **Secrets:** `.secrets/` is never opened, listed, searched or printed. Only project Python loads credentials.
- **Storage:** everything stays under the project root.
- **Process ownership:** stop every server, worker and subprocess you start. Never kill a process you did not start; leave the pre-existing PIDs 4532, 39768 and agy 24072 alone. No parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:** delete your own `.tmp/cifix2-requal/` scratch; keep the evidence root; report the space reclaimed.

## Handoff

Append "Attempt 1" here with the result, the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS), the `configs/dev.yaml` diff summary, the checks table, the Configuration audit (rebinding only: artifact-bound), not_run, and the four labels.


## Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-06 UTC)

Main `1f84781` (`git diff --quiet 9a4e30e HEAD -- src scripts configs` clean at start; the only changed tracked file at the end is `configs/dev.yaml`). Host: Windows 11, RTX 5070 Laptop 8,151 MiB. Evidence root `runs/r2-final/20261006-122105/` (`logs/`, `tools/`, `checks/`, 5 s samples, about 71 MiB). Label: GPU live (single-run performance). Baseline: 0 MiB, no compute process, ports 8070/8090/8100-8103 free, PIDs 4532, 39768 and 24072 absent (not touched), free RAM 19.8 GB. Procedure: tools of `runs/r2-final/20261006-031449/tools/` copied into the new root with scratch paths renamed to `.tmp/cifix2-requal`, step 11c and the WP8 derive call removed; chain launched detached (PID 17684), waited on with background waiters; 300 s cool-down before every run after the first; RAM gate 17.5 GB (never refused). The Bash tool failed with `ENAMETOOLONG`; PowerShell was used throughout. Preflight `doctor`/bootstrap verifiers were not re-run (not_run; no source or profile value changed).

### Result: PASS. Seven stale reports regenerated, both checkers exit 0, 549 of 549 targeted tests pass

Stale set confirmed on `1f84781`: per-stage probe gave sdxl OK, flux2-klein FAILED (HTTP qualification unavailable), qwen-image FAILED (HTTP evidence invalid), qwen-image-2048 OK; the composition checker reported the same 7 failures (2 listeners, 5 routes). SDXL base and service, FLUX base and service, Qwen 1536 base and service and Qwen 2048 base still validate and were not regenerated.

| Step | Report (under the root) | Why | SHA-256 | Wall s | Peak board MiB | Peak RSS GB |
|---|---|---|---|---|---|---|
| 03 | `sdxl-images-edit/images-edit-capability.json` | served scope stale | `298cfd33a86d90f7d5f9f061549c8192404e838aa74d420a069201c1b2ff3f56` | 405.5 | 7254 | 9.7 |
| 06 | `flux-http/flux2-http-qualification.json` | HTTP scope stale | `d8a3a1de7b78beefdbd4df872cdf1aa8ac211b930ce0d623c2383432211cbe33` | 137.0 | 5964 | 2.7 |
| 07 | `flux-images-edit/images-edit-capability.json` | served scope stale | `07e107e32abfd7e9156861ede0b4ea1924c4488150534119710b52565038aae9` | 473.1 | 6098 | 3.5 |
| 10 | `qwen-http/qwen21-http-qualification.json` | HTTP scope stale | `233644a640b05f20712cf5aa358d158022fe773431b32fd44456dfe8a8832d65` | 942.0 | 5562 | 5.0 |
| 11 | `qwen-images-edit/images-edit-capability.json` (refs 2) | served scope stale | `ac8ed65aee016b23789359ef8b2a55a0b6925a483d386526352d5e250997920b` | 1674.6 | 5564 | 5.0 |
| 11b | `qwen-base-images-edit/images-edit-capability.json` (refs 0, dev route) | served scope stale | `a2ac2d3a9e82bff8eed8fdac4b7c870799a6ffaab705d9dd5c8bb3bcd9d2743d` | 1271.0 | 5148 | 4.9 |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | served scope stale | `bb52e4fe3263a0c849b92ce282a6acbd6b1f0c01938a5befa6bf2a961a6beb06` | 686.8 | 5294 | 4.8 |

All exit 0, board 0 MiB after every run, peak shared GPU memory at most 1235 MiB. `checks/run-summary.md` has the table; commands are the first line of each `logs/*.log` and `tools/chain.ps1`.

### configs/dev.yaml diff
16 changed lines (16 insertions, 16 deletions), all `*_evidence_path`, `*_evidence_sha256` or HTTP `output_directory` (0 changed lines of another kind): SDXL route, FLUX http plus route, Qwen http plus refs-2 route, Qwen refs-0 base route, Qwen 2048 route; `output_directory` of the FLUX and Qwen HTTP qualification set to the new tree. No listener base or service binding changed.

### Checks
| Check | Result |
|---|---|
| `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` | exit 0, failures 0 |
| `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 0, failures 0 |
| 10 test files (config, R1 edges, route profiles, checker scripts, hash scopes, external services, served evidence, Qwen routes, R1 local routes, B2b settings), serial, `--no-cov -p no:cacheprovider`, basetemp under `.tmp/cifix2-requal/` | 549 passed, 129 s (`checks/pytest.txt`) |

### Configuration audit (rebinding only)
| Value | Path | Validation | Profile | Test | Class |
|---|---|---|---|---|---|
| Seven evidence path/digest pairs and two HTTP `output_directory` values | see diff | digests recomputed by both checkers | `configs/dev.yaml` | both checkers exit 0; hash-scope, served-evidence and Qwen/FLUX route tests pass | artifact-bound |
| No source, schema, default or contract change | none | none | none | none | none |

### not_run
Step 11c (unbound WP8-ID refs-0 report; WP8 runs sealed), Gemini reference reports (cloud budget, Gemini never called), `doctor` and bootstrap verifiers, derived WP8 profile checks (11c skipped), full suite (CI), ruff/flake8/mypy (no Python changed), mutation testing, Linux and multi-GPU, quality review, independent review.

### Handoff
- **Current status:** `TESTING`: evidence complete and bound on `1f84781`; nothing committed.
- **What was already done:** seven stale reports regenerated, `configs/dev.yaml` rebound, both checkers pass, 549 tests pass, GPU 0 MiB, ports free, no process of mine left, `.tmp/cifix2-requal/` deleted (2.88 MiB reclaimed). Three `.venv` python processes (12924, 23116, 25456, started after my chain ended, parent 41272 or 1304) are not mine and were left alone.
- **What the next agent must do:** the PM integrates `configs/dev.yaml` and the evidence tree.
- **What must not be repeated:** do not regenerate these reports unless a hash-scoped file changes again; do not launch long chains through the tool shell.
- **Lessons:** none new; the Bash tool `ENAMETOOLONG` failure is host-side and PowerShell works.