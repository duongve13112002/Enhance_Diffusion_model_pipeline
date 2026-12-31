> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HARDCODE-AUDIT: hardcoded choices in the generation and editing workflows (read-only)

## Task brief

- **Task name:** R3-HARDCODE-AUDIT (decision 313 follow-up; CLAUDE.md section 5 "No hardcoded deployment/user choices"; requirements R-073, R-253, R-254 and every R-ID a finding touches).
- **Responsible role:** two read-only auditors, `sonnet-audit-a` (constants) and `sonnet-audit-b` (logic-level choices). Each writes only its own report file.
- **Task difficulty and assigned model:** medium-hard reading task - Claude Code CLI workers, Claude Sonnet 5.5, effort high.
- **Preloaded skills:** none.
- **Objective:** the user's words (2026-10-14): "về vấn đề count này tui thấy bạn lại hard config rùi đấy bạn gọi agent check thử với workflow hiện tại cả generation và editting có cài này hardcode ko ta nếu có thì list ra nha". Example the user means: the Claude escalation day limit was the source constant `CLAUDE_ESCALATION_DAY_CEILING = 25` (`src/image_correction/claude_settings.py:40-42`, now being made configurable in R3-DAY-CEILING), and the count verifier route is fixed in code (only the local VLM route can attest a count; decision 309(3) wording "the Claude route never attests" is enforced in source, not by a configured, qualified route choice). Find every similar case in the generation and editing workflows and LIST them. Do not fix anything.
- **Current status:** not started. Worktree `.tmp/worktrees/r3-hardcode-audit` (branch `r3-hardcode-audit-20261014` from `270e2126`).
- **What was already done (PM inventory, mechanical, unclassified):**
  - `.tmp/hardcode-audit/constants.json`: 1407 module-level UPPER_CASE literal constants in `src/image_correction` (461 numeric), with file, line, value, preceding comment, uses, and `field_bound` (used as a pydantic `le=/ge=/max_length=` bound).
  - `.tmp/hardcode-audit/single-literal-fields.json`: 620 model fields typed `Literal["one value"]` (many are harmless schema discriminators; some may pin a model, provider, method or policy).
- **What counts as a finding (CLAUDE.md section 5):** a deployment or user choice fixed in source: model/provider/endpoint, device/precision, thresholds, sizes, budgets/caps, counts/limits on quantities, timeouts/retries, seeds, method/route selection (which verifier, which counter, which fallback, which pass policy), language lists, prompt or decoding parameters, quality gates; also a configured field whose value range is clamped by a source constant that is really a user choice (the DAY_CEILING pattern), and a setting with a hidden source default for a material value. NOT findings: named wire/schema constants, immutable artifact identity (pinned revisions, hashes, SDK version), bounded parser/protocol limits, real security/safety invariants (path containment, secret handling, never-fake-a-pass rules), test-only values. Be strict about "safety-bound" labels: a label does not make a user choice a safety invariant.
- **Split:**
  - **Auditor A (`sonnet-audit-a`):** classify the numeric and short-string constants in `constants.json` (skip obvious wire tokens, error codes, schema ids, prompt revision ids, hashes). Then sample inline numeric literals in function bodies of the generation and editing flows (keyword arguments like `timeout=`, `max_*=`, thresholds in comparisons) that are not constants. Report `.tmp/hardcode-audit/report-A.md`.
  - **Auditor B (`sonnet-audit-b`):** logic-level choices. Start from the entry points of generation (`generation_*`, `prompt_enhancement`, `requirement_planner`, references) and editing/correction (`correction_*`, `edit_*`, `visual_verifier`, `visual_composition`, `count_*`, `sam3_*`, `claude_*`, `automatic_placement`, `review`/pass policies). Look for fixed routes, methods, providers, fallbacks and policies chosen in code (`if kind == ...` hard-wiring, `Literal["one"]` fields from `single-literal-fields.json` that pin a choice, "never"/"only" rules that are product choices rather than integrity invariants). Count first: the count verifier route, which counters may attest, SAM count use, count gates, relative-count methods. Report `.tmp/hardcode-audit/report-B.md`.
- **Report format (both):** first a table of findings, most important first:

  | # | file:line | name / value | what it controls | workflow (generation / editing / both) | current label in code | verdict | why (evidence) | suggested config path | impact (quality / cost / automation / ops) |

  Verdict is exactly one of: `hardcoded-choice` (should be config), `hidden-default` (configurable but a material default sits in source), `mislabelled-safety` (labelled safety/protocol but is a user choice), `ok-protocol`, `ok-artifact`, `ok-safety`, `unsure` (say what decides it). List `ok-*` items only as a count per file at the end (no rows), except ones a reader would likely suspect. Then a short "count workflow" summary (what is fixed today, what should be selectable per decision 313: routes `vlm`, `claude`, `sam`, `agreement`, none). At most about 250 lines per report.
- **Constraints:** read-only. No code or doc edits except your own report file. No tests, no GPU, no network, no paid calls, no `.secrets`. No git writes.
- **What must not be repeated:** do not re-inventory constants mechanically (use the JSON files); do not re-research decisions: use `recall.py search` and cite decision numbers when a value is a user decision (a user-decided number still belongs in config if it is a deployment/user choice; mark it `hardcoded-choice` with the decision number).

### Research required before code

None external (project-owned code audit). Cite file:line for every row.

### Configuration impact

None: read-only audit, no runtime change.
