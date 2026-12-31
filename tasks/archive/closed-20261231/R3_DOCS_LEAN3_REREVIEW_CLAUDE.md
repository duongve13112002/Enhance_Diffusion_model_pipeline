> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DOCS-LEAN3 delta re-review (opus-docslean3-rerev)

Reviewer `opus-docslean3-rerev` (Claude Opus 5.5, effort high), decision 112 step 4. Branch `r3-docslean3-20261012` at `876eed7b` (attempt 2); attempt 1 `e4513d7f`; base `4ed49102`. Round 1: [R3_DOCS_LEAN3_REVIEW_CLAUDE.md](R3_DOCS_LEAN3_REVIEW_CLAUDE.md).

**Verdict: ACCEPT.** F1-F7 are fixed, and the rule 2 clause matches the recommendation. The checker found no rule still dropped or weakened. Mechanics are clean. The three new notes are P3 and nonblocking.

## Listed findings

| # | Status | Evidence |
|---|---|---|
| F1 | Fixed | Every bold clause is live: LESSONS:13 (numbered item), :17 (child `PYTHONPATH`), :33 (fresh worktree), :43 (WP8 resume, `calibrating`, seal order, route geometry), :44 (arrival gap, worker startup, RSS), :45 (pinned resize branch), :50 (count-only ledger), :58 (reply asked for, stdlib wrapper source), :59 (child diagnostic line), :65 (another agent's test file). Every non-bold item and detail drop from the F1 list is also back (:16, :18, :19, :20, :21, :23, :28, :29, :32, :34, :42, :57, :63). |
| F2 | Fixed | Footer rule 8 says "never recurse through links/junctions". A word diff of the footer against `4ed49102` shows only two changes: the Codex sentence in rule 10 is gone (209), and the rule 2 exception was added. |
| F3 | Fixed | PM_POLICY:75 is the base paragraph restored verbatim, including "Fable stays unused". The invented one-Gemini routing is gone. PM_POLICY:77 states that the Codex routing cannot run and asks a pending question (see task 3 below). |
| F4 | Fixed | PM_POLICY:68: "(user-owned; ...)" and "never handles or changes the account". |
| F5 | Fixed | PM_POLICY:22: the rule against relabelling historical model names is restored verbatim. |
| F6 | Fixed | STATUS:36: "label patch F2 applied `db574d4e` (its four `knowledge_api.py` hash-scoped reports regenerate in the requalification window)". |
| F7 | Fixed | The map has 1,018 rows. 78 rows point to `tasks/archive/`, and all 78 are class `status-history (165)` (rows of other classes pointing to the archive: 0). Spot checks: row 350 links/junctions → footer:12; row 421 relabel → PM_POLICY:22; row 521 user-owned → :68; row 546 Fable → :75. All 24 `superseded (209)` rows name Codex-only text and the live remainder. |
| Rule 2 | Matches | ", unless the brief names the file and the edit" applies to the PM-owned clause only. Semicolons separate it from the `.secrets/` and `.git` clauses, so those two stay absolute. |
| F8-F15 (P3) | Fixed | CLAUDE.md s13 restores the model and effort claim sentence. The text restores "must reach", "implement", "command/input/probe", "unless it fails for another reason", "(neither points to the other)", "Treat ... as CPU-only", "document it" and "moved content is archived verbatim". The footer restores its precision words. PM_POLICY restores the cache clause and the metrics baseline. STATUS restores "scene jitter" and the `.flake8` action. The map has 0 broken links. |

## New notes (nonblocking)

| # | Sev | File:line | Observation | Suggested fix |
|---|---|---|---|---|
| N1 | P3 | `tasks/PM_POLICY.md:77` | The pending question names only the second high-risk reviewer. The restored PM_POLICY:75 also routes ordinary Gemini work to Sol 6.1, which has ended. While Claude is scarce, ordinary Gemini work therefore also has no runnable reviewer. | Widen the question to "reviewers for Gemini work, and the second reviewer for high-risk work". |
| N2 | P3 | `tasks/STATUS.md` | CLAUDE.md s2 requires a "PM decision pending user review" item to be logged in STATUS. The PM_POLICY question is not there (`grep -i scarce tasks/STATUS.md` returns nothing). The implementer could not add it under footer rule 2. | The PM adds one line to the STATUS pending-user-review section at integration. |
| N3 | P3 | `tasks/archive/R3_DOCS_LEAN3_RULES_MAP.md` row 507 | "on a limit substitute per decision 136" is classed `superseded (209)`, but the rule is live at PM_POLICY:61. This mislabels the row; it does not lose the rule. | Optional: reclass the row as `condensed`. |

LESSONS is at 19,977 of 20,000 characters. The next new entry must fold or archive in the same change, which the existing rule already requires; this is not a finding.

## Task 2: restored rules, checked against the base

My clause checker (`.tmp/rerev/check.py`, now deleted) took every clause of 4 words or more from the base versions of CLAUDE.md, the footer, PM_POLICY, LESSONS and STATUS. It looked for each one in the live `.md` files only: `tasks/archive/` and `tasks/R3_DOCS_LEAN3_*` were excluded.

Clauses not found verbatim: CLAUDE 59, footer 3, PM_POLICY 50, LESSONS 16, STATUS 85. I traced each one by hand:

- **CLAUDE:** each clause is either reworded in place or moved to a file named in round 1. I re-grepped these destinations: EDITOR_VLM_RULES:5-7 (Qwen-Image-2.1, model loading with "filename/extension is not format detection", simulation with Qwen failure evidence); PLATFORM_GPU_RULES:7-8 and :11 (sharding, smoke metadata); PM_WORKFLOW_RULES:9 (residuals proven fail-closed).
- **Footer:** only the two Codex sentences (209) and the rule 2 change.
- **PM_POLICY:** only Codex, Luna, Sol or Astra text (209) and dated headings. Every Claude-only budget, the 136 substitution, `get_usage`, the heartbeat, the Gemini digest, the advisory rule, the Gemini one-line prompt and the requirements register are live.
- **LESSONS:** only rewordings ("includes the finally block" became "first in the `finally` block") and header text.
- **STATUS:** completed-work history, verbatim in `archive/STATUS_R3_2026-10-12.md`. The open actions are live: the requalification row, Qwen 1536, quantity-caps evidence staleness, planner-hashed staleness, the `knowledge_api` reports and the `.flake8` drop.

**Result:** no safety, authorization or prevention rule is dropped or weakened.

## Task 3: the PM_POLICY pending line

PM_POLICY:77 reads "PM decision pending user review: while Claude is scarce, who is the second reviewer for high-risk work (CLAUDE.md section 13)?" It is phrased as a question, and the line before it says "no decision has replaced it". It is labelled as pending, not as a rule. For its scope, see N1.

## Task 4: mechanics

| Check | Result |
|---|---|
| Byte identity | `cmp CLAUDE.md AGENTS.md`: identical |
| CI heading check | The `cpu-ci.yml:190` assertion passes when run locally: byte identity, `## Non-negotiable gates`, `**Configuration audit gate.**`, and the template has `### Configuration impact` and `### Configuration audit`. Sections `## 1.`-`## 13.` are in order. |
| Links | 0 broken relative links across CLAUDE, STATUS, LESSONS, PM_POLICY, the footer, the new LESSONS archive, the rules map and the task file |
| Sizes (characters, LF, no CRLF) | Each file against its attempt-2 limit: CLAUDE/AGENTS 24,335 / 24,500; STATUS 15,702 / 16,000; LESSONS 19,977 / 20,000; PM_POLICY 13,404 / 13,500; footer 3,663 / 3,700. DECISIONS_INDEX is 24,336 and unchanged. All are within the `doc_budgets.json` limits. |

## Checks and not_run

- **Ran:** read-only `git diff` and `git show`; `cmp`; two probe scripts through `test_slot.py` (project `.venv`, `-I -B`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`); `git grep` sweeps.
- **Process note:** one diff copy (`lessons.diff`) was written by mistake to the session scratchpad outside the project, and deleted right away. Scratch `.tmp/rerev/` is deleted.
- **not_run:**
  - pytest: no code changed, and the author's 108 doc-hook tests ran on these bytes.
  - ruff and mypy: no Python changed.
  - mutants: not applicable.
  - recall build and the DECISIONS_INDEX comparison: unchanged since round 1, so not repeated.

## Handoff

- **Current status:** the delta re-review is complete. Verdict: ACCEPT.
- **What was already done:** F1-F7, rule 2 and the P3 fixes are verified. The base clause sweep against live files found no lost rule. Mechanics are verified.
- **What the next agent must do:** the PM may apply N1-N3 (optional), add the scarce-mode question to STATUS (N2), then commit and push.
- **What must not be repeated:** the clause sweep, the mechanics checks and the map audit on these bytes.
