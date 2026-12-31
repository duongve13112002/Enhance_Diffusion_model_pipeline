> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# WP8 model residency cap (decision 636) — R-261

Branch `r3-residency` from `r3-audit-int` `cfcc6546` (worktree `.tmp/worktrees/r3-codex-worker`). Plan item due Wed 25-11 18:00: build + pre-mortem + 2 reviews. High-risk (GPU/process lifecycle): Step 0, Gemini pre-mortem, build, two reviewers.

## Problem (PM)

- Decision 636 (row text): "implement `max_resident_heavy_models`; `quality_generations_per_row` stays removed."
- Audit round 2 (`tasks/R3_AUDIT_FIX_C34_TASK.md` items 3-4, :223, :375, :471) found `resources.max_resident_heavy_models` pinned to `Literal[1]` and unread, then removed it from the WP8 schema and profile; old value 1 and any other value are refused as obsolete (`configs/README.md:326`, `wp8_contracts.py:877`).
- Research note there (item 4): "enforce a configured upper bound against actually owned model lifetimes with admission/refusal and cleanup tests; clarify how this binds the existing single-candidate evaluator and independent service scheduler. Merely accepting values above one while retaining an unread key is rejected."
- Binding rules: CLAUDE.md s8 (no incompatible heavy-model residency; load on demand, unload when the owned queue drains, release through the supported lifecycle; a warm pool needs a user-approved profile with RAM/VRAM/CPU budgets and idle timeout), s5 (configurable, never clamped in source; missing value refused), `docs/gpu-execution.md`, `tasks/PLATFORM_GPU_RULES.md`.

## Hard limits

- No GPU run, no model load, no network; CPU tests with labelled doubles only. `quality_generations_per_row` stays removed.
- No source cap (`le=`), no single-value `Literal`; the committed profile carries today's value; a missing key is refused.
- Never claim VRAM release from cache clearing; residency accounting counts owned lifetimes, not guesses.

## Step 0 (implementer)

Read-only; Claude Opus 5.5 (effort as set by PM). Only this file changed. Recall: `recall.py search` found no prior residency decision beyond `docs/note/R3-config-effect-findings.md:234`.

### 1. Unknowns

- U1 Accounting unit: the harness never sees a model load; services load on demand under their own host lease (`docs/gpu-execution.md:72`). What the cap counts must be decided (Q1).
- U2 Heavy set: the WP8 plan names Qwen VLM, SAM and editor (`tasks/R2_P7_WP8_PLAN.md:227`); budgeted DINO/OCR/embedding and CPU-device models are unclassified (Q2).
- U3 Cross-process scope: no run lock is visible (`scripts/wp8_editor_comparison.py:254-265`); a second `run-phase` process is invisible to an in-process registry (Q4).
- U4 Actual generated route profiles (`wp8-qwen.local.yaml`, freeze-generated) are not committed; the today-value check against them is a build-time probe (`not_run` here).

### 2. Ranked questions (proposed answers; build waits for PM)

1. **Accounting method.** Proposed: cap = upper bound on the heavy models the harness's *owned* service trees can hold at once, computed from their frozen, hash-bound runtime profiles under the enforced host-lease invariant (below, 3a), counted over each tree's lifetime launch → verified stop, with unverified residues still counted. Rejected: counting heavy-capable trees (execute owns editor + SAM + correction, `wp8_live.py:1874-1879`, so value 1 would refuse every execute) and polling service-info (reactive, racy, not admission).
2. **Heavy set.** Proposed: managed-local editor listener, managed-local `segmentation` (SAM 3), managed-local `vision` replicas owned by correction-serve (`wp8_evaluation.py:785,834-838`). Excluded: `share: budgeted` members (DINO/OCR/embedding; ledger-governed co-residency, `docs/gpu-execution.md:96-106`), external endpoints (not owned). CPU-device heavy models count as lease-free units (fail-closed). Confirm.
3. **At the cap: refuse**, reason `residency_cap_exceeded`, before budget debit, plus the same check at freeze. No wait, no eviction (reasons 3b). Confirm.
4. **Scope.** Proposed: per harness process; cross-process overlap stays with the existing run-phase GPU preflight (`gpu_lease`/`gpu_processes` rows) and the host lease. Finding for routing: the WP8 preflight binding checks only `("sam3", "editor_local")` (`scripts/wp8_editor_comparison.py:246-247`) although correction-serve owns managed Qwen GPUs (`gpu_preflight.py:449-453` has `vlm_qwen_gguf`). Fix here or separate task?
5. **Today's value** `1` in `configs/evaluation/wp8.example.yaml` (the old pinned value; WP8 plan "one heavy model at a time"). Confirm; name any other WP8 profile (e.g. an L40S run) that must carry it.

### 3. Answers (a)-(e)

**(a) What "resident heavy model" means here.**
- Objects: WP8 never loads a model in-process. Heavy jobs start owned service trees through `owned_services` → `ServiceSession.start` (`wp8_live_runtime.py:958-981,1030-1046`), launched by `ProjectServiceLauncher.launch` with `lease_custody=True` (`wp8_live_process.py:444-470`). Commands: `correction-serve`, `editor-serve`, `sam3-serve` (`wp8_contracts.py:225-231`); `vlm-serve` is refused in WP8 routes (`wp8_evaluation.py:835-838`).
- Lifetime owner: the harness owns the tree (launch → `ServiceSession.stop` proves tree + port release, `wp8_live_runtime.py:986-1027`; unproven trees are retained in `_UNVERIFIED_SERVICE_SESSIONS`, :939,1017-1019). The service owns the model inside: it takes the per-GPU lease exclusive, all-or-nothing, "when a model is about to become resident" and releases it "only after the owner has unloaded" (`docs/gpu-execution.md:71-73`); heavy editors may not use `budgeted` (`config.py:3367-3372`).
- Heavy sites (class sweep): plan (`wp8_live.py:764-801`, correction + listed SAM, no editor), support-preview (:1062-1083), execute (:1874-1923, editor included), candidate review (:2231-2242, correction only). `fork` (:985) and the `register` operator (:1905) start no service (`heavy=False` / before the session). `begin_job(heavy=...)` (`wp8_live_runtime.py:815-828`) is a label only.
- Unit definition: one *residency unit* per heavy replica a started spec can hold: editor listener → its `gpu_ids` group (`gpu_preflight.py:442-448` pattern); SAM → `segmentation.gpu_ids`; vision → each `replica_device_groups()` entry (`config.py:1562-1574`; attached/sharded = one group). Each unit carries its lease domain (normalized `gpu_lease`/`gpu_sharing` lease directory and mode via `gpu_sharing_view`, `config.py:848-875`) or none (CPU).
- Bound: `Σ over lease domains of min(units in domain, distinct GPUs in domain) + lease-free units`. Exclusive per-GPU locks mean co-resident units of one domain hold disjoint GPUs, so this never under-counts; distinct lease directories are separate domains (they can co-reside). Domains are equal only on exact normalized string equality; any doubt splits them (over-count, fail-closed). Today's single-GPU opt-in (editor, SAM, Qwen time-shared on GPU 0, one lease dir) → bound 1.

**(b) Admission and cap behaviour.**
- New `wp8_residency.py`: `residency_units(resolved, specs)`, `co_residency_bound(units)`, and a process-local registry (lock-guarded check-and-reserve) of live and unverified sessions.
- Check 1 at freeze: every active route's plan/preview/execute/review spec set must fit the cap, else the freeze refuses (earliest, no GPU work).
- Check 2 at each heavy site, before `require_budget`/`admit_resources`/`begin_job`: bound(new specs) + bound of registered live/unverified sessions ≤ cap, else `InfrastructureStopError(RESIDENCY_CAP_EXCEEDED)`; execute closes the row `not_run` as it does for `RESOURCE_ADMISSION` (`wp8_live.py:1894-1899`). Reservation is released only after verified stop; a failed stop keeps it (matches `_UNVERIFIED_SERVICE_SESSIONS`).
- Refuse, not wait: sessions in one process are strictly sequential, so an over-cap spec set is a static property of the frozen profiles and waiting can only time out; refusing unsupported topology is the WP8 rule ("reject unsupported topology rather than ignore GPU IDs", `R2_P7_WP8_PLAN.md:227`; CLAUDE.md s10 Boundaries). Not evict: the harness can unload a model only by killing its service tree mid-job, which breaks the job and its release proof; s8 independent deployment forbids reaching into a service.

**(c) Binding without coupling.**
- Single-candidate evaluator: rows stay sequential, one child job → one candidate (`quality_generations_per_row` stays removed and refused, `wp8_contracts.py:878`). The cap bounds co-residency inside one job's owned session plus residues; it never adds row concurrency, which `verify_release`'s system-wide before/after sample forbids (`wp8_live_runtime.py:731-753`). Raising it admits disjoint multi-GPU placements (e.g. SAM on GPU 1, editor on GPU 0) without schedule change.
- Independent service scheduler: each service keeps its own admission, micro-batching and lease (`generation_pipeline.py:2101` `max_concurrent_heavy_stages`, SAM/editor capacity, Qwen pool). The harness reads only the frozen runtime profiles of services it owns, already hash-checked per use (`wp8_live_process.py:789-793`); no service import, no runtime call, no shared state.

**(d) Config shape.**
- `ResourceSettings.max_resident_heavy_models: StrictInt = Field(ge=1)`, required, no default, no `le`, no `Literal` (`ge=1` protocol-bound: 0 admits no heavy phase).
- `configs/evaluation/wp8.example.yaml` `resources:` gets `max_resident_heavy_models: 1` with a one-line comment; test fixtures derive `wp8.test.yaml` from it (`tests/unit/test_wp8_evaluation.py:308`).
- Missing → `WP8 settings are invalid` (strict model); bool/float/string/0/negative refused; `10**9` accepted (no ceiling).
- Obsolete refusal retired for this key only (`wp8_contracts.py:876-884` keeps `quality_generations_per_row`); `test_r3_audit_c34_round2.py:78-90` keeps only the generation key; `test_c56_round4.py:232-236` and `tests/support/config_effect_allowlist.py` gain a real consumer row; `tests/unit/ceiling_free_int_fields.py` gains the field; docs: `configs/README.md:326`, `docs/gpu-execution.md` WP8 section, `docs/note/R3-config-effect-findings.md:234`. WP8 settings hash changes → `digest_pins` re-pin if any pins it.

**(e) Tests (labelled doubles, CPU only) and mutants.** Red first: each new test fails on `cfcc6546`.
- Config: missing, null, `true`, `1.0`, `"1"`, `0`, `-1` refused; `1`, `3`, `10**9` accepted and consumed (non-default override: cap 2 admits a two-domain double topology that cap 1 refuses); obsolete `quality_generations_per_row` still refused.
- Bound: unit tables for single GPU / disjoint GPUs / sharded group / attached vision / two lease dirs on one GPU / CPU unit / external SAM (no unit) / budgeted member (excluded); Hypothesis property: bound ≥ brute-force maximum co-residency on random small topologies, and monotone when a unit is added.
- Lifecycle (doubles for launcher/ports/probe): refusal happens before any launch, port probe, `job-begin` record or debit; verified stop frees the reservation; failed stop keeps it and the next admission at cap 1 refuses; launch failure mid-start still counted until stop; nested sessions refuse at cap; freeze refuses an over-cap route.
- Concurrency: two threads admitting at once (barrier) never both reserve past the cap.
- Mutants (scratch copies): `>`→`>=`; drop residue units; merge distinct lease domains; `min(units,gpus)`→`gpus`; skip CPU units; remove the execute-site call; reserve released before verified stop; admission moved after `begin_job`; obsolete refusal kept for the key.

### 4. Bug-class catalogue (pre-mortem input; Gemini pre-mortem still due)

Unicode/spelling: lease paths `./.tmp/x`, `.tmp\x`, case variants (must never merge unequal, may split equal). Negation/quantity: 0, negative, bool-as-int, float, huge int, duplicate GPU IDs in one group. Identity/binding: editor `service_id` not matching its listener, external vs managed SAM/vision, attached/sharded vision, profile changed after freeze. Concurrency/lifecycle: concurrent admission, residues, mid-start failure, stop failure, nested sessions, reservation leak on exception. Protocol/platform: Windows/Linux separators, no OS-specific logic in the bound. Failures: refusal before debit, `not_run` row reason, freeze refusal, unloadable profile (`OWNED_SERVICE_LAUNCH_FAILED` path unchanged).

Invariant (fail-closed allowlist): a heavy session starts only if every unit of every live or unverified owned session is accounted and the bound is ≤ the configured cap; anything unclassifiable refuses.

### PM review of Step 0 (2026-11-22)

- **Q1 YES:** the cap bounds co-residency computed from the owned trees' frozen, hash-bound runtime profiles under the host-lease invariant, over launch -> verified stop, residues counted.
- **Q2 YES:** heavy set = managed-local editor listener, managed-local SAM 3, managed-local vision replicas owned by correction-serve; `share: budgeted` members and external endpoints excluded; CPU-device heavy models count as lease-free units.
- **Q3 YES:** refuse with `residency_cap_exceeded` before any debit, plus the freeze check; no wait, no eviction.
- **Q4 per harness process, and FIX THE PREFLIGHT GAP HERE:** the WP8 run-phase GPU preflight binding must also cover the managed Qwen GPUs that correction-serve owns (`vlm_qwen_gguf` in `gpu_preflight.py`), derived from the frozen profile, not a hard-wired list; same bug class (heavy-model GPU accounting, S31). Add red/green tests for it.
- **Q5 YES:** value 1 in `configs/evaluation/wp8.example.yaml`; the build sweeps every committed profile that a WP8 loader accepts and sets the key in each; a WP8 profile without it is refused (no default).
- **Process:** Gemini pre-mortem next; build after the PM folds it in.

### PM fold of the Gemini pre-mortem (resid-pm-1, VERDICT REVISE, 2026-11-22)

Source: `.tmp/agy-work/resid-pm/premortem.md` (FC-x.y ids). These rules amend Step 0; where they differ, they win.

- **D1 bound (FC-1.1, ACCEPTED, changed):** `min(units, distinct GPUs)` over-counts when units overlap (two units both on GPUs {0,1} can never co-reside: true maximum 1, formula 2), so a valid multi-GPU topology is falsely refused. Per lease domain the bound is the EXACT maximum number of units with pairwise disjoint deduplicated GPU sets (maximum set packing). Any exact method is fine (e.g. a search over used-GPU subsets); it must never under-count, its cost must not grow with the cap value, and its work must stay bounded by units and distinct GPUs. Hypothesis property: equals brute force on random small topologies, monotone when a unit is added, and never below the per-domain count of pairwise-disjoint units.
- **D2 reservation lifetime (FC-2.1, FC-3.2, ACCEPTED):** reservation is a fail-closed context manager bound per `ServiceSpec`. Any exception after reserve and before a spec launches releases that spec's reservation; a launched spec stays reserved until `ServiceSession.stop()` proves its release; a spec whose stop fails stays reserved with its session in `_UNVERIFIED_SERVICE_SESSIONS`. Tests: pre-launch failure (budget refusal, resource admission) leaves zero reservations; spec 2 failing to launch leaves only spec 1's until its verified stop; then zero.
- **D3 lease domain identity (FC-1.5, ACCEPTED, narrowed):** canonical domain key = the path after the project's existing root-contained path resolution (resolve links/junctions) plus `os.path.normcase`; reuse the validator that already checks lease directories, add no new location rule. Paths resolving differently stay separate domains (sum, sound). Tests: `/` vs `\`, `./` prefix, case on Windows only (normcase is identity on Linux, so the case test is platform-conditional with a stated reason).
- **D4 preflight gap (FC-5.1, FC-5.2, ACCEPTED, as PM Q4):** WP8 run-phase GPU preflight binding is derived from the frozen profiles of the services the route actually owns (editor listener, managed SAM, correction-serve managed vision replicas); an external or cloud VLM route contributes no Qwen GPUs and raises no error. Tests for both.
- **D5 bytes bound (FC-4.1, FC-4.2, ACCEPTED, narrowed):** units come from the same hash-checked profile bytes used for launch (no second unchecked disk read); freeze and runtime build specs through the same function, including the execute-phase editor. Test: a profile changed after freeze refuses before admission; freeze bound equals runtime bound per phase.
- **Also accepted (tests in attempt 1):** FC-1.2 dedupe GPU ids within and across units; FC-1.3 a GPU-device heavy unit with empty `gpu_ids` refuses (unclassifiable); FC-1.4 CPU heavy units count as lease-free units; FC-2.2 barrier test with many threads, exactly cap reservations succeed; FC-2.3 nested session refuses at cap and the outer reservation is intact and released on exit; FC-3.1 bound still includes a stopping spec until `stop()` returns; FC-3.3 unverified session blocks the next row at cap 1; FC-6.1 bool refused; FC-6.2 `quality_generations_per_row` still refused; FC-6.3 `10**9` accepted with no allocation proportional to the cap; FC-7.1 admission makes zero network calls and imports no service module.
- **REJECTED FC-1.6 refusal:** two different lease directories naming one GPU are summed (they can co-reside), so the count is sound; refusing that topology is service-profile lease validation, a new product rule outside 636. Recorded as a residual for the user report.
- **REJECTED FC-3.4 as new work:** the cap is per harness process (PM Q4); crash residue across processes is the host GPU lease's and `gpu_preflight.py`'s job, unchanged here. The build only states this boundary in the docs.
- **Invariant (binding, CORRECTED 02:00 as D6, superseding the earlier text):** a heavy session starts only if every unit of every live, unverified and candidate owned session is classified (unclassifiable refuses), and `Σ over sessions (live, unverified, candidate) of that session's own exact bound (D1 per lease domain + lease-free units)` is at most `max_resident_heavy_models`; check-and-reserve is atomic under one process lock, and reservations follow D2.
- **D6 why (PM error in the first fold, found by the implementer):** packing units across sessions let an unverified residue or a live outer session on the same GPU and lease directory count as 0 extra, so FC-3.3 and FC-2.3 never blocked at cap 1. Packing is sound only inside one session (its units are started and stopped together under the lease); across sessions the bound must add: an unverified residue is exactly a tree whose release, lease custody included, is unproven, and a nested session on a GPU its outer session leases would wait on its own process's lease. Tests FC-2.3 and FC-3.3 go back to the SAME GPU and SAME lease directory and must refuse at cap 1; keep the other-directory and CPU variants as extra cases; add a test that one session with editor + SAM + vision time-shared on GPU 0 under one directory still has bound 1.

### 5. Configuration impact

New required WP8 key `resources.max_resident_heavy_models` (validated `StrictInt ge=1`, today's value 1 in the one committed WP8 profile, consumed at freeze and at four admission sites). Retired: its obsolete-key refusal. Unchanged: `quality_generations_per_row` refusal, every service's own lease/admission settings. New literal: reason code `residency_cap_exceeded` (protocol-bound).

### 6. Plan and checkable finish line

1. Red tests (config, bound, lifecycle, concurrency, freeze) → 2. schema + profile + refusal retirement → 3. `wp8_residency.py` → 4. freeze check + four call sites → 5. allowlists/ceiling rows/docs → 6. focused suites `config_profiles, test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest_pins, changed_module_importers` + WP8 tests, Ruff/mypy once, mutants, audit rows.

Finish line: all new tests red on `cfcc6546` and green on the branch; `rg max_resident_heavy_models` shows only schema, profile, consumer, tests, docs; no `le=`/`Literal` on it; obsolete refusal present only for `quality_generations_per_row`; every mutant killed or explained; Configuration audit complete; no GPU, model or network used.

## Build (complete; 2026-11-22)

**Result.** The finish line holds with D1. `max_resident_heavy_models` appears only in the schema (`wp8_contracts.py:490`, `StrictInt ge=1`, no `le`/`Literal`), the profile (`wp8.example.yaml:149`), its consumers (`wp8_evaluation.py:1017` freeze, `wp8_live.py:505` `_reserve`, `wp8_residency.py`), tests and docs; the older `tasks/*` hits are history. The obsolete refusal remains only for `quality_generations_per_row`. No GPU, model, network or service launch was used; only labelled doubles.

**What was built.**
- `wp8_residency.py`:
  - units by command allowlist;
  - D3 domain key (root-contained resolve, `normcase`);
  - D1 exact per-domain set packing (memoised; independent of the cap);
  - atomic process registry;
  - D2 per-spec `ResidencyReservation` (pending specs released on exit; launched specs released only by a verified stop);
  - `require_route_residency` (freeze, per heavy phase);
  - D4 `preflight_gpu_ids`.
- Call sites:
  - `ServiceSession` checks `require` before the port probe and `mark_launched` after launch, and calls `release_verified` only when the tree and port are proven released.
  - plan (`_plan_group`), support-preview, execute (`_execute_reserved`; refusal closes the row `not_run` before any debit) and candidate-review all reserve before `require_budget`/`begin_job`.
  - D5: `production_route_facts` derives units from the hash-checked profile (`resolved_for`), and freeze and runtime share `phase_owned_services`.
  - The script preflight binds `gpu_ids=preflight_gpu_ids(...)` (PM Q4).
- Allowlists:
  - the `consumed-by-tool:wp8_live.py` exemption;
  - a `REVIEWED_UNREACHABLE` row for `wp8_residency` (found by `test_config_key_effect`);
  - a `ceiling_free_int_fields` row.

**Tests.** Every pytest went through `test_slot.py`, in the foreground, one command at a time, with `-n` at most 2.
- **Red on `cfcc6546`** (snapshot `.tmp/resid636/base_src`, deleted afterwards):
  - `test_wp8_contracts.py -k residency/quality`: 10 failed (`obsolete WP8 setting resources.max_resident_heavy_models`).
  - `test_wp8_residency.py` and `test_wp8_live.py`: collection error (`No module named image_correction.wp8_residency`).
- **Green on the branch:**
  - `test_wp8_residency.py` + `test_wp8_contracts.py`: 217 passed, 1 failed. The failure was the Windows `.TMP` case: the path policy matches the approved component exactly, so it fails closed; I changed the test to assert that refusal.
  - After the ruff edits: residency, multi-owner cleanup, preflight entry points and editor comparison script, 184 passed.
  - WP8 files (residency, live, live_runtime, live_process, evaluation, contracts, multi_owner_cleanup, support_preview_wp8, c34_round2, c56_round4, int_ceilings, gpu_preflight_entry_points, editor_comparison_script): 849 passed, 1 skipped, plus 6 failed and 2 errors, all pre-existing (below).
  - Named sets, mapped by file name:
    - `test_config_key_effect` + `test_evidence_hash_scopes` + `test_json_depth` + `digest_pins` (`test_*pin*`, `test_knowledge_digest_v2`): 755 passed, 2 skipped, 1 failed (the `wp8_residency` unreachable row). After the fix, `test_config_key_effect` + `test_c56_round4` gave 53 passed, 1 skipped.
    - `config_profiles` (`test_*_profiles.py`) + `changed_module_importers` (relation_envelope, r3_audit_c34, profile_reader_strictness, wp8_grounding, wp8_dependencies, wp8_live_io, wp8_report, wp8_review_classes, plural_decision_codec, ip_host_canonical, auto_reference_a9_fix1): 1160 passed, 42 skipped, plus 6 failed and 1 error, all pre-existing.
- **Pre-existing failures, unrelated to residency:**
  - Reproduced on the baseline snapshot:
    - `test_int_ceilings` collection (`knowledge_api._MAX_PAGE_SIZE` missing);
    - `test_r3_gpu_runbook_profiles::test_profile_b_loads_with_a_frame_that_holds_a_reference_request` (anchor);
    - `test_claude_output_cap_profiles::test_a_full_profile_names_every_role_row_explicitly`;
    - `test_wp12_service_profiles::test_model_setup_stale_lock_age_is_required_bounded_and_forwarded`;
    - `test_relation_envelope::test_legacy_authorization_bytes_are_unchanged_by_the_reader_stamp`.
  - Reasoned (the baseline parser refuses the branch example, so these cannot run there; no residency code is on their paths):
    - C2 revision ≠ running code revision: `test_wp8_evaluation::test_main_accepted_c2_example_freezes_without_a_double`, `::test_fork_and_decision_files_bind_to_the_frozen_row`, `test_wp8_live::test_accepted_ground_phase_reads_real_v08_evidence_and_closes_continuations`, `test_wp8_grounding::test_real_v08_review_evidence_makes_the_accepted_gate_unreachable`;
    - `PLACEMENT_REFINE_V10` vs `V09` in `test_wp8_grounding::test_protocol_copies_equal_the_merged_c2_code`;
    - `allowed_plan_sources == []` from the Qwen-failure-proof path (`wp8_evaluation.py:2478-2500`) in `test_wp8_evaluation::test_fork_expectation_advertises_only_proven_ledger_failure` (3 cases);
    - `test_edit_window_profiles::test_the_attest_different_model_overlay_loads_and_changes_only_the_trust_scope` (trust-scope overlay).
- **Lint and types:** Ruff check and format check on the 19 changed Python files are clean (fixes applied with Edit). Mypy on the changed source and script files is clean; `tests/support/residency.py` and `tests/unit/test_wp8_residency.py` are clean with `tests/unit` on `MYPYPATH`.

**Mutants.** 11 of 11 killed by assertion failures, never collection errors. Script: `.tmp/resid636/mutants.py` (scratch copy per mutant, focused `-k` tests through `test_slot.py`); report: `.tmp/resid636/mutants.txt`.

| # | Mutation | Killed by |
|---|---|---|
| M1 | `bound > cap` → `>=` | registry |
| M2 | held residue dropped | registry/nested |
| M3 | lease domains merged | bound/freeze |
| M4 | packing → `min(units, distinct GPUs)` | triangle |
| M5 | CPU units skipped | sam_units |
| M6 | execute-site reserve removed | execute-at-cap |
| M7 | release before verified stop | failed-second-launch |
| M8 | candidate-review `begin_job` before the reserve | review-at-cap |
| M9 | obsolete refusal kept | config |
| M10 | D1 memo ignores the used GPUs | property |
| M11 | D2 exit releases launched specs | unverified |

**Configuration audit.**

| Setting / value | Validated config | Example/profile | Non-default override test | Refusal test | Class |
|---|---|---|---|---|---|
| `resources.max_resident_heavy_models` | `StrictInt` `ge=1`, required (`wp8_contracts.py:490`) | `wp8.example.yaml:149` = 1 (the only WP8 settings profile; fixtures derive from it) | `test_residency_cap_is_a_consumed_profile_value_without_a_ceiling[3,10**9]`; `test_freeze_refuses_a_second_lease_domain_above_the_cap` (cap 2 admits) | `test_residency_cap_refuses_a_missing_or_invalid_value` (0, -1, True, 1.0, "1", None, missing) | configurable |
| Lease domain (existing `gpu_lease.lease_directory` per section) | existing schema; resolved inside the root under `.tmp` | `configs/dev.yaml` → fixture profiles | `test_freeze_refuses_a_second_lease_domain_above_the_cap` (`.tmp/gpu-leases-sam`); `test_equivalent_lease_spellings_share_one_domain` | `test_lease_directories_outside_the_root_refuse` | configurable (existing) |
| Unit inputs (existing `device`, `gpu_ids`, `workers_per_gpu`, `worker_count`, `share`, vision `deployment_mode`/`replica_device_groups`) | existing schemas; read only | dev profiles | `test_sam_units_follow_the_section` (two GPUs, CPU ×3, budgeted, external); `test_vision_units_follow_the_replica_groups` | `test_unclassifiable_sections_refuse`; `test_a_cuda_section_without_a_lease_refuses` | configurable (existing) |
| Preflight `gpu_ids` (derived, no new key) | route-owned units | none needed | `test_preflight_gpus_come_from_route_owned_units` (managed gives (0, 2, 3); external VLM gives ()) | the same test: missing profile and duplicate owner give `None` | derived |

**Literal classification.**
- `RESIDENCY_CAP_EXCEEDED` (reason code), `ResidencyPhase`/`HEAVY_PHASES` (phase names) and `ge=1` (0 admits no heavy phase): protocol-bound.
- `approved_directories={".tmp"}` in `_domain`: safety-bound (lease directories stay inside the root's `.tmp`, as for the lease runtime).
- Test caps, the 256 KiB `tracemalloc` bound and the unit-free reservation helper in `tests/support/residency.py`: test-only.
- No defect literal.

**Docs touched.**
- `configs/README.md:326`.
- `docs/gpu-execution.md` WP8 section: the residency paragraph, including the per-process scope and the FC-1.6 residual that two lease directories on one GPU are summed.
- `docs/note/R3-config-effect-findings.md:234`, with its index line in `docs/note/README.md`.
- Not touched: `implementation-notes.md` (docs are written once at acceptance, by the PM).

**not_run.**
- Full suite and Ubuntu: worktree rule; CI is canonical.
- GPU and live runs: not authorized.
- The Hypothesis `explore` profile: the reviewer's hunt.
- The POSIX branch of the Windows-only domain test.
- The `test_c56_round4` shell contract: `C56_BASH_EXECUTABLE` is unset.

**Deviations.**
- Order: the code was written before the red tests. Red evidence comes from the pre-edit snapshot, not from runs in place.
- Red for the module tests is at collection level, because the module is new.

**Open PM question.** Resolved by the PM as D6 (below).

### D6 (PM correction, 2026-11-22)

- **Root cause:** the registry packed held and candidate units as one set, so a same-GPU, same-directory unverified residue (FC-3.3) or outer session (FC-2.3) added 0.
- **Fix (`wp8_residency.py`):**
  - Registry tokens now carry their session (one `reserve()` call is one session).
  - The new `co_residency_total(sessions)` is the sum of each session's own exact D1 bound; `reserve()` checks `co_residency_total([*held sessions, candidate]) <= cap` under the lock.
  - New `ResidencyRegistry.total()`.
  - The module docstring now states the corrected invariant.
- **Class sweep:**
  - The four admission sites all go through `reserve_residency` → `ResidencyRegistry.reserve`, so they are fixed in one place.
  - The freeze check (`require_route_residency`) bounds one phase, which is one session, so it is unchanged and correct.
  - The preflight binding is a GPU union, not a bound, so it is unchanged.
  - Tests and the doc that state the bound are updated.
- **Red on the pre-D6 bytes** (`test_wp8_residency.py` + `test_wp8_live.py -k` D6 cases): 5 failed.
  - `DID NOT RAISE ResidencyError` for the FC-3.3 registry test, FC-2.3 nested on the outer GPU and directory, and FC-3.3 through the real `ServiceSession`.
  - The execute row at the same GPU and directory was admitted (`watchdog_triggered` instead of `residency_cap_exceeded`).
  - `ResidencyRegistry.total` was missing for the time-shared test.
- **New and changed tests:**
  - `test_one_time_shared_session_on_one_gpu_and_directory_is_one_model` (editor + SAM + vision on GPU 0, one directory: bound 1, admitted at cap 1).
  - `test_an_unverified_residue_on_the_same_gpu_and_directory_blocks_cap_one`, `test_a_nested_session_on_the_outer_gpu_and_directory_refuses_at_cap_one` (the outer reservation stays intact and is released on exit) and `test_an_unverified_same_gpu_residue_blocks_the_next_session_at_cap_one`.
  - The execute-site test is parametrized `same-gpu-dir` / `other-dir`; the other-directory and CPU variants are kept.
  - Hypothesis property `test_cross_session_total_is_the_sum_of_per_session_maxima`: the total equals the sum of per-session brute force, and one more same-GPU session always refuses.
  - Updated to the summed semantics: `test_registry_admits_up_to_the_cap_and_refuses_all_or_nothing` (4/3 heavy messages, caps 2/3), the concurrency test (`total() == 3`), and the failed-second-launch test (cap 3 for residue 1 + session 2).
- **Green:** `test_wp8_residency`, `test_wp8_live`, `test_wp8_live_runtime`, `test_multi_owner_cleanup`, `test_support_preview_wp8` and `test_wp8_live_process` gave 470 passed and 1 failed. The failure is the known pre-existing `test_accepted_ground_phase_reads_real_v08_evidence_and_closes_continuations` (C2 revision ≠ running code revision).
- **Lint and types:** Ruff check is clean and `ruff format --check` reports "3 files already formatted"; mypy is clean on `wp8_residency.py` and `test_wp8_residency.py`.
- **Mutants:** 2 of 2 killed on a scratch `src` copy (`.tmp/resid636-d6/mutants_d6.py`, report `mutants_d6.txt`): D6-M1 packing across sessions (5 failed) and D6-M2 held residue dropped (5 failed).
- **Named sets:** not rerun. None of their files imports the changed registry functions; the static `test_config_key_effect` scan already covers the unchanged module classification.
- **Docs:** `docs/gpu-execution.md`, the WP8 residency sentence (per-session packing, the time-shared case counts 1, sessions summed, why residue and nested sessions block at cap 1).
- **not_run:** the full suite and Ubuntu (CI), GPU and live runs, and the Hypothesis `explore` profile (the reviewer's hunt).

## AUTO PROGRESS 2026-11-22T02:13:14+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-residency`
  - `M configs/README.md`
  - `M configs/evaluation/wp8.example.yaml`
  - `M docs/gpu-execution.md`
  - `M docs/note/R3-config-effect-findings.md`
  - `M docs/note/README.md`
  - `M scripts/wp8_editor_comparison.py`
  - `M src/image_correction/wp8_contracts.py`
  - `M src/image_correction/wp8_evaluation.py`
  - `M src/image_correction/wp8_live.py`
  - `M src/image_correction/wp8_live_process.py`
  - `M src/image_correction/wp8_live_runtime.py`
  - `M tests/support/config_effect_allowlist.py`
  - `M tests/unit/ceiling_free_int_fields.py`
  - `M tests/unit/test_c56_round4.py`
  - `... 11 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tasks/R3_RESIDENCY_636_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/docs/gpu-execution.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/.tmp/resid636-d6/mutants_d6.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/src/image_correction/wp8_residency.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_wp8_residency.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/unit/test_wp8_live.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/docs/note/README.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/docs/note/R3-config-effect-findings.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/configs/README.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-codex-worker/tests/support/config_effect_allowlist.py`
- last assistant text: Now the 'D6' subsection in '## Build':
