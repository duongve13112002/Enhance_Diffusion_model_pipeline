> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CONCEPT-QUAL delta review (fix round 1, `da11ebe4..ea81d9cf`)

Reviewer: Sonnet 5.5, single pass (decision 112 rule 4), read-only, no paid/network/GPU call, `.secrets/` never opened, `ANTHROPIC_BASE_URL` unset. R-IDs: R-236, R-261. Scope: each listed finding fixed as a class (decision 568) and no regression in the changed lines.

**Verdict: PASS.** No P0-P2. One P3 (test gap, below). Every finding of reviews A and B is fixed with the claimed class sweep; no sibling site found still open.

## Tests run (FOREGROUND, `test_slot.py`, absolute interpreter, `-n 2`, private basetemp)

| Set | Result |
|---|---|
| `test_concept_qualification`, `test_attestation_listing_resolve`, `test_edit_arm_verifier`, `test_sam_count_route` | 224 passed |
| `test_vlm_gaps_1b_*` (5 files), `test_agreement_count_route`, `test_sam_count_dump`, `test_route_a_ledger`, `test_gemini_vlm_ledger` | 390 passed |
| `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`, `test_json_depth`, `test_config_key_effect` | 1042 passed |
| `test_evidence_hash_scopes` | 96 passed |
| `verified_route` importers: `test_count_attestation`, `test_count_qualification`, `test_count_rescoring`, `test_count_routes`, `test_method_comparison`, `test_semantic_default_a2`, `test_edit_batching_config` | 1372 passed |
| flake8 on the 3 touched count tests; ruff check on 2 | clean |
| Ruff/mypy of the author, configs sweep | `not_run` (no suspicion; no profile under `configs/` changed) |

## Mutants of my own (scratch copy `.tmp/rd/m`, deleted)

| # | Mutant | Result |
|---|---|---|
| D1 | `capacity_refusal`: unreadable ledger returns `None` (fail open) | KILLED (`test_an_unreadable_ledger_refuses_before_the_first_call`) |
| D2 | `_route_has_translator`: agreement branch returns False | **SURVIVED** (224 + listing tests green) -> F1 |
| D3 | `_verify_attestation_listings`: Gemini edit-verifier site disabled | KILLED (2 tests) |

## Findings

| # | Sev | Where | Finding |
|---|---|---|---|
| F1 | P3 | `count_qualification.py:1413` (`_route_has_translator` agreement branch); `test_concept_qualification.py:601` | The three cases of `test_verified_route_refuses_a_passing_report_with_no_translator_reading` are the `sam` kind (claude, gemini, local); no test drives an `agreement` route whose SAM member read nothing. Mutant D2 survives. Probe `.tmp/rd/probe1.py` (hand-built reports, deleted): `translator_reading_count` gives 1 for an agreement row with one converted SAM member reading and 0 for a failed or verbatim one; `_route_has_translator` is True for `members` with `sam`, False without. The code is right, only unproven. Impact: a later edit of the agreement branch could reopen the vacuous pass for the `agreement` route unseen. Fix: one parametrized case with an agreement route and a hand-built K = 0 report. Root cause: parametrization over providers, not over route kinds. |

## Brief checks

1. **Findings of A and B (all fixed as a class):**
   - **B-F1 / K = 0 (P2 before): fixed.** `require_translator_reading` runs before any call in `run_sam_qualification` (`:3122`, cloud and local), `_check_concept_calls`, `concept-plan`, `command_run` (route sam, before the preflight), and the smoke (already refused). `verified_route` (`:2255`) refuses a translator route (`sam`, or an agreement with a `sam` member) whose report counts 0 readings, so a hand-built or rescored K = 0 report fails at load. Sibling entry points: `concept-job` composes nothing and makes no call; `combine`/`rescore` write reports but `verified_route` is the authority. See F1 for the untested agreement form.
   - **A-F5 / B-F2 listing bypass: fixed.** `config._verify_attestation_listings` (`:14703`) runs in `resolve_runtime_settings` before `_verify_count_qualification`. It covers all 8 validator sites by content (reference verifier, Gemini and Claude model-memory confirmers, Claude verification escalation, Claude and Gemini count counters, SAM concept under `use: attest`, Gemini edit verifier); I compared each condition with its validator (`config.py:11613, 11719, 11725, 11864, 12065, 12878, 12921, 12996`): the same gates (`pipeline.enabled` and `mode == on` for the reference verifier, `mode == on` for confirmers, local confirmer exempt), so no over-refusal found. `model_copy` is probed per site by the 10 tests (mutant D3 killed); `model_construct` yields the same attributes the function reads (reasoned, not run). Production re-resolves after `model_copy` (`correction_production.py:1753`, `cli.py:1508`), which now also runs the check. `verifier_may_attest` refuses malformed input, so a bare string cannot pass.
   - **A-F3/F4, B-F3/F4 ceiling: fixed.** `CloudConceptClient.capacity_refusal` seeds the run ceiling from the ledger family count (`count-qual-<set12>.` prefix; the trailing dot stops a prefix collision; cancelled rows excluded) and checks the window; an unreadable ledger refuses (D1 killed). `bind_concept_client(calls=K)` runs it before the first call for the run (K) and the smoke (1), so smoke and run share the ceiling. `ConceptSmoke.booked` is the ledger delta (null when unreadable) and replaces the literal `calls: 1`. Both ledgers (Claude arm role `sam_concept`, Gemini stage `sam_concept`) got a read-only family count; Claude's `window_remaining` reads the arm window, Gemini's the window status. The static CLI check (`1 + K <= N`, `K <= cap`) is kept before any client is composed.
   - **B-F5: fixed** (`max_response_bytes` in `CLAUDE_CONCEPT_FIELDS`; `CLAUDE_ROUTE_FIELDS` and the local identity untouched). **A-F1, A-F2, A-F6:** test gaps closed (real factory with ceiling, 18-case identity sweep, prompt-revision and `command_run` tests, docstring fixed). **Item 5 revert:** `git diff f3836d00 -- src/image_correction/correction_production.py` is empty (0 bytes).
2. **The three changed existing tests are needed consequences, not weakenings.** (a) The `claude_call_ledger.py` byte pin moved to the new sha with a comment; the file gained one read-only SELECT method and the new tests (`test_route_a_ledger.py`) cover it, nothing else in the file changed. (b) `with_block` now lists the provider a cloud counter needs: the old helper built an unlisted counter with `model_copy`, exactly the bypass resolve now refuses; the helper adds the listing and does not drop an assertion. (c) `english_only_reports` patches `require_translator_reading` for report/combination/dump tests that use an exactly-English SAM set (it tests report mechanics, not a translator); none of those tests calls `verified_route` or the listing check, and the guard itself is tested without the fixture. `test_the_script_runs_the_sam_route_with_its_concurrency` now converts one text and asserts the VLM starts once (stronger than before).
3. **Committed evidence: nothing invalidated.** `configs/README.md:91`: "no tracked profile binds a report"; `use: attest` is in no tracked profile and no tracked profile names `concept_provider_id`; `git ls-files runs` and the main checkout hold no `runs/count-qualification/` and no count report. Only the test constants (`runs/count-qualification/...`) and the digest-pin suites mention such paths, and they pass. A `/1` vlm report (`report-E.json` form) has no translator route, so the K = 0 rule does not touch it. The Claude concept identity change (`max_response_bytes`) matters only to a future report; none exists. A local SAM or agreement report with an English-only set, made before this round, would now fail `verified_route`; none is committed.
4. **Moved qualified manifests (report only; the PM decides requalification).** Implementation-file digests list these changed files (line numbers in the worktree):
   - `flux2_private_http.IMPLEMENTATION_FILES`: `config.py` (168), `count_qualification.py` (308), `claude_call_ledger.py` (515), `claude_reference_verifier.py` (540), `concept_provider_clients.py` (541), `gemini_generation_verifiers.py` (542), `gemini_vlm_ledger.py` (546), `gemini_vlm_provider.py` (547).
   - `gemini_reference_smoke`: `count_qualification.py` (213), `config.py` (307), `claude_call_ledger.py` (531), `claude_reference_verifier.py` (556), `concept_provider_clients.py` (557), `gemini_generation_verifiers.py` (558), `gemini_vlm_ledger.py` (562), `gemini_vlm_provider.py` (563).
   - `images_edit_served_evidence` (micro-batch and capacity-one lists): `config.py` (236), `count_qualification.py` (330), `claude_call_ledger.py` (537), `claude_reference_verifier.py` (562), `concept_provider_clients.py` (563), `gemini_generation_verifiers.py` (564), `gemini_vlm_ledger.py` (568), `gemini_vlm_provider.py` (569).
   - `qwen21_qualification`: `config.py` (296), `count_qualification.py` (421), `claude_call_ledger.py` (628), `claude_reference_verifier.py` (653), `concept_provider_clients.py` (654), `gemini_generation_verifiers.py` (655), `gemini_vlm_ledger.py` (659), `gemini_vlm_provider.py` (660).
   - `config.py` alone: `embedding_live_smoke` (49), `gemini_smoke` (853), `scripts/wp9_gemini_diagnostic.py` (63), `scripts/wp10_vlm_live_requalification.py` (60).
   - `claude_call_ledger.py`, `claude_reference_verifier.py`, `gemini_generation_verifiers.py`, `gemini_vlm_ledger.py`, `gemini_vlm_provider.py` are new to the moved set in this round (the other changed files already moved at `da11ebe4`). No pinned digest literal in a test moves (`test_evidence_hash_scopes` 96 and the digest-pin suites pass). Recorded runs that depend on them are those that were keyed on the older digests of the four service lists above and of the four `config.py`-only users; I did not open `runs/` evidence.
5. **`correction_production.py`** matches `f3836d00` byte for byte (empty diff).

## Root cause and sibling sweep (decision 568)

- F1: the round's proof parametrizes over providers, while the rule has two route kinds (`sam`, `agreement`). Siblings probed: `translator_reading_count` over both row shapes (probe), `_route_has_translator` for other kinds (False), `bind_concept_client` provider mismatch (covered), `concept_job_family` prefix collision (covered by the author's prefix test and the trailing dot).
- Not findings: `config._verify_attestation_listings` checks `count.use == "attest"` and a cloud concept provider whenever `count.sam` exists, while the validator runs only when `sam` is a counter of the route; I found no validator that lets a profile hold a `sam` block outside the route, so no over-refusal reproduced (reasoned, not probed).
- Cleanup: `.tmp/rd` (scratch copy, probe, basetemp) removed before handoff; nothing left running.
