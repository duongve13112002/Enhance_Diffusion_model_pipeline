> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## GPU G1 (Sol attempt 1)

### Task brief and Configuration impact

- **Task name / responsible role:** WP12-B2f G1, GPU evidence re-run and review / GPT-6 Sol.
- **Objective and acceptance:** Produce and review 13 fresh reports in the Attempt 3 order, using one run ID, staged profiles, unchanged tracked bindings, and bounded single-model execution. Stop at the first failure.
- **Current status:** BLOCKED at the first command's configuration preflight. No GPU generation or new report occurred.
- **Constraints:** No source edits, tracked profile edits, installs, downloads, network/cloud calls, secret reads, or Git delivery. The initial GPU was idle; no development service was started.
- **Configuration impact:** No runtime setting or tracked profile changed. The one staged copy is byte-identical to `configs/dev.yaml`; its intended report-path/digest overrides could not begin because `load_runtime_settings` accepts configuration files only under `configs/`, while G1 requires staged copies under `.tmp/`. The source of truth is `src/image_correction/config.py:5089-5093` and `src/image_correction/paths.py:98-102`. No setting was ignored or default substituted.

### Execution and blocker

Run ID: `g1-sol1-20260927-2352`. All 13 intended output directories were absent before execution. Immediately before command 1, `Test-Path runs/r2-wp12b2f/g1-sol1-20260927-2352/qwen-base-1536x1024` returned `False`. The baseline `nvidia-smi` showed an RTX 5070 Laptop GPU with 0/8151 MiB used and no compute app. `.venv/Scripts/python.exe` and pip both resolved inside this project. `TMP` and `TEMP` were set to `.tmp/codex-tmp` before each Python command. The staged copy's SHA-256 equalled the original dev profile (`8e4d92d0ca294cddacebeab236a3059c549f58528557fbb32afc03c6634d1a9d`).

Actual command 1:

```text
.venv\Scripts\python.exe -m image_correction qwen21-live-qualification --config .tmp/r2-wp12b2f-gpu-profiles/qwen-base.yaml --route-id qwen-image --source-image runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --prompt "Paint the mug cobalt blue." --seed 7 --output-dir runs/r2-wp12b2f/g1-sol1-20260927-2352/qwen-base-1536x1024 --confirm-live
```

The child exited **2** after 2.5 s (`qwen21_live_qualification`); the PowerShell wrapper returned **1**. GPU memory was **0 MiB before and 0 MiB after**, with no compute app either time. The log is `runs/r2-wp12b2f/g1-sol1-20260927-2352/logs/01-qwen-base-1536.log`. The output directory remained absent. A read-only diagnostic loading that same profile showed `ProjectPathError: Path is not in an approved project directory`, wrapped as `ConfigurationError: configuration could not be loaded`; it exited **1**. The loader calls `project_paths.resolve(..., approved_directories={"configs"})`, so the required `.tmp` location is rejected before model setup. A symlink or `configs/../.tmp` path would still resolve to `.tmp` and fail the same check. No binding edit can correct this path policy, so execution stopped rather than weaken it.

| Order | Command (with the handoff's other fixed arguments) | Child exit | GPU MiB before/after | Result |
|---|---|---:|---|---|
| 1 | Attempt 3 #1, Qwen base 1536x1024; exact command above | 2 | 0 / 0 | Failed configuration preflight |
| 2 | Attempt 3 #2, Qwen base 2048 | not_run | not_run / not_run | Stopped after #1 |
| 3 | Attempt 3 #3, Qwen service 1536x1024 | not_run | not_run / not_run | Requires fresh base; stopped after #1 |
| 4 | GPU handoff HTTP #1, FLUX reference | not_run | not_run / not_run | Stopped after #1 |
| 5 | GPU handoff HTTP #2, FLUX dev | not_run | not_run / not_run | Stopped after #1 |
| 6 | GPU handoff HTTP #3, FLUX native mask | not_run | not_run / not_run | Stopped after #1 |
| 7 | GPU handoff HTTP #4, FLUX C06 | not_run | not_run / not_run | Stopped after #1 |
| 8 | GPU handoff HTTP #5, Qwen dev | not_run | not_run / not_run | Requires fresh Qwen evidence; stopped after #1 |
| 9 | GPU handoff served #6, SDXL dev | not_run | not_run / not_run | Stopped after #1 |
| 10 | GPU handoff served #7, FLUX dev | not_run | not_run / not_run | Stopped after #1 |
| 11 | GPU handoff served #8, Qwen dev | not_run | not_run / not_run | Requires fresh Qwen evidence; stopped after #1 |
| 12 | GPU handoff served #9, FLUX reference | not_run | not_run / not_run | Stopped after #1 |
| 13 | GPU handoff served #10, Qwen 2048 capacity one | not_run | not_run / not_run | Requires fresh Qwen base; stopped after #1 |

**Staged-profile edits (old value to new value):** none. The only staged file is the byte-identical `.tmp/r2-wp12b2f-gpu-profiles/qwen-base.yaml`. No new report exists, so there is no legitimate digest to insert. No tracked `configs/*.yaml` changed.

### Report review

Every new report is `not_run` or absent. Thus runtime identity, concurrency/micro-batching, geometry, reference aspect, timings, image quality, digest and a comparison with its stale B2e predecessor have **no new evidence**. The B2e reports remain stale; zero differences can be assessed. No representative generated image exists for PM sampling.

| # | Fresh report path under `runs/r2-wp12b2f/g1-sol1-20260927-2352/` | SHA-256 | Technical verdict | Visual verdict | Sample images |
|---|---|---|---|---|---|
| 1 | `qwen-base-1536x1024/qwen21-qualification.json` | none | Failed before report creation | not_run | none |
| 2 | `qwen-base-2048/qwen21-qualification.json` | none | not_run | not_run | none |
| 3 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | none | not_run | not_run | none |
| 4 | `flux-http-reference/flux2-http-qualification.json` | none | not_run | not_run | none |
| 5 | `flux-http-dev/flux2-http-qualification.json` | none | not_run | not_run | none |
| 6 | `flux-http-native-mask/flux2-http-qualification.json` | none | not_run | not_run | none |
| 7 | `flux-http-c06/flux2-http-qualification.json` | none | not_run | not_run | none |
| 8 | `qwen-http-dev/qwen21-http-qualification.json` | none | not_run | not_run | none |
| 9 | `sdxl-images-edit/images-edit-qualification.json` | none | not_run | not_run | none |
| 10 | `flux-images-edit-dev/images-edit-qualification.json` | none | not_run | not_run | none |
| 11 | `qwen-images-edit-dev/images-edit-qualification.json` | none | not_run | not_run | none |
| 12 | `flux-images-edit-reference/images-edit-qualification.json` | none | not_run | not_run | none |
| 13 | `qwen-2048-images-edit/images-edit-qualification.json` | none | not_run | not_run | none |

### Checkers and Configuration audit

- `.venv\Scripts\python.exe .tmp/wp12b2/verify_bindings.py .tmp/r2-wp12b2f-gpu-profiles/qwen-base.yaml`: exit **0**, 15 `OK`, `failures 0`. It only confirms the old report bytes match their old bindings; it does not certify current source validity.
- `.venv\Scripts\python.exe .tmp/wp12b2c/check_composition.py .tmp/r2-wp12b2f-gpu-profiles/qwen-base.yaml`: exit **1** at `load_runtime_settings`, with the same approved-directory error. Other staged profiles and their checks are `not_run` after the first failure.

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Staged configuration file location | `load_runtime_settings` requires `configs/`; G1 requested `.tmp/r2-wp12b2f-gpu-profiles/` | Realpath containment and approved first component reject `.tmp` | Byte-identical staged `qwen-base.yaml` | Live command exits 2; direct profile load and composition checker exit 1 | safety-bound path policy; unresolved task conflict |
| New report and digest bindings | Existing `editor.local_services.*.service.*_evidence_{path,sha256}` and service/Images Edit bindings | No new digest was produced or rebound | Tracked dev and evaluation profiles unchanged | Existing bindings checker reports 15 `OK`; current qualification remains stale | configurable; pending live evidence |
| Run output path | CLI `--output-dir` under `runs/` | `Test-Path` false; directory remained absent after preflight | One run ID for 13 planned paths | Preflight command tested a fresh non-default path and failed before output creation | configurable |
| GPU deadline and memory observation | Task decision 53; task-owned ignored runner | 1200 s outer watchdog prepared, no generation reached | `.tmp/r2_wp12b2f_g1_run.py` | Child exited in 2.5 s; 0 MiB and no compute app before/after | test-only |

### Handoff

- **Current status:** G1 is BLOCKED at the first required `.tmp` staged profile load; 0/13 fresh reports exist. G2 cannot rebind evidence yet.
- **What was already done:** Read the GPU handoffs and lessons, checked the virtualenv/GPU, prepared one byte-identical staged copy and one fresh run ID, attempted command 1, captured exit and GPU state, identified the approved-directory conflict, and ran both checkers against that copy. Tracked profiles, source, unrelated user changes and stale B2e evidence remain untouched.
- **What the next agent must do:** Resolve the `.tmp` staged-profile requirement versus the `configs/` loader contract through a user-reviewed task decision, then rerun G1 from command 1 on fresh absent paths and review all 13 reports. **G2** follows PM review of those reports: rebind tracked profiles by whole-value replacement of reviewed report paths and recomputed SHA-256 digests, then rerun binding and composition checks.
- **What must not be repeated:** Do not treat the old binding checker pass as live qualification, rebind old/stale reports, bypass path validation, use a symlink to disguise `.tmp`, rerun subsequent commands after the first failure, or claim technical/visual verdicts for absent reports.

## GPU G1 (Sol attempt 2)

### Task brief and Configuration impact

- **Task name / responsible role:** WP12-B2f G1, GPU evidence re-run and review / GPT-6 Sol, attempt 2.
- **Objective and acceptance:** Produce and review 13 fresh reports in the Attempt 3 order, using one run ID, ignored staged profiles under `configs/evaluation/`, unchanged tracked bindings, and bounded single-model execution. Stop at the first failure.
- **Current status:** BLOCKED at command 1's process launch. The qualification CLI never started; no GPU generation or fresh report occurred.
- **Constraints:** No source or tracked profile edits, installs, downloads, network/cloud calls, secret reads, or Git delivery. No development service or model process started.
- **Configuration impact:** No runtime setting or tracked profile changed. The only staged profile, `configs/evaluation/r2-wp12b2f-g1-sol2-qwen-base-1536.local.yaml`, is byte-identical to `configs/dev.yaml` (both SHA-256 `8e4d92d0ca294cddacebeab236a3059c549f58528557fbb32afc03c6634d1a9d`). The approved loader location is now satisfied. No report-path/digest binding or HTTP output-directory edit was possible before the launch failure; existing stale bindings remain stale. Source of truth remains the tracked profile and the `configs/` containment rule in `src/image_correction/config.py` and `paths.py`.

### Execution and failure

Run ID: `g1-sol2-20260927-2355`. The run root and staged filename did not exist before staging; the final output path for command 1 was confirmed absent. The staged file did not exist before `Copy-Item`. The baseline `nvidia-smi` showed an RTX 5070 Laptop GPU, 0/8151 MiB used and no compute app. `.venv/Scripts/python.exe` and pip resolved inside this project; `.tmp/codex-tmp` existed. `TMP` and `TEMP` were set to that project-local directory immediately before every Python invocation.

The requested command 1 arguments were passed through the bounded runner:

```text
.venv/Scripts/python.exe .tmp/r2_wp12b2f_g1_run.py --name 01-qwen-base-1536 --output-dir runs/r2-wp12b2f/g1-sol2-20260927-2355/qwen-base-1536x1024 --log-dir runs/r2-wp12b2f/g1-sol2-20260927-2355/logs --deadline-seconds 1200 -- .venv/Scripts/python.exe -m image_correction qwen21-live-qualification --config configs/evaluation/r2-wp12b2f-g1-sol2-qwen-base-1536.local.yaml --route-id qwen-image --source-image runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --prompt "Paint the mug cobalt blue." --seed 7 --output-dir runs/r2-wp12b2f/g1-sol2-20260927-2355/qwen-base-1536x1024 --confirm-live
```

The runner exited **1** after about 2.8 s. Its `subprocess.Popen` raised `FileNotFoundError: [WinError 2] The system cannot find the file specified` while starting the child executable passed as `.venv/Scripts/python.exe`. The log `runs/r2-wp12b2f/g1-sol2-20260927-2355/logs/01-qwen-base-1536.log` records the intended argv and the 0 MiB pre-state; the exception prevented its normal after-state line. A separate `nvidia-smi` read immediately afterward showed **0 MiB** and no compute app. `Test-Path` for the report directory remained `False`. The inner CLI therefore has **no child exit code**, and the loader/profile was not exercised by this command. Execution stopped at this first failure.

| Order | Command (other arguments as specified in the handoff) | Runner / child exit | GPU MiB before/after | Result |
|---|---|---|---|---|
| 1 | Attempt 3 #1, Qwen base 1536x1024; exact invocation above | 1 / not started | 0 / 0 | `subprocess.Popen` WinError 2 |
| 2 | Attempt 3 #2, Qwen base 2048 | not_run | not_run / not_run | Stopped after #1 |
| 3 | Attempt 3 #3, Qwen service 1536x1024 | not_run | not_run / not_run | Requires fresh base; stopped after #1 |
| 4 | GPU handoff HTTP #1, FLUX reference | not_run | not_run / not_run | Stopped after #1 |
| 5 | GPU handoff HTTP #2, FLUX dev | not_run | not_run / not_run | Stopped after #1 |
| 6 | GPU handoff HTTP #3, FLUX native mask | not_run | not_run / not_run | Stopped after #1 |
| 7 | GPU handoff HTTP #4, FLUX C06 | not_run | not_run / not_run | Stopped after #1 |
| 8 | GPU handoff HTTP #5, Qwen dev | not_run | not_run / not_run | Requires fresh Qwen evidence; stopped after #1 |
| 9 | GPU handoff served #6, SDXL dev | not_run | not_run / not_run | Stopped after #1 |
| 10 | GPU handoff served #7, FLUX dev | not_run | not_run / not_run | Stopped after #1 |
| 11 | GPU handoff served #8, Qwen dev | not_run | not_run / not_run | Requires fresh Qwen evidence; stopped after #1 |
| 12 | GPU handoff served #9, FLUX reference | not_run | not_run / not_run | Stopped after #1 |
| 13 | GPU handoff served #10, Qwen 2048 capacity one | not_run | not_run / not_run | Requires fresh Qwen base; stopped after #1 |

**Staged-profile edits (old value to new value):** none. The sole staged profile is an unmodified copy of `configs/dev.yaml`; every other prerequisite, HTTP and served profile is `not_run` and was not created. No tracked `configs/*.yaml` changed. Attempt 1's directory was left untouched.

### Report review

Every fresh report is absent or `not_run`, so runtime identity, concurrency/micro-batching, geometry, reference aspect, timings, visual quality and differences from each stale B2e predecessor have **no new evidence**. No output image exists for PM sampling.

| # | Fresh report path under `runs/r2-wp12b2f/g1-sol2-20260927-2355/` | SHA-256 | Technical verdict | Visual verdict | Sample images |
|---|---|---|---|---|---|
| 1 | `qwen-base-1536x1024/qwen21-qualification.json` | none | CLI not started; no report | not_run | none |
| 2 | `qwen-base-2048/qwen21-qualification.json` | none | not_run | not_run | none |
| 3 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | none | not_run | not_run | none |
| 4 | `flux-http-reference/flux2-http-qualification.json` | none | not_run | not_run | none |
| 5 | `flux-http-dev/flux2-http-qualification.json` | none | not_run | not_run | none |
| 6 | `flux-http-native-mask/flux2-http-qualification.json` | none | not_run | not_run | none |
| 7 | `flux-http-c06/flux2-http-qualification.json` | none | not_run | not_run | none |
| 8 | `qwen-http-dev/qwen21-http-qualification.json` | none | not_run | not_run | none |
| 9 | `sdxl-images-edit/images-edit-qualification.json` | none | not_run | not_run | none |
| 10 | `flux-images-edit-dev/images-edit-qualification.json` | none | not_run | not_run | none |
| 11 | `qwen-images-edit-dev/images-edit-qualification.json` | none | not_run | not_run | none |
| 12 | `flux-images-edit-reference/images-edit-qualification.json` | none | not_run | not_run | none |
| 13 | `qwen-2048-images-edit/images-edit-qualification.json` | none | not_run | not_run | none |

### Checkers and Configuration audit

- `.venv/Scripts/python.exe .tmp/wp12b2/verify_bindings.py configs/evaluation/r2-wp12b2f-g1-sol2-qwen-base-1536.local.yaml`: exit **0**, 15 `OK`, `failures 0`. This confirms only that existing stale report bytes still match their old binding digests.
- `.venv/Scripts/python.exe .tmp/wp12b2c/check_composition.py configs/evaluation/r2-wp12b2f-g1-sol2-qwen-base-1536.local.yaml`: exit **1**. SDXL listener OK; FLUX HTTP unavailable; Qwen base stale; Qwen 2048 base invalid; all four Images Edit route reports stale or invalid under the current schema. These are expected old-evidence findings, not results from command 1.
- Checkers for the other intended staged profiles are `not_run` because those profiles were not created after the first failure.

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Staged configuration file location | `load_runtime_settings` accepts files under `configs/`; ignored `configs/evaluation/*.local.yaml` | Existing loader containment rule; no loader edit | Byte-identical staged dev copy at the approved location | Composition checker loaded the staged profile and reached evidence validation | safety-bound path policy |
| Report and digest bindings | `editor.local_services.*.service.*_evidence_{path,sha256}` and service/Images Edit bindings | No fresh digest was produced; existing binding bytes checked | Tracked dev unchanged; one staged copy unchanged | Binding checker 15 `OK`; composition checker exit 1 on stale evidence | configurable; pending live evidence |
| Run output path | CLI `--output-dir` under `runs/` | `Test-Path` false before and after attempted command | Fresh run ID and command-1 path | Runner refused no path; child creation failed before CLI execution | configurable |
| GPU deadline, executable and memory observation | Task decision 53; ignored bounded runner `.tmp/r2_wp12b2f_g1_run.py` | Outer deadline 1200 s; child launch exception; independent GPU post-read | Child argv used `.venv/Scripts/python.exe` and project-local TMP/TEMP | Runner exit 1 / no child exit; 0 MiB before and after | test-only |

### Handoff

- **Current status:** G1 is BLOCKED at the first command's child-process launch; 0/13 fresh reports exist. G2 cannot rebind evidence.
- **What was already done:** Read the task/assignment and lessons, checked the virtualenv/GPU, staged one ignored profile at the newly approved location after checking absence, attempted command 1 on an absent path, captured the runner exception and GPU state, and ran both checkers. Tracked profiles, source, attempt 1 evidence, unrelated user changes and stale B2e evidence remain untouched.
- **What the next agent must do:** Fix the invocation's child executable resolution (for example, pass the resolved absolute `.venv/Scripts/python.exe` to the bounded runner, without changing runtime code), then rerun G1 from command 1 with a new run ID and absent output paths. Review all 13 fresh reports before **G2** rebinds tracked profiles by whole-value replacement of reviewed report paths and recomputed SHA-256 digests, then reruns binding and composition checks.
- **What must not be repeated:** Do not treat checker success on old digests as live qualification, rebind stale reports, edit tracked profiles during G1, overwrite ignored staged profiles, bypass path validation, run command 2 after command 1 fails, or claim technical/visual verdicts for absent reports.

## GPU G1 (Sol attempt 3)

### Task brief and Configuration impact

- **Task name / responsible role:** WP12-B2f G1, GPU evidence re-run and review / GPT-6 Sol, attempt 3 (decision 88, final Sol attempt).
- **Objective and acceptance:** Run the 13 commands in Attempt 3 order with one fresh run ID, inspect each actual report and candidate, and stop at the first real command failure. Leave tracked profiles and earlier attempts untouched. G2 is separate.
- **Current status:** BLOCKED at command 12. Commands 1-11 exited 0 and produced 11 fresh passing technical reports; command 12 exited 2 before any case or qualification report, and command 13 is `not_run` by the stop rule. Visual acceptance is separate from a harness's `passed` field.
- **Constraints and setup:** No runtime/source edits, tracked-profile edits, installations, downloads, cloud calls, secret reads or Git delivery. The existing project `.venv` interpreter and pip were verified under this root. Baseline `nvidia-smi` showed an RTX 5070 Laptop GPU, 0/8151 MiB and no compute app. Every Python call used project-local `.tmp/codex-tmp` for `TMP` and `TEMP`. Every launched command first checked that the absolute `(Resolve-Path .venv\Scripts\python.exe).Path` existed, loaded its staged config on CPU with `load_runtime_settings(path, '.')`, and confirmed its final output directory absent. The bounded runner received the absolute interpreter for both outer and child Python processes; no command overlapped another heavy model.
- **Configuration impact:** No runtime schema, source or tracked profile changed. The attempt-2 staged dev copy was reused unchanged for commands 1-2 (SHA-256 `8e4d92d0ca294cddacebeab236a3059c549f58528557fbb32afc03c6634d1a9d`). All other staged files were newly created, uniquely named, ignored `configs/evaluation/*.local.yaml` copies. Only the exact report-path, digest and HTTP output-directory whole values below changed. Command 12 exposed that the HTTP output directory is part of the FLUX HTTP evidence's configuration hash; it must stay identical when the served reference listener validates that report.

### Execution

Run ID: `g1-sol3-20260927-2359`; root `runs/r2-wp12b2f/g1-sol3-20260927-2359/`. The exact child argv and before/after GPU/compute-app snapshots for commands 1-12 are the first and final JSON records of `logs/<name>.log`. The child commands retain the prompts, seeds, source/reference order and hashes in the Attempt 3 and ten-command handoffs; only the staged `--config` and fresh output paths changed. Each outer runner used `--deadline-seconds 1200`; the configured per-request generation deadline remained at most 900 seconds. All 12 outer waits ended before the deadline. The common invocation was `ABS_PY .tmp/r2_wp12b2f_g1_run.py --name NAME --output-dir RUN/DIR --log-dir RUN/logs --deadline-seconds 1200 -- ABS_PY <handoff child args>`, with `ABS_PY` the resolved absolute project `.venv` Python path.

| # | Command and staged config (`configs/evaluation/*.local.yaml`) | Child exit | Wall s | GPU MiB before/after | Result |
|---|---|---:|---:|---|---|
| 1 | Qwen base 1536x1024; `r2-wp12b2f-g1-sol2-qwen-base-1536` | 0 | 317.2 | 0 / 0 | Passed; `logs/01-qwen-base-1536.log` |
| 2 | Qwen base 2048; same unchanged attempt-2 copy | 0 | 654.7 | 0 / 0 | Passed; `logs/02-qwen-base-2048.log` |
| 3 | Qwen service 1536x1024; `r2-wp12b2f-g1-sol3-qwen-service` | 0 | 471.6 | 0 / 0 | Passed; `logs/03-qwen-service-1536.log` |
| 4 | FLUX HTTP reference; `r2-wp12b2f-g1-sol3-flux-reference` | 0 | 243.3 | 0 / 0 | Passed; `logs/04-flux-http-reference.log` |
| 5 | FLUX HTTP dev; `r2-wp12b2f-g1-sol3-flux-dev` | 0 | 131.1 | 0 / 0 | Passed; `logs/05-flux-http-dev.log` |
| 6 | FLUX HTTP native mask; `r2-wp12b2f-g1-sol3-flux-native-mask` | 0 | 129.2 | 0 / 0 | Passed; `logs/06-flux-http-native-mask.log` |
| 7 | FLUX HTTP C06; `r2-wp12b2f-g1-sol3-flux-c06` | 0 | 130.8 | 0 / 0 | Passed; `logs/07-flux-http-c06.log` |
| 8 | Qwen HTTP dev; `r2-wp12b2f-g1-sol3-qwen-http-dev` | 0 | 501.4 | 0 / 0 | Passed; `logs/08-qwen-http-dev.log` |
| 9 | Served SDXL dev; `r2-wp12b2f-g1-sol3-served-sdxl` | 0 | 393.8 | 0 / 0 | Passed technically, failed visual prompt; `logs/09-sdxl-images-edit.log` |
| 10 | Served FLUX dev; `r2-wp12b2f-g1-sol3-served-flux-dev` | 0 | 466.7 | 0 / 0 | Passed technically, partial-mask quality limitations; `logs/10-flux-images-edit-dev.log` |
| 11 | Served Qwen dev; `r2-wp12b2f-g1-sol3-served-qwen-dev` | 0 | 1144.2 | 0 / 0 | Passed; `logs/11-qwen-images-edit-dev.log` |
| 12 | Served FLUX reference; `r2-wp12b2f-g1-sol3-served-flux-reference` | 2 | 32.4 | 0 / 0 | Owned `editor-serve` exited before any case; `logs/12-flux-images-edit-reference.log` |
| 13 | Served Qwen 2048 capacity one | `not_run` | — | `not_run` | Stopped after command 12; output path absent |

Command 12 has no qualification report or sample image. Its `flux-images-edit-reference/images-edit-failure.json` (SHA-256 `7f86f6d295f0cb84ca8b7fa6d53c89442ccabb48f99770d58078f67c31fc8c20`) reports `the owned editor-serve exited`, zero completed cases, an endpoint gone, process/tree reaped and resources returned. `editor-serve.log` is empty. A read-only diagnostic computed FLUX `configuration_sha256` of `7c0f95d64219488c241663b65a6219b2f20a1d5a08d9348d98d8dd1e6ae6a0fe` in command 4's staged profile, matching its fresh report, but `3d623d368420eeda8b87bd7ee0f14187dade246b1134f3f80bd5d0171362fd9f` in command 12's staged profile. The latter retained the old `http_qualification.output_directory`. `flux2_private_http.configuration_sha256` includes that value, and `managed_service_server.py` validates current FLUX HTTP evidence before starting a reference-enabled listener. The hash mismatch is confirmed; the empty server log does not independently expose the process's internal exception. No rerun was attempted because this was the first command failure.

### Staged-profile edits

The profiles named above have `.local.yaml` suffixes and live under `configs/evaluation/`. An old value was required to occur exactly once before each replacement. `S` below is `./runs/r2-wp12b2f/g1-sol3-20260927-2359`; the expanded values in the actual YAML files and runner logs are authoritative. Paths remained under the project root. No tracked `configs/*.yaml` was edited.

| Whole value, old -> new | Staged profiles receiving it |
|---|---|
| `./runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json` -> `S/qwen-base-1536x1024/qwen21-qualification.json`; `b3a84aaf9d34aefbb43ccbe563531975740d859d0ddc182b8508810b71d0d98c` -> `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` | Qwen service, Qwen HTTP dev, served Qwen dev |
| `./runs/r2-wp12b2e/qwen-service-1536x1024/qwen21-service-concurrency.json` -> `S/qwen-service-1536x1024/qwen21-service-concurrency.json`; `d062f8864bbf7edc07a8d61acce803f973494677343ca1b38a7b5ad898a80f3b` -> `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` | Qwen HTTP dev, served Qwen dev |
| `./runs/r2-wp12b2e/qwen-http-dev/qwen21-http-qualification.json` -> `S/qwen-http-dev/qwen21-http-qualification.json`; `daf3e6bc0837562c549c6d1298affc1b07fb0a70ebfa167da8c60ceee35eccd8` -> `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` | Served Qwen dev |
| `./runs/r2-wp12b2e/flux-http-dev/flux2-http-qualification.json` -> `S/flux-http-dev/flux2-http-qualification.json`; `b6907c5278150f13bf54b4a4b340b0ef73e25460f4e2cb7985d733f3fa3517b9` -> `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` | Served FLUX dev |
| `./runs/r2-wp12b2e/flux-http-reference/flux2-http-qualification.json` -> `S/flux-http-reference/flux2-http-qualification.json`; `07dfbf11b76cf28283efc42743c4e5f83ff02271c73263583340d746b5700344` -> `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` | Served FLUX reference |
| `http_qualification.output_directory`: `./runs/r2-wp12b2e/flux-http-reference` -> `S/flux-http-reference` | FLUX HTTP reference only; missing from served FLUX reference is the command-12 defect |
| `http_qualification.output_directory`: `./runs/r2-wp12b2e/flux-http-dev` -> `S/flux-http-dev` | FLUX HTTP dev only |
| `http_qualification.output_directory`: `./runs/r2-wp12b2e/flux-http-eval` -> `S/flux-http-native-mask` | FLUX HTTP native mask only |
| `http_qualification.output_directory`: `./runs/r2-wp12b2e/flux-http-c06` -> `S/flux-http-c06` | FLUX HTTP C06 only |
| `http_qualification.output_directory`: `./runs/r2-wp12b2e/qwen-http-dev` -> `S/qwen-http-dev` | Qwen HTTP dev only |

The served SDXL staged copy is byte-identical to `configs/dev.yaml` (SHA-256 `8e4d92d0ca294cddacebeab236a3059c549f58528557fbb32afc03c6634d1a9d`). The attempt-2 staged copy was also reused byte-identically for commands 1-2. No command-13 profile was created after command 12 failed.

### Technical and visual review

All report paths below are under the run root `runs/r2-wp12b2f/g1-sol3-20260927-2359/`; sample-image names are relative to each report's directory. The reviewed generated files remain raw candidates. A `passed: true` harness result does not certify prompt satisfaction or pixel preservation.

| # | Fresh report path | SHA-256 | Technical verdict | Visual verdict | Sample images |
|---|---|---|---|---|---|
| 1 | `qwen-base-1536x1024/qwen21-qualification.json` | `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` | Passed; Qwen-Image 2.1, 1536x1024, 259.2 s inference, 3876 MiB peak, child reaped | Cobalt-blue mug and recognizable scene; background/table subtly regenerated | `source.png`, `candidate-instruction.png` |
| 2 | `qwen-base-2048/qwen21-qualification.json` | `13c38691da1ceae17cd7094b99c5933dd7c4f3d38d0c78486d367ecf305687b9` | Passed; Qwen-Image 2.1, 2048x2048, 599.7 s inference, 6006 MiB peak, child reaped | Blue mug; background texture/lighting regenerated | `source.png`, `candidate-instruction.png` |
| 3 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` | Passed; 2 callers admitted in one size-2 batch, 440.0 s batch, 5674 MiB peak, service/worker closed | A blue mug and a bright-red mug follow their respective prompts; subtle scene changes | `candidate-service-a.png`, `candidate-service-b.png` |
| 4 | `flux-http-reference/flux2-http-qualification.json` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` | Passed; FLUX.2 Klein, size-2 batch, 3 ordered references sent at 1248x832 (1.5 aspect), cap refusal and teardown verified, 6110 MiB peak | Blue repaint leaves white base/handle portions; reference case adds blue protrusions on left | `candidate-flux-http-a.png`, `candidate-flux-http-b.png`, `candidate-flux-http-reference.png` |
| 5 | `flux-http-dev/flux2-http-qualification.json` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` | Passed; FLUX.2 Klein, size-2 batch, 89.6 s batch, 6110 MiB peak, teardown verified | Blue mug body, white base and handle remain; surrounding layout mostly retained | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 6 | `flux-http-native-mask/flux2-http-qualification.json` | `e4f70b7d6122d47122106cc7241454823ef7cc8f9960de75293029ed19ef4f97` | Passed; FLUX.2 Klein, size-2 batch, 88.5 s batch, 6110 MiB peak, teardown verified | Same partial blue repaint and white lower band/handle | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 7 | `flux-http-c06/flux2-http-qualification.json` | `24ffe6b93d5fa6074634dda309e19bf494c38a32b85d1236a571ef044a4a5db9` | Passed; FLUX.2 Klein, size-2 batch, 89.9 s batch, 6110 MiB peak, teardown verified | Same partial blue repaint and white lower band/handle | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 8 | `qwen-http-dev/qwen21-http-qualification.json` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` | Passed; Qwen-Image 2.1, size-2 batch, 428.0 s batch, 5496 MiB peak; fresh base/service hashes recorded; teardown verified | Both mugs blue, scene remains recognizable with some regeneration | `candidate-qwen-http-a.png`, `candidate-qwen-http-b.png` |
| 9 | `sdxl-images-edit/images-edit-qualification.json` | `dca3f86f51a9d1c7e661f3b3b590105ba68ea4d6272ab9a0c4f735bfefe44b0b` | Passed technically; served v6 Git identity, 5/5 size-2 micro-batches, 385.1 s wall, 7254 MiB peak, process/tree reaped | **Fails prompt:** full-mask changes scene but leaves mug white; partial variants leave it white or add a narrow blue streak | `candidate-full.png`, `candidate-partial.png`, `candidate-round0-caller1.png` |
| 10 | `flux-images-edit-dev/images-edit-qualification.json` | `811bbeaf706e3bda9fe59cd7db8f462a7559a674bb7b2bfa7bfa0b7cdaf12a4c` | Passed technically; served v6 Git identity, 3/3 size-2 micro-batches, 454.6 s wall, 6110 MiB peak, process/tree reaped | Full edit blue; partial edit retains white base, strength variant stays white | `candidate-full.png`, `candidate-partial.png`, `candidate-partial_strength.png` |
| 11 | `qwen-images-edit-dev/images-edit-qualification.json` | `f06a69881555a7fac464874d05008c721465f332d3f908a4b229e0f79384373f` | Passed; served v6 Git identity, 2/2 size-2 micro-batches, 1115.1 s wall, 5332 MiB peak, process/tree reaped | Mug is blue in instruction and paired rounds; background/table subtly regenerated | `candidate-instruction.png`, `candidate-round0-caller0.png`, `candidate-round1-caller1.png` |
| 12 | `flux-images-edit-reference/images-edit-qualification.json` | none | **Failed before report:** owned listener exited; failure artifact hash above | `not_run`; no candidate | none |
| 13 | `qwen-2048-images-edit/images-edit-qualification.json` | none | `not_run` after #12 | `not_run` | none |

The installed runtime identified by these reports is Windows 11, Python 3.12.10, Torch 2.14.0+cu130, WeeLLM `de0fa799329d24448fbdad65fcea57eaa6d653ba` and Diffusers `e0118ade2f60234c41bacf40330a7e2f61108849`; the served v6 reports record both Git installs as non-editable. Qwen reports bind Qwen-Image 2.1 `b3179ad355be050328e483a9dfdd9e60cd62adfa`; FLUX HTTP binds FLUX.2 Klein `e7b7dc27f91deacad38e78976d1f2b499d76a294`. No cloud call or credential load was recorded. All completed reports showed model/resource cleanup, and the runner found 0 MiB/no compute app after every command.

Compared with each stale B2e predecessor, the available candidate image SHA-256s for commands 1-11 match exactly: these are fresh code/schema qualifications, not a visual improvement claim. Qwen base and service implementation digests changed; Qwen service now binds the new base report hash. FLUX HTTP and Qwen HTTP implementation digests changed, and Qwen HTTP binds the fresh base/service hashes. Served reports 9-11 changed from schema v5 to v6 with installed Git commit/editable provenance; their wall times and peaks differed modestly (SDXL 382.4 -> 385.1 s and 7254 -> 7254 MiB; FLUX 530.9 -> 454.6 s and 6114 -> 6110 MiB; Qwen 1109.3 -> 1115.1 s and 5684 -> 5332 MiB). The B2e command-12 report was v5, but no fresh report or image exists for comparison. Command 13 has no fresh comparison.

### Checkers and Configuration audit

Both checkers were run with project-local TMP/TEMP against all 11 staged profiles used by commands 1-12; full output is under `checks/` in the run root, named `<profile>-bindings.log` and `<profile>-composition.log`. `verify_bindings.py` exited **0** for each profile (5-15 `OK` bindings per profile, `failures 0`). `check_composition.py` exited **1** for each: unrebuilt bindings still point at v5 served reports or stale Qwen/HTTP evidence, and command 12's served FLUX reference profile additionally rejects the fresh FLUX HTTP report because its configuration hash differs. This is a truthful failed composition gate, not a release pass. The stage-specific `load_runtime_settings` CPU dry-run passed immediately before every launched command.

| Operational value or behavior | Validated configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Absolute child interpreter and project-local temp | Runner child argv; `.venv/Scripts/python.exe`; `TMP`/`TEMP` | `Resolve-Path`/`Test-Path` before launch; runner checks temp containment | Absolute interpreter appears in every `logs/*.log` first record | All 12 children launched, unlike attempt 2; all waits bounded | test-only |
| Staged profile location | `load_runtime_settings` under `configs/` | Loader path validation and CPU dry-run before each command | Ignored `configs/evaluation/*.local.yaml` copies | 12 CPU dry-runs passed; attempt 1's `.tmp` location failed | safety-bound path policy |
| Prerequisite report paths and SHA-256s | `editor.local_services.*.service.*_evidence_{path,sha256}`, `editor.services.*.http_evidence_{path,sha256}` | Exact whole-value replacement from recomputed report hash; binding checker | Staged mappings above; tracked profiles unchanged | 11 binding-check exits 0; command-12 mismatch surfaced by composition | configurable; old tracked values await G2 |
| FLUX/Qwen HTTP output directory | `editor.services.*.http_qualification.output_directory` | Project-local path; included in HTTP configuration digest | Five fresh staged HTTP directories | Command 12 startup failure and `7c0f...` vs `3d62...` diagnostic prove a missing override is invalid | configurable; command-12 missing staged override is a defect |
| Run output directory | CLI `--output-dir` under `runs/` | `Test-Path` false immediately before every launch; runner also refuses existing output | One new run ID, 12 unique attempted directories | Eleven reports; command-12 failure artifact; command-13 path absent | configurable |
| GPU/deadline/concurrency observation | Existing profile limits, task decision 53 and bounded runner | One GPU model at a time; 1200 s outer wait; per-generation configured deadlines at most 900 s | Existing one-GPU profiles and fixed task prompts/seeds | Actual batch sizes, 11 passing reports, one early failure; 0 MiB/no compute app after each | configurable profile values; test-only task bounds/fixtures |

No runtime literals or defaults were added. The retained prompt strings, seeds, source/reference hashes and 13-command order are test-only handoff fixtures; report/schema field names are protocol-bound. The command-12 HTTP output-directory omission is classified as a **defect**, not an acceptable constant. The full CPU suite, Linux, cloud, quality acceptance and performance benchmarking were `not_run` in this G1 GPU assignment. No commit, push or stash was performed.

### G2 handoff

- **Current status:** G1 is BLOCKED at command 12. Eleven fresh technical reports are available, but SDXL and FLUX visual defects remain, command 12 has only a failure artifact, command 13 is `not_run`, and no staged profile passes composition. G2 must not mark the 13-report evidence set complete.
- **What was already done:** Fixed the attempt-2 invocation error without source edits, verified `.venv` and config loads, executed 12 commands sequentially, captured GPU/process state, inspected representative images and B2e comparisons, recomputed report hashes, and ran both checkers on all used staged profiles. Attempt 1 and 2 directories and staged profiles, tracked configs, unrelated user changes and private data were untouched.
- **What the next agent must do:** Resolve the command-12 staged-profile closure before any user-authorized continuation: set its `http_qualification.output_directory` to the same fresh value used for the FLUX reference HTTP report while keeping the new path/digest binding, dry-run config and composition, then use a *new absent* output path for the served FLUX reference command. Do not reuse the failed directory. The Qwen 2048 served command still needs a staged profile with the fresh 2048 base path/digest, a CPU config dry-run and an absent output path. After all 13 reports pass technical and visual review, **G2** must rebind tracked profiles by whole-value replacement of every reviewed report path/SHA-256 **and the HTTP output directories in the configuration closure**, then rerun binding and composition checks. Investigate the SDXL and partial FLUX visual failures before any quality or release claim.
- **What must not be repeated:** Do not rerun commands 1-11 merely to repair the command-12 staged config, present binding-check exit 0 as composition success, substitute a model or reference, relabel absent reports, reuse occupied output directories, edit runtime code for this G1 task, touch earlier attempt evidence, or start command 13 after command 12's recorded failure in this attempt.

## GPU G1 (Astra attempt 1)

### Task brief, plan and Configuration impact

- **Task / role / model:** WP12-B2f G1 escalation attempt 1; primary qualification and evidence reviewer; GPT-6 Astra, after Sol's three attempts (decision 88).
- **Objective / acceptance:** Verify the command-12 startup diagnosis on CPU, stage corrected evidence closure, execute only commands 12 and 13 in order, review actual reports/images, and check one consolidated four-profile set containing all 13 fresh bindings. Record exact G2 replacements without applying them to tracked profiles.
- **Current status:** CPU diagnosis and staging. Commands 1-11 are retained from `runs/r2-wp12b2f/g1-sol3-20260927-2359/`; they must not be rerun.
- **Scope / constraints:** Only new ignored evaluation profiles, fresh run artifacts, and this task section. No runtime/source or tracked-config edits; no installs, downloads, external network/cloud, secret reads, commit, push or stash. Existing unrelated working-tree changes are preserved. No STATUS, PROJECT_CONTEXT or implementation-notes edits.
- **Plan:** Trace production hash/startup validation; reproduce failure and success on CPU; stage whole-value path/digest and HTTP output-directory replacements; dry-load each profile; run #12 then #13 with absolute project `.venv` Python, project-local TMP/TEMP, one heavy model and absent outputs; stop at first failure; inspect technical and visual evidence; consolidate fresh prerequisites and served capability artifacts in four staged original-profile copies; run both requested checkers; audit changes and hand off exact G2 edits.
- **Configuration impact:** `editor.local_services.*.service.{capability,concurrency}_evidence_{path,sha256}`, `editor.services.*.http_evidence_{path,sha256}`, `editor.services.*.http_qualification.output_directory`, and `editor.openai_images_routes.*.capability_evidence_{path,sha256}` in staged dev, r1-private, native-mask and C06 copies. Existing schemas and production loaders remain authoritative. CLI config/output paths and local TMP/TEMP are operational overrides. Model, device, dtype, resource/concurrency, inference, deadlines and lifecycle settings remain unchanged. No runtime literals or defaults are introduced.
- **Run root:** `runs/r2-wp12b2f/g1-astra1-20260928-020149/`. Every Python command sets project-local TMP/TEMP and uses the absolute `.venv` interpreter.

### Diagnosis evidence (CPU)

**Verdict: Sol's configuration-hash diagnosis is confirmed.** `checks/diagnosis.json` records the complete semantic difference and CPU results (exit 0). The only differences between command 4 and command 12 profiles were the HTTP evidence path, digest and HTTP output directory. Command 4 hashed to `7c0f95d64219488c241663b65a6219b2f20a1d5a08d9348d98d8dd1e6ae6a0fe`, exactly the fresh #4 report; command 12 hashed to `3d623d368420eeda8b87bd7ee0f14187dade246b1134f3f80bd5d0171362fd9f`.

`src/image_correction/flux2_private_http.py:562` builds sorted compact JSON from route ID, the route dump excluding only `http_evidence_path` and `http_evidence_sha256`, the selected local-service dump, resolved cache/temp/output roots, base/service report hashes and the offline-only invariant; it hashes the encoded JSON with SHA-256. Therefore `http_qualification.output_directory` is material. `managed_service_server.py:190` selects the named local service before resolution, and lines 218-230 invoke `validate_flux_http_report` before constructing a reference-enabled service. The CPU reproduction uses this same local-service selection and the production functions, not an independently approximated hash.

The unchanged command-12 profile fails with `FluxHttpError('FLUX HTTP qualification is unavailable')`, caused by `ValueError('FLUX HTTP qualification identity or code changed')`. Command 4's staging profile itself still points at the older HTTP report, so its validation also fails; that does not contradict its computed hash matching the fresh #4 report. The newly staged command-12 profile has both the fresh binding and matching output directory: production `validate_flux_http_report` now passes and computes the exact fresh #4 hash. No other hashed field changed. Both new staged configs pass `load_runtime_settings(path, '.')`; Qwen's production `load_qwen21_capacity_one_binding` also passes at 2048x2048. Staging/preflight command exit: 0. See `checks/staged-edits.json` for every old/new scalar and result.

Existing Sol logs provide no additional internal exception: `editor-serve.log` is zero bytes; the wrapper records exit 2 after 32.4 s, and `images-edit-failure.json` records zero cases, an exited owned listener, endpoint refusal, process/tree reaped, resources returned and 0 MiB peak. The CPU failure reproduction establishes the defective prerequisite, but is not presented as a recovered traceback from the old process. No source/logging changes were made.

### Profiles used for commands 12 and 13: exact staged edits

Each replacement matched a complete YAML scalar exactly once; each destination was created exclusively and never overwrote an existing profile. Digests were recomputed from the fresh artifact bytes. The following profiles were copied from their named tracked originals, not from a partly rebound prior attempt.

Original `configs/r1-private-flux-evaluation.example.yaml` -> new staging `configs/evaluation/r2-wp12b2f-astra1-served-flux-reference.local.yaml`. CPU load and selected listener prerequisite check: **passed**.

| Configuration field | Old value | New value |
|---|---|---|
| `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-reference/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json` |
| `editor.services.flux2-klein.http_evidence_sha256` | `07dfbf11b76cf28283efc42743c4e5f83ff02271c73263583340d746b5700344` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` |
| `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-reference` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference` |

Original `configs/dev.yaml` -> new staging `configs/evaluation/r2-wp12b2f-astra1-served-qwen-2048.local.yaml`. CPU load and selected listener prerequisite check: **passed**.

| Configuration field | Old value | New value |
|---|---|---|
| `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/sdxl-images-edit/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-capability.json` |
| `editor.openai_images_routes.sdxl-images-edit.capability_evidence_sha256` | `2f1e9dc042309d5a218012e9fa81c75975a25208137c07ea4e7988ab7931fcbf` | `f96e7373b245297216a16d2b2de7df0d899650a8ae8075c300f3a63f93a52e7a` |
| `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/flux-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-capability.json` |
| `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `e034a165a975fa4078822f64a67d479a39f4b0b8783a8cf3e3e3cd5662b454bb` | `83d415c6920d35fd2bad85c9020cb507b360d149cc9796361e26528456fc1e41` |
| `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-capability.json` |
| `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_sha256` | `3e1b3d813db8467ac63529d451ec78d9c786d88aa57319470e74612e86010bfe` | `1ece3c1a5d316cef645ee73b7836f1bc250ebde542268e5993505d5fce842947` |
| `editor.local_services.qwen-image.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` |
| `editor.local_services.qwen-image.service.capability_evidence_sha256` | `b3a84aaf9d34aefbb43ccbe563531975740d859d0ddc182b8508810b71d0d98c` | `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` |
| `editor.local_services.qwen-image.service.concurrency_evidence_path` | `./runs/r2-wp12b2e/qwen-service-1536x1024/qwen21-service-concurrency.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` |
| `editor.local_services.qwen-image.service.concurrency_evidence_sha256` | `d062f8864bbf7edc07a8d61acce803f973494677343ca1b38a7b5ad898a80f3b` | `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` |
| `editor.local_services.qwen-image-2048.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-2048/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` |
| `editor.local_services.qwen-image-2048.service.capability_evidence_sha256` | `2696c60d9f9e7b760dad058de50e1e20b7d31bba27e8d3c5d9097f176e8cf7a8` | `13c38691da1ceae17cd7094b99c5933dd7c4f3d38d0c78486d367ecf305687b9` |
| `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-dev/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json` |
| `editor.services.flux2-klein.http_evidence_sha256` | `b6907c5278150f13bf54b4a4b340b0ef73e25460f4e2cb7985d733f3fa3517b9` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` |
| `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev` |
| `editor.services.qwen-image.http_evidence_path` | `./runs/r2-wp12b2e/qwen-http-dev/qwen21-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json` |
| `editor.services.qwen-image.http_evidence_sha256` | `daf3e6bc0837562c549c6d1298affc1b07fb0a70ebfa167da8c60ceee35eccd8` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` |
| `editor.services.qwen-image.http_qualification.output_directory` | `./runs/r2-wp12b2e/qwen-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev` |

### Command 12 technical and visual review

- Exit **0**; outer wall 592.5 s, report wall 579.375 s. GPU before/after **0 / 0 MiB**, no compute apps before/after, measured peak **6110 MiB**. The report confirms endpoint refusal after shutdown, owned process/tree reaped and resources returned. Exact argv and snapshots: `logs/12-flux-images-edit-reference.log`.
- Served schema v6; FLUX.2 Klein revision `e7b7dc27f91deacad38e78976d1f2b499d76a294`; WeeLLM `de0fa799329d24448fbdad65fcea57eaa6d653ba`, Diffusers `e0118ade2f60234c41bacf40330a7e2f61108849`, both installed non-editable. Windows 11 / Python 3.12.10 / Torch 2.14.0+cu130. No cloud call or credential load.
- Three of three paired rounds used size-2 micro-batches, with two concurrent admissions per round; batch times 89.344, 89.843 and 89.343 s. Inference times 75.500, 75.750 and 75.657 s; no single generation exceeded 900 s. Scheduler finished with 10 completed requests, queue depth 0, active batches 0 and workers 0.
- Source/candidate canvas is 1536x1024. Three ordered 1536x1024 references were transmitted as actual image bytes at 1248x832 (1.5 aspect preserved), below the 1,048,576-pixel reference cap. Wrong model, invalid mask/geometry/size, reference overflow, oversized reference, invalid size multiple and reference geometry checks returned their recorded refusals.
- **Visual:** full-mask output paints the mug cobalt blue. Partial and reference outputs leave a white lower band, white interior and parts of the handle; the strength variant remains mostly white. Paired callers reproduce the incomplete repaint. Scene layout remains recognizable, but texture/pixels change: partial/reference outside-mask MAE is 2.532746 / 2.587634, so there is no pixel-exact preservation claim. All inspected images are raw candidates.
- Opened source, full, partial, partial-strength, reference and both round-0 images. Rounds 1 and 2 are byte-identical to the corresponding reviewed round-0 images, verified by SHA-256. Samples: `flux-images-edit-reference/candidate-full.png`, `flux-images-edit-reference/candidate-reference.png`, `flux-images-edit-reference/candidate-partial_strength.png` under this run root.
- B2e comparison: served schema v5 -> v6 with Git-install identity evidence and current implementation digest; report wall 574.297 -> 579.375 s; peak remains 6110 MiB; all ten candidate files match B2e byte-for-byte. This is technical requalification, not a quality improvement. Full comparison: `checks/12-review.json`.

### Command 13 technical and visual review

- Exit **0**; outer wall 641.0 s, report wall 612.328 s. GPU before/after **0 / 0 MiB**, no compute apps before/after, peak **5390 MiB**. The report confirms endpoint refusal after shutdown, owned process/tree reaped and resources returned. Exact argv and snapshots: `logs/13-qwen-2048-images-edit.log`.
- Qwen-Image 2.1, 2048x2048, instruction-only, capacity one; schema `images_edit_capacity_one_qualification_v3`. One size-1 batch completed in 576.094 s; 20 steps, 561.984 s inference, 28.099 s/step and 12.782 s startup. The generation stayed below 900 s. No micro-batching is claimed for this route.
- The second caller was refused with HTTP 429 `overloaded` while the first request was in flight (sent 0.359 s after the held request started; response 0.016 s). Wrong-model, mask-unsupported, size-mismatch and reference-overflow checks returned the expected refusals. Scheduler finished with one completion, zero queue/active batches/workers. No cloud call or credential load. Installed runtime/Git identities match command 12; the Qwen model revision is retained in the actual report.
- **Visual:** the complete mug, including handle, is cobalt blue and the scene remains recognizable. However, table/background texture and lighting are regenerated, with faint vertical green/magenta marks in the background and foreground. This passes the visible color instruction but is not a clean preservation/quality acceptance. Opened the actual source and raw candidate; samples: `qwen-2048-images-edit/source.png` and `qwen-2048-images-edit/candidate-instruction.png` under this run root.
- B2e comparison: capacity-one schema v2 -> v3 with current source and installed Git provenance; report wall 607.891 -> 612.328 s; peak remains 5390 MiB. The candidate is byte-identical to B2e (SHA-256 `ada9fdc677dc27a5a6d47d6de5c0975ad83edabd13fb6565222ba49ebad716b5`). Full comparison: `checks/13-review.json`.

### Consolidated 13-report evidence table

Reports 1-11 were not rerun: bytes and `passed` fields were rechecked, and their explicitly attributed Sol-attempt-3 visual reviews are retained. Reports 12-13 were generated and visually reviewed in this attempt. Sample names are relative to their report directory. All report digests below were recomputed. All 13 pass technically; this does not remove the recorded visual limitations.

| # | Fresh report path | SHA-256 | Technical verdict | Visual verdict | Sample images |
|---|---|---|---|---|---|
| 1 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` | `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` | Passed; Qwen-Image 2.1, 1536x1024, 259.2 s inference, 3876 MiB peak, child reaped | Cobalt-blue mug and recognizable scene; background/table subtly regenerated (Sol attempt 3 review retained) | `source.png`, `candidate-instruction.png` |
| 2 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` | `13c38691da1ceae17cd7094b99c5933dd7c4f3d38d0c78486d367ecf305687b9` | Passed; Qwen-Image 2.1, 2048x2048, 599.7 s inference, 6006 MiB peak, child reaped | Blue mug; background texture/lighting regenerated (Sol attempt 3 review retained) | `source.png`, `candidate-instruction.png` |
| 3 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` | `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` | Passed; 2 callers admitted in one size-2 batch, 440.0 s batch, 5674 MiB peak, service/worker closed | A blue mug and a bright-red mug follow their respective prompts; subtle scene changes (Sol attempt 3 review retained) | `candidate-service-a.png`, `candidate-service-b.png` |
| 4 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` | Passed; FLUX.2 Klein, size-2 batch, 3 ordered references sent at 1248x832 (1.5 aspect), cap refusal and teardown verified, 6110 MiB peak | Blue repaint leaves white base/handle portions; reference case adds blue protrusions on left (Sol attempt 3 review retained) | `candidate-flux-http-a.png`, `candidate-flux-http-b.png`, `candidate-flux-http-reference.png` |
| 5 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` | Passed; FLUX.2 Klein, size-2 batch, 89.6 s batch, 6110 MiB peak, teardown verified | Blue mug body, white base and handle remain; surrounding layout mostly retained (Sol attempt 3 review retained) | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 6 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json` | `e4f70b7d6122d47122106cc7241454823ef7cc8f9960de75293029ed19ef4f97` | Passed; FLUX.2 Klein, size-2 batch, 88.5 s batch, 6110 MiB peak, teardown verified | Same partial blue repaint and white lower band/handle (Sol attempt 3 review retained) | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 7 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json` | `24ffe6b93d5fa6074634dda309e19bf494c38a32b85d1236a571ef044a4a5db9` | Passed; FLUX.2 Klein, size-2 batch, 89.9 s batch, 6110 MiB peak, teardown verified | Same partial blue repaint and white lower band/handle (Sol attempt 3 review retained) | `candidate-flux-http-a.png`, `candidate-flux-http-b.png` |
| 8 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` | Passed; Qwen-Image 2.1, size-2 batch, 428.0 s batch, 5496 MiB peak; fresh base/service hashes recorded; teardown verified | Both mugs blue, scene remains recognizable with some regeneration (Sol attempt 3 review retained) | `candidate-qwen-http-a.png`, `candidate-qwen-http-b.png` |
| 9 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-qualification.json` | `dca3f86f51a9d1c7e661f3b3b590105ba68ea4d6272ab9a0c4f735bfefe44b0b` | Passed technically; served v6 Git identity, 5/5 size-2 micro-batches, 385.1 s wall, 7254 MiB peak, process/tree reaped | **Fails prompt:** full-mask changes scene but leaves mug white; partial variants leave it white or add a narrow blue streak (Sol attempt 3 review retained) | `candidate-full.png`, `candidate-partial.png`, `candidate-round0-caller1.png` |
| 10 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-qualification.json` | `811bbeaf706e3bda9fe59cd7db8f462a7559a674bb7b2bfa7bfa0b7cdaf12a4c` | Passed technically; served v6 Git identity, 3/3 size-2 micro-batches, 454.6 s wall, 6110 MiB peak, process/tree reaped | Full edit blue; partial edit retains white base, strength variant stays white (Sol attempt 3 review retained) | `candidate-full.png`, `candidate-partial.png`, `candidate-partial_strength.png` |
| 11 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-qualification.json` | `f06a69881555a7fac464874d05008c721465f332d3f908a4b229e0f79384373f` | Passed; served v6 Git identity, 2/2 size-2 micro-batches, 1115.1 s wall, 5332 MiB peak, process/tree reaped | Mug is blue in instruction and paired rounds; background/table subtly regenerated (Sol attempt 3 review retained) | `candidate-instruction.png`, `candidate-round0-caller0.png`, `candidate-round1-caller1.png` |
| 12 | `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-qualification.json` | `efe443aa367373db018ae8911fe2031c73daaa6d6e95cf0ac4c75074ed86d206` | Passed; served v6; 3/3 size-2 batches; 3 ordered references at 1248x832; 6110 MiB peak; cleanup passed | Full-mask blue mug; partial/reference leave white base/handle; strength variant mostly white; scene changes | `candidate-full.png`, `candidate-reference.png`, `candidate-partial_strength.png` |
| 13 | `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-qualification.json` | `e446a12639acc3c12fe36c18e86184e26b45892cf57d892440c49432de5a4772` | Passed; capacity-one v3; 2048x2048; 429 while first request in flight; 561.984 s inference; 5390 MiB peak; cleanup passed | Blue mug; regenerated table/background with faint green/magenta vertical marks; preservation quality limited | `source.png`, `candidate-instruction.png` |

### Executed commands and exit codes

The existing bounded runner received the absolute interpreter for itself and its child. Every launch repeated the CPU config load and checked `Test-Path` for the interpreter (true) and final output directory (false). The runner independently refuses an existing output. Outer watchdog: 1200 s; unchanged per-generation limits at most 900 s. Every Python command inherited project-local TMP/TEMP. No heavy commands overlapped.

| Command | Exit | GPU MiB before / after | Evidence |
|---|---:|---|---|
| CPU production hash/startup reproduction via absolute `.venv` Python stdin | 0 (expected old-profile validator rejection recorded) | No model launched | `checks/diagnosis.json` |
| CPU staging, `load_runtime_settings` and production FLUX/Qwen prerequisite validators | 0 | No model launched | `checks/staged-edits.json` |
| #12 served FLUX reference | 0 | 0 / 0 | `logs/12-flux-images-edit-reference.log` |
| #13 served Qwen 2048 capacity one | 0 | 0 / 0 | `logs/13-qwen-2048-images-edit.log` |
| CPU report hash/comparison extraction and consolidated profile loads | 0 | No model launched | `checks/retained-reports.json`, `checks/12-review.json`, `checks/13-review.json`, `checks/consolidated-edits.json` |

Exact GPU commands (JSON argv avoids shell quoting ambiguity):

```json
[
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  ".tmp/r2_wp12b2f_g1_run.py",
  "--name",
  "12-flux-images-edit-reference",
  "--output-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference",
  "--log-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/logs",
  "--deadline-seconds",
  "1200",
  "--",
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  "-m",
  "image_correction.images_edit_qualification",
  "--project-root",
  ".",
  "--config",
  "configs/evaluation/r2-wp12b2f-astra1-served-flux-reference.local.yaml",
  "--route-id",
  "flux2-klein-images-edit",
  "--source",
  "runs/e2e-white-mug-20260923/source.png",
  "--source-sha256",
  "61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9",
  "--reference",
  "runs/r2-wp12b2/inputs/flux-reference-0-1536x1024.png",
  "--reference-sha256",
  "65dd1a61f662921112d19833291d3dc5dfbef44e96fe8dcd122256170c5003e5",
  "--reference",
  "runs/r2-wp12b2/inputs/flux-reference-1-1536x1024.png",
  "--reference-sha256",
  "0079b7418708a1c256161d536d03237165fc7869bd52c398a91c1ec97b2064ee",
  "--reference",
  "runs/r2-wp12b2/inputs/flux-reference-2-1536x1024.png",
  "--reference-sha256",
  "3b93a8bfdebd36defc09289f3660adc5d2e075b0abd076a8987a2d6a59a8ae04",
  "--output-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference",
  "--prompt",
  "Paint the mug cobalt blue.",
  "--seed",
  "20260926",
  "--strength",
  "0.6",
  "--concurrent-rounds",
  "3",
  "--poll-milliseconds",
  "200"
]
```

```json
[
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  ".tmp/r2_wp12b2f_g1_run.py",
  "--name",
  "13-qwen-2048-images-edit",
  "--output-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit",
  "--log-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/logs",
  "--deadline-seconds",
  "1200",
  "--",
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  "-m",
  "image_correction.images_edit_capacity_one_qualification",
  "--project-root",
  ".",
  "--config",
  "configs/evaluation/r2-wp12b2f-astra1-served-qwen-2048.local.yaml",
  "--route-id",
  "qwen-image-2048-images-edit",
  "--source",
  "runs/r2-wp12b2/inputs/qwen-source-2048x2048.png",
  "--source-sha256",
  "37f899378923ff3596618030e64c9c98c0b215bdc3362c01d1d5986bfd7fd748",
  "--output-dir",
  "runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit",
  "--prompt",
  "Paint the mug cobalt blue.",
  "--seed",
  "20260926",
  "--poll-milliseconds",
  "200"
]
```

### Consolidated composition result

**PASS.** A single consolidated set contains all 13 fresh report bindings together, using the companion `images-edit-capability.json` files for served routes (those artifacts bind the qualification report SHA-256). Report and capability digests are different artifacts and must not be interchanged. All four new profiles pass `load_runtime_settings(path, '.')`.

| Original profile | Consolidated staged profile | Scalar edits | SHA-256 of staged YAML |
|---|---|---:|---|
| `configs/dev.yaml` | `configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml` | 20 | `57cb94601552775c6b06dad7788b3544ee8700e846519d54f5c6239788a5b765` |
| `configs/r1-private-flux-evaluation.example.yaml` | `configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml` | 5 | `3602e44c9778f28c748acddced7a40a1f111a03933539a128fb71afaafa23fb9` |
| `configs/flux2-klein-native-mask.example.yaml` | `configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml` | 3 | `e5fd3e55437716db23175c4ebbea47304fe6daddd1986c6b17774fd39e503e19` |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml` | 3 | `414cedb47b304a49daec23cb1c3cd6efafc8beebb5b2cbccff635188beeba27d` |

`verify_bindings.py`: **exit 0**, 35 OK bindings, `failures 0`. `check_composition.py`: **exit 0**, 14 OK listener/route checks (dev 8, r1-private 3, native-mask 1, C06 2), no failures. Both ran on exactly the same four-profile set, with the absolute project interpreter, inherited project-local TMP/TEMP and a 300-second CPU-command timeout. Full stdout/stderr and exact argv are also preserved in `checks/checker-results.json` and the two `checks/consolidated-*.log` files. GPU after all checks: 0 MiB, no compute apps.

**bindings command (exit 0):**

```json
[
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  ".tmp/wp12b2/verify_bindings.py",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml"
]
```

```text
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.openai_images_routes.sdxl-images-edit.capability_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-capability.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-capability.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-capability.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path ./runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-capability.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.sdxl.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.sdxl.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.flux2-klein.service.capability_evidence_path ./runs/r2-wp12b2/flux-base-dev/flux2-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.flux2-klein.service.concurrency_evidence_path ./runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.qwen-image.service.capability_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.qwen-image.service.concurrency_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.local_services.qwen-image-2048.service.capability_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.services.flux2-klein.http_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml .editor.services.qwen-image.http_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path ./runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-capability.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local_services.sdxl.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local_services.sdxl.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local_services.flux2-klein.service.capability_evidence_path ./runs/r2-wp12b2/flux-base-reference/flux2-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.local_services.flux2-klein.service.concurrency_evidence_path ./runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml .editor.services.flux2-klein.http_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml .editor.local.service.capability_evidence_path ./runs/r2-wp12b2/flux-base-dev/flux2-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml .editor.local.service.concurrency_evidence_path ./runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml .editor.local_services.flux2-klein.service.capability_evidence_path ./runs/r2-wp12b2/flux-base-dev/flux2-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml .editor.local_services.flux2-klein.service.concurrency_evidence_path ./runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml .editor.services.flux2-klein.http_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local_services.sdxl.service.capability_evidence_path ./runs/r2-wp12b1/sdxl-base/sdxl-editor-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local_services.sdxl.service.concurrency_evidence_path ./runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local_services.flux2-klein.service.capability_evidence_path ./runs/r2-wp12b2/flux-base-dev/flux2-qualification.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.local_services.flux2-klein.service.concurrency_evidence_path ./runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json
OK          configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml .editor.services.flux2-klein.http_evidence_path ./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json
failures 0
```

**composition command (exit 0):**

```json
[
  "D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.venv\\Scripts\\python.exe",
  ".tmp/wp12b2c/check_composition.py",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml",
  "configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml"
]
```

```text
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml listener sdxl OK sdxl-qualified-e23d53e4bb67282ee3186dfc
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml listener flux2-klein OK flux2-native-mask-0f9c2d442f1baace68332e78 +http
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml listener qwen-image OK qwen21-instruction-6aef8f692b038eb232acd2ef +http
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml listener qwen-image-2048 OK qwen21-single-request-c23ff9befaf04a33abbbbf02 capacity_one 2048x2048
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml route sdxl-images-edit OK openai_images_edit_probe_v4
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml route flux2-klein-images-edit OK openai_images_edit_probe_v4
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml route qwen-image-images-edit OK openai_images_edit_probe_v4
configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml route qwen-image-2048-images-edit OK openai_images_edit_probe_v4
configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml listener sdxl OK sdxl-qualified-e23d53e4bb67282ee3186dfc
configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml listener flux2-klein OK flux2-references-5092f4f106e2c100ca0e9450 +http
configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml route flux2-klein-images-edit OK openai_images_edit_probe_v4
configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml listener flux2-klein OK flux2-native-mask-62cb2ba6be068e8b963e849d +http
configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml listener sdxl OK sdxl-qualified-e23d53e4bb67282ee3186dfc
configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml listener flux2-klein OK flux2-native-mask-62cb2ba6be068e8b963e849d +http
```

### Exact whole-value G2 replacements

The following is the complete, tested G2 edit list for the tracked originals. **Not applied in G1.** Apply each old scalar -> new scalar exactly once in its named original; preserve all other values. Each replacement below is already applied in the corresponding consolidated staging copy. The machine-readable source is `checks/consolidated-edits.json`. HTTP output-directory values must remain those used by the fresh HTTP reports, even though served reports 12-13 live under a different run root.

**`configs/dev.yaml`** (tested example: `configs/evaluation/r2-wp12b2f-astra1-consolidated-dev.local.yaml`)

| ID | Configuration field | Old whole value | New whole value |
|---|---|---|---|
| G2-01 | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/sdxl-images-edit/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-capability.json` |
| G2-02 | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_sha256` | `2f1e9dc042309d5a218012e9fa81c75975a25208137c07ea4e7988ab7931fcbf` | `f96e7373b245297216a16d2b2de7df0d899650a8ae8075c300f3a63f93a52e7a` |
| G2-03 | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/flux-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-capability.json` |
| G2-04 | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `e034a165a975fa4078822f64a67d479a39f4b0b8783a8cf3e3e3cd5662b454bb` | `83d415c6920d35fd2bad85c9020cb507b360d149cc9796361e26528456fc1e41` |
| G2-05 | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-capability.json` |
| G2-06 | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_sha256` | `3e1b3d813db8467ac63529d451ec78d9c786d88aa57319470e74612e86010bfe` | `1ece3c1a5d316cef645ee73b7836f1bc250ebde542268e5993505d5fce842947` |
| G2-07 | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-2048-images-edit/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-capability.json` |
| G2-08 | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_sha256` | `8db18dcfedd6d0063f0c98dfdc8de7215710e991a21f1e701d739e1cf954d432` | `348b3ce038b27d36b1194863001895e076585e2ec9446ab441f25fa59e819fd4` |
| G2-09 | `editor.local_services.qwen-image.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` |
| G2-10 | `editor.local_services.qwen-image.service.capability_evidence_sha256` | `b3a84aaf9d34aefbb43ccbe563531975740d859d0ddc182b8508810b71d0d98c` | `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` |
| G2-11 | `editor.local_services.qwen-image.service.concurrency_evidence_path` | `./runs/r2-wp12b2e/qwen-service-1536x1024/qwen21-service-concurrency.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` |
| G2-12 | `editor.local_services.qwen-image.service.concurrency_evidence_sha256` | `d062f8864bbf7edc07a8d61acce803f973494677343ca1b38a7b5ad898a80f3b` | `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` |
| G2-13 | `editor.local_services.qwen-image-2048.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-2048/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` |
| G2-14 | `editor.local_services.qwen-image-2048.service.capability_evidence_sha256` | `2696c60d9f9e7b760dad058de50e1e20b7d31bba27e8d3c5d9097f176e8cf7a8` | `13c38691da1ceae17cd7094b99c5933dd7c4f3d38d0c78486d367ecf305687b9` |
| G2-15 | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-dev/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json` |
| G2-16 | `editor.services.flux2-klein.http_evidence_sha256` | `b6907c5278150f13bf54b4a4b340b0ef73e25460f4e2cb7985d733f3fa3517b9` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` |
| G2-17 | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev` |
| G2-18 | `editor.services.qwen-image.http_evidence_path` | `./runs/r2-wp12b2e/qwen-http-dev/qwen21-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json` |
| G2-19 | `editor.services.qwen-image.http_evidence_sha256` | `daf3e6bc0837562c549c6d1298affc1b07fb0a70ebfa167da8c60ceee35eccd8` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` |
| G2-20 | `editor.services.qwen-image.http_qualification.output_directory` | `./runs/r2-wp12b2e/qwen-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev` |

**`configs/r1-private-flux-evaluation.example.yaml`** (tested example: `configs/evaluation/r2-wp12b2f-astra1-consolidated-r1-private.local.yaml`)

| ID | Configuration field | Old whole value | New whole value |
|---|---|---|---|
| G2-21 | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/flux-images-edit-reference/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-capability.json` |
| G2-22 | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `2be723c6dd2d66a65d58fecaa3729d1e6e5fc446b0e032eddc93841c2ce8b242` | `887fc43f855f8dbb64f5c4c2d26bcf1aa486ae568d033e737101e02c30f0d6f8` |
| G2-23 | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-reference/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json` |
| G2-24 | `editor.services.flux2-klein.http_evidence_sha256` | `07dfbf11b76cf28283efc42743c4e5f83ff02271c73263583340d746b5700344` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` |
| G2-25 | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-reference` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference` |

**`configs/flux2-klein-native-mask.example.yaml`** (tested example: `configs/evaluation/r2-wp12b2f-astra1-consolidated-native-mask.local.yaml`)

| ID | Configuration field | Old whole value | New whole value |
|---|---|---|---|
| G2-26 | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-eval/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json` |
| G2-27 | `editor.services.flux2-klein.http_evidence_sha256` | `53746590ad6877dcd8492a1c551e9c7b5fbadf4cba80ff419b48253588257269` | `e4f70b7d6122d47122106cc7241454823ef7cc8f9960de75293029ed19ef4f97` |
| G2-28 | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-eval` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask` |

**`configs/r1-c06-three-route-evaluation.example.yaml`** (tested example: `configs/evaluation/r2-wp12b2f-astra1-consolidated-c06.local.yaml`)

| ID | Configuration field | Old whole value | New whole value |
|---|---|---|---|
| G2-29 | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-c06/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json` |
| G2-30 | `editor.services.flux2-klein.http_evidence_sha256` | `4a371b62f20450750941355e39ecda0d732ac049f31074ba6a8e0b29a78ce749` | `24ffe6b93d5fa6074634dda309e19bf494c38a32b85d1236a571ef044a4a5db9` |
| G2-31 | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-c06` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06` |

### Configuration audit

One row below per changed YAML scalar; IDs refer to the exact old/new values above. The example/profile column names the tested staging member. Run-specific staging edits listed earlier are subsets of these same changes; the final dev copy additionally binds the new #13 capability artifact. The schema/source of truth remains the existing runtime config models and production evidence validators; no setting, validator or runtime literal was added or weakened.

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| G2-01: exact replacement above | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-02: exact replacement above | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-03: exact replacement above | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-04: exact replacement above | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-05: exact replacement above | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-06: exact replacement above | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-07: exact replacement above | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-08: exact replacement above | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-09: exact replacement above | `editor.local_services.qwen-image.service.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-10: exact replacement above | `editor.local_services.qwen-image.service.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-11: exact replacement above | `editor.local_services.qwen-image.service.concurrency_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-12: exact replacement above | `editor.local_services.qwen-image.service.concurrency_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-13: exact replacement above | `editor.local_services.qwen-image-2048.service.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-14: exact replacement above | `editor.local_services.qwen-image-2048.service.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-15: exact replacement above | `editor.services.flux2-klein.http_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-16: exact replacement above | `editor.services.flux2-klein.http_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-17: exact replacement above | `editor.services.flux2-klein.http_qualification.output_directory` | CPU loader; production composition hash closure | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-18: exact replacement above | `editor.services.qwen-image.http_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-19: exact replacement above | `editor.services.qwen-image.http_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-20: exact replacement above | `editor.services.qwen-image.http_qualification.output_directory` | CPU loader; production composition hash closure | Consolidated dev | Fresh value passes both consolidated checkers | configurable |
| G2-21: exact replacement above | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated r1-private | Fresh value passes both consolidated checkers | configurable |
| G2-22: exact replacement above | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated r1-private | Fresh value passes both consolidated checkers | configurable |
| G2-23: exact replacement above | `editor.services.flux2-klein.http_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated r1-private | Fresh value passes both consolidated checkers | configurable |
| G2-24: exact replacement above | `editor.services.flux2-klein.http_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated r1-private | Fresh value passes both consolidated checkers | configurable |
| G2-25: exact replacement above | `editor.services.flux2-klein.http_qualification.output_directory` | CPU loader; production composition hash closure | Consolidated r1-private | Old output value fails startup; fresh value matches #4 and passes CPU/live startup | configurable |
| G2-26: exact replacement above | `editor.services.flux2-klein.http_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated native-mask | Fresh value passes both consolidated checkers | configurable |
| G2-27: exact replacement above | `editor.services.flux2-klein.http_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated native-mask | Fresh value passes both consolidated checkers | configurable |
| G2-28: exact replacement above | `editor.services.flux2-klein.http_qualification.output_directory` | CPU loader; production composition hash closure | Consolidated native-mask | Fresh value passes both consolidated checkers | configurable |
| G2-29: exact replacement above | `editor.services.flux2-klein.http_evidence_path` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated c06 | Fresh value passes both consolidated checkers | configurable |
| G2-30: exact replacement above | `editor.services.flux2-klein.http_evidence_sha256` | CPU loader; recomputed SHA-256; production evidence validator | Consolidated c06 | Fresh value passes both consolidated checkers | configurable |
| G2-31: exact replacement above | `editor.services.flux2-klein.http_qualification.output_directory` | CPU loader; production composition hash closure | Consolidated c06 | Fresh value passes both consolidated checkers | configurable |
| Absolute interpreter | Wrapper and child argv | Resolved existing project `.venv`; `sys.executable` and `sys.prefix` under project | Both runner log first records | Both children launch and exit 0 using absolute path | configurable |
| Project-local temporary directories | `TMP`, `TEMP` | Explicit before every Python invocation; existing runner containment check | `.tmp/codex-tmp` | Both GPU runs and both CPU checkers complete with override | configurable |
| Staged config paths | CLI `--config`; `load_runtime_settings` | Exclusive file creation under `configs/evaluation`; six CPU config loads | Two run profiles plus four consolidated profiles | New unique `.local.yaml` paths load and are Git-ignored | configurable |
| Command 12 output path | CLI `--output-dir` | `Test-Path` false and runner refusal of existing output | `runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference` | Fresh report and raw candidates created, exit 0 | configurable |
| Command 13 output path | CLI `--output-dir` | `Test-Path` false and runner refusal of existing output | `runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit` | Fresh report and raw candidate created, exit 0 | configurable |
| Bounded GPU qualification / CPU checks | Runner `--deadline-seconds 1200`; check subprocess timeout 300 s | Existing watchdog; unchanged generation deadlines <=900 s | Both commands, both checkers | Outer 592.5/641.0 s; longest generation 561.984 s; no timeout | test-only |

Unchanged model/artifact identities, GPU topology, dtype, RAM/VRAM budgets, concurrency, geometry, steps, prompts, seeds, transport limits and lifecycle policy were retained exactly. Task prompts/seeds and command order are test-only fixtures; wire/schema names are protocol-bound; pinned model identities are artifact-bound; root containment and owned-process cleanup are safety-bound. No runtime-source literals/defaults were introduced. The prior output-directory defect is corrected only in staging.

### G2 handoff

- **Current status:** G1 technical evidence refresh is complete: all 13 reports pass, both new commands exited 0, and the consolidated four-profile set passes binding and full composition. Visual quality remains mixed; this is not blanket production/quality acceptance.
- **What was already done:** Reproduced the hash mismatch using production CPU functions, validated the corrected startup prerequisite, retained commands 1-11 unchanged, ran only 12-13, reviewed actual images and B2e differences, recomputed every bound digest, built six new ignored profiles, verified the exact 31-scalar consolidated edit list, and recorded full checker output and row-by-row audit. Both owned process trees are reaped; final GPU is 0 MiB with no compute apps.
- **What the next agent must do:** In the separately authorized G2 task, apply exactly the numbered whole-value replacements above to their four tracked originals. Recompute artifact hashes and rerun both checkers against those tracked originals, keeping the HTTP output-directory closure intact. Preserve SDXL prompt failure, FLUX partial/strength limitations, and Qwen background artifacts in any release/quality review. The tested consolidated copies are the concrete G2 result to review; do not overwrite entire tracked files without checking unrelated changes.
- **What must not be repeated:** Do not rerun commands 1-11, reuse occupied run/profile paths, confuse capability/report digests, omit HTTP output-directory replacements, weaken checks, claim pixel-exact preservation or visual improvement, stop unrelated processes, or publish changes from this G1 task. Do not repeat stale per-command composition checks as the final consolidated gate.

Final integrity evidence: `checks/final-integrity.json` confirms all four tracked config bytes match the pre-run snapshot; every consolidated semantic difference matches its explicit edit manifest; every implementation file hashed by each new live report still matches the current source. No source or tracked-config edits, installs, downloads, external service calls, secret reads, commits, pushes or stashes were performed. The task section is the only tracked file changed by this attempt; prior unrelated changes are preserved. Full CPU suite, Linux, multi-GPU, cloud, broader quality acceptance and performance benchmarking were **not_run**, outside this bounded rerun scope.

### Consolidated command/GPU ledger and final self-review

Rows 1-11 below are read from the retained Sol-attempt-3 runner logs; they were not executed again. Rows 12-13 are this attempt. GPU values are whole-device used memory from the runner snapshots; peaks are separately reported above.

| # | Runner log / command name | Exit | Wall s | GPU used MiB before / after | Compute apps before / after |
|---|---|---:|---:|---|---|
| 1 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/01-qwen-base-1536.log` | 0 | 317.2 | 0 MiB / 0 MiB | none / none |
| 2 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/02-qwen-base-2048.log` | 0 | 654.7 | 0 MiB / 0 MiB | none / none |
| 3 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/03-qwen-service-1536.log` | 0 | 471.6 | 0 MiB / 0 MiB | none / none |
| 4 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/04-flux-http-reference.log` | 0 | 243.3 | 0 MiB / 0 MiB | none / none |
| 5 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/05-flux-http-dev.log` | 0 | 131.1 | 0 MiB / 0 MiB | none / none |
| 6 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/06-flux-http-native-mask.log` | 0 | 129.2 | 0 MiB / 0 MiB | none / none |
| 7 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/07-flux-http-c06.log` | 0 | 130.8 | 0 MiB / 0 MiB | none / none |
| 8 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/08-qwen-http-dev.log` | 0 | 501.4 | 0 MiB / 0 MiB | none / none |
| 9 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/09-sdxl-images-edit.log` | 0 | 393.8 | 0 MiB / 0 MiB | none / none |
| 10 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/10-flux-images-edit-dev.log` | 0 | 466.7 | 0 MiB / 0 MiB | none / none |
| 11 | `runs/r2-wp12b2f/g1-sol3-20260927-2359/logs/11-qwen-images-edit-dev.log` | 0 | 1144.2 | 0 MiB / 0 MiB | none / none |
| 12 | `runs/r2-wp12b2f/g1-astra1-20260928-020149/logs/12-flux-images-edit-reference.log` | 0 | 592.5 | 0 MiB / 0 MiB | none / none |
| 13 | `runs/r2-wp12b2f/g1-astra1-20260928-020149/logs/13-qwen-2048-images-edit.log` | 0 | 641.0 | 0 MiB / 0 MiB | none / none |

Final self-review: `git diff --check -- tasks/R2_WP12_B2F_TASK.md` exited 0 (Git emitted only its CRLF-to-LF normalization notice). `git diff --name-only -- src configs` exited 0 with empty output. `git check-ignore` confirmed all six new staging profiles are ignored. Branch is `main`; no commit, push or stash was performed. All started qualification wrappers and their owned servers/workers exited; there is no outstanding task process.

## G2 rebinding (Sol attempt 1)

### Task brief, plan and Configuration impact

- **Role/model:** GPT-6 Sol, attempt 1; CPU-only G2 evidence rebinding in the main checkout.
- **Objective:** Bind the four tracked editor profiles to the 13 accepted G1 technical reports without changing runtime behavior or the ignored staged profiles. Inputs are Astra's consolidated edit manifest and the fresh report bytes; outputs are four tracked YAML profiles and current-evidence documentation.
- **Constraints:** No GPU, network, installs, source edits, secret reads, commit, push or stash. Preserve unrelated working-tree changes. Do not edit STATUS, PROJECT_CONTEXT, implementation-notes or any `.local.yaml` file.
- **Plan and risk control:** Recompute all 13 report hashes and every bound artifact digest; require each old scalar line exactly once; apply whole values only; compare each tracked result with its consolidated staged copy byte for byte; run both production checkers on the tracked profiles; update only documentation that claims old evidence is current; run the full CPU suite with isolated project-local temporary directories; inspect the final diff. The material risk is that an HTTP output directory changes the configuration hash, so those directory replacements are included.
- **Configuration impact:** Existing `editor.openai_images_routes.*.capability_evidence_{path,sha256}`, `editor.local_services.*.service.{capability,concurrency}_evidence_{path,sha256}`, `editor.services.*.http_evidence_{path,sha256}`, and `editor.services.*.http_qualification.output_directory` in `configs/dev.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/flux2-klein-native-mask.example.yaml`, and `configs/r1-c06-three-route-evaluation.example.yaml`. The existing config schema and validators are the source of truth. No model, provider, device, resource, concurrency, inference, deadline, lifecycle, schema or runtime literal changed.

### Exact replacements and Configuration audit

Each row is one changed operational YAML scalar. The file and key give its configuration path and tracked example/profile. The validation column records the non-default fresh evidence override or failure-sensitive hash-closure check; both checkers ran against the tracked file. The retained-literal classification is `configurable` for every row. No runtime literal was added. Astra's `checks/consolidated-edits.json` supplied the exact values; all 13 qualification-report SHA-256s and all 13 bound artifact SHA-256s were independently recomputed from fresh bytes and matched its tables before editing.

| ID | File | Key | Old whole value | New whole value | Validation and override/failure evidence | Class |
|---|---|---|---|---|---|---|
| G2-01 | `configs/dev.yaml` | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/sdxl-images-edit/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/sdxl-images-edit/images-edit-capability.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-02 | `configs/dev.yaml` | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_sha256` | `2f1e9dc042309d5a218012e9fa81c75975a25208137c07ea4e7988ab7931fcbf` | `f96e7373b245297216a16d2b2de7df0d899650a8ae8075c300f3a63f93a52e7a` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-03 | `configs/dev.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/flux-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-images-edit-dev/images-edit-capability.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-04 | `configs/dev.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `e034a165a975fa4078822f64a67d479a39f4b0b8783a8cf3e3e3cd5662b454bb` | `83d415c6920d35fd2bad85c9020cb507b360d149cc9796361e26528456fc1e41` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-05 | `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-images-edit-dev/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-images-edit-dev/images-edit-capability.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-06 | `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_sha256` | `3e1b3d813db8467ac63529d451ec78d9c786d88aa57319470e74612e86010bfe` | `1ece3c1a5d316cef645ee73b7836f1bc250ebde542268e5993505d5fce842947` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-07 | `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-2048-images-edit/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/qwen-2048-images-edit/images-edit-capability.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-08 | `configs/dev.yaml` | `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_sha256` | `8db18dcfedd6d0063f0c98dfdc8de7215710e991a21f1e701d739e1cf954d432` | `348b3ce038b27d36b1194863001895e076585e2ec9446ab441f25fa59e819fd4` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-09 | `configs/dev.yaml` | `editor.local_services.qwen-image.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-1536x1024/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-10 | `configs/dev.yaml` | `editor.local_services.qwen-image.service.capability_evidence_sha256` | `b3a84aaf9d34aefbb43ccbe563531975740d859d0ddc182b8508810b71d0d98c` | `6d4b53e361474789ee6086457b0247cf5792e41ccd7951ec784cdf5cdc9f4435` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-11 | `configs/dev.yaml` | `editor.local_services.qwen-image.service.concurrency_evidence_path` | `./runs/r2-wp12b2e/qwen-service-1536x1024/qwen21-service-concurrency.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-12 | `configs/dev.yaml` | `editor.local_services.qwen-image.service.concurrency_evidence_sha256` | `d062f8864bbf7edc07a8d61acce803f973494677343ca1b38a7b5ad898a80f3b` | `27a39e04f3ba8e8e8d1b60a77b9d96d08bfcbfd70541a9360f6509c1960c451f` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-13 | `configs/dev.yaml` | `editor.local_services.qwen-image-2048.service.capability_evidence_path` | `./runs/r2-wp12b2e/qwen-base-2048/qwen21-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-14 | `configs/dev.yaml` | `editor.local_services.qwen-image-2048.service.capability_evidence_sha256` | `2696c60d9f9e7b760dad058de50e1e20b7d31bba27e8d3c5d9097f176e8cf7a8` | `13c38691da1ceae17cd7094b99c5933dd7c4f3d38d0c78486d367ecf305687b9` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-15 | `configs/dev.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-dev/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev/flux2-http-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-16 | `configs/dev.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `b6907c5278150f13bf54b4a4b340b0ef73e25460f4e2cb7985d733f3fa3517b9` | `c37d125be934c4c7245ccb07a2983117117dafc55ffa03407c88f4bbad89d503` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-17 | `configs/dev.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-dev` | fresh HTTP report configuration hash; composition pass | configurable |
| G2-18 | `configs/dev.yaml` | `editor.services.qwen-image.http_evidence_path` | `./runs/r2-wp12b2e/qwen-http-dev/qwen21-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev/qwen21-http-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-19 | `configs/dev.yaml` | `editor.services.qwen-image.http_evidence_sha256` | `daf3e6bc0837562c549c6d1298affc1b07fb0a70ebfa167da8c60ceee35eccd8` | `82e12dfa71f38a07ef0f3c8abfca1de0dbafd88c4e027b55663c695a37987836` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-20 | `configs/dev.yaml` | `editor.services.qwen-image.http_qualification.output_directory` | `./runs/r2-wp12b2e/qwen-http-dev` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-http-dev` | fresh HTTP report configuration hash; composition pass | configurable |
| G2-21 | `configs/r1-private-flux-evaluation.example.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | `./runs/r2-wp12b2e/flux-images-edit-reference/images-edit-capability.json` | `./runs/r2-wp12b2f/g1-astra1-20260928-020149/flux-images-edit-reference/images-edit-capability.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-22 | `configs/r1-private-flux-evaluation.example.yaml` | `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_sha256` | `2be723c6dd2d66a65d58fecaa3729d1e6e5fc446b0e032eddc93841c2ce8b242` | `887fc43f855f8dbb64f5c4c2d26bcf1aa486ae568d033e737101e02c30f0d6f8` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-23 | `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-reference/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference/flux2-http-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-24 | `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `07dfbf11b76cf28283efc42743c4e5f83ff02271c73263583340d746b5700344` | `713f278d1243aaaa70ef0b8076741ef5d85379e07c933be0b065b90d479e5df8` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-25 | `configs/r1-private-flux-evaluation.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-reference` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-reference` | fresh HTTP report configuration hash; composition pass | configurable |
| G2-26 | `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-eval/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask/flux2-http-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-27 | `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `53746590ad6877dcd8492a1c551e9c7b5fbadf4cba80ff419b48253588257269` | `e4f70b7d6122d47122106cc7241454823ef7cc8f9960de75293029ed19ef4f97` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-28 | `configs/flux2-klein-native-mask.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-eval` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-native-mask` | fresh HTTP report configuration hash; composition pass | configurable |
| G2-29 | `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_path` | `./runs/r2-wp12b2e/flux-http-c06/flux2-http-qualification.json` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06/flux2-http-qualification.json` | fresh file exists; paired digest checked; binding and composition pass | configurable |
| G2-30 | `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_evidence_sha256` | `4a371b62f20450750941355e39ecda0d732ac049f31074ba6a8e0b29a78ce749` | `24ffe6b93d5fa6074634dda309e19bf494c38a32b85d1236a571ef044a4a5db9` | fresh file SHA-256 recomputed; binding and composition pass | configurable |
| G2-31 | `configs/r1-c06-three-route-evaluation.example.yaml` | `editor.services.flux2-klein.http_qualification.output_directory` | `./runs/r2-wp12b2e/flux-http-c06` | `./runs/r2-wp12b2f/g1-sol3-20260927-2359/flux-http-c06` | fresh HTTP report configuration hash; composition pass | configurable |

### Verification and documentation

- Four tracked profiles are byte-identical to their corresponding consolidated `.local.yaml` staging copies and match all four staged SHA-256s in Astra's table. `git diff --no-index` found zero remaining differences in each pair; there are no exception fields to explain.
- `.tmp/wp12b2/verify_bindings.py` on the four tracked profiles: exit 0, 35 OK bindings, `failures 0`.
- `.tmp/wp12b2c/check_composition.py` on the same four tracked profiles: exit 0, 14 OK listener/route checks (dev 8, r1-private 3, native-mask 1, C06 2), zero failures.
- The tracked docs/profile search found B2e references only in `docs/editors.md`, `configs/README.md`, the four profiles and the historical `tasks/R2_WP12_B2E_TASK.md`. Current-evidence claims in the two docs were refreshed; historical B2e measurements and task records remain labeled as history. The SDXL white mug and FLUX partial repaint remain visual quality findings for WP8; Qwen's background changes also remain recorded.
- Full suite: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/wp12b2f-g2-sol1/pytest-full-attempt1`, with project-local `TMP`/`TEMP`, exit 0: **4776 passed, 28 skipped, 1 warning in 423.35s (0:07:03)**. Skips are host-limited symlink/POSIX/Linux cases and editorless profile cases; the warning is a Starlette/AnyIO deprecation in the project environment.
- Ruff: not run; no Python files changed. `git diff --check` passed on the seven G2-changed files (Git reported only its CRLF normalization notice for this task file).

### Handoff

- **Current status:** G2 rebinding, tracked-profile composition and full CPU suite pass. The SDXL and FLUX visual quality findings remain for WP8.
- **What was already done:** Verified fresh hashes, applied exactly 31 whole-value replacements, proved four byte-identical staged/tracked pairs, passed both checkers and refreshed current-evidence documentation.
- **What the next agent must do:** Carry the accepted technical evidence and separately recorded visual findings into WP8 quality review. Requalify on another runtime, host or changed code before claiming those bindings remain current there.
- **What must not be repeated:** Do not rerun GPU G1, swap qualification-report digests for companion capability digests, omit HTTP output directories, edit ignored staged profiles, or present technical passes as visual acceptance.
