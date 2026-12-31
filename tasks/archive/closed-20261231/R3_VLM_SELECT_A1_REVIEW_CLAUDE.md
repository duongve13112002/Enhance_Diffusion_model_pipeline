> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VLM-SELECT a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply (the reviewer was told not to write report files). Verdict: **FAIL**, 5 P2, P3 notes. Reviewer did not use the Gemini review.

## Findings

- **F1 (P2, reproduced): planner/receipt model id split between spellings.** a1 records `qwen3.5-2b` (`vlm_selection.py:41`) in planner attempts, audit receipts (`audit_service.py:594`) and review lineage; the wire alias is `qwen35-2b`. Consumers still reading `vision.model_alias`: `reviewed_placement.py:609` (proposal check), `wp8_live_process.py:762` (feeds `wp8_evaluation.py:2485, 2570-2573` and `reviewed_ledger.py:346`), `r1_cli_manifests.py:655` (P3 sibling, Luna replay). Probe `probe2_placement.py` on the dev profile with the real `validate_proposal_configuration`: `qwen35-2b` OK, `qwen3.5-2b` gives `ValueError: placement configuration or implementation changed`, so every placement proposal under the committed profile is refused (`cli.py:2054`, `correction_review_operator.py:2197`, `reviewed_authorizations.py:572`). WP8 harness (reasoned): operator requires `qwen3.5-2b` (`correction_review_operator.py:1324`) while the harness expects `qwen35-2b`. Tests miss it because they set `vision.model_alias` to the fixture id (`test_reviewed_placement.py:86`). Fix as a class: one identity source for every consumer, test on the unmodified dev alias.
- **F2 (P2, reproduced): key renames broke scripts and two tracked test files.** `scripts/wp9_gemini_diagnostic.py:239, 429, 758` still use `stage_providers` (`tests/unit/test_wp9_diagnostic_script.py`: 35 failures, "legacy vlm_diagnostic.stage_providers is refused"); `scripts/wp13_qwen_live.py:65` checks `planner.get("qwen_provider")` (`test_wp13_qwen_live.py`: 3 failures). All pass on base `ca68ebd`. Also `configs/README.md:90`.
- **F3 (P2, reproduced): key ownership not enforced across `vlm.connections`.** The one-owner-per-key invariant (`config.py:6285-6301`) and `_loopback_outbound_destinations` (`:5458`) cover only `self.vision`. Probe `probe3_keyshare.py`: on `external-qwen.example.yaml` a named external connection on another HTTPS host with the planner's `service_api_key_file` is accepted. Fix: every connection in key bindings and loopback destinations, pairwise validation at load.
- **F4 (P2, reproduced): enhancement timeout and cleanup not cross-validated.** Config allows `0 < timeout_seconds <= 600`; `prompt_enhancement.py:147-151` sets the work deadline to `timeout_seconds - planner.cleanup_timeout_seconds` (25 s in dev). Probe `probe1.py`: committed 30.0 gives a 5.0 s window; 20.0 gives `refused_deadline_exceeded` with 0 calls (always recorded as fallback). Fix: work deadline = timeout, shutdown = work + cleanup, or a cross-field validator.
- **F5 (P2, test gap, reproduced by mutant C):** removing the `requirement_planner.provider != vlm.roles.planner` refusal (`config.py:5984-5997`) keeps all 280 tests in `test_vlm_selection.py`, `test_config.py`, `test_requirement_runtime.py` green. Untested setting and refusal (configuration audit gate).

## P3 notes
- Mutant B survived: dropping `response_model == config.expected_model` (`qwen_client.py:1221`) passes 133 tests.
- Enhancer system prompt inline (`prompt_enhancement.py:228-231`): unclassified literal, no revision or sha256 in lineage.
- `ledger_cache_key` unused (no cache; ATK-14 vacuous).
- Stored evidence with `qwen35-2b` refused by forks and receipt checks; no migration regression test.
- `_qwen_descriptor` passes no `runtime_revision`; planner attempts lack it.
- In `generate()` admission precedes request validation: invalid bursts can consume slots and return 429.

## PM questions answered
1. `roles.verifier` conflicts with the binding VERIFIER-SELECT spec correction 3: confirmed at `dev.yaml:1896`, `vlm_selection.py:148-151`, `STAGE_TO_ROLE` `:33-39`; a1 followed its brief, so this is an a2 change, not an a1 defect.
2. `qwen3.5-2b` has no authority in the artifact identity: `model_artifacts.py` defines `unsloth/Qwen3.5-2B-GGUF`, `Qwen3.5-2B-UD-Q2_K_XL.gguf`, `models/qwen35-2b`; wire alias `qwen35-2b`; `qwen3.5-2b` is a constant invented at `vlm_selection.py:41`.

## Design input for a2 (reviewer)
- Decision 211 verification call: replace the exact-equality proof (`prompt_enhancement.py:48-67`) at `:244-246`; call inside the existing `_context()` lease (`:225-239`); inject the planner provider (`requirement_runtime.py:259-323`) through `PromptEnhancer.from_resolved` (`:90`) and `create_async_openai_images_generation_client` (`external_openai_services.py:505`); no production caller passes `original_ledger` or a pool today. `calls_per_request` pinned `ge=1, le=1` (`vlm_selection.py:157`) needs an explicit verification-call field; timeout must cover both calls plus cleanup (F4). Compare: status COMPLETE and verdict TRUSTED on both; multiset of `(kind, binding_evidence)`; COUNT and NEGATIVE values; `depends_on` structure; script set (`reviewed_ledger.py:58-67`). Exclude ids, source locators and excerpts, ledger/prompt ids, attempts, diagnostics, free text. Failure paths: timeout, refusal, invalid JSON, untrusted or partial ledger, count or negation drift, cancellation, lease failure, fallback record with both ledger hashes.
- Decision 212 modes: replace the unconditional drop at `image_generation_client.py:284-294` with configured `off / caller_supplied / vlm` in `PromptEnhancementSettings` (`vlm_selection.py:154`), in every profile with override and refusal tests; optional verify flag for caller-supplied prompts reusing the ledger check. Pass ledger and tokenizer budget from the correction pipeline caller; move the enhancer prompt into `vlm_prompts` with revision and hash; drop `roles.verifier` for `verification.*`.

## Coverage
| Dimension | Result |
|---|---|
| Correctness, failure paths | F1, F4 |
| Security, secrets, endpoint | F3; HTTPS and credential gates fine (mutant A equivalent) |
| Evidence binding | F1; gate digests unchanged; profile digests in golden test |
| Configuration audit | F4, F5; script/test legacy-key leaks F2 |
| Pre-mortem tests | ATK-01..22 present |
| Hypothesis | explore passed |
| Lifecycle | `qwen_service` stop-failed guard and gateway 503 mapping correct |
| Tests, docs | F2, F5 |

## Commands (unit and mock_contract, labelled doubles, through test_slot.py)
- `test_vlm_selection.py --hypothesis-profile=explore`: 74 passed.
- Adjacent files: 4 failed, 559 passed (3 wp13 = F2; `test_cli.py::test_doctor...` fails on base too).
- `test_wp9_diagnostic_script.py`: 35 failed, 29 passed (F2); 0 failures on base.
- Profile-consumer sweep (19 files): 10 failed, 557 passed; all 10 fail on base too (`weellm` pin, flux order, editor key).
- Probes `probe1.py`, `probe2_placement.py`, `probe3_keyshare.py`; mutants A equivalent, B survived, C survived.

## not_run
Full suite, mypy, ruff (no concrete suspicion), author's mutants, live or GPU work, WP8 harness reproduction (reasoned), Hypothesis beyond the new file.
