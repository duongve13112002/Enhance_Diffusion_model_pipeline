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
- **Counts (scope clarified in attempt 2):** human-confirm SOURCE instances/count for every executable placement addition, including the implicit total of one, and confirm the displayed-final count separately. SAM and a blinded, genuinely distinct second VLM are optional cross-checks; agreement and box/count arithmetic never certify visual truth. Wrong-count correction needs a new proposal/hash and ordinary exact acceptance, not a new authority channel. Attempt 2 recommends local-only v1 and defers the second-VLM study.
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

### Attempt 1 validation and historical cleanup blocker (superseded)

- Documentation command: canonical Python `-B .tmp/r3-semantic-design-scratch/check_documents.py`, with the same worktree-only environment above. **3 documents, 75 relative links, 16 source citation ranges, failures 0; AGENTS/CLAUDE byte-identical.** Checks validate link existence/source bounds and required output/handoff sections; heading anchors and external-page availability were not rechecked by this script. Primary web sources were separately read during research.
- `git diff --check` and `git diff --no-index --check -- NUL docs/note/N056-semantic-negation-and-count-truth.md` passed. The latter explicitly covers the untracked note. Manual self-review covered every brief output criterion, conditional counterexamples versus observed evidence, table/resource installation/licence/size limits, same-model independence, cap/no-detection semantics, all-clause/pronoun siblings, unknown-to-review, registry-only authority, prospective audit, requalification boundaries and truthful not_run.
- **Historical cleanup rejection:** automatic approval review rejected attempt 1's contained native PowerShell removal with **blocked by policy**, before execution; the author did not retry. The two scripts totalled 2,728 logical bytes, with zero reclaimed by that attempt. **Current correction (Opus G4 / attempt 2): removed by the PM.** Read-only `Test-Path .tmp/r3-semantic-design-scratch` is false. There is no remaining cleanup blocker at that path; no service/worker was started.
- Historical attempt 1 Git scope: modified index/brief and untracked N056, HEAD then `3ca4dd933fb153496899b13bf1536d167c04fdd2`. Those observations describe attempt 1, not current status. Attempt 2 starts from `2e3ef04a0dfa77aeab043be6e3b1bd86fadc13ec`; no commit/push is authorized in this revision.

## Design attempt 2 (2026-10-05)

### Scope and result

Docs-only revision under decision 146 on `r3-semantic-20261005`, starting HEAD `2e3ef04a0dfa77aeab043be6e3b1bd86fadc13ec`. Input read-only: `MAIN/.tmp/pm-archive/review-r3-designs-opus.md`, Opus 5.5. Revised [N056](../docs/note/N056-semantic-negation-and-count-truth.md) in place, its index row and this brief. The user's append destination was blank; this existing brief is used because it owns Design attempt 1. No central PM state, implementation notes or runtime files are changed. Recommendations are proposals awaiting user decisions; no runtime residual is repaired.

### Finding-by-finding resolution and sibling sweep

| Finding / class | Design resolution | Sibling sweep and evidence limit |
|---|---|---|
| G1, P2: quantity/visual truth, implicit totals | All recommendation, routing, audit and question scopes require SOURCE confirmation for **every** placement addition: `required_total - visible_count`, including implicit one. Added separate singular and A4 attack rows. | Singular/bare noun, already-present instance, cap one/two, `approved_scope`, exact F4 accept, bare plural/ambiguous total, named-place scope and displayed-final truth. `observation_audit.py:2444,3099-3105` source confirms arithmetic; `C2R:797` records A4. Human count cannot certify ambiguous prompt meaning. Counterexamples remain reasoned, not reproduced. |
| G2, P3: autonomy cost | Plainly states that human SOURCE confirmation stops **all autonomous placement additions** in v1; uncertified outside context independently blocks most multi-clause prompts. Review is the proposed completion path. | Single-clause singular, no NEGATIVE, already certified context, unavailable reviewer, incomplete parsing/language and automatic final-completion profile: none bypass SOURCE/final gates. No measured review rate claimed. |
| G3, P3: missing attestation producer/authority composition | Defined a named human producer; recommended versioned exact F4 decision carries complete per-clause verdicts and SOURCE instance list as data. Compared the separate annotation store and deferred it. Registry remains sole execution authority; final-image attestation is post-edit final-review evidence. | Missing/duplicate span or instance, clause/hash/actor/image/policy swap, legacy bare accept, negative-taint waiver, stale/import/recovery/replay and corrected count on old proposal. Changed inputs require new proposal/decision. Same-segment/dependency removal-only gate remains mandatory. New UI/codec/store/registry/tests are proposals, all unimplemented. |
| G4, P3: count siblings and stale configuration/cleanup claims | Extended count-truth design to count-constrained REMOVE/reductions/mixed edits through their applicable review/registry route; no removal authority from F4. Corrected cap wording to profile-declared two, with no source default. Corrected cleanup to **removed by the PM**. | Removed/kept identity mistakes, add/remove cancellation, wrong named-place count, raw/composite/resize mismatch; ordinary non-count removals retain existing scope. `config.py:4582`, dev/h200/two example profiles checked read-only; scratch `Test-Path` false. Historical validation/Git claims marked historical rather than reused for attempt 2. No removal-runtime defect reproduction claimed. |

### Updated user questions and PM-recommended options

Questions stay neutral and recorded only; Opus recommendations are folded into the PM options, without treating them as user approval. Full wording is in N056's Questions for the user.

| Question | PM-recommended option |
|---|---|
| 1. What initial autonomy scope should v1 offer? | Accept review-first additions: uncertified NEGATIVE/outside identity/pronoun context blocks autonomy, and mandatory SOURCE confirmation stops all autonomous placement additions, including single-clause singulars/`approved_scope`. |
| 2. Require human SOURCE confirmation for every addition, including implicit one, plus displayed-final confirmation; what if unavailable? | Yes. Missing SOURCE confirmation means non-executable review/unsupported; missing final confirmation prevents count-truth acceptance. No singular/bare-plural exemption. |
| 3. Which instances and image region contribute to a total? | Real physically present distinct instances, whole image or named place; exclude depictions/reflections/toys unless requested. Occlusion counts only when distinct identity is clear, otherwise unresolved; uncertain prompt quantity also unresolved. |
| 4. Local services only for v1, or include a budgeted second-VLM/cloud study? | Local only for v1; a second-VLM study later with separate approved model/budget. Human gate remains; no cloud fallback. |
| 5. Which languages/context forms and frozen-evaluation criteria? | English first; other languages/unsupported forms review. Zero unsafe executable permissions on frozen holdout; report review rate without gating it. No universal-correctness claim. |
| 6. Versioned F4 decision or separate immutable annotation store? (new reviewer question) | Versioned exact F4 decision for clause/SOURCE attestations, data only, one registry/authority path. Displayed-final evidence is a separate post-edit final-review record. |
| 7. Same truth gate for count-constrained removals/reductions/mixed edits? (sibling-sweep question) | Yes, through separately authorized extensions to their existing review/registry route. Placement acceptance never authorizes removal; ordinary non-count removal scope stays as it is. |

### Configuration audit and checks

**Configuration impact: none.** No runtime setting/schema/profile/default, service or backend changed. N056's prospective row-by-row audit now includes all-additions/removal scope, versioned F4 attestations and separate final-result evidence; future override/failure tests remain `not_run`.

| Changed value/path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| None: N056, note index and this brief only | Documentation diff scope, link/heading/table checks and whitespace/self-review | No profile edits; cap two attributed to inspected profiles, not a source default | Runtime override tests `not_run`: no implemented setting; prospective obligations in N056 | No runtime literals changed; counterexamples/test catalogue `test-only`, cited identities `artifact-bound`, proposed schema discriminants `protocol-bound`, unknown-to-review/registry-only invariants `safety-bound`; future choices explicitly `configurable` |

Commands: bounded `Get-Content`/`rg -n` of the explicit Opus review, N056/brief/index, entrypoint docs/rules/lessons, count arithmetic, cap schema/profiles and F4 source; `git branch --show-current`, `git rev-parse HEAD`, `git status --short`, `Get-FileHash AGENTS.md, CLAUDE.md, MAIN/AGENTS.md` (identical); `Test-Path .tmp/r3-semantic-design-scratch` (false). Source reads verify reviewer claims without importing runtime, consuming images or rerunning unchanged reviewer probes. Current-byte documentation and final-diff results are recorded below.

**not_run:** CPU runtime probe (source/path checks sufficient), pytest/full suite/Hypothesis/mutations/lint/mypy (docs only), implementation, fresh independent delta review, new web research, model/service/provider calls, visual pixels/quality/performance/resource benchmarks, GPU/cloud/Linux live, installs/downloads, requalification, commit/push. Existing Opus review read and addressed, not rerun. No scratch/process created; zero bytes reclaimed by attempt 2 and no owned scratch remains.

### Handoff: four labels

- **Current status:** design attempt 2 delivered for PM delta review; G1-G4 addressed in documentation as classes, product decisions and independent delta review pending; no runtime repair or release verdict.
- **What was already done:** N056 revised, sibling sweeps/attestation option/cost/autonomy/removal scope documented, neutral questions plus recommendations updated, note index current, stale cap/cleanup/historical validation claims corrected.
- **What the next agent must do:** review this delta and obtain PM-mediated product decisions; commission remaining required independent review/pre-mortem before separately authorized implementation with versioned contracts, full configuration audit and bounded tests/qualification.
- **What must not be repeated:** implicit-one exemptions, count/box agreement as truth, bare F4 accept as semantic/count waiver, SOURCE proof as final-image proof, placement authority as removal authority, unknown/lookup-miss/low similarity/`none` as permission, stale proposal rebinding, unchanged review/probe replay, unapproved calls or forbidden state/runtime/evidence writes.

### Attempt 2 final validation

- In-memory PowerShell documentation checks: **3 documents, 76 relative links, 138 table rows, 19 local source citation ranges, 7 questions, 4 findings, zero failures**. Checked link existence, table column consistency, citation bounds in N056/brief, required headings/four labels, question/finding coverage, stale wording and exact three-file diff scope. Heading anchor resolution/external URLs and upstream citations in untouched index rows were not revalidated. The initial checker wrongly treated four N038 upstream filename citations as local; source-citation scope was corrected to N056/brief, without editing N038 or downloading upstream files. No Python probe or scratch file was needed.
- Manual delta self-review: all-additions scope throughout note/brief/questions/audit; implicit-one and A4 distinction; autonomy cost; per-clause and per-instance producer, completeness and registry-only authority; non-executable draft versus executable approval; SOURCE versus displayed-final proof; count-removal scope and authority; profile cap/no hidden source default; current cleanup/Git/validation claims; proposed versus approved policy; failure/replay/legacy/lifecycle and prospective test obligations. No runtime, live quality or independent delta-review success is claimed.
- Final whitespace/scope checks: `git diff --check`; `git status --short`; `git diff --stat`; branch/HEAD remain `r3-semantic-20261005` / `2e3ef04a0dfa77aeab043be6e3b1bd86fadc13ec`. Only N056, its index and this brief are modified, uncommitted; no commit/push. Whitespace command outcome is checked at handoff.

## User decision 148 (2026-10-05): semantics answered

The user chose every recommended option:
- Accept reduced autonomy: unresolved negation, pronouns and generic or hypernym nouns route to review. The bounded synonym and hypernym table may only add vetoes.
- A human confirms the SOURCE count for every placement addition, including the implicit total of 1, and confirms the final count before any count-truth claim. Without that, the outcome is review or unsupported.
- Only real, physically present instances count. Depictions, reflections and toys are excluded unless the prompt names them. An occluded instance counts only if the reviewer can distinguish it; otherwise it is unresolved.
- v1 uses local services only and English first; other languages go to review. Hard gate: zero unsafe executable permissions on the frozen holdout. Report the review rate.

PM-adopted reviewer recommendation: per-clause and per-instance attestations live in a versioned F4 decision (one authority path).

Implementation is authorized as R3 work on this branch. It merges only in the R3 batch after the R2 push (decision 146).

## Implementation assignment (R3, PM 2026-10-05)

- **Host and agent:** Claude Code, `opus-implementer-high` (`claude-opus-5-5`, tier 3, high-risk: authorization and evidence binding).
- **Design:** N056 as revised in design attempt 2, plus user decision 148 above.
- **Scope:**
  - review routing for unresolved negation, pronouns and generic or hypernym nouns;
  - the bounded veto-only synonym and hypernym table, in configuration;
  - mandatory human SOURCE-count and final-count attestations for every placement addition, carried in a versioned F4 decision;
  - English-first language routing, with other languages going to review;
  - the holdout gate test (zero unsafe executable permissions).

- **Before any runtime edit:** copy `tasks/AGENT_TASK_TEMPLATE.md` into this file as "Implementation attempt 1" and complete its **Configuration impact** section. Every new setting goes in validated configuration, `configs/dev.yaml` or the relevant example, with an override test. New modes default to off.
- **Invariant:** design to the stated fail-closed invariant in the note. Turn the note's pre-mortem attack catalogue into a tracked test table, with Hypothesis property tests for every parser, binding or validation invariant (decision 130).
- **Contract versioning:**
  - Add new decision or schema versions without changing the meaning of v1, v2 or v3 bytes.
  - Existing authorizations, evidence and WP8 freezes must keep loading, or be refused exactly as before.
- **Evidence:** do not rebind or regenerate evidence. List the hash scopes your change stales; requalification happens once, after the R3 merge.
- **Python:** the canonical `.venv` read-only, with `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- **Testing:** pytest at most 2 workers, delta tests only, basetemp under the worktree `.tmp/`. Run targeted mutants (3-10).
- **Never:** GPU, network, installs, `.secrets/`, writes under `runs/`, commits.
- **Cleanup:** delete scratch with Python (`pathlib` or `shutil`).
- **Handoff:** append the checks table, the Configuration audit (one row per value), the stale-scope list, not_run and the four labels.
