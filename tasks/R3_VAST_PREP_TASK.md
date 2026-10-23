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
