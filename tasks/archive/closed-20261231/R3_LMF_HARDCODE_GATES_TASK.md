> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-LMF-HARDCODE-GATES: close the gate blind spots and fix what they hide

R-IDs: R-261, R-255. Decisions 315, 457, 589, 591, 620 (user deadline: done and proven by 22:00 on 2026-11-08).
Input: Gemini independent scan `.tmp/agy-work/hardcode-scan-1.txt` (main checkout), PM-verified (see brief).
Worktree: `.tmp/worktrees/r3-lang-model` now holds branch `r3-lmf-hardcode` (from `81385e42`); branch `r3-lang-model` (78a664ad) is unchanged.

## Step 0

- **Goal / done check:** widen mechanical gates for single-character linguistic rules, short language/script sets, constant min/max clamps and scripts; prove red, fix all resulting defects, then prove zero unclassified hits and focused CPU checks (R-261, R-255).
- **Scope / limits:** `tests/support/`, gate/unit tests, the brief's runtime modules and sibling hits, affected documentation and this task. No Git writes, installs, network/provider/model calls, GPU or secrets. Checkpoint by 21:30; finish/proof deadline 22:00 local (2026-11-08).
- **Unknowns / failure modes:** gate false positives on wire/artifact/integrity constants; Unicode folds without decomposition; silently selected provider/language; script callers and evidence digest closure; test-slot admission mistaken for runtime timeout.
- **Questions:** none pending: brief explicitly approves Step 0 continuation and language-neutral replacements. Any non-generic fold will be dropped with its effect recorded; real deployment values stay profile-owned.
- **Plan:** inspect gates/callers/profile schemas and existing notes; widen gates with tracked adversarial fixtures and capture pre-fix counts; repair defect classes with regression/property tests; run bounded importing-test groups, required evidence/config/digest checks, final lint/format/type checks and 3–6 scratch mutants; complete sweep/audit/ledger and clean scratch.
- **Approval:** assignment explicitly says “short Step 0 in the task file, then continue without waiting (approved scope, deadline)”; this overrides the footer's generic stop.

## Task brief

- **Responsible role:** assigned code worker; host/model/effort inherited, no explicit model claim or sub-agents.
- **Current status:** implementation and focused CPU verification; widened gates demonstrated red.
- **What was already done:** PM verified the listed hit locations against queue head `81385e42`.
- **Expected output:** passing widened gates, fixed runtime paths, focused checks and complete configuration/literal audit.
- **What must not be repeated:** full suite, base residuals, paid/live work, Git writes and unrelated PM-owned documents.
- **Ignored evidence paths:** main-checkout `.tmp/agy-work/hardcode-scan-1.txt` (input); task-owned `.tmp/t-lmf-hardcode/` (bounded check logs and scratch only).

### Research required before code

Inspect project AST scanners and registry contracts; verify installed Python Unicode database behavior for neutral decomposition/name/category operations; inspect validated language/provider/configuration schemas and every changed caller. No external provider API is changed or called.

### Configuration impact

Language fallback consumes validated `count_verification.sam.verbatim_languages` or refuses; SAM lexical-copy distance consumes `count_verification.sam.concept_copy_max_distance` without a hidden letter budget. UI provider enumeration reads explicit runtime sections and validated planner chain entries; unknown members/providers refuse. Qualification concurrency and OCR measurement timing become required validated CLI inputs where no profile owner exists; no silent defaults. Existing model/provider/device/budget/path/lifecycle settings remain profile-owned. No provider/model/device default is added; committed profiles change only if a proven sibling needs a new profile setting.

### Research evidence

| Question | Source / version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What is approved? | This assignment; `tasks/AGENT_TASK_TEMPLATE.md`; `tasks/PLATFORM_GPU_RULES.md`; `tasks/LESSONS_LEARNED.md` digest | Raw | Gate-first repair, root-local CPU checks, no Git/provider writes; explicit continuation approved | source-verified |
| Neutral Unicode folding? | Project Python 3.12.10, `unicodedata` 15.0.0; `.tmp/t-lmf-hardcode/inspect_inventory.py unicode` | Raw experiment | NFKD does not decompose stroke letters; `name` without ` WITH ...` resolves generically through `lookup` for đ/ø. Undecomposed œ/æ/eth/thorn/eng/dotless forms remain unchanged: no transliteration guess. | experiment |
| Script properties already available? | `knowledge_unicode.py`; `scripts/generate_knowledge_unicode_tables.py`, installed `regex` 2026.9.10 | Raw | Existing generated Unicode Script/Script_Extensions artifact supplies neutral family lookup; no handwritten script allowlist is needed. | source-verified |
| Configuration owners and call sites? | `config.py:PlannerChainMember`, `ModelMemoryConfirmerSettings`, `validate_model_memory_confirmers`, SAM settings; `paid_surfaces.py`; listed scripts | Raw | Existing profiles validate provider/language identity; the fallthrough branches and CLI defaults bypass that authority. | source-verified |

### Pre-mortem and invariant

Fail closed: unclassified or unknown provider/route never becomes Claude/Qwen or “free”; absent language never becomes English; Unicode folding cannot infer meaning; chosen limits are consumed unchanged or explicitly refused, never silently clamped. Probe classes: single-character and short collections, Unicode canonical equivalents/unmapped letters, missing sections/unknown members, provider identity/budget binding, negative/nonfinite timing/concurrency, script scope and stale registry rows. This is an assigned worker with no authorized sub-agents; independent review is a PM handoff obligation, not claimed here.

Configuration-impact extension before the sibling lifecycle edit: editor memory checks currently poll at a hidden `0.2` seconds. Add required `editor.local.worker_memory_poll_seconds` (and each route's same local field), validated finite positive for managed workers and null for external routes; pass it through `EditorProcessConfig` and the internal child launch record. Committed profiles retain today's 0.2 value explicitly; non-default and missing/invalid refusal tests are required. Existing ignored/local profiles need the same key before use. Artifact-lock cadence instead consumes its existing validated `bootstrap_lock_poll_seconds` and refuses cadence >= stale age; no new lock default/profile field. Because committed profiles will change, the brief's complete configs-referencing test selection becomes required.

Additional script-sweep impact: evaluation confidence and ADD false-pass target are acceptance choices, so move them into required validated evaluation-profile fields (`confidence_alpha`, `add_review.false_pass_target_rate`), preserving today's explicit 0.05 values in the example. Reports must identify their actual confidence level rather than claim a fixed 95% after an override. Keyword script admission retains the profile list but validates Unicode database aliases instead of a source-selected family list. Operator arm/profile/design/root/row/timeout choices become required CLI inputs; immutable report states, schemas and numeric algorithm convergence remain classified implementation/protocol literals.

Identity impact before finalizing the fold: replace `exact_folded_vi_v1` with `exact_folded_unicode_v2` in live profiles and callers; old indexes require rebuilding and old form ids refuse. The two folded-form evaluation profiles are outside current digest tables. For every pinned composition, removing only the new polling leaf reproduces its original digest; the tracked migration test keeps those old/new pairs. Historical evidence and historical digest values stay intact.

## Steps

1. Inspection and scope: in progress; Step 0 and initial Configuration impact recorded before runtime changes.
   Finish check: enumerate scanners, hit classes, configuration owners and affected tests before edits.
2. Gate-first proof: widened language/ceiling/provider-table scope; pre-fix inventory is 1007 language tables (914 new), 896 numeric sites (342 new; 9 stale name-value keys), 18 provider tables (3 new).
   Red run: `run_checks.py red` through `test_slot.py`: **4 failed, 34 passed** in 15.82s; failures are language registration, missing numeric sites, stale numeric keys and new script provider tables. Cache-path warnings will be fixed in the task harness before final runs.
3. First runtime slice: profile languages and distance consumed directly; explicit provider classification/refusal; required qualification concurrency and OCR timings; neutral Unicode folding/property generation; sibling article/character maps removed.
   Initial focused run: 479 passed, 1 platform skip, 6 failures (updated protocol/required-CLI expectations, outdated UI doubles, and the unchanged punctuation-only whole-window behavior). The latter is an observed base residual outside these gate shapes; no residual suite or retry loop is run.
