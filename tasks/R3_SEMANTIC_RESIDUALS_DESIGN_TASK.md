# R3 semantic residuals: hypernym/synonym negation and visual-count truth (design, user decision 146)

## Assignment

- **Host and model:** Codex GPT-6.1 Sol (`gpt-6.1-sol`), effort high.
- **Phase:** research and design only, no runtime code.
- **Branch:** `r3-semantic-20261005` in `.tmp/worktrees/r3-semantic-20261005`.

## Residuals

1. **R-a, decision 138b: hypernym and synonym negation.** A NEGATIVE or outside requirement that names the target with an unrelated spelling is not seen. Examples:
   - `no animals` beside an added dog;
   - `the animal is a toy` beside `a cat`;
   - pronoun references (`it is fake`).

   Current coverage is lexical overlap only. See:
   - `tasks/R2_C2R_RESIDUALS_TASK.md` (R-a, around lines 488, 655, 797, 1239, 1456);
   - `tasks/R2_F4_REVIEWED_PLACEMENT_TASK.md` (G5, ATK-NEG-02);
   - `src/image_correction/reviewed_ledger.py`.
2. **Visual-count truth.** A self-consistent but wrong visual count can pass: the VLM ledger and the evidence agree with each other, but the image disagrees. See the F4 residuals and the WP8 count cases.

## Required output

A design note, `docs/note/N056-semantic-negation-and-count-truth.md` (N056 is reserved for this branch), with the index updated. It must contain:

1. **Where these residuals enter the pipeline** and what they can wrongly authorize or accept today. Cite file:line, and give a concrete example of each.
2. **Options per residual,** each with cost, determinism, offline/air-gapped suitability, failure mode and evaluation plan. Cover at least:
   - a curated, bounded hypernym/synonym table in configuration;
   - a lexical resource (state licence, size and whether it is already installed; no installs);
   - a VLM or embedding-service check through the existing services;
   - fail-closed routing to human review when an unresolved generic noun or pronoun touches a NEGATIVE.

   For counts, cover:
   - SAM instance counts;
   - an independent second-VLM count;
   - human review.
3. **Invariant.** A recommended fail-closed invariant; prefer an allowlist and refusal or review over guessing. Include a pre-mortem attack catalogue grouped by class: Unicode and spelling, negation and quantity, identity and binding, protocol, failure paths.
4. **Contract and evidence impact:** which hash scopes change, and the requalification cost.
5. **Questions for the user:** product choices only.

## Rules

- Docs only. Do not edit `src/`, `tests/`, `contracts/` or `configs/`.
- Prefer official documentation and library source; mark documented behaviour, code inspection and assumption separately.
- **Never:** installs or downloads, GPU, `.secrets/`, writes under `runs/`, commits or pushes. Web reading is allowed for research.
- Delete any scratch in the worktree `.tmp/`.

## Handoff

Append "Design attempt 1" here with:
- the note path;
- the recommendation per residual;
- the user questions;
- not_run;
- the four labels.
