> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GPU-PREFLIGHT review (Claude), decision 337(2); R-254, R-255

- **Role:** `opus-preflight-rev`, fresh reviewer, Claude Opus 5.5, effort high. Read-only apart from this file. Scope `git diff c2b90ee6 e8c8d7eb` (38 files).

## Step 0

### Unknowns
1. Does `GpuLeaseManager.acquire` with policy `dedicated`, timeout `None` really try once without waiting, and what does it write/delete (marker, stale cleanup)?
2. Does the `_verify_file` swap reach every verifier call path (callers bound by name vs. module attribute), and can a concurrent caller observe the swap?
3. Can any check yield `pass` when nothing was verified (remote services, empty group lists, missing runtime profile)?
4. Does every `scripts/` entry point call `enforce_preflight` before the first model load / server start / paid call / output write, including resume and CPU-mode branches?
5. Do credential paths ever reach a print, log or error text, and is containment enforced?

### Plan
- Read `gpu_lease.py` acquire/release, `model_artifacts` call sites of `_verify_file`, `ProjectPaths.resolve`, credential path resolution in `config.py`.
- Read each wired script diff; check gate order and argument requiredness.
- Up to 3 mutants on riskiest lines; focused tests via `test_slot.py`, `-n 2`, scratch copy under `.tmp/rev/`.
- **Finish line:** every check item 1-7 of the brief has a coverage row; findings with evidence; verdict ACCEPT or RETURN.

## Verdict: RETURN (one P2)

## Findings

### F1 (P2, blocking): a local-GPU run passes with the lease and resident checks skipped

- **Bug class:** fail-open binding (identity/binding); a `not_checked` row stands in for a check that applies to this run.
- **Where:** `src/image_correction/gpu_preflight.py:452-457` (`_check_binding` refuses `gpu_ids` only for a run with no local model, never an empty list for a local one); `:715-720` (`_check_gpu` then reports both rows `not_checked` with "no local GPU work in this run"); entry points that pass no `gpu_ids`: `scripts/count_verifier_qualification.py:198`, `qwen21_condition_size_compare.py:413`, `wp10_vlm_live_requalification.py:402`, `wp13_qwen_live.py:385`, `wp8_editor_comparison.py:237`.
- **Reproduced** (scratch copy, `test_slot.py`, double lease probe that raises `GpuLeaseConflictError`): profile `run_kind: count_verifier_qualification`, `artifact_groups: [sam3]`, `gpu.gpu_ids: []`; binding `groups=("sam3",)`, `gpu_ids=None`. Output: `gpu_lease NOT_CHECKED no local GPU work in this run`, `gpu_processes NOT_CHECKED ...`, `PREFLIGHT PASS`; the lease probe was never called.
- **Observed vs expected:** observed PASS while a holder owns the GPU lease, for a run that loads SAM 3 locally (`RunKindSpec.local_gpu=True`). Expected: refused (`binding_mismatch`), because the run starts local GPU work. The detail text is false. `docs/gpu-execution.md` also says `binding` compares "GPUs as the entry point"; that holds only for `sam_count_dump` and `r3_e2e_count_sets`.
- **Sibling forms:** the same kinds also accept a non-empty but wrong index (the profile says `[1]`, the runtime profile's model runs on GPU 0). The lease and resident rows then check the wrong GPU. This is reasoned, not reproduced, and is the same root cause: `gpu_ids` is not bound to what the run uses.
- **Minimal fix:** in `_check_binding`, add a mismatch when `spec.local_gpu` and the run needs a local model (`binding.groups` non-empty, or `binding.groups is None` and `profile.artifact_groups` non-empty) and `profile.gpu.gpu_ids` is empty. Add one refusal test per affected kind. Preferably, each entry point also binds `gpu_ids` from its runtime profile's device ids, as `sam_count_dump` does. Otherwise correct the doc sentence and record the wrong-index case as a residual.

### Nonblocking (P3)

| # | Class | Where | Note |
|---|---|---|---|
| P3-1 | Q5 letter vs. existing semantics | `scripts/r3_e2e/generate_count_sets.py:1960` | `resume=True` is unconditional. The generator resumes implicitly; it has no resume flag. Q5 says "own resume flag". The identity check (manifest of the same `set_id`) is sound, but the PM should confirm the deviation. |
| P3-2 | resident check skips unknown names | `gpu_preflight.py:757` | A compute app whose `process_name` is `[N/A]` (e.g. a container without PID visibility) is ignored. Only the memory limit still catches it. Fail-closed alternative: count it as resident unless allowed. |
| P3-3 | mixed local/remote rows | `gpu_preflight.py:580-583`, `:358` | A group with one local and one external profile reports `pass`. The `not checked` part appears only in the detail text. |
| P3-4 | credential vocabulary | `gpu_preflight_profile.py:101` | The name pattern refuses the loader's `editor_route:<id>` and `openai_images_route:<id>` names, so those route keys cannot be required. This blocks such checks; it does not cause a false pass. Also, the audit row "cloud-route examples" is inaccurate: every example has `required_credentials: []`. |
| P3-5 | crash instead of a row | `gpu_preflight.py:673`, `:703` | A `PermissionError` from `iterdir()` or `is_file()` propagates, contradicting "raises nothing for a bad input". It still fails closed, because the entry point stops before it starts anything. |
| P3-6 | try-acquire window | `gpu_preflight.py:239-244` | The instant-long lock can make a `dedicated` service that acquires at the same moment return `gpu_lease_conflict` (503). This is inherent to the try-acquire design the PM approved in Q4. Worth one line in the docs. |
| P3-7 | standalone binding | `scripts/gpu_preflight.py:33` | The binding is built from the profile itself, so the `binding` row cannot fail there. The docstring says so; the row text "matches what this run starts" overstates it. |

## Coverage

| Dimension (brief item) | Result | Evidence |
|---|---|---|
| 1 Credentials | clean | `_check_credentials` only calls `Path.is_file()` and prints names only. The paths come from the loader's `_resolve_direct_secret` (`config.py:10202-10558`), so containment is the loader's. Nothing reads, hashes or logs a key. The test guards `read_text`, `read_bytes` and `open`. |
| 2 Lease: zero-wait, release, no steal | clean | `dedicated` mode: `_limit` returns `now` (`gpu_lease.py:515`), so there is one `_try`, then `GpuLeaseConflictError`. No waiter marker is written (the raise comes before `_marker_enter`) and no stale-marker deletion. A partial set is closed (`:553`). On release failure the descriptor is still closed (`:241-245`). |
| 2 `nvidia-smi` | clean | `subprocess.run(timeout=…)` kills and reaps only its own child on timeout (stdlib). Two read-only queries; scrubbed env; nothing signalled. |
| 2 Disturbing a live service | P3-6 | A holder is never touched. |
| 3 `_verify_file` swap | clean (assumption documented) | It is the only call site (`model_artifacts.py:1744`, through the module global). Every preflight verifier uses `.verify()` (marker required, no writes), never `.ensure()`/`_adopt_exact_local_files`, so a size-only run never writes a provenance marker. It is restored in `finally` (mutant R2 killed). The swap is process-global: another thread in the same process would see it during the window. Entry points call it before any worker exists. |
| 3 size-only labelled as hashed | clean | `hashed` is derived from `artifact_check` (mutant R3 killed). The safetensors path says "verifier always hashes", which is true. |
| 4 Fail closed | **F1**; P3-2, P3-3 | Unknown run kind, missing/disabled profile, run-kind mismatch, failed runtime profile, missing verifier, unconfigured group, and missing `nvidia-smi` with `required` all fail. |
| 5 Wiring | clean | All 10 gates sit before model load, listener start, paid call and output write (checked in each diff). `--preflight-profile` is required, except for `qwen21_condition_size_compare` and `generate_count_sets`: there the CPU modes come first and the live path passes `None`, which `run_preflight` refuses (`gpu_preflight.py:792`). |
| 6 Decision 315 | clean | Every profile field is required, `extra=forbid`, no single-value `Literal`, no timeout/memory/index ceiling. Retained bounds (64 KiB, 512 chars, 16 profiles) are classified as parser limits. `RunBinding` defaults are code-API defaults, not deployment values. |
| 7 Platform | clean | `msvcrt`/`flock` through the shared lease; separators normalized in `_norm` and the process basename; `nvidia-smi` names with commas end up refused, never allowed. A path-case difference gives a false refusal, never a false pass. |
| Docs | F1 sentence | The `src/` smoke table and the stale-evidence list are present (Q3). |

## Checks run

- Probe F1: one scratch test (`test_slot.py`, `-o pythonpath=<copy>/src`, basetemp under the copy): passed, which demonstrates the defect.
- Mutants (scratch copy, `tests/unit/test_gpu_preflight.py`, `-x -n 2`): R1 lease policy `host_lease` with a 2 s wait: killed. R2 restore only on success (no `finally`): killed. R3 `hashed = True`: killed.
- `not_run`: the full suite and Ruff/mypy (author-run, no suspicion; decision 111); live `nvidia-smi` and lease (no GPU); a baseline rerun of the author's tests (the mutant runs passed every other test).
- Scratch `.tmp/rev/` deleted; nothing left running.

## Round 2 (delta `git diff e8c8d7eb fe7fe9dc`, decision 112(4))

### Verdict: ACCEPT

| Finding | Status | Evidence (fix round) |
|---|---|---|
| F1 empty or wrong `gpu_ids` | fixed | `_check_binding` refuses `gpu_ids=None` for every local-GPU kind. It also refuses an empty list when the run loads a local model; the set comparison then catches a wrong index. All 5 entry points (and the standalone script) pass `runtime_gpu_ids(...)`, read from the runtime profile. The attribute names exist in config: `segmentation.gpu_ids` is required for `managed_local` (`config.py:1729`), `local.gpu_ids`, and `vision.replica_device_groups()` (`:1163`). A profile that fails to load gives `None` and is refused. The doc sentence is corrected. |
| P3-1 resume flag | fixed (PM addition) | `generate_count_sets --resume` is off by default. A non-empty image directory is refused without it, both before the preflight and in the preflight binding (`resume=args.resume`). |
| P3-2 unknown resident | fixed (PM addition) | A blank name or one starting with `[` fails as `gpu_process_resident: pid <pid> <name or <no name>>`. Such a name can never be allowed, because the allowlist pattern cannot start with `[`. |
| P3-3 mixed local/remote | fixed | Any `not checked` part makes the row `not_checked`, with a `partly checked:` prefix. |
| P3-4 credential names | fixed (PM addition) | `_CREDENTIAL_NAME` accepts `editor_route:<id>` and `openai_images_route:<id>`; an unconfigured name still fails as `credential_not_configured`. The 192-character bound is a parser limit. |
| P3-5 crash instead of a row | fixed | An `OSError` on outputs gives `output_unreadable`; on a key file it gives `credential_missing`. |
| P3-6 try-acquire window | not changed (residual, design approved in Q4) | — |
| P3-7 standalone binding text | fixed | The row text now says the binding is caller-declared. The standalone script now derives its GPUs from the runtime profiles, so its binding can fail there. |
| Gemini: `_probe_lease` release | fixed | The lease is released through `with manager.acquire(...)` (`GpuLease.__exit__` calls `release`). |
| Gemini: compute-apps `maxsplit` | fixed | `split(",", maxsplit=len(columns) - 1)`, so a process path with a comma stays whole. |

**Regression scan of the changed lines:** none blocking.

- `runtime_gpu_ids` loads each runtime profile a second time. That is CPU only and bounded.
- P3 (new, nonblocking): a `managed_local` model on the CPU device has no GPU ids, so a local-GPU kind is refused as "gpu_ids are empty". This is a false refusal, never a false pass.

**Mutants** (scratch copy; `test_gpu_preflight.py` plus `test_gpu_preflight_entry_points.py`; `-x -n 2`; `test_slot.py`):
- N1, the empty-`gpu_ids` refusal disabled: killed.
- N2, the unknown-name check inverted to `known and ...`: killed.

**`not_run`:**
- full suite and Ruff/mypy (author-run, decision 111);
- live GPU, lease and `nvidia-smi` (no GPU here).

Scratch `.tmp/rev2/` deleted; nothing left running; no git writes.
