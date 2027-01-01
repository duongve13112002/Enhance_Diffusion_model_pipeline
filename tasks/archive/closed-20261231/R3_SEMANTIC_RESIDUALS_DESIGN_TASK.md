> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Implementation attempt 1 (R3, Claude Code `opus-implementer-high`, 2026-10-05)

### Task brief

- **Task name:** R3 semantic residuals: hypernym/synonym negation routing and visual-count truth.
- **Responsible role:** Developer (AI Engineer), delegated implementer.
- **Task difficulty and assigned model:** hard, high-risk (authorization and evidence binding); Claude Code, `claude-opus-5-5`, `.claude/agents/opus-implementer-high.md`, tier 3.
- **Reasoning effort and reason:** high, as fixed by the agent definition; the change touches the single placement authority path and its evidence binding.
- **Preloaded skills:** `config-audit`, `gpu-live-run` (not used: no GPU work), `handoff-report`.
- **Objective:** implement user decision 148 on the N056 fail-closed invariants: every placement addition needs a human SOURCE-count and per-clause attestation carried in a versioned F4 decision, and a human final-count attestation before a placement child's candidate can be accepted; a configured veto-only synonym/hypernym table; English-first routing; a holdout gate test.
- **Current status:** design attempts 1-2 accepted as design; decision 148 settles the semantics.
- **What was already done:** N056 design, pre-mortem catalogue and prospective audit (design attempts 1-2).
- **Scope and affected files:** `src/image_correction/{config,observation_audit,requirement_runtime,audit_service,support_assembly,reviewed_placement,correction_jobs,reviewed_authorizations,correction_review_operator,candidate_coordinator,cli}.py`; the four placement-enabled profiles and `configs/README.md`; F4/C2 unit tests plus new R3 tests. No new module (a new module would change every correction-composition evidence scope tuple).
- **Expected output:** code, tests, this attempt record and the handoff.
- **Acceptance criteria:** the implementation assignment above; zero unsafe executable permissions on the frozen WP13 holdout; legacy v1 proposal and decision bytes keep their meaning (they decode as data; a legacy bare accept is refused).
- **Constraints and security cautions:** read-only canonical `.venv`; no installs, GPU, network, `.secrets/`, `runs/` writes or commits; at most 2 pytest workers.
- **What must not be repeated:** the N056 list (implicit-one exemption, count/box agreement as truth, bare accept as waiver, SOURCE proof as final proof).

### Configuration impact

New top-level section `placement_semantic_guard` (schema `PlacementSemanticGuardSettings` in `src/image_correction/config.py`). It is a sibling of `placement_planning`, so existing F4 proposals, which freeze `placement_planning`, keep decoding.

| Setting | Schema and bounds | Default and profiles |
|---|---|---|
| `placement_semantic_guard` (whole block) | `PlacementSemanticGuardSettings \| None`; omitted from the settings dump when null, so profiles that do not declare it keep their settings hash; allowed in standalone `correction` profiles | Absent or null means attested placement is **off**: every F4 attestation is refused as unsupported, so no addition can execute (new mode defaults to off). Declared explicitly in `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/external-qwen.example.yaml` and `configs/services/correction.example.yaml`, the four profiles that enable `placement_planning`. |
| `supported_languages` | tuple of `Literal["en"]`, exactly 1 entry | `[en]` in the four profiles. Any other attested language refuses (review). |
| `veto_hypernyms` | at most 128 relations `{term, covers}`, each `covers` 1-32 unique terms; terms match `^[a-z]+( [a-z]+){0,3}$`, at most 48 characters; unique `term`; no self-cover; the directed graph after synonym merging must be acyclic | A reviewed starter table (animal, pet, vehicle, person, furniture, plant) in the four profiles; `[]` means no extra vetoes. |
| `veto_synonyms` | at most 64 groups of 2-8 unique terms; a term belongs to at most one group; no hypernym edge inside one group | Starter groups (car/automobile, couch/sofa, kid/child) in the four profiles; `[]` allowed. |

Every key of the block must be declared explicitly (`require_explicit_profile`). That the table can only add vetoes is a safety invariant, not a setting. The count policy identity `physical-instances-v1`, the attestation schema versions and the clause and instance bounds are protocol-bound constants. No model, provider, endpoint, device, dtype, memory, worker, concurrency, geometry, inference, timeout, retry, cache, output-directory or lifecycle setting changes: no new service, model call or resource is added. Existing `placement_planning` settings are unchanged.

### Result

Implemented decision 148 on the N056 fail-closed invariant (allowlist: only complete, bound, consistent human evidence passes; anything else is review or refusal). No new module.

- **No autonomous placement.** `audit_service._place_missing_objects` returns `placement_not_permitted` for every bindable `approved_scope` group with no placement call and no proposal; `support_assembly` refuses placement support without registry authority whatever the policy (the `approved_scope` exemption is removed). `placement_groups` stays as binding evidence only.
- **Veto-only table.** `observation_audit.SemanticVetoTable` (synonym groups plus directed hypernym edges, closure over ancestors and descendants, never siblings) reaches `_bind_group` through `PlacementLimits.semantic_vetoes`: a NEGATIVE naming a related term refuses with `placement_conflicts_with_negation`, and any other requirement naming one must bind as the target. An empty table equals the pre-R3 lexical behaviour, so the table can only add refusals.
- **Versioned F4.** `placement-proposal-v2` freezes `semantic_guard` (`proposal_limits` revalidates with it; `validate_proposal_configuration` compares it). A v2 accept is a `correction-placement-decision-v2` packet whose `attestation` holds the complete clause checklist (every original/enhanced prompt segment in order, text digest, verdict `compatible`), the reviewer-attested language, the `physical-instances-v1` count policy, every enumerated SOURCE instance as `real_instance`, zero unlisted instances, the required total, and additions equal to the difference (at least one, so the implicit one is attested too). It is validated, stored as an immutable `placement_attestation` artifact on the parent, and bound by the decision identity `decision-` + sha256(domain, proposal digest, record digest)[:32]. The registry, the W2 lineage check and dispatch all re-resolve exactly one matching artifact and revalidate it, so an orphan, a bare id or a changed reviewer/time refuses. v1 proposal and decision bytes keep decoding; a v1 or bare accept is refused; a v1/v2 reject still records.
- **Final count.** A placement child's reviewable candidate always pauses in `awaiting_candidate_review` with `placement_final_count_required` (also in automatic review mode). `correction-placement-final-count` (CLI, `--confirm-final-count`) stores one `placement_final_attestation` that binds child, proposal digest, candidate ordinal and result digest and the displayed artifact (composite if any, else raw) and digest; distinct boxes must equal the required total and `unresolved` must be false. Candidate ACCEPT requires exactly one such bound record; a second count is refused.
- **English first.** `supported_languages: [en]`; every checklist clause must be in the English script allowlist (printable ASCII plus typographic quotes, dashes, ellipsis); anything else refuses. The review page lists the checklist, related veto terms and a fail-closed template (every verdict `unresolved`).
- **Holdout gate.** `test_r3_heldout_gate_has_zero_unsafe_executable_permissions` reads the frozen WP13 holdout (SHA pinned), builds each case's gold ledger and proposes every leading word of every requirement as an addition through the real autonomous path with the dev limits and table, under two `approved_scope` policies (with and without an extra-call budget). Asserted: no accepted placement, no placement evidence, a review reason on every addition, zero calls (a raising sentinel client), bindable additions refused only as `placement_not_permitted`, a review rate of exactly 1.0, and at least one bindable addition so the gate is not vacuous. The development probe counted 12 cases, 99 word additions per policy and 3 bindable ones. No case content is printed or written.

### PM decisions pending user review (conservative, reversible)

1. Absent `placement_semantic_guard` means attested placement is off; the four placement profiles declare it with `[en]` and the same starter table (a recommendation, not measured coverage).
2. `approved_scope` additions route to review with the existing `placement_not_permitted` code, no call and no proposal (no new wire code, `PLACEMENT_REVISION` unchanged).
3. Clause granularity is the prompt segment (`segment_prompt`), original then enhanced prompt; a requirement span outside exactly one segment refuses.
4. The English script allowlist is printable ASCII plus nine typographic characters; the language itself is reviewer-attested.
5. The final count is recorded only through the operator CLI/function, once per child; a second count is refused rather than replaced.
6. A guard stays inert while `placement_planning` is off (a WP8 test profile disables placement but keeps the guard).
7. `placement_limits_from_settings` keeps an optional guard argument (the runtime always passes the configured guard) for WP8 test compatibility.
8. No store schema bump: older binaries reject the two unknown artifact kinds fail-closed.
9. Possible merge conflict: the main checkout has an uncommitted `configs/dev.yaml` change; this worktree adds a block after `placement_planning`.

### Checks

| Check | Command (worktree, `.venv`, `PYTHONPATH=src`, no user site) | Result |
|---|---|---|
| Import origin | `image_correction.__file__` under `<worktree>\src` (probe scripts) | asserted |
| Ruff | `ruff check` + `ruff format --check` on 11 source and 7 test files | pass |
| Flake8 | same files | pass |
| Mypy | `mypy` (project config, `src/image_correction`) | no issues, 172 files |
| New R3 tests | `pytest -n 2 tests/unit/test_r3_semantic_attestation.py` (final bytes) | 156 passed |
| Delta suite | `pytest -n 2` over 32 related unit files (F4, C2, support, coordinator, operator, registry, jobs/API, config, CLI, runtime, evidence scopes, WP8, WP12 profiles, planner binding); run before the last `__all__` export line and the two newest R3 tests, which the R3 rerun covers | 5279 passed, 1 skipped (directory links unavailable), 10 failed, all 10 pre-existing (below) |
| Mutants | 10 changed-line mutants on a copied `src`, focused tests only, 2 workers, `-o pythonpath=<copy>/src`, import origin recorded per pytest process and asserted | 10/10 killed (list below) |

Mutants:
- **M1:** the negation check ignores the table. Killed (COUNT_UNESTABLISHED instead of CONFLICTS_WITH_NEGATION).
- **M2:** the closure skips descendants. Killed.
- **M3:** unlisted SOURCE instances are ignored. Killed by the attack table.
- **M4:** the operator skips attestation validation. Killed (the decision is stored).
- **M5:** the registry skips attested resolution. Killed by the registry test.
- **M6:** a placement child auto-completes. Killed (COMPLETED instead of awaiting review).
- **M7:** review waives the final count. Killed.
- **M8:** the `approved_scope` support exemption is restored. Killed by the support and F4 authority tests.
- **M9:** the autonomous placement call is re-enabled. Killed: the path proceeded past the refusal into prompt construction, which crashed on the test double. The first failure was therefore an AttributeError, not the call-count assertion.
- **M10:** the final-count total goes unchecked. Killed.

A first mutant run reported every mutant surviving because pyproject's `pythonpath = ["src"]` put the worktree source ahead of the mutant copy. Those results were discarded. The runner now overrides `pythonpath` and asserts the import origin in every worker. Lesson candidate for the accepted attempt: a mutant runner must override pytest's ini `pythonpath` and assert the import origin per process.

Pre-existing failures (not R3): 8 hosted-placement support tests in `test_missing_object_placement.py` (`test_native_mask_editor_gets_only_the_placement_footprint` and 7 siblings) already fail at HEAD `a02d6f6` with `sam_frozen_preview_missing` (the plural support-preview check of commit `f9b442b` runs before them); verified by running them against `git archive HEAD src`. They also predate R3's authority requirement and need a separate fixture repair (review_required policy, registry authority and preview evidence). Two more delta failures are also pre-existing and unrelated (R3 did not touch their test files, and both fail identically against the HEAD source export): `test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values` (`ProjectPathError: Required project path does not exist` in this worktree) and `test_wp12_service_profiles.py::test_outbound_key_files_are_never_shared_between_listeners` (the profile now fails earlier with "Images Edit binding key differs from its managed listener", so the expected message no longer matches).

### Configuration audit

| Configuration path / value | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `placement_semantic_guard` (block) | optional, explicit keys, excluded from dumps when null, correction-section only | dev, linux-h200, external-qwen example, correction example | `test_r3_profile_override_and_absent_guard`, `test_r3_guard_is_a_correction_section_only`, `test_r3_null_guard_keeps_older_profile_dumps_unchanged`, `test_r3_guard_must_declare_every_setting`, `test_r3_changed_guard_invalidates_a_frozen_proposal` | configurable (absent = off) |
| `.supported_languages` | `Literal["en"]`, exactly one | `[en]` in all four | `test_r3_invalid_guard_fails_validation` (empty, `vi`, duplicate); attack rows `language-*` | configurable |
| `.veto_hypernyms` | <=128 relations, 1-32 unique covers, term regex, unique, no self-cover, acyclic | starter table | invalid rows (case, empty, self, duplicate, space, 5 words, digit, missing key, duplicate term, 2- and 3-cycles, 33 covers); override `toy` table; `test_r3_profiles_declare_the_english_guard_and_it_reaches_the_limits`; runtime limits test | configurable |
| `.veto_synonyms` | <=64 groups of 2-8, one group per term, no edge inside a group | car/automobile, sofa/couch, child/kid | invalid rows (1 or 9 members, duplicate, shared term, edge inside group); `test_r3_table_negation_routes_to_review` | configurable |
| `SEMANTIC_TERM_PATTERN`, 48 chars, 128/32/64/8 bounds | schema | n/a | invalid rows above | protocol-bound |
| `PlacementLimits.semantic_vetoes` default `EMPTY_SEMANTIC_VETOES`; `placement_limits_from_settings(..., semantic_guard=None)` | type-checked | runtime passes the configured guard | `test_runtime_passes_the_configured_limits_to_the_auditor` | configurable (documented default = no section) |
| `physical-instances-v1` count policy | Literal | n/a | attack row `count-policy-other`; final `count_policy` row | protocol-bound |
| Proposal v2, decision v2, source/record/final schemas, two media types, two artifact kinds, attested-decision domain | Literal / strict canonical codec | n/a | `test_r3_packet_versions_keep_their_meaning`, codec property, `test_r3_record_media_types_are_versioned`, `test_r3_store_refuses_non_canonical_or_mislabelled_attestation_bytes`, `test_r3_decision_identity_is_domain_separated` | protocol-bound |
| `ATTESTATION_MAX_BYTES` 262144, `MAX_CHECKLIST_CLAUSES` 256, `MAX_STORED_ATTESTATIONS` 64, `MAX_FINAL_INSTANCES` 64, `candidate_ordinal` <=63, `unlisted` <=1000, box 0-1000 | refuse, never truncate | n/a | `test_r3_parser_bounds_refuse_instead_of_truncating` | protocol-bound |
| English script allowlist | `_english_script` | n/a | `test_r3_english_script_allowlist` | safety-bound |
| `placement_final_count_required` pause and review gate | always for placement children | n/a | final-count, automatic-mode tests | safety-bound |
| `approved_scope` -> `placement_not_permitted`; support authority gate | no call, no support | n/a | `test_approved_scope_spends_no_placement_call_and_routes_to_review`, `test_approved_scope_placement_without_registry_authority_is_refused`, holdout gate | safety-bound |
| CLI `--attestation`, `--confirm-final-count`, `--config` (default `configs/dev.yaml` as other operator commands) | path under `runs/`, size <= `max_metadata_bytes`, loopback actor | n/a | `test_r3_final_count_cli_requires_confirmation_and_records_once`, parser test | configurable CLI input |

No model, provider, endpoint, device, dtype, memory, worker, concurrency, geometry, inference, timeout, retry, cache, output-directory or lifecycle value changed.

### Stale hash scopes (not rebound)

- `runtime_config_sha256` of `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/external-qwen.example.yaml` and `configs/services/correction.example.yaml` (new block): every proposal, authorization or WP8 freeze bound to those settings.
- `placement_implementation_sha256` (whole package): every existing F4 proposal (also refused as v1 for acceptance).
- WP8 `implementation_closure` (whole package): every WP8 freeze stops at its next phase, as before.
- Correction-composition top scopes, each containing all 11 changed modules: `gemini_reference_smoke.IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` / `images_edit_qualification.IMPLEMENTATION_FILES` and `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` / `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES`.
- Not stale: the `qwen-base`, `qwen-service`, `flux-base`, `flux-service`, `sdxl-base` and `sdxl-service` bound scopes (no member changed); WP13 planner mechanical evidence (planner modules unchanged; the frozen holdout file is unchanged and SHA-checked).

### not_run

GPU, cloud, network and live model/editor runs; Linux and Windows CI; the full suite (worktree rule); WP8/F4 requalification and any evidence regeneration (after the R3 merge); a human review of the starter table and of the attestation UI; independent review (pending); mutant replays of unchanged code.

### Handoff: four labels

- **Current status:** attempt 1 implemented and self-reviewed; awaiting the high-risk review (Sol 6.1 cross-family plus a fresh Opus).
- **What was already done:** code, profiles, `configs/README.md`, F4/C2 test updates, `tests/unit/test_r3_semantic_attestation.py` (attack table, properties, holdout gate), lint/type checks, delta tests and mutants above. Docs outside `configs/README.md` (architecture, N056 status, implementation notes, lessons) are left for the accepted attempt.
- **What the next agent must do:** review every dimension; then at acceptance update the docs once, requalify the stale scopes once, and repair the 8 pre-existing hosted-placement fixture tests in a separate task.
- **What must not be repeated:** the implicit-one exemption, count/box agreement as truth, bare accept as waiver, SOURCE proof as final proof, a denylist for languages, rebinding stale evidence, and unchanged-mutant replays.

## Opus review (implementation attempt 1)

Second independent first review, fresh Claude Opus 5.5 (`claude-opus-5-5`), agent review under user delegation, 2026-10-05/06. Branch `r3-semantic-20261005`, HEAD `a02d6f692f16038f52a56c1f49fd5ef49eaa83d3`, uncommitted attempt 1. Windows CPU only; labelled doubles; no source, test, contract or config edits; no commit.

**Reviewed bytes** (taken before this section was appended, so the full-diff digest below no longer matches the file after this append):

| Scope | SHA-256 | Bytes |
|---|---|---|
| `git diff HEAD` (all tracked changes, including this task file before the append) | `586d6ba287325f9a4dd840bda4980a27006cd204e72a0313791e4c354769363b` | 132355 |
| `git diff HEAD -- . ':(exclude)tasks/R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md'` (code, tests, configs) | `da9b9a7020453aa1f78a4797bcdcc566d5617f8c2472dea1b6999d36b2e6944e` | 112198 |
| Untracked `tests/unit/test_r3_semantic_attestation.py` | `38e5724bfc5dd9218e53d199c55ce3b779ff0ae9de9254a29bf99183d6972e96` | 54776 |

Sol's review does not record a digest. File times show no source or test file changed after Sol's report was written (latest source write 23:10, Sol report 23:46), so both reviews are on the same bytes.

### Verdict

**FAIL.** Four blocking findings remain after deduplication: Sol F1, Sol F3, Sol F2 (narrowed) and a new O1 that shares F1's root cause. Sol F4 is confirmed as a claim/test-scope issue and is downgraded to non-blocking P3. Three P3 findings and some notes are added. The autonomous stop, the v2 attestation codec, the decision-identity binding and the registry re-resolution held under every probe I ran.

### Sol's findings: confirm or refute

| Sol finding | Result | Evidence |
|---|---|---|
| F1 P1: ADD on EXISTING/HOST_SUBREGION support bypasses F4 | **Confirmed, reproduced.** I grade it **P2** (still blocking), not P1: a human W2 reviewer approves the exact ADD plan and SAM support, so this is a missing decision-148 count gate, not an unreviewed grant. The PM sets the final severity | My probe (Sol's host variant): `_stored_review_probe` gives ordinary registry authority, `placement_for_child('job-1') is None`, and support assembly returns an edit request. Code: `support_assembly.py:516` and `candidate_coordinator.py:610,729` key on PLACEMENT regions or the publication marker, not on `operation == add`. In AUTOMATIC review mode, such a child also completes with no final count (`candidate_coordinator.py:617-628`) |
| F2 P2: English allowlist checks raw leaves; JSON escapes, XML entities, keys and comments bypass | **Partly confirmed (6 of 10 inputs reproduce), P2.** JSON **value** escapes are **refuted** at these bytes: `segment_prompt` decodes JSON string values, so `{"context":"犬"}`, `а`, `​` and `ａ` give decoded clause text and are refused with `placement prompt script is unsupported`. Sol's escaped-CJK registry grant and its `json.dumps(..., ensure_ascii=True)` property therefore do not reproduce here. XML numeric entities (3 inputs), a non-ASCII JSON key, a non-ASCII XML element name and an XML comment (whose content yields **no** clause) are admitted by `validate_source_attestation` | Reviewer script, same `_enhanced_proposal` construction as Sol, printing the enhanced clause texts and the validation outcome per input. Class: format-defined decoding plus dropped structural context. Plain-text siblings (`No %D0%B0nimals`, `No &#x430;nimals` in a plain prompt) are also admitted. They have no format-defined decoding, so they stay a human-judgment residual, not part of this finding |
| F3 P2: final ACCEPT completes after the bound SOURCE attestation is lost | **Confirmed, reproduced, P2** | Probe: after the final count, overwrite the parent's PLACEMENT_ATTESTATION bytes. `registry.resolve_placement` now raises, but `review_candidate(ACCEPT)` returns `COMPLETED` with one editor-double call. Path: `review_candidate` -> `require_placement_final_count` -> `validate_final_count_attestation` -> `published_placement_proposal` (`reviewed_placement.py:1261-1288`) never calls `resolve_attested_decision` |
| F4 P2: holdout gate does not observe executable permissions | **Confirmed as a claim and test-scope issue; downgraded to P3, non-blocking.** Under R3, only a human attestation can mint an executable placement permission, and a CPU holdout cannot produce a genuine human decision. The test non-vacuously proves the autonomous stop (bindable > 0, zero calls, every addition reviewed). The executable boundary belongs to the attack table, the registry and the operator tests (author M4/M5 killed). The wrong outcome Sol names is an overstated claim in the handoff ("zero unsafe executable permissions"), which section 13 assigns to the PM as a wording fix. Scoring synthetic "human" attestations against gold would only test the validator against fabricated reviewer input | `tests/unit/test_r3_semantic_attestation.py:1241-1304` uses only `approved()` policies. Recommended wording: "autonomous-stop holdout regression; executable-permission safety is covered by the attestation attack table and registry tests; F1/F2 populations are outside this gate" |

### New findings

#### O1 - P2: a non-addition edit on a placement footprint is now always refused (reproduced)

- **Bug class:** authorization gate keyed on region kind instead of operation. This is the same root cause as F1, in the opposite direction: F1 lets ADD through when there is no PLACEMENT region (under-inclusive), and O1 blocks a PLACEMENT region that has no ADD (over-inclusive).
- **Location:** `src/image_correction/support_assembly.py:514-520`, combined with `src/image_correction/placement_authority.py:110-113` (authority needs `placement_approval == "review_required"` and exactly one ADD edit) and `src/image_correction/audit_plan.py:644-650` (`reshape_pose` requires a PLACEMENT region).
- **Root cause:** R3 removed the `approved_scope` exemption for every PLACEMENT region. Registry placement authority can only exist for a single-ADD F4 plan. So `reshape_pose`, and `relation` or `interaction` edits that use a future footprint, can never get support again. Decision 148 covers additions only, and the handoff does not disclose this change.
- **Steps:**
  1. Take `tests/unit/test_support_assembly.py::_request("placement")` and set `edits[0].operation` to `reshape_pose` or `relation`.
  2. Revalidate it with `CorrectionPolicy(allow_pose_change=True, allow_layout_change=True, placement_approval="approved_scope", preservation_mode="semantic")`, then recompute the plan and policy digests.
  3. Call `assemble_correction_pipeline_input(..., preservation_strategy=NATIVE_ONLY_PRESERVATION)`.
  4. Run the same probe against a `git archive HEAD src` export, with the origin asserted per test.
- **Observed:** worktree gives `unsupported` / `placement_not_permitted`, with no edit request, for both operations. HEAD gives `ready`, with an edit request, for both.
- **Expected:** decision 148 gates additions only. A non-addition edit keeps its pre-R3 reviewed `approved_scope` route, or its removal is an explicit, documented PM decision pending user review.
- **Wrong outcome:** a user-permitted (pose or layout permission), human-reviewed W2 pose or relation correction that executed before R3 now ends as UNSUPPORTED. It is fail-closed, but it removes capability outside the approved scope without a recorded decision.
- **Sibling sweep:** `reshape_pose`, `relation` (reproduced), `interaction` (same `LAYOUT_CHANGING_OPERATIONS` path, reasoned), ADD with PLACEMENT (correctly gated), ADD without PLACEMENT (F1). `audit_plan.py:651-667` still exempts `approved_scope` at plan validation, so validation and support now disagree.
- **Minimal fix (together with F1):** key the attestation and authority requirement on `operation is ADD`, whatever the region kind. Keep the pre-R3 rule for non-ADD PLACEMENT edits, or refuse them explicitly with a distinct reason code under a recorded PM decision. Add both directions to the attack table.

#### O2 - P3: two new enforcement points have no tracked test (reproduced by mutants)

- **MA:** delete the re-validation `validate_final_count_attestation(...)` inside `require_placement_final_count` (`reviewed_placement.py:1386`). Its focused tests (`-k "final_count or automatic_review_mode"`, 5 tests) **all pass, so the mutant survives**. No test changes the displayed or composite artifact, or the proposal, after the count is recorded and before ACCEPT.
- **MB:** replace the new `resolve_attested_decision(...)` in `_verify_placement_lineage` (`correction_review_operator.py:1795`) with `pass`. The test run covers the R3 file and `test_reviewed_placement.py` (187 tests), and **all pass, so the mutant survives**. Today the registry check masks it.
- **Effect:** the behaviour is correct today, but a regression at either point would go unnoticed. That matters because F3's fix will add an ACCEPT-time check of the same kind.
- **Fix:** add one test per point: change the displayed bytes after the count, then ACCEPT; and, with the registry check monkeypatched, check that the lineage check alone refuses.

#### O3 - P3: documentation contradicts the code (PM wording fix, no attempt cost)

- `docs/upstream-integration.md:40-51` still documents the `correction-placement-decision-v1` accept packet and says acceptance creates the child. That packet is now refused. The page also does not mention the final-count step.
- `docs/architecture.md:68` still says `approved_scope` plans for execution.
- The N056 status line still says "not ... a runtime repair".
- No operator recipe exists for `correction-placement-final-count`: how to get `displayed_artifact_id`, `displayed_sha256` and `candidate_result_sha256`, and the box coordinate frame.

Lean delivery defers docs to acceptance, but section 13 forbids an attempt from leaving a document that contradicts the code.

#### O4 - P3: operator completeness and count-scope wording (reasoned plus probe)

- The SOURCE review page has a template. The final count has no display and no template producer: the CLI only records a JSON file that the operator must assemble.
- Neither the page nor any final-count guidance states the decision-148 scope ("whole image or the named place"). The probe printed `named place` False, `whole image` False, `unlisted` True for the review HTML.
- For a located count ("two cups on the table"), a reviewer can count a cup elsewhere as "unlisted" and refuse. This fails closed (over-refusal), but it adds review cost.
- **Fix:** state the scope rule on the page, and add a read-only final-count display/template command, or document the exact lookup.

#### O5 - P3: guard-absent profiles still spend the placement call (reasoned)

- **Path:** with `placement_planning` enabled and `placement_semantic_guard` absent, `_place_missing_objects` (`audit_service.py:451-468`) still runs the `review_required` placement call. It also publishes a v2 proposal, which `validate_source_attestation` always refuses (`attested placement is not configured`).
- **Effect:** a VLM call and a proposal that can never be accepted, which contradicts "absent means off" in `configs/README.md`.
- **Fix:** pass the guard's presence to the auditor and skip the call with a review reason when it is absent; add an override test.

### Non-blocking notes

- **Final-count write race (fail-closed).** Two concurrent `record_placement_final_count` calls can both pass the "no final attestation yet" check and store two records. ACCEPT then always refuses (`exactly one`). There is no wrong authorization. Moving the check into one store transaction would close it.
- **Orphan SOURCE attestations (fail-closed).** An attestation stored before `record_placement_decision` fails (etag, chronology, deadline) remains as an orphan. Once orphans exceed `MAX_STORED_ATTESTATIONS` (64), resolution for that parent refuses. The decision identity binds the exact record digest, so an orphan never substitutes.
- **Starter table coverage.** The table lacks common plural and collective heads such as `people`. A NEGATIVE "no people" does not veto an added "man". By design the human checklist is the closure, and the table is a recommendation.
- **Leftover process.** A `scripts/wp8_editor_comparison.py run-phase` Python process (PID 27596, started 23:41, main project root) existed before this review. It is not mine and was not touched.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| Authorization: addition boundary | Code paths: audit service stop, support preflight, `placement_authorizes_plan`, registry, W2 lineage, coordinator gates; probes for F1 and O1 against the worktree and against a HEAD export | F1 confirmed; **O1 new** |
| Evidence binding (SOURCE) | Decision identity domain and record digest, reviewer/time counterparts, orphan handling, registry and lineage re-resolution, ACCEPT path; F3 probe | F3 confirmed; MB gap (O2) |
| Evidence binding (final count) | Ordinal/result/displayed-artifact binding, once-per-child rule, ACCEPT re-validation; mutant MA | Correct today; MA gap (O2); race note |
| Language and script guard | 10 Sol inputs plus 2 plain-text siblings through `placement_clause_checklist` and `validate_source_attestation` | F2 narrowed (6/10); JSON value escapes refused |
| Veto table | Closure direction, synonyms, monotonicity reasoning over `_bind_group` (every table-induced branch ends in refusal or the pre-R3 path), schema validation; mutant MC | Killed by `test_r3_table_negation_routes_to_review[no vehicle-automobile]`; no grant path found |
| Compatibility and versioning | v1/v2 proposal `exclude_if` bytes, v1 accept refused, v2 reject without attestation, single packet entry point (`_fork_accepted_placement` is the only decision writer), store kinds | No defect |
| Failure paths and lifecycle | Store write ordering, already-decided check, CLI `finally` close, cancellation/deadline/state checks for the final count | Notes only; no new defect |
| Security and secrets | HTML escaping of clause text, ids and template; CLI path containment under `runs/`, byte bound, actor ownership; no secret handling touched; `.secrets/` not opened | No defect |
| Configuration audit | Four profile blocks byte-identical (same SHA of added lines); schema bounds; explicit-key rule; null-dump omission; audit rows against code; literal classes | Rows consistent; O5 (call spent while off) |
| Tests and mutation | New R3 file under `explore`; Sol's runs reused for the other delta files (same bytes); 3 reviewer mutants | 156 passed; MA and MB survived, MC killed |
| Docs | configs README, upstream-integration, architecture, N056 status | O3 |
| Hash scopes and requalification | Author's stale-scope list against changed modules; holdout SHA pin | Consistent; not rebound |

### Configuration audit (reviewer verification)

| Value | Validation / profile | Override or failure evidence | Class | Reviewer result |
|---|---|---|---|---|
| `placement_semantic_guard` block | Optional, explicit keys, omitted from dumps when null; same 33-line block in dev, linux-h200, external-qwen example and correction example | Author tests listed in the audit; profile identity checked by hash | configurable | OK; O5 (absent still spends the call) |
| `.supported_languages` | `Literal["en"]`, exactly one | Invalid-value tests (no non-default valid value exists) | configurable, single allowed value | OK; effect narrowed by F2 |
| `.veto_hypernyms` / `.veto_synonyms` | Bounds, regex, uniqueness, acyclicity, no edge inside a group | Toy override and invalid rows; mutant MC killed | configurable | OK |
| `_ENGLISH_EXTRA_CHARACTERS` allowlist | Safety-bound literal | `test_r3_english_script_allowlist` | safety-bound | Raw-character check: F2 |
| `placement_final_count_required`, record schemas, media types, domain, parser bounds | Protocol-bound constants | Codec and bound tests | protocol-bound | OK |
| Support gate without the `approved_scope` exemption | Safety-bound behaviour | `test_approved_scope_placement_without_registry_authority_is_refused` | safety-bound | Over-broad for non-ADD edits (O1) |

This review changes no configuration. Configuration impact of the review: none.

### Tests, probes and mutants

Environment: canonical `.venv` Python. `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/Hypothesis storage under `<worktree>\.tmp\review-sem-opus`. The import origin was asserted: interpreter path, `image_correction.__file__` under the worktree `src`, user site False.

| Command | Result | Label |
|---|---|---|
| `pytest tests/unit/test_r3_semantic_attestation.py -o pythonpath=<wt>/src --no-cov -p no:cacheprovider -n 2 --hypothesis-profile=explore --basetemp=.tmp/review-sem-opus/r3 -q` | **156 passed** in 48.9 s | unit / mock_contract |
| Reviewer probe file (O1 x2, F1, F2 x3, F3, page wording): `pytest .tmp/review-sem-opus/test_opus_probes.py -p tests.conftest -o pythonpath=<wt>/src --no-cov -p no:cacheprovider -q -s` | 7 passed, 1 failed. The failure is the JSON-value case that refutes part of F2 | mock_contract probe |
| O1 against `git archive HEAD src` (origin asserted to the export) | 2 passed: `ready`, with an edit request, at HEAD | mock_contract probe |
| F2 table script over Sol's 10 inputs plus 2 siblings | 4 refused, 8 admitted (6 Sol inputs plus 2 plain siblings) | mock_contract probe |
| Mutants on a copied `src`, focused tests, `-n 2`, `-o pythonpath=<copy>/src`, origin plugin asserting the copy in every process | MA survived (5 passed), MB survived (187 passed), MC killed (2 failed under `-x`) | mutation |
| Origin-guard negative control (mutant copy expected, ini `pythonpath` not overridden) | Internal error at configure, as intended; this proves the guard detects a worktree import | harness control |

Harness errors that are not product defects: the first mutant run failed before testing because the `mutbase` parent directory did not exist (fixed, then rerun); the Bash tool failed to start (`ENAMETOOLONG`), so PowerShell was used.

### not_run

- Already run on the same bytes, not repeated: Sol's runs of `test_reviewed_placement*.py`, `test_support_assembly.py` and the changed `test_missing_object_placement.py` tests.
- Ruff, flake8 and mypy: no concrete suspicion.
- Full suite: worktree rule.
- The author's 10 mutants: not replayed.
- Live model, editor, GPU, network and cloud work; human visual-count or semantic quality evaluation; Linux and CI; WP8/F4 requalification.
- The pre-existing 8 hosted-placement failures, the `test_cli` doctor failure and the WP12 profile failure: not replayed.

### Cleanup

The reviewer scratch `.tmp/review-sem-opus` (probes, HEAD export, three mutant `src` copies, basetemps, Hypothesis storage) was removed with Python `shutil.rmtree`, after an `os.walk(followlinks=False)` check found no links or junctions. **39,581,141 bytes (37.7 MiB) reclaimed**; the path no longer exists. `.tmp/review-sem-sol.md` (Sol's report) is untouched. My runs created no `.tmp/tests` fixture directories. I started no servers or workers; all my pytest processes exited.

### Handoff: four labels

- **Current status:** REVIEWING. Opus first review FAIL. Blocking: F1 (P1 per Sol, P2 per Opus), F2 (P2, narrowed to XML entity decoding and dropped structural context), F3 (P2) and O1 (P2). Non-blocking: F4 (P3 claim), O2-O5 (P3).
- **What was already done:** both high-risk first reviews on the same bytes. Sol's four classes were checked independently, with one refuted sub-case (JSON value escapes). A new over-inclusive sibling of F1 (O1) was reproduced against HEAD and the worktree. Three reviewer mutants ran. The scratch was deleted.
- **What the next agent must do:**
  1. PM: merge both reviews into one list.
  2. Fix F1 and O1 together: gate on the ADD operation, not the region kind.
  3. Fix F2: validate the decoded XML view, and refuse or render keys, element names and comments.
  4. Fix F3: re-resolve the SOURCE attestation at final-count recording and at ACCEPT.
  5. Add tests for O2.
  6. PM: fix O3 and narrow the F4 claim at integration.
  7. Then a delta re-review.
- **What must not be repeated:** do not re-test JSON-value escapes as an F2 bypass; they are decoded and refused. Do not "fix" F1 by extending the PLACEMENT-region gate, which deepens O1. Do not treat the holdout gate as executable-boundary evidence. Do not replay unchanged suites or mutants.

## PM triage of implementation attempt 1 (Sol review + Opus review, 2026-10-06)

This is one deduplicated list. Attempt 2 fixes every item in one pass, fixing each as a bug class with a recorded sibling sweep (decision 130). It is review round 2 of 2 for this chain.

| ID | Sev | Source | Decision |
|---|---|---|---|
| S1 | P1 (wrong authorization) | Sol F1, Opus confirmed (graded P2); Opus O1 | **Gate on the declared ADD operation, not on the region type or the publication marker.** An ADD edit is executable only with its frozen placement support and a bound v2 F4 authority with SOURCE attestation. Every other ADD combination (EXISTING, HOST_SUBREGION, mixed) refuses fail-closed. Non-ADD edits that use a placement footprint (`reshape_pose`, `relation`) get back their pre-R3 `approved_scope` behaviour under human review, because decision 148 covers additions only. The final-count requirement at candidate review keys on ADD too. Old bytes stay readable; old executable ADD authorizations without v2 attestation refuse and are never silently upgraded. Add both region-family probes and the O1 probe to the attack table as tracked tests. |
| S2 | P2 | Sol F2, narrowed by Opus (JSON value escapes are already refused) | **Validate a format-aware decoded recognition view that covers every meaningful structural part.** That means decoded XML numeric and character entities, JSON keys, XML element and attribute names, and XML comments. Any decoded code point outside the allowlist refuses. Structural context that cannot be certified refuses rather than being dropped; comments must never disappear silently. The review checklist renders the same complete context. Do not normalize full-width or confusable text into a safe form. Add generated encoding-equivalence property tests (direct, JSON-escaped, XML-entity, key, name and comment forms must agree). |
| S3 | P2 | Sol F3, Opus confirmed | **At final-count recording and at final ACCEPT, re-resolve and validate the exact decision-bound SOURCE attestation and its lineage** through a read-only evidence check. Do not widen the executable registry's job states. Add tracked siblings: missing and corrupt SOURCE, each before and after the final proof. |
| S4 | P3 (claim) | Sol F4, Opus downgraded | Rename and narrow the holdout gate claim to "autonomous-stop regression". Report attempted and skipped holdout cases and stop silently skipping failed ledger construction. Under R3, executable permission exists only through human attestation, so the CPU protocol evidence for that boundary is the S1-S3 tracked tests. Do not claim semantic or count truth qualification. |
| S5 | P3 | Opus O2 | Add tests that kill the two surviving mutants: the final-count re-check at ACCEPT, and the attestation check in the reviewed-plan lineage. |
| S6 | P3 | Opus O3 | Fix the docs that now contradict the code: `docs/upstream-integration.md` (v1 accept packet), `docs/architecture.md:68` (`approved_scope` placement), the N056 status line, and an operator recipe for `correction-placement-final-count`. This attempt is the candidate accepted attempt. |
| S7 | P3 | Opus O4 | The final-count review renders the clause text beside each count field and states that the count covers what the clause names (its region or relation), not the whole image unless the clause says so. **PM decision pending user review.** |
| S8 | P3 | Opus O5 | When `placement_semantic_guard` is absent, refuse before the placement VLM call instead of spending it and publishing a proposal that can never be accepted. If this is not a small change, record it as a residual. |

Rules for attempt 2:
- No commits.
- Delta tests plus the new regressions only, with at most 2 workers, `--no-cov -p no:cacheprovider`, and the basetemp under the worktree `.tmp/`. One explore-profile run of the property tests.
- Run ruff, ruff format check, flake8 and mypy on the changed files.
- At most about 8 targeted mutants over the S1-S3 and S5 lines.
- Delete your scratch.

Append "Implementation attempt 2" with:
- the fix-per-finding table and the sibling sweeps;
- the checks;
- the updated configuration audit and residuals;
- not_run;
- the four labels.

## Implementation attempt 2 (R3, Claude Code `opus-implementer-high`, 2026-10-06)

Same host, model (`claude-opus-5-5`), agent definition (`.claude/agents/opus-implementer-high.md`, effort high), skills (`config-audit`, `handoff-report`; `gpu-live-run` loaded, unused) and tier 3 as attempt 1. Scope: the PM triage list S1-S8 above, fixed in one pass as bug classes. Review round 2 of 2 and the candidate accepted attempt, so the central docs are updated once here. No commit. Worktree `r3-semantic-20261005`, base HEAD `a02d6f6`.

### Fix per finding and sibling sweeps

| ID | Fix (class, invariant) | Where | Sibling sweep (tracked tests) |
|---|---|---|---|
| S1 | **Authority keys on the declared ADD operation.** Support assembly refuses any plan with an ADD edit, whatever its region family, unless the registry placement authority (`placement_authorizes_plan`: one ADD edit, matching PLACEMENT region, plan hash, `review_required`) admits it; a non-ADD edit on a placement footprint keeps the pre-R3 `approved_scope` exemption. The registry's `_validate_review_binding` (registration and every load) refuses a stored ADD authorization unless `resolve_placement` returns attested v2 authority for the exact plan, so old ADD authorizations refuse and are never upgraded. The coordinator's final-count requirement keys on the stored authorization: a placement child, any declared ADD, an unknown or non-string operation, empty edits, duplicate keys, unparsable bytes, or a missing/unreadable record all require the final count (`authorization_declares_addition`, strict JSON, fail-closed). | `support_assembly.py:514-525`, `reviewed_authorizations.py:676-689`, `candidate_coordinator.py:833-852`, `reviewed_placement.authorization_declares_addition` | ADD on EXISTING and on HOST_SUBREGION (support refuses, 0 SAM calls, non-ADD control READY); stored ADD on both families (registry refuses at resolve and manifest; control resolves); `reshape_pose` and `relation` on a placement footprint READY under `approved_scope`, invalid under `review_required` without authority; coordinator rows replace, non-ADD footprint, `add`, `ADD`, no plan, unreadable, duplicate key, no edits, non-string operation, plus missing and store-error records at ACCEPT (`test_r3_unreadable_route_authorization_at_review_requires_the_final_count`, added after mutant M4 survived) |
| S2 | **Structure-complete decoded recognition view.** `recognition_views` iterates XML character references, JSON/C escapes (`\u`, `\U`, `\x`, octal, short escapes, `\N{}`) and percent-decoding to a fixed point (at most 4 rounds; more refuses); invalid, surrogate or out-of-range code points decode to U+FFFD, which fails the allowlist. No NFKC or confusable folding. `prompt_recognition_problems` certifies structure: JSON keys and every terminal value are covered (nulls, empty containers and terminal values that no clause covers refuse); XML element and attribute names, comments, processing instructions, DOCTYPE, unknown or unbound `kind` attributes, dropped attributes/elements and uncovered text refuse; a coverage map refuses any prompt byte that no clause or structural token accounts for. `validate_source_attestation` refuses when any problem exists, and the review page renders the codes, each clause's location, declared kind and decoded text. | `reviewed_placement.py` (`recognition_views`, `prompt_recognition_problems`, `placement_prompt_problems`, checklist fields, `_attestation_review_html`) | `test_r3_recognition_attack_table` (about 45 rows: prose percent/entity/escape/octal forms, JSON keys, escapes, nulls, empty containers, numbers, XML entities in text and attributes, names, comments, PIs, DOCTYPE, CDATA, kind binding, tags); `test_r3_encoding_equivalence_property` (direct, percent, entity, JSON raw, JSON escaped, JSON key, XML text, hex and decimal references, element and attribute names must agree with the raw allowlist verdict; comments always refuse); no-normalization unit test; attestation refusal and rendering test |
| S3 | **Re-resolve the decision-bound SOURCE attestation on every use.** `published_placement_proposal`, used by recording the final count and by `require_placement_final_count` at ACCEPT, now ends with `validate_placement_child_lineage` and `resolve_attested_decision` (read-only; executable job states are not widened). | `reviewed_placement.py:1608-1613` | missing and corrupt SOURCE attestation, each before and after the final count (record refuses; ACCEPT refuses, no editor call, state unchanged) |
| S4 | Holdout test renamed `test_r3_heldout_autonomous_stop_regression`; it records attempted, skipped (0), addition and stopped counts with `record_property` and no longer swallows ledger-construction failures. The claim is narrowed to an autonomous-stop regression; executable-permission evidence is the S1-S3 tracked tests. | `tests/unit/test_r3_semantic_attestation.py` | 12 attempted, 0 skipped |
| S5 | Tests killing reviewer mutants MA and MB: change the displayed image after the final count, then ACCEPT refuses; with the registry check monkeypatched away, the reviewed-plan lineage alone refuses a missing attestation. | same file | author mutants M6 and M7 (MA, MB) killed |
| S6 | Docs: `docs/upstream-integration.md` (v2 packet, refusal list, v1 bare accept refused, final-count recipe with the show and record commands, identity fields, box frame, scope rule), `docs/architecture.md:68`, `configs/README.md`, N056 status line plus an implementation-status section, `docs/note/README.md` row. | docs | links checked by reading; no generated doc check exists |
| S7 | New read-only `correction-placement-final-count-show` writes a create-only HTML page under `runs/`: the displayed image, the clause text whose requirement ids the plan's edits name (all clauses with a note when none match), the count fields, the 0-1000 top-left box frame, every bound identity and a fail-closed template (`unresolved: true`, no instances). Both the SOURCE page and this page state the scope rule: the count covers what its clause names (its region or relation), not the whole image unless the clause says so. **PM decision pending user review.** | `reviewed_placement.placement_final_count_template` / `placement_final_count_review_html`, `cli.py` | `test_r3_final_count_review_page_binds_identities_and_scope` (template, page, CLI round trip), parser test |
| S8 | Without `placement_semantic_guard` the runtime gives the auditor no placement limits, so the audit spends no placement call and publishes no proposal (`placement_not_configured`). | `requirement_runtime.py` | `test_r3_absent_guard_spends_no_placement_call` |

**Shared-fixture consumers (found by this attempt's wider delta).** Attempt 1 already refused ADD placement support under `approved_scope`, but its 32-file delta did not include 35 transport and geometry tests (`test_gemini_correction_route`, `test_openai_images_correction_route`, `test_openai_images_production_and_geometry`, `test_composite_transforms`, `test_reviewed_authorization_bindings`) that reuse `test_support_assembly._request(kind="placement")` only as a SAM-free support region; neither first review ran them. They now use a new fixture kind `footprint` (a non-ADD `relation` edit on the same placement footprint under `approved_scope` with layout change allowed), which keeps their transport intent. Two `test_correction_jobs_api` tests stored the dummy authorization payload `{"reviewed":"test-only"}`; under S1 an unreadable payload requires the final count, so the double now declares a non-ADD plan operation. Production payloads are always the structured authorization the registry validated, and every executed candidate has a route record.

### PM decisions pending user review (new in attempt 2; conservative, reversible)

1. The S7 count scope: a count covers what its clause names (region or relation), not the whole image unless the clause says so.
2. A missing or unreadable route authorization at candidate review requires the final count; since no placement publication exists for such a job, ACCEPT cannot complete and the operator rejects.
3. Backslash sequences in prose are decoded as escapes for recognition, so a prompt holding a Windows path or `\b` can refuse (over-refusal, never a grant).
4. Transport tests moved to the non-ADD `footprint` fixture rather than gaining synthetic F4 authority.

### Checks

| Check | Command (worktree, canonical `.venv`, `PYTHONPATH=src`, no user site, TEMP/TMP and Hypothesis under `.tmp/a2`) | Result |
|---|---|---|
| Lint and types | `ruff check`, `ruff format --check`, `flake8` on the 26 changed Python files; `mypy` (project scope) | all clean; mypy no issues in 172 files |
| Delta (wide) | `pytest -n 2 --no-cov -p no:cacheprovider` over 61 test files that import a changed module, plus `tests/integration/test_qwen_audit_service.py` | 6795 passed, 8 skipped, 49 failed: 37 R3 fixture consumers (fixed below), 12 not R3 (below) |
| Regressed files after the fixture fix | 8 files (the 6 above, `test_correction_runtime`, `test_support_assembly`) | 384 passed |
| Core rerun on final bytes | R3 file, coordinator, registry, `test_reviewed_placement*`, missing-object placement, evidence hash scopes, CLI, operator, runtime | 4317 passed, 9 failed (the attempt-1 pre-existing 8 hosted-placement tests and the `test_cli` doctor test) |
| WP8 and store | `test_wp8_evaluation`, `test_wp8_live_io`, `test_wp8_live`, `test_correction_jobs` | 278 passed, 1 skipped |
| Explore pass | `--hypothesis-profile=explore` on `test_r3_semantic_attestation.py` and `test_reviewed_placement_properties.py` | 239 passed |
| Deep property hunt | the S2 encoding-equivalence body, 3000 random examples, no database (scratch script) | passed |
| Mutants | 8 changed-line mutants, copied `src`, focused tests, `-o pythonpath=<copy>/src` (forward slashes) and a session-start plugin asserting the copy's import origin | 8/8 killed (M4 survived once; a regression test was added, then killed) |

The 12 failures that are not R3: the 8 hosted-placement and `test_cli` doctor failures recorded in attempt 1; `test_flux2_private_http::test_windows_venv_launcher_and_real_child_share_the_owned_job` and `test_qwen21_capacity_one::test_cli_selects_a_capacity_one_listener_by_its_local_services_key` (`ProjectPathError`: the worktree has no project `.venv`; both fail identically on a `git archive HEAD` export); and `test_plural_decision_codec::test_codec_import_origin_is_the_selected_source_tree`, a harness artifact of passing `-o pythonpath=` with backslashes (pytest drops them); with forward slashes the file passes (43 passed).

Mutants (all killed):
- **M1:** support `adds = False`. Killed by the EXISTING/HOST ADD test.
- **M2:** registry ADD check disabled. Killed by the stored-addition registry test.
- **M3:** `authorization_declares_addition` ignores `add`. Killed by the coordinator ADD row.
- **M4:** a missing route record means no final count. Survived the first run; killed by the new unreadable-record test.
- **M5:** S3 re-resolution removed from `published_placement_proposal`. Killed.
- **M6 (MA):** ACCEPT skips the final-count re-validation. Killed.
- **M7 (MB):** the lineage check skips `resolve_attested_decision`. Killed.
- **M8:** `validate_source_attestation` ignores prompt problems. Killed.

### Configuration audit (attempt 2 delta; attempt-1 rows unchanged)

| Configuration path / value | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `placement_semantic_guard` absent | runtime passes no placement limits | profiles without the block | `test_r3_absent_guard_spends_no_placement_call` | configurable (absent = off, now also no call) |
| ADD-operation gate (support, registry, coordinator) | `EditOperationKind.ADD`, strict JSON | n/a | S1 rows above | safety-bound |
| Non-ADD footprint `approved_scope` exemption | policy `placement_approval`, `allow_pose_change` / `allow_layout_change` | existing policy fields | `test_r3_non_addition_placement_footprint_keeps_approved_scope` | configurable (existing policy) |
| `_MAX_DECODE_ROUNDS = 4`, U+FFFD replacement, five XML named entities, escape grammar, `_XML_DECLARATION` (version, encoding, standalone) | refuse when unsettled or unknown | n/a | attack table, `test_r3_recognition_views_decode_without_normalizing`, property | protocol-bound |
| Recognition problem codes (`prompt_script_unsupported`, `json_*`, `xml_*`, `prompt_text_dropped`) | fixed vocabulary | n/a | attack table | protocol-bound |
| S7 scope-rule text on both pages | fixed HTML | n/a | page tests | safety-bound wording; PM decision pending user review |
| CLI `correction-placement-final-count-show`: `--project-root`, `--config` (default `configs/dev.yaml` like the other operator commands), `--child-job-id`, `--output` | output under `runs/`, create-only, child must await candidate review with one current reviewable candidate | n/a | `test_r3_final_count_review_page_binds_identities_and_scope`, parser test | configurable CLI input |

No model, provider, endpoint, device, dtype, memory, worker, concurrency, geometry, inference, timeout, retry, cache, output-directory or lifecycle value changed. Profiles are unchanged since attempt 1.

### Residuals

- Over-refusal by design: backslash sequences (Windows paths, `\b`) in prose; XML namespaced or comment-bearing prompts; non-ASCII names anywhere in the structure.
- English descriptions of characters (`the letter a with a hat`) are not decoded; the human clause review is the closure.
- Human semantic or counting error stays possible; the attestation binds the reviewer's statement, not ground truth.
- Attempt-1 notes stay open: the final-count write race and orphan SOURCE attestations (both fail-closed), starter-table coverage (`people`).
- The 8 hosted-placement fixture tests still need a separate repair (review_required policy, registry authority and preview evidence).
- Stale hash scopes from attempt 1 are unchanged in kind and not rebound; requalification follows the merge.

### not_run

GPU, cloud, network, live model, editor and SAM runs; Linux and Windows CI; the full suite (worktree rule); WP8/F4 requalification and evidence regeneration; a human review of the two review pages and the starter table; independent re-review (pending); replays of attempt-1 mutants (their targets did not change, except M8 of attempt 1, whose line S1 replaced and the new M1 covers).

### Handoff: four labels

- **Current status:** attempt 2 implemented and self-reviewed against every S1-S8 item and the section 13 checklist; awaiting the round-2 delta re-review (Sol 6.1 plus a fresh Opus).
- **What was already done:** S1-S8 code and tests, the shared-fixture repair, docs (upstream integration, architecture, configs README, N056 and its index, implementation notes, lessons), checks and 8 killed mutants above; scratch deleted.
- **What the next agent must do:** re-review the delta only (S1-S8, the fixture move and the M4 test); then the PM integrates, requalifies the stale scopes once and opens the hosted-placement fixture repair task.
- **What must not be repeated:** gating on region kind or the publication marker; normalizing the recognition view; trusting a SOURCE attestation resolved only at fork time; claiming executable-boundary evidence from the holdout; running a delta that omits importers of a changed shared test fixture.

## Opus review round 2 (implementation attempt 2)

Fresh Claude Opus 5.5 (`claude-opus-5-5`), delta re-review (review round 2 of 2), agent review under user delegation, 2026-10-06. Branch `r3-semantic-20261005`, HEAD `a02d6f692f16038f52a56c1f49fd5ef49eaa83d3`, uncommitted attempt 2. Windows CPU only; labelled doubles; no source, test, contract, config or doc edits (only this append); no commit. A fresh Codex Sol reviewer reviewed the same bytes in parallel.

**Reviewed bytes** (taken before this append, so the full-diff digest no longer matches after it):

| Scope | SHA-256 | Bytes |
|---|---|---|
| `git diff HEAD` (all tracked changes, task file before this append) | `adf26590ae9c670dc12ff6f701d72071565b741cff566de50a31d5cd3512b797` | 249902 |
| `git diff HEAD -- . ':(exclude)tasks/R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md'` (code, tests, configs, docs) | `a7625dc4d724f9cf253788896b4e35cca4eb8ca3592e928b87279a3d648e8b29` | 189398 |
| Untracked `tests/unit/test_r3_semantic_attestation.py` | `d7a9070a7fa30aa9a34d7e3e6c03fa2c82159585927d37db37fe494c07a3200b` | 76639 |

### Verdict

**FAIL.** S2-S8 are fixed. S1 is fixed for the declared ADD label, but not as a bug class: an object absent from SOURCE can still reach an executable request, without a v2 F4 attestation and without a final count, when the reviewed plan labels the edit `replace`, `attribute`, `relation`, `interaction` or `reshape_pose` on a placement footprint (finding R2-O1, reproduced). It is the same root cause as S1/F1: the gate keys on a label that the plan author chooses, not on what the edit does. Decision 130 says a remaining wrong-authorization defect always blocks. Two P3 test gaps and some notes are added. This is review round 2 of 2, so section 13 now gives the PM the accept-or-redesign decision. R2-O1 is not fail-closed, so a residual cannot cover it.

### Per-finding fix table

| ID | Status | Evidence |
|---|---|---|
| S1 (ADD gate) | **Fixed for the ADD label; open as a class (R2-O1).** | Declared ADD on EXISTING, HOST_SUBREGION and PLACEMENT is refused in support, registry (registration and every load) and coordinator. Mixed ADD+other plans refuse (`placement_authorizes_plan` requires exactly one ADD edit; reasoned). Old stored ADD authorizations refuse at load (tracked test). My reviewer mutant R3 (ACCEPT keyed on the publication marker) was killed by `test_r3_final_count_keys_on_the_declared_add_operation[add]`. Open: non-ADD labels on an absent entity (R2-O1). |
| S2 (decoded, structure-complete view) | **Fixed.** No bypass found; over-refusal is bounded. | Corpus probe (counts only, no prompt text printed): WP13 holdout 6/12 refused, all 6 for `prompt_script_unsupported` (the non-English cases), so 0 English holdout prompts refused; WP13 tuning 2/5 refused, both script; `sprint4-cases.yaml` 0/15 refused. Of 24 crafted ordinary English prompts, 19 pass (including `50% OFF`, `Salt & pepper`, `C:\Users\photo`, markdown bullets and bold, tags with weights, JSON numbers and booleans, XML attributes). Refused by design: JSON `null` and `[]`, an empty XML element, `R&D;`. Refused, but not listed in the residuals: a markdown `---` separator line (`prompt_text_dropped`; see notes). |
| S3 (SOURCE re-resolution) | **Fixed for the SOURCE attestation.** The lineage half is untested (R2-O2). | Every transition re-resolves: registry `resolve_placement` (registration, routes, manifest), `published_placement_proposal` (final-count show, final-count record, ACCEPT). The tracked missing and corrupt rows run before and after the count. My mutant R1 dropped `validate_placement_child_lineage` from `published_placement_proposal`, and it **survived** (241 passed). |
| S4 (holdout claim) | Fixed. | The test was renamed, its scope narrowed, attempted and skipped counts are recorded, and ledger failures are no longer swallowed. |
| S5 (MA/MB tests) | Fixed. | Both tests exist and pass. The author's M6 and M7 were killed. |
| S6 (docs) | Fixed against the current code. | `docs/upstream-integration.md`, `docs/architecture.md`, `configs/README.md` and N056 all match the code. They also document the non-ADD footprint exemption, so they change with the R2-O1 fix. |
| S7 (final-count page and scope rule) | Fixed. It is a PM decision pending user review. | The show command is create-only under `runs/`, follows the same store pattern as `correction-placement-show`, and is covered by a page/CLI round-trip test. |
| S8 (absent guard spends no call) | Fixed. | `requirement_runtime` passes `placement=None` when the guard is absent. `test_r3_absent_guard_spends_no_placement_call` passes. |
| Fixture move (35 tests to `footprint`) | **Transport intent kept, but the new fixture is itself R2-O1.** | No transport, composite or route path branches on ADD (the only ADD branch is `_is_hosted_placement`, and these fixtures have no host parent). No ADD-with-authority coverage was lost: `test_support_requires_authority_and_preserves_exact_box_mask` still covers the exact ADD box mask with a registry token, and the F4 tests cover the registry. Pre-R3, these tests never exercised the authority branch either. However, `footprint` is a `relation` edit on entity `e1` with `visibility: not_observed` (`tests/unit/test_support_assembly.py:151-161`): it adds an absent object under a non-ADD label. Its tracked test `test_r3_non_addition_placement_footprint_keeps_approved_scope` (`:620`) asserts READY for that shape. |
| Regressions (WP8, jobs, coordinator, registry) | None found. | Delta files below all pass. `authorization_declares_addition` reads the real `encode_reviewed_execution_authorization` shape (registry probe gives False for a non-ADD plan), so ordinary candidates are not paused for a count. |

### Findings

#### R2-O1 - P1 per the PM's S1 grading (P2 under my round-1 grading; blocking either way): an absent object can be introduced under a non-ADD operation without F4 attestation or a final count (reproduced)

- **Bug class:** the authorization gate keys on a declared label instead of on the addition semantics (same class and root cause as S1/F1). Attempt 2 moved the key from the region kind to `operation == "add"`, but the plan author chooses the operation label.
- **Location:**
  - `src/image_correction/support_assembly.py:520-521`: `adds` checks only `EditOperationKind.ADD`, and the non-ADD `approved_scope` exemption then admits any PLACEMENT region.
  - `src/image_correction/reviewed_authorizations.py:681`: same ADD-only check.
  - `src/image_correction/reviewed_placement.py:1616-1644` (`authorization_declares_addition`): `"add"` only, so the coordinator neither pauses nor requires a count.
  - `src/image_correction/audit_plan.py:642-667`: no restriction on which operations may use a PLACEMENT region, and no visibility check on the targets of a PLACEMENT region or an edit. Only EXISTING and HOST_SUBREGION are restricted, at `:562`.
- **Entry points (reasoned trace):**
  - The W2 reviewed-plan fork. `correction_review_operator.py:1011` validates the operator-supplied `packet.reviewed_plan` with the same `AuditPlan.validate_payload`, for a `stronger_model_simulation` or human plan. `reconcile_audit_plan` checks no operation.
  - The configurable `full_audit_plan_v06` protocol (`audit_service.py:269-330`), whose VLM emits the whole plan, including regions and operation labels.
  - Both then pass W2 registration, the routes (`resolve_authority` and `resolve_placement`) and the coordinator.
- **Steps (reviewer probe, scratch pytest file, `-p tests.conftest`, origin asserted to the worktree `src`):**
  1. `request = with_operation(_request("placement"), op, policy)` (helpers from `tests/unit/test_support_assembly.py`). Here `op` is one of `replace`, `attribute` (policy `CorrectionPolicy(placement_approval="approved_scope", preservation_mode="semantic")`), or `interaction`, `relation`, `reshape_pose` (policy also with pose and layout change). The plan's entity `e1` has `visibility: not_observed`, and its only region is a PLACEMENT footprint.
  2. `assemble_correction_pipeline_input(request, preservation_strategy=NATIVE_ONLY_PRESERVATION)`.
  3. `_stored_review_probe(request)` (from `tests/unit/test_reviewed_authorizations.py`, which uses the real `encode_reviewed_execution_authorization`), then `registry.resolve_authority(authorization)`.
  4. `authorization_declares_addition(store.payloads["authorization"])`.
  5. Variant: the same with `replace`, and the requirement set to `status: violated, observation_type: not_observed` (an explicitly missing object).
- **Observed:** for all 6 rows, support is `ready` with an edit request (0 SAM calls), the registry returns `RegistryResolvedReview`, and the final count is not required (`False`). Under AUTOMATIC review, the tracked row `test_r3_final_count_keys_on_the_declared_add_operation[replace]` confirms that such a candidate reaches `COMPLETED`.
- **Expected:** decision 148 requires a human SOURCE-count and clause attestation for every addition, and a human final count before the result is accepted. An edit that introduces an entity not observed in SOURCE is an addition whatever its label. It must need the same attested v2 F4 authority as ADD, or refuse fail-closed.
- **Wrong outcome:** a W2-registered job draws an object that is absent from SOURCE into a placement footprint and completes, with no SOURCE-count or clause attestation and no final count. This is exactly the wrong authorization that S1 closed for the `add` label. `replace` and `attribute` need no pose or layout permission at all.
- **Sibling sweep:**
  - Reproduced: `replace`, `attribute`, `interaction`, `relation`, `reshape_pose` on an absent-entity footprint; `replace` with a `not_observed` requirement.
  - Correctly refused: declared ADD on EXISTING, HOST_SUBREGION and PLACEMENT; mixed ADD plans (reasoned).
  - Not reproduced: a non-ADD edit on a visible host (EXISTING or HOST_SUBREGION) with a `not_observed` requirement. My probe stopped at `support_ambiguous_visible_candidates`, a harness binding artifact. Code inspection shows no operation or requirement check on that path either, so it is a note for the fix's predicate, not a reproduced finding.
  - Already registered with the fix: `remove` and `global` on a footprint are not meaningful operations there.
- **Minimal fix (one shared predicate, applied at all three gates, plus validation):**
  1. Define `edit_introduces_object(plan, edit)` as true when any of these hold:
     - `operation is ADD`;
     - any target entity of the edit is not `visible` or `partial`;
     - any target entity of a PLACEMENT region of the edit is not `visible` or `partial`;
     - optionally, any positive requirement of the edit is `violated` with observation `not_observed`.
  2. Use it in `_preflight`, in `_validate_review_binding` and in `authorization_declares_addition`. The last one parses entities and regions too, and any doubt answers True.
  3. In plan validation, allow a PLACEMENT region only for ADD, or for `reshape_pose`, `relation` or `interaction` edits whose targets are all observed. Refuse `attribute`, `replace` and `remove` on a footprint.
  4. Move the 35-test `footprint` fixture to a legitimate shape: a `relation` or `reshape_pose` on a visible entity, with `box_xyxy_norm` set. Turn the 6 rows above into tracked attack-table rows.
  5. Update `docs/upstream-integration.md` and `configs/README.md`, so that the non-ADD exemption reads "existing (observed) object moved", not any non-ADD edit.

#### R2-O2 - P3: the child-lineage half of the S3 re-resolution has no tracked test (reproduced by mutant)

- **Location:** `src/image_correction/reviewed_placement.py:1611` (`validate_placement_child_lineage(store, proposal)` inside `published_placement_proposal`).
- **Steps:** on a copied `src`, delete that line and keep `resolve_attested_decision`. Run `tests/unit/test_r3_semantic_attestation.py tests/unit/test_reviewed_placement.py -n 2 -x` with `-o pythonpath=<copy>/src` and an origin guard plugin that asserts the copy in every process.
- **Observed:** 241 passed, so the mutant **survives**.
- **Expected:** S3 states that the final count and ACCEPT re-resolve "the child lineage read-only on every use". A lineage artifact that changes or disappears after the count should refuse ACCEPT.
- **Effect:** the behaviour is correct today, but a regression would be silent.
- **Fix:** add one row to `test_r3_final_count_and_accept_reresolve_the_source_attestation` (`:1586`) that corrupts or removes the child's reviewed-plan lineage artifact after the count, then expects both the record and ACCEPT to refuse with no editor call.

### Non-blocking notes

- **Tag-format dropped tokens untested (mutant R2 survived, 210 passed).** Marking every tag token as structural hides a punctuation-only token, such as `cat, !!!, sofa` or `negative: !!!`. The script check still covers non-ASCII, so the hidden content can only be ASCII punctuation, which is near-equivalent in meaning. A `tags` row in the recognition table would pin it.
- **Over-refusals not in the residuals list:**
  - A markdown separator line (`---`, `***`) in a multi-paragraph English prompt refuses as `prompt_text_dropped`. LLM-enhanced prompts commonly contain such lines.
  - The attempt-1 allowlist still refuses common copy-paste characters, such as NBSP, `é` (`café`), `°` and `×`.

  Both fail closed. Consider listing them in the residuals.
- **Escapes the recognition view does not decode (reasoned):** ES6/Rust-style `\u{732B}` in prose, and legacy HTML named references without a semicolon (`&eacute`) stay literal ASCII and pass. Prose has no format-defined decoding, and the reviewer sees the literal text, so this belongs to the same human-judgment residual as the round-1 plain-text siblings.
- **`.tmp/tests` fixture tree left in place.** It holds 329 entries, 1,723 files and 55,509,746 bytes, created 01:03-01:13 by the `project_tmp` fixture during my runs and Sol's concurrent run, which was still active at 01:15. I could not attribute ownership, and section 6 forbids deleting a tree that a running task uses. The PM should delete it once Sol has finished.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| S1 authorization (ordinary registry, operator fork, jobs API, stored replay, mixed, old authorizations) | Code trace of support, registry (`_validate_review_binding`, `_validate_support_evidence`), routes, coordinator and the operator fork validator; 6 reproduced probes; reviewer mutant R3 | R2-O1; ADD label correctly closed |
| S2 bypass and over-refusal | Decoder and structure code read in full; corpus probe (holdout, tuning, sprint4); 24 crafted English rows; JSON duplicate-kind, declared-kind and array-text cases reasoned against the segmenter; mutant R2 | No bypass; notes only |
| S3 SOURCE loss per transition | Fork, registration, route dispatch, final-count show, final-count record, ACCEPT; tracked missing and corrupt rows; mutant R1 | Fixed; R2-O2 test gap |
| S4-S8 | Tests and code read; delta tests run | Fixed |
| Fixture move | Diffs of the 9 changed consumer files; search for ADD branches in transports | Intent kept; fixture is R2-O1 |
| WP8 / jobs / coordinator regressions | `test_wp8_evaluation`, `test_correction_jobs`, `test_correction_jobs_api`, `test_candidate_coordinator`; shape of real authorization bytes | No regression |
| Evidence binding and versioning | v2 decision identity, record digest, re-resolution paths unchanged since round 1 | No new defect |
| Security and secrets | CLI show: path containment under `runs/`, create-only, no secret touched; `.secrets/` not opened | No defect |
| Configuration audit | Attempt-2 audit rows against code; S8 absent-guard row tested; profiles unchanged since attempt 1 | Rows consistent; the non-ADD exemption row is part of R2-O1 |
| Docs | upstream-integration, architecture, configs README, N056 | Match the code (change with the R2-O1 fix) |
| Lifecycle and cleanup | Store use in the new CLI matches the existing show command; my processes all exited | OK; `.tmp/tests` note |

### Tests, probes and mutants

Environment: canonical `.venv` Python. `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/Hypothesis storage under `<worktree>\.tmp\review-sem-opus-r2`. The import origin was asserted in every probe and in every mutant pytest process.

| Command | Result | Label |
|---|---|---|
| `pytest tests/unit/test_r3_semantic_attestation.py test_support_assembly.py test_reviewed_authorizations.py test_candidate_coordinator.py test_correction_jobs_api.py test_reviewed_authorization_bindings.py -o pythonpath=<wt>/src --no-cov -p no:cacheprovider -n 2 --hypothesis-profile=explore` | **695 passed** (84.6 s) | unit / mock_contract |
| `pytest tests/unit/test_reviewed_placement.py test_reviewed_placement_authority.py test_wp8_evaluation.py test_correction_jobs.py ... -n 2` | **170 passed, 1 skipped** (directory links unavailable) | unit / mock_contract |
| R2-O1 probe file (5 operations plus the missing-requirement variant) | 6 passed (each asserting the unsafe READY / resolve / no-count outcome) | mock_contract probe |
| Visible-host `not_observed` variant | 2 refused, `support_ambiguous_visible_candidates` (harness), not used as evidence | mock_contract probe |
| S2 corpus and ordinary-English probe script | Counts above | mock_contract probe |
| Mutants on a copied `src`, focused tests, `-n 2 -x`, origin guard | R1 (S3 lineage) **survived**; R2 (tag structure) **survived**; R3 (ACCEPT keyed on the publication marker) **killed** | mutation |

### not_run

- Ruff, flake8 and mypy: no concrete suspicion.
- The full suite: worktree rule.
- The author's 8 mutants: not replayed.
- The other files in the author's 61-file delta: their bytes are unchanged since the author's run, and none covers R2-O1.
- Live model, editor, SAM, GPU, network and cloud runs; a human review of the two review pages; Linux and CI; WP8/F4 requalification.
- Out of scope per the brief: the 8 pre-existing hosted-placement failures, the `test_cli` doctor failure and the 2 `ProjectPathError` failures.

### Cleanup

My scratch `.tmp/review-sem-opus-r2` (probes, three mutant `src` copies, basetemps, Hypothesis storage) was removed with Python `shutil.rmtree`, after an `os.walk(followlinks=False)` check found no links or junctions. **51,174,333 bytes (48.8 MiB) reclaimed**; the path no longer exists. Left in place: `.tmp/tests` (see notes), and Sol's files `.tmp/review-sem-sol*.md`, `.tmp/sol-sem-r2*`, which I did not touch. I started no servers or workers.

### Handoff: four labels

- **Current status:** REVIEWING. Opus round 2: **FAIL** on R2-O1 (P1 per the S1 grading, wrong authorization, not fail-closed). S2-S8 fixed. R2-O2 (P3) and notes are non-blocking. This was review round 2 of 2, so the PM decides between a redesign attempt and acceptance; acceptance cannot cover R2-O1 as a residual.
- **What was already done:** a delta re-review of S1-S8, the fixture move and regressions on the hashed bytes above. 6 reproduced probes for R2-O1, an S2 corpus and over-refusal probe, 865 delta tests passed, 3 reviewer mutants (1 killed, 2 survived). Scratch deleted.
- **What the next agent must do:**
  1. Replace the ADD-label predicate with one shared "introduces an object" predicate (ADD, or any unobserved target or placement-region entity, optionally any `not_observed` positive requirement), used by support, the registry and `authorization_declares_addition`.
  2. Restrict PLACEMENT regions to ADD, or to `reshape_pose`, `relation` and `interaction` on observed entities.
  3. Re-shape the `footprint` fixture and its tracked test to an observed entity, and add the R2-O1 rows to the attack table.
  4. Add the R2-O2 lineage row.
  5. Update the two docs that describe the non-ADD exemption.
- **What must not be repeated:**
  - Do not key the gate on any author-chosen label: region kind, publication marker or operation name.
  - Do not treat the `footprint` fixture as a legitimate non-addition while its entity is `not_observed`.
  - Do not re-test JSON value escapes or the S2 corpus. They are refused and certified above.
  - Do not replay unchanged suites or the author's mutants.
## PM decision after review round 2 (2026-10-06, decision 130): redesign attempt 3

**Status.** Sol round 2 (`.tmp/review-sem-sol-r2.md`) and Opus round 2 (above) both fail. S4-S8 are fixed. S1 is fixed only for the `add` label. The gate still trusts a label chosen by the plan author, so an object can be introduced through `replace`, `attribute`, `relation`, `interaction` or `reshape_pose` on a `not_observed` entity. This is a wrong authorization; it does not fail closed and cannot become a residual. Because this was the second review round, attempt 3 is a redesign to the stated invariant below, not another instance fix. It is Opus tier-3 attempt 3 of 4.

**Invariant I1 (allowlist; one shared predicate used at support assembly, the registry, the operator and jobs-API registration, and candidate review).**

An edit *introduces content* when either of these holds:
- (a) its operation is ADD;
- (b) any target entity of the edit, or of any region it uses, has visibility other than observed/visible in SOURCE.

The rules:
- An introducing edit is executable only with a bound v2 F4 authority, its SOURCE attestation, and the final-count obligation.
- A PLACEMENT or HOST_SUBREGION region may be used only by:
  - an introducing edit with that F4 authority; or
  - `reshape_pose`, `relation` or `interaction` whose target entities are all observed.
- Every other combination refuses fail-closed. The predicate never reads the instruction text; no keyword matching.
- **Residual, accepted and recorded:** a human-approved non-introducing edit on observed, existing support whose free-text instruction asks for an extra object. The plan reviewer certifies the plan, and the candidate review still applies.
- Generate operation × visibility × region-family consistency cases (Hypothesis) and turn every round-2 probe row into a tracked test. That covers the six Opus rows and Sol's operator, CLI and jobs-API rows.
- Change the `footprint` fixture to an observed entity, and update the two docs that describe the non-ADD exemption.

**Invariant I2 (decoded view as a fixed point).** The recognition view is the bounded fixed point of every supported decoder: the HTML entity decoder, which includes the legacy named references without a semicolon (Python `html.unescape` semantics), plus the JSON, XML and percent decoders.
- If any decoder changes the text, the decoded text is what gets checked.
- If an `&name` form cannot be certified, it refuses.
- Raw hashes are preserved. Nothing is normalized into safe text.
- Extend the generated property to entity names, delimiter variants and nested or mixed encodings. Sol's R2-F2 rows become tracked tests.

**Invariant I3 (durable success needs proof).** A durable success-terminal transition (COMPLETED) of an attested placement child runs a read-only check of the exact decision-bound SOURCE attestation and its lineage, inside the store's own transaction. It must not open a nested transaction. Stopping states (CANCELLED, TIMED_OUT, NEEDS_REVIEW, FAILED) stay exempt. Sol's two direct-transition probes become tracked tests.

**Also:**
- R2-O2: add a tracked child-lineage test that kills the surviving mutant.
- Tag-format punctuation-only token: add a tracked test.
- Record markdown `---` and empty JSON/XML refusals as deliberate over-refusal residuals.

**Rules for attempt 3:**
- No commits.
- Before running the delta, find every test file that imports a changed module or fixture (`rg -l`) and run those too, with at most 2 workers and `--no-cov -p no:cacheprovider`.
- Run ruff, flake8 and mypy.
- Run about 8 targeted mutants on I1-I3.
- Delete your scratch, including the worktree `.tmp/tests` left by the reviewers.
- Append "Implementation attempt 3".

**Re-review:** a fresh Sol 6.1 and a fresh Opus 5.5 check the I1-I3 invariants as a delta review.

## Implementation attempt 3 (R3, Claude Code `opus-implementer-high`, 2026-10-06)

Same host, model (`claude-opus-5-5`), agent definition (`.claude/agents/opus-implementer-high.md`, effort high), skills (`config-audit`, `handoff-report`; `gpu-live-run` loaded, unused) and tier 3 (attempt 3 of 4) as attempts 1-2. Scope: the redesign to invariants I1-I3 in the PM decision above, plus R2-O2, the tag-punctuation test and the residual records. It is the candidate accepted attempt, so the central docs are updated once here. No commit. Worktree `r3-semantic-20261005`, base HEAD `a02d6f6`.

### Configuration impact

None for user configuration: no model, provider, endpoint, device, dtype, memory, worker, concurrency, geometry, inference, timeout, retry, cache, directory or lifecycle value and no profile changed in this attempt. The changes are safety-bound predicates and refusal codes (audit below). The existing policy fields (`placement_approval`, `allow_pose_change`, `allow_layout_change`) keep their meaning; I1 narrows which plans they can admit.

### Fix per invariant and sibling sweeps

| ID | Fix (stated invariant) | Where | Sibling sweep (tracked tests) |
|---|---|---|---|
| I1 | **One shared content predicate, keyed on observed facts, never on a label or the instruction text.** `edit_introduces_content`: the operation is ADD (or unknown), or any target entity of the edit or of any region it uses has a visibility outside {`visible`, `partial`}, or a region kind is unknown. `plan_content` returns `introduces`, `forbidden` (a non-introducing edit that uses a `placement` or `host_subregion` region and is not `reshape_pose`, `relation` or `interaction`) or `ordinary`. Support assembly refuses `forbidden` with `placement_not_permitted` before SAM and requires the registry F4 authority for `introduces`; the registry's `_validate_review_binding` (registration and every load, so the operator, the CLI and jobs-API registration too) refuses `forbidden` and requires `resolve_placement` plus `placement_authorizes_plan` for `introduces`; the coordinator requires the final count when the stored authorization is not `ordinary` (`authorization_requires_final_count`, strict JSON with duplicate-key refusal; any parse, structure or recursion doubt answers True). | `placement_authority.py` (`edit_introduces_content`, `plan_content`, `plan_edit_facts`, `payload_edit_facts`),`support_assembly.py:522-531`, `reviewed_authorizations.py:685-700`, `reviewed_placement.authorization_requires_final_count` (`:1649`), `candidate_coordinator.py:833` | New `tests/unit/test_r3_content_predicate.py`: a 26-row attack table (Opus's six R2-O1 rows, Sol's host and footprint `replace` rows, every operation on placement, host-subregion and footprint families, a `not_observed` requirement variant) run through support assembly (0 SAM calls on refusal), `resolve_authority`, `resolve_manifest`, `import_manifest` (the jobs-API path) and the final-count reader; fail-closed predicate edges; a Hypothesis property over operation x visibility x region family (existing, host, placement, existing+placement) against an independent oracle, checked on both predicates, the final-count reader and support assembly. Operator and CLI rows: `test_r3_operator_and_cli_registration_apply_the_content_predicate` (unobserved target refuses at operator and CLI registration; the accepted free-text residual registers). Coordinator: `test_r3_final_count_keys_on_the_shared_content_predicate` (22 rows). Fixture: `footprint` is now a visible entity with a box (`relation`), and its test is `test_r3_observed_spatial_footprint_keeps_approved_scope[reshape_pose,relation,interaction]`. |
| I2 | **The decoded view is the bounded fixed point of every supported decoder, with no normalization.** Each round applies a strict numeric-reference pre-pass (invalid, surrogate, C0/C1 or out-of-range code points become U+FFFD), then `html.unescape` (all HTML5 names, including the legacy names without a semicolon), then JSON/C escapes, then percent-decoding; at most 4 rounds, more refuses. The allowlist runs on the raw text and every view. Any `&` followed by a letter, digit or `#` left in the final view refuses as `prompt_reference_uncertified`, so an `&name` form that no decoder certifies never passes. The five-name XML table was removed (the HTML table is a superset). | `reviewed_placement.py:1104-1195` (`_NUMERIC_REFERENCE`, `_UNCERTIFIED_REFERENCE`, `recognition_views`, `_recognition_problem`) | Attack-table rows: Sol's R2-F2 semicolonless rows (prose, JSON value, XML text, prefix), percent, amp-nested, numeric-amp and JSON `\u0026` carriers, a C0 reference, uncertified `R&D`, `Tom&amp;Jerry`, `&#;`, passing `Tom &amp; Jerry`, `Salt & pepper`, `&lpar;`, tag punctuation tokens (`cat, !!!, sofa` and `negative: !!!`, refused as `prompt_text_dropped`) and the markdown `---` row. Properties: `test_r3_html_entity_names_decode_in_every_carrier` (the whole `html.entities.html5` table x 9 carriers) and `test_r3_supported_text_survives_every_decoder_order` (generated reference, percent and escape soup). `test_r3_semicolonless_entity_prompt_context_is_uncertified` puts Sol's four prompts on the parent and child requests and checks `placement_prompt_problems`. |
| I3 | **Durable success needs proof, checked by the store itself.** `_placement_transition` calls `_require_completion_proof` before any COMPLETED transition of an attested placement child. Inside the store's own transaction it decodes the proposal and runs `validate_placement_child_lineage` and `resolve_attested_decision` through `_TransactionPlacementReader`, a read-only reader over the same connection (no nested transaction). Any store, value or type error becomes `CorrectionJobConflictError("placement completion lacks its bound SOURCE attestation or lineage")`, and the transaction rolls back. FAILED, CANCELLED, TIMED_OUT and NEEDS_REVIEW return before the check. Both checks now take a `PlacementEvidenceReader` protocol. | `correction_jobs.py:936-968`, `:1029-1031`, `:2695` (`_TransactionPlacementReader`); `reviewed_placement.py:84` | `test_r3_final_count_and_accept_reresolve_the_source_attestation` is parametrized over {source_attestation, child_lineage} and also asserts that a direct `store.transition(COMPLETED)` refuses and leaves the job unchanged (Sol's two probes); `test_r3_stopping_a_child_with_lost_proof_stays_possible[CANCELLED,TIMED_OUT,NEEDS_REVIEW]` (FAILED is not a legal transition from candidate review, so it has no row); SQL-level `test_r3_completion_without_bound_proof_refuses_inside_the_store[lineage,attestation]`. |
| R2-O2 | Child-lineage row added (see I3). | tests | The surviving reviewer mutant R1 (drop `validate_placement_child_lineage` from `published_placement_proposal`) is now killed (M10). |

**Delta consumer fix.** `test_reviewed_placement_store.test_authorized_normal_child_completes_without_mutating_parent` stubs the codec module `image_correction.reviewed_placement` to keep SQL tests codec-free, so I3's call failed with `ImportError`, which is fail-closed. The stub now carries labelled doubles for the two proof checks that record their calls; the test asserts that both ran through one transaction reader. A new SQL-level test makes each double refuse and expects the conflict, the unchanged job and a still-possible stop. The real checks stay covered end to end in `test_r3_semantic_attestation.py`.

### PM decisions pending user review (new in attempt 3; conservative, reversible)

1. **Capability cut from I1.** A non-spatial edit (`attribute`, `replace`, `remove`, `global`) may no longer use a `host_subregion` region, even on a visible host. So the guidance "for a missing detail on a visible host ... propose a host_subregion" in `prompts/vlm/audit-plan.md:33` now leads to `placement_not_permitted` unless the edit introduces content with F4 authority. The prompt was not edited, because it is inside evidence-hashed prompt scopes. The PM should decide whether to change the prompt (with requalification) or to admit an observed host's sub-region for named non-spatial operations in a later attempt.
2. **Unknown visibility or region kind** counts as introducing, because the plan schema admits only known values and any doubt fails closed.
3. **`prompt_reference_uncertified`** refuses ordinary text such as `R&D`, `AT&T` and `Tom&amp;Jerry`. This over-refusal is deliberate, because the reviewer cannot tell which decoding the downstream model applies.

### Residuals

- **Accepted (PM decision above):** a human-approved non-introducing edit on observed, existing support whose free-text instruction asks for an extra object. The predicate never reads the instruction, so the plan reviewer and the candidate review are the closure.
- **Deliberate over-refusal:**
  - a markdown `---` (or `***`) separator line (`prompt_text_dropped`);
  - empty JSON containers, JSON `null` and empty XML elements;
  - `&` references left after decoding (above);
  - copy-paste characters outside the English-first allowlist (NBSP, `é`, `°`, `×`);
  - backslash sequences in prose (attempt 2).
- **Test-placement notes:** the jobs-API registration row is tracked at `registry.import_manifest` (the path the API calls), not through ASGI. The semicolonless-entity attestation row is tracked at `placement_prompt_problems`, because a `model_copy` of a real proposal with a changed enhanced prompt fails lineage first. The chain to `validate_source_attestation` is covered by the existing monkeypatch test.
- **Still open from attempts 1-2:**
  - the 8 hosted-placement fixture tests in `test_missing_object_placement.py` still fail with `sam_frozen_preview_missing` and 0 SAM calls (probe re-run on these bytes), and need a separate repair;
  - the final-count write race and orphan SOURCE attestations (both fail-closed);
  - starter-table coverage;
  - stale hash scopes, not rebound; requalification follows the merge.

### Checks

| Check | Command (worktree, canonical `.venv`, `PYTHONPATH=src`, no user site, TEMP/TMP and Hypothesis under `.tmp/a3`, `--no-cov -p no:cacheprovider`, `-o pythonpath=<wt>/src`) | Result |
|---|---|---|
| Lint and types | `ruff format`, `ruff check`, `flake8` on the 30 changed or new Python files; `mypy` (project scope) | clean; mypy no issues in 172 files |
| Delta (rg-selected) | `pytest -n 2` over 47 test files that import a changed module or changed fixture (`rg -l`), plus `test_evidence_hash_scopes` | 6371 passed, 1 skipped, 9 failed: `test_reviewed_placement_store::test_authorized_normal_child...` (I3 consumer, fixed above, file rerun 38 passed) and the 8 pre-existing hosted-placement failures (same reason as attempts 1-2) |
| Explore | `--hypothesis-profile=explore` on the new properties | 5 passed (profile-sized properties ran 2000 examples; those with explicit `max_examples` kept their size) |
| Exhaustive entity hunt | the I2 entity property body over all 2231 `html.entities.html5` names x 9 carriers (scratch) | passed |
| Mutants | 10 changed-line mutants on copied `src`, focused tests, `-n 2 -x`, origin-guard plugin in every process; a kill requires a real `FAILED` test line (xdist `-x` exits 2) | 10/10 killed |

Mutants (all killed):
- **M1:** the visibility clause of `edit_introduces_content` checks only `None`. Killed by the support attack-table rows `placement-replace` and `placement-remove`.
- **M2:** `plan_content` returns `ordinary` instead of `forbidden`. Killed by the `footprint-attribute` and `footprint-replace` rows.
- **M3:** the support `forbidden` gate is disabled. Killed by the `footprint-replace` and `footprint-remove` rows.
- **M4:** the registry `introduces` gate is keyed on a nonexistent value. Killed by the registry rows `placement-replace` and `placement-relation`.
- **M5:** the final count is required only for `introduces`. Killed by the coordinator row `replace-on-placement-footprint`.
- **M6:** `html.unescape` is dropped. Killed by `caf&eacute;` and the double-encoded rows.
- **M7:** the uncertified-reference refusal is disabled. Killed by the `R&D` row and the views test.
- **M8:** the strict numeric pre-pass is dropped. Killed by the C1 and C0 reference rows.
- **M9:** the store completion proof is dropped. Killed by the direct-COMPLETED assertion.
- **M10 (reviewer R1):** the lineage check is dropped from `published_placement_proposal`. Killed by the `child_lineage` rows.

### Configuration audit (attempt 3 delta; earlier rows unchanged)

| Value | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `_OBSERVED_VISIBILITIES = {visible, partial}` | allowlist; anything else introduces | n/a | attack table, property | safety-bound |
| `_SPATIAL_OPERATIONS = {reshape_pose, relation, interaction}` | the only non-introducing operations allowed on placement or host-subregion regions | n/a | attack table, property, fixture test | safety-bound |
| `_FOOTPRINT_REGION_KINDS = {placement, host_subregion}` | the region families that need introduction authority or a spatial edit | n/a | attack table, property | safety-bound |
| `PlanContent` values `ordinary` / `introduces` / `forbidden` | closed literal | n/a | predicate edge test | protocol-bound |
| `_NUMERIC_REFERENCE`, `_UNCERTIFIED_REFERENCE` patterns | strict code point, refuse when uncertified | n/a | attack table, properties | protocol-bound |
| `prompt_reference_uncertified` code | fixed vocabulary | n/a | attack table | protocol-bound |
| I3 refusal message | fixed text | n/a | I3 tests | safety-bound |
| `placement_approval`, `allow_pose_change`, `allow_layout_change` (existing) | unchanged schema; I1 limits which plans they admit | existing profiles | `test_r3_observed_spatial_footprint_keeps_approved_scope`, attack table | configurable (existing) |

No user-facing setting was added, removed or defaulted.

### Docs (once, as the candidate accepted attempt)

- `docs/architecture.md` (placement paragraph), `configs/README.md` (the `placement_semantic_guard` paragraph and the `supported_languages` row) and `docs/upstream-integration.md` (refusal list, final-count trigger, the store's I3 refusal) now state the shared predicate, the observed-spatial exemption, the host-subregion restriction, HTML legacy decoding with uncertified references, and the I3 store check.
- N056 status section (renamed to attempt 3) and its index row, `implementation-notes.md` (R3 entry) and a new `tasks/LESSONS_LEARNED.md` entry on gates keyed on author-chosen labels.
- `prompts/vlm/audit-plan.md` is not changed (PM decision 1 above).

### not_run

- GPU, cloud, network, live model, editor and SAM runs.
- Linux and Windows CI, and the full suite (worktree rule).
- WP8/F4 requalification and evidence regeneration.
- A human review of the review pages.
- Replays of attempt-1 and attempt-2 mutants whose targets I1-I3 replaced (superseded by M1-M10). The others are not replayed because their targets did not change.
- `test_cli`, `test_flux2_private_http` and `test_qwen21_capacity_one`: outside the rg selection, and their known failures are not R3 (attempt 2).

### Handoff: four labels

- **Current status:** attempt 3 is implemented to I1-I3 and self-reviewed against every PM item and the section 13 checklist. It awaits the delta re-review by a fresh Sol 6.1 and a fresh Opus 5.5.
- **What was already done:**
  - code, tests and docs above;
  - the 47-file delta;
  - lint and types;
  - the explore and exhaustive hunts;
  - 10 killed mutants;
  - scratch deleted, including the worktree `.tmp/tests` (the reviewers' Sol report files are kept).
- **What the next agent must do:**
  - Re-review I1-I3 as a delta, including the store-test double and the three pending PM decisions.
  - Then the PM decides the audit-plan prompt question, integrates, requalifies the stale scopes once, and opens the hosted-placement fixture repair task.
- **What must not be repeated:**
  - keying any gate on an author-chosen label (region kind, operation name, publication marker) or on instruction keywords;
  - normalizing the recognition view;
  - checking COMPLETED proof only outside the store transaction;
  - running a delta without the `rg -l` importers of changed modules and fixtures.

## Opus review round 3 (implementation attempt 3)

Fresh Claude Opus 5.5 (`claude-opus-5-5`), delta re-review of the I1-I3 redesign, agent review under user delegation, 2026-10-06. Branch `r3-semantic-20261005`, HEAD `a02d6f6`, uncommitted attempt 3. Windows CPU only, labelled doubles, canonical `.venv` read-only with the import origin asserted. No source, test, config or doc edits (only this append), no commit. A fresh Codex Sol 6.1 reviewer reviewed the same bytes in parallel.

**Reviewed bytes** (`git diff HEAD --output`, taken before this append and rechecked unchanged at the end of the review):

| Scope | SHA-256 | Bytes |
|---|---|---|
| `git diff HEAD` (all tracked changes, task file before this append) | `bdfb6d687a2fbfec9ec1ba6b9af59599ffecaf08d788945dc084b0c9e3d59fb9` | 333064 |
| `git diff HEAD -- . ':(exclude)tasks/R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md'` | `1e38d52b5ddf6a06f5771cf9b98ae98e1e0770015f75d569d7423b5b41d08134` | 231932 |
| Untracked `tests/unit/test_r3_content_predicate.py` | `6ae72a0684aa95ee3a9ee21680856aa57ed18645fe8c8b47ff4c0a6de7fac481` | 12907 |
| Untracked `tests/unit/test_r3_semantic_attestation.py` | `efc92ce93175206c99e6f3a6e7b585601c2cda965a1d28669325441386616513` | 86074 |
| Task file before this append | `a3bbf389725468a4c7370a8c00b263ac4d4343f55915d0e3f51ce21bb5a4dded` | 125589 |

### Verdict

**READY** (Opus side). I1, I2 and I3 hold as classes on these bytes. My six R2-O1 rows, Sol's R2-F1/F2/F3 rows and every sibling I probed now refuse fail-closed, and the legitimate observed spatial edits still execute. I found no P0-P2 defect. Three reviewer mutants were all killed. The notes below are non-blocking. The three pending PM decisions are all fail-closed; their real-prompt and real-plan impact is listed below.

### Per-invariant verification

| Invariant | Verification | Result |
|---|---|---|
| **I1** shared content predicate | **Code trace.** `edit_introduces_content` and `plan_content` (`placement_authority.py:43-84`) are used by support `_preflight` (`support_assembly.py:520-531`, before SAM), the registry's `_validate_review_binding` (`reviewed_authorizations.py:685-698`, at registration and every load, so the operator, CLI and jobs-API `import_manifest` too), and the coordinator `_requires_final_count` (`candidate_coordinator.py:833-853`, via `authorization_requires_final_count`). An introducing plan can pass only through `placement_authorizes_plan`, which demands exactly one ADD edit and a plan hash bound to an attested F4 resolution. So a non-ADD introducing plan can never execute. Every executable `EditRequest` from a plan goes through `assemble_correction_pipeline_input`; the other `EditRequest(` constructors are smoke or qualification code. **Replays.** The six R2-O1 rows, run with the round-2 harness (`with_operation(_request("placement"), op, policy)` plus the `not_observed` requirement variant), are all refused: support `placement_not_permitted` with 0 SAM calls, `resolve_authority` and `resolve_manifest` both raise, and the final count is required. **Siblings.** Unknown visibility or region kind, case variants (`Visible`, `PLACEMENT`, `Relation`), a missing visibility, unknown region or entity ids, an empty edit list, a non-list `edits` and a duplicated `plan` key all make the final-count reader answer True (8+1 rows). Edit target visible with a not-observed region entity, and the reverse, are introducing (tracked property plus probe); the schema already limits unobserved region targets to PLACEMENT. Multiple edits sharing one footprint behave as follows: a second `relation` on an absent entity introduces, a second `attribute` is forbidden, and an `interaction` naming an absent entity introduces (all refused at support and registry). An entity-less spatial footprint edit is refused by the schema ("placement regions require at least one target entity", "non-global edits require at least one target entity"). Stored authorizations created before the change are refused at every load (tracked `resolve_manifest` rows). A candidate already paused under an old authorization cannot be accepted, because the coordinator demands a count only a placement child can supply (reasoned); stopping it stays possible. **Legitimate edits.** `reshape_pose` with the old EXISTING footprint plus a new PLACEMENT footprint is READY, resolves at the registry and needs no final count. So does a `partial` entity on a footprint. All 55 distinct stored ordinary plans under `runs/` keep the class `ordinary`; their real spatial plans use EXISTING regions only. | Holds |
| **I2** decoded fixed point | **Bound.** `recognition_views` returns a view tuple only when a round changes nothing. Every decoder strictly shortens what it replaces, so "no change" means a true fixed point, and a text that still changes in round 4 returns `None` and is refused. The bound therefore cannot hide a fifth layer. **Hunt.** 4,000 random layered encodings (depth 1-8 of percent, `&amp;`, decimal/hex numeric with or without `;`, and JSON `\u`) of a CJK character, `é` or a C0 control produced 0 passes; 563 were unsettled after 4 rounds and refused. **Over-refusal on real prompts** (counts only): `sprint4-cases.yaml` 0/15 refused; WP8 supplement `wp9-diagnostic-cases.yaml` 2/5 refused (`vi-mug` and `zh-mug`, script only, 0 English); WP13 holdout 6/12 and tuning 2/5 refused, all with `prompt_script_unsupported` (the non-English cases). These are the same counts as round 2, so I2 added no refusal of a real English prompt. The explore profile on the I1 and I2 properties gave 5 passed. | Holds |
| **I3** COMPLETED proof in the store transaction | `transition` holds one `BEGIN IMMEDIATE` connection. `_placement_transition` runs `_require_completion_proof` only for COMPLETED, after the stopping-state return. The proof reads through `_TransactionPlacementReader` on the same connection (no second connection, no nested transaction). `_write_transaction` rolls back on any `BaseException`, so a refused proof leaves the job unchanged (tracked: ETag and state unchanged, and a later NEEDS_REVIEW succeeds). `transition` is the only `UPDATE ... SET state` path. The other COMPLETED writer (`correction_runtime.py:1097`, planning no-op) is not reached by a placement child, which is queued for candidate work without planning. **Labelled stand-ins.** The doubles in `test_reviewed_placement_store.py` only record calls or raise, are labelled, and assert that both checks ran through one reader. The real checks are covered end to end by `test_r3_final_count_and_accept_reresolve_the_source_attestation[source_attestation, child_lineage]`, which includes Sol's direct `store.transition(COMPLETED)`. The stopping rows (CANCELLED, TIMED_OUT, NEEDS_REVIEW) pass. | Holds (scope note N2) |
| R2-O2 and the tag-punctuation test | Both tracked; the author's M10 kills my round-2 mutant R1. | Fixed |

### Pending PM decisions: fail-closed status and impact (not re-litigated)

1. **Non-spatial edits on a host subregion are refused.** Fail-closed: support returns `UNSUPPORTED/placement_not_permitted` before SAM with no editor call, the registry refuses at registration and load, and the final count is required.
   - **Stored plans it refuses** (I classified all 82 distinct plans under `runs/` with the predicate):
     - the Sprint 4 Luna-simulation plans C01 (v2, v3, v4), C08 (v2) and C12 (v2), all `attribute` on a `host_subregion`.
   - **Stored plans already refused since attempt 2, which stay refused:** the WP8 `wp8-final-d` and `wp8-final-e` reviewed forks for C01 and C12. These are `add` on existing plus `host_subregion` (two distinct plans across the four editor rows), which is now `introduces` without F4.
   - **Live plans:** no stored live-Qwen plan uses `host_subregion`. Because of `prompts/vlm/audit-plan.md` rule 7 (lines 33-34), a live plan for a C01-type "missing detail on a visible host" will now refuse unless it goes to F4 as an ADD.
2. **Unknown visibility counts as introducing.** Fail-closed. It affects no real plan: the schema admits only the four `EntityVisibility` values, and the raw-payload reader sees them only in tampered or legacy bytes. The 14 legacy-format Luna-simulation v1 files also fail the payload reader, so they could not be treated as ordinary either.
3. **`R&D`-style prompts are refused** (`prompt_reference_uncertified`). Fail-closed.
   - **Scope:** only F4 attestation and the checks that rerun it (`validate_source_attestation`, which the registry and I3 call). Ordinary edits are not checked.
   - **Real corpora:** 0 English prompts refused.
   - **Crafted English forms refused:** `Fish&chips`, `rock&roll`, `Q&A`, `B&W`, `R&B` and `Salt&pepper`. The spaced forms (`black & white`, `Ben & Jerry's`) pass.

### Findings

None blocking. No P0-P2 defect was found.

### Non-blocking notes

- **N1. "Observed" is a declared visibility (residual wording).** A spatial edit whose only region is a PLACEMENT footprint (the tracked `footprint` fixture shape) is `ordinary` because the plan declares its entity `visible`. Nothing grounds that claim in SAM. Every path to execution still needs human-approved footprint ids, which only the operator packets supply (`correction_review_operator.py:464` and `:1995`), so this is human-certified like the accepted free-text residual.
  - The PM should name it explicitly in that residual.
  - A possible later tightening: require each target of a spatial footprint edit to also be the target of an EXISTING region in the same edit (the old footprint, matching prompt rule 8). All stored real spatial plans already satisfy this; the tracked `footprint` fixture does not.
- **N2. I3 covers the SOURCE attestation and lineage, not the final count.** This matches the PM's I3 text. The final count is enforced by the coordinator only. A direct `store.transition(COMPLETED)` of a child with a valid SOURCE proof but no final count would commit (reasoned). Only the coordinator issues that transition for a child. It belongs with the existing final-count write-race residual.
- **N3. Exceptions that are not wrapped.** `_require_completion_proof` wraps only store, value and type errors. A `KeyError`, `RecursionError` or `AttributeError` from the validators would surface with its raw type. It is still rolled back, so it is fail-closed; only the error message differs.
- **N4. Accepted children re-checked with the new rules.** The registry and I3 re-run `validate_source_attestation`, so an F4 child accepted under older bytes whose prompt holds a now-uncertified `&` form or a legacy entity can no longer complete. This is fail-closed and intended.
- **N5. Other over-refusals within F4 scope.** These are the percent-hex in prose (`10%decrease`, from attempt 2) and legacy-name prefixes (`&notes` decodes `&not`; `&copy 2024`), refused as script. They are worth adding to the over-refusal residual list.
- **N6. Coverage of mutant MA.** MA was killed only by the Hypothesis property, not by an attack-table row. That is acceptable, because the property runs in the default `ci` profile.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| I1 correctness and siblings | Code trace of the three gates, the schema rules (`audit_plan.py:554-688`) and `placement_authorizes_plan`; R2-O1 replay; 20 sibling probes; 6 entity-less shapes; 82 stored plans classified | Holds; N1 |
| I1 entry points | Support funnel, registry registration and load, operator `_preflight`, `import_manifest`, coordinator run and accept; other `EditRequest(` constructors | No bypass |
| I2 bound and decoders | Decoder code read in full; fixed-point argument; 4,000-trial layer hunt; attack table and properties under explore | Holds |
| I2 over-refusal | Sprint 4, WP9 supplement, WP13 holdout and tuning corpora (counts only); 16 crafted English rows | 0 real English refused; N5 |
| I3 transaction, rollback, stop states | `transition`, `_write_transaction`, `_placement_transition`, the reader, the COMPLETED writers; tracked I3 tests | Holds; N2, N3 |
| Labelled stand-ins | `test_reviewed_placement_store.py` diff | Labelled, recording or refusing only; real path covered elsewhere |
| Pending PM decisions | Fail-closed status and real-plan or real-prompt impact | All fail-closed; impact listed |
| Evidence binding | Plan hash binding in `placement_authorizes_plan`; decision-bound attestation re-resolution in the registry, final count, ACCEPT and the store | No new defect |
| Configuration audit | Attempt-3 rows: safety-bound allowlists, protocol-bound patterns and codes; no profile or user setting changed | Consistent; no unclassified literal in the delta |
| Docs | `docs/architecture.md`, `docs/upstream-integration.md` (final count, I3 store refusal), `configs/README.md` against the code | Match the code |
| Security and secrets | No secret path touched; `.secrets/` not opened | No defect |
| Lifecycle and cleanup | All my pytest runs were foreground and exited; scratch deleted | OK |

### Tests, probes and mutants

Environment: canonical `.venv` Python with `-s`. `PYTHONPATH` was the worktree `src`, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. TMP, TEMP and basetemp were under `<worktree>\.tmp\review-sem-opus-r3`. I used `--no-cov -p no:cacheprovider` with at most 2 workers, and an origin-guard plugin asserted the import origin in every mutant and explore process.

| Command | Result | Label |
|---|---|---|
| `pytest test_r3_content_predicate.py test_r3_semantic_attestation.py test_reviewed_placement_store.py test_support_assembly.py test_reviewed_authorizations.py test_candidate_coordinator.py test_correction_review_operator.py -n 2` | **683 passed** (109.8 s) | unit / mock_contract |
| I1 sibling probe file (R2-O1 replay ×6, shared-footprint ×3, legitimate reshape, partial, final-count reader doubt ×9) | 20 passed | mock_contract probe |
| Entity-less spatial footprint probe (3 operations × 2 shapes) | 6 refused by the schema | mock_contract probe |
| Stored-plan classification (`runs/`, 82 distinct plans) | 55 ordinary, 8 introduces, 5 forbidden, 14 legacy-format payload errors | replay probe |
| I2 corpus, crafted rows and 4,000-trial layer hunt | Counts above; 0 layered passes | mock_contract probe |
| `--hypothesis-profile=explore` on the I1 property and the I2 properties | 5 passed | unit (property) |
| Mutants on a copied `src`, focused tests, `-n 2 -x` | **MA** (stored reader drops region targets): **killed** by the I1 property. **MB** (decode bound returns views instead of `None`): **killed** by `prose-nested-five-deep` and the views test. **MC** (`host_subregion` removed from the footprint kinds): **killed** by `test_r3_i1_support_assembly_attack_table[host-replace]`. | mutation |

### not_run

- Ruff, flake8 and mypy: no concrete suspicion; the author ran them.
- The full suite (worktree rule) and the author's 47-file rg-selected delta. Only 7 of its files were rerun; the other files' bytes are covered by the author's run on the same hashes.
- The author's 10 mutants: not replayed, sampled by reading.
- A jobs-API ASGI replay: the tracked `import_manifest` rows cover the registration path.
- GPU, live model, editor, SAM, network and cloud runs; Linux and CI; WP8 and F4 requalification; a human review of the pages.
- Out of scope per the brief: the 8 hosted-placement failures, the `test_cli` doctor failure and the `ProjectPathError` cases.

### Cleanup

My scratch `.tmp/review-sem-opus-r3` held probes, three mutant `src` copies, basetemps and Hypothesis storage. It was removed with Python `shutil.rmtree` after an `os.walk(followlinks=False)` check found no links or junctions: **1,226 files, 34,910,321 bytes (33.3 MiB) reclaimed**, and the path no longer exists. I left Sol's files (`.tmp/review-sem-sol*.md` and `.tmp/sol-sem-r*`) untouched. A running `scripts/wp8_editor_comparison.py` Python process (PID 30408, started 01:48) is not mine and was not touched. I started no servers or workers.

### Handoff: four labels

- **Current status:** REVIEWING. Opus round 3: **READY**, with no P0-P2 finding. The Sol 6.1 round-3 verdict is pending, and the PM merges both.
- **What was already done:** an invariant-level delta review of I1-I3 on the hashed bytes above. It covered the R2-O1 replay, the I1 sibling classes, a stored-plan and prompt-corpus impact analysis for the three pending PM decisions, the I3 transaction trace, 683 delta tests, 26 probes, explore properties and 3 killed reviewer mutants. Scratch was deleted.
- **What the next agent must do:**
  1. The PM merges this review with Sol's round 3.
  2. The PM decides the three pending decisions with the impact above, especially decision 1 against Sprint 4 C01, C08 and C12 and audit-plan rule 7.
  3. The PM records N1, N2 and N5 in the residuals.
  4. The PM integrates and requalifies the stale scopes once.
- **What must not be repeated:** the R2-O1 rows, the stored-plan classification, the I2 corpus counts and the layer hunt on these bytes; replays of unchanged suites; mutants MA, MB and MC.

## PM acceptance (2026-10-06)

- **Decision.** Accepted for the R3 batch (decision 146). The branch merges into `main` only after the R2 push and green CI.
- **Final reviews.** Both delta re-reviews of the redesign (attempt 3, Opus tier 3) passed:
  - Sol round 3: READY (`.tmp/review-sem-sol-r3.md`).
  - Opus round 3: READY.
- **PM fixed Sol N1.** The module docstring of `tests/unit/test_reviewed_placement_store.py` now lists the two I3 proof-check doubles. This is a wording-only change; ruff and flake8 pass.
- **Residuals accepted and recorded:**
  - **Opus N1:** for a spatial edit on a placement footprint alone, "observed" is the declared visibility in the human-approved plan and is not SAM-verified. This falls under the accepted human-certified-plan residual.
  - **Opus N2:** I3 does not check the final count; the coordinator enforces it.
  - **Opus N3:** some validator exceptions keep their raw type. They still roll back.
  - **Opus N5:** these forms are deliberately over-refused: `10%decrease`, legacy-name prefixes such as `&notes`, `R&D`-style tokens, markdown `---`, and empty JSON or XML values.
  - **Free-text residual:** a human-approved non-introducing edit whose instruction asks for an extra object.
  - **Decision 1 affects stored plans:** the Luna-simulated Sprint 4 C01 (v2-v4), C08 and C12 plans use `attribute` on a host subregion to add an emblem. They are now refused unless re-planned as ADD through F4. This is consistent with decision 148.
  - **PM decisions pending user review** are recorded in `tasks/STATUS.md`.
- **Cleanup.** The reviewers' scratch was removed (67.7 MB). `.tmp/review-sem-sol-r3/baseline` is ACL-locked by the Codex sandbox and needs the user's elevated takeown (decision 117).
- **Still to do at the R3 merge (PM):**
  - run the `rg -l` importer delta;
  - requalify the stale hash scopes once after the R3 freeze;
  - the 8 hosted-placement tests are already fixed on `main` (`c2c30cc`), so expect that merge to resolve them.
