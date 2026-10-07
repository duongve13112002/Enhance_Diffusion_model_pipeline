# Implementation Notes and Decision Log

Live decision log (documentation release 0.22, 2026-10-07). The detailed R1 and R2 era entries (2026-09-11 to 2026-10-05) are archived verbatim in [tasks/archive/implementation-notes_THROUGH_R2.md](tasks/archive/implementation-notes_THROUGH_R2.md); old links to its dated sections resolve there. Decision provenance by number: [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md). Research notes: [docs/note/](docs/note/README.md). Per CLAUDE.md section 9, record here unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks and evidence, linking notes, changed files and tests; never describe a proposal as approved or an unrun test as evidence.

## 2026-10-07 documentation condense (release 0.22)

- **Decision:** the user asked for much shorter project documents and PM memory that keep every detail that still matters; the PM delegated it to a Sonnet 5.5 implementer with a cross-family equivalence review instead of user diff review (decision 163).
- **What changed:** `CLAUDE.md` and `AGENTS.md` condensed (byte-identical); PM-only dispatch rules moved to [tasks/PM_POLICY.md](tasks/PM_POLICY.md); decision provenance moved to [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); closed history of STATUS, PROJECT_CONTEXT, IMPLEMENTATION_PLAN, implementation-notes and LESSONS_LEARNED moved verbatim to [tasks/archive/](tasks/archive/); LESSONS_LEARNED gained a deduplicated Rules digest.
- **Evidence:** the rule-by-rule equivalence table and the lost-line check are in [tasks/DOCS_CONDENSE_TASK.md](tasks/DOCS_CONDENSE_TASK.md).
- **Rejected alternatives:** deleting closed history (rejected: moves only, never deletes); rewriting relative links inside the verbatim archives (rejected: it would break the verbatim guarantee, so archives carry a header note instead); shortening CLAUDE.md to 20K characters by dropping rules (rejected: the size target was met only partly, see the task file).
- **Risk:** a rule moved to PM_POLICY.md is no longer in the always-loaded file; CLAUDE.md section 13 carries a digest and a mandatory pointer, and the PM reads PM_POLICY.md at session start.

## R3 decisions recorded in STATUS (summary; details in the task files)

- R3 design choices and user decisions 153-163 are in [tasks/STATUS.md](tasks/STATUS.md) and [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md). Research notes N055-N060 are not on this base; they live on their R3 branches (see each task file) and arrive with the R3 batch merge.
- New entries for R3 go below, newest last.
