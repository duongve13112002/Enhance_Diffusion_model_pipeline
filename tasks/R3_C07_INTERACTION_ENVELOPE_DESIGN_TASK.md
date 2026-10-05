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
