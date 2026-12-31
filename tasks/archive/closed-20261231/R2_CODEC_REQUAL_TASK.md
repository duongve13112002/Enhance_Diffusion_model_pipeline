> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 requalification after the codec merge

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium, skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Work:** live GPU requalification on the Windows host, following an existing documented procedure.
- **Difficulty:** medium.
- **Main commit:** `bb68894`, the merge of `codec-20261005`. Confirm that `git diff --quiet bb68894 HEAD -- src scripts configs` is clean at the start. If it is not, stop and report.

## Why

The codec merge changed these files:
- `correction_review_operator.py`
- `reviewed_authorizations.py`
- `reviewed_placement.py`
- `reviewed_plan_lineage.py`
- `wp8_report.py`

All of them are inside several evidence hash scopes. On `bb68894`, `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` reports 7 failures:
- the flux2-klein and qwen-image listeners: their HTTP qualification is unavailable or invalid;
- the 5 served routes: sdxl, flux2-klein, qwen-image, qwen-image-base and qwen-image-2048. Their reports are stale because implementation files changed.

`scripts/verify_evidence_bindings.py` still exits 0, because the file digests are unchanged.

## Required behaviour

1. **Find the exact stale set on `bb68894`.** Use a per-stage probe plus a hash-scope diff (`fb9271d..bb68894`), as Attempt 1 of `tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md` did.
   - Regenerate only what is stale.
   - Keep every still-valid report and its binding unchanged. In the last batch, SDXL base and service and FLUX base and service stayed valid; check whether that still holds.
   - Also include the WP8-ID zero-reference Qwen report (`qwen-wp8-images-edit`, decision D1 and user decision 145). It is not bound in `configs/dev.yaml`; `.tmp/wp8-operator/qwen_wp8_evidence.json` names it. Regenerate it if its scope is stale, and update that JSON file.
   - If Gemini reference reports are in a stale scope, list them as `not_run` (cloud budget). Do not call Gemini.
2. **Procedure.** Use exactly the procedure, order and settings of Attempt 1 in `tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`:
   - the step numbering and commands in `runs/r2-final/20261005-071500/tools/` and `logs/`;
   - Qwen 1536 at N = 2;
   - one heavy model at a time;
   - about 300 s of cool-down between heavy runs;
   - a free-RAM gate of 17.5 GB (refuse rather than proceed);
   - a baseline of VRAM, processes and ports before and after;
   - launch the chain detached, not through the tool shell (the 2 h limit).
3. **Records.** Write a new evidence root `runs/r2-final/<UTC stamp>/`. Then:
   - rebind `configs/dev.yaml`, touching only evidence path and `_sha256` lines and the HTTP `output_directory` values;
   - make both checkers exit 0 on the final `configs/dev.yaml`, and on the derived WP8 Qwen profile (`.tmp/wp8-operator/wp8_derive_route_profiles.py` with a scratch `--out-dir`; delete the derived profiles afterwards).
4. **Tests.** Run only the dev-profile reader, evidence-hash-scope and Qwen route tests that read `configs/dev.yaml`. Use at most 2 workers, `--no-cov -p no:cacheprovider`, and a basetemp under `.tmp/`.

## Rules

- **Environment:** `.venv` only. No installs or downloads; preflight without `--download`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`.
- **Secrets:** `.secrets/` is never opened, listed or printed.
- **Storage:** everything stays under the project root.
- **Process ownership:**
  - Stop every server, worker and subprocess you start.
  - Never kill a process you did not start. In particular, leave the pre-existing PIDs 4532, 39768 and agy 24072 alone.
  - Laptop heat: no parallel GPU runs.
- **Do not change** source, tests or contracts, and make no git commits. The PM integrates.
- **Never ask the user.** Record a blocker and stop.
- **Cleanup:**
  - Delete your own `.tmp` scratch and the derived profiles.
  - Keep the evidence root.
  - Report the space reclaimed.

## Handoff

Append "Attempt 1" here with:
- the result;
- the stale-set table (report, why, SHA-256, wall time, peak board MiB, peak RSS);
- the `configs/dev.yaml` diff summary;
- the checks table;
- the Configuration audit (rebinding only: artifact-bound);
- not_run;
- the four labels: Current status, What was already done, What the next agent must do, What must not be repeated.

## Attempt 1 (Claude Code, `sonnet-implementer-medium`, 2026-10-05 UTC)

Main `042ebc1` (docs-only commits on top of `bb68894`; `git diff --quiet bb68894 HEAD -- src scripts configs` was clean at start, and `src`, `scripts`, `tests`, `contracts` are unchanged at the end). Host: Windows 11, RTX 5070 Laptop 8,151 MiB. Evidence root `runs/r2-final/20261005-140016/` (`logs/`, `tools/`, `checks/`, 5 s samples). Label: GPU live (single-run performance). Preflight without `--download`: `doctor`, `editor-bootstrap`, `qwen21-bootstrap` ok. Baseline: 0 MiB, no compute process, ports 8070/8090/8100-8103 free, PIDs 4532, 39768 and 24072 absent (not touched). Procedure: the step, rebind, setdir and summary tools of `runs/r2-final/20261005-071500/tools/`, with a new `chain.ps1` (detached, PID 29848); a 300 s cool-down before every run after the first; RAM gate 17.5 GB (never refused).

### Result: PASS. Eight stale reports regenerated, both checkers exit 0, 549 tests pass

Stale set: per-stage probe (`probe_stale_reports.py`) plus hash-scope diff (`fb9271d..bb68894` changed five files; they sit in `HTTP_IMPLEMENTATION_FILES` of `qwen21_qualification.py`, `IMPLEMENTATION_FILES` of `flux2_private_http.py`, `MICRO_BATCH_IMPLEMENTATION_FILES` of `images_edit_served_evidence.py` and `gemini_reference_smoke.py`, and not in the Qwen base, Qwen service or capacity-one base lists). Valid and not regenerated: SDXL base and service, FLUX base and service, Qwen 1536 base (08) and service (09), Qwen 2048 base (12). The brief's expected 7 failures plus the unbound WP8-ID report (11c) make 8 runs.

| Step | Report (under the root) | Why | SHA-256 | Wall s | Peak board MiB | Peak RSS GB |
|---|---|---|---|---|---|---|
| 03 | `sdxl-images-edit/images-edit-capability.json` | served scope stale | `d4bc4e1876efdb89411c9337396d47d97593dbdbef793c940d4877595a6f7dc5` | 405.4 | 7254 | 9.6 |
| 06 | `flux-http/flux2-http-qualification.json` | HTTP scope stale | `c94b73a89a4fbe54e01c33163d46024662da8e6dc9e0ecc0e86b241a694f6aa4` | 137.7 | 6098 | 2.7 |
| 07 | `flux-images-edit/images-edit-capability.json` | served scope stale | `2f8e8df040b1da3b4d17c704707b2e6d77a786a3c81c8bd5cdd8c904d6e42136` | 489.5 | 6098 | 3.5 |
| 10 | `qwen-http/qwen21-http-qualification.json` | HTTP scope stale | `bdd0d81b6a07190a0984c5949e039d09d80995b92a2ac53327710b8072db08fe` | 976.5 | 5562 | 5.0 |
| 11 | `qwen-images-edit/images-edit-capability.json` (refs 2) | served scope stale | `6e1b718c6de0d3bafeee31be3639b7ee299f58fde94f3d1286dfbf7e58efeab7` | 1598.4 | 5564 | 4.9 |
| 11b | `qwen-base-images-edit/images-edit-capability.json` (refs 0, dev route) | served scope stale | `0b282a30430e34386bd2ad953a6e693c83b569d021522183139803ab631058b3` | 1226.6 | 5172 | 4.9 |
| 11c | `qwen-wp8-images-edit/images-edit-capability.json` (refs 0, WP8 route ID, not bound in dev.yaml) | served scope stale | `47796360d2f9935e103b1698a778d83393f1ac2d1e7cd7448c7fb801a20c2d97` | 1224.4 | 5300 | 4.9 |
| 13 | `qwen-2048-images-edit/images-edit-capability.json` | served scope stale | `cc96bddbe3aa9eb37ccc52db9717c12f2df6d7664a6d7e94cc25df8aa4868fea` | 686.9 | 5294 | 4.8 |

All exit 0, board 0 MiB after every run, peak shared GPU memory at most 1,047 MiB. `checks/run-summary.md` has the full table; commands are the first line of each `logs/*.log` and `tools/chain.ps1`. `.tmp/wp8-operator/qwen_wp8_evidence.json` now names report 11c (new path and digest above).

### configs/dev.yaml diff
16 changed lines, all evidence path, `_sha256` or HTTP `output_directory` (verified: no other line changed): SDXL route, FLUX http plus route, Qwen http plus refs-2 route, Qwen refs-0 base route, Qwen 2048 route; `output_directory` of FLUX and Qwen HTTP set to the new tree. Nothing else (no listener base or service binding changed).

### Checks
| Check | Result |
|---|---|
| `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` | exit 0, failures 0 |
| `scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 0, failures 0 (4 listeners, 5 routes) |
| Same checker on the derived WP8 Qwen profile (helper with scratch `--out-dir`, deleted afterwards) | exit 0 |
| 10 test files (hash scopes, checker scripts, route profiles, Qwen routes, config, R1 edges, R1 local routes, external services, served evidence, B2b settings), serial, `--no-cov -p no:cacheprovider`, basetemp under `.tmp/` | 549 passed, 0 failed, 131 s (`checks/pytest.txt`) |

### Configuration audit (rebinding only)
| Value | Path | Validation | Profile | Test | Class |
|---|---|---|---|---|---|
| Eight evidence path/digest pairs and two HTTP `output_directory` values | see diff | digests recomputed by both checkers | `configs/dev.yaml` | both checkers exit 0; Qwen/FLUX HTTP and hash-scope tests pass | artifact-bound |
| No source, schema, default or contract change | none | none | none | none | none |

### not_run
Gemini reference reports (the `gemini_reference_smoke` scope also contains the changed files; cloud budget, Gemini not called), full suite (CI), ruff/flake8/mypy (no Python changed), mutation testing, Linux and multi-GPU, quality review, WP8 itself, an independent review.

### Handoff
- **Current status:** `TESTING`: evidence complete and bound on `042ebc1`; nothing committed.
- **What was already done:** eight stale reports regenerated, `configs/dev.yaml` rebound, WP8 evidence JSON updated, both checkers and the derived WP8 profile exit 0, 549 targeted tests pass, GPU 0 MiB, ports free, no process of mine left, scratch deleted (about 0.2 MiB of `.tmp/gpu-requal-1005`; the derived profiles were deleted).
- **What the next agent must do:** the PM integrates `configs/dev.yaml` and the evidence tree; phase D runs the helper (no options) to regenerate the local WP8 profiles.
- **What must not be repeated:** do not regenerate these reports unless a hash-scoped file changes again; do not bind report 11c in `configs/dev.yaml`; do not launch long chains through the tool shell.
- **Lessons:** the Bash tool failed with `ENAMETOOLONG` in this session, so PowerShell was used throughout; per-stage listener checks (not only the combined checker) showed that Qwen base, service and 2048 base were still valid, which saved about 40 GPU minutes.
