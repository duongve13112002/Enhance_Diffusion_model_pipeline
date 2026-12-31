> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 B3 launcher Windows credential ACL fix (phase B blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium, but high-risk, because it handles credentials and process lifecycle.
- **Review:** a fresh Sol 6.1 plus Gemini 3.8 Flash high (decision 135), each in a single pass reporting all findings (decisions 112, 130 and 138).
- **Worktree:** `.tmp/worktrees/b3acl-20261004`, branch `b3acl-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B, 2026-10-04)

- **D-B3-2 (P1 on Windows).** `b3_cluster_smoke.restrict_file_permissions` (around `src/image_correction/b3_cluster_smoke.py:213`) acts only on POSIX.
  - On Windows the generated dummy inbound keys inherit the project `.tmp` ACL, which grants broad allow entries to Users and Authenticated Users.
  - The owned `editor-serve` then exits at start-up with "inbound API key is unavailable", because the Windows `SecretLoader` checks (`src/image_correction/secrets.py`) correctly refuse a broadly readable key.
  - The live launcher therefore cannot boot any service on Windows.
  - The diagnostics are in `runs/r2-final-b/diagnostics/` (`b3-live.json`, `b3-trace.txt`, `editor-serve-diag.txt`).
- **D-B3-1 (P3).** `scripts/README.md` and the B3 task document `poll_milliseconds: 40`, but the qualifier refuses values below 50 (`images_edit_qualification.py`, around line 209). Fix the documentation and examples. Do not loosen the bound.
- **D-WP10-1 (P3, configuration consistency).**
  - The config schema allows `correction.job_timeout_seconds` up to 86,400 (`config.py`, around line 4108).
  - `CorrectionApiLimits` refuses `max_deadline_seconds` above 3,600 (`correction_api.py`, around line 73), so `correction-serve` fails at setup for any value above 3,600.
  - Make the two consistent and fail-closed at profile load, with one documented bound. Choose the direction with a recorded reason. Check every tracked profile still loads.

## Required behaviour

1. **Fail-closed invariant.** On Windows, each launcher-generated credential file (dummy keys, private keys, and anything else the `SecretLoader` or TLS loader checks) is restricted, before any child reads it, to exactly the access set that the project's Windows secret checks accept. Use the same rule the loader verifies; do not invent a parallel rule.
   - Reuse existing project helpers where they exist.
   - If the restriction cannot be applied or verified, the launcher refuses with a fixed reason code before starting any child, and still runs its normal teardown.
   - Never weaken `SecretLoader`. Never touch the project-root `.secrets/`.
   - Keep the change platform-neutral, behind an explicit platform adapter (AGENTS.md section 4).
2. **Siblings (decision 130):** sweep every file the launcher writes under its run root's `.secrets/`: inbound keys, outbound keys, the CA key, server keys, certificates and CA bundles. Also sweep every overlay that points at them. For each one, record whether a loader checks its ACL and whether the launcher now restricts it.
3. **Tests:**
   - Windows-only tests prove that the restricted file passes the real `SecretLoader` check. Add a negative control showing that an unrestricted file is refused.
   - POSIX behaviour is unchanged.
   - Add a failure-path test for the refusal and teardown when the restriction fails.
   - Tests that change permissions restore them in teardown.
4. **Hash-scope impact:** list any bound evidence scopes in `configs/dev.yaml` that include the files you change. The phase A editor reports were just requalified; keep the change out of their scopes if possible, and say explicitly if it is not.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Keep scratch under the worktree `.tmp/` and delete it before handoff, except for cited reports. If the sandbox leaves locked directories, list them.
- No GPU, no live services, no network, no installs. Never open, list or copy `.secrets/` at the project root. Tests use dummy test-owned values only.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run only the delta tests (`test_b3_cluster_smoke.py`, the secrets and ACL tests, the config and correction API limit tests). Do not run the full suite.
- Targeted mutants (3-10) on the changed lines.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Touched settings:**
  - `correction.job_timeout_seconds` (`config.py`) and the runtime `CorrectionApiLimits.max_deadline_seconds` bound. Its validation must be aligned, every tracked profile and example must still load, and there must be a boundary test at the limit and above it.
  - `poll_milliseconds` in the B3 launcher settings: documentation and example only, with its existing bound of 50 to 5,000.
- **Profiles:** check `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/*.example.yaml` and `scripts/b3-launcher.example.json`.
- **Literal classes:** the Windows ACL access set is safety-bound, because it must match the loader's rule. The deadline bound is safety-bound or configurable, with the reason recorded.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause;
- the diff summary;
- the sibling sweep table;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit, with literals classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3acl-final.md` in the worktree.

## Attempt 1

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R2 B3 Windows ACL fix, Attempt 1
- **Responsible role:** Implementer
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Objective:**
- **Current status:** REVIEWING (completed report below)
- **What was already done:**
- **Scope and affected files:**
- **Expected output:**
- **Acceptance criteria:**
- **Constraints and security cautions:**
- **What must not be repeated:**

### Configuration impact

- Credential permissions: `b3_cluster_smoke.restrict_file_permissions`, all `OwnedScratch.write` artifacts; Windows DACL must pass the existing `SecretLoader._validate_permissions`. No new credential paths or secrets policy; platform adapter only. Reuse the loader's 30-second safety-bound ACL probe timeout.
- Deadline: `CorrectionServiceSettings.job_timeout_seconds` (`correction.service.job_timeout_seconds`, config.py) will reject values above the existing `CorrectionApiLimits.max_deadline_seconds` maximum of 3,600 seconds. No hidden default changes. Profile sources: all tracked runtime/service YAML profiles, including dev, linux-h200 and services examples.
- Polling: `QualificationSettings.poll_milliseconds` aligns to existing qualifier [50, 5000]; scripts README and B3 task example change from 40 to 100. JSON launcher example keeps qualification=null; no operator source/hash/prompt invented.
- Model/provider/device/resource/concurrency/inference and storage paths: unchanged because this patch only protects generated artifacts and aligns existing validation. Lifecycle: restriction failure uses fixed credential_permissions_refused before any child; existing finally teardown remains authoritative.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| See completed Configuration audit below | Existing security/config schemas | Tested | Explicit profiles/examples | Named checks below | Classified below |

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

## Handoff

- **Current status:** REVIEWING (completed report below)
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

### Implementation plan and pre-mortem (Attempt 1)

Invariant: every generated file receives restrictive permissions and real loader verification before overlays, qualification or child startup. Replace DACL rather than remove named broad groups, so unknown inherited/explicit allows cannot survive. Owner is current SID; only that SID gets full control. Never interpolate a path into shell code; use stdin and LiteralPath. Fail closed on missing PowerShell, command/timeout failure or verification refusal; redact all errors and retain normal teardown. POSIX stays chmod 0600 followed by loader verification.

Sibling tests cover 6 inbound keys, 6 outbound keys, 6 leaf keys, 6 certificates, CA key and public CA bundle; overlays stay wired to the temporary credential root. Test broad explicit/inherited Windows ACLs with the real loader, restriction-command and post-check failures, teardown/no child, POSIX adapter, polling endpoints, timeout endpoints, and every tracked profile (registered intentional refusals stay refusals). Use delta tests, 3-10 changed-line mutants, changed-file static checks, scoped diff/self-review, and owned cleanup. Main diagnostics are read-only; no live services/network/GPU/install/publication.

Cross-family pre-mortem and fresh Sol/Gemini reviews are not_run here: implementer-only assignment, unavailable callable Gemini and no network. This local catalogue covers platform/protocol (arbitrary ACEs/owners/path quoting), lifecycle (failure before spawn), identity/binding (every sibling/overlay), and failure paths (mutation success without verification). Unicode/spelling/negation/quantity parser classes are not changed. PM decision pending user review: preserve the existing 3,600-second execution ceiling rather than expand runtime capacity to 24 hours; strengthen launcher polling validation to the already-required downstream bound.

### Configuration impact correction

The initial lower-ceiling proposal is superseded: linux-h200 declares 4,800 seconds. Preserve every tracked budget and share `MAX_CORRECTION_JOB_TIMEOUT_SECONDS = 86400.0` from config.py with CorrectionApiLimits in correction_api.py. API default stays 3,600. PM decision pending user review. Test endpoints now 4,800/86,400 accepted and 86,400.1 refused, plus nonfinite API controls and a generated boundary property. No new module/import-closure file; config.py and correction_api.py are already in HTTP scopes.

### Completion report: Attempt 1

**Current status:** REVIEWING; READY for independent CPU/source review, not live/release acceptance. Branch b3acl-20261004; uncommitted/unpushed. No unresolved concrete wrong outcome in the changed path.

**Root cause:** the shared launcher permission adapter only chmodded POSIX files. Windows dummy keys inherited broad allows, so the real inbound SecretLoader refused before editor startup (read-only main diagnostics: b3-live.json, b3-trace.txt, editor-serve-diag.txt). Separate defects: launcher polling accepted 10..1000 while its qualifier requires 50..5000, and correction profiles allowed 86,400 while the API refused above 3,600.

**Diff summary:** b3_cluster_smoke.py adds a Windows DACL replacement (current SID owner/full control; inheritance and arbitrary explicit trustees removed), checks the real SecretLoader permission policy, and maps application/probe failures to credential_permissions_refused before child startup. POSIX chmod 0600 remains. Poll validation reuses the qualifier's exact constants. config.py exports the existing 86,400-second safety ceiling and correction_api.py uses it; the API default stays 3,600. Existing profiles and SecretLoader are unchanged. Tests add actual Windows positive/negative controls, permission restoration, apply/verify refusal, pre-spawn teardown, all 26 generated siblings, polling/deadline boundaries, a 20-example Hypothesis deadline property and tracked-profile sweep. README polling/config bounds and the old B3 task example are corrected. scripts/b3-launcher.example.json remains qualification=null, intentionally avoiding invented operator paths/hash/prompt.

**Decision:** user decision 139(c), revised on 2026-10-04: preserve the 4,800-second linux-h200 job budget and existing 86,400 schema maximum rather than lower budgets to 3,600. The initial lower-bound proposal was rejected by the tracked-profile tests and superseded within Attempt 1. The new maximum is a bounded safety ceiling, not a new default or a measured SLA.

### Sibling and overlay sweep

Every artifact below is written through OwnedScratch.write and therefore restricted and verified before overlays/qualification/spawn. The real sibling test covers exactly 26 generated material files, without enumerating any real credential directory.

| Generated artifact | Count | Loader ACL check | Restriction and consumption |
|---|---:|---|---|
| `<service>.api-key` | 6 | SecretLoader.load | All six listener overlays: vision.service, segmentation.service, editor.local.service and local_services.sdxl.service, knowledge.embedding_service, knowledge.api, correction.service; each selects the run's temporary credential root |
| `<service>-outbound.api-key` | 6 | SecretLoader.load when consumed | All restricted. Used by correction vision (vlm), segmentation (sam3), editor Images Edit routes and editor qualification binding (editor), and knowledge.embedding (embedding). knowledge/correction outbound files are generated but unconsumed; no caller/loader invented |
| `<service>.crt` | 6 | SecretLoader.validate_file in load_inbound_security | All six service TLS overlays reference their matching certificate and temporary root |
| `<service>.key` | 6 | SecretLoader.validate_file in load_inbound_security, then TLS key-pair loading | All six matching TLS private-key overlays; restricted before any TLS loader |
| ca.key | 1 | No consumer; generated CA signing material | Restricted and verified; never passed to a service |
| ca.pem (outside temporary .secrets) | 1 | Outbound CA containment/PEM/TLS checks; no ACL requirement | Restricted and verified anyway. Shared trust bundle for all client overlays; public CA location remains outside private credentials |
| Six generated YAML overlays | 6 additional files | Config/path checks; not SecretLoader ACL consumers | Restricted by same write adapter. Subsequent existing overlay rewrites retain the protected file DACL |

No launcher-generated CA bundle/certificate sibling bypasses the adapter; canonical .secrets is never used. TLS/credential loader policy is unchanged. Permission failure still reaches run_cluster's existing finally cleanup, and the test proves zero children and zero qualifier calls.

### Checks, commands and evidence

All Python commands used the absolute canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` read-only. Each shell invocation set PYTHONPATH=<worktree>/src, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, TMP=TEMP=<worktree>/.tmp/scratch and (pytest/mutations) HYPOTHESIS_STORAGE_DIRECTORY=<worktree>/.tmp/scratch/hypothesis. Worktree import origin was asserted at preparation/audit; each mutation child asserted copied-source origin and used `-o pythonpath=<copy>/src`. No xdist workers (serial runs).

| Check class | Actual command (following interpreter) | Result and evidence |
|---|---|---|
| unit / mock_contract / Windows CPU ACL | `-m pytest -q -o cache_dir=.tmp/scratch/pytest-cache --basetemp=.tmp/scratch/delta-final tests/unit/test_b3_acl.py tests/unit/test_b3_cluster_smoke.py tests/unit/test_secrets.py tests/unit/test_correction_api.py tests/unit/test_config.py -k "not real_owned_loopback and not native_owned_process"` | 338 passed, 2 POSIX skips, 3 deselected; one new profile-sweep assertion failed and was repaired; .tmp/delta-final.txt |
| unit config/profile load | `-m pytest -q -s -o cache_dir=.tmp/scratch/pytest-cache --basetemp=.tmp/scratch/profiles-final tests/unit/test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load` | 1 passed; 26 runtime profiles checked: 25 load, one registered SGLang refusal retained; .tmp/profiles-final.txt. Five other YAML files are case/rubric/WP8/host schemas, not runtime profiles |
| mutation | ` .tmp/scratch/mutants.py` (owned harness, removed after use) | Copied baseline 14 passed, 6/6 mutants killed with assertion failures; .tmp/mutant_baseline_final.txt, .tmp/mutants.json and individual M*.txt logs |
| Ruff / format / Flake8 | `-m ruff check --no-cache <7 changed Python files>`; `-m ruff format --check --no-cache <same>`; `-m flake8 <same>` | All pass after final format; .tmp/static-checks.txt. Format-only final ACL test change is semantically identical; no redundant test replay |
| mypy runtime/new test | `-m mypy --cache-dir .tmp/scratch/mypy-final --follow-imports=silent src/image_correction/b3_cluster_smoke.py src/image_correction/config.py src/image_correction/correction_api.py tests/unit/test_b3_acl.py` | Success, 4 files; .tmp/mypy-runtime.txt |
| mypy legacy changed tests | `-m mypy --follow-imports=silent --cache-dir .tmp/scratch/mypy-legacy <3 test files>`; same on HEAD copies, MYPYPATH=<worktree>/src;<worktree>/tests/unit | Both have 200 existing errors, zero new errors; .tmp/mypy-comparison.json, .tmp/mypy-baseline.txt, .tmp/mypy-changed-tests.txt. Existing errors remain a non-blocking residual under decision 138 |
| static/source audit | scoped `git diff --check`; explicit changed-file diff review; worktree-only Git metadata | Pass; AGENTS/CLAUDE byte-identical; candidate hashes, interpreter/version and source-scope intersections in .tmp/b3acl-audit.json |

The 339 unique passing cases above are aggregate evidence, not a single green rerun. Earlier runs found ACL test restoration privilege failures, the invalid lower-ceiling choice, and two profile-sweep harness assumptions; those are corrected. The Windows restriction/loader checks already passed while teardown failed. Restoration now uses icacls /reset on freshly created test-owned files/directories to restore their original inherited DACLs without requesting SACL privileges. No failed main Phase B evidence was modified or rebound.

Changed Python files for static commands: src/image_correction/{b3_cluster_smoke,config,correction_api}.py and tests/unit/{test_b3_acl,test_b3_cluster_smoke,test_config,test_correction_api}.py. Verified external API evidence is local execution, not web research: Windows PowerShell FileSecurity/WindowsIdentity/FileSystemAccessRule/Set-Acl constructors and lifecycle work in the real positive/negative tests; icacls /reset is documented by local icacls help and passes restoration. Python subprocess.run(check=True, capture_output=True, stdin path, bounded timeout) releases/reaps its owned process on failure/timeout. No external compute API is added. Tool and PowerShell/.NET versions are recorded in .tmp/b3acl-audit.json.

### Targeted mutants

| ID | Changed-line defect injected | Focused killing test |
|---|---|---|
| M1 | Windows restriction no-op | Real unrestricted negative control/restricted loader check |
| M2 | Retain explicit ACL by reusing Get-Acl instead of a fresh DACL | Real explicit broad-grant negative control |
| M3 | Omit loader verification | Permission adapter post-verification refusal test |
| M4 | Increase profile ceiling to 90,000 | 86,400.1 profile refusal |
| M5 | Accept polling below qualifier minimum | Polling 49 refusal |
| M6 | Restore API's old 3,600 ceiling | API 4,800 and 86,400 positive boundaries |

Old unrelated mutants are not_run (unchanged targets). Failed first copied baseline ran zero mutants; the fixed baseline and all six mutants completed. No survivor or import-origin failure is counted as a kill.

### Hash-scope impact (configs/dev.yaml)

Source inventory and unchanged profile bytes establish the following; this is source-scope analysis, not new live qualification. The change cannot be kept out of all recently requalified Phase A scopes because the brief requires config/API consistency. No evidence digest or scope was edited.

| Bound profile evidence | Changed members in bound implementation scope | Consequence |
|---|---|---|
| openai_images_routes: SDXL, FLUX, Qwen 1536x1024, Qwen 2048 Images Edit capability reports | config.py, correction_api.py via MICRO_BATCH_IMPLEMENTATION_FILES | Four capability reports require fresh qualification; the capacity-one superset is likewise affected if selected elsewhere |
| editor.services.flux2-klein.http_evidence_path (flux-http) | config.py, correction_api.py via shared Images Edit HTTP scope | Requires fresh HTTP qualification |
| editor.services.qwen-image.http_evidence_path (qwen-http) | config.py, correction_api.py via Qwen HTTP_IMPLEMENTATION_FILES | Requires fresh HTTP qualification |
| SDXL base and service; FLUX base and service; Qwen base (both geometries) and Qwen 1536x1024 service | None | Source scopes and bound profile values remain unchanged; no source-based invalidation from this patch |

b3_cluster_smoke.py lies outside all inspected editor evidence source inventories. secrets.py, images_edit_qualification.py, images_edit_served_evidence.py and every tracked YAML profile are unchanged. The scope intersections are saved in .tmp/b3acl-audit.json. No claim that unchanged scopes replace other live acceptance gates.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Current SID owner/full-control only; protected DACL; discard arbitrary inherited/explicit allows | Existing SecretLoader._validate_permissions / _windows_sddl_is_restricted, called by launcher adapter | Same real loader policy; apply or post-check failure refuses | Generated disposable artifacts; canonical .secrets untouched | Real Windows explicit/inherited negative controls; sibling material sweep; M1/M2/M3 | safety-bound |
| Windows permission operation timeout (30 s) | Existing secrets._WINDOWS_ACL_PROBE_TIMEOUT_SECONDS | subprocess timeout raises fixed refusal | Reuses existing loader safety bound, no new default | Timeout failure control; command-bound test | safety-bound |
| POSIX owner read/write 0600 | Platform permission adapter and SecretLoader check | chmod and existing POSIX verifier | Unchanged policy | POSIX adapter double; native POSIX not_run | safety-bound |
| Fixed credential_permissions_refused code; PowerShell protocol flags/statement/API names; platform identifiers | Launcher Reason Literal / platform adapter | Typed fixed report code; no exception/provider text retained | Existing report protocol; no configurable permissions bypass | Refusal-before-child test and missing executable/apply/verify tests | protocol-bound (fixed code and invocation identifiers); access semantics safety-bound |
| correction.service.job_timeout_seconds maximum 86,400 | CorrectionServiceSettings field uses MAX_CORRECTION_JOB_TIMEOUT_SECONDS | StrictFloat positive, finite, <= shared maximum; existing stage relations retained | All 26 tracked runtime/service profiles checked; configs README | 4,800/86,400 accepted; 86,400.1 refused; 20-example property; M4 | configurable value, safety-bound maximum |
| CorrectionApiLimits.max_deadline_seconds maximum 86,400; existing default 3,600 unchanged | CorrectionApiLimits uses same config constant; managed server passes explicit job timeout | Positive <= bound comparison rejects NaN/Inf | linux-h200 4,800 and dev 2,400 retained | API 4,800/86,400 overrides; zero/86,400.1/NaN/Inf refuse; M6 | configurable value/default, safety-bound maximum |
| qualification.poll_milliseconds 50..5000; example 100 | QualificationSettings uses existing MIN/MAX_POLL_MILLISECONDS | StrictInt inclusive endpoints | scripts README, old B3 task example; launcher JSON qualification=null unchanged | 100 override wired through qualifier; 50/5000 pass, 49/5001 fail; M5 | configurable value/example; protocol-bound qualifier limits |
| Test-only SIDs, dummy values, mode/platform doubles, profile IDs/counts, synthetic geometry, mutant replacement literals and test deadlines | Labelled tests/harness only | Real Windows negative controls and focused assertions | No runtime profile uses these values | Tracked delta cases and mutants | test-only |

No new model/provider/device/resource/concurrency/inference/directory/lifecycle defaults; no artifact-bound literals changed. All retained literals in the changed runtime path are safety- or protocol-bound except existing configurable defaults; test literals stay test-only. No unclassified literal or ignored field identified in self-review.

### Self-review and remaining work

Single pass covered correctness, Windows/POSIX platform behavior, arbitrary ACE sibling class, exception redaction, apply/verify failure, path-as-data, child startup order and finally cleanup, all generated files/overlays, timeout/poll configuration, profile loading, evidence source scopes, positive/negative/property/mutation tests, docs and scratch lifecycle. Findings were test harness restoration privilege, profile identification and initial deadline direction; fixed together within Attempt 1. Existing test typing debt is unchanged and non-blocking; no reported style/suspicion is treated as a concrete blocker.

**not_run:** fresh independent Sol/Gemini review and cross-family pre-mortem (PM-owned/unavailable callable Gemini/no network); main B3/model-backed live rerun, GPU, paid/provider/cloud/network, Linux native permissions/lifecycle, quality/performance, full suite/CI, installs, commit/push. Three selected live/process cases were excluded by -k. Two POSIX-native tests skipped on Windows; adapter behavior has labelled-double coverage only. Phase B success and release readiness are not claimed.

**What was already done:** read required rules/template/brief/lessons and exact main diagnostics; implemented all three scoped fixes; 339 passing cases, six killed mutants, 26 checked runtime profiles, clean runtime typing/lint/format and unchanged legacy typing baseline; configuration/literal/sibling/hash audits complete; normal loader policy preserved.

**What the next agent must do:** PM arranges fresh Sol 6.1 plus Gemini single-pass review, reconciles the recorded deadline decision, integrates only intended paths, requalifies the six affected HTTP/capability bindings with authorized live work, then completes B3 Phase B and integration/CI gates. Add live results to new evidence; do not alter historical artifacts.

**What must not be repeated:** no lowering tracked H200 budgets just to match the old API cap; no 40 ms polling; no inherited/broad Windows DACL; no weakening SecretLoader, real credential access, broad main Git status, unrelated/full-suite or unchanged mutant replay, live success claim from doubles or source checks, stale evidence rebinding, installs or publication in this worktree.

**Lessons learned:** default FileSecurity SDDL reconstruction/Set-Acl restoration requested SeSecurityPrivilege on this restricted account even after narrowing descriptor sections. Fresh dummy fixtures have inherited DACLs, so restore those with icacls /reset in teardown instead of requesting privileged SACL operations. Verify tracked profiles before choosing a deadline-bound direction; optional paths cannot be used to identify runtime profiles. These lessons are task-local pending PM acceptance (decision 113).

Cleanup: 39 owned targets removed; at least 566,486,305 logical bytes reclaimed (dummy credential contents excluded from measurement). Leftovers: 0; details in `.tmp/cleanup.json`.

## PM integration (2026-10-04)

- **Reviews:** a fresh Sol 6.1 returned READY with 339 delta tests under the `explore` profile and 12 probes. Gemini 3.8 Flash high returned READY with four non-blocking P3 notes: catching `SecretLoadError` explicitly, a private-constant import, the per-file PowerShell cost, and the `git`-dependent profile sweep test.
- **Decision:** the timeout direction is user decision 139(c) as revised: schema ceiling 86,400, the API cap follows configuration, and linux-h200 keeps 4,800.
- **Stale evidence:** the 4 Images Edit capability reports and the FLUX and Qwen HTTP reports. They are requalified in the final GPU batch.
