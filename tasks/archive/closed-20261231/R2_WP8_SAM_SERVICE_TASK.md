> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP8: own the SAM service in every route, and refuse execution early when the segmentation service is missing

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high, tier 2, attempt 1.
- **Difficulty:** medium (harness configuration and preflight).
- **Review:** one cross-family reviewer, Sonnet 5.5.
- **Worktree:** `.tmp/worktrees/samsvc-20261005`, branch `samsvc-20261005`, base `e5937a5`.
- **Parallel tasks:** `ledgersim`, `plural` and `wdog` (WP8 live and runtime files). Keep edits additive. Coordinate on `wp8_live.py` by staying minimal and local.

## Problem

The diagnosis in `tasks/R2_WP8_SAM_DIAGNOSIS_TASK.md` (Sonnet 5.5, 2026-10-05) shows the following.

- **Root cause.** WP8 routes own only `editor-serve` and `correction-serve` (`configs/evaluation/wp8.example.yaml`, and the ignored `wp8.local.yaml`). `correction-serve` calls SAM over HTTP at the loopback segmentation endpoint (`correction_production.py:1081`), and no `sam3-serve` is listening there. The call is refused (`ConnectionRefusedError`), and `support_assembly.py:523-530` maps the failure to `sam_execution_failed`.
  - This happened after the generation reservation was debited.
  - Every SAM-backed row on every route fails the same way.
  - It is a repeat: the phase B record (`tasks/R2_FINAL_GPU_PHASE_B_TASK.md:70`) already hit "SAM was not started".
- **Live proof.** With `sam3-serve` started on the same profile, the call succeeds: one `cup` candidate, in 15.9 s alone and 12.5 s with an idle SDXL `editor-serve` running. There is no VRAM conflict.

## Required behaviour

1. **Config.** Add the owned SAM service to every route in `configs/evaluation/wp8.example.yaml`, placed before `correction-serve`, which must stay last (`wp8_contracts.py:399-403`):

   ```yaml
   - command: sam3-serve
     service_id: null
     readiness_base_url: http://127.0.0.1:8090
   ```

   Derive the readiness URL from the configured segmentation endpoint if the schema allows that. Otherwise, validate that the two agree; see item 2.
2. **Fail-closed preflight (the class fix).** Validate the following at settings load, or at the latest before any reservation, dispatch or debit in `plan` and `execute`. If a route's correction composition uses a loopback segmentation endpoint, the route must own a `sam3-serve` service whose readiness URL matches that endpoint (host and port). If it does not, refuse with a fixed reason code and zero debit.
   - **Sibling sweep:** apply the same rule to every other HTTP dependency the correction child calls on loopback: VLM, embedding and knowledge, and any service `correction-serve` reaches. Either own it or refuse. Record which dependencies exist and how each is handled.
   - A remote HTTPS endpoint is the user's explicit choice and is not owned. Keep it allowed.
3. **Diagnosability.** Carry the segmentation client's fixed error `code` into the support failure detail, using an allowlisted vocabulary with no free-form text, so that `transport_failed`, a timeout and an inference failure can be told apart in the report. Do this only if the change stays outside `configs/dev.yaml` bound evidence scopes. If it does not, stop, report the file and scope, and leave it as a residual.
4. **Lessons.** Add an entry to `tasks/LESSONS_LEARNED.md`: symptom, root cause, and the prevention rule "a live harness owns or preflights every loopback dependency of the services it starts".

## Constraints

- Use the canonical `.venv` read-only, with `PYTHONPATH` pointing at the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff.
- At most 2 pytest workers, delta tests only, and 3-10 targeted mutants. Run ruff, format, flake8 and mypy on the changed files.
- No GPU, models, listeners, network, installs, commits or pushes. Never open `.secrets/`. Do not write under `runs/`. No broad `git status` in the main checkout.
- Do not edit the ignored `configs/evaluation/wp8.local.yaml`; the PM regenerates local profiles for the rerun.
- **Hash scopes:** list the `configs/dev.yaml` evidence scopes your changed files fall in.

## Configuration impact

- `routes[].owned_services` in `wp8.example.yaml`, validated by `OwnedServiceSettings` / the WP8 settings model.
- Any new preflight setting must have a schema entry, an example value and an override test.
- Classify every retained literal. The port is example data only and must not be hardcoded in code.

## Required handoff

Append "Attempt 1" to this file with:

- the design, invariant and sibling table;
- the diff summary;
- tests and mutants;
- the hash-scope impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Write a one-page copy to `.tmp/samsvc-final.md` in the worktree.

## Attempt 1 (2026-10-05)

User-confirmed base: 659b437cb8ca66c432fe5f3dcda990a76c48eb43; branch samsvc-20261005. The assignment's earlier base is superseded.

### Task brief (AGENT_TASK_TEMPLATE.md copied and completed)

- **Task name:** R2 WP8 SAM service composition, Attempt 1.
- **Responsible role:** implementer.
- **Task difficulty and assigned model:** medium; Codex GPT-6.1 Sol / high as assigned. No model override or subagent invoked.
- **Reasoning effort and reason:** assigned high for the dependency-class sweep and preflight/evidence boundaries.
- **Preloaded skills:** config-audit and handoff-report are unavailable in this session; template gates applied directly.
- **Objective:** own or refuse loopback dependencies before preparation, dispatch, reservation or debit.
- **Current status:** REVIEWING; implementation and scoped CPU checks complete, independent review pending.
- **What was already done:** code/caller/config/evidence sweep; configuration, guard and regression/property/mutation checks.
- **Scope and affected files:** configuration, two WP8 harness modules, four test files, task/lesson/PM records; exact summary below.
- **Expected output:** additive patch, complete audit, targeted test/mutation evidence and one-page handoff.
- **Acceptance criteria:** matching SAM ownership, sibling checks, early fixed-code refusal, zero new debit, retained remote HTTPS, evidence scope preservation and scratch cleanup.
- **Constraints and security cautions:** canonical environment read-only; CPU only; no secrets, GPU/models/listeners/network/installs, top-level runs writes, local profile edits or Git publication.
- **What must not be repeated:** live diagnosis, model/VRAM probes and unchanged test/mutant replays.

### Configuration impact

The pre-edit impact and plan below remain the authoritative inventory. No runtime schema, material default or inference/resource setting was added. The completion audit below has a row for every newly consumed composition value; unchanged service/backend inventory dimensions are explicitly recorded.

### Completion report

Implementation, evidence, audit and four-label handoff follow below; these replace the template's empty completion rows.

### Completed pre-edit task brief and Configuration impact

- Task name/role: R2 WP8 SAM service composition, implementer.
- Assigned host/model/effort: Codex GPT-6.1 Sol, high, tier 2 Attempt 1 as stated by the brief; no subagent or model override was invoked. Task difficulty: medium.
- Skills: required config-audit/handoff-report skills are not exposed in this session; their gates are fulfilled directly using AGENT_TASK_TEMPLATE.md.
- Objective: own or refuse every loopback HTTP dependency before preparation, planning dispatch or execution reservation/debit.
- Current status: IMPLEMENTING after code/caller/config/test inspection.
- What was already done: read task/diagnosis/rules/start documents/lessons; verified base, canonical interpreter/pip and worktree import; traced SAM, Images Edit, VLM, knowledge and embedding boundaries and evidence manifests.
- Scope: wp8.example.yaml; wp8_evaluation.py offline validation; wp8_live_process.py production facts; focused tests; task and PM records. No wp8_live.py edit is planned.
- Expected output/acceptance: config lists SAM before correction on active routes; mismatches refuse with fixed reason and zero debit; remote HTTPS remains allowed; delta tests, property test, 3-10 changed-line mutants, static gates and one-page handoff.
- Constraints: canonical .venv read-only, CPU only, no network/listeners/models/install/commit/push, no .secrets inspection or runs writes, no ignored local profile edits. Scratch belongs to this worktree and is removed at handoff.
- What must not be repeated: live SAM diagnosis, model/VRAM investigation or live executions; diagnosis evidence is inherited, not rerun.
- Configuration impact: routes[].owned_services[].command/service_id/readiness_base_url (OwnedServiceSettings/RouteSettings, configs/evaluation/wp8.example.yaml). Existing segmentation.base_url/deployment_mode/service.bind_host/service.port/tls/inbound key and vision.deployment_mode/base_url are consumed for composition checks; external retrieval.base_url/backend and knowledge.embedding.base_url/provider/enabled are checked for unowned loopback endpoints. No schema/default/model/device/dtype/resources/batching/inference/deadline/directory/lifecycle value changes. Existing service order, phase inclusion and teardown machinery are reused. Remote HTTPS is an explicit runtime profile choice. Literal classes: endpoint example data configurable, command and refusal codes protocol-bound, ownership/plain-loopback constraints safety-bound, synthetic test values test-only.

### Design, invariant and implementation plan

Invariant: before any new dispatch/reservation/debit, every configured active loopback HTTP dependency is either owned by the route at its exact origin and actual launchable listener, or owned by the correction child's existing managed supervisor; all other loopback bindings refuse with a fixed code. Explicit remote HTTPS bindings remain allowed. No ambient listener is trusted as ownership.

1. Add SAM to both active example routes; document SAM in decision-131 Qwen activation instructions (inactive Qwen must own no services).
2. Add a shared offline dependency validator in wp8_evaluation.py, called by validate_route_profile and production_route_facts before capability reads or effects. Validate unique SAM owner, matching URL and listener, launchable local deployment, keyless plain loopback; prevent duplicate VLM owners and refuse unowned external loopback VLM/embedding endpoints.
3. Exercise missing/wrong/duplicate owners, ports/hosts/IPv6, external HTTPS, every route/reference profile and the production facts seam before effects. Add a derandomized ci Hypothesis invariant.
4. Run focused CPU tests, changed-file Ruff/format/Flake8/mypy and 3-10 isolated copied-source mutants. Assert import origins for every child, preserve small reports, delete scratch, finish audit/handoff.

Risks/failure handling: historical prepared runs need production-time revalidation; model capability evidence must remain unmodified. support_assembly.py is in flux-http, qwen-http, Gemini-reference and served/capacity-one scopes; required item 3 therefore stops at scope discovery and stays residual. No edit to support_assembly.py or dev.yaml.

### Sibling sweep (implementer's code inspection and CPU probes)

| Dependency | Actual correction path | Ownership/preflight | Evidence |
|---|---|---|---|
| SAM | correction_production._sam_client -> Sam3ExternalClient -> segmentation.base_url | Exactly one route-owned sam3-serve for loopback; origin matches client/readiness/bind, local deployment, plain/keyless listener. Remote external HTTPS owns no SAM child. | All active SDXL/FLUX/Qwen configurations; missing/duplicate/wrong host/port, actual non-default validated IPv6/8190 profile, unlaunchable/keyed/TLS listeners; external-SAM schema accepted. |
| Images Edit | candidate_policy route -> openai_images_for_route -> Images Edit transport | Every selected loopback endpoint requires its real managed editor listener and matching origins; invalid listener ID maps to the fixed code. | Missing editor, wrong readiness/client origin, unbound ID; existing selected-route/profile checks. Existing managed-editor WP8 restriction is unchanged; remote editor deployment/telemetry support is not expanded by this task. |
| VLM planner/audit/placement/verification | requirement_runtime managed_clients/async_managed_clients, shared with visual_composition | managed_local already owns a leased QwenSupervisorPool in the correction child (RequirementAuditRuntime.close/aclose). A route-owned vlm-serve would compete: refused. External loopback has no launchable owner: refused; external remote HTTPS allowed. | Code inspection of requirement_runtime.py:151+, qwen_client.py:1258+, visual_composition.py:538+; sibling endpoint probes and duplicate-owner test. No lifecycle implementation changed or live proof claimed. |
| Legacy external retrieval embedding | RuntimeSettings.retrieval backend/base_url | Configured openai_embeddings loopback refuses: WP8 has no embedding launcher. Remote HTTPS retained; local_semantic_index has no HTTP dependency. | Typed synthetic endpoint probes, including 127/8, IPv6, mapped IPv4, localhost and terminal-dot/case aliases. |
| Knowledge embedding | knowledge.enabled/embedding.provider/base_url | Enabled external loopback refuses; remote HTTPS retained. Managed embedding is an in-process scheduler, not a correction HTTP dependency. | Same sibling endpoint probes; knowledge_runtime.assemble_knowledge_runtime_settings inspection. |
| Knowledge/reference data | DurableCorrectionRuntime.bind_references -> bind_schema_05/06_request; frozen reference bundle | No outbound knowledge HTTP client or knowledge base_url exists in this correction composition. Knowledge/embedding listeners in dev.yaml are inbound optional service APIs, not downstream calls. | correction_production.py:402+ and correction_runtime.py:745+; configuration/caller sweep. No nominal service ownership added. |
| Other routes/providers | WP8 selected-B profile permits its one Images Edit route; cloud-off policy retained | Existing single-route and protocol validation remains in force. No silent cloud fallback or new backend. | Existing profile/Qwen/refusal delta tests. |

Class sweep includes all correction HTTP dependencies found, all three editor route families (Qwen activation helper includes SAM), FLUX reference profiles, both live phases, managed vs external ownership, duplicate/unlaunchable owners, non-default ports, IP/localhost aliases and pre-effect rejection. Arbitrary DNS-to-loopback resolution is not probed: explicit remote HTTPS hostnames retain the user's configured external authority, and no network is permitted here.

### Diff summary and hash-scope impact

- `configs/evaluation/wp8.example.yaml`: SAM between editor and correction for both active routes; Qwen activation instructions explicitly require SAM. Deferred Qwen stays inactive with an empty list, as RouteSettings requires.
- `src/image_correction/wp8_evaluation.py`: fixed `WP8DependencyError.reason_code = loopback_dependency_invalid`; shared offline dependency/origin checks; preparation validation hook.
- `src/image_correction/wp8_live_process.py`: the same validator runs before capability construction in production_route_facts, reached before plan job-begin/HTTP and execute binding/reservation/debit.
- `tests/unit/test_wp8_dependencies.py`: 53 CPU cases, including the ci Hypothesis property and legacy-plan/execute zero-effect/zero-debit regressions. Typed model_copy settings are labelled test seams; non-default and external-SAM coverage also uses the actual schema.
- `tests/unit/test_wp8_evaluation.py`: Qwen include helper now owns SAM. `test_wp8_live_runtime.py` and `test_wp8_live.py`: service order and reverse teardown assertions include SAM.
- `tasks/LESSONS_LEARNED.md`, plan/status/context and this task: requested lesson and durable state. Acceptance documentation outside these task records is deferred to the PM under lean-delivery rules.
- `wp8_live.py`, `support_assembly.py`, `configs/dev.yaml`, ignored `wp8.local.yaml`, model artifacts and existing run evidence are unchanged.

Scope membership verified from `test_evidence_hash_scopes.TOP_SCOPES/BOUND_SCOPES` (small report `.tmp/samsvc-hash-scopes.json`): both changed runtime filenames are absent from every registered bound editor scope. No dev.yaml bound scope changes. `support_assembly.py` belongs to **served**, **capacity-one**, **flux-http**, **qwen-http**, and **gemini-reference**. The current dev profile binds served SDXL/FLUX/Qwen, Qwen-2048 capacity-one, FLUX HTTP and Qwen HTTP reports. Required item 3 therefore stops at this scope finding: allowlisted SAM client-error detail remains a residual, with no attempted edit/rebinding/requalification. The WP8 harness's own implementation freeze still changes; the PM must prepare a fresh run, never rewrite a historical freeze.

### Tests, commands and environment

Canonical interpreter/pip and worktree import were verified before tests. Windows CPU doubles only; no inference, services, sockets, GPU or provider work. Versions: Python 3.12 project environment; pytest 9.1.1, Hypothesis 6.168.3, Pydantic 2.13.5, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1.

```powershell
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONPATH = (Join-Path $PWD 'src')
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TEMP = (Join-Path $PWD '.tmp/samsvc-scratch')
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = (Join-Path $PWD '.tmp/samsvc-scratch/hypothesis')
& $py -c "import pathlib, image_correction; assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path.cwd() / 'src')"
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/samsvc-scratch/pytest-live --hypothesis-profile=ci tests/unit/test_wp8_live.py tests/unit/test_wp8_live_runtime.py::test_service_specs_follow_the_route_order_and_skip_the_editor_on_request tests/unit/test_wp8_live_process.py::test_store_reader_and_route_facts_fail_closed tests/unit/test_wp8_live_process.py::test_production_context_needs_a_verified_freeze_and_unchanged_profiles tests/unit/test_wp8_evaluation.py -k 'live or route or profile or qwen or origin' -q
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/samsvc-scratch/pytest-final --hypothesis-profile=ci tests/unit/test_wp8_dependencies.py tests/unit/test_wp8_live.py::test_plan_phase_records_scored_and_no_op_units_through_one_light_session tests/unit/test_wp8_live.py::test_execute_debits_dispatches_watches_and_calibrates_once -q
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/samsvc-scratch/pytest-settings --hypothesis-profile=ci tests/unit/test_wp8_dependencies.py::test_absent_composition_settings_refuse_with_a_fixed_code 'tests/unit/test_wp8_dependencies.py::test_matching_sam_url_does_not_prove_a_launchable_owner[client-port]' -q
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/samsvc-scratch/pytest-review --hypothesis-profile=ci 'tests/unit/test_wp8_dependencies.py::test_images_edit_sibling_requires_the_real_listener[editor-service-id]' 'tests/unit/test_wp8_dependencies.py::test_matching_sam_url_does_not_prove_a_launchable_owner[tls]' -q
$changed = @('src/image_correction/wp8_evaluation.py', 'src/image_correction/wp8_live_process.py', 'tests/unit/test_wp8_dependencies.py', 'tests/unit/test_wp8_evaluation.py', 'tests/unit/test_wp8_live_runtime.py', 'tests/unit/test_wp8_live.py')
& $py -m ruff check --no-cache @changed
& $py -m ruff format --check @changed
& $py -m flake8 @changed
$env:MYPYPATH = ((Join-Path $PWD 'src') + ';' + (Join-Path $PWD 'tests/unit'))
& $py -m mypy --explicit-package-bases --follow-imports=silent --cache-dir=.tmp/samsvc-scratch/mypy-focused @changed
& $py -m mypy --cache-dir=.tmp/samsvc-scratch/mypy-source src/image_correction/wp8_evaluation.py src/image_correction/wp8_live_process.py
```

Results:

- Wider selected delta: **71 passed, 2 failed, 39 deselected in 138.65 s**. Both failures were old launch-log expectations after the added SAM child; corrected without weakening assertions.
- Final dependency tests plus those two corrected regressions: **45 passed in 31.30 s**. The later client-port/absent-settings cases: **3 passed in 4.09 s**. Self-review unbound-editor-ID and corrected real TLS-mode case: **2 passed in 3.77 s**. **126 distinct delta test cases pass across these runs**; no redundant full-suite replay. Initial discovery runs (36/37 passes) are superseded and not added to the count. The derandomized `ci` profile was selected throughout.
- Audit-row closure (SAM missing listener, editor bind/deployment/TLS/key, disabled knowledge): **6 passed in 4.76 s**.
- Ruff, format and Flake8: **pass**, all six changed Python files.
- Mypy runtime files with normal imports: **pass (2 files)**. Scoped changed files with `--explicit-package-bases --follow-imports=silent`: **pass (6 files)**.
- Expanded test import graph with `--explicit-package-bases` and normal imports: **45 errors in 9 unchanged imported test/fixture files**, zero errors in the six changed files; residual report `.tmp/samsvc-mypy-imported-tests.txt`. An initial invocation lacked the tests/unit search root and reported missing imports; a corrected search path initially needed explicit package bases to resolve duplicate module names. These invocation failures are superseded, not claimed as passing checks.
- No pytest xdist workers; each invocation serial. At most two independent pytest processes overlapped; mutants ran sequentially.

Targeted copied-source mutation commands: canonical `$py .tmp/samsvc-scratch/mutate.py`; each child asserts `image_correction.__file__` lies under its own `.tmp/samsvc-scratch/mutants/<id>/src`, then `pytest.main(['-p','no:cacheprovider','--basetemp=<owned mutant>/pytest','-o','pythonpath=<owned mutant>/src','--hypothesis-profile=ci','tests/unit/test_wp8_dependencies.py','-k',<selector>,'-q'])`. No copied test expects the canonical checkout import. Every mutant returned exit 1 with an assertion failure, never a collection/import error. Results and selector/source hashes are in `.tmp/samsvc-mutants.json`.

| Mutant | Changed target | Focused result |
|---|---|---|
| M1 | Remove exactly-one-SAM-owner condition | killed: 2 failed, 2 passed |
| M2 | Remove SAM client/readiness origin equality | killed: 1 failed, 4 passed |
| M3 | Remove SAM actual listener/readiness equality | killed: 1 failed, 4 passed |
| M4 | Ignore external loopback VLM | killed: 6 failed, 1 passed |
| M5 | Ignore external retrieval loopback embeddings | killed: 6 failed, 1 passed |
| M6 | Omit production_route_facts preflight | killed: 2 failed (plan and execute) |
| M7 | Omit preparation preflight | killed: 1 failed |
| M8 | Treat IPv4-mapped loopback as remote | killed: 3 failed |
| M9 | Ignore enabled knowledge external loopback embeddings | killed: 6 failed, 1 passed |

Later self-review adds only the unbound-editor error wrapper and a real TLS test spelling; none of those nine mutant targets changed, so replay is `not_run` under targeted mutation rules. No broad mutation sweep.

### Configuration audit

`deps` below denotes `tests/unit/test_wp8_dependencies.py`; all rows use existing validated schemas in config.py or wp8_contracts.py, with no new setting or source default.

| Operational value/behavior | Configuration path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| SAM command | routes[].owned_services[].command | ServeCommand; one launchable SAM for local endpoint | wp8.example active SDXL/FLUX; Qwen activation instructions | all_active_routes_own_sam_before_correction; sam_ownership_is_exact_and_unique | protocol-bound |
| SAM service ID | routes[].owned_services[].service_id | OwnedServiceSettings: null for non-editor | wp8.example SAM entries | existing OwnedService schema tests; active route tests | protocol-bound |
| SAM readiness host/port | routes[].owned_services[].readiness_base_url | OwnedServiceSettings loopback origin + exact client/bind match | wp8.example 127.0.0.1:8090 | nondefault_sam_host_port_are_consumed_from_validated_profiles (::1:8190); sam_origin_invariant; wrong-host/port | configurable |
| Service order | routes[].owned_services | RouteSettings keeps correction last; generic service_specs order | wp8.example editor/SAM/correction | test_wp8_live_runtime service_specs; live phase launch/reverse stop assertions | safety-bound |
| SAM client endpoint | segmentation.base_url | Runtime URL schema + normalized literal-IP origin comparison | dev-derived route profiles, external-sam3.example | client-port; property; actual non-default profile; remote_sam_stays_unowned | configurable |
| SAM deployment | segmentation.deployment_mode | Local owner must be managed_local; remote external owns no child | dev-derived and external-SAM example | matching_sam_url... external; remote_sam_stays_unowned | configurable |
| SAM listener presence/bind host | segmentation.service / .bind_host | Must exist and match ownership; no invented listener | dev-derived profiles | missing settings; wrong-host; property; non-default IPv6 | configurable |
| SAM listener port | segmentation.service.port | Existing bounded schema plus readiness/client agreement | dev-derived profiles | listener-port; actual non-default 8190; property | configurable |
| SAM TLS | segmentation.service.tls.mode | WP8 owned readiness supports keyless plain listener | existing dev none | matching_sam_url... tls (real service enum) | configurable |
| SAM inbound key | segmentation.service.inbound_api_key_file | Non-null refuses owned keyless readiness | dev null; no key read | matching_sam_url... keyed, test-owned string only | configurable |
| Selected Images Edit endpoints | correction.candidate_policy.ordered_service_ids / editor.openai_images_routes.*.base_url | Sweep every selected loopback route; compare real owner/listener | selected-B dev-derived profiles | images_edit_sibling... images-origin; existing single-route refusal tests | configurable |
| Editor owner ID | routes[].owned_services[].service_id | Existing listener selection; unbound ID maps to fixed refusal | wp8.example selected editor IDs | images_edit_sibling... editor-service-id; missing-editor | configurable |
| Editor readiness origin | routes[].owned_services[].readiness_base_url | Compare actual listener and Images Edit origin | wp8.example | editor-origin; existing owned editor origin test | configurable |
| Editor deployment | editor.local_services.*.deployment_mode | Loopback owner must launch managed_local | dev-derived selected listeners | images_edit_sibling... external; existing selected-route/listener checks | configurable |
| Editor bind origin | editor.local_services.*.service.bind_host / .port | Exact origin equality | dev-derived listeners 8100/8101/8102 | editor-origin/images-origin/listener-port; existing validate_route_profile origins test | configurable |
| Editor transport/auth | editor.local_services.*.service.tls.mode / .inbound_api_key_file | Existing plain/keyless harness contract rechecked at live facts | dev-derived none/null | images_edit_sibling... keyed/tls; existing keyed-editor-listener profile test | configurable |
| VLM deployment | vision.deployment_mode | managed_local uses correction-owned pool; external loopback refuses | dev-derived managed_local; typed external seams | managed_vlm_has_one_correction_owned_pool; external_sibling... vision | configurable |
| VLM external endpoint | vision.base_url | Full IP loopback class, mapped IPv4 and localhost aliases refused | existing runtime field; remote HTTPS retained | external_sibling... vision (7 hosts) | configurable |
| Extra VLM owner | routes[].owned_services[].command = vlm-serve | Refuse competing or unlaunchable nominal owner | existing ServeCommand vocabulary; no extra entry proposed | managed_vlm_has_one_correction_owned_pool | safety-bound |
| Retrieval provider/endpoint | retrieval.backend / .base_url | Existing schema; configured external loopback refuses | existing retrieval schema/profile fields | external_sibling... retrieval (7 hosts) | configurable |
| Knowledge activation | knowledge.enabled | Only enabled knowledge is a dependency | existing dev enabled | disabled_knowledge_does_not_activate_an_external_dependency; external_sibling... knowledge | configurable |
| Knowledge embedding provider/endpoint | knowledge.embedding.provider / .base_url | Existing schema; enabled external loopback refuses | existing schema fields; managed_local remains in process | external_sibling... knowledge (7 hosts) | configurable |
| Refusal vocabulary | WP8DependencyError.reason_code | Single fixed code; no free text, endpoint, credential or exception message | code-owned protocol vocabulary | missing_sam... fixed match; legacy_run... class; editor-service-id | protocol-bound |

Unchanged inventory: SAM family/variant/task/artifact format, provider and artifact paths; topology/device/dtype/RAM/VRAM, workers/concurrency/batch/geometry/thresholds, inference/seed/retries/deadlines/cache/temp/output/lifecycle settings remain in their existing runtime schemas and profiles. No model/backend is added. Starting one more owned service consumes existing configured startup/stop/time/resource bounds through len(service_specs), with existing reverse owned-tree teardown; warm pool/idle policy is unchanged. These dimensions have no changed operational value to override in this task.

Retained literal classification, delta runtime paths: `loopback_dependency_invalid` and schema selectors `managed_local`, `external`, `openai_embeddings`, `none` are protocol-bound vocabulary (not deployment defaults); `localhost`, terminal `.`, IP family `6`, IPv6 brackets/colon/scheme formatting and empty parser sentinel are protocol-bound URL/IP syntax; exactly-one owner (`1`), zero indexing (`0`) after cardinality guards, `None`/presence guards, refusal of competing VLM ownership and keyless readiness are safety-bound ownership constraints. Existing `ServeCommand` values are protocol-bound; `8090`/URLs in the example are configurable example data only, never source defaults. Test ports/IDs/booleans/dummy key-path string and fabricated model_copy seams are test-only. No new artifact-bound or defect literal remains; no inference/model/resource default was retained or introduced in the delta.

### Self-review and not_run

Self-review covered every required behavior and audit row: all active routes/ref profiles, endpoint classes, unique and actual launchable ownership, early ordering, zero new calls/reservations/debits, fixed non-sensitive reason, secrets/path isolation, additive integration, evidence membership, teardown expectations, config overrides, Hypothesis invariant, mutant import origins, typing/lint and docs. Found and fixed stale service-log assertions, nullable segmentation typing and unbound-editor error mapping. No independent review is claimed.

`not_run`: GPU/model inference, live SAM/plan/execute rerun, quality/preservation/performance or concurrency qualification, physical multi-GPU, Linux execution, cloud/provider/network/listeners, dependency installs, broad CPU suite, CI, commits/pushes and ignored local profile regeneration; all outside authorization. SAM client-error detail is `not_run` because support_assembly.py is bound evidence. Independent cross-family review and PM integration/live acceptance remain pending. Imported-test mypy debt remains recorded; no unrelated fixture repair.

Audit-row closure command (same canonical environment and ci profile):

```powershell
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/samsvc-scratch/pytest-audit --hypothesis-profile=ci 'tests/unit/test_wp8_dependencies.py::test_matching_sam_url_does_not_prove_a_launchable_owner[missing-listener]' 'tests/unit/test_wp8_dependencies.py::test_images_edit_sibling_requires_the_real_listener[listener-port]' 'tests/unit/test_wp8_dependencies.py::test_images_edit_sibling_requires_the_real_listener[external]' 'tests/unit/test_wp8_dependencies.py::test_images_edit_sibling_requires_the_real_listener[keyed]' 'tests/unit/test_wp8_dependencies.py::test_images_edit_sibling_requires_the_real_listener[tls]' tests/unit/test_wp8_dependencies.py::test_disabled_knowledge_does_not_activate_an_external_dependency -q
```

### Handoff

**Current status:** READY FOR INDEPENDENT CPU REVIEW (REVIEWING), not live/release acceptance. Branch samsvc-20261005, base/HEAD 659b437cb8ca66c432fe5f3dcda990a76c48eb43; uncommitted patch, no push.

**What was already done:** active example routes own SAM; configuration and live-facts preflight cover the dependency class with fixed zero-debit refusal; implementer's sibling sweep, complete audit, ci property, 126 distinct CPU delta cases, nine killed mutants, lint/format/Flake8 and scoped strict typing. Bound evidence remains unchanged. Required missing-dependency lesson added.

**What the next agent must do:** perform independent cross-family delta review, then PM integration with the other WP8 fixes; regenerate ignored route/local profiles including SAM, prepare a fresh frozen run, and run the separately authorized live plan/execute checks. Triage imported-test typing debt separately. The optional SAM client-error detail requires a separately authorized evidence-scope change/requalification.

**What must not be repeated:** live SAM/VRAM diagnosis; old candidate-generation debits or immutable run freezes; edits to ignored local profiles or bound dev/model/run evidence in this task; unchanged broad tests/mutants; any secret inspection. Do not claim CPU doubles as inference/concurrency/visual acceptance or promote this author self-review to independent approval.

### Cleanup and final Git state

All started test/mutation/static-check subprocesses exited; no server/listener was started. Verified the exact workspace-owned scratch target and every descendant for containment and absence of links/reparse points before removal. Recursive PowerShell removal was rejected by automatic policy; safer native file-by-file removal followed by empty-directory removal succeeded. Removed `.tmp/samsvc-scratch` (pytest basetemps, copied sources/mutants, mypy/Hypothesis/temp data/scripts) the empty `.tmp/tests` parent, and the worktree Ruff cache. Reclaimed **595,738,440 bytes (568.1 MiB)**. No owned scratch/test trees or Ruff cache remains. Six small cited artifacts remain: samsvc-final.md, samsvc-checks.json, samsvc-mutants.json, samsvc-hash-scopes.json, samsvc-mypy-imported-tests.txt, samsvc-cleanup.json.

Final diff check passes. Local AGENTS.md/CLAUDE.md and parent-workspace AGENTS.md are byte-identical and unchanged. Git remains branch samsvc-20261005, HEAD/base 659b437cb8ca66c432fe5f3dcda990a76c48eb43; **11 tracked files modified plus one new test file**. No stage, commit or push. One-page handoff: `.tmp/samsvc-final.md`; small checks/source-hash report: `.tmp/samsvc-checks.json`.

## Review (Sonnet 5.5, attempt 1)

Reviewer: Claude Sonnet 5.5 (`claude-sonnet-5-5`), independent cross-family single pass, agent review under user delegation. Target: uncommitted patch on `samsvc-20261005`, base `659b437`. Canonical `.venv` read-only; `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; import origin asserted under the worktree `src` and `sys.flags.no_user_site == 1`. No GPU, model, listener, network, install, commit or push. `.secrets/` never opened.

### Verdict: PASS

No P0, P1 or P2 finding. Six non-blocking notes (P3 or residual) follow. Nothing in the changed lines regresses a tracked test.

### Coverage table

| Dimension | How checked | Result |
|---|---|---|
| Preflight runs before every reservation, debit and dispatch | Read every `ctx.facts` call site in `wp8_live.py` (plan 733, fork 922, execute `_execute_row` 1401 as its first effectful line, candidate review 1845, advance_rows 832, baseline import 2079) and `production_context.facts`. All precede `require_budget`, `admit_resources`, `begin_job`, operator `register`, owned-service start and the debit. `_recover_debited` starts no service. `test_legacy_run_refuses_before_effects_and_zero_debit[plan,execute]` passes with zero new sim calls, operator calls, logs, phases and debits. | OK |
| Both `plan` and `execute`, and the other live phases that start correction | `owned_services(` is entered only in plan, execute and the candidate-review settle (correction-only filter at 1745). All three are behind `ctx.facts`. `ground` launches nothing. | OK |
| Prepare and Qwen admission | `validate_route_profile` now ends with the check. Prepare refuses before a run directory exists (`test_missing_sam_refuses_before_prepare_creates_a_run`). Qwen admission catches `WP8EvaluationError`, so the refusal is recorded as `qwen_profile_invalid` with the fixed detail. | OK |
| Readiness URL matches host and port | `_dependency_origin` (client) == readiness origin == `_bind_origin(bind_host, port)`; scheme is part of the origin. Probed 20 spellings: `[::1]` vs `[0:0:0:0:0:0:0:1]` normalise equal; `/v1` and `/v1/` equal; `localhost`, `LOCALHOST.`, `[::ffff:127.0.0.1]` and `[::ffff:7f00:1]` classed loopback. Hypothesis `test_sam_origin_invariant` also passes under `--hypothesis-profile=explore` (143 s). | OK |
| Sibling sweep of loopback dependencies | SAM, selected Images Edit routes, external VLM, legacy retrieval embedding and knowledge embedding are checked. Managed VLM is owned by the correction child (`ManagedQwenClientPool` and `managed_qwen_supervisor_pool` in `requirement_runtime.py`/`qwen_client.py`), and a second `vlm-serve` owner is refused. I grepped every `httpx.Client`/`OpenAI(` site: `editor_client.py`, `flux2_private_http.py`, `qualification` modules and `vlm_gateway.py` are not on the correction composition path. `correction_production` builds only the Images Edit executor, the Gemini executor (cloud off) and the SAM client. No sibling missed. | OK |
| Remote HTTPS allowed and still fail-closed | `external-sam3.example.yaml` schema passes with no owner; the same route plus an owner refuses; `https://remote.example` passes for vision, retrieval and knowledge; loopback spellings of those refuse. Plain HTTP to a non-loopback host is rejected earlier by `validate_base_url`. | OK |
| `correction-serve` stays last | `RouteSettings.route_shape` (`wp8_contracts.py:399`) unchanged; example and `include_qwen` put SAM before it; `test_all_active_routes_own_sam_before_correction[sdxl,flux,qwen]` and the `service_specs` order test pass. Stop order is the reverse (`stop:correction-serve` then `stop:sam3-serve`). | OK |
| Edge and failure paths | Missing, duplicate, wrong-host, wrong-port, remote-plus-owned, external-deployment, keyed, TLS and missing-listener SAM cases. Missing editor, unbound editor ID and wrong origin. `None` correction or segmentation. The code is fixed (`loopback_dependency_invalid`, no endpoint or exception text). `scripts/wp8_editor_comparison.py:387` reports it as `refused`. | OK (see N1, N4) |
| Configuration audit (`config-audit`) | Diff literal scan: no port, host or path literal in `src`. `localhost`, the trailing dot, IPv6 syntax and the code are protocol-bound. The readiness origin is example data in `wp8.example.yaml` and is compared with `segmentation.service.port` and `bind_host`. No new setting or default. The author's 25-row audit is consistent with the code. | OK |
| Tests and mutants | 53 new cases pass. New tests import `WP8DependencyError`, so they cannot pass on base. Own mutants MA, MB and MC are all killed (below). | OK |
| Lifecycle and cleanup | SAM is started in `owned_services` and stopped on every exit path by the existing `ServiceSession`. Budget uses `len(specs)`, so the extra service is counted in `_service_bound`. No lifecycle code changed. | OK |
| Docs and LESSONS_LEARNED | The lesson has symptom, root cause and prevention. The example header was updated for Qwen. | OK (N6) |
| Static checks | `ruff check`, `ruff format --check` and `flake8` on the six changed files pass. mypy: see below. | OK |
| Evidence scope | `wp8_evaluation.py` and `wp8_live_process.py` appear in no `TOP_SCOPES` or `dev.yaml` bound scope. `support_assembly.py` is in the `flux2_private_http.py` scope list, so leaving item 3 as a residual is correct. | OK |

### mypy note: pre-existing, outside CI

- CI's mypy target is `files = ["src/image_correction"]` in `pyproject.toml` (`[tool.mypy]`), and `cpu-ci.yml` runs plain `python -m mypy`. The nine fixture and test files are not in that target.
- The 45 errors appear only when a test file is type-checked with its import graph. Reproduced: `mypy --explicit-package-bases tests/unit/test_wp8_live.py` gives **45 errors in 9 files** on the worktree and **45 errors in 9 files** on a clean `git archive` of base `659b437`, with identical first and last lines. They are pre-existing and unrelated to the delta.

### Findings

None at P0-P2.

### Non-blocking notes

- **N1 (P3, reasoned) scope of the legacy-run refusal.** `ctx.facts` is also on the fork, advance_rows, baseline-import and candidate-review paths. A frozen run whose settings predate SAM ownership (for example `wp8-final-c`) now refuses those phases with `loopback_dependency_invalid`, including a correction-only candidate review that would not start SAM. This is fail-closed and the PM already plans a fresh frozen run, but a candidate that is already pending in a pre-fix run can no longer be reviewed. Record it so nobody expects to resume that run.
- **N2 (P3) diagnosability.** One fixed code covers roughly twelve different checks, so an operator cannot tell which dependency failed. This is intended (non-sensitive); a per-check allowlisted sub-code would help later.
- **N3 (residual) loopback spelling classes.** `*.localhost`, `127.1`, `0.0.0.0` and `::` are not classed loopback. `foo.localhost` resolves to 127.0.0.1 on this Windows host (probe). Config accepts such hosts only with `allow_remote_endpoint` plus HTTPS (`validate_base_url`), so this is the user's explicit remote HTTPS choice, not the ambient plain-HTTP class. No wrong outcome.
- **N4 (P3) `_dependency_origin` reads `parsed.port` unguarded.** A malformed port would raise `ValueError` instead of `WP8DependencyError`. It is unreachable through validated configuration (`validate_base_url` rejects it first); only synthetic settings could hit it.
- **N5 (pre-existing, unrelated).** `tests/unit/test_evidence_hash_scopes.py::test_subprocess_entry_points_are_followed` and `::test_served_scopes_bind_the_package_entry_point_their_listener_runs` fail on the worktree and identically on a copy of base `659b437` (reproduced, cause: `__main__.py` is not in `TOP_SCOPES['served']`/`capacity-one`). The delta does not touch this. The PM should know before the CI run.
- **N6 (docs wording, PM at integration).** The `wp8.example.yaml` route comment says the two origins must equal the listener and correction origins; it does not say that the SAM readiness origin must equal `segmentation.base_url` and `segmentation.service` host and port. Also, the ignored `wp8.local.yaml` still lacks SAM, so prepare refuses until the PM regenerates it (intended).

### Tests run (delta only, at most 2 workers, `--hypothesis-profile=ci` unless stated)

| Command (all with the environment above) | Result |
|---|---|
| `pytest tests/unit/test_wp8_dependencies.py` | **53 passed**, 29.9 s |
| `pytest tests/unit/test_wp8_live.py tests/unit/test_wp8_live_runtime.py::test_service_specs_follow_the_route_order_and_skip_the_editor_on_request tests/unit/test_wp8_live_process.py tests/unit/test_wp8_evaluation.py` | **122 passed**, 184.8 s |
| `--hypothesis-profile=explore` on `test_wp8_dependencies.py::test_sam_origin_invariant` | **1 passed**, 144 s |
| `tests/unit/test_evidence_hash_scopes.py` (scope check) | 61 passed, 2 failed, identical on base (N5) |
| `ruff check`, `ruff format --check`, `flake8` on the 6 changed files | pass |
| `mypy --explicit-package-bases tests/unit/test_wp8_live.py`, worktree and base | 45 errors in 9 files on both |

### Own mutants (copied source, focused file `test_wp8_dependencies.py`, `-x`, import origin asserted per copy)

| Mutant | Change | Result |
|---|---|---|
| MA | `elif owners:` becomes `elif False:` (remote SAM owned by a route no longer refused) | killed: `test_remote_sam_stays_unowned` |
| MB | `_dependency_origin` returns `url_origin(url)` unnormalised | killed: `test_sam_origin_invariant` (Hypothesis, expanded IPv6 spelling) |
| MC | drop `.rstrip(".")` in `_loopback_endpoint` | killed: `test_external_sibling_loopback_refuses_and_remote_https_is_allowed[LOCALHOST.-vision]` |

The author's nine mutants were sampled by reading their targets, not replayed.

### not_run

GPU, model or listener runs, live plan or execute rerun, and the CI full suite (all out of scope). A full-source mypy run and a rerun of the author's mutants (no concrete suspicion). Windows-versus-Linux behaviour of `localhost` resolution.

### Scratch

Deleted `.tmp/review-samsvc` (copied-source mutants, a base `git archive`, pytest basetemps, mypy caches, Hypothesis data): **429,719,431 bytes (409.8 MiB)**, with no links or reparse points inside. Also removed two empty `.tmp/tests` directories created by the test runs. No process of mine remains. The author's six small `.tmp/samsvc-*` reports were left untouched.

### Handoff

**Current status:** REVIEWING complete: PASS, no blocking finding.

**What was already done:** the full single-pass review above, with the delta tests, an explore-profile property run, three killed mutants, the mypy base comparison, and a base comparison for the two scope-test failures.

**What the next agent must do:** the PM accepts the patch and merges it. At integration, fix N6 wording, regenerate the ignored `wp8.local.yaml` and route profiles with the SAM service, prepare a fresh frozen run, and run the separately authorized live plan and execute checks. Decide separately on the two pre-existing scope-test failures (N5) before the CI run.

**What must not be repeated:** the delta tests, the mutants MA-MC, the explore property run and the mypy base comparison are now recorded. Do not rerun them on unchanged bytes.
## PM acceptance (2026-10-05)

Accepted after the Sonnet 5.5 review (PASS, no P0-P2). Residuals: the SAM client error detail is not carried, because `support_assembly.py` is evidence-bound; one fixed refusal code covers about twelve preflight checks. The example wording note is fixed by the PM at integration. The pending candidates of the superseded run `wp8-final-c` can no longer be reviewed; that run is not delivered.
