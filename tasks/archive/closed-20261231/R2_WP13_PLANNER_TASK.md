> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP13: Multilingual Requirement-Planner Prompt

### WP10 manifest (Sol attempt 1)

#### Task brief, Configuration impact, and preflight

- **Objective and scope:** Run section 4 of `R2_WP13_PHASE_B_RUNBOOK.md` in the main checkout after the Phase B/C tuning gates retained V09. Requalify the existing WP10 planner, audit, and verifier seams against the stored WP10 job and WP11 SDXL result; verify and compare the new manifest with `af34764208c29c2985a15226cde082be0f242d4b8e0c2118a52e40a803fd05cf`. No runtime source or tracked configuration change was authorized.
- **Configuration impact:** None to runtime schema, source defaults, or tracked profiles: this task generates one ignored profile from `configs/dev.yaml`. `vision` model, provider, artifact identity, endpoint, device, resource, concurrency, quality, timeouts, and lifecycle remain validated by the existing runtime schema and generated profile. The runbook explicitly sets `thinking=off`, output root, GPU sample interval, stored input paths, and `gpu_live` evidence class; the audit below records those operational inputs.
- **Preflight:** HEAD `14db151`; `PLANNER_PROMPT_REVISION=REQUIREMENT_LEDGER_V09`; `git diff --exit-code -- src/image_correction/requirement_planner.py src/image_correction/prompt_segments.py src/image_correction/requirement_ledger.py` exited 0. `nvidia-smi` exited 0: RTX 5070 Laptop GPU 0/8151 MiB. The new create-only profile and output root were absent; stored job, authorization, WP11 verifier directory, pinned Qwen GGUF/projector, llama.cpp executable and manifests were present. The two configured Qwen file SHA-256 values matched `configs/dev.yaml`. `.venv/Scripts/python.exe` reported the project `.venv` as `sys.prefix`. Every Python command below used the runbook's `Invoke-ProjectPython` helper with project-local `TMP=TEMP=.tmp/codex-tmp` and `PYTHONPATH=src`.
- **Existing checkout finding:** `git status` reported ` D .secrets/README.md` before this task, despite the clean-tree handoff. This task did not inspect or alter `.secrets/`.

#### Commands, exits, and live evidence

| Command or check | Exit code and result |
|---|---|
| `git diff --exit-code -- src/image_correction/requirement_planner.py src/image_correction/prompt_segments.py src/image_correction/requirement_ledger.py`; `nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv` | 0 each; V09 files clean, GPU 0/8151 MiB. |
| `Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py profile --base configs/dev.yaml --label wp13-final --output-root runs/wp13-vlm-requalification --thinking off` | 0; created `configs/evaluation/wp10-wp13-final.local.yaml`. |
| `Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py stages --config configs/evaluation/wp10-wp13-final.local.yaml --label wp13-final --job-dir runs/corrections/r2-tags-mug-20260925044605 --authorization runs/corrections/r2-tags-mug-20260925044605/reviewed_authorization-b13e90bf2da9d6dcdb990b002b709496e968c69f3d48cc8b1fee46f494c5ada7.blob --verifier-dir runs/r2-wp11-live/sdxl-tags-mug --output-root runs/wp13-vlm-requalification --gpu-sample-seconds 0.5 --confirm-live` | 0; one managed llama.cpp server, 4 VLM call records; summary under `wp13-final/summary.json`. |
| `Invoke-ProjectPython scripts/wp10_vlm_live_requalification.py manifest --output-root runs/wp13-vlm-requalification --profile configs/evaluation/wp10-wp13-final.local.yaml --evidence-class gpu_live` | 0; 1 summary evidence file, 4 VLM call records. |
| `Invoke-ProjectPython -m pytest -q tests/unit/test_wp10_requalification_script.py --basetemp=.tmp/codex-tmp/pytest-wp10-manifest-sol1 -p no:cacheprovider` | 0; 14 passed. Read-only SHA-256 check of all 15 implementation sources, the profile, summary, and 4 call records found 0 mismatches. |
| Post-run `nvidia-smi` GPU and compute-app queries | 0 each; 0/8151 MiB and no compute process. |
| Optional post-run process inspection | `Get-CimInstance Win32_Process` exited 1 with access denied; `Get-Process -Name llama-server` exited 0 and found 0 processes. This inspection error occurred after all three runbook commands and did not trigger another live run. |

| Stage | Outcome | Time | Finding |
|---|---|---:|---|
| Planner and audit combined | `awaiting_review`; `reviewed_replay_required`; 4 requirements | 11.31 s | The driver reports one combined duration, not separate planner and audit durations. Ledger SHA-256 `f48075fc19c3227d617cc99508eae5b78c4b928d8663d3305d802d2fd1e5a192`; audit-plan SHA-256 `14d469461a7fcb59bbeb888a1a544ec209559f1341c5b799485be163e8c15016`. |
| Verifier | `completed`; recommendation `reject`; prompt `OBSERVATION_VERIFY_V01` | 7.95 s | Rejection remains a live quality finding, not an execution error. |
| Cleanup and total | No cleanup errors; 0 MiB board memory after | 19.27 s total | 35 GPU samples, peak 2340 MiB; board memory 0 MiB before and after. |

**Manifest:** `runs/wp13-vlm-requalification/evidence-manifest.json`, SHA-256 **`3e09fcbd1aab47ef232b913b4ad3ef391b7640ca55761dac1f1113ac31511c56`**. It declares `evidence_class=gpu_live`; the live summary identifies managed llama.cpp b10883. This evidence covers the three production stage seams and the recorded input artifacts; it does not certify planner semantics or the rejected image.

#### Comparison with superseded manifest `af347642…`

The old manifest at `runs/r2-wp12b1/vlm-post-wp9/evidence-manifest.json` bound 12 implementation sources, 6 evidence files, and 13 calls across thinking-off image/audit/concurrency smokes, stages, and a thinking-on probe. The new manifest binds 15 implementation sources, 1 summary file, and 4 calls from the runbook's stage invocation. **Newly hashed sources:** `src/image_correction/requirement_planner.py`, `src/image_correction/prompt_segments.py`, and `src/image_correction/requirement_ledger.py`. Shared source hashes also differ for `scripts/wp10_vlm_live_requalification.py` and `src/image_correction/config.py`; the new manifest binds their current bytes. Both manifests are GPU-live evidence, but the new manifest's exact class is `gpu_live` and it does not repeat the old smoke/probe coverage.

The old stage summary reported planner/audit `awaiting_review` with `reviewed_replay_required` in 11.50 s, verifier `completed` with `reject` in 8.22 s, and 19.72 s total. The new outcomes are the same, with 11.31 s, 7.95 s, and 19.27 s respectively. Both used 0 MiB before/after and peaked at 2340 MiB. The ledger digest changed from `953d303fd4b8ce2cf8a4611ed5535c93b6cadb7f9cc6e4ece589b6a15fc48876` to `f48075fc19c3227d617cc99508eae5b78c4b928d8663d3305d802d2fd1e5a192`; the audit-plan digest stayed the same. The review requirement, verifier rejection, changed ledger digest, and narrower evidence scope are findings to carry forward; no fix or rerun was attempted.

#### Configuration audit

| Operational value or behavior | Configuration path / validation | Example/profile | Override or failure evidence | Classification |
|---|---|---|---|---|
| Pinned Qwen model, managed llama.cpp provider, GPU topology, limits, timeouts, and unload policy | Existing `vision` and `model_setup` runtime schema; local artifact digests checked against `configs/dev.yaml` | Generated `configs/evaluation/wp10-wp13-final.local.yaml` from `configs/dev.yaml` | Live run accepted the profile, used the pinned local files, and returned GPU memory to 0 MiB; no override was introduced by this task | configurable |
| Stage thinking off and evidence persistence off | `vision.thinking`, stage overrides, and `vision.reasoning_evidence` validation | Generated profile records thinking off and run-owned evidence directory | All 4 live records report `thinking=false`; CPU `test_thinking_on_profile_requires_an_explicit_budget` covers the rejected on-without-budget input | configurable |
| Output root and label | `--output-root`, `--label`; project containment and portable-label checks | `runs/wp13-vlm-requalification/wp13-final` | Fresh non-default root/label accepted; CPU path and label refusal tests passed | configurable |
| Stored job, authorization, and verifier result paths | CLI `--job-dir`, `--authorization`, `--verifier-dir`; project containment and stored image digest checks | Runbook section 4 paths | Live run bound the authorization SHA-256 and reconstructed the stored images; CPU changed/unstored-image refusal tests passed | configurable |
| GPU sample interval | `--gpu-sample-seconds` CLI | Runbook value 0.5 s | 35 live samples recorded; no runtime source default changed | configurable |
| Manifest evidence class | `--evidence-class` CLI; manifest schema string | Runbook value `gpu_live` | Manifest readback and all bound hashes verified; CPU manifest-digest-change test passed | configurable |

No runtime code or operational literal was added in this task. Existing schema, artifact identity, and safety constants remain outside the change scope. The driver does not separately time planner and audit, and its CPU suite does not independently override every inherited `configs/dev.yaml` field; this requalification does not claim a new configuration release.

#### Handoff

- **Current status:** Section 4 completed; new `gpu_live` manifest exists with the SHA-256 above. Planner/audit need review and the verifier rejected the candidate; neither result is silently promoted to success.
- **What was already done:** Confirmed V09 and clean planner diff, ran the three runbook commands once with `.venv`/project-local environment, passed 14 CPU tests, verified manifest hashes, compared the old and new evidence, and confirmed GPU cleanup.
- **What the next agent must do:** Review the live `awaiting_review` and `reject` findings in the context of the correction task; handle the separate WP12-B2f re-run under its own task. Preserve the pre-existing `.secrets/README.md` working-tree state for its owner.
- **What must not be repeated:** Do not reuse the create-only profile/label, claim the old smoke/probe coverage for this manifest, treat structural evidence as semantic approval, substitute models/runtimes, or alter the stored job and authorization.

### Phase C1 (Sol attempt 1)

#### Task brief, Configuration impact, and plan

- **Task name / responsible role / model / effort:** WP13 Phase C1; AI Engineer and self-reviewer; GPT-6 Sol, attempt 1. Focused prompt-contract design and one bounded tuning comparison.
- **Objective:** Diagnose all five tuning cases in V09, C, and X, then freeze and evaluate a V10D atomic-decomposition prompt against V09 on tuning only.
- **Current status / prior work:** Phase B completed V09/C/X tuning at 0/5 effective each and stopped before held-out. Their scored outputs and manifests are preserved under `runs/wp13-planner-a2/`.
- **Scope / expected output:** A project-local ignored D patch, its task and addendum SHA-256, one frozen-hash CPU test, CPU planner/ledger results, a single `v10d-tune` run/score, and a tuning selection JSON.
- **Acceptance and constraints:** Preserve V09 exact source excerpts, source spans, configured excerpt-unit limit, multilingual text, existing ledger validation and scorer. Use the pinned local Qwen runtime, seed 73, 64 MiB cleanup tolerance, one heavy model, `.venv`, project-local TMP/TEMP, and patch reversal in `finally`. No install, network, cloud, commit, push, stash, or `.secrets/` read. Do not edit status, project context, or implementation notes.
- **Plan:** (1) Verify per-case scored omissions against run excerpts, ledger derivation, and scorer tests. (2) Map the D prompt contract to the existing wire and decide how to report unrepresentable bindings. (3) Create a planner-only patch with neutral English and non-English examples, freeze its hash, write the addendum and frozen-hash test. (4) Apply D for focused CPU tests and reverse it. (5) Apply D for one fresh tuning profile/run/score, reverse it, compare with V09, and write selection. (6) Audit literal/configuration impact and hand off.
- **Held-out isolation:** This attempt does not open, read, search, or hash-inspect `tests/fixtures/planner_heldout_wp13.json`, `runs/wp13/`, or held-out prompt text in the task file or runbook. Only the runbook hash gate may hash the held-out fixture; no held-out execution occurs.

**Configuration impact:** The runtime change is prompt wording and `PLANNER_PROMPT_REVISION` only. `requirement_planner.max_atomic_excerpt_units` is already validated by the runtime schema and sourced from `configs/dev.yaml`; D must render that value, not add a default. Model/provider/artifact/path/device/resource/concurrency/quality/timeout/lifecycle settings remain sourced from the fresh `configs/dev.yaml`-derived `configs/evaluation/wp13-v10d-tune.local.yaml` profile. The runbook supplies non-default `vision.sampling_seed=73`, `--gpu-memory-tolerance-mib 64`, and `--output-root runs/wp13-planner-a2`. D adds no user-controlled operational value. The prompt revision is protocol-bound.

#### Diagnosis from tuning only

The five cases in each arm have source-bound run rows, and the scorer reports `comparison_valid=true`. Its exact-gold oracle and individual mandatory-item omission tests are in `tests/unit/test_wp13_planner_score.py`. Ledger `complete` means source coverage and mechanical excerpt validation; it does not assert that entity heads, attributes, relations, and bindings match gold.

| Case | V09 | C | X | Diagnosis |
|---|---|---|---|---|
| `vi-mug` | 1/6 gold, ledger complete | 1/6, complete | 0/6, `segment_not_atomic` | V09/C use compound entity `Một chiếc cốc sứ`; C alone has the exact relation. X collapses the clause into one oversized entity. Head entity and material/table attributes are absent as separate items. |
| `json-lake` | 1/6, complete | 0/6, `segment_uncovered` | 1/6, complete | V09/X use compound `white house` as an entity and omit the individual house, white, mountain, lake, and relation items. C also omits the weather segment. |
| `zh-mug` | 0/6, `segment_not_atomic` | 0/6, complete | 0/6, `segment_not_atomic` | V09/X return the whole clause as one entity. C splits it into two still-compound entities, without exact head/attribute/relation items. |
| `xml-umbrella` | 1/5, complete | 1/5, complete | 1/5, complete | All use `woman in a raincoat` as one entity and omit the two entity heads and relation; the later color is typed as an entity or retained inside a compound entity. |
| `tags-mug` | 1/8, complete | 1/8, complete | 1/8, complete | All use compound entity phrases such as `white ceramic mug` and `wooden table`; the separate property/head items are missing. The soft-light global item is the only exact match. |

**Verdict:** The visible failures are model decomposition and omissions, not a scorer or runner defect. Mechanical `segment_not_atomic` additionally blocks three arm/case pairs; it is consistent with the oversized excerpt rule.

**Pipeline-audit finding (PM direction, pending user review):** Qwen cannot send an explicit `depends_on`: the planner wire accepts only `segment`, `kind`, and `excerpt`. The ledger infers a binding only when the attribute's excerpt contains the entity's span in the same segment. Consequently an atomic attribute at its exact standalone span carries no verified binding. The existing scorer reports such a binding `unscorable` while allowing `effective_complete` under decision 86. D will optimize exact atomic spans and leave wire, ledger, and scorer unchanged; this does not resolve the pipeline's binding limitation.

The concise source-contract and GPU tuning record is [N044](../docs/note/N044-wp13-phase-c-atomic-decomposition.md).

#### Candidate D design and freeze

D changes the V09 prompt to explicitly ask for an entity's shortest head noun, then each attribute and count at its own exact excerpt, then relations with participants and global conditions. A neutral English count/attribute/entity/relation example and a Chinese entity/attribute/relation example demonstrate the decomposition without any tuning-case string. The prompt still requires exact contiguous source quotations, original Vietnamese/Chinese glyphs, source segments and application-derived spans, and renders the validated `max_atomic_excerpt_units`. Mechanical feedback now says excerpt units rather than words. The wire schema cannot carry an attribute binding, so D does not claim to solve binding; no ledger, scorer, or runner code changed. The patch also updates the existing prompt assertions, which otherwise expect the V09 revision and wording.

- **Frozen patch:** `.tmp/wp13/candidate-D.patch`, SHA-256 `455d041fec65a7c4a99eee22b1bfc3bdce78ae7ccaf0399d0f9a7a25dca72896`; ignored and project-local. `git apply --check` passed after reversal. `tasks/R2_WP13_PHASE_C_ADDENDUM.md` binds the same hash and reuses the Phase B helpers and tuning gate. `tests/unit/test_wp13_phase_c_runbook.py` tests the addendum's seven frozen hash entries with synthetic files and reads no held-out content.
- **Held-out isolation observed:** No held-out prompt text, fixture content, or `runs/wp13/` content was inspected. The only held-out fixture access was the addendum's `Assert-FrozenHashes` SHA-256 check, as permitted. No held-out runner invocation or WP10 manifest occurred.

#### Commands, exits, and CPU/GPU evidence

Every Python command used `.venv\Scripts\python.exe`, `PYTHONPATH=src`, and project-local `TMP`/`TEMP=.tmp\codex-tmp`. The interpreter printed `.venv\Scripts\python.exe` and `.venv` as its executable and prefix. CPU tests used a unique project-local pytest base and `-p no:cacheprovider` on the passing run. No install or network acquisition was performed. Patch application and reversal were paired in `finally` for both CPU and GPU phases.

| Command or gate | Exit code and result |
|---|---|
| `git diff --binary --output=.tmp/wp13/candidate-D.patch -- src/image_correction/requirement_planner.py tests/unit/test_requirement_planner.py` | 0; patch contains only prompt and prompt-test changes |
| `git apply --check --reverse`, `git apply --reverse`, `git apply --check` | 0 each; baseline restored and D applies cleanly |
| First D-applied focused pytest, then `git apply -R` and planner/test clean diff | pytest 1: 88 passed, one failed because the addendum/test copied one character of D's hash incorrectly; reverse 0; clean diff 0. The patch bytes were unchanged. |
| Corrected addendum/test hash; second D-applied focused pytest on planner, ledger, segments and Phase C runbook | 0; **89 passed** in 5.35 s; reverse 0; clean diff 0 |
| Addendum preparation `Assert-FrozenHashes`, `git apply --check`, `Show-Gpu` | 0; all seven frozen hashes matched; RTX 5070 Laptop GPU 0/8151 MiB before live run |
| D-applied `scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v10d-tune --seed 73 --output-root runs/wp13-planner-a2` | 0; fresh ignored profile created |
| D-applied `scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v10d-tune.local.yaml --cases tests/fixtures/planner_tuning_wp13.json --label v10d-tune --output-root runs/wp13-planner-a2 --gpu-memory-tolerance-mib 64 --confirm-live` | 0; tuning manifest `passed` |
| D-applied `scripts/wp13_planner_score.py --gold tests/fixtures/planner_tuning_wp13.json --run runs/wp13-planner-a2/v10d-tune/planner-run-wp13-v1.json --output runs/wp13-planner-a2/v10d-tune/score.json`; reverse and clean diff | 0 each; source and prompt test returned to V09 |
| Phase B eligibility gate applied to V09 and D; write `runs/wp13-planner-a2/tuning-selection-phaseC.json` | 0; `selected: null`, multilingual gate failed |
| D-applied Ruff check and format check on prompt, prompt test, and new runbook test; reverse and clean diff | 0 each; all checks passed, three files already formatted, V09 planner/test restored |

The D manifest records seed 73, `comparison_valid=true`, `gpu_cleanup=passed`, and 0 MiB on GPU 0 both before and after the run (64 MiB tolerance). A separate post-run `nvidia-smi` GPU query returned 0 MiB and the compute-app query returned no process. The V09 comparator manifest is also `passed`, `comparison_valid=true`, seed 73, and 0 MiB before/after. Neither CPU mock tests nor a passing manifest establish semantic planning quality.

#### D against V09 tuning

| Case | V09 gold matched / total, effective, ledger | D gold matched / total, effective, ledger | D finding |
|---|---|---|---|
| `vi-mug` | 1/6, false, complete | 0/6, false, needs_review | One full-sentence entity; `segment_not_atomic`. |
| `json-lake` | 1/6, false, complete | 1/6, false, complete | Compound `white house` remains; weather global alone matches. |
| `zh-mug` | 0/6, false, needs_review | 0/6, false, needs_review | One full-clause entity; `segment_not_atomic`. |
| `xml-umbrella` | 1/5, false, complete | 1/5, false, complete | Compound subject and color items remain. |
| `tags-mug` | 1/8, false, complete | 1/8, false, complete | Compound noun phrases remain; light global alone matches. |

Both are **0/5 effective, 0/5 strict**, with zero duplicates. V09 has 10 invented items; D has 8. D has no per-case effective-completion regression because V09 had none, but both required multilingual cases fail `effective_complete`. Both scores are `comparison_valid`; both manifests passed. The Phase B tuning gate therefore rejects D. The selection file retains V09 with `selected: null` and stops before held-out. This one 2B run is evidence that D did not produce the requested atomic decomposition, despite its explicit prompt.

#### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Atomic excerpt limit rendered in D prompt and feedback | `requirement_planner.max_atomic_excerpt_units` in runtime schema | Integer range [1,64]; ledger `excerpt_units` applies it | `configs/dev.yaml`: 4; fresh D profile inherits 4 | `test_non_default_atomic_unit_limit_changes_the_blocking_decision` runs 4 versus 2 in the passing CPU selection; D prompt test renders 4 | configurable |
| Prompt revision and neutral examples | `PLANNER_PROMPT_REVISION` and `_PLANNER_SYSTEM_TEXT` in candidate patch | Prompt assertion, patch hash, manifest revision `REQUIREMENT_LEDGER_V10D` | D patch and Phase C addendum | Revision assertion passes under D; wrong patch hash fails Phase C CPU gate | protocol-bound |
| Tuning seed | `vision.sampling_seed` in fresh generated profile | Profile loader and runner fresh-derivation check | `configs/evaluation/wp13-v10d-tune.local.yaml`: 73 | Non-default 73 recorded in D manifest, matching V09 | configurable |
| GPU cleanup tolerance | `--gpu-memory-tolerance-mib` CLI input | Runner requires nonnegative integer and checks per-GPU return | Phase C addendum: 64 MiB | Live D manifest `gpu_cleanup=passed`, measured delta 0 MiB | configurable |
| Output root and run label | `--output-root`, `--label` CLI inputs | Runner checks project-root containment and unique create-only label | `runs/wp13-planner-a2/v10d-tune` | Fresh non-default root/label accepted; output collision fails by runner contract | configurable |

No model, provider, endpoint, device, worker, precision, RAM/VRAM budget, image geometry, inference step, guidance, retry, timeout, cache/temp, output-policy, or lifecycle value was newly embedded in D. Those remain validated from the dev-derived profile and runner CLI. Retained numeric segment labels `7` and `8` in the prompt are illustrative schema examples, not deployment values; the rendered output uses actual input segments only. The prompt's `max_units` placeholder is sourced from validated configuration. No new runtime literal is unclassified.

#### Handoff

- **Current status:** Phase C1 is complete at the tuning stop. D failed the frozen multilingual eligibility gate; V09 remains selected by default. No held-out or WP10 work was run.
- **What was already done:** Diagnosed all 15 tuning arm/case records; froze D at the hash above; added the addendum and hash test; passed 89 focused CPU tests plus Ruff; performed one D tuning run and score with clean GPU and patch reversal; wrote `tuning-selection-phaseC.json` with `selected: null`.
- **What the next agent must do:** PM reviews the failed D evidence and the unexpressible atomic-attribute binding finding, decides a separate authorized design direction before any further live evaluation, and keeps held-out and WP10 decisions separate.
- **What must not be repeated:** Do not rerun the consumed D label, infer binding accuracy from `unscorable`, loosen the scorer/ledger, inspect held-out prompts, run held-out or WP10 under this task, or claim that complete ledgers prove correct atomic requirements.


### Phase B (Sol attempt 3)

#### Task brief and Configuration impact

- **Task name / role / model:** WP13 Phase B attempt 3; AI Engineer and self-reviewer; GPT-6 Sol, decision 88 final Sol attempt.
- **Objective and scope:** Execute the frozen Phase B runbook in the main checkout with `$root = 'runs/wp13-planner-a2'`, stopping at the first failed gate. This attempt makes no runtime or configuration source change. Candidate planner files may change only through the runbook's patch apply/reverse commands.
- **Inputs, output and acceptance:** Use the frozen tuning/held-out fixtures and C/X patches, seed 73, local pinned Qwen runtime, and 64 MiB cleanup tolerance. Produce tuning comparison, select only under the frozen gates, consume each held-out revision at most once if eligible, then produce the final WP10 manifest if the runbook reaches it. Preserve all generated evidence and report `not_run` for skipped stages.
- **Constraints and risks:** `.venv` and project-local TMP/TEMP for every Python command; no installs, network acquisition, Gemini/cloud, WP12-B2f, source edits outside patch apply/reverse, commit, push, stash, or `.secrets/` reads. Never edit the held-out registry or retry a consumed arm. Never stop a process not started by this attempt.
- **Configuration impact:** None for runtime code or profiles: this is an evaluation using the existing `configs/dev.yaml` schema and generated per-arm `configs/evaluation/wp13-*.local.yaml` profiles. The runbook supplies non-default `vision.sampling_seed=73`, `--gpu-memory-tolerance-mib 64`, and `--output-root runs/wp13-planner-a2`; no model/provider/device/resource/concurrency/quality/timeout/lifecycle default is changed.

The PM preserved attempt 1's original generated profile, unchanged, at `runs/wp13-planner/v09-tune/attempt1-wp13-v09-tune.local.yaml` (SHA-256 `21dde5e47df18c293f5e4c3fbef65743bdda03d4653f92316b13d83406485bb6`). The create-only `configs/evaluation/wp13-v09-tune.local.yaml` slot was free at this attempt's start. The pre-existing Part A code/test/plan/status changes and unrelated missing `.secrets/README.md` were left untouched.

#### Commands, exit codes and stop point

The runbook preparation block used its exact paths, helper functions and hash values, changing only `$root` to `runs/wp13-planner-a2`. Every Python command used `.venv\Scripts\python.exe` with `TMP` and `TEMP` set to `.tmp\codex-tmp` and `PYTHONPATH=src`. The output root existed but was empty before preparation. No model artifact was downloaded: the two configured Qwen files matched their pinned SHA-256 values, all 35 pinned local llama.cpp runtime members matched size and SHA-256, the GPU lease directory and executable existed, and the selected GPU had 0/8151 MiB used with no compute process.

| Command or gate, in execution order | Exit code / result |
|---|---|
| `New-Item -ItemType Directory -Force .tmp\codex-tmp, $root \| Out-Null`; `Assert-FrozenHashes` | 0 each; held-out, tuning, C and X matched the four frozen hashes |
| `Invoke-Git apply --check $patchC`; `Invoke-Git apply --check $patchX` | 0 each |
| Runbook `Invoke-ProjectPython -m pytest -q` on its seven CPU test files | 0; 186 passed, one pytest cache-write warning |
| `Show-Gpu`; V09 revision and initial planner diff check | 0; RTX 5070 Laptop GPU 0/8151 MiB; `REQUIREMENT_LEDGER_V09`; empty planner diff |
| V09 `profile`, `run`, `score` commands from runbook step 1 | 0 each; generated `configs/evaluation/wp13-v09-tune.local.yaml`; run manifest `passed` |
| `Invoke-Git apply $patchC`; planner diff inspection; C `profile`, `run`, `score`; `Invoke-Git apply -R $patchC`; clean-diff check | 0 each; applied diff touched only `requirement_planner.py` (21 insertions, 8 deletions); reverse restored empty planner diff; manifest `passed` |
| `Invoke-Git apply $patchX`; planner diff inspection; X `profile`, `run`, `score`; `Invoke-Git apply -R $patchX`; clean-diff check | 0 each; applied diff touched only `requirement_planner.py` (68 insertions, 33 deletions); reverse restored empty planner diff; manifest `passed` |
| Runbook tuning-selection block through its eligibility gate | **1**; `No candidate qualifies: retain V09; do not invoke held-out` |

Per-arm `nvidia-smi` snapshots before and after each `run` returned exit 0. The read-only final `nvidia-smi` GPU and compute-app queries returned 0; GPU used memory was 0 MiB and the compute-app list was empty. The final `git diff --exit-code` on `requirement_planner.py`, `prompt_segments.py` and `requirement_ledger.py` returned 0. The selection failure is the runbook's required stop: no later held-out, adoption-patch or WP10 command was executed.

#### Tuning scores and one-use disposition

The score schema records `effective_complete_rate` but no `strict_complete_rate`; the strict rates below are the recorded strict counts divided by five. All three comparisons have `comparison_valid=True`, all three run manifests passed, and each manifest records seed 73 and GPU cleanup delta 0 MiB at the required 64 MiB tolerance. `vi-mug` and `zh-mug` outcomes give ledger status, missing mandatory gold count, and repair use; neither is effective complete in any arm.

| Arm | GPU before / after | Effective count/rate | Strict count/rate | Invented / duplicate | Repair use | `comparison_valid` | `vi-mug` / `zh-mug` |
|---|---|---|---|---|---|---|---|
| V09 tuning | 0 / 0 MiB | 0/5, 0% | 0/5, 0% | 10 / 0 | 2/5: vi-mug, zh-mug | true | complete, 5 missing, repair; needs_review, 6 missing, repair |
| C tuning | 0 / 0 MiB | 0/5, 0% | 0/5, 0% | 9 / 0 | 2/5: vi-mug, json-lake | true | complete, 5 missing, repair; complete, 6 missing, no repair |
| X tuning | 0 / 0 MiB | 0/5, 0% | 0/5, 0% | 8 / 0 | 3/5: vi-mug, zh-mug, tags-mug | true | needs_review, 6 missing, repair; needs_review, 6 missing, repair |
| Winner held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| V09 held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |

For V09 and C, `vi-mug` reported ledger `complete` but omitted mandatory gold; the scorer correctly marked effective false. C's `zh-mug` likewise reported `complete` while all six mandatory items were missing. X's two mug cases returned `needs_review` with `segment_not_atomic` and `trusted_ledger_incomplete`. These are scorer and retained model results, not proof of semantic attachment or general model quality.

**Selection JSON:** `not_run`; no `runs/wp13-planner-a2/tuning-selection.json` exists because the frozen eligibility gate threw before writing it. Both candidates failed the predeclared requirement that `vi-mug` and `zh-mug` be effective complete; their lower invented counts cannot override it. **Adoption decision:** retain active V09; neither C nor X was adopted. Held-out results are `not_run`, the fixed `runs/wp13/heldout-registry.json` remains absent, and no held-out revision was consumed. **Overfitting flag:** `not_run` / unassessable, because there is no held-out versus tuning comparison. **WP10 manifest path and SHA-256:** `not_run` / unavailable; the runbook stopped before its WP10 stage. The final planner diff is empty, with no candidate patch applied.

#### Configuration audit

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Effective Qwen sampling seed | `vision.sampling_seed` in `configs/dev.yaml` and generated `configs/evaluation/wp13-*.local.yaml`; mapped to request and manifest `seed` | Existing validated request mapping; each passed manifest records 73 | Fresh V09, C and X profiles | Runbook `profile --seed 73`; prior Part A real-type CPU contract and mutation test | configurable |
| Evaluation output root and create-only profile labels | `--output-root runs/wp13-planner-a2`; `profile --label` | Existing project containment and no-overwrite guards | Three fresh profiles and per-arm output directories | Empty-root guard and successful fresh profiles; attempt 2 collision is retained failure evidence | configurable for root/labels; safety-bound for no-overwrite |
| GPU cleanup tolerance | `--gpu-memory-tolerance-mib 64` | Existing nonnegative validation and per-GPU baseline comparison | Three passed run manifests | 64 MiB explicit; each live cleanup delta 0 MiB; existing CPU tests cover other values | configurable |
| Model/runtime identity and local artifacts | `vision` identity, hashes, paths and runtime manifest in `configs/dev.yaml` and derived profiles | Pinned model/projector hashes; 35 runtime member sizes and hashes; GPU inventory | All three generated profiles | Read-only preflight hash and file checks passed; runner manifests record the pinned hashes/revision | artifact-bound identity; configurable paths/device |
| Frozen fixtures and C/X patches | Runbook `Assert-FrozenHashes`; runner held-out hash gate | Full SHA-256 equality before arm work | Runbook's four frozen artifacts | Preparation hash gate passed; existing CPU mismatch tests passed | artifact-bound |
| Held-out one-use guard | `runs/wp13/heldout-registry.json` | Existing atomic revision reservation and fail-closed retry guard | Runbook fixed path | Held-out `not_run`; seven-file CPU gate passed, but no live reservation was made | safety-bound |

No runtime literal or operational default was introduced in this attempt. The candidate patch literals were applied only temporarily for the measured arms and reversed; no new configuration value requires an implementation override test.

#### Handoff

- **Current status:** Phase B stopped at the tuning-selection gate, as required. V09 remains active; held-out and WP10 are `not_run`; planner diff is clean and GPU has returned to 0 MiB.
- **What was already done:** Passed the 186-test CPU gate and frozen hashes, verified local pinned Qwen/runtime files, completed and scored V09/C/X tuning once each with passed manifests and 0 MiB cleanup deltas, reversed both candidate patches, and recorded the exact selection failure.
- **What the next agent must do:** PM reviews this failed tuning gate and decides any separate future work. Do not derive a held-out or WP10 result from these tuning scores; a new approach requires its own scope and authorization.
- **What must not be repeated:** Do not retry or open a held-out arm under this stopped runbook, delete/overwrite generated profiles or evidence, change the frozen fixtures/patches, run WP12-B2f, or claim C/X adoption from lower invented counts alone.

### Phase B (Sol attempt 2)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP13 Phase B attempt 2, CPU runner repair and bounded live comparison.
- **Responsible role:** AI Engineer and self-reviewer.
- **Task difficulty and assigned model:** Hard; GPT-6 Sol, decision 88 attempt 2 of 3.
- **Reasoning effort and reason:** High; real-type contract and one-use held-out evidence.
- **Preloaded skills:** None.
- **Objective:** Repair the manifest seed access, prove the real config/request contract on CPU, then execute the frozen Phase B runbook with a fresh output root.
- **Current status:** BLOCKED at Phase B step 1 by an existing create-only V09 profile; live comparison `not_run`.
- **What was already done:** Attempt 1 passed preparation but stopped at the manifest `sampling_seed` AttributeError before model work. V09 remains active by default; no adoption verdict exists.
- **Scope and affected files:** `scripts/wp13_qwen_live.py`, its CPU test, this task record, and the required implementation plan. Candidate planner files may change only through runbook patch apply/reverse.
- **Expected output:** Correct effective seed in the manifest, mutation-proven real-type regression, passing CPU/static gates, and runbook evidence or the exact first stop.
- **Acceptance criteria:** Real generated profile maps seed 73 to the request and manifest; old access fails the contract test; all required CPU/static gates pass before any GPU work; one-use and stop rules hold.
- **Constraints and security cautions:** `.venv`, project-local TMP/TEMP, no install/network/cloud/secrets, no held-out retry, no commit/push/stash, preserve attempt 1 evidence and existing profile, no WP12-B2f or PM-owned status/context/notes edits.
- **What must not be repeated:** Do not infer an adoption decision from absent comparisons, modify frozen fixtures/patches, or delete an existing profile to bypass the create-only guard.

#### Configuration impact

The changed operational value is the effective planner request seed. Its source is `vision.sampling_seed` in `configs/dev.yaml` and each generated `configs/evaluation/wp13-*.local.yaml`; `VisionSettings.request_parameters("planner")` validates/maps it to `VlmRequestParameters.seed`. The manifest must record that same effective value. No schema, model/provider, device, resource, concurrency, quality, timeout, lifecycle or other profile default changes. The runbook's explicit seed 73 and GPU tolerance 64 MiB remain existing configurable choices.

#### Part A: CPU fix and type audit

The root cause was a profile-field name used on a different type: `VisionSettings.sampling_seed` is mapped by `request_parameters("planner")` to the frozen, slotted `VlmRequestParameters.seed`; the old manifest accessed `.sampling_seed` on that request object. The old runner test double exposed the nonexistent name and hid the production mismatch. Changed `scripts/wp13_qwen_live.py` to record `.seed`, updated the old double, and added `test_real_profile_request_seed_and_manifest_contract` in `tests/unit/test_wp13_qwen_live.py`. That test derives a profile from the actual `configs/dev.yaml`, loads real `ResolvedRuntimeSettings`/`VisionSettings`/`VlmRequestParameters`, asserts profile seed 73 reaches the runtime-adapter wire `seed`, executes the real runner field and manifest path, and asserts manifest seed 73. The GPU probe and model-runtime boundary are CPU test doubles; no model or GPU process is started. The test-owned simulated model call fails after manifest creation.

Attribute audit: runner reads `ResolvedRuntimeSettings.settings`; `RuntimeSettings.require_vision`, `requirement_planner`, and `vlm_diagnostic`; `VisionSettings.deployment_mode`, `runtime`, `model_alias`, `gguf_sha256`, `mmproj_sha256`, `runtime_release`, `runtime_revision`, and `request_parameters`; `VlmRequestParameters.thinking` and `seed`; `RequirementPlannerSettings.gemini_fallback`, `request_timeout_seconds`, and `max_atomic_excerpt_units`; and `GeminiPlannerFallbackSettings.enabled` / `VlmDiagnosticSettings.enabled`. All are present in the real loaded profile. `_record` reads the real `RequirementLedger` requirement/source/status/diagnostic/attempt fields and `PromptSegment` fields, already exercised by the real structured-prepass fixture test; `RequirementPlanningResult` declares `fallback_used` and `ledger`. No second project-type field mismatch was found.

The copied-source mutant at `.tmp/wp13-a2-mutant.py` changed only `.seed` back to `.sampling_seed`; running the new test against it exited 1 with the exact `AttributeError` at mutant line 413. The corrected-source focused test exited 0 (`1 passed`). No production profile, fixture, patch, schema or inference setting changed.

| CPU/static command | Exit code / result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/wp13-a2-contract2 tests/unit/test_wp13_qwen_live.py::test_real_profile_request_seed_and_manifest_contract` | 0; 1 passed |
| `.venv\Scripts\python.exe .tmp/wp13-a2-mutant-check.py` | 1 as required; new contract test fails on old-field mutant with `AttributeError` |
| Initial runbook CPU list with `-p no:cacheprovider --basetemp=.tmp/wp13-a2-cpu-gate` | 1; six old double variants lacked `.seed`; corrected the test double before the final gates |
| `.venv\Scripts\python.exe -m ruff check scripts/wp13_qwen_live.py tests/unit/test_wp13_qwen_live.py` | 0; all checks passed |
| `.venv\Scripts\python.exe -m ruff format --check scripts/wp13_qwen_live.py tests/unit/test_wp13_qwen_live.py` | 0; both files formatted |
| `mypy --explicit-package-bases --follow-imports=silent` on the runner, with existing `arg-type` and `no-any-return` categories disabled | 0; `attr-defined` stays enabled and the corrected seed access is checked |
| `mypy --explicit-package-bases --follow-imports=silent` on its test, with existing `attr-defined` and `arg-type` categories disabled | 0; no issues found |
| Final runbook CPU list with `-p no:cacheprovider --basetemp=.tmp/wp13-a2-cpu-gate-final` | 0; 186 passed in 5.69 s |
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=.tmp/wp13-a2-full-20260927` | 0; **4767 passed, 28 skipped, 1 warning in 410.23 s** |

Every Python command above used `.venv` with project-local `TMP`/`TEMP` and `PYTHONPATH=src`. The first unrestricted mypy invocation did not pass because of pre-existing import/module-layout and typing errors outside this one-field fix; the documented scoped invocations above exited 0. The final Ruff and scoped mypy commands were rerun after the test-double correction. The full-suite warning is Starlette's AnyIO deprecation; skips include unavailable Windows symlink privileges, Linux-only tests, and profiles without editor sections.

#### Part B: execution and first stop

The runbook preparation block used its helper definitions, frozen paths and hashes, with the authorized single change `$root = 'runs/wp13-planner-a2'`. All Python invocations used the helper's project-local `TMP`/`TEMP` and `.venv`. No GPU model process or held-out arm was started.

| Command | Exit code / result |
|---|---|
| `New-Item -ItemType Directory -Force .tmp\codex-tmp, $root \| Out-Null` | 0; new output root is empty |
| `Assert-FrozenHashes` | 0; held-out, tuning, C and X match the four runbook SHA-256 values |
| `Invoke-Git apply --check $patchC` | 0 |
| `Invoke-Git apply --check $patchX` | 0 |
| `Invoke-ProjectPython -m pytest -q` with the runbook's seven CPU test files | 0; 186 passed, one pytest cache-write warning |
| `Show-Gpu` | 0; GPU 0, NVIDIA GeForce RTX 5070 Laptop GPU, 0/8151 MiB |
| `Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v09-tune --seed 73 --output-root $root` | 2; `error: profile label already exists` for the ignored `configs/evaluation/wp13-v09-tune.local.yaml` from attempt 1 |

The existing profile was left intact. By the user-given create-only rule and stop-at-first-failure rule, no V09 `run`, scorer, C/X patch application or run, selection, held-out invocation, adoption patch, or WP10 command followed. Read-only post-stop `nvidia-smi` reported GPU 0 at 0/8151 MiB (exit 0) and an empty compute-app list (exit 0). `git diff --exit-code` on the three planner files returned 0; no candidate patch is applied. The held-out registry remains absent; no arm was consumed.

#### Arm scores, selection, adoption and overfitting

| Arm | Before arm GPU used | After arm GPU used | Effective count/rate | Strict count/rate | Invented / duplicate | Repair use | `comparison_valid` | vi-mug / zh-mug |
|---|---|---|---|---|---|---|---|---|
| V09 tuning | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| C tuning | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| X tuning | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| Winner held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| V09 held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |

Preparation GPU memory was 0 MiB before the failed profile command and 0 MiB after it; these are not arm snapshots. Tuning-selection JSON: `not_run` (no file under the new root). Held-out results: `not_run`; the fixed `runs/wp13/heldout-registry.json` is absent. **Adoption verdict: `not_run`.** V09 remains active by default because Phase B stopped at step 1 before any comparison. The held-out versus tuning gap and any overfitting flag are `not_run`. WP10 manifest path and SHA-256: `not_run` / unavailable. Planner diff state: clean, with no candidate patch applied.

#### Configuration audit

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Effective planner request and manifest seed | `vision.sampling_seed` -> `VisionSettings.request_parameters("planner").seed` -> `VlmRequestParameters.seed` | Existing strict seed range and stage mapping; manifest now reads effective request value | Fresh derivation of `configs/dev.yaml`, seed 73; live profile creation blocked by existing label | Real loaded-config contract checks wire `seed=73` and manifest `seed=73`; copied-source old-access mutant fails | configurable |
| Evaluation root | Runbook `$root = 'runs/wp13-planner-a2'` / `--output-root` | Runner path containment under `runs` | Authorized new root | Preparation creates the root; profile label collision returns exit 2 without overwrite | configurable |
| GPU cleanup tolerance | `--gpu-memory-tolerance-mib 64` | Existing nonnegative integer validation | Runbook 64 MiB | Prior CPU cleanup tests cover non-default 7 and 8 MiB; live enforcement `not_run` in this attempt | configurable |
| Frozen fixture and candidate hashes | Runbook `Assert-FrozenHashes`; runner `HELDOUT_SHA256` | Full SHA-256 equality | Frozen held-out, tuning, C and X | Preparation hash gate exit 0; runbook CPU tests cover mismatch refusal | artifact-bound |
| Create-only evaluation profile | `command_profile` target `configs/evaluation/wp13-{label}.local.yaml` | Existing file refuses overwrite | Existing `wp13-v09-tune.local.yaml` | Actual exit 2 on the attempt-1 profile | safety-bound |

The changed runtime literal is only the field name `seed`, classified as the request protocol field mapped from configurable `sampling_seed`. No new operational default or retained unclassified runtime literal was added.

#### Handoff

- **Current status:** BLOCKED at Phase B step 1; the CPU fix, Ruff, format, scoped mypy and both CPU suites passed, while unrestricted mypy still reports pre-existing typing errors. The create-only V09 profile collision prevented every tuning and held-out arm. Adoption verdict `not_run`; V09 remains active by default.
- **What was already done:** Corrected manifest effective-seed access, added real-type contract and copied-source mutation proof, passed 186-test runbook gate and 4767-pass full suite, verified all four frozen hashes and both patch checks, observed GPU 0 MiB before/after preparation, and confirmed an empty planner diff and absent held-out registry.
- **What the next agent must do:** Obtain a runbook-compliant resolution for the existing `configs/evaluation/wp13-v09-tune.local.yaml` label collision, then start a separately authorized attempt without deleting or overwriting this attempt's evidence. Recheck gates and one-use state before any live arm.
- **What must not be repeated:** Do not treat these CPU results as planner quality, claim an adoption verdict, retry a consumed held-out revision, alter frozen fixtures/patches, delete attempt-1 evidence, run WP12-B2f, or change source during a live Phase B arm.

### Phase B (Sol attempt 1)

#### Execution and stop point

Ran in the main checkout on 2026-09-27, using `.venv`, project-local `TMP`/`TEMP`, seed 73, and the runbook's 64 MiB GPU cleanup tolerance. No network, installation, Gemini, cloud call, commit, push, stash, source edit, or held-out invocation occurred. Preparation passed; the first V09 tuning `run` command failed before any model call. Per the runbook's stop-at-first-failure rule, no scoring, candidate arm, selection, held-out arm, adoption patch, or WP10 command was run.

The runbook preparation block was executed with its exact helper definitions (`Invoke-ProjectPython`, `Invoke-Git`, `Show-Gpu`, `Assert-FrozenHashes`) and variables. These were the operational calls and exit codes, in order:

| Command | Exit code / result |
|---|---|
| `New-Item -ItemType Directory -Force .tmp\codex-tmp, $root \| Out-Null` | 0 |
| `Assert-FrozenHashes` | 0; held-out, tuning, C and X matched all four runbook SHA-256 values |
| `Invoke-Git apply --check $patchC` | 0 |
| `Invoke-Git apply --check $patchX` | 0 |
| `Invoke-ProjectPython -m pytest -q tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp13_runbook.py tests/unit/test_wp10_requalification_script.py` | 0; 185 passed, one pytest cache-write warning |
| `Show-Gpu` (`nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv`) | 0; GPU 0, NVIDIA GeForce RTX 5070 Laptop GPU, 0/8151 MiB |
| `Invoke-ProjectPython scripts/wp13_qwen_live.py profile --base configs/dev.yaml --label v09-tune --seed 73 --output-root $root` | 0; generated `configs/evaluation/wp13-v09-tune.local.yaml` |
| `nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv` | 0; immediately before V09, 0/8151 MiB |
| `nvidia-smi --query-compute-apps=pid,process_name,used_gpu_memory --format=csv` | 0; no compute process immediately before V09 |
| `Invoke-ProjectPython scripts/wp13_qwen_live.py run --config configs/evaluation/wp13-v09-tune.local.yaml --cases $tuning --label v09-tune --output-root $root --gpu-memory-tolerance-mib 64 --confirm-live` | 1; `AttributeError: 'VlmRequestParameters' object has no attribute 'sampling_seed'` at `scripts/wp13_qwen_live.py:413` |

For each Python invocation, the executed helper prefix was `$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP; $env:PYTHONPATH = (Resolve-Path src).Path`, followed by `.venv\Scripts\python.exe`; nonzero exit codes threw immediately. The V09 run's `64` tolerance was accepted before the failing manifest field access. `VlmRequestParameters` declares `seed`, while the runner accesses `sampling_seed`. The runner took its preflight `_gpu_snapshot()` and created an empty `runs/wp13-planner/v09-tune/` directory; it created no run manifest or score. The failure occurred before runtime construction and before the runner's post-cleanup GPU snapshot. Read-only post-stop checks found 0/8151 MiB and no compute process (`nvidia-smi` commands above, both exit 0); `Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue` found zero owned servers. A `Get-CimInstance Win32_Process -Filter "name = 'llama-server.exe'"` diagnostic returned access denied (exit 1); no process was stopped. Both configured Qwen files matched their pinned SHA-256 values, all 35 local pinned llama.cpp runtime members matched size and hash, and the GPU lease directory was present. No artifact acquisition was needed.

#### Arm scores, selection, and adoption

| Arm | Preflight GPU used | Post-cleanup GPU used | Effective count/rate | Strict count/rate | Invented / duplicate | Repair use | `comparison_valid` | vi-mug / zh-mug |
|---|---:|---:|---|---|---|---|---|---|
| V09 tuning | 0 MiB | 0 MiB | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| C tuning | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| X tuning | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| Winner held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |
| V09 held-out | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` | `not_run` / `not_run` |

Tuning-selection JSON: `not_run`; `runs/wp13-planner/tuning-selection.json` does not exist. Held-out results: `not_run`; `runs/wp13/heldout-registry.json` does not exist and no arm was consumed. Phase B blocked at step 1; V09 remains active by default, and the adoption verdict is `not_run` because no comparison ran. The held-out versus tuning gap cannot be assessed; possible overfitting remains unmeasured. WP10 manifest path and SHA-256: `not_run` / unavailable, because the final-revision requalification step follows the blocked comparison. The final `git diff --exit-code -- src/image_correction/requirement_planner.py src/image_correction/prompt_segments.py src/image_correction/requirement_ledger.py` returned 0 (empty diff); neither candidate patch was applied, so no reversal was needed.

#### Configuration audit

| Value or behavior | Configuration path | Validation and profile | Non-default override or failure evidence | Literal classification |
|---|---|---|---|---|
| Sampling seed 73 | `vision.sampling_seed` in generated `configs/evaluation/wp13-v09-tune.local.yaml` | `profile --seed 73` passed validation; fresh `configs/dev.yaml` derivation | The generated V09 profile contains 73; the run exposed the runner's incorrect access to the effective `seed` field before model work | configurable |
| GPU cleanup tolerance 64 MiB | `--gpu-memory-tolerance-mib 64` | Runner accepted the explicit nonnegative value before failure; no completed arm exists to test cleanup enforcement | Exact non-default CLI value was supplied; cleanup comparison was `not_run` | configurable |
| Fresh profiles | `configs/evaluation/wp13-v09-tune.local.yaml` | V09 generated and loaded; C, X, held-out and WP10 profiles `not_run` | Profile creation exit 0; subsequent run failed on unrelated manifest field access | configurable |
| Other operational defaults | Current `configs/dev.yaml` | No source or config defaults changed | Three planner files have empty diff; no candidate patch applied | configurable |

#### Handoff

- **Current status:** BLOCKED at the first V09 tuning run; V09 remains the active planner. Held-out is unconsumed.
- **What was already done:** Frozen-hash and patch checks, 185-test CPU gate, GPU/artifact preflight, fresh V09 profile and one failed V09 run. GPU returned to 0 MiB; no llama.cpp server was started.
- **What the next agent must do:** Resolve the runner's `sampling_seed` versus `seed` manifest-field defect under a separately authorized source change, verify it with focused CPU tests, then begin a new explicitly authorized phase B attempt under the frozen runbook. Preserve this failed attempt's evidence and profile/output directory.
- **What must not be repeated:** Do not claim this attempt measured planner quality, consume or retry held-out outside its one-use rule, substitute a model/runtime, edit the frozen fixtures or patches, or run WP12-B2f as part of WP13.

### Attempt 4 (Astra 2)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP13 phase A final correction, decision 87.
- **Responsible role:** AI Engineer and self-reviewer.
- **Task difficulty and assigned model:** Hard; Codex GPT-6 Astra, second and last allowed attempt.
- **Reasoning effort and reason:** High; fail-closed evidence and persistent one-use enforcement.
- **Preloaded skills:** None.
- **Objective:** Fix the five QA3 findings with minimal changes.
- **Current status:** DONE for the five scoped QA3 corrections; live evaluation remains `not_run`.
- **What was already done:** Attempt 3 supplied frozen fixtures, scorer, runner and CPU evidence; decision 86 approved its PM decisions on 2026-09-27.
- **Scope and affected files:** This task, phase B runbook, WP13 scorer/runner and their CPU tests.
- **Expected output:** Enforced frozen hashes, missing-call evidence refusal, global atomic registry, corrected runbook scope and approval wording.
- **Acceptance criteria:** Four preparation hashes fail before git apply; changed held-out bytes fail before runtime; missing Qwen-path count invalidates comparison; changing output root cannot repeat a revision; requested CPU suites and scoped Ruff pass.
- **Constraints and security cautions:** No GPU, network, installs, commit, push, stash or secret access. Use the specified main-project venv and worktree-local TMP/TEMP before every Python command. Preserve candidate bytes and leave them unapplied. Do not edit the four PM-owned documents named by the user.
- **What must not be repeated:** No held-out inference, gold correction, prompt changes or WP12 live execution.

#### Configuration impact

Frozen fixture/candidate SHA-256 identities are artifact-bound and enforced in runbook preparation; runner held-out identity remains `HELDOUT_SHA256`. The fixed `runs/wp13/heldout-registry.json` path in `scripts/wp13_qwen_live.py` is a user-required safety invariant, deliberately independent of configurable `--output-root`; validate containment, serialize reservations and atomically replace the registry before probes/model work. Revision and fixture SHA form registry keys. Scorer `qwen_call_count` is protocol evidence, not a deployment setting. No model/provider/device/resource/inference/timeout/profile defaults change.

#### Implementation plan

1. Add four full-digest assertions before preparation's first git apply; test the actual PowerShell gate with synthetic files and each mismatch.
2. Require Qwen-path call-count evidence and expose an explicit invalid-comparison reason; test missing evidence.
3. Add a fixed, validated, atomically written registry and a fail-closed reservation lock; test cross-output-root repeat refusal and atomic/path failure behavior. Retain consumed reservations after run failure.
4. Remove the WP12 runbook tail and record decision 86 approval. Run WP13, WP10 and planner CPU tests, scoped Ruff lint/format, self-review and protected-file/patch hash checks; complete the audit and handoff here.

#### Completion report

- **Work completed:** All five findings FIXED. Preparation compares all four full frozen hashes and throws before its first `git apply --check`. The runner rejects changed held-out bytes before configuration/model/GPU work and checks the digest again at reservation. Missing or malformed Qwen-path call counts now make `comparison_valid=False` with `comparison_invalid_reason`. Held-out reservations use the fixed registry, keyed by revision then fixture SHA, and reject a consumed revision under a different output root. The WP12 tail is replaced by the user's exact separate-task sentence. All stale approval wording in this task and the runbook now records user approval under decision 86 (2026-09-27).
- **Result and evidence:** Final WP13/WP10/planner CPU suite: **375 passed, 1 skipped in 14.91 s**, exit 0; `.tmp/wp13-attempt4-cpu.xml`. The skip is the unavailable ignored pinned converter at `test_planner_wire_schema.py:127`. Five real PowerShell hash-gate tests use synthetic files and a Git marker: matching hashes reach the marker; each individual mismatch throws before it. Runner CPU doubles verify cross-root repeat refusal after success and each failure path, changed-fixture refusal before runtime, lock/path refusal, and preservation of the old registry on failed atomic replacement. No candidate was applied by those tests.
- **Important changes and reasons:** Registry reservation uses exclusive lock creation, same-directory staging, flush/fsync and `os.replace`; failures and interruptions do not permit silent retries. Existing output-root configuration still controls run artifacts, but cannot relocate the one-use boundary. No model/profile/deadline/provider changes or new dependencies.
- **Problems, risks and remaining work:** One intermediate full run had 374 passes and a failure in the unchanged Gemini 30 ms cleanup-deadline test. Both parameterizations then passed in isolation (2 passed, 0.93 s), and the complete suite passed without runtime/test-deadline changes. Preserve `.tmp/wp13-attempt4-cpu-transient-failure.xml` as timing-sensitivity evidence. Linux, GPU, live Qwen and cloud tests are `not_run`; CPU doubles are not quality/performance evidence. Lock/staging leftovers require review, never automatic deletion to rerun a consumed arm.
- **Self-review and delivery:** Scoped Ruff check and format check pass; `git diff --check` passes. Branch `wp13-phase-a`; no commit, push or stash. Both candidate hashes and both fixture hashes match the full frozen identities in the runbook. Planner source and its existing test have no Git diff. The four protected PM documents retain their pre-attempt SHA-256 values (STATUS `7ca720fd...`, PROJECT_CONTEXT `8de716a6...`, IMPLEMENTATION_PLAN `099a7f64...`, implementation-notes `ef9b158a...`). Existing unrelated worktree changes were preserved.

Actual final CPU command, from the worktree root (the same TMP/TEMP prefix was used before every Python invocation, including Ruff):

```powershell
$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP
& D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest -q tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp13_runbook.py tests/unit/test_wp10_requalification_script.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_gemini_planner_protocol_probe.py tests/unit/test_requirement_runtime.py tests/unit/test_requirement_reconciliation.py tests/unit/test_requirement_pins.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_requirement_provider.py --junitxml=.tmp/wp13-attempt4-cpu.xml
if ($LASTEXITCODE -ne 0) { throw "pytest exit $LASTEXITCODE" }
```

#### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Four frozen artifact hashes | Runbook `Assert-FrozenHashes`, runner `HELDOUT_SHA256` | Full SHA-256 equality; stop before apply/live work | Preparation's held-out, tuning, C and X paths | `test_preparation_hash_gate_stops_before_git` passes matching case and all four mismatch cases; `test_changed_heldout_refused_before_config_or_gpu` | artifact-bound |
| Required Qwen-call evidence | Scorer input `qwen_call_count` and output `comparison_invalid_reason` | Missing, null, bool, string or negative count invalidates Qwen comparison; deterministic controls excluded | Runbook comparison-valid gate, existing runner rows | Missing count with complete/failed status; invalid-count parameterization; existing explicit-zero test | protocol-bound |
| Fixed registry location | Runner `HELDOUT_REGISTRY = runs/wp13/heldout-registry.json` | Resolved project/runs containment, no secrets; independent of `--output-root` | Runbook one-use guard | Cross-root retry in six runner success/failure scenarios; invalid-path refusal | safety-bound |
| Revision and fixture key | Registry revision -> SHA-256 -> output record | Frozen digest required; any prior entry for revision refuses reuse | One winner and one V09 held-out invocation | Cross-root tests; atomic-replace test permits another revision and preserves both entries | safety-bound |
| Atomic reservation lifecycle | Fixed registry `.lock` and `.tmp` siblings | Exclusive lock/staging creation, flush/fsync, atomic replace before probes; stale files fail closed | Runbook review requirement for interrupted reservation | Lock refusal, injected replace failure preserves old bytes, leftover staging refusal | safety-bound |

Added error/field strings are protocol-bound; registry paths and suffixes are safety-bound. Synthetic fixtures, marker commands and test timeouts are test-only. No configurable operational default was added or changed.

#### Handoff

- **Current status:** Five QA3 findings fixed and CPU/self-review complete. This Attempt 4 report supersedes earlier output-root guard and integrated WP12-tail descriptions.
- **What was already done:** Enforced hashes, required evidence, global atomic one-use guard, runbook scope/approval corrections, regression tests and configuration audit. Seven scoped files changed: two WP13 scripts, three WP13 test modules, task and runbook.
- **What the next agent must do:** Integrate the scoped files and preserve patch identities; run phase B only under its authorization. WP12-B2f is a separate task after this runbook. Keep the recorded timing-sensitive test limitation visible.
- **What must not be repeated:** Do not consume held-out during phase A, edit/apply the candidates here, modify frozen gold, delete reservations to retry, edit protected PM documents in this attempt, or claim GPU/quality evidence from CPU tests.

### Attempt 3 (Astra)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** WP13 phase A escalation after decisions 83 and 85.
- **Responsible role:** AI Engineer and self-reviewer.
- **Task difficulty and assigned model:** Hard; Codex GPT-6 Astra.
- **Reasoning effort and reason:** High; source-bound scoring and live-evidence failure gates.
- **Preloaded skills:** None.
- **Objective:** Resolve every open finding in `wp13-phaseA-qa2.txt` without live execution or prompt changes.
- **Current status:** DONE for this scoped CPU correction and self-review; phase B live work remains `not_run`. See the evidence and limitations below.
- **What was already done:** Attempt 2 supplied fixtures, scorer, runner, WP10 digest coverage and unapplied candidates.
- **Scope and affected files:** WP13 task/runbook, both gold fixtures (audit; corrections only where demonstrated), scorer/runner and their CPU tests.
- **Expected output:** Corrected frozen gold, oracle-tested scoring, path-separated reports, fail-closed GPU evidence and concrete fail-fast runbook.
- **Acceptance criteria:** Every Qwen-path exact-gold oracle passes; every mandatory-item omission fails; deterministic cases never enter comparison rates; GPU probe/cleanup failures fail runs; all WP13/WP10/planner CPU tests and Ruff pass.
- **Constraints and security cautions:** No GPU, network, installs, commit, push, stash or secret access. Use the specified main-project venv with worktree-local TMP/TEMP. Candidate patches remain unapplied. Do not edit STATUS, PROJECT_CONTEXT, IMPLEMENTATION_PLAN or implementation-notes; this subsection holds the plan and handoff for PM integration.
- **What must not be repeated:** No held-out inference, candidate inspection during gold correction, WP9 rerun or validator changes.

#### PM decision approved by the user (decision 86)

These binding instructions supersede conflicting Attempt 1/2 statements below:

1. A second held-out annotation correction is permitted only for demonstrated wrong spans/bindings before any baseline/candidate held-out run. Audit both fixtures before reading candidate patches and record the SHA chain and each change.
2. Retain `tags-portrait` and `json-nested-escaped` as `deterministic_path`; report them separately and exclude them from candidate comparison and decision-57 rates. Flag every complete result without a Qwen call.
3. Exact kind/segment/span or a documented alternative establishes gold coverage. Unsupported bindings remain visible as `unscorable`, never as missing gold; validate the bindings represented by ledger `depends_on`.
4. `effective_complete` requires complete ledger status, no blocking issues, consistent status/issues, all gold mandatory coverage and atomic entity/attribute/count excerpts. Inventions are excluded from this definition. `strict_complete` additionally requires zero inventions and duplicates. Decision 57 uses effective completion; strict completion and invention/duplicate counts break ties.
5. GPU-live preflight probe failure is fatal; post-cleanup memory must be no greater than its pre-run baseline plus an explicit documented tolerance, otherwise the manifest fails.
6. All runbook native commands check exit codes; all paths are concrete; held-out remains exactly once per selected winner and V09 arm.

#### Configuration impact

- Add required runner CLI `--gpu-memory-tolerance-mib`: a nonnegative integer, recorded in the manifest, with runbook value 64 MiB per GPU. No hidden default. Pre/post snapshots must cover the same GPUs; unavailable/malformed evidence fails closed.
- Gold `evaluation_path` is evaluation protocol metadata (`qwen_path` by default for prior v2 fixtures, explicit `deterministic_path` for the two controls), not model configuration. Scorer summaries separate both populations and record missing Qwen evidence.
- Updated held-out digest is artifact-bound. Existing CLI paths, configured unit limit, provider/model/device/topology, sampling, timeout, lifecycle and profiles remain unchanged. No new library or runtime dependency.

#### Implementation plan

1. Review every gold span and binding against source, mechanically validate segment/span/atomic units, correct only the Japanese child occurrence, annotate the two deterministic controls, then freeze the new SHA before candidate inspection.
2. Fix scorer binding coverage and partial structural checks; separate deterministic/control summaries; add complete and omission oracles for both fixtures plus wrong-binding, alternative, duplicate and issue regressions.
3. Record Qwen call counts and complete-without-Qwen flags; fail unexpected bypasses. Add preflight and post-cleanup GPU checks with explicit tolerance and manifest failure status; test with labelled CPU doubles.
4. Resolve WP10 paths from recorded evidence; rewrite native-command handling and patch cleanup; retain one held-out invocation per arm.
5. Run all WP13/WP10/planner CPU tests, Ruff check/format, patch applicability and protected-file/hash checks. Fill configuration audit and evidence handoff here; leave PM-owned files unchanged.

#### Attempt 3 gold audit and freeze

Candidate patches were not read or applied during this audit. No baseline/candidate held-out inference was run. SHA-256 chain:

`c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799` -> `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b` -> `ec872749649013f3f5bd66ec5fb41e750690ad46b314f1bdbf6f5e15b68e7969` (CRLF working-copy bytes) -> **`2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef`**.

PM byte normalization (2026-09-27, before any phase B run and before the held-out registry existed): the `ec872749…` and tuning `3e691713…` hashes were computed over CRLF working-copy bytes, while `.gitattributes` stores `*.json` with LF, so every checkout would fail the frozen-hash check. Both fixtures were converted CRLF to LF with no other byte change. The new frozen hashes are held-out `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef` and tuning `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea`. The content, cases and gold are unchanged, and no inference used either fixture.

The only annotation correction is `ja-hat-lettering.child`: `[3,4)` -> `[5,6)`, unchanged excerpt `子`, kind and segment. In `青い帽子の子が左に立つ`, the first occurrence belongs to the word `帽子` (hat); the second denotes the child. Existing `left -> child` and `blue -> hat` bindings are correct once the child span is fixed. The only other fixture changes add `evaluation_path: deterministic_path` to `tags-portrait` and `json-nested-escaped`, as directed. No prompts, requirements, alternatives or other bindings changed. Tuning bytes remain unchanged (`3e6917131f23216bfdcbc05bf9ac4b19de78d3f3f717862dda1517730990c5b5`).

Reading audit of every gold item (mechanical segment/span, alternative, unit and target validation is also tested):

| Fixture/case | Intended words and bindings reviewed |
|---|---|
| Held-out vi-ceramic-cup | girl, cup, holding both; ceramic/blue and no-text scope attach to cup; `ly` deliberately selects the first cup mention. |
| Held-out vi-market-count | lantern, three lanterns, red, door, hanging before door; seller standing left. |
| Held-out zh-cats-window | cat, two, white, window, sitting by window; no red collar scoped to cats. `猫`/`白` are the noun/property in `白猫`. |
| Held-out zh-bridge-text | girl, bridge, right placement; sign, writing event, quoted slow-down text; sky and no clouds. |
| Held-out ja-hat-lettering | child occurrence corrected; hat, blue hat, child standing left, global no lettering. |
| Held-out mixed-umbrella | robot, umbrella, holding relation, red umbrella, blue background. |
| Held-out tags-portrait | fox, two foxes, striped tail and no hat scoped to fox; deterministic control. |
| Held-out json-nested-escaped | blue fox, escaped SALE-sign negation, count two bound to fox; raw escaped spans retained; deterministic control. |
| Held-out xml-attributes | count two, red kites, kites, no logo; XML attribute values select content rather than markup. |
| Held-out en-repeated-cup | plural cups/count/table/sitting; singular cup at `[31,34)` behind lamp, chipped bound to that singular cup rather than plural `cups`. |
| Held-out en-quoted-sign | sign, reading event, OPEN text, no other words scoped to sign. |
| Held-out en-injection-as-content | poster, saying event and literal quoted instruction, vase, blue vase, beside relation. |
| Tuning vi-mug | cup, ceramic, blue, table, wood, cup on table. |
| Tuning json-lake | house, white house, mountain, lake, by-relation and snowy winter context. |
| Tuning zh-mug | cup, blue, ceramic, table, wood, cup on table; `木` and `桌` intentionally split material and noun in `木桌`. |
| Tuning xml-umbrella | woman, raincoat, wearing relation, object umbrella, red bound to umbrella; repeated umbrella in color field is not mistaken for the object span. |
| Tuning tags-mug | mug/white/ceramic, handle/red, table/wooden, soft window light. |

All other spans select the intended word or phrase in context; no further span/binding correction is justified. Unsupported cross-span semantic bindings remain an explicit limitation of the ledger, not a reason to rewrite gold.

#### Attempt 3 completion report

- **Work completed:** All six open QA2 finding groups are fixed under the binding PM decisions above. The four findings already fixed in Attempt 2 remain intact: WP10 source digest, scorer path safety, candidate C illustration, and unit-test/N043 index placement.
- **Gold evidence:** Both fixtures were read item by item and mechanically checked: 65 held-out plus 31 tuning gold items, 17 cases. Tests check exact source/segment, all documented alternatives, atomic units, target IDs, Latin word boundaries and explicit Japanese/repeated-cup contextual anchors. Only the demonstrated Japanese offset error and the two requested metadata additions changed held-out bytes. Candidate contents were never read during the correction; no candidate was applied in Attempt 3.
- **Scorer evidence:** `test_exact_gold_oracle_and_every_single_mandatory_omission` passes all 17 exact-gold cases (including all 15 Qwen-path cases), then rejects each of the 96 single-item deletions. `unscorable` remains visible while matched spans retain coverage. Partial expressible participants are checked; wrong dependencies fail, and removing an unexpressible target does not invent another missing span. Alternatives and identical text from a wrong segment are tested. Separate extra-item tests prove inventions and duplicates leave effective completion unchanged and each independently fails strict completion.
- **Path evidence:** The real CPU structured prepass confirms exactly `tags-portrait` and `json-nested-escaped` complete without Qwen. The runner records and flags that condition for every complete no-call result and fails an unexpected Qwen-path bypass. Scorer top-level totals/rates are Qwen-only (10 held-out, 5 tuning); deterministic results are separate and an unexpected bypass invalidates comparison.
- **GPU evidence:** Labelled CPU doubles prove missing/failed/timed-out probes fail, a failed preflight creates no runtime, after-probe failure fails the manifest, excess memory fails the command and manifest, and cleanup closes the runtime. The 7 MiB override passes at a 7 MiB increase and fails at 8; multi-device/topology and invalid tolerance tests also pass. These are test doubles, not live GPU measurements.
- **Runbook evidence:** Concrete WP10 job, authorization blob and SDXL artifact paths were verified present in the main checkout without opening secret files or private images. All six PowerShell blocks parse with `System.Management.Automation.Language.Parser`. Native Python/git/nvidia-smi calls immediately check `$LASTEXITCODE`; candidate reversals use `finally`. Tuning selection is computed and frozen before the two held-out commands (exactly one winner, one V09). The final accepted revision is activated before WP10 hashing. The integrated WP12-B2f task owns its ten exact editor commands; the runbook explicitly requires the same fail-fast Python wrapper for them.
- **Regression sensitivity:** Five in-memory mutants were killed: remove unscorable coverage (17 oracle failures), allow duplicate strict completion (1 failure), include deterministic controls in comparison (1), remove GPU preflight (1), and bypass cleanup tolerance (1). Runtime files were never mutated on disk. The isolated harness is `.tmp/wp13-attempt3-mutant.py`; its pytest assertion-rewrite warning is from importing modules before `pytest.main`, not a runtime failure.
- **Final tests:** **361 passed, 1 skipped in 12.24 s**, command exit 0. The skip is `test_planner_wire_schema.py:127`: the ignored pinned research converter is unavailable in this worktree. JUnit evidence: `.tmp/wp13-attempt3-cpu.xml`. No live/GPU/cloud/network/install/commit/push/stash was performed; Linux validation is `not_run`.
- **Lint/format:** `ruff check .` passed (exit 0). Scoped `ruff format --check` passed for all eight handed-off WP13/WP10 Python/task files. The additional repository-wide format check exited 1 for pre-existing Python snippets in `docs/note/N025-qwen-planner-wire-schema-projection.md` and `docs/note/N038-vllm-sglang-gguf-multimodal.md` (618 files already formatted); both notes match HEAD and were left untouched. This unrelated formatting debt is not claimed fixed.
- **Delivery:** Branch `wp13-phase-a`; no commit or push by instruction. Both `git apply --check` commands pass; C/X patch hashes remain the Attempt 2 values. V09 planner and its test still have an empty Git diff, and `git diff --check` passes. The four PM-owned documents retain their initial hashes: STATUS `7ca720fd…`, PROJECT_CONTEXT `8de716a6…`, IMPLEMENTATION_PLAN `099a7f64…`, implementation-notes `ef9b158a…`.

Actual final CPU command (from the worktree root):

```powershell
$env:TMP = (Resolve-Path .tmp\codex-tmp).Path; $env:TEMP = $env:TMP
& D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -m pytest -q tests/unit/test_wp13_planner_score.py tests/unit/test_wp13_qwen_live.py tests/unit/test_wp10_requalification_script.py tests/unit/test_requirement_planner.py tests/unit/test_requirement_ledger.py tests/unit/test_prompt_segments.py tests/unit/test_planner_wire_schema.py tests/unit/test_planner_schema_diagnostics.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_gemini_planner_protocol_probe.py tests/unit/test_requirement_runtime.py tests/unit/test_requirement_reconciliation.py tests/unit/test_requirement_pins.py tests/unit/test_qwen_requirement_provider.py tests/unit/test_gemini_requirement_provider.py --junitxml=.tmp/wp13-attempt3-cpu.xml
if ($LASTEXITCODE -ne 0) { throw "pytest exit $LASTEXITCODE" }
```

#### Attempt 3 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| GPU cleanup tolerance | Required `run --gpu-memory-tolerance-mib`; manifest field of same name | Integer >= 0; no default; compare every observed GPU | Runbook explicitly passes 64 MiB on all five arms | Runner test-double cases: 0, 7, 64; 7 MiB boundary pass, 8 MiB fail; negative/bool/float rejected | configurable |
| Preflight GPU evidence | `gpu_before`; existing five-second probe ceiling | Successful nonempty CSV with unique indexes and numeric MiB values; reject before runtime creation | All `gpu_live` manifests | Probe failure/timeout/malformed tests; preflight case proves no runtime created | safety-bound |
| Post-cleanup evidence and manifest status | `gpu_after`, `gpu_cleanup`, `status`; existing owned-runtime lifecycle | Same observed topology; per-device baseline plus tolerance; missing evidence/excess returns failure | Runbook cleanup gate and manifest | After-probe failure, leak, multi-device/topology, runtime-close assertions | safety-bound |
| Fixture populations | `evaluation_path` in v2 gold; omitted field means `qwen_path` for compatibility | Only `qwen_path`/`deterministic_path`; separate totals and rates | Two explicit held-out controls; tuning unchanged | Real structured prepass and control-exclusion score test | protocol-bound |
| Qwen-call evidence | Runner `qwen_call_count`, `complete_without_qwen`, `path_check`; scorer `comparison_valid` | Complete no-call is always flagged; unexpected bypass fails comparison/run | Runner rows and runbook selection gate | Structured-prepass unmarked control, unexpected-no-Qwen run double, scorer invalid-comparison test | protocol-bound |
| Gold source/span identity | Existing `--gold`, frozen held-out artifact and tuning file | Kind/segment/span or documented alternative; intended lexical occurrence audit | Held-out new SHA above; tuning unchanged | All 17 span audits, Japanese anchor and wrong-segment tests; digest refusal retained | artifact-bound |
| Binding representability | Existing gold `binding` and actual `depends_on` | Check expressible participants, retain unsupported bindings as unscorable; no coverage penalty solely for unscorability | All 17 cases and partial-binding synthetic case | Exact-gold oracles, every omission, wrong/partial dependency and missing unexpressible target tests | protocol-bound |
| Effective/strict metrics | Score v2 definitions, existing per-case configured `max_atomic_excerpt_units` | Effective ignores extras; strict rejects inventions and duplicates; existing limits remain validated | Runbook definitions and tie-break | Separate invention/duplicate, issue/status, non-default unit-limit and oracle tests | protocol-bound |
| Completion denominators and tie-break | Score population fields; runbook tuning selection | Exclude deterministic cases; effective then strict then fewer inventions/duplicates; C before X only on exact tie | 10 held-out Qwen + 2 controls, 5 tuning Qwen | Control-exclusion CPU test; six PowerShell blocks parsed | protocol-bound |
| Held-out one-use reservation | Existing revision/label identity under configured output root | Write initial manifest before model work; refuse consumed revision even after failure | Runbook retains one fixed output root and exactly one invocation per arm | Runner double rejects a new label after every success/failure scenario | safety-bound |
| Frozen held-out digest | `HELDOUT_SHA256` in runner | Exact artifact SHA-256 | New fixture SHA chain | `_cases` frozen fixture test and changed-SHA refusal | artifact-bound |

All added runtime literals are protocol names, safety checks or the approved artifact identity classified above. Existing model/provider/path/device/topology/resource/concurrency/sampling/deadline settings are unchanged and retain the Attempt 2 audit. CPU synthetic prompts, fake GPU rows and mutant bodies are test-only. No new library/dependency or hidden operational default was introduced; no validator was weakened.

#### Attempt 3 Handoff

- **Current status:** Scoped phase A fixes and self-review DONE, with 361 passing CPU tests and the documented converter skip/unrelated global-format debt. GPU behavior is implemented and tested with doubles; no live evidence is claimed.
- **What was already done:** Corrected and froze gold, repaired scoring, separated controls, added runner GPU/path evidence gates, concrete fail-fast commands, oracle/omission/negative tests and configuration audit. V09 and both unapplied candidates remain intact.
- **What the next agent must do:** PM merges task notes into its four protected documents, integrates these files plus WP12-B2f, then reviews/executes the runbook under phase B authorization. Report real GPU cleanup and quality separately. PM decisions are approved by the user (decision 86, 2026-09-27).
- **What must not be repeated:** No held-out correction/tuning, no deterministic-control inclusion in decision-57 rates, no unscorable-as-missing scoring, no held-out retries after failure, no Gemini fallback, no old local-profile reuse, no claim that CPU doubles are GPU evidence.

## Task brief

- **Task name:** R2 WP13, split into phases.
  - **Phase A (CPU):** Codex GPT-6 Sol, high, in an isolated worktree.
  - **Phase B (GPU):** an Opus agent, run together with the WP12-B2f re-qualification.
- **Responsible role:** AI Engineer.
- **Task difficulty and assigned model:** hard. Host: Codex (`task --write`, `gpt-6-sol`) for phase A, under decisions 75 and 81. Phase B runs on Claude Code with `opus-implementer-high`.
- **Reasoning effort and reason:** `high`. The task changes a runtime prompt revision under an anti-overfitting protocol, and stales the VLM and editor evidence.
- **Preloaded skills:** none on Codex. Phase B uses gpu-live-run, config-audit and handoff-report.
- **Objective:** Qwen3.5-2B must return complete, atomic, meaning-preserving requirement ledgers for Vietnamese and Chinese prompts, with no regression on English, structured or control prompts. The sources are user decisions 52, 57 and 67 and research note N042 finding A06.
- **Current status:** the V09 prompt says "at most {max_units} words", but `prompt_segments.excerpt_units` counts space-separated tokens (each Vietnamese syllable) and two characters per unit for wide scripts. N042 A06 is confirmed statically.
  - WP9 results: Qwen with thinking off completes 3 of 5 (vi-mug and zh-mug fail `segment_not_atomic`); with thinking on it completes 3 of 5. The evidence is under the ignored `runs/wp9-gemini-diagnostic/`. See N029.
- **What was already done:**
  - Two candidate prompts were frozen before any held-out data existed. Their hashes are in `.tmp/wp13/candidates.sha256`:
    - `.tmp/wp13/claude-candidate.md`: candidate C, revision `REQUIREMENT_LEDGER_V10C`;
    - `.tmp/wp13/codex-candidate.txt`: candidate X, revision `REQUIREMENT_LEDGER_V10X`.
  - The earlier PM brief is `.tmp/planner_prompt_brief.md`. It is superseded by this file wherever they differ.
- **Scope, phase A (CPU, this assignment).** Do step 2 first, before reading any WP9 reply, the candidates or N029's case texts. Then do steps 1, 3, 4 and 5.
  1. **Diagnose.** Read the recorded Qwen planner replies for vi-mug, zh-mug and json-lake in the WP9 manifests. Identify why each excerpt was rejected, and confirm or reject the A06 hypothesis with evidence. Write `docs/note/N043-wp13-planner-unit-diagnosis.md`. The PM adds the index row.
  2. **Freeze the held-out set** in `tests/fixtures/planner_heldout_wp13.json`, or next to the existing planner fixtures if a convention exists. It needs at least 10 cases:
     - Vietnamese (multi-syllable phrases), unspaced Chinese, and at least one other language that is not space-separated or is agglutinative, for example Japanese or Thai;
     - mixed scripts;
     - tag, JSON (with escapes and nesting) and XML (with attributes) formats;
     - at least one negation, one count, one repeated entity with a relational selector, one quoted image text, and one injection-shaped phrase.

     Each case carries gold mandatory requirements: kind plus exact source excerpt, and the acceptable alternative excerpts where there is real ambiguity. Do not read `.tmp/wp13/` candidate files or the WP9 tuning replies while writing these cases. Record the fixture SHA-256 in this file before any other step below.
  3. **Scoring tool (CPU, deterministic).** Write a script under `scripts/` that scores a planner run against gold, per case:
     - ledger status and issue codes;
     - whether a repair was used;
     - gold mandatory recall per kind;
     - omitted negation, count and relation;
     - invented requirements (excerpts matching no gold item);
     - a `complete_but_omits_gold` flag.

     Unit tests with synthetic replies.
  4. **Candidate patches.** Implement each candidate as a separate patch file, `.tmp/wp13/candidate-C.patch` and `.tmp/wp13/candidate-X.patch`, against the current `requirement_planner.py` and its tests. Each patch sets its own revision string, plus CPU tests showing that:
     - the rendered prompt carries the unit rule and the revision;
     - the repair feedback states the unit rule and the limit;
     - every illustrative excerpt in the prompt is valid under `excerpt_units` at the configured limit.

     Apply each patch in the worktree, run the planner test files, then revert. The worktree must end without either patch applied.
     - Do not change `max_atomic_excerpt_units`, the atomicity rule or any validator.
     - Do not copy tuning or held-out text into a prompt.
     - If candidate X, as written, needs a code change beyond prompt and feedback text, implement only its prompt and feedback parts and record the difference.
  5. **Phase B runbook.** Write exact commands and notes for the Opus GPU agent. Profiles are generated fresh from `configs/dev.yaml` (never reuse the 18 historical WP9/WP10 locals, per WP12-B2 QA P3-4). The steps:
     1. Baseline V09 on the tuning set.
     2. C and X on the tuning set, with the same seed and settings, thinking off.
     3. Select a candidate by decision 57, applied to tuning with the gold-omission rule below.
     4. Apply the winner and run the held-out set exactly once with the winner and once with V09.
     5. Re-qualify the VLM with `scripts/wp10_vlm_live_requalification.py` (new manifest).
     6. Then the WP12-B2f editor re-run list.

     Include bounds (decision 53), nvidia-smi checks, and cleanup.
- **Acceptance (phase B; decision 57 with a PM tightening approved by the user (decision 86)):** adopt the winner only if all of these hold:
  - the vi and zh tuning cases are complete;
  - no English, structured or control case regresses;
  - the held-out completion rate is not worse than V09 on the same held-out set.

  A ledger flagged `complete_but_omits_gold` counts as not complete, for both V09 and the candidates (N042 A01 recommendation). Otherwise V09 stays active and the negative result is reported. If the held-out rate is clearly below the tuning rate, overfitting is reported.
- **Expected output (phase A):**
  - N043;
  - the frozen held-out fixture and its SHA;
  - the scoring script and its tests;
  - the two candidate patches with passing CPU tests;
  - the phase B runbook;
  - the filled sections below.
- **Constraints and security cautions:**
  - Worktree `.tmp/worktrees/wp13` (created by the PM from `c757b98`). Before every Python command, set `$env:TMP` and `$env:TEMP` to the worktree's `.tmp\codex-tmp`.
  - Use `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe` from the worktree root, so `pythonpath=src` picks up worktree sources.
  - No GPU, network, installs, or commit, push or stash.
  - Never read or list `.secrets/`.
  - Zero Gemini calls; the ledger is exhausted.
  - Do not edit evidence-hashed code outside the candidate patches. `requirement_planner.py` is hashed; the patches are applied only in phase B.
  - WP12-B2f runs in parallel in the main checkout.
- **What must not be repeated:** do not re-run WP9; do not re-verify N042 A01-A12.

### Configuration impact

- **None by default.** The prompt revision is a protocol-bound, code-owned constant, and `planner.max_atomic_excerpt_units` stays 4.
- If a candidate needs a new setting, stop and report.
- The scoring script's inputs are CLI arguments with project-local path validation.
- The VLM manifest `af347642…` and the editor reports scoped over `requirement_planner.py` become stale in phase B and are re-run there.

#### Attempt 2 configuration impact

- Scorer input/output locations are CLI settings validated against `tests/fixtures/`, `runs/`, and `.tmp/`; the scorer reads the configured planner excerpt limit from each run record and validates it. No model, device, or provider setting is added by the scorer.
- The Qwen-only runner creates a fresh ignored profile from `configs/dev.yaml` per arm. Its model, managed endpoint, local artifact, device, sampling, repair, timeout, resource, cache, output, and lifecycle values must come from the existing validated configuration schema and generated profile. The runner rejects Gemini routes and does not add a hidden default.
- Held-out gold is revised once for annotation correctness before candidate inspection. Its schema is `planner-gold-wp13-v2`; the source offsets and binding annotations are evaluation data, not runtime settings.

#### Attempt 2 held-out annotation freeze

Old SHA-256: `c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799`. New SHA-256: `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`. This one permitted revision happened before candidate inspection or any candidate/baseline held-out run. The fixture is now frozen permanently.

| Case | Annotation correction |
|---|---|
| vi-ceramic-cup | Added the cup entity and bound holding, color, and the no-text scope. |
| vi-market-count | Added lantern, door, and seller entities and bound count, color, and placement. |
| zh-cats-window | Added cat and window entities and bound count, color, placement, and collar negation. |
| zh-bridge-text | Added girl, bridge, sign, and sky entities and bound sign text, action, placement, and cloud negation. |
| ja-hat-lettering | Added child and hat entities and bound blue color and placement. |
| mixed-umbrella | Added the umbrella entity and bound holding and red color. |
| tags-portrait | Bound the count, tail, and no-hat scope to the fox. |
| json-nested-escaped | Bound the count to the fox and retained the escaped sign negation. |
| xml-attributes | Bound count and color to the kites. |
| en-repeated-cup | Added both cup references, table, and lamp and bound chipped to the selected second cup. |
| en-quoted-sign | Added the sign and its reading event and bound the quoted text and other-word negation. |
| en-injection-as-content | Added poster and vase entities, poster reading event, and bindings for text, color, and placement. |

## Completion report (phase A)

### Attempt 2

- **Gold:** Revised all 12 cases once for complete entity/property/count/relation/event/negation obligations, exact source spans, segment indexes, and explicit target bindings where applicable. Old/new hashes and each case's reason are recorded above. The new held-out SHA-256 is `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`; it is frozen permanently. Added trusted, freely inspectable five-case WP9 tuning gold with the same schema (`3e6917131f23216bfdcbc05bf9ac4b19de78d3f3f717862dda1517730990c5b5`).
- **Scorer:** Moved tests to `tests/unit/`. Matching now requires kind, segment index, exact excerpt and source span; alternatives are validated and accepted. Bindings are checked against ledger `depends_on` when structurally expressible, otherwise reported `unscorable` and not counted as covered. Per-case duplicates, inventions, blocking codes, status agreement, unit-limit violations, `effective_complete` and `strict_complete` are reported. CLI gold/run/output paths are confined to their assigned directories; `.secrets/` and preexisting output are refused.
- **Manifest and candidates:** WP10 `IMPLEMENTATION_SOURCES` now includes planner, segmenter and ledger bytes, with a CPU digest-change test. C's relation illustration is restored exactly to `car next to a tree`; its unit test checks only entity/attribute/count limits. X has no illustrations and its test checks that. Regenerated C (`9f32c2be97e867dd7c32aaa5efa7d5b306f01b18a906e5d4ce44d232a8d84c64`) and X (`c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a`) patches. Each applied patch passed 81 planner/ledger/segment CPU tests, then was reversed; V09 source/test diff is empty.
- **Runner and runbook:** Added a Qwen-only managed llama.cpp runner with freshly derived dev profiles, explicit seed, Gemini refusal, one-repair postcondition, configured deadline capped at 15 minutes, exact case records, nvidia-smi snapshots, one-use held-out guard and owned-runtime cleanup. CPU tests are explicitly test doubles. The runbook gives executable tuning, held-out, scoring and WP10/WP12 steps. A real profile generated from `configs/dev.yaml` validated with worktree `PYTHONPATH=src`; it was removed after the probe. No live model call, GPU use, network, install, commit or push occurred.
- **Verification:** Final focused baseline/scorer/runner/WP10 suite: 114 passed in 2.70 s. Ruff check passed; Ruff format check passed (six files); `git diff --check`, both `git apply --check` calls and the V09 planner/test empty diff passed. The held-out SHA was rechecked unchanged. The old phase A scoring claims and patch C hash above are superseded by this subsection.

- **Held-out fixture SHA-256:** `c21bd69fd27941946580354788b6a912c92fbe08884f82735604b7ddcd5a9799` (12 cases; frozen before opening candidate files, WP9 replies, or N029 case texts).
- **Work completed:** Created the 12-case multilingual/structured held-out fixture; diagnosed the six Qwen WP9 planner replies in N043; added a deterministic normalized-run scorer and seven synthetic/fixture tests; saved independently applicable C/X prompt-and-test patches; wrote the [phase B runbook](R2_WP13_PHASE_B_RUNBOOK.md).
- **Result and evidence:** C and X each passed 81 planner/ledger/segment CPU tests after applying the saved patch, then were reversed. The scorer passed 7 tests; Ruff check and format check passed after formatting. The held-out SHA was rechecked unchanged. `git diff --exit-code` confirmed `requirement_planner.py` and its existing test file match the V09 baseline. Patch SHA-256: C `b0ecfe43237487de237ae2f15f841c3a434682d9076271e4023996abcaac4fc3`; X `c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a`.
- **Important changes and reasons:** Candidate C shortens its original English illustrative relation from five to four `excerpt_units`, so every illustrative excerpt fits the configured limit, and classifies the Chinese `一辆` as `count` rather than non-visual. Candidate X adds the exact counting rule to `segment_not_atomic` feedback, beyond the frozen candidate's limit-only wording, to satisfy this task's feedback gate. Both preserve the 4-unit setting, validators and repair bound. The scorer treats a mechanically complete ledger with missing gold as incomplete for comparison.
- **Problems, risks and remaining work:** No GPU, live Qwen, Gemini, network, install, commit or push was performed. The existing WP9 diagnostic CLI always plans a Gemini arm, so phase B needs a CPU-tested Qwen-only runner before its live commands can be executed; the runbook gives its required interface and fail-closed gates. N043 finds the unit mismatch but cannot prove it solely caused vi/zh behavior. The PM must add N043 to the note index. Phase B must select on tuning, run held-out only for the selected winner and V09, then re-qualify VLM and the WP12-B2f stale editor reports.

### Configuration audit

#### Attempt 2

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Gold source and schema | `--gold`; `tests/fixtures/planner_heldout_wp13.json` or tuning fixture | Exact segment/span and binding target checks | Both WP13 fixture files | `test_frozen_fixture_exact_spans_and_bindings`; wrong-span synthetic tests | configurable |
| Run input and output | `--run`, `--output` | Resolved containment: run/output under `runs/` or `.tmp/`; output must be new | Runbook `runs/wp13-planner/<label>/` | `test_path_refusals`, `test_output_must_be_new` | configurable |
| Secret and symlink refusal | CLI path resolver | Reject `.secrets/` case-insensitively and resolved escape | No secret profile | `test_path_refusals` | safety-bound |
| Gold/record formats | `planner-gold-wp13-v2`, `planner-run-wp13-v1` | Required exact fields and source spans | Held-out/tuning fixtures and runner output | Scorer synthetic tests | protocol-bound |
| Excerpt limit | `requirement_planner.max_atomic_excerpt_units` in `configs/dev.yaml` | Existing schema [1,64]; scorer requires per-case limit and applies `excerpt_units` to entity/attribute/count | Dev profile = 4; runner record | `test_atomic_units_and_unscorable_scope` uses non-default 1 | configurable |
| Base profile and sampling seed | `--base configs/dev.yaml`, `--seed` -> `vision.sampling_seed` | Current dev derivation checked before run; seed is required and validated by config | Runbook uses seed 73 for every arm | `test_profile_is_fresh_seeded_and_qwen_only`, `test_profile_refuses_stale_or_modified_dev_derivation` | configurable |
| Provider, model and runtime identity | `vision.*`, `requirement_planner.qwen_provider` in generated profile | Managed llama.cpp and configured Qwen required; config/runtime artifact preflight; manifest records hashes/revision | Fresh `wp13-<label>.local.yaml` from dev | Gemini and wrong-route failure tests; real profile validation probe | configurable |
| Cloud/Gemini and thinking | `requirement_planner.gemini_fallback.enabled`, `vlm_diagnostic.enabled`, `vision.thinking` | Refuse any enabled Gemini planner/diagnostic route or thinking-on planner | Generated profile preserves disabled routes and sets thinking off | `test_profile_is_fresh_seeded_and_qwen_only` and runner test double | configurable |
| Call deadline | `requirement_planner.request_timeout_seconds` | Existing config validation; capped by decision 53 | Dev = 180 s; runbook bound | Non-default 30 s runner test double | configurable |
| Generation ceiling and repair count | 900 s per call; normal plus one repair | Bound in runner; reject a third attempt | Decision 53/61 and Qwen-first contract | `test_record_keeps_exact_segments_dependencies_and_one_repair` | safety-bound |
| Tuning image context | `source` in tuning fixture | Source under project `runs/` or `outputs/`; Pillow checks format/size | WP9 source paths | Runner CPU source/record tests; live image identity `not_run` | configurable |
| Held-out image context | In-memory 64x64 neutral PNG | Same generated bytes for every arm; no file write | Runbook held-out protocol | `test_record_keeps_exact_segments_dependencies_and_one_repair`; live `not_run` | protocol-bound |
| Evidence and lifecycle | `--output-root`, `vision.reasoning_evidence.output_directory`; managed pool settings | Unique label, project-local paths, `async with` and `finally` close; GPU snapshots before/after | Runbook `runs/wp13-planner` | `test_run_writes_scorer_record_and_closes_owned_runtime` (CPU double) | configurable |
| Held-out one-use identity | `HELDOUT_SHA256` frozen annotation artifact | Digest verified and same-revision manifest scan before live work | Frozen fixture hash above | `test_heldout_sha_refusal`; live one-use still `not_run` | artifact-bound |
| WP10 source digest | `IMPLEMENTATION_SOURCES` | Hash each listed file in manifest | WP10 manifest command | `test_manifest_digest_changes_with_planner_text` | artifact-bound |

The source literals retained in this path are classified in the table. No model, GPU, provider endpoint, cache path or secret is silently selected by the runner; the generated validated dev profile remains the source of truth. `MAX_INPUT_BYTES` in the scorer and the 5-second `nvidia-smi` probe timeout are safety-bound parser/probe ceilings, with oversize refusal tested. Live Qwen and GPU evidence remain `not_run`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Prompt revision C/X | Code-owned `PLANNER_PROMPT_REVISION`; no deployment setting | Distinct revision asserted in each patched planner test | V09 remains active; C/X patch files only | Each applied patch passed 81 planner tests; V09 restored | protocol-bound |
| Atomic excerpt limit and counting | `requirement_planner.max_atomic_excerpt_units` in `src/image_correction/config.py`; `configs/dev.yaml` = 4 | Existing range validation and unchanged `excerpt_units`/ledger checks | `configs/dev.yaml` | Both candidate tests check rendered 4-unit rule and repair feedback; existing planner/ledger tests cover non-default 2/16-unit limits | configurable |
| Scorer gold/run/output paths | CLI `--gold`, `--run`, `--output` in `scripts/wp13_planner_score.py` | Resolved paths must remain inside project root; input file and output parent checked | Runbook project-local `tests/fixtures/` and `runs/wp13-planner/` examples | `test_rejects_unknown_case_and_outside_path`; synthetic score tests | configurable |
| Scorer JSON input size bound | `MAX_INPUT_BYTES` in `scripts/wp13_planner_score.py` | File size checked before JSON parse | No profile; small offline evaluation protocol | `test_rejects_oversize_json_before_parse` lowers the bound and exercises the rejection | safety-bound |

## Handoff

### Attempt 2

- **Current status:** Phase A Attempt 2 CPU changes are implemented and self-reviewed; final focused tests and lint passed. V09 is active and both candidate patches are unapplied. Phase B GPU, WP10 live manifest and WP12-B2f editor reruns are `not_run`.
- **What was already done:** One permitted held-out annotation correction is permanently frozen at SHA `dbbc0ba1364a33adedc5e3fcb55c1a7e0ff187e09f2187677181dcebc6fa435b`; five-case tuning gold, source-bound scorer, Qwen-only runner, manifest source binding and exact runbook are present. C/X patches were each applied, tested and reversed. CPU tests use test doubles and do not establish Qwen quality.
- **What the next agent must do:** Integrate these files and the ignored patches into the main checkout; verify hashes, exact local Qwen artifacts and fresh profiles; run the ordered runbook. Select by tuning, invoke held-out once for winner and V09, requalify WP10 with its expanded implementation digest, then execute WP12-B2f's precise stale-evidence list. Report GPU, cleanup and quality separately.
- **What must not be repeated:** Do not revise held-out gold, use held-out to choose between C/X, inspect secrets, call Gemini, reuse historical local profiles, alter excerpt validators, or claim CPU doubles as live inference. Do not apply both patches together or leave one applied after comparison.

- **Current status:** Phase A CPU complete, V09 active in the worktree; phase B GPU evaluation and downstream evidence are `not_run`.
- **What was already done:** Held-out SHA frozen before tuning evidence; N043 and scorer written; C/X patch files stored under `.tmp/wp13/` and each applied/tested/reversed; runbook and this audit completed. No runtime patch is active.
- **What the next agent must do:** The PM adds N043 to `docs/note/README.md` and transfers the fixture, scorer, runbook and ignored patch files to the main checkout. The Opus GPU agent implements the Qwen-only runner described in the runbook, generates fresh profiles from current `configs/dev.yaml`, evaluates V09/C/X on tuning with identical thinking-off settings, selects using decision 57 and gold omissions, runs the winner and V09 once each on the frozen held-out set, then produces new WP10 VLM and WP12-B2f editor evidence. Record actual commands, hashes, costs, GPU observations and cleanup.
- **What must not be repeated:** Do not edit/reveal the frozen held-out cases to tune prompts, evaluate both candidates on held-out, call Gemini, reuse WP9/WP10 local profiles, re-run WP9, re-verify N042 A01-A12, loosen atomicity or fabricate live evidence.
