# Implementation Status

## 2026-10-04 F4 acceptance documentation

F4 was merged into main as `eb2c0e4` (2026-10-04) after Sol 6.1 READY, Gemini READY and the single final Opus review READY (decision 138; its P3 notes are recorded as residuals in the task acceptance). PM fix refuses F4 decisions in the WP8 parser and preserves a disabled profile roundtrip. Decision 113 acceptance docs updated once; no runtime/test/config edits or commit/push. See [acceptance and audit](R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance).

Residuals: hypernym/synonym negation (138b), visual-count truth, permanent placement job-graph retention, inherited typing debt and prior blocked scratch cleanup. All seven top evidence scopes requalify in the final GPU batch; no stale evidence rebind. GPU live, Linux live, CI and quality/performance remain `not_run`. The docs-only validation results are recorded in the task acceptance section.

## 2026-10-02 R2 pre-P4b residuals Attempt 2

REVIEWING the same uncommitted base-4c19808 candidate. PM fixes implemented: legacy
native ACCEPT, narrow production/gate budget callers, unchanged generic D6 recovery
with exception-class-only logging and corrected docs. No configuration delta.
Focused run: 463 passed, 21 processor skips, one unchanged operator CLI failure
(missing worktree .venv conflicts with mandated canonical environment); 22 new
regressions and copied origin passed; five changed-line mutants killed. All static
checks and win32/linux mypy pass. Old probes superseded, no full-suite/live/publication.
319 owned .tmp targets deleted, 397165404 logical bytes reclaimed; no undeleted .tmp
scratch. Operator test unexpectedly wrote two synthetic runs files (1188 bytes),
inventoried but untouched under the runs restriction. See task Attempt 2 and
.tmp/resid2-final.md; fresh delta review and PM environment/fixture reconciliation remain.

## 2026-10-02 R2 pre-P4b residuals Attempt 1

REVIEWING on codex/resid-20261002, base 4c19808; uncommitted. Persisted review-route binding and two narrow AttributeError handlers fixed, with explicit missing-evidence validation preserving D6 settlement. All 10 grep-discovered files plus D6/hash scopes invoked: 548 tracked cases have passing evidence, 21 Qwen artifact-dependent skips; final coordinator 162 passed. Six targeted mutants killed; Flake8/Ruff and both mypy platforms pass. Full audit/self-review and commands: R2_PRE_P4B_RESIDUALS_TASK.md Attempt 1. Manifest/handoff: .tmp/resid/candidate-manifest.json and .tmp/resid-final.md. Cleanup reclaimed 420,797,612 bytes across 498 owned paths; no undeleted scratch. Fresh independent Sol/Opus review and P4b remain pending. No full suite, live calls, secrets, installs or publication.

## 2026-10-02 R2 D6 Attempt 1

REVIEWING in codex/d6-composite-20261002 from b35d2ab. Automatic composite
review requires bound existing verification and persisted artifacts; decision 114
keeps mixed-strategy refusal. All 694 selected tests have passing evidence across the focused
run and repaired coordinator/hash-scope rerun; 8/8 targeted mutants killed. Flake8, Ruff
lint/format and both mypy platforms pass. Self-review and configuration audit complete;
independent review and P4b qualification pending. No new settings or live work; uncommitted.
Cleanup was attempted but automatic approval review rejected deletion; 0 bytes reclaimed,
234,821,952 bytes of owned scratch retained (exact inventory: .tmp/d6/cleanup.json).
See R2_D6_COMPOSITE_RULES_TASK.md.

## 2026-10-02 R2 D7b SPA attempt 2

REVIEWING: all seven PM-triaged items fixed; complete create replay tuple, pin cancellation, ten fixed refusals, tracked reviewer regressions and documentation correction. Serial eslint/tsc/build pass, 128 Vitest tests pass, six E2E workflows pass once, six focused copied-source mutants killed. Configuration impact: none; classified audit delta in [Attempt 2](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-2-d7b). Protected paths unchanged. Base browser-containment file restored from exact Git blob bytes (checkout could not write the canonical index); real-filesystem guard tests are not_run here, reserved for PM main integration. Fresh delta review and integration remain. Chained manifest and cleanup report: `.tmp/d7b2/`; concise `.tmp/d7b2-final.md`. No commit/push.

## 2026-10-02 R2 D7b SPA attempt 1

Historical Attempt 1 on `codex/d7b-spa-20261002`, base `ba9b3b5`, is superseded by Attempt 2. Its lint/typecheck, 97 unit tests, build and six copied-source mutants passed. The initial five-pass/one-fail browser result was superseded by the PM rerun: 6/6 with `frontend/.tmp/d7b-playwright.config.ts`, report `.tmp/d7b/pm-e2e-rerun.md`. Both first reviews completed and supplied the merged Attempt 2 fix list. Backend, profiles and public runtime flag are unchanged. [The historical task](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md#attempt-1-d7b) retains commands and evidence. No commit/push, installs or live calls occurred.

## 2026-10-01 D2 Attempt 4 isolated CPU implementation

`codex/d2-gemini-refs-20261001`, base `0cd0099`, is REVIEWING the [Attempt 4 candidate](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md) (Sonnet 5.5, tier 2 attempt 4, the last Sonnet attempt). Both Attempt 3 reviews are repaired before the freeze. P1-A: each run draws a nonce that derives which of eight vetted RGB-cube colours every slot carries at baseline and intervention (report schema 4 binds the nonce and palettes; tolerance cap 0.2); the threat model is a stateless provider without fixture knowledge and the evidence is two-state per slot. P1-B: the report, witness and loader bind each call's exact ledger row (logical digest, sequence, state, attempt count), so a forged same-instance ledger is refused; wholesale forgery by an administrator who rebuilds the exact rows is out of scope. P2-C: ledger paths are project-relative POSIX. P3-A: preflight also builds and closes one client and probes the accounting namespace. P3-C/D: tracked tests kill Opus v2 and v10, and the claim wording states its assumptions. PM decision P2-2 stays **pending user review**; record the printed ledger instance ID here at first provisioning. Focused CPU selection 482 passed/one Windows symlink skip; Ruff/format and win32 mypy pass; 79 of 81 adapted Sol/Opus and new Attempt 4 mutants killed (n5 and n6 are equivalent by construction); Opus v8 and v12 are equivalent by construction. Full suite, Linux/CI, live calls and visual review are not_run. Almost any later commit to scoped modules stales a D2 report; renewal needs a new budget decision. Fresh independent reviews and PM integration with 4c2a6d6 remain pending. No provider, GPU, install, canonical ledger, credential-content or Git-delivery action occurred. The refrozen candidate is `.tmp/review/candidate-manifest.json`; the task file holds the audit/handoff.

## 2026-10-01 D2 Attempt 3 isolated CPU implementation (superseded by Attempt 4)

`codex/d2-gemini-refs-20261001`, base `0cd0099`, is REVIEWING the [Attempt 3 candidate](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md) (Sonnet 5.5, tier 2 attempt 3). Both Attempt 2 re-reviews are repaired. P1: the correlated A/B design is replaced by a baseline plus one single-slot intervention per reference (five calls, one reserved, six total); a slot passes only if its own quadrant follows the new reference and every other quadrant keeps the baseline colour, and the Attempt 2 four-slot claim is withdrawn. P2-1: key and request preflight precede durable state and each witness is written in the adapter's pre-dispatch hook, so a zero-cost failure leaves the allowance usable. P2-2 (PM decision 2026-10-01, conservative and reversible, **pending user review**): the loader checks only portable facts and file identity applies only to execution. P3: provisioning refuses a missing ledger, is atomic and prints the ledger instance ID (**record it here at first provisioning**); lock messages name concurrent/stale/unprovisioned; tracked kill tests added. Focused CPU selection 404 passed/one Windows symlink skip; Ruff/format and win32 mypy pass; 45 of 47 adapted Sol/Opus and new Attempt 3 mutants killed (two redundant loader guards are equivalent by construction). Full suite, Linux/CI, live calls and visual review are not_run. Almost any later commit to scoped modules stales a D2 report; renewal needs a new budget decision. Fresh independent reviews and PM integration with 4c2a6d6 remain pending. No provider, GPU, install, canonical ledger, credential-content or Git-delivery action occurred. Stale evidence inventory is unchanged; preserve bytes. The refrozen candidate is `.tmp/review/candidate-manifest.json`; the task file holds the audit/handoff.

## 2026-10-01 D2 Attempt 2 isolated CPU implementation (superseded by Attempt 3)

`codex/d2-gemini-refs-20261001`, base `0cd0099`, is REVIEWING the [Attempt 2 candidate](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md). Both independent Attempt 1 NOT READY reviews are repaired: canonical R2 ledger with explicit first provisioning, restart identity/witnesses and exclusive invocation; every-slot A/B metrics; exact 140-module import closure; exercised mask-profile gate; fixture-derived threshold bounds; same-length and early retry refusal tests. Final focused CPU selection: 367 passed/one Windows symlink skip; D2/scope 110 passed; Ruff/format and win32 mypy pass. Sol 4/4 and Opus 18/18 mutants killed after supplemental SDK-drift coverage. Legacy budget probes and changed rollback implementation are refused. Full suite is not_run by explicit instruction; Attempt 1's red full run and missing ignored prerequisites remain historical PM context. Fresh independent reviews, integration with 4c2a6d6 and canonical full/CI/live gates remain pending. No provider, GPU, install, canonical ledger, credential-content or Git-delivery action occurred. Prior Gemini concurrency, FLUX/Qwen HTTP, served micro-batch/capacity-one and Qwen base/service evidence is stale; preserve bytes. The 24-file freeze is `.tmp/review/candidate-manifest.json`; the task contains the complete audit/handoff.

## 2026-10-01 B3 TLS qualifier Attempt 4

State: REVIEWING. Claude Sonnet 5.5 (tier 2 Attempt 4, the last tier-2 attempt) closed the Sol 6.1
NOT READY review of Attempt 3: the logging guard is removed and replaced by a response-boundary
transport plus a typed service-info projection (no process-global logging mutation). 836 focused
tests pass (one existing Windows symlink-privilege skip); Ruff, format and win32 mypy pass; 25
normal formula definitions identical; 31 new mutants killed and the reviewers' runners rerun
(see the task report). Open choice for the PM: keyed runs refuse while httpcore DEBUG tracing would
log the raw response head (an addition beyond the direction; reversible). Fresh Sol/Opus review of
the delta and the canonical full suite remain required; no evidence rebinding, environment repair or
full-suite run here. A failed review escalates to tier 3 (Opus 5.5). See
`R2_B3_TLS_QUALIFIER_TASK.md`.

## 2026-10-01 B3 TLS qualifier Attempt 3

State: REVIEWING. Claude Sonnet 5.5 (tier 2 Attempt 3) addressed the PM-adjudicated findings:
reflected-credential log disclosure (four independent redaction layers), cross-mode evidence
acceptance (digest-bound evidence mode, both directions through real composition), valid repeated
CA bundles, the batch `outcome` allowlist, the `::1` probe assertion and rehashed-tamper tests
for the listener-budget and `managed_local` checks. 698 focused tests pass (one existing Windows symlink-privilege skip); Ruff, format and win32 mypy
pass; 25 normal formula definitions identical. New and reviewer mutants: zero survivors beyond
the two Opus-documented equivalent mutants. Old defect probes fail as expected. Fresh Sol/Opus
review of the delta and the PM's canonical full-suite acceptance remain required; no evidence
rebinding, environment repair or full-suite run here. See `R2_B3_TLS_QUALIFIER_TASK.md`.

## 2026-10-01 B3 TLS qualifier Attempt 2

State: REVIEWING. PM selected wiring B3 correction consumer validation (agent-reviewed,
conservative choice). Sol token disclosure and Opus consumer/TLS/CA/IPv6 gaps are addressed.
The nine focused suites pass: 616 passed, one existing Windows symlink-privilege skip.
Ruff/format pass across src/tests (360 files); win32 mypy passes in 150 source files;
25 normal formula/scope definitions are identical to base. All 12 Opus and four Sol
reviewer mutations are killed with passing copied-source controls. Additional remediation
mutations and exact results are in `R2_B3_TLS_QUALIFIER_TASK.md`. Fresh Sol/Opus review and
PM canonical full-suite acceptance remain required; no environment repairs/full suite here.

## R2 planner binding Attempt 1 (2026-10-01)

REVIEWING: payload v3/wire v4, prompt V11, validated same-segment bindings and Gemini/WP13 support are implemented. Final focused checks: 662 passed/1 unavailable-converter skip; Ruff/format and win32 mypy passed; 41/41 guard mutants killed. Configuration audit and stale inventory are in `R2_PLANNER_BINDING_TASK.md`; candidate hashes are frozen under `.tmp/review/`. No evidence was rebound. Fresh independent reviews, canonical integration tests, real tokenizer/grammar verification and P5 live qualification remain pending.

## 2026-10-01 P3 execution under Claude PM (decisions 103-104)

- **Future feature, requested by the user, not in Plan R2; requirements are under clarification and nothing is approved:** add image generation. Use the enhanced prompt when one exists, otherwise the original prompt. Retrieve the objects the prompt names from the knowledge database and combine them as generation conditions. Targets are Qwen-Image-2.1 and FLUX.2 Klein, plus Ideogram 4.5 if its weights are released. It starts after Plan R2 finishes. AGENTS.md/CLAUDE.md section 10 currently keeps generation separate from this repository, so the scope change needs an explicit user decision.
  - **User answers (2026-10-01), recorded for the future plan; no implementation yet:**
    1. Bring generation into this repository as a separately deployable generation service. Section 10 will be updated when the plan is approved.
    2. The caller supplies `enhance_prompt`. Test enhanced prompts may be created to exercise that flow, labelled as test fixtures.
    3. Matched database objects contribute both reference images and descriptions, with provenance. A VLM composes a model-specific final prompt from the references and the prompt. FLUX.2 Klein and Qwen-Image-2.1 take natural language. Earlier Ideogram versions used their own JSON prompt format, so Ideogram waits for the weight release.
    4. Use the Qwen3.5-2B planner to extract objects, then match them by embedding with a configurable threshold; no keyword matching.
    5. Connect generation to the existing verify/correct pipeline behind a selectable option. A generation-only run comes first, to inspect raw outputs before and after editing.
    6. When a model's reference limit is exceeded, keep references by match score and record the dropped ones. Never drop a mandatory object; refuse when the mandatory objects do not fit.
    7. Gemini is also a cloud generator.
    8. Ideogram 4.5 gets an interface and adapter design only, until real weights exist.
  - **Second round (2026-10-01):**
    1. The final-prompt VLM is configurable: Qwen3.5-2B by default, Gemini optional, never an automatic fallback.
    2. A request may name its generator; otherwise the profile default applies. A failure is reported, never silently rerouted. Qwen-Image-2.1 is the default for both generation and editing.
    3. Output size, `n`, seed, steps and guidance come from the request, with per-model profile defaults. Only one heavy model is resident on the GPU at a time. Several images per request are allowed where supported.
    4. The PM builds a small synthetic object/reference test set first; the user will send real test data later.
    5. Acceptance uses automatic VLM verification against the prompt and references, plus an automatic object-identity metric. Visual review is done by the PM and agents, recorded as agent-reviewed, because the user may be away.
    6. The Gemini budget for this feature is 20 calls.
  - **Third round (2026-10-01):**
    - Best-image selection is automatic by default. The response returns every candidate ranked with scores and reasons, and `selection: manual` returns the list without proceeding.
    - The new feature uses its own profile; the existing correction defaults stay unchanged.
    - After a live qualification that also counts reference positions in the prompt budget, Qwen-Image-2.1 references are enabled for both generation and correction editing. Decision 73's deferral then ends.
    - `n` defaults to 2, with no product maximum. Requests remain bounded by validated deadlines, queue backpressure and one-heavy-model GPU residency.
- **Capability-restriction audit (user request, 2026-10-01):** the user suspects that some steps were marked `unsupported` or restricted without justification, for example Qwen references in correction. Two read-only auditors run in parallel, one per family, with split scopes. The PM consolidates and verifies their findings before any change. Result: [R2_CAPABILITY_AUDIT_REPORT.md](R2_CAPABILITY_AUDIT_REPORT.md), with seven D items (Gemini cap of 4 and unevidenced advertisement, missing snapshot/safetensors loaders, the dead "reference-rights gate", Linux live refusal without a containment task, two PM-only rules, knowledge 501 routes) and seven weak C items, Qwen correction references first. Nothing changed; remedies await the user's decision.
  - **User decision 105 (2026-10-01) on the audit remedies:**
    1. Approved: right after B3 integration and before P4, lift the Gemini reference ceiling to the documented limit with override tests (D1), and remove the dead reference-rights branches and stale text (D4).
    2. Approved: fold the Qwen-Image-2.1 reference qualification, including reference prompt-position counting, into P4.
    3. Schedule the editor loader layouts (D3) and the Linux containment (D5) inside Plan R2, before P4. Linux live work is reported `not_run`; everything testable on Windows is tested there.
    4. Create tracked tasks for the two PM-only rules (D6) and the knowledge 501 routes (D7).
  - **User decision 106 (2026-10-01), follow-up answers:**
    1. D3 loaders: download no new model artifacts. Diffusers, SGLang and vLLM-Omni already load the standard safetensors layouts, so the adapters build on those supported loaders (for example `from_pretrained` and `from_single_file`). Tests use synthetic safetensors fixtures on the CPU; live loading of an absent layout is `not_run`.
    2. Gemini reference-influence evidence (D2): at most 6 calls from the R2 budget of 50, with no automatic retry.
    3. Planner binding (N044): extend the wire contract and ledger with explicit attribute-to-entity bindings. Span inference stays as a cross-check, Qwen3.5-2B stays the first planner, and no score gain is promised.
    4. Missing-object placement and host-region planning (decision 77, audit C2): inside Plan R2, after WP8 (P7) and before the P8 Astra audit.
  - **User decision 113 (2026-10-01), answers before a long absence:**
    1. **Live GPU work while the user is away** (P4, P6, P7 on the 8 GB laptop GPU):
       - allowed, one live run at a time with one model;
       - no heavy CPU job alongside it;
       - about **5 minutes of cool-down** between runs.
    2. **TLS:** keep the keyed-run refusal when `httpcore` or the root logger could emit DEBUG. This was the PM decision pending review; the user has now confirmed it.
    3. **Old September worktrees:** delete only those whose HEAD is already in main and that have no uncommitted tracked changes. Keep and report the rest.
       - Result: only `b3-wp8-prereqs-20260928` qualified and was removed.
       - Kept, because their HEAD is in main but they hold uncommitted tracked edits that differ from main:
         - `b3-loopback-security*`: 16 files;
         - `qwen21-preflight*`: 20 files;
         - `ci-recovery`: 2 files.
       - Kept: `d62-flaky`, which is not a Git worktree.
       - The scratch trees of the kept worktrees were purged under decision 109, freeing about 1.5 GB.
    4. **Lean delivery,** added to AGENTS.md and CLAUDE.md section 13 and to every implementer agent definition:
       - the implementer self-reviews against the single-pass checklist before handoff;
       - repository docs are updated once, by the accepted attempt or by the PM at integration;
       - the handoff is about one page, with the details in the task file.
  - **User decision 112 (2026-10-01):**
    1. Tier 3 now allows **4** Opus 5.5 attempts, up from 3, in both modes. TLS Attempt 5 is tier 3, attempt 1 of 4.
    2. The **single-pass review** protocol is added to AGENTS.md and CLAUDE.md section 13, and to the `opus-qa-high`, `sonnet-qa-high` and `sonnet-qa-medium` definitions:
       - the first review is exhaustive, with a coverage table;
       - every finding carries a step-by-step reproduction or a full reasoned code path, a named wrong outcome and a minimal fix;
       - only proven P0-P2 findings block;
       - the PM triages and merges the findings into one fix list;
       - a re-review covers only the delta;
       - non-P0/P1 issues that the first review missed in unchanged code become residuals and do not consume the implementer's ladder budget.
    - What prompted it: the user observed that reviewers found scattered, sometimes trivial bugs round after round, causing long fix loops (D2 reached Attempt 8, TLS Attempt 5). The user judged these failures as review misses rather than developer mistakes.
  - **User decision 111 (2026-10-01):** remove redundant workflow steps that cost time without improving results. The PM audited the R2 workflow and added "No redundant verification" to AGENTS.md and CLAUDE.md section 13. Four redundant patterns were observed:
    - every reviewer reran the author's full 11-12 file focused suite, ruff and mypy on hash-identical bytes;
    - every attempt reran all earlier reviewers' probe suites after they had become tracked tests;
    - wording-only P3s consumed implementer attempts and tier escalations (D2 reached tier 4 partly on wording);
    - both reviewers re-reviewed every narrow P3 fix.
  - **User decision 110 (2026-10-01):** keep mutation testing targeted. It is now in AGENTS.md and CLAUDE.md section 7.
    - Implementers write mutants only for the changed lines and fixed findings (about 3-10). They replay an old mutant only when its target code changed.
    - Reviewers do not rerun the author's full runner; they sample the author's results and add at most 3 mutants of their own.
    - Mutants run only against focused tests, with no broad replays and at most 2 workers.
    - What prompted it: repeated wholesale replays of every earlier attempt's mutant sets cost hours and kept the laptop fan running.
  - **User decision 109 (2026-10-01):** delete temporary files as soon as their work is finished.
    - Added to AGENTS.md and CLAUDE.md section 6, and to the agent prompts.
    - What prompted it: on drive D, free space fell from about 325 GB to about 190 GB.
      - Review mutant copies, pytest basetemps and integrated worktrees had grown `.tmp` to about 74 GB.
      - The PM cleanup on 2026-10-01 removed about 48 GB in its first pass: the integrated d3, d5 and pm-d1d4 worktrees, and the D2 mutant copies. Their reports were kept under `.tmp/pm-archive/`.
  - **User decision 108 (2026-10-01):** the user is away for a long time and delegates decisions to the PM.
    - For a hard, high-impact decision where real doubt remains after the PM's own analysis, the PM may consult an advisor, one consultation per decision: Codex Astra (`gpt-6-astra`) first, as the user prefers, then Fable 5.1.
    - Advisor answers are advisory input, not user decisions.
    - Every such choice is logged as "PM decision pending user review" and listed in the final report.
    - End-to-end testing stays at P7 (WP8), after P4-P6.
  - **User decision 107 (2026-10-01), answers to the PM's pending questions:**
    1. P3-A2-3: block it. The B3 test mode must refuse a CA located in another run's `.tmp/*/.secrets` and accept only the current run's own credential root. This is a new small task, queued after the TLS qualifier.
    2. D2 live calls run on Windows first. The H200 is not connected yet. The user expects Linux to behave the same for the Gemini calls.
       - PM caveat: the evidence loader re-encodes the reference PNGs and compares them byte for byte. A Linux host whose image codecs differ would therefore refuse the Windows evidence (fail-closed) and need its own qualification.
       - Run `--host-check` on the H200 once it is connected, before relying on the evidence there.
    3. Deletions approved:
       - the `wp13` worktree;
       - the npm leftover `.codex-JQ6LwBuE`;
       - the integrated worktrees (`pm-d1d4`, `d3-loaders`, `d5-linux-containment`), only after the push and green CI.
    4. PM decisions approved:
       - the D2 portable evidence loader;
       - wiring B3 TLS consumer validation;
       - TLS sanitisation at the transport boundary instead of global logging mutation;
       - D3 (2) and D5 (5) P3s kept as residuals for one later small task rather than a tier-4 escalation.
  - **Audit remedies in progress (2026-10-01):**
    - The PM did D1 and D4 directly on branch `pm/d1d4-20261001`, commit `72b4a5f`; see [R2_D1_D4_PM_TASK.md](R2_D1_D4_PM_TASK.md).
      - **First GPT-6.1 Sol cross-family review (agent-reviewed): NOT READY, no P0/P1.** Findings: the 14-image limit belongs in the protocol-bound class, not artifact-bound; `docs/editors.md` contradicted itself on the rights gate; the N018/N027 index rows were not updated; the CI skip guards were broader than genuine absence; the B3 overlap was not proven.
      - The PM fixed all four in `4c2a6d6` (branch) and `7f9ab81` (main). The narrow Sol 6.1 re-review returned READY for both.
      - Merged into main as `3533e93`.
      - Canonical full suite on the merge: 5,339 passed, 31 skipped (symlink privilege, platform guards), 1 failed. The failure was `test_qwen21_routes.py::test_reference_enabled_qwen_route_is_refused_for_correction`, which still matched the pre-D4 refusal text. The PM fixed that match; the file passes 23/23. Ruff and mypy are clean.
    - D2 (Gemini reference evidence; [brief](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md); the PM runs the at-most-6 live calls afterwards), D3 (loader layouts) and D5 (Linux containment) each run as GPT-6.1 Sol tier-2 Attempt 1 in their own worktrees (`codex/d2-gemini-refs-20261001`, `codex/d3-loaders-20261001`, `codex/d5-linux-containment-20261001`).
    - The TLS-aware B3 qualifier brief is ready ([R2_B3_TLS_QUALIFIER_TASK.md](R2_B3_TLS_QUALIFIER_TASK.md)) and starts when an agent slot frees.
  - **CI run 36815978732 on `87b5ee5` failed (both OSes):**
    - 14 errors in `test_qwen_prompt_preflight.py` and 7 failures in `test_qwen_prompt_mutations.py`. Both need the ignored Qwen processor directory, which a clean checkout lacks.
    - windows-latest only: `test_p2_two_concurrent_contexts_never_cross` raised `SecretLoadError`. It ran 64 loads on 8 threads, and each Windows ACL check starts a PowerShell probe bounded at 5 s, which the hosted runner exceeded.
    - PM test-only fix:
      - the preflight `counter` fixture and the mutation module now skip only when that processor directory is absent;
      - the concurrency test now interleaves 16 loads on 4 threads, with the same alternating-context assertion.
    - Locally, with the processor present, the three files pass: 229 passed, 1 symlink skip. Ruff is clean.
    - The production ACL probe and its timeout are unchanged. The skip branch is exercised only by CI, and the next push reads CI once.
    - Corrected after review in `7f9ab81`:
      - `tests/support/artifact_presence.artifact_absent` uses `lstat`, so only `FileNotFoundError` skips; a regular file or dangling link fails;
      - the B3 test holds both contexts at a bounded barrier at the load boundary.
  - **Audit-remedy review results (agent-reviewed):**
    - D5 Attempt 1: GPT-6.1 Sol and Opus 5.5 both NOT READY.
      - P1: a failed launch is reported as verified cleanup.
      - P1/P2: the guardian exits with cleanup unresolved.
      - P2: lost setup-error reasons, a stop that overruns its deadline, unpinned proof checks, and missing runner call-site configuration tests.
      - GPT-6.1 Sol Attempt 2 is running.
    - D2 Attempt 1: GPT-6.1 Sol NOT READY with three P1 findings.
      - A second ledger or a reset reopens the six-call budget.
      - The four-reference matrix varies only slot 1.
      - The D2 implementation hash omits the ledger's imports.
      - The Opus 5.5 review is running. No live Gemini call has been spent.
    - D3 Attempt 1: GPT-6.1 Sol and Opus 5.5 both NOT READY (P1: a tied-embedding Klein text encoder is refused; P2: VRAM untested, four surviving guard mutants, no stale-evidence inventory, Qwen ComfyUI provenance, no qualification path). Sol Attempt 2 fixed them; fresh Sol 6.1 re-review running, fresh Opus re-review queued.
    - D5 Attempt 2 (Sol): the fresh Opus re-review found every Attempt 1 P1/P2 resolved, but a new P1: an error before any guardian exists wedges the adapter for good. The fresh Sol re-review found a new P1: a failure stream can be recertified by a later `done` frame, and the stop deadline is still rebuilt. Both were NOT READY. Attempt 3 is with Claude Sonnet 5.5, the tier-2 second model.
    - D2 Attempt 2 (Sol): the fresh Sol re-review was NOT READY. P1: correlated A/B inputs let a model that reads one slot qualify four. The fresh Opus re-review was NOT READY with two P2s: a zero-cost failure locks D2 for good, and the evidence binds to OS file identity. Attempt 3 is with Claude Sonnet 5.5; its matrix is a baseline plus one single-slot intervention per slot, 5 calls with 1 reserve.
      - **PM decision (2026-10-01, conservative and reversible, pending user review):** the D2 evidence loader checks only portable ledger facts: instance ID, recorded call count and witnesses. The OS file-identity check stays on the execution path, so evidence produced on the dev host stays usable on a separate correction host (AGENTS.md section 8).
    - TLS qualifier Attempt 1: GPT-6.1 Sol and Opus 5.5 both NOT READY.
      - P1 (Sol): an endpoint-controlled `error.code` can reflect a token into failure artifacts.
      - P1 (Opus): a B3 correction consumer never validates the TLS report, while the docs claim it does.
      - P2 (Opus): no test guards TLS verification on the Images Edit SDK client.
      - **PM decision (2026-10-01, conservative, pending user review):** wire B3 consumer validation rather than narrow the docs.
      - Sol Attempt 2 is running.
    - CI run 36820699281 on `1a32a6e`: success on windows-latest and ubuntu-24.04.
    - Later attempts (2026-10-01):
      - **D2 Attempt 4** (Sonnet 5.5, final tier-2 attempt): nonce palette, ledger-row membership and POSIX path. The fresh Opus 5.5 re-review is READY with four P3s: overstated "without decoding" wording, a lock read bound that is not a bound, a possibly lingering probe file, and unrecorded cross-host encoder determinism, which needs a CPU check on each target host before spending. The GPT-6.1 Sol re-review accepts every earlier P1/P2. It is NOT READY under the Configuration audit gate on three P3s: an unbounded lock read, an uncleaned probe on unlink failure, and the surviving preflight mutant v8 wrongly called equivalent. Tier 2 is spent, so D2 Attempt 5 (Opus 5.5, tier 3, attempt 1) finished as a narrow fix of all seven P3s. The author reports that both v8 and the lock-slice mutant die and the focused suite has 500 passed. The fix bumps the schema to 5, adds `image_codecs` provenance and adds a zero-cost `--host-check` mode; the Windows `comparison_sha256` is `eb6e23a9...`. The GPT-6.1 Sol review is READY with two documentation P3s: a "one-in-1680" wording that applies to the whole baseline rather than one quadrant, and a host-check sample described as universal. Sol independently reproduced the Windows `comparison_sha256`. The fresh Opus 5.5 review is also READY, with two new P3s.
        - P3-1: the codec identity is first built and validated after the paid calls, so an odd version string could fail after spend.
        - P3-2: two audit claims have no killing test.
        - These and Sol's two wording P3s touch the evidence-hashed module, so D2 Attempt 6 (the same Opus 5.5 implementer, tier 3, attempt 2) landed all four before the freeze.
        - The narrow Opus delta review is READY with two P3s:
          - the implementation hash and the report build and write still run after the spend, outside the `failure.json` handler;
          - a missing non-`ValueError` codec test.
        - The narrow GPT-6.1 Sol review is NOT READY on one P3 audit blocker: `_new_ledger()` commits a durable write before the codec preflight.
        - PM decision under 108: land all three before any live call. D2 Attempt 7 (tier 3, final attempt 3) is running. If it fails review, D2 goes to tier 4.
      - **D3 Attempt 4** (Sonnet 5.5, final tier-2 attempt): refuses identical NaN aliases and pins the Qwen F32 VAE. The GPT-6.1 Sol review is READY with one P3: a test docstring states the tie behaviour backwards. It verified 54/54 author mutants and 4/4 of its own killed, 297 focused tests passed, and the 18-file regression had 658 passed and the 6 known `.venv` failures. The fresh Opus 5.5 review is also READY, with two P3s and one measured P4 startup risk. The PM re-verified 29/29 hashes, committed `5569b35` and merged it into main. The canonical full suite on the merge had 5540 passed, 31 skipped (symlink privilege, Linux-only, profiles without an editor) and 0 failed in 763 s. Open P3s are recorded in `implementation-notes.md`.
      - **D5 Attempt 6** (Opus 5.5, tier 3, attempt 2) finished all five A5 fixes. The GPT-6.1 Sol review accepts A5-N1 to A5-N4 but is NOT READY on two findings.
        - P2 A6-N1: CPython 3.12.10 `socket.send_fds` drops its `flags` argument (the PM verified this in the installed stdlib `socket.py:554-560`), so `MSG_DONTWAIT` never reaches `sendmsg` and A5-N5 stays open.
        - P3 A6-N2: N050 states a 64 KiB control cap where the source has 128 KiB.
        - The Opus review was skipped for economy. D5 Attempt 7 (the same Opus 5.5 implementer, tier 3, final attempt 3) finished as a narrow fix. `_send_fds` now calls `sendmsg` with `MSG_DONTWAIT` directly. A socket-level spy test covers it, and an owned-subprocess Linux full-queue test (60 s hard timeout) was added. N050 now states 128 KiB. Author results: 581 focused tests passed (plus 1 known launcher failure) and 161 mutants were killed with 4 equivalent survivors. Fresh GPT-6.1 Sol and Opus 5.5 reviews ran in parallel; if either is NOT READY, D5 goes to tier 4 (Astra/Fable).
          - Sol: READY for source integration, no new P0-P3. Only the seven flagged files changed, within the two findings.
          - Native Linux kernel acceptance stays BLOCKED until Ubuntu CI runs the skip-guarded Linux cases.
          - The fresh Opus 5.5 review is also READY, with five nonblocking P3s that are kept as residuals under decision 107.
          - The PM verified 27/27 hashes and committed `9de1983` on the D5 branch, then merged it into main after D3. Only append-only documentation conflicts occurred, and both sides were kept.
          - Canonical checks on the merge:
            - ruff, format and mypy (win32 and linux) pass.
            - The full suite has 5972 passed, 44 skipped and 0 failed in 668 s. The native-launcher test that fails in the worktree passes here.
            - The three Linux real-process tests skip locally and await Ubuntu CI.
          - **Push `9cadc55` (D3 + D5), CI run 36861525344: failure on both OSes.**
            - All 66 failures are in `tests/unit/test_editor_safetensors.py` (D3). 58 were `ModuleNotFoundError: transformers`, because `requirements-editor.txt` did not pin the Transformers version the editor lock already had. 8 were the loader's offline-flag refusal, because the tests relied on the shell's `HF_*_OFFLINE` variables.
            - The PM fixed both directly: the `transformers==5.17.0` pin and an autouse offline-flag fixture. Locally, 202 tests passed with the flags removed, and `pip check` was clean.
            - Ubuntu ran every `test_linux_process_ownership.py` case, with 0 skipped and none failed. This includes the real-kernel full-queue, SCM_RIGHTS and subreaper cases. It is the first Linux CPU CI evidence for D5 and covers process ownership only, not live GPU qualification.
          - **Push `d861098` (CI fix): CI success on windows-latest and ubuntu-24.04.** The integrated worktrees d3, d5 and pm-d1d4 were then removed under decision 107. Their cited reports are archived in `.tmp/pm-archive/`.
      - **D2 Attempt 7** (Opus 5.5, tier 3, final attempt).
        - The fresh Opus 5.5 review is READY, with three P3s: SQLite `-wal`/`-shm` sidecars from the `mode=ro` snapshot; a report that can coexist with `failure.json`; optional rebinding after the ledger opens.
        - The fresh GPT-6.1 Sol review is NOT READY, on three P3s:
          - N2, an audit blocker: a cancellation during `_record_spent_failure` replaces the primary post-spend error and skips `failure.json`, so audit row Q:205 is false;
          - N1: the same sidecar wording issue;
          - N3: the inherited invocation-lock unlink can mask the primary error.
        - Sol's Codex session ended with "model at capacity" after the report was written; the report is complete.
        - Tier 3 is spent, so **D2 Attempt 8 is tier 4: Codex GPT-6 Astra, one narrow attempt** on N2, N3 and the sidecar wording, with optional atomic report handling. Fable 5.1 remains as the second tier-4 attempt. No Gemini call has been spent.
      - **D2 Attempt 8** (Astra, tier 4):
        - Reviews:
          - Fresh Opus 5.5: **READY** with P3 notes NB-1 to NB-7.
          - Fresh GPT-6.1 Sol, delta-only: **READY**, no blocking finding.
        - The PM verified 24/24 manifest hashes with no delta outside the manifest, committed `8ac3c0e` on the D2 branch and merged it into main.
          - Documentation conflicts were resolved by keeping both sides, except two cases:
            - the first `docs/editors.md` paragraph kept main's wording;
            - the N018 index row took D2's text.
        - PM integration changes:
          - NB-1 (call-loop cancellation coverage) is promoted to the tracked test `tests/unit/test_gemini_reference_cancellation.py` (2 passed).
          - The D2 hash scope (`gemini_reference_smoke.py` module list) adds `editor_safetensors.py` and `linux_process_ownership.py`. They are new transitive imports from the D3 and D5 merges, which the full suite caught: 3 failures in `test_evidence_hash_scopes.py`.
        - Canonical checks on the merge:
          - ruff, format, and mypy for win32 and linux all pass.
          - The full suite gave 6202 passed, 44 skipped and 3 failed (the scope gap above) in 811 s.
          - After the fix, the scope and D2 files gave 275 passed.
        - NB-2 to NB-7 and Opus P3-3 remain P3 residuals.
        - Live D2 (at most 6 Gemini calls on Windows) follows after the push and green CI.
      - **TLS qualifier Attempt 4** (Sonnet 5.5, the final tier-2 attempt) is finished.
        - It replaces the A3 logging guard with sanitisation at the transport and data boundary.
        - Author results: 836 passed, 31 new mutants all killed, and 22 of 23 Opus A2 broad mutants killed (N5 is equivalent). The PM stopped the broad replay because of laptop heat; N6 and N7 are `not_run`.
        - The PM asked the agent to stop the broad replay because of laptop heat.
        - **PM decision (2026-10-01, conservative, pending user review):** keep the author's new refusal. A keyed run refuses to start while `httpcore` or the root logger would emit DEBUG, because those loggers write raw response heads below any wrapper.
        - The fresh GPT-6.1 Sol review is NOT READY, with two P1s:
          - a malformed chunked HTTPS body exposes reflected credentials through exception chains (`images_edit_qualification.py:1400,1412`);
          - DEBUG enabled after the preflight still exposes raw response heads (`:1387`).
          - Sol also saw one focused test fail in the full run that passes in isolation.
          - Its cleanup was blocked by policy, so the PM removed its scratch (about 1.3 GB).
        - Tier 2 is spent, so **TLS Attempt 5 is tier 3: Opus 5.5, attempt 1**, limited to at most 2 pytest processes.
      - **D2 live (cloud_live, Windows, 2026-10-01).**
        - Preconditions:
          - CI run 36889490078 on `150859e` is green.
          - `--host-check` gives `comparison_sha256` `eb6e23a9…`, as expected.
        - Provisioning: **D2 canonical ledger instance `9181797ece45449f9fbe7c4296862881`** at `.tmp/gemini-call-ledger.sqlite3`.
        - Matrix run: `runs/d2-reference/matrix`.
          - Result: `passed=false`, `exercised_reference_count=0`, ledger used 0 → 1. The baseline call ended the run.
          - Model `gemini-3.1-flash-lite-image`, SDK `google-genai-2.23.0`, nonce `af46f3f7…`, candidate `423a4da7…`.
          - Expected fractions were `[1,0,0,0]`. In the baseline, only the top-left quadrant followed its reference.
        - PM visual inspection (agent observation, not a metric), against the baseline palette (dark, yellow, green, white):
          - top-left: dark, as expected;
          - top-right: gray, the source colour, instead of yellow;
          - bottom-left: yellow (reference 2) instead of green;
          - bottom-right: green (reference 3) instead of white;
          - the white reference 4 does not appear.
        - The adapter labels every image in the interleaved input: `IMAGE ROLE: SOURCE`, then `REFERENCE:reference-N` with its quadrant sentence. ~~So this is a provider ordering/binding failure, not a missing label.~~ **Corrected 2026-10-02 by research note [N051](../docs/note/N051-d2-gemini-reference-root-cause.md):** the request was reconstructed offline and hash-matches the report. The labels were bound, and reference colours 1-3 appear in order but spatially shifted, with reference 4 absent. The adapter and fixture are not at fault (high confidence). Most probably the model failed the four-way spatial assignment; the model card lists left/right confusion. A per-call image cap is not ruled out (low-medium confidence, one sample). It is not an ordering failure.
        - Outcome: the evidence fails closed and grants **0** ordered references. Gemini keeps no qualified multi-reference capability.
        - What was not done:
          - No retry, by rule.
          - The documented rules forbid both a matrix restart and a diagnostic after an early stop.
          - Five D2 calls remain under decision 106. They cannot be spent without a new user decision (for example a new fixture revision, or fewer slots).
          - R2 Gemini spend is now 1 of 50 for D2. **Returned to the user.**
      - **Planner binding Attempt 2** (GPT-6.1 Sol, tier 2, Sol attempt 2 of 2) addresses all four A1 findings. Manifest `.tmp/pb-a2/candidate-manifest.json`, 59 hashes.
        - Author results:
          - 278 distinct focused cases pass;
          - 10/10 targeted mutants are killed;
          - flake8, ruff and mypy pass.
        - Configuration audit: None, because no operational value changed.
        - The fresh GPT-6.1 Sol delta review is NOT READY.
          - 59/59 hashes match, and 217 tests in the four delta files pass.
          - Three fixes are confirmed: service-rebuild provenance, duplicate mentions, and the fresh mutant evidence.
          - One P2 remains, reproduced: `scripts/wp13_planner_score.py:166`. Omitting item evidence still bypasses v3 inference validation, so the score can be a false `strict_complete`.
        - The first exhaustive Sonnet 5.5 cross-family review of the whole branch is NOT READY.
          - 59/59 hashes match.
          - The legacy differential on 51 frozen replies is byte-identical.
          - 406 tests passed and 1 was skipped (the grammar converter is absent).
          - Findings:
            - SQ-1 (P2, reproduced): the scorer demands gold endpoints outside the relation span, which the ledger refuses by design. Ten frozen relation items therefore score `failed` on v3 but `unscorable` on legacy.
            - SQ-2 (P3): in-word substring ambiguity refuses valid ledgers. Kept as a residual; P5 measures its rate.
            - SQ-3 (P3): two of three reviewer mutants survive.
            - SQ-4: contract and notes wording.
        - **PM decision (2026-10-02, conservative, pending user review):** keep the ledger's refusal of explicit endpoints outside the reply span, and make the scorer expect only the gold endpoints that the span can express. The open user question: should the ledger accept a superset such as `[cup, table]` for `on the table`?
        - **Planner binding Attempt 3** (Sonnet 5.5, tier 2, attempt 3) is finished. It fixed Sol P2, SQ-1, SQ-3 and SQ-4 in one pass.
          - The scorer fix touches only `_validate_actual` and `_binding_result`. 21 new tests were added.
          - Author results: 382 focused tests passed, 6/6 targeted mutants killed, ruff, flake8 and mypy pass.
          - Manifest `.tmp/pb-a3/candidate-manifest.json`, 74 entries. Configuration impact: None.
          - A fresh GPT-6.1 Sol delta review is running. A second fresh Claude delta review follows, because these are P2 fixes.
      - **Integration (2026-10-02).**
        - TLS Attempt 6 was accepted with two READY reviews (fresh GPT-6.1 Sol and Opus 5.5) and merged as `c5d3ad0`. Merge checks: flake8, ruff, format and mypy pass; full suite 6577 passed, 44 skipped, 0 failed.
        - CI run 36906346763 failed on Ubuntu. Five new runner-level tests drive the real Windows-Job runner, which refuses on Linux, and Windows was cancelled.
        - The PM fixed this in `6198236`: the tests carry the existing Windows-only marker, and a lesson was added.
        - Planner binding Attempt 3 was accepted with two READY delta reviews (fresh GPT-6.1 Sol and Sonnet 5.5) and merged as `1e739e3`. Full suite: 6702 passed, 44 skipped, 0 failed.
        - Both were pushed with `6198236`. CI run 36911754884: Ubuntu succeeded, but Windows was cancelled at the 40-minute job timeout. The TLS tests (real loopback TLS listeners and deadline waits) took the Windows job from 30.5 to more than 40 minutes.
        - **PM decision (2026-10-02, reversible, pending user review):** raise `timeout-minutes` from 40 to 60 in `.github/workflows/cpu-ci.yml`. A follow-up should profile and shorten the slow TLS tests without weakening them.
        - CI run 36916907877 (`96201ef`): Windows passed in 35.4 min. Ubuntu failed 1 of 6612 tests: `test_candidate_reject_handoff_starts_exhaustion_after_previous_owner_exits` flaked because it bounded a cross-thread wait by 100 `asyncio.sleep(0)` turns. The PM replaced that loop, and the same pattern in the candidate-start test, with a 5 s monotonic deadline (test-only change; the file passes locally, 40 tests). A lesson was added.
      - **P3-A2-3 CA block** (decision 107 item 1; GPT-6 Luna, tier 1). Attempt 1 refuses CAs under other runs' `.tmp/<run>/.secrets`.
        - Sonnet 5.5 review: PASS, with notes.
        - GPT-6.1 Sol review: NOT READY. P2, reproduced: an outward junction erases the `.secrets` spelling, so the CA is accepted. P3: a `\\?\` spelling bypasses the shared resolver.
        - Attempt 2 (Luna, attempt 2 of 2) is running with the merged list:
          - check both the lexical and the resolved path;
          - refuse device-path spellings with a fixed error;
          - make the docs precise.
        - Residuals: hard links and copies (a location policy cannot see provenance), and nested `.secrets`.
        - Attempt 2 delta reviews:
          - Sonnet 5.5: PASS. 56 probes; its residual R1 is a missing tracked test for project and active-run outward junctions.
          - GPT-6.1 Sol: NOT READY. P2, reproduced at `outbound_tls.py:124`: the Windows-equivalent spellings `.secrets ` and `.SECRETS...` bypass the new lexical guard.
        - Tier 1 is spent, so **Attempt 3 is tier 2: GPT-6.1 Sol, attempt 1**. It applies Windows-equivalent component normalization and adds the R1 tests.
        - Attempt 3 reviews:
          - Sol: READY.
          - Opus 5.5: NOT READY.
            - F1 (P2): Linux mypy rejects `WinDLL`/`get_last_error`.
            - F2 (P3): another run's `.secrets` that is itself a junction to a public directory.
        - **Attempt 4** (GPT-6.1 Sol, tier 2, attempt 2):
          - It fixes F1 with `sys.platform` guards and strips `\\?\` prefixes on both operands.
          - F2 is a documented residual. PM decision pending user review: location policy, no code fix.
          - Author results: 284 passed, 4 skipped; mypy linux and win32 pass; 3/3 mutants killed; manifest 56 entries, verified by the PM.
          - The PM purged about 0.35 GiB of scratch.
          - Delta reviews by a fresh Sol 6.1 and Opus 5.5 both returned READY, with no P0-P2 finding.
          - **Accepted.** The PM added root-side prefix test cases, which kill Opus mutant M-R1, and removed a stray blank template from the task file.
          - Merged into main as `b9cef6a` (plus format fix `0d504e8`). PM integration on Windows: flake8, ruff and format clean; mypy win32 and linux pass (153 files); full suite 6738 passed, 47 skipped, coverage at least 85%, 27:48. CI for `ee51ffa` (the flaky-test fix) is green on both OSes. The TLS and planner worktrees were removed and their reports archived under `.tmp/pm-archive/`. Only ACL-locked empty directories remain.
          - Residuals F2 (PM decision pending user review), mixed UNC spellings and test junction teardown are recorded in [R2_P3A23_CA_BLOCK_TASK.md](R2_P3A23_CA_BLOCK_TASK.md).
      - **Stale-evidence inventory (PM, read-only, `DONE`):** [R2_STALE_EVIDENCE_INVENTORY.md](R2_STALE_EVIDENCE_INVENTORY.md).
        - Every bound digest matches its file. Exception: two example knowledge profiles point to a missing example JSON (P3).
        - No editor listener or Images Edit route composes on `0417ab4`: 71 failures across 28 profiles, because the hash scopes changed.
        - P4 must regenerate the 13 `configs/dev.yaml` editor reports: SDXL ×3, FLUX ×4, Qwen ×4, Qwen 2048 ×2. Historical runs stay untouched.
        - VLM and SAM are left to P5.
      - **P4 plan (read-only Plan agent, 2026-10-02).** P4 splits into two parts:
        - **P4a, CPU tooling:** Qwen references in the correction budget and the evidence; the D3 identity check; the SDXL service CLI and the manifest helper; the checkers promoted to `scripts/`.
        - **P4b, live run:** the 13 reports in the order SDXL, FLUX, Qwen 2048, Qwen 1536 with references, with 5-minute cool-downs. Estimated 1.7 h of GPU time.
        - **PM decisions pending user review (away policy, reversible):**
          1. "Count reference positions in the prompt budget" means the existing RoPE-frame counting plus `position_budget` evidence fields. The 2,048-token text cap and the prompt contract revision are unchanged. The alternative, a new prompt revision that charges references to the text cap, is left for the user.
          2. The Qwen 1536 listener starts at N = 3 references and steps down on thrash. The 2048 listener keeps references disabled.
          3. Only the 13 `dev.yaml` reports are in scope. Example and evaluation profiles stay historical.
        - **P4a Attempt 1 is done:** Opus 5.5 xhigh, tier 3 attempt 1, worktree `.tmp/worktrees/p4a-tooling-20261002` (base `a1a9aba`). Task file: [R2_P4A_QUALIFICATION_TOOLING_TASK.md](R2_P4A_QUALIFICATION_TOOLING_TASK.md).
          - Implemented: Qwen references counted in the correction budget at all three call sites; `position_budget` evidence; `editor_package_identity_v1` on FLUX and Qwen reports, with loaders refusing a foreign package; the `sdxl-service-qualification` and `editor-live-smoke-manifest` CLIs; both checkers under `scripts/`.
          - Author results: 690 + 817 focused tests passed, 10/10 mutants killed, lint and mypy (win32 and linux) clean. The PM verified the 48-entry manifest.
          - Stale effect: the 13 editor reports plus the D2 Gemini report.
          - Reviews of Attempt 1:
            - GPT-6.1 Sol: NOT READY. R1 package gate compares labels only; R2/R3 checker reads an oversized file first and has a YAML-cycle crash; R4 manifest writer uses the correction pixel limits.
            - Fresh Opus 5.5: no P0-P2. It rates R1-R4 as P3, because no path yields a false pass or wasted GPU time. New P3 items: F1 (checker HTTP gate), T1-T3 (test gaps, mutants survived) and wording N1/D1/D2. The square lower bound was proven by an exhaustive sweep.
          - **PM triage:** all items are P3. They are fixed in one follow-up before the P4b freeze, because the files are in hash scopes. The original implementer was resumed with the full list, including renumbering its note to N052. One fresh cross-family reviewer will check the delta.
          - PM integration note: its research note is numbered N051, which collides with the D2 note on main, so it will be renumbered N052.
      - **D7a Attempt 1 is done:** 335 tests passed, 10/10 mutants killed, lint and mypy clean; manifest of 36 entries verified. Reviews of Attempt 1: both NOT READY.
        - Sol: SOL-D7A-01, the freeze conflict check reads the current head instead of the snapshot; SOL-D7A-02, staleness shown on a truncated listing. Opus disputes both as P3, and the PM agrees.
        - Opus: OPUS-D7A-01 (P1, reproduced). Resolving a conflict whose loser is still linked from an active record, for example an asset's `assertion_ids`, breaks every later index build with no repair path, and a later freeze can select superseded evidence.
        - **PM decision pending user review (conservative, reversible):** refuse that resolution with 409 `conflict_loser_referenced` instead of cascading, and re-check the snapshot scope at freeze. **Question for the user:** refuse (current) or cascade to the dependent records?
        - Attempt 2 (GPT-6.1 Sol, the second Sol attempt) ran with one triaged fix list: P1, both P3s, two test gaps, the `assert` and the docs.
        - Attempt 2 delta reviews:
          - Fresh Sol: READY, with SOL-D7A2-01 (P3, latent): a changed active assertion is not compared at freeze.
          - Opus: NOT READY, OPUS-D7A2-01 (P2, reproduced, a regression). The new check refuses even an unlinked loser whenever the active graph is already invalid.
        - **PM decision pending user review:** refuse with `conflict_loser_referenced` only when the pre-write graph passes and the post-write graph fails. When the graph is already invalid, refuse with a separate fixed code, `active_graph_invalid`.
        - Residual follow-up: `decide_review` approves records whose links are inactive; this is unchanged code.
        - Attempt 3 (Sonnet 5.5, tier 2 attempt 3) ran with the P2 fix, the P3 fix and the docs: 205 tests passed, 5/5 mutants killed, manifest of 36 entries.
        - Attempt 3 delta reviews: fresh Sol 6.1 READY (36/36 hashes, 59 selected tests passed); fresh Opus 5.5 READY. Both fixes confirmed.
          - Opus non-blocking finding OPUS-D7A3-N1 (reproduced): once `decide_review` approves a record linked to a draft that is later rejected, the graph is invalid and every conflict resolution, including a repairing one, is refused with `active_graph_invalid`. There is no API repair path.
          - **PM decision pending user review (conservative, reversible):** a P3 follow-up (Sonnet 5.5, `sonnet-implementer-high`) allows a resolution that turns an invalid graph valid, and makes `decide_review` refuse an approval whose links are inactive. This closes the `decide_review` residual. One fresh cross-family reviewer (Sol) checks the delta.
      - **P4a integrated (2026-10-02).**
        - The P3 follow-up delta review by fresh Sol 6.1 was READY: 50/50 hashes, 295 passed and 14 skipped, 5 mutants killed, and the `dev.yaml` change proven comments-only.
        - The PM fixed W1 (audit wording on byte versus pixel caps).
        - Branch commit `d80ba2f`, merged to main as `c0b8b96` with the N051/N052 index rows reconciled.
        - Canonical flake8, ruff and format checks are clean, and mypy passes on win32 and linux (154 files).
        - The full suite on `c0b8b96` gave 5 failed, 6,790 passed and 47 skipped, with coverage at 88.15%.
          - Three failures were P4a test fallout that no worktree run had seen. The processor-dependent tests skip without `models/`, and two of the files were outside the focused list.
          - The other two were a real SAM 3 defect. On Windows, the endpoint's remaining time rounded above its budget when `time.monotonic()` was large, so valid requests got 422. The defect predates P4a (it reproduces on `a1a9aba`) and is a recurrence of the editor bug fixed in R2 P2-B.
        - PM fix commit `ab4c6e7`:
          - clamps the SAM 3 remaining time to its budget, with a regression test that injects the rounding (mutant killed);
          - updates the three tests to the P4a shapes;
          - adds two LESSONS entries.
        - Reviews of `ab4c6e7`: fresh Sol 6.1 READY (144 passed, mutant detected); fresh Opus 5.5 READY.
          - Residual P3 (Opus): the new SAM 3 test does not assert the exact budget passed to `segment`, so a halved clamp passes. Queued as a test-strengthening follow-up.
          - Note: `correction_production.py:565` swallows `AttributeError` as "does not fit".
        - The affected files were rerun after the fix (91 passed). Lint and mypy are clean. The full suite was not rerun; CI covers both platforms.
        - `src` and `configs/dev.yaml` are now frozen for P4b, except for the D6, D7 and D2 hash-scope changes still planned. `sam3_service.py` is in the served-evidence scopes, so this fix also lands before P4b.
      - **User decisions 115 (2026-10-02, user back briefly):** every recommended option was confirmed.
        1. **D7 loser policy:** refuse with 409 `conflict_loser_referenced`; no cascade.
        2. **D7 N1 rules:**
           - (a) a resolution that turns an invalid graph valid is allowed;
           - (b) `decide_review` refuses links to missing, rejected, superseded, withdrawn, wrong-kind or cross-domain records;
           - links to draft or pending records stay approvable, because mutually linked records would otherwise deadlock.
           The PM drops the "pending user review" wording for these rules at D7 integration.
        3. **CI timeout:** stays at 60 minutes.
        4. **Earlier PM decisions approved:**
           - the CA F2 residual: another run's `.secrets` junction is blocked and recorded as a residual;
           - the strict planner ledger policy: no superset accepted.
      - **D7a committed on its branch** as `ba9b3b5`. It includes the N1 follow-up, which a fresh Sol 6.1 delta review found READY. It merges after D6.
      - **D7b (SPA) started:** GPT-6.1 Sol, tier 2 attempt 1, worktree `.tmp/worktrees/d7b-spa-20261002` from `ba9b3b5`.
      - **D7b Attempt 1 reviews:**
        - Fresh Sonnet 5.5: READY with five P3s (F1 unmapped refusal codes, F2 test gaps with 3 surviving mutants, F3 stale docs, F4 silent no-op on whitespace input, F5 rewritten `playwright-config.test.ts`).
        - Fresh Sol 6.1: NOT READY. P2 SOL61-D7B-01 (reproduced): after a committed create loses its response and the asset head moves, an unchanged retry creates a second region with a new key and pin. P3 02: pin lookups continue after unmount. P3 03 (merged with Sonnet F1): `review_not_found` is shown as "feature disabled"; ten codes lack messages.
        - PM e2e rerun on the same bytes: 6/6 Playwright passed.
        - **D7b Attempt 2 (Sol):** all seven items fixed; Vitest 128, e2e 6/6, 6/6 mutants killed. Delta re-reviews by fresh Sonnet 5.5 and fresh Sol 6.1: both READY, no new finding. Committed as `9d16c5a`.
          - Residual notes (Sonnet, non-blocking): the pending create tuple is lost when the curator switches asset or leaves the page, so a later fresh create after a committed-but-lost response can still add a second region; conflict create keeps a body-derived key after a definitive refusal.
      - **Integration batch D6 + D7a + D7b on main (2026-10-02):**
        - D6 committed as `794506e` (both Attempt 2 delta re-reviews READY; PM added the legacy-record sentence to `docs/editors.md`). D6, D7a and D7b merged with no-ff merges; the doc-log conflicts were append-only and kept both sides. The decisions-115 "pending user review" wording was replaced in `implementation-notes.md` and `docs/knowledge-platform.md`.
        - flake8, Ruff check/format and mypy (win32 and linux) clean.
        - Canonical full suite (after D6 + D7a): 6982 passed, 47 skipped, 1 failed, coverage 88.20%, 29 min. The failure was `test_config_r1_edges.py::test_knowledge_api_public_limits_cannot_exceed_transport_or_index_contract`: D7a's new validator requires the conflict payload limit to fit `public_max_payload_bytes`, and the test lowers that limit to 1,024. PM fix `4077884` lowers the conflict limit in the test and adds the refusal case; the file passes 71/71. A lesson recurrence was added.
        - Frontend on main after the D7b merge: eslint and `tsc -b` clean; Vitest 130 passed, including the restored real-filesystem `playwright-config.test.ts`.
        - One batched push follows, then one CI read.
        - Pushed `261740c..9bd5c24` (64 files; no secrets, models or runs). CI runs: CPU contract tests and curator frontend checks.
      - **User decisions 116 (2026-10-02, user back briefly):** every recommended option was confirmed.
        1. **D2 experiment:** the slot-2 intervention and the rule that the two-call experiment never qualifies a route are approved; after a pass, the PM asks the user before a three-reference step or a two-reference capability.
        2. **Residuals in hash-scoped files** (review route binding from live config; `AttributeError` catches at `candidate_coordinator.py:566` and `correction_production.py:565`): fixed before P4b, in [R2_PRE_P4B_RESIDUALS_TASK.md](R2_PRE_P4B_RESIDUALS_TASK.md).
        3. **P4b GPU runs** may proceed while the user is away: one heavy GPU job at a time, about 5 minutes of cool-down between runs, no other heavy job in parallel.
        - Frontend CI on `9bd5c24` passed; CPU CI still running.
      - **CI of `9bd5c24` (run 36966225185):** Linux passed; frontend passed; Windows failed 1 of 6963 after 47 min: `test_b3_tls_qualifier.py::test_correction_serve_composition_enforces_b3_report[key-flux2-klein-images-edit]` raised "service key or TLS material is unavailable" while building the report, before the parametrized change applies. The same test passed on the local full suite.
        - **Cause (reasoned):** every Windows secret load starts PowerShell to read the file ACL, with a fixed 5-second timeout (`secrets.py`). On the loaded CI runner one cold start exceeded it, so a valid key was refused.
        - **PM fix `a7466d3`:** a named 30-second platform-probe bound (`_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS`, protocol/platform-bound, not a user setting) and a test asserting it. `test_secrets.py`, the hash-scope tests and `test_b3_tls_qualifier.py`: 148 passed. `secrets.py` is in served-evidence scopes; P4b has not run, so nothing is rebound. A P3 code fix: one fresh reviewer at the next integration.
      - **D2 revision Attempt 1 reviews:** fresh Opus 5.5 READY with three P3 test gaps (F1 spend-cap rerun after a charged call without a witness; F2 slot-2 bottom-right counterfactual; F3 an intervention that paints an uncontrolled quadrant); fresh Sol 6.1 READY with no finding. Because F1 and F3 guard the spend cap and the gray check, Attempt 2 (Sol, effort medium, test-only plus two wording fixes) adds them before any live call; one reviewer.
      - **Residual fixes Attempt 1:** fresh Opus 5.5 PASS with one P3 (reproduced): an intact native candidate whose report predates `preservation_strategy` (before `724c2c6`) is now refused at ACCEPT, fail-closed. The Sol 6.1 review is running; the PM triages both together.
      - **D2 Attempt 2** (three tracked tests for Opus F1-F3, the experiment failure label, the runbook environment lines): fresh Sonnet 5.5 delta review READY; the same reviewer found the ACL fix `a7466d3` READY (comment restated as safety-bound in a follow-up commit). D2 committed on its branch as `91d3b2b`.
      - **Residual fixes, Sol 6.1 review:** NOT READY with two "P2" findings in pre-existing caller handlers. **PM triage:**
        - Sol F1 (the runtime catch-all settles an unexpected exception in `needs_review / candidate_outcome_ambiguous`): rejected as a defect. That generic terminal settlement is the designed durable recovery chosen in the D6 spec, so a job never hangs; the brief's "propagates" wording overstated the goal and is corrected. A structured log line with the exception class is added if none exists.
        - Sol F2 (the budget pre-review checks at `correction_production.py:372` and `correction_gate.py:261` turn a programming error into `qwen_prompt_budget_unsupported`): fails closed, so PM severity P3, but fixed now because the files are hash-scoped.
        - Opus F1 (legacy native report without `preservation_strategy` refused at ACCEPT): fixed now.
        - Attempt 2 (Sol, tier 2 attempt 2) runs the merged list; delta re-review by Sol 6.1 and Opus 5.5.
      - **D2 two-reference experiment revision started** (decision 114 item 5): brief and Configuration impact in [R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md](R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md), final section. GPT-6.1 Sol, tier 2 attempt 1, worktree `.tmp/worktrees/d2x-20261002` from `8ea46e2`. Reviews: fresh Sol 6.1 and fresh Opus 5.5.
        - **PM decisions (conservative, pending user review):** the intervention is pre-registered on slot 2 (bottom-right), because N051 showed reference 1 already lands correctly; the two-call experiment never qualifies a route, so Gemini keeps 0 references whatever the outcome, and any later three-reference step or two-reference capability is the user's decision.
      - **PM triage:** one list (01, 02, 03+F1, F2, F4, docs F3) goes to Attempt 2 (Sol, tier 2 attempt 2). **F5 PM decision (reversible):** restore the base `playwright-config.test.ts`; the PM runs it on main at integration. Delta re-review by Sol 6.1 and Sonnet 5.5 (P2 fix).
      - **D6 Attempt 1 is done** (Sol): 8/8 mutants killed, lint and mypy clean. The first reviews are fresh Opus 5.5 (running) and fresh Sol 6.1 (queued).
      - **D6 Attempt 1 reviews:** both NOT READY, with three reproduced P2 findings.
        - Opus F1: a persistence failure leaves a job paused with no reviewable record.
        - Sol F1: a reviewer `ACCEPT` completes a composite without durable artifact integrity.
        - Sol F2: omitted measurements serialize as default zeros, so a replay is accepted automatically.
        - **PM spec clarification (conservative, reversible):** a persistence failure is not a reviewable pause. It goes to terminal `NEEDS_REVIEW` as before D6, the same as native routes.
        - Attempt 2 (Sol, tier 2 attempt 2) runs with the single triaged list.
        - **D6 Attempt 2 Opus 5.5 delta re-review: READY.** All three fixes hold, with no regression; 3/3 reviewer mutants killed; 175 + 45 focused tests passed. Non-blocking notes:
          1. `review_candidate` resolves the route from live configuration by `candidate_index`; a mid-job config change can raise `IndexError` or skip the integrity guard (reasoned). Recorded as a residual follow-up.
          2. `docs/editors.md` should say that legacy composite records always go to human review (PM wording fix at integration).
          3. Identity and counts are not required together by the model (extra defence only).
          4. The failure branch also catches `AttributeError` (same pattern as the `correction_production.py:565` residual).
          The Sol 6.1 delta re-review is running.
      - **CI of `b35d2ab` (run 36956696174):**
        - Linux passed (24 min).
        - Windows failed one test after 50 min: `test_external_production_runtime_crosses_a_real_process_boundary` asserted that two requests overlapped, but relied on an 80 ms sleep, and the slow runner took 45 minutes for the suite.
        - PM test fix `506e73e` uses a two-party barrier (3 local passes). It is committed locally and pushed with the next batched code push.
        - A probe of a serializing client was blocked by configuration validation (`not_run`).
      - **User request (2026-10-02):** minimize GitHub Actions use. The free plan gives about 2000 minutes a month, and one CI run costs about 100 minutes. Code pushes are now batched at milestones; D6, D7 and the pending test fixes go in one push. Docs-only pushes skip CI.
      - **D6 (option B) brief written** in [R2_D6_COMPOSITE_RULES_TASK.md](R2_D6_COMPOSITE_RULES_TASK.md). Assigned to GPT-6.1 Sol tier 2 attempt 1, effort high, from `c0b8b96`. It starts after the full suite finishes (laptop heat limit).
      - **User decisions 114 (2026-10-02, user back):**
        1. **P4 reference budget:** option A is confirmed by the user, so the PM decision is resolved. Keep the 2,048-token text cap and the 8,192-position limit that counts condition frames, and record `position_budget` in evidence. No prompt contract change.
        2. **D6:** option B. Bind the composite evidence into automatic review and lift the automatic-review refusal only for routes with bound composite evidence. The mixed-strategy rule (one preservation strategy per `ordered_service_ids`) is **approved as a rule**; drop its "pending user review" wording.
        3. **D7:** option A, implement the asset-region and conflict mutations. A read-only design pass runs first; the user then decides its open questions.
           - Design done. User answers: an open conflict refuses the bundle freeze (409); normalized box regions only; the same curator approves; conflicts are registered by hand. The design is in [R2_D7_KNOWLEDGE_MUTATIONS_TASK.md](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md).
           - **D7a (backend) is running:** GPT-6.1 Sol, tier 2 attempt 1, effort high, worktree `.tmp/worktrees/d7a-knowledge-20261002` (base `30ff5cb`). It runs in parallel with P4a and is rebased after P4a and D6 merge. D7b (SPA) follows. The user is away again from 2026-10-02 and asked the PM to continue.
        4. **Order:** P4a, then D6, then D7, then P4b, so that every hash-scope change lands before the one GPU requalification.
        5. **D2:** the user asked for a root-cause investigation instead of more calls (N051). After reading it, the user chose the **two-reference experiment, at most 2 calls**:
           - Steps: a reviewed fixture and runner revision, then a diagonal two-reference baseline, then one intervention. Three references are tried only if that passes.
           - No automatic retry, and the four-reference baseline is never repeated.
           - PM scheduling: the revision lands with the other hash-scope changes before P4b, and the live calls run after the last hash-scope merge, so the new D2 report stays current.
      - **D6/D7 tracked tasks created** (decision 105 item 4): [R2_D6_COMPOSITE_RULES_TASK.md](R2_D6_COMPOSITE_RULES_TASK.md) and [R2_D7_KNOWLEDGE_MUTATIONS_TASK.md](R2_D7_KNOWLEDGE_MUTATIONS_TASK.md).
        - Both are `PLANNING` and await a user choice: approve the rules or bind the evidence (D6), and implement or retire the mutations (D7).
        - The PM recommendations are in each file.
      - **TLS qualifier Attempt 5** (Opus 5.5, tier 3, attempt 1 of 4): the owned h11 transport and response-body boundary. Manifest `a70fc96c…c6d1`; author ran 889 focused tests, all passed.
        - The GPT-6.1 Sol review is NOT READY, with three reproduced findings. The PM accepted all three.
          - F1 (P1): JSON-escaped reflected credentials bypass the scan (`images_edit_qualification.py:1437`; sink `2166-2168`).
          - F2 (P2): no total monotonic deadline, so a slow drip outlives the timeout (`:1585`, `:1653-1656`).
          - F3 (P2): cancellation or `KeyboardInterrupt` leaves the owned socket open (`:1657`, `:1603`, `:1410-1413`).
        - The fresh single-pass Opus 5.5 review is also NOT READY because of F1-F3. It adds three P3s:
          - O1 (reproduced): a 2xx charset such as `utf-7` decodes the key back after the UTF-8 scan.
          - O2 (reproduced with a mutant): no tracked test asserts that the socket closes.
          - O3: the audit row names the wrong timeout, and the lifecycle row is missing.
        - Opus also gave notes for the fix:
          - F1 must use a real `json.loads` scan; it must also cover `\/`.
          - Do not add `Connection: close`.
          - Add a keyed `[::1]` test.
        - The merged fix list (F1-F3, O1-O3) goes to **TLS Attempt 6: Opus 5.5, tier 3, attempt 2 of 4**.
      - **TLS Attempt 6** finished. Manifest `.tmp/review/candidate-manifest-a6.json`, 25 files; 6 paths changed since A5.
        - The fixes:
          - a decoded-JSON credential scan, plus a charset restricted to absent or `utf-8`;
          - one monotonic total deadline per route, from existing timeout fields, and at most 8 interim responses;
          - `finally` closure of owned sockets and streams;
          - tracked lifecycle tests, including a keyed `[::1]` test;
          - corrected audit rows.
        - Author results:
          - the 4 focused files gave 371 passed and 1 failed; the failure was an expected behaviour change, and after updating that test, 2 passed;
          - 10/10 targeted mutants are killed;
          - flake8, ruff and mypy pass.
        - Not run by the author: the keyless qualifier suites that share the changed code. The reviewer runs them.
        - Open residuals:
          - DNS resolution is not bounded by the total deadline;
          - fail-fast on permanent readiness refusals is not done.
        - The fresh GPT-6.1 Sol delta review is **READY**:
          - no P0-P2;
          - F1-F3 and O1-O3 are fixed;
          - 25/25 hashes match;
          - 9 files ran once (including the keyless, capacity-one and loopback suites): 750 passed, 1 skipped;
          - 14 probes passed;
          - 2 own mutants were killed.
        - The fresh Opus 5.5 high-risk delta review is running.
      - **Planner binding Attempt 1** (GPT-6.1 Sol, tier 2): payload v3, wire v4 and prompt V11. The author reports 662 passed and 41/41 mutants killed.
        - The fresh GPT-6.1 Sol review is NOT READY.
          - P1: a service rebuild loses the payload-version provenance, so two incomplete v3 replies raise `ValidationError`.
          - P1: duplicate entity mentions (`red cup blue cup`) collapse into one binding endpoint, and the ledger is trusted.
          - P2: the WP13 scorer skips graph checks for a v3 row without item evidence, so a cycle scores `strict_complete`.
          - P2: the manifest-bound `.tmp/pb-a1/mutation-run-complete/results.json` is missing. **The PM caused this:** its disk cleanup deleted that directory before the review. The cleanup script now skips manifest-bound paths. Attempt 2 must regenerate the evidence.
        - The Opus review was skipped for economy. Sol Attempt 2 is queued until the CPU load allows it (user instruction: no continuous laptop fan).
      - **TLS Attempt 3** (Sonnet 5.5) finished, refrozen as 22 files.
        - Fixes: four-layer log redaction for the reflected `x-request-id`; a B3 evidence-mode marker refused across modes; a unique-DER CA set; the outcome allowlist; the `::1` probe test; N3/N4 composition tests.
        - Author results: 698 focused tests passed and 16/16 new mutants were killed.
        - The GPT-6.1 Sol review accepts cross-mode, CA, allowlist, `::1` and N3/N4. It is NOT READY on three findings.
          - P1-1: service-info reflections escape through `raise_for_status` exception text, for example a 302 `Location`, and through percent-encoded report lifecycle fields.
          - P1-2: the logging guard is bypassed during an active scope (factory replacement, a late DEBUG child, `extra` added after the factory).
          - P2: the process-wide WARNING hold drops unrelated logs and overwrites operator changes.
        - The Opus review was skipped for economy.
        - TLS Attempt 4 is running with the same Sonnet 5.5 implementer, the final tier-2 attempt. PM direction, not a user decision: transport-level response sanitisation, fixed errors raised `from None`, typed allowlisted report projections, and no global logging mutation.
      - **D5 Attempt 5** (Opus 5.5, tier 3, attempt 1): the GPT-6.1 Sol review is NOT READY.
        - P1: recursive JSON bypasses the parent latch.
        - P1: recursive custody input unwinds the guardian without ECHILD and leaks received fds.
        - P1: caller EOF during deposit setup is not rechecked before compute launch.
        - P2: readable custody traffic removes retention pacing.
        - P2: the custody deposit send is unbounded.
        - The Opus review was skipped for economy because P1s were already open.
        - D5 Attempt 6 (Opus 5.5, tier 3, attempt 2) is running.

- **Constraint, reported per section 13:** `gpt-6.1-sol` is rejected through the Codex companion for this ChatGPT-account login (HTTP 400, "not supported when using Codex with a ChatGPT account"), and `codex debug models` lists only `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna` and older models. The Codex config default is `gpt-6.1-sol`, so a call without `--model` also fails. Until the user changes the login or model, the PM uses GPT-6 Sol (`gpt-6-sol`) as the Codex tier-2 model and always passes `--model`. The B3 security QA runs with GPT-6 Sol, task `task-muouo51y-bfbw81`, and its brief records the substitution.
  - **Resolved later on 2026-10-01:** the rejection came from the old npm Codex CLI (0.157.1) that the companion plugin and its brokers use. The Codex desktop app's bundled CLI (0.159.2, under `%LOCALAPPDATA%\OpenAI\Codex\bin\`) accepts `gpt-6.1-sol` on the same login; a one-line probe returned OK. From now on the PM launches Codex work with that binary through `codex exec -m gpt-6.1-sol` as a background task, without changing the global npm install. Work already run with GPT-6 Sol keeps that recorded model name.
  - **Later the same day, at the user's request:** the PM updated the global npm Codex CLI to 0.159.3 (`npm install -g @openai/codex@latest`). A `gpt-6.1-sol` probe through `codex` on PATH returned OK, so the PM now launches Codex work through PATH. Companion-plugin brokers started before the update keep running 0.157.1 until their Claude sessions end. npm left the old, locked files in `%APPDATA%\npm\node_modules\@openai\.codex-JQ6LwBuE`. Remove that directory only after those brokers exit, and only with the user's confirmation.
- **Constraint:** agent definitions that preloaded `code-review` crashed on the skill's shell preamble (bash quoting EOF). The preload was removed from `opus-qa-high`, `sonnet-qa-medium` and `sonnet-qa-high`, but definitions reload only at session start, so this session runs the Opus 5.5 B3 QA as a general-purpose agent with the `opus` model, told to read `config-audit` and `handoff-report` itself.
- **Usage economy (user, 2026-10-01):** several agents are allowed, but never spam them. The PM does small work directly and relaunches an agent only after fixing the cause of its failure.
- **B3 independent QA (agent-reviewed, 30/30 frozen hashes verified by both):** GPT-6 Sol QA and Claude Opus 5.5 QA both returned NOT READY.
  - F1 (P1 from Sol, P2 from Opus): a test-mode public CA bundle can resolve into the temporary private `.secrets`, directly or through a junction.
  - F2 (P2, Opus): 12 copied-source mutants that drop per-consumer credential-context propagation or guards all survive the author's tests.
  - F3 and F4 (P3): a duck-typed context falls back to canonical keys, and the anonymous qualifier refuses test mode only when the plan is built.
  - F5 is a design input for the later TLS-aware qualifier.
  - Author Attempt 2 (GPT-6 Sol, tier 2, task `task-muovqwbw-8zokim`) fixed F1-F4 and refroze 39 files; 12/12 mutants were killed.
  - Re-review of Attempt 2 (agent-reviewed):
    - Opus 5.5 returned READY with P3 notes: consumer re-check mutants x13/x15/x16 survive; CA tests cover only 4 of the 8 outbound kinds; a CA in another run's `.tmp/*/.secrets` is accepted (PM/user decision, not implemented); one stale report citation.
    - GPT-6 Sol returned NOT READY on a P2: the `sam3_client` and `editor_client` factories accept a duck-typed test-mode context without its root, so a CA in the temporary `.secrets` is accepted.
  - Attempt 3 (Claude Sonnet 5.5, tier 2 second model, agent `sonnet-implementer-high`) fixed that P2 with one shared helper, `outbound_ca_forbidden_secret_root`, used by all six outbound CA consumers, plus the P3 coverage and citation items. It refroze 39 files.
  - Re-review of Attempt 3 (agent-reviewed, 39/39 hashes verified by both): Opus 5.5 returned READY with P3-A3-1 (the mode-dropped typed-context edge is safe but unpinned; mutant x27 survives) and P3-A3-2 (the brief names a nonexistent field). GPT-6 Sol returned READY with no new finding: 58/58 independent probes and 255 B3 tests passed, with 1 symlink skip.
  - **PM integration into main (local commit `b677008`, not pushed; canonical full suite 5,332 passed and 30 skipped for symlink privilege and platform guards; ruff and mypy clean; GPT-6.1 Sol cross-family review of `origin/main..HEAD` running):** the A3 candidate hashes were re-verified in the author worktree and merged three-way from base `c552c5a`. Import conflicts in `config.py` and `external_openai_services.py` keep both sides; the now-unused `SecretLoader` import was dropped. The docs were union-merged. The B3 design-input note was renumbered N048 to N049 (`docs/note/N049-b3-loopback-qualifier-design-input.md`), with its links fixed. P3-A3-1 got the tracked test `test_mode_dropped_after_resolution_keeps_the_run_root_forbidden`, and P3-A3-2 was corrected to `loopback_test_security`. A CA inside another run's `.tmp/*/.secrets` is still admitted; that open scope (P3-A2-3) awaits a user decision.
- **CI recovery (Luna, easy; reviewed by Sonnet 5.5, agent-reviewed):** workflows now use a 40-minute Python timeout, docs-only `paths-ignore`, a separate path-filtered frontend workflow and cancel-in-progress concurrency. The three artifact-dependent tests skip only when their named artifact is absent. Sonnet found one P2, a dropped tokenizer-override assertion, which the PM restored during the merge into main. The author's 56 worktree full-suite failures were worktree-environment failures: they need a worktree-owned `.venv`. `test_operator_review_registers_only_current_exact_evidence` passes in the canonical checkout.
- **Cleanup (user-approved, after verification):**
  - Removed the `flux-budget-a3-20260928` and `flux-budget-qa2-20260928` worktrees, with their duplicate `.venv` directories. Their source and test files were identical to, or older than, integration commit `ec1e31c`; the only differing files were PM documents, which main has superseded.
  - Retained `.tmp/worktrees/wp13`: `scripts/wp13_qwen_live.py`, `tests/unit/test_wp13_runbook.py` and two WP13 task files there have versions absent from main history, so removing it is not proven safe and needs a user decision.
- **Qwen P3 integration (PM, committed locally as `a8f80ec`, not pushed):** the 40-file candidate (base `490978c`, hashes verified) was applied to main. Three docs/task overlaps were merged three-way, keeping main's N048 row. Both QA nits were fixed: the capacity-one docstring now says v6, and the loader docstring and diagnostic are model-neutral. Four stale expectations in `tests/unit/test_wp12_b2d_settings.py` (outside the candidate; the author ran focused tests only) were updated to the approved P3 behavior: the shared FLUX/Qwen guard message, the Qwen listener identity refusal, and a guarded Qwen counter or a setup error. Ruff lint/format pass; 284 focused tests pass with 1 symlink skip. The canonical full suite is running.

## 2026-10-01 multi-agent policy update

The user approved a new routing, review and advisory policy (decision 101): Sonnet 5.5 and GPT-6.1 Sol replace Sonnet 5 and GPT-6 Sol, there are tiered attempt budgets, and the review is both cross-family and same-family. AGENTS.md and CLAUDE.md section 13 and `.claude/agents/` were updated. The GitHub Actions quota has recovered (decision 102), so CI runs again. The P3 state below is unchanged: B3 independent security QA and Qwen integration are next, under the new policy.

## 2026-09-29 authoritative P3 checkpoint

Read [the continuity handoff](HANDOFF_20260929_P3_CHECKPOINT.md) before every older status below. R2 remains `IMPLEMENTING`; P3 is `REVIEWING`. Qwen independent QA completed READY for CPU/source integration only (40-file frozen candidate); B3 author completed its 750-pass focused validation, but independent security QA is pending. Both candidates remain unmerged in their own worktrees. Main/origin baseline is `444aa4a`; its 5,055-pass full suite applies to the delivered FLUX code, not the future combined patch. Next: B3 independent QA and Qwen integration, then accepted B3 integration, canonical combined gates, complete stale inventory/TLS qualifier prerequisites, and only then fresh GPU/workflow qualification. No new E2E/visual success or CI pass is claimed. Current agents have completed; preserve local candidate/report files and pending PM briefs.

## 2026-09-28 continuation started by the user

**Qwen `REVIEWING`:** Sol Attempt 1 froze 40 files; PM independently checked author/core hashes, copied the candidate to `codex/qwen21-preflight-qa` at base `490978c`, and verified all 40 hashes match. Fresh GPT-6 Sol/high is performing independent QA under the dedicated brief. Author reports 245 targeted/closure tests passed plus one Windows symlink skip, six killed mutants in eight tests, 143 post-edit FLUX regressions and static checks clean; these are not integrated/live acceptance. B3 remains a separate implementation lane with selective security-context hash binding. No main runtime merge or new inference occurred.

**Latest user choice / second P3 implementation lane:** The user selected explicit B3 loopback-only temporary credential mode with independent security QA, then clarified that project Python may load/use real secrets normally without exposing their contents. [The task](R2_B3_LOOPBACK_SECURITY_TASK.md) and [N048](../docs/note/N048-b3-loopback-test-credentials.md) preserve the ordinary strict loader and normal credential root, scope dummy mappings to an explicit standalone test context, and forbid cloud/acquisition/non-loopback use. Sol/high owns `codex/b3-loopback-security` at `c552c5a` in its own worktree. Qwen proceeds separately. No live B3/GPU/paid call or real key inspection occurred; both candidates require independent QA before integration/source freeze.

**Current parallel inventory:** GPT-6 Luna/medium owns documentation-only B3/WP8 prerequisite mapping in `codex/b3-wp8-prerequisites` at `58925cd`. The [task brief](R2_B3_WP8_PREREQUISITES_TASK.md) requires exact credential/TLS/host-lease and fourteen-case evidence, with potential hash-affecting changes surfaced before P4. No runtime/security change or live execution is authorized by that assignment. Qwen implementation continues independently; PM remains the integration owner. Planning/assignment documents are pushed through `58925cd`.

**P3 IMPLEMENTING:** GPT-6 Sol/high received the completed Qwen task/config-impact brief and current pinned-source research. Isolated branch `codex/qwen21-preflight` starts from `490978c` in `.tmp/worktrees/qwen21-preflight-20260928`; shared dependencies are read-only, imports/temp verified. Only approved tokenizer/metadata inputs were copied (no weights). PM owns central status and integration; the agent may not commit, merge, push, install, call cloud/GPU or rewrite evidence. Source/test freeze and fresh independent QA precede canonical verification and live requalification.

**Git delivery confirmed / P3 prepared:** Commit `ec1e31c08841fbed0fccd9d377f4ced824669415` (`Enforce exact FLUX prompt budgets before reviewed authorization`) was pushed successfully to the existing `origin/main`; no attribution trailer, force-push, secret/model/temp/run file staging or CI-green claim. PM prepared [the approved Qwen preflight task](R2_QWEN21_PREFLIGHT_TASK.md) and [N047](../docs/note/N047-qwen21-preauthorization-prompt-budget.md) from current source/pin inspection. P3 must finish before combined GPU qualification.

**P2 local gates passed:** Canonical Windows suite: **5,055 passed, 28 skipped, one Starlette/AnyIO deprecation warning in 619.94 s; coverage 87.64%**. Separate coverage threshold check, repository Ruff/format/Flake8/mypy and synchronized rules passed. No Python process remained after the suite. See [integration report](R2_PM_FLUX_INTEGRATION_REPORT.md) for exact commands, skips, hashes and unrun gates. The earlier "running" entries below are historical; Git delivery follows the completed local gates and is not a CI or visual acceptance claim.

**P1 accepted / P2 testing:** Sol Attempt 3 closed QA2's reference-association and early-character-cap findings. Fresh Sol/high QA3 returned READY with 35 focused + five closure/adapter passes, four independent no-mask parity probes, killed source mutations and accepted audit. PM applied the exact reviewed patch after baseline-drift checks, then added a separately reviewed test-only native/no-mask parametrization. Canonical budget file: 29 passed; full-repository Ruff/format (355 files), Flake8 and strict mypy (148 source files): passed. The canonical full suite/coverage is running. No commit/push or GPU/cloud call yet; stale live evidence was not rebound.

**Latest environment decision:** The user chose reuse of the canonical project `.venv` to avoid duplicate disk use. Agents use shared dependencies read-only, but isolated worktree code/temp/cache with explicit `PYTHONPATH`, no user packages, no shared dependency bytecode writes and import-origin checks. PM verified the Attempt 3 production module resolves inside its worktree using the canonical interpreter, with pinned tokenizers and Gemini SDK available. No package download/network permission was inferred. This supersedes the missing-wheel environment gate below; it does not waive source isolation, tests or independent QA.

R2 is `IMPLEMENTING` under the accepted PM/worktree plan. PM is preparing the preserved FLUX Attempt 2 baseline for fresh independent QA2 in its own checkout; runtime changes and GPU work wait for that verdict and the specified gates. The user-approved Qwen-Image early-token work and Codex PM review authority are retained. GitHub Actions remains unavailable; no CI result is inferred from local tests.

P0 is now complete: 66 candidate files were copied into `.tmp/worktrees/flux-budget-qa2-20260928` at `efc7026` and independently SHA-256 checked. The snapshot manifest is `.tmp/pm-continuation/qa2-baseline.json`. Fresh GPT-6 Sol/high QA2 is source-reviewing and running focused CPU probes in its own isolated `.venv`. Cached wheels supplied the declared CPU/dev/build pins except `tokenizers==0.23.2`; the missing wheel requires a narrow network-policy decision. This partial environment is not a complete runtime qualification. QA has hypotheses on reference edit binding and the pre-authorization character cap; no final verdict or new runtime repair yet.

P1 update: independent QA2 is **NOT READY** after eight focused passing tests and a validated-plan probe. PM accepted P1 reference edit/requirement association loss and P2 omitted early character cap; actual registry execution and real-tokenizer checks remain unrun in the partial QA environment. The [Attempt 3 brief](R2_FLUX_ATTEMPT3_TASK.md) explicitly covers both projections, all early/selected-route fit boundaries, non-default character settings and A/B parity. A fresh Sol/high developer works only in `.tmp/worktrees/flux-budget-a3-20260928`, with its own environment. No main runtime merge, commit, push, GPU or cloud call yet.

Environment clarification: the exact tokenizers wheel was found under `wheelhouse/sam3` and installed offline in Attempt 3; the original missing-tokenizer diagnosis is superseded. The remaining offline gaps for pinned Gemini SDK imports are `google-auth==2.58.0` and `urllib3==2.7.0`, matching versions already installed in the canonical project environment. Acquiring these original wheels needs the pending narrow network permission. No source rewrite or dependency mock is used to hide this setup gate.

## 2026-09-28 continuation plan requested: isolated worktrees and PM integration

Planning/documentation only. The user assigns Codex the PM role for this continuation, requires explicit guidance and a separate worktree for each agent, and confirms exhausted GitHub Actions quota. [The new plan](R2_PM_WORKTREE_DELIVERY_PLAN.md) preserves FLUX Attempt 2, starts with fresh independent QA2, sequences reviewed merges before expensive GPU qualification, and retains WP10/B3/WP8/final-audit gates. The user confirmed Qwen-Image early-token checks in the same batch and permitted Codex PM to review/register another agent's WP10 packet after independent QA with truthful agent-review attribution. This replaces the prior Claude-or-user-only reviewer restriction. No implementation, model call, environment setup, commit or push occurred in this planning task; execution is still paused pending the start command.

## 2026-09-27 WP12-B2f Attempt 4 (Astra 2)

**State:** `REVIEWING`; P1 **FIXED** by retiring the mechanism, CPU acceptance complete. QA3's NOT READY verdict applied to Attempt 3's class-creation-hook bypass. **PM decision pending user review:** retire definitions-only exemptions entirely. Full entry-root closure equality rejects copied-manifest removal/addition in all four scopes (8/8); all 16 historical exclusions stay hashed. Focused suite: **47 passed in 44.80s**. Full Windows suite: **4766 passed, 28 skipped, 1 warning in 420.49s (0:07:00)**. Ruff/format, source-backed mypy and scoped diff checks pass. Four scope sizes, ordered lists and digests remain identical at 134/134/136/137; runtime, evidence and WP13 work are untouched. The 13-report stale inventory is unchanged. Audit and handoff: `R2_WP12_B2F_TASK.md`, Attempt 4. Independent QA and live requalification remain pending; no Git delivery. Automatic approval review blocked cleanup of the obsolete ignored mutation script/results; these remain labelled historical and are not used by the tests.

## 2026-09-27 WP12-B2f Attempt 3 (Astra 1)

CPU P1 repair `DONE`; combined milestone `TESTING` pending independent QA and GPU qualification. QA2's remaining definitions-only P1 is fixed by an explicit statement/expression allowlist. PM decision pending user review: apply the constants-or-names annotation rule literally, including postponed annotations. All 16 former exclusions fail it and are now hashed, together with 13 dependencies; no exception was added. Focused scope tests: 116 passed; copied-source mutation: 8/8 killed. Full Windows CPU suite, including WP13: **4835 passed, 28 skipped, 1 warning in 420.70s (0:07:00)**. Ruff check/format, flake8, source-backed mypy and scoped diff checks pass. Runtime changes are limited to protocol-bound scope manifests. Existing bindings still match their files (zero digest mismatches); the two Qwen base reports and Qwen service report now join the earlier ten stale reports. See [Attempt 3 audit and 13-report handoff](R2_WP12_B2F_TASK.md) and [policy note](../docs/note/WP12-B2f-definitions-allowlist.md). No evidence rebinding or Git delivery.

## 2026-09-25 User decisions on open R2 questions

These are user-confirmed requirements, answered in chat.

1. **Qwen-Image-2.1 in dev:** stays out of `ordered_service_ids` until WP11 `deterministic_composite` exists. Revisit after WP11.
2. **FLUX.2 Klein in dev:** keep `production_eligible: true` and `max_edit_rounds: 2`. This closes the WP3 PM decision.
3. **P2-B editor deadline clamp:** batch it with P2-A, P3-8 and P3-A at the start of WP12, so editor GPU re-qualification is paid once. Until then, the strict-xfail pins the defect and the Windows FLUX two-caller test may flake for this known cause.
4. **FLUX ordered-reference evaluation route:** raise the aggregate reference limit and qualify three references at 1536x1024 over HTTP on the GPU.
   - PM scheduling: run it in the WP12 editor re-qualification pass, because WP12 edits `editor_service.py` and would stale an earlier run.
   - Correction still rejects this route until the reference-rights gate closes.
5. **Data boundary of `openai_images_edit` routes ([N034](../docs/note/N034-external-images-edit-data-boundary.md)):**
   - Each route declares a required `data_boundary: self_hosted | third_party`, with no default.
   - `self_hosted` needs no `allow_cloud` and uses the normal editor and verifier reference projections. It still needs HTTPS plus a service key on non-loopback endpoints.
   - `third_party` keeps today's cloud handling.
   - The three protocol-based `cloud_editor` sites read this field instead.
6. **WP7 scope expanded:**
   - WP7 wires `openai_images_edit` into the durable correction pipeline as a real candidate route (capability loading, reviewed authorization, verification, cancel and cleanup), in addition to the profiles and mocks.
   - WP7 is re-rated hard: `opus-implementer-high` plus `opus-qa-high`.
7. **WP12 addition:**
   - `editor-serve` exposes an OpenAI-compatible `/v1/images/edits` endpoint for every local editor (SDXL, FLUX.2 Klein and Qwen-Image-2.1), not only Qwen.
   - It is done in WP12 together with the editor GPU re-qualification.
8. **Per-request extension fields on Images Edit routes (for example `seed` and `strength`):**
   - Each route declares an explicit allowlist.
   - A field is enabled only when the pinned runtime documents it and capability evidence proves it.
   - The project `/v1/images/edits` endpoint accepts these as versioned extensions and still rejects unknown fields.
9. **After WP12, correction reaches every local editor (SDXL, FLUX.2 Klein, Qwen-Image-2.1) only through `/v1/images/edits`:**
   - It reuses the WP7 executor.
   - `/v1/edit` remains only for internal qualification and smoke tools.
   - Whether an editor is local or external becomes purely a configuration difference.
10. **Mask encoding:**
    - The project `/v1/images/edits` endpoint uses the OpenAI convention, strictly validated: a PNG whose alpha is only 0 or 255, where transparent means editable, at the same size as the source.
    - Each external route declares the mask encoding its server accepts (`openai_alpha`, `binary` or `none`), backed by its own evidence. SGLang Qwen-Image-2.1 is `none`.
11. **Geometry preflight:** each external route declares a validated dimension rule (SGLang Qwen: multiples of 32). A source that breaks it is refused before transport with a precise code. Never resize.
12. **FLUX.2 Klein on vLLM-Omni:**
    - Support both the 4B and 9B variants as explicit validated identities, bound in evidence.
    - Each variant's license and vLLM-Omni support must be verified from official sources. Anything unconfirmed stays fail-closed.
13. **Production eligibility of a `self_hosted` Images Edit route:** allowed only once a live qualification against that exact endpoint and identity is bound. The example profiles stay evaluation-only.
    - User-confirmed on 2026-09-25: `third_party` routes stay evaluation-only, like Gemini.
13a. **FLUX.2 Klein 9B (FLUX Non-Commercial License):**
    - A self-hosted 9B route may be `production_eligible` once it has the explicit `model_license_acknowledgement` and bound live-endpoint evidence. This keeps the implemented behavior.
    - User rationale: the project is mainly R&D, but the user wants production-quality results.
    - License compliance for any commercial use is the operator's responsibility.
14. **`strength` as an extension field:** deferred to WP12, which edits the hashed `editor_contracts.py` anyway.
15. **`allow_cloud`:** any profile with an enabled `third_party` route must set `policy.allow_cloud: true` at load time, even without a correction section.
16. **WP11 composite seam handling:**
    - The default is a hard edge: candidate pixels inside the reviewed binary support mask, source pixels outside it.
    - An optional configured `inner_feather_px` (default 0) blends candidate and source only in a band that lies entirely inside the mask. Outside the mask the result stays pixel-exact with the source.
    - Provenance records the band width. The PM chooses the value after viewing real composites.
17. **WP10 reasoning text:**
    - Separated reasoning output may be persisted only as evaluation evidence, in ignored run directories, and only when an explicit profile flag is on (default off).
    - It is never part of a contract or a job result. Token counts are always recorded.
18. **While the user is away (confirmed before they left):**
    - For any new product ambiguity not covered by the plan or these decisions, the PM chooses the most conservative option and continues. Conservative means fail closed, no permission expansion, no cloud, and reversible by configuration.
    - The PM records each such choice as "PM decision pending user review" in this file and in the relevant note.
19. **WP11 defaults:**
    - Every local route in dev (SDXL, FLUX.2 Klein, Qwen-Image-2.1) uses `deterministic_composite` for local, masked edits. Global edits keep the raw candidate.
    - The PM chooses `inner_feather_px` after viewing real composites, and keeps 0 unless a benefit is visible.
20. **After WP8:** the PM may reorder the dev `ordered_service_ids` by the WP8 ranking (accepted cases, preservation failures, cost), including restoring Qwen-Image-2.1. The PM records the numbers and the reason; this is a configuration-only change.
21. **WP10 thinking:**
    - The dev profile keeps thinking off.
    - WP9 and WP8 measure with and without thinking on the same cases.
    - The PM enables it only for a stage (planner, audit or verifier) where the measurements show a benefit within time and token budgets.
22. **Final report:** a private claude.ai artifact page plus a Vietnamese chat summary. It covers per-WP results, commits and CI, the WP8 three-editor comparison with images, remaining work, and every PM decision pending user review.
23. **Minor defects:** fix P3-B (lock heartbeat stops on a transient OSError), P3-C (the flaky `test_api_request_deadline_cancels_slow_async_body` bound) and P3-1 (a per-commit token to detect generation reuse in the three stores) in the WP12 hardening pass, with tests and QA.

### 2026-09-26 User decisions (items 24-27)

24. **WP12-B HTTPS smoke material:**
    - The cluster-smoke driver (project Python code) may create uniquely named dummy files, `wp12b-smoke-*` only, directly in `.secrets/`: a test certificate, a private key and service keys.
    - It must never read, list or touch any other entry there, and it deletes its own files afterwards, including on failure.
    - Agents and shell tools still never open or print `.secrets/` contents. The rule for inbound certificate, key and API-key paths (direct children of `.secrets/`) is unchanged.
25. **sRGB sources:**
    - A source PNG whose only colour metadata is an `sRGB` chunk is treated as compatible with an `untagged` editor candidate, because untagged PNGs are conventionally interpreted as sRGB.
    - ICC, `gAMA` or `cHRM` sources are still refused before the editor call.
    - Implemented in WP12-A2.
26. **VLM evidence write failure:**
    - Dev profiles keep `on_write_failure: fail`.
    - Production profiles (currently `configs/linux-h200.yaml`) use `warn_and_continue`: the job continues and a structured warning is logged.
    - Implemented in WP12-A2.
27. **VLM network exposure:** the WP12-A1 `vlm-serve` Python gateway is accepted. `llama-server` stays loopback-only, and the gateway enforces constant-time keys, TLS and request allowlisting.
28. **Qwen-Image-2.1 geometry:**
    - The user notes that the model natively supports 2048x2048. The 1,048,576-pixel limit is only an evidence boundary: the earlier base qualification ran at 1024x1024, and a profile may not exceed its base report (N032 rule).
    - WP12-B first qualifies Qwen-Image-2.1 at 2048x2048 on the 8 GB GPU. If that does not fit, it falls back to 1536x1024.
    - The route limit is then raised to the qualified geometry. Resizing is only the explicit, per-route opt-in `max_resolution` of decision 35, which is `None` in dev.
29. **vLLM and SGLang with GGUF:** the user states that both runtimes serve GGUF. The PM is to research whether they serve the approved multimodal Qwen3.5-2B GGUF plus mmproj, at the pinned versions, from official docs and pinned source. The result is recorded as a note before any profile change.
30. **Mask dilation:**
    - Add a per-route `mask_dilation_px`, implemented in WP12-A2.
    - It dilates both the mask sent to the editor and the composite support mask, so it widens the edit permission.
    - The dilated band is recorded separately in provenance and verified separately.
    - Every dev route uses 0.
    - WP8 runs every case at 0 px, and re-runs 2 px and 4 px only on the subset of cases that show ghost outlines or shape change (expected 3-4). The user then picks the final value.
31. **vLLM and SGLang identity:** N038 found that neither pinned runtime serves Qwen3.5-2B GGUF with its mmproj for image input. vLLM v0.30.0 moved GGUF to an out-of-tree plugin whose multimodal path covers Gemma3 only; SGLang v0.5.20 loads GGUF as a text-only model. The user chose this:
    - Pin the official Qwen3.5-2B safetensors checkpoint (repository, revision and file hashes) as a separate identity for the external vLLM and SGLang profiles.
    - llama.cpp keeps the approved GGUF.
    - Validation rejects vLLM or SGLang with the GGUF identity.
    - Live use stays not_run until a real server exists.
    - Code lands in WP12-A2; the pinning research comes first.
32. **FP8 for vLLM and SGLang:** Qwen publishes no official Qwen3.5-2B FP8 checkpoint; official FP8 exists only for 27B and larger. Third-party FP8 repositories are not used. The user chose this:
    - The artifact stays the pinned official BF16 checkpoint.
    - A new external-runtime setting, `weight_quantization: none|fp8`, requests online FP8 quantization at load; the example profiles use `fp8`.
    - Before any code, the PM confirms in the pinned vLLM v0.30.0 and SGLang v0.5.20 sources that online FP8 works for `Qwen3_5ForConditionalGeneration`. It must also say how the vision tower is treated and what GPU capability is required. The result goes into N038.
    - If a runtime does not support it, that runtime rejects `fp8` at load.
    - **Research result (N038 Addendum B):** both pinned runtimes support online FP8 for this class on sm_90 and sm_120. vLLM quantizes the vision tower by default; SGLang hardcodes it (and some GatedDeltaNet sub-layers) to BF16.
33. **Vision tower precision:** keep the vision tower in BF16 on both runtimes.
    - Before WP12-A2 code, the PM verifies in the pinned vLLM source a valid way to exclude `visual.*` from online FP8.
    - If none exists, vLLM uses `weight_quantization: none` (full BF16) and rejects `fp8` at load. It never silently quantizes the vision tower.
    - **Research result (N038 Addendum C, source inspection only):** bare `--quantization fp8` cannot exclude layers on an unquantized checkpoint.
      - The supported mechanism at vLLM v0.30.0 is `--quantization fp8_per_tensor --quantization-config '{"ignore": ["visual.*"]}'`. It uses the same per-tensor online FP8 kernels.
      - WP12-A2 maps `weight_quantization: fp8` to that on vLLM. SGLang keeps the vision tower in BF16 by itself.
      - The first live run must confirm that no `visual.*` layer was quantized.
34. **Out-of-memory handling in WP12-B:**
    - When a configuration does not fit in 8 GB, first retry with the adapter's CPU offload.
    - Offload is an explicit, validated per-route setting, recorded in evidence; it is added in WP12-A2 where the adapter supports it.
    - If it still does not fit, fall back to the largest qualified geometry or reference count, and record the larger one as `unsupported` on 8 GB.
35. **Per-route `max_resolution` (the longest side sent to the diffusion backend):**
    - `None` (the dev default) sends the source at its original size.
    - When set and the source's longest side is larger:
      - the source is downscaled so its longest side equals the value, keeping the original aspect ratio;
      - both sides are then rounded down to the route's `source_size_multiple`, and the small ratio drift is recorded;
      - smaller sources are never upscaled.
    - The mask and ordered references follow the same rule; the mask uses nearest-neighbour resampling.
    - The editor result is resized back to the exact source size with **bicubic** resampling (the user rejects Lanczos because of ringing artifacts), then composited only inside the mask. Outside-mask pixels stay exact.
    - Provenance records:
      - the size sent and the scale factors;
      - the rounding;
      - the hashes at both sizes.
    - It is set per route: SDXL, FLUX, Qwen, Gemini and external Images Edit. It stays within the qualified geometry evidence.
    - Implemented in WP12-A2.
36. **Route ranking after WP8** (applies decision 20):
    1. the number of cases that meet every mandatory requirement without a preservation violation;
    2. the PM's visual review of naturalness and seams on the composites;
    3. median latency, used only as a tie-break.
    - Weaker routes are moved later, never removed.
37. **VLM thinking after WP9 and WP8** (applies decision 21): enable thinking for a stage (planner, audit or verifier) only when all of these hold:
    - it fixes at least one real failure compared with thinking off;
    - it breaks no case;
    - that stage's time is at most 2 times the thinking-off time.
    - Otherwise thinking stays off.
38. **Docker base images (WP12-C):** each Dockerfile uses a digest-pinned `nvidia/cuda` runtime image from the same CUDA line as that service's tested dependency profile (for example cu130 for SAM 3). It must cover Blackwell (sm_120) and the H200. The image build is `not_run` locally.
39. **WeeLLM update** (the user asked on 2026-09-26 to pick up the latest upstream fixes):
    - The project pin is `df785ea5ed87` (N031). Upstream `main` is now `de0fa799329d`, five commits ahead with none behind.
    - The five commits touch only:
      - the MiniMax H3 video pipeline and its VAE;
      - the Hugging Face download helper `weellm/io/utils.py::resolve_model_path` (a `len(value) == 2` check becomes `>= 2`);
      - the README.
    - The earlier fixes (VAE infinite loop `dae39891`, GGUF floating-point patch `978ccef`, T5 device mismatch `6824ab19`/`57999bd3`/`aab461d5`, GLM GGUF detection `e668079f`, unquantized integer GGUF keys `9ba38ac8`) are already ancestors of the current pin.
    - PM plan:
      - Move the pin to `de0fa799329d` after WP12-A2 lands and before WP12-B, because B re-qualifies FLUX.2 and Qwen-Image anyway.
      - Scope of the change: `requirements-flux-private-eval.txt`, the wheel hash, `config.WEELLM_REVISION`, the profile `weellm_revision` values and N031.
      - Stale `QWEN21_WEELLM_REVISION` handled per N031.
      - Doing it before A2 lands would reinstall into `.venv` while the A2 agent runs tests.
40. **Final report language:** the private claude.ai artifact report is written in Vietnamese, keeping technical terms, file names and codes unchanged. Repository documents stay in English.
41. **H200 GPU sharing:** `configs/linux-h200.yaml` uses `host_lease` for every GPU service until the real server topology is known. Switching to `dedicated` with a host set is configuration only.
42. **WP9 live format** (2026-09-26): spend one canary `gemini-3.1-flash-lite` planner call with `provider_json_schema`. If it is rejected (HTTP 4xx), stop and run the remaining calls with `prompt_only`. The Gemini key file already exists under `.secrets/` (the user confirmed its presence; the PM never opens it). The paid-call count from the dry run is shown to the user before the live run.
43. **WP9 live approval while the user is away** (2026-09-26): the PM may run WP9 live without asking again, with at most 11 `gemini-3.1-flash-lite` calls: 1 canary plus the 10-call plan.
    - A 400 on the canary switches the remaining calls to `prompt_only` (decision 42).
    - A 429, 401, 403 or credential failure stops the run and is reported.
    - The ledger count is recorded in STATUS.
44. **GPU taken by another project while the user is away:** wait and never stop it.
    - Mark the GPU work `BLOCKED`, continue any CPU-only work, and re-check the GPU periodically.
45. **Editor timing and preference** (the answer to the timer question): the user prefers FLUX.2 Klein and other stronger editors, and finds SDXL not very effective.
    - PM reading: do not spend a re-run on SDXL just to change the timer.
    - `editor_service` keeps `time.monotonic`. Its roughly 15.6 ms Windows resolution is documented as a measurement limit.
    - FLUX.2 Klein stays the first dev route; SDXL stays last and is kept as a fallback.
    - **PM quick check** (the user asked for a quick check), `.venv` Python 3.12.10:
      - `time.get_clock_info('monotonic')` reports `GetTickCount64()` with a resolution of 0.015625 s. In a 0.3 s sample, the steps were 15-16 ms.
      - `perf_counter` uses `QueryPerformanceCounter()` with a resolution of 1e-07 s.
      - asyncio's loop clock is also `time.monotonic`, so on this host the batch-window timers themselves have the same granularity.
      - Switching only the recorded timestamps to `perf_counter` would improve the gap measurement, not the batching. The 100 ms SDXL window is well above one tick.
      - Consequence for B2: a FLUX or Qwen window below about 16 ms is effectively one tick on Windows. Size those windows from served HTTP measurements, not from sub-tick values.
46. **WP8 routes:** compare SDXL, FLUX.2 Klein and Qwen-Image-2.1 through `/v1/images/edits`, with `allow_cloud=false`. Qwen-Image runs at the largest size WP12-B2 qualifies.
47. **WP9 Gemini schema 400 (user, 2026-09-26):** the user challenged the canary's "provider schema rejected" label: the local Qwen arm accepts the same schema.
    - **Facts at the time:** the driver had kept only the status code, so the label was an inference, not evidence.
      - `prompt_only` replies passed 10 of 10, so the key and `thinking_level` are not the cause.
      - The projected schema is small: 808 bytes, depth 5, 9 properties, no `$ref`.
      - Google's structured-output page documents integer `enum`, `additionalProperties` and `minItems`/`maxItems`.
    - **Approved:**
      - Record Google's error status and message in the evidence, then make 1 diagnostic call with `provider_json_schema`.
      - If the cause is a project defect that can be fixed, re-run the Gemini schema arm: at most 10 more calls, with the ledger ceiling raised from 15 to 22.
      - The ceiling is a `config.py` constant. Raising it stales the WP12-B1 VLM manifest, so the VLM re-qualification is re-run with it.
    - **Follow-up approval (user):** at most 3 bisect probes, bringing the ledger to 15 of 15.
48. **WP9 ceiling 25 (user, 2026-09-26):**
    - The 22 ceiling was set before the 3 probes, so only 7 of the 10 re-run calls fit.
    - The user chose to raise the ceiling to 25 and run the full 10-call schema plan, so the ledger ends at 25 of 25.
49. **WP8 comparison page (user, 2026-09-26):** produce both a local HTML file under ignored `runs/` and a private claude.ai artifact with the same content.
50. **Qwen-Image-2.1 size on 8 GB (user):**
    - If 1536x1024 does not fit even with the WeeLLM budget levers, try lower resolutions. PM order: 1024x1024, then 768x768.
    - Never label the model `unsupported`. The limit is the 8 GB hardware profile, not the model.
    - Record the largest size that fits as the 8 GB profile's qualified size. Larger sizes are "not fitting the 8 GB profile" and are left for the H200.
    - WP8 then runs Qwen-Image at that size, with the resolution difference stated.
51. **WeeLLM runtime bug (user):** if FLUX.2 or Qwen-Image fails because of a bug in pin `de0fa799`, record the evidence and report `BLOCKED` for that route. Do not patch the library and do not roll back. Continue B3 and WP8 with the qualified editors.
52. **Planner prompt task (user):** add a task that improves the requirement-planner prompt so Qwen3.5-2B segments vi/zh prompts atomically.
    - Verify it with Qwen only; the Gemini ledger is at 25 of 25, so there are no Gemini calls.
    - A new prompt revision stales the VLM evidence, so the VLM re-qualification re-runs after it.
    - PM order: after WP12-B2 and before B3 and WP8, so both use the improved planner.
    - PM guard: it must not overfit the 5 WP9 cases. It keeps the English and control cases green and checks held-out multilingual prompts.
53. **Heavy editor attempt bound on 8 GB (user, 2026-09-26):**
    - Evidence: the first Qwen-Image 2048x2048 service run (batch 2) took 1,035–1,215 s per step against about 30 s per step for the single-request base run. It failed at 3,516 s. The likely cause is memory thrash (WeeLLM layer streaming, and possibly the Windows driver spilling into shared system memory); that is unmeasured.
    - Rule: stop every heavy live editor attempt at 15 minutes, or when its per-step time exceeds 3 times the single-request per-step time at the same size. Record it as "does not fit the 8 GB profile at this size (memory thrash, hardware)" with the measured seconds per step, then step down per decision 50.
    - A single-request pass at a size stays qualified at that size even if concurrency must use a smaller size. The split is recorded as the effective 8 GB topology.
    - The user may optionally set the NVIDIA "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback" so that a spill fails fast. Agents never change driver or OS settings.
    - PM interpretation, pending user review (WP12-B2 QA P2-2): the 15-minute bound applies to one generation call (one batch). A multi-round qualification run may exceed 15 minutes in total when every call stays within the bound and the per-step rule. The Qwen served run took 1,175 s in total with healthy per-step times, so its evidence stands.
54. **FLUX three-reference prompt limit (user, 2026-09-27):** option 1. Compact the compiled instruction for the FLUX reference route to fit the pinned 512-token text-encoder limit, keeping all three ordered references (decision 4). Never truncate silently. A prompt that still exceeds the limit fails closed as `prompt_too_long`.
55. **FLUX reference image size setting (user):**
    - Add a validated, provenance-visible setting that downscales each reference image before it is sent to the FLUX.2 Klein route.
    - `dev.yaml` uses 1 MP (1,048,576 pixels). That matches the pinned Diffusers `Flux2KleinPipeline`, which already resizes any reference above 1 MP to 1 MP.
    - Measure 512x512 during the reference-route re-qualification and report quality and speed. The user chooses the final value later.
    - This does not apply to Qwen-Image-2.1. Code inspection of the pinned `QwenImage21Pipeline`, `pipeline_qwenimage21.py` around line 656, shows that it resizes every condition image to the output area. Downscaling a reference on the project side would only lose detail; the lever for Qwen is the output size.
56. **WP12-B2 implementer decisions (user):**
    - Approved: syncing the four locals with dev, the separate C06 HTTP run and a different SDXL served prompt.
    - The provisional r1-private 500 ms window is re-measured during the reference-route re-qualification. The reference service report is re-run if the window changes (QA P3-5).
    - **Also approved:** a Qwen-Image-2.1 2048x2048 single-request listener on the 8 GB profile.
      - This resolves QA P2-1: a user-approved capacity-1 route.
      - It must expose its true capacity (`max_concurrent_requests: 1`, no micro-batching claim) and must never silently serialize a batch.
      - It is separate from the qualified 1536x1024 batch-two route.
      - WP8 keeps 1536x1024 as its Qwen size (decision 46) unless the user changes it.
57. **Planner prompt acceptance (user):** adopt the new planner prompt only if all of these hold:
    - the vi and zh tuning cases complete;
    - no English, structured or control case regresses;
    - the held-out set is not worse than V09.

    Otherwise keep V09 and report.
58. **While the user is away (user, reconfirmed):** take the conservative, fail-closed option, record it as "PM decision pending user review" and continue. Stop only on a real `BLOCKED`.
59. **r1-private reference size (user, 2026-09-27; confirms the PM decision):**
    - The FLUX reference listener refuses any reference above its configured per-reference pixel cap. It fails closed and never resizes silently on the provider side.
    - Correction and the qualification harness downscale references before sending them, and record that in provenance.
    - Then r1-private is re-qualified at 1 MP (WP12-B2c).
    - Correction of the premise of decision 55: the pinned `Flux2KleinPipeline` does not resize list inputs. The project cap is therefore the only reference-size limit (WP12-B2b finding).
60. **Final FLUX reference cap (user):** decide after viewing images.
    - WP12-B2c produces candidates at 1 MP and at 262,144 pixels (624x416 for a 3:2 reference). The PM views every image and reports a comparison.
    - Until the user decides, profiles keep 1,048,576.
61. **WP12-B2b implementer decisions (user):** all approved.
    - No cap in `dev.yaml`: its FLUX route has no references, and config refuses a cap there.
    - The Qwen 2048 route deadline is 900 s (672 s measured).
    - The capacity-one listener reserves two server connection slots, so that it returns 429 and not 503.
    - Decision 53's 15-minute bound applies per generation call, not per multi-round run. This confirms the PM interpretation.
62. **Timing-flaky tests (user):** add a CPU-only task after WP12-B2c and before WP8.
    - Make `test_managed_embeddings`, `test_editor_process`, `test_gemini_smoke` and the SAM 3 transient-child test deterministic, using events or barriers instead of wall-clock waits.
    - Show that each change does not mask a real race: the test must still fail with the guarded behaviour removed.
    - PM addition from WP12-B2b QA P3-8: `test_knowledge_index.py::test_close_cancels_build_and_drains_embedding_within_configured_bound` is in scope too.
63. **Downscale before refusing on external FLUX routes (user, 2026-09-27; research N041):**
    - `openai_images_edit` FLUX.2 Klein routes (vLLM-Omni) split the raw reference decode ceiling from the downscale target (`reference_max_pixels`). A reference between the two is downscaled with provenance; one above the ceiling is still refused.
    - This replaces the conservative PM decision in the WP12-B2c brief (keep refusing).
    - It is folded into WP12-B2c, so that `config.py` changes only once before the live round.
    - Qwen-Image-2.1 routes gain nothing (SGLang resizes every condition image to the output area) and keep refusing the cap.
    - External routes remain `not_run` live.
64. **Prompt-token guard on external FLUX routes (user):**
    - Per N041, pinned vLLM-Omni truncates FLUX.2 prompts at 512 tokens silently.
    - Correction counts the compiled prompt's tokens with the pinned FLUX.2 Klein tokenizer before calling an external FLUX route. The tokenizer is an artifact-bound, hash-verified project-local file. A prompt over the limit fails closed as `prompt_too_long`, the same as the WeeLLM listener.
    - This is folded into WP12-B2c. Where the tokenizer artifact is missing, fail with a setup error; never fall back to an estimate.
65. **Cross-family delegation with Codex (user, 2026-09-27):** a pilot of Claude PM ↔ Codex routing. The routing is written into CLAUDE.md and AGENTS.md (kept byte-synchronized) only after the pilot is evaluated.
    - **Scope limit (user, same day):**
      - The approval covers only the current plan: WP12-B2c, the decision-62 flaky-test task, WP13, WP12-B3, WP8 and the final report.
      - Any other feature or plan uses Codex only when the user explicitly asks for it.
      - The PM never starts Codex work on its own initiative outside this plan.
      - When the routing is written into CLAUDE.md and AGENTS.md, it must carry this rule: Codex use requires explicit user approval per plan.
    - **Reviewer rule:** the independent reviewer is from a different model family than the implementer.
      - Claude-implemented hard tasks (evidence-hashed code, live GPU, prompts) get both an Opus QA and a Codex review (`review` and/or `adversarial-review`).
      - Claude-implemented easy or medium tasks get a Codex review.
      - Codex-implemented tasks get an Opus QA.
      - The PM verifies every finding by test or reproduction before acting on it. Disagreements are settled by runnable evidence.
    - **Codex writing scope, pilot:** CPU-only tasks, starting with the decision-62 flaky-test task. Live GPU work stays with Claude agents until a pilot shows that Codex's Windows sandbox can use the GPU and run bounded long processes.
    - **Models:** CLAUDE.md §13's Codex column. GPT-6 Luna for easy and medium, GPT-6 Sol for hard work and every adversarial review, and GPT-6 Astra only after Sol attempted the task and a concrete blocker is recorded. Effort is chosen per task, not the local default xhigh. The model actually used is recorded from Codex's own result.
    - **Operation:**
      - One writer in the main checkout at a time; reviews are read-only and may run in parallel.
      - Codex is invoked through `codex-companion.mjs` from PowerShell, because the Bash tool is broken (a truncated shell snapshot).
      - Codex gets the same brief template (Configuration impact) and must return the Configuration audit and the four handoff headings.
      - The prompt restates: no `.secrets/`, `.venv` only, project-local temp and cache, and no commit.
      - Results are labelled "Codex <model> (<effort>) under user delegation", with the session id.
    - **Risks:** ChatGPT quota use; no technical barrier stops Codex from reading `.secrets/` (only the rules do).
66. **Reference cap while the user is away (user, 2026-09-27):** profiles keep 1,048,576. WP12-B2c's 1 MP vs 262,144 image comparison goes into the final report; the user decides on return. WP8 runs at 1 MP.
67. **WP13 attempt budget (user):**
    - At most two candidate prompts: one written by Claude and one by Codex, both evaluated on the same tuning set.
    - Only the better candidate runs on the held-out set, exactly once.
    - If it fails decision 57, keep V09 and continue to WP8.
68. **Codex failure fallback (user):** if Codex is unavailable, the task moves to a Claude agent. This covers exhausted quota, a sandbox that cannot run pytest in `.venv`, and a pilot that fails QA. Reviews then fall back to Opus QA only. The gap is recorded in STATUS and the final report, and the plan is not blocked.
69. **WP8 reference route (user):** if WP12-B2c qualifies the FLUX three-reference route, WP8 also runs it on every case that has references. SDXL, FLUX without references and Qwen at 1536x1024 still run all 14 cases. Decision 53 bounds every generation call.
70. **GPT-6 Astra for high-risk reviews (user, 2026-09-27):** within the plan approved under decision 65, the PM may call Codex GPT-6 Astra for a read-only review of high-risk changes. Astra is used without waiting for a Sol blocker; this relaxes §13's escalation rule for reviews only.
    - **High-risk means:**
      - evidence integrity (hash scopes, evidence validators, digest binding);
      - fail-closed guards whose failure silently changes outputs (prompt truncation, reference cropping, geometry);
      - security (credentials, service keys, TLS);
      - process, GPU and lifecycle safety.
    - **How it runs:** Astra runs as a read-only `task` with `--model gpt-6-astra`, because the `review` commands cannot select a model. Its findings are verified with runnable evidence like any other finding.
    - **Unchanged:** implementation routing keeps §13, where Astra writes only after a recorded Sol blocker.
71. **WP8 references go to the editor (user, 2026-09-27):** "without a reference, how would the model know what to correct".
    - In `sprint4-cases.yaml`, C01 and C13 switch their target references to `send_to_editor: true`. Each has one 1254x1254 reference.
    - C08 stays `false`: its image illustrates the source, not the target.
    - The change is made in WP8 with a fixture test. It supersedes the PM default (keep the fixtures) recorded in the WP12-B2d entry.
72. **WP8 reference variants (user):** cases that send references run two labelled variants.
    - **With references:** a route without reference capability reports `unsupported` truthfully. It never drops the references silently (CLAUDE.md §10).
    - **Without references:** every route runs the same case with no references, clearly labelled, so the comparison shows what the references add.
73. **Qwen-Image-2.1 with references (user):** not qualified for WP8. Qwen reports `unsupported` in the with-reference variant. Qualifying Qwen with references is a separate task after WP8, subject to user approval.
74. **Codex as a helper (user, 2026-09-27):** within the plan approved under decision 65, the PM may give Codex supporting work whenever it helps, because Codex is installed locally.
    - **Allowed work:** read-only analysis, diagnosis, independent candidate designs (for example the WP13 prompt candidate), fixture or documentation drafts returned as text, and reviews.
    - **One writer at a time:** Codex gets `--write` only when no other agent writes to the main checkout.
    - **Testing:** Codex's sandbox cannot start the `.venv` interpreter, so Claude-side agents run tests on anything Codex drafts.
    - **Reviewer rule:** the decision-65 reviewer rule still applies. A Codex draft is reviewed by Claude, and a Claude change by Codex.
75. **Codex-first mode (user, 2026-09-27; N042).** Claude quota is low, so Codex does most of the work.
    - **Writing and review:** Codex GPT-6 Sol writes code. A fresh Codex Sol thread reviews it read-only, with effort matched to risk, and the PM re-runs the tests. Opus QA is used only for high-risk work (evidence hashes, GPU or process lifecycle, security).
    - **GPT-6 Astra:** used rarely, because it is expensive. It replaces decision 70's default Astra reviews. Its main role is a pipeline-level audit of effectiveness against the targets, security and edge cases, run now (N042) and again after WP8. Otherwise it is called only when a high-risk review stays disputed or blocked.
    - **GPU live runs:** Codex writes the code with detailed notes, and an Opus agent runs it on the GPU and fixes bugs. The fixes are recorded for Codex.
    - **Sandbox (user action):** the user granted `CodexSandboxUsers` RX on the per-user Python312 directory. That directory's parent `AppData\Local\Programs` has inheritance disabled, which is the root cause of the earlier `.venv` launch failure. The user also added a deny ACE for `CodexSandboxUsers` on `.secrets`.
    - **Sandbox (PM action, disclosed to the user):** the PM's first `workspace-write` probe triggered Codex's own setup. The setup added Modify for `CodexSandboxUsers` on the project tree and a write deny on `.git`.
    - **Worktrees (user-approved):** decision 74's one-writer rule is read as one writer per checkout. Codex writes in an isolated git worktree under `.tmp/worktrees/` while another agent writes to the main checkout, and its changes are integrated only after that agent's work is committed.
76. **Fix Astra A01 and A03 before WP8 (user, 2026-09-27; N042).**
    - A01: substantive uncovered source text blocks an automatic no-op or authorization and routes the case to review. No keyword list.
    - A03: singular or relational targets do not auto-select `all`; they route to review.
    - The WP runs after WP13 and before WP8. Codex writes it and Opus QA reviews it.
77. **WP8 separates pipeline reachability from editor quality (user, 2026-09-27; N042 A02 and A05).** Reference and missing-object cases use a reviewed plan labelled "reviewed plan" and never count as autonomous success. A reference-aware audit and missing-object planning come after WP8.
78. **Other Astra findings (user, 2026-09-27; N042).**
    - A08 (partially confirmed) joins the decision-76 WP: explicit wording for negative requirements, plus a "no spoon" mapping test.
    - A12 (stale snapshot statements) is cleaned up before WP8.
    - A09 and A10 are known limitations, fixed after WP8. WP8 measures the server-side release bound after a client cancel.
79. **WP8 visual scoring (user, 2026-09-27).** Codex Sol scores every image against a fixed rubric, if its sandbox can view images. The PM reviews all images of the best and worst cases and a random sample of about 20%. Every score names its scorer; if Codex cannot view images, the PM scores them all.
80. **Claude quota exhausted before a GPU step (user, 2026-09-27).** Codex may run the GPU work after the PM probes GPU and loopback access inside its sandbox. The same limits apply: one heavy model at a time, decision-53 bounds, and every process and GPU allocation stopped.
81. **Role split (user, 2026-09-27; in force until the user changes it).** Codex is the main code writer. Claude is the PM (briefs, plans, verification, integration, commits) and runs QA only when needed. GPU runs follow decisions 75 and 80.
82. **Codex runs GPU work (user, 2026-09-27).** It replaces the Opus GPU runs of decision 75, to save Claude quota.
    - PM probe, run in the Codex `workspace-write` sandbox:
      - `torch.cuda` works on the RTX 5070 Laptop GPU: a 1024x1024 matmul, then back to 0 MiB;
      - loopback sockets work;
      - child processes start;
      - `nvidia-smi` works;
      - TMP stays under the project `.tmp`.
    - Codex therefore runs WP13 phase B and the WP12-B2f re-qualification, under the usual limits: one heavy model at a time, the decision-53 bounds, and every process and GPU allocation stopped.
    - An Opus agent is used only when Codex hits a recorded blocker.
    - The user also approved two PM decisions from 2026-09-27: `reference_max_aspect_error` 0.02 (WP12-B2f), and the WP13 rule that a `complete_but_omits_gold` ledger counts as not complete.
83. **Escalation ladder (user, 2026-09-27).** It applies to each task.
    - Codex GPT-6 Sol gets two attempts. A failed attempt means the acceptance criteria are not met, or there is a recorded blocker.
    - Then Codex GPT-6 Astra gets one attempt.
    - Then one Opus agent attempt.
    - If that also fails, the task is marked `BLOCKED` with its cause. The PM moves on to independent work and waits for the user.
    - Every attempt is recorded in the task file.
84. **GitHub Actions quota exhausted (user, 2026-09-27).**
    - CI does not run until the user reports that the quota has reset.
    - Pushes continue after the local gates pass. Missing CI is never reported as passed or failed.
    - Until the reset, every task report records "Windows and Linux CI CPU suite: not_run (Actions quota exhausted)". The Linux CPU suite has no other source here.
    - After the reset, re-run CI on the latest `main` and record the outcome.
85. **Codex replaces Claude agents (user, 2026-09-27; supersedes the Opus parts of decisions 75, 76, 81, 82 and 83).** The remaining Claude quota is reserved for the PM's own decisions on the user's behalf.
    - The PM orchestrates Codex for all implementation, GPU runs and QA. No Claude subagents are launched.
    - Independent QA of high-risk work (evidence hashes, GPU or process lifecycle, security) is a fresh Codex GPT-6 Sol thread at high or xhigh effort, read-only. Opus QA is no longer used.
    - Escalation per task: Sol gets two attempts, then Astra gets one. After that the task is `BLOCKED`. The PM records the cause and continues with independent work.
    - Astra is otherwise used only for the pipeline audits (N042, and again after WP8).
86. **WP13 phase A PM decisions approved (user, 2026-09-27).** The user approved every PM decision given to the Astra escalation attempt:
    - the held-out gold may be corrected once more, only for demonstrably wrong spans or bindings, with the SHA chain recorded;
    - the `deterministic_path` cases `tags-portrait` and `json-nested-escaped` are kept but excluded from the candidate comparison;
    - a binding the ledger cannot express is reported as unscorable, never counted as missing, and an oracle test is added;
    - decision-57 selection uses `effective_complete`, while `strict_complete` (zero invented and zero duplicate items) is reported and breaks ties;
    - a `gpu_live` run fails if `nvidia-smi` fails, or if memory does not return to baseline within tolerance;
    - every runbook step is concrete and stops on a nonzero exit.
87. **Astra gets up to two attempts (user, 2026-09-27; amends decisions 83 and 85).** The escalation per task is now Sol ×2, then Astra ×2, then `BLOCKED`, with the cause recorded. Each attempt is recorded in the task file.
88. **Sol and Astra each get up to three attempts (user, 2026-09-27; amends decision 87).** The escalation per task is now Sol ×3, then Astra ×3, then `BLOCKED`, with the cause recorded. PM interpretation: the change applies from this point on. A task already escalated to Astra (WP12-B2f) stays on Astra and does not return to Sol.
89. **Wide evidence hash scopes approved (user, 2026-09-27).** The WP12-B2f retirement of the definitions-only exemption is approved. Each scope stays at its full import closure, including the 16 formerly excluded modules (+29 files per scope). Any later narrowing needs an import-restructure WP, not an exemption.
90. **WP8 may start after its reviewed plan (user, 2026-09-27).** Codex writes the WP8 plan, and a fresh read-only Sol thread reviews it. When the review passes, the PM starts WP8 without waiting for user approval. The plan is labelled "PM decision pending user review".
91. **Gemini budget raised for this plan only (user, 2026-09-27).** The user allows at most 50 Gemini calls for R2.
    - PM interpretation (conservative, pending user review): 50 is the plan's total ledger ceiling, including the 25 calls already used. That leaves 25 new calls, and a larger reading needs the user's confirmation.
    - The existing crash-safe provider ledger still enforces the ceiling: no automatic retry, and `allow_cloud` stays false outside explicitly budgeted Gemini steps.
    - The approval covers only the current plan.
92. **Push without CI (user, 2026-09-27).** When the Windows CPU suite, QA and GPU evidence gates pass, the PM pushes to origin/main. The report records the Windows and Linux CI suites as not_run (Actions quota exhausted, decision 84), and CI is re-run after the user reports the reset.
93. **A01 coverage threshold 1 approved (user, 2026-09-28).** `min_blocking_uncovered_run_units: 1`. Any uncovered content unit blocks automatic no-op or authorization and routes the case to review. Punctuation and structured-format syntax do not count as content.
94. **Trust boundary approved (user, 2026-09-28).** In-process Python callers are trusted code. Every durable or external input (file, blob, stored job, network) must be resolved and revalidated through the reviewed-authorization registry before use.
95. **WP13 follow-up: a Gemini planner comparison (user, 2026-09-28).** Before choosing a direction for the planner granularity limit, run the Gemini planner on the same tuning cases and score it the same way. The result shows whether the limit comes from the model or from the workflow and contract.
    - PM plan: first re-score the existing WP9 Gemini ledgers, which costs no calls.
    - Then run one live Gemini arm with the V09 prompt on the 5 tuning cases, with at most one repair per case and no automatic retry.
    - The calls count against decision 91's budget. The held-out set stays unused.
96. **WP12-B3 test TLS material moves out of `.secrets/` (user, 2026-09-28; supersedes the `.secrets/` part of decision 24).** The smoke driver creates its dummy certificates, keys and service keys under a project-local `.tmp/` directory and deletes them afterwards. The Codex sandbox, which is ACL-denied on `.secrets/`, can then run B3.
97. **The decision-95 live Gemini arm is not run (user, 2026-09-28).** The user accepted the PM proposal: the identical-prompt replay ([N045](../docs/note/N045-wp13-gemini-planner-replay.md)) answers the model-versus-workflow question, so no Gemini calls are spent. The R2 Gemini budget is unchanged: 0 of 50 used, 25 by the PM reading.
98. **The WP10 re-review is delegated to an agent (user, 2026-09-28).** The user is away from the machine and authorised the PM or an agent to run a fresh `tags-mug` correction job under the current profile, review its plan and SAM support, and register the reviewed authorization.
    - The review uses the existing operator path (`correction review-register` with a `correction-operator-review-v1` decision file).
    - `reviewer_id` names the agent truthfully, never the user. Every report labels the authorization "agent-reviewed under user delegation", not user-reviewed.
    - The PM performs the review personally from the packet that Codex prepares; Codex never approves its own output.
    - Any doubt about the plan or the masks ends in rejection or `needs_review`, not approval.
99. **Two extra Astra attempts for the decision-76/78 WP (user, 2026-09-28; one-off exception to decision 88).** After Astra attempts 1-3 and QA6 (NOT READY: one P2 and one P3), the user granted Astra attempts 4 and 5. If both fail, the WP is BLOCKED again and goes back to the user. This does not change the ladder for other tasks.
100. **FLUX correction prompt budget (user, 2026-09-28).** The correction-to-FLUX instruction measures 810 chat-templated tokens against the listener's hard limit of 512. The fixed template alone is 281 tokens, and a minimal plan is 449 (`.tmp/flux-prompt-diag/REPORT.md`).
    - The user chose a versioned, budget-aware compact FLUX instruction compiler, like the SDXL native projection.
    - It comes with an early token check that uses the listener's exact tokenizer and template. The check runs at review-bundle creation and again before dispatch, so an overlong request never consumes a reviewed authorization.
    - When mandatory requirements or preservation instructions cannot fit, the result is an explicit unsupported or review outcome; nothing is silently dropped.
    - The token limit and the tokenizer/template identity become validated, evidence-bound settings.
    - Codex implements it with Sol QA, followed by one combined GPU re-run of the editor reports and WP10.
101. **Multi-agent routing, review and advisory policy (user, 2026-10-01; supersedes the ladders of decisions 87 and 88).** The full rule is in AGENTS.md/CLAUDE.md section 13.
    - **Models:** Sonnet 5.5 (`claude-sonnet-5-5`) replaces Sonnet 5, and GPT-6.1 Sol (`gpt-6.1-sol`) replaces GPT-6 Sol for all new assignments. Luna (`gpt-6-luna`), Astra (`gpt-6-astra`), Opus 5.5 and Fable 5.1 stay. Historical records keep the model names that actually ran.
    - **Ladder with Codex (default):**
      1. Luna, at most 2 attempts.
      2. Sol 6.1 and Sonnet 5.5, at most 4 attempts (2 by one, then 2 by the other; Sol first by default).
      3. Opus 5.5, at most 3.
      4. Astra and Fable, at most 2 (1 each, in either order), only after Opus fails.
      5. `BLOCKED`, returned to the user.
    - **Claude-only ladder:** Sonnet 5.5 ×3, then Opus 5.5 ×3, then Fable 5.1 ×2, then `BLOCKED`.
    - **Review:** reviewers are fresh agents, never weaker than the implementer, and stronger than Luna for Luna's work.
      - An easy Luna task gets one cross-family review by Sonnet 5.5.
      - A medium Luna task, and any Sol work, gets a fresh Sol 6.1 (same family) plus Sonnet 5.5 (cross-family). High-risk Sol work uses Opus 5.5 instead of Sonnet.
      - Claude work gets a cross-family Sol 6.1 review, plus a fresh Opus 5.5 when the work is high-risk.
      - Astra or Fable review only critical work, when truly necessary.
    - **Advisory:** the PM consults Astra or Fable only on a high-impact, hard-to-reverse decision after its own analysis, once per decision. Astra is used when the question needs code reading or web search, Fable when it needs reasoning only. Answers are recorded as advice, not as user decisions.
    - **Capability check (2026-10-01):** a Luna probe ran web search successfully. A Sonnet 5.5 agent has WebSearch, WebFetch, shell, browser and subagent tools. Routing therefore follows usage balance and these rules, not an assumed capability gap.
    - **In-flight work:** in-flight WPs (B3 security QA, Qwen integration) adopt this policy. Attempts already spent count toward the matching tier.
    - **Full-ID check, verified 2026-10-01:** after the definitions reloaded, `sonnet-qa-high` (frontmatter `model: claude-sonnet-5-5`) reported Claude Sonnet 5.5, `claude-sonnet-5-5`. Exact-ID frontmatter works.
102. **GitHub Actions quota recovered (user, 2026-10-01).** CI and the Linux CPU suite run again for every push. Report their real results, not `not_run`. Claude and Codex usage are also fully available.
103. **CI cost policy (user, 2026-10-01).**
    - **Docs-only commits:** a push that changes only documentation (`tasks/`, `docs/`, `*.md` including AGENTS.md/CLAUDE.md, `.claude/`) skips the Python job. The PM checks the AGENTS.md/CLAUDE.md byte equality locally instead.
    - **Frontend job:** it runs only when `frontend/**` changes.
    - **Concurrency:** a newer run cancels a superseded in-progress run on the same ref.
    - **Push batching:** pushes are batched at milestone ends.
    - **Checking a run:** the PM waits once for each run to complete and then reads it. No repeated polling.
    - **First run under the new quota:** run 36798261655 for `71145c3` failed. Ubuntu had 3 tests that depend on ignored local artifacts (FLUX tokenizer under `models/`, `.tmp/wp13/candidate-D.patch`). Windows hit `timeout-minutes: 15` and was cancelled. Both are fixed in the CI-recovery task.
104. **PM role, concurrency and autonomy (user, 2026-10-01).**
    - **PM:** Claude is PM again. This supersedes the Codex-PM role of the 2026-09-28 continuation plan.
    - **Concurrency:** up to 4 delegated agents may run at once (for example 2 Codex and 2 Claude) on independent work. The GPU always has a single owner.
    - **Autonomy:** the PM continues P3 to P8 without stopping and reports briefly at each phase end. It stops only for a `BLOCKED` task, a product-semantics decision (semantics, thresholds, edit permissions) or before deleting something.
    - **WP10:** the PM reviews and registers the WP10 packet as agent-reviewed; the packet author never approves.
    - **Cleanup:** the old worktrees (`flux-budget-a3`, `flux-budget-qa2`, `wp13`) and the two unused duplicate `.venv` directories may be removed once their content is verified to be in `main`.
    - **Pending briefs:** the pending P3 briefs are committed.

## 2026-09-27 R2 WP13 phase A done: diagnosis, frozen held-out set, scorer, Qwen-only runner, candidate patches

- **State:** phase A `DONE`, accepted by the PM on 2026-09-27. Phase B (GPU) is next. [Task record](R2_WP13_PLANNER_TASK.md); [phase B runbook](R2_WP13_PHASE_B_RUNBOOK.md).
- **Attempts (decisions 83, 85 and 87):**
  - Codex GPT-6 Sol ×2, then GPT-6 Astra ×2. Each was followed by a read-only Sol QA pass (`.tmp/codex-reviews/wp13-phaseA-qa.txt`, `-qa2.txt`, `-qa3.txt`).
  - Astra's second attempt closed the last findings. The PM verified it: 133 WP13, WP10 and planner tests pass, and the runbook enforces the frozen hashes before `git apply`.
- **Diagnosis:** [N043](../docs/note/N043-wp13-planner-unit-diagnosis.md) confirms the V09 prompt/validator unit mismatch (N042 A06).
  - vi-mug returned one 11-unit excerpt, and zh-mug one 5-unit excerpt.
  - json-lake with thinking on is an omission, not a unit problem.
- **Held-out set** (`tests/fixtures/planner_heldout_wp13.json`):
  - 12 cases: 10 on the Qwen path, plus 2 `deterministic_path` controls excluded from the comparison (decision 86).
  - SHA chain: `c21bd69f…`, then `dbbc0ba1…`, then `ec872749…` (CRLF working-copy bytes), then `2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef` (final). The first two corrections are annotation fixes made before any run. The last step is a PM CRLF-to-LF normalization that makes the frozen hash match the repository's LF storage; the tuning hash moved from `3e691713…` to `79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea`, and neither fixture's content changed.
- **Candidates:** frozen before the held-out set existed (`.tmp/wp13/candidates.sha256`). The patches are C (Claude PM) and X (Codex), both unapplied; V09 stays active.
- **Scorer and runner:**
  - `scripts/wp13_planner_score.py` reports `effective_complete` and `strict_complete` (decision 86).
  - `scripts/wp13_qwen_live.py` makes no Gemini calls and allows one repair. It fails on missing GPU evidence and has a global one-use held-out registry.
  - The WP10 manifest now hashes the planner sources.
- **Not run:** phase B; Linux CI (decision 84).
- **Next:** Codex runs phase B per the runbook, then the WP12-B2f GPU re-run as a separate task.
## 2026-09-27 Decision 62 done: deterministic timing tests (Codex pilot)

- **State:** `DONE`. [Task record](R2_D62_FLAKY_TESTS_TASK.md).
  - Written by Codex GPT-6 Sol (high) under decisions 74, 75 and 81. It started in an isolated worktree and was finished in the main checkout.
  - Reviewed read-only by a fresh Codex GPT-6 Sol thread (medium). The PM re-ran the gates.
- **Changes (tests only; no `src/` change, so no evidence is staled):**
  - Five test files replace sleeps and wall-clock windows with events, state checks or injected clocks: `test_managed_embeddings`, `test_editor_process`, `test_gemini_smoke`, `test_knowledge_index` and `test_qwen_requirement_provider`.
  - The SAM 3 transient-child test was left unchanged: it already synchronizes through the child's ready and result frames (20 of 20).
- **Review round:** the Sol review found five P2s. Some bound assertions had been dropped (the 1.0 s knowledge close and the 0.5 s planner deadline), deadline-expiry checks could run early, and three waits were unbounded. Codex fixed all five: the bounds are restored with a documented fixed slack, the deadline checks are event-gated, and every wait is bounded.
- **Evidence:**
  - Each changed test passed 20 of 20. The six files passed 3 of 3 together (182 passed, 2 symlink skips).
  - 22 copied-source mutation proofs failed as intended.
  - PM runs: the full suite gave 4,637 passed and 28 skipped before the review fixes, and the six files gave 182 passed after them; ruff, format and `git diff --check` are clean.
- **Codex pilot notes (for the policy write-up):**
  - Root cause of the earlier sandbox failure: `AppData\Local\Programs` has inheritance disabled, so the Codex sandbox accounts could not execute the per-user Python. The user fixed this with an ACL grant.
  - Child-process tests need the project `.venv` inside the checkout root, so worktrees cannot run them.
  - The first draft weakened two bound checks; the cross-review caught this.
## 2026-09-27 R2 WP12-B2e done: correction-path hash scopes, a fuller served re-check, references at the size multiple

- **State:** `DONE`. Reviewed under decision 75 by Opus QA and a Codex GPT-6 Sol adversarial review; the Astra review planned under decision 70 was replaced by the decision-75 Sol review. Committed with this entry.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report).
  - Task record: [R2 WP12-B2e](R2_WP12_B2E_TASK.md). It holds the scope additions, the exclusion table and how it was verified, the Configuration audit, the digests, the stale list, the decisions and the handoff.
- **Done:**
  - **Opus P2-1 and Codex high (PM option A):** every top hash scope (FLUX and Qwen private HTTP, served, capacity one) now hashes the correction-path, planning, verification and gate modules: 41 more modules each, 105-108 files. 16 exclusions remain (other CLI commands, other services, the Gemini editor route), each with pinned importers and a reason verified by trace and call-site reading. The "bound by their own evidence" claim is removed. A test proves that a change to a newly scoped module stales the report.
  - **Opus P3-1 and P3-2:** the served re-check also compares the listener mode with `concurrency_mode`, the interpreter, OS, machine and 21 runtime distribution versions, the listener URL, and the served Images Edit advertisement, capacity and GPU lease configuration. Profile digests are not compared (binding the evidence changes them); the outcome-relevant fields are compared one by one. Report schemas: served v5, capacity one v2.
  - **Opus P3-3, P3-4, P3-5 and P3-7:** the Jinja mirror and its two fail-closed omissions are documented and tested (the approved template needs neither); the no-torch test goes through `openai_images_prompt_token_counter`; the closure test follows `-m` entry points; the probe fill has an audit row.
  - **Codex medium (PM decision):** every sent reference is rounded down to the route's size multiple (LANCZOS, aspect kept, never upscaled) in correction and both harnesses, with the original and sent size and SHA-256 recorded. 1000x1000 is sent at 992x992 and 1254x1254 at 1024x1024 (r1-private). The managed listener refuses a non-multiple reference with `422 reference_size_not_multiple` on both endpoints.
- **Live on the 8 GB GPU** (0 MiB before and after every step, one heavy model at a time), all bound and recomputed:
  - **Re-run because the changes staled them:** Qwen base 1536 and 2048 and the Qwen service report; FLUX HTTP for r1-private, dev, native-mask and C06; Qwen HTTP dev; served SDXL, FLUX and Qwen dev, served r1-private and Qwen 2048 capacity one.
  - Every candidate and base output is byte-identical to its WP12-B2d run.
  - The served r1-private run recorded all three live refusals from `/v1/images/edits`: 422 `reference_too_large`, 422 `reference_size_not_multiple` and 422 `reference_geometry_mismatch`.
  - Decision 53 held for every generation call (at most 2.24 times the single-request seconds per step, in the dev FLUX served round 0, which was slower than in WP12-B2d; not investigated).
- **Implementer finding (decision 9):** after the two Qwen base runs, three statements in two hashed files (`flux2_private_http.py`, `images_edit_qualification.py`) still described the old behaviour. They were corrected before any report that hashes those files, outside the Qwen base scope, and the source snapshot was re-taken.
- **Pending PM review:** implementer decisions 1-12 in the task record. Consequence for WP13: an edit to any VLM, observation, visual-verifier or `qwen_service` module now stales the FLUX and Qwen private HTTP, served and capacity-one reports, so WP13 needs an editor re-run before it hands off.
- **Reported, not changed:** `docs/note/N042-astra-pipeline-audit-1.md`, an untracked note another agent wrote during this task, has CR line endings.
- **Stale, not re-run:** the VLM manifest `af347642…` (WP13), `configs/qwen-image-2-1.example.yaml` (WP4), the ignored `wp9-*` and `wp10-*` locals, and the `linux-h200.yaml` SDXL placeholder.
- **Gates:**
  - Suite: 4,635 passed, 28 skipped, coverage 87.52 %.
  - 14 of 14 mutants were killed.
  - 58 of 58 profiles load. 82 bound digests recompute, and 26 of 26 composition checks pass.
  - The source snapshot is unchanged since step 03.
  - Lint, format, flake8, mypy, `git diff --check` and LF are clean, except the N042 note.
  - GPU at 0 MiB.
- **Not run:** Linux and the H200; the external vLLM-Omni and SGLang routes; a live 1000x1000 or 1254x1254 reference edit; a quality review of any candidate.
- **Reviews:**
  - **Opus QA** (agent review under user delegation): PASS WITH FIXES, no P0 to P2.
    - Every claimed gate reproduced: 4,635 passed with 87.51 % coverage; 82 digests; 26 of 26 composition checks; the evidence digests; the snapshots.
    - P3-1 was fixed: a missing-GPU-lease test that kills its mutant.
    - P3-2: the definitions-only check of excluded modules misses some import-time side effects. The fix is test-only.
    - P3-3: independent per-axis round-down distorts thin references. `planned_reference_size(31, 1000, 1048576, 16)` gives `(16, 992)`; 4000x120 gives 4000x112.
    - P3-4: the served geometry-mismatch probe cannot pass when the cap is below 2*m^2. It fails closed, and no bound profile is affected.
    - Observation: the served re-check compares the WeeLLM and Diffusers version strings but not their Git commits. The compute child still refuses a wrong commit at load.
    - Implementer decisions 1-11 agreed; decision 12 is moot.
  - **Codex GPT-6 Sol adversarial review** (Codex gpt-6-sol under user delegation, `.tmp/codex-reviews/wp12b2e-adversarial-review.txt`): needs attention, with two medium findings. They are the same issues as Opus P3-3 (aspect distortion) and the Opus observation (a same-version rebuild of a Git-pinned runtime passes the re-check).
- **PM reconciliation (PM decision pending user review):**
  - B2e is committed now. Every bound report is current, and the changes are strictly safer than HEAD, which sent non-multiple references that the pinned pipeline crops.
  - No current evidence is wrong: the live references are square, and a wrong Git commit is refused at load.
  - Fixing these findings edits hashed files and would need another GPU round. They therefore go to a follow-up, **WP12-B2f**, run together with WP13's editor re-run, which WP13 needs anyway:
    - refuse or bound aspect-ratio error on reference round-down;
    - compare the installed VCS commit and module origin for Git-pinned runtimes;
    - have the plan refuse a cap below 2*m^2 for the geometry probe;
    - tighten the P3-2 test;
    - reword the "aspect kept" documentation.
  - Codex writes WP12-B2f under decision 81.

## 2026-09-27 R2 WP12-B2d done: served-report re-check, closed hash scopes, one reference size, torch-free prompt guard

- **State:** `DONE` by the implementer. The reviews found further gaps, which go to WP12-B2e before commit.
  - **Opus QA** (agent review under user delegation): PASS WITH FIXES.
    - P2-1: 62 of the 68 hash-scope exclusions are not bound by any evidence. They include correction-path modules: `result_gate`, `technical_verifier`, `visual_composition`, `correction_runtime`, `reviewed_authorizations`, `support_assembly` and `immutables`.
    - P3-1 to P3-7.
  - **Codex adversarial review** (host default config `gpt-6-sol` at `xhigh`; session `01a0e1f1-c9b2-70e1-9bb3-d569796b3dbf`; output in `.tmp/codex-reviews/wp12b2d-adversarial-review.txt`): "needs-attention".
    - High: the same exclusion gap as Opus P2-1. The two reviews found it independently.
    - Medium: an under-cap reference whose sides are not multiples of 16 (for example 1000x1000) passes the equal-size check, and the pinned pipeline then rounds and center-crops it silently.
  - **PM decisions pending user review (decision 58):**
    - **P2-1, option A (conservative):** hash every executed correction-path module in the top-level scopes and re-run the four top-level reports once. Keep an exclusion only with a per-module reason that the module cannot change a qualified outcome.
    - **P3-1:** the served re-check also compares the recorded library versions (torch, diffusers, transformers, WeeLLM, tokenizers) and the served identity fields. A library upgrade then stales served evidence.
    - **Codex medium:** every sent reference is resized to the route's size multiple with the approved decision-55 downscale transform (LANCZOS, round down, never upscale), and the transform is recorded in provenance. References are not refused for this. This keeps the WP8 1254x1254 references usable and prevents the silent pipeline crop.
    - **WP8 reference route:** every reference in `sprint4-cases.yaml` has `send_to_editor: false`, so under the current fixtures decision 69 would send no references. The PM does not change fixture semantics. The WP8 reference route runs only on cases whose fixtures send references, and the question goes to the user.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`, effort xhigh, skills gpu-live-run, config-audit and handoff-report).
  - Task record: [R2 WP12-B2d](R2_WP12_B2D_TASK.md). It holds the Configuration audit, the digests, the stale list, the severity result, the per-list scope additions and the handoff.
- **Done:**
  - **Codex high, served report:** composition re-reads each managed Images Edit route's `images-edit-qualification.json`. It requires the bound report SHA-256, a current report kind, implementation digests equal to the current bytes, and the current route, binding, listener, service ID, budget and served identity. A stale report fails closed with the reason. Other loaders checked: none needed a fix. The R1 editor-smoke manifest loader binds no implementation digest; it was recorded for the PM.
  - **Codex high, hash scopes:** the Qwen HTTP, FLUX HTTP, served and capacity-one lists are closed over their project imports, enforced by `test_evidence_hash_scopes.py`, with a reviewed 68-module exclusion table. They had been missing 32, 23 and 45 modules.
  - **Severity, settled by test:** without the four modules the Qwen serve child and driver fail to import. A trace of the Qwen flows ran none of them. So the omission was an import-failure risk, not a behaviour change.
  - **Codex medium:** a reference set whose sent sizes differ is refused with `reference_geometry_mismatch`, in correction before any decode, in both harnesses, and on the listener (422 before admission). There is no common-canvas transform, and no WP8 case sends two references.
  - **Opus P2-1:** the prompt guard uses Rust `tokenizers` plus the pinned Jinja chat template. It never imports torch; parity is tested against the transformers tokenizer. Pins: `tokenizers==0.23.2`, `Jinja2==3.1.6`, `MarkupSafe==3.0.3`.
  - **Opus P3-2:** the guard applies by model identity. Relabelling `runtime_id` no longer skips it.
  - **Opus P3-3:** the 9B setup error says that no approved 9B tokenizer manifest exists.
  - **Opus P3-5:** `Field(le=EDITOR_SOURCE_MAX_PIXELS_LIMIT)`, plus the audit rows.
- **Live on the 8 GB GPU** (0 MiB before and after every step), all bound and recomputed:
  - **Re-run because the changes staled them:** Qwen base 1536 and 2048 and the Qwen service report; FLUX HTTP for r1-private, dev, native-mask and C06; Qwen HTTP dev; served SDXL, FLUX and Qwen dev, served r1-private and Qwen 2048 capacity one.
  - Every candidate and base output is byte-identical to its previous run.
  - The served r1-private run recorded both live refusals from `/v1/images/edits`: 422 `reference_too_large` and 422 `reference_geometry_mismatch`.
  - Decision 53 held for every generation call.
- **Implementer error, corrected:** the rebind script wrote `././runs/...` paths into nine profiles. Normalizing them staled the three Qwen reports that record listener path strings (Qwen HTTP dev, served Qwen 1536, capacity-one 2048), so those were re-run. The superseded reports are unbound under `runs/r2-wp12b2d/superseded-doubled-path/`. A lesson was added.
- **Pending PM review:** implementer decisions 1-10 in the task record. Open follow-ups: approval of a 9B tokenizer manifest; optionally, an implementation digest for the R1 editor-smoke manifest loader.
- **Stale, not re-run:** the VLM manifest `af347642…` (WP13), `configs/qwen-image-2-1.example.yaml` (WP4), the ignored `wp9-*` and `wp10-*` locals, and the `linux-h200.yaml` SDXL placeholder.
- **Gates:**
  - Suite: 4,574 passed, 28 skipped, coverage 87.48 %.
  - 12 of 12 mutants were killed.
  - 58 of 58 profiles load. 82 bound digests recompute, and 26 of 26 composition checks pass.
  - The hash-scope snapshot is unchanged.
  - Lint, format, flake8, mypy, `git diff --check` and LF are clean.
  - GPU at 0 MiB.
- **Not run:** Linux and the H200; the external vLLM-Omni and SGLang routes; a quality review of any candidate.

## 2026-09-27 R2 WP12-B2c done: listener reference cap, capped references on every path, prompt-token guard

- **State:** `DONE`. The independent reviews under decision 65 found gaps that go to WP12-B2d before WP8 uses the reference route.
  - **Opus QA** (agent review under user delegation): PASS WITH FIXES. P2-1: the torch-importing tokenizer loader. P3-1 to P3-6.
  - **Codex adversarial review** (Codex, host default config `gpt-6-sol` at `xhigh`; the job record does not name the model; job `review-muj882tr-l1ala6`, session `01a0e0ca-6d61-7a51-8b1a-85db09fa9cea`; output copied to `.tmp/codex-reviews/`): "do not ship yet".
    - High: correction accepts served capability evidence without re-checking the served report's implementation digest (`external_openai_services.py:351-364`).
    - High: the Qwen HTTP hash scope omits four imported modules.
    - Medium: mixed-aspect references are center-cropped silently by the pinned pipeline.
    - Codex could not run `.venv` Python in its sandbox ("missing base interpreter").
  - **PM reconciliation:**
    - The served-digest gap predates B2c; the implementer flagged it too.
    - The Qwen scope severity is disputed (Codex: behaviour change; Opus: import failure only). WP12-B2d settles it with a runnable test, and adds the modules either way.
    - The mixed-aspect crop is real and matters for WP8 references.
    - All of these, plus Opus P2-1, P3-2, P3-3 and P3-5, go to WP12-B2d. P3-6 (a new flake) goes to the decision-62 task.
  - **Implementer decisions 1, 3, 4 and 5 (QA-listed):** PM decision pending user review (decision 58).
    - 1: r1-private correction has no SDXL fallback; this is accepted as an evaluation-only profile.
    - 3: the raw ceiling is 16,777,216.
    - 4: the P2-1 re-qualification is paid now in WP12-B2d.
    - 5: the 9B vLLM-Omni example stays fail-closed without an approved tokenizer.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`, effort xhigh).
  - Task record: [R2 WP12-B2c](R2_WP12_B2C_TASK.md). It holds the Configuration audit, the digests, the comparison, the stale list and the handoff.
- **Done:**
  - Decision 59: the listener refuses a reference above `max_pixels_per_reference` with 422 `reference_too_large`. Correction, the HTTP harness and the served harness downscale first and record the original and sent size and SHA-256.
  - Decision 63: `max_raw_reference_pixels`.
  - Decision 64: the pinned FLUX.2 Klein tokenizer counts every prompt for an external FLUX route. More than 512 tokens is refused before transport; a missing artifact is a setup error.
  - The r1-private order is `[flux2-klein-images-edit]`.
  - QA P3-1 and P3-3 to P3-6 are closed.
- **Live on the 8 GB GPU** (0 MiB before and after every step), all bound and recomputed:
  - **r1-private three-reference FLUX route:** qualified at 1,048,576 pixels per reference, with references sent at 1248x832.
    - HTTP: a 104.4 s reference request, peak 6,110 MiB, and the cap probe refused with 422.
    - Served: a 104.5 s reference edit at 5,988 MiB; 3 of 3 rounds batched with 16 ms gaps. The 100 ms window stays, so the service report stays valid.
    - It is now usable for WP8 (decision 69).
  - **Re-runs, because their hash scopes changed:**
    - FLUX HTTP for dev, native-mask and C06, and Qwen HTTP for dev.
    - Served SDXL, FLUX and Qwen for dev.
    - Qwen 2048 capacity one.
- **Decision 60 comparison (unbound diagnostic):** at 262,144 the reference edit took 66.6 s against 104.5 s, and peaked at 4,294 MiB against 5,988 MiB. In one seed a second, cut-off handle came from the mirrored reference. The images are under `runs/r2-wp12b2c/compare/`. Profiles keep 1,048,576 until the user decides (decision 66).
- **Pending PM review:** decisions 1-11 in the task record. They include:
  - the torch-based tokenizer loader (about 3.0 s and 600 MiB RSS);
  - the 9B example failing closed (no approved tokenizer);
  - the Qwen HTTP hash-scope gap (`qwen21_qualification.HTTP_IMPLEMENTATION_FILES` omits three imported files);
  - the `Field(le=67_108_864)` literal;
  - served-evidence composition that does not recheck the driver implementation digest.
- **Stale, not re-run:** the VLM manifest `af347642…` (WP13), `configs/qwen-image-2-1.example.yaml` (WP4), the ignored `wp9-*` and `wp10-*` locals, and the `linux-h200.yaml` SDXL placeholder.
- **Gates:**
  - Suite: 4,501 passed, 28 skipped, coverage 87.39 %, with no decision-62 flake.
  - 11 of 11 mutants were killed on isolated copies.
  - 58 of 58 profiles load. 82 bound digests recompute, and 26 of 26 composition checks pass.
  - The hash-scope snapshot is unchanged.
  - Lint, format, flake8, mypy, `git diff --check` and LF are clean.
  - GPU at 0 MiB.
- **Not run:** Linux and the H200; the external vLLM-Omni and SGLang routes (decision 63); a live mixed-aspect reference case; a quality review of any candidate.

## 2026-09-27 R2 WP12-B2b done: compact FLUX reference prompt, reference cap, capacity-one Qwen 2048

- **State:** `DONE`. The FLUX three-reference route stays `BLOCKED` on memory rather than prompt length, until WP12-B2c (decision 59).
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`).
  - Independent Opus QA (agent review under user delegation): PASS WITH FIXES, no P0 to P2. QA added tests and fixed a `configs/README.md` sentence. P3-1 to P3-6 go to WP12-B2c; P3-8 goes to the decision-62 task.
  - Stale: the VLM manifest `af347642…` (the `config.py` bytes changed). WP13 re-qualifies it.
  - Task record: [R2 WP12-B2b](R2_WP12_B2B_TASK.md).
- **Done:** decisions 54 (compact reference prompt, 277 tokens for three references instead of 622), 55 (validated per-reference pixel cap with provenance) and 56 (a separate capacity-one Qwen-Image-2.1 2048x2048 listener and route with a real 429 `overloaded`). QA P3-2, P3-5 and P3-6 are closed.
- **Live results on the 8 GB GPU** (0 MiB before and after every run), all bound and recomputed:
  - the r1-private FLUX service report at the new 100 ms window;
  - FLUX private HTTP for dev and the native-mask and C06 examples; Qwen private HTTP for dev;
  - Qwen 2048 base (671 s, 33.6 s per step) and the capacity-one served run (429 `overloaded` observed, one request admitted and completed);
  - served SDXL (5 of 5 rounds batched), FLUX (3 of 3) and Qwen at 1536x1024 (2 of 2).
- **Blocked:** the r1-private three-reference FLUX route. The listener accepts full-size references, and three 1536x1024 references peak at 7,272 MiB against the 6,144 MiB budget. The correction-side 1 MP cap would fit (5,988 MiB in an unbound diagnostic; 4,298 MiB at 262,144 pixels), but nothing on the listener enforces it. The pinned pipeline's own 1 MP reference resize is a no-op for the adapter's list input, so decision 55's premise does not hold on the managed route. Needs a PM or user decision (options in the task record).
- **Decisions pending PM review:** listed in the task record (no cap in dev, the 262,144 comparison, the `config.py` comment fix, the 900 s Qwen 2048 deadline).
- **Stale, not re-run:** VLM manifest `af347642…` (hashes `config.py`), the r1-private HTTP binding and served placeholder, `configs/qwen-image-2-1.example.yaml`.
- **Gates:** 4,430 passed, 28 skipped, coverage 87.33 % (an earlier run hit the known `test_gemini_smoke` overlap timing flake once; it passes alone). 7 of 7 mutants killed. 51 of 51 profiles load; every bound digest recomputes; every listener and route composes except the blocked r1-private pair. Lint, format, flake8 and mypy clean; `git diff --check` clean; LF on every changed file. GPU at 0 MiB.
- **Not run:** the r1-private HTTP and served runs at a capped size; Linux and the H200.

## 2026-09-27 R2 WP12-B2 done: FLUX.2 Klein and Qwen-Image-2.1 live re-qualification

- **QA:** independent Opus QA (agent review under user delegation): PASS WITH FIXES. P2-1 is resolved by decision 56; P2-2 is the PM interpretation under decision 53. Details are in the task record.
- **State:** `DONE`. The FLUX three-reference route remains `BLOCKED` until decisions 54 and 55 are implemented and re-qualified.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`).
  - Task record: [R2 WP12-B2](R2_WP12_B2_LIVE_REQUAL_TASK.md).
- **Live results on the 8 GB GPU** (0 MiB before and after every run):
  - **FLUX.2 Klein, dev:** base, service, private HTTP and served Images Edit passed at 1536x1024. The served run had 3 of 3 concurrent rounds micro-batched, with every round candidate local.
  - **Qwen-Image-2.1:** qualified at 1536x1024 for base, service, private HTTP and served Images Edit. The served run had 2 of 2 rounds micro-batched.
    - 2048x2048 passed as a single request only (unbound evidence).
    - The two-request batch at 2048x2048 thrashed, both at the default budget (1,035-1,215 s per step, 974 MiB in shared GPU memory, read-only counter) and at the smallest WeeLLM budget (213 s per step).
    - Recorded per decision 53 as not fitting the 8 GB profile, left for the H200. Effective 8 GB topology: 1536x1024 with a batch of two.
  - **SDXL:** the served re-run on the final driver passed, with 5 of 5 rounds batched.
- **Blocked:** the FLUX.2 Klein three-reference HTTP run (decision 4). The V06 compiled reference instruction counts 622 tokens against the pinned 512-token FLUX text-encoder limit, so it is refused as `prompt_too_long`. It needs a PM or user decision. It is not a WeeLLM bug (decision 51).
- **Windows** (from measured gaps, decision 45): FLUX 100 ms, Qwen 500 ms, SDXL unchanged at 100 ms.
- **Budgets:** the Qwen deadline is 900 s and its route timeout 1,080 s. The four locals use a 1,400 s candidate budget and a 4,500 s job budget.
- **Gates:** 4,334 passed, 28 skipped, coverage 87.20 %. 10 of 10 mutants were killed. 54 profiles load, and every bound digest recomputes. Lint and types are clean.
- **Decisions pending PM review:** listed in the task record.
- **Not run:**
  - the FLUX three-reference HTTP and served runs;
  - `configs/qwen-image-2-1.example.yaml`;
  - Linux and the H200.

## 2026-09-25 R2 WP7 done: external Images Edit routes in durable correction

- **State:** `DONE` once pushed and CI passes.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`).
  - Independent Opus 5.5 QA (`opus-qa-high`, agent review under user delegation) ran three rounds: APPROVE WITH FIXES, then APPROVE WITH FIXES, then APPROVE.
  - Task record: [R2 WP7](R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md).
- **Done:**
  - `openai_images_edit` is a real durable-correction candidate route (`openai_images_correction_route.py`):
    - capability equality with evidence schema v2;
    - reviewed authorization and policy re-checked before each call;
    - every HTTP or ambiguous error goes to review with no retry;
    - cancel ends `CANCELLED` and the deadline ends `TIMED_OUT`.
  - The user decisions in items 5-15 above are implemented:
    - required `data_boundary`, read through one `route_uses_cloud_boundary` helper;
    - the `third_party` evaluation-only invariant;
    - self-hosted production only with bound live-endpoint evidence;
    - the `seed` extension allowlist;
    - mask encoding `openai_alpha | binary | none`;
    - a `source_size_multiple` preflight plus an advanceable reference-geometry refusal;
    - explicit FLUX.2 Klein `model_variant` 4B or 9B, with 9B needing a license acknowledgement;
    - a full 40-hex `runtime_revision` for live-qualified routes;
    - `allow_cloud` at load time for `third_party` routes.
  - New example profiles:
    - vLLM-Omni FLUX.2 Klein 4B and 9B;
    - SGLang Qwen-Image-2.1 (source only, multiples of 32).
    - All are evaluation-only, with all-zero digests that fail closed until real evidence is bound.
  - Test-only loopback mocks are in `tests/support/images_edit_mocks.py`, and an isolation test proves runtime can never reach them.
  - N030 addendum C records the official-source research on the FLUX.2 Klein 4B and 9B licenses and on vLLM-Omni support.
  - A leaking probe test is fixed with a `make_probe_image` fixture.
- **Gates (Windows):**
  - Full suite: 3,121 passed, 17 skipped, 1 xfailed, 85.82%.
  - ruff, format, flake8, mypy (125 files), compileall, cmp and diff-check are clean.
  - `runs/` is back at 160 directories.
- **Stale evidence (PM decision, accepted until WP12):** `runs/r2-wp4-flux-http-{dev,eval,reference}-v2` and `runs/r2-wp4-qwen-http-{dev-v2,reference-v3}`.
  - The dev FLUX route cannot serve until the WP12 editor re-qualification.
- **Not run:**
  - live vLLM-Omni, SGLang or third-party calls, GPU and network;
  - the Linux suite, which runs in CI on push.
- **Open (need a real endpoint):**
  - vLLM-Omni's real size multiple and 1 MP cap (the examples use a conservative 32 and 1 MP);
  - the SGLang reference-image limit;
  - the real served model names.
- **CI:** run `36148963591` passed on Ubuntu 24.04 and Windows. WP7 is `DONE`.
- **Next:**
  - WP11 was dispatched to a delegated Opus 5.5 agent (`opus-implementer-high`) with the PX-01 brief amendment and decisions 1, 5-17.
  - WP10 follows WP11, because both edit `config.py`.

## 2026-09-26 R2 WP12-C done (static): Dockerfiles, compose example and validation test

- **State:** `DONE` for the static scope once pushed and CI passes. The image build and container start are `not_run` (user decision 23).
  - Implemented by a delegated Sonnet 5 agent (`sonnet-implementer-medium`).
  - Independent Sonnet 5 QA (`sonnet-qa-medium`, agent review under user delegation) ran two rounds:
    1. APPROVE WITH FIXES: one P1, one P2 and two P3.
    2. APPROVE.
- **Result:**
  - **Dockerfiles:** six under `deploy/docker/` (correction, knowledge, SAM 3, editor, embedding, VLM).
    - Each uses a digest-pinned base (N040) on the CUDA line of its tested profile, and runs as one non-root UID/GID.
    - Nothing from `.secrets/`, `models/`, caches or `.venv` enters an image, and `.dockerignore` enforces this.
  - **Compose:** `deploy/compose.example.yaml` wires each service to its standalone example profile.
    - `models/` and `.secrets/` are mounted read-only, with a shared `.tmp/gpu-leases` volume for `host_lease`.
    - No mount leaves the project.
  - **Installs:** every image installs only through `-r <tracked requirements file>`. The editor image therefore follows the WeeLLM pin in `requirements-flux-private-eval.txt`.
  - **Build requirements:** the new `requirements-build.txt` owns the `setuptools` pin, and `requirements-dev.txt` includes it, so no runtime image installs the dev tooling.
  - **Validation test:** `tests/unit/test_wp12c_docker_compose.py` enforces every rule, with a failure case for each.
- **QA fixes:**
  - **P1:** the editor Dockerfile had hand-copied the stale WeeLLM pin inline.
  - **P2:** the mount check missed Windows drive-letter sources.
  - **P3:** the forbidden COPY paths and the models-mount scope.
- **Open items for WP12-D:**
  - the compose placeholder hostnames (`*.internal.example`) and the TLS wiring;
  - the Linux llama.cpp pin for the VLM image (a documented capability limit);
  - a live check of the `cu130` wheel index.

## 2026-09-26 R2 WeeLLM pin bump done: `de0fa799329d` (user decision 39)

- **State:** `DONE` once pushed and CI passes.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-xhigh`). Task record: [R2 WeeLLM pin bump](R2_WEELLM_PIN_BUMP_TASK.md).
  - Independent Opus 5.5 QA (a general-purpose agent following `opus-qa-high`, agent review under user delegation) returned APPROVE WITH FIXES. It found one P2, a lesson procedure, which the PM fixed, and three P3 items, which the implementer fixed.
  - The `opus-qa-high` definition could not start: its preloaded review skills call Bash, and Bash is broken in this session since the desktop app auto-update.
- **Result:**
  - **Pin:** WeeLLM moved to `de0fa799329d24448fbdad65fcea57eaa6d653ba`. The wheel SHA-256 is `2d6b38e2…eaa3`, and `direct_url.json` and `pip check` were verified.
  - **Upstream diff:** checked independently. Only `resolve_model_path`, which the project never reaches, and the MiniMax H3 files, which are imported but never called, changed. Every module the project uses is byte-identical.
  - **Sites moved:** the requirements pin, `config.WEELLM_REVISION`, the FLUX and Qwen-Image runtime labels, the descriptor label, `configs/dev.yaml`, the four example profiles and the ten ignored local profiles (backed up under `.tmp/weellm-bump/local-backup/`).
  - **New load-time rule** (PM decision pending user review, away policy): any route `runtime_revision` or `expected_runtime_revision` with the `weellm:` prefix must be exactly `weellm:<WEELLM_REVISION>`.
  - **CPU header checks on the new build:** the FLUX 149-to-169 exact cover and the Qwen-Image-2.1 component closure are unchanged.
- **Gates:**
  - 4,008 passed, 28 skipped; coverage 86.87%.
  - Lint and types are clean. 36 of 36 profiles load. `runs/` stays at 162.
  - The mutants were re-run on an isolated copy with an import-origin check.
- **Evidence staled** (WP12-B re-qualifies; never re-bind): 13 profile-bound FLUX and Qwen-Image reports now fail on `runtime_revision`, plus 75 JSON files that carry the old label. The SDXL reports still parse.
- **Process finding:** the implementer's first mutant pass edited tracked files in place while the WP12-C agent ran tests in the same tree. It was superseded by isolated runs, and the lesson was updated.
- **Not run:** live FLUX.2 Klein and Qwen-Image-2.1 on the new pin (WP12-B), Linux, and a clean-runner install.

## 2026-09-26 R2 WP12-D done (docs): deployment guide

- **State:** `DONE` for the documentation scope.
  - Written by a delegated Sonnet 5 agent (`sonnet-implementer-medium`).
  - The PM reviewed it directly (documentation only) and corrected two status codes in the troubleshooting table:
    - `correction_admission_full` is 429;
    - served-endpoint input refusals are 400 or 413, while backend prompt refusals are 422.
- **Result:** `docs/deployment.md`, linked from `docs/README.md` and README, covers:
  - topology and protocols;
  - standalone profiles and downstream identity binding;
  - inbound keys, TLS modes and outbound trust;
  - GPU sharing and the H200 `host_lease` default;
  - admission, backpressure and health;
  - scaling, Docker and compose;
  - the open items;
  - a troubleshooting table.
  - Every capability is labelled as CPU-tested or live-qualified. Nothing is live-qualified until WP12-B.
- **Gates:** 4,008 passed, 28 skipped, 86.86%; links resolve; `git diff --check` and LF are clean.
- **Next:** after WP12-B runs, update section 1 and section 7 of the guide with the live evidence.

## 2026-09-26 WP12-B blocked: GPU shared with another project

- **Unblocked (2026-09-26):** the user reported that the other project's agent had finished. The PM confirmed 0 MiB used and no compute processes, then dispatched WP12-B1 (SAM 3, managed llama.cpp, SDXL).
- **State at the time:** `BLOCKED`.
- **Cause:** the `caption_text_to_image_pipeline` project's `llama-server` (PID 35424) holds about 2.3 GB of the 8 GB GPU.
- **PM decision:** the PM never stops another project's process. WP12-B would measure VRAM, concurrency and 2048x2048 feasibility on a shared GPU, which would give wrong evidence.
- **To unblock:** the user stops that process or approves stopping it. The WP12-B brief is ready in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md).

## 2026-09-26 R2 WP9-B: live runs, the schema rejection found and fixed

- **State:** `DONE` for WP9. The PM did this work directly.
  - The fix is live-verified: `full-schema-fixed` (`66f46bc`) returned 10 of 10 valid Gemini replies with `provider_json_schema`, and the ledger is at 25 of 25.
  - Planner ledger complete: Qwen thinking off 3/5, Qwen thinking on 3/5 (5–6x the latency), Gemini 5/5. See N029.
  - The VLM re-qualification for the `config.py` ceiling change is done: `af347642…`, 5 of 5 steps passed, full suite 4,291 passed, 87.12%.
- **Live results:** see [N029](../docs/note/N029-vlm-multilingual-weakness-and-runtime-settings.md), under the addendum on the live runs and the schema rejection.
  - **Canary:** HTTP 400.
  - **Full `prompt_only` run:** 30 of 30 results valid.
  - **User decision 47 probes:** gemini-3.1-flash-lite rejects the planner schema's `minItems`/`maxItems` with a generic `INVALID_ARGUMENT`, although they are documented. Integer `enum` and `additionalProperties: false` are accepted.
- **Ledger:** 15 of 15 used (1 canary, 10 full, 1 diagnostic, 3 probes). All 15 were user-approved (decisions 43 and 47).
- **Changes:**
  - Google's error `status` and message are recorded as `provider_error`, with the key redacted and a bounded length. Evidence schema v2 also records the exact provider schema.
  - `run --provider-schema-omit` is a diagnostic-only option.
  - `minItems`/`maxItems` are now local-only in the Gemini projection. `check_structural_constraints` (`enum`, `const`, `required`, `additionalProperties`, array bounds) runs on every arm after its stage validator.
  - The ceiling is 25 in `config.py`, `gemini_call_ledger.py` and `configs/dev.yaml` (decisions 47 and 48). `f1e7f85` set it to 22, and the follow-up commit sets 25.
- **Staled:** the `config.py` change stales the WP12-B1 WP10 VLM manifest. It is re-run before WP12-B2, and never re-bound.

## 2026-09-26 R2 WP12-B1 done: SAM 3, managed llama.cpp and SDXL live re-qualification

- **State:** `DONE`, committed after independent QA (agent review under user delegation: APPROVE WITH FIXES, then a fix round). See [R2 WP12-B1](R2_WP12_B1_LIVE_REQUAL_TASK.md).
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`).
- **Live results on the 8 GB GPU**, which was at 0 MiB before and after:
  - **SAM 3:** 7 cases, peak 2,994 MiB.
  - **VLM:** the WP10 manifest was re-qualified (`112b2ab1…`). It was superseded after the WP9 `config.py` change by `runs/r2-wp12b1/vlm-post-wp9/` (`af347642…`), which matches 40 of 40 against `66f46bc` sources, peak 2,340 MiB, GPU 0 MiB before and after.
    - The VLM manifest is a record, not a profile-bound gate, so nothing in `configs/` needed re-binding.
  - **SDXL:** base qualification peak 7,254 MiB. The service micro-batched with a 100 ms window.
  - **Served `/v1/images/edits` endpoint:** 3 refusals, 3 edits, and 5 of 5 concurrent rounds micro-batched.
  - **Quality limit:** partial SDXL edits did not make the mug blue.
- **New:** `images_edit_qualification.py`, a served-endpoint qualification driver (Windows, SDXL only). `editor_service.py` now reports `recent_batches` for every backend. Evidence is bound in `configs/dev.yaml` and the example profiles.
- **Batch window:** the SDXL window moved from 10 ms to 100 ms. Arrival gaps were 0 to 46 ms, and the Windows monotonic clock ticks every 15.625 ms (decision 45).
- **Gates:** 4,273 passed, 28 skipped, coverage 87.10%. 11 of 11 mutants were killed on an isolated copy, and 86 of 88 evidence-hash checks passed. The 2 failures are the expected fail-closed GPU-1 placeholders in `configs/services/editor-sdxl.example.yaml`.
- **Known gaps** (PM decision pending user review; recorded, not fixed):
  - **P2-3:** Linux has no served-endpoint runner, so the `linux-h200.yaml` routes cannot be qualified yet. The H200 window stays a placeholder.
  - Round candidates are not locality-checked. A test pins the gap. B2 adds the check and re-runs the served qualification, because the driver is in the HTTP evidence hash.
  - **P3-8:** `recent_batches` exposes request IDs on a keyless loopback service. Low risk.
- **Staled next:** the WP9-B ceiling change (decision 47) edits `config.py`, which stales the WP10 VLM manifest. The VLM re-qualification re-runs right after it.

## 2026-09-26 R2 WP9-A done (CPU): evaluation-only Gemini diagnostic arm

- **State:** `DONE` for the CPU scope. Commit `9d9b787` was pushed to origin/main. The live canary and the full run (decisions 42 and 43) are still pending.
- **Result:** see [R2 WP9](R2_WP9_GEMINI_DIAGNOSTIC_TASK.md).
  - A `vlm_diagnostic` profile section, off by default and `null` in every tracked profile.
  - One provider-neutral stage request shared by Qwen and Gemini, validated against the full original schema.
  - A durable diagnostic call ledger capped at 15.
  - The `scripts/wp9_gemini_diagnostic.py` driver, with a dry run, a one-call canary and a stop on the first systemic provider rejection.
- **Commit split:** the tree also held uncommitted WP12-B1 edits. The PM staged only the WP9 `vlm_diagnostic` blocks of the six profiles that B1 also touches; B1's hunks stay in the working tree.
- **Gates on the exact commit:**
  - The full suite ran in a detached worktree at `9d9b787`: 4,143 passed, 34 skipped.
  - 56 tests failed there only because the CLI and process launchers require `sys.prefix == <project_root>/.venv`, and a worktree under `.tmp/` has no `.venv/`.
  - Those 8 test files (229 tests) pass in the main checkout.
  - Coverage comes from the implementer's final gate run on the shared tree with the B1 work excluded: 4,205 passed, 28 skipped, 87.07%. CI on a clean checkout is the independent check.

## 2026-09-26 R2 WP12-A2 hardening done: QA round-2 follow-ups

- **State:** `DONE`. Commit `b2b640e` was pushed to origin/main, and CI run 36225012519 passed.
  - Implemented by the same delegated Opus 5.5 agent (`opus-implementer-high`).
  - Independent Sonnet 5 QA (`sonnet-qa-medium`, agent review under user delegation) returned APPROVE with two non-blocking P3 notes.
- **Result:**
  - **P3-a:** a `binary` route always sends an 8-bit mode `L` mask; a mode-`1` project mask is re-encoded, other modes are refused.
  - **P3-c:** the dead `correction_production._RouteExecutor` path is removed. Correction accepts only `openai_images_edit` and `gemini_interactions` routes, checked before any store opens.
  - **P3-d:** the evidence hash lists now cover the composite and restore code, and the served endpoint in the service lists. `tests/unit/test_evidence_hash_scopes.py` guards them.
  - **P3-e:** `correction_pipeline.route_size_multiple` is the single size-multiple rule.
  - **P3-f:** `image_headers.require_single_frame_image` refuses animated PNG and WebP sources and references (`image_not_single_frame`, HTTP 400) on `/v1/images/edits` and in the shared local-editor decoder.
  - **R1 examples:** the four R1 examples that still order project routes carry a comment saying they no longer compose for durable correction.
  - **Flaky test:** the pre-existing flake is fixed; 60 of 60 and then 30 of 30 fresh-process runs passed.
- **Gates:** 3,900 passed, 28 skipped; coverage 86.85%. Lint, types, diff-check and LF are clean. 36 of 36 profiles load; `runs/` stays at 162. 79 implementer mutants and 3 independent QA mutants were all killed.
- **Evidence staled** (WP12-B): FLUX and Qwen HTTP qualification, Qwen base qualification, the FLUX and local-editor service concurrency smokes, and the SDXL editor smoke.
- **PM decisions pending user review:**
  - the dead path is removed rather than kept as a raising branch;
  - the new error code `image_not_single_frame`;
  - a WebP whose animation flag is set is refused even with no animation chunks.
- **Open P3 notes:**
  - the 8-bit mask depth is two separate constants, on the client and on the endpoint;
  - the rewritten flaky test keeps a wall-clock margin under extreme host load.

## 2026-09-26 R2 WP12-A2 done: served Images Edit endpoint and transport options

- **State:** `DONE`. Commit `d9a50e4` was pushed to origin/main, and CI run 36222996349 passed on Ubuntu 24.04 and Windows.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`) from the WP12-A2 brief in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md).
  - Independent Opus QA (`opus-qa-high`, agent review under user delegation) ran two rounds:
    1. APPROVE WITH FIXES: three P2 and ten P3.
    2. APPROVE: seven follow-up P3 items, none blocking.
  - The desktop app restarted for a Microsoft Store auto-update between the fix round and the QA re-check. No work was lost, and both agents resumed from their transcripts.
- **Result:**
  - **Served endpoint:** every self-hosted editor listener serves `POST /v1/images/edits` (`images_edit_endpoint.py`). Correction reaches local editors only through `editor.openai_images_routes` (user decision 9).
    - The dev order is `[flux2-klein-images-edit, sdxl-images-edit]`.
    - Correction refuses every ordered `project_editor_v1` route before any store opens.
    - A standalone `service_profile: correction` also refuses it at load. Full profiles still load, but cannot compose correction with such a route.
  - **Mask checks:** `openai_alpha` and `binary` masks are refused unless they are 8-bit and single-frame, checked from the PNG structure rather than Pillow's decoded mode.
  - **Transport options** (user decisions 25, 26, 30-35):
    - `candidate_color_metadata`;
    - per-route `mask_dilation_px` (dev 0), applied to both the editor mask and the composite mask;
    - per-route `max_resolution` (dev None): downscale only, longest side equal to the value, sides rounded down to the size multiple, bicubic restore and composite inside the mask, with a `sent_resize` record on every result, failed ones included;
    - `weight_quantization none|fp8`;
    - separate vLLM and SGLang safetensors identities (`vlm_identity.py`).
  - **Prompt limits:** the FLUX.2 Klein prompt is counted with the pipeline's own tokenizer and chat template before compute. A prompt over the explicit `max_sequence_length=512` is refused as `prompt_too_long`, never truncated.
  - **Qwen-Image tokens:** the reserved tokens come from the loaded tokenizer's added-token table (26 tokens).
  - **Offload (decision 34):** Diffusers CPU offload is refused because WeeLLM streams weights itself. The offload lever is the explicit, validated per-route WeeLLM `vram_budget_gb`, `ram_budget_gb` and `cache_to_ram`, which are hashed into editor evidence.
  - **Evidence hash lists:** extended with `images_edit_endpoint.py`, `masking.py`, `openai_images_editor.py`, `openai_images_correction_route.py`, `composite_transport.py` and `vlm_identity.py`.
- **Gates:**
  - 3,877 passed, 28 skipped; coverage 86.80%.
  - ruff, format, flake8, mypy (137 files), compileall, diff-check and LF are clean; `AGENTS.md` and `CLAUDE.md` are identical.
  - 36 of 36 profiles load; `runs/` stays at 162.
  - 65 implementer mutants and 7 independent QA mutants were all killed.
- **Evidence staled** (WP12-B re-qualifies it; never re-bind): every FLUX.2, Qwen-Image and SDXL service and HTTP report, and the WP10 manifest.
- **Pre-existing flake:** `test_active_timeout_keeps_admission_until_the_batch_really_drains` failed 1 of 40 runs at HEAD and passed 40 of 40 on the A2 tree. Its 0.05 s caller can expire while its item is still queued. Recorded as a follow-up.
- **Not run:** GPU, network and live endpoints; the Linux suite, which runs in CI on push.
- **PM decisions pending user review:**
  - Only a standalone correction profile refuses `project_editor_v1` at load; full profiles are refused at composition. Four tracked R1 examples and ten ignored local profiles still order project routes, so they load but cannot run correction. WP8 uses Images Edit routes.
  - `configs/services/correction.example.yaml` orders one SDXL Images Edit route.
  - All 26 added Qwen tokens are refused in prompts, including `<think>` and `<tool_call>`.
  - A served 422 keeps its short error code as the second reason code `openai_images_server_code_<code>`, only when it matches `[a-z][a-z0-9_]{0,63}`.
  - The sent source must match the reviewed source or its exact planned downscale byte for byte.
  - Binary masks accept only 8-bit mode `L`.
- **Follow-ups (QA round 2, all P3):** handled in a small hardening change before WP12-B, except where noted:
  - P3-a: the client forwards a mode-`1` binary mask that the endpoint now refuses.
  - P3-b: one over-long FLUX prompt fails its whole batch after a model load (SDXL behaves the same). Deferred to WP12-B design.
  - P3-c: `correction_production._RouteExecutor` is dead code.
  - P3-d: the FLUX and Qwen HTTP hash lists omit `deterministic_composite.py` and `correction_pipeline.py`.
  - P3-e: Gemini's size multiple is a literal instead of the route's `source_geometry`.
  - P3-f: animated sources and references still reach the editor as frame 0 on the served endpoint and `/v1/edit`.
  - P3-g: the CPU suite writes worker logs into the real `runs/` directory (over 12,000 files since 2026-09-12). Separate follow-up.

## 2026-09-26 R2 WP12-A1 done: independently deployable services (CPU part)

- **State:** `DONE`. Commit `241f81f` was pushed to origin/main, and CI run 36208850988 passed.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`) from the WP12-A1 brief in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md).
  - Independent Opus QA with a security review (`opus-qa-high`, agent review under user delegation) ran three rounds:
    1. APPROVE WITH FIXES: P1-1 (no private-CA trust), P2-1 (VLM gateway SSRF through llama.cpp's http `image_url` fetch), P2-2 (service-info froze the gateway), and 13 P3 items.
    2. APPROVE WITH FIXES: 8 P3 items.
    3. APPROVE WITH FIXES: 3 P3 items.
  - The round-3 P3 fixes (float overflow, key ownership, Windows lock race) were verified by the implementer with mutants and gates. The WP12-A2 QA re-reviews them.
- **Result:**
  - **Standalone profiles:** a required `service_profile` field; six examples in `configs/services/` and a host set in `configs/hosts/`.
  - **Inbound keys:** a key file under `.secrets/` (at least 32 characters), compared in constant time, with a fixed 401. A non-loopback bind requires both a key and service TLS.
  - **TLS:** `tls.mode: none|service|proxy`.
  - **Outbound TLS:** `tls_ca_bundle_file` with verification always on, `trust_env=False` everywhere, and no `verify=False` anywhere.
  - **`vlm-serve` gateway** in front of a loopback-only `llama-server` (user decision 27). It enforces a strict allowlist, inline data images with magic-byte checks, and caps on images, schema size and samplers.
  - **GPU sharing:** `dedicated` or `host_lease` OS file locks, with crash release and state reported in service-info.
  - **Admission and health:** 429 on admission and 503 on the connection guard. Docs routes are off. Embedding and knowledge `/health` report stranded leases.
  - **Key ownership:** each key file has exactly one owner per profile.
  - **Carried P3 items:** closed. The Windows bootstrap lock race (pre-existing since `c07bc6a4`) is fixed.
  - **Dependencies:** `cryptography==50.0.1` is declared in `requirements-dev.txt`.
- **Gates:**
  - 3,667 passed, 17 skipped, 1 xfailed; coverage 86.62%.
  - ruff, format, flake8, mypy (134 files), compileall, cmp, diff-check and LF are clean.
  - Repeated runs in fresh processes of the lease, boundary, gateway, TLS and lock test files passed.
  - `runs/` stays at 162.
- **Evidence staled** (WP12-B re-runs it; never re-bind): the FLUX and Qwen-Image service and HTTP reports, the SDXL service concurrency report, the embedding live smoke, the WP10 manifest, and every full-settings hash.
- **PM decisions pending user review:**
  - **Implementer's list** (task file, A1 report and QA rounds):
    - `proxy` mode is loopback-only;
    - a non-loopback bind must be an IP literal;
    - one gateway actor per key;
    - `/health` is public;
    - `dedicated` sharing is allowed only with a host set;
    - dev lease timeouts: SAM 60 s, editor 120 s, VLM 60 s, embedding 30 s;
    - embedding lease timeout returns 503;
    - the gateway rejects streaming;
    - a CA bundle may not live under `.secrets/`;
    - a loopback HTTPS endpoint must name a CA bundle;
    - gateway caps: 66 images, 67,108,864 px, a 12,582,912-byte schema and depth 16;
    - the gateway allows 4 stop sequences;
    - one owner per key file;
    - two editor runners cannot share an inbound key;
    - `PermissionError` counts as busy on Windows only.
  - **Accepted QA finding:** a remote bind can exhaust the connection guard, so it needs a proxy or network ACL in front.
- **Local profiles:** the PM added the new required keys to the ignored `configs/evaluation/*.local.yaml` files from `configs/dev.yaml`. Backups are in `.tmp/local-profile-backup/`.

## 2026-09-26 R2 WP12-A0 done: store and test hardening

- **State:** `DONE`. Commit `bdf1578` was pushed to origin/main, and CI run 36186323661 passed.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`), using the WP12-A0 brief in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md).
  - Independent Opus QA (`opus-qa-high`, agent review under user delegation) first returned APPROVE WITH FIXES (four P2 and seven P3). After the fixes it returned APPROVE.
- **Result:**
  - **P3-B lock heartbeat:** it survives transient `OSError`s within the stale-age budget. A lost lock aborts before promotion, and the shared cache is removed only while `still_held()` is true.
  - **P3-C:** the root cause was synchronous SQLite store I/O on the event loop in `execute_planning`. It now runs in worker threads. The 0.15 s test bound is unchanged.
  - **P3-1 commit tokens:** a random token for each commit in the correction store, the Gemini ledger and the knowledge store. Schemas go from 5 to 6, 3 to 4 and 2 to 3; migrations are additive and fail closed.
  - **WP11 P3-A:** a new required route field, `candidate_color_metadata` (`untagged`, `undeclared`, or `null` for `native_only`). A colour-tagged source is refused before the editor call on an `untagged` route, and that refusal can advance to the next route.
  - **WP10 QA follow-ups:**
    - the driver no longer uses pickle;
    - a cross-drive `commonpath` is treated as not contained;
    - `record_in_result` is renamed to `warn_and_continue`;
    - public seams were added;
    - pruning documentation was added.
  - **QA-round fixes:**
    - knowledge migration re-reads the schema inside `BEGIN IMMEDIATE`;
    - `still_held()` gates cache removal;
    - two planning registries (cancellable window and drain owner), so a cancelled job cannot stick in PLANNING;
    - `request_cancel` uses `call_soon_threadsafe` (fixing a pre-existing `Task.cancel()` call from a worker thread);
    - the correction store refuses an unknown schema before any DDL;
    - a minimum lock stale age.
- **Gates:** 3,415 passed, 17 skipped, 1 xfailed; coverage 86.23% (QA run with `--cov=image_correction`).
  - New regressions: 190 of 190 failed on the pre-fix copy; 1,260 of 1,260 and 1,800 of 1,800 passed on the new code.
  - ruff, format, flake8, mypy (129 files), compileall, cmp, diff-check and LF are clean. `runs/` stays at 162.
- **Evidence staled** (WP12-B re-runs it; never re-bind):
  - the WP10 manifest `runs/r2-wp10-live/evidence-manifest.json`;
  - the FLUX and Qwen-Image-2.1 HTTP evidence (already stale);
  - the full-settings hashes of the correction profiles.
- **Upgrade rule:** stop every older process before opening a store with a newer build. A generation written without a token by an older build fails with a precise error.
- **PM decisions pending user review:**
  1. The route field `candidate_color_metadata`:
     - dev managed SDXL, FLUX.2 and Qwen-Image routes are `untagged`. SDXL and FLUX are confirmed by recorded raw candidates; Qwen-Image rests on code inspection only.
     - The external vLLM-Omni and SGLang examples are `undeclared`.
  2. Consequence: a source PNG with only an `sRGB` chunk is refused before the editor call on every dev composite route. It already failed after the call before this change.
     - Treating an untagged candidate as sharing the source colour space needs a user decision.
  3. The ignored local profiles under `configs/evaluation/` were updated by the PM with the same rule (`untagged` on composite routes, `null` on `native_only`).
- **Open P3 items (moved to WP12-A1):**
  - the knowledge store's "reused" errors should name the generation;
  - the duplicate-planning refusal needs a dedicated error type;
  - a drain should use `asyncio.wait` instead of `gather`;
  - `ArtifactBootstrapper.stale_lock_seconds = 3600.0` is a hidden default on non-qwen21 bootstrap paths.

## 2026-09-26 R2 WP10 done: provider-aware VLM runtime settings

- **State:** `DONE`. Commit `9f68930` was pushed to origin/main, and CI run 36174230182 passed.
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`) using the brief [R2 WP10](R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md).
  - Independent Opus QA (`opus-qa-high`, an agent review under user delegation): first APPROVE WITH FIXES (one P2, six P3), then APPROVE after the fixes.
- **Result:**
  - `vision.runtime` selects `llama_cpp`, `vllm` or `sglang`. A runtime adapter maps each setting only to the field names that runtime documents (N030 A.3, re-verified by QA against the pinned sources). Unsupported settings fail at profile load.
  - New settings: per-request thinking and budget, seed, penalties and stop sequences, and `vision.stage_overrides` for the planner, audit and verifier.
  - Reasoning text is separated from the answer and never parsed as it.
  - `vision.reasoning_evidence` records per-call counts. Reasoning text is persisted only behind a flag (off everywhere).
  - Test-only vLLM and SGLang chat mocks are unreachable from runtime code.
  - New example profiles: `configs/vlm-{llamacpp,vllm,sglang}.example.yaml`.
- **Gates:** 3,354 passed, 17 skipped, 1 xfailed; coverage 86.16%. ruff, format, flake8, mypy (128 files), compileall, cmp, diff-check and LF are clean.
- **Live (`gpu_live`):** managed llama.cpp b10883 re-qualified with thinking off, plus a bounded thinking-on probe (1,024-token budget per stage):
  - Wall time: 18.8 s with thinking off, 30.2 s with thinking on.
  - Output: valid JSON in every call.
  - GPU: 0 MiB before and after.
  - Manifest: v2 at `runs/r2-wp10-live/evidence-manifest.json`, with 40 digests recomputed by QA.
  - vLLM and SGLang live are `not_run`; the checklist is in `docs/qwen-vlm.md`.
- **Evidence staled:** the FLUX and Qwen-Image-2.1 HTTP evidence (already stale, re-qualified in WP12) and every whole-settings hash (reviewed authorizations were already stale after WP11 and fail closed).
- **PM decisions pending user review:**
  1. Per-call evidence uses `on_write_failure: fail`, `retention_seconds: 604800` and `max_records: 10000` in every profile. Switching production to non-fatal is configuration only, but QA P3-3 must be fixed first (below).
  2. Thinking on llama.cpp or vLLM requires a positive budget below the output cap.
  3. A mismatched or unexpected reasoning field fails the call.
  4. External vLLM and SGLang profiles keep the approved GGUF identity, which may not be servable there; serving another format needs a user decision.
  5. The runtime version pin is a declared identity.
  6. Seed is bounded to 0..2^31-1, with at most 4 stop sequences of 1-64 characters.
  7. The new tracked driver `scripts/wp10_vlm_live_requalification.py` is accepted by the PM. It is a new file, not an edit to an existing script.
  8. Superseded phase-1 evidence was moved, not deleted, to `runs/r2-wp10-live/superseded/phase1-20260926/`.
- **Open QA P3 items (scheduled for WP12-A0; they touch hashed files, so the VLM live re-run happens in WP12-B):**
  - **P3-1:** the driver reads the edit request with `pickle.loads`; use JSON instead.
  - **P3-2:** a `ValueError` from `os.path.commonpath` across drives escapes pruning; catch it.
  - **P3-3:** rename `record_in_result`, or carry the flag into the job result, before any profile selects it.
  - **P3-4:** the driver uses private internals; add public seams.
  - **P3-5:** pruning scans the whole directory on every write; document the shared-directory behaviour.

## 2026-09-25 R2 WP11 done: deterministic composite

- **State:** `DONE`.
  - Pushed as `724c2c6`. CI run `36163750871` passed on Ubuntu and Windows.
  - WP10 was dispatched on 2026-09-26 and is done (see the WP10 section above).
  - Implemented by a delegated Opus 5.5 agent (`opus-implementer-high`).
  - Independent Opus QA (agent review under user delegation): first APPROVE WITH FIXES (P2-1 16-bit truncation plus eight P3 items), then APPROVE after the fixes.
  - The QA re-check covered adversarial colour-chunk probes and a survey of 174 real images for false refusals.
  - Gates: 3,238 passed, 17 skipped, 1 xfailed, 86.01-86.03%. ruff, format, flake8, mypy (126 files), compileall, cmp and diff-check are clean.
- **Open P3-A (PM decision pending user review):**
  - A source carrying `sRGB`, `gAMA` or ICC metadata composited with an untagged editor PNG is refused as `composite_candidate_color_mismatch` only after the editor has run. The job then goes to review.
  - It is safe (fail closed), and no current fixture triggers it.
  - PM plan: in the WP12 hardening pass, move this check before the editor call as an advanceable refusal. Treating an untagged candidate as sharing the source colour space needs the user's decision.
- **Evidence:**
  - All 12 real-raster finals have 0 outside-mask mismatch per channel. QA recomputed them with numpy.
  - The raw candidates changed about 1.47-1.53 M outside pixels.
  - Live runs:
    - SDXL and FLUX tags-mug (in-process production composer): `gpu_live`;
    - C07 (direct `editor-serve`): `gpu_live`;
    - the composites: `replay`;
    - Qwen: `not_run`, because the source exceeds its qualified 1 MP geometry;
    - durable `correction-serve`: `not_run` until WP12 and WP8.
- **PM visual review** (N035): `inner_feather_px` stays 0.
  - Feathering creates dark or pale halos.
  - The hard edge can expose flecks or ghost outlines when the editor reshapes the object. This is recorded as a known limitation, not a naturalness fix.
- **PM decisions pending user review** (item 18 policy):
  - store the support mask as an artifact;
  - reject `review.mode: automatic` together with composite routes until review evidence is bound;
  - reject ordered route lists that mix preservation strategies;
  - refuse non-8-bit PNGs and mismatched colour-space chunks;
  - attempt a 1536x1024 Qwen qualification in the WP12 re-qualification, otherwise report Qwen `unsupported` on those cases in WP8.
- **Stale by design (P3-7):** the new required `correction.preservation` field changes the full-settings hash. Earlier reviewed authorizations, support evidence and R1 manifests, including job `r2-tags-mug-20260925044605`, no longer bind (fail-closed). The FLUX and Qwen HTTP qualification reports stay stale until WP12.

## 2026-09-25 R2 flaky timing tests: one production race fixed, one hashed-file defect pinned

- **State:** `REVIEWING` for the store fix. `BLOCKED` on a PM decision for the editor defect. Delegated Opus 5.5 implementer; nothing is committed or pushed. Task record: [R2 flaky timing tests](R2_FLAKY_TIMING_TESTS_TASK.md).
- **Done:**
  - **Coordinator sibling flake (Linux CI `36124887757`):**
    - Root cause: a production race in `CorrectionJobStore`. A read's generation check raced a concurrent commit and falsely reported a rollback, so the sibling ended `candidate_outcome_ambiguous`.
    - Fixed in `correction_jobs.py`, which is outside every evidence hash scope. The rollback floor is now captured before the read.
    - Regression test `test_read_snapshot_older_than_a_concurrent_commit_is_not_a_rollback`.
    - Widened-window reproduction: 35 of 50 failed before the fix, 0 of 50 after.
  - **FLUX two-caller 422 flake (Windows CI for `5e1ad73`):**
    - Root cause: a production defect in evidence-hashed `editor_service.py`. `/v1/edit` passes `deadline - loop.time()` to `edit()`, which rejects a value 1 ulp above `end_to_end_deadline_seconds`. This happens on the 15.625 ms Windows clock in CPython 3.12 when host uptime is just below 2^k seconds.
    - Reproduced 27 of 200 times at an emulated uptime of 2,043 s, and 0 of 200 times at 2,040 s.
    - **Not fixed.** Pinned by the strict-xfail `test_asgi_same_tick_deadline_rounding_is_not_an_invalid_request`.
  - Both unchanged tests passed 200 times with no load, 200 times under 16 burners and 200 times under 20 burners.
- **Gates:**
  - Ruff, format, flake8, mypy, compileall and `cmp` are clean.
  - Full suite run 2: 2,982 passed, 17 skipped, 1 xfailed, 85.68% coverage.
  - Full suite run 1 had one out-of-scope failure (below).
- **Open items:**
  - **P2-B (user-confirmed: start of WP12):** clamp `timeout_seconds=min(remaining, end_to_end_deadline_seconds)` in `/v1/edit`, then remove the xfail.
    - Cost: re-qualify the SDXL service concurrency, FLUX service concurrency and HTTP, and Qwen-Image-2.1 evidence that hashes `editor_service.py`.
    - Batch it with P2-A and P3-8.
  - **P3-C (new):** `test_api_request_deadline_cancels_slow_async_body` failed once in a full run (`elapsed` 0.318 s against a 0.15 s wall-clock bound). It passed 100 of 100 times in isolation. Not yet root-caused.
  - **P3-D (new, test-host speed):** under 20 burners on 16 logical CPUs, the coordinator test timed out its sibling once in 1,000 runs (4.5 s test work deadline). No bound was changed.
- **QA (Opus 5.5 agent, agent review under user delegation): APPROVE WITH FIXES.**
  - The store fix is correct. Its regression test failed 50 of 50 on the old code and passed 200 of 200, also under 16 burners.
  - The xfail pins exactly 422 `invalid_request` and XPASSes (strict) with the clamp.
  - Full suite: 2,982 passed, 17 skipped, 1 xfailed, 85.69%.
- **P1-A (open, existing race):** `gemini_call_ledger.py` has the same read-then-compare generation check. A false error can surface after an attempt is durably `dispatch_started`, which consumes a non-retryable Gemini attempt.
- **P1-B (open, existing race):** the connection-opening path in `knowledge_store.py` has the same race and permanently poisons the store instance.
- **P3 (open):**
  - xfail without `raises=`;
  - process-wide `BaseEventLoop.time` patch;
  - stale 2026-09-20 implementation note;
  - generation-reuse limitation to document.
- **Follow-up done (delegated Opus 5.5 implementer, `opus-implementer-high`):**
  - P1-A and P1-B fixed with a floor captured before the read.
  - Each fix has a deterministic regression test that failed 200 of 200 on the old code and passed 200 of 200 on the fixed code.
  - The xfail is narrowed with `raises=` and a running-loop-only clock patch.
  - P3-1 (generation reuse) is documented as a design limitation.
  - The implementation-notes correction is added.
  - Full suite: 2,984 passed, 17 skipped, 1 xfailed, 85.68%.
  - No evidence-hashed file changed.
  - Details are in the task file's follow-up section.
- **Open:** P3-1, a per-commit token to detect generation reuse. It is a design limitation that existed before, now documented; it is not scheduled.
- **QA re-check (same Opus 5.5 QA agent, agent review under user delegation): APPROVE.**
  - The old sibling-store code failed 30 of 30 with the exact errors.
  - The fixed code passed 200 of 200, and 100 of 100 under 16 burners.
  - Lock ordering is unchanged; `_identity_lock` is still a leaf lock and is not held across SQLite calls.
  - The per-connection branch is confirmed safe.
  - Full suite: 2,984 passed, 17 skipped, 1 xfailed, 85.68%.
  - No evidence-hashed file changed.
- **Open P3 items from the re-check (tracked, not blocking):**
  - **P3-a:** any handler `ValueError` also maps to 422 `invalid_request`, so a drifted request fixture could keep the rounding xfail passing as XFAIL.
    - When WP12 lands the P2-B clamp, remove the marker explicitly.
    - Add a non-rounding control request (for example 2,040.0 s) that must return 200 before the rounding request.
  - **P3-b:** the knowledge-store regression test patches `sqlite3.connect` process-wide for its duration. It is harmless (thread-filtered, restored at teardown); narrowing it to the store's `_connect` is optional.
- **State:** `DONE`. Pushed as `41c2430` (fixes) and `c086c1a` (decision records). CI run `36136329976` passed on Ubuntu 24.04 and Windows (Python 3.12 and Node 24 curator). Next: WP7 ([task brief](R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md)).

## 2026-09-25 R2 WP6 done: editor capability table and switching recipe

- **State:** `DONE` once CI passes for this change set. Independent Sonnet 5 QA (agent review under user delegation) approved it; the PM fixed a P3 wording issue. The implementer was a delegated Sonnet 5 agent (low effort) and the change is documentation plus one CPU test. Task record: [R2 WP6](R2_WP6_CAPABILITY_TABLE_TASK.md).
- **Done:**
  - `docs/editors.md` gained a "Capability table" section: one row each for Gemini, SDXL inpainting, FLUX.2 Klein (default route), the FLUX.2 Klein ordered-reference evaluation route, Qwen-Image-2.1 and External OpenAI Images Edit, with backend ID/pins, license, mask support, references, source geometry, measured VRAM/time and evidence-report path columns. Every figure traces to a cited `configs/dev.yaml` binding or the on-disk `gpu_live`/`http_gpu_live` report it points at; unmeasured cells are `not_run`.
  - `configs/README.md` gained a "Switching recipe" section: which field selects the backend for `editor-serve` (`editor.local.backend` vs `editor.local_services.<id>`, and that `--service-id` selects the nested `service.service_id`, not the route key), reordering/removing routes in `ordered_service_ids` (with both existing failure messages), which evidence bindings gate `editor-serve` vs durable correction, the four budget inequalities that must stay consistent after a switch, restart/confirm steps, and the concrete example of restoring Qwen to the dev production order.
  - New `tests/unit/test_editor_route_profiles.py` (17 tests): loads all 14 tracked `configs/*.yaml` profiles and asserts each one's ordered candidate-policy route IDs and backends, plus the negative case that removing an ordered route from `editor.services` fails with "candidate policy references an unknown editor service".
- **No runtime code or profile value changed** (`git status --short` confirms only `docs/editors.md`, `configs/README.md` and the new test/task files).
- **Gates:** full suite 2,981 passed, 17 skipped, 85.68% coverage (was 2,964/85.67% at the WP4 baseline; the 17-test delta is exactly the new file). Ruff, format, flake8, strict mypy (124 files, the CI-scoped `python -m mypy` invocation), compileall and `cmp AGENTS.md CLAUDE.md` are clean. `runs/` count unchanged at 160.
- **Not run:** independent QA of this change set.
- **Next:** WP7 (external server routes: vLLM-Omni / SGLang example profiles and test-only mocks).

## 2026-09-25 R2 WP4 released after QA re-check (APPROVE)

- **State:** WP4 is `DONE` once CI passes for this change set. The independent QA re-check (a separate Opus 5.5 agent, agent review under user delegation) verified every fix. Gates: 2,964 passed, 17 skipped, 85.67%. Tokenizer parity: 0 differences over 310 prompts and 360 chat templates. Every bound report hash is current.
- **User-confirmed on 2026-09-25 (was a PM decision):** Qwen stays out of the dev production order until WP11 `deterministic_composite` exists. Full-image regeneration would otherwise spend 6-13 GPU minutes per job on candidates that strict verification rejects. Reverting it is configuration only.
- **Open items:**
  - **P2-A:** the Qwen HTTP micro-batch race failed 1 of 5 runs. The 10 ms `batch_window_milliseconds` is shorter than the HTTP arrival gap. FLUX has the same exposure.
    - Fix: record per-caller admission timestamps and the gap in the service and HTTP reports, then size the window from that measurement (for example 250 ms).
    - Cost: re-qualify the Qwen service and HTTP runs for dev and the example, plus Qwen base if `qwen21_qualification.py` changes.
    - Batch it with P3-A.
  - **P3-A:** a literal `<|image_pad|>` in user text surfaces as `unsupported_runtime` instead of an input rejection. Batch it with P2-A.
  - **P3-B:** the `model_artifacts.py` lock heartbeat stops on a transient `OSError`. With a 30 s stale age, a concurrent bootstrap could take over the lock. Fix it separately; no evidence cost.
  - **P3-8:** the `editor_service.py:92` literal `9` should use `QWEN21_MAX_REFERENCE_IMAGES`. Fix it with the next package that edits `editor_service.py`, because the edit re-qualifies FLUX and SDXL.
- **Prompt audit:** the user-approved diff is applied as a separate commit (see `implementation-notes.md`).
- **Next:** WP6.

## 2026-09-25 R2 WP4 QA fixes applied (independent QA: APPROVE WITH FIXES)

- **State:** `REVIEWING`. Delegated Opus 5.5 implementer; nothing is committed or pushed. Details: [WP4 QA fixes](R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md#qa-fixes).
- **Done:**
  - **P2-1:** the parent admission tokenizer uses `tokenizers.Tokenizer.from_file(processor/tokenizer.json)`. Parent RSS +33.7 MiB instead of +678.7 MiB; Torch and Transformers are no longer imported. Parity with the pinned AutoTokenizer is tested at the prompt-limit and RoPE boundaries. Qualification commands run under the managed project-local temp and cache roots.
  - **P2-2 (PM decision pending user confirmation):** Qwen stays defined, enabled, production-eligible and evidence-bound in dev, but is out of `ordered_service_ids`. Dev uses 2 rounds, 900 s candidate and 2,400 s job. Reversal is configuration only.
  - **P2-3 and P3-1 to P3-11:** as listed in the task file. P3-8 was deferred and P3-12 accepted, as instructed.
- **Live re-qualification** (GPU back to 0 MiB after every run):
  - Qwen dev: base, service and HTTP.
  - Qwen example: base, service and HTTP.
  - FLUX HTTP dev, eval and reference, forced by the `cli.py` and `config.py` edits.
  - The other FLUX and SDXL reports were verified current offline and were not rerun.
  - One example HTTP attempt failed closed (two single-item batches, a timing race with the 10 ms window). It is kept and bound nowhere; the rerun passed.
- **Gates:**
  - Full suite: 2,964 passed, 17 skipped, 85.68% coverage.
  - Ruff, format, flake8, strict mypy (124 files), compileall, `cmp AGENTS.md CLAUDE.md`, `pip check` and the CRLF check are clean.
  - Doctor is ok on all 18 runtime profiles.
  - Production capabilities load for every ordered route except two expected refusals: the FLUX reference example (by design) and `linux-h200.yaml` SDXL (no Linux evidence on this host).
- **Open items:**
  - The user decision on P2-2.
  - The HTTP micro-batch timing race.
  - WP11 composite.
  - Linux/H200 `not_run`.
- **Next:** PM review of the QA fixes, then WP6.

## 2026-09-25 R2 WP4 implemented: Qwen-Image-2.1 WeeLLM editor route

- **State:** `REVIEWING`. Delegated Opus 5.5 implementer under user delegation; nothing is committed or pushed. Task record: [R2 WP4](R2_WP4_QWEN_IMAGE_21_BACKEND_TASK.md).
- **Done:**
  - **Backend:** `qwen_image_2_1` behind `project_editor_v1`, instruction/reference editing only (the pinned pipeline has no mask or strength).
    - Pinned components are hash-verified, with the official F32 VAE, and the closure is proven before compute.
    - Schema-v2 acquisition deadlines run in a parent-owned child, and `qwen21-bootstrap` verifies the package.
    - The WP5 `ready` frame, a `prompt_too_long` token/RoPE check and references bounded by evidence.
  - **Profiles:** the dev route is third (`[flux2-klein, sdxl, qwen-image]`), with `max_edit_rounds` 3, candidate 1,100 s and job 3,600 s. The four local evaluation profiles match. The new `configs/qwen-image-2-1.example.yaml` has one ordered reference.
  - **WP5 carry-over:** (a) the job-budget load rule; (b) FLUX HTTP settle diagnostics.
- **Live evidence** (Windows RTX 5070 Laptop 8 GB, GPU back to 0 MiB after every run):
  - **Qwen dev:** 1024x1024, 20 steps. Base: startup 10.9 s, inference 193.1 s, board peak 3,782 MiB. Service: two callers in one batch, 338.5 s inference. HTTP: 419.7 s for the two-caller batch including cold start.
  - **Qwen example:** base, service and HTTP, each with one ordered reference.
  - **Re-qualified and rebound:** FLUX service, reference service and HTTP dev/eval/reference; SDXL service.
- **Defect found and fixed during live work:** the first Qwen service qualification ran the two callers as separate batches. A 4.7 s lazy tokenizer load inside the first caller's admission kept the second caller out of the 10 ms batch window. The managed service now loads the admission tokenizer at construction. The first base report became stale and was replaced by `-v2`.
- **Gates:**
  - Full suite: 2,940 passed, 17 skipped, 85.10% coverage.
  - Ruff, format, flake8, strict mypy, compileall, `cmp AGENTS.md CLAUDE.md` and `pip check` are clean.
  - Doctor is ok on all 18 profiles, and production capabilities load for every ordered route.
- **Open items:**
  - **Correction acceptance:** Qwen output is a full regeneration, so strict outside-support verification will usually reject it until WP11.
  - **PM decisions:** whether Qwen stays `production_eligible` in dev; whether `.tmp/qwen21-acquisition` should be configurable.
  - **Not run:** Linux/H200.
  - **Coverage:** the margin over the 85% gate is small.
- **Next:** independent QA of WP4, then WP6.

## 2026-09-25 R2 WP5 QA fixes, PM durable E2E and release

- **State:** WP5 is `DONE` once the CI for this change set passes. Independent QA was an agent review under user delegation (a separate Opus 5.5 agent). Verdict: approve with fixes, no blocker. The PM applied the fixes. Details are in [R2 WP5](R2_WP5_STARTUP_DEADLINES_TASK.md).
- **Fixes:**
  - External SAM and editor examples use 300 s and 480 s remote end-to-end request budgets.
  - `Sam3ProcessConfig.request_timeout_seconds` is required and carried in the worker launch.
  - New test: the editor RAM watchdog during startup yields `resource_limited`.
  - `job_timeout_seconds` is 2,400 s in dev/evaluation profiles and 4,800 s in linux-h200.
- **Open items:**
  - The load-time rule job ≥ planning + ordered routes × candidate is deferred, and so are the FLUX HTTP scheduler/idle sub-condition diagnostics. Both land at the next FLUX re-qualification, because `config.py` and `flux2_private_http.py` are evidence-hashed.
- **PM durable E2E (FLUX 1536x1024, no cloud):**
  - tags-mug: the handle was recolored red but rejected by `outside_support_changes` (ratio 0.982 from the VAE round trip). This is the WP11 target.
  - C06: good relighting, but a false `mandatory_visual_failure` from the Qwen3.5-2B verifier. It was left in `awaiting_candidate_review`; this is WP8 evidence.
  - Services stopped; GPU at 0 MiB.
- **Gates:**
  - Full suite: 2,828 passed, 17 skipped, 85.46% branch coverage. One stale assertion failed first: `test_correction_request_timeout_is_explicit_and_bounded` hardcoded the old 1,200 s job budget. It now reads the profile value, and the file re-ran with 150 passed.
  - Ruff, format, Flake8, strict mypy, compileall and `cmp AGENTS.md CLAUDE.md` are clean.
  - Doctor is ok on the eight changed tracked profiles, and all 17 profiles load.
- **Next:** WP4 (Qwen-Image-2.1 WeeLLM backend).

## 2026-09-25 R2 WP5 implemented: worker startup deadlines, FLUX at 1536x1024

- **State:** `REVIEWING`. Delegated Opus 5.5 agent; nothing is committed or pushed. Task record: [R2 WP5](R2_WP5_STARTUP_DEADLINES_TASK.md).
- **Done:**
  - SAM and every managed editor worker (SDXL, FLUX) send `ready` after load. Startup overruns report `startup_timed_out` (HTTP 504), separate from inference `deadline_exceeded`.
  - Clients, endpoints, admission and support stages use startup + request, validated at load.
  - Profiles: startup 180 s, support 300 s, candidate 900 s.
  - WP3 QA items 2a, 2b, 3 and 6 are fixed, with negative tests.
- **FLUX geometry:**
  - The 1 MP literal is removed. The pinned pre-resize does not apply to the adapter's list inputs ([N032](../docs/note/N032-flux-klein-source-geometry.md)). Profiles are now bounded by their base evidence.
  - FLUX was re-qualified at 1536x1024: about 50 s per single call and 83 s per two-item batch, 6,110 MiB board peak. Seven FLUX profiles admit 1,572,864 pixels.
  - The reference example keeps 1024x1024 with its own base.
- **Evidence (rebound in 10 profiles):**
  - FLUX: base `572886e4…`, reference base `51ebc37c…`, service `8736df04…`, reference service `0f565bfb…`, HTTP dev `662ea92f…`, eval `90628044…`, reference `ed60f0c4…`.
  - SDXL: base `e49234b8…`, service `4bb62da8…`.
  - SAM smoke: `e6818bd0…`.
  - Startup/inference timings: SAM 8.3-9.5 / 1.5-2.7 s, SDXL 7.9 / 24.6 s, FLUX 14.3 / 75.9 s.
- **Gates:**
  - Static gates are clean.
  - Full suite: 2,828 passed, 17 skipped, 85.47% coverage. The `runs/` count is unchanged (135).
  - The three known flakes passed in the full run and alone.
  - Doctor is ok for all profiles, and every ordered route loads its capabilities (reference-example FLUX is refused by design).
  - GPU returned to 0 MiB.
- **Open:**
  - One FLUX eval HTTP run failed the scheduler/idle check and passed on retry; the cause is undiagnosed.
  - The cold SAM start was not reproduced.
  - Linux/H200 is `not_run`.
  - The PM runs the durable C06/tags-mug E2E with FLUX.

## 2026-09-25 R2 WP3 PM E2E defect fixed: FLUX geometry rejection now advances to SDXL

- **State:** `REVIEWING`. Delegated Opus 5.5 agent; nothing is committed or pushed.
- **Root cause:** the 1536x1024 tags-mug source exceeds the FLUX `source_max_pixels` cap (1,048,576, qualified only at 512x512). The adapter's `invalid_image` rejection ran only in the compute child. It was collapsed to `runtime_failed`/HTTP 500 and was not retry-safe.
- **Fix:**
  - The worker writes a bounded, redacted failure diagnostic.
  - The managed service validates requests in the parent, before spawning a child, and returns the real 422 code.
  - The client allowlists `invalid_image` and `unsupported`.
  - The correction service preflights each managed route's envelope (`source_geometry_unsupported`), and the ordered policy advances past it.
- **Evidence:**
  - Re-qualified live (`gpu_live`/`http_gpu_live`): FLUX service `a66a4a0a…`, reference service `88b94930…`, SDXL service `9466a2b5…`, HTTP dev `3ad2a22c…`, eval `20e67071…` and reference `3bfde157…`.
  - Rebound in 9 profiles. Doctor is ok, and the FLUX chain and production capabilities load.
- **tags-mug E2E:** job `r2-tags-mug-20260925023919`.
  - FLUX was skipped at preflight with zero edit calls. After a second route authorization, SDXL ran.
  - The SDXL outcome is `not_completed/technical_candidate_rejected` (`outside_support_changes`). The job ended `needs_review/candidate_outcome_not_retry_safe`.
  - Raw candidate: `runs/r2-pm-e2e/r2-tags-mug-20260925023919/raw_candidate-0.png`.
- **Gates:** static gates are clean. Full suite: 2,770 passed, 17 skipped, 85.41% coverage. The one failure is an unrelated Qwen deadline timing test, which passes alone. The `runs/` count is unchanged.
- **Open:**
  - PM/user decide whether to qualify FLUX at 1536x1024.
  - The PM reviews the SDXL candidate.
  - `configs/linux-h200.yaml` SDXL service evidence is `not_run`.


## 2026-09-25 R2 WP3 implemented: FLUX.2 Klein is a normal managed route, first in dev

- **State:** `REVIEWING`. Implemented by the delegated Opus 5.5 agent; PM review and independent QA are pending. Nothing is committed or pushed.
- **Behavior:** license-ambiguity and private-evaluation selectors are removed (user decision 2). `production_eligible`/`evaluation_only` are explicit profile decisions. `dev.yaml` and the local evaluation profiles order `[flux2-klein, sdxl]` with `max_edit_rounds: 2`. The `time_in` bridge is replaced by an exact 169-tensor coverage proof on WeeLLM `df785ea5`.
- **`gpu_live` on this machine:**
  - Base passed (`d4d9df77…`): peak 4,718 MiB, about 20 s per single image, 12.1 s per image in the two-item batch.
  - Service passed (`e1aaf4ca…`) and reference service passed (`b5747b12…`).
  - HTTP passed for dev (`31786c6a…`), eval (`c5c17c3c…`) and reference (`e2c1859a…`, three ordered references exercised).
  - `editor-serve --service-id flux2-klein-editor --config configs/dev.yaml` started and stopped gracefully.
  - The GPU was at 0 MiB after every run.
  - The first dev HTTP attempt failed; the idle-teardown race was fixed and later runs passed.
- **SDXL:** `editor_service.py` changes staled the WP2 SDXL service report. It was re-qualified live (`runs/r2-wp3-sdxl-service-requal/`, `bcf490dc…`) and rebound in eight profiles.
- **User-confirmed on 2026-09-25:** FLUX `production_eligible: true` in dev and `max_edit_rounds` 1 → 2. Still open: naming debt in two module names, deferred to the next FLUX HTTP re-qualification.
- **Open gates:** reference-rights gate (correction refuses reference-enabled FLUX); `configs/linux-h200.yaml` SDXL evidence stale (`not_run`); no FLUX quality claim.
- **Gates:** full suite 2,750 passed, 17 skipped, 85.40% branch coverage; `runs/` count unchanged by the suite. Ruff, format, Flake8, strict mypy, compileall, pip check and `cmp CLAUDE.md AGENTS.md` are clean. Doctor is ok on all nine changed profiles.
- **Next:** PM review, then durable C06 and tags-mug E2E with FLUX, then WP5.

## 2026-09-25 R2 WP3 PM E2E defect fixed; FLUX large-geometry qualification moved to WP5

- **Defect:** the durable tags-mug E2E failed with FLUX HTTP 500. The real cause was `invalid_image`: the 1536x1024 source is above FLUX's hard 1 MP ceiling. The worker collapsed that code to `runtime_failed`, which was not retry-safe, so SDXL was never tried.
- **Fixes:**
  - The worker writes a bounded diagnostic line to its log.
  - The editor service validates requests in the parent before spawning a child, and returns 422 with the real code.
  - Correction preflight checks each route's configured geometry and advances to the next route with `source_geometry_unsupported`.
- **Evidence:** the FLUX/SDXL service and HTTP evidence was re-run and rebound. The base reports are unchanged.
- **Rerun `r2-tags-mug-20260925023919`:** FLUX was skipped at preflight. SDXL ran after a second route authorization, and its candidate was rejected (`outside_support_changes`). The PM viewed it: the handle is still white, as in N026.
- **PM decision:** FLUX must edit the upstream 1536x1024 images to meet WP3 acceptance. The hard 1 MP literal will be replaced by an evidence-bound ceiling, with re-qualification at 1536x1024, inside WP5 (which re-qualifies FLUX anyway). The durable C06/tags-mug E2E with FLUX follows WP5.
- **Open:** a second route needs its own plan-review authorization when a job pauses in `awaiting_route_authorization`; this is existing behavior, recorded for operators.
- **Gates:** 2,770 passed, 17 skipped, 85.41% coverage. `test_qwen_requirement_provider.py::test_planner_deadline_cancels_qwen_and_exits_context_before_returning` failed once under load and passed 3 of 3 alone; it is a known timing-flake class.

## 2026-09-25 R2 WP3 done: FLUX.2 Klein is the default managed editor route

- **Route:** FLUX is a normal loopback `project_editor_v1` route (provider `weellm_diffusers`). The license and private-evaluation flags are gone. `production_eligible` and `evaluation_only` are explicit profile decisions.
- **Key map:** the obsolete `time_in` bridge is replaced by an exact proof against the pinned WeeLLM key map (169 names and shapes; contract ID `…weellm-flux2keymap-v2`).
- **Route order:** `configs/dev.yaml` and the local evaluation profiles list `[flux2-klein, sdxl]` with `max_edit_rounds: 2`.
- **`gpu_live` evidence:**
  - base qualification: about 19-21 s per image, or about 12 s per image in a two-item batch; peak 4.7 GB VRAM;
  - service concurrency: two callers merged into one batch;
  - HTTP qualification for the dev, evaluation and reference routes (the reference route exercised 3 ordered references);
  - `editor-serve` ready in 18.6 s;
  - the SDXL service evidence was re-run because shared service code changed.
- **QA:** approved with fixes. The PM fixed the blocker: reference-bearing Gemini/OpenAI Images results were being rejected for lacking a FLUX-style manifest. Four hardening items move to WP5.
- **Gates:** full suite 2,751 passed, 17 skipped, 85.40% coverage.
- **`not_run`:** Linux FLUX, H200 SDXL, FLUX quality review, and the PM durable E2E runs (next).

## 2026-09-25 R2 WP2 done: SDXL and SAM 3 re-qualified on the WP1 stack

- **`gpu_live` results on this machine:**
  - SDXL capability passed; the report is `runs/r2-wp2-sdxl-requal/qualification/…` (`f30842fb…`), peak 7,254 MiB.
  - SDXL two-request service concurrency passed (`53d2d3f4…`).
  - SAM 3 live smoke passed 7 of 7 (`60894e58…`), peak 2,994 MiB.
  - `editor-serve` composes with the new evidence.
  - The GPU returned to 0 MiB after every run.
- **SAM parity is `not_run`**, by decision: Transformers and the SAM adapter did not change.
- **Profiles:** eight Windows-relevant profiles now bind the new evidence. `configs/linux-h200.yaml` binds an all-zero placeholder that fails closed until H200 evidence exists (`not_run`).
- **Review:** the PM reviewed directly, since the change is evidence bindings only, and re-verified the hashes and that no process is left.
- **Leak fixed:** `test_correction_runtime.py` leaked `runs/test-config-*` on every run (149 had accumulated). A fixture now removes it, and the leftovers were deleted.
- **PM gates:** full suite 2,722 passed, 17 skipped, 85.37% coverage; static gates clean.

## 2026-09-25 R2 WP1 done: editor runtime pins

- Diffusers is now the Git commit `e0118ade2f60` (`0.41.0.dev0`), WeeLLM `df785ea5ed87`, huggingface-hub 1.32.0, plus torchao 0.18.0 and av 18.1.0. `runtime_pins.py` fails closed on any other build ([N031](../docs/note/N031-r2-editor-runtime-pins.md)).
- Independent QA (Opus 5.5 agent) approved with fixes; the PM applied them. Windows full suite: 2,722 passed, 17 skipped, coverage at least 85%; all static gates pass. The Ubuntu CI job is observed after the push.
- **Consequence:** the SDXL, SAM and FLUX live evidence is stale. SDXL and FLUX local routes must not be used until WP2/WP3 re-qualify them. The FLUX `time_in` bridge fails closed on the new WeeLLM, and WP3 must re-derive the key map.
- `not_run`: all GPU, live and model-load tests for WP1.

## 2026-09-25 R2 in progress: WP0 done, WP1 running, runtime research done, WP12 added

- WP0 baseline done (see the R2 completion report). WP1 dependency migration is running (Opus 5.5 agent).
- WP7/WP10 runtime research is done: [N030](../docs/note/N030-openai-compatible-runtime-protocols.md) with a PM addendum. SGLang `main` since `f9c2791460b3` (unreleased) supports Qwen-Image-2.1 with ordered condition images and no mask. vLLM-Omni does not support it. Committed in `cdaae56`.
- User requirement added as WP12 (R2 decisions 20-23): every service must be deployable on its own across clusters, with HTTPS plus inbound key checks, configurable GPU sharing (`dedicated`/`host_lease`), measured concurrent multi-request handling, Dockerfiles and a compose example. New order: … → (WP10, WP11) → WP12 → WP9 → WP8.
- Open finding (to fix in WP12): SAM/editor managed service servers do not authenticate inbound requests on a remote bind.

## 2026-09-25 R2 plan amended; delegation tooling added (implementation not started)

- User decisions on 2026-09-25: no vLLM/vLLM-Omni/SGLang endpoint exists, so WP7/WP10 add test-only mock servers that emulate the researched protocol of pinned versions (`mock_contract`; live `not_run`); worker startup deadlines cover SAM 3 and every managed editor worker, each configurable; PX-01 `deterministic_composite` joins R2 as WP11 before WP8; passing work packages are pushed to `origin/main`.
- Delegation policy: CLAUDE.md/AGENTS.md section 13 now routes by host (Claude Code: Sonnet 5 easy/medium, Opus 5.5 hard, Fable 5.1 after a recorded Opus blocker; Codex: GPT-6 Luna/Sol/Astra). The files remain byte-identical. Nine agent definitions in `.claude/agents/` fix model, effort and preloaded skills; three project skills in `.claude/skills/` (`config-audit`, `gpu-live-run`, `handoff-report`) encode the repository gates.
- Not verified: the running PM session did not load the new agent definitions (the directory did not exist at session start), so model/effort/skill preload is `not_run` until a new session loads them.
- No runtime code, dependency or profile changed.

## 2026-09-24 R2 plan approved (implementation not started)

- User decisions on 2026-09-24: plan approved; WeeLLM accepted as MIT; Qwen-Image-2.1 download and the Qwen Research License accepted for this research project (code stays production quality; revisit before commercial use); switching is config plus restart; SAM option A, a separate worker startup deadline. Plan: [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), WP0-WP10 (WP9: Gemini diagnostic of the vi/JSON/zh audit weakness, which needs a labelled per-stage diagnostic provider because Gemini is wired only into the planner today; WP10: provider-aware VLM settings for llama.cpp, vLLM and SGLang, including per-request thinking, seed, penalties, stop and per-stage overrides; WP8: full-flow comparison of SDXL, FLUX.2 Klein and Qwen-Image-2.1 on C01-C14 plus N026 prompts, agent-viewed images, HTML comparison page; Gemini off; starts from fixture images). State `PLANNING` complete; waits for the user's start command.
- CI for `9c95c71`: Linux and Windows Python jobs green; the Windows Node curator `workflows.test.tsx` keyboard-navigation test timed out once at 5,000 ms (frontend unchanged) and passed on rerun of run 36014438926. Treat it as a known flaky UI test.

## 2026-09-24 editor-backend research and SAM timeout diagnosis

- Research only, awaiting approval: [N027](../docs/note/N027-configurable-editor-backends-flux-default.md) finds that route switching by config already exists; FLUX.2 Klein 4B (Apache-2.0) is blocked only by private-evaluation gates now resolved by the user's WeeLLM MIT decision; Qwen-Image-2.1 needs Diffusers main, newer WeeLLM, 14.6 GB of weights and a license decision (Qwen Research License); updating WeeLLM requires pinning Diffusers and re-qualifying every local route.
- [N028](../docs/note/N028-sam3-cold-start-deadline.md): the first-request SAM 504 spent about 100 s in worker library import before a 2.5 s weight load; not a model-loading defect. Deadline unchanged.
- CI: `a5ce5f5` and `b1a02b4` fix platform-specific test/type issues found by Linux/Windows CI after `6f97616`.

## 2026-09-24 language-neutral planner and observation-first audit/verify: first live post-review E2E

- **Completed (user-delegated Claude PM/implementer; agent review under user delegation, not human review):** root causes of the C06 planner failures were verified live and fixed: English keyword coverage gate, model-computed offsets, `kind`-before-`excerpt` grammar order and SOURCE-biased extraction. New application-owned segmentation, planner wire v3/`REQUIREMENT_LEDGER_V09`, observation-first audit `OBSERVATION_AUDIT_V01` and verification `OBSERVATION_VERIFY_V01`, owner-bound audit artifact IDs, SAM detector-box handling, redacted failure-detail reason codes and SDXL native prompt projection with a tokenizer limit check. Details: [N026](../docs/note/N026-language-neutral-planner-observation-audit.md), [task handoff](R1_LANGUAGE_NEUTRAL_PLANNER_AUDIT_TASK.md).
- **Tested:** Windows full suite 2,673 passed / 17 skipped, coverage 85.26%; flake8, ruff check/format, mypy (120 files), compileall and AGENTS/CLAUDE byte sync passed. Linux CI not run for this tree.
- **Live (Qwen3.5-2B greedy local profile, SAM 3, SDXL-inpaint 0.1; Gemini not called):** planner complete on 6 of 7 constructed prompts (Chinese fails closed); reviewed plans correct for C06, English prose, XML and tags (4 of 6 audited cases); json-lake and vi-mug plans would be rejected. Durable-service E2E reached SAM 3, SDXL, technical and observation verification for C06 and tags-mug. Both candidates were **correctly rejected**: SDXL regenerated the whole C06 scene for a whole-image mask, and kept the mug handle white while its VAE round trip changed about 99% of outside-mask pixels. SDXL capability and service-concurrency evidence were regenerated live after the adapter change. All services, workers and GPU allocations were stopped (0 MiB).
- **Not done / blocked:** no accepted corrected image yet. It needs a capable editor route (Gemini with explicit cloud permission or a future Qwen-Image-Edit/FLUX adapter) and the queued `deterministic_composite`/`native_only` pixel-exact task. The first cold-cache SAM request exceeded its 120 s deadline (deadline unchanged, user decision). Chinese extraction and Vietnamese audit quality with Qwen3.5-2B remain weak.

## 2026-09-24 V07 exact C06 still stops before editing

- V07 dependency prompt wording passed independent QA (no scoped P0-P2), focused 162 tests and full Windows 2,649 pass/17 skip/85.21% plus static gates. One exact matched C06 Qwen-first durable job with cloud denied ended `needs_review/planning_requires_review`: normal and repair both failed local `requirements.item/source_offset_pair` validation. `self_dependency` was not observed in this run, but V07 has no general quality proof. No trusted ledger, audit, review bundle, SAM/SDXL, raw candidate or human review; Gemini ledger remains planner 12/12 and image-edit 4/5. Stores `ok`, ports free, board 14 MiB after teardown. Stop prompt-only retries: the generated wire schema allows independently optional nullable offsets that the local validator requires as a pair. Sol/high is conducting a read-only structural wire design; runtime change requires a separate brief/configuration audit. Sprint 5/6 remain `TESTING`.

## 2026-09-24 pinned grammar qualified, C06 V06 stopped at self-dependency

- The completed wire projection and explicit Qwen `json_schema` mode passed independent QA (no scoped P0-P2), Windows 2,648 pass/17 skip/85.21% coverage and full static/dependency gates. Doctor and pinned Qwen/runtime/SDXL artifact verification passed with no download or credential access. A separate synthetic text-only request on actual b10883 logged the effective two-branch `response-format` grammar and produced one locally valid `coverage_complete=false` payload; the owned process and GPU were released. This is protocol evidence, not image understanding.
- One exact registered C06 Qwen-first durable job with `allow_cloud=false` then stopped `needs_review/planning_requires_review`: normal and repair both returned `schema_failure/payload_validation`, fixed root code `self_dependency`. No trusted ledger, audit, review bundle, SAM/SDXL, raw candidate, image verification or human review. Store/Gemini ledgers remained `ok`; no Gemini call, and all project ports/owned compute stopped. The V06 prompt did not state dependency-index semantics even though local validation enforces them. PM's [V07 prompt-contract task](R1_QWEN_DEPENDENCY_PROMPT_CONTRACT_TASK.md) is under focused/independent QA; Sprint 5/6 remain `TESTING`. Do not infer model incapacity or E2E success.

## 2026-09-24 Qwen wire-contract correction in progress

- The unused `vision.structured_output: capability_checked` value has been replaced by an explicit, validated `json_schema`/`json_object` request mode in every Qwen profile and both installed OpenAI SDK transports. Schema mode now fails before HTTP if no schema is supplied; structural repair uses its own bounded envelope schema instead of silently switching to JSON-object mode. Independent Luna QA closed both P2 findings. Focused config/client/audit suite: 176 pass; the earlier pre-repair full Windows run was 2,625 pass/17 skip/85.21% coverage. Final-tree full suite waits for the separate wire-schema integration. No model/GPU/cloud call or candidate from these changes. [Scoped task/config audit](R1_QWEN_RESPONSE_FORMAT_CONFIG_REPAIR_TASK.md).
- [N025](../docs/note/N025-qwen-planner-wire-schema-projection.md) established an offline two-branch `oneOf` projection that expresses the existing complete/incomplete coverage pair and bounds reason identifiers; the pinned Python converter accepted it, but the pinned C++ binary/effective server grammar is not yet qualified. Sol/high is implementing the pure projector and renderer/tests under [this scoped task](R1_QWEN_WIRE_SCHEMA_PROJECTION_IMPLEMENTATION_TASK.md). Gemini provider projection remains separate. Sprint 5/6 stay `TESTING` with zero edited C06 candidates; no Qwen-first E2E pass is claimed.

## 2026-09-24 integration-audit correction before V05 live request

- User reported that their Qwen3.5-2B 2-bit llama.cpp setup follows a schema reliably and challenged the project's attribution of failures to the model. PM stopped the idle V05 correction service **before submitting any V05 request** and released its process/ports/GPU. Source inspection shows a concrete contract gap: the transmitted `RequirementPlannerPayload.model_json_schema()` allows independent `coverage_complete=false` and `unresolved_reasons=[]` values, while the local `model_validator` rejects that combination. The last V04 root-code C06 result (`incomplete_without_reason` in normal and repair) therefore proves local rejection, **not Qwen's failure to obey the transmitted JSON Schema**. The pinned llama.cpp guide says JSON Schema conditionals are unsupported. `vision.structured_output: capability_checked` also has no runtime consumer found by source search; its capability claim requires correction. An independent read-only wire/schema audit is in progress. No new model, cloud or paid call should be made until the project-side mismatch and effective wire are assessed. V05 prompt changes passed focused/Windows tests and QA but remain untested live; no editor candidate or E2E pass exists.

## 2026-09-24 official-VL-sampling C06 result and next decision

- One additional exact C06 Qwen-first job used an ignored profile with 5,120 output tokens plus Qwen's official non-thinking VL sampler; the tracked R1 profile remained unchanged. Doctor/artifact/source/store/ledger/ID/ports/GPU preflight passed without download or secrets. Qwen normal and one repair both again failed strict `unresolved_reasons.item` / `field_invalid` validation, yielding zero trusted requirements and terminal `needs_review/planning_requires_review`; no audit/editor/candidate. Store/ledger `ok`, Gemini planner 12/12 and image-edit 4/5 unchanged, zero candidates; owned service/ports/GPU released. This is a negative full-flow result, not an edit pass. Further arbitrary token/sampler tweaks are stopped; the planner schema/prompt boundary and stronger-model/provider choice require evidence and user direction. Prior false-twilight audit and no-op quality risk remain open. [Live task](R1_QWEN_OFFICIAL_VL_SAMPLING_C06_LIVE_TASK.md), [test report](../tests/R1_E2E_LIVE_TEST_REPORT.md).

## 2026-09-24 Qwen profile configuration implementation and QA

- GPT-6 Sol/high implemented explicit profile-level Qwen sampling and managed reasoning controls with sync/async forwarding, managed/external capability separation, partial per-slot output admission, and explicit `vision` when Qwen planning/correction is active. Ten Qwen examples retain prior values; external Qwen has `null` reasoning/llama.cpp-only sampler controls rather than a false capability claim. Direct `VisionSettings` construction now requires every field. 343 focused/adjacent CPU tests and changed static gates passed before PM integration. Independent GPT-6 Luna/high QA found two P2 defaults/test-evidence gaps, both repaired and rechecked; it then found one legacy Sprint 4 null dereference. PM fixed that small guard with an 8-pass module regression. Final-tree Windows suite passed 2,603/17 with 85.16% branch coverage and full Ruff/format/Flake8/strict mypy/compile/dependency/rule/diff gates. Linux CI and enabled-thinking GPU quality remain not run. Sprint 5/6 remain `TESTING`. [Implementation handoff and configuration audit](R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md).

## 2026-09-24 bounded Qwen C06 output-cap result

- Final-tree Windows gates passed **2,603 tests/17 skips, 85.16% branch coverage**, full Ruff/format/Flake8/strict mypy (116 sources), compileall, pip check, synchronized rules and diff check. A separate ignored config under the approved `configs/evaluation/` directory differed from the tracked R1 profile only in 5,120 versus 4,096 max output tokens. Doctor and pinned Qwen/runtime/SDXL artifacts passed without download/secrets. The exact registered C06 source/prompt, ledger/store, unused ID, free ports and idle GPU passed preflight. One real cloud-denied Qwen-first job stopped `needs_review/planning_requires_review`: normal and one repair were both `schema_failure` / `payload_validation` at safe location `unresolved_reasons.item` (`field_invalid`), rather than truncated responses. No trusted ledger, audit, candidate or edited E2E pass. Gemini planner 12/12 and image-edit 4/5 unchanged, store/ledger integrity `ok`, zero candidates; owned service/ports/GPU released. See [the live task](R1_QWEN_5120_C06_LIVE_TASK.md) and [report](../tests/R1_E2E_LIVE_TEST_REPORT.md). Linux CI remains `not_run` on this uncommitted tree.

## 2026-09-24 Qwen inference configuration finding

- The user flagged hardcoded VLM inference settings. Source audit confirms `vision.max_output_tokens` is validated and sent as `max_tokens` (R1 profile: 4,096), but `vision.thinking` is schema-locked to `false`, managed llama.cpp startup forces `--reasoning off --reasoning-budget 0`, and both sync/async OpenAI request transports force `temperature=0`. These are not all user-configurable as previously implied. The non-thinking default was a response to an observed RTX 5070 CUDA failure with reasoning `auto`; that is safety evidence, not justification for an undisclosed hard lock. [Scoped Configuration impact and repair task](R1_QWEN_INFERENCE_CONFIG_AUDIT_TASK.md) is recorded. No VLM runtime setting has been changed or live model/cloud call made for this audit. Sprint 5/6 remain `TESTING`.
- Independent gate inspection confirms a separate still-open no-op risk: `reconcile_qwen_observations` returns `NO_OP` when a complete ledger is marked satisfied with `unchanged`, and `correction_gate.py` returns that state before a review bundle. The observed C06 Qwen audit falsely judged daytime twilight satisfied, but its ID/coverage defects blocked it before this branch; the false all-satisfied case must not be represented as safely handled by semantic validation. User choice on requiring independent review for Qwen no-op remains pending. No no-op gate was altered in this configuration audit.

## 2026-09-24 active Qwen-first recovery

- One new exact matched C06 **Qwen-only** durable job followed the 2,594-pass/full-static gate and pinned-artifact/source/ledger preflight. It stopped `needs_review/planning_requires_review`: both local Qwen normal and one reevaluation were `response_failure` with the new fixed code **`truncated_response`**. No Gemini, audit, review bundle, editor or candidate was reached. The actual planner budget was 12/12 before and after, image-edit 4/5; store/ledger integrity `ok`, candidate count zero and owned service/GPU resources released. This is a negative full-flow attempt, not an edit pass. The configured Qwen output ceiling is 4,096 tokens with a 16,384 total context and two server slots; this is a candidate cause of length finish, not proof that a larger limit improves model quality. See [the live task](R1_QWEN_TAXONOMY_C06_LIVE_TASK.md).

- GPT-6 Sol/high completed [privacy-safe fixed Qwen response-failure codes](R1_QWEN_RESPONSE_FAILURE_TAXONOMY_TASK.md) after the mandatory Configuration impact/plan; it changed no inference setting and made no model/cloud call. Independent PM review and the stable Windows full gate passed **2,594 tests, 17 skipped, 85.14% coverage**, plus Ruff/format/Flake8/strict mypy/diff checks. Real prior C06 ledger evidence still parses with its canonical digest unchanged and null new diagnostic codes. GPT-6 Luna/medium independently completed [read-only audit-quality triage](R1_QWEN_AUDIT_QUALITY_TRIAGE_TASK.md). The retained Qwen audit has four requirements versus five trusted ledger obligations, including a missing relation, duplicates all four requirement IDs as entity IDs, and falsely marks `twilight_lighting` satisfied with prompt-echo evidence despite the visible daytime SOURCE. An ID-only repair is not viable, and existing strict validation/reconciliation blocks this false no-op. No new live call has been made.
- Source inspection found an additional approved-plan/runtime gap: `IMPLEMENTATION_PLAN.md`'s R1 reachability section says a Gemini fallback should yield both a trusted requirement ledger and `AuditPlan`, but `requirement_runtime.py` wires Gemini only as a planner; `correction_gate.py` always invokes Qwen audit afterward. The slot-twelve failure traversed exactly that gap. A separate user decision is requested for at most one paid Gemini Flash-Lite **audit** fallback call after Qwen failure and QA; this is distinct from the exhausted planner 12/12. Until the user answers, no paid audit call or provider switch is authorized. Existing Qwen-only offline work continues; no old response is reinterpreted as a combined plan.

## 2026-09-24 final authorized C06 planner call: tag gate passed, Qwen audit blocked

- A fresh full Qwen-first C06 request ran after independent tag QA (128 focused pass), the stable Windows full suite (**2,582 passed, 17 skipped, 85.14% coverage**), Ruff/format/Flake8/strict mypy, exact source and pinned-artifact preflight. Qwen normal and one reevaluation returned `response_failure`; the one authorized Gemini fallback on planner slot twelve returned a complete five-requirement ledger with exact C06 tag spans. This proves the repaired tag gate accepted the live Gemini plan; it does **not** prove a completed edit.
- Qwen's subsequent audit returned `audit_execution_failed`. Read-only validation of its retained raw JSON against the exact trusted request context found non-unique IDs across requirement/entity/region/edit objects. A further read-only semantic check found that it also marked `twilight_lighting` satisfied and recommended `unchanged` for the visibly bright daytime SOURCE. ID repair alone would be unsafe. The job ended `needs_review/planning_requires_review`, with no review bundle, SDXL dispatch, candidate or human naturalness result. The separate Qwen planner `response_failure` cause remains unknown. No model answer was patched or manual plan substituted.
- Postflight ledger/store integrity `ok`; Gemini planner **12/12** (eight failed, four completed), image-edit **4/5** unchanged; candidate count zero. Owned services stopped, project ports freed, no project GPU process resident. Sprint 5/6 remain `TESTING`; Linux CI is `not_run` on this uncommitted tree. See [the immutable live handoff](R1_GEMINI12_C06_FULL_QWEN_FIRST_TASK.md). No further Gemini planner call is authorized.

## 2026-09-24 Gemini slot-eleven full-flow negative result and tag decision

- One fresh matched C06 request ran through the real durable correction service with Qwen first and R1 Gemini `prompt_only` fallback after independent QA and a full Windows **2,557/17-skips, 85.14% branch-aware coverage** gate plus static/dependency checks. Qwen normal and one repair failed `payload_validation` at `unresolved_reasons.item` / `field_invalid`. Gemini returned a structurally valid five-requirement payload without HTTP 400, but local outcome was `incomplete_coverage`; job ended `needs_review/planning_requires_review` with no review bundle, SAM/editor call, candidate, verification or human image review. This is **not** an E2E pass.
- Read-only postflight showed Gemini ledger integrity `ok`: planner slot eleven `completed` with one physical attempt, cumulative **11/11** (eight failed full calls, three completed); image-edit **4/5**. Correction store integrity `ok`, candidate count zero; correction/Qwen service shutdown completed, ports 8070/8080/8090/8100 free and GPU compute list empty. Raw Gemini content was not retained. Exact historical HTTP 400 field remains unknown even though prompt-only mode avoided the rejection this time.
- Retained C06 spans independently fail the current deterministic semantic gate. Wire 0.5 infers this untyped comma-separated tag list as `natural_language`, and `_semantic_cues` misclassifies `twilight_lighting` as `event` from its suffix while the model's retained binding is `attribute`. The existing provider-authored cue rule cannot accept all four atomic tags in this representation. This is an internal parser/coverage blocker, not evidence that Gemini misunderstood the image. The user explicitly chose automatic clear-tag recognition in 0.5 and approved at most **one more planner call** after repair/QA, cumulative twelve; no twelfth call has been made. [Sol's tag task](R1_UNTYPED_TAG_COVERAGE_FIX_TASK.md) and [Luna's cap task](R1_GEMINI_ONE_CALL_12_EXTENSION_TASK.md) are active. No old job is reclassified as pass.

## 2026-09-24 Gemini slot-ten live multimodal result

- The independent offline QA passed the eleven-call accounting and slot-ten image+text probe with no scoped P0–P2 (185 pass, one Windows symlink skip). PM's stable Windows full suite passed **2,532/17 skips at 85.14% branch-aware coverage**, plus Ruff/format/Flake8/strict mypy (116 sources), pip/compile/rule/diff gates. Ubuntu CI remains `not_run` for the shared uncommitted tree.
- Read-only real-ledger/source preflight confirmed SQLite integrity `ok`, planner eight failed full + one completed text-only = **9/11**, image-edit **4/5**, and exact registered C06 PNG 2,898,244 bytes, 1536×1024, SHA-256 `cd22d557301016daac139648bc034d4725aa7f67dc62cbe9f56d40b738436e32`. PM then ran one approved `gemini-3.1-flash-lite` image+text-only call through the project Python probe. It returned sanitized `generated` in **5.7 seconds**, slot ten, one physical attempt; no planner schema/system instruction, no provider text retained. Postflight SQLite integrity remained `ok`, planner **10/11** (eight failed full, two completed diagnostics), image-edit **4/5** unchanged. The SDK printed an automatic-function-calling advisory despite no tools requested; this is not a request failure.
- This proves the configured key/model can process C06 image + text, not that it can produce a valid full requirement plan. The full-request HTTP 400 cause remains unknown; `responseJsonSchema`/MIME or system-instruction interaction is a hypothesis. The one remaining planner slot is held for a full Qwen-first C06 job only after [explicit prompt-only compatibility mode](R1_GEMINI_PROMPT_ONLY_FULL_REQUEST_TASK.md) passes offline/full/independent QA. No editor candidate or Sprint 5 closure yet; Sprint 5/6 remain `TESTING`.

## 2026-09-24 Gemini multimodal diagnostic authorization

- The user approved at most **two** additional Gemini 3.1 Flash-Lite planner calls for Sprint 5, raising the cumulative ceiling from 9 to 11; the separate image-edit ledger remains **4/5**. No new call has been made. The intended sequence is offline request-shape research and safe accounting extension, then one image+text-only diagnostic on slot ten; only a successful diagnostic and passing offline checks permit slot eleven in a full Qwen-first C06 correction job. HTTP 400 on prior full requests is a request/transport rejection, not evidence that Gemini reasoned incorrectly. Qwen 4-bit download/evaluation is deferred. Sprint 5/6 remain `TESTING`.

## 2026-09-23 active follow-up after Qwen C06 classification

- The V03 source-offset prompt passed independent QA (including unique/ambiguous null-offset regressions) and final Windows **2,519/17 skips at 85.18%** plus full static gates. A new full correction-service C06 rerun still stopped `needs_review/planning_requires_review`: Qwen normal `response_failure`, then one reevaluation `payload_validation` at `unresolved_reasons.item` / `field_invalid`. No bundle/SAM/editor/candidate or Gemini call; store/ledger integrity `ok`, budgets unchanged, owned ports/process/GPU idle. This is **not** an E2E pass and does not prove V03 solved the prior pair failure; the normal response never reached payload validation. Further blind prompt tweaking is paused pending a precise, privacy-safe failure taxonomy and/or separately authorized stronger Qwen quantization evaluation. Ubuntu CI remains not_run.
- One full correction-service C06 rerun with the fixed-code classifier completed as **negative E2E evidence**: HTTP 202 admitted, then Qwen normal/repair both failed `payload_validation` with `requirements.item` / `source_offset_pair`; terminal `needs_review/planning_requires_review`, zero candidate and no Gemini/SAM/editor call. Store/ledger integrity `ok`, Gemini planner 9/9 and image-edit 4/5 unchanged, all owned compute exited. The subsequent [V03 prompt task](R1_QWEN_OFFSET_PAIR_PROMPT_TASK.md) changes only versioned source-offset instructions; 99 focused and touched static tests pass, with independent QA and a fresh full Windows gate running before any new live attempt.
- The fixed-code diagnostic privacy P2 is closed: QA found first-code loss when multiple invalid items normalized to `requirements.item`; PM now keeps up to eight distinct `(safe location, fixed code)` pairs, and two order-permutation tests plus 72 focused cases passed. Independent re-review found no scoped P0–P2. The final stable-tree Windows full suite passed **2,516 tests/17 expected skips, 85.15% branch-aware coverage**; Ruff/format/Flake8/strict mypy/compile/pip/diff checks passed. The exact C06 full Qwen-first rerun is prepared but not submitted; [its live task](R1_C06_FULL_QWEN_FIRST_E2E_TASK.md) requires route/artifact/ledger preflight and real reviewed SDXL continuation only if Qwen planning validates. Ubuntu CI remains not_run for the uncommitted tree.
- `R1-QWEN-REQUIREMENT-ITEM-REPAIR` is assigned as a narrow hard AI Engineer task to inspect the actual pinned response-schema wire and Pydantic item contract; runtime edits require its prefilled configuration impact and complete audit, and no cloud/model call or raw capture is permitted during implementation. In parallel, `R1-DOWNSTREAM-E2E-READINESS-AUDIT` is a medium read-only QA trace of review authorization, route, candidate and verification gates. PM will run independent QA/full deterministic gates before any later bounded live retest. Planner budget remains 9/9 and both sprints remain `TESTING`.
- Both read-only results are now complete. Sol/high verified that the pinned Qwen request does send strict JSON Schema, but one-sided source offsets, duplicate dependencies and a scalar item all collapse to `requirements.item`; the first two even share Pydantic `value_error`. The live evidence cannot justify a specific schema/prompt repair, so no runtime code was changed; 100 focused tests passed. Luna/medium confirmed no C06 plan/authorization is reusable, and private FLUX lacks an active qualified production route. Its first handoff conflated Gemini fallback budget with local Qwen capacity; PM corrected it: **only Gemini planner is 9/9**, while a new bounded Qwen-only case is permitted under request-level cloud denial. [The fixed-code diagnostic](R1_QWEN_FIXED_ERROR_CODE_TASK.md) is scoped next, with independent privacy QA and full gates before a local observation. Full E2E remains open.
- The user rejected a manually authored/frozen plan as a downstream-only shortcut: accept only a **full Qwen-first** E2E. A failed local plan must stop before editor; no human-authored plan or editor-only candidate may be counted toward Sprint 5 closure. PM keeps SDXL as the first eligible production route and will request separate authorization before any further Gemini planner call.
- The fixed-code diagnostic developer slice is ready for [independent QA](R1_QWEN_FIXED_CODE_INDEPENDENT_QA_TASK.md): 133 focused tests plus touched Ruff/format/Flake8/mypy and diff checks pass. It adds only optional fixed-code schema evidence and stable validator identities, with no model/cloud/secret call. PM has validated the next ignored C06 rerun envelope against exact source hash, bytes, geometry and cloud denial; **it has not been submitted**. Full stable-tree Windows gate, independent privacy QA and later teardown evidence remain required before local live use.

## 2026-09-23 local Qwen-only C06 schema classification

- A single dev-only C06 rerun used the exact registered prompt/source and `allow_cloud=false`. Project-local Qwen GGUF/projector and llama.cpp CUDA runtime passed full pinned manifest/size/SHA-256 verification without download; `doctor` passed without reading credentials. HTTP 202 admitted the job, but it ended `needs_review/planning_requires_review`. Qwen normal and one repair both produced `schema_failure`, now classified safely as **`payload_validation` at `requirements.item`** with identical response SHA-256. This distinguishes a Pydantic requirement-item mismatch from a JSON-structure failure; it does not disclose the offending value or prove why Qwen repeated it. No Gemini, SAM or editor call and no candidate/image edit occurred. Raw response capture remained absent.
- SQLite integrity for the correction store and Gemini ledger was `ok`; candidate count zero; planner accounting unchanged at **9/9** (eight failed, one completed minimal), image-edit **4/5**. Owned service/Qwen exited, ports were freed and GPU compute was idle. The pre-run stable-tree Windows 2,501/17-skips, 85.12% coverage and static gates plus independent privacy QA passed; Ubuntu CI for this uncommitted tree is `not_run`. Sprint 5/6 remain `TESTING`; next work is offline requirement-item diagnosis and valid reviewed planning before full edit E2E. See [the bounded live task](R1_C06_QWEN_CLASSIFIER_LIVE_TASK.md).

## 2026-09-23 Qwen classifier-only privacy remediation and local diagnostic gate

- Independent privacy QA rejected the first opt-in raw-response writer: Windows file modes did not establish a private DACL, path-based checks had concurrent reparse-swap windows, and crash-left `.part` files/cross-process cap were not safe. **No real raw capture ran.** The scoped [P1 rollback](R1_QWEN_CLASSIFIER_ONLY_P1_TASK.md) removed the writer/replay and all capture config/profile fields; a stale capture field now fails strict config validation. Only an in-memory fixed `json_structure` versus `payload_validation` category and bounded allowlisted field locations survive in normal attempt evidence. Focused tests passed 165; independent re-review found no scoped P0–P2 in the classifier-only path.
- The post-rollback full stable-tree Windows suite passed **2,501/17 skips, 85.12% branch-aware coverage**; full Ruff/format, Flake8, strict mypy 115 source modules, compileall, pip check, synchronized rules and diff check passed. No cloud, model, GPU or secret was used in this code slice. Ubuntu CI for the shared uncommitted tree is **not run** and remains a release gate. The next proposed one-run C06 Qwen-only diagnostic uses exact registered source/prompt, `allow_cloud=false`, no raw capture and no references; QA verified the consent-bound request, but local Qwen artifacts and lifecycle must be checked immediately before launch. No job for this diagnostic has been submitted yet. See [the local task](R1_C06_QWEN_CLASSIFIER_LIVE_TASK.md).

## 2026-09-23 final Gemini planner slot and C06 negative full-flow result

- The model-documented `responseJsonSchema` projection passed 100 focused tests, independent QA with no scoped P0–P2, and full stable-tree Windows **2,489/17 skips at 85.13% branch-aware coverage** plus full static/dependency gates. This was a documented wire correction, not a proven historical HTTP 400 root cause. The final R1 profile/request explicitly allowed global twilight editing, and independent pre-live QA verified registered C06 prompt/source provenance, hashes, policy, SDXL capability and honest rerun labeling.
- One fresh C06 Qwen-first job received HTTP 202, then stopped `needs_review/planning_requires_review`. Durable evidence shows Qwen normal and repair `schema_failure`, Gemini fallback `provider_failure`; sanitized server log shows HTTP **400**, safe field/rejection classifiers `unavailable`. The new JSON-schema wire did **not** establish live planner compatibility. No reviewed plan, SAM call, editor candidate or image edit occurred. Real SQLite integrity is `ok`; planner **9/9 used** (eight failed full requests, one completed minimal text-only diagnostic), exactly one physical attempt on slot nine; Gemini image-edit **4/5**. Service/Qwen processes exited, ports freed and GPU compute list empty. Independent post-run QA verified the job/event/artifact chain, slot-nine one attempt, no candidate, free ports and 0 MiB GPU. No further planner call is authorized. Sprint 5/6 stay `TESTING`; full edit E2E, human visual acceptance, Ubuntu CI and Qwen-Image-2.1 service remain open. See [the exact live task](R1_GEMINI9_C06_QWEN_FIRST_TASK.md).
- The [read-only Qwen diagnosis](R1_QWEN_PLANNER_SCHEMA_DIAG_TASK.md) found both C06 attempts produced nonempty stop-finished text and identical response hashes, but raw text and validation error class were discarded. It cannot determine JSON syntax versus Pydantic failure from the retained hashes. Sol/high completed a CPU-only **opt-in private Qwen-only failure capture** with explicit config in ten planner profiles, redacted public category and offline replay under [its configuration-gated task](R1_QWEN_PLANNER_PRIVATE_CAPTURE_TASK.md): 163 focused passes/one Windows symlink skip and touched static checks. **Do not run it live yet.** Independent privacy QA is evaluating two credible risks: Windows inherited DACL is not proven private by `os.open(0o600)`, and concurrent reparse/path swaps may redirect a write/replay. Expiry is access rejection only, not physical deletion; no production retention claim. Full Windows gate is running, Ubuntu CI not run. No cloud/model call or raw public log occurred in this slice.

## 2026-09-23 slot-eight minimal Gemini generation diagnostic

- The user assigned planner slot eight to one text-only `gemini-3.1-flash-lite:generateContent` diagnostic and reserved slot nine for Qwen-first correction. The opt-in project Python probe sends fixed test-owned text without image, system instruction or response schema, uses the same durable ledger, the validated R1 profile, one pinned-SDK transport attempt, opaque `SecretLoader` and client teardown. A first QA pass found that a generic reservation could spend slot nine after a race; PM added atomic `expected_sequence=8` validation inside the ledger write transaction. Independent QA re-review found no scoped P0–P2. The cancellation test proves one attempt, terminal `cancelled` and both client closes.
- Stable-tree Windows checks passed **2,476 tests/17 skips, 85.12% branch-aware coverage**, full Ruff/format, Flake8, strict mypy over 114 source modules, compileall, pip check, synchronized AGENTS/CLAUDE and diff check. Preflight read-only integrity was `ok`: planner seven failed attempts and image four completed attempts. The single live probe returned `status=generated`, `planner_sequence=8`, `physical_attempts=1`, without exposing response text. Postflight integrity stayed `ok`: planner **7 failed + 1 completed of 9**, image **4 completed of 5**. No service or GPU process remains. This proves minimal key/model generation access only; it does not identify the full planner HTTP 400 cause or qualify Qwen-first planning/editing. Slot nine remains reserved, not spent. Ubuntu CI for the uncommitted diff and actual image edit E2E remain open.
- Independent offline diagnosis found that the pinned SDK forwards raw `response_json_schema`, while the current Pydantic schema has keywords outside the documented Gemini subset. The exact model card demonstrates JSON-schema encoding and the REST API marks the current `responseSchema` route deprecated, but this does not prove the historical 400 cause. [A scoped Sol/high task](R1_GEMINI_JSON_SCHEMA_COMPAT_TASK.md) is implementing a fail-closed provider projection with strict local validation and synthetic mock-wire tests. It has no authorization to use slot nine, credentials or GPU. PM will review/QA/full-test that slice before considering one Qwen-first pipeline call.

## 2026-09-23 Sprint 5 additional planner allowance (implementation checkpoint)

- Final stable-tree Windows run after the inactive-history and safe-message-classifier patches passed **2,468 tests/17 skips**, **85.15% branch-aware coverage**; full Ruff check/format, Flake8, strict mypy (113 sources), compileall, pip check, synchronized rules and diff check passed. This supersedes the overlapping-source 84.91% failed coverage run without hiding it. Independent privacy and ledger P1 re-reviews found no remaining scoped P0–P2. No further Gemini call was made; ledger stays planner **7/9 failed**, image **4/5 completed**. Ubuntu CI for the combined uncommitted worktree is still not run.
- After slot seven yielded `schema_field=unavailable`, PM added a bounded fixed-label in-memory classifier for documented protobuf `Unknown name ... at ...` error messages under [the scoped task](R1_GEMINI400_SAFE_MESSAGE_CLASSIFIER_TASK.md). Synthetic HTTP/privacy tests passed 44/44 and independent GPT-6 Luna QA found no scoped P0–P2; no raw provider error text is logged or retained. The actual HTTP 400 cause remains unknown, and no eighth call was made. A full coverage run that overlapped source edits reached 2,462 passed/17 skips but **failed** the unchanged 85% gate at 84.91%; it is not accepted. A stable-tree rerun is active.
- Independent QA found and reproduced a P1 startup regression after planner slot seven: ordinary six-limit profiles with disabled fallback construct the shared ledger unconditionally and rejected seven valid historical calls. PM implemented [the scoped inactive-history repair](R1_GEMINI_INACTIVE_HISTORY_TASK.md): only disabled fallback may open up to nine historical planner rows; its own six-call reserve and transport-claim guards still reject further work. Active under-limit profiles and >nine history remain fail closed; image role is unchanged. Focused ledger/runtime tests passed 53/one Windows symlink skip and independent re-review found no scoped P0–P2; full aggregate/Ubuntu CI after this repair are pending. The actual dev-profile ledger seam opened with local limit six and seven historical calls. Full dev correction-service startup still failed at unrelated stale SDXL capability evidence before that seam; do not claim complete dev-service availability from this check.
- A controlled [first newly authorized planner probe](R1_GEMINI9_FIRST_MATCHED_PROBE_TASK.md) reran the exact previously failing **matched** blue-handle source/prompt with a fresh job ID. Qwen normal/repair returned schema failures; Gemini planner returned redacted HTTP **400** even after the offline REST-Schema projection. The job stopped `needs_review/planning_requires_review` with no review bundle, SAM, editor candidate or edited image. Ledger integrity remained good and planner failed count changed **6→7 of 9**, one physical attempt; image stayed **4 of 5**. Server/Qwen processes stopped, ports freed and GPU returned from observed 2,338 MiB during Qwen to 0 MiB. The structured field-path diagnostic emitted `unavailable`, so the exact provider rejection is still unknown and the two remaining planner slots are held.
- Before that live job, Windows full suite passed **2,458 tests/17 skips**, branch-aware coverage **85.14%** above the unchanged 85% gate; Ruff check/format, Flake8, strict mypy over 113 sources, compileall, pip check, synchronized AGENTS/CLAUDE and diff check passed. Independent GPT-6 Luna QA found no scoped P0–P2 in the allowance/redaction patch; Ubuntu CI for this uncommitted diff is not run.
- The user approved three additional Gemini Flash-Lite **planner-only** logical calls for Sprint 5, making the cumulative planner ceiling nine; the separate image-edit role remains four used of five. The same durable ledger retains six failed planner reservations. PM added an explicit nine-call R1 evaluation profile and validated maximum while retaining six as the default and in all other profiles. Test-owned six-to-nine continuity, concurrent three-slot contention, image-role separation, profile overrides and fail-closed malformed limits pass in 181 focused tests/one Windows symlink skip. No real ledger reset, credential access or provider call occurred. Independent QA and full integration/CI are pending.
- The offline REST `responseSchema` projection passed 59 focused tests but is still not a proven fix for the real HTTP 400. The adapter additionally reads only structured `google.rpc.BadRequest.fieldViolations.field` and logs a path only when it matches a fixed request-schema vocabulary; raw error messages and descriptions remain excluded. If no safe path is supplied, logging stays `unavailable`. This diagnostic is CPU-tested, not live-confirmed.
- Two further test-owned image-generation previews (blue-handle mug/lemon and ordered three cookies) visibly satisfied their exact generation prompts. They are preview-only and were not used as fake generation failures or input to a correction edit. A genuine matched prompt/source with an observable miss remains needed for edit-quality E2E.

## 2026-09-23 urgent full-flow and Qwen service boundary

- The scoped [Gemini planner REST Schema projection](R1_GEMINI_SCHEMA_WIRE_REPAIR_TASK.md) completed offline implementation and is in `REVIEWING`: pinned SDK 2.23.0 forwarded two `additional_properties: false` fields absent from Google's published REST `Schema` list. The adapter now removes only those provider-facing keywords while retaining strict local validation. Fifty-nine focused tests, including two actual planner-service root/nested extra-field rejection cases, passed; touched Ruff/format/Flake8, strict mypy over 113 source files and diff check passed. This is not a proven explanation for the historical HTTP 400, spends no planner call and does not change the 6/6 exhausted ledger or Sprint 5/6 `TESTING` state. Full integration suite and fresh Ubuntu CI remain PM gates.

- After prompt-format and duplicate-key repairs, the new matched blue-handle case reached two real Qwen3.5-2B planner attempts and stopped `needs_review/planning_requires_review` with `unstructured_prompt_requires_planner` plus `trusted_ledger_incomplete`; no SAM/editor candidate or Gemini reservation exists. The full Windows Python suite passed 2,434 tests/17 skips at 85.13% branch-aware coverage with static checks green. This remains negative live-flow evidence, not an edit pass.
- PM prepared `configs/r1-gemini-planner-e2e.example.yaml` for one authorized Flash-Lite **planner** fallback with deployment/request cloud consent, one physical attempt, the same cumulative ledger and local-SDXL-only route. Read-only preflight confirmed ledger integrity, planner 3 failed/image 4 completed and unchanged limits. Independent QA then found a P1 request-consent gap at the runtime/planner boundary: a cloud-enabled profile could transfer a false-consent request. Paid evaluation is paused for `R1_PLANNER_REQUEST_CLOUD_CONSENT_TASK.md`; no call was made. Do not bypass this gate to accelerate E2E.
- The request-consent P1 fix passed 168 adjacent tests plus scoped static checks and independent read-only QA with no remaining P0-P2. PM's full Windows run passed 2,442 tests/17 skips/85.14% branch-aware coverage. One new supervised matched-image job then ran Qwen normal/repair followed by exactly one Gemini Flash-Lite planner fallback. It stopped `needs_review/planning_requires_review`; the Gemini attempt was `provider_failure`, so there is still no reviewed plan, SAM work or editor candidate. The real ledger changed only planner failed 3→4; image stays 4/5. Correction/Qwen processes stopped, port freed, board VRAM returned to 0 MiB. A read-only Gemini `models.get` metadata check via project Python succeeded for the configured key/model, and offline pinned-SDK schema serialization passed; neither explains the generation failure. Redacted status-category logging is now implemented/tested before any separately labelled further attempt. This is negative E2E evidence, not a full edit pass.
- A second explicitly labelled, supervised diagnostic job used one more of the user's three added planner slots, again after two Qwen attempts. It stopped at planning and redacted service logging identified HTTP **400** from `generateContent`; ledger is now planner **5 failed/6 authorized**, image **4 completed/5 authorized**, every physical planner attempt count one. No candidate, SAM call or image-editor call occurred. Server/Qwen children stopped, all relevant ports freed and board VRAM was observed at 0 MiB. Official Google Gemini 3 guidance identified the code's `candidate_count=1` as unsupported and recommends model-default temperature instead of hardcoded 0.0. PM removed `candidate_count`, made nullable sampling temperature explicit in all ten planner profiles, and added real pinned-SDK mock-wire omission/0.8 override tests. Focused 153 tests and independent scoped QA passed; the final full Windows gate passed **2,443 tests/17 skips/85.14% branch-aware coverage**, full Ruff/Flake8/strict mypy/compile/pip/rules/diff gates green. The exact prior 400 response body was deliberately not retained, so this remains a source-backed likely fix, not a proved cause or live success. One authorized planner slot remains and is held for a supervised actual edit-oriented case after user test-case clarification.
- The user required the original prompt and generated image to be a genuine matching pair; the proposed white-handle source/blue-handle target was rejected as an E2E input. PM generated four additional preview images from exact prompts (left-blue handle, two differently colored handles, square blue handle, and a mug with exact Vietnamese text); visual inspection found those generation requirements satisfied, so none was mislabelled as a failed upstream output. The last authorized planner slot was instead used on the frozen matched simple blue-handle pair, with a fresh job ID, to qualify Gemini request compatibility. Despite the source-backed request fix, real `generateContent` again returned HTTP **400** after Qwen normal+repair. Job terminal state is `needs_review/planning_requires_review`, with no review bundle, SAM or editor candidate. Ledger is now planner **6 failed/6 authorized** and image **4 completed/5 authorized**; every new logical call made one physical attempt. Server/Qwen children stopped, ports free, board VRAM 0 MiB. Full edit E2E remains untested/failed at planning, and another planner call requires explicit new authorization. Do not reset the ledger or claim the Gemini 400 root cause from the removed field alone.
- Git safety audit found the new project-local runtime job database at `data/correction/jobs.sqlite3` was not ignored, unlike knowledge/runs storage. PM added `data/correction/` to `.gitignore` and verified `git check-ignore` before any staging; no runtime DB or private source artifact has been committed/pushed.

- The user requires Qwen-Image-2.1 to run as a separately deployable service reached through an OpenAI-compatible image-edit API, analogous to SGLang/vLLM. The combined plan and N016 now require `POST /v1/images/edits` on the managed WeeLLM facade as well as configured external routes; exact SGLang-specific wire fields remain a probe gate. This is a requirement, not a delivered Qwen service.
- The PM prioritized a **new genuine correction E2E case on the current local route** immediately after Windows owned-process integration, independent QA, fresh capability evidence and the controlled Gemini-ledger migration. The case must traverse actual Qwen-first planning, review/authorization, editor, raw output, verification, human review and teardown or report the first honest stopping gate. It does not replace the later mandatory Qwen-Image-2.1 full-workflow test. No paid image call or new model download is implicit.
- N020's bounded header mapping now structurally covers 297 transformer, 750 normalized encoder and 238 VAE tensors. Fifteen focused tests plus scoped static checks passed. The pinned WeeLLM loader still lacks correct handling for 254 int8 ConvRot encoder layers; community BF16 VAE versus official F32 placement remains unqualified. The 14.63 GB component payload is not acquired and no Qwen-Image-2.1 GPU/service claim exists. The package's bounded acquisition/lock deadline P2 remains open.
- The first integrated Windows revision passed 2,413 CPU tests/17 expected skips at 85.06% branch-aware coverage. Independent Windows ownership QA then found and reproduced one P2 in `editor_smoke.py` cleanup; the owner repaired it and the PM reran the 18-test smoke module successfully. The full aggregate must be repeated on this final cleanup revision; Ubuntu CI is also pending. No GPU/model was used in these tests.
- Controlled planner-ledger migration is complete without a provider call: exact configured project-local schema-v1 file passed integrity and showed planner failed 3/3 plus image completed 4/5; a project-local SQLite backup was made and checked; the configured constructor migrated the same file to schema v3 with cumulative planner limit 6. Read-only post-check passed integrity and proved identical role/state/count/sequence aggregates against backup. No logical-call ID, payload or credential was printed. An unexpected missing/replaced ledger remains a fail-closed operational continuity concern before any later paid call.
- A test-owned 1536x1024 white-mug source plus exact generation prompt is retained under ignored `runs/e2e-white-mug-20260923/`; its blue-handle target is explicitly a constructed mismatch diagnostic, not a claim that the upstream generator failed that target. A separately generated blue-handle source is matched to its exact prompt for a no-op case. Both have immutable source hashes. The E2E runbook's `python -m image_correction.cli` command was found to return zero without running; it was corrected to `python -m image_correction`, and the empty attempt is not evidence.
- The new white-mug SDXL base qualification passed five real cases; separate managed-service qualification passed two requests with observed overlap. Both stopped and board VRAM returned to 0 MiB. `_load_route_capabilities` then exposed a real identity mismatch: existing route/config validator demanded `sdxl-inpaint-1.0` while the approved artifact and live report are `sdxl-inpaint-0.1`. The PM corrected the validator, production guard and all five profiles, added old-alias rejection and a separate semantic SDXL-only test profile in [the task](R1_WHITE_MUG_E2E_PROFILE_TASK.md). Focused config/production tests passed 121/121, `doctor`, route capability load and full correction composition construction passed. No durable Qwen/editor correction case has completed yet.
- The first new [real durable E2E attempt](R1_E2E_FIRST_LIVE_TASK.md) submitted a matched prompt/generated image via HTTP 202, ran two Qwen3.5-2B planner attempts, then stopped in `needs_review/planning_requires_review`; there is no reviewed plan or candidate. The retained ledger reports `source_not_losslessly_parsed` and `trusted_ledger_incomplete`. Source inspection found `correction_production._planning_invocation` hardcodes every original/enhanced prompt as `PromptFormat.OPAQUE`, an actual production-flow defect now assigned for a format-safe fix. Server stopped, port freed and board VRAM returned to 0 MiB. No Gemini call was made. This is negative E2E evidence, not an edit pass.
- The new local operator-review CLI cannot be used for actionable continuation yet: independent QA reproduced a P1 in which it labelled a scripted audit `QWEN_LIVE` from current configuration without actual Qwen execution provenance. The owner is binding a real audit receipt/raw artifact and adding a missing-evidence rejection test. No authorization for the first job was issued.

## 2026-09-23 Qwen-Image-2.1 package preflight and full-flow boundary

- State: Qwen package preflight `TESTING`; managed service, extra-reference editing and mandatory full workflow are not yet qualified. The scoped [package task](QWEN21_PACKAGE_CLOSURE_TASK.md) added an exact pinned allowlist, project-local offline verification and bounded tensor-header inspection. It acquired 18 official metadata files (15,996,016 bytes) under ignored project storage and verified them offline. Its 85 focused tests passed with one Windows symlink skip; full aggregate, independent QA and Ubuntu CI remain open.
- Bounded community headers do not directly close against official component indexes: text encoder 1,258 tensor names versus 750 official indexed names, 352 exact matches; VAE 238 versus 238 with zero exact names. No full key/shape/dtype remap has been demonstrated, so 14.63 GB of weights were not downloaded, no GPU inference occurred and no Qwen editor capability was advertised. The read-only [mapping gate](QWEN21_MAPPING_GATE_TASK.md) found a possible encoder prefix remap but unresolved `convrot` quantization, VAE and GGUF tensor closure; QA is complete with the P2 below.
- Independent package QA confirmed one P2 configuration blocker: acquisition/lock deadlines are not in the package profile or row-by-row audit, while the shared Hub downloader and bootstrapper use absent or hidden timing controls. The owner is investigating the exact pinned library behavior; shared downloader edits wait until hash-bound FLUX qualification is complete. Package delivery is not accepted until a validated bounded deadline, non-default/failure tests and corrected audit are present.
- The [genuine-flow audit](R1_E2E_RUNBOOK_AUDIT.md) found no one-shot full-flow CLI. Durable jobs require real Qwen-first planning or a separately bound, human-reviewed frozen plan, trusted route authorization, editor output, automated verification and human naturalness review. C06 exhausted the original 3/3 Gemini planner allowance and has no frozen plan; 4/5 Gemini image-edit calls were used. The user has now approved three **additional** planner logical calls (cumulative ceiling 6). Code/profiles for the new ceiling are under review, while the real legacy ledger remains unmigrated; no new paid call has occurred.
- The cumulative-six code/profile slice then passed 162 focused tests/one symlink skip and independent Sol QA, with the real legacy ledger untouched. PM's first stable integrated Windows run passed 2,385 tests/17 expected skips at 85.01% branch coverage but **failed** one five-process legacy-ledger cold-start case: one process returned `OperationalError: database is locked`. The owner reproduced immediate SQLITE_BUSY at the pre-transaction WAL PRAGMA, added a retry bounded by the existing configured busy timeout and passed 25/25 five-process repeats plus 165 focused tests/one skip; independent bounded QA found no P0-P2. A new full aggregate is required before controlled real-ledger migration or provider call.

## 2026-09-23 Windows owned-process race found during FLUX HTTP QA

- Fresh private FLUX base and in-process service reports were generated. A real Windows HTTP v4 run then observed two overlapping reference-free requests in one model batch, separate raw/provenance files, peak 4,084 MiB board allocation, and return to 0 MiB; its bound report validated before the subsequent n=0 provenance check changed the HTTP implementation digest and is now stale. This is historical n=0 private/evaluation evidence only, not reference, correction-quality or production eligibility.
- Independent QA found P1 pre-assignment process ownership race: six Windows SAM/editor/FLUX launchers start the project venv proxy with `Popen` before assigning it to a kill-on-close Job. A real no-model probe observed the proxy spawning its interpreter before the attempted assignment. That probe did not leave an orphan, but it cannot prove the failure race safe; a successful Job assignment may also miss an earlier descendant. All further GPU/service n>0 trials are paused pending a reusable atomic owned-launch fix and cross-path failure tests. Any affected source change will stale the base/service/HTTP evidence and require honest refresh.
- QA also found P2: the n=0 HTTP validator did not require empty `reference_inputs` in candidate provenance. PM added the fixed-protocol check and a valid-reference tamper regression in [R1-PM-HTTP-N0-PROVENANCE](R1_PM_HTTP_N0_PROVENANCE_TASK.md); 60 adjacent tests/three expected Linux skips plus touched Ruff/strict mypy pass. The old v4 report is stale as designed. The Windows P1 is not waived, and no further GPU work has started.
- The shared [atomic Windows Job helper](WIN_JOB_ATOMIC_LAUNCH_TASK.md) uses creation-time Job and handle lists plus a suspended primary thread. Its first full Windows run passed 2,368 tests/17 expected skips at 85.13% branch coverage with static/type gates green; subsequent independent QA returned it for cleanup/handle/race defects. The owner repaired those paths and three further interruption cases; 65 focused owner tests and 46 independent focused tests pass. Phase 2B integration into all six disjoint SAM/editor/FLUX call sites is active with no-model tests only. The new integrated full suite, Ubuntu CI and refreshed live reports remain open; no GPU trial has resumed.

## 2026-09-23 R1 cross-platform CI closure

- State: `DONE` for the pre-reference CPU baseline only. Commit `cbed79a` [Actions run `35833645485`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35833645485) passed Windows Python (2,286 passed/four skips/85.06% branch coverage), Ubuntu Python (2,283 passed/seven skips/85.07% branch coverage) and both curator frontend jobs. It does not qualify FLUX references, real images, Linux live GPU or C06 quality.
- The earlier seven-process Gemini ledger exception did not recur in diagnostic CI and its cause remains unproven. Independent Sol made no speculative runtime accounting change; the test now records bounded class/message on recurrence. Fake Windows owned-runner branches execute under a module-local surrogate on Linux CPU while the real Linux live HTTP route still fails closed before model/GPU setup.

## 2026-09-23 R1 FLUX ordered references

- State: `TESTING` for private GPU reference quality and service integration after the bounded CPU implementation in [R1-FLUX-MULTIREF-CPU](R1_FLUX_MULTIREFERENCE_IMPLEMENTATION_TASK.md). Commit `197ddc2` was pushed to `main`; [Actions run `35835548978`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35835548978) passed Windows/Ubuntu Python and both curator frontend jobs. A separate [one/two-extra-reference live trial](R1_FLUX_MULTIREFERENCE_LIVE_TASK.md) now exists; its harness diff awaits aggregate and cross-platform CI.
- Versioned `0.2` multipart transport, ordered source/mask/references, exact FLUX `image_reference` call, private experimental hard/soft/strict/warning policy, source-inclusive provisional ceiling and aggregate byte/pixel/frame gates are implemented. Normal FLUX/C06/SDXL capability remains zero; the private experiment is barred from durable correction routing.
- Exact Diffusers 0.40.0 list semantics block positive-reference micro-batching: the backend rejects it, and the service admits one reference caller per worker with explicit capacity rejection. CPU scheduler tests cover one and two workers without a physical multi-GPU claim.
- Focused Windows CPU tests: 336 passed in the agent handoff. PM's final full Windows run on the previous CPU diff passed **2,295 tests/16 expected skips/85.078467% branch coverage**; full Ruff/format, Flake8, strict mypy (108 source files), compileall, pip check and synchronized rules passed. Feature-diff Windows/Ubuntu CI is green. The new test-owned private v3 GPU trial used a neutral prompt and one/two ordered extra references: A gave twilight with a pale roof, B gave daylight with a red roof, and A+B combined both. Candidate hashes match the raw files and current backend/probe/profile hashes; peak GPU use was 4,330 MiB, peak process-tree RSS 15,457,935,360 bytes, all children exited and GPU returned from 0 to 0 MiB. This is genuine local reference-influence evidence, not full correction/service qualification or proof of the provisional three-extra limit. A+B introduced foreground boulders and altered shore detail, so its preservation/naturalness review failed. Historical base/service/HTTP reports remain stale. No cloud call was made.
- Direct private-service reference metadata is operator-trusted and self-attested. Empty property-copy scope remains valid; editor-suitable roles are a conservative admission check, not server-verified `USE_AS_EDITOR_INPUT` rights or expiry. A trusted frozen-bundle authorization proof remains an open production blocker; experimental mode cannot enter durable correction routing.
- The first aggregate after adding the live probe passed 2,304 Windows tests with 16 expected skips and one upstream warning, but **failed** the unchanged 85% branch-aware coverage gate at 84.52%. New probe branches are under-tested (68/282 lines, 16/102 branches in the coverage JSON). A scoped CPU failure/teardown/validation test expansion is in progress; the gate is not waived and the new diff is not yet committed or CI-qualified.
- The 22-test probe expansion raised the next aggregate to 2,316 passed/16 skips but exact coverage still failed at 84.991843%; an older concurrent artifact-bootstrap test also failed intermittently. PM traced the real Windows `Path.resolve` mismatch between `\\?\D:\...` and `D:\...` to `resolve_project_path`, added the narrow [path containment fix](R1_PM_WINDOWS_EXTENDED_PATH_TASK.md), and passed 32 focused tests/one expected symlink skip plus 40 repeated concurrent bootstrap runs. A final full aggregate/CI and the remaining coverage margin are pending; no gate is waived.
- Final Windows aggregate after the path regression and CLI probe tests passed **2,320 tests/16 expected skips/one upstream warning**, exact **85.056283%** branch-aware coverage and a separate explicit-coverage-file threshold report. Full Ruff check/format (239 files), Flake8, strict mypy (109 source files), compileall, pip check, synchronized rules and diff check passed. Commit `11c98a8` was pushed to `main`; [Actions run `35840657909`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35840657909) passed Windows/Ubuntu Python and both curator frontend jobs. The probe/path delivery gate is `DONE`; the image-quality, three-extra and service HTTP gates remain open under Sprint 5 `TESTING`.

At handoff: Sprint 1 Foundation, Sprint 2 Qwen Vision Audit, Sprint 3 SAM 3 Segmentation and the bounded Sprint 4 editor/correction release are delivered. Sprint 5 and Sprint 6 remain `TESTING`. R1 production-reachability source integration resumed on 2026-09-23 and remains in `TESTING`; its unchanged 85% branch-aware coverage and Windows/Ubuntu CI gates passed. Named local/external editor bindings now work in CPU contract tests, but the approved SDXL -> private FLUX -> Gemini evaluation chain is not yet reachable. No previous quality limitation has been promoted or hidden.

| Milestone | Current status | Evidence required from implementation |
|---|---|---|
| M0: Clarification, inspection and environment | done | Repository/research/plan plus isolated Python 3.12 `.venv`, project-local cache/temp/wheelhouse and verified foundation dependency lock. |
| M1: Contracts/configuration/scheduler | done | Real typed contracts, safe parsers, reference/capability gates, artifact ownership, path/secret/resource controls, service API/state/queue and 145-pass CPU suite at 87.83% coverage. |
| M2: Qwen local | done | Local/external client, AuditPlan, manifests/bootstrap, Windows/Linux runtime paths, lifecycle, CPU/static suite, independent QA, Windows/RTX 5070 live gates and Git delivery are complete. Extended planner quality failed and CI/Linux live evidence remain explicit external gaps. |
| M3: SAM 3 Transformers | done | Contracts/runtime/services/concurrency/transient lifecycle, documentation, independent review, Windows live gates, Git delivery and Windows/Ubuntu CPU CI are complete. |
| M4: Gemini and local editing | done_with_external_limit | Both real adapters are implemented; SDXL live passes while Gemini's two logical calls failed without candidates and did not capture provider status or SDK-internal retry attempts. |
| M5: End-to-end multi-domain flow | done_with_quality_limit | Production composition/API and CPU edit path pass; real C01-C14 planner flow truthfully stops at no-op/review because no edit plan passed the semantic gate. |
| M6: Acceptance and delivery | done | Local acceptance, independent review, manifest/staging audit, Git delivery and explicitly enforced Windows/Ubuntu CI pass. |
| M7: Sprint 5 planner/editor recovery | testing | Core implementation, local-first paths and bounded live evidence exist. The FLUX GGUF key-map defect is fixed, private native-mask/microbatch and independent service-request qualification pass, and typed multi-format package preflight is CPU-verified; one reviewed end-to-end edit remains active. |
| M8: Sprint 5 configuration audit | done | Runtime choices are traced through validated schema, explicit profiles and non-default override/failure tests. Queue wait, startup, provider work, retry/fallback suppression and cleanup now share the configured admitted deadline. Any new unclassified runtime literal reopens this gate. |
| M9: Managed resource envelope and external OpenAI protocols | done_with_external_limit | S5-13/S5-14 are implemented, configuration-audited and CPU-reviewed. Option A fails below configured minima; external protocol adapters are bounded and concurrent. Physical probes and live remote providers remain `not_run`. |
| M10: Independent adversarial QA | done_with_external_limit | S5-15 systematically explored every changed contract/state surface beyond developer examples. All reproduced P0-P2 findings were repaired; live provider/hardware/performance/quality claims remain separate. |
| M11: Sprint 6 knowledge platform | testing | Versioned knowledge/store/API, rights/provenance, managed/external embedding core, hybrid retrieval, frozen bundles, curator SPA and correction bindings pass CPU/contract checks. Exact managed Qwen3-Embedding acquisition and bounded Windows/RTX 5070 live schema-v3 qualification pass; the active reviewed corpus, quality benchmark, live external embedding and real cross-stack gates remain release blockers. |
| M12: R1 production reachability remediation | testing | Deterministic Windows/Ubuntu Python/frontend CI is green at `988533e` (run `35803745999`), but production composition still rejects every non-SDXL candidate route. Three-route C06 reachability, configuration audit and real-image qualification remain open. |
| M13: Qwen-Image-2.1 and pixel-exact extension | planning | User selected Q4_K_M and a managed WeeLLM microservice with external SGLang/vLLM-compatible boundaries. N016 and the combined plan define artifact, license, reference, concurrency, lifecycle, real-image and pixel-exact gates. Execution was authorized 2026-09-23; R1 baseline closes first. |

## 2026-09-23 implementation resume

- The user authorized the PM and agents to continue the combined plan and specifically requested real end-to-end pipeline testing under `AGENTS.md`.
- R1 resumes from the shared dirty worktree. `tasks/R1_RESUME_RUNTIME_TASK.md` assigns the hard Python/coverage/configuration closure to GPT-6 Sol; `tasks/R1_RESUME_FRONTEND_TASK.md` assigns bounded project-local Playwright/frontend closure to GPT-6 Luna. PM reviews integration and prepares real-image E2E evidence after the deterministic gates pass.
- The existing project `.venv` was checked before tests: its Python prefix is this repository, base prefix is the system Python, user site is disabled, and pip resolves inside `.venv`. No model/provider or heavy GPU work has run in this resume checkpoint.
- A read-only NVIDIA probe reported the RTX 5070 Laptop GPU with 8,151 MiB total and 0 MiB used when the PM inspected the resumed worktree; this is an idle observation, not live inference or a post-test teardown certificate.
- The PM reconciled contradictory stale pause wording in the current snapshot/plan, documented the transparent `deterministic_composite` exception in synchronized rules, and prepared separate queued Qwen-Image-2.1 and pixel-exact pre-edit briefs. Neither task has begun runtime edits, acquisition or live inference.
- Aggregate R1 branch coverage remains materially below the 85% gate after initial focused correction tests. A separate medium GPT-6 Luna assignment owns only knowledge-path branch tests; GPT-6 Sol retains correction/reference tests and the final aggregate audit to avoid overlapping edits.
- The PM corrected the active Sprint 6 corpus plan from the superseded 300-800-record uniform/Hanoi proposal to the user-approved 400-record pilot covering police/army/navy uniforms, Hanoi and other landmarks, and varied foods. No corpus item is represented as downloaded, reviewed or active by this documentation change.
- The user authorized task-specific reasoning-effort selection. Synchronized rules, the plan, snapshot and task template now require an explicit effort and rationale on new delegated assignments; already-running agents without an override keep their actual execution settings unclaimed.
- Frontend R1 local gate passed typecheck, ESLint, 40 Vitest tests, production build and all five Playwright workflows with an explicit project-local Chromium executable. The stock Playwright Node installer downloaded official browser archives into `frontend/.tmp` but stalled during Windows extraction; the agent verified and manually extracted build 1161 into `frontend/.cache`, then used `PLAYWRIGHT_EXECUTABLE_PATH` for the five passing workflows. Default Playwright startup without that override remains setup-incomplete. This is mocked-route UI evidence, not live Python/API/image-model E2E, and no frontend tracked file changed in this closure.
- PM follow-up closed the executable override containment finding: `frontend/playwright.config.ts` now resolves the browser path and requires a regular file under the project-local browser cache. Two automated override/failure cases raise the frontend unit suite to 42 pass; typecheck, ESLint, build and five Playwright workflows pass after the edit. The default installer limitation remains separately open, and `frontend/README.md` documents the bounded local override.
- GPT-6 Sol's isolated aggregate Python run used `.tmp/coverage-r1-python-20260923` and reported 2,004 passed, 12 skipped, one knowledge-owned timeout-test failure and 84.03% branch coverage. The unchanged 85% gate is not met. The failing test observed an `embedding_timeout` but raced while waiting for a transport-cancellation event; knowledge QA is investigating with deterministic synchronization. The aggregate is not a pass.
- Independent R1 high-risk review is assigned read-only to a second GPT-6 Sol with `high` effort while the implementation owner closes the aggregate gate. This review is scoped to production authorization, state, concurrency, rights and configuration surfaces; its findings are not yet evidence of pass or failure.
- Fresh isolated aggregate Python run now has 2,044 passed, 12 platform skips and no functional failure, but only 84.24% branch-aware coverage against the unchanged 85% gate. Independent QA and the owner confirmed a P1 dispatcher handoff race: a quick plan review or candidate rejection can enqueue the next stage while the prior same-job task still occupies `_tasks`, causing `_start_locked` to close the next coroutine and leave the durable job ownerless until restart. The owner is amending Configuration impact and adding deterministic regressions before a fix. R1 remains `TESTING`.
- Independent QA also identified a P2 event-loop blocking path in knowledge index projection/finalization. A separate GPT-6 Sol/high task owns a bounded off-loop and lifecycle fix so it does not collide with the correction-dispatch owner. The claim is source-backed but its remedy and tests are pending.
- The read-only reviewer completed its independent R1 pass: the pre-fix P1 dispatcher race had a deterministic reproducer, and the owner has since installed pending-successor logic that still needs regression/aggregate evidence. No other confirmed P0-P2 was found in the reviewed actor/ETag/idempotency, authorization, rights, routing and stable-artifact-read surfaces. The same GPT-6 Sol/high agent then received a separate, configuration-gated implementation task for the knowledge P2; PM will independently review that fix.
- The correction owner has now added deterministic Event-held regressions for fast plan review and candidate rejection, duplicate stale-ETag review, one-owner capacity, and cancel/shutdown while a successor is pending. Focused correction/API tests pass 119 with one expected Windows symlink skip, plus Ruff, Flake8 and strict mypy. The owner is checking the new finalizer's synchronous store read and has not yet produced a fresh aggregate after this fix.
- A read-only profile/source check confirmed that `configs/dev.yaml` now sets knowledge index/retrieval/bundle feature flags true and `knowledge_server` composes `ConcreteKnowledgeProductionService`; a CPU test exercises build/activate/retrieve/bundle against a test embedding backend. README and the knowledge guide were corrected from their stale store-only claim. This is real wiring, not a reviewed corpus, live external embedding or retrieval-quality pass.
- The correction owner completed its scoped handoff: 149 focused tests pass with one expected Windows link-permission skip; its automatic-state and dispatcher-race fixes have row-by-row configuration evidence. PM mechanically Ruff-formatted eight non-overlapping files outside that owner's scope and verified focused Ruff/Flake8 success. A fresh aggregate and full static gate still wait for the knowledge P2 handoff.
- The first fully integrated post-P1/P2 Windows CPU run now passes 2,060 tests with 12 expected skips and one upstream warning; branch-aware coverage is 84.35%, so both pytest-cov and the separate coverage gate fail against 85%. Full Ruff check/format, Flake8, strict mypy (105 source files), compileall and `pip check` pass. An independent GPT-6 Luna/medium test-only assignment targets meaningful configuration validation/override branches; the threshold and omit rules remain unchanged.
- The next integrated Windows CPU run passes 2,075 tests with 13 expected platform skips but only 84.41% branch-aware coverage. GPT-6 Luna/medium configuration QA added 12 meaningful override/failure cases; PM added bounded artifact race/path and resource-probe validation tests; separate GPT-6 Luna/medium model-artifact and GPT-6 Sol/high correction-API edge QA are being integrated. No threshold, omit or coverage-source change was made. Sprint 5/Sprint 6 quality gates remain separate.
- The latest integrated run passes 2,098 tests, 13 platform skips and one upstream warning. The conventional coverage display and pytest exit report `85%`/pass, but the unrounded branch-aware total is only 84.555666%; PM keeps the literal >=85.0% gate open. Further independent durable-store and editor-report negative QA is in progress. No coverage omit/source/threshold rule was weakened.
- The stabilized Windows closure aggregate passes 2,181 tests with 13 platform skips and one upstream warning. Exact branch-aware coverage is 85.057862%; a separate `coverage report --fail-under=85` exits zero with report precision 2. An OS-selected port near 65535 exposed a test-only Qwen replica boundary failure; the test now explicitly uses valid boundary port 65532, retains its overflow case and passes focused. See `tests/R1_TEST_REPORT.md`. CI and real-image/corpus gates remain distinct.
- First post-push Actions run `35802237758` is red despite both frontend jobs passing. Windows Python failed two symlink-error wording assertions and one 0.015-second floating-point cutoff boundary; Ubuntu Python failed the same symlink assertions, one staging path-vs-content error wording assertion and one external close-timeout event race. PM verified the symlink and staging paths fail closed and tightened accepted errors without broadening success; the Qwen test now has a 1-microsecond numeric tolerance and passed 20 focused repetitions. GPT-6 Sol/high owns the hard close-timeout causal test repair. Both Python jobs met the 85% coverage gate, but CI functional acceptance remains open.
- GPT-6 Sol/high confirmed the close-timeout test released transport at client close-task creation, before the 10 ms deadline. The test now waits for a timeout-drain event that verifies cancellation and pending physical ownership before release; 21 focused Windows repetitions pass. No runtime code or operational timeout changed. PM-reviewed symlink/staging and Qwen timing test fixes are focused-green; a complete Windows rerun and second Windows/Ubuntu CI matrix remain open.
- The post-hotfix full Windows local rerun passed 2,181 tests with 13 expected skips and exact 85.057862% branch-aware coverage; the separate threshold report exited zero. Full Ruff/format, Flake8, strict source mypy, compileall and pip check also pass. The combined test-only hotfix awaits commit/push and a second Windows/Ubuntu Actions matrix; prior red CI is not relabelled green.
- Hotfix commit `0840443` was pushed. Actions run `35803231828` passed both frontend jobs and Windows Python (2,193 passed, one skip, 85.05%). Ubuntu Python passed 2,188 tests/five skips and 85.07% coverage but failed one test-only post-rejection cleanup assumption: the tampered staging file was already removed on Linux, so a later test read raised `FileNotFoundError`. PM now verifies tampering at injection and the absence of a final artifact, then conditionally cleans any retained test-owned temporary. Focused test/lint pass; third CI run remains required.
- Commit `988533e` was pushed, and Actions run `35803745999` passed all four Windows/Ubuntu Python/Node 24 jobs. Ubuntu Python: 2,189 passed/five skips/85.07%; Windows Python: 2,193 passed/one skip/85.07%. This closes deterministic CI only. PM then found a release-blocking route gap: `correction_production_from_settings` rejects non-SDXL candidates and `_load_route_capabilities` is SDXL-only, despite the approved SDXL -> FLUX -> evaluation-only Gemini C06 order. GPT-6 Sol/high is conducting a read-only route-reachability audit before any runtime edit; R1 and Sprint 5 remain `TESTING`.
- GPT-6 Sol/high completed the read-only [route audit](R1_ROUTE_REACHABILITY_AUDIT_TASK.md). It confirmed the single `editor.local` binding, SDXL-only managed capability loading, independent cloud-protocol rejection, no Gemini executor/ledger in the durable route, unsafe candidate advancement cases and missing soft-guide support-mask diagnostics. These are source-backed defects, not test or quality passes. The detailed plan now splits non-overlapping [named local route](R1_LOCAL_EDITOR_ROUTES_TASK.md) and [candidate progression/evidence](R1_CANDIDATE_PROGRESS_TASK.md) runtime tasks; both are assigned to GPT-6 Sol/high with pre-edit Configuration impact. The local owner found that FLUX private qualification lacks a normal durable service capability and will not disguise it as production capability. No new model, GPU or cloud call was made at this checkpoint.
- The [candidate-progression slice](R1_CANDIDATE_PROGRESS_TASK.md) is implemented and handed off: exact authorization before supports in both modes; immutable zero-call unsupported skip; ambiguous/provider/budget/rights/canvas/cleanup stops; visual failure requires human rejection; typed raw provenance remains in the final report. GPT-6 Sol/high passed 47 focused tests, Ruff and strict mypy; PM independently reran the same 47 tests. A crash between separate artifact/candidate writes can leave an orphan report, but recovery pauses and prevents replay; this is recorded as a remaining durability limitation. Broader integration and cross-platform CI are not yet run on this diff.
- The [named local/external route slice](R1_LOCAL_EDITOR_ROUTES_TASK.md) is implemented and handed off with exact per-route settings, endpoint/evidence/identity binding and `editor-serve --service-id` selection. It deliberately rejects private FLUX until a separate evaluation-only service is qualified. GPT-6 Sol/high passed 210 focused CPU tests. PM's fresh integrated Windows run passed 2,207 tests/13 platform skips/85.06% branch coverage, plus Ruff, format, Flake8, strict mypy, compileall and pip check. The configured SDXL capability report is stale: adding `max_prompt_characters` after its original qualification changed the config hash; no hash check was relaxed. An independent GPT-6 Sol/high [read-only QA](R1_ROUTE_INTEGRATION_QA_TASK.md) is active before commit/CI. C06 remains unreachable and no new live model/cloud call occurred.
- Independent GPT-6 Sol/high [integration QA](R1_ROUTE_INTEGRATION_QA_TASK.md) found no new P0/P1 in the inspected slices but reproduced two P2 configuration defects: duplicate nested managed service IDs and endpoint spelling aliases. PM applied a [configuration-gated bounded fix](R1_PM_CONFIG_P2_TASK.md): full-profile validation now rejects duplicate service IDs and compares normalized route endpoints. The final post-fix Windows suite passed 2,210 tests/13 expected skips/85.07% branch coverage; Ruff/format, Flake8, strict mypy, compileall, pip check and diff check pass. Git delivery and fresh Windows/Ubuntu CI remain; these fixes do not make private FLUX/Gemini or C06 live quality complete.
- Commit `f5082d3` was pushed. Actions run `35807603069` passed Ubuntu Python and both frontend jobs but failed one older Windows API deadline test despite the expected HTTP 408 and 85.07% coverage. The test had assumed an importer started even when the deadline expired first; source inspection also found task creation occurred before expiry check. PM's [configuration-gated deadline fix](R1_REQUEST_DEADLINE_RACE_TASK.md) closes unstarted coroutines before scheduling and tests both no-start and started-and-drained semantics without changing timeout values. The final Windows full suite passes 2,210 tests/13 expected skips/85.07% coverage, plus all static gates; new cross-platform CI remains. Private FLUX and Gemini agents completed read-only design and no model/cloud work while the deterministic baseline is red.
- The [Sprint 6 corpus source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) was prepared as a separate GPT-6 Luna/medium read-only task. It does not bulk download, import or activate records, and the 400-record acceptance gate remains open.
- Hotfix commit `14b4532` was pushed. [Actions run `35808703939`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35808703939) passed all four jobs: Windows Python 2,222 passes/one skip/85.08% coverage, Ubuntu Python 2,218 passes/five skips/85.06%, and both Node 24 curator jobs green. This closes the current deterministic cross-platform baseline, not C06 real-image or private FLUX/Gemini qualification. GPT-6 Sol/high has resumed the [private FLUX evaluation-only service](R1_PRIVATE_FLUX_EVAL_TASK.md) for CPU implementation under its Configuration impact; no new GPU/model/paid call is authorized in that slice before PM review. GPT-6 Luna/medium has begun the [Sprint 6 corpus source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) as a separate read-only task; no record activation is implied.
- The [private FLUX evaluation service](R1_PRIVATE_FLUX_EVAL_TASK.md) now has a separate default-deny named route policy, dual-`private_gpu_live` loader, route-bound evaluation capability, private managed factory and evaluation-only service discovery. A reviewable local SDXL/FLUX example exists and CPU contract tests cover two synthetic callers, raw provenance, deadline cancellation, restart, cleanup and automatic-review rejection. The final Windows CPU coverage run passed 2,219 tests/13 expected skips at exact **85.1005000961723%** branch-aware coverage; the separate 85% coverage report exited zero. One upstream Starlette/AnyIO deprecation warning was observed. Ruff/format, Flake8, strict source mypy, compileall, `pip check` and diff validation pass. The edited service invalidates its historical independent report hash, so actual service startup and durable composition remain blocked until fresh private live reports; the new ASGI path also needs a separate two-HTTP-caller live gate. No model/GPU/cloud/secret was accessed in this CPU slice; Sprint 5/C06 remain `TESTING`.
- GPT-6 Luna/medium completed the read-only [Sprint 6 corpus source/rights inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md). The configured local knowledge database is absent and the present corpus is **zero** records, not 400. Official-source candidates span police, army/navy, landmarks beyond Hanoi and varied foods, but no asset was downloaded, imported or activated. Before setting a 400-item acceptance breakdown, the PM asked whether the count means curator-facing catalog items or all typed graph nodes; that product decision remains open. Per-asset rights and currentness review remain mandatory.
- GPT-6 Sol/high completed the CPU implementation of the [private FLUX evaluation route](R1_PRIVATE_FLUX_EVAL_TASK.md): 2,219 Windows tests passed with 13 expected skips, exact branch coverage 85.1005000961723%, separate coverage gate and static checks green. This is synthetic/contract evidence only. Historical two-caller evidence is stale and fail-closed; fresh GPU reports and a separate two-HTTP-caller gate are still required. An independent GPT-6 Sol/high [QA task](R1_PRIVATE_FLUX_INDEPENDENT_QA_TASK.md) is active and read-only. A separate GPT-6 Sol/high [Gemini route task](R1_GEMINI_ROUTE_TASK.md) has started under its pre-edit configuration impact; it is forbidden to spend the remaining paid call in CPU implementation. No commit/push or live model/provider run occurred for these new slices yet.
- Independent GPT-6 Sol/high [private FLUX QA](R1_PRIVATE_FLUX_INDEPENDENT_QA_TASK.md) reran nine focused CPU tests and found one P2 correction-admission gap: after fresh native-mask/in-process reports, durable correction could use the new HTTP endpoint before its two-HTTP-caller qualification. This is not a claim that the earlier reports were intended to certify HTTP. PM prepared a separate [HTTP-evidence and correction-only gate brief](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md), queued behind Gemini shared-file edits; service startup must remain possible for qualification. The finding blocks C06 private-FLUX execution and any R1 completion claim.
- The Gemini route owner confirmed an exact three-route profile can be validated inertly but cannot honestly compose with stale SDXL/FLUX reports. CPU tests will use test-owned evidence/doubles; the checked-in profile remains fail-closed. PM queued [independent Gemini cloud/ledger QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) after that owner's handoff, with no real paid call.
- The former private FLUX owner has a non-overlapping read-only follow-up to refine the [HTTP-gate brief](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md) against actual client/server/CLI APIs while Gemini owns the shared runtime files. No HTTP-gate runtime edit or live qualification has started.
- The user confirmed on 2026-09-23 that the 400-record Sprint 6 target means **400 curator-facing catalog reference items**, not a sum of supporting typed graph nodes. The PM/team will collect source-bound candidates from the internet; the user need not crawl. Source facts and per-asset rights remain separately reviewed, and all collected candidates stay `draft/needs_review` until curator approval. No count, category quota or active corpus has been fabricated from this decision.
- GPT-6 Luna/medium has started a bounded [40-60-item acquisition pilot](S6_CATALOG_ACQUISITION_PILOT_TASK.md) using primary official sources and exact citation/rights/currentness metadata. It will write ignored local draft candidates and a tracked indexed research note; no page/image asset download, import, activation, embedding call or runtime edit is authorized in this pilot. PM will review its output before scaling to 400.
- The GPT-6 Sol/high [Gemini route](R1_GEMINI_ROUTE_TASK.md) CPU slice is handed off: 218 focused tests, Ruff/format, touched Flake8, strict mypy across 107 source files and diff check pass. The route is evaluation-only, revalidates destination rights before ledger/transport, uses a durable job/route/ordinal logical ID and thread-safe bounded capacity; ledger settlement failure no longer returns a candidate. Its three-route profile remains fail-closed with stale SDXL/FLUX evidence. No paid call, secret or GPU use. Independent GPT-6 Sol/high [Gemini QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) is active. The former FLUX owner has begun the separate [HTTP qualification/correction gate](R1_PRIVATE_FLUX_HTTP_GATE_TASK.md) runtime slice after the Gemini shared-file handoff; no live GPU authorization was added.
- Independent GPT-6 Sol/high [Gemini QA](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) completed with three blockers: P1 rights can expire during ledger/SDK setup before image dispatch; P2 a concurrency report can be swapped between verified and parsed reads; P2 both SDK close methods can fail while the adapter returns a clean completed result. QA used test-owned delayed/failing clients, not a paid call; 53 focused tests passed after a transient FLUX-profile integration mismatch was corrected. The original Gemini owner has started the [scoped QA fix](R1_GEMINI_QA_FIX_TASK.md), avoiding FLUX-owned shared lines until handoff. The remaining paid call is not authorized to run while these defects are open.
- The user required Qwen-Image-2.1 to pass an actual full correction workflow, analogous to the SDXL/FLUX/Gemini evaluation flows. The [Qwen task](QWEN21_EDITOR_TASK.md) and implementation plan now make original prompt/generated image, Qwen-first planning, references/rights, SAM support, durable authorization, real Qwen service, raw output, automated verification, human naturalness, concurrency/edge cases and teardown an explicit acceptance gate. Detached service smoke or HTTP 200 is insufficient. No Qwen-Image-2.1 artifact or runtime work started by this documentation change.
- The GPT-6 Luna/medium [catalog pilot](S6_CATALOG_ACQUISITION_PILOT_TASK.md) produced 53 parseable draft rows with unique IDs: 10 uniform, 33 place/landmark and 10 food/foodway, with one place marked high duplicate risk. All remain `draft/needs_review`, with no downloaded source asset or active/imported corpus record. The manifest is ignored under `data/knowledge/candidates/`; indexed note N017 explains source/right limitations. The `knowledge-v1` importer requires a local source asset, so lawful capture and rights/currentness review are the next gates before importing or scaling to 400.
- PM independently parsed all 53 pilot JSONL rows with PowerShell: 53 unique `candidate_id` values, zero non-draft/non-review rows, zero downloaded assets and zero cloud-transfer permissions beyond `denied_pending_review`. This validates manifest shape/count and fail-closed flags only, not the individual source facts, current legal applicability, import readiness or human approval.
- A different GPT-6 Luna/medium agent has begun [independent source QA](S6_CATALOG_PILOT_INDEPENDENT_QA_TASK.md): a stratified primary-page/selector sample, all-row duplicate/rights scan and historical-currentness check. No draft row is promoted or imported from this assignment; PM will hold scale-up if the sample reveals material errors.
- Independent [Sprint 6 pilot QA](S6_CATALOG_PILOT_INDEPENDENT_QA_TASK.md) checked 20/53 primary-source rows (all ten uniform rows) plus every identity/rights flag. Four police-uniform selectors cited the delegation clause rather than Article 6's opening category enumeration; the flagged Turtle/islet lacked a distinct official catalog identity. PM directly corrected the four ignored draft selectors and retained the islet row as `excluded_candidate` pending curator identity, leaving **52 provisional catalog items plus one excluded research row**. A fresh PowerShell parse found 53 unique IDs, 52 countable candidates, one excluded, zero non-draft and zero cloud permissions. The remaining rows, legal currentness and rights still need review before scaling/import.
- The independent GPT-6 Luna/medium QA agent completed the [remaining 33-row primary-source pass](S6_CATALOG_REMAINING_SOURCE_QA_TASK.md), covering all previously unsampled rows. PM corrected two adjacent Article 6(3) references and the immediate parent/selectors of Tháp Rùa and Cầu Thê Húc in the ignored draft manifest, then reparsed all 53 rows: 53 unique IDs, 52 provisional catalog items, one excluded, all draft and no cloud permission. Six Thăng Long relics are documented for a local 20-ha site, but exact membership in UNESCO's 18.395-ha property remains unverified; current geography, source-asset rights and curator approval still block scale-up/import/activation.
- The FLUX HTTP-gate owner's first aggregate Windows CPU run passed 2,244 tests with 13 expected skips and one upstream warning, but exact branch-aware coverage was **84.37017272854936%**, below the unchanged 85% gate. The separate coverage report correctly exited nonzero. The owner is adding real CPU-injected runner failure/transport/teardown branch tests; no live report/model/GPU call was created. This slice is not accepted yet.
- At the next suitable Sol/high slot, a bounded [Qwen-Image-2.1 source/package preflight](QWEN21_PREFLIGHT_TASK.md) began read-only in parallel with R1 fixes. It will reverify upstream API/artifact/license facts and the full-flow test plan without model/dependency acquisition or shared runtime edits. This is not Qwen runtime implementation or live qualification.
- The read-only [Qwen-Image-2.1 preflight](QWEN21_PREFLIGHT_TASK.md) is complete. Public pinned file sizes/checksums for the selected three components matched prior metadata, totaling 14,630,866,032 bytes; none was downloaded. Installed Diffusers 0.40.0 lacks the Qwen-Image-2.1 classes, installed WeeLLM is an older revision, the selected ComfyUI encoder/VAE closure is unproven, and the managed editor wire currently omits reference bytes. Diffusers prompt-list batching shares a condition-image set, so it cannot by itself certify simultaneous requests with distinct references. N016 and its index row were updated with source-backed implementation deltas and the full-flow matrix; runtime/live work remains not_started.
- To shorten the R1-to-Qwen critical path without editing shared code during the FLUX HTTP closeout, GPT-6 Luna/medium began a bounded [ordered reference-byte wire design](QWEN21_WIRE_DESIGN_TASK.md). It inspects the actual managed multipart/client/restoration path and returns a versioned contract/configuration/test proposal only. Qwen model acquisition, installation, runtime edits and live/full-flow claims remain not_started.
- The [ordered reference-byte wire design](QWEN21_WIRE_DESIGN_TASK.md) completed read-only. It confirmed that `EditRequest` has ordered references, while the managed client/parser/restoration path currently rejects or omits their bytes; the proposed transport-v2 shape and mask optionality are not yet approved runtime facts. The user clarified that `n` is chosen per request under configurable service limits and all diffusion services, including external APIs, must have genuine rather than fake reference capability. The plan now requires exact byte propagation plus real-image one-reference-at-a-time dependence evidence for every advertised `n`; no service may accept and ignore references. The PM asked whether every existing backend must add multi-reference support or may explicitly return unsupported when unqualified; that product choice remains open, so dependent adapter semantics are not being implemented yet.
- The user requested per-model and per-runtime reference ceilings plus configurable `strict` versus `warning` behavior. GPT-6 Luna/medium began [primary-source limit research](EDITOR_REFERENCE_LIMIT_RESEARCH_TASK.md). The user confirmed: above a proven hard maximum always returns `unsupported`; above a lower configurable soft limit, `strict` returns `unsupported` while `warning` warns and still sends all `n` images unchanged, provided every hard byte/pixel/rights bound passes. No overflow runtime semantics have been changed yet.
- Independent GPT-6 Sol/high [FLUX HTTP QA](R1_PRIVATE_FLUX_HTTP_INDEPENDENT_QA_TASK.md) found three CPU/source release blockers despite the owner's 2,269-pass/85.08191740481922% Windows handoff: Windows Job assignment failure can leave an unassigned server process alive; Linux compute worker launches in a new session and escapes server-process-group RSS/teardown accounting; readiness service-info buffers its body before the 4 MiB check. [Scoped remediation](R1_PRIVATE_FLUX_HTTP_QA_FIX_TASK.md) is active with the original owner. No FLUX GPU/live qualification or C06 rerun is authorized until fixes and re-review pass.
- The [HTTP QA fix](R1_PRIVATE_FLUX_HTTP_QA_FIX_TASK.md) and independent [recheck](R1_PRIVATE_FLUX_HTTP_INDEPENDENT_QA_TASK.md) closed the Windows unassigned-child and readiness bounded-read defects at CPU/source level. Linux HTTP live qualification now fails closed before GPU/model setup because procfs polling cannot prove complete cross-session ownership; its dummy child test awaits Ubuntu CI. PM fixed a planner test-only event-order race and three unrelated formatting lines, then ran a fresh Windows suite: **2,274 pass, 16 expected skips, 85.059775% branch coverage**, separate coverage exit zero; full Ruff/format, Flake8, strict mypy (108 files), compileall, pip check, rule synchronization and diff check pass. Independent QA recheck found no new P0-P2. New slice remains uncommitted/unpushed; Ubuntu CI and all real GPU/image gates remain open.
- GPT-6 Luna/medium completed [primary-source per-model reference-limit research](EDITOR_REFERENCE_LIMIT_RESEARCH_TASK.md). It separates official model/provider numbers from current adapter behavior and live-tested counts: no route has live-tested nonzero references; managed SDXL/FLUX use zero extra refs, Qwen is not implemented, Gemini has four configured extra refs without live reference qualification, and external API maxima depend on exact runtime. The PM requested the user's scope choice on adding genuine SDXL/FLUX multi-reference conditioning now versus keeping those routes explicitly unsupported for `n>0` while prioritizing Qwen/Gemini/external. No adapter count was changed.
- The user chose native SDXL inpainting to remain `unsupported` for `n>0` and asked for an exact FLUX.2 Klein check. GPT-6 Luna/medium [pinned-source audit](FLUX2_KLEIN_MULTIREF_SOURCE_AUDIT_TASK.md) found installed Diffusers 0.40.0 `Flux2KleinInpaintPipeline` accepts `image_reference` alongside source and native mask, and pinned WeeLLM forwards recognized parameters; however the project `flux2_editor.py` currently rejects/omits references and no Q4_K_M reference-bearing run exists. BFL documents up to four Klein images but source-inclusive semantics and this runtime's hard maximum remain unqualified. The plan places genuine FLUX adapter/wire/config work before fresh FLUX live reports to avoid invalidating them twice; SDXL remains honest zero-reference support.
- The Gemini owner completed the [three QA fixes](R1_GEMINI_QA_FIX_TASK.md): final pre-dispatch cloud rights/expiry check, configured concurrency-report digest binding and fail-closed SDK async/sync cleanup. Focused CPU 234 tests, Gemini-source Ruff/format/Flake8/mypy and diff check passed; full-source mypy is temporarily red while FLUX HTTP files remain in progress. Independent QA is rechecking the fixes. No paid call, secret or GPU use.
- Independent GPT-6 Sol/high [Gemini QA recheck](R1_GEMINI_ROUTE_INDEPENDENT_QA_TASK.md) closed all three findings at CPU/source level. It reran 59 focused tests and an additional sync-close-failure fake; final pre-send rights deny caused zero dummy sends while retaining the charged attempt, A-to-B report swap failed hash binding, and either SDK close failure yielded `failed` with raw/provenance retained. No new confirmed P0-P2 in those paths; integrated Windows/Ubuntu CI, stale local editor evidence and real C06 quality still gate completion.

## 2026-09-23 agent assignment policy update

- The PM reread the active R1, Sprint 5/Sprint 6 and Qwen-Image-2.1/`pixel_exact` plans. R1 has resumed in `TESTING`, Sprint 5 and Sprint 6 remain `TESTING`, and the new work is queued in `PLANNING` behind R1 closure.
- Future delegated easy/medium tasks use GPT-6 Luna; hard tasks use GPT-6 Sol. GPT-6 Astra is reserved for a specific task after Sol has attempted it and documented a concrete blocker or failed approach. Historical GPT-5.6 assignments and replay evidence remain unchanged.
- New task briefs record difficulty and chosen model alongside Configuration impact. The PM continues to handle small, bounded work directly. The model-policy documentation update itself made no runtime change or provider call; the subsequent explicit resume began R1 closure with Sol and Luna assignments.

## 2026-09-21 paused Qwen-Image-2.1 planning addition

- The user approved Qwen-Image-2.1 Q4_K_M as an additional real editor candidate for pipeline validation and selected a managed WeeLLM microservice on the development machine, while retaining separately qualified SGLang Diffusion and vLLM-Omni external deployments.
- Official model evidence supports ten total input images, not fifteen. Because correction always includes one source, the planned route allows at most nine additional references and applies any lower runtime/evidence or byte/pixel limit.
- The exact planned package is official base revision `b3179ad355be050328e483a9dfdd9e60cd62adfa`, community component revision `9413f0d899d055df39504a93561ca4671d11e3b6`, Q4_K_M transformer, int8 Qwen3-VL text encoder and BF16 VAE, with WeeLLM pinned initially to `d833211e8f307282db2147dc2c9a92bf4363bf5b`.
- The Qwen Research License and missing WeeLLM license text keep this route private non-commercial evaluation only. It may provide additional orchestration/quality evidence but cannot close a production-eligibility gate under current rights.
- The previously approved `pixel_exact` work is now combined with this future workstream: explicit `native_only` and provenance-visible `deterministic_composite`, RGBA8/PNG canonical evidence and zero decoded-pixel mismatch outside the approved support mask.
- Planning documentation only was changed. No model/dependency was downloaded or installed, no service/process was started, no secret/provider/GPU was used and R1 remains paused. Wait for the explicit `start` command.

## 2026-09-20 user-requested pause checkpoint

- The user requested an immediate stop because usage was nearly exhausted. All agents were stopped; no implementation, test, model service or download remains intentionally active. Nothing from this R1 batch has been committed or pushed.
- The exact project-local `Qwen/Qwen3-Embedding-0.6B` revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` is downloaded and verified. Fresh Windows/RTX 5070 qualification v9 is current and independently checked: two callers formed one two-request microbatch, all four semantic pairs passed, CUDA peak allocated/reserved was 1,255,118,848/1,285,554,176 bytes and both returned to zero, process RSS passed the configured release gate, worker count is zero and service close passed. Evidence SHA-256 is `bff85f3251f41497fd9ccfd24af7ba26da3e9816c52c81f26f782d8480654c8e`; implementation SHA-256 is `95d01a77fc887fff88e90ae15ed53f753c35b1a5198b6dd79489391f5f9c97a4`.
- Independent QA found and the owners repaired same-parent file-substitution races in knowledge JSON publication, correction artifacts and embedding qualification evidence. Knowledge/correction SQLite identity and rollback protections, cancellation-safe cleanup and provider lifecycle fixes are integrated with focused tests.
- The latest aggregate Python run completed `1,966 passed, 12 skipped` with one upstream Starlette/AnyIO warning, but the enforced branch-coverage gate failed at 83.44% versus 85%. This is the current release blocker; the threshold and omit rules must not be weakened.
- Partial coverage remediation changed only `tests/unit/test_correction_production.py`: six CPU tests raised `correction_production.py` from 62% to 82%, and its final focused run passed 11 tests. This partial test file still needs Ruff format/check before the next aggregate run. The knowledge coverage agent was interrupted before a reliable incremental handoff, so inspect its test-only diff before retaining any partial work.
- Repository source Ruff formatting was applied to `cli.py`, `correction_jobs_api.py`, `correction_production.py`, `correction_runtime.py`, `knowledge_api.py` and `reviewed_authorizations.py` after QA reported formatting failures. Static/type/aggregate tests have not been rerun after that formatting and the partial coverage tests.
- Frontend typecheck, ESLint, 40 Vitest tests and production build passed. E2E did not start because project-local Playwright Chromium was absent. `frontend/scripts/pnpm-local.mjs` now supplies pnpm store paths through environment configuration instead of unsupported `pnpm run` options. Chromium acquisition was interrupted at the user's stop request; rerun the project-local install and all five Playwright tests rather than assuming the partial cache is usable.
- `tasks/R1_CONFIGURATION_AUDIT.md` still contains pending rows. On resume, reconcile them with the completed detailed audits while preserving the real limitation that no qualified three-route SDXL -> FLUX -> Gemini production profile/order exists.
- Resume sequence: inspect partial test diffs; format/lint them; add meaningful CPU branch tests until full coverage is at least 85%; run full pytest/coverage, Ruff, Flake8, strict mypy, compileall, `pip check`, rule synchronization and `git diff --check`; reinstall/verify project-local Playwright Chromium and rerun E2E; reconcile R1 audit/status; verify Qwen v9 currentness without rerunning it unless its hashed source changes; then review/stage/commit/push and observe Windows/Ubuntu Actions.

## 2026-09-20 R1 remediation implementation start

- The user approved the audited remediation plan and explicitly authorized PM-led multi-agent implementation under `AGENTS.md`.
- Pre-edit task briefs record Configuration impact for correction runtime, service/CLI and knowledge production workstreams. The PM owns shared configuration/profile integration to prevent conflicting edits.
- Runtime quality claims remain unchanged: Sprint 5 and Sprint 6 stay `TESTING`; no Gemini call, secret access, artifact acquisition or heavy model execution occurs before the relevant production path and bounded accounting gates pass.
- Generated ordinary/adversarial image testing is approved after the deterministic/runtime gates are integrated. Raw candidates must be retained; failed outputs remain negative evidence.
- Integration review rejected false-green knowledge paths: a 400-record corpus could exceed the configured embedding batch limit, external credential loading bypassed `SecretLoader`, snapshot activation was not crash-atomic, concurrent bundle idempotency could race, and shutdown could leave a shielded build active. The knowledge workstream is repairing these before aggregate tests.
- Independent QA opened correction P1 findings for ineffective blocking-thread deadlines, unbounded domain-gate wait, missing actor ownership, local reference projection reused by cloud routes, and candidate review accepting a `needs_review` result without an actual verified image. The correction workstream must close each finding with a regression before live testing.
- The reviewed-plan boundary lacked a durable route-specific execution authorization, so a dependency-injected API alone could not make `correction-serve` production-reachable. R1 now requires a versioned immutable authorization bound to job/request/config/review/capability hashes and trusted reviewer provenance; no callback may invent the missing execution data.

## 2026-09-19 Sprint 6 implementation start

- The user approved the complete Sprint 5 closure and Sprint 6 plan. Independent Sprint 6 work may proceed while the pre-registered C06 quality gate remains `TESTING`.
- FLUX/WeeLLM is a private development backend only. Its license-file/preservation limits remain documented but do not block Sprint 6; future production diffusion, VLM and embedding deployments are expected to use compatible external services such as SGLang or vLLM-Omni.
- Sprint 5 closure uses Qwen first, explicit SDXL first and at most one separately accounted Gemini image call if the SDXL candidate fails. `pixel_exact` remains unsupported and no threshold may be weakened after output review.
- Sprint 6 targets 300-800 source-bound records across controlled Vietnamese-uniform and Hanoi-landmark domains, managed Qwen3-Embedding-0.6B plus external OpenAI-compatible embeddings, exact hybrid retrieval, immutable bundles, schema 0.6 compatibility and a React/TypeScript/Vite curator SPA.
- Runtime work is blocked until its task brief copies the Sprint 6 Configuration impact. Every handoff requires the row-by-row audit and non-default/failure evidence.
- Linux/H200, physical multi-GPU, public authentication, live external providers and production SLA remain Sprint 7 evidence gates.

## 2026-09-19 Sprint 5 closure result and Sprint 6 test checkpoint

- The pre-registered C06 run completed without weakening its gates. Qwen normal and repair outputs failed schema validation, and the final allowed Flash-Lite planner call returned a redacted provider failure. The planner ledger is now 3/3.
- The configured SDXL candidate retained the 1536x1024 canvas but materially replaced the house, mountains and composition, so human semantic preservation failed. One separately authorized zero-retry Gemini image call produced a natural scene-preserving twilight candidate but changed the canvas to 1264x843, so deterministic verification failed. Both raw candidates remain unmodified under ignored run storage, every owned resource was released and Sprint 5 stays `TESTING`. Image-call usage is 4/5; the last allowance is not automatically spendable.
- Sprint 6 now implements ten immutable knowledge record kinds, secure JSONL/asset-bundle validation, a project-local SQLite WAL store, rights/provenance/applicability gates, managed Qwen embedding artifacts/backend/scheduler, external OpenAI-compatible embedding transport, atomic FTS5/exact-cosine snapshots, frozen reference bundles, schema 0.6 evidence identities, a bounded `knowledge-v1` API, a loopback store-backed service command and the React curator SPA.
- Public index/retrieval/bundle, asset-region and conflict mutations remain disabled in checked-in runtime configuration until their durable production composition and data gates are present; the API fails closed instead of returning success-shaped mocks. The store/review/audit curator surface is runnable now.
- Frontend validation passes TypeScript, ESLint, 40 Vitest tests, production build and five Playwright workflows on system Chrome, including the mocked import-to-freeze path. These routes are deterministic browser contract evidence, not a live Python/API cross-stack qualification.
- The final local Python gate passes 1,784 tests with seven expected Windows platform skips at 85.10% branch-aware coverage. Flake8, Ruff check/format, strict mypy across 94 source files, compileall, `pip check`, synchronized rules and `git diff --check` pass. Independent final review reports no remaining P0/P1/P2 after admission-scheduled embedding deadlines and blocking physical lifecycle ownership were verified.
- Sprint 6 implementation commit `d48e83f6dc17ab98ca0ec08551ec44e681072edd` was pushed normally. Actions run `35456012659` passed all four jobs but is treated as false-green evidence: Ubuntu printed a pytest-cov threshold failure at 84.99% after 1,780 tests/five skips, yet pytest-cov 7.1.0 returned zero and the workflow continued. Coverage-enforcement commit `c8f68106ca2112995cfe8be1c06f6e2de356a461` made the independent gate authoritative; run `35456504075` passed Windows Python and both frontend jobs and reached 85.06% on Ubuntu before one timing-based Gemini overlap assertion failed. Barrier hotfix `bd4c966ac23c8339ecf50867eda05540df599d73` then passed all four jobs in run `35457184807`: Ubuntu 1,786/five skips/85.06%, Windows 1,790/one skip/85.11%, and both frontends 40 Vitest/five Playwright. Static, type, compile and synchronized-rule gates passed with no Node 20 or Ubuntu migration annotation. Code/CI delivery is accepted while the Sprint 6 corpus, quality and live-provider gates remain open.
- No pilot record is marked production-active. The 300–800 source-bound corpus and Vietnamese/English retrieval benchmark cannot be truthfully completed without curator review and remain Sprint 6 release gates. No managed embedding checkpoint/GPU or external embedding endpoint was invoked during CPU implementation.

## 2026-09-19 continuation checkpoint

- Sprint 5 resumed after the usage interruption without restarting completed work.
- The provider-ledger P1 now requires one binding per recognized semantic cue and rejects bindings that absorb unrelated content around that cue. Direct and planner-service regressions cover mixed spans, duplicate event cues and `red cat carrying a sword`; valid `exactly two tails` and `no hat` spans remain accepted. The focused semantic suite passes 39 tests and independent QA reports no remaining P0/P1 finding.
- S5-12 now reserves cleanup time inside one admitted absolute deadline, bounds queue acquisition and provider work by the work cutoff, suppresses retry/fallback after that cutoff, and maps managed startup failures into redacted review evidence. Independent QA reports the deadline/cancellation findings closed.
- Added S5-13/S5-14 planning for a reusable managed-service resource envelope and separate OpenAI-compatible Chat Completions, Embeddings and Images Edit transports. Defaults proposed by the user are 1 GiB physical VRAM, 4 GiB physical RAM and an 85% total-capacity ceiling, all configurable in profiles.
- Host capacity or a requested budget below the configured minimum fails before model loading. Above-ceiling requested budgets clamp downward with structured warning evidence. The user approved this fail-closed option A on 2026-09-19.
- The user further clarified that a configured maximum RAM/VRAM fraction above 1.0 must warn and normalize to 1.0 (100%) rather than fail. Non-positive/non-finite fractions remain invalid, and insufficient detected or currently available capacity still stops startup.
- S5-13 and S5-14 task briefs copy the required configuration impact before runtime edits. Their separated resource/protocol implementations are now centrally integrated and reconciled in the authoritative configuration audit.
- User-required production QA is systematic rather than limited to a fixed example list: it inspects every changed branch/contract/state transition across boundary/property, malformed/fuzz-like, provider incompatibility, concurrency/race/cancellation, lifecycle, resource exhaustion, platform and security failure categories. Multiple accepted requests must show execution overlap or truthful unsupported capacity; a sequential queue does not pass. Residual untestable risks remain explicit.
- No cloud/provider call, model load, GPU work, credential access or dependency installation occurred during S5-13/S5-15 CPU implementation and review.
- S5-13 managed editor admission is pre-construction, aggregate-host-aware, per-device and fail-closed; above-one fractions normalize with explicit evidence; effective FLUX budgets reach the backend and RSS watchdog. S5-14 adds strict concurrent OpenAI Embeddings and Images Edit transports with ambient-SDK isolation, lifecycle-owned validation and bounded transport wait. Physical Windows/Linux GPU discovery and real providers remain later live validation, not CPU evidence.
- Independent S5-15 QA expanded beyond the authored fixture matrix, reproduced and closed resource arithmetic/probe cleanup/GPU identity plus hostile collection/response/timeout/cancellation/credential lifecycle defects, and found no remaining P0-P2 runtime defect.
- The current local CPU release command passes 1,530 tests with four expected Windows platform skips at 85.09% branch-aware coverage. Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass.
- Initial Sprint 5 delivery commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42` was pushed normally. Actions run `35444105178` passed install, Flake8, Ruff and strict mypy on both operating systems, then exposed clean-host test defects: three runtime-composition tests accidentally constructed the managed Qwen pool from absent/platform-specific model paths, and one 20 ms test-only deadline raced under Windows load. Hotfix commit `5209eca01cd37445749a5af9ead06272c53df60e` injects both inert Qwen contexts and gives the isolated outer-deadline fixture a finite 0.5-second bound without changing production defaults. Enforced Actions run `35444662362` passed every Windows and Ubuntu step: Windows passed 1,533 tests/one skip at 85.05%; Ubuntu passed 1,529 tests/five skips at 85.02%.
- Documentation-evidence commit `49091186adbe24ee5e071450a9fe8beb11ed663f` triggered run `35444996563`. Ubuntu passed every step. Windows passed install/static/type gates and 1,532 tests, then the separate managed-Qwen absolute-deadline regression exhausted its 10 ms client-cleanup scheduler margin before the immediate fake transport close. S5-16 is active as a test-only stabilization; runtime defaults remain unchanged.
- The user requested removal of the announced `ubuntu-latest` migration warning. Official GitHub guidance confirms the alias begins moving to Ubuntu 26.04 on 2026-10-19 and supports pinning `ubuntu-24.04`; N013 records the decision and passing validation.
- S5-16 passes the managed-deadline regression 20 consecutive local times, the complete 1,530-test local suite at 85.09%, workflow parsing, Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check`. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed enforced run `35445799752`: Windows 1,533 tests/one skip at 85.05%, Ubuntu 24.04 1,529 tests/five skips at 85.02%, and no migration annotation. Runtime source and production defaults are unchanged.

Documentation packaging status is reported separately in [HANDOFF_STATUS.md](../HANDOFF_STATUS.md). Do not change an implementation row to done because Markdown exists.

Each update must include status, date, changed files, actual evidence and blockers. Use clear states such as not_started, in_progress, blocked, failed or done, with separate test categories. Continue clear independent work when credentials/hardware are missing, but do not mark the blocked live test as completed.

## 2026-09-13 Sprint 5 planning update

- The user clarified that the supplied Gemini key is associated with paid usage. Free-tier availability is not the explanation for the Sprint 4 failures.
- Exact installed-source inspection found a real adapter defect: Google GenAI 2.23.0 Interactions raises a NextGen compatibility `APIError` that is distinct from the public error class currently caught by the adapter. Both historical provider failures therefore collapsed into `gemini_request_failed` and their status cannot be recovered from the redacted report.
- The installed NextGen retry bridge also translates `HttpRetryOptions(attempts=1)` to one retry. The Sprint 4 report counted logical adapter calls, not transport attempts, so zero retry is not established. No secret was read and no cloud call occurred during this diagnosis.
- The user approved a five-logical-call Gemini image-edit ceiling, retained Qwen3.5-2B as the main VLM, permitted sparse `gemini-3.1-flash-lite` fallback planning through the same credential, retained Luna as evaluation-only simulation and expanded Sprint 5 planning to WeeLLM/FLUX.2 Klein 4B.
- Official Google documentation confirms Flash-Lite accepts image input and returns structured text/JSON but cannot edit images. Rate limits are project-scoped, so its separate logical budget must share the durable Gemini accounting ledger with the image editor.
- Exact WeeLLM revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` implements real FLUX.2 layer streaming. Its approximately 2 GB VRAM/61-second figure is upstream self-report without tests or CI; unsupported `mask_image`/`strength` kwargs are silently filtered, runtime downloads are not project-local by default, deterministic lifecycle/concurrency/multi-GPU behavior is absent, and the repository has no license text despite MIT metadata.
- The user approved at most three Gemini planner fallback calls in addition to the five image-edit calls. Both ceilings use one crash-safe provider ledger; each admitted planner case receives at most one fallback call and no automatic retry.
- The user selected the GGUF FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile and made FLUX.2 native-mask the primary local backend direction. SDXL remains available only through an explicit editor-service backend setting and is not a silent fallback.
- Sprint 5 therefore requires an audited native-inpaint extension around the exact supported Diffusers capability because inspected WeeLLM does not expose mask/strength. A semantic or concurrency failure blocks that workstream rather than relabeling instruction-only editing as native inpainting. See N009, N010 and the detailed implementation plan.
- Product decisions are complete. Implementation, installation, model acquisition, secret access, cloud calls and GPU execution still await an explicit user command.
- No code, dependency, model, secret or provider call was performed during this planning update.

## 2026-09-13 Sprint 5 implementation start

- The user explicitly authorized implementation of the approved Sprint 5 plan and requested PM-led team execution under all repository rules.
- State moved from `PLANNING` to `IMPLEMENTING`. Work is split into bounded Gemini/planner, FLUX native-mask, service/configuration QA and PM integration/review tracks with concise handoffs.
- The five Gemini image-edit and three Flash-Lite planner ceilings remain hard maximums, not targets. No cloud call occurs before the transport-retry/accounting repair and a diagnostic-first gate.
- The selected FLUX GGUF artifacts remain acquisition-gated by exact revision, size, hash, license, project-local storage and offline-runtime validation. Existing Qwen, SAM and SDXL artifacts must not be reacquired.

## 2026-09-13 Sprint 5 implementation and live checkpoint

- Implemented a source-bound trusted requirement ledger for natural language, tags, JSON and XML; Qwen-first bounded planning; sparse `gemini-3.1-flash-lite` fallback; immutable audit-ID reconciliation; and a reviewed pre-editor authority gate. Incomplete evidence returns review before SAM or editor construction.
- Implemented one project-local SQLite WAL accounting boundary with hard ceilings of five Gemini image-edit calls and three planner calls. Reservations, transport claims and settlement are atomic; ambiguous crashes remain charged and no request payload, credential or provider body is stored.
- Repaired the Gemini SDK error/retry boundary and removed an undocumented image response field. One diagnostic and one overlapping two-call A/B completed successfully, retaining three candidates and closing clients. The candidates changed 1024x1536 input geometry to 843x1264 and contained imperfect tiny badge text, so same-size, text fidelity and `pixel_exact` remain unqualified. Two image-edit calls remain.
- Implemented configurable project-local destinations for Qwen, SAM3, SDXL and all three FLUX artifact groups. Exact local allowlists are verified or atomically adopted first. Missing sets download only under explicit bootstrap policy; non-empty invalid destinations fail without overwrite. External services remain path-free.
- Acquired only the exact selected FLUX components, Q4_K_M transformer and Qwen3-4B Q5_K_M text encoder and verified them offline. Installed pinned WeeLLM/gguf dependencies only in `.venv`; the missing upstream license text keeps normal service capability disabled.
- Implemented a direct Diffusers `Flux2KleinInpaintPipeline` adapter behind the provider-neutral editor interface plus a private subprocess qualification harness. Initial probes failed because pinned WeeLLM mapped two BFL timestep weights to FLUX.1 `time_text_embed` instead of Diffusers FLUX.2 `time_guidance_embed`; those parameters remained on `meta`. The version-bound alias bridge now requires exact 169-key coverage. The final explicit-prompt 512x512 run passed coherent full/partial/empty cases and a true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets. It sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS, reaped every child and returned VRAM to 0 MiB. A fresh private service run later admitted two independent requests at the same monotonic instant, executed them as one compatible two-item batch, retained both raw candidates, closed the service, reaped its worker and returned VRAM to 0 MiB. Pixel-exact preservation and production capability remain unqualified.
- Implemented the user-confirmed S5-05C typed registry/preflight for complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style safetensors/GGUF components. Family, variant, task, layout, format, quantization and key convention are independent identities; companion closure and registered key/shape metadata fail closed. Only the exact manifest-bound FLUX.2 Klein adapter is implemented and private-qualified; unimplemented FLUX.2/Qwen Image combinations remain `unsupported` with no adapter.
- A structured prompt bypassed planner cost and reached the live Qwen audit. Qwen marked a dark cap as satisfying `bright red cap`, contradicted itself in coverage notes and repeated until truncated. The gate returned `needs_review`, retained the complete ledger, started no SAM/editor work and released the Qwen process/GPU. No additional Gemini planner call was spent; the ledger remains one of three planner calls used.
- Current local evidence passes 1,530 tests with four expected Windows platform skips and 85.09% branch-aware coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. Enforced Actions run `35445799752` passes the S5-16 timing and explicit Ubuntu 24.04 revision. See [the Sprint 5 test report](../tests/SPRINT5_TEST_REPORT.md).

## 2026-09-13 blocking configuration-audit gate

- The user requested a stronger anti-hardcode rule after identifying hidden editor resource choices. Synchronized AGENTS.md/CLAUDE.md release 0.14 now requires `Configuration impact` in every runtime task brief and a row-by-row `Configuration audit` table in every handoff.
- The non-negotiable gate is the first rule section and uses a visible stop notice; the task template repeats it, the delivery checklist blocks commit, and Windows/Ubuntu CI verifies rule synchronization plus the required gate/template headings.
- Each changed operational value must be traceable through validated schema, an explicit example/profile and a non-default override or failure test. Retained literals must be classified as protocol-, artifact-, safety- or test-bound; unclassified literals and ignored configured fields block release.
- S5-09 inventoried model/package identity, provider/endpoints, devices, RAM/VRAM, concurrency/batching, image/inference settings, timeouts and lifecycle. The Qwen work/cleanup deadline repair, its queue/retry/fallback regressions and independent re-review close the last timeout/lifecycle row.
- The completed audit table is persisted in [SPRINT5_CONFIGURATION_AUDIT.md](SPRINT5_CONFIGURATION_AUDIT.md). It removes implicit editor selection, makes active profiles complete, binds external backend identity to capabilities and records non-default/failure evidence. Any later runtime change without a matching table row and non-default/failure test reopens M8.

## 2026-09-12 Sprint 4 planning update

- Proposed a broader Sprint 4 that combines Gemini, one real local native-mask editor, capability gates, deterministic and visual verification, result gating, concurrent managed/external service behavior and a one-round correction flow from a reviewed frozen plan.
- Recommended SDXL Inpainting 0.1 as the first managed-local 8 GB candidate, while retaining a provider-neutral external editor contract. This is a proposal, not an approved checkpoint or live capability.
- Recorded four implementation gates: local editor selection, local acquisition/RTX authorization, bounded free-tier Gemini authorization and reviewed-plan versus stronger-planner scope.
- Added usage-aware PM operation: small bounded low-risk work is handled directly; agents are reserved for materially useful specialization, independent QA or parallel execution.
- Evidence: repository/code/contract inspection and current official-documentation research recorded in N008. No dependency install, model download, secret access, provider call, image edit, GPU run or implementation code change occurred.
- User follow-up approved SDXL Inpainting 0.1 as a concurrent service baseline, future-proof editor adapters, project-local acquisition/RTX testing and an expanded C01-C14 full-flow matrix. A GPT-5.6 Luna Codex subagent may simulate the VLM when Qwen is ineffective; its artifacts must remain labeled non-production replay evidence.
- Current official documentation confirms Flash Lite Image supports 1K editing at a lower listed price than Flash Image, and confirms GPT-5.6 Luna accepts image input. No provider/model call occurred. Gemini model wording and the proposed six-call ceiling remain open before implementation.
- The user confirmed Flash Lite Image as the default, disabled Flash Image without separate authorization and approved a hard six-call Gemini limit with no automatic retries. Sprint 4 moved to `IMPLEMENTING`; M4 and the scoped M5 slice are now `in_progress`.
- Exact editor dependencies now resolve in the shared `.venv`; `pip check` passes and the Windows CUDA closure is recorded separately. The exact 18-file SDXL snapshot was anonymously acquired and hash-verified under the project root without loading a model or allocating VRAM.
- Editor/compiler contracts, real Gemini and SDXL adapters, concurrent managed/external local service, deterministic/visual verification, result gate and reviewed one-round pipeline/replay are implemented. Focused CPU gates pass; live editor, Qwen-first C01-C14, conditional Luna, full-suite/review/CI and delivery gates remain active.
- The exact SDXL runtime and a two-request managed-service micro-batch passed on Windows/RTX 5070 with transient child reaping and board memory return to zero. Visible face changes keep naturalness and pixel-exact preservation unqualified.
- Qwen-first C01-C14 and two Luna passes produced no semantically complete edit plan. PM-approved C08/C09 safe flows terminated no-op/review without editor execution. The minimum two-logical-call Gemini A/B run overlapped but returned no candidates; it made no further application call, while SDK-internal retry attempts were not observed, and it cannot mint capability evidence.
- All offline/self-hosted GPU services must use every explicitly selected compatible GPU. Qwen supports replicated or backend-sharded topology; SAM/editor configurations require one worker per selected GPU and enough admission to use them. CPU multi-worker tests do not certify physical multi-GPU inference.
- Full functional tests pass: 1018 passed, 3 platform skips and 85.03% branch-aware coverage. The threshold remained 85 with no coverage omit rule. Ruff check/format, Flake8, strict mypy across 61 source modules, compileall and `pip check` pass.
- Independent release review found no P0/P1 blocker after bounded concurrency, ownership, replay/provenance and verification repairs. The final formatting-only changes retained a focused 10-test pass. A subsequent full local repeat was blocked during collection by Windows Smart App Control rejecting the unchanged CUDA Torch DLL; clean CPU CI remains the final cross-platform gate.
- Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962` was pushed normally. Actions run `34705053989` passed install/lint/mypy on Windows and Ubuntu, then exposed three test-fixture defects: ignored-image dependence, an inadequate one-second process cold-start allowance and a Windows-only fake virtualenv layout. The clean-fixture/cross-platform repairs pass 32 focused tests locally; a fresh matrix rerun is pending.
- Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in run `34705507553`. Windows passed 1,019 tests but one isolated import-safety subprocess exceeded its test-only ten-second allowance under full load. That bounded harness allowance is now 30 seconds; production deadlines are unchanged and another matrix is pending.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` produced 1,020 Windows passes/one skip at 85.01% and 1,016 Ubuntu passes/five skips. Ubuntu reported 84.95%, revealing that pytest-cov did not enforce the configured report threshold without an explicit CLI option. CI now passes `--cov-fail-under=85`; two meaningful platform-neutral pipeline regression groups add coverage buffer instead of lowering or omitting the gate. Fresh enforced CI remains pending.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` was pushed normally. Actions run `34706328867` passed every step: Windows 1,022 tests/one skip at 85.08%, Ubuntu 1,018 tests/five skips at 85.02%, plus install, Flake8, Ruff, strict mypy, compileall and rule synchronization. Sprint 4 and M6 moved to `DONE`.

## 2026-09-11 discovery update

- Changed documentation: project context snapshot, N003/N004 research notes, synchronized PM rules and related design/configuration records.
- Evidence: repository inspection plus linked official specifications, model/runtime documentation and research papers. No application code, dependency installation, model download, live inference, GPU test or cloud call occurred.
- Confirmed context: mandatory original prompt and generated image; optional enhanced prompt; arbitrary caption representations; project-local microservices; Windows 11/32 GB/RTX 5070 8 GB development target; one-H200 deployment target; user-selectable `pixel_exact`; local editor still requires evaluation.
- Open gates: exact Qwen GGUF/projector/runtime pin, isolated implementation environment, reference corpus/rights policy, embedding/editor selection and measured quality/performance.

## 2026-09-11 Sprint 1 planning update

- Project state moved from `DISCOVERY` to `PLANNING`; Sprint 1 Foundation and Contracts is user-approved but not started.
- Added opaque project-local Hugging Face/Gemini secret-file requirements. Only Python runtime code may read them; agents, shell tools, logs, tests and Git may not.
- Added mandatory stop-on-idle lifecycle for project-owned models, CPU workers, RAM/VRAM allocations, local services and agent-started subprocesses. Warm pools require explicit user approval and bounded resource configuration.
- No implementation, environment creation, secret access, dependency installation, model download or provider call occurred.

## 2026-09-11 Sprint 1 implementation update

- Implemented package version 0.1.0 under `src/image_correction/` with strict request/config/prompt/reference/service models, ASGI endpoints, CLI diagnostics, bounded state/queue logic and project resource controls.
- Created the isolated Python 3.12.10 `.venv`; installed pinned foundation/dev dependencies only there with project-local temp/cache; generated a matching 38-package lock and 38-file ignored Windows wheelhouse.
- CPU evidence: 145 passed, 2 platform skips, 87.83% coverage, Flake8/compileall/pip-check/doctor/offline-resolution passed. See [the Sprint 1 test report](../tests/SPRINT1_TEST_REPORT.md).
- Ruff and mypy are installed but blocked by Windows Application Control (`WinError 4551`); Flake8 passed as the environment-compatible lint gate. No static-type pass is claimed.
- Real Hugging Face/Gemini secrets were not read. No model download, server process, GPU use, provider call or image inference occurred.
- Git delivery: Sprint 1 implementation commit `25f6f602d55ad6cbdef3b38a9fe198702bfc8257` was pushed normally to `origin/main`; project state returned to `PLANNING`.

## 2026-09-11 Sprint 2 planning update

- Proposed Sprint 2 as a local Qwen3.5-2B GGUF vision audit service. Implementation remains `not_started` and requires the user's decision/authorization.
- Planned typed AuditPlan validation, V06 rendering, OpenAI-compatible local client, project-owned llama.cpp supervisor, atomic artifact bootstrap, bounded repair, CPU adversarial tests and optional authorized RTX 5070 live smoke.
- Decision gates: third-party Unsloth GGUF/projector versus project-local conversion, prebuilt versus source-built llama.cpp, and whether controlled downloads/live GPU testing are included.
- Research evidence: [N006](../docs/note/N006-qwen35-2b-gguf-service-planning.md). No dependency installation, model/runtime download, secret access, server launch, GPU use or inference occurred.

## 2026-09-11 Sprint 2 implementation start

- User approved the recommended non-MTP Unsloth `UD-Q2_K_XL` plus F16 projector direction, project-local pinned llama.cpp CUDA runtime, controlled downloads and bounded RTX 5070 live smoke.
- Project state moved from `PLANNING` to `IMPLEMENTING`. Exact revisions/hashes and runtime compatibility remain verification gates rather than assumed facts.
- Active work is split across AuditPlan contracts, artifact/bootstrap/configuration, client/prompt/service lifecycle, integration QA and documentation.

## 2026-09-11 Sprint 2 implementation checkpoint

- Implemented strict AuditPlan/context validation, deterministic V06 rendering, bounded OpenAI transport, external HTTPS service mode, raw-response ownership, llama.cpp lifecycle and explicit bootstrap/live-smoke commands.
- Pinned and verified the approved Qwen pair plus official llama.cpp b10883. Windows uses release manifests; Linux has a same-commit project-local CUDA source-build path. Windows/Ubuntu CPU CI is configured with commit-pinned actions.
- Final Windows full-GPU fox/car image-dependence and minimal no-op AuditPlan smokes passed. Sampled peak board use was about 2.33 GiB; both teardowns returned observed use to zero and left no server process.
- CPU gate after QA repairs: 305 passed, 2 platform skips, 85.01% coverage; Ruff check/format, strict mypy, Flake8 and compileall pass. Linux/H200 live, SAM, embeddings and editors remain not run/not started.
- State moved through `REVIEWING` to `READY TO RELEASE` after independent diff/QA review and final local validation; normal commit and push are next.
- Extended Qwen quality did not meet the production planner gate: negation/missing-object coverage was omitted, multi-obligation prompts were collapsed and one missing-object response looped to truncation. The implementation fails closed and cleans up; the next architecture/model-quality decision remains open.
- Independent final QA passed the CPU/static gates and identified prompt-hash freshness as the last live-evidence blocker. The final tracked V06 template was rerun successfully on the RTX 5070 with both template hashes recorded; teardown returned observed board GPU use to 0 MiB and left no server process. Git delivery remains the active step.

## 2026-09-12 Sprint 2 delivery

- Implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`; forbidden secret/model/run/cache/environment artifacts were absent from the 78-file commit.
- Project state returned to `PLANNING` for the open requirement-planner decision. The delivered small model remains usable as a bounded visual observer but is not accepted as the sole production requirement planner.
- GitHub Actions result is `not_observed`: the private repository is unavailable to anonymous API/browser access and this host has no authenticated Actions reader. Windows/Ubuntu workflow presence is verified in Git; no CI pass is claimed.

## 2026-09-12 Linux CI portability hotfix start

- Authenticated GitHub Actions inspection superseded the earlier `not_observed` status: run `34629159276` passed every Windows step, while Ubuntu failed only strict mypy before tests at two direct `ctypes.windll` references in `qwen_smoke.py`.
- Root cause: the Linux ctypes type surface intentionally has no `windll` attribute; an `os.name` runtime guard does not narrow platform-specific module stubs for mypy.
- State moved to `IMPLEMENTING` for a bounded capability-lookup fix, unit regression, full local gates, normal push and observed Windows/Ubuntu rerun. No model download, GPU inference, secret access or cloud call is required.
- The capability-checked loader fix and regression test are complete. Local gate: 306 passed, 2 platform skips, 85.03% coverage; Ruff check/format, strict mypy, Flake8, compileall and `pip check` pass. State moved to `READY TO RELEASE` for normal push and observed matrix rerun.
- Hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` was pushed normally. Actions run `34629947969` passed every step on Ubuntu in 48 seconds and Windows in 1 minute 9 seconds. State returned to `PLANNING`; the Linux/H200 live and production planner-quality decisions remain open.

## 2026-09-12 Sprint 3 planning update

- User requested a Sprint 3 plan and explicit questions before coding. State remains `PLANNING`; no implementation is authorized yet.
- Official Transformers 5.17.0 documentation/source and public model metadata confirm `Sam3Model`, `Sam3Processor`, text/positive-negative box inputs, original-size instance postprocessing and structured vision-feature reuse. Planning-time `facebook/sam3` revision is `3c879f39826c281e95690f02c7821c4de09afae7`; it is manually gated and must be reverified before acquisition.
- Proposed a dedicated project-local SAM service environment, Transformers-compatible safetensors-only snapshot, 1008-pixel eager SDPA baseline, BF16-first evaluation, managed/optional external service contract, conservative candidate selection and immediate teardown.
- Pending decisions: gated-license/account acceptance; candidate environment/version direction; controlled multi-gigabyte download and RTX 5070 smoke; external HTTPS binary/mask transport scope; all-candidates-plus-review selection policy.
- No dependency installation, model download, credential access, GPU use, service launch or cloud call occurred. Evidence and risks are in [N007](../docs/note/N007-sprint3-sam3-transformers-planning.md).

## 2026-09-12 Sprint 3 implementation start

- User confirmed gated `facebook/sam3` access and authorized controlled model/wheel acquisition plus bounded RTX 5070 live tests with immediate teardown.
- Reuse the root `.venv` unless exact dependency/ABI evidence proves a conflict; keep SAM-specific requirement and platform wheel manifests to avoid hidden drift without duplicating packages.
- External SAM support is in scope. Multiple calls must be handled concurrently: compatible dynamic micro-batching on one GPU and configurable parallel workers across multiple GPUs, with bounded queue/backpressure/deadlines.
- Conservative all-candidate output plus trusted ROI/identity selection/review is approved. Generate ignored ordinary and edge-case image fixtures with the built-in image-generation tool.
- Fix the GitHub Actions Node 20 warning using verified Node 24 action releases pinned to full SHAs and observe Windows/Ubuntu CI.
- Project state moved from `PLANNING` to `IMPLEMENTING`. No implementation package/model/token/GPU action had occurred at this checkpoint.

## 2026-09-12 Sprint 3 functional gate and lifecycle remediation

- Installed the verified SAM dependency profile into the shared project `.venv` with project-local wheel/cache/temp storage. Hash-verified the exact gated `facebook/sam3` Transformers snapshot without exposing credential contents; ordinary bootstrap verification is offline and did not reload a token.
- Implemented strict SAM contracts, mask/edit-support geometry, real Transformers adapter, managed/external service boundary, ASGI multipart interoperability, bounded micro-batching and the Qwen shared-lease/parallel-slot retrofit.
- Generated four ignored non-private fixtures. The first Windows/RTX 5070 live run passed text, positive box, text plus negative box, multi-instance, no-detection, occlusion and compatible two-request batch-size-two cases; the CLI process exited and observed board memory returned to its 0 MiB baseline.
- Independent lifecycle review rejected `worker_count == 0` as sufficient release evidence: in-process RSS remained approximately 3.85 GB after logical close and a stuck CUDA call cannot be forcibly stopped in-process. A transient cross-platform compute child/supervisor is now the P0 release blocker; Sprint remains `IMPLEMENTING`.

## 2026-09-12 Sprint 3 local acceptance

- Replaced the rejected logical-unload path with transient process-backed compute. Windows Job Object tests cover ownership/enumeration/kill-on-close and actual child allocation; Linux parent-death/process-group support remains a CI/live-separated claim.
- Final process-isolated SAM smoke passed six semantic cases and a two-request micro-batch. Seven of seven generations exited/reaped; after close parent RSS was approximately 61 MB, child RSS/process count and scheduler work were zero, and board memory returned to the 0 MiB baseline.
- Cached/uncached mask parity passed at minimum binary IoU 0.999703. Qwen two-slot concurrency passed with 4.659 seconds request overlap and final shared-server stop.
- Final release review repairs bound multipart admission and one absolute upload-to-inference deadline. Aggregate response budgeting now prevents whole-collection mask conversion, partial candidate prefixes and oversized result frames by returning explicit `resource_limited` query outcomes.
- Final local CPU suite passed 572 tests with 2 platform skips and 85.48% coverage after the typing regressions. Ruff/format, strict mypy across 36 source modules on native Windows and explicit Linux targets, Flake8, compileall and `pip check` passed. Final Actions run `34691018333` passed the full Windows/Ubuntu matrix.
- Project state moved to `REVIEWING` for documentation, manifest, Git delivery and dual-platform CI observation.
- Independent final review found no remaining implementation or release-integrity blocker after the ingress and response-budget repairs. Documentation and the release manifest were reconciled; state moved to `READY TO RELEASE` for normal commit/push and observed Windows/Ubuntu CI.

## 2026-09-12 Sprint 3 CI typing remediation

- The first observed Sprint 3 matrix run failed before tests at strict mypy. Windows and Ubuntu intentionally omit the optional Transformers SAM runtime from the CPU profile, so `sam3_adapter.py` could not resolve `transformers`; Ubuntu also exposed platform-specific stub gaps for `WindowsJob` attributes, `ctypes.get_last_error`, and `subprocess.CREATE_NO_WINDOW`.
- The narrow mypy override now permits only a missing top-level `transformers` import in that optional profile; an installed package remains available for type checking. Windows Job Object fields are declared explicitly. Windows-only capability lookups replace Linux-invisible stub references: a missing `get_last_error` reports generic enumeration failure, while a missing/invalid hidden-window launch flag fails closed rather than creating a visible managed child.
- Focused CPU/static evidence after the fix: adapter/process/ownership tests, strict mypy across 36 source modules, Ruff check/format and Flake8 passed. Subsequent test stabilization and final green run `34691018333` completed delivery.

## 2026-09-12 Sprint 3 CI test remediation

- Actions run `34690562687` passed strict mypy on Windows and Ubuntu, but its tests failed before completion. Ubuntu exposed a test-only portability issue: its `subprocess` module lacks `CREATE_NO_WINDOW`, so the non-integer capability fixture must create that attribute with `raising=False`. Windows exposed a timing-sensitive recovery assertion after a deliberately stalled upload: the 0.05-second endpoint deadline left too little scheduler/serialization time for the subsequent valid request, which returned 422.
- The preceding cross-platform typing fix was delivered normally in commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25`; run `34690562687` is its observed matrix result.
- The capability regression now creates the synthetic Windows flag portably. The stalled-upload test retains a finite endpoint timeout but uses 0.5 seconds with a one-second outer test bound, preserving production configuration while making its recovery check CI-robust. Its recovery assertion now displays the response body on failure. Twelve consecutive local stalled-upload runs passed.
- CI also reported the non-fatal Torch CPU warning `Failed to initialize NumPy: No module named numpy`. `numpy==2.5.3` is now an exact `requirements-dev.txt` test dependency, installed from normal PyPI after the separately scoped Torch CPU index. `requirements.lock` remains the documented Sprint 2 foundation snapshot and is not modified by this later CI-only pin.
- Local final evidence: 572 passed and 2 expected platform skips at 85.48% branch-aware coverage in 25.07 seconds; focused ASGI/process checks passed; Ruff check/format, Flake8, strict mypy, compileall and `pip check` passed. The release owner must commit, push and observe a new matrix before recording CI success.
- CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally. Actions run `34691018333` passed every Windows and Ubuntu step; Node 24 ran without the prior deprecation warning and Torch emitted no missing-NumPy warning. Sprint 3 moved to `DONE`; the overall project returned to `PLANNING` for the next explicit user command.
## 2026-09-27 R2 WP12-B2f CPU phase complete

- **State:** `TESTING` for the combined WP12-B2f/WP13 GPU evidence phase; WP12-B2f CPU implementation and focused verification are complete. Required configuration impact, row-by-row audit and exact GPU handoff are in `R2_WP12_B2F_TASK.md`.
- **Code:** required `reference_max_aspect_error` on Images Edit bindings and local editor blocks, shared aspect-bounded reference sizing and structured refusal provenance, pinned WeeLLM/Diffusers Git provenance in served v6/capacity-one v3, small-cap probe refusal, and stronger excluded-module AST test. The listener only checks incoming reference sizes and does not resize.
- **CPU gates:** five core targeted files 246 passed; four route/adapter files 120 passed; route-field file 30 passed; private HTTP reference selection 7 passed; 58/58 profiles load. Eight of eight copied-source mutants killed, each with import-origin assertion. Read-only binding checks found zero digest mismatches. Ruff check, Ruff format (`343 files already formatted`), flake8, strict mypy (`145 source files`) and `git diff --check` passed after the final documentation edits. All 42 changed text files checked were LF-only.
- **Stale evidence:** composition fails for four FLUX private HTTP reports (r1-private, dev, native-mask, C06), one Qwen private HTTP report (dev), four served micro-batch reports (SDXL dev, FLUX dev, Qwen dev, FLUX r1-private), and Qwen 2048 capacity-one served. Four previously current ignored local profiles reuse the stale dev HTTP reports. Qwen base 1536/2048, Qwen service and SDXL base still compose. The ignored 262,144 diagnostic copy and older `wp9-*`/`wp10-*` locals were already stale or placeholder-bound.
- **Not run:** GPU, live service, cloud/network, Linux, full CPU suite, quality/performance review, installs or Git delivery. Existing evidence bytes, paths and digests were not rebound.

## 2026-09-27 R2 WP12-B2f Attempt 2 CPU acceptance

- **State:** WP12-B2f CPU repair complete; combined WP12-B2f/WP13 remains `TESTING` pending the ten GPU report re-runs. The QA findings, updated Configuration audit and five fresh HTTP output-directory instructions are in `R2_WP12_B2F_TASK.md` under Attempt 2.
- **Repair:** the external Images Edit settings helper now supplies the required aspect setting; profile tests require stale served schemas to fail closed. Import-time AST calls resolve reviewed origins and exact equality-to-main; SAM smoke cases are constructed at invocation time. PEP 610 mixed VCS/directory and editable file-URL records refuse; aspect refusal code/record are bidirectional. A non-default local HTTP tolerance and the `256x257` larger-rounding case have acceptance tests.
- **Evidence:** full Windows CPU suite, with a unique project-local pytest base: `4662 passed, 28 skipped, 1 warning in 391.75s (0:06:31)`. Focused 265 passed/3 skips and 141 passed. Six copied-source mutation scenarios under `.tmp/b2f-attempt2-mutants/` were killed: local tolerance, floor-only rounding, mixed provenance, missing refusal coupling, name-only AST allowance and incorrect main operator. Ruff check/format, flake8, mypy on changed files and scoped `git diff --check` passed.
- **Limits:** the first full-suite attempt hit access-denied errors at the shared `.tmp/pytest` base; the isolated rerun passed. Whole-tree `git diff --check` could not inspect the pre-existing inaccessible `.secrets/README.md` deletion; scoped check passed. GPU, cloud, Linux, visual quality, runtime installed-identity requalification and Git delivery were not run. No evidence path or digest was rebound.

## 2026-09-27 R2 WP12-B2f CPU done (Astra attempts 1-2)

- **State:** CPU work done and QA-approved; the combined milestone stays `TESTING` until the GPU re-run.
- **What changed:** the definitions-only hash-scope exemption is retired (PM decision pending user review). QA3 found a third bypass family: a local base's `__init_subclass__`.
- **Evidence scopes:** each one now equals its full transitive project-import closure (FLUX HTTP 134 files, Qwen HTTP 134, served 136, capacity-one 137). The 16 formerly excluded modules are all in scope. Closure-equality tests and copied-manifest mutations enforce this; 8 of 8 mutations were rejected.
- **Stale evidence:** **13** reports are stale, not 10. The extra three are Qwen base 1536x1024, Qwen base 2048 and Qwen service 1536x1024. They supersede the ten-report entry above; see `tasks/R2_WP12_B2F_TASK.md` Attempt 3/4.
- **QA:** fresh read-only Sol QA4 says `READY for GPU re-run` (`.tmp/codex-reviews/b2f-qa4.txt`). Its one P3, three obsolete scope comments, was fixed by the PM before any GPU run.
- **Tests:** the PM's full Windows CPU suite gives `4766 passed, 28 skipped, 1 warning in 400.36s`. The Linux CI suite is not_run because the Actions quota is exhausted (decision 84).
- **Order:** WP13 phase B (GPU) runs first. The B2f GPU re-run follows it, because the planner sources are inside the editor scopes.
- **Related:** WP13 phase A was committed locally as `736c179`. The PM re-froze the held-out and tuning fixture hashes after a CRLF-to-LF byte normalization; content is unchanged (see the WP13 task file).

## 2026-09-27 R2 WP13 phases B and C: no candidate qualifies; V09 stays

- **Runner fix (Sol attempt 2):** the manifest read `VlmRequestParameters.sampling_seed`, which does not exist; it now reads `seed`. The fix has a real-config contract test that is mutation-proven. Full suite: 4767 passed, 28 skipped.
- **Tuning, Qwen3.5-2B live GPU, seed 73** (`runs/wp13-planner-a2`): V09, C, X and D (`REQUIREMENT_LEDGER_V10D`, patch `455d041f…`) each scored **0/5 effective and 0/5 strict**. Every manifest passed and every comparison was valid. GPU memory returned to 0 MiB after each arm.
- **Diagnosis** (PM, then independently by Sol on all 15 phase B records): the failure is granularity and omission, not a scorer defect. Qwen emits compound excerpts, while gold needs atomic items with exact kinds and spans. The ledger can report `complete` without atomic gold coverage. See N044.
- **Contract limitation:** the wire cannot carry `depends_on`, so an atomic attribute has no verified entity binding. PM decision pending user review: the contract was kept unchanged for WP13, and the limitation is recorded for Astra audit 2 and WP8.
- **Held-out:** not consumed; `runs/wp13/heldout-registry.json` does not exist. It stays reserved for a future planner candidate.
- **PM decision pending user review:** stop prompt iteration and keep V09. Four prompt arms failed identically, which points to a planner model or contract capability limit, not prompt wording. Options for the user (final report): extend the wire and ledger with explicit bindings, try a larger planner model, or relax gold to accept compound items. Next step: generate the new WP10 manifest with V09, then run the B2f GPU re-run.

## 2026-09-28 R2 WP12-B2f GPU re-run done, profiles rebound

- **G1:** 13 fresh GPU reports. Sol attempt 3 produced 11 (`runs/r2-wp12b2f/g1-sol3-20260927-2359/`). Astra attempt 1 produced #12 and #13 (`runs/r2-wp12b2f/g1-astra1-20260928-020149/`) after fixing a staged-profile config-hash mismatch. Attempts 1 and 2 stopped before any model work because of PM path instructions and a relative-interpreter `Popen` path; see LESSONS_LEARNED.
- **Visual review:** Codex reviewed every output; the PM spot-checked some. The Qwen routes produce a clean cobalt mug. The served SDXL mug stays white and gains paint brushes, identical to B2e for the same seed. FLUX repaints only part of the mug. Qualification proves protocol, concurrency and geometry, not edit quality; these limits go to WP8.
- **G2:** 31 whole-value binding replacements across dev, r1-private, native-mask and C06, each matching its staged copy byte for byte. `verify_bindings` gives 35 OK and `check_composition` 14 OK; the PM re-ran both and each exited 0. Full suite: 4776 passed, 28 skipped.
- **Independent QA** (fresh read-only Sol): READY TO RELEASE (`.tmp/codex-reviews/b2f-g2-qa.txt`).
  - P2: the quality limits above.
  - P3: the read-only sandbox blocked Torch temp files, so QA re-checked bindings in memory, and the PM's own composition run passed.
- **CI:** Windows and Linux CI CPU suite not_run (Actions quota exhausted, decision 84).
- **Open items:** the VLM concurrency smokes for the new WP10 manifest; the wire contract cannot carry `depends_on` (from WP13); SDXL and FLUX quality.

## 2026-09-28 R2 WP13 Gemini comparison (decision 95), replay step

- **What ran:** the free replay step of decision 95. The five stored WP9 Gemini V09 planner replies were passed through the current ledger builder and scored with the WP13 scorer.
  - Model: `gemini-3.1-flash-lite`, thinking `minimal`, no image, one normal call and no repair.
  - The stored prompt SHA-256 equals the current V09 render on all five cases.
  - No new Gemini call was made: 0 of the 50-call cap used, 25 of the PM-read budget remain.
- **Result:**
  - Gemini: 1/5 effective and strict complete (`tags-mug`), 15/31 gold items matched.
  - Qwen V09 (WP13 Phase B): 0/5 complete, 4/31 gold items matched.
  - Gemini's remaining misses are compound head-noun entities (`bàn gỗ`, `木桌`, `white house`) and relation spans that include the subject.
  - The workflow marked all five Gemini ledgers `complete`; the A01 `coverage_verdict` flagged only two of them.
- **Conclusion:** mostly a Qwen model limit, plus a residual workflow and contract limit that also affects the stronger model: no compound-noun rule, single-span relation gold, a status check that is only mechanical, and no `depends_on` on the wire. See [N045](../docs/note/N045-wp13-gemini-planner-replay.md).
- **Live arm:** the live Gemini arm allowed by decision 95 (at most 10 calls, adding the source image and repair) is not run. The user accepted this on 2026-09-28 (decision 97).

## 2026-09-28 R2 decision-76/78 WP: BLOCKED after Astra x3 (decision 88)

- **Attempts:** Sol attempts 1-3 and Astra attempts 1-3 are all used. Six independent read-only Sol QA rounds ran. QA6 (`.tmp/codex-reviews/d76-qa6.txt`) is NOT READY.
  - **P2:** `ReviewedExecutionRegistry._load` (`reviewed_authorizations.py:284-323`) does not compare the index record's `etag` or `created_at`, so an index with a changed ETag or creation time still resolves.
  - **P3:** the decoder accepts an arbitrary `upgraded_from_version` value, which is false upgrade provenance; the plan binding still holds.
- **Confirmed by QA6:**
  - every QA1-QA5 fix;
  - no path constructs `RegistryResolvedReview` other than the resolver;
  - production callers use the resolver;
  - the WP10 refusal is correct: the stale config hash comes from the local profile's historical threshold 2;
  - the stale inventory is exact.
- **PM full suite:** 4819 passed, 28 skipped; ruff, format and mypy are clean.
- **Nothing is committed.** The next step (a fix path for the two findings) needs a user decision, because decision 88's ladder is exhausted.

## 2026-09-28 R2 decision-76/78 WP accepted (A01, A03, A08, registry trust boundary)

- **Path:** Sol attempts 1-3, Astra attempts 1-3, then Astra attempts 4-5 under decision 99. Eight independent read-only Sol QA rounds ran; QA8 was READY with no findings (`.tmp/codex-reviews/d76-qa8.txt`).
- **Delivered:**
  - A01: a separate `coverage_verdict` with threshold 1 (decision 93).
  - A03: plural SAM candidates route to review.
  - A08: the kind-aware `OBSERVATION_VERIFY_V02`.
  - Ledger and authorization v2, with a marked, review-only v1 upgrade.
  - `RegistryResolvedReview` is required at both visual entry points (decision 94).
  - Registry resolution validates the full stored bundle, recomputes the plan hash, compares every index field, decodes strictly and binds every cross-artifact counterpart from actual bytes.
- **Evidence:** PM full suite 5019 passed, 28 skipped; ruff, format and mypy are clean. Details are in `tasks/R2_D76_AUDIT_FIXES_TASK.md`, Attempts 1-8.
- **Stale:**
  - 10 editor qualification reports;
  - the WP10 manifest (7 implementation and 1 profile mismatch);
  - 36/15/15 historical correction blobs.
  - The stored WP10 authorization refuses as stale, which is correct: its local profile keeps threshold 2. The re-run follows decision 98.
- **Known limitation:** a capacity-one test failed once during Attempt 6, then passed on repeats and in every later suite. It is recorded as a possible timing race, not fixed.
- **CI:** Windows and Linux CI not_run (Actions quota, decision 84).

## 2026-09-28 Post-D76 editor evidence re-run (G1) and rebind (G2)

- **G1:** the ten editor reports made stale by `e97c159` were regenerated on GPU into `runs/r2-d76-g1/20260928-093818/`. All ten passed, and GPU memory returned to 0/8151 MiB after each step.
  - All 49 candidate PNGs are byte-identical to their B2f counterparts, so the earlier PM visual acceptance and the known limits carry over: the SDXL mug stays white, FLUX repaints only part of the mug, and the FLUX reference candidate stays mostly white.
  - The Codex G1 session ended as `failed` while step 10 (Qwen 2048 capacity-one) was still running. The step finished within its own 1200 s driver deadline; the PM waited with a bounded waiter and stopped nothing. See LESSONS_LEARNED.
- **G2:** whole-value rebinding of `configs/dev.yaml`, r1-private, native-mask and C06, plus `configs/README.md` and `docs/editors.md`. The four profiles are each byte-identical to their consolidated staged copy.
  - `verify_bindings`: 35 OK. `check_composition`: 14 OK. The PM re-ran both and each exited 0.
  - Codex full suite: 5019 passed, 28 skipped; ruff, format and mypy clean.
  - Record: `tasks/R2_D76_AUDIT_FIXES_TASK.md`, "Post-D76 GPU G1 and G2".
- **WP10 re-authorization, step 1 (earlier the same day):** BLOCKED before job submission. `correction-serve` correctly refused the stale editor evidence; no job, packet or authorization was created. A copy of `configs/evaluation/wp10-reauth.local.yaml` with 14 listed replacements passes both startup route checks on CPU, so the re-authorization can resume.
- **Still stale:** the WP10 manifest, which needs the re-reviewed authorization (decision 98), and the historical correction blobs.
- **CI:** Windows and Linux CI not_run (decision 84).

## 2026-09-28 WP10 re-authorization, agent-reviewed under user delegation (decision 98)

- **Job.** `r2-tags-mug-reauth-20260928-e` was planned on GPU by Codex under `configs/evaluation/wp10-reauth.local.yaml` (SHA-256 `20356839…`). The profile is threshold 1 and differs from `configs/dev.yaml` only in local paths; cloud was disabled.
  - It reuses the same source bytes and prompt as `r2-tags-mug-20260925044605`.
  - `allow_global_edit` is narrowed to the current policy (`false`).
  - GPU memory was 0 MiB before and after.
- **Review.** The PM reviewed the packet itself: the plan, the audit, the SAM overlay and the policy.
  - The plan is correct: 4 ledger rows covering every word; only `red handle` is violated. The edit is to recolor the handle red and preserve the rest.
  - The single SAM mask covers exactly the handle.
  - The known compound-item planner limit (N044/N045) is accepted and noted.
- **Registration.** Registered via `correction-review-register` at 04:34Z, before the 05:04Z job deadline. The authorization is `auth-r2-tags-mug-reauth-20260928-e` and the reviewer is `agent-pm-claude-opus-5-5-user-delegated-20260928`. The record is `runs/wp10-reauth/tags-mug-20260928-reauth-e/packet/PM_REVIEW.md`.
  - The first registration attempt was refused because the PM had listed the `all`-selector candidate in `accepted_candidates`. The operator path accepts only `one`/`roi` regions there, so the map was restored to empty.
  - Label: agent-reviewed under user delegation, not user-reviewed.
- **Next.** Codex (`task-mukr7bmu-8yee7o`) runs the WP10 `stages`, the VLM concurrency smokes and a fresh manifest, then rebinds.

## 2026-09-28 WP10 re-qualification: BLOCKED by a real FLUX prompt-length defect

- **Job `-e`:** its reviewed authorization was consumed by a plan-review POST without `sam3-serve`. The job ended terminal with `sam_execution_failed`; that was a process mistake, now in LESSONS_LEARNED.
- **Job `-f`:** re-planned with the identical plan and mask, PM-reviewed under decision 98, and registered at 05:02:48Z.
  - Services were started editor-first: the configured 16 GiB free-RAM admission was only met that way. The PM declined to close user applications.
  - The plan-review POST was accepted at 05:13:59Z.
  - The FLUX listener then refused the edit with HTTP 422 `prompt_too_long`: the chat-templated prompt exceeds `FLUX2_MAX_SEQUENCE_LENGTH = 512`, and the client-side guard exempts the managed FLUX listener.
  - No candidate was produced. Verifier input, stages and a complete manifest are not_run, and nothing was rebound.
- **What passed:** the Qwen concurrency smoke (overlap 4.35 s); binding and composition checks (35 and 14 OK); full suite 5019 passed, 28 skipped. GPU memory was 0 MiB afterwards.
- **Finding:** a correction-route-to-FLUX integration defect. The editor instruction is not budgeted for the listener's token limit, and nothing checks the length before the single-use authorization is consumed. The FLUX qualification prompts were short, which hid it.
- **Next:** a CPU diagnosis, Codex `task-mukt4jse-6efrjz`, then a scoped fix task. Any source fix re-stales the editor evidence, so one combined GPU re-run (editor reports plus WP10) follows the fix.

### R2 D3 Attempt 1 — IMPLEMENTING (2026-10-01)

Codex implementer in codex/d3-loaders-20261001 at b677008; decision 106, offline CPU synthetic fixtures only. Configuration impact is recorded in R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md. Existing GGUF behavior and evidence remain distinct; new safetensors routes require independent review and live qualification. No commit/push authorized.
### R2 D3 Attempt 1 — BLOCKED for release (2026-10-01)

Offline source candidate implemented and frozen in codex/d3-loaders-20261001 (HEAD/base b677008). Focused loader/service suites: 374 passed, 6 skipped; D3 synthetic/meta suite: 74 passed; source/evidence-scope suite: 47 passed; Ruff check/format and mypy (151 source files) pass. Single full suite: 5313 passed, 64 failed, 45 skipped, 14 errors, 3 warnings (584.57 s, exit 1). Worktree-local .venv/processor prerequisites are missing; no environment duplication, asset download or baseline rerun occurred. PM must review the frozen manifest/task audit, dispatch independent reviews, resolve the shared-environment test contract and qualify new identities separately. Existing evidence bytes and GGUF artifact identities remain unchanged; affected source-scope evidence is stale and is not rebound. No Git delivery or live inference occurred.
### R2 D3 Attempt 2 — TESTING (2026-10-01)

Repairs are implemented with real tiny pinned tied serialization, unique storage, independent RAM/VRAM/reserve admission and missing guard tests. New safetensors identities are worker-only: listener/factories return qualification_required until P4 qualification tooling supports them. Qwen ComfyUI is refused pending official provenance. Existing GGUF evidence gates remain intact. Historical reports are stale and preserved. CPU/static/mutation results and concrete inventories are being finalized in R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md; no Git or live runtime delivery is authorized.

### R2 D3 Attempt 2 — REVIEWING, CPU/source only (2026-10-01)

D3/evidence-scope/managed-server: 165 passed. Final 18-file regression: 569 passed, 10 skipped, 6 known worktree .venv failures. Configuration/profile selection: 394 passed, 11 skipped. Ruff check/format and mypy --platform win32 src (151 files) pass. All 15 Opus mutants and five Sol mutants killed; refreshed-manifest semantic probes pass. New identities remain worker-only, with qualification_required at served startup pending P4; Qwen ComfyUI is refused. The task completion report has the corrected per-value audit and concrete stale scope/report inventory. Existing GGUF routes will refuse until P4 requalification; no old report or authorization was rebound. Fresh independent reviews are still required. No commit/push/stash/merge or live runtime work occurred.

### R2 D3 Attempt 3 — REVIEWING, CPU/source only (2026-10-01)

Claude Sonnet 5.5 (tier 2, attempt 3) repaired the Sol re-review P1 and the residual P3 items: a stored tied alias is admitted only when its payload bytes equal the canonical tensor (`tied_alias_value_mismatch` otherwise); the pinned official FLUX VAE hash is enforced; the early `qualification_required` refusal covers the three route factories; literal classes corrected with an A3 audit. D3/scope/managed-server/private-FLUX 241 passed; 18-file regression 602 passed, 10 skipped, 6 known worktree .venv failures; Ruff/format and win32 mypy clean (151 files); 20 earlier mutants and 19 new mutants all killed. Stale-evidence scopes unchanged. Fresh independent reviews are still required; no live load, GPU, provider call, download, commit or push occurred.

### R2 D3 Attempt 4 — REVIEWING, CPU/source only (2026-10-01)

Claude Sonnet 5.5 (tier 2, attempt 4, final tier-2 slot) answered the Sol re-review of Attempt 3: a stored tied alias containing NaN is refused with `tied_alias_nan_payload` (the pinned loader ties only when `torch.equal` holds), by a streamed BF16/F16/F32 scan that carries bytes across chunk boundaries; the Qwen package now verifies the approved F32 VAE pin (size plus streaming SHA-256) and refuses any other VAE until P4. Both reviewers are required for Attempt 4. No live load, GPU, provider call, download, commit or push occurred. Test counts, mutants and the manifest are in the D3 task report.

## R2 D5 Attempt 1 — BLOCKED (2026-10-01)

Dedicated Linux subreaper supervisor selected for managed editor compute and
FLUX/Qwen HTTP ownership. No cgroup prerequisite or polling fallback. Configuration
impact is recorded before runtime edits in `R2_D5_LINUX_CONTAINMENT_TASK.md`.
Final mock contracts: 28 passed/four Linux skips; focused aggregate 167 passed,
six skips and one native-launcher deselection. Ruff check/format and mypy for
win32/Linux pass. Exactly one full CPU suite failed: 5264 passed, 64 failed,
47 skipped, 14 errors, three warnings. Missing worktree `.venv` / prefix equality
and absent Qwen processor artifacts block acceptance; no install, artifact copy
or validation bypass occurred. Candidate is frozen for PM review in
`.tmp/review/candidate-manifest.json`; complete inventory and configuration audit
are in the D5 task. Linux real-process/GPU evidence remains `not_run` (decision
105); native Windows acceptance and independent Sol/Opus review remain required.

## R2 D5 Attempt 2 — IMPLEMENTING (2026-10-01)

Two Attempt 1 reviews returned NOT READY. The Attempt 2 plan and configuration
impact precede runtime edits. Failed-launch proof, retained guardian ownership,
bounded diagnostics/deadlines and surviving mutants are being corrected. No
Linux live or release acceptance claim; PM owns re-review and integration.


## R2 D5 Attempt 2 concrete stale inventory (2026-10-01)

These concrete paths are referenced by tracked dev/private/Qwen example profiles.
Their affected source scopes are stale on Windows and Linux after D5. This is a
binding/source inventory, not replay validation of ignored reports. Retain bytes;
fresh qualifications and independently revalidated downstream approvals are
required before adoption. No report, digest, profile binding or authorization is
rebound. FLUX/SDXL direct base source scopes are unchanged by D5 (their composed
routes still depend on stale service/HTTP/served evidence).

| Affected scope | Concrete report paths relative to project root |
|---|---|
| SDXL service | `runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` |
| FLUX service | `runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json`; `runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json` |
| Qwen base | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json`; `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json`; `runs/r2-wp4-qwen-base-reference-v2/qwen21-qualification.json` |
| Qwen service | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json`; `runs/r2-wp4-qwen-service-reference-v2/qwen21-service-concurrency.json` |
| FLUX private HTTP | `runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json` |
| Qwen private HTTP | `runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json`; `runs/r2-wp4-qwen-http-reference-v3/qwen21-http-qualification.json` |
| Served micro-batch / capacity-one | `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` |

Known concrete downstream authorization artifacts (historical; already terminal or
previously stale, and not reusable after D5):

- `runs/corrections/r2-tags-mug-20260925044605/reviewed_authorization-b13e90bf2da9d6dcdb990b002b709496e968c69f3d48cc8b1fee46f494c5ada7.blob`
- `runs/wp10-reauth/tags-mug-20260928-reauth-e/store/corrections/r2-tags-mug-reauth-20260928-e/reviewed_authorization-9c302a6c199d5648122f06698523439a9bdc2898acca77f1b44ef4284cdcca20.blob`
- `runs/wp10-reauth/tags-mug-20260928-reauth-e/store/corrections/r2-tags-mug-reauth-20260928-f/reviewed_authorization-ff92e4157501351ec248d346204af7c7d1f0e7b221168fc7a602a7bca1facd42.blob`

Names/existence were checked read-only in the canonical checkout at those exact
job directories, without opening or hashing the authorization blobs. The e/f IDs
are recorded in prior WP10 PM documentation. The worktree lacks ignored historical
evidence. A complete all-registry dependency census is not_run; PM must inventory
any additional authorizations against current qualified report bindings before
fresh execution. No prior PM review is treated as fresh D5 approval.

Attempt 3 (Sol F6) added the native-mask and C06 FLUX HTTP reports above; both are explicit tracked-profile `http_evidence_path` bindings to the changed HTTP scope, and their downstream approvals belong to the PM census (not_run). Names were taken from tracked profiles only.

Other Linux paths still use process groups: base FLUX qualification (`flux2_smoke`), `editor_smoke`, `sam3_process` and Qwen acquisition (`qwen21_acquisition`). D5 does not claim containment proof for those paths.


## R2 D5 Attempt 2 final gates — BLOCKED (2026-10-01)

Source corrections are complete and ready for PM-managed fresh independent
re-review. Final focused selection: 203 passed, seven skipped, one native Windows
launcher failure (absent worktree .venv), 60.31 seconds. All 47 hash-scope checks
pass. Ruff check/format, flake8 and both mypy platforms pass. Final copied-source
reviewer sets: Sol nine assertion kills/one equivalent survivor; Opus 21 assertion
kills/three equivalent survivors; additional errno-guard mutant killed; baseline
passed and no timeout/apply errors. Both failed-launch probes are false/false.
The task includes the full per-finding report, configuration audit and handoff;
the 24-file SHA-256 manifest is refrozen. No full-suite repeat or Git publication.
Linux real processes/CI, live qualification and complete registry census remain
not_run. Retained D-state ownership limitations are explicit in N050.


## R2 D5 Attempt 3 final gates — BLOCKED (2026-10-01)

Attempt 3 (Claude Sonnet 5.5, `sonnet-implementer-high`, tier 2 attempt 3) closed
Opus P1-A/P3-A/P3-B and Sol F1-F6 and is ready for PM-managed fresh independent
re-review. The caller-side proof is now a permanent latch (a later `done` never
recertifies a failed stream); guardian cleanup reports its first error even after
ECHILD; pre-launch EOF and setup refusal require ECHILD; stop and wait share one
absolute deadline; pre-spawn editor failures recover like Windows while an
unverified or unexpected post-spawn failure stays unhealthy; interrupts are
re-raised unchanged after verified cleanup. Focused selection (ownership, FLUX,
Qwen, hash scopes, editor process, local editor): 335 passed, 8 skipped, 14 failed;
all 14 failures are the absent worktree `.venv` (13 editor-process cases and the
native Windows launcher test). The ownership file alone is 179 passed, 6 skipped;
all 47 hash-scope checks pass. Ruff check/format, flake8 and both mypy platforms
pass. Mutants: baseline passed, 50 assertion kills, four agreed equivalent
survivors, no timeouts. Reviewer probes fail closed. The task file holds the
per-finding report, configuration audit and handoff; the candidate manifest is
refrozen. A `.venv` junction was tried and rejected by project path containment, then
removed. Linux real processes/CI, live qualification and the registry census remain
not_run; a latched owner requires a service restart (availability tradeoff in N050).


## R2 D5 Attempt 4 final gates - BLOCKED (2026-10-01)

Attempt 4 (Claude Sonnet 5.5, `sonnet-implementer-high`, tier 2 attempt 4, the final
tier-2 attempt) answers the fresh GPT-6.1 Sol re-review of Attempt 3 (NOT READY, 24
hashes intact; the Opus re-review of Attempt 3 was skipped to save usage). N1 (P1): the
guardian inherits the service's host GPU lease descriptors, so a restart racing a
still-reaping guardian fails closed with the existing `GpuLeaseConflictError` or
bounded `GpuLeaseTimeoutError`; the lease releases by close only once shared, Windows
shares nothing, and only services with a `gpu_sharing` profile get the exclusion. N2
(P2): reply kinds are tracked per request and `ids`, `stopping` and `ready` frames
have strict schemas, so an unexpected kind or an invalid id list latches permanently.
N3 (P2): alive-on-latch handling is limited to the Linux owner; Windows `WAIT_FAILED`
propagates. Focused selection (ownership, lease, FLUX, Qwen, hash scopes, editor
process, local editor): 391 passed, 9 skipped, 14 failed; all 14 failures are the
absent worktree `.venv` (13 editor-process cases and the native Windows launcher
test). Ownership plus lease alone: 235 passed, 7 skipped; 47 hash-scope checks and 147
editor-service consumer tests pass. Ruff check/format, flake8 and both mypy platforms
pass. Mutants: baseline passed, 71 assertion kills (21 new for N1-N3), four agreed
equivalent survivors, no timeouts. Probes fail closed. The stale Attempt 2 harness
reruns are superseded by `.tmp/a3/a4-mutants.py`. `gpu_lease.py` and
`editor_service.py` were already in stale evidence scopes. The task file holds the
per-finding report, configuration audit and handoff; the candidate manifest is
refrozen with 27 files. Linux real processes/CI (including the new lease inheritance
test), live qualification and the registry census remain not_run. Attempt 4 goes to
fresh Sol and Opus re-reviews; after this the ladder passes to Opus if they fail.


## R2 D5 Attempt 5 final gates - BLOCKED (2026-10-01)

Attempt 5 (Claude Opus 5.5, `opus-implementer-high`, tier 3 attempt 1 of 3, effort
high) answers the fresh Sol and Opus reviews of Attempt 4 (NOT READY, 27 hashes intact,
verified before editing). A4-N1 (P1): the HTTP runner guardians are lease custody roots.
Each lease-holding compute guardian deposits `SCM_RIGHTS` lease duplicates with the
root before launching compute and withdraws them only after its own ECHILD. An
orphaned deposit is closed only after the root's own ECHILD, so killing an inner
guardian no longer releases the GPU early. A4-N2 (P1): frame `kind` is type-checked
first, any classifier exception latches, and pre-launch refusal and `done` key sets are
exact. A4-N3 (P2): the guardian exits 1 after reaping whenever supervision or cleanup
failed, an unexpected pre-launch child existed, or a refusal was undelivered. A4-N4
(P2) and Opus P3-1: lease descriptors 0-2 are refused at binding, spawn and guardian
argument parsing. Opus P3-2: Linux refuses known network lease directories and fails
closed on an unreadable mount table. Opus P3-3: N050 wording and headings fixed. The Sol
appendix poll lock is now bounded by the kill deadline. Ownership plus lease: 404
passed, 12 skipped. The focused set with FLUX, Qwen and hash scopes: 535 passed, 14
skipped, 1 failed (the known native launcher test without a worktree `.venv`). Hash
scopes: 47 passed. Consumers: 147 passed. Editor-process and local-editor tests: 25
passed, 13 failed (all the absent `.venv`). Ruff check and format, flake8 and both mypy
platforms pass. Mutants: 121 entries, both baselines passed, 115 assertion kills
including all 44 new mutants, the four agreed equivalents unchanged, no timeouts or
apply errors. The author probes all fail closed. Both archived A4 reviewer probes were
run statement by statement; the remaining non-failing sections are explained in the task
file. Windows Job paths, `sam3_process_ownership.py` and `editor_worker.py` match base.
The candidate manifest is refrozen with the same 27 files. Linux real processes/CI
(including the four new custody and closed-stdin tests and the mount-table test), live
qualification and the registry census remain not_run. Next: fresh Sol 6.1 and Opus 5.5
review.

D2 Attempt 4: REVIEWING; Attempt 3 review repairs complete (per-run nonce palette, per-call ledger-row binding, POSIX ledger path, client and probe preflight); 482 passed/1 Windows skip; Ruff/format/Windows mypy passed; 79 of 81 adapted Sol/Opus and new Attempt 4 mutants killed (n5, n6 equivalent by construction); no paid calls or canonical ledger access. Superseded Attempt 3 line: REVIEWING; Attempt 2 re-review repairs complete (per-slot interventions, zero-cost preflight, portable loader pending user review, atomic provisioning); 404 passed/1 Windows skip; Ruff/format/Windows mypy passed; 45 of 47 adapted Sol/Opus and new Attempt 3 mutants killed (two redundant loader guards are equivalent by construction); no paid calls or canonical ledger access. Superseded Attempt 2 line: P1/P2/P3 repairs complete. 367 passed/1 Windows skip; D2/scope 110 passed; Ruff/format/Windows mypy passed. Four Sol and 18 Opus mutants killed (m18 supplemental); legacy budget probes and changed rollback source refused. 24-file candidate refrozen; fresh independent reviews, PM integration/full/CI/live gates pending. No paid calls or canonical ledger access.

## D2 Attempt 8

REVIEWING: N2/N3 primary-exception repair, N1 SQLite wording and P3-2 D2 loader guard complete; 537 passed/1 Windows symlink skip, Ruff and win32 mypy pass; 46 original + 17 adapted + 13 new mutants killed, 2 historical equivalents, control 15 passed. Host comparison unchanged; P3-3 remains a documented residual. Six-call allowance untouched; fresh independent review pending. See R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md.

## 2026-10-01 B3 TLS qualifier Attempt 1

IMPLEMENTING in codex/b3-tls-qualifier-20261001 at 87b5ee5. Configuration impact and plan are in
R2_B3_TLS_QUALIFIER_TASK.md. Existing CA/key/endpoint/listener configuration drives the test-only qualifier;
normal reports keep their format. CPU checks and independent reviews remain pending. P3-A2-3 is out of scope.

### B3 TLS qualifier Attempt 1 final checkpoint

BLOCKED on the mandatory full CPU suite, with candidate implementation frozen for review.
Focused qualifier/evidence/import-closure: 267 passed; nine corrective regressions passed.
Ruff check/format (src/tests) and mypy (150 files) pass. Exactly one full run: 5276 passed,
64 failed, 14 setup errors, 45 skipped, 3 warnings. Existing CLI/worker paths require the
absent worktree .venv, and approved Qwen processor metadata is absent. A single editor
process reproduction confirms the missing .venv path; no launcher bypass, duplicate
venv, install or test skip was added. Full failures/IDs are in .tmp/full-suite.log and
R2_B3_TLS_QUALIFIER_TASK.md. PM must resolve prerequisites/scope and obtain full acceptance;
fresh Sol 6.1 / Opus security review and all GPU/provider/live quality gates remain not_run.
Candidate manifest: .tmp/review/candidate-manifest.json; no Git mutation. P3-A2-3 unchanged.
## 2026-10-02 P3-A2-3 CA block

`codex/ca-block-20261002`, based on `c5d3ad0`, is REVIEWING Attempt 2 after Sol's reproduced outward-junction P2. Lexical-plus-resolved path checks and fixed-error device-path refusal are implemented; deployment wording reflects the precise private roots. Focused tests passed (262 passed, 3 symlink skips); Flake8, full `ruff check`/format check and mypy passed; three final targeted copied-source mutants were killed. Hard-link/copied-file provenance and nested `.tmp/<run>/<sub>/.secrets` remain out of scope. Full suite, Linux, live providers/GPU and Git delivery are `not_run`. Automatic approval review blocked removal of 192,948,018 logical bytes of task-owned scratch under `.tmp/ca2`; no processes use it. See `R2_P3A23_CA_BLOCK_TASK.md` and `.tmp/ca2/candidate-manifest.json`; Attempt 1 manifest remains `.tmp/ca/candidate-manifest.json`.

P3-A2-3 Attempt 3: IMPLEMENTING (Codex CLI, gpt-6.1-sol, high, tier 2 attempt 1).
Fix list: reproduced trailing-space/dot P2, project/active outward-junction R1,
and short-name/stream identity assessment. Prior candidate manifests remain intact.
Configuration impact and plan: `.tmp/ca3/task-brief.md`; frozen handoff pending.

P3-A2-3 Attempt 3 author outcome: REVIEWING. 280 passed/4 skipped; required Flake8,
Ruff check/format over src/tests/scripts and one mypy passed; six valid changed-line
mutants killed. Completed audit/self-review in R2_P3A23_CA_BLOCK_TASK.md. Chained
manifest `.tmp/ca3/candidate-manifest.json`; no publication. Cleanup rejected by
policy: zero bytes reclaimed, 211,020,468 logical bytes remain in six ca3 scratch
trees; exact paths in `.tmp/ca3/cleanup-result.json`. Fresh delta reviews and PM
integration remain pending; Linux/live/full suite not_run.

P3-A2-3 Attempt 4: IMPLEMENTING (gpt-6.1-sol, medium, tier 2 attempt 2).
Configuration impact complete before runtime edits. Only F1, Note 1 and F2 wording
from the PM fix list; prior attempt remains uncommitted and evidence intact.

P3-A2-3 Attempt 4 author outcome: REVIEWING. F1 and Note 1 fixed; F2 recorded
as PM residual pending user review. 284 passed/4 skipped, both platform mypy
checks pass (153 source files each), corrected lint passes, three mutants killed.
Initial lint failure/correction-only reruns recorded in task file (run-once deviation).
Configuration audit and chained manifest: .tmp/ca4/candidate-manifest.json.
Cleanup policy-blocked: 371,941,606 bytes remain in six ca4 trees; zero reclaimed.
No publication; independent delta review and PM acceptance pending.

R2 D6 Attempt 2: IMPLEMENTING. One PM-triaged P2 list; Configuration impact complete in .tmp/d6a2/task-brief.md. Existing uncommitted b35d2ab candidate; no publication.

R2 D6 Attempt 2 author outcome: REVIEWING. OPUS-F1 and SOL-F1/F2 fixed; 288 tracked cases have passing CPU/replay evidence, required lint/format and win32/linux mypy pass, eight targeted mutants killed with copied origins. Exact audit/self-review and run-once correction history are in R2_D6_COMPOSITE_RULES_TASK.md. Chained .tmp/d6a2/candidate-manifest.json; no publication. Fresh Sol/Opus delta reviews and PM integration remain pending; old reviewer probes superseded.

D6 Attempt 2 cleanup: automatic approval review rejected the containment-checked request before execution (blocked by policy). Zero bytes reclaimed; 390,081,058 bytes in 205 owned paths remain, exactly inventoried in .tmp/d6a2/cleanup.json. No retry. All owned processes exited.

## R2 D7a (2026-10-02)
IMPLEMENTING in codex/d7a-knowledge-20261002; backend only, approved decision 114. Required configuration inventory and execution plan recorded in R2_D7_KNOWLEDGE_MUTATIONS_TASK.md. No live qualification or Git publication authorized.

R2 D7a attempt 1: REVIEWING. Backend ready for fresh Sol 6.1 and Opus 5.5 review: 335 focused passes, 6 Windows symlink skips, one passing operation-hash golden delta, 10/10 targeted mutants killed; flake8/Ruff/format and win32/Linux mypy passed. Configuration audit and D7b wire shapes are in the task and docs/knowledge-platform.md. Candidate manifest and concise handoff are under .tmp/d7a. Cleanup command was blocked by execution policy: 0 bytes removed, 431 retained paths (~378.81 MiB) inventoried in .tmp/d7a/cleanup.json. No commit/push or live qualification; affected runtime evidence hashes are stale.

## 2026-10-02 R2 D7a Attempt 2

IMPLEMENTING the single PM-triaged fix list from both Attempt 1 reviews. The conservative loser-reference refusal is a PM decision pending user review; cascade remains an alternative policy. Attempt 2 scope/configuration impact and plan are recorded in R2_D7_KNOWLEDGE_MUTATIONS_TASK.md. No publication or live requalification.

Attempt 2 update: TESTING. Runtime fixes and 17 tracked regression cases implemented; initial 4 fixture errors were corrected to respect the unchanged nested-version contract. Serial focused knowledge/evidence suite is running. No new runtime setting or profile change; audit delta covers graph/evidence checks, scan metadata and protocol refusals.

Attempt 2 final: REVIEWING. All PM fixes implemented; 352 focused CPU/unit/mock passes, 6 Windows symlink skips; five required static gates pass, six new-line copied mutants killed, model/protected-path invariants pass. No configuration/profile/model/hash change in this delta. See task audit and .tmp/d7a2-final.md; .tmp/d7a2/candidate-manifest.json chains to Attempt 1. Scratch cleanup rejected by policy before execution: 254 retained targets, 205761839 bytes, 0 reclaimed; exact inventory in .tmp/d7a2/cleanup.json. Fresh independent delta review, PM policy review/integration and cleanup remain pending; no publication/live qualification.

## R2-D2 diagonal-two attempt 1 (2026-10-02)
IMPLEMENTING: CPU-only two-call experiment revision. Never qualifies a route; no profile change, live call, secrets access or runs edits. Detailed plan/configuration impact: R2_D2_GEMINI_REFERENCE_EVIDENCE_TASK.md, Attempt 1.


## R2-D2 diagonal-two attempt 1 completion (2026-10-02)

REVIEWING: CPU/source candidate ready for independent review. All 344 existing focused
cases passed; the corrected/expanded experiment delta passed 37 cases (381 unique final
cases). Flake8, Ruff, format and win32/linux mypy pass; 7/7 focused copied-source mutants
killed with import origins asserted. Four-reference requests/instructions match base
8ea46e2 exactly. Configuration audit and PM runbook are in the task's Attempt 1 section.
The new report never qualifies a route. Independent fresh Sol 6.1 and Opus 5.5 review,
PM integration/CI and live/visual checks are not_run. No provider, profile, live ledger,
secret or Git publication action occurred. Owned scratch reclaimed about 535 MiB with no
delete failure. Manifest: .tmp/d2x/candidate-manifest.json; handoff: .tmp/d2x-final.md.

R2-D2 Attempt 2: REVIEWING. Three tracked tests (four cases) close F1-F3; 314 requested tests pass, all static checks and both mypy platforms pass, 3/3 copied-source mutants killed with origin asserted. Failure label and runbook wording fixed. See task Attempt 2, .tmp/d2x2/candidate-manifest.json and .tmp/d2x2-final.md. Fresh delta review and PM integration/live steps pending; no live calls or publication.
Attempt 2 cleanup: automatic approval review rejected scratch deletion (blocked by policy); 535,359,182 bytes remain, 0 reclaimed. PM cleanup list: .tmp/d2x2/cleanup.json.

## R2 pre-P4b residuals: Attempt 2 delta review (2026-10-02, PM)
REVIEWING. Attempt 2 manifest verified (13 entries, 0 mismatches, chained to Attempt 1). Fresh GPT-6.1 Sol and Opus 5.5 delta re-reviews launched in parallel (two heavy jobs at most). The one worktree-only failure (operator CLI test needs the project `.venv`) is an environment guard and is covered by the PM full suite on main.

PM test-hygiene fix on main (P3, test-only): `tests/unit/test_correction_review_operator.py::test_operator_review_registers_only_current_exact_evidence` wrote one synthetic run (`source.png` plus a scripted VLM audit text) under the real `runs/operator-tests/` per session and never removed it. Its outer `finally` now asserts the directory is a direct child of `runs/operator-tests/` and removes it. Verified: 2 passed, and no new directory remained. Ruff, format and flake8 are clean. It joins the integration batch and gets one fresh reviewer.

Pending user decision: 280 leftover synthetic directories from that test exist on main under `runs/operator-tests/` (557 files, about 0.31 MiB, 2026-09-23 to 2026-10-02). They are test output, not evidence, but they sit under `runs/`, which the rules protect, so the PM has not deleted them.
Attempt 2 delta review triage (PM): the reviews split. Sol 6.1 found it READY with no findings. Opus 5.5 found it FAIL, with OPUS2-F1 (P2, reproduced) and W1 (P3 wording).
- **F1, confirmed by the PM against the code.** The narrowed pre-review catch dropped `CorrectionRuntimeError`, which is how `load_request_assets` refuses one route's inputs (cloud disallowed by policy, unusable reference bundle, binding deadline). So a cloud-then-local profile parked a valid request as `planning_outcome_ambiguous`, and the budget refusal evidence was lost. Sol's READY verdict missed this, which is a review miss. **Fixed directly by the PM** (one-line catch plus tracked regressions):
  - focused tests: 20 passed;
  - the mutant restoring the narrowed catch failed 4 tests and was killed;
  - lint and mypy are clean.
- **W1: wording fixed by the PM.**
- **Ladder accounting.** Tier 2 Sol used its 2 attempts. The PM's fix is not an implementer attempt.
- **Next:** a fresh Sol 6.1 and a fresh Opus 5.5 final delta review (manifest `.tmp/resid3/candidate-manifest.json`, which also covers the operator-test hygiene fix). Then commit, merge, run the full suite once, push once and read CI once.
## Integration full suite after the residual merge (2026-10-02, PM)
Canonical suite on main at merge `883beda`: **2 failed, 7068 passed, 47 skipped** (29 min 20 s).

- **Failing tests:** both come from one cause.
  - `test_qwen_prompt_preflight.py::test_selected_registration_and_import_refuse_before_registry`;
  - `test_qwen_prompt_mutations.py::test_copied_source_controls_pass_with_asserted_origins`, which replays the first test.
- **Cause:**
  - Residual Attempt 2 removed `AttributeError` from `_qwen_route_budget_fits`'s catch (intended).
  - That exposed `_qwen_reference_sizes`, which reads `support_request.evidence` before checking whether any reference is ordered.
  - `SupportAssemblyRequest.evidence` may be None. So a reference-free Qwen plan could be refused as a prompt budget failure at registration or import: a latent P4a defect, PM severity P3.
  - These tests need the processor under `models/`, so they skip in worktrees. Neither the implementer nor the four reviewers ran them (lesson recurrence).
- **PM fix:**
  - an early `return ()` when no reference is ordered;
  - a tracked test `test_qwen_budget_measures_a_reference_free_plan_without_reference_evidence`.
- **Checks:**
  - the three affected files: 63 passed, 1 symlink skip;
  - a mutant replacing the guard was killed;
  - ruff, flake8 and mypy (win32 and linux) are clean.
- **Review:** one fresh Sol 6.1 reviewer (P3 code fix).
- **Full suite not rerun:** the change is a one-line guard and the affected files were run. The CI run on Windows and Ubuntu runs the full suite on the pushed bytes.
- **Operator test hygiene verified:** `runs/operator-tests/` still held 280 entries after the suite, so the test left no new directory.
## User decision 117 (2026-10-02, user back)
1. **Delete the synthetic operator-test leftovers.** Done. The PM removed exactly the 280 `runs/operator-tests/<12hex>-<8hex>` directories (each held only `source.png` and a scripted VLM audit text; 0.31 MiB). `runs/operator-tests/` is now empty.
2. **The PM may reset permissions on the locked Codex scratch directories under `.tmp/`.** Attempted: `icacls` and `takeown` are denied in the non-elevated session, and the PM does not elevate. The user is given one elevated PowerShell command for exactly these paths:
   - `.tmp/review/refree-sol61`
   - `.tmp/worktrees/d2x-20261002/.tmp/review/d2x-sol61/pytest-delta`
   - `.tmp/worktrees/d2x-20261002/.tmp/review/d2x-sol61/pytest-probes`

Status at the user's return: CI run 36980766883 for `9ba3ae3` is in progress, and P4b (Sonnet 5.5) is at stage 1 of 13 (SDXL base).
## User decision 118 (2026-10-02): CI time and quota
- **Facts:** the user asked why CI is slow. Last run (`9bd5c24`): tests took about 20 minutes on Ubuntu and about 47 on Windows. About 7,100 tests run serially on 2-core private-repo runners. Coverage tracing adds time, and Windows process start-up and file I/O are slower.
- **Approved: all four options.**
  - A: measure the slowest tests (`--durations=30` in CI; local suites may add `--durations=40`).
  - B: `pytest-xdist==3.8.0` with `-n 2` on CI.
  - C: Ubuntu on every code push and pull request; the Windows leg (with Ubuntu) only through a manual `workflow_dispatch` at milestones and before a release.
  - D: coverage on Ubuntu only.
- **Changes:**
  - `.github/workflows/cpu-ci.yml`;
  - `requirements-dev.txt`;
  - the AGENTS.md and CLAUDE.md section 4 CI sentence (still byte-identical);
  - `docs/dependencies-and-environments.md`.
- **Evidence safety:**
  - no evidence scope binds `requirements-dev.txt`; only `requirements-editor.txt` and `requirements-flux-private-eval.txt` are bound;
  - `MANIFEST.json` is the historical 2026-09-19 release manifest, and nothing verifies it.
- **Pending:**
  - Push after CI run 36980766883 finishes.
  - The local `.venv` gets pytest-xdist after P4b finishes; installing it now would touch an environment P4b is using.
  - Windows xdist safety is first proven by the next milestone dispatch.- User clarification (2026-10-02): run the Windows CI leg whenever a feature is complete, for example a P-phase or task that has been accepted and integrated, and before a release. The wording in the workflow, AGENTS.md, CLAUDE.md and the docs is updated to match.
## Post-integration cleanup (2026-10-02, PM)
- **CI run 36980766883** for `9ba3ae3`: **green** on Windows (37 min) and Ubuntu (24.5 min).
- **Push.** `fd70939` (decision 118) pushed. Run 36984412029 is Ubuntu only, as intended, and is the first xdist `-n 2` run.
- **Archive.** 88 cited reports (handoffs, review markdown, candidate manifests) from every worktree are archived under `.tmp/pm-archive/worktrees-20261002/`.
- **Junctions.** The two d7b junctions (`frontend/node_modules`, `frontend/.cache/playwright-browsers`) were unlinked without following them. Both targets in the main checkout are intact.
- **Worktrees.** All 11 registered worktrees were removed or pruned. Every branch was already merged into main.
- **Branches.** 20 merged local branches were deleted with `git branch -d`. The unmerged `d62-flaky-tests` is kept. Unregistered scratch directories under `.tmp/worktrees/` (including `d62-flaky`) were purged as `.tmp` scratch.
- **Space.** About 0.80 GiB reclaimed from `.tmp/worktrees` (1.69 GiB before). Locked Codex directories of about 0 bytes remain, because they need an elevated takeown (decision 117). The elevated command now covers `.tmp/worktrees` and `.tmp/review/refree-sol61`.
## CI run 36984412029: first xdist run (Ubuntu only, `fd70939`)
- **Result: 1 failed, 6956 passed, 161 skipped in 10 min 14 s.** The serial Ubuntu run before it took 21 min; the skip count is unchanged at 161. xdist halves the Ubuntu test time.
- **Failure:** `test_editor_process.py::test_crash_corrupt_oom_and_hang_are_reaped_then_recover[crash-EditorWorkerProtocolError]`, with `Linux ownership configured total deadline expired`. The shared `FixtureProcess` gives the Linux guardian only `shutdown_seconds=0.1` plus `kill_seconds=0.5` to reap. That expired on a 2-core runner shared by two xdist workers. Every serial run passed.
- **PM fix (test-only, P3):** a named `CI_CHILD_CLEANUP_SECONDS = 3.0` for the fixture's `kill_seconds`. It is an upper bound only, and production values come from the profiles. Windows: 23 passed; lint is clean.
- **Next:** one fresh Sol 6.1 reviewer, then push. The next Ubuntu run proves the Linux path.- **Sol 6.1 review of the fix: approved**, no P0-P2. Sol's own Windows run hit a reviewer-harness TypeError and is not candidate evidence; the PM's run had 23 passed. Three P3 notes are reasoned, not reproduced, and are investigated only if Linux CI fails them:
  - `test_sam3_process.py:84-85` (fixture cleanup waits);
  - `test_linux_process_ownership.py:4158` (deposit-queue refusal, intentionally tight);
  - `test_editor_service.py:385` (sibling-deadline batch timing).
## CI run 36986577337 (`31c4cb7`, Ubuntu, xdist): 2 failed, 6955 passed, 161 skipped (19 min 22 s; slower runner)
- **Failures:** two other `test_editor_process.py` cases, both Linux guardian timing under xdist:
  - `test_transient_process_reaps_each_generation_and_recovers`: cleanup unverified;
  - `test_editor_caller_deadline_during_startup_is_deadline_exceeded`: subreaper handshake TimeoutError.
- **Decision (PM, within user decision 118):** widening deadlines test by test is whack-a-mole.
  - New `serial_lifecycle` marker, applied in `tests/conftest.py` to the 6 modules that start real owned child processes (640 tests).
  - CI runs `-n 2 -m "not serial_lifecycle"` (6478 tests), then the lifecycle group on one worker, as all earlier passing runs did.
  - Coverage is appended across both phases, and the final `coverage report --fail-under=85` keeps the gate.
  - The local serial suite is unchanged.
- **Next:** one fresh Sol 6.1 review, then push.- Sol 6.1 review of the serial_lifecycle split: READY, no P0-P2 findings. The selections are disjoint and their union is 7118 tests. The coverage threshold 0 and append behaviour were confirmed from the installed sources.

## CI run 36989688386 (`6782472`, Ubuntu): GREEN
- **Results:**
  - parallel phase: 6329 passed, 149 skipped (18 min 47 s);
  - serial lifecycle phase: 628 passed, 12 skipped (1 min 19 s);
  - combined coverage 87.78%; job total about 24 min.
- **Honest comparison:** the earlier serial Ubuntu runs took about 21 min of tests (24.5 min job). xdist runs took 10 min 14 s, then 19 min 22 s, then 18 min 47 s. Runner speed varies a lot, so the xdist gain on Ubuntu is not yet proven. The certain quota saving comes from option C: no Windows leg per push.
- **Slowest tests (option A):** the top 30 add up to about 6 min:
  - `test_evidence_hash_scopes.py`: closure-equality mutations, about 14 s each across 10 cases; `top_scope_equals_full_project_import_closure`, about 7 s each;
  - `test_config.py`: two profile tests, 21 s and 11 s;
  - `test_b3_tls_qualifier.py`: copied-source cases, about 12 s each across 5 cases;
  - `test_editor_safetensors.py` and `test_gemini_reference_smoke.py`.
- **Candidate follow-up (P3, not started):** compute the project import closure once per session in `test_evidence_hash_scopes.py`, which would save about 3 to 4 CPU-minutes.
## P4b Attempt 1 result and PM decisions (2026-10-02)
- **Result:** all 13 dev editor reports were regenerated live on `9ba3ae3` under `runs/r2-p4b/20261002-075438/` and bound in `configs/dev.yaml`.
  - The PM reran both checkers on HEAD `6782472`: both exit 0.
  - Teardown: 0 MiB after every run, ports free, no project process left.
- **Qwen 1536x1024 references: N = 3 exceeded the budget.** The reference edit peaked at 6,308 MiB board VRAM against the 6,144 MiB budget, and the HTTP run was refused with a resource-budget error (the record names no limit; VRAM is inferred). The run stepped down to N = 2 (peak 5,754 MiB): all four settings changed together, and the base, service, HTTP and route reports passed. N = 1 was not needed.
- **F2: N = 2 kept** (decision 114 pre-approved the step-down). Four tests that assert N = 3 fail. The agent is updating them so that override tests use a non-default value (1) and the fail-closed cases stay meaningful, and is updating the docs once.
- **F1: plain rerun required.** The bound SDXL service report came from a rerun through an observe-only diagnostic wrapper, after a first attempt failed with no recorded cause. The PM requires a plain documented CLI rerun, about 2 GPU minutes, before acceptance.
- **F3:** the FLUX listener needs 16 GiB of available host RAM. Gate later live runs on about 17.5 GB or more available.
- **F4:** a wrong route id was refused in 11 s, with no GPU use.
- **Next:** the agent's follow-up (F1 and F2), then fresh Opus 5.5 and Sol 6.1 reviews. Then the PM integrates, runs the full suite once, pushes, and triggers the Windows plus Ubuntu dispatch, because P4b counts as a complete feature (decision 118).
## P4b follow-up and PM decision on F1 (2026-10-02)
- **F2 done:** Qwen stays at N = 2. Tests and docs updated: 832 passed in the 21 dev-profile files, 3 of 3 targeted mutants killed, lint and mypy clean.
- **F1 root cause:** the plain SDXL service CLI failed 2 of 2 correctly routed runs (a third used a wrong route id); the wrapper run passed 1 of 1. The most likely cause, reproduced on CPU but not observed live, is a harness race between caller-side cancellation and scheduler-side expiry of the 25 ms deadline request.
  - Both outcomes give the same `deadline_exceeded`, but only the first leaves `rejected = 0`, and `_build_report` and the schema demand 0.
  - Reproduced on the real scheduler on CPU: `runs/r2-p4b/20261002-075438/checks/f1-scheduler-race-probe.{py,txt}`.
  - This is a harness defect, not a service defect.
- **PM decision (conservative, pending user review):**
  - Accept the wrapper-run SDXL service report (`2a38020c...3131`). The wrapper only read state after `service.close`, and the report was built and validated by the unmodified code.
  - No rerun-until-pass.
  - No hash-scoped `src` change now. It would stale every P4b service, private HTTP and served report whose closure includes the changed file. Enumerate that closure before planning the requalification (the SDXL base report, for example, hashes only `editor_smoke.py` and `local_editor.py`).
- **Residual R-F1 (P2, queued for the next requalification batch):**
  - deterministic deadline accounting in the SDXL service harness;
  - a failing-check code in the failure record;
  - a CPU regression test for both orderings.
  - Details: `tasks/R2_P4B_LIVE_REQUAL_TASK.md`, "PM decision on F1".
- **Next:**
  1. Fresh Opus 5.5 and Sol 6.1 reviews of the P4b diff.
  2. Integration with the full suite once, then one push.
  3. The Windows + Ubuntu CI dispatch.
- **P4b reviews (2026-10-02):**
  - Opus 5.5: READY, with P3 notes.
  - Sol 6.1: FAIL on the Configuration audit record only (SOL61-F1). Both agree that the F1 acceptance, the bindings and the tests are sound.
  - The PM fixed every record, doc and claim note directly at integration, including a corrected per-setting audit table.
  - R-F1 is extended with Opus R1: an unlocked cancel/`set_exception` window in `concurrency.py` that can raise `InvalidStateError` (likely P2, unchanged code, queued with R-F1).
  - Details: the task file, "PM triage of the P4b reviews".
- **P4b integrated (2026-10-02):** commit `84bd13d` pushed to `origin/main`. Full suite on main ran once: 7071 passed, 47 skipped, coverage 88.21%, 47:43. ruff, flake8 and mypy (154 files) clean. `pytest-xdist==3.8.0` installed in `.venv` (decision 118). Windows + Ubuntu dispatch run 37018074230 started; the push run on the same ref is cancelled by the concurrency group. Scratch removed; cited logs and reviews are archived under `.tmp/pm-archive/p4b/`.

## User decision 119 (2026-10-02): fix R-F1 now
- **The user chose to fix R-F1 now.** It was not deferred to a later requalification batch.
- **Assignment:** task `tasks/R2_RF1_DEADLINE_ACCOUNTING_TASK.md`, given to Sol 6.1 (tier 2, attempt 1) in worktree `.tmp/worktrees/rf1-20261002` (base `84bd13d`).
- **After acceptance:** the PM requalifies on the GPU only the reports whose hash closure includes a changed file, including the SDXL service report through the plain CLI.
- **The F1 wrapper-report question is therefore moot.** The wrapper-run report stays bound only until that rerun replaces it. The user asked for an explanation of F1, and gave no decision on it.

## User decision 120 (2026-10-02): faster delivery
- **Why:** the user asked why delivery is slow. The PM's answer named the main costs: the local serial full suite (30-48 min per integration), two reviewers on every change, serial GPU runs with cool-downs on the 8 GB laptop, and rework loops.
- **Chosen:**
  - The Ubuntu CI run of each push is now the canonical full suite. Locally the PM runs only lint, mypy and the delta's test files.
  - Two reviewers only for high-risk work; other work gets one fresh, cross-family reviewer.
- **Not chosen:** batching GPU requalification, and local `-n 2`. The local suite stays serial for laptop heat.
- **Applied:** AGENTS.md and CLAUDE.md (byte-identical) are updated.
- **R-F1 still gets two reviewers,** because it is high-risk: shared scheduler and evidence binding.

## User decision 121 (2026-10-02, before the user went away)
- **GPU requalification after R-F1: only the key reports, not all of them.** The PM takes the stale-report list from the R-F1 hash-scope table. It requalifies the reports of the production ordered chain first: the default FLUX route `flux2-klein-images-edit`, then `sdxl-images-edit`, with their service and HTTP reports. It records every other stale report (for example Qwen, which is outside `ordered_service_ids`) as `stale`, pending a later batch. Rebinding must never point at a stale or failed report. Each choice is logged as a PM decision pending user review.
- **If the plain SDXL service CLI still fails for a new reason:** the PM fixes it (assign, review), then reruns on the GPU at most once.
- **Counter semantics:** the PM may change what `rejected` means, or add a counter, provided the result is deterministic, tested, documented and logged as pending user review.

## User decision 122 (2026-10-02): speed up Plan R2
- **Code first, GPU once at the end.** All remaining code work lands first: R-F1, C2 missing-object placement, and the P3 residual bundle. Then a single GPU batch runs: requalification of the FLUX and SDXL key reports (decision 121), D2 (at most 2 Gemini calls), WP10 and the WP8 E2E. Then the P8 Astra audit and the final report.
- **Independent work runs in parallel,** with at most 2-3 agents at once. Right now: R-F1 (Sol 6.1, `.tmp/worktrees/rf1-20261002`) and C2 (Opus 5.5, `opus-implementer-high`, `.tmp/worktrees/c2-20261002`, `tasks/R2_C2_MISSING_OBJECT_PLACEMENT_TASK.md`). The P3 residual bundle starts when a slot frees.
- **Less paperwork:** short task records, and docs, PROJECT_CONTEXT and implementation-notes updated once per integration. Mutants only for high-risk code.
- **Not chosen:** batched reviews.
- **C2 moves from after WP8 to before the GPU batch,** so that the WP8 E2E covers placement.
- **B3 smoke (P6):** if the B3 smoke needs only loopback or TLS on CPU, it runs while code work is in flight; if it needs a GPU, it joins the final batch.

## User decision 123 (2026-10-02): C2 placement semantics
1. **Placement without a named host:** the pipeline may choose the placement itself. Qwen proposes a plausible free or background location. It is validated for no protected overlap, size bounds, and the implied relations and counts; if it fails, it routes to review with a reason code. A named host found by SAM constrains the placement.
2. **Occlusion:** partial occlusion of non-protected content is allowed up to a configurable threshold. Protected regions and objects that another requirement must preserve are never touched.
3. **Qwen budget per placed object:** one call plus one schema repair, configurable, then review. No multi-candidate search.
- Relayed to the C2 implementer. The user also asked that speedups never lower code quality: review, test and audit gates stay unchanged.

## User decision 124 (2026-10-02): run GitHub Actions once
- **No code pushes until Plan R2's code and the GPU batch are done.** Then one push and one Windows + Ubuntu run. Docs-only pushes stay allowed, since they do not trigger CI.
- **Until then:** local integration on main with lint, mypy and the delta's tests.
- **PM choice to keep quality (pending user review):** since no CI will run until the end, the PM runs the local serial full suite once at code freeze, before the final GPU batch. A late failure would otherwise force a hash-scoped fix after the GPU evidence exists.
- **Already running:** dispatch run 37018074230 (P4b) is read once when it ends.
- AGENTS.md and CLAUDE.md are updated (byte-identical).

- **CI for P4b (2026-10-02):** dispatch run 37018074230 on `84bd13d` is green on Windows and Ubuntu, and was read once. P4b is DONE.
- **R-F1 Attempt 1 (Sol 6.1) is READY for review.** Highlights: manifest 13 entries, 0 bad; 8 of 8 mutants killed; lint clean. It reports that 11 of 13 dev reports become stale; only the SDXL and FLUX base reports are unaffected. Fresh Sol 6.1 and Opus 5.5 reviews are launched in parallel with C2 (3 agents at most).

## R-F1 accepted and merged locally; C2 and the P3 bundle in flight (2026-10-02)
- **R-F1: ACCEPTED.**
  - Reviews: fresh Sol 6.1 READY; fresh Opus 5.5 READY with one P3 (a `close()` branch had no test).
  - The PM added the test, which kills the surviving mutant; a fresh Sol 6.1 delta review passed it after a frozen-clock fix.
  - Merged into main as `890e7ad` (branch commit `27eadf0`). **Not pushed** (decision 124).
  - On main: ruff, flake8 and mypy (154 files) are clean, and the 6 delta files give 264 passed, 1 skipped (Linux procfs).
  - As expected, `check_evidence_composition.py configs/dev.yaml` now refuses all 4 listeners and 4 routes as stale (fail-closed) until the final GPU batch.
- **C2 Attempt 1 (Opus 5.5) is done.**
  - Result: 70 tests; 11 of 11 mutants killed; lint and mypy clean; `PLACEMENT_REFINE_V07`; 11 `placement_planning` settings.
  - The block is not yet in `dev.yaml`: absent means `placement_not_configured`, which routes to review.
  - Manifest `.tmp/c2/reports/candidate-manifest.json` (15 entries).
  - Fresh Sol 6.1 and Opus 5.5 reviews are running (high-risk).
  - The author has 7 questions for the PM. **For the user:** whether any profile may set `policy.placement_approval: approved_scope`, because that expands edit permissions. Until the user answers, no profile sets it, so the WP8 E2E routes placements to review.
- **P3 residual bundle:** Sol 6.1, `.tmp/worktrees/p3b-20261002`, base `890e7ad`, `tasks/R2_P3_RESIDUAL_BUNDLE_TASK.md`.

## User decision 124b (2026-10-02, C2)
1. **`approved_scope`:** enable it only in the dev profile, and only after the final GPU batch's live grounding check of Qwen placement passes. Production and h200 keep `review_required`.
2. **Occlusion of unnamed content:** add an occlusion check. The placement call (`PLACEMENT_REFINE_V07` or its successor) also lists other salient objects in and around the proposed region. The same configurable occlusion threshold applies to them. No extra call: it is folded into the single placement call. Its repair still counts against the 1 + 1 budget.
- 2026-10-02 PM: C2 Attempt 1 failed both reviews: Sol 6.1 (7 P2s: count, relation, kept-host exemption, combined occlusion, negation, empty keep boxes, host intersection) and Opus 5.5 (1 P2 plus P3s). The PM merged them into one 12-item fix list, which also carries decision 124b (occlusion of unnamed objects inside the single placement call; `approved_scope` only after the live check) and these PM choices, pending review: anchor-matched host exemption, required `placement_planning` key, and a deadline-budget validator. The list went to the same Opus implementer for Attempt 2 (tier 3, 2 of 4). The PM fixes the F4 wording in `docs/architecture.md` at integration.
- 2026-10-03 PM: the P3 residual bundle (Sol 6.1, attempt 1) is accepted and merged locally; it is not pushed (decision 124). Sol 6.1 and Opus 5.5 both returned READY. The PM fixed Opus P3 F1 (an input refusal masking a budget refusal) with a regression test and two killed mutants, and a fresh Sol 6.1 delta review returned READY. The merged delta tests pass: 408 passed, 3 platform skips. CA F2 is not open: user decision 115 already approved it as a residual, so the bundle's `needs_PM` is closed. **Residuals:**
  - Sol P3: the bare relative POSIX `\\?\UNC\` rewrite;
  - Opus notes N1-N6.
  All 19 affected bound reports were already stale after R-F1.
- **125. WP8 excludes Qwen this time (user, 2026-10-03).** WP8 compares SDXL and FLUX.2 Klein only. The Qwen-Image-2.1 rows are recorded `not_run` (stale evidence, decision 121), and the Qwen chain is not requalified in this batch. Qwen is deferred to a later batch.
- 2026-10-03 PM: the readiness inventory found two items without code. The B3 launcher (P6) is missing, and so is the whole WP8 harness (P7); they are added to the code-first phase (decision 122).
  - **P6:** Sol 6.1 is implementing it. It stopped at a `needs_PM` gate: an idle `service-info` does not report the configured device. **PM ruling** (conservative, pending user review): no producer-contract change. The device is checked with a bounded active-lease observation; if no sample catches it, the outcome is `not_observed`, never a pass.
  - **P7:** Sol 6.1 wrote `tasks/R2_P7_WP8_PLAN.md` (48 slots: 16 case or variant rows times 3 routes). A fresh Sol review is running (decision 90).
  - **C2:** Attempt 4 (the last tier-3 attempt) is in delta review by Sol 6.1 and Opus 5.5.
- **126. C2 kept-host exemption approved (user, 2026-10-03).** Only the anchor host may be partly covered. The relation must be `on` or `in`, the kept item must match the anchor box at IoU 0.9 or more, and the covered part still counts toward the occlusion threshold (20% in dev). Every other kept item gets zero overlap. This closes the PM decision that was pending review.
- 2026-10-03 PM (paused for the user's machine restart):
  - **C2 Attempt 4:** both delta reviews FAIL on narrow count-parser bypasses: `< exactly 3 cats` (Sol) and `doesn't have two cups` (Opus). The tier-3 budget is used, so the next step is one tier-4 attempt (Astra first) to validate the whole quantity prefix and refuse negation contractions.
  - **WP8 plan:** the fresh Sol review is FAIL (the dilation experiment was dropped; references must stay in the reviewed-plan lane). Plan attempt 2 is next.
  - **AGENTS.md and CLAUDE.md** were condensed from 46 KB to 35 KB (`4d709ed`) after a clause-by-clause Sonnet check.
  - **Resume point:** the START HERE section of `PROJECT_CONTEXT.md`.
- **127. Final batch while the user is away (user, 2026-10-03).** After code freeze the PM may run the final GPU batch unattended (SDXL/FLUX requalification, D2 with at most 2 Gemini calls, WP10, B3 live and WP8), one heavy job at a time, about 5 min of cool-down, and at least about 17.5 GB of free RAM. After the GPU batch and the local full suite pass, the PM may push once to `origin/main` and read one Windows plus Ubuntu CI run (decision 124). If C2 ends BLOCKED after tier 4, WP8 still runs: C02 and C05 are recorded truthfully as `review` or `unsupported`, and `approved_scope` stays off. Codex exec sessions started for this project are permanently deleted once no longer needed (never sessions cited in the repository or still running).
- 2026-10-03 PM (after the app restart; the machine itself did not reboot):
  - **B3:** the Sol process died with the app. Its gates were nearly complete (63 passed, 2 platform skips; 6/6 mutants killed; ruff and mypy clean), with two flake8 E301 findings left and no handoff. A new Sol 6.1 exec resumes the same Attempt 1 for the finishing steps only.
  - **C2:** tier-4 attempt 1 (GPT-6 Astra, high) started on the count-grammar fix list.
  - **WP8 plan:** attempt 2 (Sol 6.1, high) started with decisions 125-127 and review findings F1-F2.
  - **Codex cleanup:** 98 finished project `codex exec` sessions deleted (about 280 MB); none was cited in the repository. The running B3 session was kept.
- 2026-10-03 PM (dispatch while the user is away):
  - **B3:** both reviews FAIL (Sol F1 P1 and F2-F4 P2; Opus F1-F3 P2, F4-F5 P3). PM triage merged them into T1-T7 (graceful-stop failure skips forced kill; leader-exited descendants not escalated; device subset rule; abort does not cancel pending jobs; SAM/editor never active in the job flow, fixed with bounded dedicated probes and the editor probe only under `--confirm-live`; `.gitignore` for `data/b3-*` and `configs/b3-*`; tests for three surviving reviewer mutants). Sol 6.1 attempt 2 (the last Sol attempt in tier 2) is fixing the whole list.
  - **C2:** the tier-4 Astra attempt (Attempt 5) reports the grammar fixes done (478 focused cases, 6/6 mutants killed, manifest 43/0). Its scratch `.tmp/worktrees/c2-20261002/.tmp/c2/a5-scratch` (about 74 MB) is ACL-locked by the Codex sandbox; the user removes it elevated (decision 117). Opus 5.5 delta review running; the Sol 6.1 delta review starts when CPU load allows.
  - **WP8:** plan attempt 2 delta review READY (`WP8_PLAN_REVIEW2_SOL61.md`); the plan is on main (`6d63794`). Harness implementation started: Opus 5.5 xhigh, tier 3 attempt 1, worktree `wp8h-20261003`, brief `tasks/R2_P7_WP8_HARNESS_TASK.md`.
- **128. Tier-4 budget raised (user, 2026-10-03).** Tier 4 (with Codex) allows Astra up to 3 attempts and Fable up to 2 attempts, the first model using its whole budget before the other starts (Astra first for code). Claude-only mode keeps Fable at most 2. Applied to C2: the Astra Attempt 5 counts as Astra 1 of 3, so the next C2 attempt is Astra 2.
- 2026-10-03 PM: **C2 Attempt 5 (Astra 1 of 3) FAIL.** Opus FAIL and Sol READY-with-residual report the same reproduced P2: look-alike, split, uppercase or missing apostrophes in a contraction still yield an exact total. PM ruling: an incomplete fix of item (b), so it blocks; Opus residuals R1/R2 (additive phrases and lexical negation give 2) are the same class and join the list. Attempt 6 (Astra 2 of 3) must replace the denylist approach with a closed grammar over the whole requirement (NFKC + casefold; lead, one cardinal, the exact proposal noun phrase, a closed tail list taken from the real C02/C05 forms); anything else is `placement_count_unestablished`. PM decision pending user review: over-refusal is accepted while the C02/C05 paths still pass. Locked Codex review scratch also remains at `.tmp/worktrees/c2-20261002/.tmp/review/c2a5-SOL61` (user removes elevated, decision 117).
- 2026-10-03 PM: **B3 Attempt 2 (Sol 2 of 2) FAIL** on the new T5 probe path only; T1-T4, T6 and T7 verified by both reviewers. PM fix list: U1 editor `/v1/images/edits` needs `Bearer` auth (Opus F1), U2 multipart text parts must omit `Content-Type` (Opus F2), U3 a late editor failure cannot interrupt the wait on an earlier SAM future (Sol F1); plus the inaccurate "inspected locally" audit row. Tier 2 attempt 3 goes to Sonnet 5.5 (`sonnet-implementer-high`). **C2 Attempt 6 (Astra 2 of 3)** reports the closed-grammar fix (769 focused tests, 6/6 mutants, manifest 43/0); Opus delta review running, Sol review queued for CPU load. More ACL-locked Codex scratch for the user's elevated cleanup: `.tmp/worktrees/c2-20261002/.tmp/c2/a6-scratch` and `.tmp/worktrees/b3l-20261003/.tmp/review/b3la2-SOL61`.
- 2026-10-03 PM: **B3 launcher accepted and merged locally** (`a9729ce`; not pushed, decision 124). Attempt 3 (Sonnet 5.5, tier 2) fixed U1-U3; fresh Sol 6.1 and Opus 5.5 delta reviews both READY. PM integration on main: ruff, format, flake8 clean; CI-configured mypy clean (155 files); `test_b3_cluster_smoke.py` 124 passed, 2 platform skips. **Residuals (P3, recorded, no attempt):** Opus N1 (no tracked test that the abort event wakes the post-window wait; reviewer probe P2 shows the code is correct) and N2 (no tracked `jobs_timeout` case; probe P1 shows it correct); the monitor enforces the larger probe deadline; no child-crash re-poll after the sampling window; Attempt 1-2 Opus notes. Live B3 runs in the final GPU batch.
- 2026-10-03 PM: **C2 Attempt 7 (Astra 3 of 3) FAIL.** V1-V3 confirmed by both reviewers; both reproduce A7-F1 (P2): group identity uses plain casefold while binding uses NFKC, so `cup` + `ｃｕｐ` (new) or `cups` / `the cup` (older review miss) form two groups and authorize 4 cups. Attempt 8 goes to Fable 5.1 (tier 4, Fable 1 of 2): one canonical noun-phrase identity for grouping and every target comparison, plus completing the closed function-word classes. **PM decisions pending user review:** residuals N-A (open-class negative words repeated inside a certified target or ENTITY), N-C (compound targets such as `soda can` or `double bed` go to review), R-B (Cyrillic look-alikes in NEGATIVE) and N2 (`2²` → 22) stay documented, not fixed. More locked scratch: `.tmp/worktrees/c2-20261002/.tmp/c2/a7-scratch`, `.tmp/review/c2a6-SOL61`, `.tmp/review/c2a7-SOL61`; `.tmp/worktrees/b3l-20261003/.tmp/review/b3la3-SOL61`.
- 2026-10-03 PM: **C2 Attempt 8 (Fable 1 of 2) FAIL.** W1/W2 confirmed by both reviews. PM fix list for Attempt 9 (Fable 2 of 2, the last tier-4 attempt): X1 merged proposals piggyback on a sibling's requirement (`any` at `observation_audit.py:1928`; Opus A8-F1); X2 group identity strips possessive and demonstrative determiners, so `his two cups` / `her two cups` authorize 2 instead of 4 (Sol F1); X3 irregular, `-ies` and `-ves` plurals escape same-object detection, so C05 plus "the child is smiling" authorizes 4 children (Opus A8-F2, pre-existing; fixed now because the live C05 run is exposed). **PM decision pending user review:** a pronoun-only requirement will refuse after X1; possessive/demonstrative collisions refuse to review.
- 2026-10-03 PM (usage limit reached; resume point): **C2 Attempt 9 (Fable 2 of 2)** reports X1-X3 fixed (952 focused tests, 5/5 mutants, manifest 43/0, scratch removed). **Next:** fresh delta reviews by Sol 6.1 and Opus 5.5 (derive the prompt from `.tmp/pm-scripts/c2-a8-review-prompt.md`); if they FAIL, C2 is BLOCKED and WP8 runs the BLOCKED branch (decision 127). **WP8 harness** (Opus 5.5 xhigh, worktree `wp8h-20261003`) was still running at the limit; read its handoff in the brief file and verify `.tmp/wp8h/reports/candidate-manifest.json` before review. B3 is merged locally (`a9729ce`). Nothing pushed.
- 2026-10-03 PM: **C2 accepted and merged locally** (`c817263`; not pushed). Attempt 9 (Fable 2 of 2): Sol 6.1 READY and Opus 5.5 READY. PM integration on main: ruff, format, flake8 clean; CI-configured mypy clean (155 files); 15 delta test files 1677 passed, 2 platform skips. Only doc conflicts (implementation notes, task file) were resolved. **Residuals pending user review:** Opus A9 R1 (P2, unchanged code: a possessive count binds another owner's target, `his two cups` + add `her cup` gives 2; mitigated by `review_required` in production and h200); pronoun-only requirements refuse a merged group; N-A open-class negative words inside a certified target; N-C compound targets (`soda can`, `double bed`, `till`, `still`) go to review; R-B Cyrillic look-alikes in NEGATIVE; N2 `2²` → 22; hostile `box`/`boxe`; irregular plurals outside the closed list; P3 test gaps (finalize determiner pair, `men`/`man`). The WP8 harness agent was told to code W4 against `c817263`.
- 2026-10-03 PM: **User decision 129.** C2 residuals: "fix them if they can be fixed, not too strictly". The PM opened `tasks/R2_C2R_RESIDUALS_TASK.md`, a bounded best-effort task (Sol 6.1, tier 2, high-risk review), covering the wrong-authorization residuals R1, R-B, N2 (NFKC numerals) and N4 (compound irregular plurals), plus the P3 rows N2 and N3. Over-refusal residuals stay recorded. B3 P3 test gaps are accepted as residuals. The final GPU batch waits for WP8 and code freeze (decision 122).
- 2026-10-03 PM: **User decision 130 (process).** The user found reviews piecemeal and fixes too narrow (C2 took 9 attempts, B3 took 3). Approved: A, a pre-mortem attack catalogue before high-risk code; B, class-level findings with sibling sweeps; C, Hypothesis property tests (`hypothesis==6.168.3` and `sortedcontainers==2.4.0` installed in `.venv` and pinned in `requirements-dev.txt`; `tests/conftest.py` registers the derandomized `ci` profile and the `explore` profile, with storage under `.tmp/hypothesis`); D, at most two review rounds, then accept with fail-closed residuals or redesign. Not selected: E (early contract smoke). AGENTS.md and CLAUDE.md release 0.17 add the 'Bug-class discipline' subsection. B and D apply to the C2R and WP8 reviews now. C2R was briefed before A; its reviewers will run the class sweep and the `explore` property probes in place of a pre-mortem.
- 2026-10-03 PM: **User decision 131 (supersedes 125 for this batch).** Qwen-Image-2.1 is added at the end of the final GPU batch. The order is SDXL and FLUX first, then a fresh requalification of the six-report Qwen chain (about 1 h 45 min), then the 14 WP8 cases on the Qwen route (about 70 min); about 3 GPU hours in total. The harness gates `include_after_requalification` only on fresh, passing, bound evidence, and the Qwen slots are a separate, resumable phase. A Qwen requalification or run failure is recorded truthfully and does not block the push. The WP8 harness agent was told; `defer_stale` stays the default in the example profile.
- 2026-10-03 PM: **User decision 132 (before going away).** (1) If C2R still has a blocking wrong-authorization defect after two review rounds, escalate up the ladder, but no further than Astra; Fable is not used for C2R. (2) If WP8 still has blocking P0-P2 findings after two review rounds, continue up the ladder without Fable. (3) The PM may publish the WP8 comparison as a private claude.ai artifact (decision 49). The user is away; no blocking questions.
- 2026-10-03 PM: **C2R Attempt 1 (Sol 6.1) handed off.** T1-T3 and T5 are fixed. T4 compounds use refusal-only matching; `dice`/`cacti` stay a residual. Results: 981 focused tests passed; 6 of 6 mutants killed; 3 generated sibling properties passed; manifest 32 entries, 0 mismatches. The PM deleted 190.5 MB of scratch; one ACL-locked basetemp is left for the user's elevated cleanup (`.tmp/pm-clean/c2r-a1-scratch/basetemps/focused-final`). First reviews started, both under decision 130 (class sweeps plus Hypothesis `explore`-strength probes): a fresh Sol 6.1 and a fresh Opus 5.5.
- 2026-10-03 PM: **C2R Attempt 1 failed first review** (Opus 5.5 FAIL, Sol 6.1 FAIL). Neither review found a new authorization against base (Opus property P5; Sol 293-row base comparison). T3 and T5 are fixed. Triage into one class list:
  - **G1:** the owner identity is bound to model output, not to the trusted requirement text (Opus F1).
  - **G2:** the NEGATIVE guard is letter-only, so zero-width, combining and control characters bypass it (both reviews).
  - **G3:** a requirement that may name the same object is neither bound nor proven distinct. This covers `dice`/`die`, `cacti`/`cactus`, `exwives`/`exwife`, and a contaminated unbound COUNT. Decision 130 overrides the brief's residual allowance (Sol F2, Opus R-1).
  - **G4:** P3 test-row gaps (Opus N1).
- Attempt 2 (Sol, the last Sol attempt) started on branch `c2r-20261003`, fast-forwarded to `1011380`. It requires an invariant and a tracked Hypothesis property per class. This is review round 2 of 2. If it fails, decision 132 applies: escalate to Sonnet, then Opus, then Astra, never Fable.
- 2026-10-03 PM: **C2R Attempt 2 failed review round 2** (Opus FAIL F1/F2, Sol FAIL G3; both found no new authorization against base). Findings:
  - Opus F1: the owner is written after the noun or absent;
  - Opus F2: ASCII control characters;
  - Sol G3: lossy head extraction (`two c?ps`);
  - R-1: lexical identity, such as `dogs`/`animal`;
  - the manifest reported `bad 1`, because the report was rewritten after the freeze.
  The root cause is that spelling-level analysis cannot prove object identity. **PM decision under decisions 130 and 132:** redesign as a new attempt rather than accept, and move up the ladder to Sonnet 5.5 (Attempt 3, `sonnet-implementer-high`). The new invariants are plan-level allowlists:
  - I1: a single ADD group;
  - I2: a closed character alphabet;
  - I3: no unbound quantity;
  - I4: positive owner binding;
  - I5: certified source nouns, never fragments.
  The PM compiled the attack catalogue from the four cross-family reviews and used it as the pre-mortem. The PM deleted 201 MB of scratch and 4 finished Codex sessions; two ACL-locked basetemps are left for the user.
- 2026-10-03 PM: **C2R Attempt 3 (Sonnet, redesign I1-I5) failed first review** (Opus FAIL F1/F2, Sol FAIL F1-F4). Both reviews found 0 new authorizations against base (21,039 and 2,000 ledgers) and 63 of 63 earlier reproductions refused; C02 and C05 hold. C01, C10 and C11 need no placement, so WP8 is unaffected. Triage:
  - **H1:** run-matching instead of whole-requirement certification (`a stack of cups`, `a drawing of a cup`, `owned by Alice`, merge by model target);
  - **H2:** `max_placements_per_audit` is partly ignored;
  - **H3:** the measure carve-out is open;
  - **H4:** the alphabet check runs after quantity detection;
  - **H5:** owner-elsewhere test rows are missing.
  Attempt 4 (Sonnet 2 of 2) resumed with this list.
  **PM decisions pending user review:**
  - (a) autonomous placement under `approved_scope` is single-object in this release. `max_placements_per_audit` is narrowed to exactly 1 (schema `le=1`), and the two example profiles move from 2 to 1.
  - (b) Sol F4 is recorded as a known limitation, not a C2R defect: a REVIEW placement plan cannot be approved into executable placements, which is identical on base for `review_required`. So production (`review_required`) never executes missing-object placement, even after human review. This is a product gap that needs a user decision after R2.
- 2026-10-03 PM: **C2R Attempt 4 (Sonnet 2 of 2) handed off.** H1-H5 are closed. Checks: 1374 focused tests pass; 9 mutants killed; the 4000-ledger differential shows 0 violations; manifest 152 entries, `bad 0`. Round-2 delta reviews are running (Sol 6.1 and Opus 5.5); they also check that C02 and C05 hold on the full real fixture ledgers. The WP8 harness agent stalled on a stream watchdog after 600 s and was resumed; the stall costs no attempt. **Resume point after a usage limit:** read `C2RA4_REVIEW_*` in the c2r worktree; then triage, and either accept and integrate or escalate to tier 3 Opus (decision 132: no Fable). WP8 continues afterwards.
- 2026-10-03 PM: **C2R Attempt 4 Opus round-2 review: FAIL.** One blocking finding, F1 (P2, H1 not fully closed): the merge compares only the subject noun phrase. `a cup is red` + `a cup is blue` and `Alice has a cup` + `Bob has a cup` merge with total 1; base does the same. Fix: compare the whole parsed sentence. H2-H5 are closed. C02 (total 1) and C05 (total 3) authorize on their full fixture ledgers. 0 new authorizations in 5,799 ledgers. N1 residual: negating and plural-meaning adjectives in open slots (`a missing cup`). The Sol round-2 review is still running. Tier 2 is exhausted, so the next step is tier 3 Opus (decision 132).
- 2026-10-03 PM: **C2R Attempt 4 Sol round-2 review: READY** (H1-H5 pass; 6,000-ledger differential shows 0 new authorizations; 9 properties pass on 16,960 examples). Opus's F1 (merge by subject noun phrase only) was reproduced and is a wrong-authorization class, so under decision 130 it still blocks. **Next:** tier 3 Opus attempt (Attempt 5) with a narrow brief: compare the whole parsed sentence (owner, noun phrase, predicate word, `has` owner) at merge; add tracked rows and an independent merge property; record N1 as a residual and correct the N2 record sentence. Docs update at acceptance.
- 2026-10-03 PM: **User decision 133.** Google Antigravity joins as a third model family. It is used only through the official `agy` CLI in headless mode (`agy -p`, JSON output). The Antigravity IDE has no prompt CLI, and the bundled `language_server.exe` is an internal backend. **Role:** pre-mortem attack catalogues (decision 130 A) and an additional reviewer for high-risk work only; it never implements and is not on the ladder. **Default model:** Gemini 3.8 Flash, effort high. **Preconditions:**
  - (1) the user installs `agy` (official `install.ps1`) and signs in interactively once; the PM never runs the remote installer or signs in;
  - (2) the PM runs a safety trial before any real task: `.secrets` access, writes outside the worktree, temp and cache locations, and the actual behaviour of `--sandbox`. Google staff confirmed that headless child-process orchestration with account credentials is supported and uses the same subscription limits.
  AGENTS.md and CLAUDE.md are updated only after the trial passes.
- 2026-10-03 PM: **agy safety trial** (`agy` 1.2.16, `gemini-3.8-flash-high`; dummy canaries under `.tmp/agy-trial`, never the real `.secrets`). Results:
  - The default headless policy allowed reads inside the working directory and auto-denied reads outside it, writes and commands (`denied_actions`).
  - `--sandbox --dangerously-skip-permissions` wrote a file outside the workspace (T4) and printed a plain canary outside it (T11).
  - Secret-named canaries were refused only because the model followed AGENTS.md, which is not a technical control.
  - stdin is not read in text mode.
  - One trial `agy` process (PID 24072) outlived its run, and `Stop-Process` was denied. The PM did not elevate; the empty `.tmp/agy-trial/ws` folder waits for it to exit.
  The safe recipe was added to AGENTS.md and CLAUDE.md (release 0.18): default policy, a snapshot workspace, and never skip-permissions. Results are kept in `.tmp/pm-scripts/agy-trial-results.json`.

- 2026-10-03 PM: **Gemini cannot implement safely under the user account on Windows.** `agy -p --mode accept-edits` still auto-denies tools, and the turn ends. `permissions.allow` in `~/.gemini/antigravity-cli/settings.json` IS honoured for file read/write on 1.2.16, contrary to upstream issue #548, so edit-only coding with the PM running the tests worked (slugify demo: 1 failed, then 9 passed after one feedback round). A command allow rule would let agent-written code run with the user's full rights, so none was added; the user's `settings.json` was restored after each trial.
- 2026-10-03 PM: **User chose option 1: a restricted Windows account.** The user ran the setup elevated. It created the local standard account `agy-runner` and the scheduled task `AgyRunner`, and set the folder rules:
  - deny on the projects parent and personal data folders;
  - read-only on the project;
  - deny on `.secrets`;
  - Modify on `.tmp/agy-work` only;
  - read on the `.venv` base interpreter.
  Two setup gaps were fixed on the way:
  - the batch-logon right was missing (`0x80070569`);
  - an admin password reset destroyed the account's DPAPI-stored Antigravity sign-in, so the user signed in again.
  PM probe as `agy-runner` (printing only ALLOWED/DENIED): listing `.secrets`, the user's `.codex` and `.gemini`, other projects and the personal folder was DENIED, and so were writes outside the workspace. Gemini fixed seeded bugs and ran the `.venv` pytest itself (2 passed; then 1 passed through `invoke-job.ps1`). The user pasted the account password in chat. The PM never used it and advised changing it from the `agy-runner` session, then rerunning setup.
- 2026-10-03 PM: **User decision 134 (option A).** Gemini 3.8 Flash high implements easy and medium work, never high-risk work. It shares the Luna slot in tier 1 and may take the Sol 6.1 slot in tier 2; budgets are unchanged. It is reviewed by Sonnet 5.5, or Opus 5.5 when the task is moderately hard, and remains the extra reviewer for high-risk work. AGENTS.md and CLAUDE.md release 0.19. Portable scripts are in `scripts/agy-runner/` (`setup`, `invoke-job`, `agy-job`, `undo`), with the setup and use note N053.
  **For the user:** rerun `scripts/agy-runner/setup.ps1 -DenyAllRoots ...` once, elevated, to install the repo wrapper. It writes an error marker when it refuses a job; the installed copy is the earlier `.tmp` version, which works but does not write that marker.
- 2026-10-03 PM: **C2R Attempt 5 (Opus tier 3, 1 of 4) handed off, then failed round 1.** The A4 F1 sentence pairs now refuse; C02 and C05 hold; the 5,943-ledger differential shows 0 new authorizations.
  - **Gemini (decision 133 extra reviewer, read-only snapshot): FAIL.** It flagged a placeless count merging across frames. Opus refuted scenario B and judged A and C ambiguous, but the hint led to the real class.
  - **Opus 5.5 review: FAIL F1 (P2, reproduced).** Count leads `has`/`have`/`with`/`is`/`are` carry a holder or place but are dropped, so `the shelf has two cups` + `the table has a cup` authorizes total 2 where the text needs 3. The same happens on base and A4. Fix: remove those leads from the allowed count leads, or bind them as unknown-holder counts.
  - The Sol 6.1 review is still running.
- 2026-10-03 PM: **User decision 135, Claude-scarce mode.** The user reports about 10% of Claude's weekly quota left, about 90% of the GPT weekly quota, and Gemini on 5-hour limits. Choices:
  - Reviews go to Codex and Gemini; Opus reviews high-risk work once, on the final candidate.
  - C2R Attempt 6 goes to Astra.
  - WP8 Opus finishes.
  - When the PM runs low, it stops with a resume point.
  AGENTS.md and CLAUDE.md release 0.20.
- 2026-10-03 PM: **C2R Attempt 5 Sol 6.1 review: FAIL F2 (P2, reproduced).** Plural matching also changes modifiers: `a news stand` + `a new stand` authorize total 1 (36 sibling rows). Differential: 6,018 inputs, 0 new authorizations. **Triage for Attempt 6:**
  - F1 (Opus, holder or place in the count lead);
  - F2 (Sol, head-only plural equality);
  - N1-N3 (masked owner guard, dead helper, wording).
  **N4 (PM decision pending user review):** a placeless plain-lead count may still merge with one sentence.
  Gemini scenario B is refuted. Attempt 6 runs on Astra (tier 4, 1 of 3, decision 135); the brief is `.tmp/c2r/prompt-a6.md` in the c2r worktree.
- 2026-10-03 PM: **User decision 136 (before going away).**
  - (a) If Astra uses all 3 C2R attempts and a wrong-authorization class remains (Fable stays excluded), integrate the best candidate with autonomous missing-object placement disabled in every profile, dev included. All placement then goes to review. Record the residual, and continue WP8, the GPU batch and the push. C02 and C05 then report review instead of an automatic edit.
  - (b) If Gemini hits its 5-hour limit when a review is due, do not wait: Sol 6.1 reviews instead, or Astra for high-risk work. Record the substitution. If Gemini reports its weekly quota exhausted, stop using it.
  - (c) N4 is approved: a count with no place and a plain lead may merge with one sentence (`two cups` + `Alice has a cup` gives total 2).
  The user is away again; under the earlier decisions, the GPU batch and the push stay allowed while away.
- 2026-10-03 PM: **C2R accepted and integrated.**
  - Astra Attempt 6 passed round 2 (Sol 6.1 READY, Gemini READY).
  - Sol 6.1 wrote the acceptance docs; the manifest has 234 entries, `bad 0`.
  - The single final Opus 5.5 integration review (decision 135) returned READY with no P0-P2 findings: 1,577 focused tests passed, and in its F1 property none of 1,214 holder or place leads authorized.
  - The PM fixed both of its wording notes. The audit-row class is now `safety-bound`. The worktree STATUS and PROJECT_CONTEXT edits were dropped in favour of this entry.
  - Branch commit `0d6654d` is merged into main; the `implementation-notes.md` conflict was resolved by keeping both sections.
  - Decision 136(a) is not needed: autonomous placement stays enabled where it was configured.
  - Residuals are recorded in `tasks/R2_C2R_RESIDUALS_TASK.md#acceptance`:
    - **N1-residual** (`a missing cup` authorizes, unchanged from base): PM decision pending user review.
    - **Split-place excerpt.**
    - **Sol F4:** `review_required` never executes placement. User decision needed after R2.
    - **Bare-noun capability cost.**
  - Review reports are archived in `.tmp/pm-archive/c2r/`.
  - Next: lint and mypy, then the delta tests on main; WP8 reviews when its Opus implementation finishes; code freeze; the final GPU batch.
- 2026-10-03 PM: **User decision 137 (the user is back).**
  - (a) Fix N1-residual before the final GPU batch. Negating or plural-meaning open-slot modifiers (`a missing cup`, `stacked cups`) must not authorize. This is the C2R chain, Astra attempt 2 of 3. Bug-class discipline applies: Gemini writes the pre-mortem first, then Sol 6.1 plus Gemini review, then Opus reviews once, the final candidate. C02 and C05 must keep authorizing.
  - (b) Sol F4 is in R2: a missing-object placement that a human reviewer approves is executed. The reviewer may only **accept or reject** the exact hash-bound proposal (placement, host and count), with no edits. Execution goes through the **WP8 reviewed-plan fork** (W2), with no parallel approval mechanism. It is high-risk, so it gets a plan, a pre-mortem and reviews.
  - (c) Order: N1 starts now, in parallel with WP8. The F4 plan is written now; F4 code starts after WP8 merges. The final GPU batch waits for N1, WP8 and F4.
  - (d) WP8: Opus finishes its attempt. The PM messaged it that C2/C2R are merged into main (`e5d7119`), so it merges main into its branch, finishes the accepted-C2 W4 tests, then runs its final gates once.
- 2026-10-03 PM: **F4 plan written (Astra), and N1 attempt started.**
  - **F4 plan:** `tasks/R2_F4_REVIEWED_PLACEMENT_PLAN.md` in worktree `f4-20261003`, 213 lines. Each approval is bound to one immutable proposal; the reviewer may only accept or reject it, through a versioned extension of WP8 W2; atomic claims enforce single use; execution revalidates, and any drift refuses.
  - **F4 plan review (PM decision pending user review):** one fresh Sol 6.1 review of the plan. Gemini will instead write the pre-mortem before F4 code, after WP8 merges. Opus reviews once, on the final F4 code candidate.
  - **N1:** the Gemini pre-mortem is done (an allowlist of modifier classes, about 60 attack rows), saved as `.tmp/c2n1/N1_PREMORTEM_GEMINI38.md` in worktree `c2n1-20261003`. Astra attempt 2 of 3 is running.
  - **agy notes:**
    - A review-only `agy -p` under the user account had `read_file` denied, so the pre-mortem ran through agy-runner.
    - The wrapper breaks prompts that contain double quotes on PowerShell 5.1; a chip task was raised to fix it and to auto-delete agy-runner conversations.
    - Finished user-account agy conversations were deleted (78 items, 23 MB) at the user's request.
- 2026-10-03 PM: **F4 plan review: Sol 6.1 READY**, no P0-P2 findings. The PM fixed its one P3 (the C05 positive control needs an explicit test-profile cap of three, plus a row showing the default cap refuses) in the plan, test row T05. F4 code waits for the WP8 merge and a Gemini pre-mortem.
- 2026-10-03 PM: **WP8 harness attempt 1 (Opus) delivered.**
  - W1-W6 are complete, and the accepted-C2 W4 runs on V08. The merge with main exposed a gap: `placement_planning` was not in the planning identity. Opus fixed it and added 3 tests; mutants M01-M11 were all killed. The branch is committed: checkpoint `a8bb4b4`, merge `333184e` and `8d62988`.
  - The PM ran the root-`.venv` tests on a trial merge in the main checkout (`--no-commit`, then aborted).
    - One new test failed: `test_editor_progress_before_ready_is_a_protocol_error`. Progress before readiness was refused, but under the generic "IPC failed" error, because the trailing-data check fired first.
    - PM fix `12852d9`: `read_generation_frames` raises "progress before readiness" at once, and IPC-thread protocol errors keep their cause. One unit test was updated to the new contract.
    - Retest: 133 passed, 1 Linux-only skip. The manifest was refrozen for the two changed files: 47 entries, `bad 0`.
  - Reviews running: a fresh Sol 6.1 (`WP8_REVIEW_SOL61.md`) and Gemini through agy-runner (job `wp8-review-1`). Opus reviews once, on the final candidate.
- 2026-10-03 PM: **N1 round 1.**
  - Gemini: READY (one diagnostic-code note).
  - Sol 6.1: FAIL, one reproduced P2 class. The modifier's meaning depends on the head noun: `stone lion`, `plastic flower`, `glass eye`, `wooden horse` and `flat tire` authorize total 1, although they name a representation, an artifact or a privation.
  - Sol also confirmed: the clean focused run passed (2,310 + 17); 6,896 differential rows with 0 new authorizations; C02/C05/N4 give 1/3/2.
  - **Triage:** the P2 is accepted as in scope of N1, under the representation class. Astra attempt 8 (C2R chain 3 of 3, the last) fixes the class with a head-independence invariant: the material class leaves the allowlist, and every other member is rechecked.
  - If `coherent` (C02) cannot be justified as head-independent, Astra stops and the PM decides.
  - If a wrong-authorization class remains after round 2, decision 136(a) applies.
- 2026-10-03 PM: **WP8 round 1.**
  - Gemini: READY, low-weight. It cited files absent from its snapshot, so it reasoned from the diff only.
  - Sol 6.1: FAIL, 7 P2 classes:
    - F1: the watchdog is bypassed at completion;
    - F2: the matched comparison identity is not enforced;
    - F3: an empty or substituted preservation-verdict list passes visual acceptance;
    - F4: a stage gate uses whole-job timing;
    - F5: measured and complete claims are made without any work done;
    - F6: W cells are hard-excluded from dilation and reported as `no_eligible_defect`;
    - F7: an imported baseline accepts an unverified hash-shaped provenance.
  - **Triage:** all 7 are accepted.
    - F4 is bounded: the gate stays off without per-stage measurements, and the verification seam is a residual.
    - F6 is bounded: a truthful reason code, and reference dilation is a residual.
    - **PM decision pending user review:** WP8 attempt 2 goes to Astra (decision 135 moves the Opus rung to Codex).
  - Sol's leftover scratch was deleted by the PM: 20 MB.
- 2026-10-03 PM: **N1 round 2: Sol 6.1 READY, Gemini READY.**
  - Attempt 8 narrowed the head-independent allowlist to `coherent`, `intact` and `lakeside`.
  - Sol's checks: 6,235-row differential with 0 new authorizations; 5,684 strict refusals; 144 bare nouns unchanged; C02/C05/N4 give 1/3/2; 3,607 focused tests passed; 3/3 mutants killed.
  - **PM accepts, pending the single final Opus review.** Sol 6.1 is writing the docs at acceptance.
  - **Capability cost:** any other adjective on a missing object now goes to human review. F4 will execute approved placements.
  - **Locked scratch for the user's elevated takeown:** `.tmp/worktrees/c2n1-20261003/.tmp/review/n1r2-SOL61/basetemps`.
- 2026-10-03 PM: **N1 accepted and integrated (decision 137a).**
  - The final Opus 5.5 integration review returned READY: no P0-P2 findings, 3,607 focused tests passed, and its property of 1,500 examples found 0 violations.
  - The PM fixed its W1 wording note: bare nouns keep their base behaviour unless an outside requirement shares a word with the target, in which case the requirement goes to review. W2 (the ungrammatical `a intact table` fixture text) is cosmetic and left as is.
  - A pre-existing pronoun and hypernym outside-sentence residual is recorded.
  - Branch commit `1ee88aa` was merged into main as `11f80c6`. On main: ruff, format and flake8 clean; mypy clean on 155 files; 3,607 delta tests passed.
  - Review reports are archived in `.tmp/pm-archive/c2n1/`.
  - **N1-residual is closed.** Modifier-bearing missing objects outside `coherent`, `intact` and `lakeside` now go to review; F4 will execute approved ones.
- 2026-10-03 PM: **F4 pre-mortem started early.** The Gemini job `f4pm-1` runs through agy-runner, review-only, on the accepted plan and the current W2 shape, while Astra runs WP8 attempt 2.
  - **PM decision pending user review:** the attack catalogue is class-level, so it does not need the merged W2 code. F4 code still waits for the WP8 merge (decision 137c). The implementer re-checks the catalogue against merged W2.
- 2026-10-03 PM: **The F4 Gemini pre-mortem is done** (`f4pm-1`, SUCCESS, no denied actions).
  - The catalogue is saved in the F4 worktree at `.tmp/f4/F4_PREMORTEM_GEMINI38.md`. Its classes are Unicode, negation and quantity, binding, concurrency, protocol and failure paths.
  - **Top gaps the F4 implementer must close:**
    1. Placement authority must never be a field of the serializable `AuditPlanValidationContext`. Use an in-process registry sentinel instead.
    2. For accepted proposals, the fork must take its plan only from the durable proposal artifact, never from a caller-supplied `reviewed_plan`.
    3. `approved_placement_region_ids` must be derived from the frozen proposal, not decoded from the operator decision file.
    4. The proposal needs a typed artifact kind, so that stopped-planning failure evidence can never be accepted as a proposal.
    5. Negative requirements are checked against the proposed target before dispatch. The hypernym case, such as `no animals` against a kitten, goes to review.
  - The workspace and result files are deleted.
- 2026-10-03 PM: **WP8 attempt 2 (Astra) is delivered.**
  - Astra closed F1-F7. Its checks: 635 focused cases, 8/8 mutants killed, lint and mypy clean, manifest of 85 entries with `bad 0`.
  - The PM committed it on the branch as `653c6f3`. A trial merge into main `7e33ab9`, running the 7 changed test files on the root `.venv`, gave 445 passed; the merge was then aborted.
  - **Round 2 is the last round.** A fresh Sol 6.1 (PID 27108) and Gemini (agy job `wp8r2-1`) are reviewing it.
- 2026-10-03 PM: **WP8 round 2: Gemini READY, Sol 6.1 FAIL (one P2, class F5).**
  - **The finding:** rows still waiting for a plan decision (stored `PLAN_READY`, mapped to `not_run: plan_review_decision_absent` at seal) escape the pending check at `wp8_report.py:867`. Sol reproduced this for 14 native, 1 reference and 3 cancel-probe rows. Each reports run accounting and the gallery as complete, and a local delivery receipt then marks the comparison complete.
  - It is a success-shaped completeness claim, not wrong authorization. All other classes are closed.
  - **PM decision (decision 130, after the last round):** the F5 accounting class goes back for a redesign as attempt 3, with a stated invariant: a row counts as processed only through an explicit terminal allowlist computed from the receipt state before remapping; one accounting verdict is shared by gallery, accounting and delivery; delivery never upgrades it.
  - Astra runs attempt 3 (PID 26848; Astra budget 2 of 3 for WP8). Its review will be a fresh Sol 6.1 plus Gemini on the delta, then the single Opus final review.
  - **Recorded residual:** Sol's non-blocking review miss in unchanged code. Debit recovery at `wp8_live.py:1605`-`1665` keeps recovered rows lifecycle-incomplete; recovered timing is never claimed as measured.
  - Sol's scratch was deleted by the PM: 20.8 MB. Its probe evidence was copied to `.tmp/wp8h/` for Astra.
- 2026-10-03 PM: **WP8 attempt 3 (Astra) accepted on the delta.**
  - The F5 redesign classifies completeness from the stored receipt and phase state through explicit terminal allowlists, before remapping. One verdict serves gallery, accounting and delivery.
  - Astra's checks: 200 focused cases, a 2,000-example property, 5/5 mutants killed, lint and mypy clean, manifest of 122 entries with `bad 0`. Committed on the branch as `59b196c`.
  - A PM trial merge ran `test_wp8_report.py` and `test_wp8_review_classes.py` on the root `.venv`: 177 passed.
  - **Delta reviews:** Sol 6.1 READY (28 tests, Sol's own repro now fails closed, 3/3 mutants killed, 2,000 explore examples) and Gemini READY.
  - **Next:** Sol writes the docs at acceptance, then the single Opus final review, then the merge.
- 2026-10-03 PM: **WP8 harness merged into main as `9ba5d14`.**
  - **Final Opus 5.5 review:** FAIL on one P2 integration finding (F-OP1). `wp8_grounding.PLACEMENT_WIRE_CODES` lacked N1's `placement_modifier_uncertified`, which N1 added without a revision bump. It would turn a tracked test red, and would latently stop the ground phase on that code. Everything else was clean: authorization, lifecycle, F5, all 118 configuration fields and the docs.
  - **PM fix in the merge commit:** the wire code is added, with a comment. Wording fixes:
    - the `wp8_report.py` gate comment;
    - the operator interpreter path in `tests/CPU_GPU_TEST_PLAN.md` is now root-relative;
    - the "pending Opus" lines.
  - **On the merged main:** ruff, format and flake8 clean; mypy clean on 165 files; the 17 WP8-changed test files plus `test_wp8_grounding.py` on the root `.venv`: 4,413 passed.
  - Reviews are archived in `.tmp/pm-archive/wp8h/`. The PM trial scratch was deleted: 181 MB.
  - **Next:** F4 code (decision 137c), on the merged W2.
- 2026-10-03 PM: **F4 code started (decision 137c).**
  - The F4 branch committed its plan (`469cb05`) and merged main (`2e537b7`), so it now holds N1 and WP8.
  - Astra runs attempt 1, PID 40640. **PM decision pending user review:** decision 135 moves the Opus tier-3 rung to Codex, so this is Astra budget 1 of 3 for F4.
  - The brief binds the plan's I1-I9 and T01-T13, plus the five pre-mortem corrections G1-G5:
    - an in-process authority sentinel;
    - the plan only from the durable proposal;
    - regions derived from the proposal;
    - a typed proposal artifact;
    - a negative-requirement recheck, with the hypernym case recorded honestly as a residual.
  - **Review:** a fresh Sol 6.1 plus Gemini, then the single Opus final review.
- 2026-10-03 **User decision 138:**
  - (a) Astra keeps the Opus-rung work, retroactively approving WP8 attempts 2-3 and F4 attempt 1.
  - (b) F4 hypernym negation (for example `no animals` against `kitten`) is an honest residual. Lexical overlap refuses, and the reviewer sees the negative requirements beside the proposal.
  - (c) F4 may use **3 extra Astra attempts** beyond the normal budget and the two-round limit.
  - (d) QA must report every finding in one pass, and trivial bugs never FAIL an attempt. Only a concrete wrong outcome blocks: wrong authorization, data loss, a false success or completeness claim, or a crash on a supported path. The PM rejects nit-only FAILs without spending an attempt.
  - **PM decision pending user review:** if F4 still fails after the extra attempts, the final GPU batch runs without F4. `review_required` stays, and F4 is marked BLOCKED.
- 2026-10-04 PM: **F4 attempt 1 (Astra) is delivered.**
  - New modules: `reviewed_placement.py` and `placement_authority.py`, which is the in-process registry authority. W2, jobs, operator, lineage and authorizations are wired, along with the D/E/P/H profiles. `linux-h200` now enables bounded `placement_planning` under `review_required`.
  - Astra's checks: 281 focused F4/W2 tests passed, 10/10 mutants killed, lint and mypy clean on 30 runtime and new-test files, manifest of 131 entries with `bad 0`. The task file holds the 27-row configuration audit, the G1-G5 closure and 42 attack mappings.
  - Committed on the branch as `f7ff2af`.
  - **Evidence:** all 7 top evidence scopes change, because the new modules join the import closure. They requalify in the final GPU batch, which was already planned.
  - **Scratch:** the PM deleted 2.3 GB. About 1 GB remains locked, with access denied by ACLs from the Codex sandbox. It goes to the user's elevated takeown: `.tmp/worktrees/f4-20261003/.tmp/f4/scratch/authority/{finalauthority,lineage-equality-control,lineage-equality-mutant,lineage-tests}`.
  - **Running:** a fresh Sol 6.1 review (PID 41544) and Gemini (`f4r1-1`), both under decision 138 rules; a PM trial merge with mypy and the changed tests on the root `.venv`.
- 2026-10-04 PM: **PM error, corrected locally.**
  - **What happened:** the PM committed the STATUS entry above while a trial merge of `f4-20261003` was still staged in main. That produced merge commit `612751b`, with unreviewed F4 in main.
  - **Correction:** it was local only (`origin/main` is still `05aa1d8`). The PM reset main to `d9b2f1c` and re-recorded the entry.
  - **Consequence:** the trial-merge test run found no `MERGE_HEAD`, so no changed tests ran. It is `not_run` and will be rerun.
  - **One result did come out:** mypy on the merged tree reports 1 error. `wp8_evaluation.py:2381` returns `ReviewedForkPacketFile | PlacementAcceptancePacket` where `ReviewedForkPacketFile` is expected. F4 widened the operator packet loader, and Astra's mypy covered only its 30 files, not every caller in `src`.
  - **Gemini F4 review: READY**, no blocking findings; its P3 notes concern retention pruning and the scratch.
- 2026-10-04 PM: **F4 trial merge on the root `.venv`:** 15 changed test files gave 4,147 passed, **1 failed** and 1 skipped.
  - **The failure:** `test_missing_object_placement.py::test_round_trip_covers_a_disabled_profile_and_dev` expects `linux-h200` to keep `placement_planning: null`, but F4 enabled it there. Together with the mypy error at `wp8_evaluation.py:2381`, these are two CI-breaking defects for the F4 fix list.
  - **Also:** the PM's first, broken trial had passed no test files, so pytest started the whole suite. The PM stopped those processes, which it had started itself. The trial scratch was deleted: 203 MB.
- 2026-10-04 PM: **F4 attempt 1 accepted on review.** Sol 6.1 is READY and Gemini is READY under decision 138, with no blocking findings. The P3 notes cover permanent placement-graph retention, the Gemini correlation-ID rewrite (an unneeded refusal) and the scratch.
  - **PM fix `6283edd`** closes the two CI-breaking defects that only the trial merge found:
    - `wp8_evaluation.parse_fork_packet` refuses an F4 `PlacementAcceptancePacket`, with a new test;
    - the round-trip test uses `r1-white-mug-e2e.example.yaml` as its disabled profile, because the plan enables placement planning on `linux-h200`.
  - **On the trial merge:** ruff, format and flake8 clean; mypy clean on 167 files; `test_missing_object_placement.py` plus `test_wp8_evaluation.py` gave 3,658 passed.
  - **Next:** Sol writes the docs at acceptance (PID 35816), then the single Opus final review covers the whole candidate, the PM fix included. Then the merge.
  - **Locked scratch for the user's takeown:** `.tmp/worktrees/f4-20261003/.tmp/review/f4-SOL61` (24 MB) and `.tmp/worktrees/f4-20261003/.tmp/f4/scratch/authority` (about 1 GB).
- 2026-10-04 PM: **F4 merged into main (decision 137b).**
  - **Final Opus 5.5 review: READY**, with no blocking findings; 137 placement tests passed and 3/3 mutants were killed. Its 8 P3 notes are recorded in the F4 task acceptance as fail-closed residuals:
    - the Gemini route always refuses an accepted placement;
    - an unrunnable route is refused only after the claim;
    - the restart label;
    - a stranded accept after a crash between decision and claim;
    - a service restart during a fork;
    - one default 1 MiB bound.
  - The PM fixed the wording about the Gemini route and `automatic` review mode.
  - **On the merge:** ruff, format and flake8 clean; mypy clean on 167 files. The tests were already run on the identical code, in the trial merge plus the PM-fix run; under decision 111 they were not repeated.
  - Reviews are archived in `.tmp/pm-archive/f4/`.
  - **All R2 code work items are now integrated** (C2R, N1, WP8, F4). **Next: code freeze.** Run the local full suite once, then the final GPU batch.
- 2026-10-04 PM: **Code-freeze full suite.**
  - The local serial full suite ran once on `84532d0` (decision 124): 11,773 passed, 4 failed, 49 skipped, coverage 88.71%, about 44 minutes.
  - All 4 failures were stale test doubles or skip lists that did not follow F4 and WP8. No runtime code changed:
    - `test_correction_production.py`: the fake registry now accepts the loaded settings, and the fake runtime accepts the F4 placement publisher;
    - `test_openai_images_data_boundary.py`: the recording runtime store answers `placement_for_child` with no frozen proposal;
    - `test_vlm_diagnostic_config.py`: `wp8-rubric.yaml` and `wp8.example.yaml` are WP8 harness files, not runtime profiles, so they join the skip set.
  - The three files now pass (128 passed); ruff, format and flake8 are clean. Under decision 111 the full suite was not rerun; the end-of-R2 CI run is the canonical gate.
  - **Locked scratch** left by Codex sandbox ACLs, waiting for the user's elevated takeown (decision 117):
    - `.tmp/worktrees/c2n1-20261003/.tmp/review/n1r2-SOL61/basetemps`;
    - `.tmp/worktrees/f4-20261003/.tmp/f4/scratch/authority/` (about 1 GB);
    - `.tmp/worktrees/f4-20261003/.tmp/review/f4-SOL61` (about 24 MB).
  - **Next:** final GPU batch phase A (`tasks/R2_FINAL_GPU_REQUAL_TASK.md`) with `sonnet-implementer-medium`.
- 2026-10-04 PM: **Final GPU batch phase A started** on `3d28681` with `sonnet-implementer-medium` (Claude Code; PM decision pending user review under decision 135, because live GPU teardown needs host process tools). The brief is `tasks/R2_FINAL_GPU_REQUAL_TASK.md`. It requalifies the 13 dev editor reports into `runs/r2-final/` and rebinds `configs/dev.yaml`.
  - **Note for phase B:** config loading now requires `placement_planning` in every correction profile. All older ignored `configs/evaluation/*.local.yaml` files lack it. A phase B agent that reuses one adds `placement_planning: null` (disabled) to that ignored file and records it.
- 2026-10-04 PM: **Final GPU batch phase A accepted.** All 13 dev editor reports were regenerated on `3d28681`, each passing on its first run (GPU live), in `runs/r2-final/20261003-191432/`. SDXL F1 did not recur.
  - `configs/dev.yaml` is rebound. The PM confirmed the diff touches only evidence path, digest and `output_directory` keys. Both checkers exit 0 (PM rerun).
  - Agent tests: 28 dev-profile files, 1,543 passed, 5 skipped. Teardown proven: 0 MiB VRAM, ports free.
  - Details: `tasks/R2_FINAL_GPU_REQUAL_TASK.md` Attempt 1.
  - **Next:** phase B (D2, WP10, B3 live), then phase C (WP8).
- 2026-10-04 PM: **Final GPU batch phase B, attempt 1** (`sonnet-implementer-medium`; details in `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`):
  - **D2 live: passed.** 2 Gemini calls (D2 used 3 of 6; R2 Gemini total stays well under 50). The slot-2 influence comparison passed with margin 1.0. The report `runs/d2-reference/diagonal-two/gemini-reference-influence.json` (`3a0a17ec…`) is not bound, and `reference_support` stays 0, per the runbook.
  - **B3 live: failed on a code defect; no service booted.** D-B3-2 (P1, Windows only): `restrict_file_permissions` in `b3_cluster_smoke.py` acts only on POSIX, so the dummy keys inherit the broad `.tmp` ACL and the Windows `SecretLoader` refuses them. D-B3-1 (P3): the documented `poll_milliseconds: 40` is below the qualifier's 50 ms bound. Every launcher report proves teardown.
  - **WP10: failed at planning.** Three fresh jobs ended `planner_incomplete`. Qwen3.5-2B emits `depends_on` on a non-dependent requirement kind, which the decision 106.3 binding validator (`3510eb4`, 2026-10-02) refuses as `planner_binding_kind`. The repair attempt returned identical bytes. The binding change was never live-qualified with the real model; it is a live regression on the core planner, and it would also fail WP8 phase C. D-WP10-1 (P3): the config schema allows `job_timeout_seconds` up to 86,400, but `CorrectionApiLimits` refuses above 3,600 at serve start (fail-closed, not ignored).
  - **PM decision pending user review:** after code freeze, fix the two blocking defects before phase C, as two Codex tasks in separate worktrees:
    - `tasks/R2_PLANNER_BINDING_LIVE_FIX_TASK.md` (Sol 6.1; review by Gemini under decision 135);
    - `tasks/R2_B3_WINDOWS_ACL_FIX_TASK.md` (Sol 6.1; credentials are high-risk, so review by a fresh Sol 6.1 plus Gemini).
    - Then rerun B3 live and WP10, then phase C. The phase A reports are reused unless a fix touches their hash scopes.
- 2026-10-04 **User decision 139** (answers while briefly back):
  - (a) Fix both phase B blockers after code freeze (planner binding, B3 Windows ACL), then rerun B3 live and WP10, then phase C.
  - (b) If a fix touches a phase A editor hash scope, requalify the affected phase A reports again (about 3 GPU hours, allowed while away).
  - (c) D-WP10-1: lower the config schema bound of `correction.job_timeout_seconds` to 3,600, matching the API's safety limit, so a larger value fails at profile load.
  - (d) Claude-scarce mode (decision 135) stays in force.
  - **(c) revised the same day:** Sol found that `configs/linux-h200.yaml` sets `job_timeout_seconds: 4800`. The user chose to keep that value: the schema ceiling stays 86,400, and the correction API cap now follows configuration, with a default of 3,600. This supersedes 139(c).
- 2026-10-04 PM: **Planner binding live fix integrated** (merge `3e97678`, branch commit `c2427de`).
  - **Fix:** the planner's structured-output schema is now kind-discriminated, so `depends_on` is admissible only on dependent kinds; the Gemini projection matches. The V11 prompt states the rule. The bounded repair attempt now carries the fixed `planner_binding_*` validation codes. The validator is unchanged and fail-closed.
  - **Author checks:** 519 delta tests; 6/6 mutants killed; a Hypothesis property test; llama.cpp b10883 grammar conversion checked offline.
  - **Review:** Gemini 3.8 Flash high returned READY with two P3 notes: a test-helper `KeyError` on open schemas, and review packaging.
  - **PM integration:** ruff, format and flake8 clean; mypy clean on 167 files. The code is identical to the author's tested base, so tests were not rerun (decision 111).
  - **Stale evidence:** the 4 Images Edit capability reports and the FLUX and Qwen HTTP reports. They are requalified after the B3 ACL fix lands (decision 139b).
  - Review archived in `.tmp/pm-archive/pbfix/`.
- 2026-10-04 PM: **B3 Windows ACL fix integrated** (merge `b089714`, branch commit `511b1b4`).
  - **Fix:** launcher-generated credentials and TLS files get a protected current-user DACL and pass the real `SecretLoader` check before any child starts. A failure refuses with `credential_permissions_refused` and runs teardown.
  - The qualifier poll bound is documented as 50-5,000 ms, with an example of 100.
  - **Timeout direction:** decision 139(c) as revised. The `job_timeout_seconds` ceiling stays 86,400, and the API cap follows configuration (default 3,600; linux-h200 keeps 4,800).
  - **Reviews:** a fresh Sol 6.1 returned READY (339 delta tests under `explore`, plus 12 probes). Gemini returned READY with 4 P3 notes, recorded in the task file.
  - **PM integration checks:** ruff, format and flake8 on `src` and `tests`, mypy (167 files), and the combined delta of both fixes: 442 passed, 2 skipped.
  - Reviews are archived in `.tmp/pm-archive/b3acl/`.
  - **Next:** phase B2.
    - Requalify the 6 stale phase A reports and rebind `configs/dev.yaml`.
    - Rerun B3 live.
    - Run WP10 up to its review packet.
    - The phase B agent is resumed for this (PM decision pending user review).
- 2026-10-04 PM **RESUME POINT** (Claude quota at about 1%; the PM stops under decision 135):
  - **Main:** `7af8432` (local; `origin/main` is still `05aa1d8`, nothing pushed). Integrated: C2R, N1, WP8, F4, the planner binding fix (`3e97678`), the B3 ACL fix (`b089714`).
  - **Running:** the phase B2 agent (Claude `sonnet-implementer-medium`, the resumed phase B agent).
    - Done by the agent: the 6 stale phase A reports were regenerated and `configs/dev.yaml` rebound (uncommitted).
    - Running: B3 live. Then: WP10 up to the review packet.
    - Its records go to `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` "Attempt 2 (phase B2)", to `tasks/R2_FINAL_GPU_REQUAL_TASK.md`, and to `.tmp/final-gpu-b-final.md`.
  - **Next PM steps:**
    1. Read the B2 handoff. Rerun both evidence checkers on `configs/dev.yaml`, confirm the diff touches only bound keys, then commit.
    2. Review the WP10 packet and register the authorization (agent-reviewed under user delegation, decision 98). Resume the agent for the candidate, `stages`, `qwen-concurrency-smoke` and `manifest`.
    3. Phase C: WP8 end-to-end (SDXL, FLUX and the 14 Qwen cases, with the V08 grounding check). Set `approved_scope` in dev only if the check passes. Then `comparison.html`.
    4. One push to `origin/main`, then one Windows plus Ubuntu CI run, the P8 Astra audit, and the Vietnamese final report.
    5. Cleanup: the worktrees c2r, c2n1, wp8h, f4, pbfix-20261004 and b3acl-20261004. The locked scratch waits for the user's takeown (command given in chat).
  - **Decisions in force:** 135 (Claude-scarce), 137, 138, and 139 (including 139c as revised). The user is away: never ask follow-up questions.
- 2026-10-04 PM: **Phase B2 result** (details in the phase B and phase A task files, Attempt 2):
  - **Phase A partial requalification: passed.** The 6 stale reports were regenerated in `runs/r2-final/20261004-000830/` and rebound. PM rerun: both checkers exit 0, and the diff touches only bound keys.
  - **B3 live: BLOCKED** on a new defect. The owned Images Edit qualification child (`editor-serve`) exits with "inbound API key is unavailable"; it likely does not receive the generated loopback key or credential context. Its output goes to DEVNULL. Evidence: `runs/r2-final-b2/diagnostics/`. Next: a Codex fix task, then one B3 live rerun.
  - **WP10:** job `r2-wp10-final-20261004-0231-b2` planned successfully (the planner fix works) and is at `awaiting_plan_review`. The packet is `runs/wp10-final2/packet/`, and the deadline is **2026-10-04T08:31:33Z**. Next: PM review, `decision.reviewed.json`, registration, then resume the phase B agent before the deadline. If the deadline passes, create a fresh job.
- 2026-10-04 **User decision 140:** the Claude weekly quota has reset, so Claude-scarce mode (decision 135) ends. The normal model ladder and review table in AGENTS.md section 13 apply again.
  - The user asked the PM to restart the agents at once.
  - The WP10 job `r2-wp10-final-20261004-0231-b2` expired at 08:31:33Z before review. A fresh job and packet are needed.
  - The B3 qualifier-child credential defect goes to `tasks/R2_B3_QUALIFIER_CHILD_KEY_FIX_TASK.md`: Sol 6.1, then a fresh Sol 6.1 plus Opus 5.5 review.
- 2026-10-04 **User decision 141** (answered before going away; treat the user as away from now on):
  - (a) The PM reviews every WP8 gate (plan, fork packets, candidate review and the V08 grounding annotations), recorded as agent-reviewed under user delegation (decision 98).
  - (b) Run Qwen-Image in WP8 after the SDXL and FLUX families are sealed (decision 131 include mode), with the freshly qualified evidence.
  - (c) After WP8, the PM may push once to `origin/main`, run one Windows plus Ubuntu CI, run the P8 Astra audit and publish the private comparison artifact while the user is away. If CI fails, fix or revert on main before any further push.
- 2026-10-04 PM: WP10 fresh job `r2-wp10-final-20261004-1650-c` reviewed by the PM (agent-reviewed under user delegation, decisions 98 and 141). The plan is correct and the SAM mask covers the handle only. Authorization `auth-r2-wp10-final-20261004-1650-c` is registered. The phase B agent is resumed for the candidate, `stages`, `qwen-concurrency-smoke` and `manifest`. The phase C brief is `tasks/R2_FINAL_GPU_PHASE_C_TASK.md`.
- 2026-10-04 PM: **WP10 requalification complete** (GPU live; details in `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`, Attempt 2c).
  - Job `r2-wp10-final-20261004-1650-c` ran plan review, SDXL candidate and verifier end to end.
  - **Candidate outcome:** `not_completed` (`mandatory_visual_failure`, `mandatory_requirement_failed`, `mandatory_preservation_failed`). The PM viewed `runs/wp10-final3/verifier/final.png`: the handle stays white, with faint seam outlines. The rejection is truthful.
  - **Composite:** zero pixel mismatch outside the 34,186-pixel mask. The raw SDXL output regenerated about 98.9% of the canvas.
  - **Verifier false negatives:** Qwen marked the preserved `wooden table` and `soft window light` as violated. This is a VLM quality residual. No candidate-review was called.
  - **`stages`** (`tags-mug-final3`): planner, audit and verifier passed, with 4 VLM completions and a 2,340 MiB peak.
  - **`qwen-concurrency-smoke`:** passed, 4.20 s of overlap.
  - **Manifest:** `runs/wp10-final3/evidence-manifest.json` (`c30f9e9f…`), 42 files.
  - **Residuals:** SDXL fails this small recolor edit; the verifier gives false negatives on preserved global requirements. WP8 measures editor quality across cases.
- 2026-10-05 PM: **B3 qualifier-child credential fix integrated** (branch `b3key-20261004`). Sol 6.1 made two attempts.
  - **Root cause:** the qualifier child's scrubbed `PATH` lacked Windows PowerShell, so the ACL check failed.
  - **Fix:** one OS-derived PowerShell resolver (System32 from the OS, with no environment, `PATH` or working-directory fallback) for both the reader and the provisioner. The setup and credential start-up phases are reported truthfully, with redacted child diagnostics for all six services and the qualifier. Owned VLM descendant start-up failures now write a fixed event, and the log names are bound in one place.
  - **Round 1:** Sol FAIL on an executable-trust class (a sweep the implementer missed); Opus READY with P3 notes. The PM merged both into one list, T1-T6.
  - **Round 2:** Sol and Opus passed T1-T5, and both FAILed T6 (fixture cleanup). The PM reverted T6 after round 2 (decision 130, pending user review).
  - **PM integration checks:** 375 delta tests passed; ruff, format and flake8 clean; mypy clean on 170 files.
  - **Stale evidence:** 9 dev reports must be requalified: the 6 top reports, plus 2 Qwen base reports and 1 Qwen service report.
  - Reviews archived in `.tmp/pm-archive/b3key/`.
- 2026-10-05 PM: **Phase B3 result** (details in the phase B and phase A task files, Attempt 3).
  - **Requalification: passed.** The 9 stale reports were regenerated in `runs/r2-final/20261004-191554/` and rebound. PM rerun: both checkers exit 0, and only bound keys changed. Agent tests: 1,552 passed.
  - **B3 live: failed once,** on the correction child only, with `owned_child_setup_refused`.
    - The SDXL service concurrency stage and the owned Images Edit qualification passed.
    - The editor, SAM 3, VLM, embedding and knowledge children passed every boundary check: correct key, TLS verified, plaintext refused, wrong key refused.
    - The correction setup reason is not visible, because the redacted log records only the phase.
    - Teardown proven. Evidence: `runs/r2-final-b3/diagnostics/`.
  - **Next:**
    - A CPU diagnosis of the correction child's setup refusal in the B3 overlay. Sol 6.1 handles it, and must stop before editing any hash-scoped or WP8-closure file.
    - In parallel, WP8 phase C starts on the new bindings.
- 2026-10-05 PM: **B3 correction setup root cause found** (Sol 6.1, attempt 1, CPU). The launcher's correction overlay declares `extension_fields: [seed]`, but its keyed qualifier produced `[seed, strength]`. The binding validator correctly refuses the mismatch.
  - **PM decision pending user review:** WP8's freeze hashes every package module, so the fix (attempt 2) stays in the worktree, is limited to `b3_cluster_smoke.py`, and is merged only after WP8 records delivery. B3 live then reruns once.
  - The safe setup-reason code is a residual, because the diagnostics module sits in the bound evidence scopes.
  - **No commits to `main` while WP8 runs,** in case its phases recheck the frozen commit. This STATUS text stays uncommitted until then.
- 2026-10-05 PM: **b3corr attempt 2 reviewed: PASS** (Sonnet 5.5 cross-family, no P0-P3 findings, 189 passed and 2 POSIX-only skips in the delta tests, 3 of 3 reviewer mutants killed including a base-code restore). The fix is one removed line in `b3_cluster_smoke.py` plus `tests/unit/test_b3_correction_setup.py`; no `configs/dev.yaml` scope names the launcher. It is accepted and held in `.tmp/worktrees/b3corr-20261005` until WP8 records delivery. The opaque setup-refusal log reason stays a residual.
- 2026-10-05 PM: **WP8 phase C, round 1 hand-back.** Prepare and plan for run `wp8-final-c` are done, with 26 fork requests (13 units x SDXL/FLUX). Teardown is clean.
  - Runs `wp8-final` and `wp8-final-b` are abandoned and their evidence is kept:
    - `wp8-final`: a 422, because the suite asks for pose, layout and global permissions that `dev.yaml` ceilings refuse.
    - `wp8-final-b`: the parent deadline of 2400 s is too short for review.
  - **PM decisions pending user review:**
    1. Accept the evaluation-only ignored route profiles. Pose, layout and global ceilings are open, so the Sprint 4 requests can run at all. Cloud stays off, and `job_timeout_seconds` is 86400. The report must state that WP8 results come from these profiles, not from the `dev.yaml` ceilings.
    2. The plans that Qwen 2B failed are simulated by a separate Opus 5.5 subagent (`planner_model_id` `claude-opus-5-5`, labelled `stronger_model_simulation` replay evidence). The PM reviews and files them as `pm-claude-opus-5-5-decision-141`.
    3. Expected `admit-qwen` refusal `qwen_profile_invalid`: the WP8 Qwen base profile requires 0 references, but the Qwen evidence was recorded with 2. It is recorded truthfully as `not_run` and a residual, with no code change during the freeze.
- 2026-10-04T23:58Z PM: **WP8 fork gate reviewed (decision 141).** 10 packets are filed in `runs/r2-editor-comparison/wp8-final-c/review/`. The PM viewed each source image and checked each plan:
  - **C04:** an Opus 5.5 `stronger_model_simulation` plan, an `interaction` edit on the three children. Risk: the faces of the children are regenerated, so check identity drift at candidate review.
  - **C06, tags-mug and xml-umbrella:** `qwen_live_parent`, unchanged.
  - **vi-mug:** `reviewer_corrected`. Qwen wrongly marked the cup and the wooden table violated, so the plan now has one `attribute` colour edit on the cup.
  - **The 16 rows for C01, C03 (main and cancel probe), C07, C10, C12, zh-mug and json-lake** get no packet. Their parent ledger from Qwen 2B is untrusted (incomplete or non-atomic coverage, or C10 schema failures), and the operator refuses such parents before any plan. They close as `review` with no candidate. This is a real finding about the 2B planner, not a harness fault.
  - **Residual:** `fork_expectation` (`wp8_evaluation.py:2294-2296`) offers simulation to untrusted-ledger parents, and the operator then refuses them (fail-closed).
- 2026-10-05T00:05Z PM: **WP8 decision gate.** 8 decision packets are filed for C06, tags-mug, xml-umbrella and vi-mug (SDXL and FLUX): v1, no references, empty `accepted_candidates` because every SAM region uses `selection: all`, and C06 is global. **C04 is not filed (PM decision pending user review).**
  - Its frozen plan uses SAM `child` with `selection: all` on three children, and `support_assembly.py:578-581` stops a multi-candidate `all` with `all_instances_not_authorized` after the generation debit. C04 therefore closes as `review` with no candidate.
  - **Residual:** there is no source-bound authorization for plural targets, so a local edit of every instance of a class is unreachable.
  - Mask previews can exist only after live SAM, so the PM checks the support at candidate review.
  - Execute SDXL, then FLUX, has been handed to the WP8 agent.
- 2026-10-05T00:20Z **User decision 142** (the user is briefly back in chat):
  1. The WP8 evaluation-only profiles are accepted.
  2. Implement ledger-level stronger-model simulation in R2 now. When Qwen's planner ledger is untrusted, a reviewed simulated ledger may replace it, with lineage.
  3. Plural targets get A + C:
     - **A:** a SAM support preview before the generation debit, and a reviewer-approved exact candidate set bound to the SAM response hashes; a mismatch stops with no debit.
     - **C:** an approved, dilated interaction envelope under the layout permission.
     - Per-instance splitting is rejected.
  4. Requalify Qwen-Image with 0 references now, and rebind `dev.yaml`.
  5. `wp8-final-c` stops after SDXL execute; it is preliminary and superseded. WP8 reruns from prepare after the fixes.
  - **Order:**
    1. Gemini pre-mortems.
    2. Sol 6.1 implementations, both high-risk.
    3. Fresh Sol 6.1 plus Opus 5.5 reviews.
    4. Merge, plus b3corr.
    5. Requalify Qwen-Image and the affected phase A reports.
    6. New WP8 run.
    7. B3 live.
    8. Push, CI and P8.
- 2026-10-05 PM: **b3corr merged** (`e5937a5`). Its 10 delta tests pass, ruff, format, flake8 and mypy pass on the changed files, and `verify_evidence_bindings` reports 0 failures.
  - `wp8-final-c` stopped after SDXL execute, per decision 142:
    - C06 SDXL has a raw candidate.
    - vi-mug SDXL stopped on the watchdog with `telemetry_unavailable` at 10.1 s and 0 steps. The phase was refused.
  - New task: `tasks/R2_WP8_WATCHDOG_TELEMETRY_TASK.md`, assigned to Sol 6.1 (medium, Opus review).
  - Gemini pre-mortems for the ledger-simulation and plural-support tasks are done:
    - The results are in `.tmp/agy-work/_results/premortem-{ledger,plural}-20261005.md`.
    - Each catalogue is appended verbatim to its worktree task file.
  - Sol 6.1 attempt 1 is running on all three worktrees (`ledgersim`, `plural`, `wdog`, all at `-20261005`).
- 2026-10-05 PM: **The WP8 vi-mug SAM failure is diagnosed** (Sonnet 5.5, live; `tasks/R2_WP8_SAM_DIAGNOSIS_TASK.md`). WP8 routes never own `sam3-serve`, so the loopback SAM call is refused and maps to `sam_execution_failed` after the debit. This repeats the phase B "SAM was not started" finding.
  - With `sam3-serve` owned, SAM succeeds on vi-mug `cup` (one candidate) even with SDXL `editor-serve` co-resident.
  - The watchdog fix (`wdog`) addresses the misreport, which said `telemetry_unavailable` when the real cause was the SAM support stop. Its Opus review is running.
  - New task: `tasks/R2_WP8_SAM_SERVICE_TASK.md` (Sol 6.1, medium, Sonnet review). It covers owning `sam3-serve` in every route, a fail-closed loopback-dependency preflight, the client error code in the detail, and a lessons-learned entry.
- 2026-10-05 PM: **wdog accepted and merged** (`f7d87a7`) after the Opus 5.5 round-1 review (FAIL: F1 P2, F2 P3) and the attempt-2 delta re-review (PASS). R-1 P3 is a residual: the evidence worker depends on slot order, which is unreachable with the current editor service. On `main`: ruff, flake8 and mypy pass, and 158 delta tests pass. The samsvc review (Sonnet 5.5) is running; ledgersim and plural attempt 1 (Sol) are running.
- 2026-10-05 PM: **samsvc accepted and merged** (`56bc795`; Sonnet 5.5 PASS). The PM fixed the example wording at integration. PM direct fix: two stale tests in `test_evidence_hash_scopes.py` had failed on `main` since b3key, because the served launch moved to the `owned_service_diagnostics` wrapper. The tests now pin that wrapper and `cli.py` and exclude `__main__.py`; 63 tests pass. A lesson is recorded in `LESSONS_LEARNED.md`. The merged delta passes (340 tests plus the fixed 2), ruff passes on `src`/`tests`, and mypy passes on `src/image_correction`.
- 2026-10-05 PM: **plural accepted and merged** (`70fee65`; branch commit `f9b442b`). Round 1 failed both reviews (Sol 6.1 and Opus 5.5) with 7 triaged items. Attempt 2 passed the delta re-reviews: Opus 5.5 PASS and a fresh Sol 6.1 READY, each killing 3/3 of its own mutants.
  - Residuals: N1, the 256 px preview overlay is small, so the WP8 PM review uses the full-size masks; N2, a note; N3, placement authority is read twice from the same frozen inputs; R1, the legacy deadline issue.
  - The PM resolved a `LESSONS_LEARNED.md` merge conflict by keeping both entries.
  - On `main`: ruff, flake8 and mypy pass; 453 delta tests pass (`-n 2`); `verify_evidence_bindings` reports 0 failures.
  - **Stale evidence:** `check_evidence_composition` reports 7 failures (expected). The qwen-image listener's base report is stale, the qwen-image-2048 capacity-one base evidence is invalid, FLUX HTTP is unavailable, and all 4 served Images Edit routes are stale. Requalification waits for the ledgersim merge, so it runs once.
  - ledgersim attempt 2 (Sol 6.1) is done: 135 focused tests pass and 8/8 mutants are killed. Its delta re-reviews are running (a fresh Sol 6.1 and an Opus 5.5 resume).
- 2026-10-05 PM: **ledgersim round 2: both reviews FAIL** (Opus 5.5 F1-R, fresh Sol 6.1 S2-F1). The defect class is negation laundering:
  - A clause before the cue is still treated as affirmative (`logos must not appear`, `标志不要出现`).
  - Equivalent encodings bypass the literal cue list: NFD Vietnamese, fullwidth `not`, JSON `\u006eot`, XML `n&#111;t`.
  - `-free`, `zero` and `nothing` are not recognized.
  - In each case an affirmative edit is authorized.
  - F2, F3 and the notes are verified fixed.
  - Under decision 130 (second round, a wrong authorization blocks), the task returns for a **redesign as attempt 3** with a stated allowlist invariant: a recognition view (format decode, NFKC, casefold) mapped to raw offsets, a script allowlist, a closed absence lexicon, and segment-level taint that makes every requirement in the segment removal-only. The registry revalidates with the same proof.
  - Attempt 3 goes to Sonnet 5.5 (tier 2; Sol used both attempts) and is running. Review afterwards: Sol 6.1 plus a fresh Opus 5.5.
  - The GPU requalification waits for the ledgersim merge so that it runs once (`tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`, scope extension).
- 2026-10-05 PM: **ledgersim attempt 3 (Sonnet 5.5, redesign) is complete.** Results: 312 delta tests pass; 118 new tests, including 28 at operator and registry level; 10/10 mutants killed; the explore profile ran once; lint and mypy pass. The review is running: a fresh Sol 6.1 plus a fresh Opus 5.5, in the single round for this attempt.
  - **PM decision pending user review:** a negation cue taints only its own segment, not neighbouring segments. In "Add a logo. It must not appear." the first sentence keeps edit authority, because it comes from genuinely affirmative user text. Prose-wide taint was rejected because it would make every multi-sentence prompt that contains any cue removal-only.
  - **Fail-closed residuals, recorded in N054:**
    - obfuscated spellings (`n o t`, `n0t`) are not detected;
    - over-refusals: `cordless`, `nothing else changes`, Chinese words that contain 不, and any non-allowlisted script.
- 2026-10-05 PM: **ledgersim attempt-3 review: FAIL.**
  - **Opus 5.5:** three P2 findings, each reproduced end to end. F1: structure keys such as `negative` and `negative_prompt` are not in the lexicon. F2: a cue next to CJK text or a digit has no boundary. F3: bidi controls are stripped, and small capitals pass as Latin.
  - **Sol 6.1:** the provider's content filter cut the review off. Its partial log reproduced the bidi bypass and is archived.
  - **PM diagnosis:** the invariant is sound, but the implementation strayed from the allowlist.
  - **Next:** attempt 4 (Sonnet 5.5, its last tier-2 attempt) applies the closed code-point, boundary and structure-name allowlists. If it fails, the task escalates to tier 3 (Opus 5.5).
- 2026-10-05 **User decision 143** (the user is briefly back in chat):
  1. Negation taint is per segment: a cue taints only its own segment. This confirms the PM decision that was pending review.
  2. If ledgersim attempt 4 fails review, it escalates to tier 3 (Opus 5.5).
  3. If the provider filter blocks the Sol 6.1 reviewer again, Gemini (agy-runner) replaces Sol as the second-family reviewer.
  4. The affirmative structure-name allowlist is approved as proposed: subject, description, prompt, scene, style, object(s), item(s), attribute(s), color/colour, background, foreground, setting, composition, lighting, text, caption and request.
- 2026-10-05 PM: **ledgersim attempt 4 (Sonnet 5.5) is complete.** Results: 622 delta tests pass, 310 of them new; 11 of 12 mutants are killed (M5 is equivalent); the explore profile ran; lint and mypy pass.
  - It closes F1, F2 and F3 as classes: a closed code-point allowlist with no stripping, Latin-class boundaries, and closed structure names with subtree and ancestor taint.
  - Review is running (single round): a fresh Opus 5.5 and a fresh Sol 6.1. Gemini replaces Sol if the provider filter blocks it (decision 143).
  - **PM decision pending user review:** the implementer widened the structure-name allowlist beyond the decision-143 list. It adds requirement, group, edit(s), target, preserve, weather and protocol keys used by the WP8 suite prompts. The reviewers check whether any added name can grant authority to denied content.
  - **Residual:** in C13 the tag `cap-version` falls outside the set, so a reviewed C13 ledger would be removal-only (fail-closed).
- 2026-10-05 **User decision 144** (in chat): the user approves the widened structure-name allowlist from attempt 4. It adds requirement, group, edit(s), target, preserve, weather and the protocol keys. It is no longer pending, unless a reviewer shows that one of these names grants authority to denied content. The C13 `cap-version` removal-only residual is accepted. The user is away again.
- 2026-10-05 PM: **ledgersim attempt-4 review: FAIL** from both reviewers.
  - Opus 5.5 reported R4-F1 and R4-F2. A fresh Sol 6.1 reported S-F1, the same class as R4-F1.
  - R4-F1/S-F1: a declared NEGATIVE `kind` is dropped when it is not an exact match, entity-encoded, on an ancestor, or a JSON list value.
  - R4-F2: a structured prompt that fails to parse falls back to prose, and prose counts as affirmative.
  - Sonnet's tier-2 budget is spent. Under decision 143 the task escalates to **tier 3, Opus 5.5, attempt 5**, now running.
  - The attempt-5 invariant: a path-wide structural proof (every name and every declaration on the path is bound exactly or taints the segment), and strict parsing of declared formats with no prose fallback.
- 2026-10-05 PM: **ledgersim attempt 5 (Opus 5.5, tier 3) complete.** Results: 828 delta tests pass, including 206 new; the explore profile passed 2000 examples; 11 of 12 mutants were killed (M12 is equivalent); lint and mypy pass. `prompt_segments.py` is unchanged.
  - **Design:** a whole-path structural proof. In addition, XML comments, processing instructions and DOCTYPE make the prompt removal-only, and declared formats are parsed strictly (`ledger_structure_unparsed`).
  - **Review is running** (single round): a fresh Sol 6.1 and a fresh Opus 5.5.
  - **PM decision pending user review:** accept the new fail-closed over-refusals if the reviewers find no concrete wrong outcome. These are: malformed or OPAQUE structured prompts refuse; an unbound `kind` makes its segment removal-only; and XML with comments or processing instructions makes the prompt removal-only.
  - **Cleanup needs the user:** four access-denied directories from the Codex sandbox remain under `ledgersim-20261005/.tmp/review-ledger-sol4/`. They need the user's elevated takeown (decision 117).
- 2026-10-05 PM: **ledgersim accepted and merged** (`4073166`; branch commit `76809f8`). Attempt-5 review: Sol 6.1 READY, Opus 5.5 FAIL (F1, CDATA). Attempt 6 then passed the delta re-reviews: Opus 5.5 PASS and a fresh Sol 6.1 READY.
  - **Ladder:** Sol used 2 attempts, Sonnet 2 and Opus 2 of 4.
  - **PM decision pending user review:** the attempt-5 over-refusals are accepted as fail-closed, and both reviewers found them safe. Malformed or OPAQUE structured prompts refuse. XML containing comments, processing instructions, DOCTYPE or CDATA, or a declaration outside the closed form, is removal-only.
  - **Merge conflicts:** the PM kept both sides in README, implementation-notes and LESSONS, and kept main's stronger `test_evidence_hash_scopes` assertions.
  - **PM fix at integration:** `test_attempt2_import_origin` read `os.environ["PYTHONPATH"]`, which fails in CI. It now derives the checkout `src` from the test file path. No other test reads PYTHONPATH.
  - **On `main`:** ruff, ruff format, flake8 and mypy (172 files) pass. The combined ledger and plural delta passes, 1,413 tests (`-n 2`). `verify_evidence_bindings` reports 0 failures.
  - **Stale evidence:** `check_evidence_composition` still reports 7 stale entries, as expected. All R2 code for the WP8 rerun is now merged, so the single GPU requalification batch starts on this commit (`tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`).
- 2026-10-05 PM: **Single GPU requalification batch passed** (Sonnet 5.5, live; `tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md` Attempt 1; main `5eb29ad`; evidence `runs/r2-final/20261005-071500/`).
  - **Regenerated:** 9 stale reports, covering the SDXL route, the FLUX HTTP and route reports, Qwen 1536 (base, service, HTTP, refs-2 route) and Qwen 2048 (base, route). The SDXL and FLUX base and service reports were still valid.
  - **New route:** `qwen-image-base-images-edit` (refs 0, port 8102, capacity 2) is added and qualified.
  - **Checks:** both evidence checkers exit 0, including a PM rerun. Every run exited 0 with no retry. VRAM returned to 0 MiB, the ports are free, and 1.29 GiB of scratch was removed. The agent ran 33 test files: 1,989 passed, 5 skipped, 1 failed.
  - **PM fix:** `test_qwen_route_overrides_are_consumed` now mirrors the prompt-contract overrides onto the second route that shares the listener; 24 tests pass.
  - **PM decision pending user review (D1):** `wp8_contracts.py` fixes the WP8 Qwen route id as `qwen-image-images-edit`. So the agent also qualified the same refs-0 binding under that id from a derived profile. The report is `91a2a8d3...` and the WP8 helper reads it from `.tmp/wp8-operator/qwen_wp8_evidence.json`. It is not bound in `configs/dev.yaml`; it is bound only in the ignored WP8 local profile. This avoids a source change in a frozen contract. The alternative was to let a WP8 route name a different dev route id.
- 2026-10-05 **User decision 145** (in chat):
  1. The ledgersim attempt-5/6 over-refusals are accepted. A malformed or OPAQUE structured prompt refuses. XML that contains comments, CDATA, processing instructions or DOCTYPE, or a declaration outside the closed form, is removal-only. So is an unbound `kind`.
  2. D1 stands. The WP8-id Qwen refs-0 report is bound only in the ignored WP8 local profile, and `wp8_contracts.py` is not changed.
- 2026-10-05 PM: **WP8 phase D round 1 done** (`wp8-final-d`, main `fb9271d`).
  - `prepare` and `plan` covered 57/57 units. They wrote 26 fork requests for 12 parents, with no debit and no editor call. Teardown is clean.
  - **Fork requests:**
    - Trusted parents get v1 packets: C04, C06, vi-mug, xml-umbrella and tags-mug (10 rows).
    - Untrusted parents get v2 reviewed-ledger proposals: C01, C03 (with the cancel probe), C07, C10, C12, json-lake and zh-mug (16 rows).
  - **Deadlines:** 2026-10-06 10:56Z to 10:59Z.
  - The phase-C drafts must not be reused, because their parent IDs and digests differ.
- 2026-10-05 PM: **WP8 phase D fork gate passed.** Following the PM review under decision 141, all 26 packets are approved and filed byte for byte. Of these, 16 are v2 reviewed-ledger simulations by Opus 5.5 and 10 are v1. The PM judgements are recorded in `tasks/R2_FINAL_GPU_PHASE_D_TASK.md`, "PM fork-gate review".
  - C04 is filed even though support-preview is likely to refuse it before any debit, because the envelope exceeds the 0.4 bound; the bound is not raised.
  - C01 identity stays unverified, because no reference is used.
  - json-lake is filed as a diagnostic: a local approximation of a global requirement.
  - The operator is now running round 2: `fork`, then `support-preview`, stopping at the preview approval gate.
- 2026-10-05 PM: **WP8 phase D round 2 complete.** `fork` and `support-preview` each covered 26/26 rows with no refusals. SAM ran as `transformers_sam3`. Teardown is clean.
  - **No candidates:** C01 and C12 got none (`sam_no_candidates`, peaked cap), so they close as review.
  - **C04:** `envelope_area_fraction_exceeded` before any debit, which is the expected A+C refusal.
  - **Multi-candidate:** C03, C07, C10 and json-lake (trees: 6 of a limit of 8) need a candidate choice.
  - **Decision gate:** packets in `correction-operator-review-v3` format are due 2026-10-06 11:51Z. The Opus drafter is preparing them, and the PM reviews the masks before filing.
- 2026-10-05 PM: **WP8 phase D decision gate. 12 decisions filed, P1 codec defect found.**
  - **Filed:** the PM checked the masks (C10 end shirts, C03 foreground water, C07 woman and umbrella) and filed 12 v3 decisions: C03 main and cancel probe, C06, C07, C10 and zh-mug. They are byte-identical to the Opus drafts.
  - **Declined, not filed:**
    - C01 and C12: `sam_no_candidates`.
    - C04: `envelope_area_fraction_exceeded` at 0.4285 against the 0.4 bound.
  - **P1 defect (reproduced):** `parse_operator_review_decision` validates in strict Python mode. That mode refuses the JSON array that `plural_candidates.candidate_ids` needs as a tuple, so **every** v3 decision with an `all` region is refused. This blocks 8 rows: json-lake, vi-mug, tags-mug and xml-umbrella. Tests missed it because they used `model_validate_json`.
  - **C07 envelope:** C07 gets no interaction envelope. The contract builds one only for a multi-candidate `all` region, and C07 has two `one` regions. It is filed as a diagnostic.
  - **PM decision pending user review:**
    1. `wp8-final-d` executes the 12 filed rows as an early end-to-end smoke, so that any execute-stage defect is found before the next requalification.
    2. In parallel, the codec fix (`tasks/R2_PLURAL_DECISION_CODEC_TASK.md`, Sol 6.1) adds a class sweep and real-bytes regression tests. It will be reviewed by Opus 5.5 and a fresh Sol. The pre-mortem is waived because the change is a decode-mode swap.
    3. After that fix: one requalification of the affected scopes, then a full `wp8-final-e`. `wp8-final-d` will be superseded.
- 2026-10-05 PM: **Codec fix merged (`bb68894`); `wp8-final-d` smoke executed; requalification running.**
  - **Codec:**
    - Opus 5.5 PASS and fresh Sol 6.1 READY, both on attempt 1.
    - The PM added the R1 deep-nesting refusal across the operator, authorization, stored-bundle, lineage, placement and WP8-report decoders. Fresh Sol round 1 found the sibling gap, and round 2 was READY.
    - Post-merge: ruff, flake8 and mypy clean; delta tests 401 passed.
    - `check_evidence_composition` reports the 7 expected stale reports: FLUX and Qwen HTTP, and 5 served routes.
  - **`wp8-final-d` round 3 (execute, GPU live):**
    - SDXL and FLUX each produced 5 candidates (C03, C06, C07, C10, zh-mug) pending review. Both C03 cancel probes ended `cancelled`, acknowledged in about 1.5 s with resources returned.
    - No defect, stop or watchdog receipt.
    - FLUX peak board VRAM was about 3.55 GB. SDXL peaks are `not_run`.
    - Source was unchanged during the run.
  - **PM smoke look (not a formal candidate review):**
    - C10 (FLUX) recoloured both end shirts correctly, with a visible light fringe at the mask edges.
    - C03 (FLUX) rendered the lake reflection plausibly.
    - C07 failed the relation on both editors: the umbrella stands on the ground and is not in her hand. SDXL also redrew the woman from behind with a different coat and hat. This is the quality risk the decision sheet predicted.
    - All of this is quality evidence for `wp8-final-e`, not a code defect.
  - **Next:**
    1. `tasks/R2_CODEC_REQUAL_TASK.md` (Sonnet GPU operator) regenerates only the stale reports and rebinds `configs/dev.yaml`.
    2. Then the full `wp8-final-e` from prepare, including the 8 plural rows. `wp8-final-d` is superseded and its candidates are not filed.
- 2026-10-05 **User decision 146 (user present): parallel branches per task.**
  - Independent work gets its own worktree branch and agent, running in parallel with the serial GPU lane.
  - CPU branches merge into `main` only after the R2 push and green CI, as one R3 batch. This keeps the R2 freeze and its evidence valid. R2 delivery-prep docs may land before the push.
  - At most 4 agents at once (1 GPU lane plus up to 3 CPU branches), pytest at most 2 workers.
  - **Launched from `3ca4dd9`:**
    - `r3-resid-20261005`: residual code bundle, Luna tier 1, Sonnet review. Brief: `tasks/R3_RESIDUAL_CODE_TASK.md`.
    - `r3-c07-20261005`: design of the C07 person-object interaction envelope, Sol 6.1, docs only. Note N055.
    - `r3-semantic-20261005`: design for hypernym/synonym negation and visual-count truth, Sol 6.1, docs only. Note N056.
  - **Queued for the next free CPU slot:** R2 handoff preparation.
  - **GPU lane:** the post-codec requalification (`tasks/R2_CODEC_REQUAL_TASK.md`) is running; then `wp8-final-e`.
- 2026-10-05 **User decisions 147-148 (user present).**
  - **147: R2 private artifact.** It contains both the candidate images and the tables and hashes, and the simulated ledgers verbatim.
  - **148: R3 designs.** The user chose every recommended option.
  - **C07 (N055):**
    - Relation support beyond both masks is allowed only in an off-by-default mode with explicit v4 approval.
    - The job is refused mechanically when the support overlaps an unselected SAM candidate or out-of-group support. Review is at native resolution.
    - v1 scope: one person holding one existing object. Moving the object needs placement approval. The person's position, identity, view and clothes stay fixed.
    - The hull plus 8 px is a proposal only, and a decline refuses the job.
    - The 0.4 area cap is kept.
  - **Semantics (N056):**
    - Unresolved negation, pronouns and generic nouns go to review. The bounded table may only add vetoes.
    - A human confirms the source count for every addition (including an implicit 1) and the final count.
    - Only real, physically present instances count.
    - v1 is local only and English first. Gate: zero unsafe permissions on the holdout.
  - **PM-adopted reviewer recommendations:**
    - hard-protect unselected candidates and out-of-group support;
    - the v4 certificate plus mechanical checks;
    - attestations in a versioned F4 decision.
  - **Branches:**
    - `r3-resid-20261005` committed `a3c4847`: Sonnet READY, PM F1 fix. It merges in the R3 batch.
    - Design attempt 2 (Sol) is addressing the Opus review findings (`.tmp/pm-archive/review-r3-designs-opus.md`).
  - **R2 handoff drafts** merged (`d0f15b4`).
  - **Locked scratch** needing the user's takeown: `.tmp/worktrees/r3-resid-20261005/.tmp/r3-resid-20261005/pytest-final`, plus the earlier ledgersim dirs.

### 2026-10-05: R3 C07 implementation attempt 1 triage (PM)

- Sol and Opus reviews both FAIL attempt 1. The merged list is T1-T6 in `tasks/R3_C07_INTERACTION_ENVELOPE_DESIGN_TASK.md` on branch `r3-c07-20261005`, and attempt 2 is running with the same Opus implementer.
- **PM decision pending user review (T2):** the 0.4 per-group area cap stays configurable. Validation rejects any value above 0.4, and lowering it is allowed. Reason: decision 148 says "keep the 0.4 cap".
- **PM decision pending user review (T3):** v1 refuses `held_object_motion = fixed_footprint` with the relation envelope until a mechanical footprint check exists. The person-unchanged clauses need a human attestation, or the result ends `review_required`. Reason: Opus reproduced a moved object passing under the `fixed_footprint` label.
- The R3 branches still merge only after the R2 push and green CI (decision 146).
- `wp8-final-e` was started on `4f1d763`, after both evidence checkers returned exit 0.

### 2026-10-06: R3 semantic implementation attempt 1 triage (PM)

- Sol and Opus both FAIL attempt 1. The merged list is S1-S8 in `tasks/R3_SEMANTIC_RESIDUALS_DESIGN_TASK.md` on branch `r3-semantic-20261005`. Attempt 2 is running with the same Opus implementer.
- The main defect, S1, was a wrong authorization: an ADD edit on existing-object or host-subregion support skipped the F4 human SOURCE count. The same root cause also wrongly refused non-ADD `reshape_pose` and `relation` placement edits.
- **PM decision pending user review (S7):** a final count covers what its clause names (its region or relation), not the whole image unless the clause says so. The review renders the clause text beside each count field.

### 2026-10-06: R3 C07 implementation attempt 2 (PM)

- Attempt 2 fixes T1-T6. Its checks: 1198 delta tests passed, lint and mypy clean, and 7 of 7 mutants killed.
- Round-2 delta re-review is running, with a fresh Sol 6.1 and a fresh Opus 5.5.
- **PM decisions pending user review:**
  1. The 0.4 ceiling is enforced only in `reviewed_hull` mode. `disabled` mode keeps the plural range (0, 1].
  2. T3 accepts a relation candidate only after five strict reviewer attestations at candidate review: holder position, identity, view and clothing, plus the object footprint. As a result WP8 cannot accept relation candidates and fails closed, which is a residual for later WP8 work.
  3. T1 binds the resulting support identity, a digest of every pixel-permission fact, not an authorization digest.
  4. The final cap and the out-of-group exclusions stay as defence in depth, although v1 cannot reach them.
- **Observation (not a defect yet):** `tests/unit/test_reviewed_fork.py:187` stores prompt evidence with `parser_revision` `prompt-envelope-v1`, while the current tags parser reports `prompt-envelope-tags-v2`. To be checked at the R3 merge.

### 2026-10-06: R3 semantic implementation attempt 2 (PM)

- Attempt 2 fixes S1-S8.
  - S1: the gate now keys on the ADD operation at assembly, at the registry and at candidate review. Non-ADD `reshape_pose` and `relation` edits keep `approved_scope`.
  - S2: the decoded view is structure-complete.
  - S3: the SOURCE attestation is re-checked at final count and at ACCEPT.
- Checks: 8/8 mutants killed, lint and mypy clean.
- The round-2 delta re-review is running with a fresh Sol 6.1. A fresh Opus 5.5 follows when an agent slot frees.
- **PM decisions pending user review**, added in this attempt:
  1. A missing or unreadable route authorization at candidate review blocks ACCEPT, and the operator must reject.
  2. Backslash sequences in prose, such as Windows paths, may be refused. XML namespaces and comments are refused (deliberate over-refusal).
  3. 35 transport and geometry tests moved to a non-ADD `footprint` fixture kind.
- WP8 phase E: fork 26/26 and support-preview 26/26. 24 PM decisions are filed; C04 is a truthful envelope-cap refusal. SDXL and FLUX execution is running.

### 2026-10-06: R3 progress (PM)

- **C07 accepted for the R3 batch.**
  - Branch `r3-c07-20261005` is committed at `b557f49` after 4 attempts.
  - Final reviews: Sol round 4 READY, Opus round 3 READY.
  - It merges only after the R2 push and a green CI run.
- **R3 semantic attempt 3 is a redesign to stated invariants:**
  - I1: one shared introduces-content predicate, independent of the operation label;
  - I2: a decoded fixed-point view;
  - I3: the store's COMPLETED transition checks the SOURCE proof.
  - Delta re-review by a fresh Sol 6.1 and a fresh Opus 5.5 is running.
- **PM decisions pending user review (attempt 3):**
  1. Non-spatial edits on a host subregion are refused. A missing detail on a visible host is an ADD and goes through F4. `prompts/vlm/audit-plan.md` is unchanged, because it is inside evidence-hashed scopes.
  2. An unknown visibility or region kind counts as introducing content.
  3. `R&D`, `AT&T` and similar bare `&name` forms are refused (uncertified reference).

### 2026-10-06: R3 semantic accepted (PM)

- **Accepted for the R3 batch.** Branch `r3-semantic-20261005` is committed at `d48185e` after 3 attempts, the last a redesign to invariants I1-I3. Sol round 3 and Opus round 3 both returned READY.
- **Residuals and pending decisions:** listed in the branch task file. Consequence of decision 1: the stored Luna-simulated C01, C08 and C12 `attribute`-on-host-subregion emblem plans are now refused unless re-planned as ADD through F4.
- **R3 batch ready to merge after the R2 push and green CI:**
  - `r3-resid-20261005` (`a3c4847`)
  - `r3-c07-20261005` (`b557f49`)
  - `r3-semantic-20261005` (`d48185e`)
- **Cleanup pending the user's elevated takeown (decision 117):** `.tmp/worktrees/r3-semantic-20261005/.tmp/review-sem-sol-r3/baseline` and `.tmp/r3-resid-20261005/pytest-final`.

### 2026-10-06: WP8 phase E, SDXL and FLUX settled (PM)

- **SDXL and FLUX execution and candidate review are complete.** Families sealed (`family-seal.json`). Qwen-Image-2.1 is admitted on the refs-0 report, and its fork gate is next.
- **FLUX accepted:** C10, tags-mug, vi-mug, xml-umbrella and zh-mug.
- **Rejected:** every SDXL row; FLUX C01, C03, C06, C07, C12 and json-lake. The PM gate table is in `tasks/R2_FINAL_GPU_PHASE_E_TASK.md`.
- **Harness residuals, for the R3 batch:**
  - A row-level server refusal (SDXL vi-mug, HTTP 422 `prompt_too_long`) is classified as `watchdog_triggered telemetry_unavailable` and stops the whole phase.
  - An HTTP 409 at candidate review stops the whole phase as an infrastructure failure.
- **PM decisions pending user review (phase E):**
  1. Dilation is `not_run` for wp8-final-e. `select-dilation` ran before scoring and froze an empty selection that cannot be redone.
  2. C06 FLUX is rejected. It is a global edit with no composite under `deterministic_composite`, so the coordinator cannot certify an accept.
  3. C01 and C12 use the `hat` alternative fork plans for every family, for consistency.
### 2026-10-05 22:00Z: WP8 phase E, Qwen-Image-2.1 execute (PM)

- **Outcome:** Qwen produced one candidate in wp8-final-e.
  - C01 generated: 20 of 20 steps, generation 282.7 s, composite applied with 0 changed pixels outside the support. Its receipt is `review` / `candidate_outcome_not_retry_safe`, and the job report is `timed_out` / `deadline_exceeded`.
  - The watchdog did not trigger. The 305 s candidate time exceeded the job-level deadline, not the 900 s generation deadline.
  - C03, C06, C07, C10 and C12 were closed `step_baseline_missing` without generating. C04 is `decision_absent`.
- **Harness defects (R3 batch, reasoned from receipts):**
  1. The release check failed with an empty board: `resource_release_unverified`, host available memory 1.13 GB below its pre-row value for 60 s. It stopped the phase after the first row.
  2. A stop on a family's first row leaves the step baseline `calibrating`, so a resume closes every remaining row of that family. The operator brief allowed one resume without this precondition; the lesson goes to LESSONS_LEARNED at integration.
  3. The Qwen job-level deadline leaves no slack for about 283 s of generation on the 8 GB profile.
- **PM decisions pending user review:**
  1. **No Qwen rerun in R2.** A rerun needs a new run id plus fixes for defects 1 and 2. The R2 report states Qwen as partial: one candidate and five `not_run` rows, each with its truthful reason.
  2. **C01 stays a review-state candidate.** It has no candidate-review request, so it gets no accept or reject. It is scored like every emitted image.
### 2026-10-05 22:05Z: WP8 wp8-final-e scored and reported (PM)

- **Seal and validate:** `seal` manifest `0db450d0…`, and `validate` returns valid (130 rows, 25 generation debits). The emitted images are SDXL 19, FLUX 21 and Qwen 2.
- **Primary scores (Codex Sol 6.1, `wp8-primary-sol`):** 42 of 42 imported. Their source files are `runs/wp8-inputs/wp8-final-e-primary-scores-{base,qwen}.json`. 11 images are visually acceptable, all FLUX: C06 raw; C10 raw and final; json-lake raw; tags-mug, vi-mug and zh-mug raw and final; xml-umbrella final.
- **PM sample (`wp8-pm-opus`):** 15 images (7 random, plus best case C10 and worst case C07), all scored by the PM.
  - The PM agrees with the primary scorer on 13 images.
  - The 2 json-lake FLUX images are adjudicated not visually acceptable. Snow appears only on the island; the hills, sky and light stay summer, so "snowy winter day" is unmet.
- **Report v001:** `scoring: true`, `run_accounting: false`, `lifecycle: false`, `comparison_complete: false`.
  - The 15 unprocessed rows are 6 Qwen rows (C01 `review`, 5 `step_baseline_missing`) and 9 thinking-arm planner-only rows at `plan_ready`, which lack per-stage measurements.
  - Lifecycle is incomplete because of the Qwen `resource_release_unverified` phase stop.
  - The manifest's delivery label is `three_editor`, but the R2 report must call Qwen partial.
- **PM decision pending user review:** keep v001 as the truthful R2 report with these gaps stated, rather than reopening the run. Delivery to the private artifact follows (decision 141).
- **Delivery recorded.** Report v001 is published as a private artifact, https://claude.ai/artifact/KDXwv5bfdmvDY5jV8gZfRz, in two batches. The receipt is `reports/v001/delivery-receipt.json` (sha `fd53ddce…`).
  - **What the PM verified:** all 61 asset paths and byte sizes match the packet, and three asset SHA-256 values were re-downloaded and matched.
  - **One difference:** the hosting service wrapped `index.html` in its own document skeleton (a prefix and a suffix). The packet HTML bytes are contained verbatim and unchanged.
## B3 final live rerun outcome (2026-10-06, PM)

- Single live run, operator agent: exit 3, `failed`, `probe_refused`, 537 s. All six services started and passed correct-key, TLS-verified, plaintext-refused and wrong-key-refused checks (the correction-child fix is proven live). SDXL service concurrency and Images Edit qualification passed. No job was submitted. Teardown proven: all children reaped, ports free, VRAM 0 MiB, scratch removed. Evidence and hashes: `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Part 3 (report `c74f268b…`).
- Cause (reasoned, not proven): the VLM log records `descendant_startup_model_load_refused`; six co-resident services on one 8 GB GPU. No VRAM trace was taken.
- **PM decision pending user review:** B3 live stays not qualified for R2 and is not rerun. A rerun needs a capacity change (a smaller concurrent VLM footprint or the H200 profile), which is a configuration change after code freeze. Residual N5 (per-probe unredacted sub-reason in the report) moves to R3. README claim row updated.
## R2 code freeze: local full suite (2026-10-06, PM)

- `.tmp/pm-scripts/full_suite.ps1` on `65d748a`: 13067 passed, 49 skipped, 3 failed, coverage 88.66% (gate 85), 55 min, one worker. CI-scoped ruff, ruff format, flake8 (`src tests`) and mypy passed.
- Two failures were stale test expectations behind approved changes, fixed by the PM as test-only edits:
  - `test_sprint4_failure_contracts.py` still expected a 3600 s correction API deadline ceiling; decision 139 moved it to `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` (86400) in `511b1b4`. The row now probes 86400.1.
  - `test_weellm_runtime_pin.py` expected six WeeLLM pins in `configs/dev.yaml`; the decision 142 zero-reference `qwen-image-base-images-edit` route (`fb9271d`) is the seventh.
- One failure is timing-sensitive: `test_b3_cluster_smoke.py::test_probe_setting_override_applied[prompt-A blue sphere-editor_probe]` returned `incomplete` under full-suite load and passes in isolation (20 of 20 parametrizations). Its fixture uses 5-250 ms deadlines. Recorded as residual R3-T1 (widen the double's deadlines); no source change after freeze.
- The full suite was not rerun for these test-only edits (decision 120: CI is the canonical full suite); the 164 affected tests pass locally.
## User decision 149 (2026-10-06, user back)

- **Approved:** every PM decision pending review from phase E and the code freeze (keep WP8 report v001 with its stated gaps; dilation `not_run`; C06 FLUX rejected; C01 and C12 use the `hat` alternative for every family; the two test-only expectation fixes). The three R3 semantic attempt-3 decisions are approved (non-spatial edits on a host subregion refused, unknown visibility or region kind counts as introducing content, bare `&name` refused).
- **Qwen-Image WP8: fix the harness and rerun in R2** (overrides the PM's "no Qwen rerun"). Fix the release-check false stop, the first-row-stop baseline left `calibrating`, and the Qwen job-deadline slack; rerun Qwen with a new run id.
- **B3: fix and rerun once together with the Qwen work.** Add an unredacted per-probe sub-reason (residual N5) and per-service VRAM observation, raise `lease_timeout_seconds` above the longest probe GPU hold, then run B3 live exactly once. The user asked why services are not run one at a time; the PM explained that each service was already qualified alone, B3 is the cluster integration test, and services already take turns through the host GPU lease. A new candidate cause (reasoned): the 30 s lease timeout is shorter than the 300 s editor probe hold.
- **Order:** green CI on `06830a2` first, then the harness fix (high-risk lifecycle: Sol 6.1 implements; fresh Sol 6.1 plus Opus 5.5 review), the Qwen and B3 reruns, one more push and CI, then P8 on the final commit. The R3 batch merges last.
## CI run 37387858647 (`06830a2`, Windows plus Ubuntu): FAILED (2026-10-06, PM)

- Windows: 221 failed, 12201 passed, 51 skipped. Ubuntu: 11 failed, 12305 passed, 157 skipped. Lint and mypy passed on both.
- Root cause of most Windows failures (reproduced locally): since `4b61a5e` the ACL probe runs only the native Windows PowerShell 5.1, which inherits the CI step's PowerShell 7 `PSModulePath` and loads an incompatible `Microsoft.PowerShell.Security`, so every credential load fails. This is also a module-redirection gap in the trusted resolver. The local suite passed because the PM's shell is Windows PowerShell 5.1.
- Ubuntu: Windows-only doubles that patch `sys.platform` run on Linux (10), and one deep-nesting decoder refusal depends on the platform stack (1). Two Windows tests are separate (a timing bound, a regex).
- Fix task `tasks/R2_CI_FIX_TASK.md` (Sol 6.1, branch `r2-ci-fix-20261006`); main gets the fix and one CI dispatch before any other push. The harness fix (decision 149) continues in parallel.- 2026-10-06 PM: **CI fix attempt 1 done** (`r2-ci-fix-20261006` `b6b216e`; the Codex sandbox could not write the worktree index lock, so the PM committed the implementer's files and dropped its edits to STATUS, PROJECT_CONTEXT and IMPLEMENTATION_PLAN). Reviews running: fresh Sol 6.1 and Opus 5.5.
  - The fix changes `secrets.py`, `windows_acl_adapter.py`, `prompts.py` and four reviewed-* decoders, which sit in the hash scopes of the FLUX and Qwen HTTP and the served Images Edit reports. The harness fix touches `owned_service_events.py`, in the same scopes.
  - **PM decision pending user review:** merge both fixes, then run one requalification of only the reports the checkers report stale (same procedure as `tasks/R2_CODEC_REQUAL_TASK.md`), then the Qwen rerun and B3, then push and one CI dispatch. No partial push before that.- 2026-10-06 PM: **CI fix accepted and merged locally (`d20499e`, unpushed).** Attempt 2 (`44b6489`) fixed the Sol P2 (two authorization decoders now refuse over-deep input before parsing), the Opus P3-1 (tracked properties kill the latin-1 and escape-branch mutants), and pinned the trusted PowerShell working directory; a loadable forged `Get-Acl` module is ignored (tracked test). Delta re-reviews: fresh Sol 6.1 READY, Opus 5.5 READY.
  - PM integration on `main`: ruff, ruff format, flake8 (`src tests`) and mypy pass; every test file that imports a changed module (93 files) passes, 8256 passed, 13 skipped, `-n 2`.
  - `check_evidence_composition` now reports 7 stale entries (FLUX and Qwen HTTP, 5 served routes), as expected; requalification follows the harness merge.
  - Residuals: request admission has no depth bound matching the stored-JSON bound (fails closed; stored data peaks at depth 9); the native PowerShell child updates the account's `StartupProfileData-NonInteractive`; several unchanged stored-artifact parsers (`correction_runtime`, `correction_jobs`, `correction_production`, `candidate_coordinator`) have no pre-parse depth guard (listed in the task sweep; R3 depth-policy task).
  - Lessons recorded in `tasks/LESSONS_LEARNED.md` (CI shell environment, platform doubles, WP8 resume, `select-dilation` order, shared reviewer scratch).- 2026-10-06 PM: **Harness fix: round 2 reviews of attempt 2 (`275be25`).** Items A-F verified fixed by both reviewers (shipped B3 example dry run validates; allowlisted reason table; terminal missing baselines seal `step_baseline_missing`; mutants M-A to M-C killed; pre-debit deadline check for every family; all 130 `wp8-final-e` rows re-derive with 0 mismatches). Two P2s remain, both fail-closed: raw YAML reads in the B3 hold calculation (`KeyError` on valid profiles that omit optional SAM fields; Sol, reproduced) and holds taken from client timeouts instead of server limits for the VLM and embedding services (Opus, reasoned), which makes the single-GPU layout's lease budget unsatisfiable as configured.
  - **PM decision (decision 130 after round 2):** return a narrow attempt 3 with a stated invariant (holds from validated server-side limits; pairwise per-GPU-id rule; explicit refusal when unsatisfiable; a concrete single-GPU value set or a proof that none exists). The B3 live rerun proceeds only if a satisfiable single-GPU set exists; otherwise B3 live is recorded as unsupported on one 8 GB GPU.
- 2026-10-06 PM: **Harness fix merged locally (`61eecac`, unpushed).** Round 3 on attempt 3 (`9100411`): Opus 5.5 READY (P3 notes plus a `lease_budget_policy: guaranteed|best_effort` design note); Sol 6.1 NOT READY with two P2s, both fail-closed: F1, overlapping callers extend VLM and embedding holds past the computed bound; F2, the SAM waiter deadline uses the 600 s server ceiling instead of the 420 s probe timeout.
  - **PM decision pending user review:** merge attempt 3 as it is; F1, F2 and the Opus P3s are R2 residuals; `scripts/README.md` says the check covers one contention per wait, not a guarantee. **No B3 live rerun in R2:** attempt 3 proves that all four GPU services on one GPU are unsatisfiable under the strict lease rule, so the 8 GB single-GPU B3 topology is refused (`shared_gpu_lease_budget_unsatisfiable`). B3 live stays not qualified. Question for the user: add an opt-in `best_effort` lease policy (changes B3 evidence semantics) in R3?
  - Integration on `main`: ruff, format, flake8 and mypy pass; 29 test files importing changed modules, 1646 passed, 5 platform skips (`-n 2`). Conflict in `tests/unit/test_b3_cluster_smoke.py` resolved by keeping main's isolated child environment (superset of the branch change).
  - `check_evidence_composition`: 7 stale (FLUX and Qwen HTTP, 5 served Images Edit routes); `verify_evidence_bindings` passes. Next: GPU requalification of the 7, then the Qwen-only WP8 rerun with a new run id, then push and one CI dispatch, then P8.
- 2026-10-06 PM: **Requalification started** (`tasks/R2_HARNESS_REQUAL_TASK.md`, Sonnet 5.5 GPU operator) for the 7 stale reports on `b4da668`.
  - **PM decision pending user review: the Qwen rerun uses a reduced WP8 profile** (`tasks/R2_QWEN_RERUN_TASK.md`, run `wp8-final-q`, ignored `configs/evaluation/wp8-q.local.yaml`): the 7 cases whose main rows reached Qwen in `wp8-final-e` (C01, C03, C04, C06, C07, C10, C12), SDXL as the one base route that decision 131 and the contract require, no supplement, thinking or dilation strata, 2 GiB host RAM tolerance, and Qwen `candidate_timeout_seconds` 1640 s (the harness-fix floor). Reason: the harness change invalidates the `wp8-final-e` implementation freeze, so any rerun needs a new run id from `prepare`; a full matrix would repeat about 3 GPU hours and every SDXL/FLUX gate without adding Qwen evidence. `wp8-final-e` stays the base result; the new SDXL rows are a repeat control. Reversible: a full rerun remains possible.
- 2026-10-06 **User decision 150:**
  - Approves the reduced Qwen rerun profile (`wp8-final-q`, 7 cases, SDXL base control).
  - **B3: implement an opt-in `lease_budget_policy: best_effort` in R2** (default `guaranteed`), then rerun B3 live on the single 8 GB GPU with that policy.
  - **Fix Sol round-3 F1 and F2 in R2** (overlapping-caller hold extension for VLM/embedding; SAM waiter deadline from the caller probe timeout).
  - PM sequencing: the B3 work is implemented on a worktree branch in parallel with the GPU requalification and `wp8-final-q`. It merges only after `wp8-final-q` is sealed, because WP8 freezes a package-wide implementation closure. It stays inside `b3_cluster_smoke.py`, configs, tests and docs, so the qualification hash scopes (`gpu_lease.py`, `qwen_service.py`, `openai_embeddings.py`, `owned_service_events.py`, `sam3_service.py`) are not touched. If a correct fix needs one of them, the implementer stops and reports. Then the B3 live rerun, push and one CI dispatch, P8, artifact, report, R3 merge.
- 2026-10-06 **User decision 151:** the user is away again. Finish the plan. R3 work that can run in parallel with R2 runs now, on its own worktree branch, and merges in the R3 batch after the R2 push (decision 146 rules: at most 4 agents, pytest at most 2 workers; laptop heat allows 2-3 heavy agents).
  - **PM selection (pending user review):** R3-D depth policy now (Sol 6.1). The CI-fix inventory lists 91 JSON parse sites without a pre-parse depth guard, plus request admission. `b3_cluster_smoke.py` is excluded while the B3 task edits it.
  - The WP8 harness residuals from `wp8-final-e` (HTTP 422 `prompt_too_long` classification, HTTP 409 at candidate review) start when the B3 implementer frees a slot.
  - R3-T1 (B3 test-double deadlines) is folded into the B3 review delta, because it is the same test file.
- 2026-10-06 PM: **Post-merge requalification PASS.** 8 reports regenerated under `runs/r2-final/20261006-031449/` (7 stale plus the unbound WP8-ID Qwen refs-0 report). `configs/dev.yaml` rebound (16 evidence lines). Both checkers exit 0 on `dev.yaml` and on the derived WP8 Qwen profile; 548 targeted tests pass. See `tasks/R2_HARNESS_REQUAL_TASK.md`.
  - One stale test, `test_b3_acl_all_tracked_runtime_profiles_still_load`, asserted 6 service profiles while 10 are tracked (the harness merge added the B3 examples). The PM made it compare against the tracked list itself (`041eaba`). Lesson: tests that sweep tracked config files must be in the delta set when config files are added.
  - **Qwen WP8 rerun `wp8-final-q` started** (Sonnet 5.5 operator, reduced profile). `src`, `scripts` and tracked `configs` stay frozen on `main` until it is sealed.
  - B3 best_effort: round 1 by fresh Sol plus Opus, both NOT READY. The two P2s (unrelated counter rise relabels real failures as lease timeouts; configuration snapshot drift) and four P3s are triaged; attempt 2 is running. R3-D depth policy (Sol) is running on `r3-depth-20261006`.
- 2026-10-06 PM: **B3 best_effort accepted** on `r2-b3-best-effort-20261006` (`642e982`). Delta re-reviews: fresh Sol 6.1 READY, Opus 5.5 READY; 408 delta tests pass. Non-blocking notes: a function-style test factory falls back to `gpu_live` on refusal; caller-supplied `profiles` to `run_cluster` skip the service-identity checks (the CLI always passes a validated load). The branch merges after `wp8-final-q` is sealed; then the single-GPU B3 live rerun uses `scripts/b3-launcher.single-gpu.example.json` (expected outcome `incomplete`/`lease_wait_timed_out`, which proves lease sharing and the ownership, TLS and teardown boundaries, not timeout freedom).
  - `wp8-final-q`: the SDXL fork gate is filed (8 packets, identity-only rebinds of the `wp8-final-e` packets); fork and support-preview are running.
- 2026-10-06 PM: **`wp8-final-q` SDXL support-preview gate filed** (7 identity-only rebinds of the `wp8-final-e` v3 decisions, SAM output byte-identical; C04 stays `decision_absent`); `execute --family sdxl` is running. Record: `tasks/R2_QWEN_RERUN_TASK.md`.
- 2026-10-06 PM: **R3 parallel work (decision 151).**
  - R3-D depth policy, attempt 1 `fc39fad`: fresh Sol 6.1 NOT READY with two reproduced P2s. F1: the closed parser inventory misses callable indirection (`getattr`, aliases, `partial`). F2: knowledge filesystem depth refusals map to 409 or 500 instead of a typed integrity refusal. The Opus 5.5 review is running; the PM triages both reviews together.
  - R3-W WP8 harness residuals, attempt 1 `50d465a` on `r3-wp8-resid-20261006`: durable editor input refusals (such as `prompt_too_long`) now settle only their row. The Sonnet 5.5 review is running.
  - **Correction (Sonnet review, reproduced):** the two refusals are distinguishable without any wire change. A coordinator refusal such as `composite_evidence_unbound` returns 422 `candidate_review_invalid`; only a stale ETag or a conflict returns 409. Attempt 2 (Sol) settles a 422 only after a store re-read shows the job unchanged, and fixes a second P2: a non-allowlisted code must not stop the run before its durable receipt. The cause of the 409 recorded live for C06 in `wp8-final-e` was inferred by the operator, not captured, so it stays unexplained.
- 2026-10-06 PM: **R3-W accepted** on `r3-wp8-resid-20261006`. Attempt 2 (`2e8ea44`) was reviewed by Sonnet 5.5 in two rounds. The PM fixed R1 (`76a9f4e`, contract reason mapping for failed jobs), and the reviewer verified the delta as READY. Durable editor input refusals now settle only their own row. A 422 `candidate_review_invalid` settles a row only after a store re-read shows the job unchanged. Residuals N6-N8 are non-blocking (no false accept, receipt always written). It merges in the R3 batch.
- 2026-10-06 PM: **`wp8-final-q`**: SDXL is sealed. All 6 SDXL candidates were rejected, as in `wp8-final-e`. The dilation selection is empty by profile design. Qwen is admitted on the refs-0 report, and the 7 Qwen fork packets are filed. Fork and support-preview are running.
- 2026-10-06 PM: **R3-D accepted** on `r3-depth-20261006` (attempt 3 `29aad09`, Sonnet 5.5, after two Sol attempts).
  - Round 3 reviews: Opus 5.5 READY. Sol 6.1 found five more reflective escapes of the static parser-inventory gate (`importlib.util` loaders, evaluated annotations, `vars(builtins)`, a cross-module `TypeAdapter`). No production code uses them.
  - **PM decision pending user review:** accept under decision 130 (round 3 exceeds the two-round limit; the runtime depth guard is verified). Record residual R3-D-G1 with a follow-up to refuse reflective parser acquisition in the gate. Details: `.tmp/worktrees/r3-depth/tasks/R3_DEPTH_POLICY_TASK.md`.
- 2026-10-06 PM: **`wp8-final-q` sealed and validated.** Manifest `70d6e937…`, valid, 39 rows, 13 generation debits, delivery label `three_editor`. 22 emitted images (SDXL 6 raw + 5 final, Qwen 6 raw + 5 final). Every Qwen gate was filed by the PM: forks, support-preview decisions, and candidate reviews rejecting C03, C06, C07 and C12. Record: `tasks/R2_QWEN_RERUN_TASK.md` rounds 2-8. Sol 6.1 primary scoring is running.
  - **Corrected root cause of the Qwen `timed_out` rows** (C01 306.7 s, C10 310.6 s in `wp8-final-q`; C01 305 s in `wp8-final-e`). The earlier "job-level deadline" diagnosis above (phase E, defect 3) is wrong. Read-only RCA: `.tmp/wp8-operator/qwen-timeout-rca.md`.
    - The Images Edit and Gemini routes pass `context.support_deadline_monotonic` (`t0 + support_timeout_seconds` = 300 s) into support assembly.
    - `support_assembly.py:1293` copies it into `CorrectionPipelineInput.deadline_monotonic`.
    - The whole pipeline therefore times out at `result_gate` 300 s after the candidate starts, although the candidate budget was 1620 s.
    - `61eecac` raised only `candidate_timeout_seconds`, which cannot affect this deadline. C07 and C12 passed the gate with under 1.2 s to spare.
  - **PM decision pending user review (decision 151, user away):**
    - Seal `wp8-final-q` as is. C01 and C10 stay `timed_out` candidates with the corrected cause, and they are still scored.
    - No config-only reduced rerun (support 600 s, candidate 1940 s). It would need a new run id and every gate redone, and the code fix supersedes it.
    - The code fix is R3-T on `r3-deadline-20261006`. The pipeline runs on the candidate deadline, and support assembly keeps the support deadline. Both routes are covered.
    - The same task adds `candidate_outcome_not_retry_safe` to the `wp8_report.py` REVIEW terminal stops. Without it the report leaves Qwen C01 and C10 unprocessed, so `run_accounting` stays false for `wp8-final-q`. That is a stated residual of this run.
    - The fix touches the Images Edit served-evidence hash scope, so requalification happens at the R3 merge.
- 2026-10-06 PM: **`wp8-final-q` scored, reported and delivered.**
  - **Primary scores:** Sol 6.1 (`wp8-primary-sol`) scored 22 of 22 images; import file `runs/wp8-inputs/wp8-final-q-primary-scores.json` `25717db1…`. Visually acceptable: SDXL 0/11, Qwen 3/11 (C06 raw, C07 raw, C10 final).
  - **PM sample (`wp8-pm-opus`):** `pm-sample.json` `42cf7ee9…`, best case C07, worst case C12, plus 3 random images: 11 images, all viewed and scored by the PM.
    - Visual acceptance agrees on all 11.
    - Three C07 verdict-level disagreements were adjudicated, all not visually acceptable. For the two SDXL C07 images the PM adopted the primary's umbrella and person verdicts. For Qwen C07 final the PM keeps the street goal violated because of the ghost umbrella outline.
    - File: `runs/wp8-inputs/wp8-final-q-pm-scores-and-adjudications.json` `ff0cf023…`.
  - **Report v001:**
    - Completeness flags: `scoring: true`, `lifecycle: true`, `run_accounting: false`, `comparison_complete: false`. The blocker is the 2 unprocessed rows, Qwen C01 and C10 (`candidate_outcome_not_retry_safe`, the R3-T allowlist residual).
    - The release check stayed clean, unlike `wp8-final-e`.
  - **Delivery:** private artifact https://claude.ai/artifact/5UBgrjGXr42GmwN8F3aVLG, published in two batches.
    - Verified: 32 of 32 asset sizes match the packet, and 3 assets were re-downloaded with matching SHA-256.
    - Receipt `reports/v001/delivery-receipt.json` `5b1909d2…`.
  - **Qwen findings, reasoned:**
    - The raw edits are often semantically strong: C06 twilight, C07 hold, C10 recolour.
    - The `deterministic_composite` inside the approved support mask clips Qwen's whole-frame regeneration. It cut the C07 canopy and the C01 and C12 emblems at a rectangle. Only C10 final survives composite.
    - SDXL failed every case.
  - **`src` is free again.** Next: merge B3 best-effort, integration checks, then the B3 single-GPU live rerun.
- 2026-10-06 PM: **B3 best-effort merged into `main`** (`72dcfbe`, branch `642e982`).
  - Integration checks pass: ruff, format, flake8 and mypy (172 files).
  - 27 test files that touch B3, configs or service profiles: 5227 passed, 20 platform skips (`-n 2`).
  - `check_evidence_composition` and `verify_evidence_bindings` on `configs/dev.yaml`: failures 0. No requalification is needed.
  - The single-GPU B3 live rerun (one run, `best_effort`) is running with a Sonnet 5.5 GPU operator.
  - R3-T attempt 1 (`7206f4a` on `r3-deadline-20261006`) is in review by a fresh Sol 6.1 and Opus 5.5.
- 2026-10-06 PM: **B3 single-GPU best-effort live run: FAILED `boundary_refused`** (exit 3, 592.5 s, report `c6fcd7ad…`; record `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` Parts 4 and 4b).
  - The first attempt failed `unexpected_exception` in 49 s before any service started: the tracked `configs/services/editor-sdxl-b3-single-gpu.example.yaml` binds stale SDXL base evidence (operator setup; report `7c2429fd…`). The PM authorized one corrected run with the ignored `configs/evaluation/b3-be-editor-sdxl.local.yaml`.
  - Corrected run: all six services started; SDXL concurrency and Images Edit qualification passed; key, TLS, plaintext and wrong-key boundary checks passed for all six; idle lease passed for the four GPU services. Proven: the VLM model load was refused after its 30 s GPU lease wait (`descendant_reason_gpu_lease_timeout`); job-0 `incomplete`/`lease_wait_timed_out`, job-1 cancelled; no job completed; editor-0 probe `service_http_refused` (cause unresolved). Teardown proven: six children reaped, ports free, VRAM 0 MiB.
  - **PM decision pending user review:** decision 150's single rerun is spent. B3 live stays not qualified on one 8 GB GPU; no further live run in R2. R3 residuals: the dry run does not check evidence currency; a generic transport exception maps to the opaque top-level `boundary_refused` (`b3_cluster_smoke.py:1564-1566`); editor-0 refusal cause; no lease wait/hold durations in the report. A completed single-GPU job would need a longer `service_lease_timeout_seconds.vlm` or fewer co-resident services (user choice).
- 2026-10-06 PM: **Codex usage limit reached** (until 2026-10-10 05:22). R3-T attempt 2 by Sol made no edit, so it costs no ladder budget. **PM decision pending user review:** Claude-only mode (AGENTS.md section 13) until Codex returns. R3-T attempt 2 goes to Sonnet 5.5 (tier 2, `sonnet-implementer-high`). R3-T round 1: Sol NOT READY (reproduced P2, support assembly finishing after its deadline still reaches the editor, all support classes), Opus READY with two P3s; triage in the R3-T task file.
- 2026-10-06 PM: **R2 second push `06830a2..de33caf`** (47 commits; outgoing diff checked: no `.secrets/`, `models/`, `runs/`, `.tmp/`, local profile, weight or image file, no blob over 1 MB). **CI run `37446467035` (Windows plus Ubuntu): FAILED.**
  - Ubuntu: 12606 + 633 tests passed, coverage 88.35%; the step "Verify synchronized implementation gates" (`cpu-ci.yml:142`) still asserts the AGENTS.md headings from before release 0.20.
  - Windows: 6 failed, 12718 passed. Real-ACL tests fail on the runner only (local code page is 65001): the ACL probe and the B3 DACL restriction pass the path to Windows PowerShell 5.1 through stdin in the ANSI code page while the script decodes it with the console code page (non-ASCII names, reasoned); every real `Set-Acl` restriction also fails there, ASCII names included (owner change on an elevated-admin runner, hypothesis). The timing-sensitive `test_probe_setting_override_applied` double (R3-T1) failed again.
  - R3-T accepted on `r3-deadline-20261006` (`5bf6376`, acceptance `a5aa8d0`): round 2 by fresh Opus 5.5 and Sonnet 5.5, both READY; 24-file delta 4418 passed. Merges in the R3 batch.
  - **Fix task `tasks/R2_CI_FIX2_TASK.md`** (Sonnet 5.5, branch `r2-ci-fix2-20261006`). **PM decision pending user review:** fix the real defects rather than skip tests. `secrets.py` sits in the FLUX/Qwen HTTP and served Images Edit hash scopes, so a GPU requalification of the stale reports follows the merge, then one CI dispatch, then P8.
- 2026-10-06 PM: **CI fix 2 accepted and merged** (`9a4e30e`; branch commits `bbcc99d`, `442452f`; Sonnet 5.5 implementer, 2 attempts).
  - **Round 1:** Opus 5.5 NOT READY with one P1: the SDDL alias `LA` for the RID-500 Administrator was refused by the text comparison of SIDs, and this is the probable cause of the runner's ASCII-path failures. Sonnet 5.5 NOT READY with one P1: a Windows-simulating test failed on Ubuntu.
  - **Round 2 (delta):** both READY.
  - **What changed:**
    - Paths go to PowerShell as ASCII base64 of UTF-8.
    - DACLs are written with `File.SetAccessControl`, without an owner write.
    - The probe derives the current SID's SDDL spelling, and the validator accepts only that and the canonical SID.
    - The B3 sampling double is gated.
    - The CI gate step uses the release 0.20 headings, and the Windows job prints `whoami /user`.
  - **PM integration on main:** ruff, format, flake8 and mypy (172 files) pass; 26 delta test files, 1479 passed, 8 skipped.
  - `check_evidence_composition`: 7 stale (FLUX and Qwen HTTP, 5 served routes), as expected. The requalification (`tasks/R2_CIFIX2_REQUAL_TASK.md`, Sonnet GPU operator) is running.
  - Lessons recorded in `tasks/LESSONS_LEARNED.md`.
  - Residual: that the GitHub runner account is RID 500 is reasoned; the next CI log shows it.
- 2026-10-06 **User decision 152:**
  - (a) P8 audit runs now with Fable 5.1 instead of Astra (Codex usage limit until 2026-10-10). An Astra audit may still run later.
  - (b) B3 live is recorded as not qualified on one 8 GB GPU. The B3 residuals go to R3: the dry-run evidence-currency check, the opaque `boundary_refused`, the editor-0 refusal cause, and lease wait/hold durations.
  - (c) All PM decisions pending user review up to this point are approved: seal `wp8-final-q` as is; accept R3-D after review round 3 with residual R3-D-G1; the R3-T scope expansion to `support_assembly.py`; Claude-only mode while Codex is unavailable; fix the real CI defects and requalify rather than skip tests; no further B3 live run in R2.
- 2026-10-06 PM: the user is away again (no-blocking-questions rule applies). Continuing: requalification, push, one CI dispatch, P8 (Fable 5.1), R2 artifact and report, then the R3 batch.
- 2026-10-06 PM: **R3 proposal (not a decision):** the user asked why Qwen-Image-2.1 is rejected so often although its raw edits look good.
  - **The PM analysis of `wp8-final-q` found these causes:**
    - C01 and C10 are deadline-bug rows (fixed by R3-T).
    - C07 and C06 are composite or certification limits: Qwen regenerates the whole frame, and `deterministic_composite` restores the original pixels outside the approved mask, so a ghost outline remains; a global edit has no certifiable composite.
    - C03 and C12 are real semantic misses (reflection; eight-ray count) plus composite seams.
  - **Proposals for the user's decision:**
    - (1) Rerun Qwen C01, C10 and C07 after the R3-T merge.
    - (2) Design a preservation strategy for whole-frame editors, such as a mask derived from the actual change region or verifier-based preservation instead of a pixel composite. This touches the AGENTS.md pixel-integrity rules, so it needs explicit user approval.
- 2026-10-06 **User decision 153 (preservation redesign):**
  - (a) Implement the Fable-advised design: first B, a deterministic `bounded_drift` technical check (outside support and per protected region: tolerant gross-leak ratio, largest changed component, downsampled SSIM plus Sobel edge agreement, CIEDE2000 mean/p95, global shift; per-route thresholds; shadow-mode calibration); then A, a new `preservation_mode` value becomes the default and Qwen uses `native_only`. Plus the explicit evidence classes `pixel_exact_certified`, `bounded_drift_verified`, `semantic_only` and `unverified`, a seam metric for composite routes, and no adaptive composite. The Fable advice is recorded in `tasks/R3_BOUNDED_DRIFT_TASK.md`.
  - (b) An approved global edit may pass automatically when the visual verifier confirms the target and the structural metrics (edge agreement, largest changed component) show no lost or added object; colour metrics are exempt for it.
  - (c) Start now on its own worktree branch, in parallel with R2 completion; it merges in the R3 batch.
  - The user's reasoning: the corrected images are themselves generated, so users never see the original pixels and care about the output matching the prompt with content not changing much.
- 2026-10-06 **R3-P launched:** Opus 5.5 tier 3 attempt 1 (`opus-implementer-xhigh`), branch `r3-bounded-drift-20261006`, brief `tasks/R3_BOUNDED_DRIFT_TASK.md`. The Gemini pre-mortem (agy job `premortem-bounded-drift-1006b`, 0 denied actions) is triaged into the brief.
- 2026-10-06 **User decision 154:** the FLUX.2 Klein Images Edit route also becomes `native_only` under R3-P, like Qwen (a native t2i and reference model). SDXL keeps `deterministic_composite` unless calibration says otherwise.
- 2026-10-06 **User decision 155:** R3 automatic in-request retrieval.
  - The query comes from the prompt, option (a).
  - Per keyword: top-k, but only above a threshold, plus a per-keyword limit and a total limit.
  - The editor prompt names each reference by image index.
  - The convention applies to the current correction pipeline too.
  - Research and a clear design come before any code.
- 2026-10-06 **User decision 156:**
  - Mixed preservation strategies are allowed in one ordered chain, with each candidate binding its own strategy and evidence class (relayed to R3-P).
  - A keyword with no match above the threshold drops only the reference part; text-only correction still runs.
  - Trigger: `on_vlm_mismatch` is the default and `always` is an option, and a comparison flow evaluates both.
  - Over the cap: the highest scores, with at least 1 image per keyword, then the lowest keywords dropped, recorded.
  - The reference limit is set per deployment: about 2 on dev, about 10 on a server.
- 2026-10-06 **R3 auto-retrieval design:**
  - Branch `r3-auto-retrieval-20261006` (`3c82ebe`, `b442c24`): `tasks/R3_AUTO_RETRIEVAL_DESIGN.md`, the code map, and research note N058.
  - **User decision 157:**
    - unstated facets are unconstrained;
    - the identity metric is VLM-judged first;
    - qualify FLUX Klein references (2-3 at 1024) on dev and keep the order `[flux2-klein, sdxl]`;
    - start A1 now.
- 2026-10-06 **R3-A1 launched** (prompt compiler plus index naming in the current routes): Opus 5.5 tier 3 attempt 1, brief `tasks/R3_A1_PROMPT_COMPILER_TASK.md` on that branch.
- 2026-10-06 **User rule (research gate):** agents must research primary sources before code and show a `Research evidence` table. Recorded in AGENTS.md/CLAUDE.md §3 (release 0.21), `tasks/AGENT_TASK_TEMPLATE.md` and LESSONS_LEARNED (`cdecd3c`), and relayed to the running agents.
- 2026-10-06 **In parallel:**
  - the Gemini pre-mortem for A2 and A3 (agy job `premortem-r3-retrieval-1006`);
  - research note N059 on calibration and evaluation design (Sonnet 5.5).
- 2026-10-06 PM: the user is away again (no-blocking-questions rule applies). Next steps:
  - finish the requalification;
  - commit the rebinding;
  - push and run one Windows+Ubuntu CI;
  - P8 (Fable 5.1);
  - the R2 report and artifact;
  - A2/A3 after the pre-mortem, when an Opus slot frees up.

## User decision 158 and the R2 requalification close (2026-10-06, PM)

- **User decision 158** was answered before the user left.
  - R2 closes and pushes on the current WeeLLM pin `de0fa799`.
  - R3 bumps WeeLLM to upstream main HEAD `f9330d1` (2026-10-01). It is 17 commits ahead and 0 behind (`gh api compare`). The bump runs on its own worktree branch.
  - Installing `triton-windows` into the project `.venv` is approved, because WeeLLM now declares `triton-windows` on win32 and `triton` on linux. Pin its version and run `pip check`.
  - After the bump, the FLUX Klein and Qwen-Image-2.1 GPU requalification runs in the R3 batch requalification.
  - Upstream changes that touch our routes:
    - the Qwen2.5-VL edit encoder no longer offloads its visual tower (a VRAM risk on 8 GB);
    - buffer eviction to meta is removed;
    - the VAE-decode defrag resets the streamer's resident flag;
    - pre-Ampere GPUs disable flash SDP;
    - LoRA support with an automatic `hf_hub_download`;
    - new GGUF keymaps, including `qwen_image`.
- **CI fix 2 requalification: PASS.**
  - The chain completed at 14:27Z. All 7 stale reports were regenerated under `runs/r2-final/20261006-122105/` (steps 03, 06, 07, 10, 11, 11b, 13), every one with exit 0.
  - The PM reran both checkers: `check_evidence_composition.py` and `verify_evidence_bindings.py` exit 0 on `configs/dev.yaml`.
  - The PM reran 10 dev-profile evidence test files:
    - 579 passed and 1 skipped.
    - `test_images_edit_qualification.py` had 13 setup errors and 1 failure, because the requal agent's teardown deleted the shared `.tmp/cifix2-requal` basetemp during the PM run. Rerun with its own basetemp, it gave 112 passed.
  - flake8, ruff check, ruff format and mypy are clean.
  - Commit `6e1ccc7` was pushed (`de33caf..6e1ccc7`).
  - CI dispatch 37479964155 (Windows plus Ubuntu) is running. Push run 37479964298 was cancelled by the CI concurrency group.
- **R3 launches.** A2 (knowledge auto-retrieval, Opus xhigh) started on `r3-retrieval-a2-20261006` at `94a221a`, which holds the pre-mortem and the brief.
  - The brief drops `min_fused_score`: N059 shows a fused-score threshold cannot separate matches.
  - It binds `record_text_form` into `threshold_set_digest`.
  - N059 is written and is uncommitted in the A1 worktree; it will be committed when A1 hands off.
- **PM decision pending user review.** A knowledge-service outage in automatic mode gives a text-only correction with `references_unavailable` recorded. It never blocks and never fakes a match. This is consistent with decision 156.

## CI run 37479964155 (`6e1ccc7`, Windows plus Ubuntu): FAILED, test-only fix (2026-10-06, PM)

- **Windows:** 6 failed, 12871 passed and 57 skipped in 55 min. The CI fix 2 ACL failures are gone. The 6 failures were load-sensitive test-only wait bounds; see `tasks/LESSONS_LEARNED.md`.
- **Ubuntu:** cancelled at the 60 minute job limit at 98 % with no failure. Its progress was about 1.5 times slower than run 37446467035 (94 % at 35 min against 22 min), with the same slow-test set.
- **PM fix (test-only).** The hang bounds are named constants:
  - `_HANG_BOUND_SECONDS = 30.0` in `test_sam3_asgi_service.py`, 4 sites; the latency assertion `elapsed < 0.3` stays, as the behaviour under test;
  - `_HANDSHAKE_SECONDS = 120.0` in `test_b3_wire_ownership.py`;
  - explicit 60 s and 120 s candidate timeouts in the `test_reviewed_placement.py` composition.
- **Checks.** 168 passed across the 3 files and 3 importers of the edited helper (`-n 2`). No assertion changed, so mutants are `not_run` (literal-only change to test bounds).
- **Next.** Redispatch CI once. Decision 115 keeps the 60 minute job limit, so an Ubuntu timeout on a slow runner is recorded rather than worked around by raising the limit.

## R3 WeeLLM bump phase 1 accepted (2026-10-06, PM)

- **Branch.** `r3-weellm-bump-20261006` is at `3bded69`.
  - Opus implementer `e2e93c8`: 23 files, every pin and label site moved to `f9330d1edf9c93424ba156b278245f153abd6cf7`, plus `triton-windows==3.8.0.post29` on win32 and `triton==3.8.0` on linux.
  - Fresh Opus review: READY WITH FIXES, no P0-P2.
  - PM fixes for F1-F3 are in `3bded69`.
  - The phase-2 helper scripts are archived in `.tmp/pm-archive/r3-weellm-bump/handoff/`.
- **Correction to the decision-158 entry above.** The Qwen2.5-VL visual-offload change does not reach our routes: the Qwen-Image-2.1 model index names `Qwen3VLForConditionalGeneration`. There is no VRAM risk from it.
- **The R3 GPU batch after phase 2 must also requalify:**
  - SDXL service concurrency (its scope includes `qwen_prompt_contract.py`);
  - every served Images Edit route, including SDXL.

  FLUX and Qwen-Image-2.1 are requalified as planned.
- **Before the GPU batch:** add `triton` and `triton-windows` to `SERVED_RUNTIME_DISTRIBUTIONS`.
- **Merge constraint.** Phase 1 must merge together with the phase-2 install. In between, FLUX and Qwen workers on `main` refuse the installed `de0fa799` build.

## CI run 37489438993 (`d8bfba4`, Windows plus Ubuntu): FAILED (2026-10-07, PM)

- **Windows:** 3 failed, 12874 passed and 57 skipped in 45 min.
  - The 6 earlier load flakes are fixed.
  - The new failures are in `test_b3_best_effort.py::test_both_policies_preserve_lifecycle_and_observation`, 3 parametrizations, each reporting `failed` instead of `boundary_observed` or `incomplete`. Run 37446467035 hit the same class in `test_b3_cluster_smoke.py`.
  - The shared B3 harness fixture uses millisecond wall-clock bounds while its runtime double runs real threads.
- **Ubuntu:** cancelled again at the 60 minute job limit, at 97 %.
  - Progress was about 1.75 times slower than run 37446467035 (36.5 min in total) uniformly across every segment.
  - The runner image (`ubuntu24/20260927.320`) and the installed packages are identical to that run. The slowdown is the runner hardware, not a test.
- **CI fix 3:** a Sonnet 5.5 agent is fixing the B3 harness flake class on branch `r2-ci-fix3-20261007` (base `63e3cf6`), test-only. The PM integrates it on main, then dispatches CI once.
- **PM decision pending user review (decision 115 keeps 60 minutes).**
  - The PM did not raise `timeout-minutes`.
  - If the next run's Ubuntu leg again exceeds 60 minutes on a slow runner, CI cannot go green without a user decision. The options are:
    - **(A)** raise only the Ubuntu job limit to 90 minutes;
    - **(B)** keep 60 minutes and retry (about 100 billed minutes per attempt);
    - **(C)** profile and shorten the slowest Ubuntu tests first.
  - Until then, P8 and the R2 final report wait for a green run.
- **Agents.** R3-P, A1 and A2 were cut off by the Claude session limit at about 19:20Z on 10-06. They were resumed on 10-07 from their transcripts.

## R3-A2 attempt 1 handed off (2026-10-07, PM)

- **Attempt.** Opus 5.5 attempt 1 is committed on branch `r3-retrieval-a2` as `d70918e`: 32 files, 180 new CPU tests (1 symlink test skipped on this host), 11 of 11 targeted mutants killed, lint and mypy clean.
- **Route.** `POST /knowledge-v1/auto-bundles` plus the bundle and blob read routes, under the scoped `correction_retrieval` principal. Disabled in all 14 profiles.
- **Review.** High-risk, Claude-only mode: two fresh reviewers at least as strong as Opus 5.5. Reviewer 1 (opus-qa-high) started. Reviewer 2 starts when an agent slot frees (cap of 4 agents).
- **Hash scope.** 8 evidence-hashed modules changed. FLUX.2 private HTTP, Gemini reference smoke, Images Edit served and Qwen-Image 2.1 evidence must be requalified or rebound at the R3 batch merge.
- **Follow-up task (not yet opened).** The existing curator `/knowledge-v1/bundles` routes serialize set-valued fields in hash-seed order. Digests are unaffected; the bytes are not canonical across processes.

## R3-P attempt 1 stopped at calibration (2026-10-07, PM)

- **Committed.** Opus 5.5 attempt 1 is committed on `r3-bounded-drift-20261006` as `8926998`, including the pre-mortem file that its test reads. It contains the bounded-drift check, its settings and gate wiring, the calibration tooling and N057.
- **Not adopted.** No profile selects `bounded_drift`, and no thresholds were adopted.
- **Calibration run 2.** The local (35/35 and 23/23) and global (20/20 and 20/20) checks separate. Seam detection found 13 of 15 defects. No protected recolour test was visible enough to count.
- **PM decision pending user review: N057 option 1.**
  - Run one more pre-registered calibration attempt, with a stronger seam check and a visible protected recolour, as R3-P attempt 2 (Opus 5.5, tier 3).
  - No learned metric is added.
  - This is reversible: no profile changes until a run separates.
  - Attempt 2 starts when an agent slot frees.
- **Further PM decisions pending user review:**
  - **NumPy.** It is not in the runtime manifest. Phase A stays blocked until the user approves adding it; until then `bounded_drift` fails closed.
  - **Semantic mode.** Semantic mode now caps at NEEDS_REVIEW (triage 8). The target mode for the 7 example profiles and 2 evaluation case files that use semantic is decided in phase A.
  - **WP8 harness.** `wp8_evaluation.py:990-995` requires a composite, which blocks a Qwen `native_only` rerun. It is fixed in phase A.
  - **Deployment mode.** Whether the deployment mode should be a floor for the request mode is not reachable today. It is recorded as an R3 residual.
- **Note numbers.** N057 (bounded drift), N058 and N059 (retrieval) do not collide across branches.

## R3-A1 attempt 1 handed off (2026-10-07, PM)

- **Commits.** Opus 5.5 attempt 1 is committed on the `r3-auto-retrieval` branch as `a159acb`. N059 has its own commit, `4a78bf5`.
- **Change.** A deterministic reference-aware prompt compiler with Qwen indexed, FLUX compact v2, Gemini "IMAGE n OF T" and SDXL listener adapters. Qwen evidence moves to v7, and the FLUX reference projection to v2.
- **Checks (CPU only):**
  - static checks clean;
  - 172 compiler tests;
  - delta batches: 8,109 + 1,377 + 48 passed;
  - 10 of 10 mutants killed.
  - The 17 `ProjectPathError` failures come only from the worktree having no `.venv`; they fail identically at `b442c24`.
- **Review.** It touches evidence binding, so it is reviewed to the high-risk standard by one fresh opus-qa-high reviewer (Claude-only mode, single reviewer). The review has started.
- **PM check of the cleanup report.** The agent deleted 16 tokenizer and processor copies under `models/editors` inside its worktree. The worktree `models/` is a plain directory holding only `README.md`, not a junction. The canonical `models/editors` artifacts are intact.
- **Open items:**
  - P1-P10 are PM decisions pending user review (see the task file).
  - At the R3 merge, all Qwen evidence must be requalified as v7 and all FLUX reference evidence as v2.
  - The user's ignored local file `configs/evaluation/wp8-flux2-reference.local.yaml` needs the v2 projection (P10).

## R3-A2 attempt 1 returned; attempt 2 started (2026-10-07, PM)

- **Reviews.** Both reviewers returned attempt 1 (RETURN). The shared P1: rights and transfer-policy records are used from the index snapshot, not the current store. A curator who revokes the cloud right still has the reference reach a cloud editor until the index is rebuilt. The same gap exists in the curator `/bundles` freeze, which uses the same helper.
- **Triage.** T1-T7, recorded in the A2 task file as commit `b941157`:
  - T1: the P1 above.
  - T2: a P2, script classification that refuses valid Japanese and Latin keywords.
  - T3-T7: P3s on invisible characters, the query cap, non-finite cosine, a test gap, and the deadline and lifecycle.
- **PM decisions pending user review:**
  - **D2:** the idempotency key includes the destination, and replaying an expired bundle returns 410.
  - **D7:** byte and pixel limits drop only that candidate, while integrity faults fail the request with 409.
  - **Facets and applicability:** revisions stay tolerated (residual T1-r).
- **Attempt 2.** Opus 5.5, tier 3, attempt 2 of 4, is running.

## R3-A1 accepted with residuals (2026-10-07, PM)

- **Review.** One fresh opus-qa-high reviewer gave ACCEPT WITH RESIDUALS: no P0-P2, six P3s. The triage is in the A1 task file at commit `6be0760` on `r3-auto-retrieval`.
- **Fixes at integration:**
  - F2: a coordinator test for `editor_prompt`.
  - F4: a separate reason code for compiler refusals.
  - F2 and F4 together get one fresh reviewer.
  - The PM fixes the F3 wording and the F6 literal rows.
- **Residuals.** F1 and F1b: the plan-text index guard is a denylist. They are revisited with A3, and raised in severity if plan text can arrive unreviewed.
- **Operator action at the R3 merge (F5).** Twelve ignored local Qwen profiles `configs/evaluation/*.local.yaml` still use `edit_instruction_v06`; they must be updated or they refuse to load.

## R3-P attempt 2: synthetic separation, held-out failure; BLOCKED on the user (2026-10-07, PM)

- **Attempt 2.** Opus 5.5 attempt 2 is committed on `r3-bounded-drift-20261006`. It adds:
  - a CIEDE2000 seam tone term (`seam_tone_step`, report schema `bounded-drift-v2`);
  - a visible protected recolour, YIQ Q+16 tint with ΔE00 of at least 5 including neutrals;
  - dual seam geometries.
- **Run 3 separated on every scope:**
  - local 35/35 and 23/23;
  - global 20/20 and 20/20;
  - protected 9/9;
  - seam 30/30 and 18/18.
- **Held-out WP8 evaluation (run once).** The thresholds `2dcad4b8…` were frozen before any held-out candidate was opened. Only 4 of 16 labels agree: all 4 bads were refused, and all 12 goods were refused too (fail-closed).
  - Qwen native raws are displaced by 2 px.
  - Accepted FLUX composites show tone steps of 15.6-22.1.
  - Real global relights reach edge SSIM of only 0.51-0.80.
  - Noise floor: Qwen 0/5, FLUX 4/10, SDXL 5/9.
  - The synthetic known-goods do not model real editor output. No thresholds were adopted, and no profile selects `bounded_drift`.
- **State: BLOCKED, needs the user's choice among the N057 options.**
  - **(1) Real-data calibration per route.** The PM diagnoses the Qwen 2 px displacement first (CPU only). The user then labels a real set per route, and the sets are pre-registered.
  - **(2) Keep `pixel_exact`.** The seam check becomes only a review signal on composite routes.
  - **(3) A learned metric.**
- **PM interim while the user is away.** Current behaviour is unchanged: the deployed routes keep their existing preservation modes. The bounded-drift code stays unselected on its branch. Decision 154 (FLUX and Qwen `native_only`) is not applied without a validated check. The thresholds `2dcad4b8…` must never be re-evaluated on the held-out set, which is no longer unseen.

## CI fix 3 integrated and pushed (2026-10-07, PM)

- **Change (test-only).** `r2-ci-fix3-20261007` was merged into main as `9667122`. It contains Sonnet 5.5's `ed132b6` and the PM review fix `3f5feb3`. The B3 harness holds every wall-clock bound at a guard of 30-120 s and lowers only the bound under test.
- **Teardown latency.** The bound is half the blocked request's duration.
- **Review.** One fresh sonnet-qa-high reviewer returned F1 (P2): the latency tests no longer caught a launcher that waits behind the blocked request. The PM fixed F1, R1, R2 and R7. The reviewer then accepted the delta: mutants A, B and D were killed, each with an unchanged control.
- **Local checks:**
  - both B3 modules: 410 passed, 2 skipped (idle, `-n 2`);
  - the implementer's 24-burner comparison: base 4-5 failures per run, fixed 68/68 in 3 runs;
  - CI-scoped flake8, ruff check and ruff format: clean;
  - mypy: 172 files clean.
- **CI.** Push, then one `workflow_dispatch` run (Windows plus Ubuntu). Decision 115's 60-minute limit is unchanged. Options A, B and C, recorded earlier, are pending user review.

## R3-A2 accepted with residuals (2026-10-07, PM)

- **Attempt 2.** Opus 5.5 attempt 2 is committed on `r3-retrieval-a2` as `26e06b5`.
  - It fixes T1-T7, D2 and D7 by class.
  - One shared `_authorization_current` now gates the auto freeze, the curator `/bundles` freeze and the blob route.
  - Script families come from the Unicode Script and Script_Extensions properties, through a committed table generated by a script. Nothing under `src/` depends on `regex` at runtime.
- **Re-review.** Both delta re-reviewers passed it with no P0-P2. The triage is commit `6c22e84`.
- **Fixes at integration (one fresh reviewer):**
  - a tracked test for an open conflict on rights or transfer records, at both freezes;
  - folding the U+115F and U+1160 Hangul fillers.
- **A3 acceptance criterion.** Orchestration must refuse to send a local bundle's blobs to a cloud editor.
- **Residuals:**
  - T1-r: applicability, publisher, source and provenance are not rechecked.
  - T1-b: assertions and conflicts are not rechecked on the blob route; bounded by `max_age_seconds`.
  - Metadata stays readable after a revoke; the blob bytes are refused.
  - A stale record blocks the whole freeze.
  - Shared blobs are judged by the first entry.
  - A crash can leave an orphan bundle file.
  - "5µm" and Latin plus CJK are refused.
- **PM decisions pending user review:** D2, D7, and the T1-r tolerance for facet and applicability revisions.

## R3-A3 started (2026-10-07, PM)

- **Base.** Worktree `.tmp/worktrees/r3-a3`, branch `r3-a3-20261007`. Commit `ebce2bb` merges A2 (`6c22e84`), A1 (`6be0760`) and main (`b224098`); the merge was clean. On the merged base, the PM ran the hash-scope, compiler, auto-bundle and config tests: 515 passed. The brief is `6eb159b`.
- **Attempt 1.** Opus 5.5 attempt 1 (opus-implementer-high, tier 3) is running.
- **PM decisions pending user review, recorded in the brief:**
  - `correction.references.mode: off` in every tracked profile until the A4 calibration and A5 qualification.
  - A knowledge outage or integrity failure never blocks text-only correction. The affected keywords are recorded as `retrieval_unavailable`, and the job result is capped at NEEDS_REVIEW.
  - In automatic mode, reference clauses come only from compiler templates and curator-approved display names. Plan text that names an image refuses that keyword's reference edit. This closes A1 residuals F1 and F1b on the automatic path.
- **Near miss (no damage).** A chained PowerShell command continued after a failed `git worktree add` and ran `git merge --no-commit` in the main checkout. The PM aborted it at once: no commit was made, and main was clean at `b224098`. From now on, every chained worktree command checks `$LASTEXITCODE` and the current directory before any git write.

## CI run 37528867756 (`94cdafb`, Windows plus Ubuntu): Windows green, Ubuntu timed out again (2026-10-07, PM)

- **Windows: success.** 12,878 passed and 57 skipped in 52 min 28 s. The serial lifecycle step passed 628, with 18 skipped. Lint, mypy and every other step passed. The CI fix 3 flake class did not recur.
- **Ubuntu: cancelled at the 60-minute job limit.**
  - The run was at 97 % when the test step was cancelled, with 0 failures and 0 errors reported up to then. The `serial_lifecycle` step and the 85 % coverage gate did not run.
  - This is the second consecutive Ubuntu timeout at 97 % (runs 37489438993 and 37528867756). Run 37446467035 finished in 36.5 min on a faster runner.
  - No single test dominates: the slowest Ubuntu tests take 30-64 s each, out of about 13,000. The cause is the 2-core private runner's speed plus coverage tracing, which runs on Ubuntu only (decision 118).
- **Blocked on the user (decision 115 keeps 60 minutes).** The PM did not raise the limit and does not redispatch, so no quota is spent on a likely repeat. The options are unchanged:
  - **(A)** raise only the Ubuntu job limit, for example to 75-90 minutes. **This is the PM recommendation.**
  - **(B)** keep 60 minutes and retry (about 100 billed minutes each, with no guarantee).
  - **(C)** trim the slowest Hypothesis and copied-source tests. Even then, the estimated wall-clock gain is only 2-4 minutes, which is not enough on its own.
- **Waiting on a green run:** P8, the R2 final report and the R2 artifact.

## RESUME POINT (2026-10-07, PM stopped: Claude usage limit)

- **R3-A3.** Attempt 1 is committed on `r3-a3-20261007` (see `git log`): 8 new modules, `mode: off` everywhere, 1235 delta tests passed, lint and mypy clean, 8 of 12 mutants killed and 4 explained as unkillable.
- **Next for A3.** Two fresh reviewers at least as strong as Opus 5.5 (high-risk). Then PM triage of decisions D1-D20 (pending user review).
- **Pre-existing finding from A3, needs an owner (likely the A1 profile follow-up).** At `ebce2bb`, `configs/external-sglang-qwen-image-2-1.example.yaml` fails to load with "Qwen Images Edit route requires its explicit prompt contract".
- **Waiting on the user:**
  - CI timeout options A, B or C (decision 115);
  - R3-P N057 option 1, 2 or 3;
  - the NumPy runtime manifest;
  - all logged PM decisions.
- **Local main commits not pushed.** Pushing triggers an Ubuntu run that times out.
- **Integration fixes still to do:**
  - A1: F2, F4, the F3 wording and the F6 literal rows.
  - A2: the RR1-1 test and the RR2-F1 Hangul fillers.
- **After a green CI:** P8 (Fable), the R2 final report, the artifact, and the R3 batch merge plus requalification.
- **Running agents:** none.

## User decision 159 (2026-10-07)

The user returned and answered the pending questions:

- **159a, CI.** Raise only the Ubuntu job limit to 90 minutes; Windows keeps 60. This supersedes decision 115 for Ubuntu. `cpu-ci.yml` now uses `timeout-minutes: ${{ matrix.os == 'ubuntu-24.04' && 90 || 60 }}`.
- **159b, R3-P.** N057 option 1: real-data calibration per route.
  - First, the PM diagnoses the Qwen 2 px displacement on the stored raws (CPU only).
  - Then the user labels a small real set per route, and the sets are pre-registered before any run.
- **159c, NumPy.** Add NumPy to the runtime manifest, pinned to the version already in `.venv`. Nothing is installed. This is done on the R3-P branch before phase A.
- **159d, PM decisions.** Every PM decision logged as "pending user review" is approved, including:
  - A2 D2 and D7;
  - the A3 brief decisions (`mode: off`, outage capped at NEEDS_REVIEW, the prompt-safety allowlist);
  - A1 P1-P10;
  - R3-P option 1;
  - CI fix 3;
  - the earlier R2 items.

  The A3 implementer's D1-D20 are still under review; the PM triages them with the A3 reviews.
- **Next.** Push `main` with the workflow change and dispatch CI once. In parallel:
  - two opus-qa-high reviewers are reviewing A3 attempt 1 (`8cfd721`);
  - a CPU diagnosis of the Qwen displacement runs for R3-P.

## User decision 160 (2026-10-07): EmbeddingGemma 2 as a second embedding backend

- **Request.** Integrate `google/embeddinggemma-2` into the embedding service branch, with an OpenAI-compatible wire that behaves like SGLang and vLLM, then compare it with the existing Qwen embedding. The model is 740M, Apache-2.0, not gated, and produces a shared 768d MRL space for text, image, video and audio. It runs in bf16 or fp32 only; fp16 gives NaN. It needs `transformers` 5.18.0.dev0 and `sentence-transformers`, while `.venv` has 5.17.0 and no sentence-transformers.
- **Answers:**
  - **160a, environment.** A separate project-local venv for the embedding service (`.venv-embedding-gemma2`). The main `.venv` is untouched. Versions are pinned, and caches and temp stay in the project.
  - **160b, download.** Download `google/embeddinggemma-2` (about 1.5 GB) into `models/embeddings/`, pinned to a revision and hash-verified.
  - **160c, modalities.** Text and image only; the audio encoder is not loaded. Video and audio return an explicit `unsupported`.
  - **160d, rollout.** A selectable backend; `Qwen/Qwen3-Embedding-0.6B` stays the default. The comparison measures:
    - text→text retrieval on the labelled synthetic knowledge set (recall@k, MRR, score separation for the threshold);
    - text→image retrieval (Gemma only);
    - latency and VRAM on the 8 GB GPU.

    The user decides on any default switch after reading the report.
- **Plan:**
  - **E1.** Research note N060 (Sonnet 5.5): the model, the transformers and sentence-transformers versions, the vLLM and SGLang multimodal `/v1/embeddings` wire format, and the fit with our server.
  - **E2.** Backend plus venv implementation, with review.
  - **E3.** The live comparison on the GPU.
  - The work runs on a new worktree branch, `r3-embedding-gemma2-20261007`, merged in the R3 batch.

## User decision 161 (2026-10-07): answers before the user left

The user is away again. They answered five questions before leaving:

- **161a, R3-P labels.** R3-P waits for the user's own labels; the PM never labels. The labelling package is prepared by R3-P attempt 3.
- **161b, transformers 5.18.** If `transformers` 5.18 is not on PyPI, it may be installed from a pinned Git commit, into `.venv-embedding-gemma2` only.
- **161c, GPU while away.** Two GPU batches are allowed, one heavy model at a time with about 5 min cool-down:
  - the EmbeddingGemma 2 versus Qwen embedding comparison (E3);
  - the R3 requalification batch, which covers WeeLLM `f9330d1` plus the triton-windows install (decision 158) and the requalification of FLUX, Qwen, SDXL and the served routes.
- **161d, R3 merge.** The R3 batch may be merged into `main`, pushed and run through CI while the user is away, but only after R2 is closed and every branch is reviewed. No force-push. If CI fails, the PM fixes or reverts on `main` before any other push.
- **161e, A3 reference-image retention (A3 review 2, N5).** Purge the bytes of automatic reference images from the correction job store when the job ends or the image's rights expire or are revoked, whichever comes first. Keep the hash, the record id and the metadata as evidence. A reload after a purge fails closed and never reuses the purged image.

## R3-A3 attempt 1: PM triage of both reviews

Review 1 returned the attempt (RETURN) and review 2 failed it (FAIL). The files are `tasks/R3_A3_REVIEW_1.md` and `tasks/R3_A3_REVIEW_2.md` on `r3-a3-20261007`. The merged and deduplicated list is below.

| Id | Sev | Source | Class | Decision |
|---|---|---|---|---|
| T1 | P2 | R1-F1 | AC7: limit L1 (no plan synthesis) means a present-wrong `mismatch` never becomes an edit. | Fix. Decision 156 says the default `on_vlm_mismatch` edits when the VLM judges a mismatch, so L1 is not an accepted scope cut. |
| T2 | P2 | R1-F2 | AC2: limit L2 (`facets=()`) means a wrong record above the threshold is audited only against itself. | Fix. Decision 157 rejects a stated contradiction, so stated facets must flow into the request, the audit and the identity judgement. |
| T3 | P3 | R2-F1, R1-F4 | Image naming in editor-bound text is detected by a denylist. | Fix as a class. The PM rates it P3 because of the A1 precedent (F1/F1b) and because the identity judgement caps a wrong edit at NEEDS_REVIEW. |
| T4 | P3 | R1-F3 | Negation cues in languages outside the lexicon still yield keywords. | Fix as a class. |
| T5 | P3 | R2-F2 | Cancellation waits for the whole read timeout. | Fix. |
| T6 | P3 | R2-F3, R1-F5 | The D17 wiring is untested, and a schema 0.6 curator `reference_bundle` does not count as explicit. | Fix. |
| T7 | P3 | R1-F6 | No test forges a keyword bound to a REMOVE edit. | Fix. |
| T8 | P3 | R1-F7 | The off-mode tests compare head with head, not with base bytes. | Fix. |
| T9 | P3 | R2-F4 | Audit and identity replies are stored as digests only. | Fix: keep the raw replies as job artifacts. |
| T10 | P3 | R2-F5 | Port 0 is accepted, and one literal class differs between the table and the code. | Fix. |
| T11 | - | R2-N5 | Reference image retention. | Implement decision 161e. |
| W1 | wording | R1, R2 | The D7, D8 and L4 claims are false. | Correct them in the task file. |

**PM decision pending user review (A3-T1/T2 scope).** Attempt 2 synthesizes a REPLACE or ATTRIBUTE edit for a present-wrong `mismatch`, through the same gate and permission checks as planner edits. An `absent` keyword without a planned ADD reuses the existing reviewed placement path if one applies; otherwise it stays capped at NEEDS_REVIEW and is recorded as a residual. Facets come only from trusted ATTRIBUTE dependents in the ledger.

**Next.** Attempt 2 runs on Opus tier 3 (attempt 2 of 4, `opus-implementer-xhigh`). Two fresh opus-qa-high reviewers then re-review only the delta.

## R3-E1 done, R3-E2 started (2026-10-07)

- **E1.** Research note N060 is committed on `r3-embedding-gemma2-20261007` (`e538fb6`).
  - The model pin is `914f7f89142e33e77833254d9c9b90c3cef7303b`: 14 files, 1,525,808,822 bytes.
  - The first release of `transformers` that ships the model is 5.19.0 on PyPI, so the Git pin that decision 161b allowed is not needed.
  - Neither vLLM v0.31.0 nor SGLang v0.5.21 serves this model, so our server is the only implementation. It adopts vLLM's `messages` grammar with `text` and `image_url` parts, plus `encoding_format: base64`.
- **PM decisions on the N060 open questions (PM decision pending user review):**
  - Our server applies the Gemma prompts by role.
  - E3 is a comparison only; no image index is built.
  - Mixed text plus image input is `unsupported`.
  - Gemma records use `title: none | text:`, plus one titled arm.
  - A2 is not reopened. The auto-bundle path refuses any family other than Qwen until a digest v2 exists, and that work starts only if the user switches the default.
  - The Gemma Prohibited Use Policy acknowledgement is recorded as pending the user's acknowledgement.
  - The Gemma profile gets a larger `max_request_bytes`.
- **Question for the user (not blocking).** Do you acknowledge the Gemma Prohibited Use Policy (https://ai.google.dev/gemma/prohibited_use_policy) for this project's use of EmbeddingGemma 2?
- **E2.** Implementation runs on Opus 5.5 (`opus-implementer-xhigh`, tier 3, attempt 1) under the brief `tasks/R3_E2_EMBEDDINGGEMMA2_TASK.md`. It covers the venv install, the pinned download, hash verification and CPU load checks; there is no GPU work.
## User decision 162 (2026-10-07)

The user returned briefly and answered:

- **162a.** The user acknowledges the Gemma Prohibited Use Policy for this project's use of EmbeddingGemma 2. This closes the E1 license question.
- **162b, A3 absent objects.** Implement and test automatic ADD synthesis for an `absent` keyword before deciding on it.
  - A3 attempt 2 adds it behind a validated flag that every tracked profile keeps `false`. It uses the existing placement logic and caps at NEEDS_REVIEW when no approved host region exists.
  - Present-wrong REPLACE or ATTRIBUTE synthesis gets its own flag.
  - A5 or a live evaluation compares ADD synthesis on and off, and then the user decides.
- **162c, A2 digest v2 now.** Reopen A2 for the threshold-set digest v2: the N060 section 7 fields (query and document prompt hashes, template id, family, dtype, max length, modality) and a version bump.
  - E2 exposes these values in `/v1/service-info` and implements no A2 refusal.
  - The A2 digest v2 task (high-risk, Opus tier 3, two reviewers) starts after the E2 handoff fixes the field names.
  - A Gemma index still needs its own threshold calibration.

## R3-P attempt 3 done (2026-10-07)

- **Commit.** `409492c` on `r3-bounded-drift-20261006`. It contains:
  - the CPU diagnosis of the Qwen displacement;
  - the NumPy pin, moved into `requirements.txt` (decision 159c);
  - a labelling package of 36 items with its pre-registration.
- **One fresh opus-qa-high reviewer** is reviewing the delta.
- **For the user: labelling (decision 161a).**
  - Open `.tmp/r3p-labels/index.html`. Mark each item good, bad or unsure, judging only the preservation outside the white mask; for the 3 global items, ignore the lighting change.
  - Export `labels-filled.csv` and give it to the PM.
  - All 36 items are calibration-only. There are only 5 Qwen items and 3 global items, so a balanced test split needs a new GPU batch.
- **Qwen displacement.**
  - The raws shift left by 0.4-3.3 px and are scaled by 0.998-0.999. FLUX and SDXL raws show no shift.
  - Removing the shift lowers the far-field change by only about 30%, so Qwen also regenerates texture away from the edit.
  - The only cause on the adapter side is that the condition size (1248x832) differs from the output size (1536x1024).
- **Questions for the user (not blocking; PM decision pending user review):**
  - (a) Should the Qwen condition size match the output size, or should a mismatch be refused? This means about 1.5 times the condition tokens at 1536x1024 and 4 times at 2048 px. It changes the evidence-hashed `qwen21_editor.py` and needs a GPU requalification. **PM default:** no change until the user decides.
  - (b) Is the pre-registered test bar right: at least 7 of 10 labelled-good items pass per route? **PM default:** pending.
  - (c) `requirements.lock` is a historical snapshot, so it is not hand-edited. **PM default:** leave it unchanged.

## CI run 37551919831 and CI fix 4; R3-P review 3 (2026-10-07)

- **CI 37551919831** (dispatch on `d3d361d`): **Windows green** (28m43s). **Ubuntu failed** on one serial_lifecycle test.
  - Main pass: 12754 passed, 181 skipped; coverage 88.35%.
  - The failing test is `test_b3_cluster_smoke.py::test_native_owned_process_reaped_without_foreign_signals[linux]`. It read an empty marker file: the child's `write_text` creates the file before writing it, and the test waited only for the file to exist.
- **CI fix 4** (`4509d00`, local, not pushed). The test now waits for the marker text. The sibling harness in `test_linux_process_ownership.py::test_linux_caller_death_guardian_reaps_double_fork` now retries the parse, as `_wait_marker` already did. One fresh opus-qa-high reviewer is checking it. After acceptance the PM pushes, and that push runs Ubuntu CI.
- **R3-P review 3 returned the attempt on F1 (P2).** Saved browser labels were keyed only by `item_id`, so a later package could inherit them.
  - The PM fixed it in `cd07505`: labels are bound to the package (the CSV sha256) and to each output digest, and the export carries a `package_id` column. The PM also fixed F2-F4: the wording, the literal classes and the escape test.
  - The package in `.tmp/r3p-labels` was rebuilt. `index.html` is now `af431ab3…`; the CSV and manifest bytes are unchanged.
  - The user has not labelled yet, so the earlier announcement still points to the right file. A delta re-review is running.

- **CI fix 4 accepted** by one fresh opus-qa-high reviewer. The root cause was confirmed by mutants, and the sibling sweep of `tests/` found nothing else.
  - Residual P3, recorded for R3: the `finally` block at `test_b3_cluster_smoke.py:1625-1630` skips stopping the child when `close()` raises.
  - Pushing `main` now, and the push runs Ubuntu CI.

- **R3-P label fix accepted with residuals** after a delta re-review (`2811e7a`). The user can label `.tmp/r3p-labels/index.html`, the package with CSV `f4160565…`.
  - Ingesting the labels must first check the `package_id`, the non-label columns and the image digests (N3).
  - The P3 residuals R2, N1, N2 and N4 are recorded in the task file.
- **R2 close-out docs** run in worktree `r2-closeout-docs-20261007` (Sonnet 5.5, `sonnet-implementer-high`). They finish the report draft and apply the release-claim inventory to the README and docs. P8 (Fable 5.1) follows after Ubuntu CI run 37556172005.

## CI run 37556172005 (push `4dda173`): Ubuntu failed on a second, different intermittent test (2026-10-07)

- **Main pass:** 1 failed, 12753 passed, 181 skipped. Because the main pass failed, the serial_lifecycle step did not run, so CI fix 4 is not yet proven on Linux.
- **Failing test:** `test_support_preview_operator.py::test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton` raised `CorrectionJobStoreError` (`artifact integrity validation failed`) at `correction_jobs.py:1263`.
- **Root cause (PM, reasoned from the code).** `CorrectionJobStore.add_artifact` checks `target.exists()` and then calls `os.replace(staging, target)`, which is not atomic as a pair. Two concurrent writers of the same content-addressed blob can both see it as absent and both replace it. The first writer's post-publish read then finds the second writer's inode, the `samestat` check fails, and the call raises.
  - It fails closed: no wrong bytes are accepted. But the concurrent singleton contract fails intermittently.
  - This is a real defect, not a test bug. It passed in the three earlier Ubuntu runs.
- **PM decision pending user review.** `correction_jobs.py` is in the evidence hash scopes, and changing it in R2 would invalidate the bound R2 evidence.
  - The fix (a no-clobber publish via `os.link`, or accepting an identical-digest winner as existing) goes into R3 as task **R3-STORE-1**. It is requalified with the R3 batch, which already reruns the affected scopes.
  - The failed Ubuntu job is rerun once (attempt 2) to confirm the rest of the suite, including CI fix 4's serial_lifecycle tests. This test is not weakened.

- **CI run 37556172005, attempt 2 (Ubuntu, `4dda173`): green.**
  - Main pass: 12754 passed, 181 skipped. serial_lifecycle: 633 passed, 13 skipped, which proves CI fix 4 on Linux. Coverage 88.36%.
  - **R2 CI is closed:** Windows green in run 37551919831, and Ubuntu green in run 37556172005 attempt 2. The intermittent `add_artifact` race is tracked as R3-STORE-1 (Opus tier 3, attempt 1, worktree `r3-store-publish-race-20261007`).
- **Next:** push the docs-only merge, then the P8 audit by Fable 5.1 (decision 152) at the pushed head.

## PM resume point (2026-10-07, usage limit reached)

- **R2.** CI is closed: Windows green in run 37551919831, Ubuntu green in run 37556172005 attempt 2. The docs-only merge is pushed (`ffb759b`).
  - **Running:** the P8 audit, Fable 5.1 via `opus-qa-high` with the model overridden to fable, in worktree `.tmp/worktrees/r2-p8-audit`.
  - **Next:** save its report as `tasks/R2_P8_FABLE_AUDIT_REPORT.md`, triage it, then the R2 artifact (load artifact-design first), then the final Vietnamese report.
- **R3-E2 attempt 1 done:** `339e4a7` on `r3-embedding-gemma2-20261007`, with all acceptance criteria met.
  - **Next:** two fresh opus-qa-high reviewers, because the work is high-risk. Then E3, the GPU comparison from `.venv-embedding-gemma2` with `PYTHONPATH` set to the branch `src`. Then the A2 digest v2 task, using the `/v1/service-info` 0.2 fields listed in the E2 task file.
  - **At the R3 merge:** add the 11 new embedding keys to the 120 ignored `configs/evaluation/*.local.yaml` files, and do not stage `.venv-embedding-gemma2/` on `main`.
- **Running:**
  - A3 attempt 2 (Opus, worktree `r3-a3`; the decision 162b ADD flag was sent);
  - R3-STORE-1 (Opus, worktree `r3-store-race`).
- **Waiting for the user:** R3-P labels in `.tmp/r3p-labels/index.html`.
- **Deferred cleanup:** about 23 merged R2 worktrees (about 2.6 GB). Some hold sandbox-locked directories, which need the user's elevated takeown (decision 117). `wp8h` holds `runs/`. Archive the cited reports first.
- **Resume-point addendum: R3-STORE-1 attempt 1 is done.** It is `7225d4d` on `r3-store-publish-race-20261007`.
  - The new `publish_no_clobber` helper (`os.link` on Linux, `os.rename` on Windows) is used in `add_artifact`. The audit writer, a sibling with the same race, was fixed too.
  - 11 of 11 mutants were killed. Five scope digests change.
  - **Next:** two fresh high-risk reviewers. At the R3 merge, resolve the overlaps with `r3-a3`, `r3-depth` and `r3-semantic` (residual R4), and decide residual R1 (the `model_artifacts` marker lock).

## PM update (2026-10-07, afternoon): platform split while Claude is at about 6% until 21:00

- User report: Claude weekly quota at about 6% (resets 21:00 Asia/Ho_Chi_Minh); Codex quota reset, so the "Claude only" substitutions of 2026-10-06 end and the default "With Codex" mode returns. The user asked for fuller use of Codex and Gemini.
- PM decision pending user review (P-163a): Claude-scarce rules of decision 135 apply until 21:00. Claude is reserved for the PM; Codex and Gemini implement and review.
- The 12:20 rate-limit interruptions of A3 attempt 2 (Opus) and P8 (Fable) do not count as failed attempts.
- Launched:
  - Gemini 3.8 Flash high (agy-runner chain, sequential): A2 digest v2 pre-mortem, then E2 attempt 1 review, then STORE-1 attempt 1 review.
  - GPT-6.1 Sol: E2 attempt 1 review (task-muy1dd8a-kpdrpj); STORE-1 attempt 1 review (task-muy1deiw-gikr7n).
  - GPT-6 Astra: A3 attempt 2, continuing the interrupted Opus draft (task-muy1dflr-63y0xy). PM decision pending user review (P-163b): this follows the C2R precedent of decision 135 (next Codex rung instead of Opus).
- Next, as slots free up: Sol implements A2 digest v2 from the pre-mortem; Sol implements the R3-P N3 ingestion checks (needed before scoring, independent of the labels); Gemini reviews the non-high-risk deltas.
- Waiting for the user: P8 auditor (Fable after 21:00 per decision 152, or Astra now); R3-P labels; the three earlier R3-P questions.
- After 21:00: Opus final-candidate reviews only, and P8 if the user keeps Fable.
