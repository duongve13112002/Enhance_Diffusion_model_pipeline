# Research Note Index and Manager

This index manages project-relevant research notes. It is a document registry, not an additional model/agent in the inference pipeline. Update it whenever a note is added, revised, superseded or found to be wrong. Read the relevant notes before implementing their affected modules.

All note prose is English. Exact original-language inputs or quotations may remain when required as evidence. A URL is not proof an API has been tested.

## Active note register

| ID | Note | Purpose | Where it is used | Evidence status |
|---|---|---|---|---|
| N001 | [Baseline source register](N001-baseline-source-register.md) | Preserve the earlier API/research entrypoints and identify what must be rechecked. | SAM 3, Qwen/llama.cpp, Gemini and local editor adapters. | Inherited documentation; not revalidated or inferred live in release 0.6. |
| N002 | [Working decisions for release 0.6](N002-v06-working-decisions.md) | Explain language, environment, model storage, distributed execution and delivery choices. | Repository rules, configs, scripts, tests and future implementation. | User requirements plus explicit documentation decisions; no runtime evidence. |

[NOTE_TEMPLATE.md](NOTE_TEMPLATE.md) is the required authoring template, not an active research result. New notes must receive a stable ID and an index row with purpose, affected modules and status. Keep superseded rows with replacement links instead of silently deleting history.

## Required note metadata

Record title/ID, question, why the project needs the finding, relevant modules, source URLs or code locations, accessed/version information, what was actually inspected or run, findings, uncertainties, decision impact, required validation and status. Mark documentation, source inspection, mock test and live experiment as different evidence types.

Record important unverified assumptions as such. Do not invent an access date, commit, benchmark or successful API call. If external material changes, update the note and implementation impact. Keep secrets, raw private images and unnecessary request bodies out of notes.

## Relationship to other documents

[docs/sources.md](../sources.md) lists external entrypoints. This index explains why individual research notes exist and where they are used. [implementation-notes.md](../../implementation-notes.md) records project decisions, deviations and tradeoffs; link evidence notes there. [tasks/STATUS.md](../../tasks/STATUS.md) records implementation progress. Avoid duplicating contradictory conclusions across these files.
