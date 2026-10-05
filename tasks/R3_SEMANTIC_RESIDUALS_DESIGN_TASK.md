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

## Design attempt 1 (2026-10-05)

### Scope, analysis and plan

Research/design only on `r3-semantic-20261005`, HEAD/base `3ca4dd933fb153496899b13bf1536d167c04fdd2`. Intended output: [N056](../docs/note/N056-semantic-negation-and-count-truth.md), its index row and this attempt. No runtime repair, service or product policy is authorized. Read AGENTS/parent rules, lessons and required entrypoint docs; inspect relevant code/callers/configuration/tests and historical evidence; compare primary-source options; define fail-closed gates, evidence/configuration impact and evaluation; self-review documents, append handoff, remove scratch. Central PM records are left for acceptance/integration under section 13's lean-delivery rule, avoiding competing parallel-branch state edits.

**Configuration impact: none in this attempt.** Source, tests, contracts, configs, profiles and prompts are unchanged. N056 inventories proposed future semantic policy/table, optional corpus/checker resources, count policy, budgets, storage and lifecycle, with validation/profile/override-test obligations and literal classes. Proposed path names are explicitly unimplemented; no material defaults selected.

### Result and recommendations

- **Note:** `docs/note/N056-semantic-negation-and-count-truth.md`; index updated. Includes file:line pipeline entry/caller/registry/verification paths, conditional counterexamples, all required options, selected-version SAM API, fail-closed invariants, grouped attack catalogue, test/evaluation plan, contract/hash scopes, prospective configuration audit and product questions.
- **R-a:** start with complete-context conservative routing and a bounded table used for additional vetoes. Uncertified negatives or outside identity clauses remain non-executable review. Dictionary miss, low embedding similarity and a VLM `none` cannot prove unrelatedness. Include positive identity/pronoun siblings, not only NEGATIVE kinds; a bare F4 accept cannot waive them.
- **Counts:** human-confirm SOURCE instances/count before an executable count-sensitive proposal, and confirm the displayed-final count separately. SAM and a blinded, genuinely distinct second VLM are optional cross-checks; agreement and box/count arithmetic never certify visual truth. Wrong-count correction needs a new proposal/hash and ordinary exact acceptance, not a new authority channel.
- **Product questions (recorded only, no user interruption):** acceptable autonomous-coverage reduction; mandatory source/final human counts and unavailable-review outcome; treatment/scope of real, depicted, toy, reflected and occluded subjects; local-only versus separately budgeted second VLM/cloud study; first supported languages and quality/review-rate criteria.
- **Evidence limits:** C05 final-d records `planner_incomplete`/`needs_review` and no proposal, not an observed wrong-count pass. Historical F4 premortem's zero-count closure is not visual proof. No image pixels, candidate responses or reserved WP13 holdout fixtures were inspected for this research. Archived evidence was read in main only; nothing there was edited/rebound.

### Configuration audit (actual changes)

| Changed value/path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| None: docs-only N056, note index and brief | Diff restricted to documentation; proposed fields labelled unimplemented | No profile/default change | Runtime override tests `not_run`: no implemented setting. Prospective row-by-row requirements in N056 | No changed runtime literals; examples/counterexamples are test-only design data, cited frozen SHA/commit/version identities artifact-bound |

No new/changed service or backend; no ignored configuration field or hidden deployment default introduced. Future service alternatives cover every required inventory category in N056 and need a new runtime brief plus override/failure evidence.

### Checks and commands

- Source inspection: bounded `rg -n`/numbered `Get-Content` of `observation_audit`, `reviewed_ledger`, `reviewed_placement`, registry, SAM adapter/contracts, verification/result gate, embeddings, profile settings and `test_evidence_hash_scopes.py`. Read main archived F4 premortem/final review and parsed/hash-checked the explicit WP8 C05 evidence file. Primary web pages: Princeton licence/distribution, NLTK WordNet and official Transformers SAM3 docs; no artifacts downloaded.
- Canonical environment command: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/r3-semantic-design-scratch/inspect_environment.py`; `PYTHONPATH=<this-worktree>/src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TMP/TEMP/TMPDIR=<this-worktree>/.tmp/r3-semantic-design-scratch`. Result: Python 3.12.10/pip 25.0.1; origin in worktree `src`; user-site false; Transformers 5.17.0/OpenAI 3.13.0; nltk/wn/spacy/sentence-transformers not installed. Inspected installed SAM postprocessor source read-only, without model import/load.
- Tooling diagnostics: an inline PowerShell Python command lost string quoting (`NameError`) before the inspection; a file-based script corrected it. Scratch `apply_patch` writes failed; PowerShell wrote the two scripts, and absolute-path document patches worked. One oversized document shell command failed at process creation (Windows error 206), with no document write; direct patches created the note. These setup errors are not runtime test failures or evidence of product behaviour. Continue using file-based Python and direct document patches.
- Documentation validator, diff/self-review and cleanup results are recorded below after execution. Pytest, full suite and mutations are intentionally `not_run`: no runtime implemented and tests may invoke prohibited artifact-writing paths. No workers/model processes were started.

### Handoff

- **Current status:** research/design delivered for PM review. Runtime R-a and visual-count truth remain unresolved; no release/quality verdict.
- **What was already done:** inspected actual gates and read-only evidence, researched primary sources/installed API, wrote N056/options/invariants/attacks/hash/config impact and product questions, updated index and attempt.
- **What the next agent must do:** PM reviews design and resolves product policy; update central decision/plan/status/snapshot at acceptance; commission fresh independent pre-mortem/architecture review and a separately authorized implementation brief with complete audit and bounded evaluation/requalification budgets.
- **What must not be repeated:** spelling-denylist patch chains, dictionary miss/low similarity/`none` as safety, exact acceptance as truth, count/box consistency as image truth, stale-evidence rebinding, unchanged mutant replays, unapproved model/provider calls, reserved-holdout inspection, or edits to main.

**not_run:** implementation/runtime repair, pytest/full suite/mutations, fresh independent agent review, model/service calls, visual pixel review, GPU/cloud/Linux live, resource benchmarks, install/download, requalification, commit/push. Product-policy questions block future implementation, not completion of this research. No user question was sent.

### Final validation and cleanup blocker

- Documentation command: canonical Python `-B .tmp/r3-semantic-design-scratch/check_documents.py`, with the same worktree-only environment above. **3 documents, 75 relative links, 16 source citation ranges, failures 0; AGENTS/CLAUDE byte-identical.** Checks validate link existence/source bounds and required output/handoff sections; heading anchors and external-page availability were not rechecked by this script. Primary web sources were separately read during research.
- `git diff --check` and `git diff --no-index --check -- NUL docs/note/N056-semantic-negation-and-count-truth.md` passed. The latter explicitly covers the untracked note. Manual self-review covered every brief output criterion, conditional counterexamples versus observed evidence, table/resource installation/licence/size limits, same-model independence, cap/no-detection semantics, all-clause/pronoun siblings, unknown-to-review, registry-only authority, prospective audit, requalification boundaries and truthful not_run.
- **Cleanup BLOCKED:** automatic approval review rejected the contained native PowerShell removal of this attempt's two files and their empty scratch parent with **blocked by policy**, before command execution. No alternative deletion tool, retry, escalation or user question was attempted. A subsequent read-only inventory verified the resolved scratch is inside this worktree, the root and both children are regular/non-link entries. Reclaimed **0 bytes**; **2,728 logical bytes remain**: `.tmp/r3-semantic-design-scratch/check_documents.py` (2,005), `inspect_environment.py` (723). PM must remove these when policy permits. They contain only validation/metadata code, no credentials or images. No owned process remains to stop; no service/worker was started.
- Final Git scope: modified `docs/note/README.md` and this brief; untracked `docs/note/N056-semantic-negation-and-count-truth.md`; no runtime/test/contract/config changes. Branch/HEAD unchanged at `r3-semantic-20261005` / `3ca4dd933fb153496899b13bf1536d167c04fdd2`. No commit/push. Research/design is delivered; cleanup is not complete and must not be reported as successful.
