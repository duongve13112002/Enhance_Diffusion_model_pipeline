> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 continuation: PM-controlled isolated-worktree delivery

> **2026-10-01 overrides (STATUS decisions 101-104):**
> - Claude is PM again.
> - Model routing, attempt ladders and review follow AGENTS.md section 13, not the Luna/Sol/Astra text below.
> - Up to 4 delegated agents may run at once on independent work.
> - GitHub Actions is available again, so the "Local gates while GitHub Actions is unavailable" section is historical. CI runs at batched milestone pushes and is read once per run.
> - The phase order and acceptance specifics below still apply.

## Status and authority

- Date: 2026-09-28. The user started this continuation after reviewing the plan. P1 is accepted after Sol Attempt 3 and fresh independent QA3; P2 local integration gates passed (5,055 tests, 28 skips, 87.64% coverage). Git delivery precedes the approved P3 Qwen work; GPU work remains gated by final source freeze.
- User-confirmed: Codex is the PM for this continuation; the PM understands the design, sets task boundaries, guides agents and integrates their work. Every delegated agent works in its own checkout. GitHub Actions quota is exhausted.
- Historical start baseline: `main` / locally recorded `origin/main` at `efc7026`, with uncommitted FLUX Attempt 2. P0 preserved it; P1 repaired and independently reviewed it; P2 delivered accepted commit `ec1e31c`. Planning/assignment documents are pushed through `58925cd`. Do not restore the old unreviewed diff or repeat the completed baseline task.
- Start from `HANDOFF_20260928_USER_REVIEW.md` and `R2_FLUX_PROMPT_BUDGET_TASK.md`, not historical V07 planner work. Existing product decisions remain binding unless the user explicitly changes them.
- The user has confirmed both continuation choices: include Qwen-Image pre-authorization token checks before combined qualification, and allow Codex PM to review an independently prepared WP10 packet after independent QA with truthful agent-review attribution. The older handoff pause is superseded by the explicit start command.

## Outcome and completion boundary

Deliver the remaining R2 runtime fixes, current qualification evidence, WP10 stage evidence, WP12-B3 cluster smoke, WP8 editor comparison and final independent audit. Report code acceptance, transport/concurrency qualification, visual quality and hardware certification separately. Do not close Sprint 5/6 or claim production release solely because R2 code or protocol tests pass. Corpus activation, retrieval quality, external live providers, Linux/H200 and physical multi-GPU retain their existing unfulfilled gates.

## PM decision ownership

The PM owns the dependency map, contracts, configuration inventory, user decisions, acceptance rubric, integration branch, release status and process/GPU schedule. Before assigning a task, the PM reads the relevant callers and failure evidence and supplies concrete behavior, allowed files, forbidden changes, test expectations and Configuration impact using `AGENT_TASK_TEMPLATE.md`.

Agents may choose internal implementation details within that brief. They must return a proposal to the PM before changing product semantics, model/runtime identity, schema, permission, thresholds, token/resource budgets, reference handling, dependency pins or scope. They must not start follow-up tasks, change another checkout, merge or push on their own. Unexpected findings include a reproduction, affected files and alternatives; the PM chooses the next action and records it.

Keep at most two useful delegated agents active: generally one implementer and one independent reviewer or read-only planning lane. Easy/medium bounded work uses GPT-6 Luna, normally medium effort; hard runtime work and adversarial QA use GPT-6 Sol, high effort. Preserve the recorded attempt ladder: the FLUX task has consumed Sol attempts 1 and 2; a NOT READY QA2 goes to Sol attempt 3, then the existing bounded Astra escalation. Do not reset its attempt count by creating another branch. The already approved final pipeline-level Astra audit remains after WP8.

## Worktree and environment protocol

1. PM inventories the current tracked diff, intended untracked code/documents and existing worktrees. The old `wp13-phase-a` checkout is historical; do not reuse or remove it until its owner/state is reconciled.
2. For initial FLUX QA2, prepare a new checkout at `efc7026` under `.tmp/worktrees/` and apply a manifest-bound copy of the intended tracked diff plus explicit new files. Verify file identities against the main checkout. Exclude `.secrets`, models, environments, caches, generated evidence and unrelated user changes. Do not create an unreviewed baseline commit merely to distribute work. The reviewer treats that copied diff as read-only.
3. Any prerequisite ignored fixture/tokenizer input needed by QA is enumerated separately. Use synthetic fixtures for portable tests; a missing real artifact is an explicit unrun test, never an implicit path back into another checkout. PM runs integration-only checks in the canonical checkout.
4. After baseline independent QA is READY and PM local checks pass, PM commits the reviewed FLUX slice with its stale-evidence limitation recorded. New implementation and review worktrees then start from the recorded accepted commit, each on a distinct local branch. No two agents share a checkout.
5. **User override, 2026-09-28:** worktrees reuse the canonical project's existing `.venv` read-only to avoid duplicate environments. Source remains isolated: set each command's working directory and `PYTHONPATH` to that worktree, set local temp/cache outputs, disable user packages and dependency bytecode writes, and assert application/module import origins before tests and copied-source probes. Do not rely on the canonical editable `.pth` to select source. Child processes must preserve the selected source origin. Agents may not install or mutate shared dependencies; PM coordinates any separately approved change. A genuinely incompatible task needs a separate environment only after explaining the conflict. Never copy/junction environments or use system Python packages. Do not duplicate GPU weights. Root-bound integration checks still run in the canonical checkout with explicit attribution.
6. Agents return changed paths, patch/commit identity, base SHA, tests actually run, Configuration audit and the four-part handoff. Independent QA reviews the exact candidate bytes in another checkout; a new fix invalidates the affected review.
7. PM accepts the reviewed branch, merges in dependency order, resolves conflicts by reading semantics, and runs the affected integrated checks. An unresolved conflict returns to its owner; no blanket ours/theirs resolution. Full-suite evidence names the integrated tree, not just the feature branch.
8. Only PM integrates and pushes to confirmed `origin/main`. Never force-push or include unrelated files. Keep worktrees until their commits, handoffs and tests are verified; cleanup is recoverable and owner-aware.

The canonical checkout is the single integration/GPU service host. Delegated agents author and review in their own worktrees. PM operates the integrated live stack there after merge, so large model storage and runtime evidence retain their validated project paths. Agents do not write the canonical tree to run live tests. This preserves isolated editing without duplicating the GPU stack or pretending separate worktrees provide separate GPUs.

## Ordered work packages

| Phase | Owner / agent | Concrete scope and output | Exit gate |
|---|---|---|---|
| P0 — baseline and briefs | PM direct | Manifest current diff, task/base ownership, worktree environment feasibility and latest decisions; freeze current QA input | No lost user changes; exact copied baseline and scope |
| P1 — FLUX QA2 | Fresh Sol / high, read-only worktree | Review Attempt 2 against every QA1 finding; probe A-to-B compilation parity, reference routes, registration/import refusal, edit bindings, mandatory preservation, token identity and stale inventory | READY with runnable evidence, or bounded repair using remaining ladder |
| P2 — baseline integration | PM direct | Reproduce required Windows/static checks in canonical tree; accept and commit only reviewed slice | Local checks green; GPU evidence explicitly stale; no CI-green claim |
| P3 — close remaining source changes before GPU | Sol / high implementation worktree; fresh Sol QA | Fix the user-approved Qwen-Image early exact-tokenizer check using a PM-approved task. Include required failure/override tests. In parallel, a bounded Luna planning worktree prepares B3/WP8 prerequisites and flags any source/profile changes that invalidate evidence | All approved runtime changes merged and QA accepted; exact hash-scope inventory rebuilt |
| P4 — qualification freeze and combined GPU run | PM canonical host; Sol reviews reports from own checkout | Freeze source/dependencies/profiles; regenerate affected base, service, HTTP and served evidence in dependency order; include a real compact FLUX correction prompt and current VLM concurrency | Every advertised route has current evidence and truthful capacity; all owned resources released |
| P5 — WP10 fresh reviewed job | Sol prepares packet tooling in worktree; PM runs integrated flow; designated independent reviewer | Fresh threshold-1 tags-mug job, current profile/evidence, plan+SAM packet, final prompt count; reviewer approval before one-shot dispatch; candidate and verifier stage from authentic stored output | Complete stage+concurrency manifest, or precise retained failure without reusing the authorization |
| P6 — WP12-B3 | Sol implementation worktree if needed; independent Sol QA; PM live operator | Independent HTTPS/key/TLS service smoke, dummy material only under owned `.tmp`, wrong-key/transport failure paths and cleanup | Bounded live topology evidence; external deployments remain unqualified if unavailable |
| P7 — WP8 comparison | PM freezes rubric/plan; fresh Sol reviews; PM operates integrated GPU; separate scorer | Existing 14 cases across SDXL, FLUX and Qwen, existing approved reference/no-reference variants, preservation and naturalness scoring, latency and cancellation-release evidence | Honest per-case results and route comparison; reviewed-plan and autonomous results separated |
| P8 — final audit and handoff | Approved Astra read-only audit; PM delivery | Resolve reproducible release blockers within the existing scope, requalify only genuinely invalidated evidence, then final Vietnamese report and Git delivery | Explicit remaining gates and PM decisions; no unmeasured production claim |

P3 is the last planned runtime-edit phase before the first combined qualification, but an actual later defect may require another scoped fix and affected rerun. Never suppress a defect merely to avoid invalidating evidence. Inspect queued B3, WP10 and WP8 work against the hash closures before freezing P4. Move known hash-affecting code changes earlier; do not run expensive GPU qualification while another worktree is about to merge changes to its scope.

## Acceptance specifics

- FLUX: keep the qualified ceiling at 512; the recorded 146-token job-f instruction is a CPU measurement. A true correction-length GPU call must verify the transport path. No truncation, dropped mandatory text or silently omitted references. The proposed 512-vs-1024 experiment is deferred unless explicitly selected later.
- Qwen-Image token preflight (user-approved): check actual route projection/template/tokenizer before review authorization, recheck the chosen route at registration/import and immediately before transport. Missing/mismatched identity and over-budget prompts fail clearly. PM must inspect current Qwen compilers and configuration before writing that runtime task; do not copy FLUX's numeric limit or assume its tokenizer protocol applies.
- Evidence: current inventory is 23 editor reports plus WP10; recalculate after P3 rather than assuming that number stays fixed. Base/service prerequisites precede HTTP/served reports; rebind whole YAML values from actual report bytes only. Never modify historical evidence.
- WP10: prepare all listeners and check VLM, SAM, selected editor and correction health before registration/dispatch. Check job expiry, current hashes and exact region-selection semantics. Terminal jobs and consumed authorizations remain historical.
- WP8: preserve approved reference cases and labelled no-reference counterparts. Qwen reference qualification remains outside the current WP8 approval; with-reference requests on unqualified routes report unsupported. Every generation remains bounded, and only one heavy model owns the 8 GB GPU at a time. Do not use the held-out planner set for further tuning.
- Quality: retain raw candidate, masks, final composite and their provenance. Pixel-exact outside-mask evidence describes the deterministic composite; visual success must still satisfy mandatory edits and naturalness. Retain known SDXL/FLUX weak edits in the comparison.

## P3 inspection checkpoint (not an implementation assignment yet)

PM inspected the actual Qwen path during P1. `qwen21_editor.py` already has a torch-free `_PinnedPromptTokenizer`, a reserved-control-token rejection and `prompt_position_budget`, including the system-token drop, condition-image geometry and RoPE frame accounting. `_check_prompt` runs at listener admission, which is too late to protect correction's single-use authorization. `QwenImageRouteSettings.max_prompt_tokens` and `condition_resolution` are explicit managed-backend settings; `OpenAIImagesEditConfig` currently carries only the FLUX token contract, not the matching Qwen counterpart. `CorrectionRequestAssets` supplies verified source bytes and destination reference bindings, so the early check must use real source/reference dimensions instead of FLUX's text-only placeholder.

The P3 brief must factor/reuse that existing exact CPU algorithm, bind the approved Qwen tokenizer and listener/runtime/template identity, and preserve reserved-token refusal. It must validate the projected transport text, route character cap, instruction-token ceiling and full condition/position budget at review, selected-route registration/import and predispatch. Use the same normalized geometry/reference projection as transport, including any supported source padding or reference resize; no byte-dropping estimate is acceptable. Do not import GPU runtimes into correction or infer external SGLang/vLLM behavior from the managed implementation. An external route needs its own matching contract and qualification evidence or remains unsupported. No numeric FLUX limit is copied into Qwen. Complete the field/profile/test inventory after P1/P2 acceptance and before delegating runtime edits.

## Local gates while GitHub Actions is unavailable

The user reconfirmed exhausted Actions quota. Do not repeatedly dispatch workflows, disable checks, remove coverage thresholds or replace CI with a fabricated pass.

- Run the repository workflow's exact local commands in the appropriate project environment: Ruff over `src tests scripts`, format check on the same paths, Flake8 on `src tests`, configured `mypy`, pytest with a unique local basetemp and explicit coverage threshold 85%, and dependency/rule/profile/evidence checks.
- Implementers run focused tests plus meaningful regression/mutation evidence. PM runs the full suite on the stable merged tree; repeat it when runtime/config changes justify it, not after every prose edit.
- Run frontend typecheck/lint/test/build and relevant Playwright checks if that surface changes; otherwise preserve the latest evidence and report the final breadth honestly.
- Windows local results are not Linux results. Ubuntu CI, Linux/H200, Docker builds and physical multi-GPU remain `not_run` unless an already available authorized target actually executes them. Do not install WSL or introduce another CI provider as a workaround.
- Reviewed code may be committed/pushed under the existing delivery authority with CI explicitly unavailable. Keep cross-platform release acceptance pending; a push does not make it READY TO RELEASE.

## Configuration impact of this planning task

None: this document changes orchestration status only, not runtime, model, endpoint, GPU, token, timeout, retry, provider or lifecycle settings. P0 created `.tmp/worktrees/flux-budget-qa2-20260928` at `efc7026` with 66 manifest-verified candidate files, enumerated tokenizer inputs and an isolated CPU environment. The manifest is `.tmp/pm-continuation/qa2-baseline.json`; this is a read-only QA snapshot, not a reviewed commit. Each subsequent runtime task must separately complete `AGENT_TASK_TEMPLATE.md` before editing, with every operational value mapped to its validator, profile and override/failure test. Each audit row uses exactly one allowed literal classification.

## Required handoff and user-visible reporting

Every assignment and completion preserves: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**. Include exact base/candidate commit, changed paths, tests and unrun tests, configuration audit, evidence invalidation and owned-process cleanup. PM updates `PROJECT_CONTEXT.md`, `STATUS.md`, research-note index and implementation notes after accepted milestones. User updates report the achieved result and next unresolved gate; agents' self-reported success is labelled until PM verifies it.

## Confirmed continuation choices

1. User confirmed: include Qwen-Image early token checks in this batch, before combined GPU qualification.
2. User confirmed: Codex PM may review the WP10 packet prepared by a different agent after independent QA and register through the existing operator path, truthfully labelled as agent-reviewed under user delegation. The PM must inspect the actual plan, images/masks, scope, rights and current evidence; a QA pass is not a substitute for that review. The packet author cannot approve its own packet. This supersedes the handoff's Claude-or-user-only reviewer restriction for this continuation.
3. User subsequently chose a shared project `.venv`, not additional package acquisition or duplicate per-worktree environments. This supersedes the original worktree-environment step; isolated source, import-origin assertions and per-worktree temp/cache remain mandatory. No external network permission was granted by this answer.

The previous handoff remains the historical evidence record. The choices above and execution start are user-confirmed. P0/P1 are complete; the independently reviewed FLUX repair is integrated and P2 local gates passed. Git delivery is a separate PM action recorded from actual Git output. No model inference or GPU/cloud call occurred in this continuation so far; later phases remain gated.
