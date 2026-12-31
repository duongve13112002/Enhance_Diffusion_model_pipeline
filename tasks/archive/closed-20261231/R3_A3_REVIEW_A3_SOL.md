> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿One blocking P1 finding remains. Full evidence and commands are in the [review report](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/.tmp/sol-a3-review-report.md).

**R3-SOL-F1 — Revoked references remain usable by visual verification.**  
Location: [correction_pipeline.py:862](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/src/image_correction/correction_pipeline.py:862), with the unguarded consumer at line 1048.

- **Bug class:** incomplete authorization invalidation and lifecycle exclusion. The new lease covers the editor call but ends before ordinary visual verification, which also consumes `request.references`.
- **Reproduction:** prepare automatic references; return a completed editor result; revoke during technical verification; return a passing technical report. The visual callback still receives the revoked image bytes. Revoking inside the visual callback also completes purge while that consumer remains active.
- **Observed/expected:** revoked bytes reach visual verification, and purge reports completion. Dispatch should be refused after revocation; an active visual call should keep purge incomplete/HTTP 409 until it drains, and its result should be invalidated.
- **Minimal fix:** guard every reference-consuming visual call through dispatch and drain, with before/after authority checks. Cover ordinary and composite branches without nesting exclusive leases.
- **Evidence and sibling sweep:** reproduced all **16 combinations** of ADD/REPLACE, owner/record/policy/blob revocation, and before/during visual use. Production forwarding through the shared Gemini/OpenAI Images pipeline and the composite sibling was source-traced. No provider calls were made.

| Coverage | Result |
|---|---|
| Prepared editor inputs, private authority, bundle binding | Pass |
| Active editor, dedicated identity and identity subcalls | Pass |
| Retry controls and both editor routes | Checked; shared visual gap above |
| HTTP revoke during guarded use: 409, then 204 after drain | Pass |
| Candidate persistence, final acceptance, coordinator | Pass |
| Retention without references; startup refusal without cadence | Pass |
| Both synthesis flags false in all ten profiles | Pass |
| Attempt-2 regressions and 12 unchanged byte pins | Pass |
| Research evidence and Configuration audit | Reviewed; all-use revocation row remains unsatisfied |
| Secrets, source origin, frozen hashes, tracked Git status | Pass |
| Linux live, GPU/cloud, quality/performance | `not_run` |

Validation: **609 passed, 1 host-link skip**; two additional probes passed; both new properties passed with **200 examples each** under `explore`; **2/2 reviewer mutants killed**. Tracked files remain unchanged on `r3-a3-20261007` at `9c4a19b`.

Automatic approval review rejected scratch deletion with **“blocked by policy”**, giving no narrower reason. No deletion ran; **190,939,189 bytes remain** in the [verified cleanup manifest](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a3/.tmp/sol-a3-review-cleanup.json).

VERDICT: FAIL

Codex session ID: 01a116a4-87e9-76a3-8e5f-b2ca0962aebd
Resume in Codex: codex resume 01a116a4-87e9-76a3-8e5f-b2ca0962aebd

