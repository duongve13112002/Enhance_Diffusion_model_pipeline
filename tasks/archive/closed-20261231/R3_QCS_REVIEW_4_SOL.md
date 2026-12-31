> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QCS phase 2 attempt 3: independent Sol delta review

Reviewed 2026-10-08 under user delegation. User assignment: GPT-6.1 Sol, high effort; model/effort were not independently queried. Branch `r3-qwen-condition-size-20261007`, reviewed candidate `5aeb2b1b2364b9f3e34af5a07c3a8c06d7c33451`, delta `2b17732..5aeb2b1`. Final HEAD advanced externally to `5b6607153592a759ed0bb3ba33e80426c2f59c0e`, adding only the Gemini review report; `git diff --name-only 5aeb2b1..HEAD` confirms no candidate code/test/config drift. That concurrent review was not read. This reviewer did not implement the candidate. Only this tracked report was added by this reviewer; no commit or push.

**Result: all three triaged findings are closed as classes; no new P0-P3 finding in the changed lines. READY is limited to this CPU/source delta. It does not qualify production inference, visual quality, preservation, concurrency or performance.**

## Scope and research evidence

Read the PM triage, attempt-3 brief, Configuration impact/audit and handoff in `R3_QWEN_CONDITION_SIZE_TASK.md`, and Opus review 3 with its reproductions. Inspected every changed runtime/test line and the reader, worker, HTTP, provenance and qualification callers. Earlier broad reviews, differential results and attacks were not replayed. The repository `config-audit` and `handoff-report` skills were applied to this report.

Configuration impact of the review: none; only a report and test-owned scratch were written. Candidate configuration impact: no new setting, profile, deployment default or sizing algorithm; array interoperability and explicit boolean strictness only.

| Question | Source/version; raw or summary | Finding | Evidence class |
|---|---|---|---|
| Tuple container versus scalar validation | Installed Pydantic **2.13.5** `types.py`; candidate annotations; raw source and independent probes | `Field(strict=False)` accepts decoded arrays at tuple containers; `StrictInt`, strict strings, Literal and `StrictBool` keep scalar refusals. | source-verified / experiment |
| Real JSON boundaries and carrier models | Project sources at `5aeb2b1`; raw source | Python-mode consumers are worker parsing, editor_client and `_read_model`; HTTP/diagnostic readers also validate in JSON mode. The shared nested repair reaches all. | source-verified / mock_contract |
| Runtime sizing and external API | Existing phase-1 research table and attempt-3 Research evidence; reused summary | No change to geometry calculation, runtime arguments, devices, dtype or lifecycle. No documentation network call or new runtime qualification. | reused source evidence |

## Findings and closure

### F1 — historical P1, CLOSED: strict tuple containers refused their own JSON form

- **Locations:** `src/image_correction/qwen_condition_size.py:22,66,67,157,158,183`; `qwen_condition_diagnostic.py:27`. Consumers: `editor_worker_protocol.py:227`, `editor_client.py:412`, `qwen21_qualification.py:3186`, `openai_images_editor.py:1316`.
- **Bug class:** incompatible Python-mode revalidation after JSON converts tuples to arrays; sibling nested tuples and diagnostic carriers share the defect.
- **Steps:** canonical Python with asserted worktree origin; construct the tracked `configured_backend(...,"match_output")` and 1536x1024 request; run real backend logic using ObservingPipeline/FakeTokenizer/fake torch; use real `_command`, `_run_generation`, `encode_frame`/`read_frame`, `parse_results` and parent `_decode_generation_result`. Repeat with an ordered 512x768 reference, default policy and production B. Separately run the tracked editor_client body and base/service file-reader regressions.
- **Observed versus expected:** production A worker returns ready/result frames, exits 0 and the parent accepts the complete geometry/provenance. Both independent parsers return equal results from fresh copies of the same wire frame. `_read_model` preserves equal provenance; the tracked base/service report readers and editor_client return equal models. These are the expected outcomes; the previous `tuple_type` refusals are gone. B returns `condition_output_size_mismatch` before ready/load/inference. Default has no geometry record.
- **Strictness:** independent probe made **215 rejected mutations** across every plan/observation size-pair field, both ordered reference positions, both resolution fields, observation/policy literals and transported hash elements. Bool, integral/nonintegral float, numeric string, null, dict and nested array cannot become integers. Empty, one-element and three-element size arrays are refused; empty/oversized/malformed outer arrays are refused. Reference-hash arrays refuse non-string elements and excess length. Six direct plan/observation/transport Python/JSON round trips compare equal. Tracked diagnostic A/B round trips refuse `1`, `"true"` and `False` for `diagnostic_only`.
- **Why it matters:** A can now survive the actual production codec after compute without weakening evidence identities or accepting malformed geometry.
- **Minimal fix:** the delivered field-level tuple relaxation is sufficient; retain strict models/elements, existing validators and explicit StrictBool. No further fix required.
- **Status/evidence:** reproduced against new code with real project readers and labelled doubles; no physical compute worker or model inference.
- **Sibling sweep:** inventoried every tuple in all four record models. Plan pairs use the shared Size alias; plan/observed ordered arrays and transported reference hashes each relax only their container. Checked worker IPC and parent bindings, editor_client, `_read_model`, qualification JSON-mode report/provenance readers, in-process HTTP report construction, HTTP extension parsing and diagnostic parsing. Generic editor-smoke/FLUX provenance readers inherit the repaired nested model; their outer models are already lax. No additional strict tuple carrier was found.

### F2 — historical P2, CLOSED: unchanged tests had stale fixture contracts

- **Locations:** `tests/unit/test_sprint4_failure_contracts.py:886`; `tests/unit/test_editor_safetensors.py:417`. Production invariants remain at `editor_worker.py:187` and `configs/qwen-image-2-1.example.yaml:168`.
- **Bug class:** unchanged fixture consumers omitted a new profile key and failed to simulate a newly enforced source-origin invariant.
- **Steps:** run the authorized eight-file selection with both production changes retained. Inspect the changed fixtures and grep all tracked tests for `qwen_image` iteration/key nulling, `_run_generation` and worker source-origin substitutions.
- **Observed versus expected:** all **ten formerly failing cases pass**: worker success/OOM framing (1), Qwen nondefault selection (2), service/worker/backend loader (2), route-evidence factories (4), community-convention refusal (1). The worker still verifies its source origin; the example still declares `condition_size_policy`. Expected green coverage with unchanged production guards is met.
- **Why it matters:** preserves existing worker cleanup/framing and Qwen safetensors admission coverage without removing the guards.
- **Minimal fix:** delivered test-only `__file__` substitution and allowlist entry; no production rollback or further change needed.
- **Status/evidence:** reproduced green in the final focused run, with parameter inventories inspected; no base suite replay.
- **Sibling sweep:** `_local_settings` is the sole `qwen_image` key-nulling loop. Only the sprint4 success/OOM fixture reaches the new origin check with a simulated project root. The two editor_worker early-refusal tests remain green. SAM and smoke-runner functions with similar names are separate implementations, not consumers of this changed guard.

### F3 — historical P3, CLOSED: binding tests did not discriminate individual comparisons

- **Locations:** `tests/unit/test_qwen_condition_size.py:1074,1091,1124`; production `editor_contracts.py:722`, `openai_images_editor.py:1328,1329,1331`, `qwen21_qualification.py:3161`.
- **Bug class:** evidence rejection tests hit schema/digest checks before reaching the intended equality, masking a missing comparison.
- **Steps:** run and read each new regression. Verify the hash tampering remains schema-valid, the positive server extension succeeds, and the foreign plan has a recomputed valid digest with equal policy/output.
- **Observed versus expected:** default provenance bytes omit both optional source hash and geometry. Source, ordered reference and raw-candidate hashes each have a separate refusal case. The foreign configured scalar (1024 -> 512) leaves A policy/effective geometry/output unchanged yet is rejected by full-plan equality. All regressions pass and discriminate their specific comparison.
- **Why it matters:** deleting an individual binding cannot hide behind another mismatch or an invalid schema.
- **Minimal fix:** delivered tests are sufficient; production comparisons are unchanged and correct. No further fix required.
- **Status/evidence:** baseline behavior reproduced; discrimination against the earlier three surviving faults is reasoned from the isolated test inputs and assertions. Author mutant results were read in the handoff, not rerun or independently promoted to reviewer execution evidence.
- **Sibling sweep:** inspected omission serializer and all three extension hash comparisons individually, plus qualification full-plan equality and parent result binding. Scope is the triaged comparisons; no claim of exhaustive mutation coverage for every pre-existing identity comparison.

## Coverage and configuration audit

| Dimension / record path | Validation and test evidence | Result / literal class |
|---|---|---|
| Plan `source_size` | shared Size, StrictInt; framed A and malformed-pair probes | pass; protocol-bound container, safety-bound scalar |
| Plan `condition_input_sizes` | ordered outer/inner arrays; zero/one-reference frames, order property, malformed arrays | pass; protocol-bound |
| Plan `expected_condition_sizes` | same normalization; equality validators, three-policy properties | pass; protocol-bound |
| Plan `requested_output_size` | shared Size; direct/diagnostic/worker round trips, arity/scalar probes | pass; protocol-bound |
| Observation `condition_vlm_sizes` | shared Size + outer array; measured equality and malformed probes | pass; protocol-bound |
| Observation `condition_vae_sizes` | same; real worker frames and malformed probes | pass; protocol-bound |
| Observation `actual_output_size` | shared Size; output equality and malformed probes | pass; protocol-bound |
| Transport `reference_sha256s` | outer array only; strict strings, max 9, ordered request equality | pass; protocol-bound |
| Diagnostic `diagnostic_only` | StrictBool + must-be-True; A/B round trip and scalar refusal regression | pass; safety-bound |
| Default provenance bytes and hash/full-plan bindings | exact omission bytes; three independent foreign hashes; valid foreign full plan | pass; protocol-bound serialization, safety-bound bindings |
| Simulated worker source / helper policy | ten repaired cases with production guards retained | pass; test-only |
| Existing pixel-as-side argument | unchanged configurable pixel envelope; listener retains side validation | existing residual; configurable value, no new literal/default |
| Worker frame boundary | real encode/read/parse/parent; independent real worker-body reproduction | pass; mock_contract |
| editor_client boundary | real client parser with in-memory MultipartResponse | pass; mock_contract |
| Report boundary | `_read_model` on synthetic A base/service reports and independent provenance | pass; codec evidence, no qualification/rebinding |
| HTTP boundary | actual response extension construction and parser, dict/SDK carrier; foreign hashes refused | pass; in-memory mock_contract, no socket/provider request |
| Strict scalars/Literal/extra fields | 215 independent refusals; changed properties under explore | pass |
| Default request/prompt/candidate parity | reviewed runtime delta changes no serialization or request/prompt builder; existing default controls and new omission assertion pass; independent default frame passes | pass in delta scope; earlier differential not replayed |
| Production B | independent real worker body refuses before load; existing backend/endpoint/client/diagnostic-entry refusal tests pass | pass; fail-closed |
| Configuration impact/research/handoff | attempt-3 prerequisite sections and row-by-row audit present; all new strict=False flags classified; no profiles/resource choices changed | pass |
| Lifecycle / platform | synchronous worker finally-unload exercised with doubles; Windows CPU run only | physical lifecycle / Linux live not_run |

The first eleven rows independently check the attempt-3 audit values; the existing pixel-as-side row remains the PM-triaged non-blocking residual. Profile examples are unchanged, as are model/provider/artifact identity, endpoint/path, device/dtype/resource, concurrency, inference, seed, retry/deadline, cache/output and lifecycle settings. No new operational override is needed. All retained changed-path literals are protocol-bound, safety-bound or test-only; no new artifact identity or hidden material default.

## Commands and evidence

Small reproducibility report: `.tmp/review-a3-sol/evidence.json` contains final logs, mutant results with asserted copied origins, and exact review runner/guard/probe/mutant source. Temporary source copies and generated fixtures are removed separately.

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (**Python 3.12.10**, pip under that venv, **Pydantic 2.13.5**); environment stayed read-only. Every run set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, selected source on `PYTHONPATH`, and TEMP/TMP/TMPDIR under `.tmp/review-a3-sol/temp`. Hypothesis/cache paths were owned local paths; offline flags were set. Pytest used `-o pythonpath=<selected-src> -p no:cacheprovider -p review_guard`, `--tb=short -q` and local basetemp. Each test asserted its source origin; child startup checked the import spec without loading heavy dependencies. Application socket connects were blocked; Windows stdlib socket-pair internal IPC was allowed.

| Actual command / selection | Result class and outcome |
|---|---|
| `.tmp/review-a3-sol/run.ps1 -Mode suite-fixed`: exactly the eight brief-listed unit files, `-n 2`, basetemp `suite-fixed` | unit/mock_contract: **574 passed, 4 skipped**, 36.74 s |
| `run.ps1 -Mode explore -Nodes @('tests/unit/test_qwen_condition_size.py::test_json_array_geometry_keeps_scalar_elements_strict','tests/unit/test_qwen_condition_size.py::test_sizing_json_round_trip_property_preserves_policy_and_order')`, `--hypothesis-profile=explore`, `-n 2` | property/unit: **2 passed**, 5.93 s; registered explore profile has 2000 examples per property, no database |
| `run.ps1 -Mode probe` | independent mock_contract: **215 strict refusals, 6 equal direct round trips, 4 worker cases** (default, A, referenced A, production-B refusal) |
| `run.ps1 -Mode mutants`: separate copied source and one QCS node per mutant, `-n 0` | **3/3 killed**, each exit 1 with expected assertion/protocol failure, no collection failure |
| `git diff --exit-code 2b17732..5aeb2b1 --` worker, example profile, HTTP client, qualification and provenance contract files | pass: both F2 production guards and F3 comparisons retained byte-for-byte within this delta |
| `git diff --check`; initial/final `git status --short` | pass; candidate initially clean, final intended tracked change is this report only |

Reviewer mutants (new faults, no author's mutant replay):

| ID | Fault / focused tracked node | Observed kill |
|---|---|---|
| R1 | Inner Size integers made coercible; `test_json_array_geometry_keeps_scalar_elements_strict` | loses `int_type` refusal; minimized example `False`; 1 failed, 5.48 s |
| R2 | Restore strict outer `condition_input_sizes`; `test_a_result_crosses_real_worker_frame_and_parent_decode[references0]` | nested `tuple_type` -> invalid worker result; 1 failed, 4.85 s |
| R3 | Make diagnostic boolean coercible; `test_diagnostic_json_arrays_round_trip_without_boolean_coercion[match_output]` | integer 1 accepted, DID NOT RAISE; 1 failed, 4.98 s |

Initial review-harness failures are not candidate findings: the first network guard blocked Windows internal socket-pair creation (536 passed, 4 skipped, 36 setup errors, 2 fixture failures). Correcting that guard produced the final green selection. Standalone replay setup also needed the repository root on PYTHONPATH and `backend_id` on the uninitialized parent double; both were corrected before the successful reproduction. Prevention: distinguish internal IPC from application transport; fully initialize doubles before using real methods.

## not_run and residuals

- **Skipped:** four unchanged pinned Qwen processor parity nodes; approved files absent. No download or substitute.
- **not_run:** other test files/full suite; lint/format/mypy (no concrete suspicion); author's mutants and earlier review/differential/attack replays; real worktree-venv compute-child lifecycle; model/GPU/provider/cloud/network calls including documentation; installs; live A/B; Linux live/multi-GPU; visual quality/preservation/performance qualification; evidence rebinding; commit/push.
- **Unchanged PM-triaged residuals:** validator error-code loss on extreme ratios, permissive pixel-as-side bound, 422 classification of server observation failures, B accepted at config then refused per request, operator publication/validation ordering. Startup-budget tokenizer movement and stricter capability matching still need later requalification. These were not expanded into delta fixes.
- **Cleanup:** contained native-PowerShell removal completed: **90,176,827 bytes (86.00 MiB)** reclaimed, 5,242 files / 3,959 directories across 217 owned roots; zero links, zero failed targets. Only the small `evidence.json` and `cleanup.json` reports remain under `.tmp/review-a3-sol/`. Newly generated test roots were identified against the before-run inventory; real models/venv/secrets/runs evidence and other task scratch were excluded. All review-owned test/probe/mutant sessions completed; no service or compute subprocess was started by this review.
- Evidence packaging initially stalled before any deletion; interrupted that owned shell, replaced PowerShell-decorated `Get-Content` strings with plain `File.ReadAllText` strings, then packaging and cleanup completed in 5.58 s. Prevention: pack plain text into JSON, avoiding recursive serialization of PowerShell file/provider metadata.

## Handoff

- **Current status:** REVIEWING, READY for the specified CPU/source delta; no open finding in changed lines.
- **What was already done:** independently confirmed F1 JSON interoperability/strictness, all ten F2 cases, F3 isolated comparisons, default parity in delta scope and production B refusal. Authorized selection/explore/probes pass; three new reviewer mutants killed.
- **What the next agent must do:** PM handles integration and acceptance documentation/lesson recording; preserve old evidence and authorize fresh qualification at frozen source separately. Read this report and the attempt-3 handoff; live acceptance remains pending.
- **What must not be repeated:** full/broad suites, previous reviews/differentials/attacks, author's mutants, worktree-venv workarounds, secret access, network/model/GPU/provider calls without new authorization, evidence rebinding, default changes or production B enablement. This review has no commit/push authority.

VERDICT: READY
