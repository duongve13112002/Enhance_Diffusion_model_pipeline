> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-ESCALATION a1: first review (Claude)

- **Reviewer:** QA, Claude Code CLI, Opus 5.5 (`claude-opus-5-5`), effort high, no agent definition file, no skills loaded. Did not write the code.
- **Scope:** `git diff 2fa8308 89265eb` (29 files), reviewed against `tasks/R3_CLAUDE_ESCALATION_TASK.md`.
- **Verdict: PASS, with one conditional finding (F1) for the PM to put to the user.** I found no proven P0-P2 defect under the brief's stated semantics. Caps, reservation and settlement, the v2 migration, gating, Haiku-only identity, labelling, the text-only enhancement path and credential handling all hold. F1 becomes a P2 only if the user means "20 per day" per API account and not per host. F2-F9 are P3 or notes.

## Findings

| ID | Sev | Class / file:line | Steps and evidence | Observed vs expected | Minimal fix | Proof |
|---|---|---|---|---|---|---|
| F1 | P2 if Q6 is "per account", else note | Spend-cap scope. `claude_call_ledger.py:296-360`, `claude.ledger.path` | The overlay is meant for the user's local profile **and** the Vast/H200 profile (task file, brief). Each host has its own `runs/claude-provider/call-ledger.sqlite3`, and `reserve_escalation` counts only rows in that file. | Both hosts on in the same 24 h can make 20 + 20 = 40 Haiku calls on one key. A user cap of "20 per day" per account expects at most 20. Sibling sweep: two profiles on one host with different `claude.ledger.path` values give the same doubling. Deleting the ledger file resets the count (same as the evaluation ledger). | Ask the user (Q6). If the cap is per account, the cheapest fix is configuration: split the day cap between hosts (for example 10 + 10, already allowed by `max_calls_per_day` 1..20) and say so in the overlay. The other option is a shared ledger service. If the cap is per host, record that in the overlay and N069. | reasoned (the code path counts one file only) |
| F2 | P3 test coverage | Per-request cloud policy guard. `requirement_planner.py:591` | Mutant MR2 (`escalation = self._escalation`, ignoring `invocation.allow_cloud`) **survived** all 92 tests in `test_claude_escalation.py`. | With MR2, a no-cloud request consumes a cooldown slot (`route_escalation_job` writes a route row) and its ledger gets a Claude FALLBACK attempt labelled `failure_rate_window` although nothing was sent. The provider's own `allow_cloud` check stops the spend, so there is no cost or pass. `test_planner_without_cloud_permission_never_escalates` asserts only `factory.calls == []` and the outcome count. | In that test, also assert no `claude_escalation_routes` row and no attempt with `escalation_trigger`. | reproduced (MR2 log) |
| F3 | P3 consistency | Window-routed then per-request in verification. `visual_composition.py:530-570`, `claude_visual_transport.py:99-104` | Probe P1: window-routed Claude verification times out (`no_response`), local then fails, `_verify` tries the per-request escalation. | The second call derives the same call id (`escalation_call_id(job, "claude-escalation."+hash(request_id))`). The ledger refuses it as a duplicate (`ClaudeLedgerError` mapped to `visual_verifier_unavailable`) and the local error stands. That is fail-closed, but it differs from the planner and enhancer, which skip per-request once window-routed (Q4 text). If the window-routed call failed before reserving (for example spatial EXIF or the A3 reference refusal), the second call **is** sent. | Skip per-request when the job was window-routed (`window_trigger is None` guard, as in the planner), or include the trigger in the call id on purpose. | reproduced (probe P1: 1 row `no_response`, 1 SDK call) |
| F4 | P3 latent, gate for GEN-PIPELINE | Job identity. `prompt_enhancement.py:906`, `image_generation_client.py:352`, `generation_retrieval.py:191` | Per-job caps and the window key on the caller's request id. The enhancer defaults to a fresh `uuid4` per call. Caller-enhanced planning uses `request_id + suffix`. The planner has no job-id override. | Not reachable in the current wiring (`plan_generation_prompt` is not composed in production; the enhancer is the only generation hook and makes at most 2 calls). Once GEN-PIPELINE composes plan, caller-enhanced plan and enhancer, one generation job spans 2-3 ledger "jobs". It could then spend 4 calls (cap 3) and count up to 2-3 times in the 10-job window, so it trips after about 5 real jobs and the cooldown ends early. | Make a job id mandatory when escalation is enabled (no `request_id` default), and add an explicit `escalation_job_id` to `RequirementPlanningInvocation`. Tell GEN-PIPELINE (the handoff mentions only the enhancer). | reasoned |
| F5 | P3 design | Window input class. `requirement_planner.py:683-685` | Every bounded local planner failure is recorded `failed=True`, including `RATE_LIMITED` and `SAFETY_BLOCKED`, which the per-request allowlist (`:965-975`) never escalates. Verification records only allowlisted VLM failures (`local_verification_failed`). | Local backpressure or safety refusals can trip the window and route the next 10 jobs to Claude first. The refused job itself never escalates, and the caps still bound spend. | Record `failed=True` only for `_ESCALATION_TRIGGER_OUTCOMES` or an untrusted ledger, and skip the others (as verification does), or document the choice. | reasoned |
| F6 | P3 docs (PM at integration) | Stale path. `configs/dev.yaml:2074`, `configs/linux-h200.yaml:1258`, `configs/claude-vlm.example.yaml:105` | The comments point to `configs/claude-escalation.example.yaml`; the file is `configs/overlays/claude-escalation.example.yaml`. | Wrong pointer. Comments are outside `runtime_config_sha256` (hash of resolved settings), so fixing them leaves the pins unchanged. | Fix the three comments. | reproduced (grep) |
| F7 | P3 wording | Task-file claim. Pre-mortem row 1.3 | It says the busy timeout "refuses before dispatch and before the secret load". `claude_client.py:695-709` loads the key and builds the SDK client before `reserve_escalation`. The test asserts only no dispatch and a closed client. | The claim is inaccurate; the behaviour is the pre-existing evaluation order. | Reword the row. | reproduced (code read) |
| F8 | note | Post-dispatch deadline. `claude_client.py:731-737` | `remaining <= 0` after `adispatch` raises with state `ambiguous`. | A call that was never sent counts toward the caps. This is conservative and pre-existing. | none required | reasoned |
| F9 | note | Reporting. `scripts/claude_vlm_smoke.py:62` | The dry-run `ledger_counts` groups all rows by state, with no purpose filter. | Escalation rows appear in the evaluation smoke report. There is no budget effect. | Filter on `purpose`, or report both purposes. | reasoned |

Non-blocking observations (not findings):
- **`no_response` is unbounded per day.** It follows the user's rule ("fail không tính"), but the user said "theo tui nhớ" (as I recall). N069 records that Anthropic does not state billing for timeouts. A client-side timeout after the request was fully sent may still be billed. Each job is bounded by structure (planner 1, enhancer 2, verification 1 per verification call), but the number of jobs is not. The PM may want a separate safety bound (for example `no_response` counting toward `max_api_errors`) confirmed by the user.
- **A per-request verification escalation replaces the whole local report.** If local said FAIL on check A and UNVERIFIABLE on check B, a validated Claude all-pass on the same candidate bytes becomes the result, and the local FAIL is discarded. The brief's rule allows this ("unless the Claude verdict itself is a validated all-clear bound to the same candidate bytes"). Under "false passes minimised", a conjunctive rule (a local FAIL stands) is the stricter alternative to put to the user. Only the label (`local_outcome`, `local_error_code`, `local_evidence_request_id`) is durable. The local raw evidence stays in the in-memory `VisualEvidenceStore`, which has no consumer in `src`.
- **Downgrade.** An older build opening a v2 ledger refuses on escalation-only roles or states (`prompt_enhancement`, `no_response`). Otherwise it counts escalation rows toward the evaluation lifetime cap (stricter). It never loosens a cap. Newer revisions refuse (`_migrate`).

## Questions (five PM defaults judged)

| Q | Judgment |
|---|---|
| Q1 audit refused | No wrong result. The refusal is enforced at load, in the controller, in `prepare` and in `complete`. It is still a gap against "cả 4"; keep it open for the user. |
| Q2 rolling 24 h | No wrong result. Any 24 h span holds at most 20, which implies at most 20 per calendar day, so it is stricter than a calendar day. Backward clock steps keep rows counted; a forward step is residual R2. |
| Q3 error stop rolling 24 h | No wrong result. Errors cost nothing under the user's rule; in-flight rows also hold the stop. |
| Q4 failed window route runs local | No false pass: the local path is the baseline and an untrusted result stays untrusted. See F3 for the verification inconsistency. |
| Q5 shared per-job cap | No wrong result today (enhancer jobs are uuid-scoped, F4). After GEN-PIPELINE, refusing verification at the cap keeps the local verdict, which is conservative. |
| Q6 (new) day cap scope | Per ledger file, so per host. See F1. |

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Caps under threads and processes | holds | `BEGIN IMMEDIATE` around count and insert (`claude_call_ledger.py:318-360`). Delta tests `test_threads_*` and `test_two_processes_*` passed (child asserts the import origin and uses `-X faulthandler` only). |
| Reservation, settlement, crash between reserve and send | holds | A `reserved` or `dispatch_started` row counts toward the job cap forever and toward the day cap and error stop for 24 h. Settle failure keeps the call charged. Cancellation during reserve adopts and releases the slot (`claude_client.py:806-818`). |
| Rolling window and clock skew | holds | `reserved_at > now-86400`. Future rows count. Non-finite or bool clocks refuse (`_now`). One host and one file, so there is no cross-host skew (see F1). |
| v2 migration | holds | Additive `ALTER ... ADD COLUMN` plus `CREATE TABLE IF NOT EXISTS` inside the init transaction. Idempotent through `schema_version`. v1 rows unchanged (test). Unknown revision refuses. `budget_sha256` unchanged (escalation fields sit outside `ClaudeLedgerSettings`). |
| Counting rules | holds | HTTP 200 counts as success. Non-200 counts as `api_error`. Timeout or connection failure with no status line counts as `no_response`, promoted by `response_received` or `http_200_received`. SafeTransport sets the flag on headers (`claude_client.py:203-207`). `sdk_max_retries` is `Literal[0]`. Mutant MR1 killed. |
| Gating: four switches, cloud policy | holds (F2 test gap) | Composition, controller init, `complete`, `prepare` (`escalation.allows`) and the provider all re-check. `allows` requires `enabled` (MR3 killed). Per-request `allow_cloud` is checked in the planner, the provider and the verification composition (F2). |
| Committed profiles off, overlay | holds (F6) | `test_committed_profiles_keep_escalation_off` and `test_overlay_applies_to_each_committed_profile`. The overlay is excluded from the profile scans. |
| Haiku only, audit refused | holds | `Literal["claude-haiku-5-5"]`, `claude.model_id` must match. Audit is refused at load, by `allows`, by the ledger role check and by `complete`. |
| No silent cloud fallback | holds | Escalation is never composed without every switch. Config refuses planner escalation alongside other fallbacks, and verification escalation needs the Qwen verifier. |
| Provenance labels | holds (R3 residual) | Planner: `escalation_trigger` on the FALLBACK attempt, provider `claude-api`, local attempts kept. Verification: `VerificationEscalation` validated, only on live Claude provenance, distinct request id. Enhancer: `lineage.escalation` with provider, model, trigger and the other attempt's snapshot. |
| Escalated verification and pass binding | holds | The Claude report comes from the same `VisualVerifier.verify_live` validation on a copy of the request (same source and candidate bytes and requirement registry). Claude errors fall back to the local result. Incomplete Claude replies are refused (test). See the observation on local FAIL. |
| Enhancement text-only, same checks | holds | References refused twice (`sent_references` guard and `ClaudeEnhancementClient`). The same `_calls` runs budget, index, additive or equivalence and trust checks. |
| Credentials | holds | Tests use `DummySecretLoader`, the fake transport and `tmp_path` project roots. Production factories stay inert until a call. No log line carries content (`_LOG.warning` fixed strings). Evidence records hold no content. I did not open anything under `.secrets/`. |
| Configuration audit and literals | holds | 14 leaves, each with an override and a refusal row (`test_every_escalation_leaf_has_a_tracked_row`). Literal classes are plausible. `escalation` is required (no hidden default). |
| Hash scopes and pins | holds | All four scope files list `claude_escalation.py`. No other scope includes an importer of it (grep). Only the dev and h200 pins changed; the pin tests passed. |
| Tests | pass | See checks. |
| Docs | deferred (decision 113) | F6 and F7 are wording only. |

## Checks run

All runs used the project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` plus `-o pythonpath` set to the worktree `src`. The import origin was asserted under the worktree. `-n 2` at most. Basetemp, `TEMP` and `TMP` were under `.tmp/r3ce-review-claude/`. Every run went through `test_slot.py`.

| Check | Result |
|---|---|
| `test_claude_escalation.py`, `test_claude_config.py` | `175 passed in 10.15s` |
| `test_claude_client.py`, `test_claude_roles.py`, `test_auto_reference_off_golden.py` | `210 passed in 8.66s` |
| Probe P1 (`.tmp/r3ce-review-claude/probes/test_probe_review.py`) | `1 passed`: one `no_response` row, one SDK call (F3) |
| MR1 `claude_client.py:799` no longer promotes `no_response` on HTTP 200 | killed by `test_a_status_line_promotes_a_send_failure[http_200_received-succeeded]` |
| MR2 `requirement_planner.py:591` ignores `invocation.allow_cloud` | **survived** (92 passed), F2 |
| MR3 `claude_settings.py` `allows` without `enabled` | killed by `test_disabled_profile_or_cloud_policy_sends_nothing` |

Mutants ran on copied allowlisted trees (`src tests prompts configs contracts` plus `pyproject.toml`) with only the focused file(s).

## not_run

| Item | Reason |
|---|---|
| ruff, mypy | No concrete suspicion (decision 111) |
| Full suite, CI | Decision 120, PM-owned |
| Planner, enhancer, visual and route suites outside the files above | The author ran them on the same bytes; the escalation hooks are covered in `test_claude_escalation.py` |
| Hypothesis `explore` | No new grammar or parser |
| Live Claude, GPU, network | Not authorized |
| Author mutant replays (M1-M10) | Sampled by reading; not rerun (decision 110) |

Scratch: mutant trees, basetemps and temp were removed. Kept: `.tmp/r3ce-review-claude/probes/test_probe_review.py` and `.tmp/r3ce-review-claude/MR{1,2,3}.log`.
