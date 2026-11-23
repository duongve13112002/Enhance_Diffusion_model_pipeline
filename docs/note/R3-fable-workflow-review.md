# R3-FABLE-REVIEW part (b): agent-workflow bottlenecks and forgetting

Role `fable-review` (Claude Fable 5.1, effort high, read-only). 2026-10-15. Builds on `.tmp/research/R3-tool-audit.md` (F-01..F-22, R1-R14, P-01..P-16); those findings are referenced by ID, not repeated. Nothing here is applied (decision 350). Labels: `verified` = read in a file, log or transcript at the cited place; `hypothesis` = inferred or a proxy count.

## Step 0

**Unknowns and failure modes**

- U1. The PM transcript is one session (`96764d52`, 469 MB, 2026-09-24 to 2026-10-15) with 135 compaction boundaries; intent and what each compaction dropped are not recoverable, only proxies (re-reads, user complaints).
- U2. 262 of 295 cli-job directories have no stream log (tool audit U1); turn timing covers the 34 workers with logs.
- U3. User re-ask counts are proxies (phrases such as "nói nhiều lần", "hỏi lại") and include the PM quoting the user.
- U4. Gemini `agy` job outcomes are not summarised anywhere (307 job files, 868 result files); failure and rerun rates are unknown.
- U5. Whether the PM reads a worker's report file or only its ≤10-line final reply is visible only in the relay incident of 2026-10-15, not in general.

**Ranked questions (proposed answers in section 6)**: Q1 may a worker's final reply carry a full findings index even above the 10-line cap (decision 244)? Q2 may the SessionStart hook run `git branch --no-merged` and `git worktree list` (read-only Git) and inject the result? Q3 should decisions 153-300 move verbatim to the archive with a one-line pointer so DECISIONS_INDEX and the memory topic fit their budgets? Q4 may Step 0 of read-only and `trivial` tasks be auto-acknowledged by the supervisor instead of waiting for a PM turn? Q5 may the PM compact manually at task boundaries below the 400K autocompact point (memory `pm-autocompact-400k`)?

**Plan**: (1) measure from transcripts and logs; (2) bottleneck table; (3) forgetting analysis and memory-layer comparison; (4) proposals with approval flags; (5) conflicts. Finish: every row labelled, scratch under `.tmp/fable-workflow/` deleted, this report kept.

## 1. Measurements (read-only)

| Measure | Value | Source |
|---|---|---|
| PM session span and size | 1 session, 21 days, 469 MB | `96764d52...jsonl` first/last timestamps |
| Compaction boundaries / continuation summaries | 135 / 110 (about 6.4 per day) | `compact_boundary`, "This session is being continued" counts |
| Mentions of `DECISIONS_INDEX.md` / `pm-continuation.md` / "Step 0" in the PM transcript | 5,178 / 3,405 / 2,175 | grep counts (re-reads after compaction, `hypothesis` for cause) |
| `recall.py search` / `recall.py build` in the PM transcript | 398 / 237 | grep counts |
| User re-ask proxies | "nói nhiều lần" 40, "hỏi lại" 52, "(ko\|không) cần hỏi" 16, "đã trả lời" 26 | grep counts, `hypothesis` (includes PM quotations) |
| Live documents over budget | `DECISIONS_INDEX.md` 38,826 > 35,000; memory `MEMORY.md` 3,057 > 3,000; `r3-decisions.md` 3,978 of 4,000 | `wc -c`, `doc_budgets.json` |
| PM memory | 33 topic files, about 68 K characters; `r3-decisions.md` covers decisions 153-291 only | memory directory listing, `MEMORY.md:11` |
| CLI workers with logs | 34 workers, 83 turn logs, 15 single-turn workers, p50 2 turns, p90 5 | `.tmp/fable-workflow/turns.py` |
| Worker turn durations | turn 1 p50 10.0 min, p90 36.3 min; any turn p50 10.0, p90 47.5; 18 of 34 first turns ≤ 10 min (Step 0 only) | same script (82 of 83 logs carry a `result` event; end = file mtime, start = end − `duration_ms`) |
| PM reply gap (idle worker waiting for the PM) | after turn 1: p50 4.4 min, p90 66.6 min (n = 19); any turn: p50 10.3, p90 55.6 (n = 48); 4 gaps over 60 min, none over 180 | same script |
| Worker cost (max `total_cost_usd` per worker) | p50 USD 5.4, p90 17.8, sum 346.6 over 34 logged workers | same script (`verified` as logged; the field is cumulative per session) |
| Unmerged accepted branch | collector accepted 2026-10-10, merged 2026-10-15 (5 days) | `.tmp/pm-state/branches.md:13` |
| Worker final reply size | `fable-review/001.result.md` 1,461 chars for a 25 K-char report; `opus-tool-audit/001.result.md` 2,499 chars | `wc -c` |
| Gemini jobs / results | 307 / 868 files | directory counts |

## 2. Bottleneck table

| ID | Bottleneck | Evidence | Cost | Root cause | Fix | Label |
|---|---|---|---|---|---|---|
| W-01 | PM compaction every few hours in one 21-day session | 135 boundaries; PM thresholds 300K/350K (`settings.local.json:24`), autocompact 400K (memory `pm-autocompact-400k`) | Each compaction keeps a summary only; re-reads of DECISIONS_INDEX (5,178 mentions) and the continuation note (3,405); in-flight worker state lost (the 2026-10-15 relay miss happened after a compaction, `hypothesis`) | Compaction is triggered by size, not by task boundary; the snapshot hook records git status and busy workers but not the PM's current intent list | WP-01 manual compaction at task boundaries with a focus prompt; WP-02 PreCompact snapshot gains an "in-flight intents" section the PM maintains | verified (counts) / hypothesis (loss) |
| W-02 | Shell output fills the PM context | Tool audit F-12, F-22; 816 `Get-Content` reads of task `.output` files | Earlier compaction (W-01), truncated results | No router hook; habit | Tool audit P-12; plus WP-03: the PM reads worker results with `Read` on `NNN.result.md` and the report file, never the stream log | verified (audit) |
| W-03 | Worker results reach the user incomplete | User: "nãy tui thấy bạn miss result fable 5.1 trả về"; memory `relay-all-findings` (2026-10-15); result.md 1,461 chars vs report 25 K | Six findings (F-13, F-18, F-19, F-21, F-22, F-23) not relayed, two conflicting with decisions 346/349 | Footer rule 11 (decision 244) caps the final reply at about 10 lines; the PM summarised from the reply, not the report; no required "findings index" in the handoff | WP-04: handoff-report skill requires a findings index (ID, severity, one line each) in the result even when it exceeds 10 lines, and the PM relays that index verbatim (Q1) | verified |
| W-04 | Reviewer verdicts built on committed files only | Fable F-10 ("count set missing") was wrong: the ignored `configs/**/r3-count-*-run.local.yaml` bind `set_sha256 8bdbd364` (`docs/note/R3-fable-pipeline-review.md:185`); the reviewer recorded `recall.py` as `not_run` | One wrong P1 finding relayed to the user; a correction round | The brief listed `src/` and `configs/` but not the ignored evidence paths (LESSONS digest line 16 requires "exact handoff paths for ignored evidence"); recall skipped under context pressure | WP-05: template field "Ignored evidence paths" (mandatory for review briefs); WP-06: reviewers log their `recall.py search` queries in the report, `not_run` is not allowed for a reviewer | verified |
| W-05 | Accepted branches sit unmerged | `branches.md:13`: accepted 2026-10-10, merge ordered 2026-10-15 by decision 349; ledger file created only on 2026-10-15 | 5 days of drift (12 imports, 7 modules drifted per the branch audit), a merge worker | "Check at session start" is an instruction; nothing lists unmerged branches automatically | WP-07: SessionStart hook appends `git branch --no-merged <batch>` and `git worktree list` to the injected context (read-only Git, Q2) | verified |
| W-06 | Live documents over budget | DECISIONS_INDEX 38,826 > 35,000; MEMORY.md 3,057 > 3,000; `r3-decisions.md` at 3,978 of 4,000 | Session start warns every time; the decision topic cannot take decisions 292-351, so they live only in the index and in one 1,500-character line of the continuation note | Budget check reports, never blocks; archiving is manual | WP-08: archive decisions 153-300 verbatim, keep a pointer row; WP-09: `recall.py build` also writes `settled.md` (keyword → decision number → one line) under 4,000 chars and the memory topic links it instead of copying (Q3) | verified |
| W-07 | Decisions re-asked | Re-ask proxies (section 1); memory `references-approved` ("never ask again") and continuation line 10 exist because of repeats | User time; trust | Settled points are spread over four layers (index, memory topic, continuation line, STATUS) with no single keyword lookup; recall needs `build` first (237 builds) | WP-09 settled index; WP-10: SessionStart injects the settled index head (within `MAX_INJECT_CHARS` 8,000) | verified (layers) / hypothesis (count) |
| W-08 | Step 0 round trip and review rounds add latency | 34 workers, 83 turn logs: 15 single-turn; p50 2, p90 5 turns per worker; the PM wakes on supervisor events or a 45-60 min heartbeat (`pm-supervisor.ps1:1-13`, PM_POLICY:41) | Measured: 18 of 34 first turns end within 10 min (a Step 0 reply), then the worker idles p50 4.4 min but p90 66.6 min for the PM's answer; across all turns p90 55.6 min, 4 waits over an hour. The wait is the cache window (1 h): a p90 wait past the hour rewrites the worker context (`PM_POLICY.md:32-33`) | Decision 336 requires the PM to read every Step 0; the supervisor `-ExitOnEvent` wake exists but the PM is often in another long turn or at a heartbeat | WP-11: read-only and `trivial` tasks skip the wait (336 already exempts read-only); WP-12: the supervisor posts an inbox note "Step 0 ready: <worker>" so the PM answers it in its next turn, not at the heartbeat (Q4) | verified (timings from logs; mtime-based, ±1 poll) |
| W-09 | Per-task agent count | Hazard pipeline: Haiku scout, Gemini pre-mortem, implementer, Haiku checker, fresh reviewer, delta re-review (`PM_POLICY.md:53-54`) | Up to 6 sessions per task; each new session rewrites about 44 K cached context tokens (`PM_POLICY.md:42`) | Roles split by model tier rather than by cache | WP-13: reuse one Haiku session for scout and checker within the cache hour; Gemini pre-mortem only for high-risk (already the rule, restate in the brief template); measure with `workflow_metrics.py --read-weight 0.1 --write-weight 2.0 --last 10` | hypothesis |
| W-10 | Worker compaction loses in-flight detail | Worker nudges at 120K/150K, compaction near 200K (`PM_POLICY.md:35`); this reviewer was nudged at 177K twice; the task file is the only recovery | A worker that compacts mid-build repeats reads; a report written late is lost on a crash | The nudge asks the worker to write the task file; no worker PreCompact snapshot | WP-14: cli_worker settings add the PreCompact hook writing a "progress" section into the worker's task file (hook change) | verified (settings) / hypothesis (loss) |
| W-11 | Decision recorded, configuration not updated | Haiku cap: decision 341 says 40/day; profile still 15/day (`r3-gen-8gb-correction.example.yaml:2407-2444`); user re-decided it in 351 | A review question the user had already answered | A decision row has no "applies to file" column, so the PM cannot see which decisions are unimplemented | WP-15: DECISIONS_INDEX rows get an `applied` column (file or `pending`); session start lists `pending` rows | verified |
| W-12 | Memory topics duplicate rule files | `multi-agent-policy`, `token-economy`, `step0-plan-first`, `cli-workers-and-caching`, `requirements-register`, `quota-and-modes` restate CLAUDE.md, PM_POLICY and PM_WORKFLOW_RULES | Index over budget; two copies drift (the `cli_worker` MCP docstring drift, tool audit F-21, is the same class) | Memory used as a second rulebook | WP-16: keep in memory only user preferences, agreements and "why" notes; rules stay in the tracked files; merge list in section 4 | verified |
| W-13 | PM transcript 469 MB | single session file | Slow resume and larger compaction summaries (`hypothesis`) | One session for the whole project | WP-01: new PM session per task chain after a clean continuation note (the SessionStart injection already covers the restart) | hypothesis |

## 3. Forgetting analysis

| Incident | What was forgotten or re-asked | Where the fact lived | Why it was not recalled | Prevention |
|---|---|---|---|---|
| Relay of part (a) (2026-10-15) | 6 of 24 findings, 2 conflicting with decisions | `.tmp/research/R3-fable-pipeline-review.md` section 7 | The PM read the 10-line reply; the report was not opened before relaying; "read results, not summaries" (PM_POLICY self-check 5) is prose | WP-04 findings index; WP-03 read rule |
| F-10 count set | The labelled count set and its bound report | ignored local profiles, `git log 8bdbd364`, continuation note line 10 ("count-verifier gate ... (308, 309)") | Brief named only `src/` and `configs/` tracked files; recall skipped | WP-05, WP-06 |
| Collector branch | An accepted branch waiting for merge | STATUS (archived), branch audit §5 | No ledger until decision 349; STATUS rows archived with the sprint | WP-07 automatic listing |
| Haiku 40/day | Decision 341's cap vs the profile | DECISIONS_INDEX row 341 | No decision-to-file tracking | WP-15 |
| References approved | "24 refs approved, never ask again" | memory `references-approved`, continuation line 9 | Fixed by memory after a repeat; shows that the first ask happened because the agreement was only in the transcript | WP-09/10 settled index |
| Worker mid-task | This reviewer's own context (two nudges) | task file only after the nudge | No worker PreCompact snapshot | WP-14 |

**Memory layers today and what to do with them**

| Layer | Holds | Read when | Keep / merge / drop / automate |
|---|---|---|---|
| `CLAUDE.md` (25.8 K) | binding rules | every session, after compaction | Keep; no history |
| Auto-memory (33 topics, 68 K; index 3 K) | preferences, agreements, rule copies | session start (index), topic on demand | Drop rule copies (WP-16); keep preferences, agreements, "why"; `r3-decisions` becomes a link to the settled index |
| `pm-continuation.md` (4.9 K; injected ≤ 8 K) | agreements, NOW, running workers, auto snapshot | injected at startup/resume/compact | Keep; add "in-flight intents" (WP-02); move the settled-points line to the settled index |
| `recall.py` (FTS over index, archive, notes, STATUS, LESSONS, REQUIREMENTS) | everything tracked | on demand, after `build` | Automate: build at SessionStart and on PreCompact; emit `settled.md` (WP-09) |
| `DECISIONS_INDEX.md` (38.8 K) | decisions 1-351 | injected head (8 newest), on demand | Archive 153-300 verbatim (WP-08); add `applied` column (WP-15) |
| `LESSONS_LEARNED.md` (20 K) | prevention rules | before a task | Keep; the digest is the right shape |
| Task files and handoffs | per-task state | by the worker and the PM | Keep; require the findings index (WP-04) and the ignored-evidence paths (WP-05) |
| STATUS / branches.md | live state, branch ledger | session start | Automate the branch list (WP-07) |

External references used for the memory design (secondary sources, checked for direction only): Claude Code re-injects `CLAUDE.md` after compaction and supports PreCompact hooks and manual `/compact <focus>` at task boundaries ([cometapi guide](https://www.cometapi.com/what-is-auto-compact-in-claude-code/), [morphllm guide](https://morphllm.com/claude-code-compact)); benchmarks report that agent memory systems fail mostly on missing causality and obsolete memories reused ([AMA-Bench, arXiv:2602.22769](https://arxiv.org/abs/2602.22769); [Memora, ACL 2026](https://aclanthology.org/people/kumar-shubham/)) and that repeated compaction is rarely measured ([arXiv:2607.08032](https://arxiv.org/abs/2607.08032)). The project's design (tracked state files + recall) matches the "write-manage-read" loop of the 2026 survey ([arXiv:2603.07670](https://www.alphaxiv.org/abs/2603.07670)); the missing pieces are the automatic write (snapshots) and a forgetting-aware read (settled index with supersession), not a new memory store.

## 4. Proposals

Approval flag: **A** = needs a hook, permission or setting change (user approves one by one, decision 350); **—** = instructions or workflow only.

| ID | Type | Change | Expected effect | Risk | Proof | Flag |
|---|---|---|---|---|---|---|
| WP-01 | workflow | PM compacts manually at task boundaries with a focus prompt naming the running workers and open questions; a new PM session per task chain after a rewritten continuation note | Fewer mid-task compactions; smaller summaries | Loses the user's 400K autocompact habit (memory `pm-autocompact-400k`) | Compactions per day from 6.4 to ≤ 3 over one week; relay misses 0 | — (Q5) |
| WP-02 | hook | `precompact_snapshot.py` also copies a PM-maintained `## IN-FLIGHT` section (worker, task, next action, user questions pending) | The summary keeps the intent list | None (append-only) | Replay the hook on the current note; section present after compaction | A |
| WP-03 | instructions | PM reads `NNN.result.md` and the report file with `Read` before relaying; never the stream log | Smaller context, complete relays | — | Re-mine: `Get-Content` on `.output`/`.jsonl` ≤ 10 per 1,000 PM calls | — |
| WP-04 | instructions (skill) | `handoff-report` skill: a mandatory findings index (ID, severity, one line) in the final reply, exempt from the 10-line cap; the PM relays it verbatim with a "conflicts with your decisions" block first | Relay misses 0 | Longer replies | Next 5 reviews: user-visible list equals the report's finding IDs | — (Q1, conflicts with 244) |
| WP-05 | instructions (template) | `AGENT_TASK_TEMPLATE.md`: "Ignored evidence paths" field, mandatory for review briefs | Wrong findings from unseen local state drop | — | Brief lint rejects a review brief without the field | — |
| WP-06 | instructions | Reviewers must run `recall.py search` and list the queries in the report; `not_run` not allowed for reviewer roles | Fewer contradictions with settled points | Context cost per query is small | Report check | — |
| WP-07 | hook | `session_context.py` injects `git branch --no-merged <batch>` and `git worktree list` (bounded, read-only) | Unmerged branches visible at every start | Git call at start (20 s bound like the snapshot hook) | Hook test with a fixture repo | A (Q2) |
| WP-08 | workflow | Archive decision rows 153-300 verbatim to `tasks/archive/`, keep one pointer row | Index under budget; faster reads | None (verbatim move) | `wc -c` ≤ 35,000; recall finds archived rows | — (Q3) |
| WP-09 | tool | `recall.py build --settled` writes `.tmp/pm-state/settled.md`: keyword → decision → one line, newest supersedes older | One lookup for "is this settled?" | Keyword extraction quality | Unit test on 10 decision rows incl. a superseded pair | — |
| WP-10 | hook | SessionStart injects the settled index head within `MAX_INJECT_CHARS` | Settled points survive compaction | Injection size | Hook test | A |
| WP-11 | instructions | Briefs mark read-only and docs-only tasks `trivial` or read-only so Step 0 does not wait (336 already allows it) | Fewer idle waits | Mis-marking a file-changing task | Brief lint: `trivial` only with no `src/`/`configs/` scope | — |
| WP-12 | tool | Supervisor writes "Step 0 ready / review done: <worker>" into the PM inbox (`.tmp/pm-state/inbox`) so `ctx_nudge.py` delivers it on the PM's next tool call | Step 0 answered in the next PM turn | Inbox noise | Script test with a fake registry | A (setting: supervisor args) |
| WP-13 | workflow | One Haiku session for scout and checker per task within the cache hour; `workflow_metrics.py --read-weight 0.1 --write-weight 2.0 --last 10` before and after | Fewer fresh-session context writes | Checker sees its own scout output (fine, it is not a reviewer) | Metrics delta | — |
| WP-14 | hook | cli_worker `--settings` adds a worker PreCompact hook writing a progress block into the task file | Worker crashes and compactions keep state | Hook timeout | Hook test | A |
| WP-15 | workflow | DECISIONS_INDEX rows get an `applied` column (file or `pending`); session start lists `pending` | Decisions reach configs and docs | Column maintenance | Lint: every row ≥ 340 has the column | — |
| WP-16 | workflow | Memory: drop rule copies (`multi-agent-policy`, `token-economy`, `step0-plan-first`, `cli-workers-and-caching`, `requirements-register`, `quota-and-modes`, `no-subagents-cli-only`), keep preferences, agreements, "why" and incident notes | Index under 3,000; no drift between copies | Losing a "why" line: move it to the rule file first | Index size; `settings_drift.py`-style check (tool audit P-16) | — |

## 5. Conflicts with user decisions

- WP-04 conflicts with decision 244 (final reply about 10 lines): a findings index exceeds it for reviews with more than 10 findings. Proposed resolution: the cap stays for implementers; reviewers add the index.
- WP-01 conflicts with the user's 400K autocompact setting (memory `pm-autocompact-400k`) only if manual compaction replaces it; proposed as an addition, the setting unchanged.
- WP-11 touches decision 336 (plan read before build): no change for file-changing tasks; it only applies the existing read-only exemption more often.
- WP-07, WP-10, WP-12, WP-14 are hook or setting changes and wait for one-by-one approval (decision 350).

## 6. Proposed answers to the Step 0 questions

Q1 yes for reviewer roles only; Q2 yes, bounded and read-only; Q3 yes, verbatim archive; Q4 yes for read-only and `trivial` only; Q5 add manual compaction, keep the 400K setting.

## 7. Checks performed and not run

- Read: tool audit, CLAUDE.md, PM_POLICY, PM_WORKFLOW_RULES, footer, template (earlier), LESSONS digest, branches.md, continuation note, settings.local.json, hooks headers, recall.py header, agent definition, memory index and `relay-all-findings`, doc budgets; counts from the PM transcript and cli-job logs with `grep` and a stdlib script (`.tmp/fable-workflow/turns.py`, deleted at the end).
- `not_run`: tests, Git writes, GPU, paid calls; `workflow_metrics.py` (would have given per-worker cost; left to the PM); `.secrets/` never opened.

## 8. PM corrections (2026-10-15)

- W-06/WP-08: rows 1-310 were already archived as pointer rows; the budget overrun came from rows 311-351. The PM archived rows 311-330 verbatim (`tasks/archive/DECISIONS_INDEX-311-330.md`, commit `177639e6`); the index is now about 25 K bytes, under 35,000. WP-08 needs no further move.
- `MEMORY.md` 3,057 is a byte count; in characters it is under the 3,000 budget (em dashes are 3 bytes).
- W-05: the collector branch was merged on 2026-10-15 (`b9721b0a`).
