> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 B3 lease budget: opt-in best_effort policy and the round-3 F1/F2 fixes (decision 150)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high (tier 2, high-risk: GPU lifecycle and evidence semantics). Pre-mortem first by a fresh Claude Opus 5.5 (decision 130). Review: fresh Sol 6.1 plus Opus 5.5 (high-risk).
- **Branch and worktree:** `r2-b3-best-effort-20261006` at `.tmp/worktrees/r2-b3-best-effort`, based on `main` `7669023`. The PM commits; the Codex sandbox cannot write the Git index.
- **Merge timing:** only after WP8 run `wp8-final-q` is sealed. WP8 freezes a package-wide implementation closure, so no `src` change lands on `main` during that run.

## Background

The harness fix (`tasks/R2_QWEN_B3_HARNESS_FIX_TASK.md`, attempt 3, merged `61eecac`) validates B3 server lease budgets per shared GPU ID with two safety rules: each waiter's wait covers every other holder's server hold (`wait >= other.hold`), and stays strictly below its own deadline (`wait < own.deadline`). It proves that four GPU services on one GPU cannot satisfy both rules, so the user's single 8 GB GPU B3 run is refused with `shared_gpu_lease_budget_unsatisfiable`.

Round-3 review left these open (all fail-closed today):
- **F1 (Sol P2):** a VLM or embedding server keeps its lease while another of its requests is active (`QwenServerSupervisor` lease counting in `qwen_service.py`; the embedding server has the same pattern), so overlapping callers extend the hold past the computed per-request bound. The computed hold covers one contention, not a chain.
- **F2 (Sol P2):** the SAM waiter deadline in `server_lease_budgets` (`b3_cluster_smoke.py`) uses the server end-to-end ceiling (600 s) instead of the caller probe deadline that actually bounds the B3 waiter (420 s).
- **Opus P3 notes:** reason naming; only the first violating pair is reported; `raw["editor"]["gemini"]["enabled"]` raises `TypeError` when `gemini` is null (near the overlay code); multi-hold waits.
- **Opus design note:** add `lease_budget_policy: guaranteed | best_effort` (default `guaranteed`).

## User decision 150

Implement the opt-in `best_effort` policy in R2, fix F1 and F2 in R2, then rerun B3 live on the single 8 GB GPU with `best_effort`.

## Required behaviour

1. **`lease_budget_policy` in `LauncherSettings`**, a required-or-defaulted enum `guaranteed | best_effort`. The default is `guaranteed` and is documented in the example.
   - `guaranteed`: today's rules, with F1 and F2 fixed. Unsatisfiable layouts are still refused before scratch or runtime creation.
   - `best_effort`: keep `wait < own.deadline` for every waiter (a safety invariant: a wait must never outlive its own deadline). Do not require `wait >= other.hold`. Report every pair that is not covered (all of them, not only the first) as a structured, allowlisted list in the report.
   - Every B3 report records `lease_budget_policy` and `lease_budget: guaranteed | not_guaranteed`. A `best_effort` run is never labelled guaranteed, even when its pairs happen to be covered.
   - A lease wait timeout under `best_effort` ends the affected probe as a typed, allowlisted incomplete outcome (for example `lease_wait_timed_out`, naming the fixed service identities). It never counts as a pass, and it never relaxes ownership, teardown, ACL, TLS or GPU-return checks.
2. **F1, inside `b3_cluster_smoke.py`.** Derive a hold bound that covers overlapping callers for VLM and embedding. Use the number of B3-owned callers that can overlap on that service, from validated launcher and profile settings (probe concurrency, admission or capacity limits). Never use a hidden constant. If no finite bound can be derived from validated settings, `guaranteed` must refuse with an allowlisted reason, and `best_effort` must report the pair as not covered.
3. **F2.** Derive the SAM waiter deadline from the caller probe deadline that actually bounds the B3 SAM caller, clamped by the server limit. Recheck every other service's waiter deadline for the same class of bug (server versus caller) and record the sibling sweep.
4. **Opus P3s.** Fix the `gemini: null` TypeError, and report all violating pairs. Rename reasons only if the rename stays allowlisted and backward-compatible for stored reports.
5. **Examples.** Keep the shipped distinct-GPU example `guaranteed` and valid. Add a tracked single-GPU example, `scripts/b3-launcher.single-gpu.example.json` plus any needed profile notes. All GPU services use GPU 0, `lease_budget_policy: best_effort`, and waits are chosen so that `wait < own.deadline` holds. The dry run must validate and report `not_guaranteed` with the uncovered pairs.
6. **Hash scopes.** Do not edit `gpu_lease.py`, `qwen_service.py`, `openai_embeddings.py`, `owned_service_events.py`, `owned_service_diagnostics.py`, `sam3_service.py`, or any other file listed in the implementation hash scopes of `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` or `gemini_reference_smoke.py`. Editing one stales the qualified evidence. If a correct fix needs one, stop and report it with proof.

## Configuration impact

- New setting `LauncherSettings.lease_budget_policy` (enum, default `guaranteed`), validated in `b3_cluster_smoke.py`.
- Shown in `scripts/b3-launcher.example.json` (guaranteed) and the new `scripts/b3-launcher.single-gpu.example.json` (best_effort).
- The F1 overlap count and the F2 caller deadline are derived from existing validated settings; name each source path in the audit.
- No model, provider, device, precision, geometry, inference, path or lifecycle policy change.

## Tests

- Unit tests and a Hypothesis property for both policies: `guaranteed` refuses exactly when some pair is uncovered or some wait reaches its own deadline; `best_effort` refuses only on the own-deadline rule and reports exactly the uncovered pairs.
- F1 overlap bound and F2 caller deadline, each with exact boundary tests and a non-default override test.
- Single-GPU example dry run, shipped example unchanged, `gemini: null`, all-pairs reporting, and report labels.
- A typed lease-timeout outcome test using labelled doubles.
- Targeted mutants (3-6) on the changed lines only.
- Run only the B3 consumer modules (`tests/unit/test_b3_cluster_smoke.py`, `test_b3_acl.py`, `test_b3_correction_setup.py`) plus any new test file. Use `-n 2`, `-p no:cacheprovider`, and basetemp under `.tmp/b3be/`. Also run ruff, ruff format, flake8 (`src tests`) and mypy. Never the full suite.

## Rules

- Canonical `.venv` read-only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; assert the worktree `image_correction` import origin. TEMP, TMP and caches go under the worktree `.tmp/b3be/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access. No commits; the PM commits. Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` or `tasks/IMPLEMENTATION_PLAN.md`.
- Clean up your scratch; keep only the small reports you cite.

## Handoff

Append "Attempt 1" here with: result, invariants stated, pre-mortem table mapped to tests, sibling sweep, checks table, mutants, Configuration audit (one row per changed value, with its literal class), not_run, and the four labels.

## PM rulings after the pre-mortem (2026-10-06)

The attack catalogue is `tasks/R2_B3_BEST_EFFORT_PREMORTEM.md`. Turn every row into a tracked test-table entry in attempt 1 (or state why a row is covered by an existing test), and design to its two fail-closed invariants. These rulings override the sections above where they differ.

1. **File names (issue 2).** The embedding lease holder is `managed_embeddings.py` / `embedding_server.py`, not `openai_embeddings.py`. `managed_embeddings.py`, `embedding_server.py`, `vlm_gateway.py` and `config.py` are also hash-scoped: do not edit them, and add no new service-profile field.
2. **F1 (issue 3, A1-A5).** Use the fail-closed design. A VLM or embedding hold is `unbounded` whenever more than one B3-owned request can reach that service in one busy period, counting admission orphans and idle chaining. Derive the count from validated launcher and profile settings (`job_count`, concurrency, probe counts), never from the `jobs` list. Under `guaranteed`, an unbounded hold on a shared GPU refuses; under `best_effort`, it is reported as kind `hold_unbounded`.
3. **F2 (issue 4, A13-A17).** Each waiter deadline is the minimum over every B3-owned caller deadline that bounds it, clamped by the server limit; coverage uses `min(W, D)`. Record the per-service sweep table (server-wait bound versus observing-caller bound). Unbounded SAM queue time means `guaranteed` does not claim coverage (kind `queue_unbounded`).
4. **Shipped example (issue 5, D7).** Shipped waits may change. They are configurable values; record each change in the audit and update the scripts README table. The shipped distinct-GPU example must stay valid and `guaranteed`.
5. **Multi-hold (issue 7, A6).** `guaranteed` uses the sum rule: `min(W, D) >= sum of holds` of all co-sharers on any common GPU. `best_effort` reports kind `multi_hold` where the pairwise check passes but the sum does not.
6. **Report labels (issue 8, B2, B3x, E1).** `lease_budget` is one of `guaranteed`, `not_guaranteed`, `not_evaluated` (refused before or during budget evaluation, or not reached), or `not_recorded` (read-only meaning for stored reports without the field). Keep `b3-cluster-smoke-v1` with additive optional fields, update `docs/deployment.md` to say so, and make a missing field read as `not_recorded`.
7. **Detection and outcomes (issues 9 and 10, B7-B10, C1).** A lease timeout is typed only from an observed rise in the waiter's `service-info.gpu_lease.timeouts_total`; an ambiguous 429 or backend error is `failed`, never `incomplete`. A `best_effort` run may end `boundary_observed` only if every per-service counter was observed and none rose. A lease-timeout `incomplete` requires every ownership, TLS/ACL, port, GPU-return and scratch proof; otherwise the run is `failed`. The CLI exit codes stay as they are, but stdout adds the policy, `lease_budget` and the uncovered-pair count.
8. **Refusal before scratch (issue 6, D4).** One pure budget function runs before `OwnedScratch.create` in both the CLI and the `run_cluster` paths.
9. **Single-GPU example (issue 11, D6).** Add tracked single-GPU service profiles (for example `configs/services/*-b3-single-gpu.example.yaml`) with every GPU service on GPU 0, plus `scripts/b3-launcher.single-gpu.example.json`. The dry run reports `not_guaranteed` with the full pair list, and `W < D` for every waiter.
10. **Mixed violations (issue 12, B5).** Reason precedence for `guaranteed`: own-deadline violation, then `shared_gpu_lease_budget_unsatisfiable`, then `lease_timeout_below_probe_hold`. The full pair list goes in a new structured field; the legacy `lease_budget_services` keeps the first pair.
11. **Non-finite values (A7, A8).** Coverage is an allowlist: only finite values that satisfy the inequality count as covered. Reports never carry `inf` or `NaN`; they use a `kind` value instead.

## Attempt 1

### Task brief (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** B3 best-effort lease budgets, F1/F2 and counter evidence.
- **Responsible role:** Implementer; Codex GPT-6.1 Sol, high effort, attempt 1 as assigned.
- **Task difficulty and assigned model:** Tier 2, high-risk lifecycle/evidence work; no delegation.
- **Reasoning effort and reason:** High; fail-closed arithmetic, caller/server bounds and cleanup evidence.
- **Preloaded skills:** None; repository source and scoped CPU tools only.
- **Objective:** Implement decision 150 with all eleven post-pre-mortem PM rulings.
- **Current status:** PLANNING.
- **What was already done:** Read rules, brief/rulings, complete catalogue, lessons and harness attempt 3; inspected B3 consumers and hash-scoped lifecycle code read-only.
- **Scope and affected files:** Only the user-allowlisted B3 runtime/tests/examples/docs and this handoff.
- **Expected output:** Code, tracked adversarial tests, two launcher examples, single-GPU profiles, scoped reports and complete audit.
- **Acceptance criteria:** Both invariants below, every catalogue ID mapped, scoped tests/static checks, 3-6 targeted mutants and scratch cleanup.
- **Constraints and security cautions:** Canonical Python read-only; no installs, external network, GPU, live services, real credentials, secrets inspection, hash-scope edits, full suite, Git mutations or PM state-file edits.
- **What must not be repeated:** Old pairwise-only guarantee, caller-list counting, server-only waiter deadlines, HTTP-code timeout inference or cleanup masked by first failure.

### Configuration impact

`LauncherSettings.lease_budget_policy` is a strict `guaranteed | best_effort` enum with the compatibility default `guaranteed`, in `b3_cluster_smoke.py` and both launcher examples. Existing per-service waits change to explicit values below the earliest observing caller deadline; the global wait remains their configured cap. Existing profile paths and GPU device fields are selected by new single-GPU copies; no service schema field is added. Holds use validated `job_count`, concurrency and probe counts, never `jobs`, and retain unbounded classifications for caller chains, embedding drains and SAM queueing. Waiter bounds use validated VLM startup/gateway/client/planner/job deadlines, SAM server/probe/correction support deadlines, editor server/probe/route/qualification deadlines, and embedding server/API/knowledge client/job deadlines. No model/provider/artifact, dtype, geometry, inference or lifecycle policy changes. New report labels, kinds, identities and counter projections are protocol-bound; finite coverage, no timeout guessing, and cleanup gates are safety-bound.

### Plan

1. Add one deterministic pure budget evaluator; refuse before scratch in both entry paths; retain full structured gaps and legacy first-pair diagnostics.
2. Derive conservative chain/queue classifications and the per-service minimum caller/server deadline; guard optional overlay shapes before scratch.
3. Observe allowlisted timeout counters before/after work and before teardown; classify probes and aggregate outcomes without weakening cleanup.
4. Add strict report invariants, adversarial/oracle tests and examples/docs; run authorized checks and targeted copied-source mutants.
5. Self-review every catalogue/ruling/audit row; retain small reports, remove owned scratch and finish the four-label handoff.

### Completion report

- **Result:** IMPLEMENTED / READY FOR INDEPENDENT CODE REVIEW within the authorized CPU/source scope; **handoff cleanup gate BLOCKED by automatic tool policy**. Actual branch `r2-b3-best-effort-20261006`, HEAD `c1e00b0461ddd6283bcd72ca26c2c65e41342a39` (the PM catalogue/rulings commit after the brief base). No commit or push. Final checks and cleanup totals are recorded below.
- **Changes:** Strict opt-in policy; one pure evaluator before scratch in CLI/API; deterministic directed gap list and legacy first pair; chain/drain/queue refusal; minimum caller/server deadlines including placement refinement; null Gemini and unsupported-shape preflight; counter-only timeout typing; sealed probe records; unchanged resource/security gates; both examples and the additive v1 report contract.
- **F1:** Validated job/probe counts are lower bounds on requests, not busy-period upper bounds. Every valid B3 launcher has at least two jobs, so VLM holds are unbounded even at admission one. Embedding load/encode drains are unbounded independently of that count. Admission orphans, batch windows and idle overrides cannot manufacture a finite hold. No hash-scoped lifecycle code changed.
- **Two invariants as implemented:**
  1. `guaranteed` requires finite positive `W < D` for every waiter, and `min(W,D) >= sum(H)` over all intersecting co-sharers, with every hold finite and queue coverage proven. Any violation refuses before `OwnedScratch.create`; own-deadline violations precede impossible intervals, then feasible short waits. Non-finite/unbounded values become allowlisted kinds, never JSON numbers.
  2. `best_effort` accepts budget evaluation only with finite positive `W < D`, always reports `not_guaranteed`, and emits the complete uncovered directed list. A passed probe has no observed waiter counter rise. A typed timeout requires an independently observed rise; cluster timeout `incomplete` additionally requires every ownership/authentication/port/GPU/scratch proof, otherwise `failed`. Best-effort boundary observation requires all final counters observed and zero. Unknown is not zero.
- **Feasibility:** All-on-0 has 12 uncovered directed pairs. Distinct IDs impose no cross-service hold constraints and remain guaranteed. No claim of measured inference, capacity, throughput, performance or visual quality is made.

### Catalogue-to-test table (all 58 IDs)

`N` = `tests/unit/test_b3_best_effort.py`; `O` = `tests/unit/test_b3_cluster_smoke.py`; `C` = `tests/unit/test_b3_correction_setup.py`. Names below omit the `test_` prefix. Pure properties run with the repository's derandomized `ci` profile; no sleeps/clock tolerance enter budget arithmetic.

| ID | Tracked test / coverage |
|---|---|
| A1 | N `chain_orphans_idle_and_drains_remain_unbounded`; busy-period schedules cannot produce a finite bound once the validated request lower bound exceeds one |
| A2 | N `chain_orphans_idle_and_drains_remain_unbounded`: empty/filled jobs produce identical budgets |
| A3 | N `chain_orphans_idle_and_drains_remain_unbounded`: admission one still unbounded; read-only gateway/supervisor inspection proves orphan retention |
| A4 | N `chain_orphans_idle_and_drains_remain_unbounded`: idle 0/10 s and admission 1/2 |
| A5 | N `chain_orphans_idle_and_drains_remain_unbounded`: embedding always unbounded; read-only drain/acquire inspection |
| A6 | N `exact_boundary_sum_and_own_deadline`, `budget_oracle_all_pairs`: sum versus pairwise |
| A7 | N `budget_oracle_all_pairs`: NaN/infinity/None under both policies |
| A8 | N `single_gpu_example_and_cli_round_trip`, `passed_probe_rejects_counter_rise_and_non_finite_report` |
| A9 | N `exact_boundary_sum_and_own_deadline`, `caller_deadline_sweep`, `sam_probe_deadline_override_clamps_correction_and_server`; O `b3_shared_gpu_pairwise_boundaries` |
| A10 | N exact-boundary test and literal self-review: no epsilon, exactly representable sum values |
| A11 | N `budget_oracle_all_pairs`: multi-GPU intersection oracle |
| A12 | N `single_gpu_example_and_cli_round_trip`, `budget_oracle_all_pairs`: exactly 12 unique directed pairs |
| A13 | N `caller_deadline_sweep`, `sam_probe_deadline_override_clamps_correction_and_server`, `caller_bound_nondefault_profile_override` |
| A14 | N `chain_orphans_idle_and_drains_remain_unbounded`, `budget_oracle_all_pairs`: queue-unbounded classification |
| A15 | N `caller_deadline_sweep`, `caller_bound_nondefault_profile_override`; O `probe_reason_mapping_every_fixed_code`, `correction_job_producer_keeps_http_identity_and_deadline_reason` |
| A16 | N caller sweep/route override; O producer deadline tests and `probe_reason_mapping_every_fixed_code` |
| A17 | N caller sweep/knowledge-client override; O `embedding_qualification_keeps_failure_provenance` |
| A18 | O `unchanged_shipped_example_dry_run_with_labelled_doubles`, `shipped_distinct_gpu_waits_fit_own_deadlines`; N both-policy lifecycle test |
| B1 | N `report_labels_fail_closed`, `both_policies_preserve_lifecycle_and_observation` with disjoint GPUs |
| B2 | N `historical_report_missing_fields_and_old_reason` |
| B3x | N `report_labels_fail_closed`, `budget_refusal_cannot_be_guaranteed`, `refusal_before_scratch_api_and_cli` |
| B4 | N `budget_oracle_all_pairs`, `single_gpu_example_and_cli_round_trip` |
| B5 | N `mixed_reason_precedence_and_first_pair`; pure oracle also covers mixed violations |
| B6 | N `budget_oracle_all_pairs`, `exact_boundary_sum_and_own_deadline` |
| B7 | N `probe_timeout_counter_normal_return_or_ambiguous_http`, `passed_probe_rejects_counter_rise_and_non_finite_report` |
| B8 | N `probe_timeout_counter_normal_return_or_ambiguous_http`, `cluster_timeout_requires_every_proof[ambiguous_http]`, `counter_projection_unknown_and_replica_deduplication` |
| B9 | N `cluster_timeout_requires_every_proof`: normal-return correction double increments SAM counter; final read forbids boundary observation |
| B10 | N `cluster_timeout_requires_every_proof[missing_counter]`, counter projection test |
| B11 | N probe timeout test: fixed timeout/sharing fields, disjoint topology has no sharing attribution; gap model rejects `cause` kind |
| B12 | N `historical_report_missing_fields_and_old_reason`; existing Reason literals retained |
| B13 | N `service_identity_and_gap_allowlists`; O reason allowlist walk retained |
| B14 | N `single_gpu_example_and_cli_round_trip`, `refusal_before_scratch_api_and_cli` |
| C1 | N `cluster_timeout_requires_every_proof`: unreaped trees, handle-close errors after reaping, GPU, ports, scratch and TLS failures stay failed |
| C2 | O `abort_stops_children_promptly_and_no_queued_submission`, `late_worker_failure_starts_teardown_promptly`, `snapshot_aborts_running_probe_and_blocks_late_update`; N probe timeout double. Exceptions retain the existing shared abort/teardown path; a normal return with a counter rise is sealed incomplete, never passed |
| C3 | N `both_policies_preserve_lifecycle_and_observation[ignore]`; O mailbox/descendant reaping tests |
| C4 | N both-policy GPU-leak case and cluster proof GPU case; O GPU tolerance override |
| C5 | N cluster unreaped case; O `cleanup_failure_preserves_run_for_still_running_child`, `unverified_launch_preserves_scratch` |
| C6 | N probe timeout sibling sweep (SAM/editor/embedding, normal/error return); N `typed_wrapper_without_counter_proof_is_failed`; O embedding qualification failure provenance. The separately owned editor qualifier may have no observable outer counter; it fails rather than inferring a timeout from its wrapper/error |
| C7 | N both-policy missing-observation/device/forced-reap cases; O `idle_checks_mode_and_empty_holders_only` retained |
| D1 | N `policy_omitted_defaults_guaranteed`; README compatibility default |
| D2 | N `policy_strict_invalid` |
| D3 | N shared-layout refusal and single-GPU best-effort dry run; identical pure budgets tested under both policies |
| D4 | N `refusal_before_scratch_api_and_cli` forbids creation in both entry paths |
| D5 | N `optional_overlay_shapes`: null Gemini preserved; missing/null planner and missing required policy/SAM/route refuse through the existing schema before scratch |
| D6 | N `single_gpu_example_and_cli_round_trip`: all profile GPU IDs `(0,)`, 12 gaps, valid waits |
| D7 | O shipped dry run/wait tests; revised launcher/README explicit values |
| D8 | N counts/override/boundary tests; literal classification below |
| D9 | O optional SAM/common-path default tests; N optional-shape refusal and validated count derivation |
| D10 | O `every_service_wait_map_value_reaches_overlay`; best-effort uses the same overlay construction with no wait adjustment |
| E1 | N historical/read-write round trip; deployment report contract retains optional additive v1 fields |
| E2 | N two dry-run gap lists identical; oracle input-order invariance. Whole reports retain honest unique run IDs/reclaimed-byte counts, not artificial byte equality |
| E3 | N pure exact/nextafter tests; arithmetic has no wall-clock dependency |
| E4 | O `private_material_never_written_to_report`; N gap/service allowlists and dry-run JSON round trip; existing `_checked_json` used unchanged |
| E5 | N `budget_oracle_all_pairs`: shuffled mapping order, default derandomized `ci` profile |
| G1 | N `service_identity_and_gap_allowlists`; O budget-name refusal |
| G2 | N label property and cluster proof matrix; O success/failure report paths; strict final write/read validation |
| G3 | Source self-review: new validation uses explicit errors, no `assert` |
| G4 | N `optional_overlay_shapes`; required shape/private-port guards precede scratch |

### F2 per-service sibling sweep

All sources are effective validated profile/launcher fields, not raw YAML. All B3 observation windows clamp their request horizon by the configured job/probe deadlines; smaller transport polling deadlines do not shorten server-owned holds.

| Service | Server wait / holder bound | Observing caller bounds | Example `D`, `W` | Test |
|---|---|---|---|---|
| VLM | Wait bounded by startup and gateway; hold chain unbounded | Correction `vision.request_timeout_seconds`; planner request minus cleanup; enabled placement `request_timeout_seconds`; correction planning stage; launcher `jobs_seconds` | 60, 30 s | N caller sweep/profile override/count tests |
| SAM | Earliest supplied request deadline clamped by server end-to-end; max caller hold plus worker shutdown/kill; queued remaining time unproven | `sam_probe.deadline_seconds`; correction segmentation end-to-end and support stage; launcher jobs | 300, 240 s | N SAM/probe/support overrides; O cleanup/server overrides |
| Editor | Server end-to-end plus worker shutdown/kill owns the hold; lease uses earliest work-item deadline | `editor_probe.deadline_seconds`; every correction Images Edit route; candidate stage; launcher jobs. The keyed qualification reuses that correction binding. Its separate service negative deadline control expires in the batching window and is not a cluster contention waiter | 300, 240 s | N caller/route sweep; O server/cleanup override |
| Embedding | Acquisition uses configured wait without an absolute deadline; load/encode drain has no proven hold bound | Managed inference, embedding API, knowledge embedding client/API and launcher jobs bound observation, not guaranteed drain/lease ownership | 60, 30 s | N knowledge override/unbounded hold/counter tests |

Read-only evidence: `qwen_service.py` lease counting and startup cap; `vlm_gateway.py` forwarding thread/admission; `sam3_service.py` earliest request deadline; `editor_service.py` earliest batch deadline; `managed_embeddings.py` batch window/drains/idle chaining; `embedding_server.py` API timeout; `audit_service.py` placement call timeout; `qwen_client.py` per-call minimum; `correction_production.py` SAM client timeout; `requirement_planner.py` work deadline. New code uses only already present Pydantic/model, pathlib, math and Runtime interfaces; selected environment versions are Python 3.12.10, Pydantic 2.13.5, pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, flake8 7.3.0, mypy 2.3.1 and pip 25.0.1. Import origin and canonical executable were verified; no dependency change.

### Checks and commands

All Python commands use `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `B3_EXPECTED_SRC=<worktree>/src`; `TEMP/TMP/TMPDIR`, Hypothesis storage, Ruff and mypy caches are beneath `<worktree>/.tmp/b3be/`. The temporary PowerShell wrapper only sets these values and invokes that executable; it is removed at cleanup.

| Check | Actual command (after canonical Python) | Result / report |
|---|---|---|
| B3 consumers | `-m pytest tests/unit/test_b3_cluster_smoke.py tests/unit/test_b3_acl.py tests/unit/test_b3_correction_setup.py tests/unit/test_b3_best_effort.py -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/b3be/tests-accepted` | 378 passed, 2 platform skips; `reports/tests-accepted.txt` |
| Interrupt/cleanup observation delta | `-m pytest tests/unit/test_b3_cluster_smoke.py tests/unit/test_b3_best_effort.py -k "best_effort or failure_exit_paths_teardown or abort_stops_children_promptly_and_no_queued_submission or snapshot_aborts_running_probe_and_blocks_late_update or after_sample_oserror" -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/b3be/interrupt-delta` | 88 passed; `reports/interrupt-delta.txt`; includes all catalogue tests and existing interruption/abort paths |
| Strict proof-boolean delta | `-m pytest tests/unit/test_b3_best_effort.py -k "report_proof_booleans_are_strict or test_source_origin" -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/b3be/proof-types` | 5 passed; `reports/proof-types.txt`; only new wire booleans become strict, historical absent fields remain readable |
| Ruff | `-m ruff check src tests scripts` | Passed; `reports/ruff-check.txt` |
| Format | `-m ruff format --check src tests scripts` | Passed, 443 files; `reports/ruff-format.txt` |
| flake8 | `-m flake8 src tests` | Passed; `reports/flake8.txt` (explicit exit code) |
| mypy | `-m mypy --cache-dir .tmp/b3be/mypy` | Passed, 172 source files; `reports/mypy.txt` |
| Protected source scope | AST inventory of all implementation hash-scope lists plus the ten explicit forbidden modules, SHA-256 compared to `git show HEAD:<path>` | 154/154 identical; `reports/hash-scope.json`; B3 module is outside those lists |
| Diff / scope / literal self-review | `git diff --check`, allowlist path inventory, changed-path literal classification | Passed; `reports/self-review.json` and `reports/diff-check.json` |

Early development checks found obsolete pairwise/wait expectations, an imported helper-name mistake, cross-field-invalid test fixtures, flake8 fixture import diagnostics and a counter-reader interrupt problem. They were corrected as classes: update the sum/caller-bound test oracles, preserve all coupled profile validation, import fixtures through the harness module, and make observation failure unable to interrupt cleanup. Before-work interrupts still propagate; only finally/teardown counter reads suppress a repeated interrupt. The final focused delta covers both phases. New proof booleans reject string/integer coercion. Failed intermediate runs are not acceptance evidence. The final self-review added a reproduced handle-close-after-reaping failure: a retained primary reason hid cleanup failure despite positive tree/port/GPU/scratch flags (`reports/close-proof-before.txt`). The fix records explicit `cleanup_completed` and seals timeout incomplete only when it is true. This runtime delta justifies the final consumer/static recheck and M6 replay; M1-M5 targets and focused test functions did not change.

### Targeted mutants

Six distinct changed-line mutants killed: strict own-deadline edge, inclusive sum edge, sum-to-max co-sharer coverage, chain classification, counter-rise direction and cluster cleanup gate. Each uses copied `src` beneath `.tmp/b3be/mutants/<id>`, only its focused B3 test plus `test_source_origin`, `-n 2 -p no:cacheprovider --no-cov`, `-o pythonpath=<copy>/src`, a copy-local basetemp and explicit parent/worker import-origin assertions. M1-M5 results reuse unchanged target lines and focused test functions after the cleanup/interrupt/strict-field delta; M6 alone was replayed because the cleanup proof changed. No broad/old unrelated mutant replay. Reports are relative to `.tmp/b3be/`.

| ID | Mutation | Focused test | Result |
|---|---|---|---|
| M1 | Own deadline `<` -> `<=` | N exact boundary | killed; `reports/M1-own-deadline.txt` |
| M2 | Inclusive sum `>=` -> `>` | N exact boundary | killed; `reports/M2-inclusive-sum.txt` |
| M3 | Co-sharer `sum` -> `max` | N exact boundary | killed; `reports/M3-co-sharer-sum.txt` |
| M4 | VLM chain threshold defeated by job count | N chain/idle/admission sweep | killed; `reports/M4-chain-bound.txt` |
| M5 | Counter rise direction `>` -> `<` | N timeout counter normal/error return | killed; `reports/M5-counter-rise.txt` |
| M6 | Bypass cluster cleanup predicate | N cluster proof matrix | killed initially and replayed against final proofs; `reports/M6-cleanup-gate-final.txt` |

`reports/mutants.json` preserves the earlier source/candidate hashes and six results; `reports/mutants-final.json` binds the final source and M6 replay. The M6 original log remains because the original manifest cites it. The copied-source parent and xdist worker origins passed; every kill was a focused semantic failure, not a source/import error.

### Configuration audit

Rows describe every changed operational value or derived behavior. `L` means both launcher examples; `S` means the four new single-GPU service profiles; schemas are unchanged except the launcher enum. All other copied model/provider/dtype/RAM/VRAM/workers/geometry/steps/guidance/strength/seed/retry/path/lifecycle values remain explicit and identical to the existing B3 profiles.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| New policy / compatibility default | `LauncherSettings.lease_budget_policy` | Strict two-value Literal; missing defaults guaranteed | L explicit guaranteed/best_effort | N policy omitted/invalid, oracle and shared-example override | configurable |
| VLM wait 480 -> 30 s | `service_lease_timeout_seconds.vlm` | Finite positive, map exact/capped, W < minimum D | L | N caller sweep; O every-service wait override | configurable |
| SAM wait 480 -> 240 s | `service_lease_timeout_seconds.sam3` | Same, strict own deadline | L | N SAM probe/caller edge; O wait override | configurable |
| Editor wait 420 -> 240 s | `service_lease_timeout_seconds.editor` | Same | L | N editor caller/route edge; O wait override | configurable |
| Embedding wait 480 -> 30 s | `service_lease_timeout_seconds.embedding` | Same | L | N knowledge caller override/edge; O wait override | configurable |
| Global cap / omitted-map semantics retained | `lease_timeout_seconds`, optional map | Finite positive <= 3600; no topology-blind hidden floor | L cap 480 s | O strict bounded-map failures and uniform-map fixture | configurable |
| Single VLM profile selection | `profile_paths.vlm` | Project-local configs, link/identity and standalone schema checks | Single launcher -> `vlm-b3-single-gpu.example.yaml` | N single-GPU round trip | configurable |
| Single SAM profile selection | `profile_paths.sam3` | Same | Single launcher -> `sam3-b3-single-gpu.example.yaml` | Same | configurable |
| Single editor profile selection | `profile_paths.editor` | Same | Single launcher -> `editor-sdxl-b3-single-gpu.example.yaml` | Same | configurable |
| Single embedding profile selection | `profile_paths.embedding` | Same | Single launcher -> `embedding-b3-single-gpu.example.yaml` | Same | configurable |
| Single report destination | `report_path` | Contained `.tmp`, no links/overwrite, scanned strict JSON | Single launcher `.tmp/b3l/reports/single-gpu-dry-run.json` | N CLI override `.tmp/cli.json`, round trip; O create-only refusal | configurable |
| VLM primary GPU 2 -> 0 | `vision.server_device` | Existing validated explicit CUDA topology | S VLM | N single topology; O configured-GPU override | configurable |
| VLM selected GPUs [2] -> [0] | `vision.server_gpu_devices` | Existing device-list/topology validation | S VLM | Same | configurable |
| SAM selected GPU [0] explicit in new profile | `segmentation.gpu_ids` | Existing CUDA IDs/count/worker schema | S SAM | N single topology; O configured-GPU override | configurable |
| Editor local GPU [1] -> [0] | `editor.local.gpu_ids` | Existing explicit worker/device schema | S editor | N single topology; O configured-GPU override | configurable |
| Editor service GPU [1] -> [0] | `editor.local_services.sdxl.gpu_ids` | Same; both layouts agree | S editor | Same | configurable |
| Embedding device CUDA3 -> CUDA0 | `knowledge.embedding.device_ids` | Existing explicit device/worker schema | S embedding | N single topology; O configured-GPU override | configurable |
| Busy-period request lower counts | `job_count`, validated `concurrency`, SAM/editor `request_count` | Launcher count/admission consistency; no reduction by concurrency or jobs list; one embedding probe | L counts 2/2/1/1 | N chain/count overrides with job counts 2/3/64, concurrency 3 and probe counts 2/3, empty/filled jobs | configurable |
| VLM chain classification | Validated lower count above one; gateway/supervisor lifecycle | No finite guarantee from admission caps or orphaned threads | Both B3 VLM profiles | N admission 1/2 and count overrides; shared refusal | safety-bound |
| Embedding drain/idle classification | Existing inference/API/admission/idle/batch/close settings | No configured absolute acquisition/drain bound, always unbounded | Both B3 embedding profiles | N idle 0/10 and count overrides; O idle/cleanup server overrides retain None | safety-bound |
| SAM queue classification | Existing request deadline/queue lifecycle | No proven positive remaining wait after queueing; shared gaps only | Both B3 SAM profiles | N oracle queue flag and chain assertions; shared VLM/SAM refusal | safety-bound |
| VLM minimum observing deadline | Server startup/gateway; correction vision, enabled planner work/placement, planning stage; launcher jobs | min of finite effective settings, no caller disconnect hold reduction | L D=60 s | N caller sweep and placement/planner/client overrides; O coupled gateway overrides | configurable |
| SAM minimum observing deadline | Server end-to-end; SAM probe; correction SAM/support; launcher jobs | min, strict wait edge; hold uses maximum served caller timeout plus cleanup | L D=300 s | N probe250/correction260/support250; O omitted schema/server/cleanup overrides | configurable |
| Editor minimum observing deadline / hold | Server end-to-end; editor probe; every correction route/candidate stage; launcher jobs; worker stop/kill | min for wait; server-owned hold unaffected by caller disconnect | L D=300 s, H=490 s | N caller/route override; O cleanup and server field overrides | configurable |
| Embedding minimum observation deadline | Managed inference/API; knowledge client/API; launcher jobs | min does not pretend to bound drain/acquisition | L D=60 s | N client40 override/caller equality; O API/server overrides retain unbounded hold | configurable |
| Directed gaps, kinds, identities, ordering | New `LeaseBudgetGap` and report/probe fixed fields | Distinct members, sorted unique nonnegative IDs, deterministic order, no arbitrary text | Dry-run reports | N pure oracle, allowlists, 12-pair round trip | protocol-bound |
| Report budget labels / old missing meaning | `ClusterReport` additive fields | Evaluated-policy consistency; no refused guarantee; old absence not_recorded | Both examples / deployment contract | N label property, old report and refusal tests | protocol-bound |
| Strict coverage arithmetic / sum / precedence | Pure budget evaluator | Finite allowlist, positive W < D, inclusive >= sum, no epsilon; disjoint holds excluded | Both topologies | N arithmetic oracle/nextafter/mixed tests; targeted mutants | safety-bound |
| Timeout observation and replica deduplication | Existing `service-info.gpu_lease.timeouts_total` | Strict nonnegative integer; unknown stays None, shared VLM snapshots deduplicated, rise only | Service/probe report fields | N strict counter projection and SAM/editor/embedding timeout doubles | protocol-bound |
| Budget evaluation evidence boolean | `ClusterReport.lease_budget_evaluated` | StrictBool, false when absent; consistency validator forbids unsupported guaranteed labels | Both report examples | N label property/refusal/strict proof-boolean tests | protocol-bound |
| Cleanup completion evidence boolean | `ClusterReport.cleanup_completed` | StrictBool or historical unknown None; true required for new success/timeout incomplete | Report contract | N cluster proof matrix including handle-close-after-reaping and strict proof booleans | protocol-bound |
| Internal observation phase | `read_lease_counter(..., during_cleanup=...)` call sites | Internal safety phase, not a user/deployment choice; pre-work interrupts propagate, finally/teardown cannot be interrupted by the observer | No profile field (lifecycle invariant) | N counter interrupt test; O interruption/abort regressions | safety-bound |
| Timeout outcome / cleanup proof | Existing ownership, TLS/ACL, port, GPU-return and scratch settings plus new fixed reason and explicit `cleanup_completed` proof | Passed prohibits observed rise; incomplete never overrides a missing proof; seal outstanding probes | Reports/CLI | N cluster proof matrix/both-policy lifecycle; O abort/reap tests | safety-bound |
| Optional Gemini/planner and required shape preflight | Existing correction models and profile schema; private-port selector | Null Gemini preserved; unsupported required omissions refuse before scratch | Existing correction profile | N optional-shape sweep and pre-scratch creation guard | safety-bound |
| Retained model/artifact identities in copied profiles | Existing model repository/revision/files/hash/platform fields | Unchanged approved identities; no acquisition/substitution | S copied byte values | Protected scope manifest, single-profile schema load | artifact-bound |
| Retained protocol literals in changed paths | Service/route IDs, report/diagnosis enums, JSON keys, approved directory categories, one embedding probe, two supervisor stop phases | Existing/new allowlists and wire contracts | Runtime/docs | Literal self-review; allowlist/oracle/round-trip tests | protocol-bound |
| Retained safety literals in changed paths | Zero/nonnegative counters, one-request chain threshold, strict positive waits, finite checks, cleanup predicates | Explicit fail-closed invariants, not deployment defaults | Runtime | Boundary/proof tests and mutants | safety-bound |
| Test fixtures / mutant operands / CPU bounds | Only labelled B3 tests and scratch runners | Synthetic inputs/dummy credentials; never production overrides | Tests | Scoped CPU run | test-only |

No changed literal is classified `defect`; no new service-profile field, hidden overlap factor, orphan allowance or epsilon is present. Remaining unchanged profile values are `configurable`; immutable approved model identity is `artifact-bound`. Existing source literals outside the delta retain their earlier classifications; operational defaults are not introduced by the new budget path.

### Handoff

- **Current status:** BLOCKED at the required scratch-cleanup gate; implementation DONE and ready for independent code review. Scoped CPU checks and six distinct mutants completed. This is not release, integration or live acceptance.
- **What was already done:** Both invariants, every catalogue row and PM ruling mapped; F1/F2 sibling sweeps, revised profiles/docs, configuration audit, import isolation and protected-source hashes recorded.
- **What the next agent must do:** PM/operator removes only this task's `.tmp/b3be/` scratch, keeping the cited small reports, using an authorized local cleanup surface. Automatic tool policy rejected both recursive cleanup commands without executing them, so this agent cannot close that gate. Then perform fresh high-risk independent review using this delta and cited reports; PM owns acceptance/commit/integration, waits for WP8 sealing, and separately authorizes single-GPU live qualification. Recheck actual service counter availability and resource return in that authorized run.
- **What must not be repeated:** No full worktree suite, installs, external network/GPU/provider calls, real secret inspection, hash-scope edits, evidence rebinding, Git mutations or PM state-file edits. Do not call a best-effort dry run guaranteed, a missing counter zero, a timeout proof of which holder caused it, or CPU doubles live quality/performance evidence.

### not_run and self-review

GPU/model/provider live, visual quality, performance, Linux-native/POSIX-link verification, full suite, independent review, integration, CI, release, commits and pushes are `not_run` by assignment/platform scope. Two existing platform cases skip on Windows. Canonical environment and dependencies remain unchanged. Old mutants and broad verification replays are `not_run` (targets unchanged / superseded by focused tracked tests). No server, worker or external service was started for application qualification; selected CPU tests retain their labelled doubles and owned dummy loopback boundary checks.

Self-review covered every one of the 58 catalogue rows, all eleven PM rulings, arithmetic/oracle edges, optional shapes, counter provenance and reset/unknown handling, exception/abort sealing, cleanup/port/GPU proof gates, secret-safe reports, config sources/overrides/literals, compatibility docs, allowed paths and 154 protected file hashes. Findings were fixed as sibling classes: all co-sharers summed; every service/caller deadline swept (including placement); required raw reads guarded; no typed wrapper or HTTP status substitutes for a counter rise; no failed or unfinished probe can produce boundary observation; no cleanup failure (including owner-handle close after reaping) can yield timeout incomplete; pre-work interrupts propagate while teardown observations cannot interrupt cleanup; new wire proof booleans are strict. Independent review remains required.

### Final verification and cleanup record

- Final scoped consumer run: **378 passed, 2 platform skips**, with the known Starlette/anyio deprecation warning; final interrupt/observation delta: **88 passed**; strict wire-proof delta: **5 passed**. These are separate runs, not an added single-run count. The final inventory contains 385 cases (305 existing consumer cases plus 80 catalogue cases); prior unchanged coverage is reused after the narrow final deltas.
- All four requested static checks pass on the final source/test bytes. Six distinct mutants are killed; the final M6 replay is also killed. Final source SHA-256 and canonical interpreter/pip/cache isolation are in `reports/environment.json`; source/candidate mutant hashes are in `reports/mutants*.json`. All 154 forbidden/hash-scoped source files match HEAD.
- **Changed files:** B3 runtime, `test_b3_cluster_smoke.py`, new `test_b3_best_effort.py`, both launcher JSON examples, four B3 profile comment lines, four new single-GPU service profiles, scripts README, deployment B3 report paragraph and this Attempt 1 handoff. `AGENTS.md`, `CLAUDE.md`, the three PM state/plan files and all protected sources are unchanged. Git branch/HEAD are recorded above; no index/commit/push operation occurred.
- **Setup / remaining risk:** The operator must supply their own current qualified artifacts/evidence and actual job inputs for any later live run. Shared VLM/embedding holds and SAM queue coverage remain intentionally unbounded; best-effort is not a wait-success guarantee. The separately owned editor qualification can lack observable outer counters and therefore fails rather than inferring a typed timeout. CPU boundary/contract evidence does not qualify hardware, production authentication, visual quality or performance.
- **Cleanup: BLOCKED.** A read-only metadata walk verified the absolute scratch root is inside this worktree and contains **zero links/junctions**. It measured **356,324,005 bytes** before recording the cleanup plan. Automatic approval review rejected (1) the containment-checked broad native PowerShell cleanup and (2) a narrower `Remove-Item -LiteralPath` list naming each owned scratch directory, both with the stated reason **`blocked by policy`**. Neither command executed; **0 bytes reclaimed**. No alternate deletion surface or approval bypass was attempted. Test basetemps, copied mutant source trees, caches, redirected temporary files and scratch helpers therefore remain. `reports/cleanup-plan.json` and `reports/cleanup.json` record the inventory/blocker. Real project `.secrets/`, models, canonical `.venv`, durable runs and other agents' trees were not touched. The PM must finish the cleanup gate before accepting this handoff.

Small reports to retain after PM cleanup: `tests-accepted.txt`, `interrupt-delta.txt`, `proof-types.txt`, `ruff-check.txt`, `ruff-format.txt`, `flake8.txt`, `mypy.txt`, `hash-scope.json`, `self-review.json`, `diff-check.json`, `environment.json`, `mutants.json`, `mutants-final.json`, all six original `M*.txt` mutant logs plus `M6-cleanup-gate-final.txt`, `close-proof-before.txt`, `cleanup-plan.json` and `cleanup.json`. Other development logs and every non-report child of `.tmp/b3be/` are task-owned disposable scratch. Do not repeat the already rejected deletion commands from this restricted tool surface.

## PM triage of the round-1 reviews (2026-10-06)

Reviewed delta: `c1e00b0..a5110d2`. Reviewers: a fresh Sol 6.1 (NOT READY) and Opus 5.5 (NOT READY). The deduplicated list below is fixed in one attempt (attempt 2), on the same branch.

**Rejected**

- Sol finding 2 (R3 records "deleted"). This was a PM prompt error: the reviewer was given parent `6235a08` instead of `c1e00b0`. The true delta deletes nothing.

**Blocking**

1. **P2-A, from Opus, reproduced. A real failure is relabelled as a lease timeout.**
   - Sites: `b3_cluster_smoke.py:2747-2756` and `:2798-2803` (cluster), `:2118` and `:2133-2134` (probe).
   - Bug class: typing an outcome from counter evidence that is not tied to the failing request.
   - Fix:
     - Keep `failed` and the original reason for every non-lease code (`response_invalid`, `boundary_refused` and the like).
     - **PM ruling: `jobs_refused` stays `failed`**, because it covers the ambiguous 429 case.
     - Relabel only lease-plausible outcomes (`None`, `jobs_timeout`, `request_timeout`, and `probe_refused` from a probe whose own waiter's counter rose). The relabel must be tied to the waiter that served the failing request; a counter rise on an unrelated service never relabels.
     - In `ProbeDiagnostics.run`, override only lease-plausible probe reasons. Correction probes keep their original reason unless the counter of a waiter on their own path rose.
     - Make the docs consistent with the code ("an ambiguous 429/503 stays failed").
   - Tests: tracked regressions for the reviewer's cases (cluster `response_invalid`, `boundary_refused` and `jobs_refused` with an unrelated counter rise; correction probe `response_invalid` with a VLM rise), plus a correction-probe counter-rise test (closes mutant gap R1b). Sweep every other place that relabels a reason using evidence gathered outside the request.
2. **P2-B, from Sol finding 1 and Opus P3-2, reproduced. Configuration snapshot drift.**
   - `build_overlays` re-reads the profiles after the pre-scratch evaluation, so the report's budget evidence can describe different configuration from the overlays. A late refusal also fails `ClusterReport` validation and loses the report.
   - Fix: pass the validated preflight snapshot into overlay construction, with no re-read, so that budgets, gaps and overlays come from one snapshot. Every reachable refusal must still produce a valid, honestly labelled failure report.
   - Tests: turn the reviewers' drift probes into tracked regressions (topology drift under both policies; caller-deadline drift for SAM, editor and embedding). The overlays must use the snapshot, and the report must stay valid.

**Non-blocking, fix in the same attempt**

3. **P3, Opus.** When an own-deadline violation exists, the legacy `services` names the violating waiter (for example `('embedding',)`). A finite `W >= D` waiter's gaps no longer get kind `non_finite`; use a correct kind such as `own_deadline`, allowlisted.
4. **P3, Opus.** A refused live run keeps the runtime's report type instead of the hardcoded `cpu_dry_run` (`:2580`).
5. **P3, Opus.** Fix the stale comment "420 s wait" in `configs/services/editor-sdxl-b3.example.yaml:4` and `editor-sdxl-b3-single-gpu.example.yaml:4`.
6. **Test gap, Opus mutant R2.** Strengthen the oracle or property generator so that the accept branch and the reason-precedence branch are sampled: four waiters that meet their own deadlines, and an unbounded SAM queue that must report `queue_unbounded` precedence.
7. **R3-T1, folded in.** Widen the 5-250 ms fixture deadlines of `test_probe_setting_override_applied` in `tests/unit/test_b3_cluster_smoke.py`, which is timing-sensitive under full-suite load. Change test data only.

The re-review covers only this delta.

## Attempt 2

### Task brief (copied from AGENT_TASK_TEMPLATE.md)

- **Task name:** B3 best_effort round-1 triage remediation.
- **Responsible role:** Implementer; assigned Codex GPT-6.1 Sol, high effort, attempt 2.
- **Task difficulty and assigned model:** Tier 2; high-risk evidence/lifecycle change; no delegation.
- **Reasoning effort and reason:** High; request provenance, snapshot consistency and refusal evidence.
- **Preloaded skills:** None; scoped repository tools only.
- **Objective:** Fix all seven PM triage items as bug classes with tracked regressions.
- **Current status:** BLOCKED at scratch cleanup by automatic approval review; local remediation and scoped verification complete and ready for independent code review.
- **What was already done:** Read rules, parent rules, onboarding indexes, template, lessons, rulings, Attempt 1, triage and relevant runtime/tests.
- **Scope and affected files:** User-allowlisted B3 runtime, tests, profile comments, scripts README, deployment docs and this handoff only.
- **Expected output:** Reviewed local delta, bounded CPU/static/mutation reports and cleaned scratch.
- **Acceptance criteria:** Per-item regressions, sibling sweeps, prescribed delta/static checks, 3-6 killed targeted mutants, configuration audit and four labels.
- **Constraints and security cautions:** Canonical read-only environment; all scratch under `.tmp/b3be2/`; no installs, network, GPU, real secrets, full suite, commits, hash-scoped or PM-state edits.
- **What must not be repeated:** Counter evidence overriding unrelated failures, profile re-reading between budget proof and overlays, ambiguous HTTP timeout inference, hidden test deadlines.

### Configuration impact

No new deployment setting or service-profile field. Existing `LauncherSettings.lease_budget_policy`, per-service waits and validated profile topology/caller deadlines in `b3_cluster_smoke.py` must share the preflight snapshot with overlays. Report refusal evidence follows the selected runtime category; gap kinds add protocol-bound `own_deadline`, and legacy names identify the violating waiter. Timeout typing is a safety-bound request/path rule, with no retry/deadline/resource changes. Both editor B3 profile comments describe the existing configured 240 s wait. Only the override-test fixture deadlines change (test-only). All other model/provider/artifact/path/device/resource/concurrency/inference/lifecycle settings are unchanged.

### Plan

1. Preserve non-lease reasons and bind relabeling to the exception/probe's own waiter evidence; sweep all relabel sites.
2. Pass the validated snapshot into overlays; sweep CLI/API and every profile consumer; test drift and valid refusal reports.
3. Correct own-deadline identity/kind and refused-live evidence category; fix profile comments and test-only override deadlines.
4. Extend the independent oracle with accepted four-waiter and SAM-queue precedence cases; run scoped tests, static checks and focused mutants.
5. Review the allowed diff/configuration rows, retain cited small reports and remove owned scratch.

### Per-item result and tracked regressions

`N` = `tests/unit/test_b3_best_effort.py`; `O` = `tests/unit/test_b3_cluster_smoke.py`.

| PM triage item | Result / bug-class fix | Tracked regressions |
|---|---|---|
| 1 / P2-A, including correction gap R1b | Non-lease failures retain their original reason. Plausible deadlines/refusals require the same exception's probe-local waiter rise. Unrelated aggregate counters cannot overwrite a failure. Correction probes observe their own downstream GPU path. | N `counter_rise_preserves_failure_provenance` (18 cases: invalid response, boundary refusal, jobs refusal, request/jobs deadline and probe refusal; own/unrelated/editor/correction paths), `unwrapped_timeout_cannot_borrow_another_probe_rise`; existing timeout and cleanup-proof matrices |
| 2 / P2-B | CLI/API budget evidence and overlays consume one validated profile snapshot. Explicit later budget refusals downgrade to `not_evaluated` and retain a valid failure report. | N `overlays_use_preflight_snapshot` (both policies, topology, SAM/editor/embedding caller drift, malformed late source), `budget_refusal_preserves_runtime_evidence_and_valid_report`; O existing pre-scratch CLI/API regressions |
| 3 / P3 identity/kind | Own-deadline precedence names the first violating waiter; finite unsafe waits use allowlisted `own_deadline`. Coverage refusals preserve the first pair. | N `finite_own_deadline_names_waiter_and_gap_kind`, updated independent oracle and mixed-precedence test; O shortened-VLM refusal regression |
| 4 / P3 refused-live category | Preflight refusal keeps a runtime factory's declared category; the real-runtime/uninstantiated default remains `gpu_live`. Dry-run stays `cpu_dry_run`; no runtime is created before budget acceptance. | N both-policy early/late refusal and report round-trip matrix |
| 5 / P3 stale comments | Both editor profiles describe 240 s below the existing 300 s earliest caller deadline. No profile value changes. | Existing shipped/single-GPU schema, budget and overlay tests; source/comment cross-check |
| 6 / oracle gap R2 | Explicit Hypothesis examples force four valid waiters through acceptance and an unbounded SAM queue through queue/reason precedence. The independent oracle checks every gap and legacy identity. | N `budget_oracle_all_pairs`, guaranteed accept and SAM `queue_unbounded` explicit examples |
| 7 / R3-T1 | Only test data changed: override probe deadlines 2 s (override 1.5 s); request/cleanup budgets 2 s, readiness/jobs 5 s, observation window 2 s. Keep the 5 ms polling interval below the double's 30 ms active window. | O `probe_setting_override_applied` (all ten parameter cases) |

### Sibling sweeps and self-review

- **Outcome provenance:** inspected all `lease_wait_timed_out` assignments, launcher/probe reason maps, dedicated SAM/editor/embedding paths, correction job wrapping, parallel future propagation, interruption/cancellation and cluster teardown. Preserve `response_invalid`, `boundary_refused`, `jobs_refused`, unsupported/setup/transport/cleanup reasons; only allowlisted plausible reasons are overridden. Association uses exception identity under the diagnostics lock, not exception text or unrelated finished probes. Aggregate rises still block success. Existing timeout-proof cases exercise GPU return, ports, unreaped trees, post-reap handle-close failure, scratch removal and TLS.
- **Snapshot consistency:** swept `load_launcher_profiles`, `server_lease_budgets`, `build_overlays`, CLI and direct API callers, and all six profile consumers. CLI passes its validated snapshot to the API; direct API loads once; overlay construction dumps that snapshot and reloads only its own generated overlay. Source changes to topology, deadlines or YAML cannot change the evaluated run. The standalone helper's optional load remains for existing direct consumers/tests. Internal snapshot parameters are not deployment settings.
- **Refusal/report semantics:** swept early and late budget errors, both policies, proof booleans, additive/historical labels, create-only reports and original CLI exit codes. Late explicit budget refusal carries its gaps and `not_evaluated`; it never fails report validation by claiming guaranteed coverage. An existing/invalid report destination still refuses create-only writing.
- **Arithmetic/diagnostics:** swept own wait equality/positivity/finite checks, unbounded holders, queues, pair/sum coverage and deterministic ordering. A finite own-deadline violation has a distinct kind; true non-finite inputs retain `non_finite`, while unbounded holder provenance remains `hold_unbounded`. Own-deadline legacy identity overrides an earlier unrelated pair. The oracle includes deterministic accepted and queue-precedence examples.
- **Comments/test timing:** inspected all B3 editor comments, launcher waits and earliest caller bounds. Fixture widening affects only the override test, including sibling SAM/editor parameter cases; polling intervals are sampling cadence, not request deadlines. Production profiles, retries and lifecycle budgets are unchanged.

### Configuration audit delta

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Profile snapshot/topology | Existing `LauncherSettings.profile_paths`, validated `ResolvedRuntimeSettings`; internal `profiles` parameters | Preflight schema/shape and pure budget checks; overlay source from the same models | Both B3 launchers and six existing profile paths | Both-policy topology/invalid-late-YAML drift | safety-bound |
| SAM caller deadline snapshot | Existing correction `segmentation.request_deadline_seconds`, launcher `sam_probe.deadline_seconds`, support/server/jobs minima | Validated values; no late source re-read | Existing correction and SAM B3 profiles | Both-policy SAM caller drift from 300 to 100 s | configurable |
| Editor caller deadline snapshot | Existing correction route `editor.openai_images_routes.editor-images-edit.request_timeout_seconds`, probe/server/candidate/jobs minima | Validated values; snapshot retained | Existing correction and editor B3 profiles | Both-policy editor route drift from 480 to 100 s | configurable |
| Embedding caller deadline snapshot | Existing knowledge `knowledge.embedding.request_timeout_seconds`, embedding server/API/jobs minima | Validated values; snapshot retained | Existing knowledge and embedding B3 profiles | Both-policy knowledge client drift from 60 to 10 s | configurable |
| Lease timeout relabeling / waiter identity | Existing counters, fixed `Reason` / `ProbeReason` / GPU-service identities | Plausible-reason allowlist; same exception/probe path and observed rise; non-lease reasons retained | Reports / scripts README / deployment contract | 18-case provenance matrix, unrelated prior-probe rise, existing timeout/proof matrix | safety-bound |
| Own-deadline gap kind and legacy waiter | `LeaseBudgetGap.kind`, existing W/D and fixed service ordering | Allowlisted `own_deadline`; finite/positive/strict own inequality; legacy single waiter | Additive v1 report contract | Both-policy own-deadline regression, oracle and shortened VLM | protocol-bound |
| Refused-run category and budget label | `ClusterReport.evidence_type`, `lease_budget_evaluated`, `lease_budget` | Declared factory category for preflight; explicit budget refusal never guaranteed; report round-trip | Existing B3 report schema / deployment docs | Both-policy early/late refused-live matrix | protocol-bound |
| Editor comment values (no operational change) | Existing launcher `service_lease_timeout_seconds.editor=240.0`, earliest caller deadline 300.0 | Existing launcher/profile validation | `editor-sdxl-b3.example.yaml`, `editor-sdxl-b3-single-gpu.example.yaml` | Shipped/single-GPU budget and overlay regressions | configurable |
| Override-test margins | Test-local launcher dictionaries only | Strict launcher schema; every override observed in actual wire request | No production profile change | Ten `probe_setting_override_applied` parameter cases | test-only |
| Oracle examples / mutant operands | Labelled CPU tests and disposable copied-source mutants | Finite four-waiter values; independent gap/reason/identity oracle; asserted copy import origin | Tests only | Accepted and SAM-queue Hypothesis examples; focused mutation runs | test-only |

No new model/provider/path/device/resource/inference setting, service field, hidden material default or unclassified runtime literal is introduced. Fixed JSON keys, service/reason identities and report labels are protocol-bound. Finite checks, exception identity and snapshot consistency are safety-bound. Existing approved artifact identity is unchanged (`artifact-bound`); unchanged operational values remain `configurable`. No retained changed-path literal is `defect`.

### Checks and mutants

Canonical executable: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` (Python 3.12.10, pip 25.0.1). Every invocation used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, absolute worktree `PYTHONPATH` / `B3_EXPECTED_SRC`, and worktree-local `TMP`, `TEMP`, Hypothesis, Ruff, mypy and pip cache paths under `.tmp/b3be2/`. The interpreter prefix, disabled user site and source origin were asserted before testing. No dependency modification occurred. Reports below are relative to `.tmp/b3be2/reports/`.

| Check | Actual command (canonical Python abbreviated as `python`) | Result / report |
|---|---|---|
| Required delta modules | `python -m pytest tests/unit/test_b3_best_effort.py tests/unit/test_b3_cluster_smoke.py -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/b3be2/pytest-final --tb=short` | **396 passed, 2 skipped**, 112.41 s; `delta-tests-final.txt` |
| Final snapshot/refusal delta | Same two modules and flags, `--basetemp=.tmp/b3be2/pytest-snapshot -k 'overlays_use_preflight_snapshot or malformed_preflight or refusal_before_scratch or cli_refuses or budget_refusal'` | **30 passed**, 10.66 s; `snapshot-final.txt`. Includes the final CLI drift parameterization and malformed-preflight YAML refusal. These are separate runs, not an added single-run count. Final inventory: 410 cases. |
| Ruff lint | `python -m ruff check src tests scripts` | Passed; `ruff-check.txt` |
| Ruff formatting | `python -m ruff format --check src tests scripts` | Passed, 443 files; `ruff-format.txt` |
| flake8 | `python -m flake8 src tests` | Passed, empty diagnostic output; `flake8.txt` |
| mypy | `python -m mypy` | Passed, 172 source files; `mypy.txt` |
| Scope and self-review | `git diff HEAD --name-only`, `git diff --cached --name-only`, `git diff --check`, branch/HEAD/status checks | Passed, exactly eight allowlisted files; no index change; every other tracked source and PM state file unchanged against HEAD; `self-review.json` |
| Environment | Canonical project Python assertion script | Passed; `environment.json` |

The initial delta run found six failures (390 passed / 2 skipped): CLI preflight behavior, an old pair-only assertion, and three override fixture observations. The corrected run above closes them. The fixture initially widened a polling interval beyond the double's active window; keeping sampling cadence while widening deadlines fixed the test-data error. No source/test edit occurred while that delta run was active. The final extra refusal sweep catches malformed source YAML before scratch as an allowlisted `setup_refused` report. No broad suite replay was used.

All six mutants change only attempt-2 lines. Each uses a disposable full source copy and the same canonical interpreter, focused tracked tests, `-n 2 -p no:cacheprovider --no-cov`, `-o pythonpath=<mutant>/src` and mutant-local basetemp. A pytest plugin asserts `image_correction` and B3 origins plus user-site/bytecode isolation in the controller and **both workers**; eighteen `M*-{controller,gw0,gw1}-origin.json` reports record that proof. `mutants.json` contains exact commands, source/mutant SHA-256 and origin records. Preliminary execution was replaced by the final run with explicit worker assertions, closing the harness-provenance concern; six distinct mutants, no old-target replay.

| Mutant / log | Changed behavior | Focused tracked regression | Result |
|---|---|---|---|
| `M1-probe-nonlease.txt` | Override every probe reason on an own-path counter rise | Provenance matrix | Killed by six non-lease cases |
| `M2-request-binding.txt` | Remove failing-exception/waiter association at cluster typing | Provenance matrix plus unrelated prior-probe rise | Killed by four unrelated-evidence cases |
| `M3-profile-reread.txt` | Force source profile reload despite supplied snapshot | Both-policy API/CLI snapshot drift matrix | Killed by all twenty cases |
| `M4-own-waiter.txt` | Restore first-pair legacy identity despite own-deadline violation | Own-deadline identity/kind | Killed under both policies |
| `M5-gap-kind.txt` | Relabel finite unsafe waits as non-finite | Own-deadline identity/kind | Killed under both policies |
| `M6-refusal-category.txt` | Restore hardcoded dry-run category in refused live report | Early/late refused-live matrix | Killed by both early live-refusal cases |

Final self-review covered all seven triage items, all changed paths and literal classes, the exact reason maps, exception/path association, all six snapshot consumers, early/late/schema refusal reports, finite arithmetic and queue/sum precedence, unchanged cleanup proof gates, production-versus-test timing, documentation consistency and Git scope. This is implementer self-review, not independent acceptance.

### not_run

No installs, network, GPU/model/provider calls, production credentials or `.secrets/` inspection, full suite, Linux-native/POSIX live tests, quality or performance evaluation, fresh independent review, integration, CI, release, commits or pushes. Two existing Windows platform skips remain explicit in the delta log. Old mutants and broad replays are `not_run`: their targets are unchanged. CPU fixtures are labelled doubles and owned dummy loopback contract tests, not application/model/GPU qualification. No application service was launched for live qualification.

### Handoff

- **Current status:** All seven PM triage items implemented and scoped CPU/static/mutation checks passed; READY FOR INDEPENDENT CODE REVIEW, but task completion is BLOCKED at scratch cleanup by automatic approval review. Branch `r2-b3-best-effort-20261006`, HEAD `d7aff1d9b4e88f3e24572354d5add36b8618f439`; no commit, push or index mutation.
- **What was already done:** Request/path timeout provenance, immutable preflight snapshot across CLI/API/overlays, valid early/late/YAML refusal reports, own-deadline identity/kind, refused-live evidence category, both profile comments, oracle branch coverage and override-test-only deadline widening. Per-item table, sibling sweeps, exact commands, six killed mutants and audit delta rows are above.
- **What the next agent must do:** PM/operator completes only the attempt-2 `.tmp/b3be2/` cleanup through an authorized local surface, retaining its cited reports; the restricted agent tool rejected cleanup without execution. Then review only the attempt-2 delta against `d7aff1d`, its tracked regressions and cited reports. PM owns independent acceptance, commit/integration and separately authorized GPU/live qualification. For a custom callable runtime factory, declare its evidence category when preflight reports need a CPU-double category; without a declaration the uninstantiated runtime follows the existing `gpu_live` category convention.
- **What must not be repeated:** No rejected cleanup retry or alternate deletion surface, old full-suite/mutant replay, hash-scoped or PM-state edits, real secrets, installs/network/GPU/provider use, evidence rebinding, commits or pushes. Do not infer lease timeout from HTTP status, overwrite a non-lease failure, borrow another probe's rise, re-read source profiles after budget proof, or count CPU doubles as live acceptance. Leave attempt-1 scratch and other agents' trees untouched.

### Final cleanup record and reports

**Cleanup is BLOCKED.** Automatic approval review rejected the command that would delete the uncited initial log, refresh the scope report and invoke the containment/link-checked native PowerShell cleanup helper. Stated reason: **`blocked by policy`**. The whole command was rejected before execution. No alternate deletion surface or retry was attempted; **0 bytes reclaimed**.

A subsequent read-only metadata inventory verified the exact absolute `.tmp/b3be2/` root is inside this worktree and contains **zero links/junctions**. Disposable scratch contains **334,312,607 bytes in 15,435 files**: task caches, two copied-mutant sets, three pytest basetemps, redirected temp and task helpers. Those trees remain. `reports/cleanup.json` records the boundary checks, child roots, measurements and rejection. No application qualification service remains running; all owned check/mutant tool sessions finished. Attempt-1 scratch, real secrets, models, canonical `.venv`, durable runs and other tasks were untouched.

Retain only these small reports after operator cleanup: `delta-tests-final.txt`, `snapshot-final.txt`, the initial corrected-run evidence `delta-tests.txt`, `environment.json`, `ruff-check.txt`, `ruff-format.txt`, `flake8.txt`, `mypy.txt`, `self-review.json`, `mutants.json`, six `M*.txt` mutant logs, eighteen `M*-{controller,gw0,gw1}-origin.json` files and `cleanup.json`. Every non-report child of `.tmp/b3be2/` is this attempt's disposable scratch. Required cleanup and fresh independent review remain open; implementation, scoped CPU checks, static checks, six targeted mutants and the configuration audit are complete.
