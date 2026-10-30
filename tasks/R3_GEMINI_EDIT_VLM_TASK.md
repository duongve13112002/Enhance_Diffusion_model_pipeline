# R3-GEMINI-EDIT-VLM (decisions 526, 456, 454; R-263): Gemini as edit planner (merged route) and attesting verifier

Copied from [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md); fill every section. Origin: [R3_VLM_EDIT_NEUTRAL_TASK.md](R3_VLM_EDIT_NEUTRAL_TASK.md) PM answers Q1/Q2. R-IDs: R-263, R-261, R-236.

## Brief header (decision 336)

- **Goal:** Gemini plans an edit through the merged VLM route and attests the post-edit result through the verifier, like the Claude path: same contracts, one window (the verifier call is the neutral `edit_verifier` role in the same `gemini_vlm.window`; a repair counts as a call), evidence naming provider and model, every client via `gemini_client_pin`, credentials only through the existing project-local loader.
- **Done check:** offline tests with a labelled Gemini double (no live call): an edit profile with Gemini planner and Gemini verifier loads; `edit_cloud_refusal` returns `None` for it and keeps every refusal it has today for the legacy Gemini surfaces; planner and verifier calls book in one window and one ledger; exhausted window or unregistered job -> `window_exhausted`/`arm_job_not_registered` and the result stays unverified; an unlisted Gemini verifier attests nothing; Claude and local results byte-identical.
- **Scope:** `provider_windows.py`, `gemini_vlm_settings.py`, `gemini_vlm_provider.py`/ledger stage tables, a merged-step route over `GeminiVlmProvider`, a Gemini visual verifier transport, `verifier_attestation.py`, `config.py` verifier/attester branches, `visual_composition.py`, one example overlay, docs once at acceptance. Not in scope: Gemini editor, Gemini generator, route A concept-select behaviour, legacy planner `gemini` chain member.
- **Run limit:** no GPU, no network, no paid call, no Git write.
- **Trivial:** no.

## Step 0 (decision 336; before any edit)

Written 2026-10-30 from code reading only (no edit, no run, no call; `ANTHROPIC_BASE_URL` unset). **code** = read in the file cited; **reasoned** = to be proven by a test named below; **assumption** = unverified.

### Research findings (file:line, installed `google-genai` 2.23.0, `anthropic` 1.12.1)

1. **Client pin.** Every client comes from `pinned_gemini_client(api_key, trust_env, http_options)` (`gemini_client_pin.py:176-190`), origin `GEMINI_API_ORIGIN` (`:43`), redirects off, transport proven (`:156`); the provider's default factory is `official_gemini_client` (`gemini_vlm_provider.py:235-246`). A new Gemini transport must reuse that factory, not build `genai.Client` (a repo scan test fails otherwise, `gemini_client_pin.py:7`). **code**
2. **Request/response API in use.** `client.aio.models.generate_content(model, contents=types.Content(parts=[Part.from_text, Part.from_bytes...]), config=GenerateContentConfig(system_instruction, response_mime_type="application/json", response_json_schema, temperature, max_output_tokens, candidate_count=1, thinking_config))` (`gemini_vlm_provider.py:484-488, 676-710`). Images are inline bytes only, fitted by `fit_encoded_image` to the profile's `images.image_transfer`, 20 MB inline cap (`:569-647`). Schema goes through `_project_provider_json_schema` (`gemini_flash_lite_planner.py:400-449`): `const` only for strings, `additionalProperties` must be false, unsupported keywords refuse (`SCHEMA_UNSUPPORTED`). **code**
3. **Seam already exists.** `VlmProvider` Protocol (`vlm_providers.py:138-186`) is implemented by `ClaudeVlmProvider`, `LocalVlmProvider` and `GeminiVlmProvider` (`gemini_vlm_provider.py:315`, reserve -> dispatch -> network -> settle `:395-502`, manifest `admits(mode, sha)` `:367-378`). `GEMINI_JOB_MODES = ("generate","edit")` already (`gemini_vlm_manifest.py:24`). Only `GEMINI_VLM_STAGES = ("concept_select",)` and `GEMINI_VLM_STAGE_MODES` (`gemini_vlm_settings.py:41-45`) limit it, with the adopting-step comment at `:39-40`. **code**
4. **Window/ledger.** `GeminiVlmWindow` (`gemini_vlm_settings.py:208`) uses the shared `arm_window_store` with its own tables (`gemini_vlm_ledger.py:215-220`); `arm_limits().granted_roles = sorted(stages)` (`:343-353`); `stage_limits` must name every stage (`:305-312`). Committed use of the block: only `configs/overlays/gemini-vlm.example.yaml` plus test fixtures (`tests/unit/gemini_vlm_fixtures.py`, `test_gemini_vlm_settings/ledger`, `test_gemini_route_a_config`). **code**
5. **How the Claude path is built.** Merged route: `ClaudeMergedPrimary(ClaudeMergedEscalation)` (`claude_merged_primary.py:23`) composed in `requirement_runtime._merged_claude_route` (`:753-783`); the service requires a Claude descriptor (`merged_vlm_service.py:585-589`) and the route label is `Literal["local","claude"]` (`:1484`, `merged_concept_evidence.py:40`, `merged_vlm_references.py:68`). Verifier: `edit_arm_verifier.edit_arm_transport` (`:71-115`) -> `ClaudeVisualVerifierTransport` (`claude_visual_transport.py:125-235`, `evidence_source == "claude_live"` `:158`) with `ClaudeVisualEscalationBinding` (`:63-82`); rule table `VERIFIER_PROVIDER_RULES` has `local` and `claude` only (`verifier_attestation.py:54-59`, `VerifierEvidenceSource = Literal["local_live","claude_live"]` `:37`); the loader refuses gemini by name (`config.py:~11262`, `vlm_attester_unknown`). **code**
6. **Gate today.** `EDIT_ADAPTER_ROLES[gemini]` is empty (`provider_windows.py:46-52`) -> `edit_provider_unsupported`; `GeminiWindow.grants_edit` already reads `stage in block.stages` (`:121-133`). Trap: `PLANNER_MEMBER_PROVIDERS` maps the legacy planner chain member `gemini` to `PROVIDER_GEMINI` too (`:55-62`), and `editor.gemini` / `planner.gemini_fallback` / `vlm_diagnostic` use other ledgers; filling the gemini row must not open those. **code + reasoned**
7. **Not yet verified (ranked unknowns below):** structured-output support of the pinned model for the merged-step and verifier schemas; image-input limits of the model. The SDK parameters above are the ones the project already runs against Gemini (route A), not a re-check of model capability. **assumption**

### 1. Unknowns and failure modes

1. **Schema fit.** Do the merged-step reply schema and the visual verifier schema pass `_project_provider_json_schema` (no `oneOf`, non-string `const`, open objects)? Offline test projects both real schemas first (S0); if not, a Gemini-specific projection with a local re-validation is needed (the provider already drops `minLength/pattern` and relies on local validation).
2. **Merged-route typing.** The merged service is Claude-typed (descriptor kind, `route` literal, ~15 test files). Need to read `PlannerProviderKind`, `claude_merged_escalation.py`, `merged_concept_evidence` and the digest of stored route values to find the smallest additive change (a `gemini` route value beside the Claude ones, never renamed).
3. **Prompt-digest binding.** Planner key `build_verified_prompt_envelope(...).sha256` vs verifier key `context.original_prompt_sha256`, same as the Claude edit path (proved equal in `tests/unit/test_edit_arm_binding.py`); the Gemini manifest must use the same `("edit", digest)` row.
4. **Usage/identity.** Does the Gemini reply prove the answering model (`identity_verified`)? Route A sets it from the response; the verifier evidence must carry model id and provider.
5. Failure modes: legacy Gemini surfaces (planner chain `gemini`, `gemini_fallback`, Gemini editor, diagnostic) opened by the new row; one window spent by two stages with the verifier booked outside it; Claude `verification_primary` literal or Haiku evidence changing; `claude_live` check bypassed by a new evidence source; attester listed but model equal to placer; a `str` subclass or spelling accepted as provider; SDK retry counted as a call or a repair not counted; credential or key in a request/receipt; local fallback after a Gemini outage; JSON depth of new stored fields.

### 2. Questions (ranked; each has a proposed answer I proceed with unless told otherwise)

1. **Model and prices.** Which Gemini model and which USD price rows go in the example overlay? Proposed: the model already in `gemini.approved_models` / the route-A example, placeholders marked as the admin's to confirm; no number is invented, and no paid go until you give the rows and the window size (365).
2. **Legacy Gemini surfaces stay closed.** Planner chain member `gemini`, `requirement_planner.gemini_fallback`, `editor.gemini` and `vlm_diagnostic` keep `edit_provider_unsupported` for `allow_cloud` edits; only `gemini_vlm` (window + ledger) is the edit planner/verifier. Proposed: yes.
3. **Stored route label.** Add `gemini` to the closed merged `route` values (additive; `local`/`claude` unchanged, old records keep reading). Proposed: yes.

### 3. Plan (slices; nothing starts before the PM's go and a pre-mortem)

| Slice | Work | Finish line |
|---|---|---|
| S0 research probes | Offline: project the real merged and verifier schemas; read `PlannerProviderKind` and the route-label consumers | Findings 7 and unknowns 1, 2, 4 answered with file:line in this file |
| S1 stages + window | `GEMINI_VLM_STAGES` += `edit_planner`, `edit_verifier` (neutral names, no legacy to keep), `GEMINI_VLM_STAGE_MODES` -> `edit`; `stage_limits` names both; `EDIT_ADAPTER_ROLES[gemini]` filled; `PLANNER_MEMBER_PROVIDERS` keeps the legacy `gemini` member refused | `test_gemini_vlm_settings/ledger`, `test_provider_windows` (matrix incl. legacy surfaces still refused, planner-only window refuses verifier) |
| S2 merged planner route | A Gemini `MergedPrimaryRoute` over `GeminiVlmProvider` (admits `edit`, repair = a call), composed beside `_merged_claude_route`; route label `gemini` | `test_merged_vlm_*`, `gemini_*`, Claude route tests unchanged and green; double-backed plan test |
| S3 verifier + attest | `gemini_visual_transport` (same `VisualProviderTransport` contract, `evidence_source` `gemini_live`, books `edit_verifier` through the Gemini ledger, same window, closed `window_exhausted`); rule row `gemini` (`cloud=True`); loader stops refusing gemini by name but still requires `attesting_providers` and the arm-model/independence checks | `test_verifier_attestation`, `test_vlm_provider_neutral`, `test_edit_arm_verifier` pattern for Gemini, unlisted Gemini attests nothing |
| S4 overlay + wiring | `configs/overlays/gemini-edit-vlm.example.yaml` (disabled, window + manifest sha placeholders as in the existing Gemini overlay), `visual_composition` dispatch by rule table, evidence-scope manifests | config sweep subset, `test_evidence_hash_scopes`, `test_config_key_effect` |
| S5 close | Docs once, Configuration audit rows, 3-10 mutants on changed lines, ruff/mypy once | audit rows all tested; `not_run` listed |

**Tests named (modules I expect to change or import):** `gemini_*` (`test_gemini_vlm_settings/ledger/provider`, `test_gemini_route_a_config`, `test_gemini_client_pin`), `merged_vlm_*` (15 files), `test_provider_windows`, `test_edit_arm_verifier`, `test_edit_arm_binding`, `test_edit_window_profiles`, `test_verifier_attestation`, `test_vlm_provider_neutral`, `placement_verification*` (regression), `claude_settings`/`test_claude_arm_*`/`test_call_limit_null` (window/shas; Claude must stay byte-identical), `test_r3_e2e_edit_driver`, `test_r3_e2e_generation_driver`, `test_evidence_hash_scopes`, `test_json_depth`, the digest-pin suites (`test_runtime_pins`, `test_requirement_pins`, `test_knowledge_digest_v2`), the configs sweep subset that loads a changed or new profile (rest on Ubuntu CI), `test_config_key_effect`, the `le`-cap and bound-scope ratchet tests (`le_cap_inventory.json`; new Gemini keys get no `le=`), and the `gemini_client_pin` scan test.

### 4. Configuration impact

- **New keys:** `gemini_vlm.stages` gains the values `edit_planner`/`edit_verifier`; `gemini_vlm.stage_limits` must name both (existing required-key rule, `gemini_vlm_settings.py:305`): two entries in `gemini-vlm.example.yaml`, one new overlay and the test fixtures; no committed profile declares `gemini_vlm`, so every committed profile is untouched and Gemini stays **off by default** (block absent; the overlay is `enabled: false`).
- **Reused, no change:** `gemini_vlm.{model,api_key_file,transport.trust_env,send_images,images,timeout_seconds,max_*,thinking_*,sampling_temperature,max_calls_per_*,window.*,usd.*,ledger.*}`, `verification.{provider_id,model_id,attesting_providers,independence_scope}`, `policy.allow_cloud`, `merged_vlm.mode`.
- **Retained literals (classification):** stage names and `GEMINI_VLM_STAGE_MODES` = `protocol-bound`; `gemini_live` evidence source and the `gemini` rule row = `protocol-bound`; `GEMINI_API_ORIGIN` = `artifact-bound`; call prefixes = `protocol-bound`; no model id, count, price or provider hard-wired in logic. Audit rows (window size, granted stages, model, prices, verifier id/model, attesting list, independence scope, image transfer, timeout) each get an override test and a refusal test in S5. A new required key beyond the two `stage_limits` entries -> I stop and ask.

### 5. High-risk classification (decision 130)

**High risk: yes.** New paid transport, an attesting verifier's authorization, evidence binding. Needed before code: a fresh other-family pre-mortem on this Step 0 (catalogue: legacy-surface conflation, window mixing, provider spelling/`str` subclass, same-model labelling, prompt-digest binding, repair/retry counting, outage -> unverified not fallback, credential leakage, schema projection drift), attempt-1 tracked tests from it, a fail-closed allowlist invariant (a Gemini edit call only if: adapter row present, `gemini_vlm` enabled with a ledgered, manifest-pinned window that lists the exact stage, the job registered with mode `edit`, `allow_cloud` true; attestation additionally needs `gemini` in `attesting_providers`; anything unreadable/unknown/other spelling = no), Hypothesis property tests for the provider/role/stage allowlist, and **two reviewers** (Gemini-family first per decision 377, plus Sonnet), one review pass each.

### 6. Paid smoke I would propose (NOT run; needs your per-run go, decision 365)

One edit job from a pre-registered v2 manifest (one `("edit", digest)` row), window size 4: at most 2 Gemini calls in the normal case (`edit_planner` 1 + `edit_verifier` 1), worst case 4 (one repair each), all in one ledger window. Cost bound = the profile's per-call worst-case guard (`GeminiUsdCall`: input upper + `max_output_tokens` + `thinking_tokens_upper`) times 4, inside `monthly_credit_usd`; the dollar figure is computed from your price rows once you give them (question 1), no number invented here. Local fallback none; outage ends `unverified`.

### 7. Step 0 update after the Gemini pre-mortem (`.tmp/gemini-edit-vlm/PREMORTEM-gemini.md`) and the PM rulings

Every claim was checked at file:line before acting (base `3deb7bda`). Verdicts: **V** verified, **P** partly right, **W** wrong (recorded as such).

| Finding | Verdict and evidence | How it is closed |
|---|---|---|
| P0-1 legacy planner member `gemini` | **V.** `provider_windows.py:55-62` maps member `gemini` to provider `gemini`; filling the row would make `_hosted_provider_reason` approve it | PM Q2: refuse by surface. A closed set `LEGACY_UNMETERED_PLANNER_MEMBERS` is checked before any provider lookup; `PLANNER_MEMBER_PROVIDERS` loses the `gemini` key. Test: a granting `gemini_vlm` window never opens member `gemini`, `gemini_fallback`, `editor.gemini`, `vlm_diagnostic` |
| P0-2 `claude_request_refused` only | **V.** `visual_composition.py:620`; `visual_verifier.py:1039-1046` maps only `ClaudeSetupError` | New neutral `window_refusal.py` (`WindowRefusedError`, closed verifier codes); `_dispatch` maps it to `<provider>_request_refused` + reason; `_verify` matches the closed code set. Claude path and codes unchanged |
| P1-1 `minItems` / `type: null` | **P.** `minItems` at `merged_vlm_contract.py:431` is refused by the projection (probe `.tmp/gemini-edit-vlm/probe_schema.py`: merged schema REFUSED, verifier schema PROJECTED OK, no `null` type in either). The `null` half is **W** | `minItems` joins `_LOCAL_ONLY_SCHEMA_KEYWORDS` (the local parser re-enforces the exact id set); tests project both real schemas |
| P1-2 same-model label / 502 | **P.** The relation is derived for every provider pair (`verification_contracts.py:367-372`, `visual_verifier.py:902-907`) and 502 is provider-blind (`placement_verification.py:291-299`); `different_model` does not exist, the scopes are `trust_all|model|provider` (`:363`). No new code, but nothing tested Gemini identities | Tests with Gemini identities for `same_model` label, `independence_scope` model/provider, automatic placement refusal |
| P1-3 SDK retries | **W.** `gemini_vlm_provider.py:259-270` already sets `HttpRetryOptions(attempts=1)`; no profile field can raise it | No config key. Test pins `attempts == 1` on both the options and the call config |
| P2-1/P2-3 slice order | **V** | `EDIT_ADAPTER_ROLES[gemini]` opens only after S2 and S3 exist in this attempt; dispatch moves into S3; S4 is overlay + docs |
| P2-2 concurrency | **V** (no edit-window race test) | `asyncio.gather` test with two ledger objects on one file: one reservation, the other `window_exhausted` -> unverified |
| P3-1 "never attests" text | **V.** `gemini_vlm_provider.py:24-25`; `config.py:11245` is about `model_memory_pass` confirmers, still true there but ambiguous | Reworded at acceptance with CLAUDE.md/AGENTS.md section 10 |
| Gap 2 `allow_cloud` in dispatch | **V** (Claude branch checks it, `visual_composition.py:1017`) | The Gemini branch checks `allow_cloud is True` on the call and the profile; test |
| Gap 3 COUNT rows | **P.** Already closed in code (`generation_acceptance.py:296-307` needs a bound qualification; `count_qualification.py:1987` needs the same provider) but untested for Gemini | Invariant restated; test: a Gemini report plus another provider's qualification, and no qualification, never attests a COUNT row |
| Gap 5 ContextVar | **V.** `gemini_vlm_provider.py:275, 370, 377, 407` | Admission and `complete` run in one coroutine in both transports; tests with two concurrent jobs and a task switch |
| Row 3 `gemini_vlm` vs `gemini` | **V** (`is_provider_id` exact match, `vlm_provider_ids.py:79`) | Parametrized spelling test on the rule table and the gate |
| Doc/test gaps | `test_verifier_attestation.py` asserts `gemini` unnamed and rules == `{local, claude}` | Updated to the new vocabulary; a truly unnamed id stays refused |

Deviation recorded (PM decision pending user review): no new required profile key. `stage_limits` must name exactly the **listed** `stages` (was: every stage of the source tuple), so a profile with `stages: [concept_select]` stays valid and the two new stages need their limit only when listed. The Gemini merged route has `repair_attempts = 0` (no repair path, no new key); the repair-call accounting is proven on the route with a test-constructed `repair_attempts = 1`.

**Fail-closed allowlist invariant (restated, five gaps closed).** A Gemini edit call (planner or verifier) happens only if ALL hold: (1) `policy.allow_cloud` is true on the profile and `allow_cloud is True` on the call; (2) this build has an adapter row for `gemini` and the neutral role; (3) `gemini_vlm` is enabled with a ledgered, manifest-pinned window whose `stages` list the exact stage (`edit_planner` or `edit_verifier`); (4) the job `(edit, original_prompt_sha256)` is on the pinned manifest and admission binds it in the same coroutine that sends; (5) the reservation succeeds before dispatch and settles; (6) every other hosted surface of the profile is owned by a provider whose window grants its role, and the legacy Gemini surfaces (planner member `gemini`, `gemini_fallback`, `editor.gemini`, `vlm_diagnostic`) are refused by surface; (7) the reply proves the profile model (`identity_verified`). Attestation additionally needs `gemini` in `verification.attesting_providers` and the configured `independence_scope`; a COUNT row never attests without a bound qualification report of that provider (309, 316); automatic placement keeps 502. Anything unreadable, unknown, absent, another spelling or a `str` subclass means no; no fallback between providers, none to local.

## Task brief

- **Task name:** T-GEMINI-EDIT-VLM
- **Responsible role:** implementer (Sonnet 5.5), PM integrates
- **Task difficulty and assigned model:** high (new paid transport, attesting authorization); Sonnet 5.5
- **Reasoning effort and reason:** high, authorization and evidence binding
- **Preloaded skills:** config-audit
- **Current status:** Step 0 written; waiting for the PM to read the plan. No source, test or config file changed.
- **What was already done:** T-VLM-EDIT-NEUTRAL merged (neutral gate, window view, rule table, Claude edit verifier in the arm window); Gemini edit use is the closed `edit_provider_unsupported`.
- **Expected output:** slices S1-S5 per the plan, tests, example overlay, docs once, Configuration audit, mutants, one-page handoff.
- **Constraints and security cautions:** no `.secrets/` access, no Git write, no network or paid call, no GPU; credentials only via the project-local loader; Haiku-arm evidence byte-stable; no fallback between providers.
- **What must not be repeated:** the neutral-gate work (done); the Claude edit verifier booking (done).
- **Ignored evidence paths:** none.

### Research required before code

Answered in "Research findings" above; open: schema projection of the real merged and verifier schemas (S0), `PlannerProviderKind` and route-label consumers, model identity in the Gemini reply.

### Configuration impact

See Step 0, section 4.

## Steps

Attempt 1 progress log (helper: `.tmp/gemini-edit-vlm/pt.sh` = pytest through the slot limiter; PYTHONPATH on Windows uses `;` not `:`; probe `.tmp/gemini-edit-vlm/probe_schema.py`).

- S0 done: merged schema REFUSED by projection (`minItems`), verifier schema PROJECTED OK (see section 7).
- Source edited so far: `gemini_flash_lite_planner.py` (`minItems` local-only), `gemini_vlm_settings.py` (stages `edit_planner`/`edit_verifier`, modes `edit`, `stage_limits` = exactly the listed stages), new `window_refusal.py` (+ `visual_verifier._dispatch`, `visual_composition._verify` neutral mapping), `verifier_attestation.py` (`gemini` rule row, `gemini_live`), new `gemini_visual_transport.py` (transport + `edit_gemini_transport`), `visual_composition.py` (Gemini dispatch + settings builder), `gemini_vlm_provider.py` (`timeout_seconds` property, docstring), `config.py` (`_validate_gemini_edit_stages`, `validate_merged_vlm` primary flag).
- 2026-10-30 later: SOURCE DONE (not yet fully tested): `config.py` (`_validate_gemini_verifier`, `_validate_gemini_edit_stages`: edit_verifier listed <=> verification.provider_id gemini; edit_planner needs merged on, local_attempts null, structured_only, no Claude merged routes, no gemini_fallback; correction profile, no generation_pipeline, send_images; `_CLOUD_VERIFIER_ADAPTERS`), `gemini_merged_primary.py` (`GeminiMergedPrimary`, repair_attempts 0 from composition, `admits` binds digest then `complete` in same coroutine), `requirement_runtime._merged_gemini_route` (+ `gemini_vlm_client_factory` kwarg), `merged_vlm_service`/`merged_concept_evidence`/`merged_vlm_references` (route `gemini` additive via `CLOUD_MERGED_ROUTES`, `_cloud_route`), `provider_windows.py` (Gemini adapter rows, `LEGACY_UNMETERED_PLANNER_MEMBERS` refused first, route-A-only window = `no_window`), constants `GEMINI_EDIT_PLANNER_STAGE/VERIFIER_STAGE`. Existing tests updated: `test_provider_windows` (5 spots), `test_gemini_vlm_settings` (stage tuple). Note: my script edits must write LF (`write_bytes`); `eol_check.py --fix` repairs CRLF.
- 2026-10-30 (latest): NEW TESTS DONE and green (run alone): `test_gemini_edit_profiles` (loader rules, overrides, refusals, composition), `test_gemini_edit_verifier` (35: same-window booking, refusals, no fallback, races incl. two ledger objects, per-task binding, vocabulary), `test_gemini_edit_planner` (17: route label, no local call, repair reservations, window/registration/identity refusals, schema projection), `test_gemini_edit_gate` (23: legacy surfaces, window mixing, spelling, Hypothesis properties); rig `tests/unit/gemini_edit_rig.py`. Existing tests updated for the new rule (gemini now has a verifier row): `test_verifier_attestation`, `test_provider_windows`, `test_vlm_provider_neutral`, `test_verifier_select`, `test_merged_vlm_references`, `test_merged_vlm_escalation_identity`, `test_gemini_vlm_settings`.
- Defects found by the new tests and fixed in source: the verifier call carries a frozen (mappingproxy) schema that the Gemini projection refused (`gemini_visual_transport._thaw`); `gemini_vlm.edit_planner.repair_attempts` added as a profile value (declared exactly when the stage is listed; `GeminiVlmModel.stage_only_fields`) instead of a hidden 0 in the composition; `LEGACY_UNMETERED_PLANNER_MEMBERS` exported.
- Example overlay `configs/overlays/gemini-edit-vlm.example.yaml` (ships `enabled: false`; with the block off the Gemini verifier selection is refused at load, by design).
- 2026-10-30 (ratchets): evidence-scope tuples in `gemini_reference_smoke`, `flux2_private_http`, `qwen21_qualification`, `images_edit_served_evidence` gained the 8 modules the import closure now reaches (`gemini_merged_primary`, `gemini_visual_transport`, `gemini_vlm_ledger`, `gemini_vlm_provider`, `gemini_vlm_usd`, `route_a_reply_capture`, `vlm_providers`, `window_refusal`); closure equality re-checked by `.tmp/gemini-edit-vlm/scope_missing.py`. The 94 earlier errors in `test_r3_e2e_generation_driver` came from two pytest runs sharing one `--basetemp` (never run two at once); alone: 224 passed. CLAUDE.md/AGENTS.md section 10 updated (28680 chars of 29000, byte-identical). `config.py`/`configs/README.md` wording: route-A selection never attests; confirmers have no gemini adapter.
- 2026-10-30 (closing): regression defect found by the sweep and fixed: the new `gemini` verifier row made `configured_verifier_rule("gemini")` non-None, so `automatic_add.post_edit_verification.verifiers` and `generation_pipeline.retrieval.reference_verification` silently accepted `gemini`. `config.py` now refuses it by name in both (no placement or reference adapter); tests `test_automatic_add_config` ("no verifier adapter", existing) and `test_reference_verifier_provider` (tightened). Mutant M6 survived once; `test_the_route_itself_refuses_a_repair_it_has_no_attempts_for` kills it. Lint wording fixes only (docstring wraps, `__all__` order, separators, raw `match=`).

## Completion report

- **Work completed:** S0-S5. Gemini plans an edit through the merged VLM call (stage `edit_planner`, route label `gemini`, no local call, no fallback) and attests the post-edit result through the verifier (stage `edit_verifier`, `gemini_live`), both booked in the one `gemini_vlm.window` (verifier call reserved before dispatch, a repair is its own call). Evidence names provider and model; every client goes through `gemini_client_pin`; the key is read by the existing project-local loader only. Applies to every configured provider through `provider_windows.py` (user decision 526); the "never attests" rule still binds Gemini route-A concept selection only.
- **Result and evidence:** CPU tests with labelled doubles, no live call, no GPU, no network. Final regression of the named sets (124 files, scratch "tracked overlay" plugin): 13355 passed, 5 skipped (symlink privileges), 0 failed. New files: `test_gemini_edit_profiles` / `_verifier` / `_planner` / `_gate` (+ Hypothesis, `ci` profile and one `--hypothesis-profile=explore` run, 64 passed). 16 mutants on changed lines, all killed (M6 after the added test). ruff check clean; `ruff format --check`: "33 files already formatted"; mypy strict: "Success: no issues found in 450 source files". Claude evidence untouched: ledger/arm-window/manifest pins, frozen overlays and manifests green; stored literals unchanged.
- **Important changes and reasons:** `window_refusal.py` (provider-neutral refusal mapping to `unverified`); `gemini_visual_transport.py`, `gemini_merged_primary.py` (adapters); `provider_windows.py` (`EDIT_ADAPTER_ROLES[gemini]`; legacy `gemini` planner member refused by surface even when a window grants it; a route-A-only window is `no_window`); `gemini_vlm_settings.py` (stages `edit_planner`/`edit_verifier`, `stage_limits` must name exactly the listed stages, `edit_planner.repair_attempts` profile value in {0,1}, `stage_only_fields`); `config.py` validators; `minItems` local-only in the Gemini projection (the merged schema was refused otherwise); frozen schema thawed before projection; four evidence-scope manifests gained 8 modules; overlay `configs/overlays/gemini-edit-vlm.example.yaml` (`enabled: false`).
- **Problems, risks and remaining work:** (1) The paid smoke is `not_run` (per-run go, decision 365); real Gemini structured-output behaviour for the merged and verifier schemas with this model is an assumption. (2) `configs/evaluation/gemini-edit-vlm-jobs.json` is PM-registered: the overlay's manifest sha is the zero placeholder. (3) `test_r3_config_499` and the tracked-config sweep see the overlay only once the PM commits it (`git ls-files`); `CLOUD_OPT_IN_FILES` already lists it. (4) `linux-h200` with the overlay needs the concepts retrieval deadline adaptation (probe). (5) Not run: Windows plus Ubuntu CI dispatch, full suite (worktree rule).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Client construction | `src/image_correction/gemini_client_pin.py` (base `3deb7bda`), `google-genai` 2.23.0 | raw | one pinned factory, origin and redirects fixed | source-verified |
| Request/response API | `gemini_vlm_provider.py:395-502, 676-710` | raw | `generate_content` with inline parts, JSON schema config | source-verified |
| Schema subset | `gemini_flash_lite_planner.py` `_project_provider_json_schema`, probe `.tmp/gemini-edit-vlm/probe_schema.py` | raw + experiment | `minItems` is refused, `maxItems` accepted; only a plain `dict` is accepted (frozen schemas thawed) | experiment |
| Window/ledger | `gemini_vlm_settings.py`, `gemini_vlm_ledger.py` | raw | shared store, own tables, stages = granted roles | source-verified |
| Claude merged/verifier build | `claude_merged_primary.py`, `requirement_runtime.py`, `edit_arm_verifier.py`, `claude_visual_transport.py` | raw | Gemini mirrors these | source-verified |
| Neutral gate | `provider_windows.py`, `window_refusal.py` | raw | adapter table plus closed refusal reasons | source-verified |
| Model structured-output/image support | not read (no network) | none | route A already runs it; model-specific limits for these schemas unverified | assumption |

### Configuration audit

Tests: P = `test_gemini_edit_profiles.py`, V = `test_gemini_edit_verifier.py`, L = `test_gemini_edit_planner.py`, G = `test_gemini_edit_gate.py`, S = `test_gemini_vlm_settings.py`. Every row is in the overlay `configs/overlays/gemini-edit-vlm.example.yaml`; override and refusal tests sit in the named file (a missing or invalid value fails the load).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Model family/variant | `gemini_vlm.model`, `verification.model_id` | approved, reviewed, priced; the two must be equal | overlay | P (other model), V (other-model reply refused) | Configurable |
| Stages used | `gemini_vlm.stages` | closed vocabulary, `edit_verifier` <=> `verification.provider_id: gemini` | overlay | P (planner only / verifier only), P (mismatch refused) | Configurable; vocabulary protocol-bound |
| Per-stage caps | `gemini_vlm.stage_limits` | exactly the listed stages, at most the day cap | overlay | S, P (missing stage refused) | Configurable |
| Window (decision, arm id, size) | `gemini_vlm.window.*` | required; job count at most the window size | overlay | V (spent window, race), G (window mixing), P | Configurable |
| Job manifest path and sha | `window.job_manifest_path`, `job_manifest_sha256` | sha-pinned, modes `generate`/`edit` | overlay (placeholder sha) | V (unregistered job refused), P | Configurable; mode names protocol-bound |
| Ledger path and driver | `gemini_vlm.ledger.*` | under `runs/` or `.tmp/` | overlay | S, V (two ledger objects) | Configurable |
| Key file | `gemini_vlm.api_key_file` | direct child of `.secrets` | overlay | existing key-file suites, P | Configurable |
| Network trust | `gemini_vlm.transport.trust_env` | boolean, required | overlay | existing client-pin suites | Configurable |
| Images | `gemini_vlm.send_images`, `images.*`, `max_images_per_call` | edit stages need images | overlay | P (images off refused), V (bytes-only refused) | Configurable |
| Timeouts | `gemini_vlm.timeout_seconds`, `verification.timeout_seconds` | verifier timeout at least the call timeout | overlay | P, L (deadline outcome) | Configurable |
| Call caps | `max_calls_per_job`, per-day, per-key | job cap holds plan + repair + verification | overlay | P (too small refused), V (job-cap refusal) | Configurable |
| USD guard | `gemini_vlm.usd.*` | month present, prices for the model | overlay (placeholders) | V (USD-credit refusal), S | Configurable |
| Repair count | `gemini_vlm.edit_planner.repair_attempts` | integer in {0,1}, declared exactly with the stage | overlay (0) | L (1 reserves its own call; 0 refused, incl. direct route call), P (2, bool, missing refused) | Configurable |
| Verifier protocol / scope / attesters | `verification.protocol`, `independence_scope`, `attesting_providers` | `gemini` needs the window and the cloud policy | overlay | P, G, test_verifier_attestation | Configurable |
| Merged call shape | `merged_vlm.local_attempts`, `candidate_check` | null attempts, `structured_only` for the Gemini planner | overlay | P (Claude routes / fallback / local attempts refused) | Configurable |
| Retained literals | `EDIT_PLANNER_CALL_PREFIX`, `unverified-response-model`, `gemini_*` codes, `WINDOW_REFUSED_VERIFIER_CODES` | closed sets | n/a | G, V (vocabulary properties) | protocol-bound |
| Lifecycle | transport `close()`, no process or model resident | cancels active tasks | n/a | V | protocol-bound |

## Handoff

- **Current status:** attempt 1 complete and self-reviewed; uncommitted in the worktree (no Git writes); stopped for PM review.
- **What was already done:** S0-S5, pre-mortem findings fixed or disproved, tests, mutants, ruff/mypy, docs once (CLAUDE.md = AGENTS.md, configs/prompts READMEs, `docs/note/R3-vlm-edit-neutral.md`, `implementation-notes.md`).
- **What the next agent must do:** PM commits (the overlay and new files are untracked), registers `configs/evaluation/gemini-edit-vlm-jobs.json` and its sha, runs the Ubuntu CI; the section-6 smoke only after the user's per-run go (decision 365).
- **What must not be repeated:** the pre-mortem, the schema probe, the mutant runs, the full-suite run; no paid or network call.

## AUTO PROGRESS 2026-10-30T11:08:51+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-gemini-edit-vlm):
  - `## r3-gemini-edit-vlm-20261030`
  - `M AGENTS.md`
  - `M CLAUDE.md`
  - `M configs/README.md`
  - `M docs/note/R3-vlm-edit-neutral.md`
  - `M docs/note/README.md`
  - `M prompts/README.md`
  - `M src/image_correction/config.py`
  - `M src/image_correction/flux2_private_http.py`
  - `M src/image_correction/gemini_flash_lite_planner.py`
  - `M src/image_correction/gemini_reference_smoke.py`
  - `M src/image_correction/gemini_vlm_provider.py`
  - `M src/image_correction/gemini_vlm_settings.py`
  - `M src/image_correction/images_edit_served_evidence.py`
  - `M src/image_correction/merged_concept_evidence.py`
  - `... 26 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/mutate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/ptx.sh`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/plug_tracked.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/scope_missing.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/tests/unit/test_gemini_edit_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/tests/unit/test_gemini_edit_planner.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/probe_verifier2.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/.tmp/gemini-edit-vlm/probe_verifier.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/tests/unit/test_gemini_edit_verifier.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-gemini-edit-vlm/tests/unit/gemini_edit_rig.py`
- last assistant text: A real regression: the new 'gemini' rule row makes a 'gemini' reference verifier load silently, though Gemini has no generation or reference adapter. Checking every other consumer of the rule table.
