> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Private HTTP Zero-Reference Provenance Gate

## Task brief

- **Task name:** R1-PM-HTTP-N0-PROVENANCE.
- **Responsible role:** PM/developer; independent QA identified the defect.
- **Task difficulty and assigned model:** Small, low-risk; PM direct work under the project delegation rule.
- **Reasoning effort and reason:** Focused; one report invariant and one tamper regression.
- **Objective:** Make the private two-HTTP-caller n=0 qualification validator reject raw candidate provenance that claims any extra reference input.
- **Current status:** `TESTING`; scoped implementation and focused checks pass, while the separate Windows P1 and refreshed live report remain open.
- **What was already done:** Fresh v4 n=0 report contains empty reference provenance, but the validator checks only request/capability/raw candidate identity. Six Windows process launchers have a separate P1 ownership race; further GPU work is paused.
- **Scope and affected files:** `src/image_correction/flux2_private_http.py`, `tests/unit/test_flux2_private_http.py`, this task and shared PM status after verification. No launcher/config/profile changes or model run.
- **Expected output:** Fail-closed explicit n=0 provenance assertion with a valid-reference tamper test; unchanged successful n=0 CPU fixture.
- **Acceptance criteria:** The validator rejects otherwise valid provenance containing one extra reference, even if the report digest is updated consistently. Focused tests and static checks pass. The old v4 HTTP implementation digest becomes stale and is not reused.
- **Constraints and security cautions:** Use project `.venv`; no secret, GPU, cloud or large model. Do not weaken source/mask/caller/batch/rights checks or edit hash-bound reports in place.
- **What must not be repeated:** Do not infer n>0 service support from a zero-reference report or claim the separate Windows lifecycle P1 is resolved.

### Configuration impact

None: this is a fixed `private_http_gpu_live` n=0 artifact/protocol invariant, not a user-controlled model/provider/path/resource/concurrency/timeout/lifecycle choice. The active R1 validated profile and example remain unchanged. The only retained new operational literal is the protocol-bound empty tuple for `RawCandidateProvenance.reference_inputs`; no hidden default or override is introduced.

## Completion report

- **Work completed:** Added an explicit empty-reference provenance check to the private n=0 HTTP validator and a tamper test that updates the provenance file and its declared digest consistently.
- **Result and evidence:** The targeted tamper case passed; adjacent HTTP/evidence/service tests passed 60 with three expected Linux-only skips on Windows. Ruff check/format and strict mypy for the touched source passed. The current v4 report must be considered stale against the changed implementation digest; no GPU rerun was attempted.
- **Important changes and reasons:** `RawCandidateProvenance.reference_inputs == ()` is now required before an n=0 report can validate, so future reference-bearing output cannot masquerade as this qualification even with a correctly updated file hash.
- **Problems, risks and remaining work:** Windows atomic process ownership and renewed live HTTP evidence remain separate blockers.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| n=0 candidate provenance has zero extra references | Fixed `private_http_gpu_live` report protocol; no configurable path | Parse strict `RawCandidateProvenance`, then require `reference_inputs == ()` | Existing R1 private FLUX profile; no profile change | `test_equal_approved_masks_still_require_each_frozen_caller_binding`: empty-reference positive and valid-reference tamper failure with updated digest | Protocol-bound safety invariant |

## Handoff

- **Current status:** Scoped CPU/runtime validator fix passes; release remains `TESTING` due Windows P1 and stale live HTTP digest.
- **What was already done:** QA isolated the missing invariant; PM added and tested the n=0 provenance check without changing configuration.
- **What the next agent must do:** Integrate with atomic Windows launch fix, revalidate implementation digests, refresh HTTP and reference-bearing evidence only after the P1 is closed.
- **What must not be repeated:** No old report promotion, GPU retry, or claim that n=0 validates n>0.
