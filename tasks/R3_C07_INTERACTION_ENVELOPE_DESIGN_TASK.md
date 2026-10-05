# R3 C07 person–object interaction envelope: design (user decision 146)

## Assignment

- **Host and model:** Codex GPT-6.1 Sol (`gpt-6.1-sol`), effort high.
- **Phase:** design only, no runtime code.
- **Branch:** `r3-c07-20261005` in `.tmp/worktrees/r3-c07-20261005`.
- **Why design first:** the change touches edit permissions and authorization, which is high-risk work. Implementation needs a user decision on the semantics and a pre-mortem.

## Problem (evidence from `wp8-final-d`, 2026-10-05)

- C07 asks for a relation: the woman holds the umbrella.
- SAM gives two `one` regions: `region_woman` and `region_umbrella`. The A+C support contract builds an interaction envelope only for a multi-candidate `all` region, so C07 has no envelope.
- The editors may change pixels only inside each region's own mask. The arm path between her hand and the handle is mostly outside both masks.
- Result: both SDXL and FLUX left the umbrella standing on the ground, not in her hand. SDXL also redrew the woman, viewed from behind.
- See `tasks/R2_FINAL_GPU_PHASE_D_TASK.md` (rounds 2-3) and `.tmp/wp8-operator/decision-drafts-d/DECISION_SHEET.md` (C07 section).

## Required output

A design note, `docs/note/N055-interaction-envelope-for-relations.md` (N055 is reserved for this branch; add its row to the `docs/note/README.md` index). It must contain:

1. **Current contract.** How the support and envelope contracts work today: `support_preview.py`, `correction_review_operator.py` v3 decisions, `reviewed_authorizations.py` envelope checks, and the WP8 envelope stage. Cite file:line.
2. **Options for a relation envelope** across two or more single regions. Give at least these, each with its permission expansion, operator review UX, evidence binding and failure modes:
   - the hull of both regions plus a bounded dilation;
   - a connecting corridor between the two masks;
   - a per-relation, operator-drawn region;
   - "no change: refuse the relation edit as unsupported".
3. **Invariant.** A stated fail-closed invariant:
   - an allowlist of which ledger relation types may request an envelope;
   - an area bound (reuse `envelope_area_fraction` or justify a new one);
   - explicit operator approval;
   - no silent permission expansion.
4. **Contract impact.** Is a v4 decision schema needed? What happens to the hash scopes and which evidence goes stale? What is the requalification cost?
5. **Pre-mortem attack catalogue,** grouped by class: identity and binding, Unicode and spelling, negation and quantity, concurrency and lifecycle, protocol and platform, failure paths.
6. **Recommendation** and a test plan, including how C07 would be re-evaluated in WP8.
7. **Questions for the user:** the semantic choices only the user can make.

## Rules

- Docs only. Do not edit `src/`, `tests/`, `contracts/` or `configs/`.
- Read code with read-only tools. Run no tests unless a quick CPU probe settles a factual question; keep scratch in the worktree `.tmp/` and delete it.
- **Never:** installs, network, GPU, `.secrets/`, writes under `runs/`, commits or pushes.
- Mark documented behaviour, code inspection and assumption separately.

## Handoff

Append "Design attempt 1" here with:
- the note path;
- a summary of the options and the recommendation;
- the user questions;
- not_run;
- the four labels.
