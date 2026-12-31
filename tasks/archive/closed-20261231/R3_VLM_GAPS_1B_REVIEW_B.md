> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-VLM-GAPS-1B attempt 1: independent review 2 of 2 (B)

Reviewer: Sonnet 5.5 (effort not set explicitly). Worktree commit `96979864` (base `bcff7fa8`; HEAD `fea857e2` adds review A only). R-IDs: R-261, R-236, R-093. Read-only on code; no Git writes, GPU, paid or network call, `.secrets/` untouched.

## Step 0

Unknowns (ranked):
1. Can a cloud verifier/confirmer attest without `verification.attesting_providers` listing it, or alone (309), on any path (load, runtime, qualification)?
2. Does the per-job counter / role cap hold under concurrency and for `null`/zero/bool/negative values (limits are config, 457)?
3. Do the byte-frozen overlays (412/429/439/451, `vast-*`) still load, with the new required keys only in base profiles?
4. Are the two new modules in every manifest's implementation list / closure (`test_evidence_hash_scopes`), and does a changed digest rebind correctly?
5. Is review A's evidence reproducible (A left Hypothesis explore and the configs sweep `not_run`)?

Review plan: (1) own read of the diff, in this order: `config.py` validators, `gemini_generation_verifiers.py`, `concept_provider_clients.py`, `count_route_reading.py`/`correction_production.py`/`count_qualification.py`, `claude_reference_verifier.py`, `model_memory_pass.py`, runtime wiring; (2) catalogue attack classes (provider<->role binding, limit negation/quantity, unlisted-provider bypass, frozen-overlay load, counter concurrency) and probe each on a scratch copy; (3) run the delta and the configs sweep through the slot, Hypothesis `explore` in slices under 9 min; (4) at most 3 mutants on the riskiest lines; (5) read review A last, then confirm/refute/raise; (6) write verdict, findings, coverage table.

Finish line: every attack class in the catalogue has a probe or a path-reasoned verdict; the delta tests and sweep are run or `not_run` with a reason; verdict and the A comparison written below; scratch removed.

## Own verdict (formed before reading review A)

**PASS with fixes: no P0/P1.** Attestation gates hold at load and again at composition for every verdict-bearing role. Three findings (two P2, one P3 cluster) below; none is a wrong-authorization or data-loss defect.

## Findings (most severe first)

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| B1 | P2 (design gap; needs a PM ruling, not a code bug) | `correction_production.py:673-681` (`_count_route_reader` returns `None` unless `use == "attest"`), `config.py:12907` (`use: attest` refused with a cloud concept provider), `count_qualification.py:1598` (refuses a cloud translator) | `concept_provider_id: claude \| gemini` is a setting that loads and then can never take effect. A SAM reader (the only caller of `cloud_concept_client_factory`) is built only for `use: attest`; `qualify_only` jobs make no route call; the qualification runner refuses the cloud translator. So every cloud-concept branch (`_member_reader` else-branch, `CloudConceptClient`, `JobCallCounter`, Claude `sam_concept` role, Gemini `sam_concept` stage) is unreachable from production and from qualification; it is exercised by doubles only. CLAUDE.md section 5 calls an ignored setting a failed row. | Full-path `reasoned` (the three guards above; `rg SamCountRouteReader\(` finds the one construction site, inside `_member_reader`). The task's PM answer 5 chose "doubles only", but the result is a selectable key with no effect and no refusal. Minimal fix (choose one, PM): (a) refuse a non-`local` `concept_provider_id` at load until a report can bind a cloud translator (honest: key present, effect refused), or (b) record in `configs/README.md` and the note, in the row itself, that the cloud values are accepted but inert in this build and add a `not_run` live line; (b) is what A's finding 4 asked for in the note only. Whichever is chosen, the choice needs the user's word (decision 555 said "selectable"). |
| B2 | P2 (test gap) | `generation_reference_verification.py:1103` (`call_cap_reached`) | Confirms review A finding 1. No test names `call_cap_reached` or drives a second reference call past `max_calls_per_job`. | **Reproduced**, my own run: mutant `if False:` in place of the check, 313 passed (claude/gemini verifier, refill, pipeline, provider, reply-failure, 1B config and Gemini verifier tests). Expected at least one failure. The cap is the only enforcement of the Claude reference limit (config deliberately does not fit it to the arm budget) and of the Gemini job share. Fix: one test, limit 1 with two images or a refill, both providers. |
| B3 | P3 (docs) | `configs/README.md` (reference_verification row), `docs/note/R3-vlm-gaps-1b.md` Residuals | (i) The same README row says "Reference verification is not attestation" and, two sentences earlier, that `claude`/`gemini` must be listed in `attesting_providers` (537): self-contradictory. (ii) The note says a cloud concept provider "works for `qualify_only` only"; see B1: it works nowhere. (iii) `docs/generation-pipeline.md:110` still says `ARM_ROLE_WINDOWS` (no such symbol in `src`; pre-existing). | Read of the three texts. Fix: reword (i), (ii). |
| B4 | P3 | `gemini_generation_verifiers.py:93-95`, `:151` (module-level `_ADMITTED`) | Confirms review A finding 6. One ContextVar for all instances: instance Y's `__call__` rides the digest admitted by instance X, and `_call` hard-codes `allow_cloud=True`. No bypass today: every caller (`ModelMemoryStage` line 168, the reference stage, `CloudConceptClient`) calls its own `admission_refusal` first, which clears the var on refusal, and `_call` re-checks the job under Y's own mode. A future caller that skips `admission_refusal` would inherit another verifier's `allow_cloud`. | `reasoned`. Fix: key the var per instance (`ContextVar` in `__init__`) or pass `allow_cloud` through. |
| B5 | P3 | `concept_provider_clients.py:90` (`JobCallCounter._spent`) | Confirms A finding 5: never evicts job ids. Unreachable (B1). | `reasoned`. |
| B6 | P3 | `config.py` claude reference branch (comment at `# The arm window's own per-job cap...`) | A Claude `reference_verification.max_calls_per_job` larger than the arm window's cap is accepted and silently cut by the ledger; Gemini refuses the same shape. Accepted by the implementer for the byte-frozen 439 stack (`null` beside a finite budget). A finite value above the arm cap could still be refused without touching 439 (only `null` needs the exemption). | `reasoned`. Optional fix: refuse a finite limit above the arm cap. |

## Implementer open points

- **`sam_concept` as an own role in the one arm window: accept.** It gives its own ledger role and per-job cap, shares the one 60-call window cap (412/423) and no second window block is needed. Caveat for the user: no legacy window grants it, so the Claude path additionally needs a new authorizing decision (the note says so) and, by B1, has no production path today.
- **Claude reference limit not fitted to the arm budget: accept with B6.** The exemption is needed only for `null`; B2 is the real gap (the per-job cap is the sole bound).
- **Mutant M4 (cloud-policy check in `_validate_sam_concept_provider`) equivalent: agree.** `validate_claude_boundary` and `_require_gemini_window` (`policy.allow_cloud`) both refuse first for both cloud providers; the line is defence in depth.

## Attack-class catalogue and result

| Class | Probe / path | Result |
|---|---|---|
| Provider-to-role identity binding | `GeminiGenerationVerifier.__init__` compares `provider.arm.arm_role` and mode set with the stage; config requires `confirmer.model_id == gemini_vlm.model`; Claude verifier takes only its three roles and `job_mode in ARM_JOB_MODES` | Clean |
| Unlisted-provider bypass | Gemini confirmer and reference verifier listing: load (mutants B-M1, M5 of the implementer) and `gemini_generation_verifier_from_settings` (non-concept stages); Claude: load (new line, mutant B-M2) and `claude_reference_verifier_from_settings` (`role != sam_concept`) | Clean; both load-time lines killed by mutants |
| Alone-attestation (309) | Confirmation needs every confirmer to say `recognised`; the concept call returns a translation only; `use: attest` refused with a cloud concept; `count_qualification` refuses a cloud translator | Clean |
| Negation/quantity in limits | `CallLimit` (int >= 1 or explicit null); new key in `CALL_LIMIT_KEYS`; zero, bool, string rows in the 1B config tests; counter law (Hypothesis, `explore`) | Clean; B2 for the reference cap test |
| Frozen-overlay load | New required keys only in base profiles; frozen overlays are partial patches; `test_vast_flow_profile`, arm config and sweep tests pass (A: 1275; mine below) | Clean |
| Counter concurrency | `JobCallCounter` lock-guarded; Hypothesis law passes at 2000 examples | Clean (B5 growth) |
| Evidence binding / manifests | `test_evidence_hash_scopes` passes (A and implementer); new modules in four manifest lists | Clean |
| Paid-call windows | Gemini: stage listed exactly when used, `fits_within` on job/stage/window; Claude concept: budget fit; Claude reference: B6 | Clean except B6 |
| Lifecycle | `asyncio.run` per Gemini call; in-event-loop refusal; no new long-lived handle | Clean |
| Security / secrets | No secret path touched by the diff; no credential read in composition (inert) | Clean |
| Docs | B3 | P3 |

## Mutants (scratch `.tmp/rev1bB/mut`, focused tests, `-n 2`)

| # | Change | Result |
|---|---|---|
| B-M1 | `config.py:11710` Gemini confirmer listing check off | KILLED (`..._is_refused_unless_every_gate_holds[gemini-not-attesting]`) |
| B-M2 | `config.py:11716` Claude confirmer listing check off | KILLED (`test_a_claude_confirmer_must_be_listed_as_an_attester`, `test_every_committed_full_profile_declares_the_block_off`) |
| B-M3 | `gemini_generation_verifiers.py:286` `identity_verified` check off | KILLED (`test_a_reply_that_does_not_prove_the_model_is_billed_but_is_no_verdict`) |
| (repro of A's M1) | `generation_reference_verification.py:1103` per-job cap off | SURVIVED, 313 passed (B2) |

## Tests run (all through the slot, `-n 2`, interpreter `.venv`, private basetemp under `.tmp/rev1bB`)

- Hypothesis `--hypothesis-profile=explore` (2000 examples): the four 1B property tests: **4 passed** (3:18); the eight 1A/neutral/limit property tests (`test_vlm_gaps_1a_count/capture_overlap/judge_receipt/judge_config`, `test_call_limit_null::admits`): **11 passed** (1:32). Review A's `not_run` is now run.
- Configs sweep (A left it `not_run`; the full `rg -l "configs/" tests` list is 375 files, the 298 that name a changed profile were narrowed to the committed-profile readers not in A's or the implementer's lists): slice 1 (tracked sweep, no-hidden-defaults, noncomposable, reader strictness, h200, r3-gen-8gb, sam sweep, config-effect gates, explicit config r255): **364 passed, 1 skipped** (empty parameter set, pre-existing). Slice 2 (`test_config`, generation pipeline/acceptance config, claude config, merged VLM config and escalation, wp12 service profiles, editor-route and edit-window profiles, r3 gpu runbook, endpoint settings): **973 passed**. Remaining files of the 375: `not_run` (about 7 h at the observed 90 tests/min; the changed-module importers are covered by A's 2346 + 1275 and the slices here).
- Structural/source-scan slice over changed-module importers (literal-table scans, service bounds, sink caps, float ceilings, config-effect scan, legacy arm grants, imports, claude roles/arm report/manifest, provider windows, gemini manifest, sam concept guard/dump, reference smoke, verifier attestation, claude escalation): **2385 passed, 1 skipped** (a documented unit-interval bound in `test_service_bounds_table.py:172`), 12:40. The slice exceeded the foreground limit and was moved to the background by the harness; it exited 0 and nothing of mine is still running.
- Not run: GPU, network, paid calls, full suite, Ruff/mypy (author ran once; no concrete suspicion), Windows/Ubuntu CI.

## Comparison with review A

- **Confirm:** A1 (= B2, reproduced independently), A4 (= B1/B3, raised), A5 (= B5), A6 (= B4), and open points (a), (b), (c).
- **Not reproduced / not run by me:** A2 (copy_context test gap) - I did not rerun mutant M2; static check: `test_vlm_gaps_1b_gemini_verifiers.py:288` builds its own `pool.submit(copy_context().run, ...)`, and only `test_model_memory_stage.py`/`test_model_memory_pipeline.py` use the real `ModelMemoryStage`, with no Gemini verifier. Treat A2 as accepted (reasoned).
- **Raise:** A4 from P3 to P2 (B1): the same fact is an ignored setting under CLAUDE.md section 5 and needs a PM/user ruling, not just a note rewrite. A3 (Gemini `image_transfers` parity) - not examined by me; accept A's P2/P3 labelling.
- **Refute:** none.

## Verdict

PASS with a single fix attempt: fix B2 (and A2) with tests, resolve B1 by ruling (refuse or document-as-inert, plus note rewording B3), optionally B6, B4, B5. No P0/P1.

