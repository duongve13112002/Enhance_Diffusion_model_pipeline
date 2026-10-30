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

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Client construction | `src/image_correction/gemini_client_pin.py` (base `3deb7bda`), `google-genai` 2.23.0 | raw | one pinned factory, origin and redirects fixed | source-verified |
| Request/response API | `gemini_vlm_provider.py:395-502, 676-710` | raw | `generate_content` with inline parts, JSON schema config | source-verified |
| Schema subset | `gemini_flash_lite_planner.py:400-449` | raw | restricted JSON Schema projection | source-verified |
| Window/ledger | `gemini_vlm_settings.py:208,343`, `gemini_vlm_ledger.py:215` | raw | shared store, own tables, stages = granted roles | source-verified |
| Claude merged/verifier build | `claude_merged_primary.py`, `requirement_runtime.py:753`, `edit_arm_verifier.py`, `claude_visual_transport.py` | raw | Gemini mirrors these | source-verified |
| Model structured-output/image support | not read yet (no network) | none | the project's route A already runs it; model-specific limits unverified | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| (filled in S5) |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:** Step 0 only; stopped for PM approval.
- **What was already done:** research by code reading (above).
- **What the next agent must do:** PM reads Step 0, answers questions 1-3, orders the pre-mortem; then S0-S5.
- **What must not be repeated:** re-reading the neutral-gate task; no paid or network call before a per-run go.
