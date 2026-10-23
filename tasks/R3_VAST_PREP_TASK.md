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
