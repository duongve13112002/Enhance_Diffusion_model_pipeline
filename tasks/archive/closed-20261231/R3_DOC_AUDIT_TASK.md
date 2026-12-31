> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DOC-AUDIT attempt 1 (confusing or contradictory project documents)

Agent `sonnet-docaudit` (Claude Sonnet 5.5, effort high), documentation QA editor. Requirements: none new; checks the claims of CLAUDE.md section 9 (token economy), decisions 165 and 263. Configuration impact: None (documentation only; no runtime file, setting or literal touched). Research evidence: sources are the repository itself (decision rows in `tasks/archive/DECISIONS_INDEX-001-200.md` and `tasks/archive/DECISIONS_INDEX-full-to-20261011.md`, `git log`/`git blame`/`git merge-base`, `src/image_correction/contracts.py:27-28`), class: code and history inspection. No network, no model call, no git write, `.secrets/` and `data/private/` never opened.

- **Current status:** READY for PM review. 27 findings: 8 fixed here (edits in 11 non-PM-owned files), 17 proposed for the PM (exact lines below), 2 need the user (U1, U3; U2 is a confirmation).
- **What was already done:** every in-scope document read (docs/README and configs/README, docs/dependencies-and-environments, docs/model-storage and docs/gpu-execution only skimmed, see `not_run`); decision texts compared with the documents that cite them; links, file references, budgets, language and CLAUDE.md/AGENTS.md identity checked.
- **What the next agent must do:** the PM applies section "Proposed replacement lines" to the four PM-owned files (or rejects), decides the three user items, then commits. A later doc pass may take the `not_run` list.
- **What must not be repeated:** the link, budget and identity checks on the bytes below; re-deriving the decision texts (quoted here); re-reading `tasks/archive/`.

## Findings

Severity: P1 misleads into a wrong action; P2 wrong or stale fact; P3 wording or duplication. Classes: 1 contradiction, 2 unsourced or mislabelled, 3 stale, 4 ambiguity, 5 duplication, 6 language. Action: F = fixed here, P = proposed for the PM, U = needs user.

| ID | Sev | File:line | Cl | Quote (at most 20 words) | Source of truth | Action |
|---|---|---|---|---|---|---|
| F01 | P1 | `tasks/PM_POLICY.md:72`, `tools/agent-workflow/CODEX_JOBS.md:17` | 1 | "at most 4 agents plus one Gemini job" cited as "(146, 167, 168)" | Decision 233 "at most 4 CLI workers plus 1 Gemini"; PM_POLICY:36 (Slots); decision 197 (8 agents, test slots 4/2) | F: PM_POLICY line now cites 197 and 233 and points to Slots; CODEX_JOBS points to PM_POLICY (one statement). Budget 14443 of 14500 |
| F02 | P1 | `tasks/PROJECT_CONTEXT.md:39` | 1 | "Haiku 5.5 is for evaluation only (at most 60 successful calls)" | Decision 236 (2026-10-10): Haiku is a configured escalation VLM when Qwen fails, at most 3 calls per job and 20 per day; CLAUDE.md section 10 | P (line R2) |
| F03 | P1 | `tasks/PM_POLICY.md:13,20,21`; `CLAUDE.md:120` | 1 | "With Codex (default)"; "Default: Sonnet-first ... (decisions 213, 232, 233)" | Decision 209 "Codex ends"; PM_POLICY:37 "233, supersedes the Sonnet-first rule of 213 for new tasks" | U (item U1) |
| F04 | P2 | `tasks/STATUS.md:7`, `tasks/PROJECT_CONTEXT.md:14` | 1/3 | "main = release 0.23 docs (untouched since 2026-10-07)" | `git log main`: `0a32aa92` 2026-10-11 (docs/decisions), `main:CLAUDE.md` says release 0.24; `git ls-tree main` has no `dino_server`/`generation_pipeline` (no R3 code) | P (lines R3, R5) |
| F05 | P2 | `tasks/STATUS.md:8` vs `tasks/PROJECT_CONTEXT.md:15` | 1 | "user away" vs "User is present" | No source found (both in commit `28db4dd4`); decision 275 "Ok nha bạn cứ chạy" suggests away | P (lines R4, R6): keep STATUS, drop the other |
| F06 | P2 | `tasks/IMPLEMENTATION_PLAN.md:13`, `:42`, `:45` (step 4) | 1/3 | "merges into the `r3-integration-20261008` branch"; "R3 batch merge into `main`, one push" | Decisions 258-260, 270: batch branch `r3-batch-20261011` is pushed first, CI loop, merge pre-approved after green CI and GPU batch; `REQUIREMENTS.md` header "decisions through 202" | P (lines R7-R9) |
| F07 | P2 | `tasks/PROJECT_CONTEXT.md:3,16,18,20,21` | 3 | "decisions 258-263"; "CI run 2 ... in progress"; four items "not started" | Decisions 264-276 (`DECISIONS_INDEX.md:80-92`); `STATUS.md:16,18,44` (CI run 4; PRES-REPORT merged `30d60eaf`; AUTO-ADD a2 running; H200-PROFILE merged); decision 265 approved the "proposals" | P (lines R10-R14) |
| F08 | P2 | `tasks/STATUS.md:62` | 3 | "after `sonnet-kimport` lands" | `STATUS.md:42` R3-KNOWLEDGE-IMPORT "Merged ... b4c2b9ff" | P (R15) |
| F09 | P2 | `tasks/STATUS.md:39` | 3 | "Decisions 258-270" | `DECISIONS_INDEX.md` rows to 276 | P (R16) |
| F10 | P3 | `tasks/STATUS.md:68` | 3 | "INT-FIX6 recorded it fixed, decision 254: verify" | Commit `643c06ce` "GEN-RESUME A2-1 flush fix (decision 254)"; `implementation-notes.md:3042` accepted | P (R17) |
| F11 | P3 | `tasks/STATUS.md:27-28` | 3 | table row followed directly by a `##` heading | Markdown rendering (blank line missing) | P (R18) |
| F12 | P2 | `tasks/DECISIONS_INDEX.md:3` | 3 | "documentation release 0.22, 2026-10-07" | The file holds rows to 276 (2026-10-11); budget list cites 263 | P (R19) |
| F13 | P2 | `README.md:3`, `docs/README.md:3`, `docs/note/README.md:9`, `docs/note/N065-dino-service.md:3` | 3 | "pending independent review and GPU qualification"; "PM acceptance pending" | Merge `6a246acc` (in `r3-batch-20261011`); `STATUS` archive: "PREC and DINO merged into R3 integration" (`5289fe07`); GPU still `not_run` | F: wording now "merged into the R3 batch branch; GPU/evaluation not_run" |
| F14 | P2 | `tasks/REQUIREMENTS.md:90,91` | 3 | "met on branch `r3-dino-service`; INT merge pending" | Merge `6a246acc` | F |
| F15 | P2 | `tasks/REQUIREMENTS.md:7` | 3 | "`INT` = `.tmp/worktrees/r3-integration` at `1173d30`; `main` = `0858dae`" | Batch branch `r3-batch-20261011`; `main` = `0a32aa92` | F: legend now names the batch branch, says `INT` file:line cells may have moved, `main` has no R3 code |
| F16 | P2 | `tasks/REQUIREMENTS.md` status column (about 245 rows) | 3 | e.g. R-072 "planned", R-029 "missing: dev refs 0 (INT `configs/dev.yaml:270`)" | `PROJECT_CONTEXT.md:22` ("REQUIREMENTS status column are stale"); `implementation-notes.md:3066` (PRES-REPORT accepted) | P: PM refresh as one pass; only R-078/R-079 and the legend fixed (evidence verified above) |
| F17 | P2 | `docs/architecture.md:33`, `README.md:35` | 1 | "The user already has prompt enhancement and diffusion generation in an upstream service. Add correction" | `CLAUDE.md` section 10 (generation in scope, decisions 185, 188a, 200b, 202f); `docs/architecture.md:194` Generation pipeline (R3) | F: one clarifying sentence in each; no rule changed |
| F18 | P2 | about 26 labels "PM decision pending user review": `configs/README.md:13,160,169`, `docs/editors.md` (14), `docs/deployment.md` (4), `docs/upstream-integration.md:63` | 3 | "(PM decision pending user review)" | Decisions 152 "all pending PM decisions approved", 159 "all earlier PM decisions approved" | P: PM confirms each is pre-2026-10-07, then replaces with "approved, decision 159" |
| F19 | P2 | `configs/README.md:162,222,240,246,267,288`, `docs/architecture.md:105`, `docs/gpu-execution.md:52` | 3 | "PM decision pending user review" | Same; each line last changed 2026-09-26 (`git blame`) | F: "approved, decision 159" (8 lines) |
| F20 | P2 | `docs/note/README.md:9,106,27,100,30,94` | 4 | N065, N070 and N072 each name two different notes | `ls docs/note`: `N065-dino-service.md` and `N065-explicit-model-precision.md`; `N070-h200-vlm-candidates.md` and `N070-claude-provider-implementation.md`; `N072-flux2-editing-variant-h200.md` and `N072-qwen21-images-generations.md` | P: renumber to N083+ (N082 is the highest) with link updates, or keep and cite by file name; IDs are cited by tasks and decisions, so not changed here |
| F21 | P3 | README.md:19, docs/README.md:7, `tasks/DECISIONS_INDEX.md:3`, `PM_POLICY.md:3`, `PROJECT_CONTEXT.md:3`, `CLAUDE.md:3` | 4 | "Documentation release 0.15", "0.14", "0.22", "0.24", "0.25", "0.26" | No source found for a per-file numbering | U (item U3) |
| F22 | P3 | `tasks/PM_POLICY.md:20` | 4 | trailing space at line end | Formatting | F |
| F23 | P3 | `tasks/LESSONS_LEARNED.md:26` | 4 | "Every merge into INT runs the broad delta set" | `INT` is defined only in `REQUIREMENTS.md:7` | F: "the R3 batch branch" (file 19997 of 20000) |
| F24 | P3 | `tasks/LESSONS_LEARNED.md:61` vs `tasks/AGENT_BRIEF_FOOTER.md:14` | 4 | ".tmp/pm-scripts/purge_tmp.py"; footer: "tools/agent-workflow/test_slot.py" | `.tmp/pm-scripts/test_slot.py` is byte-identical to the tracked copy; `.tmp/pm-scripts/purge_tmp.py` differs from `tools/agent-workflow/purge_tmp.py` (`cmp`) | P: PM names the canonical copy of `purge_tmp.py` |
| F25 | P3 | `tasks/REQUIREMENTS.md:141` (R-155) | 1/3 | "At most 8 agents ... Codex exception enforced by scheduling (PM pending)" | Decision 197 (8 agents) vs 233 (4 CLI workers plus 1 Gemini); decision 209 ended Codex | P: status cell "met by limiter; agent slots now per 233; Codex exception void since 209" |
| F26 | P3 | `tasks/STATUS.md:22,62`, `tasks/PROJECT_CONTEXT.md:19` | 2 | "at least one image per concept: Basenji, hoopoe, Nyckelharpa; decision 257" | Decision 257 says only "approve at least Basenji, hoopoe and Nyckelharpa"; the per-concept minimum comes from R-234 ("keeps at least one admitted reference"). Earlier text "minimum Basenji 4, hoopoe 2, Nyckelharpa 3" was crawl totals (already corrected in `28db4dd4`) | P: cite "257, R-234" so the count has a source |
| F27 | P3 | `tasks/DECISIONS_INDEX.md` row 124 | 4 | "Run GitHub Actions once per plan: hold code pushes ... then one Windows plus Ubuntu run" | Decisions 118, 159, 261 (Ubuntu on every code push) and 258-260 (CLAUDE.md section 4); no row marks 124 superseded | P: append "(superseded by 159, 258-260 for push cadence)" |

Counts by primary class: contradiction 8 (F01-F06, F17, F25), unsourced or mislabelled 1 (F26), stale 12 (F07-F16, F18, F19), ambiguity or wording 6 (F20-F24, F27), duplication 0 primary (the CODEX_JOBS repeat in F01 is secondary), language 0 (all non-English text is a quoted user phrase, a proper name or a multilingual fixture, section 1 cases). Total 27; P1 3, P2 15, P3 9. Actions: fixed 8 (F01, F13, F14, F15, F17, F19, F22, F23), proposed for the PM 17, needs user 2 (F03, F21).

## Proposed replacement lines (PM-owned files; line numbers are current)

Replace the whole line unless noted.

R1 `tasks/PROJECT_CONTEXT.md:39` (F02):
`- **Settled 202c, amended by 236:** the production verifier stays Qwen; Haiku 5.5 is an evaluation provider (at most 60 successful calls, 189, 202c) and, only in the user's local and Vast/H200 profiles, an escalation VLM when Qwen fails (at most 3 calls per job and 20 per day, off in committed profiles, 236); Claude key file `.secrets/claude.api-key` (never opened by agents); end state fully automatic with false passes minimised.`

R2 `tasks/STATUS.md:7` (F04): replace `main = release 0.23 docs (untouched since 2026-10-07)` with `main = docs and decisions only (last commit 0a32aa92, 2026-10-11; no R3 code)`.

R3 `tasks/PROJECT_CONTEXT.md:14`: same replacement of `main is release 0.23 docs (untouched since 2026-10-07)` with `main holds docs and decisions only (no R3 code)`.

R4 `tasks/PROJECT_CONTEXT.md:15` (F05): `- User presence: see STATUS (mode line). Mode: Claude Code CLI workers (232, 233).` Resolve F03 first for the mode wording.

R5 `tasks/PROJECT_CONTEXT.md:3` (F07): `Authoritative compact snapshot, rewritten <date> (documentation release 0.26, decision 276).` Keep the rest of the line.

R6 (F05) if the user is in fact present, `tasks/STATUS.md:8` loses "**user away**: the PM completes R3 ... below"; if away, R4 stays.

R7 `tasks/IMPLEMENTATION_PLAN.md:13` (F06): `Requirements: [REQUIREMENTS.md](REQUIREMENTS.md) (R-IDs; decisions through 276). Every item runs on its own worktree branch and merges into the batch branch `r3-batch-20261011` after its required review (high-risk: two reviewers); R3 code reaches `main` once, at the batch merge pre-approved by decision 260 (branch CI green and GPU batch done; R-152, R-173).`

R8 `tasks/IMPLEMENTATION_PLAN.md:15` heading: `### Merged into `r3-integration`` -> `### Merged into the R3 batch branch (formerly `r3-integration`)`.

R9 `tasks/IMPLEMENTATION_PLAN.md:42` step 1 and step 4: step 1 `Review and merge the running lines into the batch branch.` (the listed lines are merged); step 4 `Code freeze: local full suite once, native-root nodes, push the batch branch, CI loop to green (258-260, 269), then the pre-approved merge into `main` (260); fix or revert on the batch branch before the merge.`

R10 `tasks/PROJECT_CONTEXT.md:16` (F07) `- **Live now:** see STATUS "Active, blocked and pending" (CI run 4 fixed; planner contract a2, AUTO-ADD a2, Vast (b) kit running).`

R11 `tasks/PROJECT_CONTEXT.md:18`: `- **Decisions 258-276:** CI go-ahead, merge pre-approval and loop (258-260, 269, 270), planner/Haiku/Vast answers (261, 262, 265, 271, 274-276), document budgets (263), step-3 items (264), curator PIN (267), workflow ideas (272), provisional AUTO-ADD and PRES-REPORT choices (273).`

R12 `tasks/PROJECT_CONTEXT.md:20`: `- **Plan step-3 items:** R3-PRES-REPORT and R3-H200-PROFILE merged; R3-AUTO-ADD + ADD-REVIEW-PAGE a2 running; all per decision 264.`

R13 `tasks/PROJECT_CONTEXT.md:21`: `- **Proposals, not decisions:** none open; planner contract (265) and the Vast tunnel exception (267, 271) are approved.` (Check the Vast exception wording against 262/265 first.)

R14 `tasks/PROJECT_CONTEXT.md:19`, `tasks/STATUS.md:22`, `:62` (F26): change `decision 257` to `decisions 257, R-234`.

R15 `tasks/STATUS.md:62` (F08): `- Curator SPA: approve the imported references (at least Basenji, hoopoe and Nyckelharpa; 257, R-234) after the import in the requalification window.`

R16 `tasks/STATUS.md:39` (F09): `Decisions 258-276` and append `Vast answers (274, 275), planner repair (276)`.

R17 `tasks/STATUS.md:68` (F10): replace `(the PM note still lists GEN-RESUME A2-1 as open; INT-FIX6 recorded it fixed, decision 254: verify)` with `(GEN-RESUME A2-1 is fixed: commit 643c06ce, decision 254)`.

R18 `tasks/STATUS.md:27/28` (F11): insert one blank line before `## Done since the code freeze`.

R19 `tasks/DECISIONS_INDEX.md:3` (F12): `(documentation release 0.26, 2026-10-11)`.

R20 `tasks/DECISIONS_INDEX.md` row 124 (F27): append `Push cadence superseded by 159 and 258-260.`

R21 `tasks/REQUIREMENTS.md:141` (F25): status cell `met by limiter; agent slots per 233; Codex exception void since 209`.

R22 `docs/note/README.md` (F20): renumber the second note of each pair (N065, N070, N072) to the next free IDs from N083, or add "(same ID as ...)" to both index rows; also update links in notes that cite them.

R23 `tasks/LESSONS_LEARNED.md:61` / `tools/agent-workflow/` (F24): name `tools/agent-workflow/purge_tmp.py` or `.tmp/pm-scripts/purge_tmp.py` as canonical and delete the other.

## Needs user

- **U1 (F03):** worker policy conflict. PM_POLICY:13/20 "With Codex (default)" and tier ladder with "never skip a tier" (CLAUDE.md:120) versus decision 209 "Codex ends after the running jobs" and PM_POLICY:37 "233, supersedes the Sonnet-first rule of 213" versus CLAUDE.md:120 "Default: Sonnet-first ... (decisions 213, 232, 233)" and STATUS:8. Proposed resolution: say that 233 (difficulty-based workers) is current, mark 213 superseded in CLAUDE.md/AGENTS.md section 13, and rewrite the ladder as the Claude-only column; I did not edit CLAUDE.md because it changes a rule (the file is also at its 27000-character cap).
- **U2 (F25/F27):** decision 197 "at most 8 agents" versus 233 "at most 4 CLI workers plus 1 Gemini": confirm that 233 is the worker cap and 197's 8 is the overall helper cap (my reading, used in PM_POLICY:72), and that 124 (hold pushes, one CI run per plan) is superseded by 159 and 258-260.
- **U3 (F21):** whether "Documentation release" is one repo-wide number (CLAUDE.md 0.26) or per file; proposal: README and docs/README say "Documentation release: see CLAUDE.md" and keep their own "what changed" history.

## Files changed

`README.md`, `docs/README.md`, `docs/architecture.md`, `docs/gpu-execution.md`, `docs/note/README.md`, `docs/note/N065-dino-service.md`, `configs/README.md`, `tasks/REQUIREMENTS.md`, `tasks/PM_POLICY.md`, `tasks/LESSONS_LEARNED.md`, `tools/agent-workflow/CODEX_JOBS.md`, and this file. `CLAUDE.md` and `AGENTS.md` unchanged (byte-identical). No PM-owned file, no `tasks/archive/` file edited.

## Checks

| Check | Command | Result |
|---|---|---|
| Budgets (characters) | Python over `tools/agent-workflow/doc_budgets.json` keys | CLAUDE 27000/27000, AGENTS 27000/27000, STATUS 13154/20000, PROJECT_CONTEXT 6221/12000, PM_POLICY 14443/14500, LESSONS_LEARNED 19997/20000, DECISIONS_INDEX 21656/35000, footer 3723/4000, agent-workflow 4869/6000, CODEX_JOBS 2134/3000 (final re-run below) |
| CLAUDE/AGENTS identity | `cmp CLAUDE.md AGENTS.md` | identical |
| Relative links | scratch regex checker over every in-scope file (outside code fences) | 0 broken (final re-run below) |
| Backtick path references | scratch checker over `tasks/ docs/ src/ configs/ tools/ ...` paths | 1 missing: `configs/claude-vlm.local.yaml` (intentionally untracked, `.git/info/exclude`) |
| Language | Vietnamese-diacritic scan of all in-scope files | only quoted user words, proper names and multilingual fixtures (section 1 cases) |
| Code constants | `contracts.py:27-28` wire schemas 0.5/0.6; `editor_contracts.py:33` prompt V06 | match README:19 |

## not_run

- `docs/dependencies-and-environments.md`, `docs/model-storage.md`, `docs/gpu-execution.md` (except line 52), `configs/README.md` (119K characters): only grepped for stale markers and dates, not read in full; the remaining 18 "pending user review" labels (F18) are unverified by line.
- `implementation-notes.md`: only the 2026-10-11 headings and the PRES-REPORT entry read; `docs/architecture.md`: lines 1-45, 132-215 read.
- `docs/note/` file contents (index only): the index rows were not compared with each note's own status.
- Whether `contracts/DATA_MODEL.md:9` and `docs/architecture.md:33` ("raw-format envelope ... is a proposal for the next reviewed schema") are stale after wire schema 0.6: schema 0.6 carries knowledge snapshot identity (`contracts.py:155,261`), not the raw-bytes envelope, so left unchanged.
- Hypothesis, mutation and unit tests: not applicable (documentation only).

## PM resolution (2026-10-11)

- Applied on the batch branch: R1-R19, R21 (R20: row 124 lives in the frozen archive, so decision 277's row records that the 124 push cadence is replaced), R23 (canonical `tools/agent-workflow/purge_tmp.py`; the stale October 1 copy under `.tmp/pm-scripts` deleted), R22 (IDs kept; the index says to cite the three shared IDs by file name, because tasks and decisions cite the IDs).
- F18: every remaining "PM decision(s) pending user review" label in Markdown whose line was last changed before 2026-10-07 now reads "approved, decision 159" (decisions 152 and 159 approved all earlier PM decisions). YAML comments were left unchanged because profiles sit in evidence hash scopes; labels dated 2026-10-07 or later stay pending.
- U1 (PM decision, syncs the rules to recorded decisions; no new rule): CLAUDE.md/AGENTS.md section 13 and PM_POLICY now say Claude Code CLI workers by difficulty (232, 233) and that Codex ended (209); 213's Sonnet-first rule is superseded per PM_POLICY.
- U2 (PM decision, from the records): 233 (4 CLI workers plus 1 Gemini job) is the worker cap; 197's 8 agents is the looser overall cap; 124's push cadence is replaced by 159, 258-260 and 277.
- U3 (PM decision): no change. README's "Documentation release" is the product documentation release with its own "What changed" history; CLAUDE.md, PM_POLICY and DECISIONS_INDEX carry rules-file revisions. Unifying them would rewrite release history for no reader benefit.
- F16 (REQUIREMENTS status column, about 245 rows): a separate refresh task after the planner and Vast merges, before the R3 merge to `main`.
