# R2 WP12-B2f: Review Follow-ups of WP12-B2e (CPU Phase)

Latest authority: **Attempt 4 (Astra 2)** below retires definitions-only exemptions after QA3 returned NOT READY. Attempt 3's 13-report re-run boundary remains unchanged. The user's final escalation explicitly requires the full CPU suite and forbids Git delivery.

## Task brief

- **Task name:** R2 WP12-B2f.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** medium-hard, because it edits evidence-hashed code.
  - Host: Codex through the Claude Code `codex` plugin (`task --write`), model `gpt-6-sol`, under decisions 75 and 81.
  - A later Opus agent runs the GPU re-qualification together with WP13.
- **Reasoning effort and reason:** `high`. The edits change served-evidence validation and reference geometry, and a silent mistake would stale or mis-validate evidence.
- **Preloaded skills:** none (Codex host). Follow this template's sections.
- **Objective:** close the WP12-B2e review findings recorded in `tasks/STATUS.md` (the WP12-B2e "Reviews" and "PM reconciliation" bullets). The CPU phase only; no live runs.
- **Current status:** B2e is committed at `ac2ada1`, and all bound evidence is current. These edits will stale it on purpose. The Opus GPU phase re-runs it once, after WP13's code is final.
- **What was already done:** both reviews, recorded in the STATUS entry, `tasks/R2_WP12_B2E_TASK.md` ("QA review") and `.tmp/codex-reviews/wp12b2e-adversarial-review.txt`. The QA probe scripts are in `.tmp/qa-wp12b2e/`.
- **Scope and affected files:**
  1. **Reference aspect distortion (Opus P3-3, Codex medium).** `src/image_correction/reference_downscale.py`, `planned_reference_size` and its callers: correction and both qualification harnesses.
     - Rounding each side down to the size multiple must not change the aspect ratio by more than a configured tolerance.
     - PM decision (pending user review): add a required, validated binding setting `reference_max_aspect_error`, the maximum relative error of width/height after rounding.
     - Set it explicitly in every profile that sets `source_size_multiple`; `0.02` is the PM-proposed value for dev and examples.
     - A reference whose best rounded size exceeds the tolerance is refused with a new code `reference_aspect_distorted` and provenance. It is never silently sent.
     - A larger rounded size that is closer in aspect is allowed if it stays under the cap and is never an upscale.
     - Tests: 31x1000 and 4000x120 at multiple 16 are refused; 1254x1254, 1000x1000 and 1536x1024 are unchanged (992, 1024 and 1536x1024 as before); a non-default tolerance is honoured; a missing setting fails validation.
     - Decide whether the managed listener needs the same check: it already refuses non-multiples, so it needs one only if the listener itself resizes. Record the decision.
  2. **Git-pinned runtime identity (Opus observation, Codex medium).** `src/image_correction/images_edit_served_evidence.py`, and the served report writer.
     - The served report must record the installed VCS commit, and whether the install is editable, for each Git-pinned distribution. This means the WeeLLM and Diffusers pins in `requirements*.txt`, read from each distribution's `direct_url.json`.
     - Composition compares them with the current installation, and with the pinned commits in the requirement files.
     - Refuse when they are missing or different.
     - Bump the served report schema.
     - Tests: a same-version install with a different commit is refused; missing provenance is refused; the matching case is accepted.
  3. **Geometry probe at small caps (Opus P3-4).** `src/image_correction/images_edit_qualification.py`: the served plan refuses a capped listener whose cap is below `2*m^2`, because its geometry-mismatch probe cannot pass. Add a failure test.
  4. **Definitions-only check (Opus P3-2, test only).** `tests/unit/test_evidence_hash_scopes.py`, `_offending_top_level` near line 481: also flag right-hand-side calls in plain assignments, decorators, class bodies with executable statements, and default arguments with calls. Use `.tmp/qa-wp12b2e/probe_definitions_only.py` as the reproduction. It must still pass on the current exclusions; if an exclusion now fails, report it rather than weakening the check.
  5. **Documentation.** Replace "aspect kept" with the exact rule and tolerance in `docs/editors.md`, `configs/README.md` and the `reference_downscale.py` docstrings.
- **Expected output:** code, tests, profile updates, docs, and the filled Completion report, Configuration audit and Handoff below. The Handoff also carries a precise GPU re-run list: every report that these edits stale, with the command for each.
- **Acceptance criteria:**
  - All new tests pass, and every changed behaviour has a copied-source mutation proof.
  - Every tracked profile loads.
  - The targeted test files pass.
  - Ruff, format, flake8, mypy and `git diff --check` are clean.
  - The stale-evidence list is complete. Compute it with the project's composition and binding checks (for example `.tmp/wp12b2e/` scripts or `scripts/`), not by guessing.
- **Constraints and security cautions:**
  - Main checkout. Before every Python command, set `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP`. Use `.venv\Scripts\python.exe`.
  - No GPU, no live service, no network, no installs, no commit, push or stash.
  - Never read or list `.secrets/`.
  - Do not re-bind or respell any evidence path or digest; the Opus GPU phase rebinds after the live re-run.
  - Do not compare profile digests (B2e decision 3).
  - Do not run the full suite; the PM runs it.
  - Another Codex task works in parallel in `.tmp/worktrees/wp13` on planner files and fixtures only. Do not touch `requirement_planner.py`, `prompt_segments.py` or planner fixtures.
- **What must not be repeated:** do not re-derive the B2e scope counts; do not re-run B2e evidence.

### Configuration impact

- **New:** `reference_max_aspect_error`, a required float in (0, 1). It goes in the reference binding schema in `src/image_correction/config.py`, next to `source_size_multiple` and `reference_max_pixels`. Set it explicitly in `configs/dev.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml` and any other profile carrying `source_size_multiple`. Its override and failure tests are listed above.
- **Changed:** the served report schema (Git provenance fields). This is protocol-bound.
- **Unchanged:** caps, multiples and listener settings.

## Completion report

- **Work completed:** Added the required, validated `reference_max_aspect_error` to every tracked and ignored local profile's Images Edit and local-editor blocks. The shared reference planner selects admissible adjacent size multiples and refuses excessive relative width/height error with `reference_aspect_distorted`. Correction retains a structured refusal record (reviewed reference ID/hash/size, rejected size, measured error and tolerance) in the result and summary. Both qualification harnesses use the same policy. The managed listener does not resize; its existing cap and multiple checks remain its boundary. The served report now records and compares PEP 610 Git commits and editable status for requirement-pinned WeeLLM and Diffusers; report kinds are served v6 and capacity-one v3. The served plan rejects a cap below `2 * source_size_multiple**2`. The excluded-module AST test now checks right-hand calls, decorators, class bodies and called defaults. Documentation was updated.
- **Result and evidence:** Focused core modules: 243 passed before the final refusal-summary and Git-install test additions; additional relevant route/adapter tests: 120 passed, route-field tests: 30 passed, private HTTP reference tests: 7 passed. Follow-up focused tests for the provenance, small-cap and installed-Git cases passed (5 and 2). All 58 profiles loaded. Copied-source baseline: 9 passed with mandatory import-origin assertion. Eight of eight copied-source mutants were killed: aspect bound (2 failures), refusal provenance (1), Git report comparison (2), small-cap probe (1), definitions-only right-hand calls (1), installed Git pin (1), result summary (1), and result consistency validation (1). Every mutant ran with `-o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/wp12b2f-mutants/src`; tracked source was never mutated. The project's binding check found zero digest mismatches; composition failed for the ten newly stale tracked reports listed below. Final targeted rerun and lint results are recorded in `tasks/STATUS.md`.
- **Important changes and reasons:** A fitting thin reference could otherwise be distorted by independent side rounding. The report's old distribution versions could not distinguish two Git commits of the same version. The `2*m^2` guard makes the geometry-mismatch probe possible before any live run. The stricter AST check passes all current exclusions after allowlisting only reviewed import-time constructors/decorators; no exclusion was removed.
- **Problems, risks and remaining work:** The GPU reports must be re-qualified and rebound once after WP13 is final. Existing ignored `wp9-*`/`wp10-*` local profiles and the 262,144-pixel diagnostic copy had stale or placeholder bindings before this task; no earlier evidence was repaired. The default CPU test suite, live GPU/cloud tests, Linux tests, candidate quality review and performance measurement were not run. No install, service launch, network request, commit, push or stash was performed. The checkout's pre-existing `.secrets/README.md` deletion and WP13 work were left untouched.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reference aspect tolerance for Images Edit bindings | `editor.openai_images_routes.*.reference_max_aspect_error` and `editor.openai_images.reference_max_aspect_error`; `config.py` to `OpenAIImagesEditConfig` | Required strict finite float in `(0, 1)`; correction checks it equals the resolved binding | Every applicable tracked profile, including dev and r1-private, explicitly uses `0.02` | `test_aspect_tolerance_is_required_and_validated`, `test_non_default_aspect_tolerance_is_honoured`, served-driver non-default `0.04`; aspect mutant killed | configurable |
| Reference aspect tolerance for native/local qualification | `editor.local_services.*.reference_max_aspect_error` in `config.py` | Required strict float in `(0, 1)`; a managed Images Edit binding must agree with its listener | Every local-editor block, including service examples, explicitly uses `0.02` | `test_http_harness_uses_non_default_listener_aspect_tolerance` proves `0.04` reaches `_capped_reference_request`; fixed `0.02` copied-source mutant killed | configurable |
| Adjacent-multiple selection, cap, no upscale and aspect refusal | Binding/local tolerance plus existing pixel cap and size multiple | `ReferenceCap` validates its inputs; planner checks cap and relative error; `reference_aspect_distorted` stops before transport | Existing caps/multiples and new tolerance in profiles | Thin-reference tests and `256x257` at 65,536/multiple 16 selecting `256x256`; floor-only copied-source mutant killed | safety-bound algorithm; refusal code protocol-bound |
| Aspect refusal provenance and summary | Derived from the reviewed reference and configured tolerance | Pydantic record; result accepts it exactly when the unsupported preflight has the refusal code | Same profiles as reference tolerance | `test_aspect_refusal_retains_reviewed_reference_provenance` tests both invariant directions; removed-check copied-source mutant killed | protocol-bound record and safety-bound result validation |
| Small-cap geometry probe minimum | Existing `max_pixels_per_reference` and `source_size_multiple` | Served plan requires at least `2*m^2` on a capped listener | Existing r1-private listener profile; no new setting | `test_plan_probes_a_capped_listener_s_three_reference_refusals` tests 256 refusal and 512 success; mutant killed | test-only probe geometry / safety-bound preflight |
| Installed Git identity | `requirements-flux-private-eval.txt` WeeLLM pin and `requirements-editor.txt` Diffusers pin; installed `direct_url.json` | Exact HTTPS source and 40-hex commit match pins; any mixed `vcs_info`/`dir_info` refuses; compliant file-URL editable install refuses as editable | Pinned requirement files, unchanged | Matching case, wrong/missing provenance, both mixed editable values and file-URL editable case; mixed-record copied-source mutant killed | artifact-bound pins and protocol-bound PEP 610 fields |
| Served report kinds | `MICRO_BATCH_REPORT_SCHEMA_VERSION` and `CAPACITY_ONE_REPORT_SCHEMA_VERSION` | Composition refuses old kinds and rechecks current runtime | Served qualification report writer, no profile default | Served-evidence tests and capacity-one report test | protocol-bound |
| Excluded-module definitions check | Test only (`test_evidence_hash_scopes.py`) | AST resolves allowlisted imports and unshadowed builtins; only exact equality-to-main guards pass | Not applicable | User-defined `field`, shadowed `compile`, imported alias, `!=` and other operators; name-only and main-guard copied-test mutants killed | test-only allowlist and fixture |

## Handoff

### CI portability

These identity checks are **portable CPU contract tests with labelled metadata doubles**, not evidence of the editor distributions installed on this host or a GPU host. The GPU re-run must record and validate the actual installed distribution versions, pinned VCS commits, editable status and endpoint identity before binding new served reports.

The B2f CPU CI failures in runs 36318762141 and 36320720111 came from environment-dependent tests. Served identity tests now use labelled distribution-version and PEP 610 `direct_url.json` doubles, including installed and absent cases; a separate assertion accepts either state in the real environment. The traced Qwen test uses a labelled resource-inventory double when composing its managed listener and retains its watched-function positive control. The adjacent served qualification tests also use the metadata double. No runtime configuration or implementation was changed for this repair.

- **Additional affected tests found:** `test_images_edit_qualification.py` and `test_images_edit_capacity_one_qualification.py` generate served reports that call `served_runtime_identity()`; both now use the same metadata double. The B2d–B2f test search found no further unguarded editor-install, GPU, or `nvidia-smi` dependency. Existing installed-runtime pin tests outside this change already skip when the optional distribution is absent.
- **Normal proof:** `.venv\Scripts\python.exe -m pytest -q -x -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-portable-c` on the four affected test files: 211 passed.
- **Simulated CPU CI proof:** the same four files: 211 passed. The command limited `PATH` to `.venv\Scripts`, checked that `nvidia-smi` was absent, and monkeypatched `importlib.metadata.version` and `distribution` to raise `PackageNotFoundError` for Torch, Diffusers, WeeLLM and the other optional editor distributions. The test fixture supplied labelled metadata doubles only inside the served-report contract tests. `shutil.which("nvidia-smi")` was also forced to return `None`.
- **Limits:** this was a Windows local simulation, not a fresh Ubuntu or Windows CI runner. The full suite and live GPU tests were not run.

### GPU re-qualification handoff

- **Current status:** CPU follow-up implemented and tested; GPU evidence is intentionally stale. Do not present this phase as live-qualified.
- **What was already done:** The ten newly stale tracked reports were computed with `.tmp/wp12b2c/check_composition.py` over dev, r1-private, native-mask and C06: four FLUX HTTP, one Qwen HTTP, four micro-batch served and one capacity-one served. `.tmp/wp12b2/verify_bindings.py` found zero digest mismatches: bytes and binding hashes still agree with the old reports, which fail their current source/schema checks. The four previously current ignored local profiles also fail on the same dev FLUX/Qwen HTTP reports; they add no unique report. The Qwen 1536 and 2048 base reports, Qwen service report and SDXL base reports still compose. The ignored 262,144 diagnostic copy failed composition already through its placeholder/mismatched route and is not a newly qualified release report.

  | Re-run step | Newly stale report |
  |---|---|
  | 1 | `runs/r2-wp12b2e/flux-http-reference/flux2-http-qualification.json` |
  | 2 | `runs/r2-wp12b2e/flux-http-dev/flux2-http-qualification.json` |
  | 3 | `runs/r2-wp12b2e/flux-http-eval/flux2-http-qualification.json` |
  | 4 | `runs/r2-wp12b2e/flux-http-c06/flux2-http-qualification.json` |
  | 5 | `runs/r2-wp12b2e/qwen-http-dev/qwen21-http-qualification.json` |
  | 6 | `runs/r2-wp12b2e/sdxl-images-edit/images-edit-qualification.json` |
  | 7 | `runs/r2-wp12b2e/flux-images-edit-dev/images-edit-qualification.json` |
  | 8 | `runs/r2-wp12b2e/qwen-images-edit-dev/images-edit-qualification.json` |
  | 9 | `runs/r2-wp12b2e/flux-images-edit-reference/images-edit-qualification.json` |
  | 10 | `runs/r2-wp12b2e/qwen-2048-images-edit/images-edit-qualification.json` |

- **What the next agent must do:** After WP13 code is final, make five separate project-local staged profile copies as mapped below. In each copy set only that listener's `http_qualification.output_directory` to its mapped directory, replacing `<fresh-run-id>` with one newly generated run identifier. Confirm `Test-Path` is false for **each of the five final output directory paths** immediately before its command; if one exists, choose a new identifier and restage that copy. The two dev commands use different copies because they need different output directories. Keep original profile bindings untouched until the reports have been reviewed. Run the ten commands below one heavy model at a time. Before **each** Python command set `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP`, and use `.venv\Scripts\python.exe`. Preserve the input SHA-256s and ordered reference SHA-256s below. Use fresh served `--output-dir` paths, inspect technical/visual evidence, recompute digests, rebind by whole-value replacement and rerun the binding/composition checks. The HTTP commands below use staged copies of the original profiles; all other arguments come from `runs/r2-wp12b2e/logs/04-13*.log`. The CPU phase has **not** changed the original profile output paths or any bound evidence path/digest.

  | HTTP command | Copy this original profile | Use this staged `--config` | Set its `http_qualification.output_directory` to this absent path |
  |---|---|---|---|
  | 1, FLUX reference | `configs/r1-private-flux-evaluation.example.yaml` | `.tmp/r2-wp12b2f-gpu-profiles/flux-reference.yaml` | `./runs/r2-wp12b2f/<fresh-run-id>/flux-http-reference` |
  | 2, FLUX dev | `configs/dev.yaml` | `.tmp/r2-wp12b2f-gpu-profiles/flux-dev.yaml` | `./runs/r2-wp12b2f/<fresh-run-id>/flux-http-dev` |
  | 3, FLUX native mask | `configs/flux2-klein-native-mask.example.yaml` | `.tmp/r2-wp12b2f-gpu-profiles/flux-native-mask.yaml` | `./runs/r2-wp12b2f/<fresh-run-id>/flux-http-native-mask` |
  | 4, FLUX C06 | `configs/r1-c06-three-route-evaluation.example.yaml` | `.tmp/r2-wp12b2f-gpu-profiles/flux-c06.yaml` | `./runs/r2-wp12b2f/<fresh-run-id>/flux-http-c06` |
  | 5, Qwen dev | `configs/dev.yaml` | `.tmp/r2-wp12b2f-gpu-profiles/qwen-dev.yaml` | `./runs/r2-wp12b2f/<fresh-run-id>/qwen-http-dev` |

  1. FLUX HTTP r1-private: `.venv\Scripts\python.exe -m image_correction flux2-http-qualification --config .tmp/r2-wp12b2f-gpu-profiles/flux-reference.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`
  2. FLUX HTTP dev: `.venv\Scripts\python.exe -m image_correction flux2-http-qualification --config .tmp/r2-wp12b2f-gpu-profiles/flux-dev.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`
  3. FLUX HTTP native-mask example: `.venv\Scripts\python.exe -m image_correction flux2-http-qualification --config .tmp/r2-wp12b2f-gpu-profiles/flux-native-mask.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`
  4. FLUX HTTP C06: `.venv\Scripts\python.exe -m image_correction flux2-http-qualification --config .tmp/r2-wp12b2f-gpu-profiles/flux-c06.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`
  5. Qwen HTTP dev: `.venv\Scripts\python.exe -m image_correction qwen21-http-qualification --config .tmp/r2-wp12b2f-gpu-profiles/qwen-dev.yaml --route-id qwen-image --prompt "Paint the mug cobalt blue." --seed-a 7 --seed-b 8 --confirm-live`
  6. Served SDXL dev: `.venv\Scripts\python.exe -m image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id sdxl-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9 --output-dir runs/r2-wp12b2f/sdxl-images-edit --prompt "Paint the mug cobalt blue." --seed 20260926 --strength 0.75 --concurrent-rounds 5 --poll-milliseconds 200`
  7. Served FLUX dev: `.venv\Scripts\python.exe -m image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id flux2-klein-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9 --output-dir runs/r2-wp12b2f/flux-images-edit-dev --prompt "Paint the mug cobalt blue." --seed 20260926 --strength 0.6 --concurrent-rounds 3 --poll-milliseconds 200`
  8. Served Qwen dev: `.venv\Scripts\python.exe -m image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-images-edit --source runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --source-sha256 681b5748acf0f35b0ac098ac0d63e6fdf5168db5f35e1b7a916ed4da109a496d --output-dir runs/r2-wp12b2f/qwen-images-edit-dev --prompt "Paint the mug cobalt blue." --seed 20260926 --concurrent-rounds 2 --poll-milliseconds 200`
  9. Served FLUX r1-private: `.venv\Scripts\python.exe -m image_correction.images_edit_qualification --project-root . --config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9 --reference runs/r2-wp12b2/inputs/flux-reference-0-1536x1024.png --reference-sha256 65dd1a61f662921112d19833291d3dc5dfbef44e96fe8dcd122256170c5003e5 --reference runs/r2-wp12b2/inputs/flux-reference-1-1536x1024.png --reference-sha256 0079b7418708a1c256161d536d03237165fc7869bd52c398a91c1ec97b2064ee --reference runs/r2-wp12b2/inputs/flux-reference-2-1536x1024.png --reference-sha256 3b93a8bfdebd36defc09289f3660adc5d2e075b0abd076a8987a2d6a59a8ae04 --output-dir runs/r2-wp12b2f/flux-images-edit-reference --prompt "Paint the mug cobalt blue." --seed 20260926 --strength 0.6 --concurrent-rounds 3 --poll-milliseconds 200`
  10. Served Qwen 2048 capacity one: `.venv\Scripts\python.exe -m image_correction.images_edit_capacity_one_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-2048-images-edit --source runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --source-sha256 37f899378923ff3596618030e64c9c98c0b215bdc3362c01d1d5986bfd7fd748 --output-dir runs/r2-wp12b2f/qwen-2048-images-edit --prompt "Paint the mug cobalt blue." --seed 20260926 --poll-milliseconds 200`

- **What must not be repeated:** Do not rerun Qwen base/service or SDXL base solely for B2f; their validators still pass. Do not rederive B2e scope counts, mutate tracked files for mutation tests, compare profile digests, read secrets, substitute evidence paths/hashes, or treat the current digest check as current qualification. Do not start a live run until WP13's hashed source edits are final.

### Attempt 2 (GPT-6 Sol, CPU acceptance repair)

- **Current status:** CPU acceptance repair passed the full Windows CPU suite. The five HTTP re-runs and five served re-runs remain GPU work with intentionally stale bound evidence.
- **Configuration impact:** No new operational setting. The existing required `reference_max_aspect_error` remains explicit and validated on both Images Edit bindings and local listeners. The local listener now has a direct non-default HTTP-path test; the configuration audit table above is updated with that proof. No profile value or evidence binding changed in this attempt.
- **Full-suite failure repair:** `test_external_openai_services.py` now declares `reference_max_aspect_error` in its shared settings helper, preserving the explicit-settings validator. The two `test_editor_route_profiles.py` cases now distinguish a current served report from an old-schema report, and require the old report to fail composition with the schema error. They do not accept a stale report as qualified.
- **Independent QA fixes:** The definitions-only test resolves allowlisted calls through imports and detects rebinding, with a local `field()` side-effect regression and main-guard operator cases. The formerly import-time `Sam3SmokeCase` matrix is built only when the SAM smoke command runs, so the strict exclusion check passes without adding a special exception. Installed Git provenance rejects mixed VCS/directory records and recognizes compliant file-URL editable records as editable refusals. The correction result requires the aspect record and refusal code together. The private HTTP test exercises a local `0.04` tolerance and rejects `0.02`; the rounding test requires `256x256` for `256x257` at cap 65,536 and multiple 16. CI identity tests are labelled portable contracts above. All five HTTP commands now name separate staged profiles with explicitly absent, fresh output directories.
- **Mutation proofs:** Copied sources under `.tmp/b2f-attempt2-mutants/` killed the fixed-`0.02` local listener (1 failed), floor-only rounding (1 failed), mixed Git provenance (2 failed), missing aspect-result invariant (1 failed), name-only AST allowance (1 failed) and wrong main-guard operator (6 failed). The mixed-Git copy includes the two pinned requirement manifests so the test reaches installed provenance. Each normal counterpart passed before mutation.
- **CPU checks:** Focused tests: 265 passed, 3 platform skips; later route/provenance/AST/SAM selection: 141 passed. Ruff check, Ruff format, flake8 and mypy pass on the Attempt 2 files. The first full-suite invocation used the shared `.tmp/pytest` base and encountered Windows access-denied fixture errors alongside the two stale-report tests. The final command was `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-b2f-attempt2-full`, with project-local `TMP` and `TEMP`: **`4662 passed, 28 skipped, 1 warning in 391.75s (0:06:31)`**. Scoped `git diff --check` passed; the whole-tree command could not inspect the pre-existing `.secrets/README.md` deletion because that path is inaccessible and was not opened.

#### Attempt 2 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Local HTTP reference aspect tolerance | `editor.local_services.*.reference_max_aspect_error` to `_capped_reference_request` | Existing strict float in `(0, 1)` and binding/listener agreement; request refuses above tolerance | `configs/r1-private-flux-evaluation.example.yaml` declares `0.02` | HTTP path test uses local `0.04`, checks `1024x960`, then refuses at `0.02`; fixed-value mutant killed | configurable |
| Adjacent rounding of a capped reference | Existing cap, multiple and tolerance | No upscale, cap bound and relative aspect-error bound | Existing reference profiles | `256x257`, cap 65,536, multiple 16 returns `256x256`; floor-only mutant killed | safety-bound algorithm |
| Aspect refusal/result coupling | Existing `reference_aspect_distorted` code and `ReferenceAspectRefusalRecord` | Result validator requires code and record in both directions | Existing correction profiles | Test removes record and removes code separately; removed-check mutant killed | protocol-bound refusal code and record; safety-bound validation |
| Installed Git provenance and editability | Pinned requirements and installed `direct_url.json` | Mixed `vcs_info`/`dir_info` refused; file-URL editable install refused before URL comparison; pinned HTTPS commit remains required | Existing pinned requirement files | Mixed true/false and compliant editable-file tests; mixed-record mutant killed | artifact-bound pins and protocol-bound PEP 610 fields |
| Excluded-module import-time calls and main guard | Test-only AST scope contract | Resolved import origin, no rebinding, exact `==` guard only | Not applicable | User-defined `field`, shadowed builtin, imported alias, `!=` and five other operators; both copied-test mutants killed | test-only |
| Fresh HTTP qualification output paths | Each staged profile's `http_qualification.output_directory` | GPU handoff verifies final path does not exist before each of five runs | Five separate staged copies mapped above; originals unchanged | GPU re-run required; CPU phase does not execute HTTP qualification | configurable; pending live evidence |

Quality review, GPU live evidence, installed GPU runtime identity and Git delivery remain not run. No bound evidence was re-written in Attempt 2. The task remains `TESTING` for the combined WP12-B2f/WP13 GPU re-run; the CPU repair is complete.

### Attempt 3 (Astra 1)

**Historical result superseded:** QA3 returned NOT READY with a class-creation-hook P1. Attempt 4 below retires this policy; the 13-report GPU handoff remains authoritative for report ordering.

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name / responsible role:** WP12-B2f escalation attempt 1 / primary Developer and self-reviewer, GPT-6 Astra.
- **Objective:** close QA2's remaining P1 with a definitions-only allowlist and copied-source mutation proof.
- **Current status:** DONE for the CPU P1 repair; the combined milestone remains TESTING pending independent review and GPU requalification.
- **What was already done:** read Attempt 2, QA2, the AST gate, scope manifests, project rules and lessons; confirmed the project Python/pip isolation.
- **Scope and affected files:** AST test, hash manifests in `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py`, B2f task and project continuity records. Protected WP13 files remain untouched.
- **Expected output / acceptance:** explicit statement/expression allowlist, all seven bypass regressions, positive controls, reclassified exclusions, exact stale-evidence inventory, killed copied-source mutant, full CPU suite final line.
- **Constraints and security cautions:** project-local TMP/TEMP before every Python command; no secrets access, installation, network, GPU, evidence rebinding or Git delivery.
- **What must not be repeated:** blacklist patching, broadening the allowlist for existing modules, or presenting CPU proof as live qualification.

#### Configuration impact

PM decision pending user review: enforce the supplied allowlist literally, including constants-or-names annotations even when postponed. None of the 16 existing exclusions meets all forms. Withdraw them and close each top hash scope over the newly reachable project dependencies. Source of truth: the three explicit implementation-file manifests above (capacity-one inherits the served list). This changes evidence identity, not operational settings, profiles or bound digests. Retained manifest filenames are protocol-bound; AST policy and regression literals are test-only. Full scope closure and digest mutation tests provide failure evidence. Reports hashing the modified manifest-owning files may also become stale; inventory before delivery using existing validators. No model/provider/device/resource/concurrency/quality/timeout/lifecycle default changes.

#### Completion report and Configuration audit

- **Finding:** FIXED for the definitions-only P1. An explicit allowlist replaces the blacklist. Imported callable/decorator origins are resolved with rebinding checks; defaults/annotations accept constants or names; class bodies recurse; guards require intact sentinel provenance and no else branch. `__all__` uses the same checked assignment rules. Unknown AST forms fail closed. [Policy, limitations and per-module reasons](../docs/note/WP12-B2f-definitions-allowlist.md).
- **Exclusions moved into all four top scopes:** `correction_review_operator`, `embedding_live_smoke`, `embedding_server`, `knowledge_runtime`, `knowledge_server`, `llama_build`, `qwen21_acquisition`, `qwen_embedding_artifacts`, `sam3_smoke`, `service_contracts`, `vlm_gateway`, `sam3_service`, `knowledge_api`, `openai_embeddings`, `gemini_correction_route`, `gemini_editor`. All 16 fail the literal policy; none received an exception. Their 13 newly reachable dependencies are listed in the note; each top scope gains 29 files. The historical exclusion reasons remain as `WITHDRAWN_B2F_EXCLUSIONS`; the active exclusion table is empty. Parametrized tests require all 16 to be disallowed and hashed, preventing a vacuous pass from hiding the migration.
- **Focused tests:** `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_evidence_hash_scopes.py --basetemp=.tmp/codex-tmp/pytest-b2f-astra-focused`: **116 passed in 31.76s**.
- **Mutation evidence:** `.venv\Scripts\python.exe .tmp/b2f_attempt3_mutations.py`: **8 baseline probes passed; 8/8 mutants killed**. Each copied source admits its probe after one policy rule is removed, and direct invocation of the real parametrized regression then raises `AssertionError`. Removed rules: call origin, main equality, class decorator, main sentinel, typing sentinel, default expression, class statement and unknown statement. The typing-sentinel probe uses a class-local write to isolate the never-assigned rule from the separate import-origin rebinding rule. Source-path assertions prove execution comes from each copied file. Results: `.tmp/b2f-attempt3-mutants/results.json`. No tracked source was mutated for this proof.
- **Binding/freshness evidence:** existing `.tmp/wp12b2/verify_bindings.py` on dev, r1-private, native-mask and C06 exits 0 with **failures 0**. Existing `.tmp/wp12b2c/check_composition.py` on the same profiles exits 1 as expected: FLUX HTTP and all five served bindings refuse stale evidence; both Qwen listener geometries now refuse stale base evidence; SDXL listeners still compose. `.tmp/b2f_attempt3_evidence.py` uses the project's `_files_sha256` to confirm mismatches for both Qwen base reports and its service report, recorded in `.tmp/b2f-attempt3-evidence.json`.
- **Full suite:** `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-b2f-astra-full` exited 0: **`4835 passed, 28 skipped, 1 warning in 420.70s (0:07:00)`**. Log: `.tmp/b2f-attempt3-full-suite.log`. Includes integrated WP13 CPU tests; no failures and no WP13 edits. Skips are unavailable platform/symlink cases and profiles without editor sections; the warning is Starlette's deprecated AnyIO alias. All Python commands set project-local TMP/TEMP first. The full-suite invocation overrides the shared pytest base directory with a fresh project-local directory to avoid the known Windows fixture-directory collision; no test is excluded.
- **Static/self-review:** Ruff check and format check, flake8, mypy on the three changed runtime manifest files, and mypy on the AST test with `MYPYPATH=src` pass. The first test-file mypy invocation without that source path reported the installed package's missing `py.typed`; the corrected source-backed invocation passes. Scoped `git diff --check` passes. Reviewed import origin/shadowing, recursive class bodies, exact guard conditions, definition-time expressions, closed hash scopes, and preserved pre-existing changes. No independent-agent QA is claimed.
- **Delivery and limits:** branch `main`; no commit, push or stash, as instructed. No install, network request, GPU/cloud run or evidence rebinding. Linux execution and live quality/performance qualification are not run. Owned test/lint/probe processes completed; no development server was started. Changed files in this attempt: the AST test, the three implementation manifests, this task, implementation plan/status/context/lessons, implementation notes, the note index and the new definitions-allowlist note.

| Operational value or behavior | Configuration path / source of truth | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Allowed statements and assignment expressions | Test-only `_offending_top_level` | Explicit forms; recursive containers/call arguments; all other nodes rejected | Positive synthetic fixtures; no runtime profile | Unapproved expressions, class execution, `__all__` call, unknown statements; class-statement and unknown-statement mutants killed | test-only |
| Callable/decorator origin and rebinding | Test-only exact `_DEFINITION_CALLS`, `_DEFINITION_DECORATORS`, `_DEFINITION_BASES` | Exact imported origins or unshadowed reviewed builtins; no star imports; class scopes retain outer shadowing | Aliased-import and decorator positive fixtures | Local `field`, shadowed imports/builtins, `@mark`; call-origin and decorator mutants killed | test-only |
| Definition-time defaults and annotations | Test-only `simple` expression predicate | Constants/names only, including keyword-only defaults, varargs/kwargs and return annotations | Positive sync/async signature fixtures | Called defaults and annotations, postponed compound annotation; default-expression mutant killed | test-only |
| Guard exemptions | Test-only `_is_main_guard` and sentinel write inventory | Exact equality, never-rebound `__name__`; imported never-rebound `typing.TYPE_CHECKING`, imports-only body; no else branch | Positive main and typing guard fixtures | `!=` and other operators, reassigned/import-shadowed/destructured sentinels; three guard mutants killed | test-only |
| FLUX HTTP implementation scope | `flux2_private_http.IMPLEMENTATION_FILES` | 29 added files exist, are unique and close over imports | Existing four FLUX HTTP bindings, unchanged | Top-scope closure and all 16 withdrawn-exclusion membership tests; existing scope digest mutation tests | protocol-bound |
| Qwen HTTP implementation scope | `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | Same closure; owning source file also belongs to Qwen base/service scopes | Existing Qwen bindings, unchanged | Closure/membership tests and actual base/service stale-digest comparisons | protocol-bound |
| Served and capacity-one implementation scopes | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; capacity-one inherits it | Same 29 files, closure and existing bound-scope propagation checks | Existing five served bindings, unchanged | Closure/membership and bound-scope propagation tests | protocol-bound |

#### Attempt 3 GPU handoff (supersedes the earlier ten-report boundary)

- **Current status:** definitions-only P1 **FIXED**; CPU repair DONE with the full suite passing. Combined milestone TESTING pending independent review and the 13-report GPU phase. No live/evidence rebinding work performed.
- **What was already done:** literal allowlist, all reported bypass regressions and positive controls, all 16 exclusions withdrawn, four top scopes closed, eight killed mutants, binding/freshness checks.
- **What the next agent must do:** re-run **13 reports**, after all hashed source edits are final: the earlier ten listed in the GPU handoff plus the following three prerequisite Qwen reports. The old instruction not to re-run Qwen base/service is superseded. SDXL and FLUX base/service reports are not newly invalidated by this attempt. Re-qualify Qwen base at both geometries first, its 1536 service second, then the HTTP and served reports in the existing order. Use staged profiles and fresh absent output directories; do not edit/rebind the originals until the GPU evidence is reviewed.

| Additional stale report | Reason |
|---|---|
| `runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json` | Base scope hashes changed `qwen21_qualification.py` |
| `runs/r2-wp12b2e/qwen-base-2048/qwen21-qualification.json` | Same base source digest |
| `runs/r2-wp12b2e/qwen-service-1536x1024/qwen21-service-concurrency.json` | Service scope hashes the changed file and binds the base report |

The following commands preserve the source geometries, prompts and seeds from `runs/r2-wp12b2e/logs/01-03*.log`. `<staged-dev-config>` is a copy of `configs/dev.yaml` that the GPU owner updates with the reviewed fresh prerequisite reports; `<fresh-run-root>` is an absent project-local run directory. Set `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP` before **each** Python command. These are unexecuted GPU handoff commands:

1. `.venv\Scripts\python.exe -m image_correction qwen21-live-qualification --config <staged-dev-config> --route-id qwen-image --source-image runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --prompt "Paint the mug cobalt blue." --seed 7 --output-dir <fresh-run-root>/qwen-base-1536x1024 --confirm-live`
2. `.venv\Scripts\python.exe -m image_correction qwen21-live-qualification --config <staged-dev-config> --route-id qwen-image-2048 --source-image runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --prompt "Paint the mug cobalt blue." --seed 7 --output-dir <fresh-run-root>/qwen-base-2048 --confirm-live`
3. `.venv\Scripts\python.exe -m image_correction qwen21-service-qualification --config <staged-dev-config> --route-id qwen-image --base-report <fresh-run-root>/qwen-base-1536x1024/qwen21-qualification.json --prompt-a "Paint the mug cobalt blue." --prompt-b "Paint the mug bright red." --seed-a 7 --seed-b 8 --output-dir <fresh-run-root>/qwen-service-1536x1024 --confirm-live`

- **What must not be repeated:** blacklist fixes, widening the AST policy for an existing exclusion, mutating tracked files for mutation proof, rebinding old evidence, editing protected WP13 files, or presenting CPU tests as GPU/quality evidence. No installation, network, GPU, commit, push or stash is authorized here.

## Attempt 4 (Astra 2)

### Task brief

- **Task name:** WP12-B2f final escalation, decision 87.
- **Responsible role:** Developer and PM continuity, GPT-6 Astra in the main checkout.
- **Task difficulty and assigned model:** focused evidence-integrity repair; user-assigned Astra, final permitted attempt.
- **Reasoning effort and reason:** careful closure and mutation verification after three distinct bypass families.
- **Preloaded skills:** none.
- **Objective:** retire the exemption mechanism, preserve exact scope bytes/lists and the 13-report stale inventory.
- **Current status:** P1 **FIXED** by mechanism retirement; CPU verification complete, `REVIEWING` pending independent review. QA3's NOT READY verdict describes the superseded Attempt 3 policy.
- **What was already done:** Attempt 3 included all 16 former exclusions and their dependencies. QA3 verified full closure and the 13-report stale inventory, but disproved the safety checker with `A.__init_subclass__` followed by `class B(A)`.
- **Scope and affected files:** scope tests, this task, note/index, implementation plan/status/context/notes and lessons; ignored snapshot/mutation proof artifacts only. Runtime source and manifests are unchanged.
- **Expected output:** exact closure regressions, copied-manifest mutation proof, digest/list identity, full CPU/static results and final handoff.
- **Acceptance criteria:** every manifest equals its entry-root closure; missing and spurious copied entries fail the real test; all 16 former exclusions remain in every scope; four before/after ordered manifests and digests match; full suite, Ruff check/format and mypy pass.
- **Constraints and security cautions:** project virtualenv only, project-local TMP/TEMP before every Python command, fresh pytest base; no secrets, installs, network, GPU, commit, push, stash, evidence rebinding or protected WP13 edits.
- **What must not be repeated:** another AST safety patch, widening trust exceptions, scope changes or claiming old mutation evidence proves the retired policy sound.

**PM decision pending user review:** retire definitions-only exemptions. The active table is empty; the failed checker must not remain an apparent safety gate. Narrow a future scope by restructuring imports so the module leaves the closure, with no exemption.

### Configuration impact

None. Only test enforcement and documentation change. No model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting, schema, example/profile or runtime literal changes. The four runtime manifests and their file bytes must remain identical. Explicit test entry roots and the historical 16-name membership set are test-only fixtures.

### Completion report

- **Work completed:** removed the active exclusion table/types, exemption branches in both top/bound-scope traversal, definition-only checker/helpers/constants and obsolete policy tests. The historical constant is now only 16 names required in every top scope. Entry-root equality checks the complete closure (including conditional imports) and rejects duplicates, missing files, omitted imports and unreachable extras.
- **Result and evidence:** focused suite **47 passed in 44.80s**, including four closure checks, all historical membership cases and **8/8 copied-manifest mutations rejected** by the real equality test (one dropped `gemini_editor.py` and one existing spurious project module per scope). Initial focused run: 8 harness failures/39 passes because pytest rewrites `AssertionError` messages; corrected diagnostic inspection passed. A prematurely started full run was interrupted; the final full run uses a new base directory. Final full-suite/static results follow below.
- **Important changes and reasons:** no syntactic safety gate remains. Roots are independent of manifests; manifest-seeded traversal would not detect spurious members. All conditional imports are conservatively included without trusting `TYPE_CHECKING` names. No new library/API or dependency is introduced; the project interpreter is Python 3.12.10 with interpreter and pip under `.venv`, without system site packages.
- **Digest identity:** `.tmp/b2f_attempt4_snapshot.py before` captured the Attempt 3 checkout before edits; `after` asserted exact ordered lists and production-computed digests. Both snapshots match. The script also checks closure with an unfiltered `ast.walk` traversal. Runtime manifests and all hashed bytes are unchanged; the QA3-confirmed inventory remains exactly **13 newly stale reports**, not a claim that unrelated WP10 evidence is fresh.

| Scope | Files before/after | Identical SHA-256 before/after |
|---|---|---|
| FLUX HTTP | 134 / 134 | `c989795f35009fed0e33ba4d809a0c6a0ca599334c1035ebcfc90b7d85142d55` |
| Qwen HTTP | 134 / 134 | `5ffc775eab2b2a5701726cd026826513d84cf23b917f68febed745f9dcf37eb1` |
| Served | 136 / 136 | `1a8b0c8cb9bd7a6e69d54d666ac4dc0fbcaa8cbfea2759f86a788c43cd205f98` |
| Capacity one | 137 / 137 | `8a2b868478b03a612a986fc2dfa87d9369a1afa2a9e450dcaea66a4e44a784db` |

- **Problems, risks and remaining work:** automatic approval review rejected removal of `.tmp/b2f_attempt3_mutations.py` and `.tmp/b2f-attempt3-mutants/` as "blocked by policy" after a tracked-reference search found no references. They remain obsolete historical artifacts, unused by current tests. This source graph covers project import statements, literal dynamic imports and literal subprocess entry points, not arbitrary computed imports or external package behavior. Independent QA of this attempt, Linux, GPU/cloud, quality and performance remain not run. No evidence is rebound.

#### Verification commands

Before **each** Python command: `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP`.

- `.venv\Scripts\python.exe .tmp/b2f_attempt4_snapshot.py before` and `after`: exit 0, identical ordered lists/digests.
- `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/unit/test_evidence_hash_scopes.py --basetemp=.tmp/codex-tmp/pytest-b2f-astra2-focused-2`: exit 0, **47 passed in 44.80s**; `.tmp/b2f-attempt4-focused.log`.
- `.venv\Scripts\python.exe -m ruff check --no-cache tests/unit/test_evidence_hash_scopes.py`: exit 0, all checks passed.
- `.venv\Scripts\python.exe -m ruff format --check --no-cache tests/unit/test_evidence_hash_scopes.py`: exit 0, 1 file already formatted.
- `$env:MYPYPATH = 'src'` then `.venv\Scripts\python.exe -m mypy --cache-dir=.tmp/b2f-attempt4-mypy tests/unit/test_evidence_hash_scopes.py`: exit 0, success, no issues found in 1 source file; remove `MYPYPATH` afterward.
- `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/codex-tmp/pytest-b2f-astra2-full-2`: exit 0, **`4766 passed, 28 skipped, 1 warning in 420.49s (0:07:00)`**; `.tmp/b2f-attempt4-full-suite-final.log`. The 69-test decrease from Attempt 3 is the scope file's replacement of 116 tests with 47, not suite filtering. Skips are unavailable platform/symlink cases and profiles without editor sections; the warning is Starlette's deprecated AnyIO alias.
- Final snapshot recheck: exit 0, all four ordered lists/digests still identical. `git diff --check` on all tracked files changed by this attempt passes; the untracked task/note also pass trailing-whitespace checks. No active exemption machinery remains in `src/` or `tests/`; the only runtime references are historical comments in unchanged manifests.
- Git delivery: branch `main`, existing HEAD `c757b9856e5ceae307b75599abc4640f3e84ec1c`; no commit, push or stash, as instructed. Pre-existing changes are preserved. The owned pytest/mypy/probe commands have completed; no development service was started.

### Configuration audit

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Full scope membership, no exclusions | Test `TOP_SCOPE_ROOTS` and unchanged runtime manifests | Exact entry-root closure, duplicates and file existence; no conditional-import exemption | Existing profiles unchanged | Four baseline closures pass; 8/8 copied-manifest removal/addition failures reach the real equality assertion | test-only |
| Historical withdrawn module membership | Test `WITHDRAWN_B2F_EXCLUSIONS` | All 16 names required in all four scopes | None; historical fixture | Membership regression | test-only |

### Handoff

- **Current status:** P1 **FIXED**, CPU acceptance complete; `REVIEWING` pending independent QA. Cleanup of the obsolete ignored mutation artifacts is blocked by automatic approval review. Live qualification remains pending.
- **What was already done:** exemption machinery retired, four exact entry-root closure tests plus 16 historical membership cases retained, 8/8 copied-manifest mutations rejected, 47 focused tests and the full 4,766-test Windows suite passed. Ruff/format/mypy and scoped diff checks pass. Before/after ordered manifests and digests match exactly. No runtime, profile, evidence or protected WP13 files were edited.
- **What the next agent must do:** review the retirement and evidence above. After all hashed edits are final and live work is separately authorized, retain Attempt 3's exact 13-report ordering: both Qwen base geometries, Qwen service, then the existing HTTP/served sequence. Keep old bindings until new live evidence is reviewed. Resolve ignored-artifact cleanup only through an allowed environment; it is not a P1 runtime safety gate.
- **What must not be repeated:** AST safety exemptions, old allowlist mutation claims, another unauthorized escalation, rebinding stale evidence, live/GPU runs during CPU review or edits to protected WP13 work. Do not describe unrelated WP10 evidence as fresh.
