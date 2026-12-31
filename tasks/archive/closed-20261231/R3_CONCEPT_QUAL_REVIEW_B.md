> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CONCEPT-QUAL review B (attempt 1, `f3836d00..da11ebe4`)

Reviewer: Sonnet 5.5, single pass (decision 112), read-only, no paid/network/GPU call, `.secrets/` never opened, `ANTHROPIC_BASE_URL` unset. R-IDs: R-236, R-261. My own pass was written before `R3_CONCEPT_QUAL_REVIEW_A.md` was read (except its F5 line, which the brief told me to probe).

**Verdict: FAIL** (one reproduced P2, F1 below; a one-site fix). Everything else is P3.

## Tests run (FOREGROUND, `test_slot.py`, absolute interpreter, `-n 2`, private basetemp)

| Set | Result |
|---|---|
| `test_concept_qualification.py` | 40 passed |
| `test_vlm_gaps_1b_*` (5 files) + `test_sam_count_route.py` | 245 passed |
| `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`, `test_json_depth` | 1018 passed |
| `test_config_key_effect` | 24 passed |
| `test_evidence_hash_scopes` | 96 passed |
| Ruff/mypy, configs sweep, other importers | `not_run` (no suspicion; no profile under `configs/` changed) |

## Mutants of my own (scratch copy `.tmp/review-b/m`, focused tests)

| # | Mutant | Result |
|---|---|---|
| B1 | Claude translator identity drops `runtime_revision` | KILLED (2 tests) |
| B2 | Gemini translator identity drops `thinking_level` and `sampling_temperature` | KILLED (1 test) |
| B3 | `_check_concept_calls` drops the K-above-profile-cap refusal | KILLED (1 test) |
| B4 | config attest listing check skips `gemini` | KILLED (2 tests) |

## Probes (scratch `.tmp/review-b/probe_b.py`, not tracked)

- P-1 English-only set, claude profile, `run_sam_qualification` with the registered double: `CALLS 0 PASSED True`; the report then passes `verified_route` under `use: attest` with claude listed (reproduced).
- P-2 `attesting.model_copy(update={"verification": ...model_copy(update={"attesting_providers": ("local",)})})`: `_verify_count_qualification` returns without error (reproduced; same as review A F5).

## Findings

| # | Sev | Where | Finding |
|---|---|---|---|
| F1 | P2 | `count_qualification.py` `run_sam_qualification` (`if converted:` ~3022) and `_check_concept_calls` (`scripts/count_verifier_qualification.py`, K = 0 passes with `needed = 1 + 0`) | A cloud-translator run whose set converts nothing (every claim exactly English, K = 0) makes zero provider calls, never reaches `bind_concept_client` (so no admission check) and writes a passing report whose route names `{claude/gemini, model, ...}`. `verified_route` then binds `use: attest` to a translator that no row exercised. Probe P-1. Impact: a cloud translator is attested for foreign-language ENTITY text with no qualification evidence (wrong authorization), contrary to the finish line "binds the job, books exactly K". The smoke already refuses this ("nothing to smoke"); the run does not. Fix: in `run_sam_qualification` raise `CountQualificationError` when the configured concept provider is cloud and `converted` is empty (and mirror it in `_check_concept_calls`); one test per provider. |
| F2 | P3 | `config.py:12920`; `_verify_count_qualification` (`config.py:14703`) | Review A F5 confirmed (P-2): the new attest listing check is validator-only, while the load gate's docstring says it repeats the validator because `model_copy`/`model_construct` skip validators. Production loads always validate, so no production path. Fix: add the `verifier_may_attest(sam.concept_provider_id, attesting_providers)` test to `_verify_count_qualification` for a cloud concept provider (one site). |
| F3 | P3 | `scripts/count_verifier_qualification.py` `_check_concept_calls` | Step 0 plan item 4 promised the whole-batch ledger-window preflight ("like `_claude_reader`"); only the operator ceiling and the profile cap are checked. A window with fewer than 1+K calls left spends calls, then ends on a ledger refusal (failed row). No overspend (ledger authoritative). Same as review A F4. Fix: read-only window capacity check before the first call, or record the deviation. |
| F4 | P3 | `--max-concept-calls` semantics | The ceiling is per process: the smoke and the run are two invocations with their own counters, so a combined 2 x N is possible in principle. The cumulative bound is the PM-owned ledger window (`window_calls >= 1 + K`). The task file says "total calls never exceed `--max-concept-calls`"; true per invocation only. Fix: state this in the script docstring and the live-run commands, or have the PM set `window_calls = N`. |
| F5 | P3 | `count_qualification.py` `cloud_translator_identity` | Gemini's identity binds `max_response_bytes`, Claude's does not (a reply above the bound is refused, so it changes a row). Concept replies are tiny; the existing Claude counter identity omits it too. Complete otherwise: model, SDK revision, role, `max_output_tokens`, temperature, response mode, prompt bytes, geo, snapshot, `sam_concept` inference row (thinking, effort, display). Plumbing excluded rightly: timeouts, retries (validator forces 0), `base_url`, cache, ledger. Fix: add `max_response_bytes` to `CLAUDE_CONCEPT_FIELDS` or note the omission. |
| F6 | P3 | PM note, not a defect | `correction_production.py`, `count_qualification.py` and `concept_provider_clients.py` are in `IMPLEMENTATION_FILES` of `flux2_private_http.py` (224/308/541), `gemini_reference_smoke.py` (213/316/557), `images_edit_served_evidence.py` (240/330/563) and `qwen21_qualification.py` (343/421/654). Their implementation hashes move, so earlier evidence of those four is stale until re-qualified (the same as earlier merges). No pinned literal moves: `test_evidence_hash_scopes` (96) and the digest-pin suites pass. |

## Root causes and sibling sweeps (decision 568)

- **F1 root cause:** the identity binding proves "which translator" but nothing proves "the translator read". The bind/admission step lives inside `if converted:`/the client context, so an empty plan skips every cloud check. Siblings probed: smoke (refuses K = 0, correct); `concept_client=None` with a cloud identity (reasoned: `english_concept` returns `sam_concept_vlm_failed`, a measured unverifiable reading, not probed); local translator with K = 0 (same shape, binds the local VLM identity with zero conversions; pre-existing and outside this diff, so P3 and not part of the fix); `bind_concept_client` provider mismatch (killed by tests); the empty `converted` list is the only skip path in `run_sam_qualification`.
- **F2 root cause:** gates duplicated into the load gate only where remembered. Siblings in the same validator `_validate_sam_concept_provider`: `policy.allow_cloud` (re-checked at runtime by the controller and by `bind_concept_client`), role grant (re-checked by `escalation.allows` in the controller), `sdk_max_retries == 0` and cap fit (validator-only, but the ledger counts attempts, so no overspend). Decision-537 listings: `config.py:11613, 11719, 11725, 11863, 12878, 12996` are validator-only for count paths; the reference and model-memory verifiers re-check at composition (`claude_reference_verifier.py:308`, `gemini_generation_verifiers.py:346`), which exempt the `sam_concept` role. Only the new site is in scope.
- **F3/F4 root cause:** operator-visible budget semantics rest on process-local counters while the real authority is the ledger window. Siblings: `_claude_reader`/`_gemini_reader` preflight pattern (ledger-based, not reused here).

## Brief checklist

1. **Attestation authorization: clean except F1/F2.** `use: attest` + cloud translator needs the listing (validator, both providers, both directions tested, mutant B4 killed) and `verified_route`/`route_differences` field by field (other provider, model, setting, local translator, failed verdict all refused in tests; the old two-field identity differs in `runtime_revision`, `label` and `client`, so a stale report is refused).
2. **Paid-call admission: clean except F3/F4.** `--max-concept-calls` is required for a cloud run and refused for a local one; 1 + K > N and K > cap refuse before any client is composed (tests patch the factory to fail); no set shrinking; the smoke books one call; no source ceiling (`git diff` grep for `10`/`le=`/constants: none); admission (`allow_cloud`, manifest) before the first call; `english_concept` makes no repair, so repairs add no calls and each failed attempt is still counted.
3. **Identity: complete (F5).** Local identity and pins unchanged (`test_the_local_translator_identity_is_unchanged...`, digest-pin suites, `test_evidence_hash_scopes` green). Manifest hashes: F6.
4. **CLI:** `concept-plan` composes no client (test fails if the factory is called) and `concept-job` imports none (code read); refusals exit 2 with the named reason; paths go through `ProjectPaths`, no separators or shell syntax; no OS-specific code.
5. **Tests:** the 40 tests assert real behaviour against labelled doubles (call counts, job ids, refusal order, report loads). Gaps are review A's F1/F2/F6 (ceiling wiring of the real factory, per-key identity sweep, `command_run` past the preflight); I agree with their P3 level.

## Disagreements with review A

Only F1 (A found no P2; A did not probe the empty plan). A's F1-F4, F6 agree with my reading; F3 (smoke `calls: 1` literal) not independently probed.
