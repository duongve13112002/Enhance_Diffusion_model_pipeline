# R3_V20_ENH: V20 planner sentence + Haiku check of the 2B prompt rewrite (decision 547)

R-IDs: R-261, R-259. Decisions 547 (user "2. Theo đề xuất của bạn nha" = 1A + 2A), 412, 525, 537, 540, 365.
Scout evidence: `.tmp/scout-enh-e2e027/report.md` in the ROOT checkout (read it first).

## User intent (verbatim options the user accepted)
- 1A: "làm V20 + test, rồi test lại e2e-027 bằng tối đa 2 lượt Haiku (cửa sổ riêng)".
- 2A: "khi 2B không kiểm tra được bản viết lại thì dùng Haiku kiểm tra (1 lượt/job, bật bằng config, tính vào ngân sách của run đó)".

## Scope
1. V20: one sentence in `prompts/vlm/requirement-planner.md` so a count, event or relation about a quoted identity text (e.g. `"BAKERY"`) never binds to the identity item (no `depends_on` to a non-entity); prompt revision, sha and headroom pins updated as the prompt-revision procedure requires. Plus record `schema_error_codes` on the Claude planner path (`claude_client.py:925-935`, `PlannerProviderError`) like the local path (`requirement_planner.py:1889-1930`), so the code is evidence, not reasoning. Tests: binding-kind payload test, Claude-client error-code test, prompt pin test.
2. 2A: when the 2B enhancer's candidate ledger is untrusted (`prompt_enhancement.py:404-412`, `ledger_additive_mismatch` / `candidate_ledger_untrusted`), a config-enabled check routes the candidate-ledger call through the configured Claude escalation client (already supported at `prompt_enhancement.py:1583-1592`), at most 1 call per job, counted in the run's own Claude budget/ledger; off in every committed profile unless the PM/user enables it per run (profile value, refusal test for missing/invalid). Fail closed: an unverifiable rewrite still falls back exactly as today.
3. The e2e-027 retest itself (<= 2 Haiku calls, own window) is NOT in this task: deliver the window overlay/manifest + exact command; the PM runs it after merge.

## Out of scope
FLUX IMPLEMENTATION_FILES (`flux2_private_http.py:157-528` list): touching one needs a FLUX requal; stop and report instead. No paid call, GPU or network.

## Step 0 (decision 336; no code edited yet)

Header: Goal = scope 1+2 above. Done check = the test sets in the brief pass once via test_slot (`-n 2`), Ruff/mypy clean on changed files, 3-8 mutants killed, audit rows filled. Trivial: no. Run limit: no GPU, network, paid call, Git write, `.secrets/`.
Research: reused the scout report; code read at `prompt_enhancement.py:404-412,1478-1605,1301-1341`, `claude_escalation.py:262-322`, `claude_client.py:925-935`, `requirement_planner.py:294-326,1225-1256`, `test_planner_wf_fix.py:1008-1051`. No external API is new (the Claude client path already exists).

### Unknowns and failure modes
1. FLUX scope: `flux2_private_http.py:157-533` `IMPLEMENTATION_FILES` lists `config.py`, `prompt_enhancement.py`, `requirement_planner.py`, `claude_client.py`, `claude_escalation.py`, `claude_settings.py`. Every source file the brief makes me change is in it (the V20 sentence lives in `_PLANNER_SYSTEM_TEXT` in `requirement_planner.py`). Only `prompts/vlm/requirement-planner.md`, the profiles and tests are outside.
2. Prompt headroom is 25 bytes (`V19_SYSTEM_BYTES 3705`, `V19_HEADROOM_BYTES 25`, 15 profiles, `test_planner_wf_fix.py:1011`). A V20 sentence is about 100-150 bytes, so it only fits by condensing existing wording (the V18 precedent) or by raising `context_size` in profiles.
3. `ClaudeEnhancementClient` needs a `ClaudeFallbackTrigger` (`per_request` or `failure_rate_window`); neither describes a ledger recheck, and a new label touches the CR6 pairing table and the call ledger.
4. `enhance()` drops the Claude route when references were sent (`prompt_enhancement.py:1150`); the ledger call carries no images, so 2A must not inherit that drop (gen4 sent 1 reference).
5. The Claude planner failure is `RESPONSE_FAILURE` with only a digest; the reply text is not stored, so `schema_error_codes` come from the validator error, never from content.
6. Risk: the role switch `claude.escalation.roles.prompt_enhancement` also enables Claude REWRITES (per_request / failure window) once on; 2A must not turn that on silently.

### Questions (ranked, with proposed answer)
1. FLUX: all changed source files are FLUX-hashed, so this task means a FLUX requal (the brief says stop and report). Proposed: proceed anyway; the PM owns the requal (V18/V19 already changed `requirement_planner.py`). Or stop here.
2. V20 space: proposed condense `_PLANNER_SYSTEM_TEXT` wording so net growth is at most 24 bytes, no profile change; update the byte/headroom pins to V20 values; keep the merged-contract strings byte-exact.
3. Trigger label for the 2A call: proposed reuse `per_request` (admitted for `prompt_enhancement` in `escalation_label_admitted`) and record `lineage["claude_ledger_recheck"]` with the reason, so no ledger schema change. Alternative: a new label (larger change).
4. Switch: proposed `generation.enhancement.claude_ledger_recheck` (`StrictBool`, required, no default, `false` in every committed profile). True is refused at load unless `claude.enabled`, `policy.allow_cloud` and `claude.escalation.roles.prompt_enhancement.enabled` are all on, and the rewrite stays local (the role switch is then only the budget gate; I add a guard so the Claude rewrite does not run under this switch alone). The 1 call per job is structural (`ENHANCER_LEDGER_CALLS`, protocol-bound, one candidate-ledger call per job); the budget is the existing Claude role/job cap and ledger window.
5. Scope: proposed non-merged enhancer path only (merged `structured_only` keeps its fallback), and the e2e-027 retest deliverable as an example overlay plus manifest under `configs/evaluation/` with the exact command in this file, modelled on `planner-effort-ab-20261030.json`.

### Plan (finish line = the done check; two task-file lines per step)
1. Prompt: V20 sentence (a count, event or relation about a quoted identity text binds to no entity: omit `depends_on`) in `_PLANNER_SYSTEM_TEXT` and `prompts/vlm/requirement-planner.md`; revision `REQUIREMENT_LEDGER_V20`; update pins in `test_planner_wf_fix`, `test_clarification_contract`, `test_planner_contract_v3`, `test_planner_v7_interactions`, `test_requirement_planner`, contract and prompt READMEs. Tests: prompt pin + headroom, binding-kind payload test (`test_planner_binding.py`: count/event/relation depending on identity gives `binding_target_kind`).
2. Claude `schema_error_codes`: `PlannerProviderError` carries fixed-enum codes from the validator error at `claude_client.py:925-935`; the chain records them in `PlannerAttemptEvidence` like `requirement_planner.py:1229-1252`. Test: Claude-client error-code test with an identity-bound reply.
3. 2A: config field + load refusals; in `_calls`/`_candidate_ledger`, on `candidate_ledger_untrusted` (and only that reason) one Claude ledger call through `ClaudeEnhancementClient`; any Claude failure keeps today's fallback and cap. Tests in `test_prompt_enhancement_modes.py` / `test_generation_enhancement.py` (accept, Claude refusal, budget exhaustion, off = no call, references sent).
4. Profiles/docs/config sweep, then the e2e-027 overlay/manifest; test sets once, Ruff+mypy once, mutants, audit.

## PM go (all five proposed answers accepted) and notes
FLUX: proceed; list every FLUX-hashed file changed (below). Condense without dropping a rule (list below). `per_request` label only with `lineage["claude_ledger_recheck"]` plus a test. Guard test: Claude REWRITE never runs under the switch alone. Also record codes on the merged-VLM Claude path if it shares the gap.

## Steps (progress log; two lines per step)
1. DONE (not yet tested) V20 prompt. `_PLANNER_SYSTEM_TEXT` 3705 -> 3726 bytes (+21, headroom 4 on every profile); revision `REQUIREMENT_LEDGER_V20`; md and pins edited (`test_planner_wf_fix` bytes 3726/headroom 4 + new sentences list, `test_clarification_contract`, `test_planner_contract_v3`, `test_requirement_planner`, `test_planner_v7_interactions`); new tests in `test_planner_binding.py` (identity-bound count/event/relation gives `binding_target_kind`; V20 shape validates).
   Condensed lines (each rule kept): (a) "(one of its allowed values), the change repairing its excerpt would make, chosen from the prompt's own words" -> "(an allowed value), the change its excerpt asks for, from the prompt's own words" (same: value from the enum, the change the excerpt asks for, read from the prompt's words); (b) "describes absence" -> "means absence" (same rule: a negative item is by default absence); (c) "taken away or swapped" -> "removed or swapped" (same); (d) "(one text each)" -> "one text per item" (same); (e) "plain absence never gets the text tag" -> "...never gets that tag" (same); (f) "consecutive short excerpts" -> "consecutive excerpts" (the short limit stays in the Coverage sentence: at most {max_units} words); (g) "would help" -> "helps" (same). Added: "A count, event or relation about quoted identity text has no entity: omit depends_on."
2. DONE (not yet tested) Claude/merged codes. `planner_schema_diagnostics.classify_planner_validation_error` (shared with the local classifier) + `schema_evidence_fields`; `PlannerProviderError(schema_classification=...)` (only RESPONSE_FAILURE with a digest); `claude_client.py` `except ValidationError` keeps the labels for role `planner` (outcome unchanged, so routing/repair do not change); chain `except PlannerProviderError` records them; `PlannerAttemptEvidence` validator accepts the labels on a received RESPONSE_FAILURE. Merged-VLM Claude path DID share the gap (`MergedReplyError("plan_invalid")` -> `SCHEMA_FAILURE` with empty codes): `MergedReplyError.schema_classification` + `merged_vlm_service._accept` record them.
3. DONE 2A. `config.py` field `GenerationEnhancementSettings.claude_ledger_recheck` (required `StrictBool`) + load refusals in `_validate_generation_enhancement`; `false` in the 6 committed profiles. `prompt_enhancement.py`: recheck slot in `_calls` (filled by `_judge_candidate` on `candidate_ledger_untrusted`), `_claude_recheck` after `_local` released the lease, Claude rewrite escalation suppressed while the switch is on, `LEDGER_RECHECK_STAGE`, lineage `claude_ledger_recheck`. Tests: new `tests/unit/test_claude_ledger_recheck.py` (18 tests, pass).
4. DONE tests for step 2 (`test_claude_client.py` codes + ctor guard, `test_requirement_planner.py` chain evidence, `test_merged_vlm_plan_authority.py` merged codes), docs (contracts, prompts, configs/README, docs/generation-pipeline), e2e-027 retest deliverable (below). Ruff check + format clean, `mypy` (CI scope `src/image_correction`) "Success: no issues found in 451 source files". Full test set (once): 579 files = every test touching `configs/` or importing a changed module (`.tmp/t-v20-enh/files.txt`): 43 failed, 39292 passed, 4 collection errors.
5. DONE digest pins. The new required key moved the resolved-profile digests (precedent: every added required key re-pins with a comment). Re-pinned with the key as the only cause: `test_object_fit_config`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` (MERGED_DIGESTS only; the PRE_UNTRUSTED table is unchanged because the test now deletes the key before comparing), `test_call_limit_null` (both 9-stack tables), `test_attest_listing_paths` (the claude-escalation reversal pin). Re-run after the edit: those suites + `test_auto_reference_a9` 291 passed, `test_call_limit_null` + `test_attest_listing_paths` + `test_planner_schema_diagnostics` + `test_claude_ledger_recheck` all pass.
   Remaining failures, all environment, not from this change: `test_b3_cluster_smoke` (3), `test_auto_reference_revocation` (1), `test_r3_precision` (2) spawn the project `.venv` python, which imports `image_correction` from the canonical checkout (editable install `__editable__.image_correction_pipeline-0.1.0.pth`; checked: `image_correction.__file__` is under the canonical `src`), not this worktree's code, while the profile they load is the worktree's (a likely cause: the old schema refusing the new key; not isolated). The PM's Ubuntu CI is the canonical run; 4 collection errors from `tests/fixtures/precision_*_probe.py` (not tests; `PYTHONPATH` KeyError when collected). Baseline was not re-run.

6. DONE checks. Ruff `check` "All checks passed!" and `format --check` "26 files already formatted" on the 26 changed `.py` files (re-run on the 3 test files edited afterwards: clean); mypy once on `src/image_correction`: "Success: no issues found in 451 source files". `test_claude_ledger_recheck.py` 20 passed.
   Mutants (scratch copy `.tmp/t-v20-enh/mut/`, focused tests, `-n 2`; 10 run): M1 rewrite guard removed KILLED; M2 recheck status flipped KILLED; **M3 local refusal not restored SURVIVED -> added `test_a_failed_recheck_restores_the_local_attempts_lineage_fields` (composer raising after the Claude digest is recorded), re-run KILLED**; M4 stale `rejection_class` kept KILLED; M5 Claude role not required at load KILLED; M6 planner-only classification inverted KILLED; M7 ctor guard (digest) dropped KILLED; M8 evidence digest condition dropped KILLED; M9 merged codes not recorded KILLED; M10 V20 sentence removed (first attempt NOT APPLIED, the sentence spans two source lines; re-targeted) KILLED by `test_planner_wf_fix`. No survivor left.

### Research evidence

| Question | Primary source | Finding | Status |
|---|---|---|---|
| Where does a Claude planner schema miss surface, and why were the codes empty? | `claude_client.py`, `requirement_planner.py` chain, `merged_vlm_service._accept` (code inspection); demo-2 rerun evidence cited in the PM go | The reply is validated by the project's own Pydantic models; the Claude path ended in the `ValueError` branch as `RESPONSE_FAILURE` and the merged path as `MergedReplyError("plan_invalid")`, neither carrying the classifier labels that the local planner client records | code inspection; the new CPU-double tests pin the fixed behaviour (the pre-fix failure was not re-run) |
| Does the V20 sentence change live model behaviour? | none yet | untested live | `not_run` (the e2e-027 retest, below) |

### Not run

- e2e-027 live retest (2 Haiku calls): delivered, not run (scope 3; the PM runs it after merge with the user's per-run go, decision 365).
- Live effect of the V20 sentence and of the 2A recheck: no GPU, no paid call here; CPU doubles only (the Claude client and the local lease are labelled doubles).
- FLUX requal (the PM owns it); Windows+Ubuntu CI dispatch.
- The 6 environment-failing tests and 4 fixture collection errors above; baseline not re-run.

### Handoff

- **Current status:** implementation, tests, docs, pins, Ruff, mypy, mutants done; ready for review and integration; no Git writes made.
- **What was already done:** V20 prompt + revision/pins; Claude and merged-VLM schema codes; `claude_ledger_recheck` switch (off in 6 profiles, refusals, lineage, rewrite guard); digest-pin updates with a decision-547 comment; retest manifest, overlay, `--design v20-e2e027`; docs.
- **What the next agent must do:** commit; run Ubuntu CI; the PM re-qualifies the FLUX-hashed files; after the user's go run the retest command above and read the two cells; decide whether to enable the switch in a live profile (it is off everywhere).
- **What must not be repeated:** the full 579-file test run, the Ruff/mypy pass and the mutant run on these bytes; do not hand-edit the digest pins again (the key is the only cause); do not run the retest without the go.

### Configuration audit (row by row)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Claude ledger recheck on/off | `generation_pipeline.enhancement.claude_ledger_recheck` | required `StrictBool` (`require_explicit_profile`); true refused unless mode runs the check, `claude.enabled`, `policy.allow_cloud`, role `prompt_enhancement` | `false` in `dev`, `linux-h200`, `qwen-image-2-1.example`, `external-sglang-qwen-image-2-1.example`, `evaluation/r3-gen-8gb(.correction).example` | override: `test_claude_ledger_recheck.py::test_the_switch_is_a_boolean_and_needs_claude_cloud_and_the_role` (true loads with the Claude overlay) and the enhancer tests (true gives one Claude ledger call); refusals: `test_every_enhancement_setting_is_required[claude_ledger_recheck]`, non-bool (`"yes"`, `1`), true with the role off, no Claude block, `allow_cloud` false, `caller_supplied` mode; committed profiles pinned off by `test_every_committed_profile_keeps_the_recheck_switch_off` | configurable |
| Claude model/provider of the recheck | existing `claude.escalation.model_id` / `approved_model_ids` (unchanged; `ClaudeEnhancementClient` identity) | existing | `overlays/claude-escalation.example.yaml` | existing tests; recheck lineage records provider/model (`test_an_untrusted_local_ledger_is_rechecked_once...`) | configurable (existing) |
| Calls per job and budget of the recheck | existing `claude.escalation.budget.*` (job, day, key, USD), shared with the role; one recheck call per job is structural (`ENHANCER_LEDGER_CALLS`) | existing | overlay | `test_an_exhausted_claude_budget_makes_no_call_and_keeps_the_refusal` (cap spent: no call, refusal kept); the one call counted: `successful_24h == 1` | cap: configurable (existing); one call: protocol-bound |
| Deadline of the recheck | existing `vlm.enhancement.timeout_seconds` (own window `now + timeout_seconds`; the static budget already reserves one Claude window) | existing `validate_generation_enhancement_budget` | profiles | `test_a_claude_call_past_the_enhancer_window_keeps_the_refusal` (0.4 s window); the load budget check is unchanged | configurable (existing) |
| Which untrusted ledgers are rechecked | code: only `candidate_ledger_untrusted` (closed reason) | n/a | n/a | rejected/failed/merged tests | protocol-bound (`LEDGER_UNTRUSTED`) |
| Recheck stage name (call-id domain) | `LEDGER_RECHECK_STAGE` | n/a | n/a | `test_the_claude_ledger_call_uses_its_own_stage_and_carries_no_image` | protocol-bound |
| Planner V20 sentence and revision | `_PLANNER_SYSTEM_TEXT`, `PLANNER_PROMPT_REVISION` (prompt text is the artifact; slot size from `vision.context_size` / `max_atomic_excerpt_units` unchanged) | headroom pin on 15 profiles | `prompts/vlm/requirement-planner.md` | `test_planner_wf_fix.py` (bytes 3726, headroom 4, sentences), `test_planner_binding.py`; refusal: a profile without headroom fails the pin | artifact-bound |
| Claude/merged schema labels | fixed closed `PlannerSchemaCode` set, at most 8 | `PlannerAttemptEvidence` validator | n/a | `test_claude_client.py`, `test_requirement_planner.py`, `test_merged_vlm_plan_authority.py`, `test_planner_schema_diagnostics.py` (labels refused without a received digest) | protocol-bound |
| e2e-027 retest design (cases, arms, 2 calls, window paths) | pinned manifest `planner-v20-e2e027-retest-20261031.json` + window overlay; script design table | sha256 pin; `check_arm_settings`; role limits capped at `max_calls` | manifest + overlay | `test_planner_effort_ab.py` retest tests (pin, profiles, own window, dry run, cap refusal `--max-calls` 0/3/-1) | artifact-bound (the call count 2 is the user-decided value in the manifest) |

## FLUX-hashed files changed (`flux2_private_http.py` `IMPLEMENTATION_FILES`; the PM owns the FLUX requal)
`src/image_correction/requirement_planner.py`, `planner_schema_diagnostics.py`, `requirement_ledger.py`, `claude_client.py`, `merged_vlm_contract.py`, `merged_vlm_service.py`, `config.py`, `prompt_enhancement.py`. Not in the list: `scripts/planner_effort_ab.py`, the profiles, `prompts/vlm/requirement-planner.md`, docs, tests.

## e2e-027 retest deliverable (scope 3; NOT run)
- Manifest `configs/evaluation/planner-v20-e2e027-retest-20261031.json` (same schema `planner-effort-ab-v1`, case e2e-027 with the prompt sha of the first A/B, arms medium and low once each, `max_calls` 2); window overlay `configs/overlays/planner-v20-retest-window.example.yaml` (only the ledger path and evidence directory: its own window, base overlay `planner-effort-ab.example.yaml` keeps one call per cell, no repair, no SDK retries, no escalation).
- `scripts/planner_effort_ab.py` got `--design {effort-ab,v20-e2e027}` (default `effort-ab` unchanged); the design table pins the manifest sha256 (`c93b1825...8fa6`); `arm_profile` caps every role limit at the manifest's `max_calls` so a 2-call window validates.
- Exact command (PM, after merge, per-run go of the user, decision 365): dry run `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B scripts/planner_effort_ab.py --design v20-e2e027`; live `... scripts/planner_effort_ab.py --design v20-e2e027 --live --max-calls 2` (report `runs/planner-v20-e2e027-retest/results.json`). Read the two cells (trusted, coverage, schema codes in `planner_evidence`, stop_reason); the printed effort verdict over n = 1 is not read. Needs the Claude key in `.secrets/` (project Python loads it).

### Configuration impact
New: `generation.enhancement.claude_ledger_recheck` (schema `GenerationEnhancementSettings` in `config.py`; profiles `configs/dev.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `evaluation/r3-gen-8gb.example.yaml`, `r3-gen-8gb-correction.example.yaml`; ignored `*.local.yaml` are PM-owned). Default off. Tests: non-default override (true gives one Claude-authored ledger call), refusal (missing field; non-bool; true while Claude/cloud/role is off). Unchanged: model, provider, endpoint, device, timeouts, Claude caps. Literal: `ENHANCER_LEDGER_CALLS` stays protocol-bound.
Changed files FLUX-scoped / digest-pinned: yes, see unknown 1 (also the planner prompt sha and the digest-pin suites for edited profiles).

## AUTO PROGRESS 2026-10-31T09:31:30+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh):
  - `## r3-v20-enh`
  - `M configs/README.md`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/qwen-image-2-1.example.yaml`
  - `M contracts/README.md`
  - `M contracts/REQUIREMENT_PLANNER.md`
  - `M docs/generation-pipeline.md`
  - `M prompts/README.md`
  - `M prompts/vlm/merged-vlm.md`
  - `M prompts/vlm/requirement-planner.md`
  - `M scripts/planner_effort_ab.py`
  - `... 27 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_attest_listing_paths.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_vlm_provider_neutral.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_auto_reference_off_golden.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_object_fit_config.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\.tmp\t-v20-enh\pairs.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\.tmp\t-v20-enh\digests.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tasks\R3_V20_ENH_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_claude_ledger_recheck.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\.tmp\t-v20-enh\mutants.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-v20-enh\tests\unit\test_planner_schema_diagnostics.py`
- last assistant text: The full test run (579 files) is still going. The next steps are waiting on it: the mutants, a rerun of the two test files I edited, and the final reply.
