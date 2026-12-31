> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PHASE-A0 review (single fresh reviewer, decision 372; single pass, decision 112)

Reviewer: Opus 5.5 (`claude-opus-5-5`), effort as dispatched. Scope: commits `40699c9d..0f959eb8`, `tasks/R3_PHASE_A0_TASK.md`, `docs/note/R3-phase-a0-measurements.md`, `scripts/r3_a0/`, `evaluation-data/r3-a0/`, `runs/r3-phase-a0/` (read-only). Requirement: R-261 (decision 344); decisions 363, 368, 370, 372.

## Step 0 (read-only role, continued without waiting)

- Unknowns, ranked: (1) does every note number reproduce from stored outputs; (2) do v2/v3 follow the user's answers and decisions 368/372 exactly; (3) are the bounds the labelled one/two-sided Clopper-Pearson; (4) are answer files bound to the right hashes and refused on mismatch; (5) are parser edge cases rejected.
- Plan: recompute the statistics independently, re-score every view x reader from stored outputs, rebuild v3, probe parsers and matching, check hashes/history/hygiene, run the A0 tests once.
- Finish line: every note number in items a-e either reproduced or listed `not_run`; findings with evidence; verdict.

## Verdict: **ACCEPT**

No P0-P2 defect. Every reproduced number matches; all findings are P3 (note wording/provenance and output hygiene). The PM may fold them into the integration doc pass.

## Findings

| ID | Sev | One line |
|---|---|---|
| F1 | P3 | Sample-size sentence ("about 130+, normal approximation") understates the exact Clopper-Pearson need (~150-174) |
| F2 | P3 | v3 `origin` and the apply report do not bind the interpretation sha256 or the Surya b4 boxed-run identity |
| F3 | P3 | Item b "Phase A meaning" says grounding centres are "within 1.5%"; 1.5% is the median (max 5.1%, 9/18 above) |
| F4 | P3 | v2-scores row cites run `b3-20261015-122838` score files (containment rule) for one-to-one numbers from `score-20261015-1520` |
| F5 | P3 | Intent agreement on flux-044-c0 is agreement for the wrong reason (opposite per-requirement verdicts); not disclosed |
| F6 | P3 | `score_ocr.py` (and 5 sibling writers) write platform newlines; score files are CRLF on Windows, hashes OS-dependent |
| F7 | P3 | Item c "93% on a 15-case sample" given without the interval the rest of the note uses (one-sided lower 0.72) |

### F1 P3 - sample-size sentence uses the wrong method

- Where: `docs/note/R3-phase-a0-measurements.md:22` ("At 0.89 agreement, a one-sided lower bound of 0.85 needs about 130+ decided items (normal approximation)").
- Input / probe: `agreement.one_sided(k, n, 0.05)` (the verdict's own method), probe `p10_bounds.py`: 119/133 (0.895) lower 0.8403; 125/140 lower 0.8398; 134/150 lower 0.8425; 152/170 lower 0.8470; 156/174 (0.8966) lower 0.8505. Smallest n with ceil(0.894 n) agreeing and exact lower >= 0.85: n = 150 (k = 135, i.e. 0.90).
- Observed vs expected: the note's 130+ would still be "undetermined" under the method that decides the verdict; expected ~150-175 decided items (exact).
- Impact: Phase A planning of the next agreement round would undersize the set by ~15-30%. No gate claim changes.
- Minimal fix: "needs about 150-175 decided items (exact one-sided Clopper-Pearson, as used for the verdict)".
- Bug class: approximate method stated where the decision uses the exact one. Siblings probed: all reported bounds (a requirements/intent/quality) recomputed exactly - clean. `reproduced`.

### F2 P3 - v3 provenance does not bind every input

- Where: `scripts/r3_a0/ocr_v3.py:216-220` (`origin` names v2, confirmation and review hashes only); the apply report likewise.
- Input: the three interpretation-file versions in the task history give three different v3 files; the v3 file alone cannot tell which interpretation (sha `9120a480…`) or which boxed reader run (`b4-20261015-124712`) produced it.
- Observed vs expected: binding lives only in the note/task text; expected the interpretation sha256 and boxed-run identity in `v3["origin"]` (they are already checked on input, `_frozen`).
- Impact: provenance only; rebuilding with the tracked inputs is byte-identical to tracked v3 (`reproduced`), so no wrong data today.
- Minimal fix: add `interpretation sha256 …` and the boxed-run id/hash to `origin` and the report.
- Bug class: incomplete evidence binding. Siblings probed: v2 `origin` (`ocr_review.py:141`) binds labels and v1 - clean; confirmation binds v2 + review, interpretation binds confirmation - clean, refusal tests present. `reasoned` (code + rebuild).

### F3 P3 - "centres within 1.5%" overstates

- Where: note line 45 (Phase A meaning, item b); line 40 correctly says "median centre distance 1.5%".
- Input: `ocr_positions.py compare` output in `runs/r3-phase-a0/g-20261015-132355/`: per-line centre distance 0.0018-0.0513 of the diagonal, median 0.0151, 9/18 above 0.015; median IoU 0.433, 8/18 >= 0.5.
- Expected: "median centre distance 1.5% (max 5.1%)".
- Impact: overstates position usability for R3-OCR-READERS planning. `reproduced`.
- Bug class: summary statistic stated as a bound. Siblings: line 40 wording, IoU claims - clean.

### F4 P3 - v2-scores row points at the old scoring run

- Where: note line 36 ("Run `b3-20261015-122838` (`score-v2.json`, `score-v2-with-low-legibility.json` …)") vs line 29 ("All scores below use these rules: `runs/r3-phase-a0/score-20261015-1520/`").
- Observed: b3 score files hold containment-rule counts (PaddleOCR-VL lenient 20); the row's one-to-one 18 values come from `score-20261015-1520`. Expected: cite the 1520 run for scores, b3 only for `review.json` and the low-legibility view file.
- Impact: a reader following the cited file sees different numbers. `reproduced` (both runs read).
- Bug class: stale provenance after re-scoring. Siblings: v1 and v3 rows cite the 1520 run - clean.

### F5 P3 - flux-044-c0 intent agreement is coincidental

- Where: note line 19/21; `runs/…/agreement.json` (sha `a9ace50d…`).
- Input: flux-044-c0 judge r1 fail, r4 pass, r5 fail; user r1 pass, r4 fail, r5 pass. Both intents = fail, counted as agree.
- Impact: 11/15 intent agreement includes one item agreeing for opposite reasons; the rule (fail if any fail) is applied correctly and the counts are right, so only interpretation is affected.
- Minimal fix: one clause in the intent row ("flux-044-c0 agrees on intent with disjoint failing requirements"). `reproduced`.
- Bug class: aggregate agreement hiding component disagreement. Siblings: other 10 intent agreements checked - none similar.

### F6 P3 - platform newlines in output writers

- Where: `scripts/r3_a0/score_ocr.py:86` (`write_text(..., encoding="utf-8")`, no `newline="\n"`); same pattern at `vlm_judge_reader.py:283`, `planner_only.py:267`, `edit_capacity.py:335,338`, `label_page.py:171`, `kb_embedding_compare.py:277`. Siblings that pin LF: `agreement.py:227`, `ocr_positions.py:335,359`, `ocr_review.py:338,352`, `text_confirm_page.py:431,551`, `vlm_grounding.py:136`.
- Observed: `score-20261015-1520/*.json` contain CRLF; same report on Linux hashes differently.
- Impact: run-output hashes (ignored files) differ by OS; no tracked file affected (tracked GT/answer writers pin LF). Section 4 platform-neutral output.
- Minimal fix: pass `newline="\n"` in the listed writers. `reproduced` (bytes inspected).

### F7 P3 - item c percentage without interval

- Where: note line 64 ("reaches 93% on a 15-case sample").
- Input: 14/15, one-sided 95% lower 0.7206 (probe `p10_bounds.py`).
- Impact: reads stronger than the evidence beside the R-261 intent bars (90%/70%). Minimal fix: append "(one-sided 95% lower bound 0.72)". `reproduced`.

### Nits (nonblocking)

- `ocr_positions.parse_spotting` trailing-text rejection message reads "8 location tokens, not 8 after the text" (confusing wording; rejection itself correct).
- `common.scoring_units` in strict mode counts case-variant repeated copies as separate units; no such case in the data (documented rule is per distinct text, so behaviour is defensible).

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Agreement counts, unsure exclusion | clean | Independent recompute (mpmath `betainc` bisection, p1): requirements 84/94, 3 FP, 7 FR, 2 excluded; intent 11/15, 1 FP (flux-001-c1), 3 FR, flux-044-c1 excluded; quality 1/16; equals `agreement.json` |
| Exact binomial bounds, one/two-sided labels | clean | Two-sided 0.813-0.948 / 0.449-0.922 / 0.0016-0.302; one-sided via `clopper_pearson(k,n,2α)` matches; verdicts follow (undetermined, undetermined, below) |
| R-261 claims follow from data | F1, F5, F7 (P3) | Gate verdicts correct; wording issues only |
| GT v1 unchanged | clean | v1 and rubric last changed in `91981cfc`; hashes 691e2dd8, 7e5a0bcb |
| GT v2 = five corrections verbatim | clean | Literal `\n` split + strip; duplicates per mode (BERNIE), "Baby Fashion" dropped; sha e2ed006c |
| GT v3 = decisions 368/372 | clean | text_unknown "2. 無限", 千岛路 note, 4 rule-3 lines lenient-only, `unread_han_nom_text`, 8 GATEXCO 20 + 3 CO 20 `repeated_pattern` with `user_text`, TỰ HÀO not added; `apply` rebuild byte-identical (sha 40af73b8) |
| Answer-file binding and refusal | clean (F2 provenance P3) | Confirmation -> v2 + review 4d029eba; interpretation -> confirmation cb20ec32; labels -> rubric; refusal tests parametrised in `tests/unit/test_r3_a0_scripts.py` |
| Scoring: one-to-one, split lines, repeated patterns, flagged views | clean | 5 views x 4 readers re-scored from stored outputs, identical to `score-20261015-1520`; containment-style long-line matches inspected and legitimate; merged/split limits documented |
| Note numbers reproducible | clean except F3, F4 | Items a, b (all tables), c (3/67, 14/15, medians/max), e (Qwen 63/70 @0.4776, Gemma 60/70 @0.6729, overlaps 10/16, 17/18) |
| Surya / Spotting parsers | clean (nit) | Spotting re-conversion byte-identical to `paddle-spotting-lines.jsonl`; rejects 7/16 tokens, >1000, negative, trailing text, wrapped specials; accepts CRLF, leading zeros |
| VLM grounding box mapping | clean | Rejects NaN/Infinity/string coords, dict wrapper; salvages truncated/fenced arrays; scored text only from accepted boxes |
| Page generators: no network, local data | clean | Only local `img src`; images copied after sha256 check; urllib only to loopback server |
| GPU lifecycle evidence | clean | g and ab summaries: before 0 MiB, peak 2,496 MiB, after stop 0 MiB, server pid recorded; managed supervisor context |
| `not_run` honesty | clean | Text-free images, server log, Paddle positions outside 9 images, WebP production-path reproduction all labelled |
| Private paths / temp files | clean | No absolute user paths in changed tracked files; no stray temp files tracked |
| Platform neutrality of outputs | F6 (P3) | CRLF score files |
| Tests assert real behaviour | clean | Known Clopper-Pearson values, Hypothesis tail equation, verdict, refusal, parser and matching tests on real functions |
| Item d numbers | partial | Headroom arithmetic checked; capacity run not recomputed (GPU) |

## Commands run

- Tests, once: `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest tests/unit/test_r3_a0_scripts.py -n 2` (PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=worktree src) -> 123 passed, 2.17 s; import origin = worktree.
- Hypothesis hunt: same file, `-m` property tests, `--hypothesis-profile=explore` -> 7 passed, 116 deselected, 29.14 s.
- Probes p1-p10 (`.tmp/r3-review/a0/`, deleted): agreement recompute, re-score, match listing, run summaries, GT/hash/history, v3 rebuild diff, item e threshold, parser edges, item c tallies, exact bounds.
- Recall: `recall.py build`; `recall.py search "decision 368 text_unknown reader box"`; `recall.py search "decision 372 GATEXCO"`.

## not_run

- GPU, model loads, reader re-runs, network, paid calls: forbidden by brief.
- Item d capacity numbers beyond arithmetic: need GPU.
- Reviewer mutants: not run (no blocking finding on risky code; implementer mutants in the task file not replayed, targets unchanged).
- Ruff/mypy rerun: not run (no concrete suspicion, decision 111).
