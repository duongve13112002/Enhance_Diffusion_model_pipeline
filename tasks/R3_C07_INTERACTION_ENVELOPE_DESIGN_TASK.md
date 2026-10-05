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

## Design attempt 1

Date: 2026-10-05. Design-only work on `r3-c07-20261005`, HEAD/base
`3ca4dd933fb153496899b13bf1536d167c04fdd2`. Assigned host/model/effort are those
in the brief; no separate model was launched. Applied repository
`.claude/skills/handoff-report/SKILL.md` after reading the assignment.

### Configuration impact

None in this attempt: documentation and a deleted read-only CPU probe only.
No operational schema, runtime value/default, profile, dependency, service or
authority changed. N055 section 5 inventories proposed future settings, existing
limits, policy and protocol literals with required override/failure tests; all
future tests are explicitly `not_run`.

### Completion report

- **Work completed:** created
  [N055](../docs/note/N055-interaction-envelope-for-relations.md), added its index
  row, and recorded task-scoped plan/status/snapshot/decision-log continuity.
  The note covers every required output with source line citations, main-checkout
  evidence, four alternatives, permission invariant, version/hash impact,
  configuration inventory, six-class pre-mortem and C07 re-evaluation protocol.
- **Options/recommendation:** compare hull plus bounded dilation, anchored
  corridor, operator-drawn region and unsupported/refusal. Recommend a separately
  versioned, selection-aware, edit-scoped relation proposal and explicit v4
  approval, initially affirmative manual holding, using a hull as the first
  deterministic proposal for review. Drawn support is a later method; automated
  corridors are deferred. Keep the existing 0.4 final-area bound and all policy,
  protected-support, capability, registry and composite integrity gates.
- **Important findings:** two `one` regions do not qualify for today's plural
  envelope. C07's ledger splits holding into two requirements with separate
  dependencies; role/component membership must be reviewed together. The old
  decision-sheet strict-tuple codec defect is already fixed at this base. No
  current runtime defect was asserted or repaired by this task.
- **Result and evidence:** source inspection plus one Windows **CPU geometry
  probe**, not inference/authorization. It asserted canonical interpreter/prefix,
  canonical pip resolution and worktree `image_correction` import origin. Preview
  hash `40f5c2fa…9d11df13` and selected mask hashes/areas were checked before the
  existing hull call. Canvas 1536×1024; union 259,530 pixels (16.5005%); hull plus
  8px 509,150 (32.3709%); added pixels 249,620; finalized hull hash
  `49c4c4aecbe3275d28c5bfcc7735237e29899292e7b766746b66469b2c1f189f`.
  Full identities and measurements are retained in N055. No image bytes copied.
- **Actual probe command:** from the worktree in PowerShell:

  ```powershell
  $env:PYTHONPATH='D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-c07-20261005\src'
  $env:PYTHONNOUSERSITE='1'
  $env:PYTHONDONTWRITEBYTECODE='1'
  $env:TMP=Join-Path (Get-Location) '.tmp\r3-c07-design'
  $env:TEMP=$env:TMP
  & 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe' '.tmp\r3-c07-design\geometry_probe.py'
  exit $LASTEXITCODE
  ```

  Exit 0. The temporary script decoded the bound preview, validated the two selected
  masks, called `combine_masks` and `interaction_envelope` at native size and printed
  bounded JSON metrics. N055 describes those steps; the scratch script is removed.
- **Problems, risks and remaining work:** design is complete; semantic approval,
  independent cross-family pre-mortem/review and a runtime assignment are required
  before implementation. Support headroom does not prove grip or identity quality.
  New runtime scopes/configuration would stale approvals, WP8 freezes and affected
  route evidence; preserve history and requalify once after R3 source freeze.
- **Self-review:** checked all seven required outputs, current versus historical
  codec behavior, ledger/policy bindings, per-edit permission isolation, protected
  support, geometry/transform limits, config/literal inventory, hash scopes,
  lifecycle/failure outcomes and distinctions between recorded smoke observations,
  CPU measurement, independent review and future quality acceptance.
- **Lessons learned:** no repeated implementation failure; no new lessons entry.
  Existing lessons informed strict byte-codec tests, class sweeps, source-before-
  qualification ordering, import-origin checks and owned scratch cleanup.

### User questions (recorded, not asked by this agent)

1. Permit explicit support beyond both selected masks, or keep unsupported?
2. Start with one-person manual holding, or include other relation meanings/actors?
3. Which arm/body/umbrella movements are permitted while identity/view/clothes stay fixed?
4. Allow a reviewed hull, or require drawn local support; refuse on decline?
5. Which in-envelope features need hard pixel protection rather than semantic review?
6. Retain the existing 0.4 area cap for final and aggregate relation support?

All are **PM decision pending user review**. No runtime behavior was chosen on the
user's behalf. No evidence required for the design was missing.

### Configuration audit

| Changed operational value | Configuration path / validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| None — docs-only design; no service/backend/schema/profile changed | Not applicable; existing paths and validators inspected, future rows in N055 section 5 | None changed | Runtime tests `not_run`; one existing-routine CPU geometry measurement | No runtime literal added; recorded identities artifact-bound; probe case constants test-only; proposed protocol/safety/config categories in N055 |

### not_run

- Pytest/full suite, mutations, Hypothesis, lint/type gates: no implementation;
  prohibited unnecessary test runs for this design-only assignment.
- Live SAM/editors, GPU, network/provider/cloud, Linux/H200, formal candidate review,
  quality/performance: design-only scope; the CPU geometry result is not any of these.
- Independent pre-mortem/review, runtime implementation, requalification/integration:
  PM-owned next work, pending semantic decision and separate authorization.
- Installs/downloads, main-checkout edits, writes under `runs/`, commits and pushes:
  prohibited; none performed. No service/worker was started.

### Documentation checks, cleanup and Git state

- Ran the bounded scratch `check_docs.py` with the same canonical Python and
  environment shown above: exit 0; 69 relative file links resolve, 42 source
  citations exist with in-range line numbers, all eight note sections are present,
  and `AGENTS.md`/`CLAUDE.md` are byte-identical. These are documentation integrity
  checks, not runtime acceptance tests. The script was then deleted.
- `git diff --check -- docs/note/README.md tasks/IMPLEMENTATION_PLAN.md
  tasks/STATUS.md tasks/PROJECT_CONTEXT.md implementation-notes.md
  tasks/R3_C07_INTERACTION_ENVELOPE_DESIGN_TASK.md`: clean.
- Scoped Git status shows six modified documentation files and the new N055 note,
  with no edits under `src/`, `tests/`, `contracts/` or `configs/`. Branch remains
  `r3-c07-20261005`; HEAD remains the assigned base. No commit or push.
- Cleanup: the compound PowerShell cleanup command was rejected by tool policy
  before execution. Explicit patch deletion of the two known scratch files and
  nonrecursive removal of the verified empty directory succeeded. Reclaimed
  **4,562 file bytes** (2,963 + 1,599); `Test-Path` confirms
  `.tmp/r3-c07-design` is absent. No task-owned scratch, cache, generated credentials,
  server or subprocess remains. No main-checkout evidence was removed.

### Handoff — four labels

- **Current status:** REVIEWING. Design delivered for PM review; runtime not authorized.
- **What was already done:** N055/index and task continuity records; current-contract
  and historical evidence inspection; hash-verified read-only CPU hull measurement;
  proposed audit, class-level test map and C07 WP8 re-evaluation procedure.
- **What the next agent must do:** PM resolves the semantic questions, obtains fresh
  independent pre-mortem/reviews, writes the implementation task with configuration
  impact, and coordinates post-R3 source freeze/requalification and a new WP8 run.
- **What must not be repeated:** do not execute the debited `wp8-final-d` again,
  rebind historical decisions/freezes, fake an `all` region, treat a hash/schema/
  area check as permission or quality, silently alter the cap/pose/placement scope,
  or repeat unchanged source probes merely to restate their results.

## Design attempt 2

Date: 2026-10-05. Branch `r3-c07-20261005`; starting HEAD
`d94e406561fd93faf842a9452f2bc450c7ab2e6c`, source base `3ca4dd9`.
Scope: docs only under decision 146. The blank hand-back destination in the
revision assignment is interpreted as this existing task handoff. Applied
[handoff-report](../.claude/skills/handoff-report/SKILL.md); no separate agent/model
was launched. Review input: main-checkout
`.tmp/pm-archive/review-r3-designs-opus.md` (read-only), Opus 5.5 agent review under
user delegation, not human approval. Its attempt 1 verdict was NEEDS-REVISION.

### Completion report

- **Work completed:** revised [N055](../docs/note/N055-interaction-envelope-for-relations.md)
  in place, updated its note index row, and appended this handoff. No runtime or
  continuity-file change. User recommendations remain pending, not approved.
- **Result and evidence:** read-only source inspection confirmed the empty ordinary
  operator protection path, future-footprint placement gate, mechanical negative
  checks, Qwen base/service scope membership and full-package F4 proposal hash.
  Reused the reviewer's CPU geometry finding: the plain C07 hull encloses all
  2,119 excluded pedestrian pixels, with none in the original union. No probe
  rerun, inference or new quality result. Actual inspection commands included
  `Get-Content <main-checkout>/.tmp/pm-archive/review-r3-designs-opus.md`, focused
  `rg -n`/`Get-Content` on the cited source files, and `git show --stat --oneline HEAD`.
- **Important changes/reasons:** use strict overlap refusal first; defer subtractive
  geometry and drawing until separately versioned/verified. Relocation needs exact
  placement composition; existing F4 addition evidence does not establish it.
  Nine local reports is the qualification planning floor, not an approved budget.
- **Problems/remaining work:** the original plain hull cannot safely run C07.
  Arm-only motion cannot meet its lift criterion. Relocation composition and a
  safe method need a future runtime design/assignment and user decisions. Fresh
  delta/high-risk reviews and the pre-implementation attack catalogue are pending.
- **Self-review:** checked each finding and note, sibling geometry/authority entry
  points, exclusion completeness, pose/placement composition, negative dependency
  closure, proposed audit/test map, current versus historical evidence, questions,
  qualification cost, open proposal invalidation and the allowed three-file scope.
- **Lessons learned:** selected-mask hulls can grant permission over excluded
  detections even without unioning them; the inherited plural-`all` rule did not
  need that distinction. Future geometry designs must check the entire finalized
  mask against complete exclusions, independently of optional protected masks.
  This task records the lesson here; project-wide lesson updates remain PM-owned.

### Finding-by-finding resolution and sibling sweep

| Finding / class | Resolution in N055 | Sibling sweep / proposed oracle | Evidence status |
|---|---|---|---|
| F1, P2 — permission expansion through geometry | Sections 1–3, 6–8: plain C07 hull refused; `E intersection X = empty` for every unselected frozen candidate and non-group support. Ordinary empty `protected_masks` is explicitly insufficient. Native review and enumerated overlap counts required. | All methods, overlap already in `U`, dilation/resize, missing/truncated masks, group overlap, rehashed exclusions, membership laundering, unqueried objects and thumbnail hiding. Missing required exclusion or any overlap refuses. Subtraction deferred and never silent. B3/P2/F1 map the future tests. | Opus reproduced 2,119/2,119 overlap; source inspected; new tests `not_run`. |
| F2, P2 — placement/envelope authorization composition | Sections 3–5, 7–8: layout and pose required unconditionally; existing-object future footprint is placement regardless of operation label. Require exact placement authority and footprint inside `E`, atomically composed with the envelope. Current F4 addition proposals are no relocation waiver. | Translation, rotation, scale, component movement, asserted arm-only, footprint escape, stale/declined/mismatched/partial approval, separate executable seals, policy and reviewed-authority paths. Arm-only cannot pass C07; v1 body reorientation forbidden. B4/F1 cover the class. | `audit_plan.py:644–667` and placement source inspected; composition proposed, tests `not_run`. |
| F3, P3 — transitive evidence invalidation/cost | Section 4: at least nine local reports, including certain Qwen base/service reruns for the proposed scope-list edit; plus conditional WP8-ID, active capacity-one, other moved scopes and separately budgeted Gemini evidence. All open F4 proposals stale after package source changes. | Unchanged tuple membership with changed member bytes; new imports/subprocess roots, prompts/config, full package hash and concurrent open proposals. Exact closure verification and source-freeze recreation; no historical rebinding. F3 attack row. | Scope tuples, `reviewed_placement.py:316–327` and F4 task scope report inspected; requalification `not_run`. |
| F4, P3 — mechanical negative-taint gate | Sections 1, 3, 5–8 name `reviewed_negative_scope` and `require_reviewed_negative_operations`; repeat at proposal, v4 import/registration, resolution and dispatch. Refuse any group ID in removal-only scope, including participant/component dependencies. | Same-segment taint, overlapping spans, split groups, dependency propagation, replaced ledgers, operator-asserted affirmative labels and all new entry points. Whole-plan gate remains mandatory; certificate cannot waive it. N1 test family. | Existing definitions/callers inspected; future calls/tests `not_run`. |
| Note — citation drift | Section 1 uses `support_preview.py:57` and `:139`. | Checked the actual definitions, not just range validity. | Source inspected. |
| Note — file-count/continuity claim | N055 continuity correction and this handoff supersede attempt 1's landed-file claim: `d94e406` contains exactly N055, its index and this task brief. | No claim that STATUS, PLAN, PROJECT_CONTEXT or implementation-notes landed; no unsupported attribution of who dropped edits or why. Historical attempt 1 preserved. | `git show --stat --oneline HEAD`: three files. |
| Note — semantic certifier identity | Section 3 and question 7 state that the named operator alone certifies open-language `manual_hold`; mechanical gates remain mandatory. | Wrong labels, reverse roles, unsupported ledger kinds and assumed automatic certification; no allowlist over raw ledger text. | Proposal clarified, no new certifier or authority implemented. |

### Updated user questions and PM-recommended options

Questions are neutral choices, recorded for PM review, not live requests or user
decisions. N055 section 8 holds the full wording and qualifications.

| Question | PM-recommended option incorporating Opus |
|---|---|
| 1. Permit pixels outside original masks, or leave insufficient support unsupported? | Permit only disabled-by-default reviewed mode, exact v4 approval and the exclusion/refusal gate. |
| 2. Start with manual holding, or expand relation meanings/actors? | One person manually holding one existing object only; further meanings need separate matrices. |
| 3. Compose moved-object footprints with placement approval, or restrict to arm-only; what body movement is permitted? | Treat new footprint as placement and compose exact authority. If unavailable, arm-only with fixed object footprint, which cannot pass C07 lift. Keep woman position/identity/view/clothing fixed, forbid body reorientation, always require pose permission. |
| 4. Use reviewed hull, drawn region or neither; what follows decline/unsafe support? | Hull as proposal only, mechanical overlap refusal and native review; decline refuses. Subtractive recipe separately versioned later, never silent. Drawing only after drawing/protected-mask integration is verified. |
| 5. Which features need hard protection versus semantic preservation? | Mechanically exclude every unselected candidate and non-group support; selected actor face/clothing remain semantic obligations until verified protection. Hard guarantee without that integration is unsupported. Unqueried required exclusions without masks refuse. |
| 6. Retain or change the 0.4 cap? | Retain per group, aggregate relation and final editable support; cap never overrides exclusion. |
| 7. Who certifies meaning: named operator or qualified automatic certifier? | Named operator alone through v4; no automatic certifier exists. IDs, ledger kinds, negative-taint and placement composition remain mandatory mechanical checks. |
| 8. On excluded/non-group overlap, refuse or offer a versioned subtractive recipe? | Refusal in v1. Defer subtraction; future recipe must not touch `U`, disconnect required support or violate footprint containment. |

All eight are **PM decision pending user review**. The new certifier question and
explicit excluded-candidate policy supplement the reworded placement question.

### Configuration impact and audit

None installed: docs only; no operational setting, schema, profile, example,
default, service/backend, dependency or runtime literal changed. N055 section 5
updates the future audit with exclusion, negative and composed-placement invariants
and required override/failure tests; every future test remains `not_run`.

| Changed value | Path / validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|
| None — docs-only revision | No runtime path changed; proposed audit in N055 section 5 | None changed | Runtime tests `not_run`; source/document inspection only | No runtime literal added; historical hashes artifact-bound, measurements test-only, proposed config/protocol/safety categories recorded in note |

### not_run

- CPU geometry/protected-overlap probe rerun: unchanged evidence reused from Opus;
  no scratch or canonical-interpreter invocation in attempt 2.
- Pytest/full suite, mutants, Hypothesis, lint/mypy: design-only, no implementation.
- Live SAM/editors, GPU, cloud/provider/network, Linux/H200, quality/performance:
  outside scope; no model/service/worker started.
- Runtime implementation, source-freeze qualification, F4 proposal recreation,
  fresh delta/remaining high-risk review, independent pre-implementation catalogue
  and integration: future PM-owned work after semantic decision/authorization.
- Installs, downloads, commits/pushes, main-checkout edits, secret access and writes
  under `runs/`: prohibited and not performed.

### Documentation checks, cleanup and Git state

| Check / actual command | Result / class |
|---|---|
| `git diff --check` | Exit 0, no whitespace errors; documentation integrity only. |
| Read-only PowerShell relative-link validation on the three changed Markdown files | 71 relative file links resolve; no scratch or Python invocation. |
| PowerShell regex count of N055 section 8 | Eight questions and eight PM-recommended options. |
| `Get-FileHash AGENTS.md` and `Get-FileHash CLAUDE.md` comparison | Byte-identical; both unchanged. Canonical parent AGENTS also matches. |
| `git status --short`, `git branch --show-current`, `git rev-parse HEAD` | Only N055, note index and this task handoff modified; branch `r3-c07-20261005`, HEAD `d94e406561fd93faf842a9452f2bc450c7ab2e6c`. No commit/push. |
| `Test-Path -LiteralPath .tmp/r3-c07-design` | False; attempt 1 scratch absent. Attempt 2 created no scratch, so cleanup is not needed and 0 bytes were reclaimed. No task-owned process was started. |

These are documentation/source checks, not runtime acceptance. The geometry result
belongs to earlier CPU geometry evidence; inference/quality/performance remain
`not_run`. No prohibited file is in the revision diff.

### Handoff — four labels

- **Current status:** REVIEWING. Design attempt 2 delivered; revised design awaits
  delta/high-risk review and user semantics. Runtime remains unauthorized.
- **What was already done:** N055/index revised for all Opus findings and notes,
  class-level sibling sweeps and test map, eight neutral questions with recommended
  options, corrected qualification cost and historical file-count claim.
- **What the next agent must do:** review the delta, resolve semantic questions,
  obtain the pre-implementation cross-family catalogue, and write the future
  runtime task with explicit exclusion/protection and atomic relocation composition.
  Freeze R3 source before report requalification, recreate stale F4 proposals and
  budget a new C07 condition only if a safe supported method exists.
- **What must not be repeated:** do not rerun unchanged hull/citation probes,
  approve the pedestrian-enclosing plain hull, depend on empty protected masks,
  relabel relocation to bypass placement or negative checks, treat the operator
  certificate as an automatic semantic oracle, or rebind/re-execute `wp8-final-d`.
  No runtime/test/config/contract or prohibited continuity edits belong here.

## User decision 148 (2026-10-05): semantics answered

The user chose every recommended option:
- Relation support beyond both masks is allowed only in an off-by-default mode with explicit v4 approval.
- Mechanical refusal when the support overlaps any unselected SAM candidate or out-of-group support. Review at native resolution.
- v1 scope: one person manually holding one existing object. Moving the object composes with placement approval.
- The person's position, identity, view and clothes stay fixed; no body reorientation in v1.
- The hull plus 8 px is a proposal only. A decline refuses the job. Drawn support comes later.
- Keep the 0.4 area cap per group, in aggregate and on the final support.

PM-adopted reviewer recommendations:
- hard-protect every unselected candidate and out-of-group support;
- the operator certifies relation meaning through the v4 certificate plus mechanical checks (IDs, ledger kinds, negative taint via `require_reviewed_negative_operations`, placement composition).

Implementation is authorized as R3 work on this branch. It merges only in the R3 batch after the R2 push (decision 146).

## Implementation assignment (R3, PM 2026-10-05)

- **Host and agent:** Claude Code, `opus-implementer-high` (`claude-opus-5-5`, tier 3, high-risk: authorization and edit permission).
- **Design:** N055 as revised in design attempt 2, plus user decision 148 above.
- **Scope:**
  - the off-by-default relation mode;
  - the v4 operator decision carrying the relation certificate;
  - the hull proposal with mechanical refusal on overlap with unselected candidates or out-of-group support;
  - composition with placement approval;
  - the 0.4 cap;
  - the WP8 and support-preview plumbing needed to evaluate C07.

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
