> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D1 and D4: Gemini reference ceiling and the stale reference-rights gate

## Task brief

- **Task name:** R2-D1/D4 audit fixes.
- **Responsible role:** PM (direct work; small, bounded, low-risk change under AGENTS.md section 13).
- **Task difficulty and assigned model:** easy. Claude Code PM, Opus 5.5 (`claude-opus-5-5`); no delegation.
- **Reasoning effort and reason:** the session default; the change is one schema ceiling, one request-time check and two error messages.
- **Preloaded skills:** `config-audit` and `handoff-report` checklists applied by the PM.
- **Objective:** close audit items D1 and D4 in [R2_CAPABILITY_AUDIT_REPORT.md](R2_CAPABILITY_AUDIT_REPORT.md), as user decision 105 approved.
  - D1: the Gemini schema capped extra references at 4 with no upstream or decision basis. Google documents at most 14 input images for `gemini-3.1-flash-lite-image`.
  - D4: two refusals in `correction_production.py` cited an open "reference-rights gate" that no user decided. Correction never executes a `project_editor_v1` route. Each reference's rights are checked in `support_assembly.py` (`reference_rights_rejected`, `reference_rights_review`).
- **Current status:** implemented in worktree `pm/d1d4-20261001`; awaiting independent review in the next push batch.
- **What was already done:** the audit and the user decisions.
- **Scope and affected files:** `src/image_correction/config.py`, `src/image_correction/gemini_editor.py`, `src/image_correction/correction_production.py`, `tests/unit/test_gemini_editor.py`, `tests/unit/test_flux2_multireference.py`, `tests/unit/test_private_flux_evaluation.py`, `docs/editors.md`, `configs/README.md`, N018, N027 and `implementation-notes.md`.
- **Expected output:** a documented, evidence-based ceiling with a request-time total-input check; truthful refusal messages and docs.
- **Acceptance criteria:** a non-default override (9 and 13) is accepted and reaches the adapter and capabilities; 14 is refused by both schemas; SOURCE plus 13 references plus a guide is refused before any provider call or ledger charge; exactly 14 inputs pass that check; the existing suites pass.
- **Constraints and security cautions:** no provider calls; profile values stay at 4 until the D2 reference-influence evidence exists.
- **What must not be repeated:** do not re-run the audit; do not raise the profile value without D2 evidence.

### Configuration impact

`editor.gemini.max_reference_images` (`GeminiEditorSettings` in `config.py`, mirrored by the adapter's `GeminiEditorSettings` in `gemini_editor.py`). The ceiling changes from 4 to 13; every profile keeps its explicit value of 4. No other setting changes.

## Completion report

- **Work completed:**
  - Added the protocol-bound `GEMINI_FLASH_LITE_MAX_INPUT_IMAGES = 14` and the derived `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES = 13`.
  - Both schemas use the derived ceiling.
  - The adapter refuses `gemini_input_image_limit_exceeded` when SOURCE, the references and an optional guide together exceed 14. The refusal happens before secret loading or ledger use.
  - The two `project_editor_v1` reference refusals now state the real reason. The stale rights-gate text in the docs was corrected.
- **Result and evidence:** `tests/unit/test_gemini_editor.py` 48 passed; the FLUX reference tests pass. Ruff check and format pass, and mypy passes on 150 source files.
- **Important changes and reasons:**
  - The request-time check counts the guide, because Google's limit covers every input image.
  - The schema cannot know whether a guide will be present, so it allows 13 extras.
- **Problems, risks and remaining work:**
  - The higher ceiling is permission only. Advertising more than 4 references still needs D2's live reference-influence evidence (at most 6 calls).
  - The 14-image figure comes from Google's documentation page, fetched on 2026-10-01, not from a live probe.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Gemini extra-reference ceiling 13 | `editor.gemini.max_reference_images` | `ge=0, le=13` in both schemas; explicit declaration required | `configs/dev.yaml` and Gemini profiles keep 4 | 9 accepted through runtime settings into adapter and capabilities; 13 accepted; 14 refused (`test_reference_ceiling_follows_the_documented_input_image_limit`) | Configurable value; protocol-bound ceiling (`GEMINI_FLASH_LITE_MAX_INPUT_IMAGES`, the hosted model's documented input-image limit) |
| Total input images per request at most 14 | Derived from the hosted API's documented limit; not user-configurable | Request-time count of SOURCE, references and guide | Not applicable | 15 refused before provider or ledger; 14 passes (`test_source_guide_and_references_share_the_input_image_limit`) | Protocol-bound |
| `project_editor_v1` reference refusal message | None (protocol boundary) | Raised when a reference-enabled local route is loaded for correction | `r1-private-flux-evaluation.example.yaml` | `test_flux2_multireference.py`, `test_private_flux_evaluation.py` | Protocol-bound |

## Handoff

- **Current status:** implemented and focused-tested in `pm/d1d4-20261001`; not yet merged, reviewed or pushed.
- **What was already done:** the code, tests and docs above.
- **What the next agent must do:** review it together with the next push batch. Run D2 (Gemini reference-influence evidence, at most 6 calls) before raising any profile value above 4.
- **What must not be repeated:** do not reopen the 14-image source or the rights-gate analysis.
