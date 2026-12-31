> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-VERIFIER-SELECT: task file (worktree `r3-verifier-select`, branch `r3-verifier-select-20261021`, base `0f78256c`)

R-261, R-236, R-237; decisions 315, 412, 423, 427, 429, 431, 439. Role: implementer, high risk (paid-call authorization, evidence binding). Attempt 1. Nothing committed (PM commits and orders the merge against `r3-bundle-ttl-20261021`). The full Step 0 (facts F1-F12, 18-row attack catalogue, plan) is in the PM-approved draft; the decisions it needed are below.

## PM answers applied (Step 0 -> GO) and PM update
| Q | Answer | Where |
|---|---|---|
| Q1 | new registry window, same pinned ledger | `claude_settings.AUTHORIZED_ARM_WINDOWS`: `"429"` ceiling 60 (decision 429, user quote in the comment). **PM update, decision 439** ("Tui tang han muc cho cai nay la 300 call cho tat ca nha"): `"439"` ceiling 300 added, `"429"` kept. The overlay and example use `authorizing_decision: '439'`; the PM sets `max_window_calls` (<= 300) at run time. The 14 calls left in 412 stay unused. |
| Q2 | internal role `verification_primary` under `primary_vlm_route`, counted in `claude_arm_calls`, no new profile switch | `CLAUDE_PRIMARY_VERIFY_ROLE`, `CLAUDE_ARM_ROLES`; `allows()` maps it to the arm switch |
| Q3 | no verifier repair | `repair_attempts("verification_primary") == 0`; the planner keeps `primary_vlm_arm.repair_attempts` |
| Q4 | refuse `verifier_status` (+ existing `vlm` attest / `sam` refusals) with Claude; a primary report never attests | `_validate_generation_claude_verifier`; `GenerationCountGate.verifier_may_attest` |
| Q5 | other VLM roles stay local Qwen; `count_reseed` stays a profile choice | follow-ups below |

## What changed
| File | Change | Evidence-hashed? |
|---|---|---|
| `src/image_correction/claude_settings.py` | role, arm-role set, label table (arm roles take only `primary_vlm_route`), `allows()` mapping, windows 429/439 | yes |
| `src/image_correction/claude_call_ledger.py` | `_check_rows` and the reserve invariant use the arm-role set | yes |
| `src/image_correction/claude_escalation.py` | arm roles: no per-request trigger, no window route, 0 repairs, no `record_local` | yes |
| `src/image_correction/claude_visual_transport.py` | role Literal and call-id prefix `claude-primary-verify` | yes |
| `src/image_correction/claude_client.py` | `spatial_evidence` also for `verification_primary` (**deviation from the plan, file is hashed**) | yes |
| `src/image_correction/generation_verifier_route.py` (new) | `VerifierJobRecord`, local and Claude-arm sources, per-job session (transport closed in `finally`, ledger count read), refusing verifier, composition from settings (**deviation: composition lives here, `visual_composition.py` untouched**) | no |
| `src/image_correction/generation_acceptance.py` | `GenerationCountGate.verifier_may_attest`; `CandidateVerdict.primary_verifier`; `_unlabelled_claude(primary=)` (an unescalated `claude-api` report binds only for a primary-arm gate); `_count_row_attested` never attests a primary report | no |
| `src/image_correction/generation_pipeline_runtime.py` | `verifier_source`, per-job session in `accept`, no escalation on the cloud route, `verifier_record`, gate flag, `build_production_stages` chooses the source | no |
| `src/image_correction/generation_pipeline.py` | `GenerationStages.verifier_record`, `_record_verifier` writes `record["verifier"]` in a `finally` | no |
| `src/image_correction/config.py` | clamp replaced by `_validate_generation_claude_verifier`; claude branch of `validate_verification_selection` accepts generation + arm | yes |
| `configs/overlays/claude-haiku-primary-verifier.example.yaml` (new) | verifier choice, `max_calls_per_job: 4`, window 439/300, `qualified_route`; manifest `haiku-arm-jobs-439-20261021.json` (fix round 1) | no |
| tests | new `test_generation_verifier_select.py` (58 tests); edits to `generation_pipeline_doubles.py`, `test_claude_arm_labels.py`, `test_claude_arm_ledger.py`, `test_claude_count_route.py`, `test_claude_arm_config.py`, `test_merged_vlm_escalation_config.py` (the two profile scans skip the new fragment overlay) | n/a |

Found while testing (not in Step 0): `generation_acceptance` rejected every unescalated `claude-api` report (`verification_claude_unlabelled`, also in the verdict constructor), so the arm verifier would have failed closed on every candidate. Fixed with the primary-arm gate above; covered by `test_an_unescalated_claude_report_is_refused_unless_the_gate_names_the_primary_arm` and `test_a_primary_claude_verdict_is_marked_and_a_hand_built_unmarked_copy_is_refused`.

Two validators I first added were removed as redundant (mutants survived because existing validators refuse the same state first): `policy.allow_cloud` and `claude.enabled` (`validate_verification_selection`, Claude block) and the Claude escalation-verification exclusion (existing rule "requires the local Qwen verifier"). The tests still pin both refusals.

## Allow / refuse table (all tested in `test_generation_verifier_select.py`)
| Case | Result |
|---|---|
| arm on + `claude-api` + allow_cloud + pinned ledger + model/protocol/timeout agree | loads; verifies through the double; call counted in the window; record written |
| arm off (also beside `claude.roles.verification`), allow_cloud false, claude disabled, escalation verification on, protocol `full_payload_v06`, timeout below the client deadline, per-job cap too small, `verifier_status` | refused at load |
| provider spellings (`Claude-API`, padded, non-breaking hyphen, fullwidth, `claude`, `gemini`, empty) | refused, never normalised |
| request `allow_cloud` false, job not in the manifest | 0 calls, 0 ledger rows, window not opened, candidate unverified |
| window spent, per-job cap hit, ledger path unpinned | later candidates unverified, no extra call |
| Claude error/timeout/invalid | candidate unverified, Qwen transport never called, never a pass |
| `same_model` under `trust_all` / `model` / `provider` | trusted / untrusted / untrusted |
| count row with a primary Claude verifier | unverifiable (never satisfied), even with a qualified route |
| two concurrent jobs, cancel mid-call, body error | own job ids, exact window total; transport closed every time |
| windows 412/429/439 | accepted up to 60/60/300, refused above; unknown keys (411, 413, 428, 430, 438, 440, `0439`, `439 `) refused |
| Qwen profile | unchanged: shared verifier, record `route: local` |
| Hypothesis (derandomized `ci`, 40 examples) | loads iff arm, cloud, claude, no escalation verification, `observation_first_v1`, `qualified_route` all hold |

## `record["verifier"]` (job.json)
(Updated in fix round 1; attempt 1 used `verify_calls`, `reports`, `authorizing_decision`.) Always these seven keys: `provider_id`, `model_id`, `route` (`local` | `primary_cloud`), `calls_dispatched`, `calls_ok`, `arm_id`, `window_decision` (`arm_id` and `window_decision` are JSON null on `local`). The cloud route adds `ledger_calls` (ledger's own count, `None` if unreadable) and `refusal` when the job was refused. Absent when the stage keeps no record. `scripts/r3_e2e/preflight_check.py` untouched.

## Worst-case Claude calls, 13 generation jobs (window profile `r3-gen-8gb-w4-haiku-verify.local.yaml`)
`n.default: 2`, planner repair 1, `count_reseed` absent, `max_calls_per_job: 4`. Per job 1 plan + 1 repair + 2 verifies = 4; 13 jobs = **52** (39 without any repair). Window 412 has 14 left, so it needs the 429 (60) or 439 (300) window. With `count_reseed` each reseed candidate adds one call per job, capped at 4 per job by `max_calls_per_job` (later candidates stay unverified). The local profile still says `provider_id: qwen` (PM-owned); the PM flips it and sets the window to 439.

## Commands and results
- Focused regression run (claude_*, generation_acceptance/pipeline/verification/count_reseed/resume, verification_contracts, merged_vlm, config): 2300 passed in 191 s (before the 439 edit).
- After the 439 edit: every test file that scans `configs/` (58 files) plus the new tests, `test_claude_arm_labels/ledger`, `test_claude_count_route`, `test_merged_vlm_escalation_config`: `9060 passed, 42 skipped in 790 s` (skips are Windows symlink/SIGTERM/profile-section skips). The new file alone: 58 passed before the 439 parametrization.
- `ruff format --check` (15 changed files): `15 files already formatted`; `ruff check`: `All checks passed!`.
- `mypy` (changed src modules, `--cache-dir` under `.tmp`): 0 findings in the 10 changed `src` files; the test modules carry 244 pre-existing findings in imported test files (not changed by this task).
- All pytest runs through `test_slot.py`, `-n 2`, basetemp under `<worktree>/.tmp/verifier-select/`.

## Mutants (scratch copy, focused tests, `-x`, `-n 2`)
| # | Mutant | Result |
|---|---|---|
| M1 | arm switch not required at load | survived first (existing validator masked it), killed by `a1_arm_off_beside_the_evaluation_role` |
| M2 | per-job cap not checked | killed (cap refusal test) |
| M3 | session ignores job `allow_cloud` | killed |
| M4 | `verifier_status` accepted with Claude | killed |
| M5 | `verification_primary` takes the fallback labels | killed |
| M6 | ledger skips the arm/window pairing for the role | killed |
| M7 | transport not closed | killed |
| M8 | COUNT row attested for a primary Claude report | survived first (vacuous test), killed by `test_a_qualified_route_attests_a_local_count_row_but_never_a_primary_claude_one` |
| M9 | production gate always lets the verifier attest | killed |
| M10 | unescalated Claude report always unlabelled | killed |
Not mutated: Qwen fallback on Claude error (no fallback code exists; covered by `test_the_stages_never_reach_the_qwen_verifier_when_claude_fails`); the 439 registry row (covered by the registry and ceiling tests).

## Configuration impact
`verification.{provider_id,model_id,protocol,timeout_seconds,independence_scope}` (existing schema; the source clamp is removed); `claude.escalation.primary_vlm_arm.*` (existing; new registry keys 429, 439); `claude.escalation.budget.max_calls_per_job`, `policy.allow_cloud`, `count_verification.enforcement.generation` (existing, new cross-checks). New profile keys: none.

## Configuration audit
| Value / behaviour | Config path | Validation | Example / profile | Override + refusal tests | Class |
|---|---|---|---|---|---|
| generation verifier provider | `verification.provider_id` | Literal allowlist + `_validate_generation_claude_verifier` | new overlay; PM's `*-haiku-verify.local.yaml` | `test_the_arm_profile_with_the_claude_verifier_loads...`, `test_the_tracked_verifier_overlay_on_the_arm_profile_loads...`, spelling and arm-off refusals | configurable (allowlist protocol-bound) |
| verifier model | `verification.model_id` | equals `claude.escalation.model_id` and `claude.model_id` | overlay | existing model-mismatch refusal; arm source identity check | configurable |
| protocol | `verification.protocol` | `observation_first_v1` for Claude generation | overlay | `a9_protocol_full_payload` | protocol-bound |
| deadline | `verification.timeout_seconds` | >= `claude.request_timeout_seconds` | overlay (120) | `test_a_non_default_timeout_is_accepted...`, `a9_timeout_below_client_deadline` | configurable |
| trust | `verification.independence_scope` | existing Literal | overlay `trust_all` | three-scope test | configurable |
| cloud permission | `policy.allow_cloud`, request `allow_cloud` | both required | overlay arm profile | `a1_policy_allow_cloud_false`; request-level 0-call tests | safety-bound |
| arm window | `primary_vlm_arm.{authorizing_decision,arm_id,max_window_calls}` | key in the registry, ceiling <= registry, pinned ledger | overlay: 439 / 300 | accepted up to ceiling, refused above, unknown keys refused, ledger pin test | configurable under a safety-bound registry |
| registry keys 429 (60), 439 (300) | `AUTHORIZED_ARM_WINDOWS` | source (user grants, quoted) | n/a | registry tests in `test_claude_arm_labels.py`, `test_claude_arm_ledger.py` | safety-bound (spend authorization) |
| per-job / day / USD caps | `claude.escalation.budget.*` | existing; per-job cap must hold plan + repair + 1 verify | overlay `max_calls_per_job: 4` | cap-too-small refusal; per-job cap leaves candidates unverified | configurable |
| repairs | `primary_vlm_arm.repair_attempts` | 0 or 1; planner only | overlay | `repair_attempts(verification_primary) == 0` test | capability-bound |
| count enforcement | `count_verification.enforcement.generation` | `qualified_route` only with Claude; `vlm` attest / `sam` refused (existing) | overlay | `a11_count_verifier_status`; verdict test | safety-bound |
| role name, call-id prefix, label table | source | closed vocabulary | n/a | label-pairing and ledger-pairing tests | protocol-bound |
| record fields | `record["verifier"]` | closed keys | n/a | record tests | protocol-bound |
Retained literals in the changed path: the arm-role set, the generation manifest mode `"generate"` (`ARM_GENERATION_MODE`), the refusal codes (protocol-bound); no `defect`.

## Not run
| Item | Reason |
|---|---|
| requalification of the 4 hashed-manifest evidence sets (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) and the embedding smoke (`config.py` only) | `config.py` and five `claude_*` files are in their implementation manifests; recorded evidence stops binding; needs the GPU host/network; `r3-bundle-ttl-20261021` also edits `config.py`, so one requalification covers both |
| GPU, live Claude, any network or paid call, credential read | out of scope; the Claude client is the labelled `ScriptedClaude` double |
| full unit suite | worktree rule; Ubuntu CI is canonical |
| Windows/Ubuntu CI dispatch | PM batches it |
| `docs/note/R3-haiku-primary-arm.md`, `docs/note/README.md`, `implementation-notes.md`, `CLAUDE.md` + `AGENTS.md` (identical pair), `tasks/DECISIONS_INDEX.md` | docs are updated once at acceptance (decision 113); needed there: the primary arm now also verifies generation candidates (role `verification_primary`, windows 412/429/439), the 439 grant, the `record["verifier"]` fields, the overlay |

## Follow-ups (Q5)
Reference verification (`qwen_reference_verifier`), identity judge (`qwen_inline_judge`) and the SAM count concept conversion stay on local Qwen: separate tasks for the user's "every VLM role" rule. Correction's `claude-api` verifier rules are unchanged. `count_reseed` with the Claude verifier spends unplanned paid calls (ledger-bounded): a pre-run choice. The arm's day caps (decision 423: 30 a day) still pace a 52-call run over two days.

## Handoff
- **Current status:** implementation, tests, ruff, mypy and 10 mutants done; uncommitted in the worktree; docs pending acceptance.
- **What was already done:** everything in "What changed"; the 439 update; the acceptance-gate fix.
- **What the next agent must do:** review the delta; merge order against `r3-bundle-ttl-20261021` (PM); flip the PM-owned local profile to `claude-api` + window 439; update the docs listed under Not run once; requalify the four manifests and the embedding smoke once on the merged bytes.
- **What must not be repeated:** raising the 412 ceiling (the ledger refuses it); a new profile switch (19 profiles); adding the redundant validators removed above; running the whole suite in the worktree.

## Sonnet review (second reviewer, diff `0f78256c..d8771e46`, read-only on code)
Verdict: **READY**. No P0-P2. Four P3 findings. All probes ran in a scratch copy (`.tmp/sonnet-review/`, removed); the Claude client is the labelled `ScriptedClaude` double, `no_network` on, no GPU, credential or paid call.

### Findings (P3, none blocks)
| # | Sev | Where | Input -> observed vs expected | Impact / fix | Evidence |
|---|---|---|---|---|---|
| S1 | P3 | `generation_pipeline_runtime.py:1209-1243`, `generation_verifier_route.py:279` | Mutant `cloud_verifier = False` in `build_production_stages`: 138 passed (new file + `test_generation_pipeline_runtime` + `_wiring`). `claude_arm_verifier_source_from_settings` is run by no tracked test (the new tests build the source by hand). Expected: a test that fails when the production route ignores `verification.provider_id`. | A regression there would not be caught; I ran the composition by probe and it works (record, 120 s deadline, `verifier_may_attest=False` gate, `ledger=None` -> `ClaudeSetupError`). Fix: one tracked test that calls `claude_arm_verifier_source_from_settings` on the loaded overlay with a 439 manifest and pins the gate flag. | reproduced (mutant survives) |
| S2 | P3 | `configs/overlays/claude-haiku-primary-verifier.example.yaml` (`job_manifest_path`) | The overlay pins `haiku-arm-jobs.example.json`, whose `authorizing_decision` is `"412"`, beside `authorizing_decision: '439'`. Composition: `ClaudeSetupError: the arm job manifest has the wrong shape or decision`. Expected: the overlay says a decision-439 manifest must be registered (the arm overlay has that sentence). | Fails closed at start-up, no spend; only the run setup is confused. Fix: add one comment line. | reproduced |
| S3 | P3 | `claude_visual_transport.py:86-90` (call id = prefix + job id + request id), `generation_pipeline_runtime.py:1364` | The same candidate verified twice in one job (a replay after a crash/resume): second call -> `visual_verifier_unavailable`, 1 Claude call, 1 ledger row. A resume does not use `resumed_call_id`, so an interrupted verification is not retried. | Fail closed, no double spend; the resumed candidate stays unverified. Accept or record as a known limit. | reproduced (same-job replay); resume path reasoned |
| S4 | P3 note | `config.py` (`validate_verification_selection`), `visual_composition.py:825` | Arm + pipeline + `claude-api` + `claude.roles.verification` on also loads; correction on that profile then uses the existing un-windowed correction Claude verifier. With the role off, a correction request on the same profile fails closed ("Claude verification is not enabled"). | Pre-existing, user-selected correction route; not a generation gate. A generation-plus-correction host cannot use the arm verifier for correction. Noted for the docs. | reproduced (load), reasoned (route) |

### Probe results
| Brief item | Result |
|---|---|
| 1 Load profiles | 91 YAML files under `configs/` loaded with the base-commit `src` and the head `src`: output identical (50 OK, 8 REFUSED, 33 not profiles; the 8 are the same pre-existing "declare execution" refusals). No committed profile selects `claude-api`. The verifier overlay on the arm overlay loads on `dev` and `linux-h200`. |
| 2 Paid call, one gate removed at a time (transport double records calls) | arm off, `policy.allow_cloud` false, `claude.enabled` false, escalation `verification` on, `full_payload_v06`, timeout below the client deadline, per-job cap too small, `verifier_status`: refused at load (new suite, 69 passed; plus my property check of the planner/merged_vlm/prompt_enhancement/count/audit escalation roles: all refused at load, `claude.roles.planner_*` and `audit` refused). Request `allow_cloud` false and job not in the manifest: 0 calls, 0 ledger rows, window not opened (re-run on the settings-composed source). Unknown window key / ceiling above the registry: refused (registry tests). Window spent: later candidates unverified, no extra call. Missing credential: `visual_verifier_unavailable`, no reservation row. |
| 2b Acceptance flag | `verifier_may_attest=False` is set only by `generation_count_gate` from `verification.provider_id == claude-api`; a `claude-api` profile loads only behind the arm gates; no request field reaches it; the Qwen profile gets `True`. `CandidateVerdict.primary_verifier` cannot be cleared on a Claude report (`replace(...)` raises). |
| 3 Claude error/timeout/invalid | candidate unverified, Qwen transport 0 calls, `best.passed` false (suite, 4 failure kinds). |
| 4 COUNT row under Claude | unverifiable, never satisfied, even with a qualified route (suite). |
| 5 Concurrency | 8 concurrent jobs, window 3: exactly 3 sent, 3 rows, `used == 3`. 4 concurrent candidates in one job, window 2: 2 sent, 2 refused, record `verify_calls 4, reports 2, ledger_calls 2`. |
| 6 `record["verifier"]` | success: counts and `ledger_calls`; failure: `reports` short of `verify_calls`; refusal adds `refusal`; qwen route: exactly `{provider_id, model_id, route: local, verify_calls, reports}`; no source: key absent (suite). |
| 7 Own mutants (scratch, focused file, `-x`, `-n 2`) | MA `cloud_verifier = False`: **survived** (S1). MB manifest check removed: killed. MC count-enforcement check removed: killed (`a11_count_verifier_status`). MD escalation guard removed (second cloud call composed): killed. ME session ignores request `allow_cloud`: killed. |

### Coverage
| Dimension | Status |
|---|---|
| Correctness / gates / fail-closed | clean (S1-S3 are P3) |
| Paid-call authorization, window, registry | clean |
| Evidence binding (labels, ledger pairing, `primary_verifier`) | clean |
| Concurrency / lifecycle (transport closed, cancel, ledger read) | clean |
| Configuration audit | clean; S2 is a comment |
| Tests | S1 gap |
| Docs | deferred to acceptance as stated; S4 to be noted |
| Security / secrets | no credential read, no `.secrets` access |

`ruff` and `mypy` not rerun (author ran them; no suspicion). Not run: the 9060-test suite (author's run; Ubuntu CI canonical). Scratch removed after this entry.

## Fix round 1 (R-261, R-236; decisions 112, 130, 315, 309/316, 412/423/429/439; head `d0b9bd6f`, nothing committed)
Brief: fix the deduplicated Gemini (RETURN) + Sonnet (READY, P3) list in one attempt, as classes. Step 0 skipped (fix round).

### Verdicts
| Finding | Verdict | Fix |
|---|---|---|
| G1 (P1) / S2 | fixed | new tracked `configs/evaluation/haiku-arm-jobs-439-20261021.json`: the 27 rows (13 generate, 14 edit) of `haiku-arm-jobs-20261017.json` copied byte for byte, only `"authorizing_decision": "439"` differs (script-derived; row and schema equality asserted); sha256 `10f1d5c1d443450541aa7bdb3ebb217abd41823102a1c9e5bf92bb3e1e312981`. Overlay pins that path + digest and says a 439 run needs a 439 manifest. |
| G2 (P2) | fixed, one point recorded below | `primary_verifier` = report provenance is `claude-api` AND no escalation AND `not gate.verifier_may_attest` (`_primary_claude_report`); `judge_candidate` uses it for both the unlabelled check and the verdict flag. `CandidateVerdict` also refuses `primary_verifier=True` without an unescalated Claude report (`verdict_identity_invalid`). |
| G3 (P2) | fixed | `VerifierJobRecord` fields renamed `calls_dispatched`, `calls_ok`, `window_decision`; `as_record` always emits the seven contract keys (`arm_id`, `window_decision` null on `local`); `ledger_calls`/`refusal` only on `primary_cloud`. Old names removed everywhere (no alias). `preflight_check.py` not edited. |
| S1 (P3) | fixed | `test_build_production_stages_follows_the_profile_verifier_provider` (Claude and Qwen branch, gate flag, no escalation factory on the cloud route), `..._without_a_shared_ledger_refuses_the_claude_route`, `test_claude_arm_verifier_source_from_settings_composes_the_tracked_overlay`, `..._refuses_a_missing_ledger`. |
| S4 (P3) | fixed, fail closed | `validate_verification_selection`, claude branch: arm declared + `claude-api` + `claude.roles.verification.enabled` is refused at load with `claude_verifier_beside_primary_arm`. Tests: refused (pipeline on and off), same profile with the role off loads, `claude-api` + role + no arm still loads (unchanged). |
| G4 (P3) | fixed | vacuous `copy.deepcopy` test removed; the pipeline record test now mutates `job.record["verifier"]` and asserts the stage's document is untouched (exercises `dict(document)`). |
| S3 (P3) | recorded only | a same-job replay or resume does not retry an interrupted verification (call id = prefix + job + request); it fails closed, one call, one ledger row. Known limit. |
| G5 (P3) | recorded only | docs are written once at acceptance (decision 113): `docs/note/R3-haiku-primary-arm.md`, `docs/note/README.md`, `implementation-notes.md`, `CLAUDE.md` + `AGENTS.md`, `tasks/DECISIONS_INDEX.md`; now also needed: the 439 manifest, the seven record keys, the S4 refusal code. |

PM decision pending user review (not in `tasks/STATUS.md`, PM-owned): the brief asks both that `primary_verifier` be derived from provenance (`claude-api`, no escalation, gate may not attest) and that "an unlabelled Claude report under that same gate" be refused. The arm's own report IS an unescalated `claude-api` report and its provenance carries no other label (`GenerationVerificationEscalation.trigger` has no primary value; adding one changes a hashed contract), so under the primary-arm gate the two cannot be told apart. Conservative reading applied: an unescalated Claude report is refused under every gate that may attest (`verification_claude_unlabelled`), a hand-built verdict that does not carry `primary_verifier` for such a report is refused (`verdict_binding_invalid`), and a Qwen/escalated/absent report is never marked primary. If a distinguishing label for the arm report is wanted, it is a provenance-schema change for a separate task.

### Sweep (sibling forms probed)
| Class | Probed | Result |
|---|---|---|
| overlay and manifest name different decisions | every tracked overlay that declares an arm (`test_the_tracked_overlay_pins_a_manifest_of_its_own_decision`: decision and file digest; exactly 2: arm overlay 412 + example manifest, verifier overlay 439); all other overlays and the committed profiles keep `authorizing_decision: null`, `job_manifest_*: null` (grep); composition of the tracked 439 overlay; a 412 manifest beside a 439 window | arm overlay already consistent (412/412); only the verifier overlay was wrong; 412-beside-439 fails with `wrong shape or decision` |
| gate flag conflated with provenance | the three readers of the flag: `judge_candidate` (both uses), `CandidateVerdict.__post_init__`, `_count_row_attested` (reads the gate directly on purpose: a gate that may not attest never attests, whatever the report) | fixed for the first two; third is correct |
| record schema drift | consumers of `record["verifier"]`: `_record_verifier` (copies), test double (labelled), scripts (none read it on this branch) | uniform |
| two Claude routes in one profile | arm + `claude-api` + correction role; pipeline off; role off; no arm | refused / refused / loads / loads (unchanged) |
| composition untested | `build_production_stages` both providers, `claude_arm_verifier_source_from_settings` (ledger None, 412 manifest) | covered |

### Profile load, base vs head `src`
Base = `d0b9bd6f` `src` (the three changed files restored from that commit onto a copy of the tree), head = the worktree `src`; `load_runtime_settings` on every YAML under `configs/` (91 files): **identical**, 50 OK, 8 REFUSED (pre-existing `policy.preservation_mode` / legacy root generation refusals, not profiles of ours), 33 not profiles; 0 differences. Overlay combinations (dev and linux-h200, merged-concepts + arm [+ verifier], pipeline on): arm and arm+verifier load on both `src`; **intended refusals** (head only): `dev+arm+verifier+correction_role` and `linux-h200+arm+verifier+correction_role`, `claude_verifier_beside_primary_arm`. No committed profile selects `claude-api`.

### Audit delta (rows changed or added)
| Value / behaviour | Config path | Validation | Example / profile | Override + refusal tests | Class |
|---|---|---|---|---|---|
| arm job manifest | `primary_vlm_arm.job_manifest_path`, `job_manifest_sha256` | digest, decision and window size checked at composition | verifier overlay: 439 manifest | composition test on the tracked overlay; 412 manifest beside 439 refused; overlay/manifest sweep | configurable |
| correction Claude verifier beside the arm | `claude.roles.verification.enabled` | refused at load with arm declared + `claude-api` | n/a | refusal (pipeline on/off), role-off loads, no-arm loads | safety-bound |
| record fields | `record["verifier"]` | seven keys, null window on local | n/a | both routes + refusal + pipeline copy tests | protocol-bound |
| refusal code `claude_verifier_beside_primary_arm` | source | closed vocabulary | n/a | refusal test | protocol-bound |
Retained literals in the changed path: the new refusal code (protocol-bound), `"claude-api"` in `_unescalated_claude` (protocol-bound provider id); no `defect`. New profile keys: none.

### Mutants (scratch copy, focused file, `-x`, `-n 2`; M5 also against the escalation and acceptance tests)
| # | Mutant | Result |
|---|---|---|
| M1 | overlay pins the 412 example manifest | killed (overlay/manifest sweep) |
| M2 | 439 manifest names decision 412 | killed (439-is-412 test) |
| M3 | primary flag = bare gate (old behaviour) | killed (qualified-route test: Qwen report not primary) |
| M4 | primary flag ignores the gate | killed (unescalated Claude refused unless the gate names the arm) |
| M5 | unescalated check ignores `escalation` | survived in the new file; killed by `test_generation_verification_escalation.py::test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`; added `test_only_an_unescalated_claude_report_under_the_primary_gate_is_primary` |
| M6 | local record omits `arm_id` | killed |
| M7 | a failed call counts as ok | killed |
| M8 | old key kept beside the contract name | killed |
| M9 | production route ignores `verification.provider_id` (Qwen) | killed (the S1 mutant) |
| M10 | production route always Claude | killed |
| M11 | production gate always lets the verifier attest | killed |
| M12 | beside-arm refusal removed | killed |
| M13 | beside-arm refusal ignores the arm | killed |

### Commands and results
- Focused regression (claude_*, generation_acceptance/pipeline/verification/count/resume, verification_contracts, merged_vlm, config, count_*): `6049 passed in 451.90s` (before the last test additions and `ruff format`, which only reformatted the acceptance file and the test file).
- Final: new file + the five tests that scan `configs/*.yaml` + `test_claude_arm_manifest/config`: `509 passed in 47.20s`.
- `ruff format --check`: `4 files already formatted`; `ruff check`: `All checks passed!`; `mypy` (3 changed src modules): `Success: no issues found in 3 source files` (test modules carry the pre-existing import-untyped noise; not counted).
- All pytest runs through `test_slot.py`, `-n 2`, basetemp under `<worktree>/.tmp/verifier-fix1/`.
- Test doubles (labelled): `ScriptedClaude`, `ScriptedTransport`, the correction host's requirement runtime (`SimpleNamespace`) and a no-op merged step in the composition tests; the ledger is the real SQLite ledger under the test directory (not a mock), no network, GPU, credential or paid call.

### Not run
| Item | Reason |
|---|---|
| the 58-file configs-scanning set of attempt 1 | only a fragment overlay's values changed (the scans skip it) and a `.json` was added (the scans read `*.yaml`); the five scanning tests that touch overlays ran green |
| requalification of the four hashed-manifest evidence sets and the embedding smoke | unchanged from attempt 1 (`config.py` is in their manifests; GPU host/network needed; one run after merge) |
| docs (G5), Windows/Ubuntu CI | at acceptance / PM batch |

### Handoff
- **Current status:** fix round 1 done and self-reviewed; uncommitted in the worktree.
- **What was already done:** G1/S2, G2, G3, S1, S4, G4 fixed; S3, G5 recorded.
- **What the next agent must do:** re-review only the delta (listed findings, changed lines); the PM makes `preflight_check.py` (`VERIFIER_KEYS`) accept null `arm_id`/`window_decision` on `local`, commits, orders the merge against `r3-bundle-ttl-20261021`, flips the local profile to `claude-api` + window 439 + this manifest, writes the docs once; answer the G2 note above if a label for the arm report is wanted.
- **What must not be repeated:** adding the old key spellings back as aliases; pointing a 439 window at a 412 manifest; running the whole suite in the worktree.
