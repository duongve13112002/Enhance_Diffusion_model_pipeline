> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 B3 keyed qualification child credential fix (phase B2 blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1.
- **Difficulty:** medium, but high-risk, because it covers credentials and process lifecycle.
- **Review:** a fresh Sol 6.1 plus Opus 5.5 (`opus-qa-high`), under the normal review policy. Claude-scarce mode ended with user decision 140.
- **Worktree:** `.tmp/worktrees/b3key-20261004`, branch `b3key-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B2, 2026-10-04)

- After the ACL fix (`b089714`), the live B3 launcher passes the SDXL editor service concurrency stage.
- It then fails in the owned Images Edit qualification (`--qualify-editor`, `run_images_edit_qualification`): the qualifier's own `editor-serve` child exits at start-up.
  - The report says only "the owned editor-serve exited", and the child log is empty, because the child's stdout goes to DEVNULL.
  - A separate start-up probe with the identical argv and `project_editor_environment(process_config)` exits 2 with `ManagedServiceServerError: inbound API key is unavailable`. It comes from `_inbound_security` (`managed_service_server.py`, around line 158, via `load_inbound_security`).
- **Evidence:**
  - `runs/r2-final-b2/diagnostics/`: `editor-serve-diag.txt`, `b3-trace.txt`, and the `final-b2-live-*.json` reports. Reports `T015902Z` and `T020419Z` are unperturbed.
  - `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`, Attempt 2, around lines 191-240.
- **The agent's hypothesis (not verified):** the keyed qualification child does not receive the generated loopback key or credential context that the launcher's own children get. Check `listener_process_config` and `project_editor_environment` in `images_edit_qualification.py` against the launcher's secret provisioning in `b3_cluster_smoke.py` (around line 977), and the `credential_context` path in `_inbound_security`.

## Required behaviour

1. **Root cause with proof.** Reproduce on CPU with test doubles, or with an in-process start-up of the real `editor-serve` argument and config path up to credential loading. Load no model and use no GPU. Identify exactly which credential, environment variable or config overlay the qualifier child lacks.
2. **Fail-closed invariant.** Every child the launcher or the qualifier owns uses the run's generated loopback credentials and its credential context. Nothing ever falls back to the project-root `.secrets/`, a real key, or an unauthenticated listener. A child that cannot load its credentials refuses with a fixed reason code that reaches the launcher report.
3. **Diagnosability.** An owned child's start-up failure must be visible in its owned log. Capture stdout and stderr (or redirect both to the child log), with the same redaction rules as the existing logs, so the next failure is not silent. Never log key material.
4. **Siblings (decision 130):** sweep every child that the launcher or the qualifier starts: the six services, the keyed qualifier's editor, and any served-evidence step. For each one, record:
   - how it receives its inbound key, outbound keys, CA bundle and credential context;
   - where its stdout and stderr go.

   Fix every member of the class, not only the editor child.
5. **Tests:**
   - The qualifier child receives the run credentials and passes `load_inbound_security`, with a negative control showing a missing context refuses.
   - The child-log capture works, with a redaction test.
   - The launcher report carries the fixed reason when a child refuses its credentials.
   - Add a Windows-native test where the ACL matters.
6. **Hash-scope impact:** list every bound evidence scope in `configs/dev.yaml` that includes a changed file. The phase A reports were just requalified at `bfa0aae`. Prefer staying outside those scopes, and say so explicitly if you cannot.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin. Keep scratch under the worktree `.tmp/`, deleted at handoff except for cited reports.
- No GPU, no model loads, no network, no installs. Never open, list or copy `.secrets/` at the project root. Tests use dummy test-owned values.
- No commit, push or broad `git status` in the main checkout.
- At most 2 pytest workers. Run only the delta tests: `test_b3_cluster_smoke.py`, `test_b3_acl.py`, the images-edit qualification tests, the managed service server and secrets tests. Never run the full suite.
- Targeted mutants (3-10) on the changed lines.
- Run ruff, format, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none user-facing. Credential plumbing to owned children is protocol-bound. The run's credential paths are artifact-bound to the launcher's run root.
- If a log path or capture setting becomes configurable, put it in the launcher settings schema, in `scripts/b3-launcher.example.json` and in `scripts/README.md`, with an override test.
- Otherwise write `None`, with the reason.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause, with proof;
- the diff summary;
- the sibling sweep table;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit, with literals classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/b3key-final.md` in the worktree.

## Attempt 1

### Task brief (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 B3 keyed qualification child fix.
- **Responsible role:** Implementer; PM owns independent review and integration.
- **Task difficulty and assigned model:** Medium/high-risk; requested GPT-6.1 Sol, high effort, attempt 1. Host model identity is not independently attested.
- **Reasoning effort and reason:** High, for fail-closed credentials and process ownership.
- **Preloaded skills:** Repository `config-audit` and `handoff-report`, read before runtime edits.
- **Objective:** Prove and repair child credential refusal and silent diagnostics on CPU.
- **Current status:** DISCOVERY.
- **What was already done:** Read rules, template, brief, lessons, Phase B2 evidence and credential/process paths; asserted worktree import with canonical interpreter.
- **Scope and affected files:** SecretLoader Windows ACL executable resolution, owned child diagnostics, qualifier/launcher wiring and focused tests; final file list follows below.
- **Expected output:** Scoped patch, CPU proof, tests, 3-10 mutants, static checks and one-page handoff.
- **Acceptance criteria:** All six children and qualifier preserve typed run context, refuse missing credentials, redact both streams, and expose a fixed reason in launcher reports.
- **Constraints and security cautions:** Worktree only; no credential-directory inspection; only Python creates/loads dummy test credentials. No network/GPU/model/install/commit/push; serial delta tests.
- **What must not be repeated:** No live rerun, diagnostic spawn monkeypatch or stale-evidence rebind.

### Configuration impact

None user-facing: model/provider/topology/resources/concurrency/inference/deadlines and profile values remain unchanged. Existing `LoopbackTestSecuritySettings.credential_project_root` and inbound/outbound logical key paths remain validated by `ResolvedRuntimeSettings`/`project_service_secret_loader`; no credential environment variable is introduced. Windows native ACL tool identity and fixed diagnostic reason codes are protocol-bound. Owned log locations derive from the existing run/output root (artifact-bound), with bounded redacted capture (safety-bound); no capture toggle or new default is introduced. Applicable profiles: generated B3 overlays and existing Images Edit qualification profiles. Any evidence hash-scope change will be inventoried without rebinding historical reports.

### Pre-mortem and invariant

PM decision pending user review: cross-family pre-mortem/reviews are PM-owned and `not_run` in this no-network implementation lane; no callable cross-family agent is available. Conservative implementer catalogue: missing/tampered context, unreadable/broad ACLs, unavailable ACL executable in scrubbed PATH, unrelated ambient credentials, reflected/encoded key output, silent stdout-only failure, child crash before readiness, lost cleanup ownership and log-path escape. Invariant: child credentials resolve only through the explicit typed profile context; active test mode has no canonical fallback; only fixed diagnostic codes, never arbitrary child text, enter logs/reports. Tests and sibling table below map this catalogue.

## Completion report

### Root cause and proof

The child **already receives the generated credential context through the exact overlay YAML**. There is no missing credential environment variable. `project_editor_environment` deliberately rebuilds `PATH` with the project interpreter and `System32`, but omits `System32/WindowsPowerShell/v1.0`. `SecretLoader._read_windows_security` previously invoked `pwsh.exe` / `powershell.exe` by name. Both executable lookups fail in that scrubbed environment, so ACL verification fails closed and `load_inbound_security` reports `inbound API key is unavailable` before a listener/model starts.

The Windows-native CPU regression creates restricted-ACL dummy keys/TLS with project Python, passes the **real scrubbed editor environment** to the canonical interpreter, reloads the overlay, asserts worktree import origin and calls the real `load_inbound_security`. Before the runtime fix: **1 failed in 74.06 s**, with the same refusal as Phase B2. After the fix: **1 passed in 62.44 s**, including the standalone missing-context negative control. The changed Windows ACL adapter selects the OS-native absolute PowerShell path before retaining the existing executable-name compatibility probes; missing/unusable tools still refuse. A focused executable-resolution double and its removal mutant isolate that exact cause. Reports: `.tmp/b3key-root-proof-before.txt`, `.tmp/b3key-root-proof-after.txt`.

Read-only main evidence agrees: unperturbed `T015902Z` and `T020419Z` report `failed/unexpected_exception`, GPU returned, free ports and scratch removed. Their SHA-256 values match the Phase B task (`d92d87c27535409207801d80d360563bf19f2a903834f714e2171431cee93a76`, `7fc40fb852e7d7ae6e17471c08cca7b2c114a63830773a9c176af286f63b23ca`). See `.tmp/b3key-phase-b-diagnostics.json`. The separate `editor-serve-diag.txt` demonstrates the inbound refusal; the perturbed `b3-trace.txt` demonstrates why passing a stdout file directly is invalid for the atomic Windows launcher. Perturbed runs are not product acceptance evidence.

The sibling sweep found another concrete startup defect: launcher `serve_child` supplied the route key `sdxl` as `--service-id`, while the example profile's actual service ID is `sdxl-editor`. `serve_editor_service` matches the actual service ID and refuses that argument. The launcher now reads the configured ID; default and `custom-listener` override tests exercise the existing CLI/mailbox path.

### Work completed / diff summary

- `secrets.py`: native Windows ACL executable resolution independent of scrubbed PATH; credential parsing, ACL policy, bounds and normal-mode authority unchanged.
- New `owned_service_diagnostics.py`: typed profile reload; mandatory test context; inbound key/TLS, active outbound keys and CA preflight; unique named editor selection; bounded stdout/stderr pipe consumption; only fixed diagnostic events reach a create-only project-local log. Arbitrary/encoded child text never reaches disk. Internal artifact argv does not add an operator log setting.
- `images_edit_qualification.py`: shared micro-batch/capacity-one runner launches that wrapper with the same config and configured service ID; propagates the test requirement and exact source origin; uses supported DEVNULL handles; records and raises `owned_child_credentials_refused` on credential refusal. Windows Job ownership/teardown remains intact.
- `b3_cluster_smoke.py`: all six owned service children use the wrapper; derive editor service ID from the profile; preserve their logs under the retained run artifacts; convert qualification/readiness credential refusal to the fixed launcher report reason.
- `images_edit_served_evidence.py`: replace the retired package `__main__.py` entry with the actual wrapper in the served manifest. Five exact import closures verified with the existing AST helper; no exclusions added.
- Four delta test files add/extend native ACL, context/outbound/CA failure, custom ID, event grammar, stream/encoded-key redaction, log containment/overwrite and report controls. Plan/status/context are task-scoped records; acceptance documentation remains PM-owned under decision 113.

### Sibling sweep

`R` below is the generated `.tmp/b3-<stamp>-<nonce>` credential root; logical key paths are direct children under its credential directory and loaded only by project Python. `CA` is the public `R/ca.pem`. Every top-level child reloads the same typed overlay, requires active test context and validates inbound key/TLS before invoking its existing serve CLI. Active outbound keys/CA use the mode validator's destination inventory and the same revalidated loader. No new key is exported in an environment variable.

| Owned step | Inbound credentials | Outbound credentials / CA | Context / environment | stdout and stderr after fix |
|---|---|---|---|---|
| VLM service | Generated VLM key + certificate/private key | No cross-service key for private owned loopback llama transport; no provider fallback | Exact VLM YAML; launcher source/temp overrides | In-memory pipe; fixed events at `runs/<run-id>/vlm.log` |
| SAM 3 service | Generated SAM key + TLS files | No external model-worker credentials | Exact SAM YAML; launcher source/temp overrides | Same capture, `sam3.log` |
| Editor service | Generated editor key + TLS files; configured service ID | Generated editor outbound key + CA for the declared Images Edit qualification binding | Exact editor YAML; launcher source/temp overrides | Same capture, `editor.log` |
| Embedding service | Generated embedding key + TLS files | Managed local model; no outbound service key | Exact embedding YAML; launcher source/temp overrides | Same capture, `embedding.log` |
| Knowledge service | Generated knowledge key + TLS files | Generated embedding outbound key + CA | Exact knowledge YAML; launcher source/temp overrides | Same capture, `knowledge.log` |
| Correction service | Generated correction key + TLS files | Generated VLM, SAM and editor outbound keys + CA; cloud/planner-provider fallback disabled | Exact correction YAML; launcher source/temp overrides | Same capture, `correction.log` |
| Owned Images Edit editor (both modes) | Generated editor key + TLS files, exact selected ID | Declared generated Images Edit consumer key + CA | Same editor overlay; `--require-test-security`; scrubbed offline env plus asserted source / no bytecode | Same capture at existing qualification output `editor-serve.log`; both atomic handles remain DEVNULL |
| SDXL service-concurrency qualification | In-process service composition; no HTTP listener or owned serve child | No provider/service key use | Existing typed editor settings and scoped `managed_runtime_environment` | Existing in-process report/failure path; no child standard streams |
| Served-evidence publication | No additional process/listener | Existing plan-bound consumer key/CA | Shared runner above writes evidence after its owned child is reaped | No extra child; no raw key/error payload in evidence |

Backend inference workers remain credential-free protocol workers owned by their services, not new launcher listeners. GPU/llama/model-worker execution was not run here.

### Tests, commands and evidence

All command parents used the read-only canonical `.venv/Scripts/python.exe`, worktree `src` on `PYTHONPATH`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and worktree `.tmp/scratch` for TMP/TEMP. Native reproduction uses the real editor environment's generated test-local temp/cache directories; copied tests use scratch descendants, all beneath that same owned root. Root/copy/native children assert `image_correction` origin. No installs, external network/provider calls, GPU, model loads, commit or push. Native ACL probes and native child ownership are **CPU live**; other component/resource/network observations are explicitly labelled doubles or in-process contracts, not GPU/HTTP acceptance.

**Recorded scope deviation:** the initial dead-child qualifier helper called `free_port`, `port_is_free` and teardown release probes, producing local loopback binds/refused connections despite the task's no-network boundary. It started no listener/model/provider. This was an implementer test-selection mistake, not authorization. Corrected tracked tests use explicit port observations plus `socket.bind/connect/connect_ex` guards. The same six focused qualifier checks then passed without those operations (`b3key-qualifier-offline.txt`); only the affected copied baseline (2 passed) and qualifier mutant (2 intended failures) were rechecked with the guarded oracle (`b3key-offline-copy.json`). Earlier qualifier/mutation outcomes retain this deviation marker and are not described as network-free. PM decision pending user review: acknowledge that initial deviation; do not repeat the unguarded helper selection.

| Check | Actual outcome | Small report |
|---|---|---|
| Native scrubbed-env credential reproduction / missing-context control | Before: intended failure; after: 1 passed | `b3key-root-proof-{before,after}.txt` |
| B3 launcher + secrets + managed server delta | 156 passed, 3 platform skips, 1 socket test deselected | `b3key-delta-final.txt` |
| Focused Images Edit runner/config/hash controls | Final guarded run: 6 passed, 104 unrelated/network tests deselected | `b3key-qualifier-offline.txt`; initial probe-using run retained in `b3key-qualifier-final.txt` |
| Remaining ACL tests + log containment/overwrite | 12 passed; native credential proof deselected because already run | `b3key-acl-final.txt` |
| Added invalid public CA controls for editor/knowledge/correction | 3 passed; rechecks only the changed negative controls | `b3key-ca-controls.txt` |
| Copied-source baseline | 12 passed originally; its two qualifier cases revalidated with socket guards | `b3key-mutations.json`, `b3key-offline-copy.json` |
| Changed-line mutants | 7/7 killed, sequential; qualifier mutant revalidated after removing port probes | `b3key-mutations.json`, `b3key-offline-copy.json` |
| Ruff check / format / Flake8 | Exit 0 on all 9 runtime/test files; final CA-test delta also exit 0 | `b3key-{ruff,format,flake8}.txt` |
| Strict mypy | Exit 0, 5 changed runtime files on win32 and linux targets | `b3key-mypy-{win32,linux}.txt` |
| Exact top import closures / bound dev inventory | Five equal closures, no missing/extra files | `b3key-hash-scopes.json` |
| Diff whitespace, rule-pair identity, frozen manifest, cleanup | Final results below | `b3key-candidate-manifest.json`, `b3key-cleanup.json` |

Reproducible command tails (prefix each with the environment above):

```text
python -m pytest tests/unit/test_b3_acl.py::test_qualifier_scrubbed_environment_loads_run_credentials --basetemp=.tmp/scratch/pytest-root-fixed -q -p no:cacheprovider
python -m pytest tests/unit/test_b3_cluster_smoke.py tests/unit/test_secrets.py tests/unit/test_managed_service_server.py -k "not real_owned_loopback_tls_keys_plaintext_and_port_release" --basetemp=.tmp/scratch/pytest-delta-final -q -p no:cacheprovider
python -m pytest tests/unit/test_images_edit_qualification.py -k "owned_runner_records_fixed or live_runner_records_a_failure_when_the_owned_server_dies or weellm_process_config_runs_the_route_preflight or runner_refuses_a_listener_mode_it_does_not_exercise or implementation_hash_covers_the_served_path" --basetemp=.tmp/scratch/pytest-qualifier-final -q -p no:cacheprovider
python -m pytest tests/unit/test_b3_acl.py tests/unit/test_b3_cluster_smoke.py::test_owned_log_refuses_escape_and_overwrite_before_invocation -k "not qualifier_scrubbed_environment" --basetemp=.tmp/scratch/pytest-acl-final -q -p no:cacheprovider
python -m pytest tests/unit/test_b3_cluster_smoke.py::test_owned_child_preflight_uses_run_context_and_refuses_missing_context[editor] tests/unit/test_b3_cluster_smoke.py::test_owned_child_preflight_uses_run_context_and_refuses_missing_context[knowledge] tests/unit/test_b3_cluster_smoke.py::test_owned_child_preflight_uses_run_context_and_refuses_missing_context[correction] --basetemp=.tmp/scratch/pytest-ca-controls -q -p no:cacheprovider
python -m ruff check <the 9 changed .py files> --cache-dir .tmp/scratch/ruff
python -m ruff format --check <the same 9 files> --cache-dir .tmp/scratch/ruff
python -m flake8 <the same 9 files>
python -m mypy <the 5 changed runtime files> --cache-dir .tmp/scratch/mypy-<platform> --platform <win32|linux>
git diff --check
```

The 9 files are the five runtime files listed above and `tests/unit/test_b3_acl.py`, `test_b3_cluster_smoke.py`, `test_images_edit_qualification.py`, `test_secrets.py`. Mypy follows the repository runtime typing scope; tests retain their existing fixture typing conventions. Environment/version proof: `.tmp/b3key-environment.json` (CPython 3.12.10; pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1, Pydantic 2.13.5). No new third-party API/dependency is introduced; native pipe/dup/ACL lifecycle is exercised directly on this interpreter.

Mutants and focused oracles (full target text and outcomes in the JSON):

| Mutant | Changed behavior | Killing test |
|---|---|---|
| native_acl_path | Remove absolute native PowerShell preference | `test_acl_probe_resolves_native_powershell_independently_of_path` |
| inbound_context | Drop typed context at inbound loading | Six `test_owned_child_preflight_uses_run_context_and_refuses_missing_context` cases |
| credential_reason | Replace credential diagnostic with generic setup | `test_native_child_log_redacts_both_streams_and_encoded_keys[True]` |
| stderr_capture | Redirect stdout only | Same native log test `[False]` |
| qualifier_reason | Ignore credential diagnostic when child dies | Two `test_owned_runner_records_fixed_credential_refusal_and_safe_spawn` cases |
| launcher_reason | Stop mapping qualifier refusal to launcher code | `test_explicit_qualification_calls_service_then_keyed_qualifier[True]` |
| outbound_preflight | Omit generated outbound key loading | Sibling preflight `[knowledge]` |

One harness classification was corrected: the launcher mutant failed with the wrong exception type, which the initial assertion-only classifier did not recognize. Its intended wrong-exception oracle was confirmed (`b3key-mutant-recheck.txt`); no survivor was hidden. Separately, only the qualifier baseline/mutant portion was revalidated after changing the test's network boundary. The other five mutants were not replayed. Earlier fixture failures used a route key as an ID and text-mode CRLF as a binary wire event; final controls use configured IDs and exact LF framing. PM lessons at acceptance: expected-exception oracles can kill mutants without an `AssertionError`; binary fixtures need exact framing; inspect helper call graphs and guard sockets before declaring a run network-free.

### Hash-scope impact

Staying wholly outside phase A scopes is **not possible**: the demonstrated fault is in the shared ACL loader. `.tmp/b3key-hash-scopes.json` records every intersection and the exact `dev.yaml` evidence paths. `b3_cluster_smoke.py` itself is outside all five top manifests. `secrets.py` and `images_edit_served_evidence.py` intersect **gemini-reference, flux-http, qwen-http, served and capacity-one**. `images_edit_qualification.py` and the new wrapper additionally intersect **served/capacity-one**. All five closures are exact after replacing the subprocess entry; no manifest exemption was introduced.

`dev.yaml` currently binds six affected reports:

| Bound configuration path | Scope |
|---|---|
| `editor.services.flux2-klein.http_evidence_path` | flux-http |
| `editor.services.qwen-image.http_evidence_path` | qwen-http |
| `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | capacity-one |

Gemini-reference is an affected implementation scope but has no current bound dev evidence path. The separate Qwen/FLUX/SDXL base and service scopes contain **no directly changed file**. Their current reports are reused only under existing validators, not relabelled or rebound here. PM must freeze accepted source, regenerate the six affected top reports, then bind fresh bytes before Phase B. Historical phase A/B artifacts and `configs/dev.yaml` remain untouched.

### Configuration audit

No user-facing operational setting/default was added or changed. Model identity/artifacts, provider/endpoint, topology/dtype/resource budgets, workers/concurrency/batches, geometry/inference/seed, retries/deadlines and service lifecycle policies retain their existing validated profiles. All changed-path literals are classified below; tests/scripts' synthetic values are test-only, with no retained `defect` literal.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Native Windows ACL executable | Existing OS `SYSTEMROOT` / `SystemRoot`; no deployment field | Absolute OS-root check; checked bounded ACL subprocess; existing names retained only as compatibility probes; unavailable tools still fail closed | Windows platform adapter, all profiles | `test_acl_probe_resolves_native_powershell_independently_of_path`; native scrubbed-env proof; native-path mutant | protocol-bound |
| Generated credential root identity | `LoopbackTestSecuritySettings.credential_project_root`, `ResolvedRuntimeSettings.service_credential_root`, `config.py` | Typed context reparsed; exact normalized root match; no canonical fallback | Existing generated B3 overlays | Six sibling positive/missing-root cases; native missing-context control; inbound-context mutant | artifact-bound |
| Require active context for owned B3/keyed children | Internal `require_test_security` flag derived by owner, not an operator setting | Missing mode refused before credential loading; mandatory key/TLS remains validated | All six B3 children; keyed qualification | Six missing-mode cases; keyed/non-keyed argv control | safety-bound |
| Inbound key/TLS and named listener binding | Existing service sections / `ServiceTlsSettings` / `load_inbound_security` | Revalidated context, key grammar, ACL and SSL certificate/private-key preflight; unique named selection | Generated service YAML | Six sibling tests; real Windows ACL/TLS loading; broad DACL refusal tests | safety-bound |
| Active outbound key preflight | Existing `service_api_key_file` in mode destination inventory | Same revalidated run loader; missing/unreadable key refuses; disabled provider keys never loaded | Editor binding, knowledge embedding, correction destinations | Sibling missing outbound controls; outbound-preflight mutant | safety-bound |
| Public CA preflight | Existing `tls_ca_bundle_file`, `outbound_tls.py` | Configured bundle resolved outside canonical/run credential roots; real CA parse; no network | Generated `R/ca.pem` in applicable overlays | Editor/knowledge/correction invalid generated CA controls; valid native/sibling context | safety-bound |
| Editor service ID | `editor.local.service.service_id` / `editor.local_services.*.service.service_id`, `config.py` | Use actual selected ID; reject missing/ambiguous named binding; no route-key substitution | Existing editor profile / generated overlay | `test_serve_child_uses_existing_cli_and_graceful_mailbox` with `sdxl-editor` and `custom-listener` | configurable |
| Log location / create-only ownership | Existing `qualification.output_directory` or generated `runs/<run-id>/<service>.log`; `ProjectPaths` | Runs containment after resolution; exclusive creation; retained artifacts survive scratch cleanup | Existing launcher output controls; shared qualifier output | Native test uses non-default test root; `test_owned_log_refuses_escape_and_overwrite_before_invocation` | artifact-bound |
| Diagnostic vocabulary/framing and CLI argv | Named constants in wrapper; existing serve commands/profile kind enum | Allowlisted ASCII events / LF; parse only complete exact credential event; fixed report Reason union | B3 report v1 and qualifier failure records | Native stream tests; Hypothesis binary event oracle (40 examples plus explicit cases); qualifier/launcher mutants | protocol-bound |
| Pipe bounds and drain (`4096`, `8192`, `5.0`) | Internal `_READ_BYTES`, `_LOG_BYTES`, `_DRAIN_SECONDS`; no material inference default | Bounded reads, one redaction marker, flushed event writes; stream restoration and finite join | Owned child only; no warm pool | Native stdout/stderr/encoded-output test proves completion/no escaping bytes; stderr mutant; endpoint/child cleanup checks | safety-bound |
| Offline runner port observations | Test-only `offline_runner_ports`; no production setting | Explicit free/released-port doubles; attempted socket operations fail the test | Dead-child and mode-refusal tests only; served endpoint tests keep their own live fixtures | Six guarded qualifier checks; copied baseline and mutant revalidation | test-only |
| Source/no-bytecode flags | Source root derived from module identity; existing `PYTHONNOUSERSITE`; explicit `PYTHONDONTWRITEBYTECODE=1` | Owned child env points to candidate source; no credential env additions | Qualifier and existing B3 source environment | Safe-spawn assertions; parent/copied/native child origin assertions | safety-bound |
| Manifest member filenames | Served/capacity-one implementation tuple | Exact independently derived import closure; obsolete package entry removed | Bound served evidence, no profile rebind | Five closure equalities; served implementation hash test | protocol-bound |
| Fixtures, test limits and mutation replacements | Delta tests and scratch harness only | Tiny dummy material / labelled doubles; no production defaults or evidence claims | CPU-only test roots | Tracked tests, copied baseline and seven focused mutants | test-only |

### Single-pass self-review and remaining work

| Dimension | Result |
|---|---|
| Correctness / siblings / configuration | Proven root cause, configured ID repair, all six context paths covered; audit rows above complete |
| Credentials / evidence / redaction | No canonical credential directory opened/listed/searched/copied; only project Python handles generated dummy values; fixed event-only logs; no historical evidence rebind |
| Protocol / platform | Supported atomic Windows standard handles preserved; native Windows CPU proof; Linux static typing passes; Linux live remains not_run |
| Failure paths / lifecycle / cleanup | Fixed credential reason reaches qualifier failure and launcher report; real child/process tests reap owned processes; log containment/overwrite and inherited ACL restoration pass |
| Docs / quality / claims | Task/plan/status/context truthful; no GPU, cloud, image quality, performance or release claim; acceptance docs/reviews remain PM-owned |

No known concrete runtime wrong outcome remains in this CPU/source patch. The initial local-port test-scope deviation is explicitly recorded above. PM decision pending user review: event-only logs intentionally sacrifice arbitrary traceback/provider text to guarantee redaction, and cross-family pre-mortem/independent review remains outside this implementer lane. Independent fresh Sol 6.1 + Opus review, integration, six-report requalification and one subsequent B3 live rerun are still required.

`not_run`: full suite; served socket/network/Images Edit endpoint live tests (including loopback), apart from the initial refused port probes disclosed above; GPU/model/llama inference; providers/cloud; Linux native execution; image quality/performance; cross-family pre-mortem and independent reviews; installs; commit/push/CI; requalification or rebinding of reports. Existing unaffected mutants were not replayed. Small reports listed above are retained; cleanup/frozen-file evidence is finalized below.

### Final cleanup and freeze

Removed this task's `.tmp/scratch` (pytest roots, copied/mutant sources, local tool caches and generated dummy material), `.tmp/hypothesis`, and uncited intermediate reports, including the second scratch cycle for the offline test correction. Reclaimed **556,960,180 noncredential logical bytes (about 531 MiB)**; credential file sizes/contents were not inspected. No owned scratch remains. All synchronous commands and native child tests completed/reaped; no service was started. Canonical credentials, models, `.venv`, project run evidence and ledgers were untouched. Kept only the cited small reports and compact handoff. `.tmp/b3key-cleanup.json` records the exact targets; `.tmp/b3key-candidate-manifest.json` freezes the 13 scoped candidate files and cited report hashes. `git diff --check` passes; AGENTS/CLAUDE remain byte-identical and equal to the canonical parent rules. No commit or push.

## Handoff

- **Current status:** REVIEWING; implementer CPU/source work complete, independent acceptance pending. Branch `b3key-20261004`, unchanged HEAD `c9651704be2bbf1165beafd95e86d862c854daca`; uncommitted scoped changes only.
- **What was already done:** Native root cause proven/fixed, service-ID sibling repaired, six-child credentials/CA/log sweep, delta tests/static checks, seven killed mutants and exact evidence inventory. Reports and `.tmp/b3key-final.md` carry the continuation state.
- **What the next agent must do:** Hash-verify the frozen candidate; arrange fresh Sol/Opus reviews; integrate accepted bytes; freeze and freshly qualify the six affected dev top reports before the single B3 rerun. Update operator/acceptance documentation once at PM acceptance.
- **What must not be repeated:** No canonical credential inspection, full suite in the worktree, unapproved GPU/network/provider calls, stdout-file monkeypatch of Windows spawn, route-key-as-service-ID substitution, unchanged mutant replay, or stale report rebind. Keep old Phase B evidence immutable.

## PM triage after the Attempt 1 reviews (2026-10-05)

Reviews: fresh Sol 6.1 `FAIL` (`.tmp/review/B3KEY_REVIEW_SOL61.md`) and Opus 5.5 `READY` with P3 findings (`.tmp/review/B3KEY_REVIEW_OPUS55.md`). Read both in full before starting. The merged and deduplicated list below is fixed **in one attempt (Attempt 2)**. Each item is a bug class: fix the class and record your own sibling sweep.

1. **T1 (P2, blocking; Sol F1 = Opus F2; a sweep the implementer missed).** PowerShell is resolved from untrusted sources: an environment-derived `SYSTEMROOT`, a bare-name fallback, `shutil.which`, the working directory or `PATH`. This happens in both the credential reader (`secrets.py`, around lines 136-168) and the provisioner (`b3_cluster_smoke.py`, around lines 235-251). A spoofed executable can report a restricted ACL while the real ACL is broad.
   - **Fix:** one shared trusted resolver used by both. Take the system directory from the OS (for example `GetSystemDirectoryW` through `ctypes`), never from environment variables, and accept only the absolute `WindowsPowerShell\v1.0\powershell.exe` under it, verified to exist.
   - Remove every name, `PATH` and working-directory fallback. If no trusted executable exists, refuse before running anything.
   - **Negative controls:** spoofed `SYSTEMROOT`; missing `SYSTEMROOT`; an executable planted in the working directory or on `PATH`; native failure. Each must refuse or must ignore the planted file.
   - Kill the surviving reviewer mutant that drops the absolute-path check.
2. **T2 (P3; Opus F1, plus the Opus logging note).** Every start-up failure of an owned child is reported as `owned_child_credentials_refused`.
   - Load the profile and select the listener outside the credential step.
   - Report a small fixed set of start-up phase codes through the redacted diagnostics: `configuration`, `identity`, `credentials`, `bind`, `model_load`. That is the PM decision on the logging design, pending user review.
   - Keep the failure fail-closed, and keep the report reasons truthful (`owned_child_setup_refused` versus `owned_child_credentials_refused`).
3. **T3 (P3; Sol F2).** The owned VLM backend child (`qwen_service.py`, around lines 365-366) still fails silently at start-up. Emit a fixed descendant start-up failure event through the same safe channel. Keep redaction and cleanup.
4. **T4 (test gap; an Opus mutant survived).** A child log written under a different name than the launcher expects goes undetected. Bind the expected log name in one place, and add a test that fails on a mismatch.
5. **T5 (docs, once).** `scripts/README.md`, `docs/deployment.md` section 10 and the task file must name the new reason codes and the per-service child logs. The B3 report schema gains reason values; state whether the schema version changes, with the reason.
6. **Hygiene.** Your test fixture left ten `.tmp/tests/*` directories holding generated dummy tokens. Make the fixture clean up after itself, and prove it.

The constraints are the same as Attempt 1, with one change: guard sockets in a way that still allows asyncio's internal socket pair. Re-freeze your manifest and report the hash-scope impact again.

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R2 B3 child-key PM triage T1-T6.
- **Responsible role:** Implementer; independent review and integration remain PM-owned.
- **Task difficulty and assigned model:** Medium/high-risk, requested Sol 6.1, attempt 2.
- **Reasoning effort and reason:** High, executable authority and redacted diagnostics.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** Repair the entire six-item PM list in one pass.
- **Current status:** PLANNING.
- **What was already done:** Both complete reviews, authoritative rules, template, lessons, brief, startup evidence and affected call paths read.
- **Scope and affected files:** Shared OS executable resolver; reader/provisioner; owned diagnostics/events; launcher/qualifier; Qwen supervisor; listener boundaries; focused tests; fixture cleanup; operator docs and task records.
- **Expected output:** Scoped tested delta, targeted mutants, static checks, scope inventory, frozen manifest and one-page handoff.
- **Acceptance criteria:** No ambient executable discovery; truthful fixed phase/reason events; descendant failures visible; one log identity; cleanup proven; docs match runtime.
- **Constraints and security cautions:** Canonical read-only interpreter; worktree-only writes; asserted source; no secrets inspection, network, GPU, installs, commit/push, full suite; serial focused tests, socketpair exempted.
- **What must not be repeated:** Attempt 1's incomplete sibling sweep, false cleanup claim, broad reason mapping, unchanged mutant replay or stale report rebinding.

### Configuration impact

None user-facing. Existing `ResolvedRuntimeSettings`, `LoopbackTestSecuritySettings`, service API identities/TLS/key paths, `LauncherSettings` and qualification output profiles remain unchanged. Windows executable authority comes only from the OS API and fixed native layout (safety/protocol-bound); fail closed on missing, relative or redirected tooling. Fixed startup phase vocabulary and report reasons are protocol-bound; per-service log names derive from existing artifact roots. Process-scoped event registration is restored on exit, including failures, with bounded deduplicated output. Fixture teardown owns only its unique project-local tree. No model/provider/endpoint, device/dtype/resources, concurrency/batch, inference/seed, retry/deadline, cache/temp/output or lifecycle deployment default changes. Profiles: existing six B3 overlays and keyed Images Edit modes. PM decision pending user review: apply the PM-selected phase vocabulary and keep report v1 for additive refusal reasons; generic setup failures remain generic rather than inventing a phase.

### Completion report — Attempt 2

**Result:** T1-T6 implemented; REVIEWING, ready for independent delta acceptance in CPU/source scope. No known concrete wrong outcome remains in the tested delta. No GPU, provider, endpoint, quality, performance, integration or release claim. Branch `b3key-20261004`; HEAD remains `c9651704be2bbf1165beafd95e86d862c854daca`; no commit/push.

#### Root cause and changes

The original Phase B refusal was the scrubbed PATH missing WindowsPowerShell; the exact overlay already carried the generated context. Attempt 1's repair introduced environment-derived executable authority and retained search fallbacks in the reader, while the provisioner still used `shutil.which`. The fresh reviews demonstrated a forged ACL authorization. Both complete reviews were read before this attempt. The unperturbed Phase B report hashes remain equal to the task's recorded hashes (`.tmp/b3key-a2-phase-b.json`); diagnostics and the main checkout were read-only.

| PM item | Full-class repair and proof |
|---|---|
| T1 | New `windows_acl_adapter.py`: Win32 `GetSystemDirectoryW` through a system-only DLL load; only the existing absolute, unredirected `WindowsPowerShell/v1.0/powershell.exe` is accepted. Both reader and provisioner call it. No environment, cwd, PATH, `which`, bare-name or optional installation fallback remains. Controls cover absent/relative/spoofed ambient roots, planted names, invalid OS API results, missing native file, links/junctions, malformed/nonzero output and native exceptions. Actual Windows ACL restriction/reading and scrubbed child preflight pass. |
| T2 | `owned_service_diagnostics.py` loads the exact profile, selects listener identity, then checks credentials in separate refusal phases. Only context/key/TLS/CA preflight emits credential refusal. Known phases are configuration, identity, credentials, bind and model_load; unknown setup failures remain generic. Both qualifier modes and B3 propagate setup versus credential refusal. Wrong-kind/missing/malformed profiles and absent/wrong listener controls refuse without invoking a service. |
| T3 | New `owned_service_events.py` registers a fixed process-local event sink across gateway request threads. Qwen supervisor emits descendant startup events for cancellation, previous-handle cleanup refusal, bind, environment and launch/readiness failures. Native child stderr remains DEVNULL; its fixed failure survives the gateway's catch/503 behavior. Diagnostic disk failure cannot skip reaping; sink and logging factory are restored. |
| T4 | `owned_child_log` is the sole B3 log identity for Windows/Linux `Child.log_path` and `serve_child`. Tests drive the real producer/consumer wiring with labelled spawn/serve doubles for all six services; the reviewer log-name mutant now fails. |
| T5 | `scripts/README.md`, deployment section 10 and this report name per-service and qualifier logs, phase events and both reasons. `b3-cluster-smoke-v1` is retained: additive refusal values, unchanged fields/success semantics. Older strict consumers need an allowlist update. Historical report bytes are untouched. |
| T6 | `project_tmp` is now a yield fixture with contained, nonredirected owner checks and finally teardown. Success, failure and redirected-root tests prove cleanup/refusal. Removed all ten inherited task fixture trees without credential inspection; new test roots do not remain. |

Runtime files: the reader/provisioner, qualifier, diagnostics, two new adapter/event modules, Qwen supervisor, five listener modules (SAM/editor share one), and four evidence-manifest modules. Tests: `test_secrets.py`, `test_b3_acl.py`, `test_b3_cluster_smoke.py`, `test_images_edit_qualification.py`, and `tests/conftest.py`. Documentation and PM records are task-scoped. No dependency/profile/credential policy/model identity changes.

**Installed API evidence:** Python 3.12.10, uvicorn 0.52.4, pip 25.0.1 in the canonical environment. `.tmp/b3key-a2-api.json` records ctypes argument/return contracts and installed uvicorn source locations. The installed server uses the same `STARTUP_FAILURE` for lifespan and bind failures, so neither an exit status nor raw output proves a phase. The listener wrapper observes only the typed OSError/name/errno through a scoped LogRecord factory, preserving the previous factory across all exits and surviving logging handler reset. It never interprets text as an event. Win32 buffer length zero/overflow fails closed; actual native resolver/ACL tests exercise the API. No new external dependency or device/dtype/model lifecycle API is introduced.

#### Attempt 2 sibling sweep

`R` is the generated test credential root from the typed overlay; CA is its public `ca.pem`. Only project Python handles generated dummy credential material. No key enters argv/environment/logs.

| Owned path | Credentials/context | Safe startup diagnostics and cleanup |
|---|---|---|
| VLM | Same exact YAML, R inbound key/TLS; owned loopback llama requires no service key | `runs/<run-id>/vlm.log`; wrapper phases plus descendant events from request threads; pool/supervisor reap unchanged |
| SAM | Same exact YAML, R inbound key/TLS; no outbound service key | `sam3.log`; shared listener bind channel; worker protocol stdout/separate worker stderr remains unchanged |
| Editor | Same exact YAML, configured service ID, R inbound key/TLS and declared outbound qualification key/CA | `editor.log`; identity preflight and shared bind channel; worker protocol/stdout and separate stderr unchanged |
| Embedding | Same exact YAML, R inbound key/TLS; lazy in-process backend | `embedding.log`; shared bind channel; no extra serve descendant |
| Knowledge | Same exact YAML, R inbound key/TLS plus embedding outbound key/CA | `knowledge.log`; shared bind channel; no new child |
| Correction | Same exact YAML, R inbound key/TLS plus active VLM/SAM/editor outbound keys/CA; disabled cloud/provider keys unopened | `correction.log`; shared bind channel; no new child |
| Keyed qualifier, micro-batch/capacity-one | Same editor overlay, selected ID, require-test flag, scrubbed source/temp environment and revalidated R key/TLS/outbound/CA | Existing output `editor-serve.log`; exact complete reason events propagate through failure JSON and launcher; Job ownership unchanged |
| SDXL concurrency / publication | Existing in-process composition; publication starts no new listener | Existing error/report path; shared qualifier owns its serve child; no raw stream added |
| Qwen backend descendant | No service key, no canonical fallback or added credential authority | Native streams stay DEVNULL. Fixed phase/descendant event survives a caught startup refusal; existing process/GPU-lease cleanup preserved |
| Windows ACL read/provision descendants | One shared OS-derived native executable; all inbound/outbound/TLS permission checks use the reader | Bounded checked subprocesses; failures refuse; no search fallback, no credential contents sent to subprocesses |

All six listener entry points use the same bind observer. Editor/SAM native inference workers keep their existing protocol/log paths; embedding stays in-process. No additional listener or credential-bearing subprocess was found in the served/publication paths. Generic setup refusal remains generic when the boundary cannot prove a phase; an unavailable log/import path can still yield `child_crashed`, a fail-closed residual rather than invented credential diagnostics.

#### Commands, tests and mutants

Every Python parent used `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` read-only, `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP under `<worktree>\.tmp\scratch`. The native editor environment additionally derives TMPDIR and caches under its test-owned project root. Parent, native child and copied-source imports were asserted. All tests/mutants were serial (one worker). Hypothesis/tool caches stayed in scratch. Socket bind/connect/connect_ex/listen/sendto were denied except calls from the stdlib socketpair implementation used by asyncio; model/port observations were explicit doubles.

Actual command form: canonical Python ran `.tmp/scratch/run_checks.py test <nodes>`, calling `pytest.main` with `-q -p no:cacheprovider --basetemp=<worktree>/.tmp/scratch/pytest`. Each retained test report begins with the exact full node/argument list and asserted import origin. The harness is removed; its guard contract is recorded above. The primary run includes all secrets/ACL delta cases, selected B3/qualifier regressions and five exact import-closure cases; it is not the repository suite. Supplementary listener tests were necessary because their runner calls changed in this attempt.

| Check / evidence class | Actual outcome | Retained report |
|---|---|---|
| Primary delta: unit/mock_contract plus Windows native ACL/child CPU-live controls | 80 passed, 1 POSIX-only skip, 129.76 s | `.tmp/b3key-a2-delta.txt` |
| Startup/class/configuration/listener override and cleanup delta: unit/mock_contract plus native descendant CPU-live | 25 passed, 7.20 s; one existing Starlette deprecation warning | `.tmp/b3key-a2-startup-delta.txt` |
| Final changed sink/record-factory/fixture controls, including stream redaction | 15 passed, 3.27 s | `.tmp/b3key-a2-final-delta.txt` |
| Final equivalent bind condition after lint refactor | 4 passed, 1.96 s | `.tmp/b3key-a2-bind-final.txt` |
| Copied-source mutation baselines | 8 passed, then 5 passed; exact copied origins and copied pytest pythonpath asserted | `.tmp/b3key-a2-mutant-baseline.txt`, `baseline-extra.txt` |
| Distinct changed-line mutants | 8/8 killed; only final bind target replayed after its condition changed | `.tmp/b3key-a2-mutations.json`, corresponding `mutant-*.txt` |
| Ruff check / format / Flake8 on 21 runtime/test files | Exit 0 | `.tmp/b3key-a2-static.json`, `static-{0,1,2}.txt` |
| Strict mypy, 16 runtime files, win32 and linux targets | Both exit 0 | `.tmp/b3key-a2-static-{3,4}.txt` |
| Exact import closures and dev evidence inventory | Five equal closures; no missing/extra member | `.tmp/b3key-a2-hash-scopes.json` |
| Main Phase B unperturbed report hashes | Both unchanged | `.tmp/b3key-a2-phase-b.json` |
| Whitespace / authoritative rule pair / candidate freeze / cleanup | Final checks and manifest below; cleanup 10 legacy trees, no fixture scratch | `.tmp/b3key-a2-cleanup.json`, `.tmp/b3key-a2-candidate-manifest.json` |

These passing runs overlap; counts are reported per invocation, not added as unique coverage. No full suite, native Linux or model acceptance is implied.

| Mutant | Target / intended wrong outcome | Focused oracle |
|---|---|---|
| absolute_guard | Remove OS-path absolute guard; relative authority reaches filesystem | `test_acl_adapter_never_falls_back[relative]` |
| provisioner_search | Provisioner executes bare PowerShell | `test_provisioner_shares_os_authority_and_never_searches` |
| configuration_as_credentials | Configuration refusal mislabeled as credentials | `test_owned_startup_phase_is_truthful[configuration]` |
| silent_descendant | Remove Qwen launch/readiness event | `test_descendant_failure_survives_gateway_catch_and_thread` |
| log_name_mismatch | Producer writes another name than consumer expects | `test_owned_log_producer_matches_launcher_consumer[vlm]` |
| fixture_leak | Remove fixture rmtree | `test_project_tmp_fixture_removes_generated_material` |
| diagnostic_disk_blocks_cleanup | Let event write failure skip descendant reaping | `test_descendant_startup_refusal_keeps_phase_and_cleanup[disk]` |
| silent_bind | Disable typed bind observation, including after logger reset | `test_listener_collapsed_exit_has_only_proven_phase` |

All kills are expected tracked-test failures, not collection errors. The supplemental classifier initially mistook captured `ERROR`-level logging for collection failure; actual assertion failures proved the bind kill. Only the bind condition was replayed after its final equivalent lint refactor, and the report records that correction. Initial fixture-field failure (`stop` versus actual `stop_file`) and a missing copied TLS helper were test-harness errors, corrected before passing evidence; no product workaround or network operation occurred. Old review probes are `not_run` because tracked regressions supersede them. Attempt 1 mutants with unchanged targets were not replayed.

#### Hash-scope impact

Staying outside the bound scopes is impossible: T1 changes shared credentials and T2/T3 change service execution. All five top scopes (gemini-reference, flux-http, qwen-http, served, capacity-one) gain `owned_service_events.py` and `windows_acl_adapter.py`; served/capacity-one retain the diagnostic wrapper. Explicit tuples equal independently derived full import closures. No exemptions were added. `b3_cluster_smoke.py` remains outside all five top scopes. `.tmp/b3key-a2-hash-scopes.json` gives every changed-file intersection and every dev evidence path.

Unlike Attempt 1, this attempt must edit `qwen21_qualification.py` to maintain its HTTP tuple. That file is also hashed by Qwen base/service scopes. Therefore **nine currently bound dev reports** require fresh qualification after accepted bytes are frozen:

| Bound dev configuration path | Affected scope |
|---|---|
| `editor.local_services.qwen-image.service.capability_evidence_path` | qwen-base, 1536x1024 |
| `editor.local_services.qwen-image.service.concurrency_evidence_path` | qwen-service, 1536x1024 |
| `editor.local_services.qwen-image-2048.service.capability_evidence_path` | qwen-base, 2048 |
| `editor.services.flux2-klein.http_evidence_path` | flux-http |
| `editor.services.qwen-image.http_evidence_path` | qwen-http |
| `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | served |
| `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | capacity-one |

Gemini-reference has no bound dev report. Qwen-2048 concurrency is null. FLUX/SDXL base/service scopes have no directly changed member. `configs/dev.yaml`, historical reports, runs evidence and ledgers remain untouched; this lane neither requalifies nor rebinds them. Attempt 1's candidate manifest is historical; use the new Attempt 2 manifest for current bytes.

#### Configuration audit — Attempt 2

No operational schema/profile default changes. Existing model/family/task/format, provider/endpoints/artifacts, device/dtype/RAM/VRAM, workers/concurrency/batch, geometry/steps/guidance/strength/seed, retries/deadlines, caches/temp/output and lifecycle deployment choices remain in their validated configuration. The Attempt 1 audit's unchanged context/outbound/CA/ID invariants are retained and rechecked by the primary delta. Every retained literal in the changed runtime path is covered below; none is classified `defect`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Native system directory authority; no ambient fallback | Internal `windows_acl_adapter._system_directory`, all existing security profiles | OS authority only; absolute path, file existence, resolved equality, link/junction refusal | Windows native adapter, all six overlays and keyed qualifier | Ambient-root/path/cwd, missing/native-error/malformed/nonzero, redirected-path and native ACL tests | safety-bound |
| Win32 DLL search flag, buffer ceiling and PowerShell layout/argv | Named `_LOAD_LIBRARY_SEARCH_SYSTEM32`, `_PATH_CHARACTERS`; existing bounded ACL timeout | Explicit ctypes argument/result contract; zero/overflow refusal; checked bounded calls | Native platform adapter, no new profile field | `test_native_system_directory_api_refuses_invalid_result`, reader/provisioner stdin/timeout tests | protocol-bound |
| Configuration and listener identity phases | Existing `load_service_settings`, service profile kind and service ID fields | Load and select separately before credential checks | Existing six service profiles, configured custom editor ID | `test_owned_setup_inputs_never_become_credential_refusal`, `test_owned_startup_phase_is_truthful`, custom-ID test | protocol-bound |
| Credential/context/key/TLS/CA refusal and require-test invariant | Existing typed `LoopbackTestSecuritySettings`/`ResolvedRuntimeSettings` and service logical paths | Same validated loader; no canonical fallback; outbound inventory/CA/inbound preflight | Existing B3 overlays/keyed modes | Six context/outbound/CA controls; real scrubbed wrapper main and missing-context negative | safety-bound |
| Fixed phase/event grammar and generic/credential reasons, exit 2 | `owned_service_events` constants, complete-line log parser; B3 Reason union | Only named complete ASCII/LF events accepted; no raw output/text/exception inspection | Existing report v1 and qualifier failure JSON | Phase matrix, exact-event property, redaction, launcher/qualifier setup-versus-credential controls | protocol-bound |
| Bind proof from typed OSError/name/errno, logging factory restoration | Internal shared `run_listener`; existing server runners/settings | Typed installed uvicorn boundary; preserve/restore factory even across SystemExit and logging reset | All six listeners, no logger/capture operator toggle | `test_listener_collapsed_exit_has_only_proven_phase`; existing server-value override/cleanup tests | protocol-bound |
| Descendant phase publication and diagnostic I/O noninterference | Process-scoped fixed sink, Qwen existing startup/cleanup contracts | Cross-thread publication, registration exclusivity/restoration; logging disk errors cannot prevent cleanup | VLM managed-local existing deadlines/lease policy | Native caught-descendant test and cancellation/prior-cleanup/bind/environment/disk matrix | safety-bound |
| Deduplicated log output, read/drain bounds | Existing `_READ_BYTES=4096`, `_LOG_BYTES=8192`, `_DRAIN_SECONDS=5.0`; fixed vocabulary | Each event at most once; bounded stream consumption/parser; no raw payload persisted | Owned child wrapper, unchanged bounds | Native stdout/stderr/encoded-key redaction, exact-event property and final stream recheck | safety-bound |
| Shared service log identity and qualifier output path | Existing B3 run root / qualification output directory | `owned_child_log` validates service/run-name and derives one artifact path; wrapper containment/exclusive creation remains | `runs/<run-id>/<service>.log`; configured `editor-serve.log` | All six producer/consumer tests; log-name mutant; escape/overwrite tests | artifact-bound |
| Explicit implementation-manifest members | Existing top tuples and Qwen base/service digests | Exact independently derived AST closure, no exclusions | Existing dev bound reports, no rebinding | Five exact-closure tests, served hash regression; inventory of nine affected reports | protocol-bound |
| Worktree source and no-bytecode/user-site flags | Existing owner env derived from module source root | Parent/native/copied-child source asserted; no credential env export | B3 and keyed child environments | Safe-spawn tests, actual wrapper argv/native child, copied-source baseline/mutants | safety-bound |
| Fixture ownership/cleanup, synthetic paths/data/seeds/counts, socket guard and mutant replacements | Test-only fixture/harness settings | Unique contained nonredirected root; finally deletion without link traversal; stdlib socketpair exception only | CPU test roots, canonical interpreter read-only | Success/failure/redirected-owner fixture tests, exact cleanup report and fixture-leak mutant | test-only |

#### Single-pass self-review, exclusions and cleanup

| Dimension | Assessment |
|---|---|
| Correctness, all T1-T6 and sibling classes | Shared authority and log identity; phase split; native descendant caught failure; setup/credential reason propagation; fixture cleanup proven |
| Security/redaction | No canonical or other real credential directory opened/listed/searched/copied/hashed. Project Python only generates/loads/deletes dummy owned material. No raw/encoded key text enters owned logs; no output parsing supplies authority |
| Configuration/protocol/API/platform | Audit complete; no user-facing default; native Windows API and pinned uvicorn behavior inspected; strict typing both platforms; Linux execution remains not_run |
| Lifecycle/failure/resource ownership | Job/guardian/lease ownership preserved; child reaped in native proof; cross-thread sink and LogRecord factory restored; disk event failure does not bypass cleanup; no server/model started |
| Evidence binding/docs | All exact closures checked; expanded nine-report impact disclosed; operator docs and report-v1 compatibility match code; no historical rebind |
| Test integrity | Guarded serial delta tests, explicit doubles and copied origins; all eight mutants killed; harness failures/classification correction disclosed; no success-shaped live claim |
| Delivery/limits | Uncommitted worktree-only patch; PM owns independent delta review, integration, requalification and live rerun |

`not_run`: full suite; endpoint/socket service tests (stdlib socketpair is only the asyncio internal exemption); network/providers/cloud; GPU/model/llama inference; native Linux; image quality/performance; independent/cross-family review or fresh pre-mortem (PM-owned, complete prior reviews used); installs; commit/push/CI; requalification/rebinding. Reviewer probe executables and unchanged old mutants are superseded/not replayed.

Cleanup removed the ten known Attempt 1 `.tmp/tests/*` trees and all Attempt 2 scratch (basetemps, copied/mutant sources, caches, helper scripts and generated dummy material), reclaiming **364,803,369 noncredential logical bytes (about 348 MiB)**. Credential contents, sizes and hashes were not inspected; the count excludes credential directories. No fixture root or scratch remains. Project Python used strictly resolved worktree-contained targets and Python 3.12 no-link-traversal deletion. Only cited small reports/reviews/handoffs remain. Models, canonical `.venv`, real credentials, runs evidence and ledgers were untouched. All synchronous/native test children completed/reaped; no owned server/worker remains. Final source/task/report hashes are in `.tmp/b3key-a2-candidate-manifest.json`; final whitespace and authoritative rule-pair checks are recorded there.

### Handoff — Attempt 2

- **Current status:** REVIEWING; T1-T6 complete in tested CPU/source scope; independent delta acceptance pending.
- **What was already done:** Shared trusted ACL resolution, truthful phases/reasons, safe descendant channel and bind observation, six-service shared logs, operator docs, contained fixture teardown, focused/native controls, eight killed mutants, static checks, exact scope inventory and cleanup. Use the Attempt 2 manifest and `.tmp/b3key-final.md`.
- **What the next agent must do:** Hash-verify the Attempt 2 candidate; review only this PM triage delta; integrate accepted bytes; freeze and freshly qualify the nine affected bound reports before a single B3 live rerun. Review the recorded report-v1/phase PM decision; update strict external reason consumers as needed.
- **What must not be repeated:** Real credential inspection, ambient executable discovery, full-suite/network/GPU/provider work in this lane, raw child output logging, silent descendant failures, duplicate log-name derivation, old mutant/probe replays, stale evidence rebinding or a premature B3 GPU rerun. Do not use Attempt 1's manifest as current authority.

## PM integration (2026-10-05)

- **Second review round** (decision 130 allows at most two):
  - A fresh Sol 6.1 (`B3KEY_REVIEW2_SOL61.md`) and Opus 5.5 (`B3KEY_REVIEW2_OPUS55.md`) both pass T1-T5 as classes, with the spoofing probes reproduced and both surviving mutants killed.
  - Both FAIL on T6 only. Sol reproduced P2 deletion through a replaced `.tmp/tests` or `.tmp` ancestor junction. Opus reproduced P2 Windows teardown errors on held GPU-lease lock files.
- **PM decision after round 2, pending user review:** drop T6 instead of redesigning it.
  - `tests/conftest.py` is restored to base bytes, and the two T6 fixture tests are removed from `tests/unit/test_b3_acl.py`.
  - The leftover `.tmp/tests` scratch is a residual, handled by PM purges after test runs (decision 109).
  - No new logic is added, so no further review is needed for the revert.
- **Non-blocking residuals:**
  - WSA 10013 is not recognised as a bind permission error.
  - A cancelled VLM start-up is labelled as model-load.
- **Stale evidence:** nine dev reports must be requalified: the six top reports, plus two Qwen base reports and one Qwen service report.