> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# P3-A2-3 CA block task

## Task brief

- **Task name:** P3-A2-3 B3 CA block.
- **Responsible role:** Implementer.
- **Task difficulty and assigned model:** Medium; Codex CLI, GPT-6 Luna, tier 1, attempt 2 of 2.
- **Reasoning effort and reason:** High; path resolution and private-directory boundaries are security-sensitive.
- **Preloaded skills:** None.
- **Objective:** In B3 loopback test mode, reject a CA certificate located under another generated run's `.tmp/<run>/.secrets` tree and continue accepting the current run's public CA under its project-local run directory outside `.secrets`. Also reject the canonical project `.secrets/` tree. Keep normal-mode behavior unchanged.
- **Current status:** REVIEWING; Attempt 2 repairs are implemented and the requested author gates passed.
- **What was already done:** P3-A2-3 was recorded as an open user decision in the prior B3 security and TLS qualifier task records. Existing CA validation rejects the canonical project `.secrets/` and the active run's credential root after path resolution, but allows a different generated run's `.tmp/<run>/.secrets`.
- **Scope and affected files:** `src/image_correction/outbound_tls.py`, `tests/unit/test_loopback_composition_security.py`, `docs/deployment.md`, B3 task records, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, this task brief, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/STATUS.md`, and `.tmp/ca2` handoff artifacts. Existing schema/path settings are unchanged.
- **Expected output:** One fail-closed CA-location rule for B3 test mode, tracked dummy-certificate tests for own-root acceptance, other-run refusal, traversal refusal, and a host-conditional symlink/junction case; requested targeted checks; a candidate SHA-256 manifest and concise handoff.
- **Acceptance criteria:** B3 accepts its current run's public CA; refuses another run's `.secrets`, paths traversing to another run, the project `.secrets`, and resolved links into a forbidden tree using the fixed `TLS CA bundle is unavailable` error. Existing refusals remain. Normal mode is unchanged. Hash formulas and evidence schemas remain byte-identical. Tests use generated dummy CAs only. Targeted mutants are limited to changed lines and focused tests.
- **Constraints and security cautions:** Use the canonical `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only; explicit worktree `PYTHONPATH`, no user site or bytecode; worktree `.tmp\ca2` for TMP/TEMP/TMPDIR and unique pytest basetemps; no installs, network, provider/GPU calls, real ledgers, full suite, Git commit/push, or changes to `main`. Never inspect, list, hash or print anything under real `.secrets/`. Remove generated temporary test trees before handoff while retaining the requested small reports.
- **What must not be repeated:** Do not rebind evidence or alter hash formulas/schemas; do not treat another run's dummy credentials as current-run credentials; do not broaden behavior in normal mode; do not access real secrets or run the full suite.

### Configuration impact

No new configuration value is introduced. The existing validated `loopback_test_security.mode` and `credential_project_root` in `src/image_correction/config.py` identify B3 and its active run; each outbound binding's `tls_ca_bundle_file` remains the configured CA location. Relevant profile sources are the existing B3 overlays and service examples, including `configs/services/correction.example.yaml`; no model, provider, device, resource, concurrency, inference, timeout, retry, cache, output or lifecycle settings change. Runtime validation remains in `RuntimeSettings.validate_loopback_test_security`, `resolve_runtime_settings`, and `outbound_tls.validate_ca_bundle_location` / `resolve_ca_bundle`. Added behavior is a safety-bound path exclusion, verified by positive and refusal tests; there is no configurable override because allowing another run's private credential directory would defeat the policy.

## Implementation plan

1. Check both the absolute lexically normalized configured path and the fully resolved target against the canonical project `.secrets`, active run private root and every `.tmp/<run>/.secrets` path. Refuse Windows `\\?\` and `\\.\` device-path spellings in the resolver with the fixed error.
2. Keep the private-location policy scoped to B3 test mode using the existing validated test context; leave normal-mode behavior unchanged. Preserve the fixed redacted refusal message.
3. Add tracked tests using generated dummy certificates: current-run public CA acceptance; direct other-run refusal; traversal refusal; inward and outward junction cases; an outward symlink variant with a reasoned host-denial skip; and device-path error redaction.
4. Run only the requested focused loopback tests, changed-file Flake8, full `ruff check` and `ruff format --check` over `src tests`, and mypy once, with the canonical interpreter, worktree import-origin assertion, local temp paths and unique pytest basetemp. Run 3-6 changed-line mutants using only focused tests.
5. Complete the configuration audit and self-review, update task status and handoff, hash every changed file in `.tmp/ca2/candidate-manifest.json` with `.tmp/ca/candidate-manifest.json` as its previous manifest, delete test scratch trees while retaining the requested reports, and leave Git history untouched for PM review.

### Residuals explicitly out of scope

- Hard links and copied certificates cannot be detected by this location-only policy; the path rule does not prove certificate material provenance.
- Nested `.tmp/<run>/<sub>/.secrets` paths are not included in the specified `.tmp/<run>/.secrets` grammar.

## Attempt 1 completion report (superseded by Attempt 2)

Implemented the B3-only exclusion in the shared CA path resolver. Both the initial
location validation and the post-resolution recheck reject resolved files under every
project-local `.tmp/<run>/.secrets` tree before file stat or TLS parsing. Canonical and
active-run refusals remain. The current run may keep its public CA under its own run
directory outside `.secrets`. Normal-mode CA behavior, evidence schemas and hash
formulas are unchanged.

Focused tests use generated dummy CA certificates. The composition tests exercise the
actual B3 resolution path for another run's direct CA and the resolver for traversal,
symlink/junction, current-run acceptance and normal-mode control.

| Check | Result | Notes |
|---|---|---|
| `tests/unit/test_loopback_test_security.py` and `tests/unit/test_loopback_composition_security.py` | 259 passed, 2 skipped | CPU unit/mock-contract; WinError 1314 denied directory symlinks. Directory junction refusal passed. |
| New CA cases, selected directly | 5 passed, 1 skipped | Direct other-run CA, traversal, active-run acceptance, normal-mode control and junction covered. |
| Flake8 on changed Python files | Passed | `outbound_tls.py` and `test_loopback_composition_security.py`. |
| `ruff check --no-cache src tests` | Passed | Full requested source/test scope. |
| `ruff format --check --no-cache src tests` | Passed | 372 files already formatted. |
| `mypy src` | Passed | 153 source files; run once. |
| Targeted mutants | 3/3 killed | Active-root identification, `.secrets` path depth and component name; focused refusal test plus copied-source import-origin assertion. |
| `git diff --check` | Passed | No whitespace errors. |

The initial focused attempts caught an incorrect assumption about the active root shape
(the existing context supplies `.tmp/<run>`, with `.secrets` appended by the existing
check) and a junction test that resolved its shared profile too early. Both were corrected
before the passing focused run. Ruff's regex-literal warning was fixed before the final
passing static checks. No runtime or test failure remains in the requested scope.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| B3 refuses CA when lexical or resolved path lies under canonical project `.secrets`, active run private root, or any `.tmp/<run>/.secrets` | Existing `loopback_test_security.credential_project_root` and outbound `tls_ca_bundle_file`; no new setting | Absolute lexical normalization, component comparisons and resolved-target recheck before file stat/TLS parsing | Existing B3 overlays and `configs/services/correction.example.yaml` | `test_public_ca_in_another_run_private_directory_is_refused`, `test_public_ca_traversal_into_another_run_is_refused`, `test_other_run_private_directory_junction_to_public_ca_is_refused`, `test_public_ca_link_into_another_run_private_directory_is_refused`, plus existing canonical/active-root refusals | safety-bound |
| Public CA elsewhere under project root remains allowed; normal-mode other-run behavior remains unchanged | Existing outbound `tls_ca_bundle_file`; absent B3 context selects normal behavior | Private-location predicate only applies to the existing active B3 context; project containment remains validated | Existing service examples | `test_public_ca_in_current_run_is_admitted`, existing `test_public_ca_outside_private_root_is_admitted`, `test_normal_mode_keeps_other_run_ca_behavior` | safety-bound |
| Refuse `\\?\` and `\\.\` device-path spellings with fixed redacted error | No configurable value; resolver input contract | Device namespace prefix check precedes shared path resolution; raw ValueError text is normalized to the same refusal | Not applicable | `test_windows_device_ca_path_is_refused_with_fixed_message` for both prefixes; monkeypatched path resolver proves it is not called | safety-bound |
| Fixed redacted refusal text `TLS CA bundle is unavailable` | Not configurable; internal refusal contract | Shared location/device-path error boundary | Not applicable | Device-path and private-location failure assertions; both focused files passed | protocol-bound |

## Attempt 2 completion report

The P2 outward-junction bypass is closed by checking the normalized absolute input spelling before path resolution and checking both that spelling and the resolved target again before file access. The shared resolver also rejects `\\?\` and `\\.\` paths with the fixed `TLS CA bundle is unavailable` error. The deployment guide now names only the three specified private roots and explicitly states that other project-local public CA locations remain allowed.

The tracked outward-junction regression exercises both runtime configuration resolution and the CA resolver with a generated dummy certificate. The matching directory-symlink variant skips with WinError 1314 on this host. Both device prefixes are tested, and a monkeypatched resolver confirms the device spelling is stopped before delegation. No configuration values, hash formulas or evidence schemas changed.

| Check | Result | Notes |
|---|---|---|
| Focused loopback files | 262 passed, 3 skipped | Outward junction passed; directory symlink variants skipped with WinError 1314. |
| Flake8 changed Python files | Passed | `outbound_tls.py`, `test_loopback_composition_security.py`. |
| `ruff check src tests` | Passed | Full requested source/test scope. |
| `ruff format --check src tests` | Passed | 372 files already formatted. |
| `mypy src` | Passed | 153 source files. |
| Targeted copied-source mutants | 3 of 3 final mutants killed | Lexical-path removal; other-run private predicate removal; device-path precheck removal. Each run asserted copied import origin and used a focused test. One earlier combined device/error-normalization mutant survived the original test because the lower resolver also refused; the tracked regression was strengthened to assert no delegation, and the isolated precheck mutant was then killed. |
| Full suite, Git publication | `not_run` | Explicit scope constraint. |

### Attempt 2 handoff

- **Current status:** REVIEWING; the scoped implementation and author gates are complete, pending independent delta review and PM integration.
- **What was already done:** Fixed the reproduced P2 and P3, added the outward-junction and device-path regressions, corrected deployment wording, completed the configuration audit, ran required checks and targeted mutants, and froze the changed-file manifest. No evidence was rebound.
- **What the next agent must do:** Verify `.tmp/ca2/candidate-manifest.json`, review only the listed Attempt 2 delta and tests, then report whether the fixes close the triaged findings. PM owns integration, stale-evidence/import-closure assessment, broader acceptance and removal of the blocked scratch directories.
- **What must not be repeated:** Do not inspect real `.secrets`, run the full suite, replay independent probe suites now covered by tracked tests, repeat the author's full mutation/check suite without concrete suspicion, rebind evidence, access providers/GPU/live services, install/network, or commit/push.
- **Residuals out of scope:** Hard links and copied files are indistinguishable under this location-only policy; nested `.tmp/<run>/<sub>/.secrets` is outside the specified depth grammar. Linux symlink behavior and the full suite are `not_run`.
- **Cleanup limitation:** Automatic approval review rejected recursive removal of the agent-owned `.tmp/ca2` scratch directories with `blocked by policy`. Zero bytes were reclaimed; 192,948,018 logical bytes remain in the mutants, mypy/Ruff caches and pytest basetemps. No running process uses them; see `.tmp/ca2-final.md`.

## Attempt 3 implementation and completion record (2026-10-02)

**Assignment:** Implementer, Codex CLI, `gpt-6.1-sol`, high effort; tier 2 attempt 1
(after both tier-1 Luna attempts). No subagents. Project-specific config-audit and
handoff-report skills are not available in this host catalog; the supplied template
and explicit task requirements were applied directly. Current status: REVIEWING.

### Configuration impact

No setting or default is added. `loopback_test_security.credential_project_root`
and each outbound `tls_ca_bundle_file` in `src/image_correction/config.py` remain
the source of truth; B3 overlays and `configs/services/correction.example.yaml`
remain applicable. Model family/variant/task/format, provider, endpoint, device/GPU,
dtype, memory, concurrency/batching, inference geometry/quality/seed, retries,
deadlines, cache/temp/output and lifecycle settings are unchanged. Changed behavior
is a safety-bound private-location identity rule, with no security override.
The task template was copied to `.tmp/ca3/task-brief.md` and this impact/plan was
completed before runtime edits.

### Implementation and native API evidence

- `_lexical_component_key` casefolds and strips trailing ASCII dots/spaces. Schema,
  project-root, active-root and generated-run lexical checks share this helper.
  POSIX applies the same conservative exclusion even though those names can be
  distinct there; names such as `.secrets-backup` retain their identity.
- Windows expands DOS aliases with `GetLongPathNameW` before shared resolution.
  It preserves the junction component rather than trusting the public resolved
  target. If a CA tail is absent, expand the longest existing prefix and append
  the original tail. Access/namespace errors and changed buffer sizes fail closed.
- Windows stream components (including `::$DATA` and `::$INDEX_ALLOCATION`) refuse
  before native expansion/shared resolution. The drive/UNC anchor is excluded
  from the component colon check. Configured profiles already reject all colons.
- CPython 3.12.10's installed ctypes/native API was exercised with explicit wide
  input/output and unsigned-length signatures, size-query and output-buffer calls.
  A generated outward junction retained `.secrets` in GetLongPathNameW output;
  ordinary Path.resolve erased it. GetShortPathNameW returned `.secrets` unchanged
  on this volume, so the real short-alias regression skips transparently. A native
  API test double verifies alias expansion and refusal before delegation regardless
  of volume policy. No online research or third-party dependency was introduced.
- Added nine outward-junction cases (project/active/other roots times ordinary,
  trailing-space and trailing-dot spellings), three platform-neutral component
  checks, two stream checks, deterministic alias expansion, three native-failure
  cases and one real-short-alias test. Spies verify no CA parse or shared path
  resolution occurs for forbidden spellings. Public/normal controls remain green.

### Checks and commands

All project Python used the absolute canonical read-only `.venv/Scripts/python.exe`,
worktree `PYTHONPATH`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and ca3-local
TMP/TEMP/TMPDIR. Interpreter/pip/application origins were asserted; the canonical
venv has `include-system-site-packages=false`. No dependency installation occurred.

| Check | Command / evidence | Result |
|---|---|---|
| Focused CPU unit/mock-contract | `python -m pytest -p no:cacheprovider --basetemp=.tmp/ca3/pytest-focused tests/unit/test_loopback_composition_security.py tests/unit/test_loopback_test_security.py`; `pytest-focused.log` | 280 passed, 4 skipped; once |
| Changed-file Flake8 | `python -m flake8 src/image_correction/outbound_tls.py tests/unit/test_loopback_composition_security.py`; `flake8.log` | Passed |
| Full requested lint scope | `python -m ruff check --no-cache src tests scripts`; `ruff-check.log` | Passed |
| Full requested format scope | `python -m ruff format --check --no-cache src tests scripts`; `ruff-format.log` | 377 files formatted |
| Type check | `python -m mypy --cache-dir .tmp/ca3/mypy-cache src`; `mypy.log` | 153 source files; once |
| Targeted mutants | `.tmp/ca3/mutants.json` and six named logs | 6/6 valid mutants killed |
| Self-review / diff whitespace | Source, tests, configuration, error handling, platform adapter, docs and lifecycle reviewed; `git diff --check` | Passed; independent review pending |

### Mutants (only Attempt 3 changed lines)

Each child used its own copied `src`, focused test files and service profiles,
copy-local `pytest.ini`, explicit `-c`/`--rootdir`, unique ca3 basetemp and
`-p no:cacheprovider`; no `-n`. All six valid runs asserted the actual copied
`outbound_tls.py` origin before pytest and passed the tracked import-origin test.
They ran sequentially and never replayed the two-file suite.

| ID | Changed-line mutation | Focused killing test | Result |
|---|---|---|---|
| M1-space | Preserve trailing spaces | outward junction `[.secrets -other]` | Killed |
| M2-dots | Preserve trailing dots | outward junction `[.SECRETS...-other]` | Killed |
| M3-private-prefix | Bypass shared identity in private-root lexical comparison | outward junction `[.SECRETS...-project]`, no-delegation assertion | Killed |
| M4-short-expansion | Omit long-name expansion | `test_windows_ca_short_alias_expansion_precedes_resolution` | Killed |
| M5-stream-check | Omit stream refusal | stream `::$INDEX_ALLOCATION`, no-delegation assertion | Killed; the DATA case still refused in the native adapter |
| M6-native-size | Permit changed output size | native-failure `[changed_size]` | Killed |

One initial M1 child is **invalid**, not killed: the runner omitted the basetemp
parent, causing fixture setup failure. Its separate log/JSON are retained. The
corrected fresh-copy M1 run is the valid result. M5 was initially misclassified by
the runner because its two parameter cases produced `2 passed`, including origin,
instead of `1 passed`; its intended assertion failure was inspected and the JSON
corrected without rerunning it. M1-M5 were not replayed to finish M6. The retained
runner records this resumed flow rather than claiming an uninterrupted run.

### Configuration audit

| Operational behavior / literals | Configuration path | Validation | Example/profile | Override or failure test | Classification |
|---|---|---|---|---|---|
| Equivalent private component identity; `" ."` stripping | Existing `loopback_test_security.credential_project_root` and outbound `tls_ca_bundle_file` | Shared helper in schema, project/active/generated lexical checks; resolved checks retained | Existing B3 overlays; correction example | Nine outward-junction overrides, three identity cases; M1/M2/M3 | safety-bound |
| Windows short aliases preserve private lexical identity | Same existing CA path | Native long spelling before junction resolution; rechecked before file access | Same profiles; no new value | Native alias/no-delegation case and M4; real short alias host-skipped | safety-bound |
| Windows stream components refused; `":"` check | Same existing CA path | Before native/shared resolution; schema already forbids colon | Same profiles | DATA/INDEX_ALLOCATION failure cases; M5 | safety-bound |
| Win32 ABI names/types, `"nt"`, anchor slice, zero size query and returned-length bounds | No setting; platform adapter contract | Wide API signature, dynamically sized buffer, successful bounded result | Not applicable | Native failure `[changed_size]`; M6; real junction calls | protocol-bound |
| Missing file/path error codes `2, 3` permit absent tails | Same existing CA path | Other native errors fail closed; walk stops at anchor | Same profiles | Native `[missing_tail]` and `[denied]` | protocol-bound |
| Public CA and normal-mode other-run control | Existing outbound `tls_ca_bundle_file`; absent B3 context | Existing public location and resolved containment rules | Existing service examples | Tracked public/current-run and normal-mode controls in passing focused files | safety-bound |
| Fixed `TLS CA bundle is unavailable` refusal | No user setting | Shared redacted error contract, suppressed exception context | Not applicable | New refusal assertions plus existing device tests | protocol-bound |

Test certificates, dummy values and fake APIs are test-only. No hidden operational
default, configurable literal, ignored setting, schema/hash-formula change or new
model/backend is introduced. The full operational inventory above remains unchanged.

### Self-review and remaining scope

Checked each fix-list item, public/normal controls, pre-parse and pre-delegation
ordering, native missing/denied/size failures, import isolation, literal categories,
platform behavior, absence of credential/evidence changes and process teardown.
Both tool-reported pytest and mypy processes exited; every mutant child exited.
AGENTS.md, CLAUDE.md and parent AGENTS.md hashes match. Earlier candidate files
remain represented by the previous manifest; no historical report was rebound.
Repository documentation acceptance updates remain PM-owned under section 13.

**not_run:** Full suite, Linux execution, real DOS alias (host policy), three native
symlink variants (WinError 1314), prior author/reviewer mutant/probe suites
(superseded or unchanged lines), live/provider/GPU, quality/performance, integration,
source-bound evidence refresh, commit/push. Hard links/copied certificates and nested
`.tmp/<run>/<sub>/.secrets` remain outside the location policy; this is not atomic-open
TOCTOU or certificate-provenance qualification.

### Cleanup and handoff

Automatic approval review rejected contained native PowerShell removal with
`blocked by policy`. Zero bytes reclaimed; 211,020,468 logical bytes of attempt-3
scratch remain in `.tmp/ca3/pytest-focused`, `mypy-cache`, `mutants`, `mutants-valid`,
`mutant-temps` and `alias-probe`. Also remove `alias-probe.py` and
`alias-probe-long.py`. All six trees have zero reparse points. No task-owned process
remains. Preserve only the cited small reports/runner/task brief/manifest, after PM
cleanup. Exact paths and sizes: `.tmp/ca3/cleanup-result.json`. Prior attempt/reviewer
scratch was not touched. The rejected command was not bypassed.

- **Current status:** REVIEWING; scoped author gates pass, cleanup policy-blocked.
- **What was already done:** P2/R1 repairs, short-name/stream handling, tracked
  regressions, all requested checks, six mutants, configuration audit and self-review.
- **What the next agent must do:** Hash-verify `.tmp/ca3/candidate-manifest.json`,
  review the Attempt 3 delta, arrange fresh Sol 6.1 and cross-family high-risk review,
  remove listed scratch when permitted, then PM integration/evidence assessment.
- **What must not be repeated:** No full-suite/static/full-mutant/probe replays on
  frozen bytes absent concrete suspicion. Never access real secrets, rebind evidence,
  install/network, call GPU/providers, commit/push or bypass cleanup policy.

**Delta provenance:** `.tmp/ca3/attempt3-delta.patch` is an exact runtime/test delta
against Attempt 2. The reverse reconstruction of both prior files matched their
SHA-256 entries in the previous manifest before the patch was emitted; hashes are
in `.tmp/ca3/delta-provenance.json`. This does not claim an archived prior checkout.

## Attempt 4 assignment and pre-edit plan

Implementer: Codex CLI, gpt-6.1-sol, medium, tier 2 attempt 2. No subagents.
Scope: outbound_tls.py, tracked loopback composition tests, deployment wording,
and this task record plus required plan/status and ca4 evidence. No other fixes.

### Configuration impact

No new setting or default. Existing outbound tls_ca_bundle_file and
loopback_test_security.credential_project_root in config.py remain authoritative;
existing B3 overlays and configs/services/correction.example.yaml apply unchanged.
Private-directory comparison normalizes extended drive prefixes (safety invariant).
Windows API entry and caller use sys.platform narrowing (platform protocol).
All model/provider/device/resource/concurrency/inference/timeout/lifecycle settings
are unchanged. Template copied to .tmp/ca4/task-brief.md before runtime edits.

### Detailed plan

1. Add caller win32 selection and early non-win32 refusal in the native helper.
2. Reuse paths._without_extended_drive_prefix on both sides of every private
   comparison, including generated-run identity, lexical and resolved helpers.
3. Track extended-prefix comparisons for project/active/other private roots and
   direct resolved _under_secrets; track the native helper's non-Windows refusal.
4. Record F2 as a residual pending user review, without a code fix: another run's
   .secrets junction target reached through a public alias remains accepted;
   active/project private roots resolve their target and refuse it. The runner
   never creates junction-backed private roots. Narrow deployment wording.
5. Once: required two-file pytest, changed-file Flake8, Ruff check/format across
   src tests scripts and mypy across src for linux and win32. Three focused mutants,
   sequential, copied sources, copy-local pytest.ini, actual import-origin assertion.
6. Self-review, record audit/results, delete only ca4 scratch, freeze BOM-free
   manifest linked by path and digest to ca3. No commit/push or historical rebinding.

Risks: Windows prefix tests require Windows; Linux static checking is not native
Linux runtime evidence. Location policy excludes hard links/copies, nested grammar,
TOCTOU and the PM-triaged F2 reverse alias. Independent review remains required.

## Attempt 4 completion record (2026-10-02)

**Result:** F1 fixed with caller `sys.platform == "win32"` and early non-win32
refusal in `_windows_long_spelling`. Note 1 fixed by reusing the existing extended
drive-prefix normalizer on both operands in all four private-directory/root
comparison helpers. Added three Windows project/active/other-run prefix cases
and a non-Windows helper refusal test. No new operational setting/default.
F2 has no code fix: PM location-policy residual, pending user review. A public
reverse alias of another run's junction-backed `.secrets` can still be accepted;
active/project roots resolve their private target and refuse it. The runner does
not create junction-backed private directories. Deployment wording now says this.

### Configuration audit

| Value or behavior | Configuration path | Validation | Example/profile | Override/failure evidence | Literal classification |
|---|---|---|---|---|---|
| Resolved private-root prefix comparison | Existing outbound `tls_ca_bundle_file`, `loopback_test_security.credential_project_root` in `config.py` | `_under_secrets` strips extended drive prefix from both operands before component comparison | Existing B3 overlays and correction example | `test_extended_drive_private_comparison[project/active/other]`; M1 kills omitted candidate normalization | safety-bound |
| Lexical private-root prefix comparison | Same existing settings | `_under_secrets_lexically` strips prefix from both operands before shared component identity | Same profiles, unchanged | Three prefix comparisons explicitly call lexical helper; passing public/normal controls | safety-bound |
| Generated-root identity and other-run private comparison | Same existing settings | `_is_generated_run_root` and `_under_generated_run_secrets` normalize both sides; depth grammar unchanged | Same profiles, unchanged | Active/other prefix cases traverse generated-root identity; other-run M2 killed before acceptance | safety-bound |
| Native caller selection and direct helper refusal; `"win32"` | No user setting; platform adapter contract | Explicit sys.platform caller/early refusal, no ctypes use on other platforms | Not applicable | Native tests in focused suite; `test_windows_long_spelling_refuses_other_platforms`; M3 killed | protocol-bound |
| Fixed `TLS CA bundle is unavailable` refusal | No user setting; existing error contract | Early refusal uses existing redacted error | Not applicable | Anchored exact refusal assertion; M3 | protocol-bound |

All new fixture paths/platform strings and mutated copies are test-only. Existing
prefix parser constants live in paths.py and were reused, not changed. No literal
is an undocumented deployment default. Model family/task/format, provider/endpoint,
device/GPU topology/dtype/memory, workers/concurrency/batching, geometry/steps/seed,
quality, retries/deadlines, artifact/cache/temp/output and lifecycle choices remain
unchanged. No profile/schema/hash formula or credential-loading behavior changed.

### Executed checks and environment

Canonical `.venv` interpreter/package origin and disabled user site were asserted;
actual outbound import points to this worktree. No install or shared environment
write. Python runs selected worktree src, PYTHONNOUSERSITE=1,
PYTHONDONTWRITEBYTECODE=1, with TMP/TEMP/TMPDIR under `.tmp/ca4/temp`.
Commands/results: `.tmp/ca4/run-static.py`, `checks.json`, `lint-correction.json`,
`run-mutants.py`, `mutants.json` and individual named logs.

| Check | Result / evidence |
|---|---|
| Requested two files, once, `pytest -p no:cacheprovider --basetemp=.tmp/ca4/pytest-focused-4 ... -q -ra` | 284 passed, 4 skipped, 83.41s; pytest-focused.log |
| Flake8 changed Python files | Initial E501 failure; corrected check passed |
| Ruff check / format across `src tests scripts`, no cache | Initial E501/raw-regex/format failures; corrected checks passed; 377 formatted files |
| `mypy --platform linux --cache-dir .tmp/ca4/mypy-linux src`, once | Success, 153 files |
| `mypy --platform win32 --cache-dir .tmp/ca4/mypy-win32 src`, once | Success, 153 files |
| Three new-line mutants, sequential | 3/3 killed by intended assertion; one failed/one origin passed each |
| Self-review and `git diff --check` | Passed; independent review pending |

The three lint checks were repeated only after correcting the two reported source
issues (line wrap and raw regex marker). This is a deviation from the requested
run-once constraint; initial failures are preserved, not reported as passes.
The pytest run imported code before these cosmetic corrections; no semantic test
change followed, and the two-file suite was not replayed. Both mypy checks ran once.
Static runner's aggregate exit 1 reflects initial lint failures; each mypy exit is 0.

### New-line mutants

| ID | Change | Focused killing test |
|---|---|---|
| M1-resolved-prefix | Remove candidate extended-prefix stripping in `_under_secrets` | `test_extended_drive_private_comparison[project]` |
| M2-generated-prefix | Remove candidate stripping in `_under_generated_run_secrets` | `test_extended_drive_private_comparison[other]` |
| M3-platform-refusal | Remove native helper's early non-Windows refusal | `test_windows_long_spelling_refuses_other_platforms` |

Every child used a copy-local pytest.ini, explicit source override/root/config,
pre-pytest actual outbound import assertion plus a passing pytest outbound-origin
assertion, unique basetemp and disabled cache provider. One pytest process at a time;
no -n. Old mutants/probes were not replayed. All child/static/test processes exited.

### Self-review, not_run and cleanup

Checked the full triaged fix list, both comparison operands, native call ordering,
fixed-error redaction, public/normal controls, runtime literal inventory, configuration
rows, test import isolation, documentation consistency, unchanged credential/schema
and evidence boundaries, and exited child lifecycles. AGENTS/CLAUDE were not edited.
Independent fresh Sol 6.1 plus cross-family high-risk review remains PM-owned.

`not_run`: full suite, earlier mutant/probe suites (unchanged/superseded), Linux
runtime, LongPathsEnabled=0 end-to-end, real DOS short alias (host volume), native
symlink cases (WinError 1314), network/UNC, installs, real secrets, providers/GPU,
live/visual/performance, integration/evidence refresh, commit/push. No F2 code fix
or scanning. Hard links/copies, nested run-private grammar and TOCTOU remain residuals.

Automatic approval review rejected contained native PowerShell Remove-Item before
execution with `blocked by policy`. No bypass attempted. **0 bytes reclaimed;
371,941,606 logical bytes remain** across six ca4 trees (zero reparse points):
`pytest-focused-4`, `mypy-linux`, `mypy-win32`, `mutants`, `mutant-temps`, `temp`.
Exact absolute paths/file counts/sizes: `.tmp/ca4/cleanup-inventory.json`.
Prior attempts/reviewers' scratch and immutable evidence were not touched.

- **Current status:** REVIEWING; scoped author gates pass after recorded lint correction;
  cleanup policy-blocked; F2 residual pending user review.
- **What was already done:** Entire PM fix list, tracked regressions, required platform
  checks, three mutants, audit/self-review and BOM-free chained ca4 manifest.
- **What the next agent must do:** Verify ca4 manifest and ca3 chain; review only this
  delta, arrange fresh Sol 6.1/cross-family high-risk review, settle F2 user review,
  remove the listed inactive scratch when policy permits; PM owns integration.
- **What must not be repeated:** No whole focused/static/probe/mutant replays absent
  changed bytes or concrete suspicion. No secrets, installs/network, providers/GPU,
  evidence rebinding, commit/push or cleanup-policy bypass.

## PM acceptance (2026-10-02)

- **Delta reviews of Attempt 4:** fresh GPT-6.1 Sol READY (`.tmp/review/CA4_REVIEW_SOL61.md`) and Opus 5.5 READY (`.tmp/review/CA4_REVIEW_OPUS55.md`). Both verified the 56 manifest hashes before and after. No P0-P2 finding.
- **PM test addition (test-only):** Opus note 1 showed that its mutant M-R1, which drops the root-side prefix strip in `_under_secrets`, survived because no tracked test passed a prefixed root. `test_extended_drive_private_comparison` now also parametrizes the prefix side (`candidate`, `root`, `both`). The 9 cases pass, and M-R1 now fails 6 of them; the source was restored byte-identical afterwards.
- **PM wording fix:** removed a blank copy of the agent task template that had been pasted between the Attempt 3 record and the Attempt 4 assignment.
- **Residuals, recorded and not blocking:**
  - F2 (P3): another run's `.secrets` that is itself a junction to a public directory stays reachable through the public alias. Other runs' private roots are matched by spelling only. PM decision pending user review: location policy, no code fix.
  - UNC (P3, Sol): mixed plain and extended UNC spellings are not normalized to one identity (`outbound_tls.py:73`, `paths.py:26`). The behaviour is the same as in Attempt 3; such paths are refused by project-root containment, so no CA is newly accepted.
  - Test teardown (Opus note 2, unchanged code): a few tests create a junction before their `try:` block, so a failed setup can leak the junction inside the pytest temp folder.
  - Hard links, copies, nested private grammar and TOCTOU remain location-policy limits, as documented.
- **State:** accepted for integration. Main still needs the canonical lint, mypy on both platforms, the full suite once and CI.
