> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 B3 correction child setup refusal (phase B3 blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium. It is high-risk only if the fix touches credentials or lifecycle.
- **Review:** a fresh Sol 6.1 plus Opus 5.5 if the change touches credentials or lifecycle; otherwise one cross-family reviewer (Opus 5.5 or Gemini).
- **Worktree:** `.tmp/worktrees/b3corr-20261005`, branch `b3corr-20261005`, base `main` `a4bd444`.

## Problem (evidence from phase B3, 2026-10-05)

- The single live B3 run at `a6b0bdc` passed several stages:
  - the SDXL editor service concurrency stage;
  - the owned Images Edit qualification;
  - every boundary check for the editor, SAM 3, VLM, embedding and knowledge children.
- The **correction** child then refused at start-up with `owned_child_setup_refused`.
  - Its redacted log, `runs/b3-20261004t215050-3a7f025d11056dfd/correction.log`, holds only `child_started`, `owned_child_setup_refused` and `child_output_redacted`.
  - No jobs were submitted.
- The live report and the launcher's input profile are in `runs/r2-final-b3/diagnostics/`. The full record is `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`, Attempt 3.
- **The run agent's suspect (unverified):** the launcher-built correction overlay. Possible causes:
  - its rebound `editor-images-edit` route evidence (identity or hash scope);
  - another correction composition check, such as `placement_planning`, candidate policy, deadline limits or knowledge/embedding bindings.

## Required behaviour

1. **Root cause with proof, on CPU.**
   - Rebuild the launcher's correction overlay exactly as the launcher does (dry run, or the overlay builder with dummy credentials under `.tmp/`).
   - Run `correction-serve` setup or `load_runtime_settings` plus the correction composition against it, without starting a model or listener.
   - Capture the exact exception and its fixed reason.
2. **Fix at the source.**
   - If the launcher builds an invalid overlay, fix the overlay builder in `b3_cluster_smoke.py`.
   - Never weaken a correction validation to make the overlay pass.
   - The fix must keep the run's credentials, loopback-only endpoints and the evidence bindings intact.
3. **Siblings (decision 130):** sweep every overlay the launcher builds for all six services against its own loader and composition checks, in one CPU test that loads all six. Record the result for each service.
4. **Diagnosability:** a setup refusal should leave a safe, fixed, non-secret reason code in the child log, not only the phase. Use a small allowlisted vocabulary and never record free-form exception text.
5. **Scope stop rule:** before you edit any file inside a bound evidence scope in `configs/dev.yaml` (check with `scripts/verify_evidence_bindings.py` and the manifests' implementation file lists), or inside the WP8 harness import closure, **stop and report**. WP8 is running live on the current bindings. Give the file, the reason and the minimal change. Changes limited to `b3_cluster_smoke.py`, launcher settings and tests are expected to be outside those scopes; verify that.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin. Keep scratch under the worktree `.tmp/`, deleted at handoff.
- No GPU, model loads, listeners, network or installs. Never open, list or copy `.secrets/` at the project root. Use dummy test-owned credentials only.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run delta tests only. Use 3-10 targeted mutants.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none user-facing. The launcher overlay derivation is artifact- and protocol-bound to the run root and the tracked standalone profiles.
- If a launcher setting changes, put it in the schema, in `scripts/b3-launcher.example.json` and in `scripts/README.md`, with an override test.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause with proof;
- the diff summary;
- the six-overlay sibling table;
- the tests and mutants;
- the hash-scope and WP8-closure impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3corr-final.md` in the worktree.

## Attempt 1 (2026-10-05): CPU diagnosis complete; mandatory scope stop

### Task brief and Configuration impact

- **Task name / responsible role:** R2 B3 correction setup fix / implementer.
- **Assignment:** Codex, tier 2 attempt 1; requested model and effort are those in the assignment above. No independent model-version probe was performed.
- **Actual Git observation:** branch `b3corr-20261005`, HEAD `ce5206037bd168517e633695a0c6ab8b0603d30e`; no commit/push. The brief's `a4bd444` base description is historical. Scope decisions use the inspected source/manifests, not that identifier.
- **Skills loaded:** `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md`, after initial discovery and before any runtime edit. No runtime edit occurred.
- **Objective / acceptance criteria:** reproduce correction setup on CPU, fix launcher derivation without weakening validation, check all six compositions, add fixed safe diagnostics, and respect the evidence/WP8 stop gate.
- **Current status:** `BLOCKED` at the explicit scope gate; root defect reproduced, fix `NOT FIXED`.
- **What was already done:** read authoritative worktree rules, relevant lessons, template, brief, startup/composition callers and the main-checkout Attempt 3 evidence. Canonical and worktree AGENTS.md hashes agree.
- **Scope / expected output:** worktree-only diagnostic reports and task/status/plan/context records; no runtime, test, profile, evidence, secret or model edits. Main-checkout inputs were read-only.
- **Constraints / what must not be repeated:** no installs, network, GPU, listeners, model loads, commit/push or main Git status; no credential directory inspection. No live rerun or historical evidence rebinding.
- **Configuration impact:** None applied: this attempt changes documentation and diagnostic reports only because the stop gate covers the runtime file needed for the fix. All model/provider/device/resource/worker/geometry/deadline/cache/temp/output/lifecycle settings remain unchanged. The proposed correction concerns existing `editor.openai_images_routes.editor-images-edit.extension_fields` (`OpenAIImagesEditorSettings`, `src/image_correction/config.py`) derived from the qualifier overlay built from `configs/services/editor-sdxl.example.yaml` and `configs/services/correction.example.yaml`. No new launcher setting or source default is proposed. The proposed fixed diagnostic vocabulary is protocol-bound and must be reviewed in a separately authorized scope.

### Root cause with proof

The launcher changes the editor qualifier's binding to the listener's `extension_fields` in `b3_cluster_smoke.py:650`, but leaves the correction consumer's binding unchanged in its correction branch (`:673-693`). The subsequent qualification only updates the correction evidence path/digest (`:1010-1020`). In the actual Phase B3 artifacts:

| Binding field | Rebuilt correction overlay | Qualified editor binding |
|---|---|---|
| `extension_fields` | `[seed]` | `[seed, strength]` |

This is the **only** difference after removing the evidence's own path/digest and test-security path fields using the validator's real normalization. `images_edit_served_evidence._require_route_identity(..., test_mode=True)` rejects it with **`ServedReportError: it was recorded with other binding settings`**. The actual `correction_production_from_settings` entry point rejects it with **`CorrectionProductionError: OpenAI Images route evidence is unavailable or invalid`**, caused by **`ExternalServiceConfigurationError: OpenAI Images Edit served qualification report is stale or invalid: it was recorded with other binding settings`**. It refuses before creating the correction store or any job.

CPU evidence class: **static replay / labelled security-identity double**, not a live authenticated composition. The historical disposable CA/key material was removed by the live run. The replay substitutes only `loopback_served_security_identity` with the digest-bound report's recorded consumer identity; it leaves report digest, file scope, runtime identity, route/binding/listener and capability validators intact. No credential was created, opened, listed, copied or loaded. The raw route-identity reproduction needs no double. In-memory copying of the qualifier's extension field list into the correction binding passes that same route-identity check. It is a control only: no corrected source/profile/report was persisted and no full successful composition is claimed.

Evidence: `.tmp/b3corr-diagnosis.json`; exact reconstruction scripts and command record: `.tmp/b3corr-reproduction.md`. The actual Phase B3 capability SHA-256 is `9e06f809b024fa397f5a0417f74080356abb9bb2b812f494830dadfa14458ebe`; its companion report digest recomputes to `6fcc2005d8972a72e35d7d76e4063fe09b1e72d62987e0ec97c416e3c11e3fee`. Its implementation scope has zero file drift against the worktree.

### Scope gate and minimal proposed change (unapplied)

1. **Required overlay fix:** `src/image_correction/b3_cluster_smoke.py`, correction branch of `build_overlays`. Derive the named `editor-images-edit` correction route's extension field list from the same generated qualifier binding. Preserve its existing credential/loopback wiring and evidence rebinding logic; do not weaken the consumer validator or hardcode `[seed, strength]`.
2. **Required diagnostic improvement:** startup diagnostics need a small typed allowlist that reports the actual setup check category, such as editor binding refusal, without inspecting/logging free-form exception text. Existing `owned_service_diagnostics.py` / `owned_service_events.py` are natural shared seams, but changing them also changes served evidence scopes. A launcher-local implementation still changes WP8's closure. No reason-code change was applied or tested.
3. **Exact stop reason:** `wp8_evaluation.implementation_closure` (`:1064-1093`) hashes every top-level module in the imported package. It includes all three candidate files, contrary to the brief's expectation that launcher-only changes would be outside WP8. The stop rule therefore prevents the source fix even though the launcher is absent from the served-report scope.

| Candidate file | Union of 15 current dev bound manifest scopes | WP8 closure |
|---|---|---|
| `b3_cluster_smoke.py` | outside | **inside** |
| `owned_service_diagnostics.py` | **inside** | **inside** |
| `owned_service_events.py` | **inside** | **inside** |

Ran `scripts/verify_evidence_bindings.py --project-root D:\Project_github\Enhance_Diffusion_model_pipeline configs/dev.yaml`: **15 OK, failures 0**. Every exact bound JSON manifest, plus Images Edit companion reports, was swept for implementation membership. No files or evidence digests were modified. WP8 protected module hashes remain `a88426148a727312282bf7e535f97365d05a36bc17b8d80afdef496d32cd63ed`, `48df483a1eb5dee19cf36df4f58cbd0f7875addceca7217583f89a8217b5313b`, and `69b3930d81529ac40a03b354c3cede4790943daf912def4628c480e6e0db1505`, respectively.

### Six-overlay sibling sweep

One CPU reconstruction invokes the **real** `build_overlays` with the Phase B3 launcher settings and exact six named source profiles copied read-only from main into a scratch project. No artifacts, credentials or unrelated directories were copied.

| Service | Generated overlay loader | Composition |
|---|---|---|
| VLM | passed | `not_run`: scope-gated diagnostic task; no model/listener start |
| SAM 3 | passed | `not_run`: same boundary |
| editor | passed | `not_run`: same boundary |
| embedding | passed | `not_run`: same boundary |
| knowledge | passed | `not_run`: same boundary |
| correction | passed | reproduced setup rejection with labelled security replay |

This satisfies the six-loader sweep, **not** the required six-composition acceptance test. That test remains pending with the source fix. Loader success is not service readiness.

### Commands, checks and mutants

Every Python call used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=<worktree>\.tmp\scratch`. Import origin was asserted in each reconstruction; the canonical interpreter and pip 25.0.1 were confirmed read-only.

| Check | Actual result |
|---|---|
| Interpreter/import-origin/WP8 membership probe | passed |
| `python scripts/verify_evidence_bindings.py --project-root <canonical> configs/dev.yaml` | 15 OK; failures 0 |
| `python -u .tmp/scratch/b3corr_diagnose.py` | six overlays load; one exact binding mismatch reproduced |
| `python -u .tmp/scratch/b3corr_composition_replay.py` | expected real composition refusal reproduced; in-memory binding control passed |
| `python -u .tmp/scratch/b3corr_scope.py` | 15 bound manifest rows inspected; membership table above |
| `git diff --check` | passed |
| `git diff --exit-code -- src scripts tests configs` | exit 0: no runtime/script/test/profile changes |

Diagnostic-script issues, not product findings: an unnecessary second invocation of the first script refused its create-only scratch directory (`FileExistsError`) after its successful JSON report had already been written. The first composition capture incorrectly caught `ValueError`; the product raises `CorrectionProductionError` (`RuntimeError`), so its traceback supplied the expected evidence but the script exited 1. Correcting only the scratch capture to catch the real type and inspect its cause produced exit 0. Neither issue changed product files, evidence or the observed binding defect.

**not_run:** source fix; safe reason-code implementation; six-service successful composition test; tracked regression/override/property tests; 3-10 targeted mutants (there is no changed runtime target); pytest (no implementation delta); Ruff, Ruff format, Flake8 and mypy (no retained Python change); independent review; Linux, GPU, provider/network, quality/performance, full suite, commit and push. No acceptance or successful authenticated service startup is claimed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Applied settings: none | no runtime/config edit | unchanged source/config diff; evidence scope guard | six original Phase B3 profiles retained unchanged | six generated overlays load | test-only (diagnostic report values); no retained runtime literal |
| Observed extension field defect; proposed derivation only | `editor.openai_images_routes.editor-images-edit.extension_fields`, `OpenAIImagesEditorSettings` | exact served report binding equality | correction and editor SDXL standalone profiles | actual `[seed]` mismatch refused; in-memory qualifier-derived control passes; tracked override test `not_run` | configurable; unapplied fix is **NOT FIXED** |
| Test security identity and loopback/credential wiring unchanged | `loopback_test_security`, service keys/CA/endpoints | unchanged real runtime validation; labelled replay replaces only unavailable historical identity acquisition | Phase B3 temporary mode | authenticated setup `not_run`; no credentials inspected | safety-bound |
| Setup diagnostic vocabulary unchanged | `owned_service_events.EVENTS` and owned diagnostics | existing allowlist unchanged | owned service child logs | new reason-code test `not_run` | protocol-bound |

Model/provider/artifact/device/RAM/VRAM/worker/batch/geometry/inference/timeout/storage/lifecycle settings have no changed values and require no new rows. There are no unclassified added runtime literals. The task is not release-ready because the reproduced defect remains unfixed and the required implementation tests are not run.

### Completion report and Handoff

- **Work completed / diff summary:** worktree-only task report plus scoped STATUS, IMPLEMENTATION_PLAN and PROJECT_CONTEXT continuation records. Small diagnostic, reproduction and one-page reports under `.tmp/`; no runtime/test/config changes. Scratch profiles, copied reports and scripts removed at handoff; no process/listener/model started. `.tmp/b3corr-cleanup.json` records **177,276 bytes reclaimed** (83,612 owned overlay bytes plus 93,664 scratch bytes). Only the four cited small reports remain from this attempt; no scratch or credentials remain.
- **Problems, risks and remaining work:** concrete invalid correction binding remains. Existing logs suppress the check reason. Successful corrected composition and later stages are unproven. The explicit evidence/WP8 scope gate, not a speculative concern, prevents the needed edit.
- **Current status:** `BLOCKED` / `NOT READY`: mandatory WP8 scope stop, diagnosis complete.
- **What was already done:** exact six-overlay loader reconstruction; real binding-validator and correction-composition rejection; in-memory control; 15 evidence binding checks and implementation membership sweep; no protected file changed.
- **What the next agent must do:** PM resolves timing/authorization for the WP8 closure change and any diagnostics evidence-scope change, then assigns the narrow fix with six-composition regressions, 3-10 delta mutants, safe fixed-code failure checks, static checks and the brief's independent review. **PM decision pending user review:** defer runtime editing until this explicit scope gate is resolved; do not silently assume the brief's launcher exception applies. Review requirements remain PM-owned.
- **What must not be repeated:** no live B3 retry before the fix; no phase-A regeneration or historical evidence rebinding for this diagnostic task; no validator weakening; do not call loader/replay control success authenticated/GPU/quality acceptance; do not repeat unchanged verification just because scripts were cleaned.

## PM decision after Attempt 1 (2026-10-05, pending user review)

- **Root cause accepted:** the B3 launcher's correction overlay declares `extension_fields: [seed]`, while the launcher's own keyed qualifier produces a binding with `[seed, strength]` (around `b3_cluster_smoke.py:650` and `:1399`). The binding validator correctly refuses the mismatch.
- **Scope timing:** WP8 is running live, and its freeze hashes every package module. Therefore:
  - **Implement now in this worktree only. The PM merges after WP8 has recorded delivery.** WP8's sealed report then stays bound to its own frozen commit, as historical evidence that is never rebound. B3 live reruns once after the merge.
  - **Limit the source change to `src/image_correction/b3_cluster_smoke.py`**, plus tests and docs. The diagnostics and event modules sit inside bound dev evidence scopes, so do not change them. The safe setup-reason code (brief item 4) becomes a recorded residual. Without it, a fix there would force another 9-report requalification.
- **Attempt 2 must:**
  1. Make the launcher's correction overlay and its qualifier agree on the route's extension fields, derived from one source. Prefer taking the correction route's declared fields from the tracked standalone correction profile and qualifying with exactly those. Never weaken the binding validator, and never widen a route's fields beyond what the profile declares.
  2. Add a CPU regression that builds all six overlays and runs each service's real loader plus composition, including correction with a test-owned dummy security identity. It must fail on the base code and pass after the fix.
  3. Run 3-10 targeted mutants, ruff, format, flake8 and mypy, and record the sibling sweep: every field the overlay copies from one profile into another.
  4. Re-verify that no bound evidence scope in `configs/dev.yaml` includes a changed file.
## Attempt 2 (2026-10-05): implementation record

## Task brief

- **Task name:** R2 B3 correction setup fix, attempt 2.
- **Responsible role:** delegated implementer; PM owns independent review and integration.
- **Task difficulty and assigned model:** medium; Codex GPT-6.1 Sol, per brief; no model identity probe.
- **Reasoning effort and reason:** high requested by assignment for six-composition/evidence validation.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** qualify exactly the correction profile's declared extension fields without widening them.
- **Current status:** REVIEWING; implementation complete, PM review pending.
- **What was already done:** authoritative instructions, template, lessons, Phase B3 Attempt 3 and read-only diagnostics inspected; interpreter/import origin confirmed; 15 dev evidence digests valid.
- **Scope and affected files:** only `src/image_correction/b3_cluster_smoke.py`, delta tests and task/plan/status/context documentation. No other source file.
- **Expected output:** minimal launcher fix, six real CPU compositions with labelled boundary doubles, override/property regressions, 3-10 mutants, static checks and scope report.
- **Acceptance criteria:** regression fails base and passes fixed source; every loader/composition covered; no bound dev evidence includes changed source; no validator weakening or route widening.
- **Constraints and security cautions:** canonical read-only interpreter; worktree source and scratch; no credential-directory access, installs, network, model/GPU/listener start, commit or push; serial delta tests.
- **What must not be repeated:** historical evidence rebinding, live retries or phase-A regeneration; broader source edits.

### Configuration impact

Existing `editor.openai_images_routes.editor-images-edit.extension_fields` (`OpenAIImagesEditorSettings`, `config.py`) in the profile selected by `LauncherSettings.profile_paths.correction` becomes the single source for both correction and qualifier bindings. The tracked `configs/services/correction.example.yaml` declares `[seed]`; the editor listener profile declares the supported superset `[seed, strength]`. Preserve the listener's advertisement, the correction declaration and their order; no added setting/default/schema/profile change. Existing validation remains authoritative for unsupported fields. Provider/model/artifact/device/dtype/resource/workers/batch/geometry/inference/deadlines/storage/lifecycle values are untouched. Credential/endpoints/CA/evidence wiring is untouched. Named route/key strings are protocol-bound; all synthetic identities/limits in tests are test-only. Safe diagnostic code is deferred by the PM decision.

### Implementation plan

1. Confirm dev manifest membership and WP8 closure before editing. WP8 includes the launcher; user explicitly authorizes the worktree-only edit, with merge after WP8 delivery (PM decision pending user review).
2. Remove the qualifier's listener-field overwrite; leave its deep-copied correction binding intact. No new interface, fallback or failure path.
3. Add one six-overlay CPU composition regression with test-owned security/credential/CA and artifact seams; keep real route/report/config validation and inert service constructors. Exercise non-default extension declarations and property-test ordered supported subsets; explicitly refuse mismatched report identity.
4. Prove base failure and fixed pass; run only affected existing overlay/qualifier tests and new tests, then 3-10 copied-source focused mutants with import-origin assertions.
5. Run changed-file Ruff, format, Flake8 and mypy. Recheck scope membership and diff, self-review all dimensions, clean owned scratch and retain small reports.
6. Append exact results/audit/sibling table and one-page handoff. PM performs independent review, acceptance docs and integration after WP8; no publication here.

## Completion report

- **Work completed:** removed the one qualifier-field overwrite in `src/image_correction/b3_cluster_smoke.py:645`; its existing deep copy now retains the correction profile's declaration. Added `tests/unit/test_b3_correction_setup.py` (10 CPU delta tests) and updated only this task and scoped plan/status/context records. No other source, profile, validator, diagnostics module or historical evidence was edited. Pre-existing Attempt 1 records are preserved.
- **Result and evidence:** CPU `mock_contract` compositions and synthetic report validation pass. The exact base launcher fails the six-composition test at the correction binding check; the candidate passes. Branch `b3corr-20261005`, HEAD `ce5206037bd168517e633695a0c6ab8b0603d30e`, uncommitted. No commit/push.
- **Important changes and reasons:** the correction declaration is authoritative. Changing the listener's supported superset or widening the consumer would change product semantics; neither is needed. Existing unsupported/configuration and stale binding validators remain intact. PM decision pending user review: implement only in the worktree, merge after WP8 delivery, preserve WP8's frozen historical identity, then one separately authorized B3 live rerun.
- **Problems, risks and remaining work:** safe setup-reason logging remains the explicit PM residual (brief item 4). Independent review, integration and live acceptance are not claimed. Filesystem access to the original owned-run correction log was denied; the exact diagnostic copy under `runs/r2-final-b3/diagnostics/child-logs/correction.log` was read instead. No permission escalation or change occurred.

### Root cause and concrete proof

Read-only Phase B3 inputs confirm the correction standalone profile declares `[seed]` while the historical qualifier report records `[seed, strength]`, with live reason `owned_child_setup_refused`. The copied diagnostic log contains exactly `child_started`, `owned_child_setup_refused`, `child_output_redacted`. `b3corr-a2-historical.json` records the five exact input digests. The actual capability digest remains `9e06f809b024fa397f5a0417f74080356abb9bb2b812f494830dadfa14458ebe`; report digest remains `6fcc2005d8972a72e35d7d76e4063fe09b1e72d62987e0ec97c416e3c11e3fee`.

The regression creates a NEW synthetic report from the qualifier's actual generated binding. It does not construct that binding from the expected correction value. M1 runs the exact HEAD launcher bytes in a copied source package: import-origin test passes, and the six-service composition fails with `CorrectionProductionError`, caused by `ExternalServiceConfigurationError: ... it was recorded with other binding settings`. Fixed source completes that same composition. A separate mismatched-field test still refuses BEFORE opening the correction store. No validator is mocked or weakened for the route/evidence/config identity check.

Security/artifact seams are labelled doubles: in-memory dummy `LoadedSecret` and `InboundSecurity`, synthetic served security identity and runtime metadata, synthetic SDXL capability, inert VLM pool, synthetic resource inventory, SAM snapshot identity and an EMPTY test-owned SDXL snapshot directory under the temporary project's `models/`. A public generated CA is real. The real loaders, route/report digests and implementation scopes, listener/budget/capability identity validators, store/runtime constructors and app composition execute. VLM/SAM/editor runner callbacks never bind; no ASGI lifespan or model request runs. The dummy snapshot contains no weights. No credential directory/file is created, opened, listed, searched or copied by the new tests.

### Six-overlay sibling sweep (CPU mock_contract)

| Service | Real generated loader | Real composition and boundary | Result |
|---|---|---|---|
| VLM | `load_service_settings(..., vlm)` | `serve_vlm_gateway`; inert injected pool and listener callback; pool stopped | passed |
| SAM 3 | `load_service_settings(..., sam3)` | `serve_sam3_service`; artifact seam; lazy worker service, app, leases and close | passed |
| editor | `load_service_settings(..., editor)` | `serve_editor_service`; artifact/resource seams; real service/registry/app/lease setup and close | passed |
| embedding | `load_service_settings(..., embedding)` | `compose_managed_embedding_service`; lazy backend and real app; service closed | passed |
| knowledge | `load_service_settings(..., knowledge)` | `compose_curator_service`; generated hash-bound embedding evidence, real store/API/runtime | passed |
| correction | `load_service_settings(..., correction)` | `correction_production_from_settings`; actual served binding validation, registry/store/route/requirements/API composition; runtime closed | passed |

All six are built in ONE regression from the six tracked standalone profiles. Composition success is CPU evidence only, not authenticated TLS, GPU, model-backed service, quality or performance acceptance. The launcher removes every owned overlay/cache/store/report/dummy-snapshot subtree at fixture teardown; pytest roots are removed before handoff.

Every cross-profile copy in `build_overlays` was swept:

| Copy | Field inventory and expectation | Evidence |
|---|---|---|
| correction binding -> editor qualifier | Every `OpenAIImagesEditorSettings` field; compare complete validated dumps excluding ONLY `base_url`, `tls_ca_bundle_file`, `service_api_key_file`, `allow_remote_endpoint` (intentional run wiring) | `test_cross_profile_copy_siblings`; extension-field overrides/property tests |
| correction `editor.services` -> editor qualifier | Entire route map: protocol, backend/model, enablement/eligibility, boundaries, endpoint/credential fields, resource/capability and optional fields | complete model equality plus deep-copy mutation isolation in `test_cross_profile_copy_siblings` |
| editor `local` -> editor `local_services.sdxl` | Entire local section after run wiring: model/artifact, geometry/inference, resource/device/worker/batch, listener/Images Edit/budget/evidence, lifecycle | complete raw equality plus nested extension-list mutation isolation in `test_cross_profile_copy_siblings` |
| other profiles | No other cross-profile copies in the builder; per-profile listener/client/security/storage/lease rewrites remain unchanged | six loader/composition regression |

### Commands, results and targeted mutations

All Python commands used the absolute canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, read-only. Environment: `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP=TEMP=<worktree>/.tmp/scratch`, `HYPOTHESIS_STORAGE_DIRECTORY=<scratch>/hypothesis`, `B3_EXPECTED_SRC=<selected-source>`. Copied-source children override BOTH `PYTHONPATH` and pytest `-o pythonpath=<copy>/src`, assert package and launcher origin, and retain the same interpreter. No installs or network.

| Check / exact command after the interpreter | Result |
|---|---|
| `-m pytest tests/unit/test_b3_correction_setup.py -q --no-cov --basetemp=.tmp/scratch/final-typed-tests -o cache_dir=.tmp/scratch/pytest-cache` | 10 passed, serial, 9.31 s |
| `-m ruff check src/image_correction/b3_cluster_smoke.py tests/unit/test_b3_correction_setup.py --cache-dir .tmp/scratch/ruff` | passed |
| `-m ruff format --check src/image_correction/b3_cluster_smoke.py tests/unit/test_b3_correction_setup.py --cache-dir .tmp/scratch/ruff` | 2 files already formatted |
| `-m flake8 src/image_correction/b3_cluster_smoke.py tests/unit/test_b3_correction_setup.py` | passed, exit 0 |
| `-m mypy --follow-imports=silent --cache-dir .tmp/scratch/mypy src/image_correction/b3_cluster_smoke.py tests/unit/test_b3_correction_setup.py` | no issues in 2 files; `MYPYPATH=<worktree>/src;<worktree>/tests/unit` |
| `scripts/verify_evidence_bindings.py --project-root <canonical> configs/dev.yaml` | before and after edit: 15 OK, failures 0 |
| `.tmp/scratch/b3corr_scope.py` | 15 bound scopes, zero launcher memberships; WP8 includes launcher (authorized timing) |
| `git diff --check` | passed |
| `git diff --exit-code -- configs scripts AGENTS.md CLAUDE.md` | exit 0; profiles/scripts/rules unchanged; AGENTS/CLAUDE byte hashes equal |

Tool versions: Python 3.12.10, pip 25.0.1, pytest 9.1.1, Hypothesis 6.168.3, Pydantic 2.13.5, PyYAML 6.0.3, cryptography 50.0.1, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1. No new external runtime API was introduced. Existing `model_validate_json`, fixture APIs and constructors were exercised in these versions; the prompt-copy fixture uses the actual `_APPROVED_FILES` version/path/block tuple shape.

| Mutant at the removed overwrite seam | Focused selection (plus import assertion) | Observed kill |
|---|---|---|
| M1: exact HEAD/base launcher, listener-field widening | six-composition regression | 1 failed, 1 passed, 8 deselected; actual binding mismatch cause |
| M2: overwrite with hardcoded `[seed]` | declared-field overrides | 3 failed, 2 passed, 5 deselected; strength/empty/reordered declarations changed |
| M3: sort the declaration | declared-field overrides | 1 failed, 4 passed, 5 deselected; declaration order changed |

All three copied-source mutants were killed by intended assertions, no collection/setup error. Each ran serially; no old mutants or broad replays. `.tmp/b3corr-a2-mutants.json` contains exact child argv, expected source origins, exit codes, summaries and failure excerpts. `.tmp/b3corr-a2-reproduction.md` retains the scope/mutant scripts and environment. Subsequent test changes only correct local type annotations/names; final 10-test pass covers them; mutant target bytes did not change, so their successful results were reused.

Harness corrections during development (not product defects): synthetic embedding payload originally referenced nonexistent `protocol` instead of the known `openai_embeddings` wire constant; property assertions compared configured tuples with lists; missing artifact/prompt fixtures and a mistaken prompt tuple unpack were corrected; the synthetic report needed its served capability's actual identity rather than the generic payload default. An attempted overbroad copy of cancellation metadata was refused by the REAL evidence model and removed. Initial mypy found a reused str/Path variable, an untyped namespace seam and a callback parameter-name mismatch; final typing passes. These failed development checks were followed only by affected probes, never a full-suite retry.

Lesson for PM acceptance docs: symptom was repeated incomplete composition fixtures; root cause was building the fixture incrementally from helper assumptions. Prevention: inventory each real constructor's artifact, prompt and evidence identity inputs before running the six-composition regression; use one complete validated fixture without weakening production checks. Existing source verification and fixture APIs were inspected here; no synthetic evidence is promoted to live evidence.

### Hash-scope and WP8 impact

`.tmp/b3corr-a2-scope.json` records every one of the 15 exact dev evidence bindings, the Images Edit companion manifest scopes, and source-declared scopes for aggregate-only SDXL/FLUX/Qwen base/service/HTTP reports. The ONLY changed source is `b3_cluster_smoke.py`, and none of these scopes includes it. The real evidence checker also confirms all bound digests remain valid. WP8's package import closure includes the launcher, so its source hash changes in this worktree only. The user's Attempt 2 instruction explicitly satisfies that stop rule. PM must merge only AFTER WP8 records delivery; do not alter its frozen checkout or rebind its historical report. No diagnostics/event module was changed.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Qualifier's declared extension fields now retain the correction profile value and order | `editor.openai_images_routes.editor-images-edit.extension_fields`; `OpenAIImagesEditorSettings`; `LauncherSettings.profile_paths.correction` | existing strict field parser and exact served-report binding equality; no new schema/default | `configs/services/correction.example.yaml` `[seed]`; editor's supported superset remains `[seed, strength]` | `test_qualifier_preserves_declared_fields`: empty, strength-only, reordered two-field declarations; `test_generated_declared_subsets`; `test_unsupported_declared_fields_refuse` | configurable |
| Named qualifier/correction binding and route map identity | `editor.openai_images_routes.editor-images-edit`, `editor.services`; existing `EditorSettings` route validators | complete source-declared field equality and real compositions, with only four existing client wiring fields excluded from copy comparison | six tracked standalone service profiles | `test_cross_profile_copy_siblings`, `test_all_six_overlay_loaders_and_real_compositions`, `test_binding_mismatch_still_refuses_before_store` | protocol-bound (`editor`, `correction`, `openai_images_routes`, `editor-images-edit` and configuration field names); configurable values retained |
| Listener supports its original fields; consumer is never widened | `editor.local.images_edit.extension_fields`; `ImagesEditEndpointSettings` | existing listener advertisement and binding subset validation unchanged | `configs/services/editor-sdxl.example.yaml` `[seed, strength]` | declared-field tests assert listener unchanged; sibling test verifies alias isolation; mismatch test refuses before store | configurable |

No model/provider/artifact/device/dtype/RAM/VRAM/worker/concurrency/batch/geometry/step/guidance/strength/seed/deadline/retry/cache/temp/output/credential/lifecycle value changes beyond the binding's field declaration derivation. No new runtime literal is added: the removed hardcoded derivation used schema keys; retained named keys in this changed block are protocol-bound, copied operational values are configurable. All newly added test literals, dummy identities, inventory sizes, report content, source/profile names and assertions are test-only. No defect/unclassified literal or material source default is retained in the runtime delta.

### Single-pass self-review and not_run

Reviewed every acceptance criterion and changed line for correctness, declaration ordering/empty subsets, invalid input, aliasing, credential/endpoint preservation, report/config/source identity, before-store refusal, settings/literal audit, lifecycle, temporary ownership, platform neutrality, tests and documentation. No concrete remaining wrong outcome found in the authorized fix. Safe diagnostics remain a PM-approved residual; they are not silently claimed fixed. No child process/listener/model was started by the compositions; only bounded pytest/tool child processes were run and completed.

`not_run`: independent cross-family review (PM-owned); diagnostic reason-code implementation (explicit scope exclusion); GPU/cloud/network/listener/authenticated TLS/model-backed inference, Linux live, quality/performance, full suite, other unchanged regression files/mutants (delta-only and no credential-file work needed), integration, commit and push. None is inferred from CPU mocks. Acceptance docs outside scoped task/continuation records remain PM-owned per lean-delivery rules.

## Handoff

- **Current status:** REVIEWING; implementation complete and CPU/source candidate ready for independent review. No live or release acceptance claimed.
- **What was already done:** minimal launcher-only source fix; 10 passing CPU delta tests with all six loaders/compositions; exact base failure; 3/3 targeted mutant kills; changed-file static checks; 15 valid evidence bindings and zero source-scope membership; complete Configuration audit and self-review.
- **What the next agent must do:** PM arranges the required fresh cross-family review, merges after WP8 delivery, retains WP8's original frozen identity, archives cited reports, then authorizes one B3 live rerun. Keep safe setup-reason logging as the explicit residual. Finish acceptance docs once at integration.
- **What must not be repeated:** no historical report rebinding, WP8 closure refresh, phase-A regeneration, premature live retry, credential inspection, other source edits, full-suite worktree run, unchanged mutant replay, commit or push by this implementer.

### Cleanup and final Git observation
Removed own scratch (copied-source mutants, pytest roots, tool caches, public dummy CA, synthetic stores/reports and empty dummy snapshot) plus own helpers/logs: **190587907 bytes reclaimed**. No links followed or credentials created. Automatic policy review blocked the initial recursive cleanup command; the safe alternative removed verified individual files and empty directories. Only the eight small reports in .tmp/b3corr-a2-cleanup.json remain; Attempt 1 reports preserved. Bounded tools completed; no service/model/listener started. Final source/test hashes match checked bytes; five main diagnostic input hashes unchanged. Worktree Git status: one source modified, new test untracked, four task/continuation records modified; no commit/push. Final file hashes: .tmp/b3corr-a2-candidate-manifest.json.


## Review (Sonnet 5.5, attempt 2)

**Verdict: PASS.** Reviewer: Claude Sonnet 5.5 (cross-family from the Codex Sol 6.1 implementer), single pass, candidate bytes `b3_cluster_smoke.py` (one removed line at about :645) plus untracked `tests/unit/test_b3_correction_setup.py`. No P0-P2 findings. No P3 code findings. Non-blocking notes only.

### Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Correctness: does `[seed]` qualification still prove what the consumer needs | Read `images_edit_qualification.py` plan (:586-589, :651-664), `require_fresh_service` (:2510), exercise (:2715-2729) and evidence build (:2909, :2958). The probe, the served-field check and `accepts_strength` all read the LISTENER's `images_edit.extension_fields` (still `[seed, strength]`, untouched), never the binding. The recorded `extension_fields_tested` therefore stays `{seed, strength}`, a superset of the consumer's `[seed]`. Consumer checks are subset checks (`openai_images_editor.py:551`, `config.py:3193`, `openai_images_correction_route.py:213` compares binding to its own config). | No defect |
| Realistic-report probe | Temporary copy of the new test with the synthetic report's `extension_fields_tested` set to `["seed","strength"]` (what the real qualifier records) in `tests/unit/test_zz_review_probe.py` (deleted). Composition, mismatch-refusal and override tests passed (6 passed). | No defect |
| Other consumers of the old superset | Grepped `b3_cluster_smoke.py`: the only `extension_fields` reads are the removed line and `:1399` (`{"seed","strength"}` subset of the LISTENER section `local`, unchanged). No other test, script, doc or launcher stage reads the qualifier binding's field list. `scripts/b3_launcher_mutations.py`, `scripts/README.md` and `scripts/b3-launcher.example.json` have no `extension_fields`, `strength` or route references. | No defect |
| Ordering | `build_overlays` deep-copies `documents["correction"]` route in the editor iteration, before the correction branch rewires its own clients; both call `client(binding, "editor")` with `external=False`, so `base_url`, `tls_ca_bundle_file`, `service_api_key_file` and `allow_remote_endpoint` are identical. `qualify()` (:1010) rewrites only the correction route's evidence path and digest, never the field list. | No defect |
| Edge and failure paths | Empty, one-field, reordered and unsupported declarations: covered by `test_qualifier_preserves_declared_fields` (4 params), `test_generated_declared_subsets` and `test_unsupported_declared_fields_refuse`. A mismatch still refuses before the correction store exists (`test_binding_mismatch_still_refuses_before_store`). The validator was not weakened (diff is one removed line). | No defect |
| Security and credentials | Diff touches no credential, TLS, key-file or endpoint wiring. Tests never create, open or list `.secrets/`: `SecretLoader.load` and `load_inbound_security` are patched, a public generated CA is the only file, permissions helper is patched. I did not open or list `.secrets/` (a top-level directory name listing only). | No defect |
| Evidence binding | The 15 bound evidence paths in `configs/dev.yaml` (and `configs/dev.yaml` itself, unchanged per `git status`) were checked read-only: no `runs/r2-final/**/*.json` manifest names `b3_cluster_smoke`, and no `src/image_correction` scope list names it. The scopes are explicit file lists (no glob/iterdir in evidence modules). The implementer's `verify_evidence_bindings.py` run targets the canonical root, so it proves only that main's bindings are intact, not membership; the membership sweep above does. Only the WP8 closure (whole-package hash) includes the launcher, as the PM already accepted (merge after WP8 delivery). | No scope change |
| Configuration audit | Three rows, all classified; no new setting, default or literal (one line removed). Override coverage: declared-field tests (non-default `[]`, `[strength]`, `[strength, seed]`). `[seed, strength]` listener and `[seed]` correction profile unchanged. | Complete |
| Lifecycle | Compositions inject runner callbacks, so no listener or lifespan starts; VLM pool, embedding service and correction runtime are closed; owned scratch removed at fixture teardown. `git status` after my run shows no stray `runs/`, `data/`, `build/` or `.cache`. | See note N2 |
| Tests fail on base | Own mutant A (restore the removed line) in a copied source tree: `test_all_six_overlay_loaders_and_real_compositions` fails with `CorrectionProductionError: OpenAI Images route evidence is unavailable or invalid`, caused by `ExternalServiceConfigurationError: ... recorded with other binding settings`; `test_qualifier_preserves_declared_fields[fields0]` also fails. | Confirmed |
| Docs | Task, plan, status and context records are consistent with the code and truthful about residuals (reason-code logging deferred, no live acceptance claimed). Rule files unchanged. | No defect |

### Findings

None blocking.

### Bug class and sibling sweep

Class: derived-overlay copy drift (a profile value rewritten in one overlay but not its consumer, so a bound identity differs). Siblings probed: every `OpenAIImagesEditorSettings` field of the route (full dump compared in `test_cross_profile_copy_siblings`, excluding only the four intentionally rewired client fields), `editor.services`, and the `editor.local` to `local_services.sdxl` copy (aliasing and equality asserted). Other `build_overlays` copies are per-profile rewrites with no second consumer. I found no other cross-overlay copy.

### Non-blocking notes

- N1: The synthetic report in `_bind_dummy_reports` records `extension_fields_tested` equal to the binding (`[seed]`), unlike a real report (`{seed, strength}`). I probed the realistic value and it passes, so the omission hides nothing today. A later test edit could use `["seed","strength"]` to match reality.
- N2: `knowledge_server.compose_curator_service` is composed and not closed in the composition test (its composition type exposes no close in that module). The test and teardown passed with no leak on Windows.
- N3: `test_generated_declared_subsets` fixes `max_examples=5` in its decorator, so `--hypothesis-profile=explore` cannot widen it; the input space is only the 5 ordered subsets, so this is adequate.
- N4: The new test imports helpers from sibling test modules (`test_local_editor`, `test_resource_envelope`, `test_images_edit_served_evidence`); acceptable but couples it to their private helpers (`_route`, `_bind`, `_report`).
- N5: Residual risk accepted by the PM: the correction child's setup-refusal reason remains opaque in its log, so if the live B3 rerun hits a different setup refusal it will again be undiagnosable. The six CPU compositions use doubled security identity and artifacts, so they do not prove authenticated TLS or live startup.
- N6: Copied-source mutant trees need the repository-root `requirements*.txt` files beside `src` (the served evidence loader reads them relative to the package); without them the fixture errors for an unrelated reason. Worth a line for the next mutant author.

### Tests and mutants run by the reviewer

- `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, canonical `.venv` interpreter; import origin asserted (`...\b3corr-20261005\src\image_correction\__init__.py`). Basetemp and scratch under `.tmp\review-b3corr\`.
- `pytest tests/unit/test_b3_correction_setup.py tests/unit/test_b3_cluster_smoke.py tests/unit/test_b3_acl.py -q --no-cov` serial: **189 passed, 2 skipped** (POSIX symlink and native Linux ownership, expected on win32), 100 s. Class: unit and mock_contract (CPU).
- Mutants (copied source, focused tests, serial): A restore removed line, killed (`[seed,strength] == []`, and the six-composition test with the exact binding mismatch); C drop the `deepcopy` so qualifier and correction alias one binding, killed (`test_qualifier_preserves_declared_fields`); D drop `client(binding, service)` for the qualifier, killed (`ConfigurationError` in the same test). 3 of 3 killed.
- Probe: realistic `extension_fields_tested` report, 6 passed (temporary file deleted).

### not_run

Ruff, format, flake8 and mypy (author ran them; no concrete suspicion); full suite; GPU, network, listeners, authenticated TLS and live B3 (outside review scope); `verify_evidence_bindings.py` (author ran it and it targets main; replaced by the read-only membership sweep); Linux; commit and push.

### Scratch deleted

`.tmp\review-b3corr\` removed, **24,473,083 bytes** (pytest basetemp, three copied-source mutant trees, Hypothesis store). The temporary probe test file was removed. No process, listener or model was started by this review; no leftover `agy` or llama processes were observed. No junctions in the removed tree.
