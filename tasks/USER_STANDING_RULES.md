# User standing rules

Decisions: `tasks/DECISIONS_INDEX.md` (+ archive). User rules, `Sxx | rule | source | check`; `remembered only` = no gate; dates are 2026; `(archive)` = originals in `tasks/archive/USER_STANDING_RULES-*.md`. CLAUDE.md rules not repeated.

S01 | Never assume; unclear = ask, only the user's: product meaning, overriding a decision, paid calls beyond budget | 10-22 (archive) | remembered only
S02 | Handle decidable work safely. Batch questions until return unless a key user decision is needed | 10-11, 1027 | remembered only
S03 | Never re-ask a settled point: memory, DECISIONS_INDEX + archive, `recall.py search` first | dec. 299e, 503 | `question_guard.py` G4
S04 | Outcome-deciding defaults (route, verifier, deadline, fail-closed): user + example BEFORE an expensive run; smoke one job, read its record | 10-18 (archive) | `run_approval_gate.py`, `preflight_check.py`
S05 | Paid run = per-run go; ceilings: Haiku 439 gen rerun 500 total, Gemini check after 439 max 10, no Vast spend without go | dec. 365, 478, 491, 480, 417 | run-profile ledger
S06 | Questions: board + Vietnamese `cau-hoi-cho-ban.md` with recommendation, example, end "Việc bạn cần làm:"; read board every wake | 10-11, decision 503 | `question_guard.py` G4
S07 | GPU: `nvidia-smi`, notify both peer PMs before and after use if reachable, busy = recheck in 30 min, never kill, one heavy model | 1021, `docs/shared/AGENT_PEER_RULES.md` | `gpu_preflight.py`
S08 | GPU tests: stop after 3–5 jobs. View input, references, output per verdict. Codex image generation may give a diagnostic (R-261) | 439, 668, 898, 1023 | G2 `previous_job_gate.py` + `pm_verdict.py`
S09 | Build every approved feature before the GPU round; requalify once | 298d (archive) | remembered only
S10 | Laptop 10 gen + 10 ref edit + 10 gen→ref edit, multilingual list first. R-261 gate ONE L40S ≤480 min, all GGUF | 504–509, 1034 | remembered only
S11 | L40S VLM Qwen3.8-27B GGUF UD-Q2_K_XL + mmproj-F16; laptop Haiku 5.5 for now, 2B aside (own arm) | dec. 218, 408, 222, 1045 | remembered only
S12 | Merge into `r3-batch-20261011`. Fix and retry CI unasked. Public only during Actions. No push during a run. Main after green CI | 259, 260, 270, 277, 652, 1028 | `push_guard`, `ci_wait_private.ps1`
S13 | Every user decision enters DECISIONS_INDEX the same session, `applied:` marker | mem. stay-on-flow | `decisions_applied.py check`
S14 | Dev tasks to Codex and Claude Code in turn, each reviewed by the other; these two only, interactive CLI, same rules; ≤4 busy, slots filled only when needed | 907, 1104-1110, 1153 | PM
S15 | Reuse warm agents; LARGE build = fresh worker if warm > ~200K; retire > ~250K or area change | 10-28/29, 716 (archive) | remembered only
S16 | Every brief: Step 0 STOP only if large (878), footer, `Kind:`, R-IDs (feature), class test sets (code), "`ANTHROPIC_BASE_URL` unset" | dec. 183, 336 | `brief_lint.py`
S17 | Model and effort by task per `PM_POLICY.md`. High for builds, P2+ and high-risk review | 513, 1022 | PM
S18 | One fresh reviewer per task, no pre-mortem agent, result first, no new gates, timebox side work | 1008, 130, 878, 1022 | PM
S19 | Relay every worker finding in full, decision conflicts first; check a cited decision verbatim before relaying a question | mem. relay-all-findings | remembered only
S20 | Each own mistake: one line + prevention rule or gate | 10-17 (archive) | mem. pm-mistake-log
S21 | Scout audit for forgotten plan items once per wave and before a long away | 10-28/30 (archive) | `audit_brief.md`
S22 | Audit: Haiku 5.5 high `scout`, one-shot read-only; daily while active + before GPU rounds; met/not met/cannot tell + evidence; PM verifies "not met" | 2026-10-29 (verbatim: archive), 1084 | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; absent key refused | dec. 315, 457 | config sweeps; G3 `test_src_no_literal_tables.py`
S24 | Live files within their char budgets; repo text English, user replies Vietnamese | dec. 165, 263 | `doc_budgets.json` via `session_context.py`
S25 | Facts from the store or run record, never memory; references 0 = pipeline bug | 10-18 (archive) | G1 `preflight_check.py` `references_zero`
S26 | Supervisor every 45 min while work is active, never 120 | mem. supervisor-cadence-45 | `pm_invariants.py`
S27 | No hardcode to pass, nor as checker: anything that may vary = config or model; no per-language rules | dec. 589, 11-07 | language table ratchet
S28 | A status request also refreshes `tasks/STATUS.md` | mem. stay-on-flow | remembered only
S29 | Wait for the user only on a key decision, else keep working | 10-28 (archive) | remembered only
S30 | Prefer the ambitious, experiment-proven option over the safest; budgets, gates, S01 stay | dec. 567 | remembered only
S31 | No fix loops: root cause + full audit of the bug class BEFORE any fix; one complete fix; goal = both flows end to end | dec. 568 | `brief_lint.py` RCA
S32 | MANDATORY disk economy: data, models, worktrees in place; scratch = changed files; > ~1 GB: size first; no repeated large rewrites/re-reads; delete `.tmp` after use; few workers; report GB written | 11-16 (archive) | footer item 17
S33 | Numbers, not assumptions: each claim cites a measured value + source; unmeasured = "unmeasured" + planned measurement | 11-22 (archive) | footer item 3
S34 | Evidence first. Attribute to model, pipeline, both or unknown. Measure accepted limits. Fix only goal/core blockers. Never defer hard work. Quantify blockers | 11-29 (archive), 1031 | remembered only
S35 | Check before acting, never assume; every repeated failure gets a gate | 11-30 (archive) | `.tmp/pm-scripts/dispatch_check.py` before each worker start/send, agy cell
S36 | Claude leads (1043). Keep one list (task, owner, deadline from `Get-Date`, done time), status and resume point current at each wake and task change. Report to the user and coordinate shared GPU use per S07 | 1021, 1024 | `.tmp/pm-state/next-tasks.md`
