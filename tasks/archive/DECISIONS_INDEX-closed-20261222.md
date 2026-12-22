# Decisions Index: closed rows 2026-12-22

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

<!-- manifest ids=1046; sha256=7feb8deb16225ba7528f54f00d19e57fef827a0072eaed407632b833ac7b310e -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1046 | 2026-12-21 | User "OK 20": one laptop smoke job, text-to-image on FLUX.2 Klein with Haiku 5.5 as planner and verifier, at most 20 Haiku calls, to measure whether the job reaches the generator after 1040 and the calls per job. No Gemini, no rental. FLUX requalification on the laptop GPU allowed if the run gate needs it. A 3-5 jobs per flow follow-up needs its own go with the measured count. | applied: tasks/STATUS.md | 1040, 1045, S04, S05 |
