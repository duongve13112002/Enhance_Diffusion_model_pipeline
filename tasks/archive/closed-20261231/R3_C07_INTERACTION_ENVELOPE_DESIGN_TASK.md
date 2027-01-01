> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Implementation attempt 1 (Opus 5.5, 2026-10-05)

### Task brief

- **Task name:** R3 C07 reviewed relation envelope, implementation attempt 1.
- **Responsible role:** Developer (AI Engineer).
- **Task difficulty and assigned model:** hard, high-risk (authorization and edit permission); Claude Code, `claude-opus-5-5`, `.claude/agents/opus-implementer-high.md`, tier 3 attempt 1.
- **Reasoning effort and reason:** high, set by the agent definition; the change crosses the operator codec, the durable registry, support assembly and WP8.
- **Preloaded skills:** `config-audit`, `gpu-live-run` (not used: no GPU in scope), `handoff-report`.
- **Objective:** the off-by-default reviewed relation mode of N055 and user decision 148, end to end on CPU.
- **Current status:** design accepted (design attempts 1-2, decision 148); no runtime code existed for relation envelopes.
- **What was already done:** N055 (design, invariant, pre-mortem B1-B4, U1, N1, C1, P1-P2, F1-F3); C07 CPU reconstruction (plain hull 32.37 %, encloses the excluded pedestrian candidate).
- **Scope and affected files:** `config.py` and the ten tracked profiles that declare `support_preview`; `support_preview.py` (approval, selection and evidence models, native review overlay); `support_assembly.py` (preflight gates, geometry, exclusion, caps, edit support); `reviewed_ledger.py` (relation negative-scope gate); `correction_review_operator.py` (v4 decision, registration gate, proposal); `reviewed_authorizations.py` (v3 authorization wire, registry gate); `correction_jobs_api.py` (v3 media type); `correction_pipeline.py`, `candidate_coordinator.py`, `wp8_report.py` (result metadata); `wp8_evaluation.py` (decision expectation and comparison identity); `cli.py` (`correction-relation-envelope-proposal`); tests.
- **Expected output:** working gated mode, tracked attack table, Hypothesis properties, delta tests, 3-10 mutants, this report.
- **Acceptance criteria:** the assignment above; v1-v3 decision bytes and v1-v2 authorization bytes keep their meaning; disabled mode changes no existing behaviour.
- **Constraints and security cautions:** no GPU, network, installs, `.secrets/`, `runs/` writes or commits; `.venv` read-only; pytest at most 2 workers.
- **What must not be repeated:** the N055 research and the C07 CPU reconstruction; existing evidence is not rebound or regenerated.

### Configuration impact

- **New setting `correction.support_preview.relation_envelope_mode`** (`SupportPreviewSettings`, `src/image_correction/config.py`): required closed enum `disabled | reviewed_hull`, no source default; a missing or unknown value fails profile loading. `disabled` grants nothing and refuses any decision that carries relation approvals (`relation_envelope_mode_disabled`). `reviewed_hull` only makes the v4 approval gate reachable; it never grants expansion by itself. Every tracked profile that declares `support_preview` declares `disabled`: `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`, `configs/external-vllm-omni-flux2-klein.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/external-vllm-omni-flux2-klein-9b.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`. PM-owned ignored WP8 profiles must add the same key before they load (PM action).
- **Reused settings, values unchanged:** `correction.support_preview.envelope_dilation_px` (hull dilation, bound into the envelope digest), `correction.support_preview.max_envelope_fraction` (per group, aggregate relation support and final combined support), `correction.support_preview.preview_max_side` (unchanged; the relation review images are native resolution and do not use it), `correction.service.max_image_pixels` (decode bound), `correction.service.max_metadata_bytes` (proposal packet, decision and preview bounds), `correction.service.support_timeout_seconds` and the job deadline (unchanged segmentation budget; the proposal performs no SAM call).
- **Policy gates, request-owned, not service defaults:** `allow_layout_change` and `allow_pose_change` are both required for any relation approval; `placement_approval: approved_scope` is required for `held_object_motion: relocate` (registry F4 placement authorizes only single-ADD plans, so relocation under `review_required` is unsupported); `allow_global_edit` cannot mix with relation mode (any GLOBAL region refuses).
- **Route preservation settings:** `correction.preservation.<route>.mask_dilation_px` must be 0 for a relation approval (`relation_envelope_transform_unqualified`); a downscale (`max_resolution`) is only allowed with `deterministic_composite`, which composites through the native approved support, so nothing outside the native envelope can change in the final.
- **Deviation from N055 section 5 (PM decision pending user review):** no `relation_envelope_methods`, `max_relation_groups` or `max_relation_regions` settings. Decision 148 fixes v1 to one group of one holder and one held object with the hull method; making these counts configurable would let a profile widen edit permission, so they are safety-bound protocol limits (one group, two member regions plus at most one future footprint, method `hull`). A later scope change adds versioned settings with override tests.
- **Unchanged:** model family, variant, task and format; providers, endpoints and artifact paths; device topology, dtype, RAM and VRAM; workers, concurrency and batch size; steps, guidance, strength and seed; retries; cache, temporary and output directories; lifecycle. The relation mode adds CPU geometry and metadata work only.

### Completion report

**Fail-closed invariant implemented.** Support beyond both participant masks exists only when all of the following hold. Every other input is refused; nothing is subtracted, widened or substituted.
- The profile selects `reviewed_hull`.
- A v4 certificate names exactly one existing-holder/existing-object group whose ledger identities, kinds, negative scope, accepted candidates, frozen response and recomputed hull digests all match.
- The recomputed hull touches no unselected frozen candidate, no out-of-group support and no protected mask.

**Gate order in support assembly.** Every gate runs before any segmentation or editor call. Geometry is recomputed from the job-owned frozen preview at proposal time, at registration, and on every registry load and dispatch.
1. Relation approvals are present.
2. Settings: unconfigured → `support_preview_unconfigured`; disabled → `relation_envelope_mode_disabled`.
3. More than one group → `relation_envelope_group_limit_exceeded`.
4. Decline → `relation_envelope_declined`.
5. No preview → `sam_frozen_preview_missing`.
6. Certifier differs from `reviewed_by` → `relation_envelope_certifier_mismatch`.
7. Layout and pose permission → `relation_envelope_permission_missing`.
8. Route dilation → `relation_envelope_transform_unqualified`.
9. GLOBAL mixed in → `relation_envelope_global_mixed`.
10. Relocation without `approved_scope` → `relation_relocation_unsupported`.
11. Mechanical binding: `relation_envelope_{edit,region,participant,footprint,requirement}_mismatch`, `relation_envelope_region_shared`, `relation_envelope_operation_unsupported`, `relation_envelope_requirement_kind`, `relation_envelope_dependency_mismatch`.
12. Accepted candidates and response hash → `relation_envelope_candidate_mismatch`.
13. After region resolution:
    - geometry error code, including `envelope_area_fraction_exceeded`;
    - any exclusion overlap → CONFLICT `relation_envelope_exclusion_overlap`;
    - digest, area, added area or exclusion inventory → `relation_envelope_digest_mismatch`;
    - protected mask → CONFLICT `protected_support_conflict`;
    - footprint not inside E → `relation_footprint_outside_envelope`;
    - final combined support over the cap → `relation_support_area_exceeded`.

**Ledger negative gate.** `require_affirmative_relation_group` runs at the proposal, at registration and on every registry load.
- The plan's (id, kind) tuple must equal the admitted ledger's.
- The group IDs must be a non-empty subset of the ledger.
- No group requirement may lie in the negative scope recomputed from the raw prompt.
- The plan must also pass `require_reviewed_negative_operations`.

**Positive path.** E is added to the native mask, the region guide and the diagnostic (composite) support. Per-region masks stay unchanged. `relation_envelopes` evidence goes on the pipeline input and result, into the durable summary (key only when non-empty), and into the WP8 report view.

**Codecs and versioning**
- **Operator decision:** v4 requires a non-empty `support_evidence.relation_envelopes` (parser ceiling 8). v1-v3 refuse the field even when it is empty or null.
- **Authorization wire:** v3 requires the field, non-empty and never upgraded from v1. v1/v2 refuse the field even when it is empty or null. Records without relations still encode as byte-identical v2 (the key is dropped and the schema stays v2). The v3 index etag prefix is `reviewed-authorization-v3`. The jobs API accepts media `version=3`.

**WP8**
- A relation decision requires the row's frozen preview receipt `regions`, and each member region's `sam_response_sha256` must match.
- `comparison_identity` adds `support.relation_envelopes` only when present. It excludes the certifier and the review confirmations.

**Proposal.** `correction-relation-envelope-proposal` (CLI) and `propose_relation_envelope` produce non-authoritative review material only. They write `proposal.json` and native-resolution `union.png`, `envelope.png`, `review-overlay.png`, `exclusions.png` and `overlap.png` create-only under `runs/`. They change no job, ETag or store state, and call no SAM, editor or model. A refusal prints a fixed `reason_code`.

**Fixes found in self-review (this attempt)**
1. `RelationEnvelopeSelection` refused `holder_candidate_id == held_object_candidate_id`.
   - Candidate IDs are query-scoped, so two regions may legitimately each accept `candidate-1`. This wrongly refused valid groups (sibling sweep: the exclusion inventory already keys candidates by `query_id/candidate_id`).
   - Fixed: distinct regions and entities suffice.
   - The positive base case now uses equal candidate IDs.
2. The proposal report mapped an area-cap refusal to `relation_footprint_outside_envelope`.
   - That branch was unreachable, because the cap is enforced earlier.
   - The reason is now computed in gate order (overlap, then footprint).

**C07 expectation (reasoned, not run live).** With `reviewed_hull` enabled, the plain hull encloses the excluded pedestrian candidate `region_woman-0001-7deccaac7730`, so assembly returns CONFLICT `relation_envelope_exclusion_overlap`. Relocation stays unsupported because the C07 policy has `placement_approval: review_required`. C07 therefore still refuses, now with a precise relation reason; no envelope is substituted.

### Checks

| Check | Command (worktree, `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP under `.tmp/c07-scratch`) | Result |
|---|---|---|
| Import origin | asserted in `test_relation_import_origin_is_the_selected_source_tree` | pass (worktree `src`) |
| New attack table and properties | `pytest tests/unit/test_relation_envelope.py -p no:cacheprovider --basetemp .tmp/c07-scratch/pt` | 73 passed |
| New + preview suite | same, plus `tests/unit/test_support_preview.py`, `-n 2` | 118 passed |
| Delta set (29 files: support_*, plural codec, reviewed_authorization*, reviewed_fork, correction_review_operator, correction_jobs_api, evidence_hash_scopes, candidate_coordinator, composite_pipeline, wp8_evaluation, wp8_report, reviewed_ledger_attempt6/simulation, config*, *placement*, relation_envelope) | `pytest <files> -n 2` | 5057 passed, 8 failed. All 8 are in `test_missing_object_placement.py` and also fail in a clean `git archive HEAD` tree (`b0bfe4b`): `sam_frozen_preview_missing` on hosted placement. They predate this change and are outside its scope. |
| Ruff | `ruff check src <changed tests>`; `ruff format --check src tests/unit` | pass |
| Flake8 | `flake8 src <changed tests>` | pass |
| Mypy | `mypy src` | Success, 172 source files |
| Targeted mutants (10) | `.tmp/c07-scratch/run_mutants.py`: copied tree = HEAD archive plus changed files; focused `test_relation_envelope.py` only, 1 worker | 10/10 killed. Mutants: M1 overlap refusal removed; M2 mode gate removed; M3 v1-v3 decision accepts the field; M4 v1/v2 authorization accepts the field; M5 dependency closure unchecked; M6 final cap removed; M7 negative scope ignored; M8 unselected candidates not excluded; M9 child-region sharing unchecked; M10 WP8 response binding unchecked. |

### Configuration audit

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Relation mode | `correction.support_preview.relation_envelope_mode` | required `Literal["disabled","reviewed_hull"]`, strict | `disabled` in all 10 tracked profiles | `test_relation_mode_override_loads_from_a_profile` (reviewed_hull loads and changes the config hash; wrong case or missing fails); `test_config_mode_is_a_closed_required_token`; `test_gate_order_table[mode-disabled]`; `test_every_tracked_profile_declares_relation_mode_disabled` | configurable |
| Hull dilation | `correction.support_preview.envelope_dilation_px` (reused) | `StrictInt` 0-64 | unchanged | `test_exclusion_and_protection_table[dilation-reaches-bystander]`, `test_changed_settings_after_approval_refuse_by_digest`, geometry property | configurable |
| Area cap per group, aggregate and final | `correction.support_preview.max_envelope_fraction` (reused) | `StrictFloat` (0, 1] | unchanged | `test_area_caps` (group cap and final combined cap) | configurable |
| Preview overlay size | `correction.support_preview.preview_max_side` | unchanged | unchanged | not used by relation review images (native resolution by design) | configurable (unchanged) |
| Decode bound | `correction.service.max_image_pixels` | unchanged | unchanged | existing tests; the proposal uses the same request bound | configurable (unchanged) |
| Packet bound | `correction.service.max_metadata_bytes` | unchanged | unchanged | `test_proposal_request_refuses_approval_fields_and_missing_preview` (bound refusal); CLI reads at most the bound + 1 | configurable (unchanged) |
| Segmentation budget | `correction.service.support_timeout_seconds` | unchanged | unchanged | no SAM call in proposal or relation assembly (frozen preview only) | configurable (unchanged) |
| Layout and pose permission | request `policy.allow_layout_change`, `policy.allow_pose_change` | both required | request-owned | `test_permission_and_transform_table` | configurable (request policy) |
| Relocation authority | request `policy.placement_approval` | `approved_scope` required for `relocate` | request-owned | `test_permission_and_transform_table`, `test_relocation_footprint_containment` | configurable (request policy) |
| Route dilation | `correction.preservation.<route>.mask_dilation_px` | must be 0 with relation | unchanged | `test_permission_and_transform_table` | configurable (route) |
| One group per job | `_MAX_RELATION_GROUPS = 1` (`support_assembly.py`) | constant | n/a | `test_gate_order_table[two-groups]` | safety-bound (decision 148) |
| Participant dependency kinds | `_RELATION_DEPENDENCY_KINDS = {entity, identity}` | constant | n/a | `test_plan_shape_tamper_table[_dependency_kind]` | safety-bound |
| Relation tokens | `manual_hold`, `hull`, `holder`/`held_object`, `fixed_footprint`/`relocate`, `approve`/`decline` | closed Literals | n/a | `test_property_enum_tokens_are_exact`, `test_selection_shape_is_closed` | protocol-bound |
| Parser ceilings | decision `relation_envelopes` max 8; requirement IDs max 64; bindings 2-64 | pydantic bounds | n/a | `test_operator_decision_versions` (9 refused, 2 parse then group limit) | protocol-bound |
| Schema strings | `correction-operator-review-v4`, `reviewed-execution-authorization-v3`, media `version=3`, `reviewed-authorization-v3\0`, `correction-relation-envelope-evidence-v1`, `correction-relation-envelope-proposal-request-v1`, `correction-relation-envelope-proposal-v1` | exact | n/a | `test_v2_and_v3_authorization_codec`, `test_operator_decision_versions`, `test_jobs_api_accepts_the_v3_authorization_media_type` | protocol-bound |
| Digest domain | `correction-relation-exclusions-v1\0` | constant | n/a | digest rows of `test_binding_tamper_table` | protocol-bound |
| Overlay colours | green `(0,200,0)` envelope, red `(255,0,0)` exclusions, half alpha | constant | n/a | review material only; membership comes from the native mask files | protocol-bound |

No unclassified literal or ignored field remains in the changed path.

### Stale hash scopes (do not rebind; requalify once after the R3 merge)

- **Config hash, every profile:** `runtime_config_sha256` changes for every profile, because `support_preview` gains a required field. Every authorization, frozen support preview, WP8 freeze and local report bound to an old config hash is stale. Old authorizations are refused by the existing config-hash check, exactly as for any config change.
- **Package source closures:** the changed modules are `support_preview`, `support_assembly`, `correction_review_operator`, `reviewed_authorizations`, `reviewed_ledger`, `correction_pipeline`, `candidate_coordinator`, `wp8_evaluation`, `wp8_report`, `cli`, `config` and `correction_jobs_api`. The scopes that hash them are now stale:
  - all open F4 placement proposals (package `.py` binding);
  - the WP8 freezes;
  - the local requalification reports for the FLUX HTTP route, the Qwen HTTP route, the five served routes, and Qwen base and service;
  - the Gemini reference report (its cloud call stays not_run).
  - No closure list changed, because no module was added.
- **Ignored PM WP8 profiles** must add `relation_envelope_mode: disabled` before they load (PM action).

### not_run

- **GPU live, live C07 and Linux live:** not_run. Out of scope; no GPU or network in this assignment.
- **Windows plus Ubuntu CI and the full suite:** not_run. Worktrees never run the full suite.
- **Positive `propose_relation_envelope` on the durable store:** not_run. The durable fixture's ledger has no relation requirement; the refusal paths, the CLI refusal path and the shared geometry are covered.
- **WP8 report rendering of `relation_envelopes` over a frozen run:** not_run. The parse path is reasoned; the summary key is covered by `test_positive_envelope_is_added_and_reported`.
- **Hypothesis `explore` profile:** not_run. The `ci` profile ran.

### Residuals and PM decisions pending user review

1. **No stored proposal artifact** (deviation from N055 §4).
   - The proposal is non-authoritative review material under `runs/`.
   - Approval recomputes the identical geometry from frozen evidence, and every digest must match (plural-envelope precedent).
   - PM decision pending user review.
2. **No method/group/region-count settings** (deviation from N055 §5; safety-bound per decision 148). PM decision pending user review.
3. **The pipeline replay key does not bind the relation approval.** It binds the job, plan, config and preview digests, as for plural envelopes. The PM should decide whether replay needs the authorization or evidence identity (P3, reasoned).
4. **`fixed_footprint` is operator-certified.** No post-edit check proves the held object kept its footprint, and the person-unchanged clauses of decision 148 are also review obligations. Verification remains the existing visual and technical gates.
5. **Unqueried objects inside the hull are not mechanically protected.** The v4 `unqueried_objects_absent_confirmed` and native-resolution confirmations are required, strict `True`.
6. **Directed roles are operator-certified.** A consistent role swap yields the identical symmetric hull and grants nothing extra (tested).
7. **Relocation composes only with `approved_scope`.** Registry F4 placement never authorizes relocation (fail-closed `relation_relocation_unsupported`).
8. **Attribute participant dependencies and ledgers without source offsets refuse** (fail-closed).
9. **Pre-existing:** 8 `test_missing_object_placement.py` failures on clean HEAD `b0bfe4b`, out of scope. Suggest a separate task.
10. **Docs at acceptance** (lean delivery; not edited in this attempt):
    - N055 status and the note index;
    - `implementation-notes.md`;
    - `tests/CPU_GPU_TEST_PLAN.md` and the operator docs for the CLI command;
    - the contract docs for operator review v4 and authorization v3;
    - `tasks/STATUS.md` and `tasks/PROJECT_CONTEXT.md`.

### Handoff — four labels

- **Current status:**
  - Implementation attempt 1 is complete on `r3-c07-20261005` (HEAD `b0bfe4b`, uncommitted, plus untracked `tests/unit/test_relation_envelope.py`).
  - CPU checks pass; 10/10 mutants were killed.
  - The task is ready for the high-risk review (fresh Sol 6.1 plus Opus 5.5).
- **What was already done:**
  - Config mode and the 10 profiles; v4 decision; v3 authorization; registry, registration and proposal negative gates; assembly gates, geometry, exclusions, caps and edit support; result, summary and WP8 plumbing; CLI proposal.
  - The tracked attack table with 3 Hypothesis properties.
  - Delta tests; ruff, flake8 and mypy.
- **What the next agent must do:**
  - Review per the single-pass checklist.
  - The PM decides residuals 1-3, adds the key to the ignored WP8 profiles, updates the docs at acceptance and plans one requalification of the stale scopes after the R3 merge.
- **What must not be repeated:**
  - the N055 research and the C07 CPU reconstruction;
  - the 10 mutants above (replay only if their targets change);
  - the HEAD reproduction of the 8 placement failures.

## Opus review (implementation attempt 1)

Fresh Opus 5.5 reviewer (`claude-opus-5-5`), single-pass high-risk review under decisions 112, 120 and 130. This is an agent review under user delegation, not a human review. Date: 2026-10-05.

**Inputs reviewed:**
- Branch `r3-c07-20261005`, HEAD `b0bfe4b818fb4b5bc732b185b92a97e2f8e6ed72`.
- The full uncommitted diff. Raw `git diff --no-ext-diff` SHA-256 is `bdabf98cf59bbb888ce45a6626e2c41a559c678ad089b22e129e865aa0aa7e24`, identical to the bytes the Sol review fingerprinted.
- `tests/unit/test_relation_envelope.py`, SHA-256 `4c0d69a911d1846a438acb296726f87719568cbea148fc2478f592d55415e0dc`.
- N055 sections 3-7, decision 148 and `.tmp/review-c07-sol.md`.

I edited no source, test, profile or contract.

### Sol findings: confirm or refute

- **Sol F1 (replay key omits the relation approval): confirmed as a mechanism.**
  - `_replay_key` (`correction_pipeline.py:1586`) binds no support identity, and `_replay_hit` (`:1606`) returns the stored result unchanged.
  - The class predates this change: v3 plural `approve_envelope` is also unkeyed.
  - No production caller passes a `PipelineReplayRecord`. The only `replay=` in `src/` is the visual replay at `r1_cli_manifests.py:369`. I would triage F1 at P2, not P1.
- **Sol F2 (configurable 0.4 ceiling): partly refuted.**
  - The behaviour is real.
  - However, N055 section 5 classifies `max_envelope_fraction` as *configurable* ("reuse without increase"), and CLAUDE.md section 5 requires budgets to be configurable.
  - Raising the value changes `runtime_config_sha256`, which stales every approval. The new value is also printed in the proposal report.
  - Whether decision 148 meant a hard ceiling is a PM or user question. If it did, the fix is a relation-mode validator `<= 0.4`. As written, this is not a P2 code defect.

### Coverage

| Dimension | How checked | Result |
|---|---|---|
| Authorization and edit permission: mode, certificate, certifier, group limit, decline | Read `_relation_preflight`, `relation_selection_preflight` and `relation_binding_problem`, and traced every caller: proposal, `register_human_reviewed_plan:1064/1113/1123`, registry `_validate_support_evidence:770/788`, `import_manifest`, and dispatch `validate_destination_now`. | Gates are present at every boundary. The import path relies only on the registry gate (see O3). |
| Placement composition and motion | Traced `held_object_motion` through `src/`: it is read only at `support_assembly.py:972`. Ran probe `probe_motion.py`. | **O1 (P2)** |
| Edit scoping of E | Read `_edit_request:1437-1471`; the probe printed `native_mask.edit_ids`. | **O2 (P3)** |
| Exclusion and overlap geometry | Read `relation_exclusion_masks` and `relation_envelope_geometry`. All plan regions are resolved (`_resolve_regions:896`), so there is no missing key. Exclusions cover every frozen candidate except the two accepted `(query, candidate)` pairs and every out-of-group resolved support. They are counted, never subtracted. The protected mask is checked on E. The footprint must lie inside E. Mutant MC killed. | Pass |
| Negative scope (N1) | `require_affirmative_relation_group` requires exact `(id, kind)` equality with the ledger and a recomputed scope, and also runs `require_reviewed_negative_operations`. It is called at the proposal, at registration and on registry load or import. Mutant MB killed; mutant MA **survived**. | Code correct by inspection; registry and import boundary untested (**O3**) |
| v1-v3 decisions and v1/v2 authorizations | Read the codec diff. Only decision files and the proposal request use `_SupportDecisionFile`, and v1-v3 refuse the field when it is set. The v3 wire refuses `upgraded_from_version`. The v3 index prefix is distinct. `_load` refuses a stale config before decoding (`:585`). | Pass. Sol's qualification stands: new v2 payloads now embed `relation_envelope_mode` inside `support_preview_settings`, so "byte-identical v2" holds only for records without preview settings. |
| Evidence binding | The approval binds the response hash, the candidates and the recomputed envelope, area, added area and exclusion-set digests. The registry compares embedded preview settings with the active profile. | Pass |
| WP8 decision binding | Read `validate_plan_decision:2696-2711` and `comparison_identity:2753-2801`. The relation condition can only appear under a profile with `reviewed_hull`, and the profile's config hash serves as its pre-registration. Response hashes follow the accepted and plural precedent. | Pass. No WP8 stage freezes the proposal report (author residual 1). |
| Configuration audit | Swept all tracked YAML: the 10 profiles that declare `max_envelope_fraction` all declare the mode. Checked the literals in the changed path. | **O4 (P3)** wording or audit gaps |
| Attack table against the N055 catalogue | Mapped the test docstring rows B1-B4, U1, N1, C1, P1, P2 and F1-F3 against N055 section 6. | Gaps as Sol reported (C1 races, F3 relabelled). Additional gaps: the B4 sibling "assert arm-only without binding fixed footprint" has no oracle (O1), and the registry or import boundary of N1 is untested (O3). |
| Lifecycle and failure paths | Proposal: no store writes, and the CLI closes the runtime in `finally`. Registration runs under the existing lock. Unknown codes fold to `support_preview_invalid`. | Pass. Note: the CLI leaves a partial output directory if a mid-write fails, and create-only blocks reuse of it. |
| Platform, paths, secrets | CLI paths use `project_paths.resolve(..., approved_directories={"runs"})`. No OS-specific code. Nothing under `.secrets`. | Pass |

### Findings

#### O1, P2: placement composition is enforced only by the operator's motion label (reproduced)

- **Class:** authorization composition through a self-declared, unverified label.
- **Root cause:**
  - `held_object_motion` is consulted only at `src/image_correction/support_assembly.py:972`, where `relocate` without `approved_scope` is refused.
  - `fixed_footprint` grants the identical E, with no footprint constraint anywhere downstream.
  - The editor receives only the plan's `change_instruction`. The compiled instruction, the technical verifier and the composite never see the motion label.
  - This contradicts decision 148 ("Moving the object composes with placement approval") and the PM-adopted rule that placement composition is a *mechanical* check. It also matches N055 B4: "assert arm-only without binding fixed footprint".
- **Steps:** run `.tmp/review-c07-opus/probe_motion.py` with the canonical `.venv`, `PYTHONPATH=<wt>\src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. The import origin is asserted inside the probe. The probe:
  1. calls `build_case()` (`fixed_footprint`, `placement_approval: review_required`, composite `_strategy()`);
  2. assembles the request;
  3. applies the same approval with `held_object_motion="relocate"`;
  4. composites a candidate that draws the held object's colour on a new 2x2 footprint at (3..4, 3..4), which lies inside D = E \ U;
  5. repeats the composite with participant-only support as a contrast.
- **Observed:**
  - `fixed_footprint` → `ready`.
  - The same request labelled `relocate` → `unsupported relation_relocation_unsupported`.
  - The edit instruction is "Make the man hold the cup." and carries no footprint constraint.
  - The new footprint lies inside the support and outside U.
  - The composite reports `outside_mismatch_pixels=0`, and final (3,3) = `(200,0,0)`, so the object was relocated.
  - With participant-only support, final (3,3) = source `(10,20,30)`.
- **Concrete wrong outcome:** under `review_required`, a reviewed job relocates the existing held object to a new footprint and passes every mechanical gate. The identical edit, honestly labelled `relocate`, is refused. C07's own instruction asks for exactly this motion.
- **Sibling sweep:**
  - Holder relocation: decision 148 says the person's position stays fixed. The holder can be moved anywhere inside E with no check (reasoned, same path).
  - Directed role swap: the symmetric hull adds no authority (tested, safe).
  - `relation_type`: a single enum, which decision 148 lets the operator certify (safe).
  - `unqueried_objects_absent_confirmed`: an operator confirmation, accepted by decision 148 (safe).
- **Minimal fix (fail-closed):**
  - In v1, refuse `fixed_footprint` as unsupported (for example `relation_motion_unverifiable`) until a mechanical footprint verifier exists. Equivalently, require `approved_scope` plus a bound future footprint for every relation approval.
  - Record holder-position preservation as an explicit review residual for user acceptance.
  - Add a regression asserting that the two labels cannot yield different authority for the same geometry.
  - C07 is unaffected: it already refuses on exclusion overlap and `review_required`.
  - The author disclosed this as residual 4. It stays blocking unless the user explicitly accepts operator-certified motion.

#### O2, P3: E is bound to every edit in the request, not to the relation edit (reproduced, non-blocking)

- **Where:** `support_assembly.py:1437-1471`. A single `combine_masks(..., *relation_masks)` is bound with `edit_ids=` all edits. The probe printed `native mask edit_ids: ('ed-hold', 'ed-other')`, so E is bound to the unrelated attribute edit "Fix only the sign."
- **Requirement:** N055 gate 3 says to reject "support sharing with unrelated attribute/identity edits". The existing request-scoped mask precedent limits the impact; I named no different pixel outcome, so this does not block.
- **Fix:** in v1, refuse a relation approval when the plan has any other edit (`relation_envelope_plan_mixed`), or document the request-scoped deviation as a PM decision.

#### O3, P3: test adequacy, the only negative-scope gate on the trusted-manifest import path is untested (reproduced by mutant)

- **Mutant MA** replaced `self._validate_relation_negative_scope(...)` (`reviewed_authorizations.py:771`) with `pass`. It **survived** all 73 focused tests.
- `import_manifest → register → _validate → _validate_support_evidence` never passes through operator registration, so this gate is the only N1 check for imported v3 manifests.
- No positive relation-bearing durable registration, load or import is tested. The registration refusal test accepts any `OperatorReviewError`.
- **Fix:** add a durable-store regression in which an imported or loaded v3 authorization with a group requirement in the recomputed negative scope is refused, plus one positive registration, load and resolve.

#### O4, P3: configuration audit wording (PM-fixable, non-blocking)

The audit is missing these rows or classifications:
- `correction.preservation.<route>.max_resolution` (also noted by Sol). The composite-only constraint is enforced at `config.py:4316`.
- The CLI `--proposal-request` and `--output-dir` paths, which are contained under `runs/` but have no outside-root refusal test.
- The overlay `compress_level=9`, the `pixel // 2` alpha and the `optimize=False` literals, which are protocol-bound review-material encoding.
- `docs/architecture.md` still describes `support_preview` without the mode. This is a docs-at-acceptance item.

### Non-blocking notes

- A v4 `decline` still requires both native-review confirmations to be `True`, so an operator must assert a review in order to decline. This fails closed, but it is awkward.
- `relation_envelope_unavailable` and `relation_envelope_negative_scope` were added to `SUPPORT_PREVIEW_REASON_CODES`, but nothing raises them.
- The jobs API accepts any of media versions 1-3 regardless of the payload version. This follows the existing pattern.
- WP8 has no relation-proposal stage. The proposal report under `runs/` is not hash-bound into the WP8 run; approval re-derives every digest instead. This is covered by author residual 1.
- Like the existing preview overlay, the review overlay does not apply an EXIF transpose. A size mismatch refuses.

### Tests and mutants

All commands ran from the worktree with the canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TMP/TEMP/Hypothesis under `.tmp/review-c07-opus`. The import origin was asserted: `sys.prefix` is the canonical `.venv`, pip comes from the `.venv`, and `image_correction` comes from the worktree `src`.

| Run | Command | Result |
|---|---|---|
| Delta focused | `python -m pytest tests/unit/test_relation_envelope.py -o pythonpath=<wt>/src --no-cov -p no:cacheprovider -n 2 --basetemp .tmp/review-c07-opus/pt` | 73 passed (unit and contract) |
| Probe O1/O2 | `python .tmp/review-c07-opus/probe_motion.py` | Exit 0; output quoted under O1 (unit, synthetic doubles plus the real compositor) |
| Copied-tree baseline | unmutated `src` copy, same focused file, `-n 2`, short basetemp | 73 passed |
| MA: registry negative gate replaced by `pass` | copied tree, focused file, `-n 2` | **survived** (73 passed) |
| MB: registration negative gate removed | same | killed (`test_proposal_refuses_without_durable_change`) |
| MC: out-of-group `region:` exclusions dropped | same | killed (`test_positive_envelope_is_added_and_reported`) |

A first mutant pass with long basetemp paths produced six setup errors in the fixture-heavy tests, and the unmutated copy showed the same six errors (Windows path length). I discarded that pass and reran everything with short basetemps; only that rerun is reported above. The author's ten mutants were sampled by reading their targets and assertions; I did not replay them because their targets are unchanged.

### not_run

- **Sol's explore-profile delta run, the other four delta files, ruff, flake8 and mypy:** not run. Decision 111 applies to the same bytes, and I had no concrete suspicion that required rerunning them.
- **Positive durable proposal, registration and resolution, and frozen WP8 report rendering:** not run. No fixture exists for them; see O3.
- **The author's ten mutants:** not run. Their targets are unchanged.
- **Full suite, the 8 known `test_missing_object_placement.py` failures and the 1 known `test_wp12_service_profiles.py` failure:** not run. They are out of scope.
- **GPU, live SAM and editors, network, Linux/H200, CI, quality and performance:** not run. They are prohibited or out of scope.

### Verdict

**FAIL.**
- O1 is a reproduced P2 with a concrete wrong authorization outcome: the placement gate can be bypassed by a label.
- Sol F1 is confirmed as a mechanism, with severity for PM triage.
- O2, O3 and O4 are P3 and do not block.
- Sol F2 is a PM or user question, not a code defect, unless decision 148 is read as a hard ceiling.

### Handoff, four labels

- **Current status:** REVIEWING. The Opus review is complete and the PM triages Sol F1/F2 together with O1-O4.
- **What was already done:**
  - single-pass coverage above;
  - motion and edit-scope probe;
  - three reviewer mutants on boundaries the author's ten did not target;
  - matching diff fingerprint.
- **What the next agent must do:**
  - The PM merges the findings into one list and decides O1 (refuse `fixed_footprint` in v1, or obtain explicit user acceptance), Sol F1 severity and Sol F2 semantics.
  - The implementer fixes the list in one attempt and adds the O1 and O3 regressions.
- **What must not be repeated:**
  - Sol's explore run and the author's mutants on unchanged targets;
  - long-basetemp copied-tree mutant runs, which hit Windows path limits;
  - any rebind or re-execution of `wp8-final-d`.

Cleanup:
- My scratch `.tmp/review-c07-opus/` is deleted with Python after this report.
- The empty `.tmp/tests/` directory predates my runs and is not mine.
- `.tmp/review-c07-sol.md` is retained.

## PM triage of implementation attempt 1 (Sol review + Opus review, 2026-10-05)

One deduplicated list. Attempt 2 fixes every item below in one pass, as a bug class with a sibling sweep (decision 130). This is review round 2 of 2 for this chain.

| ID | Sev | Source | Decision |
|---|---|---|---|
| T1 | P2 | Sol F1, Opus confirmed; author residual 3 | **Fix the class.** The correction pipeline replay key (`correction_pipeline.py` around 1586-1613) must bind the support identity that authorized the edit: the v4 relation approval and authorization digests, and the v3 plural envelope approval (same gap). A replay record whose support identity differs from the current one must miss or refuse, never return an old final. Sweep every other replay or cache key that reuses a final or candidate (served route, WP8 replay, operator stores) and record the sweep. |
| T2 | P2 | Sol F2, Opus partly refuted | **PM decision pending user review (conservative, reversible):** the 0.4 per-group cap stays a configured value, but validation rejects any value above 0.4 (lowering is allowed). The cap is classed as a safety-bound ceiling with a configurable lower value. Add the override tests (0.3 accepted and applied; 0.41 rejected). |
| T3 | P2 | Opus O1; author residual 4 | **Fix the class "motion or pose claims that nothing enforces".** In v1, refuse `held_object_motion = fixed_footprint` when the relation envelope is used (new fail-closed code, for example `relation_motion_unverifiable`), until a mechanical footprint check exists. Relocation still needs placement approval through `approved_scope`. Person position, identity, view and clothes (decision 148): if a human candidate-review gate exists on this path, require explicit strict `True` attestations there. Otherwise, the relation-envelope result must end `review_required`, never auto-accepted. Record which one you implemented. Add the probe from O1 as a tracked regression. |
| T4 | P3 | Opus O2 | **Fix (N055 gate 3).** A job that uses a relation envelope must not share that envelope with unrelated edits. Refuse a mixed job fail-closed (for example `relation_envelope_mixed_edit`), unless the mask is scoped per edit group already. Add the test. |
| T5 | P3 | Opus O3 | Add a durable-store or imported-manifest regression that kills the surviving mutant (registry relation negative-scope check removed). |
| T6 | P3 | Opus O4 | Configuration audit rows: route `max_resolution`, CLI `--proposal-request` and `--output-dir` path containment, overlay PNG encoding literals (classify each). |

Not changed: author residuals 1, 2 and 5-8 stay as recorded PM decisions pending user review. Residual 9 is already fixed on `main` by `c2c30cc` (test-only); do not touch it here.

Rules for attempt 2: no commits; delta tests plus the new regressions only, at most 2 workers, `--no-cov -p no:cacheprovider`, basetemp under the worktree `.tmp/`; ruff, ruff format check, flake8 and mypy on changed files; at most about 6 targeted mutants over the T1-T5 lines; delete scratch. Append "Implementation attempt 2" with the fix-per-finding table, the sibling sweeps, the checks, the updated configuration audit, not_run and the four labels.

## Implementation attempt 2 (Opus 5.5, 2026-10-06)

Host Claude Code, `opus-implementer-high` (`claude-opus-5-5`, effort high), tier 3, high-risk. Worktree `.tmp/worktrees/r3-c07-20261005`, branch `r3-c07-20261005`, HEAD `b0bfe4b`, uncommitted. Scope: the PM triage T1-T6 above, fixed as bug classes in one pass (review round 2 of 2).

### Configuration impact

- **Changed:** `correction.support_preview.max_envelope_fraction` gains a validated ceiling of 0.4 when `relation_envelope_mode: reviewed_hull` (T2). `disabled` keeps the legacy plural range (0, 1], so no tracked profile changes and the config hash of every profile is unchanged by this attempt.
- **New request field:** `CorrectionCandidateReviewRequest.relation_attestation` (API) and `CandidateCoordinator.review_candidate(relation_attestation=...)`; protocol-bound, request-owned, no profile value.
- **New protocol value:** `PipelineReplayKey.support_identity_sha256` (required).
- **Profiles:** none edited in attempt 2. Attempt 1's `relation_envelope_mode: disabled` rows stand.

### Fix per finding

| ID | Fix (class) | Files | Regression tests |
|---|---|---|---|
| T1 | **Replay may never reuse a final across a support change.** `PipelineReplayKey` gains required `support_identity_sha256`: a domain-separated (`correction-replay-support-identity-v1\0`) SHA-256 of canonical JSON over the support status and reason, every plural `support_envelopes` record, every `relation_envelopes` record (group, members, candidates, requirements, motion, footprint, `envelope_sha256`, `exclusion_set_sha256`, `certifier_id`), the edit request's regions, mask transport and the native mask or region guide (image SHA-256, region and edit IDs). The key binds the support each approval produced, not the authorization document: the pipeline input carries no authorization reference, and every authorization field that changes pixels reaches the support, the route `capability_id` or the config hash, which the key already binds. | `correction_pipeline.py` | `test_replay_never_borrows_support_from_another_approval` (both directions: HIT on the same input; another approval is INVALIDATED and re-edited, and the decisive pixel follows the current support), `test_replay_key_binds_every_support_fact` |
| T2 | **The relation cap may be lowered, never raised.** `RELATION_ENVELOPE_FRACTION_CEILING = 0.4` (safety-bound, decision 148, PM decision pending user review). `SupportPreviewSettings.relation_cap_within_ceiling` rejects a larger value when the mode is `reviewed_hull`; `_relation_preflight` repeats the check (UNSUPPORTED `relation_envelope_cap_exceeded`) so an unvalidated `model_construct` copy cannot widen it. Interpretation recorded: the ceiling applies only with relation support enabled, because the same field bounds legacy plural envelopes with range (0, 1]. | `config.py`, `support_assembly.py` | `test_relation_cap_override_from_a_profile` (0.3 loads, changes the hash and is applied; 0.41 raises `ConfigurationError`), `test_relation_cap_is_lowered_never_raised` (0.3 applied to the group cap; 0.5 via `model_construct` refused), `test_changed_settings_after_approval_refuse` |
| T3 | **No motion or pose claim that nothing enforces.** (a) `relation_selection_preflight` refuses `held_object_motion != "relocate"` with UNSUPPORTED `relation_motion_unverifiable`, at assembly and at the proposal gate (shared function). (b) Relocation still needs `placement_approval: approved_scope` (`relation_relocation_unsupported`). (c) **Option implemented: attestations at the existing human candidate-review gate.** `CandidateCoordinator.run_until_pause` never auto-accepts a result with `relation_envelopes`; it transitions to `AWAITING_CANDIDATE_REVIEW` with `relation_candidate_review_required`. `review_candidate` ACCEPT of a candidate whose hash-bound stored summary has a `relation_envelopes` key needs `RelationCandidateAttestation` (pydantic strict, `extra=forbid`, five `StrictBool` fields: holder position, identity, view and clothing preserved, held object on the approved footprint; all must be `True`). An attestation on REJECT, on a plain candidate or of the wrong type is refused (`relation_candidate_attestation_unexpected`); a missing one is refused (`relation_candidate_attestation_required`). Plumbed through `CorrectionRuntime.review_candidate` and the jobs API. (d) The O1 probe became a tracked regression: the identical geometry under `fixed_footprint` refuses, and relabelling a relocation certificate refuses the same way. | `support_assembly.py`, `candidate_coordinator.py`, `correction_runtime.py`, `correction_jobs_api.py` | `test_motion_label_cannot_buy_authority`, `test_permission_and_transform_table`, `test_selection_shape_is_closed`, `test_relation_candidate_is_never_auto_accepted` (durable store under `tmp_path`), `test_candidate_attestations_are_strict_true` (`False`, `"true"`, `1`, `None`, missing field, via the API model) |
| T4 | **A relation envelope is never shared with another support kind or edit.** `relation_selection_preflight` refuses plural candidates or approved global regions in the same evidence, and any plan with more than one edit, as UNSUPPORTED `relation_envelope_mixed_edit`. With one edit, final support equals E in v1; the out-of-group `region:` exclusions are unreachable and kept as defence in depth. Test fixtures were redesigned to a single edit `ed-hold` over the holder, the object and the footprint. | `support_assembly.py`, test fixtures | `test_mixed_edit_job_is_refused` (5 mutations: disjoint edit, shared region, shared requirement, child region in another edit, participant attribute edit), `test_mixed_support_kinds_are_refused`, `test_out_of_group_region_inventory_is_complete` |
| T5 | **The registry relation negative-scope gate is exercised on the imported-manifest path.** A stored request whose prompt evidence no longer verifies made `request_prompt_envelopes` raise an uncaught `ValueError` at the registry gate (and at the operator gate). Both now fail closed: the registry raises `ReviewedAuthorizationError("relation envelope negative scope refused")`, the operator raises `OperatorReviewError("relation envelope refused: prompt evidence invalid")`. | `reviewed_authorizations.py`, `correction_review_operator.py` | `test_imported_relation_manifest_refuses_at_the_registry_gate`: the stale-fixture import refuses with a `ValueError` cause; a labelled seam (prompt evidence stripped) reaches the ledger gate and refuses with `ReviewedLedgerError` `relation_envelope_ledger_mismatch`; stored artifacts are unchanged. Kills mutant MA. |
| T6 | Configuration audit rows added below (route `max_resolution`, CLI paths, overlay encoding literals). CLI containment now has a tracked test. | test file, this section | `test_proposal_cli_refuses_paths_outside_runs` (request or output under `configs/`: exit 2, no composition built, nothing written) |

### Sibling sweeps (decision 130)

- **T1, replay and cache keys that reuse a final or candidate:**
  - `PipelineReplayRecord`: fixed. No production caller passes a record today; the key is now complete for when one does.
  - Correction job idempotency binds `request_sha256` (the whole request), so a changed request is a new job. Safe.
  - Authorization idempotency compares the full loaded authorization plus the payload etag, one authorization per job route. Safe.
  - Candidate summary append is exact-content. Safe.
  - Visual Luna replay binds the candidate SHA-256. Safe.
  - WP8 runs are never resumed in place. Safe.
  - Plural v3 envelopes: same gap as relation, closed by the same digest (`support_envelopes`).
- **T2, every value that bounds relation area:** per-group cap, aggregate cap and final cap all read the same validated field; dilation is bounded 0-64 and refused downstream when nonzero on the route; one group per job is safety-bound. No other area knob.
- **T3, claims an operator makes that no gate enforces:** held-object motion (refused unless relocation with `approved_scope`); holder position, identity, view and clothing (attested at candidate review, never automatic); footprint landing (attested); directed roles (a role swap now refuses `relation_envelope_footprint_mismatch`); `relation_type` (single enum, operator-certified per decision 148); unqueried objects (v4 strict confirmation per decision 148). WP8 `candidate_review` and `CandidateReviewFile` send no attestation, so WP8 cannot accept a relation candidate: fail-closed residual.
- **T4, ways another edit or support could share E:** disjoint edit, shared region, shared requirement, child region in another edit, attribute edit on a participant, plural evidence, global evidence, global region or global edit. All refused before segmentation. The proposal calls the same preflight.
- **T5, exceptions that escape a refusal gate on this path:** `request_prompt_envelopes` in the registry and operator gates (fixed); `require_affirmative_relation_group` already raises `ReviewedLedgerError` (caught). Observation for the PM, not edited: the `_planned_parent` fixture in `tests/unit/test_reviewed_fork.py` stores `parser_revision` `prompt-envelope-v1` while the current tags parser reports `prompt-envelope-tags-v2`, so positive relation registration on that fixture cannot pass.

### Checks

| Check | Command (worktree, canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP and Hypothesis storage under `.tmp/c07-scratch`, `-o pythonpath=<wt>/src`) | Result |
|---|---|---|
| Import origin | `test_relation_import_origin_is_the_selected_source_tree` | pass (worktree `src`) |
| Relation suite | `pytest tests/unit/test_relation_envelope.py --no-cov -p no:cacheprovider -n 2` | 108 passed |
| Delta set (22 files) | relation_envelope, candidate_coordinator, correction_pipeline, correction_pipeline_validation, composite_pipeline, correction_jobs_api, correction_runtime, support_preview, support_preview_operator, support_preview_attempt2, support_preview_attempt2_operator, support_preview_wp8, plural_decision_codec, reviewed_authorization_bindings, reviewed_authorizations, support_assembly, reviewed_fork, correction_review_operator, evaluation_replay, config, config_preservation, config_r1_edges; `-n 2` | 1198 passed |
| Ruff | `ruff check` and `ruff format --check` on the 18 changed Python files | pass (format applied once to `correction_pipeline.py` and the test file) |
| Flake8 | `flake8` on the changed Python files | pass |
| Mypy | `mypy` (strict, project config) on the 13 changed `src` files | Success, no issues |
| Targeted mutants (7) | `.tmp/c07-scratch/mutants.py`: copied tree = `git stash create` archive of the working state plus the untracked test; one file patched per mutant (exact single match), focused `-k` selection of `test_relation_envelope.py`, `-n 2` | 7/7 killed: MA registry negative scope -> `pass`; M2 support identity constant; M3 motion check removed; M4 edit-count check removed; M5 ceiling validator removed; M6 relation auto-accept guard removed; M7 attestation-required check removed |

### Configuration audit (attempt 2 rows; attempt 1 rows stand unless replaced here)

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Relation cap (replaces the attempt 1 row) | `correction.support_preview.max_envelope_fraction` | `StrictFloat` (0, 1]; with `reviewed_hull` at most `RELATION_ENVELOPE_FRACTION_CEILING`; preflight repeats the check | unchanged (all tracked profiles are `disabled`) | `test_relation_cap_override_from_a_profile` (0.3 accepted and applied, 0.41 rejected), `test_relation_cap_is_lowered_never_raised`, `test_area_caps` | configurable lower value |
| Relation cap ceiling 0.4 | `RELATION_ENVELOPE_FRACTION_CEILING` (`config.py`) | constant | n/a | same tests; mutant M5 | safety-bound (decision 148; PM decision pending user review) |
| Motion allowlist | `held_object_motion == "relocate"` in `relation_selection_preflight` | closed check | n/a | `test_motion_label_cannot_buy_authority`; mutant M3 | safety-bound |
| One edit per relation job | `len(plan.edits) != 1` | closed check | n/a | `test_mixed_edit_job_is_refused`; mutant M4 | safety-bound (N055 gate 3) |
| Candidate attestations | API `relation_attestation`; `RelationCandidateAttestation` | strict, `extra=forbid`, five `StrictBool`, all `True` | request-owned | `test_candidate_attestations_are_strict_true`, `test_relation_candidate_is_never_auto_accepted`; mutants M6, M7 | protocol-bound |
| Replay support identity | `PipelineReplayKey.support_identity_sha256`; domain `correction-replay-support-identity-v1\0` | required `Sha256Digest` | n/a | `test_replay_key_binds_every_support_fact`, `test_replay_never_borrows_support_from_another_approval`; mutant M2 | protocol-bound |
| Reason codes | `relation_motion_unverifiable`, `relation_envelope_mixed_edit`, `relation_envelope_cap_exceeded`, `relation_candidate_review_required`, `relation_candidate_attestation_required`, `relation_candidate_attestation_unexpected` | exact | n/a | the tests above | protocol-bound |
| Route downscale | `correction.preservation.<route>.max_resolution` (reused) | `StrictInt` or null; requires `deterministic_composite` (`config.py` composite-only check) | unchanged | existing `test_composite_transforms.py` downscale tests; the relation mask follows the same `edit_request` downscale path. A relation-specific downscale run is not_run. | configurable (unchanged) |
| CLI proposal paths | `--proposal-request`, `--output-dir` | resolved and contained under `<root>/runs/`; outside refused with exit 2 | operator CLI | `test_proposal_cli_refuses_paths_outside_runs` | configurable (contained) |
| Overlay encoding | `support_preview.py` relation overlay: `compress_level=9`, `optimize=False`, alpha `pixel // 2` | constant | n/a | review material only; membership comes from the native mask files | protocol-bound (deterministic review-material encoding) |

No unclassified literal, ignored field or untested setting remains in the changed path.

### not_run

- GPU live, live C07, Linux live, Windows plus Ubuntu CI and the full suite: not_run (out of scope; worktrees never run the full suite).
- Positive durable relation registration, load and resolve: not_run. The durable fixture's stored prompt evidence is stale (T5 sweep observation) and its ledger has no relation requirement; the refusal paths and the labelled seam are covered.
- Relation-specific route downscale: not_run (shared path reasoned).
- WP8 acceptance of a relation candidate: not_run; WP8 sends no attestation and therefore refuses (fail-closed).
- Hypothesis `explore` profile: not_run (`ci` profile ran).
- Attempt 1 mutants M1-M10: not replayed (decision 110). Targets changed only for M6 (final cap, now reachable only through the labelled seam) and M8/M9 (fixture redesign); their tests still assert those refusals.
- `test_missing_object_placement.py`: not run (residual 9 is fixed on `main`).

### Residuals and PM decisions pending user review

1. **T2 ceiling** (PM decision pending user review): 0.4 is a safety-bound ceiling, enforced only in `reviewed_hull` mode.
2. **T3 option:** attestations at the existing candidate-review gate; relation candidates are never auto-accepted. WP8 cannot accept a relation candidate until its review file carries attestations (fail-closed).
3. **T1 binding target:** the replay key binds the effective support and the executed relation and plural records, not an authorization digest (none reaches the pipeline input).
4. **Final cap and out-of-group exclusions** are defence in depth in v1 (one edit means final support equals E); both stay tested through a seam and a direct inventory test.
5. **Stale fixture prompt evidence** in `test_reviewed_fork._planned_parent` (not this task's file).
6. Attempt 1 residuals 1, 2 and 5-8 unchanged; residuals 3 and 4 are closed by T1 and T3.
7. **Docs at acceptance** (unchanged list from attempt 1), plus the operator and API docs for `relation_attestation` and the new reason codes.
8. **Stale hash scopes:** this attempt changes `support_assembly`, `correction_pipeline`, `candidate_coordinator`, `correction_runtime`, `correction_jobs_api`, `reviewed_authorizations`, `correction_review_operator` and `config` source, so the attempt 1 stale-scope list stands; no profile config hash changed.

### Handoff — four labels

- **Current status:** attempt 2 complete on `r3-c07-20261005` (HEAD `b0bfe4b`, uncommitted, plus untracked `tests/unit/test_relation_envelope.py`). All CPU checks pass; 7/7 mutants killed. Ready for the round-2 delta re-review (fresh Sol 6.1 plus Opus 5.5).
- **What was already done:** T1-T6 fixed as classes with sweeps; fixtures redesigned to one relation edit; 108 relation tests; delta set of 22 files; lint, format, flake8 and mypy; mutants.
- **What the next agent must do:** re-review only the delta (each T item and the changed lines); the PM decides residuals 1-3 and 5, updates the docs once at acceptance, and plans the WP8 attestation follow-up if relation candidates must be accepted in WP8.
- **What must not be repeated:** the N055 research, the C07 CPU reconstruction, attempt 1's mutants and the 7 mutants above (replay only if their targets change), the T1 replay-key sweep.

## Opus review round 2 (implementation attempt 2)

Fresh Opus 5.5 reviewer (`claude-opus-5-5`), delta re-review under decisions 112, 120 and 130 (review round 2 of 2). Agent review under user delegation, not a human review. Date: 2026-10-06. No source, test, contract or config file was edited; only this section was appended.

**Inputs:**
- Branch `r3-c07-20261005`, HEAD `b0bfe4b`, uncommitted attempt 2 on attempt 1.
- Raw `git diff --no-ext-diff HEAD` (before this section was appended): SHA-256 `510c9729c092adfa70fcf766e597d6bbf77b4fc859d9a159f24599f5efd97ce2` (169436 bytes). The same digest was measured again after all probes, so the reviewed bytes did not move.
- Untracked `tests/unit/test_relation_envelope.py`: SHA-256 `3a8e8f7024ffcc5d1b94acfaefcd50e561bbbbd26231b5687bb170531ec136b3`.
- PM decisions 1-4 (pending user review) were taken as given and not re-litigated.

### Verdict

**FAIL**, on one reproduced P2 (R2-1): the T1 class "replay may never reuse a final across a support change" is not closed for the `none` mask transport, where the composite support is `diagnostic_support_mask_png` and that mask is not in the support identity. The fix is one digest field plus one test. T2-T6 are fixed as classes. R2-2 and R2-3 are P3 and do not block.

### Per-finding fix table

| ID | Status | Evidence |
|---|---|---|
| T1 | **Partly fixed.** Relation, plural, native-mask and region-guide changes now miss. The `none` transport still HITs across a support change (R2-1). | Probe A (reproduced); `test_replay_*` pass; mutant MR1 killed, MR2 survived |
| T2 | Fixed. The validator rejects above 0.4 only in `reviewed_hull`; `_relation_preflight` repeats the check for `model_construct` copies; the registry still compares embedded preview settings with the active profile. | `test_relation_cap_*` pass; read `config.py:4339-4370`, `support_assembly.py:936` |
| T3 | Fixed as specified (option: attestations at the candidate-review gate). The auto-accept guard sits before the only automatic `COMPLETED` transition (`candidate_coordinator.py:637-658`); the only other `COMPLETED` paths are human review (`:779`, now attestation-gated by the hash-bound summary key) and `planning_no_op` (no candidate). `fixed_footprint` refuses at assembly and proposal. Weakness R2-2 (P3). | Probe B; `test_relation_candidate_is_never_auto_accepted`, `test_motion_label_cannot_buy_authority` pass |
| T4 | Fixed. `relation_selection_preflight` refuses plural or global evidence and any second edit before segmentation; `_effective_region_ids` (`support_assembly.py:1547`) takes support only from edit regions, so orphan regions or an extra `approved_placement_region_ids` entry add no support. | Read; `test_mixed_*` pass |
| T5 | Fixed. Mutant MA is killed by `test_imported_relation_manifest_refuses_at_the_registry_gate`. The new `ValueError` handling converts to a refusal only (`ReviewedAuthorizationError` / `OperatorReviewError`); nothing becomes success. `binding["ledger"]` and `binding["audit_plan"]` are always set by the single builder (`reviewed_authorizations.py:1151-1155`), so no `KeyError` path. | Read; suite pass |
| T6 | Fixed (audit rows and `test_proposal_cli_refuses_paths_outside_runs`). | Suite pass |

### Findings

#### R2-1, P2: replay support identity omits the composite support mask on the `none` transport (reproduced)

- **Bug class:** replay identity incomplete; the T1 class from round 1. The key binds the *transported* support (native mask, region guide) but not the support the composite and technical verifier actually use when no mask is transported.
- **Root cause:** `_support_identity_sha256` (`src/image_correction/correction_pipeline.py:1617-1648`) digests `request.native_mask` and `request.region_guide`. With `selected_mask_transport: none` both are `None`, and `_composite_precall` (`correction_pipeline.py:1144`) and the technical verifier (`correction_composition.py:154-160`) use `work.diagnostic_support_mask_png`, which is not in the document. `RegionBinding` carries no mask hash. Relation and plural records carry their own envelope digests, so the gap is plain SAM support (including a different accepted candidate from the same frozen preview, reasoned: `accepted_candidates` is not in the identity either). The attempt-2 docstring claim "the reviewed request's native mask or guide is the effective support" is false for this transport. Instruction-only production routes use `MaskTransport.NONE` (`correction_production.py:307,649`).
- **Steps:** `.tmp/review-c07-opus-r2/probe_r2.py::test_probe_t1_none_transport_diagnostic_support_unbound` (canonical `.venv`, `PYTHONPATH=<wt>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted). It composes the same job twice through `tests/unit/test_composite_pipeline._compose(_strategy(), capabilities=_capabilities(MaskTransport.NONE))`, once with SAM mask `(1,1,5,6)` and once with `(1,1,3,3)`; runs the first, wraps it in `PipelineReplayRecord`, then runs the second with `replay=record`.
- **Observed:** both support identities are `2895acbab9274e4519a20c3b7b147e8621faed658607781dfdee83c043cefc03`; disposition `hit`; final pixel (4,4), outside the current support, is the candidate colour `(200, 40, 40, 255)`; the returned composite's `support_mask_sha256` differs from the current diagnostic mask.
- **Expected:** `invalidated`, a new editor call, and a final composited through the current support.
- **Wrong outcome:** a replayed final edits pixels outside the currently reviewed support while reporting a bound composite. Reachability equals T1's: only callers that pass `replay=` (none in production `src/` today), which is how the PM triaged T1 at P2.
- **Sibling sweep:** native mask (bound; mutant MR1 killed); region guide (bound, but untested: mutant MR2 dropping it survived; on `visual_hint` the guide equals the diagnostic mask, `gemini_correction_route.py:401-405`, so binding the diagnostic mask also covers it); relation and plural records (bound by their envelope digests); dilated or downscaled sent-canvas masks (derived from the support mask plus config, so covered once the mask is bound); legacy records without the field (refused at parse, probe C, intended).
- **Minimal fix:** add `"diagnostic_support_sha256": None if work.diagnostic_support_mask_png is None else hashlib.sha256(work.diagnostic_support_mask_png).hexdigest()` to the identity document, and a `none`-transport variant (and a region-guide variant) to `test_replay_key_binds_every_support_fact` or the pipeline-level replay test.

#### R2-2, P3: the coordinator checks the attestation's type, not its values (reproduced, non-blocking)

- **Bug class:** validation bypass through `model_construct`, the same class attempt 2 closed for the T2 cap but not here.
- **Where:** `candidate_coordinator.py:722-726` accepts any `RelationCandidateAttestation` instance; `:756-760` only checks presence.
- **Steps:** probe B (`test_probe_t3_model_construct_attestation_is_accepted`) pauses a relation candidate (`relation_candidate_review_required`), then calls `review_candidate(ACCEPT, relation_attestation=RelationCandidateAttestation.model_construct(<all five False>))`.
- **Observed:** `completed candidate_accepted_by_review`. **Expected:** `relation_candidate_attestation_required` or a refusal.
- **Impact:** the HTTP API validates the body, so only an in-process caller can do this; no production caller does today. Non-blocking.
- **Fix:** in `review_candidate`, re-validate (`RelationCandidateAttestation.model_validate(relation_attestation.model_dump())`) or check all five fields `is True` at the gate.

#### R2-3, P3: the attestation forwarding through the jobs API and runtime is untested (mutant survived, non-blocking)

- **Where:** `correction_jobs_api.py:346` and `correction_runtime.py:1276-1283`.
- **Steps:** mutant MR3 removed `relation_attestation=relation_attestation` from `DurableCorrectionDispatcher.review_candidate`; `test_relation_envelope.py` plus `test_correction_jobs_api.py` (`-k "attestation or candidate_review or relation"`) all passed (108).
- **Impact:** if the forward is lost, no relation candidate can ever be accepted through the API. That fails closed, so it is test adequacy only.
- **Fix:** one API-level test that POSTs an accept with and without `relation_attestation` for a relation candidate and observes `completed` versus refusal.

### Non-blocking notes

- The acceptance transition keeps the generic reason `candidate_accepted_by_review` and no artifact records the attestation (probe B: not persisted). It is derivable (a completed job with a relation summary must have passed the gate), but an explicit reason or record would make audits direct.
- The API maps the new refusals to a generic `422 candidate_review_invalid` (`CandidateCoordinatorError` is a `RuntimeError`, not a `CorrectionRuntimeError`), so a client cannot tell that an attestation is missing. This follows the existing pattern.
- WP8 accept of a relation candidate surfaces as `InfrastructureStopError(JOB_STATUS_UNAVAILABLE)` (`wp8_live.py:2021-2024`), which stops the phase as an infrastructure fault rather than a row refusal. Fail-closed per PM decision 2; a row-level code would be clearer.
- `_require_affirmative_relation_groups` labels every `ValueError` "prompt evidence invalid", including one raised inside the negative-scope computation. Refusal either way; wording only.

### Coverage

| Dimension | How checked | Result |
|---|---|---|
| T1 replay identity completeness | Read `_support_identity_sha256`, `_composite_precall`, the verifier support selection and `editor_support_issues`; probe A; mutants MR1, MR2 | **R2-1** |
| T1 regression for non-relation jobs | Probe C (plain native-mask job still HITs with one editor call; a legacy key without the field is refused at parse); delta suites | Pass |
| T2 ceiling | Read validator and preflight; profile-override and `model_construct` tests | Pass |
| T3 auto-accept and review gate | Traced every `CorrectionJobState.COMPLETED` writer in `src/` (`candidate_coordinator.py:655,779`, `correction_runtime.py:1098`); all `review_candidate` callers (API, runtime; WP8 goes through HTTP); probe B | Pass, **R2-2** (P3) |
| T3 attestation strictness | Coercion (`False`, `"true"`, `1`, `None`, missing field) covered by the author's API-model test, and unknown fields refused by `extra="forbid"` (read, not tested); type, REJECT and plain-candidate misuse covered; `model_construct` probed | R2-2 |
| T3 stored-decision replay and WP8 | `CandidateReviewFile` has no attestation field; WP8 posts without one and stops (fail-closed) | Pass (note) |
| T4 smuggling | Read the preflight; swept orphan regions, extra approved placement IDs, references, ALL selection, second group | Pass |
| T5 exception handling | Read both handlers and the single binding builder; checked that only refusals result | Pass (note) |
| T6 audit rows and CLI containment | Read rows; CLI test in the relation suite | Pass |
| Configuration audit | Attempt-2 rows; the new constant, request field and protocol values are classified; no profile change | Pass |
| Secrets, platform, lifecycle | No `.secrets` access, no OS-specific code in the delta; probes stopped nothing because they started nothing | Pass |

### Tests and mutants

Commands from the worktree with the canonical `.venv`, `PYTHONPATH=<wt>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP under `.tmp/review-c07-opus-r2`, `--no-cov -p no:cacheprovider`, `-o pythonpath=<wt>/src` (forward slashes), basetemp under the worktree `.tmp/`. Import origin asserted (worktree `src`, canonical `.venv`).

| Run | Result | Class |
|---|---|---|
| Delta set: `test_relation_envelope.py`, `test_candidate_coordinator.py`, `test_correction_pipeline.py`, `test_composite_pipeline.py`, `test_correction_jobs_api.py`, `test_correction_runtime.py`, `-n 2` | 430 passed, 1 failed: the import-origin test, because my first invocation passed a backslash `pythonpath` that pytest mangled; rerun with forward slashes: 1 passed. Net 431 passed. | unit, mock_contract |
| Probes A-C (`probe_r2.py`, 1 worker) | A reproduces R2-1; B reproduces R2-2; C passes | unit (labelled doubles) |
| MR1: drop `native_mask` from the identity | killed (`test_replay_key_binds_every_support_fact`: `mask-changed`; failure reason confirmed by a rerun) | mutant |
| MR2: drop `region_guide` from the identity | **survived** (5 replay tests) | mutant |
| MR3: drop the API attestation forward | **survived** (108) | mutant |

### not_run

- Ruff, flake8 and mypy: not run (decision 111; no concrete suspicion).
- The author's 7 attempt-2 mutants and attempt 1's mutants: not run (targets unchanged since the author ran them).
- Hypothesis `explore` profile: not run (no parser or grammar changed in attempt 2).
- Positive durable relation registration, load and resolve; WP8 relation acceptance: not run (no fixture; WP8 fails closed by PM decision 2).
- Full suite, CI, GPU, live C07, network, Linux: not run (out of scope or prohibited).

### Handoff, four labels

- **Current status:** REVIEWING. Opus round 2 is FAIL on R2-1 (P2); R2-2 and R2-3 are P3.
- **What was already done:** the T1-T6 delta check above, probes A-C, mutants MR1-MR3, the delta suites, the unchanged diff fingerprint.
- **What the next agent must do:** the PM merges this with the Sol round-2 review. R2-1 needs the one-field digest fix plus a `none`-transport replay test. R2-2 and R2-3 are optional P3 fixes. This was review round 2 of 2, so the PM decides acceptance or a further attempt under decision 130.
- **What must not be repeated:** probes A-C (convert A into the tracked test instead), mutants MR1-MR3, the long-path or backslash `pythonpath` invocations, and any rebind of `wp8-final-d`.

## PM decision after review round 2 (2026-10-06, decision 130)

- **Reviews.** Sol round 2 (`.tmp/review-c07-sol-r2.md`) and Opus round 2 (above) both FAIL. T2, T4, T5 and T6 are fixed as classes, and T1 and T3 are partly fixed.
- **Why another attempt.** The remaining defects are a wrong authorization and a pixel-integrity replay. Under decision 130 those always block, so they cannot be accepted as fail-closed residuals.
- **Attempt 3 is narrow:** only the classes below, without reopening T2 and T4-T6. Both reviewers re-review only these lines.

| ID | Sev | Source | Required fix |
|---|---|---|---|
| U1 | P2 | Opus R2-1, plus surviving mutant MR2 | `support_identity_sha256` must bind every input that decides which pixels may change or be composited. That includes `diagnostic_support_mask_png` under `none` transport and the region guide. Sweep every composite, verification and transport mask input and record the result. Add tests for `none`-transport replay with a different SAM mask (it must miss and recompute), and for a changed region guide. |
| U2 | P2 | Sol R2-F1, Opus R2-2 | **Class: authorization objects trusted by type rather than by content.** `review_candidate` must revalidate the relation attestation's content at the transition: rebuild it through normal validation, or require all five fields to be strictly `True`. `model_copy` and `model_construct` objects with a false or missing field must refuse. Sweep the changed paths for other authorization or approval objects accepted by type alone (plural approvals, v4 decisions, operator decisions passed in-process) and fix or record each one. Add tests for the runtime and dispatcher paths with each of the five fields false and with a zero-field construct. |
| U3 | P3 | Opus R2-3, plus surviving mutant MR3 | Add a test proving that the jobs API and the runtime forward the attestation, so that dropping it at `correction_jobs_api.py:346` fails a test. |

Rules: no commits. Run the delta tests plus the new tests, with at most 2 workers. Run ruff, flake8 and mypy on the changed files. Run about 4 mutants, covering U1-U3 and including MR2 and MR3. Append "Implementation attempt 3".

## Implementation attempt 3 (Opus 5.5, 2026-10-06)

Host Claude Code, `opus-implementer-high` (`claude-opus-5-5`, effort high), tier 3, high-risk. Narrow scope: U1-U3 from "PM decision after review round 2". T2 and T4-T6 were not touched. Worktree `.tmp/worktrees/r3-c07-20261005`, HEAD `b0bfe4b`, uncommitted.

### Configuration impact

None. No setting, profile, path, device, budget or default changes. The attempt adds one protocol-bound reason code (`relation_candidate_attestation_invalid`) and widens the content of the protocol-bound replay digest. No profile config hash changes.

### Fix per finding

| ID | Fix (class) | Files | Regression tests |
|---|---|---|---|
| U1 | **Replay identity binds every input that decides which pixels may change or be composited.** `_support_identity_sha256` now also digests: `diagnostic_support_mask_png` (the composite and verifier support on every transport, and the only support on `none`); the actual bytes of the native mask and region guide (`data_sha256` beside the descriptor digest); the request canvas and preservation mode; and the job's requested preservation mode and strategy. | `correction_pipeline.py` | `test_replay_misses_when_the_reviewed_sam_support_changes[none, visual_hint, native_mask]` (Opus probe A as a tracked test: the same condition HITs; a narrower SAM mask is INVALIDATED with a new editor call, and pixel (4,4) keeps the source); `test_replay_key_binds_every_support_fact` with new rows (diagnostic mask, native-mask bytes, region guide added, changed or with other edit IDs, preservation mode, requested mode) |
| U2 | **Authority objects are revalidated by content, never trusted by type.** `review_candidate` rebuilds the attestation with `model_validate_json(model_dump_json())` (strict) through `_revalidated_attestation`. It refuses with `relation_candidate_attestation_invalid` when the rebuild fails, the rebuilt object differs from the original, or any field is not `is True`, and then uses only the rebuilt copy. All refusals happen before any store change. Sweep fix: `SupportAssemblyEvidence.__post_init__` revalidates each `RelationEnvelopeApproval` and `PluralCandidateApproval` the same way (`_content_revalidates`) and now requires the exact type. This covers in-process operator decisions (`HumanPlanReview.support_evidence`) and authorizations, because both build this evidence. | `candidate_coordinator.py`, `support_assembly.py` | `test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher` (each of the 5 fields false via `model_copy`, zero-field `model_construct`, truthy-int construct, four-field construct; runtime and dispatcher; job unchanged); `test_approvals_are_revalidated_by_content_not_type` (relation: native review false, unqueried false, motion and decision tokens, tuple as list, empty construct; plural: truthy-int `approve_envelope`, duplicate IDs, tuple as list, partial construct; valid copies kept) |
| U3 | **The forward is tested end to end.** | test only | `test_jobs_api_forwards_the_relation_attestation`: an in-memory ASGI app over the real dispatcher and runtime. Missing, false-field and empty attestations each get 422 with the job unchanged; a valid one gets 200 `completed`. The dispatcher test also accepts through the dispatcher. |

### Sibling sweep (decision 130)

- **U1, every pixel-deciding input of composite, verification and transport:**
  - Composite `_composite_precall`: diagnostic mask (now bound), native mask equality (bound, bytes now too), canvas (bound), strategy and `max_image_pixels` (strategy name bound; limits in the config hash).
  - Technical verifier: the diagnostic mask on `none`/`visual_hint`/Gemini routes (bound).
  - Transport: native mask and region guide (descriptor, bytes, region and edit IDs, all bound); `selected_mask_transport` and regions (bound).
  - Result gate: requirements and preservation goals (derived from the plan, `plan_sha256` bound), requested preservation mode (now bound).
  - Dilated or downscaled sent masks are derived from the bound mask plus the bound config.
  - Relation and plural records are bound by their envelope digests.
  - `accepted_candidates` reaches the pixels only through the diagnostic mask, which is now bound.
  - Not bound by this digest: reference images (they steer content inside the support, not which pixels may change; whether replay should bind them is outside U1 and is recorded as residual 6) and the deadline (not a pixel input).
- **U2, objects accepted by type in the changed paths:**
  - `RelationCandidateAttestation` at the coordinator: fixed.
  - `RelationEnvelopeApproval` and `PluralCandidateApproval` in `SupportAssemblyEvidence`: fixed.
  - Operator v4 decisions: decoded from bytes through strict `OperatorReviewDecisionFile`, then built into `HumanPlanReview`, whose relation and plural approvals now revalidate inside `SupportAssemblyEvidence`. Covered.
  - `ReviewedExecutionAuthorization`: loaded and imported only by strict decode; the in-process `register` path builds `SupportAssemblyEvidence`. Covered.
  - `CandidateApproval` and `ReferenceImageEvidence`: frozen dataclasses with `__post_init__` validation; a bypass needs `object.__setattr__`, and they are outside this task's changed lines. Recorded, not changed.
  - `ReferenceBinding` (pydantic, reference path): not on the C07 changed path. Recorded as a residual for a separate sweep.

### Checks

| Check | Command (worktree, canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP and Hypothesis storage under `.tmp/c07-a3`, `-o pythonpath=<wt>/src`, `--no-cov -p no:cacheprovider -n 2`) | Result |
|---|---|---|
| Relation suite (includes import origin) | `pytest tests/unit/test_relation_envelope.py` | 114 passed |
| Delta set (21 files) | relation_envelope, candidate_coordinator, correction_pipeline, correction_pipeline_validation, composite_pipeline, composite_transforms, gemini_correction_route, correction_jobs_api, correction_runtime, support_preview, support_preview_operator, support_preview_attempt2, support_preview_attempt2_operator, support_preview_wp8, plural_decision_codec, reviewed_authorization_bindings, reviewed_authorizations, support_assembly, reviewed_fork, correction_review_operator, evaluation_replay | 969 passed |
| Ruff check and format | 4 changed files | pass (format applied once to the test file) |
| Flake8 | 4 changed files | pass |
| Mypy (strict, project config) | 3 changed `src` files | Success, no issues |
| Targeted mutants (5) | `.tmp/c07-a3/mutants.py`: copied tree from a `git stash create` archive plus the untracked test; exact single match per mutant; focused `-k`; `-n 2`; baseline 30 passed | 5/5 killed: MR2 region guide dropped from the identity; MU1 diagnostic support dropped; MR3 dispatcher drops the attestation forward; MU2 coordinator trusts the attestation type again; MU3 approval equality check removed (first survived; killed after adding the "tuple as list" rows) |

### Configuration audit (attempt 3 rows; earlier rows stand)

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Replay support identity content | `PipelineReplayKey.support_identity_sha256` (domain unchanged, `correction-replay-support-identity-v1\0`) | required `Sha256Digest` | n/a | `test_replay_key_binds_every_support_fact`, `test_replay_misses_when_the_reviewed_sam_support_changes`; MR2, MU1 | protocol-bound |
| Attestation revalidation | `review_candidate(relation_attestation=...)`, API `relation_attestation` | strict JSON rebuild, equality, every field `is True` | request-owned | `test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher`, `test_jobs_api_forwards_the_relation_attestation`; MU2, MR3 | protocol-bound |
| Approval revalidation | `SupportAssemblyEvidence.relation_envelopes`, `.plural_candidates` | exact type plus strict JSON rebuild and equality | n/a | `test_approvals_are_revalidated_by_content_not_type`; MU3 | safety-bound (decision 148 authority) |
| Reason code | `relation_candidate_attestation_invalid` | exact | n/a | tests above | protocol-bound |

No new configurable value, default or unclassified literal.

### not_run

- Full suite, CI (Windows and Ubuntu), GPU, live C07, Linux and network: not_run (worktree rule; out of scope).
- Hypothesis `explore` profile: not_run (no parser or grammar changed).
- Attempt 1 and 2 mutants: not replayed (targets unchanged, except attempt 2's M2 support identity, now covered by MR2 and MU1).
- Reviewer probes A (Opus) and the Sol R2-F1 reproduction: superseded by the tracked tests above; not rerun.
- Positive durable relation registration and WP8 relation acceptance: still not_run (unchanged residuals).

### Residuals and PM decisions pending user review

1. The attempt 2 residuals and the four PM decisions stand unchanged.
2. `ReferenceBinding`, `CandidateApproval` and `ReferenceImageEvidence` are outside the C07 changed path. Content revalidation for them is recommended as a separate sweep task.
3. The API maps the new refusal to the existing generic `422 candidate_review_invalid` (existing pattern; Opus non-blocking note).
4. Docs at acceptance also need the `relation_candidate_attestation_invalid` code and the broadened replay identity.
5. Stale hash scopes: `candidate_coordinator`, `support_assembly` and `correction_pipeline` changed again; the attempt 1 stale-scope list stands.
6. Replay does not bind reference image bytes (pre-existing key design; content, not support). Reachability equals T1 (no production caller passes `replay=`). Suggested for the PM's replay-key follow-up, not changed here.

### Handoff — four labels

- **Current status:** attempt 3 complete (HEAD `b0bfe4b`, uncommitted, plus untracked `tests/unit/test_relation_envelope.py`). CPU checks pass; 5/5 mutants killed. Ready for the delta re-review of U1-U3 only.
- **What was already done:** U1 identity widening; U2 content revalidation at the coordinator and in support evidence; U3 end-to-end forward tests; delta tests, lint, mypy and mutants.
- **What the next agent must do:** re-review only the U1-U3 lines and tests. The PM decides acceptance under decision 130, updates the docs once at acceptance, and may open the residual 2 sweep task.
- **What must not be repeated:** probes A-C and the Sol R2-F1 reproduction (now tracked tests), mutants MR2, MR3, MU1-MU3, and the U1 input sweep above.

## Opus review round 3 (implementation attempt 3)

Fresh Opus 5.5 reviewer (`claude-opus-5-5`). This is a delta re-review of U1-U3 only, under decisions 112, 120 and 130. It is an agent review under user delegation, not a human review. Date: 2026-10-06. No source, test, contract or config file was edited; only this section was appended. A Sol reviewer reviews the same bytes in parallel.

**Inputs (measured before this section was appended, and again after all probes and mutants, unchanged):**
- Branch `r3-c07-20261005`, HEAD `b0bfe4b818fb4b5bc732b185b92a97e2f8e6ed72`, uncommitted.
- `git diff HEAD --output=<file>`: SHA-256 `9ae2552f2d1581ecad62fcc4d3ed4c42db6529adf80f31bb73720bc26172ce1a` (199481 bytes; this differs from the earlier reviewers' digests because the bytes changed in attempt 3 and the capture method differs).
- Untracked `tests/unit/test_relation_envelope.py`: SHA-256 `7086b12d968885d85e9fc4efd51a3e61ac13b31496a9974145de11e2298f49da`.

### Verdict

**READY.** U1, U2 and U3 are fixed as classes, and the changed lines add no regression. I found no P0-P2 issue. There are two P3 findings, R3-1 and R3-2, and neither blocks. None of the implementer's recorded residuals is a P0-P2 defect that can be reached today.

### Fix verification

| ID | Status | Evidence |
|---|---|---|
| U1 | **Fixed.** `_support_identity_sha256` (`correction_pipeline.py:1617-1661`) now binds these inputs: `diagnostic_support_mask_png`; the native-mask and region-guide bytes and descriptors, with their region and edit IDs; the regions; the transport; the canvas; the request and job preservation modes; the strategy; and the relation and plural records. I traced every pixel-permission input. `_composite_precall` (`:1130-1171`) reads the diagnostic mask, the native-mask equality, the canvas and source bytes (`source_sha256`, checked at `:1474`), and `max_image_pixels` (in the config hash). The verifier's support (`correction_composition.py:154-160`) is the sent mask, the native mask or the diagnostic mask. Its `protected_mask_png` is never set in `src/`, and its route choice (`verify_with_diagnostic_support`) is bound through `capability_id`. `_build_composite` derives the sent mask from the bound mask plus the config. Nothing that decides pixel permission is left out of the digest. | `test_replay_misses_when_the_reviewed_sam_support_changes[none, visual_hint, native_mask]` passes: `none` now misses and keeps the source at (4,4). The new rows in `test_replay_key_binds_every_support_fact` pass. A canvas-only change moves the digest (probe), but no test covers it (R3-2). |
| U2 coordinator | **Fixed.** `review_candidate` (`candidate_coordinator.py:747-750`) calls `_revalidated_attestation` before any store read or write, then reassigns, so only the rebuilt copy is used. That function requires the exact class, does a strict JSON rebuild, checks equality and requires every field `is True`. I also probed two forged objects. An instance-level `model_dump_json` override that returns a valid document over false fields is refused by the equality check. A subclass is refused. An extra kwarg in `model_construct` with all five fields `True` is dropped and stays harmless. | `test_unvalidated_attestation_never_accepts_through_runtime_or_dispatcher` passes for every field false, an empty construct, truthy ints and four fields, on both the runtime and the dispatcher, and the job is unchanged after each case. |
| U2 evidence | **Fixed for the stated class:** `model_copy` and `model_construct` objects, and wrong containers. `SupportAssemblyEvidence.__post_init__` (`support_assembly.py:186-206`) requires the exact class plus `_content_revalidates` for relation and plural approvals. One weakness remains: the evidence stores the caller's objects, not the rebuilt copies (R3-1, P3). | `test_approvals_are_revalidated_by_content_not_type` passes. Reviewer mutant M3 (plural revalidation dropped) is killed. |
| U2 legitimate callers | **No regression.** In `src/`, approvals reach the evidence from three places: strict wire decode (`reviewed_authorizations.py:1538-1563`), the operator rebuild (`correction_review_operator.py:525-552`, `:2262`), and `dataclasses.replace`. All three give exact-class, validated instances. None of the approval validators needs a context or a `before` normalizer, so the JSON rebuild is idempotent for valid data. There are no subclasses of `PluralCandidateApproval` or `RelationEnvelopeApproval` in `src/`, so moving from `isinstance` to the exact type breaks no caller. `CandidateReviewFile` and WP8 never send an attestation, which keeps their earlier meaning for plain candidates. | The 387-test delta run passed. It covered relation, plural codec, authorization bindings, the support-preview operator, the support-preview WP8 suite and reviewed authorizations. |
| U3 | **Fixed.** Dropping the forward at any of the three layers fails a test. API layer (`correction_jobs_api.py:890`): killed by reviewer mutant M2, because the valid POST gets 422 instead of 200. Dispatcher (`:346`): the author's MR3. Runtime (`correction_runtime.py:1282`): reasoned, because a dropped forward would turn a forged attestation into `relation_candidate_attestation_required` rather than the `..._invalid` the test matches, and the valid dispatcher accept would fail. | `test_jobs_api_forwards_the_relation_attestation` passes |

### Findings

#### R3-1, P3: support evidence keeps the caller's approval objects, not the rebuilt copies (reproduced, non-blocking)

- **Bug class:** authority trusted beyond its validated content. The coordinator closes this by using only the rebuilt copy, but `SupportAssemblyEvidence` only compares.
- **Where:** `support_assembly.py:146-157` (`_content_revalidates` returns a bool) and `:191-206`, which keep `self.relation_envelopes` and the plural values as the caller supplied them.
- **Steps:**
  1. In a scratch probe, run `approval.model_copy(update={"decision": S("decline")})`, where `S` is a labelled adversarial `str` subclass whose `__eq__` is always true.
  2. Run `replace(evidence, relation_envelopes=(forged,))`, then `assemble(...)` with the `base_case()` fixtures.
- **Observed:** the evidence is accepted, because rebuilt `"decline"` compares equal to `S`. Assembly returns `ready` with one relation envelope. A validated `"decline"` gives `needs_review relation_envelope_declined`.
- **Expected:** the stored approval is the rebuilt copy, so a declined certificate never grants support.
- **Impact:** this needs deliberately hostile in-process code. Such code could also bypass any `__post_init__` with `object.__setattr__` on the frozen dataclass. No production path builds such objects, so it is outside the realistic threat model and does not block.
- **Minimal fix:** have `_content_revalidates` return the rebuilt model, or `None` on failure, and store the rebuilt tuple and mapping through `object.__setattr__`, as the coordinator does.

#### R3-2, P3: no test covers the canvas row of the replay identity (mutant survived, non-blocking)

- **Bug class:** test adequacy of the U1 digest fields.
- **Where:** `correction_pipeline.py:1657`, and the variant table in `test_replay_key_binds_every_support_fact` (`tests/unit/test_relation_envelope.py:1951-1972`).
- **Steps:** I applied reviewer mutant M1, which deletes the `"canvas"` entry, to a copied `src/`, then ran `pytest tests/unit/test_relation_envelope.py -k replay` (6 tests).
- **Observed:** all 6 pass, so the mutant survives. **Expected:** one failing row.
- **Impact:** none today. The code binds the canvas (my probe shows a canvas-only change moves the digest), and on composite routes `_composite_precall` refuses every canvas that differs from the source size. This is a regression guard only.
- **Minimal fix:** add a `"canvas-changed"` variant, for example `with_request(canvas=<explicit_size canvas>)`.

### Residual judgement (implementer residuals 2 and 6)

- **`CandidateApproval` and `ReferenceImageEvidence`:** these are frozen slots dataclasses whose `__post_init__` runs on every normal construction and on `dataclasses.replace`. Pydantic has `model_construct` and `model_copy` as sanctioned ways to skip validation; these dataclasses have no equivalent. A bypass needs `object.__new__` plus `object.__setattr__`, and no caller in `src/` does that. **Not reachable; not P0-P2.**
- **`ReferenceBinding`:** this is a pydantic model and has no content revalidation inside `SupportAssemblyEvidence`. In `src/` it comes only from strict authorization decode, and the operator rebuild passes `reference_bindings=()`. No `model_copy` or `model_construct` of `ReferenceBinding` exists in `src/`; the `composite_transport.py:256` copy is an `EditorReferenceBinding` image swap on the sent request. **Not reachable; not P0-P2.** A separate sweep task is reasonable.
- **Reference bytes not in the replay key:** the only `CorrectionPipeline.run(..., replay=...)` users are tests. The `r1_cli_manifests.py:369` `replay=` is a visual-verifier replay. References steer content inside the bound support, not which pixels may change. **Not reachable today; not P0-P2.** It belongs in a replay-key follow-up before any production replay caller exists.

### Non-blocking notes

- `_revalidated_attestation` runs before the ETag and job lookup. An invalid attestation on a stale ETag therefore reports `..._invalid` rather than a conflict. Both are refusals, and the store does not change.
- The diagnostic-mask digest depends on deterministic PNG bytes. A replay record made with a different Pillow build would miss and recompute. That fails safe, at the cost of one editor call.

### Coverage

| Dimension | How checked | Result |
|---|---|---|
| U1 completeness | Read the digest, `_composite_precall`, `_build_composite`, the verifier support selection, `protected_mask_png` writers, the route verifier binding and the source check; ran the canvas probe and M1 | Fixed; R3-2 (P3) |
| U1 regression (legitimate HIT) | `test_replay_misses...` asserts a same-condition HIT with one editor call on all three transports | Pass |
| U2 coordinator | Read the gate order (refusal before the store); serializer-override, subclass and extra-kwarg probes; tracked runtime and dispatcher tests | Fixed |
| U2 evidence | Read `_content_revalidates` and `__post_init__`; M3; adversarial-equality probe | Fixed for the class; R3-1 (P3) |
| U2 legitimate callers (plural, operator, authorizations, WP8, stored decisions) | Traced every `SupportAssemblyEvidence(` and approval source in `src/`; checked validator idempotence and subclasses; ran the 387-test delta | No regression |
| U3 forwarding | M2 (API layer), author MR3 (dispatcher), runtime reasoned | Fixed |
| Residuals 2 and 6 | Searched `src/` for `model_construct` and `model_copy`, `replay=` and evidence constructors | Not reachable P0-P2 |
| Configuration audit (attempt 3 rows) | Read the four rows; no new setting, default or profile change; the reason code and digest content are protocol-bound and the approval revalidation is safety-bound, as recorded | Pass |
| Secrets, lifecycle, platform | No `.secrets` access; the tracked tests close their runtime and dispatcher in `finally`; probes started no server; no OS-specific code in the delta | Pass |

### Tests and mutants

All commands ran from the worktree with the canonical `.venv`, `PYTHONPATH=<wt>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP and Hypothesis storage under `.tmp/review-c07-opus-r3`, `-o pythonpath=<wt>/src` with forward slashes, `--no-cov -p no:cacheprovider`, and a basetemp under the worktree `.tmp/`. The import origin was asserted: the worktree `src`, the canonical `.venv`, and Pydantic 2.13.5.

| Run | Result | Class |
|---|---|---|
| `test_relation_envelope.py`, `test_plural_decision_codec.py`, `test_reviewed_authorization_bindings.py`, `test_support_preview_operator.py`, `test_support_preview_wp8.py`, `test_reviewed_authorizations.py`, run with `-n 2` | 387 passed | unit, mock_contract |
| Reviewer probes (`probe_r3.py`, 1 worker, 7 cases) | 7 passed: the serializer override, subclass and extra kwarg are refused or harmless; the evidence keeps original objects; the adversarial equality reaches `ready` (R3-1); a canvas change moves the digest | unit (labelled doubles) |
| M1: drop `"canvas"` from the identity (`-k replay`) | **survived** (6 passed; copied baseline 6 passed) | mutant |
| M2: drop the API forward at `correction_jobs_api.py:890` (`-k forwards_the_relation_attestation`) | killed (baseline 1 passed) | mutant |
| M3: drop plural `_content_revalidates` (`-k revalidated_by_content`) | killed (baseline 1 passed) | mutant |

Each mutant ran on its own copied `src/` tree, with one exact match, the import origin of the copy asserted, and its focused tests only.

### not_run

- Ruff, flake8 and mypy were not rerun (decision 111; no concrete suspicion).
- The author's mutants MR2, MR3 and MU1-MU3 were not replayed. Their targets are unchanged since the author ran them, and M2 and M3 sample the same area.
- The rest of the author's 21-file, 969-test delta set was not run. Only the U2 caller suites were rerun.
- The Hypothesis `explore` profile was not run, because no parser or grammar changed.
- Not run: positive durable relation registration, WP8 relation acceptance, the full suite, CI, GPU, live C07, network and Linux. These are out of scope or prohibited.

### Cleanup

I deleted my scratch with a project Python helper that refuses links and reparse points: `.tmp/review-c07-opus-r3` and a diff capture file under `.tmp/worktrees/`. That removed 1650 files and 328 directories, 29,429,290 bytes (about 28.1 MiB). No links were present, and nothing is left from this review except this section.

### Handoff, four labels

- **Current status:** REVIEWING. Opus round 3 is READY: U1-U3 are fixed, with no P0-P2. R3-1 and R3-2 are P3.
- **What was already done:** the U1-U3 delta check, the caller trace for U2 regressions, a 387-test delta run, 7 probes, mutants M1-M3, the residual reachability judgement and an unchanged diff fingerprint.
- **What the next agent must do:** the PM merges this review with the parallel Sol review and decides acceptance. R3-1 (store the rebuilt approvals) and R3-2 (add a canvas row) are optional P3 code fixes, and each would get one fresh reviewer. Docs go in once, at acceptance, per residual 4. The residual-2 sweep and the reference-bytes replay follow-up can be separate tasks.
- **What must not be repeated:** probes 1-7 and mutants M1-M3 of this review, the U1 input trace above, and any rebind of `wp8-final-d`.

## PM decision after attempt 3 reviews (2026-10-06)

**Reviews.**
- Opus round 3: READY, with two P3 findings (R3-1 and R3-2).
- Sol round 3 (`.tmp/review-c07-sol-r3.md`): FAIL on R3-F1, rated P2.

R3-F1 and Opus R3-1 are the same finding: `SupportAssemblyEvidence` revalidates the approvals but keeps the caller's objects rather than the rebuilt copies.

**PM severity: P3 hardening.** Exploiting it needs hostile in-process code. That code must either write into the `__dict__` of a frozen Pydantic object or pass a hostile `str` subclass. No network, CLI or stored-decision path can reach it. U1 and U3 pass both reviews.

**Attempt 4: minimal.**
- **V1:** `SupportAssemblyEvidence` stores the rebuilt, validated copies and uses only those. Sweep the same pattern wherever attempt 3 added revalidation, and record what you checked. Tests: after-construction mutation of the caller's object and the hostile `str` subclass must not change the result.
- **V2:** add the canvas-changed row to the replay-digest test, which kills Opus mutant M1.

**Review.** One fresh Sol 6.1 reviewer, delta only (a P3 code fix, cross-family). If that review is READY, the PM accepts C07 for the R3 batch.

**Rules.** No commits. Run only the delta tests, with at most 2 workers. Run ruff, flake8 and mypy on the changed files. Run 2 mutants. Append "Implementation attempt 4".

## Implementation attempt 4 (Opus 5.5, 2026-10-06)

Host Claude Code, `opus-implementer-high` (`claude-opus-5-5`, effort high), tier 3, high-risk. Minimal P3 hardening: V1 and V2 from "PM decision after attempt 3 reviews". Nothing else was changed. Worktree `.tmp/worktrees/r3-c07-20261005`, HEAD `b0bfe4b`, uncommitted.

### Configuration impact

None. No setting, profile, path, device, budget, default or reason code changes. V1 changes which object the frozen evidence stores (a safety invariant); V2 is test only.

### Fix per finding

| ID | Fix (class) | Files | Regression tests |
|---|---|---|---|
| V1 (Sol R3-F1, Opus R3-1) | **Evidence owns its authority.** `_content_revalidates` is replaced by `_owned_approval(item, kind, message)`, which does the exact-type check, the strict JSON rebuild and the equality check, and returns the rebuilt copy. `SupportAssemblyEvidence.__post_init__` stores only those copies: `relation_envelopes` is reassigned to the rebuilt tuple, and `plural_candidates` is re-keyed by the owned `region_id` of each rebuilt approval. A key must be exactly `str` and equal to that `region_id`, and duplicates are refused. Every assembly and authorization read goes through these fields, so the caller's objects are never consulted after construction. | `support_assembly.py` | `test_relation_evidence_owns_its_validated_approval` (the stored copy is not the caller's object; mutating the caller's declined approval to `approve` through `__dict__` after construction still gives `NEEDS_REVIEW relation_envelope_declined` with no relation envelope; clearing a confirmation on the caller's approved object leaves the stored one `True`); `test_hostile_str_subclass_cannot_change_relation_or_plural_authority` (an always-equal `str` subclass as `decision` is stored as a plain `str` and declines; as a plural key it is refused; as a plural `region_id` it is replaced by a plain `str` copy); `test_plural_evidence_owns_its_validated_decline` (Sol's plural reproduction: `approve_envelope` set to 1 after construction still gives `interaction_envelope_not_approved` with no support envelope) |
| V2 (Opus R3-2) | **The canvas is a tested part of the replay identity.** | test only | `test_replay_key_binds_every_support_fact` gains a `canvas-changed` row (`CanvasMode.EXPLICIT_SIZE` at the source size); Opus mutant M1 is now killed |

### Sibling sweep (decision 130: revalidated but not owned)

- Attempt 3 added content revalidation in exactly two places:
  - `candidate_coordinator._revalidated_attestation`: it already returns the rebuilt attestation, and `review_candidate` reassigns `relation_attestation` to it before any use. Already owned, no change.
  - `SupportAssemblyEvidence.__post_init__` (relation and plural approvals): fixed by V1.
- Read sites checked, and all go through the owned fields: `support_assembly.py` (relation assembly, plural assembly, the preview binding check and the relation-record build) and `reviewed_authorizations.py` (the relation-envelope checks at registration and export).
- Out of the threat model: code that already holds the evidence and writes into the owned copies through `__dict__`. That is equivalent to `object.__setattr__` on the frozen dataclass itself, and no network, CLI or stored-decision path can reach it.
- Pre-existing and outside the C07 changed path: `CandidateApproval`, the `accepted_candidates` keys and `ReferenceBinding`. These are covered by attempt 3 residual 2 (separate sweep task).

### Checks

| Check | Command (worktree, canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP and Hypothesis storage under `.tmp/c07-a4`, `-o pythonpath=<wt>/src`, `--no-cov -p no:cacheprovider -n 2`) | Result |
|---|---|---|
| Relation suite (includes import origin) | `pytest tests/unit/test_relation_envelope.py` | 117 passed |
| Delta set (12 files) | support_assembly, support_preview, support_preview_attempt2, support_preview_attempt2_operator, support_preview_operator, support_preview_wp8, plural_decision_codec, reviewed_authorizations, reviewed_authorization_bindings, correction_review_operator, reviewed_fork, composite_pipeline | 464 passed |
| Ruff check and format | `support_assembly.py`, `test_relation_envelope.py` | pass (format applied once to the test file) |
| Flake8 | the same 2 files | pass |
| Mypy (strict, project config) | `support_assembly.py` | Success, no issues (the PEP 695 constrained generic is accepted) |
| Targeted mutants (2 plus 1 replay) | `.tmp/c07-a4/mutants.py`: copied tree from a `git stash create` archive plus the untracked test; exact single match; focused `-k` (5 tests); `-n 2` | 3/3 killed: A `_owned_approval` returns the caller's object (3 failed); B plural stores the caller's key and value (2 failed); M1 (Opus R3-2 replay, target test changed) drops `"canvas"` from the support identity (1 failed) |

### Configuration audit (attempt 4 row; earlier rows stand)

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Approval ownership | `SupportAssemblyEvidence.relation_envelopes`, `.plural_candidates` | exact type, strict JSON rebuild and equality; only the rebuilt copies are stored; plural keys exactly `str`, re-keyed by the owned `region_id` | n/a | the three V1 tests above; mutants A and B | safety-bound (decision 148 authority) |

No new configurable value, default or unclassified literal.

### not_run

- Full suite, CI (Windows and Ubuntu), GPU, live C07, Linux and network: not_run (worktree rule; out of scope).
- Hypothesis `explore` profile: not_run (no parser or grammar changed).
- Attempt 1-3 mutants: not replayed (targets unchanged, except MU3, whose target `_content_revalidates` was replaced; its equality check is kept in `_owned_approval` and is still covered by `test_approvals_are_revalidated_by_content_not_type`, while mutant A covers the new return path).
- Delta files untouched by attempt 4 (coordinator, pipeline, runtime, jobs API, Gemini route, evaluation replay): not rerun; their bytes did not change since attempt 3, except the replay-digest test row, which runs in the relation suite.
- The Sol R3-F1 reproductions: superseded by the tracked V1 tests; not rerun.

### Residuals and PM decisions pending user review

1. The attempt 2 and attempt 3 residuals and PM decisions stand unchanged.
2. No new residual. Docs at acceptance should mention that the evidence stores its own revalidated approval copies.

### Handoff — four labels

- **Current status:** attempt 4 complete (HEAD `b0bfe4b`, uncommitted, plus untracked `tests/unit/test_relation_envelope.py`). CPU checks pass; 3/3 mutants killed. Ready for the delta-only Sol 6.1 review of V1 and V2.
- **What was already done:** V1 owned approval copies, with plural re-keying and a plain-`str` key check; V2 canvas row; the sweep above; delta tests, lint, mypy and mutants.
- **What the next agent must do:** review only the V1 and V2 lines and tests. If READY, the PM accepts C07 for the R3 batch and updates the docs once.
- **What must not be repeated:** the Sol R3-F1 reproductions (now tracked tests), mutants A, B and M1, and the revalidation-site sweep above.

## PM acceptance (2026-10-06)

- **Decision.** Accepted for the R3 batch (decision 146). The branch merges into `main` only after the R2 push and a green CI run.
- **Final review evidence.**
  - Sol round 4: READY (`.tmp/review-c07-sol-r4.md`). V1 and V2 verified, no new findings, both mutants killed.
  - Opus round 3: READY.
  - Earlier findings T1-T6, U1-U3 and V1-V2 are all fixed. Attempts used: 4 (Opus tier 3).
- **Accepted residuals:**
  - WP8 cannot accept relation candidates without the five attestations, so it fails closed.
  - `CandidateApproval`, `ReferenceImageEvidence` and `ReferenceBinding` revalidation is left for a separate sweep.
  - Reference bytes are not in the replay key, because no production caller passes `replay=`.
  - Attempt-1 residuals 1, 2 and 5-8.
  - The PM decisions recorded in `tasks/STATUS.md` (pending user review).
- **Still to do at the R3 merge (PM):**
  - Update the docs once: N055 status and the index, `implementation-notes.md`, `tests/CPU_GPU_TEST_PLAN.md`, the operator docs for `correction-relation-envelope-proposal`, and the contract docs for operator review v4 and authorization v3.
  - Run the delta tests, including every importer of a changed module.
  - Requalify the stale hash scopes once after the R3 freeze.
