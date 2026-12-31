> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 requalification after the CI-fix and harness-fix merges

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host. It follows the documented procedure in `tasks/R2_CODEC_REQUAL_TASK.md`, Attempt 1.
- **Difficulty:** medium. Effort is medium because the procedure, tools and stale-set method already exist.
- **Main commit:** `b4da668`. At the start, confirm that `git diff --quiet b4da668 HEAD -- src scripts configs` is clean. If it is not, stop and report.

## Why

Since the last qualified push `06830a2`, the CI-fix merge (`d20499e`) and the harness-fix merge (`61eecac`) changed these files:
- `secrets.py`, `windows_acl_adapter.py`, `prompts.py`;
- `correction_review_operator.py`, `reviewed_authorizations.py`, `reviewed_placement.py`, `reviewed_plan_lineage.py`;
- `owned_service_events.py`, `owned_service_diagnostics.py`, `qwen_service.py`, `openai_embeddings.py`;
- `b3_cluster_smoke.py` and the `wp8_*` modules.

On `b4da668`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures:
- the flux2-klein and qwen-image listeners: their HTTP qualification is unavailable or invalid;
- the 5 served Images Edit routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048.

`scripts/verify_evidence_bindings.py` exits 0.

## Configuration impact

None for settings. Only evidence paths, their `_sha256` lines and the HTTP `output_directory` values in `configs/dev.yaml` change; these are artifact-bound. No source, test, contract, schema or profile value changes.

## Required behaviour

1. **Find the exact stale set on `b4da668`.** Use the per-stage probe (`probe_stale_reports.py` in `runs/r2-final/20261005-140016/tools/`) plus a hash-scope diff `06830a2..b4da668`.
   - Regenerate only what is stale. Keep every still-valid report and its binding unchanged. Last time, SDXL base and service, FLUX base and service, Qwen 1536 base and service and Qwen 2048 base stayed valid; check whether that still holds, because `qwen_service.py` and `owned_service_events.py` changed.
   - Include the unbound WP8-ID zero-reference Qwen report (`qwen-wp8-images-edit`, named in `.tmp/wp8-operator/qwen_wp8_evidence.json`). Regenerate it if stale and update that JSON file.
   - If Gemini reference reports are in a stale scope, list them as `not_run` (cloud budget). Never call Gemini.
2. **Procedure.** Use the same procedure, order and settings as Attempt 1 of `tasks/R2_CODEC_REQUAL_TASK.md`:
   - reuse the step, rebind, setdir and summary tools in `runs/r2-final/20261005-140016/tools/` (copy them into the new root);
   - Qwen 1536 at N = 2;
   - one heavy model at a time, about 300 s of cool-down between heavy runs;
   - a free-RAM gate of 17.5 GB (refuse rather than proceed);
   - a baseline of VRAM, processes and ports before and after;
   - launch the chain detached, not through the tool shell (2 h limit), and wait for it with a background waiter.
3. **Records.** Write a new evidence root `runs/r2-final/<UTC stamp>/`. Then:
   - rebind `configs/dev.yaml`, touching only the lines named in Configuration impact;
   - make both checkers exit 0 on the final `configs/dev.yaml` and on the derived WP8 Qwen profile (`.tmp/wp8-operator/wp8_derive_route_profiles.py` with a scratch `--out-dir`; delete the derived profiles afterwards).
4. **Tests.** Run only the dev-profile reader, evidence-hash-scope and Qwen route tests that read `configs/dev.yaml`. Use at most 2 workers, `--no-cov -p no:cacheprovider`, and a basetemp under `.tmp/harness-requal/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP and TMP under `.tmp/harness-requal/os`.
- **Secrets:** `.secrets/` is never opened, listed, searched or printed. Only project Python loads credentials.
- **Storage:** everything stays under the project root.
- **Process ownership:** stop every server, worker and subprocess you start. Never kill a process you did not start; leave the pre-existing PIDs 4532, 39768 and agy 24072 alone. No parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:** delete your own `.tmp/harness-requal/` scratch and the derived profiles; keep the evidence root; report the space reclaimed.

## Handoff

Append "Attempt 1" here with:
- the result;
- the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS);
- the `configs/dev.yaml` diff summary;
- the checks table;
- the Configuration audit (rebinding only: artifact-bound);
- not_run;
- the four labels: Current status, What was already done, What the next agent must do, What must not be repeated.

## Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-06 UTC)

Main `6af4ffb` (docs-only on top of `b4da668`; `git diff --quiet b4da668 HEAD -- src scripts configs` was clean at start; the only changed tracked file at the end is `configs/dev.yaml`). Host: Windows 11, RTX 5070 Laptop 8,151 MiB. Evidence root `runs/r2-final/20261006-031449/` (`logs/`, `tools/`, `checks/`, 5 s samples). Label: GPU live (single-run performance). Baseline: 0 MiB, no compute process, ports 8070/8090/8100-8103 free, PIDs 4532, 39768 and 24072 absent (not touched), free RAM 20.6 GB. Procedure: the tools of `runs/r2-final/20261005-140016/tools/` copied into the new root with scratch paths renamed to `.tmp/harness-requal`; chain launched detached (PID 39392), waited on with polling waiters; 300 s cool-down before every run after the first; RAM gate 17.5 GB (never refused). The Bash tool failed with `ENAMETOOLONG`; PowerShell was used throughout. Preflight `doctor`/bootstrap verifiers were not re-run (not_run; no source or profile value changed and the previous attempt ran them on the same artifacts).

### Result: PASS. Eight stale reports regenerated, both checkers exit 0; 548 of 549 targeted tests pass (1 unrelated pre-existing failure)

Stale set: the per-stage probe on `b4da668` gave sdxl OK, flux2-klein FAILED (HTTP identity or code changed), qwen-image FAILED (HTTP evidence stale), qwen-image-2048 OK; the composition checker reported the same 7 failures as the brief (2 listeners, 5 routes), plus the unbound WP8-ID report 11c. The hash-scope diff `06830a2..b4da668` touched `qwen_service.py`, `owned_service_events.py` and the other files named in the brief, but the Qwen base (08), Qwen service (09) and Qwen 2048 base (12) bindings still validate, so they were not regenerated; SDXL base and service, FLUX base and service also still validate.

| Step | Report (under the root) | Why | SHA-256 | Wall s | Peak board MiB | Peak RSS GB |
|---|---|---|---|---|---|---|
| 03 | `sdxl-images-edit/images-edit-capability.json` | served scope stale | `cde9451c70ae065854c3f9592122b3dc17b05b78d6ab643b58bc7506bb524bdd` | 406.6 | 7254 | 9.7 |
| 06 | `flux-http/flux2-http-qualification.json` | HTTP scope stale | `fda5921265c9a20ff088c588f8375bb94850f07c1b5fa00bdf138521b70bd916` | 137.3 | 6098 | 2.8 |
| 07 | `flux-images-edit/images-edit-capability.json` | served scope stale | `16f570ea3d2bddef254855a08b5e4af713d70f1cf2493ce67a933371a358fbb0` | 472.9 | 6098 | 3.5 |
| 10 | `qwen-http/qwen21-http-qualification.json` | HTTP scope stale | `cab87956faf489260a0e25e800173cae54aa2ec7d48063e78863ef8cdf10a1b8` | 945.5 | 5866 | 4.9 |
| 11 | `qwen-images-edit/images-edit-capability.json` (refs 2) | served scope stale | `417122f02dd616fd037fa2d62e854a77eff1dc2f54490bb130f788c53442a1a3` | 1587.9 | 5332 | 5.0 |
| 11b | `qwen-base-images-edit/images-edit-capability.json` (refs 0, dev route) | served scope stale | `2fa2e4ec1d28a2c782d240c8e716cde56206b76d7c5c39a2a37dd938f25bd7cc` | 1168.0 | 5156 | 4.8 |
| 11c | `qwen-wp8-images-edit/images-edit-capability.json` (refs 0, WP8 route ID, not bound in dev.yaml) | served scope stale | `1841df0b4055603ca246e201fb4a0f09f8e7aced8b5daa9e9c3368a20604d8e8` | 1264.7 | 5148 | 4.9 |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | served scope stale | `ca5bff0ef651cf682b476cc2ccdf63ef1b36dd862fae74e98f0ffa042f108152` | 767.3 | 5164 | 4.8 |

All exit 0, board 0 MiB after every run, peak shared GPU memory at most 960 MiB. `checks/run-summary.md` has the table; commands are the first line of each `logs/*.log` and `tools/chain.ps1`. `.tmp/wp8-operator/qwen_wp8_evidence.json` now names report 11c (new path and digest above).

### configs/dev.yaml diff
16 changed lines (16 insertions, 16 deletions), all `*_evidence_path`, `*_evidence_sha256` or HTTP `output_directory` (verified: 0 changed lines of another kind): SDXL route, FLUX http plus route, Qwen http plus refs-2 route, Qwen refs-0 base route, Qwen 2048 route; `output_directory` of FLUX and Qwen HTTP set to the new tree. No listener base or service binding changed.

### Checks
| Check | Result |
|---|---|
| `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` | exit 0, failures 0 |
| `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 0, failures 0 (4 listeners, 5 routes) |
| Both checkers on the derived WP8 Qwen profile (`wp8_derive_route_profiles.py --prefix requal1006c-`, deleted afterwards) | exit 0, failures 0 |
| 10 test files (config, R1 edges, route profiles, checker scripts, hash scopes, external services, served evidence, Qwen routes, R1 local routes, B2b settings), serial, `--no-cov -p no:cacheprovider`, basetemp under `.tmp/harness-requal/` | 548 passed, 1 failed, 208 s (`checks/pytest.txt`) |

The one failure is `tests/unit/test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load`: it asserts exactly 6 tracked `configs/services/*.yaml` profiles, but `git ls-files` lists 10 (the B3 example profiles added by the CI-fix and harness-fix merges). It does not read `configs/dev.yaml` evidence and is independent of this task; the count assertion at `tests/unit/test_config.py:1715` is stale (reasoned, reproduced in this run). Not fixed (tests are out of scope); the PM should update the expected count or the sweep.

### Configuration audit (rebinding only)
| Value | Path | Validation | Profile | Test | Class |
|---|---|---|---|---|---|
| Eight evidence path/digest pairs and two HTTP `output_directory` values | see diff | digests recomputed by both checkers | `configs/dev.yaml` | both checkers exit 0; Qwen/FLUX HTTP, hash-scope and served-evidence tests pass | artifact-bound |
| No source, schema, default or contract change | none | none | none | none | none |

### not_run
Gemini reference reports (their hash scopes also contain changed files; cloud budget, Gemini not called), `doctor` and bootstrap verifiers, full suite (CI), ruff/flake8/mypy (no Python changed), mutation testing, Linux and multi-GPU, quality review, WP8 itself, an independent review.

### Handoff
- **Current status:** `TESTING`: evidence complete and bound on `6af4ffb`; nothing committed.
- **What was already done:** eight stale reports regenerated, `configs/dev.yaml` rebound, WP8 evidence JSON updated, both checkers pass on dev.yaml and the derived WP8 Qwen profile, GPU 0 MiB, ports free, no process of mine left, `.tmp/harness-requal/` (0.24 MiB) and the derived `configs/evaluation/requal1006*` profiles deleted. The evidence root is about 80 MiB.
- **What the next agent must do:** the PM integrates `configs/dev.yaml` and the evidence tree; fix the stale 6 in `test_b3_acl_all_tracked_runtime_profiles_still_load`; phase D runs the derive helper (no options) to regenerate the local WP8 profiles.
- **What must not be repeated:** do not regenerate these reports unless a hash-scoped file changes again; do not bind report 11c in `configs/dev.yaml`; do not launch long chains through the tool shell.
- **Lessons:** PowerShell variables are case-insensitive (`$s` overwrote `$S`, which corrupted a copied tool path); use distinct names when patching copied tools. Per-stage listener checks showed Qwen base, service and 2048 base were still valid, saving about 40 GPU minutes.