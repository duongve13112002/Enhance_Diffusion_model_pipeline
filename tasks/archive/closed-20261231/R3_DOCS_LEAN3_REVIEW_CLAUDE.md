> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DOCS-LEAN3 review (opus-docslean3-rev)

Reviewer `opus-docslean3-rev` (Claude Opus 5.5, effort high), single pass (decision 112). Branch `r3-docslean3-20261012` at `e4513d7f`, base `4ed49102`. Old files were taken from `git show 4ed49102:<path>`. Scratch was `.tmp/rev/` (deleted).

**Verdict: RETURN.** There are 7 blocking P2 findings, and every fix is a short text restoration that fits the budgets: CLAUDE 23,996/27,000, LESSONS 17,496/20,000, PM_POLICY 12,496/14,500. Mechanics, the DECISIONS_INDEX archive, recall and the STATUS pending items are clean.

## Findings

| # | Sev | File:line | Old text (base) | New text | Concrete wrong result | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P2 | `tasks/LESSONS_LEARNED.md:9-65` | Prevention clauses in the old digest, see the list below | Absent from the live digest and from every live file (`git grep -F`, archives and task files excluded); only `archive/LESSONS_LEARNED-digest-to-20261012.md` has them | The digest is the mandatory pre-task read. Example: an agent resumes a `calibrating` WP8 baseline, or runs another agent's test file during a live run, without breaking any live rule. Brief item 3 requires that every prevention rule is kept. | Restore the clauses (about 2,000 characters) |
| F2 | P2 | `tasks/AGENT_BRIEF_FOOTER.md:12` (rule 8) | "never recurse through links/junctions" | "never recurse through links" | Junctions are not symlinks on Windows: `os.walk(followlinks=False)` enters them (LESSONS:50). A cleanup that follows the footer literally can delete through a junction into `models/` or `.venv/`. This is a data-loss class, which always blocks. | Restore "links/junctions" |
| F3 | P2 | `tasks/PM_POLICY.md:74` (section at :72, Claude-scarce mode) | "Ordinary: Gemini reviews Codex work, Sol 6.1 reviews Gemini work. High-risk: fresh Sol 6.1 plus Gemini, Opus 5.5 once on the final integration candidate. A task bound for a Claude rung moves to the next Codex rung; Fable stays unused." | "Gemini reviews ordinary work; high-risk work gets a fresh Gemini review, Opus 5.5 once on the final integration candidate ... Codex-rung routing (209): archive" | The rewrite invents routing the user never decided: no DECISIONS_INDEX row authorises it (135 and 209 do not; 243 covers Gemini quota only). High-risk work gets a single same-family reviewer, contradicting CLAUDE.md s13 "two for high-risk work". "Fable stays unused" is dropped, so scarce mode now lets the PM spend Fable. | Keep "Fable stays unused". Write the second-reviewer gap left by 209 as "PM decision pending user review" instead of new routing. |
| F4 | P2 | `tasks/PM_POLICY.md:67` | "(user-owned; ...) The PM never handles or changes the account" | "(no `.secrets/`...) The PM never handles the account" | The PM may now change the restricted `agy-runner` account (groups, ACLs, password) without breaking a rule. This weakens an authorization boundary. | Restore "user-owned;" and "or changes" |
| F5 | P2 | `tasks/PM_POLICY.md:22` | "Historical records keep the model names that ran; earlier GPT-5.6 and GPT-6 Luna evaluation artifacts are not relabelled." | Dropped; archive only. Decision 209 ended Codex use; it did not supersede this evidence rule. | A cleanup could relabel historical evidence model names, which corrupts evidence provenance. | Restore the sentence, or move it with a link to a live file |
| F6 | P2 | `tasks/STATUS.md:36` | Row: "label patch F2 applied `db574d4e` (its four hash-scoped reports regenerate in the requalification window)", plus bullet old:70 "the four `knowledge_api.py` hash-scoped reports regenerate once in the requalification window" | "label patch F2 `db574d4e`" | An open requalification action is lost: the window can close with four stale reports. `R3_KNOWLEDGE_IMPORT_TASK.md:272` mentions it only as an option. | Restore "(its four hash-scoped reports regenerate in the requalification window)" |
| F7 | P2 | `tasks/archive/R3_DOCS_LEAN3_RULES_MAP.md` rows 257-393, 207 | The map is the equivalence evidence | It counts `archive/PM_POLICY-to-20261012.md` as a valid "after" location | Over 60 PM_POLICY sentences are classed "verbatim" because the archive contains them, not the live file. This is a false pass that hid F3-F5. | Exclude `archive/` from the "after" search, regenerate the map and classify each row by hand as live, linked live, or superseded (with decision N) |
| F8 | P3 | `CLAUDE.md:112ff` / `tasks/PM_WORKFLOW_RULES.md:17` | s13: "Never claim a model or effort not explicitly set; report an unavailable or lowered model, effort or skill" | Now only in the PM-only file | Workers lose the explicit reporting duty. It is partly covered by LESSONS:9, "never record an unverified model as the one that ran". | Add the sentence back to CLAUDE.md s13 "Role and state" (about 100 characters) |
| F9 | P3 | `CLAUDE.md:88` | "generation/editing must reach" | "reach" | The obligation now reads as a description | Restore "must" |
| F10 | P3 | `tasks/AGENT_BRIEF_FOOTER.md` | Rule 1: "assert import origin first". Rule 6: "subprocess/multi-process tests", "diagnose and report", "(Windows CPython 3.12.10 access violations)". Rule 13: "short", "soon". | Words dropped | The rules lose precision | Restore the words |
| F11 | P3 | `CLAUDE.md` s7, s9, s10, s13, header | "Treat ... as CPU-only"; "moved content is archived verbatim"; "keep or explicitly migrate and document it"; Editors "implement"; "exact command/input/probe"; "unless it fails for another reason"; "(neither points to the other)" | Shortened | The rules lose precision. "Condenses or archives verbatim" and the template partly cover these. | Restore "document", "command/input/" and the miss exception |
| F12 | P3 | `tasks/PM_POLICY.md` | "keep caches until accepted and no follow-up is expected"; workflow_metrics baseline "(last 10 workers before the guard)" | Clauses dropped | Caches may be purged too early; the metric loses its baseline definition | Restore both |
| F13 | P3 | `tasks/STATUS.md` | FIX-282-A residuals included "scene jitter"; LINTFIX `.flake8` F401/F402 "until the next requal" | Omitted | Both are still recorded in linked files (`R3_FIX282_EDIT_TASK.md:460`, `.flake8:6-10`) | Optional |
| F14 | P3 | `tasks/archive/R3_DOCS_LEAN3_RULES_MAP.md` | - | 21 relative links resolve from the root, not from `tasks/archive/` | Broken links in the archive | Prefix them with `../../` or leave them as code spans |
| F15 | P3 | `tasks/AGENT_BRIEF_FOOTER.md:6` (rule 2) | - | "Never ... edit PM-owned STATUS/DECISIONS_INDEX" while "Breaking a rule fails the handoff" | Any brief that assigns those edits, like this one, cannot be completed without failing | Add ", unless the brief names the file and the edit" to the PM-owned clause only. Keep the `.secrets/` and `.git` prohibitions absolute. |

**F1 list** (old digest line: clause). Restoring the bold clauses is required; the rest should be restored or merged.

- **13: "When appending a numbered decision item, anchor on the end of the last item and grep the numbers afterwards for ascending order."**
- 16: "read the repository skills (`config-audit`, `handoff-report`) before assignment".
- **17 (whole lesson): "Keep child `PYTHONPATH` exactly the source root when a peer binds its origin to it; load owned pytest plugins through the runner's `sys.path`; prove one spawned-peer startup before a wide selection."**
- 28: "do not replay valid mutants only to change a reporting predicate".
- 32: "type and mock Linux ownership explicitly on Windows (test-owned POSIX constants, mypy for win32 and linux)".
- **33: "run the suite in a fresh worktree without ignored artifacts before relying on it".**
- 34: "annotate nested fault tables", "assert ambiguous lexical anchors".
- **43: "Before any WP8 resume read the family's baseline status (never resume a `calibrating` baseline); order `import-scores` and `seal` before `select-dilation`; check every receipt's terminal stop reason against the report allowlists before a create-only seal. Qualify the default route at the geometry the generator produces; preflight each route's envelope before the call."**
- **44: "Size a batch window from the arrival gap measured under the real transport." "Bound worker startup separately from inference." "Measure RSS, load time, imported modules and cache writes of state added to a parent process first."**
- **45: "A pinned pipeline's resize or clamp branch may not run for list inputs: trace the call with the adapter's exact input type before relying on it."**
- 41/42: "in Python mode with an explicit bytes encoder, so a metadata failure never discards GPU output"; "grep and run the composition check".
- **50: "a count-only ledger check does not make evidence content-blind".**
- **58: "a reply must be the one asked for"**; "read installed stdlib wrapper source".
- **59 (whole lesson): "A child writes one bounded redacted diagnostic line before returning a collapsed error; deterministic request validation runs in the parent before spawning."**
- 60/64: "report locked directories"; "(separate basetemp and TEMP per reviewer)".
- **65: "do not run another agent's test file during a live run".**
- Detail drops: "log projected length", "measuring the output", "one verdict for every consumer", the peer-layer list "(evaluation-only, evidence-bound production, cloud policy, geometry)", "pin the old capability where the old path is tested", "emulate the clock's exact float representation", "first check the unmutated selection passes in the same environment".

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| CLAUDE/AGENTS rule equivalence | F8, F9, F11; the rest is equivalent | Own normative-sentence diff: 82 changed sentences, each traced. Moved text was checked in PM_WORKFLOW_RULES, EDITOR_VLM_RULES:5-8, PLATFORM_GPU_RULES:5-8, AGENT_TASK_TEMPLATE:41/49, gpu-execution:95 and CPU_GPU_TEST_PLAN:102. |
| Footer equivalence | F2, F10 | Word diff against base |
| PM_POLICY equivalence | F3-F5, F12 | Manual word diff, because the map rows are vacuous (F7). The Codex-only rows are correctly superseded by 209: ladder, quota, Sol triage, Astra, footer row 247. |
| STATUS preservation | F6, F13; otherwise OK | FIX-282 A/B residuals, REF-VERIFY, CORRECT-HTTP R-2, the pending-user-review section (quantity caps, FIX-282-B, REF-VERIFY, 283-291, CI sharding, PRES-REPORT) and the running rows 16/19 are all kept |
| LESSONS | F1. The FIX-282 merge-test lesson is present (LESSONS:25) | Segment-similarity script plus `git grep` of live files |
| DECISIONS_INDEX | OK | Rows 201-250: 50 old rows equal 50 archived, byte for byte. None remain live. Rows outside 201-250 are unchanged; no new rows. The pointer row links to `archive/DECISIONS_INDEX-201-250.md`. |
| recall.py | OK | A scratch build gave 128 files and 4,573 chunks. Searching decision 232's text returns `archive/DECISIONS_INDEX-201-250.md:38`, and "Fable stays unused" returns `archive/PM_POLICY-to-20261012.md:76`. |
| Mechanics | OK | `cmp` identical. One `## Non-negotiable gates`, one `**Configuration audit gate.**`, `## 1.`-`## 13.`. Live links all resolve. Archive links are `tasks/`-relative by documented precedent (except F14). Sizes (characters, LF): CLAUDE 23,996; STATUS 15,429; LESSONS 17,496; PM_POLICY 12,496; DECISIONS 24,336; footer 3,392; CODEX_JOBS 2,303. All are within budget and target. |
| Footer rule 2 | F15 (P3) | The conflict is real. The clause is recommended. |

## Checks and not_run

- Ran: `git diff`/`git show` (read-only), own Python probe scripts (`-I -B`, project `.venv`), `git grep -F` sweeps, and `recall.py build/search` with `--db` under `.tmp/rev/`.
- not_run: pytest (no code changed; the author ran the doc-hook tests); ruff/mypy (no Python changed); mutants (not applicable).

## Handoff

- **Current status:** review complete, verdict RETURN.
- **What was already done:** full equivalence pass over CLAUDE/AGENTS, the footer, PM_POLICY, STATUS, LESSONS and DECISIONS_INDEX; mechanics, links, sizes and recall verified.
- **What the next agent must do:** fix F1-F7 (P3 fixes are optional) in one attempt and regenerate the rules map without archive destinations. Re-review only that delta.
- **What must not be repeated:** the DECISIONS_INDEX byte comparison, the recall check, and the size and heading checks, unless those files change.
