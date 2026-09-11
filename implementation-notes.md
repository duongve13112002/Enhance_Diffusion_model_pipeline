# Implementation Notes and Decision Log

This file must be updated continuously during implementation. It records decisions beyond the specification, necessary deviations, tradeoffs, rejected alternatives, risks and anything the user needs to know. Do not wait until final delivery to reconstruct the history.

At release 0.6 handoff, no application code has been implemented. Entries below describe documentation decisions only.

## 2026-09-11: English documentation and synchronized agent rules

**Context:** The user requested English repository content and complete rules in both AGENTS.md and CLAUDE.md, while conversational replies follow the user's language.

**Decision:** Translate/rewrite all active repository prose and runtime prompt instructions in English, preserve the correction requirements, and make both root rule files byte-identical. Preserve non-English data only where the task needs exact input text, names or multilingual fixtures.

**Tradeoff:** Duplicated rules are easier for different agent entrypoints to discover but can drift. Add a synchronization check. Runtime prompt wording changes, so IDs advance to V06; application wire schema remains 0.5.

**Evidence:** Latest user instructions; supplied v0.5 files. No new model/API inference. See [N002](docs/note/N002-v06-working-decisions.md).

## 2026-09-11: Separate CPU testing from GPU validation

**Context:** The user explicitly described the coding environment as CPU while earlier identifying a separate 8GB GPU and later H200 target.

**Decision:** Require bounded CPU tests and configurable user-run Single-GPU/Multi-GPU smoke deliverables. Keep live integration and quality gates pending until real evidence exists. Training rules are conditional on a future training task; the current project remains inference-only.

**Tradeoff:** Complete code and good CPU tests do not establish GPU correctness, model quality or SLA. Reports must distinguish these levels rather than hiding unavailable hardware.

## 2026-09-11: Model paths, dependency naming and Git delivery

**Decision:** Default all local model components and caches to the project, accept explicit per-model paths, and implement permitted supported downloads as setup/bootstrap. Invalid explicit paths fail. Keep a canonical runtime dependency manifest when code is implemented, respecting an existing intentional singular filename only through a documented strategy.

**Decision:** Include confirmed/authorized GitHub commit-and-push as the coding agent's delivery step, without guessing a remote or publishing in this documentation task. Exclude Co-Authored-By trailers from new commit messages without falsifying identity or removing legal notices.

**Tradeoff:** Additional path/capability/permission checks are necessary to avoid accidental global caches, hidden model changes, secret leaks and unsafe publishing. No actual Git commit/push is performed by this documentation handoff.

## Entry format for future work

For each meaningful decision, record date, task, question, specification requirement, chosen action, why it was necessary, alternatives, tradeoffs, risks, affected files, research links, tests actually run, unresolved questions and user approval where needed. Use precise states such as proposed, approved, implemented, tested, blocked or superseded. A template heading is not evidence of completed work.
