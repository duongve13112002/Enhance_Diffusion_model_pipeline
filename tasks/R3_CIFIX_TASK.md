# R3-CIFIX, attempt 1: make the R3 batch branch CI green

- **Role / model:** Developer-QA, `sonnet-cifix`, Sonnet 5.5, effort high (set by the brief).
- **Worktree / base:** `.tmp/worktrees/r3-cifix`, branch `r3-cifix-20261011` at `68d326d9`. No git writes; the PM stages and commits.
- **Evidence input:** local full suite at `a8fc955b` (34 failed, 24401 passed, 138 skipped; `.tmp/pm-state/ci-full-a8fc955b.log`) and CI run 38113372201.
- **Requirements:** R3 CI hygiene; no new R-ID. **Research required before code:** answered below.
- **Configuration impact:** None. One example profile was re-mirrored from `dev.yaml` (data copied, no new key, no runtime default, no schema change); no product line changed.

## Result

34 local failures = 3 stale pins/mirrors (one bug class) + 31 order-dependent (one root cause). All 34 pass. The CI-only error block (about 1641 E on Windows, 1699 E on Ubuntu, about 50 F) is **not reproduced and not explained**: `not_run: needs CI log` (see below).

## Research evidence

| Question | Source | Raw/summary | Finding | Class |
|---|---|---|---|---|
| What does real torch 2.14.0 do for `cudnn.allow_tf32` and `cudnn.conv/rnn.fp32_precision`? | Installed `torch 2.14.0+cu130` in the canonical `.venv`, probed by script | raw output | Default conv/rnn is `tf32`. `allow_tf32 = False` maps to `("none","none")`, `True` to `("tf32","tf32")`. The owned `ieee` state cannot be restored through the boolean. | experiment |
| What baseline does the owner require? | `src/image_correction/resources.py:514-537` (`initialize_owned_torch_precision`) | raw | With an existing owner, cudnn must equal `(tf32,tf32)` or `(ieee,ieee)`, else `owned baseline drifted`. | source-verified |
| Is there a precedent for restoring real selectors in tests? | commit `643c06ce` (DINO leak fix), `tests/support/precision.py::preserved_real_torch_precision` | raw | Same class: real-torch selectors leaking across tests in one xdist worker; precedent restores exact strings. | source-verified |
| What changed in `dev.yaml`? | `git show f3724b38` (R3-GPU-BATCH run 1 evidence rebind) | raw diff | 14 lines: flux/qwen capability paths+hashes, concurrency evidence, http evidence, `output_directory`. | source-verified |
| Is the stale digest exactly the pre-rebind file? | `load_runtime_settings` + `runtime_config_sha256` on `git show f3724b38^:configs/dev.yaml` and on the working file | experiment | Pre-rebind file -> `c0d681ec...` (the old pin); rebound file -> `15de59d2e57bd943d24db99f72f0d8e97cbb9251e02ad91ab59cb864987b1a31`. | experiment |
| Which tests isolate the process-wide owner? | `tests/conftest.py::labelled_precision_unit_ownership` | raw | Autouse isolation covers only files in its `selected` set; every other file shares the worker's real state. | source-verified |
| What does CI run? | `.github/workflows/cpu-ci.yml` | raw | `pytest -q -n 2 --durations=30 -m "not serial_lifecycle"`, then `-m serial_lifecycle`; no `-rfE`/`-v`. | source-verified |

## Failures

| # | Test(s) | Root cause | Bug class | Fix | Files |
|---|---|---|---|---|---|
| 1 | `test_auto_reference_off_golden::test_off_mode_profile_digests_include_explicit_verifier_trust[configs/dev.yaml]` | `f3724b38` rebound evidence in `dev.yaml`, so its digest changed; the pin was left at the pre-rebind value (proved: old file hashes to the old pin). | Test pins or mirrors `dev.yaml` content and is left stale after a rebind | Re-pinned with the output of `runtime_config_sha256` (project digest function, not hand-edited) | `tests/unit/test_auto_reference_off_golden.py` |
| 2 | `test_auto_reference_a9::test_retry_digest_changes_only_in_auto_mode[configs/dev.yaml]` | Same pin (`EXPECTED_PROFILE_DIGESTS` is shared). | same | Fixed by #1 | same |
| 3 | `test_r3_gen_8gb_profile::test_example_differs_from_dev_only_in_the_documented_fields` | The example must equal `dev.yaml` apart from the documented fields; the 14 rebound lines were not mirrored. | same (mirror of `dev.yaml`) | Copied the 14 changed values from `dev.yaml` into the example. The four flux2-klein listener `service` evidence keys stay unchanged: the example keeps its documented zero digests (`runs/r3-ready-8gb/`). | `configs/evaluation/r3-gen-8gb.example.yaml` |
| 4-34 | 31 tests: flux2_smoke (6), embedding_live_smoke (5), sam3_parity (4), flux2_service_concurrency_smoke (2), private_flux_evaluation (2), embedding_server (2), knowledge_server (2), flux2_reference_smoke (2), and 1 each in qwen21_capacity_one, sprint4_failure_contracts, r1_local_routes, embedding_gemma2_config, managed_service_server, loopback_composition_security | `configured_cudnn` restored cudnn only through the boolean `allow_tf32`. After an owned `ieee` run, real torch was left at `("none","none")`; the restored real `_TF32_OWNER` of an earlier in-process startup then failed `owned baseline drifted`. The `assert 1 == 0` and `[] == [True]` failures are children and callers returning 1 on that caught `TorchPrecisionError`. A second leak of the same kind: `test_real_cpu_scope_restores_exact_matmul_mode_and_cudnn` (real torch) wrote selectors and never restored them. | Process-wide global state (torch selectors plus owner) leaking between tests in one xdist worker | `configured_cudnn` saves and restores the exact entry `conv`/`rnn` strings; the real-torch test runs under the existing `preserved_real_torch_precision` through a fixture | `tests/support/precision.py`, `tests/unit/test_r3_precision_fix1.py` |

**Reproduction.** A single combined order (owner, polluters, then victims) passed even before the fix, because a later test restores state. Per-victim pairs (owner-starting test, `test_sam3_adapter`, victim) reproduced the failures and matched the CI counts exactly; they passed after the fix.

## Class sweep

- Direct writes of `cudnn`, `allow_tf32` and `fp32_precision` across `tests/`: all go through `configured_cudnn`, the fake `precision_backends`, or `preserved_real_torch_precision`, except the one real-torch test fixed above.
- Leak-watch plugin (scratch, removed) over 31 torch-related files: after the fix it reports only the deliberate real-owner startup in `test_b3_correction_setup::test_all_six_overlay_loaders_and_real_compositions` (kept; the restored state is now valid).
- Fake-torch tests (`test_r3_precision_merge.py` and others) never touch real state.
- Profile pins and mirrors: `EXPECTED_PROFILE_DIGESTS` checked for all nine profiles (only `dev.yaml` changed, as expected); the other `dev.yaml` mirrors (`r3-gen-8gb` example) checked by its own test.

## Observation, no change (selective-run artifact)

`test_r3_precision_a2_fix1::test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]` fails when run with `test_r3_precision_fix1.py` but without any file that imports `embedding_gemma2_backend` at collection. Cause: the conftest autouse double replaces `resources.require_owned_torch_precision` during a selected test, and the backend module, imported for the first time inside that test, binds the double permanently (probe: `g.require_owned_torch_precision` was `labelled_precision_unit_ownership.<locals>.owned_require`). In the full suite every worker collects all files, so the module is imported before; adding `test_embedding_gemma2_backend.py` to the selection passes. Not introduced by this change (the failing path does not use `configured_cudnn`); it only matters to anyone running a hand-picked subset. A hardening fix would import the backends in the fixture before patching; left to the PM as a separate P3.

## CI-only error block: `not_run: needs CI log`

- Both jobs show about 1641 E (Windows) and 1699 E (Ubuntu) plus about 50 F, in a log cut off by the time limit; no test names. The clusters match across OSes and map approximately (xdist order is fuzzy) to `test_b3_*`, `test_claude_config`/`test_claude_roles`, `test_generation_acceptance`..`correction_lifecycle`, `test_generation_enhancement`..`index_heads`, `test_generation_pipeline_failures`, `test_missing_object_placement`.
- Hypotheses checked and **not supported**: (a) older SQLite in the CI `pysqlite3==0.6.1` wheel than the `3.51.3` floor. `docs/dependencies-and-environments.md` records the 0.6.1 wheels measured at 3.53.4, and CI hash-checks the wheel, so this is unlikely (not proved; the CI wheel cannot be inspected offline). (b) `tests/conftest.py::project_tmp` strict teardown: no environment-specific input found.
- Cannot be reproduced locally; the local run at `a8fc955b` had 0 errors. The E count is large because one failing fixture or teardown errors many tests.
- **Recommendation to the PM:** change the CI pytest invocation to print names even on a timeout (`-rfE` plus `--tb=line`, or `-v`) and cap the step with `timeout-minutes` below the job limit; re-run once. The local full suite took 1:00:34, near the 60 min Windows job limit, so a time-limit cut is likely part of the cause of the truncated log.

## Checks

| Check | Result |
|---|---|
| `image_correction` import origin | resolves to the worktree `src` |
| Grouped run, `-n 2`: the 17 failing files plus 4 precision files, sam3 adapter, b3 setup, digest/profile tests, gemma/qwen embedding backend | 1155 passed, 12 skipped, 0 failed |
| flake8 on the 3 changed Python files | no output, rc 0 |
| `ruff check` on the 3 files | `All checks passed!` |
| `ruff format --check` on the 3 files | `3 files already formatted` |
| `mypy --platform win32` / `--platform linux` (project config) | `Success: no issues found in 253 source files` (both) |

## Not run

- Full suite (CI Ubuntu run is canonical; worktrees never run it).
- Mutants: no product line changed (tests, test support and one example config only).
- CI-only E block: needs the CI log (above).
- Windows and Ubuntu CI re-run: PM pushes.
- GPU, live-model, Claude/Gemini and network tests: not in scope.
- Lessons-learned entry: PM at acceptance. Suggested text: "A test helper restoring real torch state through a lossy setter (boolean allow_tf32) leaves a state the next owner check refuses; restore exact selector strings, and every test that touches real torch selectors must run under `preserved_real_torch_precision`." And: "After an evidence rebind of `dev.yaml`, re-pin `EXPECTED_PROFILE_DIGESTS` with `runtime_config_sha256` and re-mirror the `r3-gen-8gb` example."

## Configuration audit

| Value | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `dev.yaml` digest pin | n/a (test pin) | `runtime_config_sha256` | `configs/dev.yaml` | the two digest tests | test-only |
| 14 evidence/path values in the 8gb example | `editor`, `generation` evidence blocks (as in `dev.yaml`) | existing schema, unchanged | `configs/evaluation/r3-gen-8gb.example.yaml` | `test_r3_gen_8gb_profile` | artifact-bound (copied from the GPU batch rebind, none hand-made) |

No profile, runtime default or evidence-hashed source file changed, so no qualification report is made stale.

## Handoff

- **Current status:** all 34 local failures fixed and verified in groups; lint and mypy clean; CI-only E block unexplained.
- **What was already done:** the fixes above, the class sweep, and checks. Scratch removed.
- **What the next agent must do:** the PM stages and commits the 4 changed files plus this task file (not `tools/agent-workflow/TASK_WFTOOLS3.md`, which was already modified and is not part of this task); push at the R3 batch merge; read the CI result; if the E block remains, get names via the CI change recommended above.
- **What must not be repeated:** the adversarial combined-order reproduction (passes even pre-fix; use per-victim pairs); hand-editing digests; treating the 31 as 31 separate bugs.
