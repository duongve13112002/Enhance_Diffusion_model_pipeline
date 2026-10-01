# R2 D2: Gemini reference-influence evidence before advertising references

## Task brief

- **Task name:** R2-D2 Gemini reference evidence.
- **Responsible role:** AI Engineer (code) and PM (live run).
- **Task difficulty and assigned model:** moderately hard. Tier 2, Codex GPT-6.1 Sol (`gpt-6.1-sol`) for the CPU implementation. The PM then runs the live calls, because only project Python run by the PM may load the real Gemini key (the Codex sandbox denies `.secrets`).
- **Reasoning effort and reason:** high. The change decides what an editor capability may advertise, which is evidence binding.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** close audit item D2 ([R2_CAPABILITY_AUDIT_REPORT.md](R2_CAPABILITY_AUDIT_REPORT.md)). `gemini_editor_capabilities_from_settings` (`gemini_editor.py`) advertises `reference_support=multiple` and `max_reference_images` from settings alone. N018 records that no earlier provider call used an extra reference. Byte forwarding proves transport, not influence. A route may advertise only the reference count bound by a current, hash-verified reference-influence report.
- **Current status:** D1 lifted the schema ceiling to 13 (commit `72b4a5f`, [R2_D1_D4_PM_TASK.md](R2_D1_D4_PM_TASK.md)); profiles stay at 4.
- **What was already done:** the Gemini live qualification and diagnostic machinery (`gemini_smoke.py`, including optional A/B cases and the concurrency-evidence binding pattern `gemini_concurrency_evidence_path/_sha256`). FLUX did a comparable private reference trial (`flux2_reference_smoke.py`, N018).
- **Scope and affected files:**
  - Code: `gemini_smoke.py` (or a new focused module), `gemini_editor.py`, `config.py` (route evidence fields), `correction_production.py` (evidence verification beside the concurrency report), tests, `docs/editors.md`, N018 and `configs/README.md`.
  - Capability rule: without a bound report, Gemini advertises `ReferenceSupport.NONE` and 0 references. With one, it advertises the exercised count, never more than the configured value.
  - Live matrix, at most **6 calls** in total, ledger-enforced, no automatic retry. Recommended shape: the same source and instruction, with one variable changed at a time.
    - Reference A vs reference B, one reference each, using role-distinct, test-owned synthetic images (for example a striped pattern vs a dotted pattern in clearly different colors).
    - Four ordered references, then the same four with one reference swapped.
    - That is 4 calls; keep 2 in reserve for a diagnostic, used only with a recorded reason.
  - Automatic metric: a deterministic, documented measure that the output follows the varied reference (for example a color or pattern statistic inside the edit region), plus the source/reference/output hashes. Label visual review as agent-reviewed.
- **Expected output:**
  - A report schema bound by SHA-256 and by model, runtime and request identity.
  - A CLI the PM can run, with `--max-calls` capped at 6 and an explicit cloud allowance flag.
  - Capability gating, profile fields, CPU tests and docs.
- **Acceptance criteria:**
  - CPU tests use test doubles labelled as such. They cover four cases:
    - no report gives no references;
    - a valid report gives the exercised count;
    - a tampered, stale or other-model report is refused;
    - a configured value below the exercised count wins.
  - The ledger refuses a seventh call.
  - Existing Gemini, C06 and correction suites pass with any intentionally changed expectations listed.
  - No live call runs inside the default test suite.
- **Constraints and security cautions:** the implementer makes no provider calls and never touches `.secrets`. Use synthetic test-owned images only, never private user images. All outputs stay under `runs/` or `.tmp/` inside the project. Do not commit, push, stash or merge.
- **What must not be repeated:** do not re-derive the 14-image limit (D1 settled it); do not call reference transport "influence".

### Configuration impact

- New route evidence fields beside the concurrency evidence (for example `gemini_reference_evidence_path` and `gemini_reference_evidence_sha256` on the Gemini route in `config.py`). They are validated, null in every profile until the PM binds a real report, and covered by override and failure tests.
- The live CLI's call cap (default and maximum 6) and its output directory: validated arguments or settings, project-local.
- `editor.gemini.max_reference_images` is unchanged (profiles keep 4).

## Completion report

(Filled by the implementer, then by the PM after the live run.)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
