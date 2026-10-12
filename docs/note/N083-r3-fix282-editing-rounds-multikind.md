# N083: R3-FIX-282 editing rounds, editor fallback and multi-kind automatic ADD

ID N083; owner `opus-fix282-edit` (R3-FIX-282-A); created 2026-10-12; status: implemented and CPU-tested (R3-FIX-282-A attempt 1, awaiting review); supersedes nothing.

## Question and purpose

Decisions 278-282 change the editing pipeline: same-editor edit rounds (config maximum, default 2), a separate editor fallback list, multi-kind automatic ADD in one pass or sequentially, delta/total/ordinal/unquantified counts read by the VLM from the original multilingual prompt, and the D4-D8 audit fixes. Which evidence decides the language coverage, the numeral cross-check and the reuse of existing pass machinery? Used by `config.py`, `candidate_coordinator.py`, `correction_production.py`, the editor routes, `observation_audit.py`, `automatic_placement.py` and [tasks/R3_FIX282_EDIT_TASK.md](../../tasks/R3_FIX282_EDIT_TASK.md).

## Sources and evidence

| Source | Version | Evidence type | Relevant fact |
|---|---|---|---|
| `models/qwen35-2b/` GGUF header | local artifact (base repo `Qwen/Qwen3.5-2B`, Apache-2.0) | raw inspection | No model card and no language list; coverage undocumented locally |
| Qwen3.5-27B | no local artifact or card | search of `models/`, `.cache/` | Unavailable locally; network forbidden in this task |
| [N029](README.md) | local experiments | experiment | 2B weak outside English/Chinese |
| CPython `unicodedata` | 3.12 stdlib | documentation and source | `decimal()` is defined exactly for Nd characters (every decimal-digit script, fullwidth included); `numeric()` covers CJK, Roman and fractions non-positionally |
| `sam3_contracts.py:72`, `support_assembly.py:1405` | base `88ce3fad` | source inspection | `SamQuery.max_candidates` is bounded at 128 by the wire; profiles set 8 |
| `reference_pass_execution.py`, `reference_multipass.py`, `correction_pipeline.py` | base `88ce3fad` | source inspection | Route-owned passes already carry an edit scope, the previous source, cumulative support masks, pending requirements and a whole verification |
| `result_gate.py:217-245` | base `88ce3fad` | source inspection | A requirement-only visual failure yields exactly `mandatory_visual_failure` and `mandatory_requirement_failed` |

## Findings

- Language coverage of Qwen3.5-2B and 27B is **not established** locally (open question Q1 in the task file; the PM fetches the official cards). The VLM reading is therefore never the sole count authority: a deterministic numeral cross-check over every Nd script plus structural CJK numerals rejects inconsistent readings, and the final verification decides.
- The SAM plural bound of 128 is a protocol bound; 8 in the profiles was a product cap (D5).
- Same-editor rounds reuse the pass machinery: a round is a pass whose scope is the failed edits, whose source is the previous final candidate and whose prior masks stay protected inside the cumulative support.

## Decision impact and tradeoffs

- Rounds no longer count routes: `execution.max_edit_rounds` (default 2) is the same-editor round maximum; `candidate_policy.fallback_service_ids` is the editor fallback list (dev empty, FLUX.2 only).
- Residual: pixels edited in an earlier round lie inside the cumulative support of later rounds and may drift; each round verifies every requirement and the whole verification checks the final image against the original source.
- Multi-kind ADD places one kind per VLM call (not one call for all kinds): each call keeps the single-kind reply schema, a later call receives the earlier kinds' new boxes, and the kinds are accepted only together. Rejected: one call for all kinds (new multi-target schema, larger reply on the 2B model).
- D6 bounds keep and must-not-appear context by UTF-8 bytes (`automatic_add.max_placement_context_bytes`, 4096 provisional); no load-time token cross-check because the bytes-per-token ratio of the served VLM is not known; an over-context request fails closed at the VLM.
- Not implemented: D4 placement chunking above 64 boxes per kind; a larger count still refuses `automatic_add_reply_bounds` naming the number and the bound (open question in the task file).
- Rejected: a fixed bound of about 10 for unquantified counts (contradicts decision 282f).
- Decisions are recorded in `implementation-notes.md` at acceptance.

## Validation still required

CPU unit, property and configuration tests are in the task file. Live VLM count reading per language, FLUX.2 round quality on the 8 GB GPU and H200 fallback behaviour are `not_run`.
