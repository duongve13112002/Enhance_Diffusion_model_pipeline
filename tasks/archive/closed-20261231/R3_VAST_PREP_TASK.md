> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VAST-PREP (Batch A), Step 0

Branch `r3-vast-prep-20261023` @ `dc39d582`. Requirements: R-261, R-169, R-218. Decisions 204, 218, 408, 417, 430, 459-461, 475, 481. State: STEP 0, waiting for PM approval. No edit made except this file; no network, no Vast, no download.

## Brief header

- **Goal:** one prep package, ready for the user's explicit go (decision 417): H200 VLM profile plan, round plan with hours/USD, readiness-gap list.
- **Done check:** (a) `docs/note/` round-plan note with a per-task table (download, GB, GPU h, USD at a cited price); (b) `configs/linux-h200.yaml` loads with `qwen38-27b` and its unit test passes; (c) gap list, each gap with file:line and a fix or owner; (d) no `unknown` hash invented.
- **Scope (after approval):** `tasks/R3_VAST_PREP_TASK.md`, one new `docs/note/` file plus its index row, `configs/linux-h200.yaml` (VLM and `verification` blocks), one new/extended test. Not PM-owned files.
- **Run limit:** CPU only, read-only Hub metadata via project network rules; no paid call.
- **Trivial:** no.

## Step 0

### Facts already read (source-verified, this worktree)

- `src/image_correction/model_artifacts.py:97-133` already registers `qwen38-27b`: repo `unsloth/Qwen3.8-27B-GGUF`, rev `4ca720788d1e01f1bff70c033e0d0028fd02e502`, `Qwen3.8-27B-UD-Q2_K_XL.gguf` 9,828,981,664 B, sha256 `fd4730dd...ddb0`, `mmproj-F16.gguf` 927,607,488 B, sha256 `cbb841a9...e43e` (comment: read from the Hub tree API). I will re-check these against the Hub API, not trust the comment.
- `configs/linux-h200.yaml:3-9` verification block and `:1848-1870` vlm provider are still `qwen35-2b` and `independence_scope: trust_all`.
- The Vast kit (`scripts/vast/*`, `configs/vast/{l40s,rtx5090}-host.json`, N079) is built for an L40S with a 45 GB cap and a 6 h rental (decision 221), 256 of 360 min serial. There is no H200 host profile.
- `tasks/R3_GPU_BATCH_RUNBOOK.md` is the 8 GB runbook; the round plan links to it, never copies it.
- N079 and N081 hold no hourly price. N070-h200-vlm-candidates ranks Qwen3.5-27B bf16 first, which decision 218 supersedes for the server VLM.

### Unknowns and failure modes

1. Price: a live Vast price may not be quoted. USD will be a formula (hours x price) with a price taken from a cited page or marked `unknown`.
2. FP8 and SGLang/vLLM arms of decision 408 need the exact `Qwen/Qwen3.8-27B-FP8` file closure and size. If the card is unreachable, the row stays `unknown`.
3. A single 27B model that plans and verifies is `same_model`, and `trust_all` would hide that. The independence setting has to be changed by validated config, not in source.
4. A profile edit can break `tests/unit` profile loaders, or the linux-h200 managed-VLM check ("managed devices must match execution GPU IDs").
5. Stale evidence scopes: the R-261 gates and qualification digests in the profile may be bound to `qwen35-2b`.

### Questions (ranked, with proposed answers)

1. **Hardware target.** The kit and decision 218's "45 GB budget" describe an L40S. R-261 and decision 430 name an H200. Proposed: the round runs on an H200 (the 45 GB cap stays as a configured VLM VRAM budget on a shared GPU), and I add `configs/vast/h200-host.json` only if you confirm. Otherwise I plan on the L40S kit and say the R-261 H200 numbers cannot be claimed.
2. **Trust policy.** Proposed: `independence_scope: model` with `attesting_providers: [local]`. The same model does planning and verification, so the report labels it `same_model`, and a verifier pass is not independent evidence. Do you want a different mapping?
3. **Primary GGUF vs FP8.** Proposed: the profile commits GGUF (decision 218). FP8 on SGLang or vLLM stays a documented arm of 408 with `unknown` rows until the Hub file closure is read. No second committed profile.
4. **Price source.** Proposed: quote Vast's public pricing page and label the date, as an estimate. A live-offer query is a Vast API call, which is forbidden here.
5. **Haiku arm (412).** Proposed: not part of the H200 round; reported separately as its own arm.

### Plan

1. Re-read the HF API for the two `unsloth/Qwen3.8-27B-GGUF` files, the revision, the `mmproj` choice and the `Qwen/Qwen3.8-27B-FP8` closure. Read-only metadata through the project network rules. Compare with `model_artifacts.py`.
2. Round plan table: model download sizes (VLM 9.83 + 0.93 GB, SAM 3, embedding, SDXL inpaint, FLUX.2 Klein 4B, Qwen-Image-2.1 from N081, runtimes), three flows x >= 30 jobs with the 30/30/40 s targets, requalifications (runbook s2), warm pool (388, profile not yet built), the 408 VLM order. GPU hours = kit serial estimate plus the per-flow job time. USD = hours x the cited price.
3. Readiness gaps: run the linux-h200 profile load and the Vast kit tests once. Check the profile for stale `qwen35-2b` references, and check the host profile, the kit steps and the evidence scopes.
4. After approval: edit the profile and test, write the note, update the note index, report.

### Configuration impact

Affected: `verification.model_id`, `verification.independence_scope`, `vlm.providers.*` (family, variant, quantization, `model_id`, repository, revision, hashes, runtime), `vlm.roles`, and the VLM VRAM budget. Schema: `VlmProviderSettings` and `VerificationSettings` in `config.py`, plus `APPROVED_VLM_GGUF_IDENTITIES`. Profile source: `configs/linux-h200.yaml`. No new schema is planned. Each row needs a non-default override test (the 2B profile still loads) and a refusal test (wrong hash, wrong revision, or a missing projector is refused). If H200 hours, price or job counts need new fields, I will report that rather than add them in source. The round plan is documentation only.

Step 0 approved by the PM (answers below).

## Steps (state: READY FOR REVIEW, uncommitted)

PM answers applied: Q1 the Vast round is an L40S (kit `configs/vast/l40s-host.json` already exists, so none added); the H200 is a later separate host (no host file invented). Q2 scope `model`. Q3 FP8 arms documented with `unknown` hashes. Q4 USD = hours x cited price. Q5 Haiku outside the round.

1. Hub re-check (read-only): revision, sizes and oids of the GGUF pair equal `model_artifacts.py:97-133`; FP8 head and size read; prices come from trackers (Vast's own page has no L40S or H200 rate).
2. Profile: `configs/linux-h200.yaml` selects `qwen38-27b` in `verification`, `vision` and `vlm.providers`, scope `model`, VLM budget 45 GB, RAM 16 GiB. `startup_timeout_seconds` stays 180 (600 forces `vlm.enhancement.timeout_seconds` >= 690, gap G4). `configs/README.md` line updated.
3. Tests: 6 new tests in `test_h200_profile.py`; pinned digests re-pinned in `test_auto_reference_off_golden.py`, `test_vlm_provider_neutral.py` (a revert helper keeps the POST_R1 and PRE_R1 chain proof) and `test_call_limit_null.py`; `test_claude_config.py` and `test_verifier_select.py` now expect the H200 profile's own scope and model.
4. Note `docs/note/R3-vast-round-plan.md` (tasks, downloads, hours, USD, gaps) plus its index row.

## Checks

- Focused run (slot limiter, `-n 2`): the 60 test files that mention `linux-h200`, plus `test_vast_host.py`, `test_vast_kit.py`, `test_vast_host_remote.py`: 9610 passed, 38 skipped, 3 failed (the stale pins in the golden and neutral tests). After re-pinning, `test_auto_reference_off_golden.py`, `test_vlm_provider_neutral.py` and `test_h200_profile.py`: 275 passed. The `test_call_limit_null.py` pin was updated before the 60-file run, which passed it.
- `ruff format --check` on the six edited test files: "6 files already formatted". `ruff check`: "All checks passed!". Mypy: `not_run` (no source file changed).
- Mutants: `not_run`; the change is configuration plus tests, and the refusal tests (changed hash, revision, filename, missing scope, split identity) are the probes.

## Configuration audit

| Value | Config field and profile | Override test | Refusal test | Class |
|---|---|---|---|---|
| VLM identity (model, repo, revision, hashes, filenames, paths) | `vision.*`, `vlm.providers.*`, `verification.model_id` in `linux-h200.yaml` | `test_the_registered_2b_vlm_stays_selectable_by_configuration_only` | `test_the_27b_vision_pair_refuses_a_value_that_is_not_the_registered_artifact` (4 cases), `test_vlm_identity_cannot_be_swapped_by_editing_a_hash` | artifact-bound |
| Trust scope | `verification.independence_scope` | the profile commits `model`; `test_claude_config.py` accepts all three scopes | a missing scope is refused (`test_the_profile_refuses_a_missing_independence_scope_and_a_split_vlm_identity`) | configurable |
| VLM VRAM and RAM budget | `vision.resources.gpu_vram_budget_bytes` 45 GB (decision 218), `ram_budget_bytes` 16 GiB (assumption) | the `_set_topology` tests reuse the budget | existing B3 resource validators | configurable |
| Startup timeout | `vision.startup_timeout_seconds` 180 | unchanged | the existing deadline cross-check refused 600 with enhancement on | configurable |
| Context, slots, GPU layers | unchanged (28,672, 2, 99) | unchanged | unchanged | configurable, not touched |

## not_run

Mypy (no source change); mutants; live H200, L40S, Vast, download or paid call (forbidden); FP8 per-file hashes (unknown, not read); live Vast prices (no console access); measured 27B cold-load time.

## PM decision pending user review

Gap G3: `independence_scope: model` with one 27B model leaves every verifier reading untrusted, so no job can pass automatically on the committed H200 profile until another model or provider attests. Applied as answered. The alternative is `trust_all` with the `same_model` label in reports.

## Cleanup

Scratch `.tmp/r3-vast-prep/` removed at handoff. Nothing running. No git write.

# Batch C, Step 0 (waiting for PM approval)

Branch `r3-vast-prep-20261023` @ `93143ae0`. Requirements: R-261, R-169. Decisions 417, 459, 460, 475, 481, 483 (user: "đề xuất bạn ok đó nha" = option A). State: STEP 0; only this file is edited; no network, Vast, download or paid call; no job set frozen or registered.

## Unknowns (ranked)

1. Does `same_model` reach the report and the job records? `verification_contracts.py:349-370,547` and `visual_verifier.py:550` define it; `automatic_review.py` and `reviewed_ledger.py` use `relation`, but the path to the round report and the per-job record is not yet traced.
2. Where is the judge-vs-user agreement computed (R-261 >= 85%)? If no code reports it, that is a gap to write down, not to build.
3. Decision 340 rules for the job-set drafts (`infor.txt` prose, no hints): which text I may draw from without copying user evidence.
4. FP8 (item 4): `model_artifacts.py` registers only GGUF identities and no per-file hashes exist (gap G8), so I expect registry or adapter code; the item then stops at a plan.
5. Warm pool (item 5): extent of what exists (grep count 0 in the kit, G6).

## Plan (after approval)

1. Set `trust_all` in `configs/linux-h200.yaml`; trace and test the `same_model` label in the report and the job record; write the agreement rule (below 85% -> a verifier from a different model, option B, not built) in the round-plan note. This reverses the Batch A G3 choice (`model`), so the Batch A tests and pins that assume `model` are updated.
2. Three drafts of 30 jobs under `configs/evaluation/`, marked `unfrozen` and `proposal`, not registered; the existing 5- and 3-job plans stay untouched.
3. Kit steps in `configs/vast/l40s-host.json` for the 3 flows and requalification rows 5 and 6, linking the runbook; kit tests prove the schema; the `deadline_minutes` 360 vs 574 gap stays reported.
4. FP8: profile or overlay only if that suffices, else a plan and STOP.
5. Warm pool: analysis note only.

## Batch C progress (PM go received; superseded by "Batch C result" below)

PM answers: update the Batch A tests in this batch (name decision 483 as the cause of each re-pin); trace the agreement metric first and write a gap entry if missing (no build); drafts live beside the existing plans, marker `proposal-unfrozen` in file name and content, runner refusal test; FP8 and warm pool as planned; focused tests at `-n 2` through the slot limiter; Ruff once; mypy and 3 mutants only if `src` changes.

Done so far (DO NOT REPEAT):
1. `configs/linux-h200.yaml` `independence_scope: trust_all` (comment cites 483 and the 85% rule); `configs/README.md` line 14 updated. Re-pinned for decision 483: `test_auto_reference_off_golden.py` (f9f69447...), `test_vlm_provider_neutral.py` (bare f9f69447..., arm412 693311da...), `test_call_limit_null.py` (ff55a575...), `test_claude_config.py` (all profiles `trust_all`), `test_h200_profile.py` (old `model` test replaced; new test `test_the_same_model_label_reaches_the_edit_and_generation_records`). Label path traced and already persisted: `VerificationProvenance.relation` is derived from identities (`verification_contracts.py:488-506`), `is_independent_from_planner` is False for `same_model` even under `trust_all` (`:537-549`), the edit disposition carries `verifier_relation` (`automatic_review.py:694`, test `test_verifier_relation_is_recorded_for_every_independence_scope`), the generation report carries `GenerationVerificationProvenance.relation` (`visual_verifier.py:549-550`).
2. Agreement metric TRACED: it EXISTS as `scripts/r3_a0/agreement.py` (per requirement, per image intent_met, quality; exact Clopper-Pearson; verdict `meets`/`below`/`undetermined` vs `--target`; test `test_r3_a0_scripts.py:729+`; used in R3-PHASE-A0 on 16 images, 84/94 = 0.894 requirements, intent 11/15 = 0.733, both `undetermined`). Gap (for the next batch, first item): it is bound to the A0 rubric (`rubric-v1.json` images, label keys `a|image|index`), the judge rows come from `vlm_judge_reader.py` (managed Qwen 2B on 16 images), the output has no `relation`/`same_model` field, and no step or input feeds it the round's job sets or the 27B judge. Next batch: (a) a round rubric generated from the registered sets, (b) judge rows from the H200 27B run with the verifier relation copied into the report, (c) tests: label/judge pairing, unsure exclusion, below-target verdict names option B.
3. Runner refusal: `scripts/r3_e2e/run_generation_e2e.py` `UNFROZEN_PROPOSAL_MARKER` (`plan_unfrozen_proposal`) in `_plan_names` (content) and `read_plan` (file name). Tests in `test_r3_e2e_generation_driver.py` (refusal by name, by content, renamed file, case/blank variants, 30 jobs x nine categories per set, edit digests zero). Four files written in `configs/evaluation/`: `r3-e2e-{generation,edit,generate-edit}-plan.proposal-unfrozen.json` (30 cases each) and `r3-e2e-generate-edit-followups.proposal-unfrozen.json` (30 follow-up edit prompts, no reader). Generator script is scratch (`.tmp/batch-c/make_sets.py`).
4. Focused run before the kit work: 1249 passed, 1 failed (`test_call_limit_null` pin, since re-pinned, not rerun).

Findings that shape item 3 (kit):
- Kit steps are `plan`-phase entries; `requires_files` missing -> `not_run: missing_input`, so steps that need operator-supplied files stay inert. Placeholders come from `inputs`/`prompts` keys (any key allowed). The deadline guard (360 min) would mark later steps `not_run: deadline`.
- The derived kit profile comes from `dev.yaml` (`generation_pipeline.enabled: false`, evidence bound to `runs/r3-gpu/...` paths that do not exist on a fresh host). The flow driver needs a flow runtime profile, a preflight profile (`configs/preflight/*.yaml`, `enabled: true`) and a running listener (the driver starts none; arm C also needs `correction-serve`). The kit has no listener lifecycle for flows (gap).
- WP10 VLM requalification needs stored job/authorization/verifier dirs from earlier runs, so it cannot be a kit step (gap: user/PM-run).
- Row 7b (FLUX global edit) needs the listener `flux_global_edit.mode: qualification` set by hand in the profile (gap).

## Batch C result (state: DONE, uncommitted; the PM commits)

| Item | Result |
|---|---|
| 1. Decision 483 | DONE. `trust_all` in `configs/linux-h200.yaml`; `same_model` reaches the generation provenance, the edit disposition and the provenance dump (test `test_the_same_model_label_reaches_the_edit_and_generation_records`). Agreement rule and gap entry G14: [round plan s7](../docs/note/R3-vast-round-plan.md). Metric exists (`scripts/r3_a0/agreement.py`), so nothing built; the wiring is the first item of the next batch (decision 475) |
| 2. Job sets | DRAFTED, not registered: four `*.proposal-unfrozen.json` files, assumptions and four user questions in [R3-job-set-proposals](../docs/note/R3-job-set-proposals.md); the runner refuses them (`plan_unfrozen_proposal`, name and content) |
| 3. Kit | DONE, inert until inputs exist: `requal-{flux,qwen,qwen-2048,sdxl}-images-edit` (new `scripts/vast/with_source_digest.sh`), `flow-generation`, `flow-edit`, `flow-generate-edit`, in both `l40s-host.json` and `rtx5090-host.json`. Kit total 256 -> 420 min; `session.deadline_minutes` stays 360 (PM decision pending user review: raise it or use two rentals). Not covered: FLUX/Qwen HTTP rows (rebind steps), row 7b, WP10 VLM requalification, the listener lifecycle and flow runtime profiles (G1, G12), the follow-up half of generate+edit (G13) |
| 4. FP8 | STOPPED at the plan ([round plan s8](../docs/note/R3-vast-round-plan.md)): a profile route exists (`vision.served_model`), but the arm needs a hash closure (one hub read), a kit VLM serve script and step, and a user answer on what `fp8` means. Correction to G8: the registry is not the only route |
| 5. Warm pool | ANALYSED, not built ([round plan s9](../docs/note/R3-vast-round-plan.md)): the code and the H200 example exist; missing are the host files, the L40S profile, the kit entry and the measurement. Decision 399 raised the budget the brief quotes from 388 (24 GiB RAM, 6 CPU); decision 400 gives the L40S the same pool |

Checks (all on this worktree, CPU, `-n 2` through the slot limiter):
- Broad run before the last edits: 111 test files naming `linux-h200`, `vast`, `r3_e2e` or `run_generation_e2e`: 19569 passed, 47 skipped, 2 failed (`test_vast_host_runtime.py::test_the_embedding_plan_steps_take_the_rendered_embedding_service_profile` for both host files: the flow steps read their own `--config`; test updated).
- Rerun after the fixes and the Ruff edits (`test_vast_host_runtime`, `test_vast_host`, `test_vast_kit`, `test_r3_e2e_generation_driver`, `test_h200_profile`, `test_claude_config`, `test_vlm_provider_neutral`): 864 passed, 4 skipped.
- Ruff: the first run found 9 findings (1 import order, 2 unused `noqa`, 5 line length, 2 files to format); fixed, then `ruff format --check` printed `10 files already formatted` and `ruff check` printed `All checks passed!`.
- Mutants (scratch copy `.tmp/batch-c/mut`, not tracked): M1 `startswith` to `endswith` on the content marker, M2 drop `.strip()`, M3 drop `casefold()` on the file name, M4 invert the name check. M1 and M2 were killed. M3 and M4 survived the first test set (the content marker masked the name check), so `test_the_unfrozen_marker_in_a_file_name_alone_refuses_without_case_and_a_plain_name_reads` was added; both are killed now. Mutants ran against the script only, since `src` is unchanged.
- `not_run`: mypy (no `src` change; `scripts/` is outside its scope); the Windows-skipped Linux tests (`test_batch_c_images_edit_wrapper_appends_the_digest_of_the_staged_source` needs bash and `sha256sum`, so Ubuntu CI runs it); any live, host, GPU or paid check.

Configuration audit (Batch C):

| Value | Where it lives | Example/profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `verification.independence_scope` | `configs/linux-h200.yaml` | `trust_all` | `test_one_27b_model_planning_and_verifying_is_same_model_and_trusted_by_decision_483` | existing scope validation (missing scope refused, unchanged) | configurable |
| Images-edit route ids, seed, strength, rounds, poll, prompt | host profiles, `prompts` | both host JSON files | `test_batch_c_steps_format_completely_and_name_routes_the_dev_profile_declares` | the step formatter refuses an unknown placeholder (existing `test_command_placeholders_are_filled_and_unknown_ones_fail`) | configurable |
| Flow plans, flow profiles, preflight, client | host profiles, `prompts` | both host JSON files | `test_the_embedding_plan_steps_take_the_rendered_embedding_service_profile` | `test_batch_c_flow_steps_are_not_run_until_the_operator_supplies_the_inputs` (`not_run: missing_input`) | configurable |
| Step minutes, timeouts, `heavy` label | host profiles | both host JSON files | `test_step_schedule_is_cumulative_and_reports_the_overrun_of_the_six_hour_budget` | existing step-spec validation | configurable |
| Marker `proposal-unfrozen` | `run_generation_e2e.py` | none | the name and content refusal tests | `plan_unfrozen_proposal` | protocol-bound (a safety guard against running an unapproved set) |
| Job-set contents, `n`, deadlines, cooldown | `*.proposal-unfrozen.json` | the drafts | n/a (unfrozen drafts) | refused by the runner | configurable, awaiting the user |
| Pins in the five re-pinned tests | tests | n/a | n/a | n/a | test-only (cause: decision 483) |

Handoff labels: **Current status** Batch C done and uncommitted. **What was already done** items 1-5 above. **What the next agent must do** wire the agreement metric (G14), add the HTTP rebind steps and the flow listener and profiles (G1, G12), the follow-up runner (G13); the user answers the job-set, deadline and FP8 questions. **What must not be repeated** the agreement-metric trace, the warm-pool and FP8 analysis, and the kit inert-step design.

Scratch `.tmp/batch-c/` removed at handoff. Nothing running. No git write.

## Configuration impact

Affected: `verification.independence_scope` (profile value), the kit step list and `session.deadline_minutes` (kit JSON), the job-set files (data), the report label (no new field expected). Each needs a non-default override test and a refusal test (missing scope refused; kit step with a bad reference refused). A new schema field would be reported, not added in source.

# Batch D, Step 0 (waiting for PM approval)

Branch `r3-vast-prep-20261023` @ `84324588`. Requirements: R-258, R-261, R-169. Decisions 315, 408, 417, 457, 459-461, 481, 483; user answers 484-487 (2026-10-23, "1 A 2A 3 A 4A"). State: STEP 0; only this file is edited; no network, Vast, download or paid call yet. Header: goal = freeze the approved sets and close the kit gaps, ready for the user's go; done check = the finish checks in Plan step 8; scope = `configs/evaluation/`, `configs/vast/`, `configs/hosts/`, `configs/services/`, `configs/artifacts/`, `scripts/r3_e2e/`, `scripts/vast/`, possibly `src/image_correction/vast_host.py`, tests, one `docs/note/` file plus index row; not PM-owned files. Trivial: no.

## Facts read (this worktree)

- `run_generation_e2e.py`: `read_plan` refuses a marked file name (`:553`) and `_plan_names` a `registered_set` starting with the marker (`:446`). Closed key sets for `r3-e2e-generation-plan/2` and `r3-e2e-edit-plan/1` (`:130-160`). Edit cases need `source_image` plus a 64-hex `source_sha256`; `read_plan` recomputes it for every source (`:580-588`). An all-zero digest is only refused indirectly (a mismatch or a missing file); there is no explicit refusal and no approval record.
- Proposals: `registered_set` text begins `PROPOSAL-UNFROZEN`; every edit digest is zero; `n` = 2, cooldown 60, deadlines 3600/14400 (copied from the 8 GB examples). The edit plan names `flux2-klein-images-edit`. The follow-up file has `followups[{case_id, edit_prompt}]` and no reader.
- Kit (`l40s-host.json`): `session.deadline_minutes` 360; flow steps `flow-generation/-edit/-generate-edit` take plans and flow profiles from `prompts`/`inputs` keys and are `not_run: missing_input` until those exist; the flow steps start no listener. `vast_host.py:364` `StepSpec`, `:416` `SessionPlan`, `:690` session keys.
- `scripts/r3_a0/agreement.py`: `compare(rubric, judge, labels, alpha, target)`; rubric `images[{image_id, case}]` plus `cases[case].requirements`; labels `a|image|index`; judge rows `{image_id, question_id r<n>, answer, error}`; verdict `meets|below|undetermined`; CLI requires `--rubric-sha256`.
- `concept_model_pool.py` and `configs/services/concept-models.h200.example.yaml` exist (idle 900, 24 GiB RAM, 6 CPU, 12 GiB VRAM); `configs/hosts/` has only dev-8gb and generic gpu-host examples.

## Unknowns and failure modes

1. Edit-source gate: a bound plan with real digests but no proof of the user's approval would run on unapproved images. The gate must fail closed on zero, missing, extra, duplicate and mismatched entries, and on a digest edited after approval.
2. The flow runtime profiles (G12) are not derivable from `dev.yaml` (`generation_pipeline.enabled: false`); the 8 GB flow profiles (`r3-gen-8gb*.example.yaml`, `configs/preflight/r3_e2e_generation.example.yaml`) show the shape but are 8 GB-bound. I will read them before deciding how much belongs in `vast_host.py` (a `src` change adds mypy and mutants) and how much is committed data.
3. The 480-minute session is a budget, not a fit: kit 420 min plus the Qwen arm (about 30), FP8 arms (about 45) and the warm-pool measurement (about 15) is about 510. The deadline guard marks the tail `not_run: deadline`; step order decides which arm is lost. The loader does not refuse an overrun.
4. FP8: 81 files, about 30.9 GB; per-file LFS oids must come from the Hub tree at one pinned revision. If the hub is unreachable the manifest is not written and the item stays `unknown` (no invented hash). That the pinned vLLM and SGLang versions load this repository is unverified (live).
5. Warm pool on an L40S: the pool's 12 GiB VRAM plus the 45 GB VLM cap exceed 48 GB if both are resident; the host lease must serialise them. The pool VRAM check is per pool only.
6. Agreement needs the user's labels for round jobs; their producer (`generate_label_page.py`, `unblind_e2e_results.py`) and shape are not yet read. The wrapper must refuse a mix of `relation`/`independence_scope` values and a missing label.
7. Size: this is one very large batch. If it cannot finish I stop at a clean boundary and label each item done or `not_run`; I do not stub.

## Questions (ranked, proposed answers; none blocks Plan step 1)

1. **Proposal files.** Proposed: keep the four as refused history (not edited, SHA-256 pinned in a test). They are the byte-reference for the prompt-equality test and their refusal tests already exist; removing them would move the reference into the test as a copy. Registered files get new names without the marker.
2. **Deadlines.** 486 fixes `n` = 1, cooldown 10 and the kit 480; it names no job or run deadline. Proposed: keep the copied 3600/14400/120/5 and log "PM decision pending user review"; a hung job is bounded by the kit step timeouts (90/90/120 min). Alternative: 120 s per job to match the 1-minute step limit.
3. **Approval gate (item 1).** Proposed: manifest `data/r3-e2e-edit/sources/approval.json`, schema `r3-e2e-edit-source-approval/1`: `registered_set`, `approved_by`, `approved_at`, `entries[{case_id, source_image, source_sha256, origin: flux2-laptop|user-photo, approved: true}]`. A script `bind_edit_sources.py` fills the digests of the registered edit template and writes the runnable plan only if the manifest matches the template exactly. The runner also (a) refuses any all-zero or unset digest explicitly and (b) requires `--source-approval <manifest>` for edit plans, cross-checking id, path, digest and `registered_set`. The template with zero digests stays unrunnable. Schema `/1` keeps its closed keys (no bump).
4. **Follow-up half (G13).** Proposed: new `scripts/r3_e2e/run_followup_edits.py` and schema `r3-e2e-followup-edit-plan/1` (registered_set, follow-ups `{case_id, edit_prompt}`, provider_profile_id `flux2-klein-images-edit`, edit policy, same deadlines). Its source is the first half's verified deliverable (digest from that run's record); it runs through the same correction service; total per job (generation + follow-up) is recorded against the 40 s target. A failed or unverified generation is a failed job with the follow-up `not_run: generation_failed`, counted in the denominator, never dropped.
5. **Flow lifecycle (G12) and deadline scope.** Proposed: wrapper `scripts/vast/run_flow.sh` starts the listener, waits for health, runs the runner, then stops the listener and checks VRAM release in a trap, one kit step per flow (the `serve_common.sh` pattern). Flow profiles are committed (`configs/evaluation/vast-flow-*.yaml`, preflight likewise) with L40S/H200 values, not operator-local files. `session.deadline_minutes` 480 goes to `l40s-host.json` only (the round host); `rtx5090-host.json` keeps 360 but gets the new steps for parity.

## Plan (after approval; one step at a time, two task-file lines each)

1. Research: Hub tree for `Qwen/Qwen3.8-27B-FP8` at its head (read-only, per-file oids, record the revision); vLLM and SGLang docs for serve flags; read the 8 GB flow profiles and preflight, the label tools, `serve_common.sh`, an existing `configs/artifacts/` manifest. Record in `docs/note/`.
2. Freeze: write `r3-vast-{generation,edit,generate-edit}-plan.json`, `r3-vast-edit-qwen-plan.json`, `r3-vast-generate-edit-followups.json`; `registered_set` ids without the marker; `n` = 1, cooldown 10; prompts byte-identical. Tests: equality with the four proposal files, ids, 30 cases, nine categories, `n`/cooldown values, override (another value loads) and refusal (missing key refused).
3. Edit-source gate: explicit zero-digest refusal, `--source-approval`, `bind_edit_sources.py`, manifest schema; tests for each fail-closed case above plus a Hypothesis property (any single-field mutation of an approved manifest is refused).
4. Source scenes (485): 30 prompts, one per edit case id (for example `edit-cnt-02`: five birds on a wire), scene only, no edit hint (decision 340); a laptop generation plan (`r3-e2e-generation-plan/2`, case ids = edit ids, `n` = 1, FLUX.2 GGUF route); the approval manifest template. NOT run; the prompts go to the user with the images.
5. Qwen arm (487): separate plan and kit step `flow-edit-qwen`, `blocking: false`, last in order, `provider_profile_id` `qwen-image-images-edit`, reported as its own arm, `not_run: deadline` by the existing guard. Tests: the main flow never depends on it; the plan names the same approved sources.
6. Agreement: `scripts/r3_e2e/round_agreement.py` builds a rubric from the registered sets, reads the user labels and the 27B judge rows, calls `compare`, copies `relation` and `independence_scope` into the report (refuses a mix) and prints the option-B rule on `below` or `undetermined`. Tests as in round plan s7.
7. Kit: deadline 480; `run_flow.sh` and flow profiles (G12); `run_followup_edits.py` and its kit wiring (G13); FP8 manifest, fetch entry and serve steps for vLLM and SGLang (408(1), call-and-parse only); warm-pool host files (`configs/hosts/h200.example.yaml`, `l40s.example.yaml`), `configs/services/concept-models.l40s.example.yaml`, kit entry. Loader and step-schema tests; the minute total versus 480 is reported.
8. Finish checks: focused tests (slot limiter, `-n 2`); 3-10 mutants on changed lines (scratch copy); Ruff once; mypy once only if `src` changes; configuration audit in this file; round-plan note updated once (G1, G2, G12-G14, s7-s9) plus the notes index row; scratch removed; nothing running; no git write.

## Configuration impact

## Batch D progress (PM go received with decisions 488-492; state: IN PROGRESS, uncommitted)

PM additions applied to the plan: 489 (first rental = L40S report-only: FULL local pipeline per 455, the 290/304/305/287a/289a experiments, approved features), 490 (round = 120 approved prompts + 340 `infor.txt` set + keyword/cultural + decision-310 count images), 492 (FLUX.2 main, Qwen-Image-2.1 and SDXL REQUIRED extra arms, never optional, reported separately; supersedes my "optional" Qwen step), 455 stage table (below), 408 A+ SGLang GGUF+mmproj 1-image check with config switch, step order inside 480 min with a minutes table, anything past 480 reported with minutes.

Done so far (DO NOT REPEAT):
1. FP8 closure (research + manifest): Hub tree (read-only, paginated by `Link` header; the first 50-entry page misled: the real tree is 81 files, 30,890,049,597 B) at head `017b9c7af6b5689d5dd426a76e0bc077eb5ca20a`, apache-2.0, lastModified 2026-08-14. `configs/artifacts/qwen3.8-27b-fp8-017b9c7af6b5689d5dd426a76e0bc077eb5ca20a.json`: 77 files, 30,889,980,352 B (67 LFS oids = sha256 from the tree; 10 small non-LFS files hashed from the pinned-revision bytes, 10.3 MB total, DEVIATION from "no download": the Hub exposes no sha256 for non-LFS files; excluded: `.gitattributes`, `README.md`, `crc32.txt`, `safetensors-md5sum.txt`). No weight downloaded. Serve flags (WebFetch summaries, not raw): vLLM recipe `vllm serve Qwen/Qwen3.8-27B-FP8 --tensor-parallel-size 4 --max-model-len 262144 --kv-cache-dtype fp8 --reasoning-parser qwen3` (multi-GPU example; the kit uses 1 GPU values from config); SGLang cookbook `sglang serve --model-path ... --host --port`, `--reasoning-parser qwen3`, `--kv-cache-dtype fp8_e4m3`, `--mem-fraction-static`, `--chunked-prefill-size`; the FP8 card README names no serve flags beyond long-context. N038: SGLang 0.5.20 GGUF has NO mmproj/vision path, so the A+ check will probably record `images_seen: false` and the flow stays on llama.cpp (A); the switch is config + a recorded check.
2. Registered plans written (prompts byte-identical to the proposals, `n` 1, cooldown 10, deadlines 3600/14400 kept as safety ceilings, PM decision pending user review): `configs/evaluation/r3-vast-generation-plan.json`, `r3-vast-generate-edit-plan.json`, edit templates `r3-vast-edit-plan.json` (flux2-klein-images-edit), `r3-vast-edit-qwen-plan.json` (qwen-image-images-edit), `r3-vast-edit-sdxl-plan.json` (sdxl-images-edit), all with zero digests. Policy copied from the draft: `allow_global_edit` false although edit-glb-01..03 ask for global edits: PM decision pending user review. Proposals kept unedited as refused history.
3. Findings for the next steps: flow profiles are full copies of `dev.yaml` (about 2,650 lines) rendered by text replacement in `vast_host.py:render_vast_profile`; overlays in `configs/overlays/` are key fragments, not loadable files; the generate+edit flow is generation with `correction.mode: after_generation` over HTTP (`correction-serve`), the follow-up half is an edit run on the verified deliverable (`<run>/<case>/terminal.json` has `deliverable_file`, `deliverable_sha256`, `driver_wall_seconds`); the edit runner starts the correction composition in process (`_run_edit_live`). The serve lifecycle (`serve_common.sh`) is images-probe based; a VLM probe needs a new `vast_host probe-vlm`.

4. Edit-source gate (decision 485) done and tested (72 tests, `tests/unit/test_r3_vast_job_sets.py`): `src/image_correction/edit_source_approval.py` (closed-key manifest `r3-e2e-edit-source-approval/1`, `verify_plan_sources`, `bind_template`); `run_generation_e2e.py` refuses a zero digest in `read_plan` (`plan_source_digest_unset`), requires `--source-approval` for an edit plan (`source_approval_required`), refuses it for a generation plan, records `source_approval_sha256` in the run environment; `scripts/r3_e2e/bind_edit_sources.py` re-hashes every source file and writes the bound plans exclusively. The 280 existing driver tests still pass.
5. Follow-up half (G13, decision 460) done and tested (73 tests, `tests/unit/test_r3_followup_edits.py`): `src/image_correction/followup_edit_plan.py` (schema `r3-e2e-followup-edit-plan/1`, first-half outcome reader with digest re-check, edit-plan builder, per-job report: generation + follow-up seconds against `flow_target_seconds` 40 and each step against `step_limit_seconds` 60, a failed generation stays in the denominator as `generation_failed`); `scripts/r3_e2e/run_followup_edits.py`; registered plan `configs/evaluation/r3-vast-generate-edit-followups.json` (30 prompts byte-identical to the proposal). A path-traversal in `--generation-run` was found by the first test run and fixed (run-id grammar).

6. Source scenes (decision 485) done and tested (14 tests, `tests/unit/test_r3_edit_source_scenes.py`): `configs/evaluation/r3-vast-edit-sources-generation-plan.json` (30 scene prompts, one per edit case id, scene only, no edit hint, FLUX.2 Klein generator id `flux2-klein`, `n` 1; NOT run; the prompts go to the user with the images); `scripts/r3_e2e/write_source_approval.py` (after the user approved every image: copies verified scene deliverables to the source paths without overwriting, hashes them and writes the approval; a partial approval writes nothing).
7. Agreement wiring (G14, decision 483) done and tested (67 tests, `tests/unit/test_r3_round_agreement.py`): `src/image_correction/round_agreement.py` + `scripts/r3_e2e/round_agreement.py` (`build-rubric` from the registered sets and the runs' verified deliverables, using the frozen A0 judge protocol; `compare` through `scripts/r3_a0/agreement.py`). The relation is copied from the runs' `job.json` verifier records and refused when missing, mixed or different from `--expected-relation` (`same_model`); a missing user label or judge row is refused (`labels_incomplete`), `unsure` is listed and excluded; `below`/`undetermined` on requirements or `intent_met` prints the option-B rule. Open: the checkable requirement lists for the round jobs (`r3-round-requirements/1`, written from the prompt text BEFORE any judge run) are not authored; the file is an input. PM decision pending user review: the rule triggers on either `requirements` or `intent_met` not `meets`.

Remaining design notes (survive compaction): flow profiles need a structured renderer (YAML load of the rendered vast profile, deep merge of stage overlays, dump; `render_vast_profile` at `vast_host.py:1500` is text replacement); kit steps use `{placeholders}` from `inputs`/`prompts`; l40s total is 420 min now, deadline 360 in both host files (480 only in l40s); the kit has flow-generation/flow-edit/flow-generate-edit steps (30/30/40 min) with operator-supplied `*.local.yaml` placeholders.

8. Kit + probe (this segment, UNTESTED parts marked): `vast_host.py` gained `probe-vlm` (`probe_vlm`, `solid_png`, `parse_json_reply`, `_chat_once`; call-and-parse of N requests plus an optional solid-colour image request; `image_seen` is a recorded finding, never a failure), seven new `runtime_flags` keys (`vlm_fp8_served_name`, `vlm_gguf_served_name`, `vlm_probe_requests`, `vlm_probe_max_tokens`, `vlm_probe_prompt`, `vlm_probe_image_prompt`, `vlm_probe_image_colour`), two new `artifacts` keys (`vlm_fp8_snapshot_manifest`, `vlm_fp8_snapshot_dir`), `vlm-command --field model|mmproj|context`. `serve_common.sh` gained `SV_PROBE_KIND` (images | vlm | vlm-image; check name `probe_call_parse`, label `image_seen`). New `scripts/vast/serve_vlm_runtime.sh run|stop --runtime sglang|vllm --mode fp8|gguf` (FP8 on both runtimes; A+ GGUF on SGLang only, no mmproj flag passed because SGLang has none per N038 at v0.5.20; v0.5.21 not re-read). `bootstrap.sh` gained `artifacts-vlm-fp8` in the fetch group. Both host files (edited by scratch scripts, since removed): L40S `session.deadline_minutes` 480 (RTX 5090 stays 360), new plan-phase steps in the 489 order after `plan-qwen-verify`: `vlm-fp8-sglang`, `vlm-fp8-vllm`, `vlm-a-plus-sglang`, `flow-generation`, `flow-edit` (FLUX.2 Klein main arm, `--source-approval`), `flow-generate-edit`, `flow-followups`, `flow-edit-qwen`, `flow-edit-sdxl` (required arms, 492), then the older smokes, requalifications and the serve phase. Schedule estimate 534 min against 480 (bootstrap ends at 58, round steps end at 275, requalifications end at 468, the three serve steps end at 534). Kit tests: 8 failures from the new data were being fixed when this note was written (see Checks).
9. Stray gitignored file `configs/evaluation/spike-batchd.local.yaml` (spike of the overlay merge; tool_guard blocks shell deletion outside `.tmp/`): the PM deletes it. Spike result: deep-merging `merged-concepts.h200` + `route-a-generation` + `route-a-local-vlm` onto `configs/dev.yaml` LOADS through `load_runtime_settings`; each of the last two alone is refused (cross-dependent), the first alone loads.

10. Probe tests and finish checks done (see "Batch D result" below). The structured flow-config renderer, the 290-family overlays, the warm-pool files, the 340/310 set steps and the listener `run_flow.sh` were NOT built; they are the follow-up batch (E) and are listed there with the facts a next agent needs.

## Configuration impact (continued)

Affected values, each a validated profile or plan value (never a source constant): plan `n`, `inter_job_cooldown_seconds`, deadlines, `provider_profile_id` per arm, case lists and prompts; `session.deadline_minutes`; step minutes, timeouts, `depends_on` and order; flow profiles (listener host, port, route ids, devices, concurrency); the source-approval manifest (case id, path, digest, approver); the FP8 manifest (repository, revision, per-file size and hash) and serve flags (runtime, port, context, GPU memory utilisation, `served_model`); warm-pool budgets (24 GiB RAM, 6 CPU, 12 GiB VRAM, 900 s idle) and host files. Schemas touched: `r3-e2e-edit-plan/1` (reader refusals only), new `r3-e2e-edit-source-approval/1` and `r3-e2e-followup-edit-plan/1`, the kit JSON, `StepSpec`/`SessionPlan` (no new fields expected). Each row needs a non-default override test and a refusal test; a new `src` schema field is reported to the PM first. Retained literals to classify: the unfrozen marker (protocol-bound), the all-zero digest refusal (safety-bound), manifest schema ids (protocol-bound), FP8 revision and hashes (artifact-bound).

## Batch D result (state: PARTLY DONE, uncommitted; the PM commits)

Done and tested: items 1-4 and 5 (G13, FP8 closure, kit serve steps, the 489 order, the 480 deadline) and 408 A+ as a recorded check. NOT done (follow-up batch E, listed below): the 455 flow profiles with every stage on, `run_flow.sh`, the 290-family overlays, 340/310 set steps, warm-pool files.

### Checks (each run once on the final bytes)

- Focused tests, `-n 2` via the slot limiter: `test_vast_vlm_probe.py` (74), `test_vast_host.py`, `test_vast_host_runtime.py`, `test_vast_kit.py`, `test_vast_kit_lifecycle.py`, `test_vast_remote.py`, `test_r3_vast_job_sets.py`, `test_r3_followup_edits.py`, `test_r3_edit_source_scenes.py`, `test_r3_round_agreement.py`: 947 passed, 7 skipped (Linux-only process-group and symlink tests; Windows host). After the Ruff fixes the four touched test files (`test_vast_vlm_probe.py`, `test_r3_round_agreement.py`, `test_r3_vast_job_sets.py`, `test_vast_host.py`) were rerun once: 371 passed, 2 skipped.
- Ruff once over the 19 changed Python files: `All checks passed!` and `19 files already formatted` (after `ruff format` and 8 lint fixes: E501 x5, B007, SIM110, RUF005, B905; the `run_generation_e2e.py` import order was fixed by `ruff check --fix`). mypy once: `Success: no issues found in 417 source files` (covers `src` only; `scripts/` is outside mypy).
- Mutants (10, scratch copy of `src` with `-o pythonpath=` pointing at it; the first pass was invalid because `pyproject` `pythonpath = ["src"]` loaded the real source, all 9 "survivors" were that artefact): 9 killed (non-parsing probe reply counted, one parsed reply enough, blind server passing `--require-image-seen`, request cap removed, zero approval digest accepted, option B on `all`, relation label unchecked, extra follow-up case tolerated, negative cooldown accepted). 1 survivor, M1 (`parse_json_reply` drops the `isinstance(value, dict)` guard): equivalent, because `raw_decode` starting at `{` can only return a dict; the guard is kept for the type contract. Not mutated (`not_run`): `serve_common.sh`, `serve_vlm_runtime.sh`, kit JSON, because the tests read them from the repository root, so a scratch copy would not isolate them.

### 455 stage table (flow profiles are NOT built; every row is `off` in what this batch delivers)

| Stage | State | Reason |
|---|---|---|
| Concept retrieval with reranker and restorer | off | needs `merged-concepts.h200` merged into a flow profile; the merge loads (spike) but no profile or renderer is committed |
| Reference verification (477) and refill | off | `generation_pipeline.retrieval.reference_verification` ships `on` in `dev.yaml` but `generation_pipeline.enabled` is false there; no flow profile flips it |
| Route A (446) | off | needs `route-a-generation` + `route-a-local-vlm` merged; the pair loads, but its generation flips need evidence digests produced by the same rental's `requal-*` steps |
| DINO | off | no profile wiring read or written |
| OCR text check and leak check | off | no profile wiring read or written |
| Knowledge store and approved references (and transfer list) | off | the knowledge/embedding service topology and the transfer-list entries were not authored |

The kit's `flow-*` steps still take operator-supplied `*.local.yaml` flow profiles (`not_run: missing_input` until supplied). Under 489 this means the round cannot run the full local pipeline from this batch alone.

### Minutes table (L40S, order of 489; estimate from `vast_host steps`, deadline 480)

| # | Step | Minutes | End minute |
|---|---|---|---|
| 1 | bootstrap through `verify` (incl. `artifacts-vlm-fp8`, 14) | 58 | 58 |
| 1 | `plan-doctor` / `plan-qwen-verify` | 1 / 2 | 59 / 61 |
| 2 | `vlm-fp8-sglang` (408 B) | 12 | 73 |
| 2 | `vlm-fp8-vllm` (408 B) | 12 | 85 |
| 3 | `vlm-a-plus-sglang` (A+ check) | 10 | 95 |
| 4 | `flow-generation` / `flow-edit` / `flow-generate-edit` / `flow-followups` | 30 / 30 / 40 / 20 | 125 / 155 / 195 / 215 |
| 5 | `flow-edit-qwen` / `flow-edit-sdxl` (required arms) | 30 / 30 | 245 / 275 |
| 6 | 340/310 sets | not in the kit | - |
| 7 | 290-family experiments | not in the kit | - |
| 8 | warm-pool measurement | not in the kit | - |
| - | older smokes and requalifications (last `requal-sdxl-images-edit`) | 193 | 468 |
| - | `serve-sglang` / `serve-vllm-flux` / `serve-vllm-qwen` | 24 / 18 / 24 | 492 / 510 / 534 |

Total 534 min against 480: 54 min over, all in the three serve-phase steps (they become `not_run: deadline`). Steps 6-8 are not scheduled and would add their own minutes on top (not estimated: unbuilt). Report to the PM with the minutes; nothing dropped silently.

### Configuration audit (rows; every `Validated configuration path` is a profile or plan value)

| Value or behaviour | Path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Generation `n`, cooldown | plan `n`, `inter_job_cooldown_seconds` | plan reader | `r3-vast-generation-plan.json` | `test_a_changed_n_loads_and_a_missing_n_is_refused`, `test_a_changed_cooldown_loads_and_a_missing_one_is_refused` (`test_r3_vast_job_sets.py`) | configurable |
| Job and run deadlines 3600/14400 | plan `job_deadline_seconds`, `run_deadline_seconds` | plan reader | registered plans | existing driver deadline tests (positive-number refusals) | configurable (PM decision pending) |
| Provider id per arm | plan `provider_profile_id` | plan reader | three edit templates | `test_edit_templates_are_the_same_30_cases_for_each_arm`, `test_batch_d_edit_arms_are_required_never_optional_and_use_their_own_route` | configurable |
| Edit sources and approval | approval manifest, `--source-approval` | `edit_source_approval.py` | `write_source_approval.py` output | `test_the_approval_parser_refuses_each_malformed_field`, `test_any_single_field_change_of_an_approval_is_refused_by_the_plan_check` (Hypothesis), `test_an_edit_run_without_an_approval_is_refused_before_any_service` | safety-bound (zero digest, schema ids protocol-bound) |
| Follow-up plan | `r3-e2e-followup-edit-plan/1` | `followup_edit_plan.py` | `r3-vast-generate-edit-followups.json` | `test_r3_followup_edits.py` (73: key, deadline, cooldown, case-set refusals) | configurable |
| Agreement relation, requirement lists | `--expected-relation`, `r3-round-requirements/1` | `round_agreement.py` | none authored | `test_r3_round_agreement.py` (67: mixed, missing, unexpected relation; incomplete labels) | configurable; `_DECIDING` stats = safety-bound (decision 483) |
| Session deadline | `session.deadline_minutes` | `parse_host_profile` | `l40s-host.json` 480, `rtx5090-host.json` 360 | profile-differ and schedule tests in `test_vast_host.py`, `test_vast_remote.py` (raised `max_deadline_minutes`), `test_vast_kit_lifecycle.py` | configurable |
| Step list, minutes, order, arms | host JSON `steps` | `StepSpec` loader | both host files | `test_batch_d_*` in `test_vast_host.py` (order, minutes, required arms, follow-up dependency) | configurable |
| FP8 manifest and dir | `artifacts.vlm_fp8_snapshot_manifest`, `...dir` | `parse_host_profile` | both host files | `test_the_fp8_manifest_is_pinned_to_the_official_repository_and_loads`, `test_a_missing_fp8_artifact_key_is_refused` (`test_vast_vlm_probe.py`) | artifact-bound (revision, hashes) |
| VLM served names | `runtime_flags.vlm_fp8_served_name`, `vlm_gguf_served_name` | slug regex | both host files | `test_new_flag_overrides_reach_the_parsed_profile`, `test_an_invalid_new_flag_is_refused`, `test_a_missing_new_flag_is_refused_not_defaulted` | configurable |
| Probe requests, max tokens, prompts, colour | `runtime_flags.vlm_probe_*` | positive int / non-empty text / known colour | both host files | same three tests plus `test_cli_uses_the_profile_values_and_writes_the_record_under_runs` | configurable; the upper bounds 64 and 4096 are protocol-bound parser limits (PM may prefer profile values) |
| Probe response cap, colour RGB table, synthetic image side limit | `MAX_VLM_PROBE_RESPONSE_BYTES`, `PROBE_COLOURS`, `MAX_PROBE_IMAGE_SIDE` | in source | n/a | `test_solid_png_refuses_a_side_outside_the_bound`, `test_cli_*` | protocol-bound / test-only fixture |
| Probe URL, key file, record name, output dir | CLI args | loopback-only, `runs/`-contained, slug regex | n/a | `test_only_a_plain_loopback_http_endpoint_is_probed`, `test_cli_refuses_a_record_name_that_is_not_a_plain_slug`, `test_cli_refuses_an_output_directory_outside_runs`, `test_cli_refuses_a_missing_key_file` | safety-bound |
| Serve flags (ports, context, GPU utilisation) | existing `runtime_flags.*` read by `serve_vlm_runtime.sh` | `vast_host` getters, help-flag gate | both host files | `test_vlm_runtime_script_dry_run_probes_by_call_and_parse`, `test_vlm_runtime_script_refuses_what_it_cannot_serve` | configurable; `127.0.0.1` bind = safety-bound |
| Warm-pool budgets and host files | n/a | not built | n/a | n/a | not done (follow-up) |

### not_run

Live behaviour of the FP8 and A+ steps (no GPU, no Vast, no weights); serve flags of vLLM/SGLang against the real binaries (only a help-flag gate protects them); `serve_common.sh` and `serve_vlm_runtime.sh` under real process groups (Linux tests skipped on this Windows host); mutants on shell and JSON data (reason above); the full suite (CI is canonical); mypy on `scripts/`.

### PM decision pending user review

1. Job/run deadlines 3600/14400 kept as safety ceilings (latency against R-261 is measured separately). 2. `allow_global_edit` false although `edit-glb-01..03` ask for global edits. 3. 10.3 MB of non-LFS FP8 files hashed from the pinned revision (the Hub gives no sha256 for them): a deviation from "no download". 4. Option B triggers when either `requirements` or `intent_met` is not `meets`. 5. The requirement lists (`r3-round-requirements/1`) are not authored. 6. 480-minute overrun of 54 min, in the serve phase, plus steps 6-8 unscheduled. 7. Stray gitignored `configs/evaluation/spike-batchd.local.yaml`: delete it (shell deletion is blocked). 8. A+ launch flags unverified: SGLang v0.5.20 has no mmproj flag (N038); v0.5.21 not re-read; the likely outcome is `image_seen=false` and the flow stays on llama.cpp (A). 9. FP8 serve flags unverified beyond the help gate. 10. Probe bounds 64 requests and 4096 tokens are source limits.

### Follow-up batch E (not done; facts for the next agent)

- Flow profiles (455) need a structured renderer: load the rendered vast profile (`render_vast_profile`, `vast_host.py` text replacement), deep-merge the overlays from `configs/overlays/` (`merged-concepts.h200`, `route-a-generation`, `route-a-local-vlm`; the spike shows the trio loads through `load_runtime_settings`, which requires the path under `configs/`), dump, validate by load. Evidence-bound generation flips need digests from the same rental's `requal-*` steps, so they cannot be committed; DINO, OCR/leak check and knowledge/embedding wiring are unread. Then `run_flow.sh` (listener start, health wait, runner, stop, VRAM check) and the A+ route-choice helper (A+ record -> `a_plus` or `llama_cpp` with a reason).
- 290-family overlays (one per arm plus a `method-comparison-spec/1` example for `scripts/r3_e2e/method_comparison_report.py`); full key paths in `configs/dev.yaml`: 287a `correction.review.automatic_add.placement_fallback` (`primary_only|replan`); 289a `correction.review.automatic_add.placement_mode` (`boxes|editor_placed`) and `placement_mode_by_route`; reference count `generation_pipeline.generators.flux2-klein.client.reference_generation.max_reference_images` (4), `...qwen-image-2.1...` (10), `generation_pipeline.retrieval` / `generation_pipeline.enhancement.max_reference_images`, `editor.local_services.*.reference_generation.max_reference_images`, `editor.openai_images_routes.*.max_reference_images` (which of these is the experiment's knob is unresolved: read before building); REF-VERIFY `generation_pipeline.retrieval.reference_verification.mode` (`on|off`); negation `correction.references.negation_judgement.mode` (`word_list|vlm`); 304 `count_verification.relative_count.method` (`cross_check`).
- 340/310 sets: tooling to read first: `scripts/r3_e2e/generate_count_sets.py`, `configs/evaluation/count-verifier-set.example.json`, `count-verifier-generation-plan.example.json`, `configs/preflight/r3_e2e_count_sets.example.yaml`, `scripts/r3_e2e/register_arm_jobs.py`; the `infor.txt` set and the keyword/cultural cases are not registered.
- Warm pool: `configs/services/concept-models.l40s.example.yaml` (24 GiB RAM, 6 CPU, 12 GiB VRAM, 900 s idle), `configs/hosts/h200.example.yaml`, `configs/hosts/l40s.example.yaml`, a kit entry; the host lease serialises the pool and the VLM.
- Notes: `docs/note/R3-vast-round-plan.md` (G1, G2, G12-G14, sections 7-9) and the `docs/note/README.md` index row are updated once at acceptance (below).

# Batch F (the "batch E" list above), Step 0 delta (plan approved with the batch D go; no stop)

Branch `r3-vast-prep-20261023` @ `6d2e1819`. Requirements: R-261, R-255, R-266. Decisions 455, 489, 490, 492, 290, 304, 305, 287a, 289a, 310, 340, 399, 400. State: IN PROGRESS, uncommitted. No GPU, Vast, download or paid call.

Unknowns and failure modes (ranked):
1. A flow profile with every stage on must LOAD (cross-dependent validators). The spike shows the trio loads once `concept_selection.model_id` equals the VLM role model (`qwen38-27b`); the rest (retrieval auto, knowledge client, DINO client, generator flips) is proven by `load_runtime_settings` in tests, not assumed.
2. OCR text check has no pipeline consumer: `ocr` is a standalone service (`ocr_server`, `host_service_set`) and no generation or correction stage reads it (R-266 is `planned`). It stays `off` with that reason; the leak check is `merged_vlm.reference_leak_min_span_bytes` and is on with `merged_vlm.mode: "on"`.
3. Evidence digests of `requal-*` cannot be committed; flows run the generators in `qualification` mode as the 8 GB runs did (runbook section 4 flips E and B), reported as such.
4. Services need `.secrets/*.api-key` files: the kit generates dummies on the host at run time (never committed, never read here).
5. Size: one very large batch. Plan: data-driven spec plus one new `src` module, so tests prove loading on CPU; anything not provable here is `not_run`.

Progress notes (batch F, survive compaction; nothing built in tracked files yet except this section):
- Design: committed data-driven spec `configs/vast/flow-profiles.json` (schema `vast-flow-profiles/1`) + overlays `configs/overlays/vast-*.yaml` + new `src/image_correction/vast_flow_profile.py` (closed-key parser, deep merge via `load_profile_yaml`, `set` dotted paths, dump with `yaml.safe_dump`, validate by `load_runtime_settings`), CLI subcommands `render-flow-profiles`, `flow-plan`, `transfer-list` in `vast_host.py`; the rendered full profiles are `configs/evaluation/vast-<host>-flow-<flow>.local.yaml` (gitignored; made on the rental by a kit step after `profile`); tests render and LOAD them on CPU. A 2,650-line committed copy per flow is rejected (drifts from dev.yaml).
- Spike harness: `.tmp/batch-f/spike_merge.py <root> <overlays,...> [dotted=yaml ...]` renders the L40S profile, merges, writes the stray `configs/evaluation/spike-batchd.local.yaml` (reused; the PM deletes it) and loads it. Generation profile LOADS with: `merged-concepts.h200` + `route-a-generation` + `route-a-local-vlm` + this try file (`.tmp/batch-f/try1.yaml`): `generation_pipeline.enabled true`, `enhancement.mode vlm`, `deadlines.enhancement_seconds 800`, `retrieval.knowledge.{base_url http://127.0.0.1:8092, api_key_file .secrets/knowledge-generation.api-key}`, `retrieval.keyword_source original`, `retrieval.concept_selection.model_id qwen38-27b` (must equal the VLM role model), generator `flux2-klein.client.request.mode qualification` + `client.reference_generation.enabled true`, `editor.local_services.flux2-klein.{worker_max_frame_bytes 268435456, images_generations.mode qualification, reference_generation.enabled true}`, `vlm.enhancement.timeout_seconds 700`, `knowledge.auto_bundle.{enabled true, max_age_seconds 8700, min_rights_validity_seconds 8700, principals.*.api_key_file}`. Each of these was the answer to a named validator refusal.
- Still to spike: DINO client (`generation_pipeline.acceptance.dino`, `identity_metric report`; the DINO example profile is 2-GPU and port 8092 = knowledge, so the Vast service uses port 8098 and `gpu_ids [0]`), `correction.mode after_generation` (generate+edit), edit flow (editor routes, FLUX/Qwen/SDXL), 290 overlays.
- Findings: the evidence bindings (`*_evidence_path/_sha256`, dev.yaml lines 286/342/462/719/721/910/912/1106/1108, HTTP rows 1314/1346) point at `runs/r3-gpu/...` that a rental does not have; `editor-serve` refuses stale evidence, so the flow listeners need the SAME rental's `plan-flux-live`/`plan-flux-service`/`requal-*-images-edit` reports BEFORE the flows (this moves about 42 min FLUX, 57-77 Qwen, 33 SDXL ahead of step 4 in the minutes table). Plan: spec `evidence` rows (path key, sha key, report relative to `{run_dir}`), bound at render time, refused when a report is missing (flow step `not_run: missing_input` through `requires_files`). Ports on the host: sam3 8090, knowledge 8092, embedding 8093, sdxl 8100, flux 8101, qwen 8102, qwen2048 8103, correction 8070, vlm 8080. OCR: no pipeline consumer (off with reason).
- BUILT so far (tracked, untracked new files; all load-verified by `.tmp/batch-f/spike_merge.py`): `configs/services/concept-models.l40s.example.yaml`; `configs/hosts/{l40s,h200}.example.yaml` (members vlm + restorer + reranker; the VLM member profiles `configs/services/vlm-{l40s,h200}.example.yaml` are NOT yet written: render them from `vlm-b3-single-gpu.example.yaml` with the qwen38-27b identity, 45e9 `time_shared`, `gpu_lease.host_service_set` = the host file, via a `vast_flow_profile` renderer plus a drift test); overlays `configs/overlays/vast-{route-a-local,generation,edit,generate-edit,edit-qwen,edit-sdxl,knowledge-service}.yaml` (generation = merged-concepts.h200 + route-a-local + generation; edit = merged-concepts.h200 + edit; generate-edit adds `generation_pipeline.correction.{mode after_generation, provider_profile_id flux2-klein-images-edit}` + TTL 13200; qwen arm: `scaling.drain_deadline_seconds` and `correction.service.candidate_timeout_seconds` 2500 + `candidate_policy.ordered_service_ids [qwen-image-images-edit]`; sdxl arm: ordered `[sdxl-images-edit]`; knowledge service = `knowledge.example.yaml` + `concept-retrieval.h200` + `concept-pool-route-a` + vast-knowledge-service + sets `knowledge.concept_{retrieval,pool}.model_pool_profile` = the L40S pool; BASE must be the example file, loads); `configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json` (copy of the dino-service-catalog entry; canonical compact sorted JSON digest = catalog `manifest_sha256`; test it).
- 290 knobs resolved: FLUX editor reference bound N (decision 290(2)) = `editor.local_services.flux2-klein.{reference_evaluation_enabled true, reference_hard_limit N, reference_soft_limit N, max_total_reference_pixels N*1048576, max_pixels_per_reference 1048576, reference_size_policy one_size, worker_max_frame_bytes 268435456, flux_prompt_projections [flux_correction_compact_v1, flux_reference_compact_v2]}` + `editor.openai_images_routes.flux2-klein-images-edit.{prompt_projection flux_reference_compact_v2, max_reference_images N, reference_max_pixels 1048576, reference_size_policy one_size, max_raw_reference_pixels 16777216}` + `editor.services.flux2-klein.reference_evaluation_enabled true` (loads for N=2 with `.tmp/batch-f/refn.yaml`; a higher limit needs a live report: evidence not produced by a kit step). 304 `count_verification.relative_count.method` `cross_check` (needs `source_counter`) | `unverified`; 287a `...automatic_add.placement_fallback`; 289a `...placement_mode`; REF-VERIFY and negation as listed above. method-comparison spec has ONE latency target per file, so one spec per flow group (30/30/40).
- Plan for the rest: `src/image_correction/vast_flow_profile.py` (documents: runtime | service | yaml; evidence rows; arm plans; services listing; stage table with checks), `configs/vast/flow-profiles.json`, `scripts/vast/run_flow.sh`, bootstrap `artifacts-pool` (restorer/reranker/gemma2 manifests) and `artifacts-dino` steps, `flow-profiles` kit step after `profile`, requal steps moved ahead of the flows, 340/310 steps, arm steps, warm-pool kit entry, minutes table, tests, mutants, Ruff, mypy, audit, docs. The feature batch "E1-E3" is not named anywhere in the repository: the `pending feature batch` rows are the capabilities that have no code (OCR consumer R-266, mask-free FLUX global edit evidence 299c, generator HTTP evidence); ask the PM to map them.

Progress note 2 (batch F, at the second context nudge):
- DONE and load-verified: `src/image_correction/vast_flow_profile.py` (closed-key spec parser, deep merge, `set`, same-rental evidence binding, stage-table checks, arm plans, comparison-spec writer, services/keys listings, `transfer-list`/`place-transfer` (one tar + MANIFEST, optional entries), `vlm-member` renderer); `configs/vast/flow-profiles.json`; generated `configs/services/vlm-{l40s,h200}.example.yaml` (pool, host and member load together for both hosts, scratch `.tmp/batch-f/loadpool.py`). `render --run-dir runs/vast/spike` renders and loads the 6 flows and 2 service documents; `render-arm` loads all 14 arms; the edit flows are `not_run: missing_plan` until the user's bound plans exist (checked with copies under `data/r3-e2e-edit/bound`, to be removed).
- Fixed on the way: the VLM member needs `lease_timeout_seconds` 120 (< request timeout), gateway `request_timeout_seconds` 900 (>= startup 600 + request 300), `scaling.drain_deadline_seconds` 1000, and `vlm.providers` copied from the rendered profile.
- To do: register `concept-models.l40s.example.yaml` in `tests/support/tracked_profiles.py` and `OWN_LOADERS` of `test_non_runtime_tool_profiles.py`, and in `test_warm_pool_config.py:426`; `run_flow.sh`; kit steps in `configs/vast/l40s-host.json` (artifacts-pool, artifacts-dino, flow-profiles render, place-transfer, 340/310 set steps, arm groups, requal steps ahead of the flows) plus the `bootstrap.sh` artifacts mapping; tests; mutants; Ruff/mypy; audit; minutes table; docs/note; cleanup (`.tmp/batch-f`, `runs/vast/spike`, `data/r3-e2e-edit`, `.tmp/vast-arm-plans`, rendered ignored `*.local.yaml`, the stray `spike-batchd.local.yaml`).
- PM-pending additions: lease timeout 120 s, gateway 900 s, drain 1000 s, VLM RAM 32 GiB (all unmeasured); the committed H200 pool still names the 4-GPU `gpu-host.example.yaml`, so the one-GPU `hosts/h200.example.yaml` is test-validated but no committed pool names it; `keys` lists only the four service keys (the profile also names claude/gemini key files for routes that are off; the kit never generates them).

Progress note 3 (batch F, third context nudge):
- DONE: `run_flow.sh` (listener table `--list`, `--dry-run`, trap on EXIT/INT/TERM, reverse stop, GPU release check); lazy `yaml` import so the helper runs on the host's stdlib python3; kit wiring in `configs/vast/l40s-host.json` and (identical except GPU, per the existing differ-only-in-the-GPU test) `rtx5090-host.json`: bootstrap `artifacts-pool`/`artifacts-dino` (new closed `ARTIFACT_KEYS` `restorer_manifest`, `reranker_manifest`, `concept_embedder_manifest`, `dino_manifest`), plan steps `place-transfer`, qualification steps moved ahead of `flow-profiles`, `comparison-specs`, the six flows through `run_flow.sh`, `set-prompts`/`set-infor`/`set-keyword` (three new generation-flow documents, plans NOT committed: decisions 340, 490), `set-count-images` (`generate_count_sets.py`), 14 `arm-*` and 6 `compare-*` steps; `tests/unit/test_vast_flow_profile.py` (113 cases) and the updated expectations in `test_vast_kit.py`, `test_vast_host.py`, `test_vast_host_runtime.py`. Focused run: 648 passed, 7 skipped. Ruff and mypy clean on the new module and test.
- Fixed by the new tests: `relative_path` accepted `a/./b`, `./a`, `a/` and `.` (PurePosixPath folds them); it now splits the raw text.
- Done after note 3: mutants, docs (`docs/note/R3-vast-round-plan.md` G1/G6/G12/section 9, `docs/note/README.md` row), minutes table, audit, lists, cleanup: see "Batch F result".

## Batch F corrections (PM, same attempt; progress note, survives compaction)

PM asked: (1) delete `set-prompts` 120 (the four 484 sets are the 120 and the flows run them); (2) reuse the real 340 / keyword / 310 plans by reference with hash, draft UNFROZEN proposals for absent ones, real counts for minutes; (3) OCR row -> `pending feature batch (E2)` (E1 = request images, canvas, reference long side, place label, variants; E2 = text check, model-memory mode, OCR readers; E3 = R-261 HTML report and 342 likeness block); then final minutes table + options + one-rental exact deadline + what the H200 gate round repeats. Changed tests only + 1-2 mutants, uncommitted, reply <= 8 lines.

Findings (evidence, read-only): the 340 set is `data/requirement_experiment` (main checkout, gitignored): `note.txt` 13 generation (II) + 14 edit (III), `extra_cases.txt` 26 generation (IV) + 17 edit (V), `database/` 16 keyword folders with `infor.txt`. REGISTERED plans exist (gitignored, main checkout `runs/r3-gpu4/20261017-w4/plans/`): `generation-plan.json` (13 jobs, n 2, cooldown 60 s, sha256 `2f5ab497...25f3a`), `edit-plan.json` (14 jobs, FLUX route, real source digests, sha256 `90b7eff4...9208`), plus `edit-plan-haiku.json`, `edit-plan-global.json`, `edit-plan-haiku-global.json`. IV and V have NO plan. The keyword/cultural cases are IV and V: `evaluation-data/r3-a0/kb-keyword-map-v1.json` (committed, sha `019ea128...df6d`) gives gold folders for exactly those 70 cases. Count images (310): committed `configs/evaluation/count-verifier-generation-plan.example.json` (sha `87136231...6969`) has 60 images in 9 cycles and 11 edit sources; the 60 images already exist locally in the main checkout (`runs/count-verifier/count-verifier-r3/images`, counts confirmed in `filled-v4.csv`), so regenerating on Vast yields images with unconfirmed counts.

Done so far: `vast_flow_profile.py` gained `plan_sha256` per flow (mismatch -> `not_run: plan_digest_mismatch`), plan prefix `runs`, transfer prefixes `data` and `runs` (never `runs/vast`, `runs/vast-transfer`), `reference_files` + `check_references` in the render report, stage states `pending feature batch (E1|E2|E3)`. `configs/vast/flow-profiles.json`: old set flows removed, flows `set-340-generation`, `set-340-edit` (pinned), `set-extra-generation`, `set-extra-edit` (plans = unfrozen proposals, unpinned), stage rows E1/E2/E3, transfer entry for the plans, two reference files. TO DO: proposal files `configs/evaluation/r3-e2e-set-extra-{generation,edit}.proposal-unfrozen.json`, both host JSONs (steps, prompts, cut_order, minutes), run_flow.sh listener check for the new flows, tests (`test_vast_flow_profile.py`, `test_vast_host*.py`, `test_vast_kit.py`, driver proposal tests), 1-2 mutants, Ruff/mypy, docs note rows, final tables, cleanup (`.tmp/batch-f2`).

## Batch F rulings round 2 (PM; progress note, survives compaction)

Rulings: (1) count images: use the 60 existing, verify only on the round's VLM; (2) 340 plans: decision 486 run settings n 1 / cooldown 10 as derived variants, registered plans untouched, case list pinned by sha256; (3) source approvals: steps `not_run: source_approval_missing`, write expected names and counts; (4) deadline stays 480, user questions open (A 865, B 740, C two rentals; PM recommends A; approval of the two extra proposals); (5) unmeasured numbers stay profile values, labelled, kit records measurements. Tests: changed only + 1 mutant. Reply <= 6 lines.

Done in source: `vast_flow_profile.py` (`PlanVariant`, `derive_plan_variant`, `cases_digest`, flow keys `plan_variant`/`output_path`, spec key `unmeasured_values` + `unmeasured_report` in the render report); `vast_host.py` (optional step key `requires_source_approvals` -> `not_run: source_approval_missing:<paths>`; `measured_rows` in `plan-report.json`); `flow-profiles.json` (variants for set-340-*, flow `set-count-verify` pinned to `runs/count-verifier/count-verifier-r3/set-v2.json` sha `cb999b05...f952`, documents, transfer of set-v2.json + images, `unmeasured_values`, count-plan reference removed); both host JSONs (set-340 13 + 14 min, `set-count-verify` 15 min replaces `set-count-images`, approvals moved to `requires_source_approvals`, prompts `count_set`, `count_verify_concurrency`; schedule 808 min). Case-list digests: generation `63368e25...3d66`, edit `07051502...89f4`.
Also done: tests (variant, count flow, unmeasured, approvals, measured), `.gitignore` line `configs/evaluation/*.local.json` (derived plans), `run_flow.sh` accepts a flow without listeners, docs (`R3-vast-round-plan.md` G1/G12, 808), final tables below, cleanup of `.tmp/batch-f3`. Status: DONE, uncommitted.

## Batch F result (state: DONE with open items, uncommitted; the PM commits)

Requirements R-261, R-255, R-266. Nothing ran on a GPU, Vast or the network; no weight, paid call, `.secrets` read or git write.

### Checks (each run once on the final bytes)

- Focused tests through the slot limiter, `-n 2`: `test_vast_flow_profile.py` (114 cases, 1 skipped: symlinks unavailable on this Windows host) plus the edited `test_vast_kit.py`, `test_vast_host.py`, `test_vast_host_runtime.py`, `test_warm_pool_config.py`, `test_non_runtime_tool_profiles.py` and the tracked-profile test: 648 passed, 7 skipped (Linux-only process-group and symlink tests) before the mutant-driven test below; after it the 18 transfer tests were rerun (17 passed, 1 skipped) and the file's mutant M6 rerun.
- Corrections (same attempt): the changed tests plus `test_vast_kit_lifecycle.py`, `test_vast_remote.py`, `test_vast_host_remote.py`, `test_non_runtime_tool_profiles.py`, `test_warm_pool_config.py` once: 1115 passed, 9 skipped (Linux-only process-group and symlink tests). One failure on the first run was my wrong expectation (`set-340-generation` ends at 465, inside 480, so `set-340-edit` is the first late step); test fixed. Ruff `check` and `format` on the changed files: clean after formatting; mypy over `src`: clean. Mutants M11 (pin comparison dropped in `render_flow`) and M12 (`runs/vast*` allowed in `_parse_transfer`): both KILLED (one failing test each).
- Rulings round 2 (PM): the changed test files plus `test_r3_vast_job_sets.py`, `test_vast_kit_lifecycle.py`, `test_vast_remote.py`, `test_vast_host_remote.py`, `test_non_runtime_tool_profiles.py`, `test_warm_pool_config.py` once: 1128 passed, 9 skipped (Linux-only). Ruff `check` and `format` and mypy over `src`: clean. Mutant M13 (case-list pin comparison dropped in `derive_plan_variant`): KILLED by `test_a_registered_plan_with_other_cases_is_not_run_and_writes_no_variant`. Not run: the derived 340 plans against the real registered plans (those live only in the main checkout's ignored `runs/`; the test compares them when present and uses stand-ins here, case digests `63368e25...3d66` and `07051502...89f4` were computed from the real files read-only); the live `set-count-verify` run (the dry run only). Last, `run_flow.sh` was changed to accept a flow with no listener (`--list` prints nothing, the driver runs between the two GPU checks; an unknown flow or arm is still refused); the new test `test_run_flow_runs_a_flow_without_listeners_around_its_driver_only` and the other run_flow/kit tests passed once (75 passed); no Python changed after the Ruff/mypy run.
- Ruff `check` and `format --check` on the new module and its test: clean. mypy over `src`: clean (earlier run, module unchanged since).
- Mutants (10, scratch copy of `src` with `-o pythonpath=` pointing at it): 9 killed on the first pass (`relative_path` accepting empty parts, evidence digest taken from the report name, stage check inverted, arm plan one case too long, comparison baseline not first, key listing not limited to generated keys, missing plan ignored, overlay values aliased, archive hash not compared). M6 (member sha256 not compared) SURVIVED: the only member test changed the size, which the size check caught. Fixed by `test_a_same_size_member_with_other_bytes_is_refused_by_its_hash`; M6 rerun: KILLED. Not mutated (`not_run`): `run_flow.sh`, the host JSON and `bootstrap.sh`, because the tests read them from the repository root; the `_transfer_files` link check (test skipped on this host).

### 455 stage table (final)

| Stage | State | Reason / evidence |
|---|---|---|
| Concept retrieval with reranker and restorer | on | `merged-concepts.h200` + the L40S pool; the stage check reads the rendered profile |
| Reference verification (477) and refill | on | `generation_pipeline.retrieval.reference_verification.mode on`; the `refverify-off` arm flips it |
| Route A (446) | on | `route-a-local` overlay; generators in `qualification` mode (runbook section 4 flips need evidence digests only a same-rental run can produce) |
| DINO | on | listener on 8098, `gpu_ids [0]`, client in the generation profile |
| Leak check | on | `merged_vlm.mode on` with `reference_leak_min_span_bytes` |
| Knowledge store and approved references | on | knowledge listener 8092 + embedding 8093; the transfer list carries `data/knowledge` and the approved references (`place-transfer`) |
| Generate-then-correct (459-461) | on | `correction.mode after_generation` over `correction-serve` 8070 |
| Editor arms FLUX / Qwen / SDXL (492) | on | own flow documents and listeners 8101 / 8102 / 8100 |
| Local only, no cloud call | on | no cloud key is generated; the check fails the render when a cloud route is on |
| Flow-profile render and same-rental evidence binding | on | `flow-profiles` kit step; a missing report gives `not_run`, no file written |
| E1: request images, canvas, reference long side, place label, variants | pending feature batch (E1) | not built; the kit starts nothing for it |
| E2: text check (`text_check`, `min_agreeing_readers`, decision 348; strict NFC then exact, 346), model-memory mode, OCR readers incl. cloud readers (458) | pending feature batch (E2) | the consumer is built in E2; until then no stage reads OCR output, so a reader started now would check nothing (the former `off` row is merged here) |
| E3: R-261 HTML report and the 342 likeness block | pending feature batch (E3) | not built; the drivers write their own reports |

Ten `on` rows, no `off` row, three pending rows (the PM-confirmed E1-E3 mapping). The FLUX global-edit (299c) and generator HTTP evidence are no longer stage rows: nothing in the kit produces them, and the render lists them as `unbound_evidence` (kit gaps, not hidden).

### Minutes table (L40S, `vast_host steps`, deadline 480)

| Block | Steps | Minutes | End minute |
|---|---|---|---|
| Bootstrap through `verify` | 22 | 58 | 58 |
| Plan set-up: `place-transfer`, `plan-doctor`, `plan-qwen-verify`, FP8 x2 (12 + 12), A+ (10) | 6 | 38 | 96 |
| Same-rental qualification (the flows need its reports): 7 `plan-*` live/service steps and 4 `requal-*` | 11 | 152 | 248 |
| `flow-profiles`, `comparison-specs` | 2 | 2 | 250 |
| Flows: generation 30, edit 30, generate+edit 40, follow-ups 20, Qwen arm 30, SDXL arm 30 | 6 | 180 | 430 |
| Sets from the real plans: `set-340-generation` 13 (13 jobs), `set-340-edit` 14 (14), `set-extra-generation` 26 (26), `set-extra-edit` 13 (13), `set-count-verify` 15 (60 existing images, 5 claims each, no regeneration) | 5 | 81 | 511 |
| 14 experiment arms (13 min; `placement-replan` 15) and 6 comparisons (1 min) | 20 | 190 | 701 |
| Older smokes (VLM, SAM 3, embedding) | 8 | 41 | 742 |
| Serve phase (SGLang 24, vLLM FLUX 18, vLLM Qwen 24) | 3 | 66 | 808 |

`set-prompts` (120) is deleted: its 120 prompts are the four 484 sets that the flows already run. Set minutes = jobs x (50 s + cooldown 10 s) from the plan files; with decision 486 run settings (n 1, cooldown 10 s) the 340 sets are 13 + 14 min (they were 35 + 26 with the registered 8 GB settings n 2 and cooldown 60 s). `set-count-verify` replaces `set-count-images`: the 60 existing images with confirmed counts are only verified (15 min, unmeasured: the first rental records the real figure in `plan-report.json` `measured[]`). The 50 s per job is an assumption, the job counts are real.

Total **808 min** against 480: 328 over (937 before the first correction, 847 before this round). Inside 480 the kit completes bootstrap, qualification, the six flows and both 340 sets (end 457); `set-extra-generation` ends at 483. Steps past the deadline become `not_run: deadline` in `cut_order`; nothing is dropped silently. `session.deadline_minutes` stays 480 until the user answers (open user question: A, B or C below; PM recommends A). Options:

- **A. One rental, deadline raised (PM figure 865).** 808 min is the exact minimum for every step (13.5 h); 865 leaves 57 min of slack for the estimates (job minutes are unmeasured). 811 would leave 3 min. No step is cut.
- **B. One rental, shorter.** The exact figure for everything except the serve phase (66) is 742 (12.4 h); the PM figure 740 would cut the embedding smoke (ends 742) as well. Flows + sets + arms only: 701.
- **C. Two rentals.** Rental 1 = bootstrap, qualification and flows (430 min, inside 480). Rental 2 = bootstrap 58 + `place-transfer` 1 + sets 81 + arms 190 = 330 min (150 spare); if the edit sets and arms need the same-rental editor reports (the 152 min block) it is 482 min, 2 over 480. Which reports the set flows bind in a fresh rental is not measured.
- **Shorten only (never enough).** Arms 10 -> 5 cases saves about 92; extra sets 39; count verification 15; FP8 and A+ checks 34; older smokes 41; serve phase 66: 808 - 287 = 521 min, 41 over 480; dropping the 340 sets as well (27) gives 494, still 14 over.

What the H200 gate round repeats anyway (decision 489: it gets its own kit; round plan section 4 (b) = bootstrap 58 + rows 2-6 and 8; no H200 host file exists, so this is the plan, not a built kit):

| L40S step block | Repeated on the H200? | An L40S cut loses |
|---|---|---|
| Bootstrap, same-rental qualification, VLM requalification, warm pool | yes (rows 5, 6, 8; bootstrap) | nothing lasting, only the L40S numbers |
| Flows: generation, edit, generate+edit, follow-ups | yes (rows 2-4) | the L40S flow result (the H200 gate decides) |
| Count verification (`set-count-verify`) | probably (row 6, VLM requalification against the 27B, count verifier) | the L40S figure only |
| Qwen-Image and SDXL arm flows | not listed in section 4 (b) | the L40S result of the two required extra arms (492) |
| 340 sets (13 + 14) | not listed in (b); R-261 asks for the set on the H200, so PM: confirm it joins the H200 kit | the only L40S measurement of the set |
| Extra sets (26 + 13) | not listed in (b) | the only run of the keyword and cultural cases (they need the user's freeze) |
| FP8 and A+ checks (408) | no (row 7 is left out of (b): the VLM is chosen on the L40S) | the decision-408 VLM choice itself |
| 290-family arms (190 min), older smokes (41), serve phase (66) | no | the only measurement of these options |

So an L40S cut loses what the H200 round does not redo: the FP8 and A+ evidence, the 14 experiment arms, the extra sets, the smokes and the serve-phase probes (and, unless the PM adds them to the H200 kit, the 340 sets and the two extra arm flows).

### Configuration audit (every value is a profile or plan value; rows by behaviour)

| Value or behaviour | Validated path | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|
| Spec shape, flows, overlays, sets, arm lists, stage checks, targets (30/30/40, 60) | `flow-profiles.json` closed-key parser | committed spec | `test_a_wrong_value_or_reference_is_refused`, `test_an_unknown_key_anywhere_is_refused`, `test_a_missing_top_level_key_is_refused`, `test_a_non_on_stage_without_a_reason_is_refused`, `test_a_non_default_set_value_is_applied_to_the_rendered_document` | configurable |
| Dotted `set` values (model ids, ports in profile, timeouts, TTLs, lease 120 s, gateway 900 s, drain 1000 s, VLM RAM 32 GiB) | spec `set`, then `load_runtime_settings` | spec | `test_a_value_the_loader_refuses_removes_the_file_and_names_the_document`, `test_every_flow_renders_a_profile_the_real_loader_accepts` | configurable (lease, gateway, drain and RAM are unmeasured: PM pending) |
| Listener ports (8093, 8092, 8098, 8100, 8101, 8102, 8070) and serve kinds | spec `services` | spec | `test_listener_ports_are_distinct`, `test_the_listener_table_names_port_health_serve_kind_and_profile` | configurable |
| Warm-pool budgets 24 GiB / 6 CPU / 12 GiB / 900 s and host files | `concept-models.l40s.example.yaml`, `hosts/*.example.yaml` | committed | `test_the_l40s_pool_holds_the_decision_399_budget`, `test_an_l40s_pool_with_a_smaller_ram_budget_than_its_members_is_refused`, `test_pool_host_file_and_vlm_member_load_with_their_own_loaders`, `test_the_committed_vlm_member_equals_its_render` | configurable |
| Same-rental evidence rows | spec `evidence` + `--run-dir` | spec | `test_a_missing_same_rental_report_makes_the_flow_not_run_and_writes_nothing`, `test_unbound_evidence_rows_are_listed_not_hidden`, `test_run_dir_outside_runs_is_refused` | safety-bound (a stale or foreign report is refused) |
| Stage table checks | spec `stages[*].check` | spec | `test_a_stage_whose_check_disagrees_with_the_profile_fails_closed`, `test_a_stage_check_on_an_absent_path_fails_closed` | safety-bound |
| Arm case count (10), arm overlays, group targets | spec `arms` | 14 arms | `test_every_arm_renders_a_loadable_profile_on_a_truncated_plan`, `test_an_arm_asking_for_more_cases_than_the_plan_has_is_refused`, `test_an_unknown_arm_is_refused`, `test_an_arm_overlay_changes_only_its_own_values`, `test_comparison_specs_use_the_flow_target_and_put_the_baseline_first`, `test_comparison_specs_are_accepted_by_the_report_reader` | configurable (10 is PM pending) |
| Plan paths of the flows and sets | spec `plan`, kit `prompts.plan_*` | `r3-vast-*-plan.json`, registered 340 plans, unfrozen extra proposals | `test_a_missing_bound_plan_makes_the_edit_flow_not_run`, `test_the_kit_resolves_every_placeholder_of_the_new_steps` | configurable |
| Plan digest pin per flow (`plan_sha256`: 64 hex or null; required key) | spec flows | 340 generation `2f5ab497...425493bd`, 340 edit `90b7eff4...e9069208`, others null | `test_a_pinned_plan_with_other_bytes_is_not_run_and_writes_nothing` (also killed mutant M11), refusal of a malformed or missing pin in the spec tests | artifact-bound (a registered set is its bytes) |
| Reference file (keyword map; the count plan is no longer used) checked by sha256 in the render report | spec `reference_files` | spec | reference-file tests in `test_vast_flow_profile.py` (ok, missing, mismatch; a malformed digest is refused) | artifact-bound |
| Decision 486 run settings of the 340 sets (`case_n` 1, cooldown 10 s, output root, pinned case-list digest, label) | spec `flows.*.plan_variant` | `set-340-generation` n 1, `set-340-edit` no n; cooldown 10 | `test_the_340_variants_keep_the_registered_cases_and_change_only_the_run_settings` (override: the derived plan differs from the registered one only in those settings), `test_a_registered_plan_with_other_cases_is_not_run_and_writes_no_variant` (killed mutant M13), `test_a_variant_of_an_unpinned_plan_or_a_non_generated_output_is_refused` (missing key, negative cooldown, unpinned plan, non-`.local.json` output, variant plus `output_path`) | configurable (decision 486 values), case digest artifact-bound |
| Count verification: set path and sha256 pin, report file, route `vlm`, concurrency (`count_verify_concurrency` 2), step minutes 15 | spec `flows.set-count-verify` (`output_path`), host `prompts.count_set`, `prompts.count_verify_concurrency` | both host files | `test_the_count_step_verifies_the_existing_images_and_regenerates_nothing`, `test_the_count_flow_renders_with_its_report_file_as_the_preflight_output`; the driver refuses a missing `--concurrency` for a local route | configurable (concurrency, minutes unmeasured) |
| User approvals (30 FLUX edit sources, 14 + 13 user photos): missing file gives `not_run: source_approval_missing` | host step key `requires_source_approvals` (optional, default none) | every edit, arm and set step with an approval | `test_run_plan_missing_source_approval_is_not_run_with_its_own_reason`, `test_a_malformed_source_approval_entry_is_refused`, `test_every_user_approval_in_the_kit_is_a_source_approval_never_a_plain_input` | safety-bound (never run on an unapproved source) |
| Unmeasured profile values (VLM lease, gateway, drain, RAM for l40s and h200; DINO VRAM budget) and per-step measurements | spec `unmeasured_values` (path must resolve to a scalar), render report; `plan-report.json` `measured[]` | 9 entries | `test_the_unmeasured_values_are_listed_with_their_figure_and_must_resolve`, `test_the_render_report_lists_the_unmeasured_values`, `test_the_plan_report_measures_each_step_against_its_estimate` | configurable (labelled "unmeasured, measured on the rental") |
| Transfer targets: `data/` and registered inputs under `runs/` (never `runs/vast`, `runs/vast-transfer`) | `TRANSFER_PREFIXES`, `RENTAL_RUN_DIRECTORIES` in source; entries in spec `transfer` | spec entries `runs/r3-gpu4/20261017-w4/plans`, `runs/count-verifier/count-verifier-r3/set-v2.json` and `.../images` (all required) | `test_a_registered_plan_directory_travels_with_the_transfer`, `test_a_transfer_entry_never_targets_the_rentals_own_run_directories` (killed mutant M12) | safety-bound (the rental's own evidence is never overwritten by a transfer) |
| Stage states `on` / `off` / `pending feature batch (E1|E2|E3)` and their reasons | spec `stages` | 10 on, E1, E2, E3 | `test_a_non_on_stage_without_a_reason_is_refused`, an unknown-state refusal test, the E-mapping test | protocol-bound (state vocabulary); the mapping is the PM's |
| Set steps: minutes (13/14/26/13/15), timeouts, plan and approval keys (`plan_set_*`, `source_approval_*`) | host JSON `steps`, `prompts` | both host files | `test_every_arm_and_set_flow_has_a_kit_step_that_runs_it_through_run_flow`, the 808 schedule tests | configurable (minutes are estimates from real job counts) |
| Transfer entries (knowledge store, approved references; optional paths) | spec `transfer` | spec | `test_transfer_round_trip_places_every_listed_file`, `test_an_optional_transfer_path_is_skipped_only_when_absent`, `test_a_missing_required_transfer_path_is_refused`, `test_a_member_outside_the_listed_data_paths_is_refused`, `test_a_tampered_archive_is_refused_before_anything_is_written`, `test_a_same_size_member_with_other_bytes_is_refused_by_its_hash`, `test_a_link_member_is_refused`, `test_a_malformed_manifest_is_refused_with_a_message_not_a_traceback` | safety-bound (containment, hash) |
| Service key files (four generated, never a cloud key) | spec `generated_key_files` | spec | `test_only_generated_service_keys_are_listed_and_never_a_cloud_key` | safety-bound |
| Artifact keys `restorer_manifest`, `reranker_manifest`, `concept_embedder_manifest`, `dino_manifest` | host JSON `artifacts` | both host files | `test_the_new_artifact_keys_name_existing_manifests`, `test_a_host_profile_without_the_new_artifact_keys_is_refused`, `test_bootstrap_script_has_a_function_for_each_new_artifact_step` | artifact-bound |
| DINOv2-small manifest | `configs/artifacts/dinov2-small-ed25f3a3....json` | committed | `test_the_new_artifact_keys_name_existing_manifests` (digest equals the catalog entry) | artifact-bound |
| Step list, minutes, order, `depends_on`, `cut_order`, deadline | host JSON | both host files | `test_every_arm_and_set_flow_has_a_kit_step_that_runs_it_through_run_flow`, `test_main_flow_steps_run_through_run_flow_and_wait_for_the_rendered_profiles`, `test_the_same_rental_reports_are_produced_before_the_profiles_are_rendered`, edited schedule tests in `test_vast_host.py` | configurable |
| `run_flow.sh` flows, arms, run dir, host profile, driver | CLI args, listener table from the spec | n/a | `test_run_flow_lists_the_listeners_of_a_flow_and_of_an_arm`, `test_run_flow_refuses_unknown_flows_arms_and_arguments`, `test_run_flow_needs_a_driver_command_and_an_arm_needs_a_run_dir`, `test_run_flow_dry_run_starts_each_listener_then_the_driver_and_checks_the_gpu`, `test_run_flow_script_traps_exit_and_signals_and_stops_in_reverse_order` | configurable; `127.0.0.1` bind = safety-bound |
| `relative_path` grammar, schema ids (`vast-flow-profiles/1`, `vast-transfer/1`, `method-comparison-spec/1`) | in source | n/a | `test_relative_path_*` (incl. Hypothesis) | safety-bound / protocol-bound |

### not_run

All live behaviour (no GPU, Vast or weights): the listeners, `run_flow.sh` under real Linux process groups (only the dry run and the script text are tested), the flows, arms, sets, comparisons, the warm-pool measurement (cold load, warm hit, idle unload at 900 s, eviction; no CLI exists) and the lease serialisation of the pool and the 45 GB VLM on the 48 GB L40S; `set-extra-generation` and `set-extra-edit` until the user freezes the two proposals; every step with a source approval (`set-340-edit`, `set-extra-edit`, the edit flows and arms) until the approvals exist (`not_run: source_approval_missing`); `set-count-verify` (needs the 27B VLM; the transferred set-v2.json and images); the derived 340 plans (rendered by `flow-profiles` on the rental; tested here on stand-in plans); `set-340-*` on this host (the registered plans live in the main checkout's gitignored `runs/`; the pin test uses stand-in bytes); the edit flows until the bound plans exist; the flux-ref arms above 2 references need a live report that no step produces; mutants on shell and JSON; the full suite (CI is canonical); mypy on `scripts/`.

### PM decision pending user review

Closed by the PM rulings and applied: E1-E3 mapping and the OCR row; the count images (the 60 existing ones are verified, not regenerated); decision 486 run settings for the 340 sets; the source approvals as `not_run: source_approval_missing`; the unmeasured values labelled and recorded.

Open USER questions (the PM asks; `session.deadline_minutes` stays 480 until they answer):

1. **Deadline:** A one rental at 865 (exact minimum 808), B one rental without the serve phase (exact 742; the PM figure 740 would also cut the embedding smoke), C two rentals (rental 2 is 330 min, or 482 if it needs the editor reports). PM recommends A.
2. **Approval of the two UNFROZEN extra proposals** `configs/evaluation/r3-e2e-set-extra-generation.proposal-unfrozen.json` (26 cases, section IV of `extra_cases.txt`; sha `679b8d8f...82df`) and `r3-e2e-set-extra-edit.proposal-unfrozen.json` (13 cases with real source digests; sha `73657fc2...908b`; V.a.5 and V.d.1-3 are left out because they need outputs of a run). I froze and registered nothing; until the user freezes them, the plans at `configs/evaluation/r3-vast-set-extra-{generation,edit}-plan.json` do not exist and the steps are `not_run`.

Expected approval files (the user approves them together with the 30 FLUX edit sources of decision 485, on one page after run 439; each step is `not_run: source_approval_missing` until its file exists):

| File | Entries | Used by |
|---|---|---|
| `data/r3-e2e-edit/source-approval.json` | 30 (the FLUX edit sources, decision 485) | `flow-edit`, `flow-edit-qwen`, `flow-edit-sdxl`, the edit arms |
| `data/requirement_experiment/source-approval-340.json` | 14 `user-photo` (the 14 registered edit cases on the user's three photos) | `set-340-edit` |
| `data/requirement_experiment/source-approval-extra.json` | 13 `user-photo` (the 13 extra edit cases) | `set-extra-edit` |

Each is an `r3-e2e-edit-source-approval/1` file whose case ids equal the plan's case ids exactly (origins `flux2-laptop` or `user-photo`).

Other PM-pending items (the earlier list stands): VLM member lease 120 s, gateway 900 s, drain 1000 s, RAM 32 GiB, the DINO budgets (4 GiB VRAM, 8 GiB RAM) and the arm size and minutes (10 cases, 13/15 min) stay profile values, listed in the render report as "unmeasured, measured on the rental". The kit records wall time against the estimate and the peak VRAM per step in `plan-report.json` `measured[]`; the lease wait, gateway latency, drain time and RAM have no producer yet (the report says so in `measured_by`), so the next rental can only replace VRAM and minutes with real numbers until a producer is built. Also: 50 s per job and the 15-min count-verification estimate; the generators run in `qualification` mode; the HTTP and global-edit (299c) evidence and `qwen-base-2048` have no producing step; the flux-ref arms 3 and 4 need a live report that no step produces; the committed H200 pool still names the 4-GPU `gpu-host.example.yaml`; cloud key files named in the profile are never generated; the embedding evidence is an unqualified placeholder; whether the H200 kit repeats the 340 sets and the two extra arm flows (round plan 4 (b) does not list them); the stray gitignored `configs/evaluation/spike-batchd.local.yaml` and rendered ignored files (the PM removed them with `git clean -fX`). New ignore line `configs/evaluation/*.local.json` for the derived plans.

Finish line: (a) `configs/vast/flow-profiles.json` + overlays render loadable runtime profiles (tests load them); (b) stage table with `on` / `off` (reason) / `pending feature batch` rows; (c) `scripts/vast/run_flow.sh` (trap, dry run tested); (d) 340/310 and 290-family steps and overlays in the host files; (e) warm-pool files; (f) minutes table against 480 with options; (g) focused tests, 3-10 mutants, Ruff and mypy once, configuration audit.

## Batch F4 (decisions 495, 496; state: DONE, uncommitted; result at the end of this section)

User: "1 A" (one L40S rental, deadline 865) + cut redundant time without losing coverage; "Ok nha" approves the two extra proposals (freeze and register them like the 484 sets). Requirements R-261, R-255. No GPU, Vast, network or paid call.

Verified findings (read from code, evidence = scratch `.tmp/f4/equal.py`, which renders the real base profile and compares documents):
- **Cut 1, baseline reuse: valid for 4 arms.** The built runtime document with the arm overlay is IDENTICAL to the main flow's (deep equality) for `placement-primary-only`, `add-boxes`, `relative-cross-check` (flow edit) and `refverify-on` (flow generation). Not equal (stay): `flux-ref-1` (main has `reference_hard_limit 0`), `negation-word-list` (main has `merged_vlm.mode on`, the arm sets it off). Arm cases = `cases[:10]` of the SAME plan as the main flow (30 cases), so they are a subset by construction; no new case list. `method_comparison` rejects unequal prompt sets and has no case filter, so it gets an optional `case_ids` on a run, a `summary_sha256` and the selected ids in the report.
- **Cut 2, judge-only replay: NO arm qualifies.** `negation_judgement` (vlm vs word_list) decides which keywords reach reference retrieval, i.e. BEFORE the edit (auto_reference_stage / auto_reference_negation_judge: a keyword passes only when `affirmed`), so it changes the references the editor gets; it needs generation. `relative_count` (cross_check vs unverified) acts at the final count authorization after the candidate (`candidate_coordinator._FinalCountPlan`, `count_source.py`: unverified = no record, the form always ends unverified), so it is post-candidate in principle, but NO tool replays or re-authorizes a stored job (checked: scripts/r3_e2e has none; `r3_refverify_replay.py` replays a reference-verification payload only), and building one is a new untestable feature. `relative-unverified` therefore stays a generation arm; a replay tool is listed as a follow-up (13 min).
- **Cut 3, older smokes: none dropped.** `qwen-live-smoke` proves image dependence of the 27B (fox vs car) and records VRAM/RSS; `qwen-concurrency-smoke` measures slot overlap (`overlap_seconds`, `parallel_slots`); `sam3-live-smoke` is a semantic and concurrency matrix on a fixture; `embedding-live-smoke` checks quality, concurrency and unload. The flows only need the services to answer; `set-count-verify --concurrency 2` sends images in parallel but records no overlap. None is provably covered.
- **Cut 4, overlap: no safe cut.** `depends_on` only gates (a failed dependency makes `not_run`); it never overlaps steps. `run_plan` runs the plan phase strictly in order; only `parallel_group` overlaps and only bootstrap.sh runs it (`schedule_table` counts a group once). Moving `editor-deps` (8 min) into the fetch group would save 8 min but `pip install -r requirements-editor.txt` changes the main `.venv` while `artifacts-vlm` runs `python -m image_correction qwen-bootstrap` from it (race), and artifacts-flux/qwen21 need it first. Plan-phase CPU-only steps total about 16 min of 1-minute steps; running them beside a GPU step needs a new concurrent scheduler in `run_plan` (T8 timing, process lifecycle): not done.
- Deadline: the remote kit `configs/vast/l40s-remote.json` (option b, local orchestrator) has its own `max_deadline_minutes 480` and `target_minutes 360`; it is a different kit and is NOT changed.

Design (implemented below in this order): arm key `reuse_flow_run` (null | flow id, baseline only, equal to the arm's flow); `comparison_spec` takes the root, checks the equality again against the rendered base profile at spec-writing time, writes the main flow's run directory and the first N case ids; reused arms have no kit step, no listener, no `render-arm`; `compare-*` steps depend on the main flow step; `cut_order` loses the 4 arm ids; schedule 808 -> 756; `session.deadline_minutes` 865 (both host files, identical but for the GPU); 496: the two extra proposals are frozen as `configs/evaluation/r3-vast-set-extra-{generation,edit}-plan.json` (marker dropped, proposals kept as pinned refused history like the 484 ones), `plan_sha256` pinned in the flow spec.

### Batch F4 result

**Minutes table (decision 495; estimates, nothing ran):**

| Block | Before | After | Saving | What proves the coverage is kept |
| --- | --- | --- | --- | --- |
| Bootstrap, fetch, qualifications, serve checks (408 FP8 and serve), older smokes | 618 | 618 | 0 | Unchanged steps; cut 3 found no smoke provably covered by a flow step (reasons above) |
| Six main flows (generation 30, edit 30, generate+edit 40, follow-ups 20, Qwen 30, SDXL 30) | 180 | 180 | 0 | User-approved counts, untouched |
| Sets (340 generation 13 + edit 14, extra generation 26 + edit 13, count 15) | 81 | 81 | 0 | User-approved counts; the extra sets are now frozen plans (496) |
| Arms + 6 compare steps | 190 (14 arms) | 138 (10 arms) | 52 | The 4 equal-profile baselines are read from the main run (below) |
| Total | 808 | 756 | 52 | `test_step_schedule_is_cumulative...` (756), `test_run_plan_dry_run_lists_every_plan_command` (756) |

- Deadline: 865 in `l40s-host.json` (margin 109 min over 756, asserted by test); `rtx5090-host.json` keeps 360 (the identical-but-GPU test already pops `deadline_minutes`), only its steps changed in the same way. No step is late now, so nothing relies on `cut_order`.
- **Baseline reuse (-52 min).** Arms `placement-primary-only`, `add-boxes`, `relative-cross-check` (flow edit) and `refverify-on` (flow generation) have `reuse_flow_run` and no kit step. Coverage kept by: (1) `check_reused_baseline` builds the flow document with and without the arm overlay and refuses on any difference, at spec-writing time against the rendered profile (tests: changed overlay refused, the 4 reused arms accepted); (2) the comparison spec names the main run directory (`<plan output_root>/<run_id>`) and the arm's first N case ids, so prompt-set equality with the variant arm is still enforced by `unequal_prompt_sets` (tests: whole main run vs the shorter variant refused, another selection refused); (3) `load_run` refuses unknown, duplicate or out-of-order ids, and the report records `summary_sha256` and `selected_case_ids` per run; (4) reused arms are refused by `render_arm`, `flow_service_table`, `flow_key_files` and `run_flow.sh --arm` (they have no run). The reused rows are the first 10 rows of the main run, so its cold first job is included exactly as in an arm run.
- **Not cut, with reason:** judge-only replay (no arm qualifies: the negation judgement runs before retrieval; `relative-unverified` would need a stored-job replay tool that does not exist), older smokes (none provably covered), step overlap (`depends_on` only gates; a concurrent plan scheduler is a T8 timing risk). Follow-up, not built: a stored-job replay for `relative-unverified` (about 13 min). `l40s-remote.json` (option b) is unchanged.
- Frozen (496): `configs/evaluation/r3-vast-set-extra-generation-plan.json` (26 cases) and `r3-vast-set-extra-edit-plan.json` (13 cases) carry the proposal cases byte for byte (the test compares `cases` and allows only `registered_set` and `output_root` to differ); sha256 pinned in the two flows; the proposals stay unchanged (pinned refused history). The edit sets still need the user's source-approval file.

**Configuration audit (rows):**

| Value | Class and home | Override test | Refusal test |
| --- | --- | --- | --- |
| `arms.*.reuse_flow_run` | configurable, `flow-profiles.json` (required key, null or flow id) | the 4 committed reused arms; another overlay on a reused arm changes the outcome | `test_a_malformed_reuse_flow_run_is_refused` (unknown flow, other flow, wrong type, variant role, missing key) |
| Spec `runs[].case_ids` | configurable, comparison spec | subset selection report test | empty, empty id, non-string, over `MAX_RUN_CASES`, unknown, duplicate, out of order |
| `MAX_RUN_CASES` 10,000 | protocol-bound (parser limit) | n/a | over-limit selection refused |
| `session.deadline_minutes` 865 / 360 | configurable, host JSON | `test_both_tracked_host_profiles...` | existing `deadline_minutes` 0 refusal in `test_vast_host_runtime.py` |
| Extra plans: `n` 1, cooldown 10 s, `output_root`, budget 0 | configurable, the plan files (decision 486 values) | frozen plan parse test | existing missing-`n` and missing-cooldown refusals |
| Plan pins (two sha256) | artifact-bound | one-byte change no longer matches | `plan_digest_mismatch` -> `not_run` (existing) |

**Checks (each once, on the final bytes):** `test_slot.py -- python -m pytest -n 2` over `test_vast_flow_profile`, `test_method_comparison`, `test_vast_host`, `test_vast_kit`, `test_vast_host_runtime`, `test_r3_vast_job_sets`: 765 passed, 6 skipped (symlink, Linux-only process-group and requirement-set skips, as before). `ruff format` (2 files reformatted) and `ruff check` clean on the changed files; `mypy src` clean (418 files). Mutants on a scratch copy, all killed by focused tests: m1 (equality check off), m2 (order check off), m3 (reused-arm refusal off). With `PYTHONPATH` exported, `run_flow.sh` prepends `$ROOT/src:` and the colon breaks a Windows path, so the wrapper tests ran with `PYTHONPATH` unset (pyproject sets the path).
**Not run:** no live run, GPU or network; no full suite and no Actions CI (the push runs it); no Windows plus Ubuntu dispatch.
**Files changed in F4:** `src/image_correction/method_comparison.py`, `vast_flow_profile.py`, `configs/vast/flow-profiles.json`, `l40s-host.json`, `rtx5090-host.json`, the two new `r3-vast-set-extra-*-plan.json`, the six test files above, `docs/note/R3-vast-round-plan.md` (G1, G12), `docs/note/README.md`, this task file.

## Replan 505 (decisions 505, 507, 508; state: built and self-checked, uncommitted, on top of 7f275333)

User: at most ~8 h all-in on ONE L40S, no H200, everything GGUF; the L40S run is the R-261 gate (508, thresholds unchanged); Qwen-Image and SDXL arms ~10 jobs (507). Requirements R-261, R-255.

Findings so far (read from the repo and the Hub, 2026-10-28):
- **GGUF audit.** GGUF: VLM `Qwen3.8-27B-UD-Q2_K_XL.gguf` + `mmproj-F16.gguf`; FLUX.2 Klein transformer `flux-2-klein-4b-Q4_K_M.gguf` (unsloth) and text encoder `Qwen3-4B-Q5_K_M.gguf`; Qwen-Image-2.1 transformer `qwen-image-2.1-Q4_K_M.gguf`. NOT GGUF: (1) SDXL inpainting is the diffusers fp16 snapshot `diffusers/stable-diffusion-xl-1.0-inpainting-0.1`; the Hub search finds only `Ahmed3310/SDXL_Inpainting_gguf` and `Danny1402/SDXL_Inpainting_gguf` (UNet-only q4_0 2,598,068,288 B and q8_0 4,107,608,416 B, no model card, no base model, no licence, no VAE or text encoders, identical file sizes, so unverified copies); not substituted (never swap a model), SDXL stays safetensors and is flagged for the user; (2) the Qwen-Image-2.1 text encoder is `text_encoders/qwen3vl_8b_int8_convrot.safetensors` (9,350,798,360 B): the repo `abenzerps/Qwen-Image-2.1-Uncensored-GGUF` has no GGUF text encoder (only bf16 and int8_convrot safetensors); (3) the three VAEs (FLUX components, Qwen f32, SDXL) are safetensors in every build; (4) SAM 3, Qwen3-Embedding, DINO, reranker and restorer are not VLM or diffusion models (bf16/safetensors, out of the 505 scope); (5) the decision 408 FP8 VLM (`Qwen3.8-27B-FP8`), the vLLM-Omni Qwen-Image bf16 and the Diffusers snapshots of the SGLang/vLLM serve probes are not GGUF: cut from the round (they contradict 505).
- **Latent defect found in F4 arms (fixed here):** `verify_plan_sources` requires the plan's case ids to equal the approved set, so every derived 10-case arm plan (all edit arms, and the new Qwen/SDXL 10-job arms) would be refused with `approval_cases_differ_from_plan` against the 30-entry approval. Fix: an explicit `--approved-subset` option for derived plans (each plan case must still be approved and equal; extra or unapproved cases still refused).
- `flux-ref-1` (baseline of the FLUX reference group) is NOT profile-equal to the main edit run (main has `reference_hard_limit 0`), so it cannot reuse the main run and runs (10 jobs, 13 min A).

### What was built

- **Deadline is all-in with a kept reserve.** `session.deadline_minutes` 480 (L40S; RTX 5090 file keeps 360) and a new required `session.finish_reserve_minutes` 20 (both files; non-negative, below the deadline, missing key refused). `DeadlineGuard` refuses a step when `elapsed + estimate > deadline - reserve`, so no step starts into the evidence transfer and teardown; `deadline-check`, `run-plan`, `steps` and the list line report the reserve.
- **Steps 78 -> 51** in `l40s-host.json` and `rtx5090-host.json` (still identical except the GPU, notes and deadline). Removed: the SGLang/vLLM-Omni/FP8 fetches and runtimes (`bootstrap.sh` loses `step_artifacts_sglang`, `step_artifacts_vllm_flux`, `step_artifacts_vlm_fp8`, `serve_install`, `step_runtime_sglang`, `step_runtime_vllm`; the serve scripts, `runtime_flags` and the artifact manifest keys stay for later), the whole serve phase, the 408 FP8 and A+ checks, the 2048 requalification, the 30-job Qwen-Image and SDXL flows, the 340 and extra set steps, five experiment arms with their compares, `plan-vlm-concurrency` and `plan-sam3-smoke`.
- **New steps** `arm-qwen-image-10`, `arm-sdxl-10` (10 cases of the bound Qwen-Image and SDXL edit plans, own group each, role `standalone`, overlay = the flow's own overlay so the arm profile equals the flow profile) and `compare-qwen-image-edit`, `compare-sdxl-edit`. `vast_flow_profile` accepts role `standalone` for a group of exactly one arm (a lone baseline or variant is still refused).
- **`--approved-subset`** (`run_generation_e2e.py`, `verify_plan_sources(..., allow_subset=)`): a derived arm plan may name the first N approved cases; each named case still needs its approved path and digest; extra or unapproved cases and an empty plan are refused; the flag without `--source-approval` is refused. All arm steps (also the four FLUX reference arms) pass it.
- **Order and cut order:** main flows, then Qwen-Image and SDXL arms, then count qualification and smokes, FLUX reference arms last. `cut_order` (first cut first): `arm-flux-ref-4..1`, `compare-flux-reference-count`, `plan-embedding-smoke`, `set-count-verify`, `compare-sdxl-edit`, `arm-sdxl-10`, `compare-qwen-image-edit`, `arm-qwen-image-10`, `plan-sdxl-service`, `plan-flux-service`, `plan-qwen-service`. No main flow is ever cut.

### Minutes table (A = assumption, unmeasured; B = bootstrap, parallel fetch group counted once at its longest member)

| Block (steps) | Min | Cum | Basis |
|---|---|---|---|
| Bootstrap B: preflight..editor-deps 32 + fetch group 22 (VLM, the longest; SAM 3, embedding, SDXL, FLUX, Qwen, pool, DINO overlapped) + verify 4 | 58 | 58 | A: unchanged from F4 (the fetch group no longer holds the SGLang/vLLM/FP8 downloads, so it can only be shorter) |
| place-transfer, plan-doctor, plan-qwen-verify | 4 | 62 | A |
| FLUX qualification: live 20, service 10, images-edit requal 12 | 42 | 104 | A |
| Qwen-Image qualification: live 25, service 12, images-edit requal 20 | 57 | 161 | A |
| SDXL qualification: manifest 1, live 10, service 10, images-edit requal 12 | 33 | 194 | A |
| flow-profiles, comparison-specs | 2 | 196 | A |
| (a) generation flow 30 jobs | 30 | 226 | A: 30 x (about 20 s + 10 s cooldown); target 30 s per job |
| (a) edit flow 30 jobs (FLUX.2 Klein GGUF) | 30 | 256 | A |
| (a) generate+edit flow 30 jobs | 40 | 296 | A: target 40 s per job |
| (a) follow-up edits | 20 | 316 | A |
| (b) arm-qwen-image-10 + compare | 14 | 330 | A: 10 jobs, listener start included |
| (b) arm-sdxl-10 + compare | 14 | 344 | A |
| count qualification (60 existing images on the VLM, 502/Q1) | 15 | 359 | A: about 300 claims at concurrency 2 |
| plan-vlm-smoke 10, SAM 3 / embedding verifies 2, embedding smoke 6 | 18 | 377 | A |
| (c) FLUX reference arms 4 x 13 + compare 1 | 53 | 430 | A |
| **Estimates total** | **430** | | |
| Finish reserve (evidence transfer, teardown), kept by the guard | 20 | 450 | rule, not an estimate |
| **Slack to the 480 min deadline** | **30** | 480 | 6% of the round |

The test `test_batch_d_minutes_table_is_reported_against_the_480_minute_deadline` pins the cumulative end minutes (58, 195, 226, 256, 296, 316, 329, 343, 359, 369, 390, 430). Nothing is measured: F4's figures were the last estimates and no step ran on a GPU since.

### What was cut and why (minutes from the F4 schedule of 756)

| Cut | Min | Why |
|---|---|---|
| Serve phase (`serve-sglang` 24, `serve-vllm-flux` 18, `serve-vllm-qwen` 24) | 66 | Not GGUF (505): SGLang and vLLM-Omni serve Diffusers/FP8 builds |
| 408 FP8 and A+ checks (`vlm-fp8-sglang` 12, `vlm-fp8-vllm` 12, `vlm-a-plus-sglang` 10) | 34 | The FP8 VLM is not GGUF; A+ needs the SGLang runtime |
| SGLang / vLLM runtime builds and the three non-GGUF fetches (FP8 VLM, vLLM FLUX snapshot, SGLang set) | 0 on the schedule (36 + 38 solo min, overlapped inside the bootstrap fetch group that the VLM download bounds) | Not GGUF; disk, bandwidth and CPU are saved but the group still ends with the VLM at minute 54 |
| 30-job Qwen-Image and SDXL flows (30 + 30) | 60 (replaced by two 10-job arms with compares, +28) | 507 asks for about 10 jobs each |
| 2048 Qwen requalification | 20 | No 10-job arm or main flow uses the capacity-one route |
| 340 and extra sets (13 + 14 + 26 + 13) | 66 | 505: dropped; plans stay frozen in the spec for later |
| Six 290-family arms and five compares (placement-replan, add-editor-placed, refverify-off, negation x2, relative-unverified) | 85 | 505: most decision-290 experiments dropped; the FLUX reference group stays (c) |
| `plan-vlm-concurrency` 8, `plan-sam3-smoke` 15 | 23 | Smokes no main flow depends on (they were first in the old cut order) |

Measured with the profile scheduler by removing the groups in this order from the F4 profile: 756 -> 402, then +28 for the two new arms with their compares = 430.

Count qualification (502/Q1) fits and is kept (15 min). Not cut, kept because the three main flows depend on them: the three same-rental qualifications (FLUX, Qwen-Image for its arm, SDXL for its arm) bind the editor evidence rows of the flow profiles, the VLM start (`verify`), `plan-doctor`, the follow-up edits.

### GGUF check of every kit model entry (flagged, nothing substituted)

| Entry | Format | State |
|---|---|---|
| VLM Qwen3.8-27B UD-Q2_K_XL + mmproj-F16 | GGUF | OK (the profile value; unchanged) |
| FLUX.2 Klein 4B transformer Q4_K_M, text encoder Qwen3-4B Q5_K_M | GGUF | OK |
| Qwen-Image-2.1 transformer Q4_K_M | GGUF | OK |
| Qwen-Image-2.1 text encoder `qwen3vl_8b_int8_convrot.safetensors`, VAE | safetensors | **FLAG:** the pinned repo has no GGUF text encoder; kept |
| SDXL inpainting 0.1 | diffusers fp16 safetensors | **FLAG:** only two unverified UNet-only third-party GGUF copies exist (no card, licence or VAE); not substituted, user decision needed |
| FLUX / SDXL VAEs | safetensors | **FLAG:** no GGUF build exists in any pinned source |
| SAM 3, Qwen3-Embedding, DINOv2, reranker, restorer | bf16 / safetensors | Not VLM or diffusion models; out of the GGUF scope |
| Qwen3.8-27B-FP8, Qwen-Image / FLUX Diffusers snapshots for SGLang and vLLM-Omni | non-GGUF | **Cut from the round.** The 408 FP8 checks were approved in 495: PM decision pending user review (505 supersedes) |

### Risks

- **All 430 minutes are assumptions.** The 30 min slack is 6%; one failed flow rerun or a slow download (the VLM fetch alone is 22 min A) can use it. Cut order protects the main flows; the FLUX reference arms are last and first to go.
- **The L40S may miss a latency target** (generation or edit 30 s, generate+edit 40 s, 1 min per step). The measurement is kept in every flow; a miss is reported with its evidence and cause, never traded for time and never a reason to cut the measurement.
- **Q2_K_XL 27B VLM quality** on the gate (intent >= 90%) is unmeasured on this GPU; it is the user's choice (505).
- **Standalone arms prove one backend each, not a comparison** (no baseline in their group); 10 jobs is below the 20 small-n threshold, so the report marks them small-n.
- **Approval subset:** the approval file still names all 30 sources; the arm plans prove only their first 10.
- The user's approvals remain a precondition: without `source-approval.json` the edit flow and every arm are `not_run: source_approval_missing`.

### Configuration audit (new or changed values)

| Value | Class | Where | Override test | Refusal test |
|---|---|---|---|---|
| `session.deadline_minutes` 480 | configurable | host profiles | `test_vast_host_runtime` override (200) | zero or negative refused; no source ceiling (decision 315, T-F4 integration) |
| `session.finish_reserve_minutes` 20 | configurable | host profiles | override 15; CLI deadline 140 refused by the reserve | negative, bool, string, `>= deadline`, missing key |
| `session.cut_order` | configurable | host profiles | existing prefix tests | unknown, duplicate, blocking step refused |
| 10-case arms (`cases`), arm roles, `standalone` | configurable (spec) | `flow-profiles.json` | `test_a_standalone_arm_is_a_group_of_one_and_nothing_else` | role not in the closed set, group of more than one refused |
| `--approved-subset` | configurable flag, default off | driver CLI | `test_check_source_approval_accepts_an_arm_subset_only_with_the_flag` | without flag, without approval, extra / unapproved / changed case refused |
| step minutes (13, 14, 15 ...) | configurable (estimates) | host profiles | `test_batch_d_minutes_table...` | n/a (estimates; unmeasured, marked A) |
| `MAX_SESSION_MINUTES` (10080) | removed at the T-F4 integration (decision 315: r3-merge dropped the Vast `maximum=` ceilings) | `vast_host.py` | n/a | n/a |

### Checks run

Affected tests once through `test_slot.py` (`-n 2`): `test_vast_host.py`, `test_vast_kit.py`, `test_vast_kit_lifecycle.py`, `test_vast_host_runtime.py`, `test_vast_vlm_probe.py`, `test_vast_flow_profile.py`, `test_r3_vast_job_sets.py`, `test_r3_e2e_edit_driver.py`: 891 passed, 8 skipped (Linux-only or symlink-only), then `test_r3_vast_job_sets.py` again after one test fix: 90 passed. `ruff format` and `ruff check` on the changed files, `mypy src`: clean. Four mutants on a scratch copy, all killed: guard ignores the reserve (M1), reserve may equal the deadline (M2), subset accepts an unapproved case (M3), FLUX reference arms no longer first in the cut order (M4). `not_run`: bash-only Linux tests (`needs_bash`) on this Windows host, the full suite (CI is canonical), any live run.
