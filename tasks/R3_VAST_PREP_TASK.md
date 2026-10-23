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
