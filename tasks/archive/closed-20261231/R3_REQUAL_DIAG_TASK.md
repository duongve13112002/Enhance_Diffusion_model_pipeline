> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-REQUAL-DIAG attempt 1 (Qwen 1536 RAM admission, SDXL marker)

Agent: `sonnet-requaldiag` (DevOps/AI Engineer, Claude Sonnet 5.5, effort high). CPU only; no GPU, model load, live run or git write. Requirements: R3 requalification (R-IDs per `tasks/REQUIREMENTS.md`, unchanged). Worktree `r3-requaldiag`, branch `r3-requaldiag-20261011`.

**Result:** Problem A is a correct refusal plus one operator error (10b), not a code defect. Problem B needs no re-acquisition; one supported offline command rewrites the marker. The only file changed is `tests/unit/test_editor_artifacts.py` (new regression tests). No runtime source changed.

## Research evidence

| # | Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|---|
| 1 | `resource_envelope.py:739-741` | summary | `effective_host = min(requested_host, min(total, int(total*fraction)))`; refuse if `inventory.host.available_bytes < effective_host`. One count, no parent subtraction, no double counting. | code inspection |
| 2 | `resource_envelope.py:891` (`_windows_memory_status`) | summary | Probe is Win32 `GlobalMemoryStatusEx.ullAvailPhys` (available physical RAM, standby included), point in time, taken in the child at `invoke()`. | code inspection |
| 3 | `editor_service.py:1124`, `qwen21_qualification.py` ~1201, ~1883 | summary | Child builder calls the live probe; the parent HTTP qualifier uses `_recompute_envelope` (no live probe). 11/11b use the same `qwen21_service_from_settings` builder as 10, so they share the same refusal site. | code inspection |
| 4 | `owned_service_diagnostics.py` `run_with_diagnostics` (~217-262) | summary | `owned_child_setup_refused` is emitted for any exception from `invoke()` after `child_started`; the redacted vocabulary carries no numbers or exception type. | code inspection |
| 5 | `qwen21_qualification.py:1977,1994`; `cli.py:1621-1637` | summary | `output.mkdir(exist_ok=False)` then `open("xb")`; `OSError` is mapped to the generic `{"status":"failed","reason":"qwen21_http_qualification"}`. | code inspection |
| 6 | `runs/r3-gpu/20261011-025305/**` (logs, `tools/step.ps1`, chain status) | raw | Runner waits for `\Memory\Available MBytes` >= 17500 MiB (17.09 GiB) before each step; rows 8, 9, 12, 13 passed, 10 and 11/11b refused. | runtime evidence (read only) |
| 7 | `.tmp/requaldiag/probe_admission.py` (deleted) | raw | Arithmetic with `qwen-image` / `qwen-image-2048` route settings and a probe double reproduces: 16 GiB budget refuses at available < 16.000 GiB, admits at >= 16.000 GiB. | reproduced (double, not live) |
| 8 | `model_artifacts.py` `ensure` (1329-1342), `verify`, `_adopt_exact_local_files` (1469-1492), `_verify_directory` (1707-1748), `_write_manifest_marker` (1751) | summary | See Problem B. | code inspection |
| 9 | `editor_artifacts.py` `bootstrap_sdxl_inpaint_snapshot`, `verify_sdxl_inpaint_snapshot`; `cli.py:1141` `_editor_bootstrap` (command `editor-bootstrap`, `cli.py:289`, dispatch `cli.py:2303`) | summary | Supported marker-writing path. | code inspection |
| 10 | `configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json` vs `models/` SDXL directory | raw (read only) | 18 files, all fp16 safetensors, manifest ends with `"weights_variant": "fp16"`; every present file matches size and sha256; no unexpected file. Only difference to the marker is the missing `weights_variant` key. | inspection of local files |

## Problem A: Qwen 1536 RAM refusal

**Counting (rows 1-4 above).** Available RAM is counted once, by the child, at `invoke()` time, as `ullAvailPhys` (free + standby). The parent's footprint is not subtracted explicitly: it is simply already missing from `ullAvailPhys` when the child probes. Committed memory is not used. There is no double counting.

**Cause of row 10 (reasoned from measured numbers).** The runner starts a step once available RAM >= 17.09 GiB. Before the child probes, the parent plus child process tree already holds 1.211 GiB (row 10 log), so the child sees about 15.88 GiB < 16.000 GiB budget and refuses. The 16 GiB budget is correct (`weellm_ram_budget_gb`, `maximum_ram_fraction` 0.85 of 31.636 GiB, so the ceiling is 26.9 GiB and does not clip it); the wait threshold has only 1.09 GiB of headroom over the budget, which is less than the tree it creates.

**Rows 11/11b (same code path, magnitude not proven).** Same builder and same `SETUP_REFUSED` event (row 3, 4). The tree there was about 0.70 GiB, so at the 17.09 GiB threshold the child would see about 16.39 GiB and admit. A refusal therefore needs other host consumers or drift of more than about 0.39 GiB between the wait and the probe (system activity, standby shrink, a neighbouring process). The redacted child log carries no number or exception type, so this is **reasoned, not proven**. Assumption: the exception is `ResourceAdmissionError` (host RAM message); no other `invoke()` failure was found in the logs, but the log cannot exclude one.

**Row 10b is a different cause.** 10b reused the output directory `qwen-http`, which already existed after row 10. `output.mkdir(parents=True, exist_ok=False)` (`qwen21_qualification.py:1977`) raised `FileExistsError`; `cli.py:1621-1637` mapped it to the generic failure. The parent failed before spawning any child, so admission never ran. This explains why 10b failed with about 18 GiB idle RAM.

**Classification.** Rows 10, 11, 11b: correct refusal (headroom below budget); the Qwen 1536 HTTP/images-edit routes stay unqualified on this host until a run with enough free RAM passes. Row 10b: operator/runner error (reused output directory), not a refusal. No defect in admission; the budget was not lowered and admission not bypassed.

**Fix or residual.**
- Runner (PM-owned, no code): require available RAM >= budget + peak parent/child tree + a margin of the observed drift, e.g. the 16 GiB budget + 1.3 GiB tree + >= 1 GiB margin = about 18.3 GiB (assumption: sized from the measured trees above, not a tested value). Idle RAM was about 18 GiB, so close other consumers first or the 16 GiB route may not be reachable on this host. Use a fresh output directory per attempt (10b).
- Residual (not changed): the refusal message contains no measured numbers, so a future refusal cannot be proven from the log. A fix would put available and required bytes into the `ResourceAdmissionError` message and a redacted numeric field in the diagnostics. It touches `resource_envelope.py`, which is in the source-hash lists of `embedding_live_smoke`, `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification`; editing it would stale all of those requalified reports. Recommended only as one batched change before the next full requalification, not now.

## Problem B: SDXL marker

**Cause.** The marker written before commit 3312090a (R3-PREC) lacks `weights_variant`; `_verify_directory(require_marker=True)` compares it to `manifest.as_dict()`, which includes `weights_variant: fp16`, and raises "artifact manifest marker does not match" (`model_artifacts.py:1739-1740`).

**Supported command (PM to run; not run by me):**

```
.venv\Scripts\python.exe -m image_correction editor-bootstrap --project-root . --config configs/dev.yaml --download
```

Code path: `_editor_bootstrap` (`cli.py:1141`) -> `bootstrap_sdxl_inpaint_snapshot` -> `ArtifactBootstrapper.ensure` -> `verify` fails with `ArtifactVerificationError` -> `_adopt_exact_local_files` (`model_artifacts.py:1469`) -> `_verify_directory(require_marker=False)` re-hashes every file (size + sha256, no extras, no symlinks) -> `_write_manifest_marker` writes `manifest.as_dict()` canonically (atomic `os.replace`). Only if that re-verification fails does `ensure` consider a download, and it refuses to replace a configured directory that has content (`ArtifactBootstrapError`).

**What it proves.** Offline: with all 18 files present and matching, no download request is made (`--download` only permits it; `config model_setup` already allows download). The marker then equals the tracked manifest, and a following `verify` passes, so row 1 can rerun. If any file did not match, the command would fail closed rather than re-download over it (then re-acquisition would be required). Facts checked by me (row 10): files present, size and sha256 match, only `weights_variant` is missing. Do not hand-edit the marker.

**Tests added (CPU, fixture manifest, `tests/unit/test_editor_artifacts.py`):**
- `test_stale_marker_over_exact_files_is_rewritten_offline_after_full_reverification`: stale marker fails `verify`; bootstrap with `allow_download=False` makes no download request, rewrites the marker to equal `manifest.as_dict()`, and `verify` then passes.
- `test_stale_marker_over_changed_files_is_never_rewritten_or_replaced[False/True]`: a same-length byte flip under a stale marker raises (`ArtifactDownloadDisabledError` / `ArtifactBootstrapError`); no download; marker and file unchanged.

## Configuration audit

None. Only a test file changed; no setting, default, schema or literal added in the changed path. Test literals are `test-only`. Configuration impact: none, because no runtime source changed (reason: no defect in admission or marker code was found). Evidence-hash impact: none (`test_editor_artifacts.py` is referenced by no source-hash list under `src`, `configs` or `tasks/*.json`; `resource_envelope.py` and `model_artifacts.py` untouched).

## Checks

All on `tests/unit/test_editor_artifacts.py`, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = worktree `src`; import origin asserted: `...\.tmp\worktrees\r3-requaldiag\src\image_correction\__init__.py`. Run through `test_slot.py`.
- pytest: `15 passed, 1 skipped` (skip: directory symlinks unavailable on this host, pre-existing test).
- flake8: no output, rc 0.
- ruff check: `All checks passed!`
- ruff format --check: `1 file already formatted`
- mypy (win32 and linux): the project `[tool.mypy] files` covers `src/image_correction` only, which is unchanged (so the CI mypy result is unaffected). Run on the test file directly it reports 11 errors (8 on the unmodified file); the new code adds only `tests/unit/test_editor_artifacts.py:269: Returning Any from function declared to return "Path" [no-any-return]`, the same class as the existing errors at lines 49, 107 and caused by `image_correction` resolving as untyped in that ad-hoc invocation. I did not run the project mypy over `src` (not changed; `not_run`).

## Mutants (copied allowlisted tree `src tests prompts configs contracts scripts tasks`, focused file only, one worker)

| Mutant (in `model_artifacts.py`) | Result |
|---|---|
| M1 `_adopt_exact_local_files` skips the marker write | killed |
| M2 adopt calls `_verify_directory(require_marker=True)` | killed |
| M3 `ensure` skips adoption | killed |
| M4 sha256 comparison disabled | killed (after I made the tamper same-length; first version survived) |
| M5 size check disabled | survived: equivalent, the sha256 comparison still rejects any change (size is only a fast pre-check) |
| M6 marker written without `weights_variant` | killed |
| M7 "refuse to replace configured content" guard disabled | killed |
| M8 marker comparison ignores `weights_variant` | killed |
| M9 unexpected-file check disabled | killed |

8 killed, 1 equivalent survivor, none replayed because the target did not change after the tamper fix.

## not_run

- Live marker rewrite on the real `models/` SDXL directory (PM runs the command above); no real hashing of the 18 fp16 files by me beyond the read-only comparison (row 10).
- Any live Qwen 1536 child, RAM probe on the host, GPU or HTTP run; the probe in row 7 used doubles and is not live evidence.
- Exact exception of the 11/11b children (redacted; unprovable from logs).
- Project mypy over `src`, full test suite (worktrees do not run it; CI is canonical).
- Reviewer mutants, second-family review.
- Fault injection on the runner itself.

## Notes for PM

- `tools/agent-workflow/TASK_WFTOOLS3.md` shows as modified in this worktree (CRLF/control-character change, modified 13:18). I did not touch it; do not include it in any commit from this branch unless intended.

## Handoff

- **Current status:** Diagnosis complete; one test file changed; checks green except the noted ad-hoc mypy class; scratch under `.tmp/requaldiag` deleted at the end.
- **What was already done:** Traced the admission counting and the refusal path; reproduced the arithmetic with doubles; identified 10b as a reused output directory; verified the marker/manifest difference and the fp16 files; added 3 test cases; ran 9 mutants.
- **What the next agent must do:** PM runs the `editor-bootstrap` command, then `verify` and reruns row 1. For Qwen 1536: use a fresh output directory per attempt and a runner wait threshold above budget + tree + margin (about 18.3 GiB, an assumption), or free host RAM first; rerun rows 10, 11, 11b. Optionally batch the refusal-message-with-numbers change into the next full requalification, accepting the stale hashes.
- **What must not be repeated:** Do not lower the 16 GiB budget or bypass admission; do not hand-edit the marker; do not edit `resource_envelope.py` now (it stales five requalified reports); do not reuse `qwen-http` as an output directory; do not redo the counting trace.

## PM integration note

- 2026-10-11 13:29: PM ran `editor-bootstrap --project-root . --config configs/dev.yaml` first (verify only, exit 2 `editor_artifact_verification`, expected), then with `--download` (exit 0, `artifact_verified` true, anonymous, no model load, 9 s); a following verify-only run passed. Only `.artifact-manifest.json` changed in the SDXL directory (file timestamps checked). SDXL rows 1-3 can be rerun in the next GPU window.
- Qwen 1536 HTTP/images-edit: accepted as a correct refusal on this 16 GB-budget host (residual); rerun only with more free RAM and fresh output directories.
