> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Documentation condense (release 0.21 to 0.22), task record and rule-equivalence table

## Task brief

- **Task name:** docs-condense. **Role:** implementer (documentation only). **Host and model:** Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-medium`. **Branch and worktree:** `docs-condense-20261007` from main `450e2b3`, `.tmp/worktrees/docs-condense`.
- **Objective (user request 2026-10-07):** make the project documents and the PM memory much shorter in tokens while keeping every detail that still matters. Decision 163 records that the user accepts a cross-family equivalence review instead of reviewing the diff.
- **Scope:** `CLAUDE.md`, `AGENTS.md`, new `tasks/PM_POLICY.md`, new `tasks/DECISIONS_INDEX.md`, new `tasks/archive/`, live `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, one anchor link in `tasks/R2_P7_WP8_HARNESS_TASK.md`, one README row, and the PM memory outside Git. Nothing under `src/`, `tests/`, `configs/`, `contracts/`, `scripts/` or `.secrets/` was touched.
- **Research required before code:** None, with reason: documentation-only restructuring of project-owned text; no external API, library, model or algorithm is used.
- **Configuration impact:** None. No setting, schema, profile, literal or runtime path changed; the CI byte-equality check of AGENTS.md and CLAUDE.md and its two content asserts (`## Non-negotiable gates`, `**Configuration audit gate.**`) still hold (checked, see results).

## Completion report

### Work completed

- `CLAUDE.md` and `AGENTS.md` rewritten (byte-identical, release 0.22, updated 2026-10-07); PM-only dispatch rules (models table, tier ladder, review routing table, Gemini `agy`, Claude-scarce mode, advisory consultation, effort and skills) moved to `tasks/PM_POLICY.md`, with a digest and a mandatory pointer left in section 13.
- `tasks/DECISIONS_INDEX.md`: one row per numbered decision 1-163 (rows 1-104 extracted from the archive, rows 105-163 written), plus the displaced story details and a 0.21-to-0.22 section map.
- Archives in `tasks/archive/` (verbatim moves, a header note added after line 1, relative links not rewritten): `STATUS_THROUGH_R2.md`, `STATUS_R3_EARLY.md`, `PROJECT_CONTEXT_THROUGH_R2.md`, `IMPLEMENTATION_PLAN_THROUGH_R2.md`, `implementation-notes_THROUGH_R2.md`, `LESSONS_LEARNED_FULL.md`. Live files hold only current content with archive pointers; `STATUS.md` gained a "Current state" summary; `PROJECT_CONTEXT.md` was rewritten as a fresh snapshot (the old one stopped at 2026-10-04, so all of it is archive); `LESSONS_LEARNED.md` starts with a Rules digest.
- PM memory consolidated from 49 files to 11 (backup at `.tmp/memory-backup-20261007/`, not in Git), decision 163 added to the R3 decisions file.

### Size results (characters)

| File | Before | After (live) | Archived verbatim in |
|---|---|---|---|
| `CLAUDE.md` = `AGENTS.md` | 41,119 | 30,673 | (rules kept; PM dispatch part in `tasks/PM_POLICY.md`, 7,416) |
| `tasks/STATUS.md` | 636,767 (4,372 lines) | 26,776 (236 lines) | `STATUS_THROUGH_R2.md` (lines 1-3943), `STATUS_R3_EARLY.md` (3944-4163); live tail is original lines 4164-4372 |
| `tasks/PROJECT_CONTEXT.md` | 152,319 (875 lines) | 7,473 (48 lines) | `PROJECT_CONTEXT_THROUGH_R2.md` |
| `implementation-notes.md` | 515,971 | 2,567 | `implementation-notes_THROUGH_R2.md` |
| `tasks/IMPLEMENTATION_PLAN.md` | 271,821 | 4,398 | `IMPLEMENTATION_PLAN_THROUGH_R2.md` |
| `tasks/LESSONS_LEARNED.md` | 152,797 | 19,974 (digest) | `LESSONS_LEARNED_FULL.md` |
| `tasks/DECISIONS_INDEX.md` | new | 41,601 | n/a (not loaded by default) |
| PM memory folder | 94,309 (49 files, MEMORY.md 8,849) | 50,327 (11 files, MEMORY.md 1,517) | backup folder |

The CLAUDE.md target of about 20K characters was not reached: 30,673 is 25% below 41,119, and about 8K more would require moving section 13 review, bug-class and delivery rules out of the always-loaded file (see "Open questions").

### Result and evidence (all documentation checks; unit, mock and live tests `not_run` because no code changed)

- **Lost-line check** (script below; original = `git show 450e2b3:<path>`; a line counts as kept when its exact text occurs at least as often in archive plus live file): STATUS 4,373 original lines, 0 missing; PROJECT_CONTEXT 876, 0 missing; IMPLEMENTATION_PLAN 1,535, 0 missing; implementation-notes 2,954, 0 missing; LESSONS_LEARNED 1,321, 0 missing; result PASS. For STATUS, 204 of its lines are present only in the live file, the rest in the archives.
- **Byte equality:** `Get-FileHash CLAUDE.md` equals `Get-FileHash AGENTS.md` (SHA-256 `F9EEE0D4...` before the final two wording additions; recomputed equal after them). CI asserts `## Non-negotiable gates` and `**Configuration audit gate.**` are present: both present.
- **Link check** (`.tmp/linkcheck.py`, markdown links and anchors, 307 links in the changed files): 0 broken links caused by this change. 25 links in `tasks/R2_P7_WP8_HARNESS_TASK.md` to ignored `.tmp/wp8h/reports/` artefacts, plus the two links to this task file before it existed, are the only failures; the former are pre-existing (they pointed at untracked scratch). The one link into a moved section (`../implementation-notes.md#2026-10-03-r2-wp8-harness`) now points to `archive/implementation-notes_THROUGH_R2.md#2026-10-03-r2-wp8-harness` and its anchor resolves. `git grep` found no other anchor link into moved sections outside `tasks/archive/`.
- Not run: `ruff`, `flake8`, `mypy` and `pytest` (no Python files changed), CI, GPU, Linux.

Lost-line check script (kept here so the result is reproducible; run from the repository root with the project `.venv` interpreter):

```python
import io, subprocess, collections
BASE = "450e2b3"
CASES = [
    ("tasks/STATUS.md", ["tasks/archive/STATUS_THROUGH_R2.md", "tasks/archive/STATUS_R3_EARLY.md"], "tasks/STATUS.md"),
    ("tasks/PROJECT_CONTEXT.md", ["tasks/archive/PROJECT_CONTEXT_THROUGH_R2.md"], "tasks/PROJECT_CONTEXT.md"),
    ("tasks/IMPLEMENTATION_PLAN.md", ["tasks/archive/IMPLEMENTATION_PLAN_THROUGH_R2.md"], "tasks/IMPLEMENTATION_PLAN.md"),
    ("implementation-notes.md", ["tasks/archive/implementation-notes_THROUGH_R2.md"], "implementation-notes.md"),
    ("tasks/LESSONS_LEARNED.md", ["tasks/archive/LESSONS_LEARNED_FULL.md"], "tasks/LESSONS_LEARNED.md"),
]
for orig, archives, live in CASES:
    o = subprocess.check_output(["git", "show", "%s:%s" % (BASE, orig)]).decode("utf-8").split("\n")
    have = collections.Counter()
    for p in archives + [live]:
        have.update(io.open(p, encoding="utf-8", newline="").read().split("\n"))
    need = collections.Counter(o)
    print(orig, len(o), sum(v - have.get(k, 0) for k, v in need.items() if have.get(k, 0) < v))
```

### Important changes and reasons

- **PM_POLICY.md split:** the ladder, review table, `agy` and scarce-mode rules are used only when dispatching; moving them saved about 7K characters of every agent's context. Agents still get a digest (tier budgets, fresh independent reviewers, never weaker, two reviewers for high-risk) and the instruction that the PM reads PM_POLICY.md at session start.
- **Archives are verbatim:** relative links inside them were not rewritten (they resolve relative to the original location); each carries a header note saying so. Only the first line of each moved file is unchanged and a note was inserted after it.
- **New fact added to rules:** CI limits (Ubuntu 90 min, Windows 60, decision 159) and the "plan open" generalization of the held-code-push rule (the 0.21 text said "until the end of Plan R2"; memory decision 124 says apply the same pattern to future plans).
- **Rejected:** deleting closed history; rewriting archive links; dropping rules to reach 20K.

### Problems, risks and remaining work

- Size target missed (see above). The cross-family reviewer must check the equivalence table; the live `PROJECT_CONTEXT.md` and `STATUS.md` "Current state" are new prose written from the archived sections and memory, so a reviewer should spot-check them against `git show 450e2b3:tasks/STATUS.md`.
- `tasks/MANIFEST.json`-style root files (`MANIFEST.json`, `SOURCE_MAP.json`) already carried stale hashes and sizes for these files before this change; they were not touched.
- The README `Release 0.14/0.15` statements and `docs/` text were not condensed (outside the brief).

### Configuration audit

Not applicable: no runtime value changed (see Configuration impact).

## Section map, release 0.21 to 0.22

Sections 1-12 keep their numbers. Section 13 keeps: Role and state, No redundant verification, Single-pass review, Bug-class discipline, Lean delivery, and the "Implementation starts only after an explicit user command" sentence. Moved to `tasks/PM_POLICY.md`: "Models and the implementation ladder", "Third family: Gemini through Antigravity", "Claude-scarce mode", "Independent review" (table), "Advisory consultation and model settings" (advisory, effort and skills, history). Provenance (decision numbers, dates, stories) moved to `tasks/DECISIONS_INDEX.md`.

## Rule-equivalence table (every rule of release 0.21)

Status: **kept** (same rule, tighter words, same section), **merged** (folded into another sentence), **PM_POLICY** (moved to `tasks/PM_POLICY.md`, same substance), **index** (provenance or story, moved to `tasks/DECISIONS_INDEX.md`; the normative part is kept elsewhere as stated). "New" locations name sections of the new `CLAUDE.md` unless a file is named.

| # | Old rule (release 0.21) | New location | Status |
|---|---|---|---|
| H1 | AGENTS.md and CLAUDE.md hold the same complete rules and stay byte-identical | Intro paragraph | kept |
| H2 | Update and validate both in one change set; neither is a pointer to the other | Intro | kept |
| H3 | Also apply parent-workspace instructions; reconcile, never overwrite another repository's rules | Intro | kept |
| H4 | Release 0.21, updated 2026-10-06 | Release 0.22, updated 2026-10-07 (as requested) | kept |
| G1 | Before any runtime edit: copy `AGENT_TASK_TEMPLATE.md` into the handoff and complete `Configuration impact` | Non-negotiable gates | kept |
| G2 | Before completion: row-by-row `Configuration audit` and its tests | Non-negotiable gates | kept |
| G3 | Missing row, ignored setting, hidden material default or unclassified literal fails the task, not follow-up cleanup | Non-negotiable gates | kept |
| 1.1 | With the user use the conversation's language | 1 | kept |
| 1.2 | Everything else English: documents, notes, code, identifiers, comments, docstrings, configuration text, test names, commit messages | 1 | kept |
| 1.3 | Exceptions (user prompt, multilingual fixture, exact quotation, proper name, text inside edited image) kept verbatim; never translate user evidence; runtime prompt instructions default English | 1 | kept |
| 2.1 | Analyse first (behaviour, inputs/outputs, constraints, acceptance criteria, risks, missing info); short analysis and actionable plan, not long speculative narrative | 2 | kept |
| 2.2 | Ask before implementing behaviour that depends on ambiguity; never silently guess semantics, edit permissions, model identity, API behaviour, deployment settings; do independent work meanwhile | 2 | kept |
| 2.3 | User away: never block on a question; conservative reversible choice logged in STATUS as "PM decision pending user review"; question in plain chat text; continue | 2 | kept |
| 2.4 | Research from official docs, model cards, library source, papers; keep documented/inspection/experiment/assumption distinct; record in `docs/note/` and update its index on every note change | 2 | kept |
| 3.1 | Read code, callers, tests, config, manifests, docs before changing; never invent modules or claim unread files; doc-only repo names the missing implementation | 3 | kept |
| 3.2 | Detailed plan in `IMPLEMENTATION_PLAN.md` (modules, interfaces, configuration, failure handling, tests, docs, risks, steps); keep STATUS current | 3 | kept |
| 3.3 | Research gate: brief has `Research required before code`; handoff has `Research evidence` table; reuse notes; missing table fails the handoff; reviewers check it first | 3 | kept |
| 3.4 | Verify every external function or class in the selected version (existence, arguments, returns, device, dtype, lifecycle); record evidence and version; never invent parameters, copy incompatible examples, or label an untested configuration tested | 3 | kept |
| 4.1 | Use project `.venv`, confirm interpreter and pip; install only into it via `python -m pip`; never system/global/user-site/another project; never rely on their site-packages; report if environment cannot be created | 4 | kept |
| 4.2 | Worktrees reuse canonical `.venv` read-only, each owns source, temp, caches | 4 | kept |
| 4.3 | Disable user-site and dependency bytecode writes; assert `image_correction` import origin incl. child processes and copied-source tests | 4 | kept |
| 4.4 | Only the PM coordinates an approved dependency change; proven conflict needs approved project-local environment, never global install | 4 | kept |
| 4.5 | Builds: caches, temp trees, isolation envs, wheelhouses, wheels, compiled outputs under project root; configure and verify tool cache/temp/output settings first; stop and report if a tool cannot comply | 4 | kept |
| 4.6 | Keep CPU and GPU dependency profiles separate; record tested versions and driver details; never fabricate a lockfile or infer compatibility from model names; see dependencies doc | 4 | kept |
| 4.7 | Windows and Linux both supported; platform-neutral contracts, explicit adapters (venv executables, native binaries, process termination, path normalization, permissions, accelerator discovery); never embed one OS's separators, shell syntax, suffixes, signals, temp behaviour in shared logic | 4 | kept |
| 4.8 | Native artifacts and locks may differ by OS/arch/accelerator but manifests name the platform and reject an incompatible set | 4 | kept |
| 4.9 | CI: Ubuntu on every code push and PR; Windows plus Ubuntu by manual dispatch at feature completion and before release (decision 118) | 4 (adds 90/60 min limits, decision 159) | kept |
| 4.10 | Report OS- or hardware-specific live tests separately; `not_run` on unavailable targets, never inferred from another platform | 4 | kept |
| 5.1 | Production quality: readable typed Python, explicit contracts, input validation, useful errors, bounded retries, structured logs, cleanup, tests; no needless frameworks | 5 | kept |
| 5.2 | No hardcoded deployment/user choices; list of configurable items; protocol constants, safety invariants, documented configurable defaults allowed; never hardcode secrets, machine paths, fixture outputs, task answers | 5 | kept |
| 5.3 | Configuration audit gate inventory list (model family/variant/task/format; provider/paths/endpoints; device topology/dtype/RAM/VRAM; workers/concurrency/batch; geometry/steps/guidance/strength/seed; retries/deadlines; cache/temp/output; lifecycle) | 5 | kept |
| 5.4 | Each user-controlled value in validated configuration, in example/profile, with non-default override test | 5 | kept |
| 5.5 | Material profile default belongs in the configuration file, not a hidden source default | 5 | kept |
| 5.6 | Allowed literals: wire/schema constants, immutable artifact identity, bounded parser/protocol limits, safety invariants; document category; never disguise deployment choice as safety invariant, infer a model from a filename, or silently fall back on absent field | 5 | kept |
| 5.7 | Classify every retained literal as exactly one of configurable, protocol-bound, artifact-bound, safety-bound, test-only, defect | 5 | kept |
| 5.8 | Brief has Configuration impact (settings, schema and source files, profiles; `None` needs concrete reason); handoff has Configuration audit table (path, validation, example/profile, override or failure test, literal class) | 5 | kept |
| 5.9 | Unclassified literal, undocumented material default, ignored field, hidden platform value, untested setting blocks release; reviewer returns task; PM copies impact into dependent assignments and records unresolved findings in STATUS | 5 | kept |
| 5.10 | No stubs (empty body, success-shaped mock, TODO, placeholder); missing hardware/credentials may block live tests not implementation; report truthfully; doubles only in labelled tests | 5 | kept |
| 5.11 | Comments concise English on intent/constraints/tradeoffs, no decorative separators, keep legal notices | 5 | kept |
| 5.12 | Self-review correctness, API use, edge cases, configuration, security, tests, docs; never claim a review that did not happen | 5 | kept |
| 6.1 | Everything under project root (checkpoints, GGUF, projectors, tokenizers, processors, aux models, indexes, caches, staging, temp, wheelhouses, builds, extensions, intermediates, outputs); named project-local locations; never user home, OS temp, global/shared cache, another project | 6 | kept |
| 6.2 | Paths configurable only inside root; validate containment after normalizing and resolving links/junctions; outside path fails clearly, never substituted or written elsewhere | 6 | kept |
| 6.3 | Configure every library and subprocess so it cannot populate global caches or temp dirs | 6 | kept |
| 6.4 | Self-hosted service uses configured local artifact first, verifies repository, revision, filename, size, hash, platform manifest; existence is not trust | 6 | kept |
| 6.5 | Acquire only from pinned source, only when download/network/credential/license/storage policy allows, into same validated destination; failure returns clear setup error; never silently substitute model, source, quantization, path or cache | 6 | kept |
| 6.6 | External services use only versioned network protocol and endpoint, never shared filesystem path; hosted Gemini has no local checkpoint but keeps local request artifacts in project | 6 | kept |
| 6.7 | Drivers and external runtimes are prerequisites to inspect, never install or modify; keep weights, caches, temp files, credentials, private images out of Git; see model-storage doc | 6 | kept |
| 6.8 | Delete temp files as soon as done (decision 109): each agent removes its own `.tmp/` trees (basetemps, mutant/copied-source trees, tool caches, OS-temp redirects, generated test credentials), keeps only cited small reports; permission-restricting tests restore in teardown | 6 | kept |
| 6.9 | After push and green CI the PM removes the integrated worktree and `.tmp`, archiving cited reports under `.tmp/pm-archive/` | 6 | kept |
| 6.10 | Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers, or a tree a running task uses; never recurse through junction/link; report space reclaimed and anything left | 6 | kept |
| 6.11 | User credentials only in ignored files under `.secrets/`; agents and shell/review tools never open, display, search, copy, hash, stage or print them; restriction is on inspecting/exposing, not authorized runtime use by project Python | 6 | kept |
| 6.12 | Only project Python loads a credential at runtime and passes it straight to the SDK without logging, persistence or global export; permission to load a key does not expand provider-call budgets | 6 | kept |
| 6.13 | Tests use dummy test-owned values; loopback smoke mode uses generated dummy credentials only and never relocates or falls back to real ones | 6 | kept |
| 7.1 | Write tests for all implemented behaviour; default to CPU unless hardware detected and authorized (separate from 8 GB GPU and H200) | 7 | kept |
| 7.2 | Default suite: bounded CPU unit/contract/config/geometry/state/failure-path tests, tiny synthetic fixtures, labelled doubles; never report doubles as live inference; no large downloads, heavy inference, long training, paid calls | 7 | kept |
| 7.3 | Mutation testing targeted (decision 110): changed lines and fixed findings only (about 3-10), replay old mutant only if its target changed; reviewer samples and adds at most 3; focused tests, no broad replays, at most 2 workers; `not_run` with reason; never replaces regression tests | 7 | kept |
| 7.4 | If training in scope add tiny CPU smoke-training test of the real loop; do not add training just for the rule | 7 | kept |
| 7.5 | GPU smoke scripts: simple, documented, real implementations, artifacts and environment metadata, fail or skip transparently | 7 | kept |
| 7.6 | Keep result classes distinct (unit, mock/contract, replay, CPU live, GPU live, cloud live, quality review, performance); compile check or HTTP 200 is not proof; see CPU/GPU test plan | 7 | kept |
| 8.1 | Every GPU-capable script supports one or many GPUs without source edits (auto-discovery or explicit IDs, count, workers, strategy) | 8 | kept |
| 8.2 | Independent work uses a dynamic task queue with worker pool, not static slicing; respect dependencies, memory, residency, output ownership, bounded retries | 8 | kept |
| 8.3 | Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not guarantee lower single-edit latency | 8 | kept |
| 8.4 | Every service accepts concurrent requests and shows non-sequential execution (overlap, micro-batching, parallel workers); one-by-one queue not enough | 8 | kept |
| 8.5 | One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to per-device workers; within memory, deadlines, backpressure; no incompatible heavy-model residency | 8 | kept |
| 8.6 | If a backend cannot overlap or batch, report real capacity or `unsupported`, never silent serialization; test concurrency separately from acceptance | 8 | kept |
| 8.7 | Independent deployment: each service on its own host/cluster from its own profile; versioned network protocols only; non-loopback hop uses HTTPS with checked service key; no shared filesystem or process dependency; shared-GPU services coordinate only through explicit host-local GPU lease | 8 | kept |
| 8.8 | Scaling self-hosted GPU services 1 to many: use every selected compatible GPU, micro-batching per worker; shard only when one request needs it with backend-supported sharding; never silently ignore a configured GPU; report effective topology, fail clearly when unsupported; design/test requirement not a measurement claim | 8 | kept |
| 8.9 | Training in scope uses DDP or FSDP, plus DeepSpeed or equivalent when state does not fit; DDP is not sharding; validate before combining; large-model inference uses supported sharding/offload or reports a limit | 8 | kept |
| 8.10 | 8 GB profile uses the same scheduler with one worker; CPU smoke tests exercise scheduling without claiming multi-GPU; see GPU doc | 8 | kept |
| 8.11 | Lifecycle: load on demand, unload as soon as the owned queue drains (success, failure, timeout, cancellation, tests); release handles, shared/pinned memory, pools, device allocations through supported lifecycle; clearing a cache does not prove VRAM release | 8 | kept |
| 8.12 | Agents stop every server, worker and subprocess they start before handoff; warm pool needs explicit user-approved profile with RAM/VRAM/CPU budgets and idle timeout | 8 | kept |
| 9.1 | Update docs when implementation changes affect them (README, AGENTS/CLAUDE, design/setup docs, prompt contracts, examples, dependency manifests) | 9 | kept |
| 9.2 | Maintain `requirements.txt` (or keep/migrate `requirement.txt` convention and document); no conflicting duplicate lists | 9 | kept |
| 9.3 | Sprint 1 foundation lock is separate from AI runtime profiles; never claim Qwen, SAM or editor compatibility from it | 9 | kept |
| 9.4 | Record decisions continuously in `implementation-notes.md` (unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks, evidence with links); never describe a proposal as approved or an unrun test as evidence | 9 | kept |
| 9.5 | Keep STATUS and test reports truthful; completed/blocked/failed/skipped/not-run distinct | 9 | kept |
| 9.6 | Read `LESSONS_LEARNED.md` before a task; add symptom, root cause, prevention when a mistake recurs or takes several attempts | 9 (adds "digest first") | kept |
| 10.1 | Scope: implement architecture.md and IMPLEMENTATION_PLAN; keep prompt-enhancement/generation pipeline separate; phase takes its generated image and original prompt | 10 | kept |
| 10.2 | VLM: Qwen3.5-2B GGUF with correct multimodal projector via `openai` library at configured self-hosted endpoint | 10 | kept |
| 10.3 | Managed-local owns loopback service; external microservice needs explicit HTTPS endpoint, opaque project-local service credential, same protocol; never assume localhost, fall back to public provider, or claim ownership of remote artifacts | 10 | kept |
| 10.4 | SAM 3 through Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised | 10 | kept |
| 10.5 | Editors: Gemini editing plus real local adapter with explicit capability differences; approved initial local backend SDXL inpainting | 10 | kept |
| 10.6 | Local editing behind versioned provider-neutral service and capability interface; orchestration never couples to SDXL args; FLUX.2, Qwen Image Edit and later plug in via adapters with truthful mask/reference/canvas capabilities | 10 | kept |
| 10.7 | Qwen-Image-2.1 separately deployable behind configured OpenAI-compatible Images Edit endpoint (managed WeeLLM, SGLang Diffusion, vLLM-Omni); no private managed-only protocol; no assumption runtimes share fields, reference limits, concurrency, loading | 10 | kept |
| 10.8 | Upload source and every ordered reference as real image bytes; bind exact provider/runtime/model identity; qualify each endpoint before advertising capability | 10 | kept |
| 10.9 | Editor model loading: explicitly selected project-local artifacts, complete Diffusers snapshot or architecture-specific single-file component layout (HF or ComfyUI, safetensors or GGUF), across FLUX.2 and Qwen Image adapters | 10 | kept |
| 10.10 | Family, variant, task, quantization, format are separate validated identities | 10 | kept |
| 10.11 | Before compute verify companion config; tokenizer/text-encoder/VAE/scheduler closure; key convention; remapped tensor names and shapes; full key coverage; filename or extension is not format detection | 10 | kept |
| 10.12 | Advertise only implemented and qualified combinations else precise unsupported/setup result; never reinterpret, convert, relabel or substitute a checkpoint; never pipeline-level GGUF load where library supports GGUF only per component | 10 | kept |
| 10.13 | Stronger-model simulation (Codex GPT-6 Luna or Claude Opus 5.5) allowed during user-authorized evaluation; labelled replay evidence naming the simulating model; never a deployable service or success-shaped fake endpoint; keep recorded identity of GPT-5.6 Luna artifacts | 10 | kept |
| 10.14 | Qwen3.5-2B first VLM for every Sprint 4 case: one normal call plus at most one bounded schema repair/re-evaluation, then simulation only if Qwen fails response, schema or trusted mandatory coverage; keep failed Qwen evidence; simulation is not a transparent fallback | 10 | kept |
| 10.15 | Semantics: objects, attributes, counts, identity, relations, events, global context, negation; no core built around clothing slots or exact keywords; examples not universal standards | 10 | kept |
| 10.16 | Missing objects need host-region or placement logic; SAM cannot segment an absent object | 10 | kept |
| 10.17 | Pixel integrity: never paste reference assets, hide generated-region reinsertion, or copy source pixels onto a candidate to hide preservation failures | 10 | kept |
| 10.18 | `deterministic_composite` is a narrow visible exception: keep raw candidate, composite only inside approved support mask, bind source/mask/raw/final hashes, verify zero decoded-pixel mismatch outside the mask; never proves editor preserved pixels | 10 | kept |
| 10.19 | Gemini mask guides are soft hints, not certified hard masks | 10 | kept |
| 10.20 | Boundaries: respect capability limits, reject unsupported strict requirements; never silently substitute models, drop mandatory references/requirements, expand edit permissions, fall back to cloud; scope is inference and correction not mandatory fine-tuning; keep no-op/review/unsupported/failure paths; schema validity never proves correctness | 10 | kept |
| 11.1 | Before committing inspect diff, no secrets or model files; commit intended changes, push to the user's confirmed repository and branch | 11 | kept |
| 11.2 | Never guess remote, create public repo, change visibility, force-push, rewrite shared history, bypass branch protection, push unrelated user changes | 11 | kept |
| 11.3 | If destination, credentials or permission missing: ask, record blocker, finish local work without claiming a push; docs-only request does not authorize publishing to an unspecified repository | 11 | kept |
| 11.4 | Commit messages English, no `Co-Authored-By:` trailer, no automatic agent/provider attribution (check hooks); never falsify author, impersonate, remove legal attribution, rewrite history for this | 11 | kept |
| 11.5 | Report actual branch, commit, push outcome, tests run/not run, limitations; never claim a commit or push without evidence | 11 | kept |
| 12.1 | Start: read CLAUDE/AGENTS, README, docs/README, contracts/README, prompts/README; inspect codebase, clarify blockers, research, plan before implementing | 12 | kept |
| 12.2 | Finish with scoped report (behaviour, commands/tests, setup needs, changed files, open issues, quality/performance evidence, Git status); system and workspace instructions stay authoritative | 12 | kept |
| 13.1 | PM role of production AI team (Developer, QA, BA, AI Engineer, DevOps); continuity across tasks | 13 Role and state | kept |
| 13.2 | Keep `PROJECT_CONTEXT.md` as compact authoritative snapshot, updated after each task/milestone (objective, state, completed/active work, decisions/proposals, risks, affected files, assumptions, next-agent essentials) | 13 Role and state | kept |
| 13.3 | States INIT, DISCOVERY, PLANNING, IMPLEMENTING, TESTING, REVIEWING, READY TO RELEASE, DONE, BLOCKED | 13 Role and state | kept |
| 13.4 | Assignments give name, role, objective, context, scope, expected output, acceptance criteria, constraints, security cautions, Configuration impact, required handoff; new agent need not reread history | 13 Role and state | kept |
| 13.5 | Completed tasks report what was done, result, important changes, reasons, problems/risks, remaining work, Configuration audit, next-agent context | 13 Role and state | kept |
| 13.6 | Every handoff has Current status, What was already done, What the next agent must do, What must not be repeated; reconstruct a missing one before dependent work | 13 Role and state | kept |
| 13.7 | Prefer concise task-specific context, reuse evidence; no secrets, full private images, unnecessary payloads in snapshots/handoffs; keep user requirements, PM proposals, agent findings, live evidence distinct; never promote a proposal without the user | 13 Role and state | kept |
| 13.8 | Delegate economically: PM does small low-risk work itself; delegate only when complexity, independent QA, expertise or parallelism outweighs cost; smallest useful agent set; direct PM work meets same standards | 13 Role and state | kept |
| 13.9 | Model table (Claude Sonnet 5.5, Opus 5.5, Fable 5.1; Codex Luna, Sol 6.1, Astra; Gemini 3.8 Flash high with IDs) | PM_POLICY, Models and the ladder | PM_POLICY |
| 13.10 | Tier table (1 Luna/Gemini 2; 2 Sol/Gemini+Sonnet 4 or Sonnet 3; 3 Opus 4; 4 Astra 3 + Fable 2 or Fable 2) | PM_POLICY; budgets also repeated in CLAUDE.md 13 digest | PM_POLICY |
| 13.11 | "With Codex" default, "Claude only" when Codex unavailable; escalate only after budget used or recorded blocker; difficulty alone never skips a tier; after tier 4 BLOCKED to the user | PM_POLICY | PM_POLICY |
| 13.12 | Who goes first: tier 2 Sol default (usage balance, Codex sandbox denies `.secrets`), Sonnet first for Claude Code tools or Codex-environment failure; Gemini shares tier-1 Luna slot and may take tier-2 Sol slot only on non-high-risk work, budgets unchanged, PM alternates, Codex for Codex-only tools; tier 4 Astra first for code/web/execution, Fable for reasoning/design, first model uses whole budget first | PM_POLICY | PM_POLICY |
| 13.13 | Both hosts have web, shell, file, browser, subagent tools; Claude web fetches may summarize so quote upstream only from a raw file read | PM_POLICY | PM_POLICY |
| 13.14 | Gemini role: pre-mortem catalogues and review for high-risk (133); easy and medium implementation at tiers 1-2, never high-risk (134); default `gemini-3.8-flash-high` | PM_POLICY, Gemini | PM_POLICY |
| 13.15 | Implementation only as restricted account `agy-runner` (no access to `.secrets/`, user profile, other projects, other user folders; read-only project; write only `.tmp/agy-work/`) | PM_POLICY, Gemini | PM_POLICY |
| 13.16 | PM writes `.tmp/agy-jobs/job.json` plus prompt file, starts `AgyRunner` scheduled task; read-only wrapper and agy under `C:\Tools\agy`; edits in `.tmp/agy-work/<workspace>`, results in `_results/` | PM_POLICY, Gemini | PM_POLICY |
| 13.17 | PM probe 2026-10-03 confirmed agy-runner cannot list `.secrets/` or the user's tool folders and cannot write outside its workspace | DECISIONS_INDEX story list | index |
| 13.18 | PM never handles the account password or changes the account; user owns setup, sign-in, undo; PM copies workspace result into a worktree only after required review; see N053 and `scripts/agy-runner/` | PM_POLICY, Gemini | PM_POLICY |
| 13.19 | Review-only runs under user account: `agy -p` headless, `--output-format json`, `--print-timeout`, default permission policy; under it reads inside cwd allowed, reads outside/writes/shell auto-denied and reported in `denied_actions` | PM_POLICY, Gemini | PM_POLICY |
| 13.20 | Never pass `--dangerously-skip-permissions`; with it even `--sandbox` let the agent write outside the workspace and print an outside file | PM_POLICY, Gemini (the trial story is in DECISIONS_INDEX) | PM_POLICY |
| 13.21 | Workspace is a PM-built snapshot under `.tmp/` with only brief, diff, relevant files, never `.secrets/`; Gemini returns findings in JSON, PM saves them | PM_POLICY, Gemini | PM_POLICY |
| 13.22 | Lifecycle: a trial agy process outlived its run and could not be stopped without elevation; PM checks for leftover `agy` processes after each run and reports any it cannot stop | PM_POLICY, Gemini (rule); story in index | PM_POLICY |
| 13.23 | Claude-scarce mode (135): Claude subagents only when truly necessary; reviews Gemini for Codex work, Sol for Gemini work; high-risk fresh Sol plus Gemini, Opus once on final candidate | PM_POLICY, Claude-scarce | PM_POLICY |
| 13.24 | Scarce-mode implementation: Claude rung moves to next Codex rung (C2R Attempt 6 to Astra); Fable unused; running Claude agents finish; WP8's Opus implementation continues with Sol plus Gemini reviews | PM_POLICY (rule, precedent); WP8 sentence is time-bound history in DECISIONS_INDEX | PM_POLICY and index |
| 13.25 | Scarce mode: PM writes a full resume point in STATUS and stops when its quota runs low, never hands the PM role to another model; mode ends when the user says quota reset | PM_POLICY, Claude-scarce | PM_POLICY |
| 13.26 | Independent review: fresh agents that did not write it; reviewer never weaker; stronger model reviews Luna; high-risk = security, evidence binding, authorization, GPU/process lifecycle, architecture | PM_POLICY, Independent review; digest in CLAUDE.md 13 | PM_POLICY |
| 13.27 | Review table (Luna to Sonnet; Gemini to Sonnet, Opus if moderately hard; Sol to Sonnet, high-risk fresh Sol + Opus; Sonnet/Opus to Sol plus fresh Opus for high-risk; Astra/Fable as family; Claude-only fresh Claude at least as strong) | PM_POLICY, Independent review | PM_POLICY |
| 13.28 | Two reviewers only for high-risk (first review, P0-P2 fixes, final integration candidate); other work one fresh reviewer, cross-family where possible (120); Astra/Fable reviewer only when truly necessary on a critical change | PM_POLICY; two-reviewer rule also in CLAUDE.md 13 digest | PM_POLICY |
| 13.29 | No redundant verification: each check once per same bytes; hash-verified results reused; reviewer runs only delta tests plus own probes | 13 No redundant verification | kept |
| 13.30 | Ruff and mypy once by author and once by PM at integration; reviewer reruns only on concrete suspicion; reviewer probe that became a tracked test not rerun (old probe `not_run`, superseded) | 13 No redundant verification | kept |
| 13.31 | Wording/documentation/claim finding fixed by PM at integration or recorded as residual, costs no attempt; P3 code fix gets one fresh reviewer, cross-family where possible | 13 No redundant verification | kept |
| 13.32 | Ubuntu CI run of a push is the canonical full suite; PM runs lint, mypy, delta tests locally then pushes and reads CI once; on CI failure fix or revert on main before any other push | 13 No redundant verification | kept |
| 13.33 | Decision 124: code pushes held until end of Plan R2, CI once (Windows and Ubuntu); until then PM integrates locally and runs the local full suite once at code freeze before final GPU batch; docs-only pushes allowed; worktrees never run the full suite | 13 No redundant verification (generalized to "a plan (R2, R3) is open") | kept (generalized) |
| 13.34 | Single-pass review items 1-6 (exhaustive first review with coverage table; proven findings with severity, file:line, steps, observed/expected, why, fix, reproduced/reasoned; only P0-P2 block with named wrong result, P3 never fails; PM triage into one list; delta-only re-review with P0/P1 miss rule; missed findings cost no ladder budget) | 13 Single-pass review (1-6) | kept |
| 13.35 | Bug-class discipline: pre-mortem by fresh other-family agent grouped by six classes; fail-closed allowlist invariant; catalogue becomes tracked test table in attempt 1 | 13 Bug-class discipline | kept |
| 13.36 | Findings are classes (bug class, root cause, sibling sweep); implementer fixes the class and records its sweep; fix closing only the instance fails self-review | 13 Bug-class discipline | kept |
| 13.37 | Hypothesis property tests for grammars, parsers, binding, validation (`requirements-dev.txt`; `ci` derandomized; `--hypothesis-profile=explore`; property failure is a reproduced finding) | 13 Bug-class discipline | kept |
| 13.38 | At most two review rounds per attempt chain; then accept with every remaining issue proven fail-closed and recorded, or redesign as a new attempt; wrong-authorization or data-loss defects always block | 13 Bug-class discipline | kept |
| 13.39 | C2 took nine attempts (story motivating 130) | DECISIONS_INDEX story list | index |
| 13.40 | Lean delivery: implementer self-review on own diff (all dimensions, acceptance criteria, audit rows); docs once at acceptance (intermediate attempts only in task file; accepted attempt or PM updates README, docs, notes, implementation-notes, LESSONS once; comments stay correct, no contradicting document); one-page handoffs | 13 Lean delivery | kept |
| 13.41 | Advisory consultation: Astra for code/web questions or Fable for reasoning, once per high-impact hard-to-reverse decision, after own analysis leaves real doubt; advisory, never a user decision | PM_POLICY, Advisory consultation | PM_POLICY |
| 13.42 | Effort and skills: lowest effort that meets the gate; checked-in `.claude/agents/*.md` fixing exact `model`, `effort`, `skills`; new definition rather than reuse with different effort; preload config-audit, gpu-live-run, handoff-report, review skills | PM_POLICY, Models and the ladder | PM_POLICY |
| 13.43 | Assignment records name host, model, agent definition, difficulty, effort, skills, reason; never claim an unset model/effort; report unavailable or lowered model/effort/skill | 13 Role and state (assignments bullet) | merged |
| 13.44 | History: policy replaces decisions 87 and 88; spent attempts count toward the matching tier; historical records keep model names that ran (GPT-6 Sol `gpt-6-sol`); GPT-5.6/GPT-6 Luna artifacts not relabelled | PM_POLICY (counting and relabelling rules); "replaces 87/88" in DECISIONS_INDEX (rows 87, 88, 101) | PM_POLICY and index |
| 13.45 | Model or effort preference does not replace economical delegation, decomposition, verification, review | PM_POLICY | PM_POLICY |
| 13.46 | Implementation starts only after an explicit user command; discovery, research, documentation proceed within scope | 13 (last paragraph) | kept |
| 13.47 | Decision numbers and dates attached to many rules (101, 109-113, 118, 120, 124, 128, 130, 133-135, 159 and others) | Short "(decision N)" tags retained; full rows in DECISIONS_INDEX | merged and index |

Added in 0.22 (not rules removed or changed): pointer paragraph and digest at the top of section 13; "Closed history is archived verbatim in `tasks/archive/`" (section 9); "digest first" for LESSONS (9.6); CI job limits and decision 159 tag (4.9); the 0.21-to-0.22 section map (DECISIONS_INDEX).

## Open questions (listed rather than guessed)

1. **Size target.** CLAUDE.md is 30,673 characters, not about 20K. Reaching about 22K would mean moving the "No redundant verification", "Single-pass review" and "Bug-class discipline" subsections (about 8K) into `tasks/PM_POLICY.md`. I did not: the agent definitions carry only parts of them, and every reviewer and implementer benefits from having them always loaded. The PM may decide to move them.
2. **Moving PM-only rules out of the always-loaded file** changes where an agent finds the ladder; section 13 keeps a digest, but the Codex `AGENTS.md` reader gets it only through the pointer. The PM may prefer the table back in CLAUDE.md.
3. **Generalized push-hold rule** ("while a plan (R2, R3) is open") is wider than the 0.21 wording ("until the end of Plan R2"); I followed the memory note that the pattern applies to future plans and decision 161d.
4. **Live `PROJECT_CONTEXT.md` and the STATUS "Current state" block are new prose** distilled from the archived sections and memory; the items "STORE-1 reviews running (Sol, Gemini)" and "P8 by Astra" come from the 2026-10-07 afternoon PM update and decision 163 and may already be stale.
5. **Archive links are not rewritten** (verbatim rule); clicking relative links inside archive files fails unless the reader resolves them against the original directory.
6. **`tasks/archive/` for LESSONS** holds the whole original file; the digest was written from every `Prevention` rule (150+ entries) but is my synthesis, not a mechanical extract. A reviewer should spot-check ten entries.

## Handoff

- **Current status:** REVIEWING (implementation and self-review done, uncommitted until the final commit step; cross-family equivalence review pending).
- **What was already done:** everything listed under Work completed; lost-line check PASS; byte equality and CI asserts verified; link check run; memory consolidated with a backup.
- **What the next agent must do:** review the equivalence table rule by rule against `git show 450e2b3:CLAUDE.md`; spot-check the digest against `tasks/archive/LESSONS_LEARNED_FULL.md` and the live STATUS/PROJECT_CONTEXT against the archives; decide the open questions above; merge the branch when accepted (docs-only push allowed).
- **What must not be repeated:** do not rewrite archive files or their links; do not delete archived content; do not edit AGENTS.md without copying CLAUDE.md byte for byte; do not rerun the lost-line check on changed archives without recomputing against `450e2b3`.

## Gemini equivalence review and PM fix (2026-10-07)

Gemini review (review-docs-condense-g) FAIL on wording: 3 P1 (secrets 'place them in tool output', containment 'never substitute or write elsewhere', push hold widened beyond R2), 2 P2 (literal 'reason', platform 'OS, architecture and accelerator'), 2 P3 ('and protocols', 'Stable'). All restored verbatim by the PM (wording findings cost no attempt). Additions it flagged (token economy, CI limits from decision 159, PM_POLICY reading gate) are intended: decision 165, decision 159 and the split itself.
