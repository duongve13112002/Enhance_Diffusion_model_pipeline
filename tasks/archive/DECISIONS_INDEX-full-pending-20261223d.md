# Decisions Index: full text of condensed pending rows 2026-12-23

Verbatim copies of rows of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) whose rule cell was condensed (decisions 165, 263). Not read by `decision_rows.py`; searchable with `recall.py`.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1039 | 2026-12-20 | Future direction only (R-260, R-261). Keep this pipeline independently usable without `prompt-enhancer-pipeline`. If integrated, exchange prompts via API. Retain VLM verification and automatic correction after diffusion. The user confirmed “Nên độc lập nha”, “Ok nha”, “Giao tiếp qua api nha”. No implementation go, API schema or change to execution policy. | applied: pending | 186, 1038 |
| 1014 | 2026-12-18 | User "2. A" (PM offer: attr-02 already used its 5 Gemini edit-verifier calls, so a rerun could not pass): Gemini edit-verifier cap 5 -> 10 calls per original job again, for the decision-1012 class-fix reruns only (about 50 more calls at most); revert after those reruns. | applied: pending | 1010, 1012 |
| 1013 | 2026-12-18 | User "1. A" (user away for long): if the user has not read the decision-1011 Step 0 plan within 24 h of delivery, the PM may review and approve it and start the build; the plan and the PM approval stay recorded for the user to read later. | applied: pending | 1011, 336 |
| 1009 | 2026-12-18 | User "Ok tui cho hẳn 200 lượt nha" (after the PM asked for about 70 Haiku calls to rerun the 10 lr779 edit cases once the edf1008 fixes land): Haiku edit rerun budget = 200 successful calls in total (ceiling), for reruns of the edit cases after edf1008 is integrated; one job at a time with a PM verdict per image (S08). | applied: pending | 1008, 996 |
