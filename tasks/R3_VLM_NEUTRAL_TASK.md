# R3-VLM-NEUTRAL: every VLM stage over one provider registry (decisions 450, 454; R-261)

Step 0, revision 3 (decision 336; revision 3 = the user's answers of decision 456 folded in, section 0). Revision 2 was read-only; **R0 alone is now implemented** (section 13), R1+ waits for the PM's read. No paid, GPU or network step ran. Worktree `.tmp/worktrees/r3-vlm-neutral`, branch `r3-vlm-neutral-20261022` @ `f10494ca`. Rows F1-F3 of [R3_ROUTEA_CONTEXT_TASK.md](R3_ROUTEA_CONTEXT_TASK.md) ("Follow-up rows") are now the first three adopters of the registry, not three separate adapters. Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md).

## Task brief

- **Task name:** R3-VLM-NEUTRAL Step 0 (revision 2). **Role:** scout/planner (read-only). **Model:** Sonnet 5.5, effort not set by the brief. **Trivial:** no. **Risk:** high (evidence binding and authorization: which model may attest, and a new paid-cloud family).
- **Current status:** revision 2 written after the PM's decision 454; waiting for the user's answers to Q2-Q6. **Already done:** route A is provider-neutral for two families (`route_a_provider.py`). **Must not be repeated:** re-deciding route A; any model call.
- **User words.** Decision 450: "haiku chỉ là tên model nhớ áp dụng cho mọi vlm nha". Decision 454 (relayed by the PM, verbatim): "Vlm ở đây là cả google gemini claude và local model deploy bằng (vllm hay sglang,... Mien sao tuân thủ openai compiable)". So **VLM = three provider families, each chosen by admin configuration**: Google Gemini, Anthropic Claude, any local deployment exposing an OpenAI-compatible API (vLLM, SGLang, llama.cpp, ...). Every VLM stage must support all three behind one registry; paid cloud calls keep budgets, ledgers and the per-run go (decision 365). Q2-Q5 are the user's; they are listed, not chosen.
- **Ignored evidence paths:** none. Decisions 450 and 454 have no row in this branch's `tasks/DECISIONS_INDEX.md`; their wording is the brief's.

## Step 0

### 0. Decision 456 (user, verbatim) and what it fixes in the plan

> "2. Tui nghĩ là A nha cái này do admin quyết định nên sai là do admin chọn sai model / 3. Theo đề xuất là cái này là claude nha vì mình có quyen chinh model qua tên của nó mà / 4. Qwen thì thì đổi là local còn claude-api thì là claude, còn gemini là gemini / 5. Ok theo để xuất nha / 6. Ok nha có cho claude nhưng trừ khi thằng local model fail nha để biết vấn đề là do pipeline hay model nha"

| Q | Answer (PM reading, confirmed by the PM) | Effect on the plan |
|---|---|---|
| 2 = A | A verifier or counter from **any** provider attests under today's local `qwen` rules: non-COUNT rows by trust; COUNT only through a bound qualification report (>= 60 images, <= 1 false attestation) that names provider, model and role. A wrong model is the admin's wrong choice. | The allowlist (R0) is a table, not a literal: provider -> rule. R0 keeps today's values (`qwen` attests, `claude-api` does not: decision 309(3) arm rule) and makes everything else fail closed. **Open for the PM, not the user:** Q2 = A read literally also lets a Claude/Gemini verifier attest through a bound report; flipping the `claude-api` table entry changes the 412/429/439 arm behaviour (`verifier_may_attest=False`) and belongs in R1 with its own tests, after run 439 ends. |
| 3 | The merged call is a normal configured stage: provider by config (`claude`, `gemini`, `local`), model by name ("Haiku" is only a model id). Paid providers keep budgets, ledgers, the pre-registered job list and a per-run go. | F1 = adopt the registry (S3); no separate arm adapter; the Claude arm keeps its window/manifest, a Gemini stage gets the same classes of control (call + USD caps, job list, per-run go). |
| 4 = rename | Provider ids become **`local`** (was `qwen`), **`claude`** (was `claude-api`), **`gemini`**. The count routes are requalified in the GPU/Vast round (accepted). Old run records and evidence stay readable: readers accept old ids **in stored records only**; new profiles use only new ids; an old id in a new profile is **refused, never mapped**. The run-439 overlays may be edited only after run 439 ends (this branch merges after it). | R1 carries the rename (list in 4b). R0 uses the current ids. `openai-compatible` is the registry's family name for `local`; route A's `vlm-role` and `claude-api` follow the rename (record-version bump). |
| 5 | Evidence is labelled by the **actual provider id and model id**; it is R-261 evidence only for the configuration that actually ran; Gemini never counts for the Qwen 2B configuration, nor the reverse. | Labels derive from the adapter descriptor; no free string; `qwen_2b_evidence` stays false for any other provider/model. |
| 6 (Vast round, decision 455) | Local models for every stage. Claude only when a local model fails, as a labelled diagnosis arm (pipeline or model?), under budgets. | Fallback is **not** a general rule: the labelled decision-236-style escalation stays the only local-to-Claude path, labelled `diagnosis`, budgeted; no other cross-family fallback. |
| 6(a) = A | Each OpenAI-compatible model carries a pinned expectation in the profile (served model id, plus artifact identity where the deployment can prove it); identity is never inferred from an alias. | R2. |
| 6(b) | Gemini may serve any VLM stage the admin configures; calls and USD caps like Claude; attests under Q2 = A; sending images is the admin's choice. Its own task after R0-R2. | R3 stays separate. |
| 6(c) | OCR goes to the user. | Planned as OpenAI-compatible-only; nothing more. |

### 1. Findings that shape the plan

| # | Finding | Evidence |
|---|---|---|
| a | **The local client is OpenAI-compatible on the wire but registry-bound in identity.** `QwenClient`/`AsyncQwenClient` use the official `openai` SDK (`openai==3.13.0`, `requirements.txt:18`), send `expected_model = vision.model_alias` and refuse a reply whose `model` differs (`qwen_client.py:231, 1393-1413`); runtime adapters exist for `llama_cpp`, `vllm`, `sglang` with pinned releases (`vlm_runtime.py:28-40, 360`). But the role path accepts only the one registered GGUF (`APPROVED_VLM_GGUF_IDENTITIES`, `model_artifacts.py:102`, entry `qwen35-2b`); `descriptor.require_supported` demands family/variant/quantization/runtime `llama_cpp` from that table (`vlm_selection.py:128-185`); `verification.model_id` must be registered (`config.py:10224-10231`); a safetensors (vLLM/SGLang) connection is "structural only" and pinned to the 2B repository (`vlm_selection.py:80-83`, `config.py:10261-10266`). **So "any OpenAI-compatible local model (vLLM, SGLang)" is not served today:** vLLM/SGLang role calls are refused by design. | cited |
| b | **`vlm_gateway.py` is a server, not a client.** It fronts managed llama.cpp replicas with an authenticated `/v1/chat/completions` forwarder (`vlm_gateway.py:1-12, 266`). It does not belong in the provider registry. | cited |
| c | **Attestation is guarded by a deny-list (must-fix, lands first).** `verifier_may_attest = verification.provider_id != "claude-api"` (`generation_pipeline_runtime.py:1572`); `_unescalated_claude` tests the string (`generation_acceptance.py:186-207`); `VisualVerifier` accepts exactly `qwen`/`claude-api` (`visual_verifier.py:497, 603, 1022-1031`); `_PROVIDER_LINEAGES` is an allowlist (`verification_contracts.py:337-341`). Safe only while the field is `Literal["qwen","claude-api"]` (`config.py:8963`); any third value would attest by default. | cited |
| d | **Qualified count readers are matched by provider and model only** (`reader_admits`, `count_qualification.py:1890-1906, 1940-1964`); `vlm_route_identity` refuses any provider but `qwen` (`:1747-1783`); prompt fingerprints take `provider_id` as an input (`_prompt_fingerprint`, `:1522-1536`; whether a new id changes the rendered text is **unread**). | cited |
| e | **F3's proposed field duplicates an existing one.** `count_verification.route` is already `vlm|claude|sam|agreement|none`, `relative_count.source_counter` `vlm|claude|sam` (`config.py:7064-7066, 7106, 7193`); `vlm` is the local verification VLM. | cited |
| f | **F1 as written duplicates the local path** unless it adds arm bookkeeping: the merged step already runs a local VLM first (`QwenMergedTransport`, `merged_vlm_service.py:279`; `_run_stage` `:806-875`). | cited |
| g | **Pinned-overlay tension.** The 412/429/439 overlays set the arm only through `claude.escalation.primary_vlm_arm` and `roles.merged_vlm_primary` (`claude_settings.py:461-516`), `verification.provider_id: claude-api` (`claude-haiku-primary-verifier.example.yaml`). A new required neutral field in every committed profile (CLAUDE.md section 5: a missing field is refused) would force one line into those overlays; leaving them unchanged forces the new block to be absent/derived for the legacy Claude switches. See plan step R2 and Q4. | cited |

### 2. Inventory: each VLM stage and the three families today

"Local" = OpenAI-compatible local/self-hosted deployment. Client class: R = real OpenAI-compatible client (official `openai` SDK), A = Anthropic SDK (`anthropic==1.12.1`), G = `google-genai==2.23.0`. "Model-agnostic" = wire only; identity gating is as in finding a.

| Stage | Local (OpenAI-compatible) | Claude | Gemini | Notes |
|---|---|---|---|---|
| Planner (requirement planning) | yes: `QwenRequirementPlannerProvider` over `AsyncQwenClient` (`requirement_runtime.py:276-313, 834`) | yes: chain member / escalation (`:39-43`, `ClaudeRequirementPlannerProvider`) | yes: chain member `GeminiLedgerPlannerProvider` over `GeminiFlashLitePlannerProvider` (`:318-337`), text plus one SOURCE image, ledger role `PLANNER` | the one stage with all three today, through three unrelated provider classes; `merged_vlm.mode on` forces the chain to exactly `local_vlm` (`config.py:11703`) |
| Merged call | yes: `QwenMergedTransport` (`merged_vlm_service.py:279`), R, Qwen-registry-bound | yes: fallback `ClaudeMergedEscalation`, arm `ClaudeMergedPrimary` (`requirement_runtime.py:738-764`) | **no** | closed `claude_*` codes (`merged_vlm_service.py:184`) |
| Prompt enhancer | yes: pool/external client (`prompt_enhancement.py:839-917`), R | yes: `ClaudeEnhancementClient` escalation (`:1302-1332`) | **no** | — |
| Visual verifier | yes: `QwenVisualVerifierTransport` (`generation_pipeline_runtime.py:1337-1347`; `visual_composition.py:870-886`), R | yes: `claude-api` arm source (`generation_verifier_route.py:184-319`) | **no** (evaluation-only diagnostic arm, below) | closed pair `qwen`/`claude-api` |
| Audit (correction) | yes: `QwenAuditService` (`audit_service.py:247`), R | yes: `ClaudeAuditService` (`claude_audit.py:54`); audit escalation refused (`claude_settings.py:316-322`) | **no** (diagnostic only) | — |
| Count route / source counter | yes: `vlm` = the local verification VLM, sync `QwenClient` (`count_source_counter.py:286, 664-691`), R | yes: `ClaudeSourceCounter` (`:431-589`), ledgered | **no** | `sam` converts its concept with the local verifier (`config.py:10786`) |
| Route A (concept pick) | yes: `vlm-role` (`route_a_provider.py:271-388`), text only | yes: `claude-api` | **no** | closed vocabulary `PROVIDERS = (claude-api, vlm-role)` (`concept_selection_schema.py:61-63`) |
| Reference verification | yes: sync `QwenClient.request_inline_completion` on the configured `vlm_stage` (`generation_reference_verification.py:145-165`), multi-image | **no** | **no** | local only |
| Equivalence check (M3c rewrite check) | yes: `QwenMergedTransport.complete_text` (`merged_vlm_service.py:328`; used `merged_vlm_edit.py:277`) | **no**: `ClaudeMergedEscalation` has no `complete_text` (`claude_merged_escalation.py:46-154`) | **no** | local only |
| OCR VLM reader (separate service) | yes: raw `httpx` POST to `/v1/chat/completions` with a Bearer key, `model` = `vlm.model_alias`, runtime adapter (`ocr_vlm_reader.py:42-250`), **not** `QwenClient`; model-agnostic wire, reply model check not seen | **no** | **no** | a service with its own deployment and profile (`ocr_settings.py:175-204`) |
| Placement, candidate check, concept cards, diagnostic | placement/candidate check use the profile VLM (`vlm_arm.py:108-119`); concept cards are an offline Qwen builder | — | diagnostic: evaluation-only Gemini arm for planner/audit/verification (`config.py:5005-5115`) | not inventoried in depth |

### 3. Gemini: every existing client and what is missing

| Client | File | SDK | Does | Ledger role / key |
|---|---|---|---|---|
| Planner | `gemini_flash_lite_planner.py` (571 lines) | `google-genai==2.23.0` | text + one SOURCE image (`types.Part.from_bytes`, `:227-232`), provider JSON schema, `gemini-3.1-flash-lite` | `GeminiCallRole.PLANNER`; key via `editor.gemini.api_key_file` (`requirement_runtime.py:324-332`), loaded per call by `SecretLoader` (`:218`) |
| VLM diagnostic | `vlm_diagnostic.py` (1977 lines) | same | **multi-image + text** (`:1027-1031`), schema-projected output, retries counted, redacted errors | `DIAGNOSTIC`, own ledger and own `api_key_file`; `purpose: evaluation_only`, `data_boundary: third_party` are `Literal`s (`config.py:5047-5049`) |
| Editor | `gemini_editor.py` | same | image edit (`gemini-3.1-flash-lite-image`) | `IMAGE_EDIT` |
| Generator | `gemini_generator.py` | same | text-to-image | `GENERATION` |
| Reference evidence / smoke, probes | `gemini_reference_smoke.py`, `gemini_smoke.py`, `gemini_multimodal_protocol_probe.py`, `gemini_planner_protocol_probe.py`, `gemini_correction_route.py` | same | evaluation and route probes | `REFERENCE_EVIDENCE` |

Answer: **yes, a Gemini client can already serve VLM text and image calls** (the planner and the diagnostic prove image + text + structured output on the reviewed text model). **Missing for a production VLM provider:**

1. A neutral adapter: the planner provider is bound to `RequirementPlanningInvocation`; the diagnostic to Qwen stage prompts and evaluation-only. Neither accepts a rendered stage request (system, user, images, schema).
2. **Budget and ledger:** `GeminiCallLedger` counts logical calls per closed role (`PLANNER`, `DIAGNOSTIC`, ... `gemini_call_ledger.py:42-52, 136-142`); no USD column (0 mentions), no arm window, no per-job cap. Claude has USD guard, day/key/job caps and arm windows (82 mentions of USD in `claude_call_ledger.py`).
3. **Key handling:** the planner needs the `editor.gemini` block (`requirement_runtime.py:324-326` raises without it), so a VLM-only deployment has no key configuration of its own.
4. **Evidence label:** the verifier evidence sources are `qwen_live`/`claude_live` only (`visual_verifier.py:703`); lineage `gemini` exists in `_PROVIDER_LINEAGES`; planner attribution has `gemini_flash_lite`; there is no arm label, no Gemini row in `vlm_arm.py`.
5. **Reviewed-model table:** `gemini-3.1-flash-lite` is kind `TEXT` with `max_input_images=0` (`gemini_models.py:52-60`) although the planner and diagnostic send images to it; the field is not read anywhere else, so the table is inconsistent for VLM use.
6. **Dependency profile:** `google-genai` and `anthropic` are pinned in `requirements-editor.txt:12, 14` (the "cloud/editor" profile, `docs/dependencies-and-environments.md:99`), not in `requirements.txt`. A VLM or correction service that selects them needs that profile; neither is among the 21 served-evidence distributions, so adding them does not stale served evidence (`:75`).

### 4. Plan: one provider registry, then per-stage adoption

Registry vocabulary (closed, exact match, one module `vlm_providers.py`): **`claude-api`**, **`gemini-api`**, **`openai-compatible`**. Each entry supplies, for a stage's rendered request (system text, user text, images, response schema, call id, prompt revision): a descriptor (family, model id, runtime revision, `metered`, `production_eligible`), `admission_refusal(allow_cloud, job)`, a `session` (lease), `complete(...)` raising `PlannerProviderError` and filling `ReplyCapture`, and `attestation` (see R0). Stages keep their own parser, binder and evidence; only the call moves behind the registry. Route A's seam (`route_a_provider.SelectionProvider`) is the template; route A's `vlm-role` is the `openai-compatible` entry (alias or rename: Q4).

| Step | What | Why this order | Blocked on |
|---|---|---|---|
| **R0 (first, alone)** | Turn the deny-list into an allowlist: `verifier_may_attest`, `_unescalated_claude`, `VisualVerifier` provider tests and `_PROVIDER_LINEAGES` consult one closed registry table (provider id -> may attest, evidence source, lineage); `qwen`/`claude-api` behave byte-identically. No new family. | pre-mortem 1-2 must-fix; every later step widens the vocabulary | nothing |
| **R1** | `vlm_providers.py`: neutral request/failure types (reuse `PlannerProviderError`, `ReplyCapture`), registry, `claude-api` adapter (wraps `ClaudeEscalationController`, no behaviour change) and `openai-compatible` adapter (wraps the existing client lease). Route A moves onto it first; its records stay byte-identical. | smallest consumer, text only | Q4 (naming) |
| **R2** | Identity binding for `openai-compatible`: the role's model is whatever the admin configures; the reply `model` must equal the configured alias (exists) and the artifact/identity gate must stop being "one registered GGUF" for vLLM/SGLang (design in Q6a). | finding a: without it vLLM/SGLang remain refused | Q6a |
| **R3** | `gemini-api` adapter over `google-genai`: image + text + schema, own ledger role per stage, USD/call caps, key file independent of `editor.gemini`, evidence label, reviewed-model fix, `requirements` placement. | new paid family; needs its own budget semantics | Q6b, user's per-run go |
| **S1** | **F3 count route**: counter kinds gain the registry (`vlm_stage`/provider on the `vlm` counter; `claude` stays; `gemini` as a new kind only if Q6b allows); source counter never attests alone. | smallest blast radius; settles identity/hash (Q4) | Q2, Q4 |
| **S2** | Route A: add `gemini-api` through the registry. | text only, already behind the seam | Q6b |
| **S3** | **F1 merged call / planner / enhancer**: stage client from the registry; the Claude arm stays as is; any new arm per Q3. | high volume, images; arm windows are Claude-only | Q3, Q5 |
| **S4** | **F2 visual verifier**: registry source per `verification.provider_id`; attestation per R0 and Q2. | widens who may attest; last of the three | R0, Q2 |
| **S5** | Reference verification and equivalence check (local-only today): route through the registry; the equivalence check needs `complete_text` on cloud adapters. | low value until a second family is used for the merged call | Q3 |
| out | OCR VLM reader: stays `openai-compatible` only (own service, own profile); not in the registry unless Q6c says so. | independent-service rule (CLAUDE.md section 8) | Q6c |

Rules kept: the attestation allowlist (R0); in R0 the 412/429/439 overlays resolve to byte-identical settings (snapshot test of resolved settings JSON and `source_config_digest` before/after) and their manifests stay untouched; every committed profile keeps today's route. **Superseded by decision 456 for R1:** the rename (section 4b) changes ids, identities and the 412/429/439 overlays (after run 439 ends) and requalifies the count routes in the GPU/Vast round, which the user approved.

Design for finding g (proposal, not a decision): the legacy Claude switches stay and imply `claude-api` for their stage; the neutral block is **required** for any non-Claude provider on a stage and is refused beside the legacy Claude switch of the same stage (no fallback, no two arms), so the three overlay files need no edit.

### 4b. Requalification and compatibility list of the rename (R1; decision 456 Q4)

| Item | Why it changes | Handling |
|---|---|---|
| Every committed profile and example (`dev.yaml`, `linux-h200.yaml`, `configs/*.example.yaml`, overlays) | `verification.provider_id`, route-A `provider_id`, arm blocks carry the old ids | edited in R1; the three run-439 overlays (`claude-haiku-primary-arm`, `claude-haiku-primary-verifier`, route-A overlays) **only after run 439 ends** |
| Count route identities (`vlm_route_identity`, `claude_route_identity`, `_translator_identity`, `agreement`, `sam` concept translator) | the identity payload contains `provider_id` (`count_qualification.py:1572-1594, 1747-1783`) | `route_sha256` and stored qualification reports change: **vlm, claude, sam and agreement routes are requalified** (>= 60 images each) in the GPU/Vast round; until then a profile binding an old report is refused with a requalification code, never accepted |
| `source_counter_identity` digests, count-source reuse keys (`count_source_counter.py:131-159`) | same payload | earlier answers are not reused across the rename (re-asked) |
| `VerificationProvenance.verifier_provider_id`, `_PROVIDER_LINEAGES` (`verification_contracts.py:318-334`), `GenerationVerificationProvenance`, `evidence_source` | stored in job/evidence records | readers accept the old ids for **stored** records only (one alias table, read side); writers emit new ids |
| Route-A record (`PROVIDERS`, `EVIDENCE_CLASS*`, `vlm-role`) | closed vocabulary | record version bump; old version still parses |
| `vlm-arm.json` roles, `job.json["verifier"]`, preflight (`scripts/r3_e2e/preflight_check.py`), blind page/unblinder | carry provider strings | read old and new; write new |
| Planner provider kinds/ids (`PlannerProviderKind.QWEN`, `QWEN_PLANNER_PROVIDER_ID`, `claude`, `gemini_flash_lite`) | the PM's rename names `qwen`/`claude-api`/`gemini`; planner kinds are a separate vocabulary | **to confirm with the PM before R1**: in or out of the rename |

Tests R1 adds: old id in a new profile refused (parametrized over every field); old id in a stored record read; new writers never emit an old id; a stored report with an old identity is refused with the requalification code; Hypothesis over spellings; pinned snapshot tests updated in the same change (deliberately), nothing else moves.

### 5. Per-row detail (F1-F3 as registry adopters)

- **F1 merged call.** Today: `requirement_runtime._merged_claude_route` (`:738-764`), `claude_merged_primary.py:23-55`, `claude_settings.py:461-516`, labels `vlm_arm.py:29-34, 126-134`. Change: stage client from the registry; for a non-Claude provider the arm block is not used (no window, no manifest unless Q3 says); closed codes become neutral for non-Claude. Evidence labels: Q5. Tests: override, refusals (unknown/mis-cased provider, window or Claude field on non-Claude, both arms, role model != configured), no fallback either way, lifecycle/cancel, Hypothesis property on the vocabulary; pinned overlays byte-identical. Hash scope: run digest and `vlm-arm.json` gain a label only; no count report touched.
- **F2 visual verifier.** Today: `generation_verifier_route.py:184-319`, `generation_pipeline_runtime.py:1311-1347, 1572`, `config.py:8963, 10217-10320`, `visual_verifier.py:497, 603, 1022-1031`. Change: registry source; `verifier_may_attest` from the allowlist; provenance provider derived from the adapter's descriptor, never a free string; evidence source per family. Tests: R0's plus attestation cases per Q2. Hash scope: `VerificationProvenance`/`job.json["verifier"]` additive; a count report measured with `qwen` never admits another provider/role (finding d).
- **F3 count route.** Today: `count_source_counter.py:286-589, 694-727`, `count_qualification.py:1545-1569, 1711-`, `config.py:10745-10822`. Change: `vlm` counter names its stage/provider; reader identity gains role/connection only when non-default (existing payload byte-identical); `counter_refused`/`counter_failed`/`counter_reply_invalid` unchanged; ledger rows only for metered providers. Hash scope: stored `vlm` and `claude` reports stay valid; a new provider is a new identity and needs its own 308b gate (>= 60 images, <= 1 false attestation) before it may attest.
- **Docs (once, at acceptance):** `docs/note/R3-haiku-primary-arm.md`, a new note + `docs/note/README.md` index, `docs/dependencies-and-environments.md` (cloud SDKs for VLM profiles), `configs/README.md`, new overlay examples, `implementation-notes.md`; `tasks/EDITOR_VLM_RULES.md` and CLAUDE.md/AGENTS.md section 10 (the "only cloud VLM paths" sentence; both files byte-identical) because decision 454 widens it to Gemini.

### 6. Attestation today (unchanged from revision 1)

| Case | Today (decisions 309, 316, 317; code) | Evidence |
|---|---|---|
| Local `qwen` verifier, non-COUNT rows | its report decides, subject to `independence_scope` (`trust_all` in committed profiles) | `verification_contracts.py:344-368, 533-545` |
| Local verifier, COUNT rows | `qualified_route`: passes only through the configured route's bound qualification report; the verifier's own status never passes it | `generation_acceptance.py:210-298` |
| Claude arm verifier | never attests a COUNT row (`verifier_may_attest=False`) | `generation_acceptance.py:200-207, 233-237, 249`; decision 309(3) |
| Local `vlm` count route | may attest alone if `use: attest` and a bound report passed the 60-image / <= 1-false-attestation gate | `count_qualification.py:1859-1964`, `config.py:7226-7265` |
| `claude` count route | same mechanism, labelled and ledgered; never attests unless separately qualified (309(3)) | decisions 309(3), 316(3) |
| Source counter (method B) | never attests alone: route and source counter must read the same SOURCE count | `config.py:7097-7114`, decision 317(3) |
| `agreement` route | two distinct counters must both read the total | `config.py:7166-7178` |

### 7. Conflict check with R3-D453 (read-only; worktree `r3-routea-context`, uncommitted)

R3-D453 modifies: `claude_settings.py` (+5/-2, comment at `:159-163` only), `editor_service.py` (+5), `generation_entry.py` (+11), `image_generation.py` (+10); tests `test_pcr2_measure.py` (+176), `test_source_scope_freeze.py`, `test_flux2_generation_a2.py`; configs/docs `route-a-measurement.example.yaml`, `r3-pcr2-measure.example.yaml`, `configs/README.md`, `docs/generation-pipeline.md`, `docs/note/R3-route-a.md`, `scripts/r3_e2e/README.md`; new `tasks/R3_D453_TASK.md`, `tests/unit/test_generation_entry_scope.py`.

| My planned file | D453 touches it | Risk |
|---|---|---|
| `claude_settings.py` (registry table, arm role pairing) | yes, comment lines only | textual, trivial; rebase after D453 |
| `configs/README.md`, `docs/note/R3-route-a.md`, `scripts/r3_e2e/README.md` | yes | doc conflicts: write docs at acceptance, after D453 lands |
| `tests/unit/test_pcr2_measure.py` | yes (large) | I will not edit it (`RUN_439_BLOCK` stays); no conflict |
| `route-a-measurement.example.yaml` | yes | I will not edit it |
| `image_generation.py`, `editor_service.py`, `generation_entry.py` | yes | none of my steps touches them (verified by the files I read: no VLM stage lives there) |
| `config.py`, `generation_pipeline_runtime.py`, `visual_verifier.py`, `generation_acceptance.py`, `count_*`, `merged_vlm_*`, `route_a_provider.py` | no | no overlap |

Conclusion: file overlap is only `claude_settings.py` (comments) and four documents; no code overlap. Not checked: D453's later edits (the worktree is live).

### 8. Questions: **all answered** (decisions 454, 456; section 0). The text below is kept for the record. Remaining PM confirmations: (i) is the planner-kind vocabulary inside the rename; (ii) does Q2 = A lift the Claude arm's `verifier_may_attest=False`.

2. **What may a non-Qwen verifier or counter attest (local OpenAI-compatible, Gemini, Claude)?** (A) Same as today's local `qwen`: non-COUNT rows by `independence_scope` trust; COUNT only through a bound qualification report that names provider, model and role and passed the 60-image / <= 1-false-attestation gate; a source counter never alone. (B) Fail closed like the Claude arm: the new provider never attests (`verifier_may_attest=False`) until a user-judged agreement run reaches >= 85% (R-261), then (A). (C) Never COUNT; a counter attests only inside `agreement`. Example: a larger vLLM-served VLM verifies "three red mugs": A lets its report pass the non-count rows at once and the count after its own report; B holds the whole verdict `completed_unverified` until the agreement run. *Recommendation: B.*
3. **What is F1 (merged call) for?** (A) No arm adapter: only neutral labels; any family serves the merged call through the registry's stage client. (B) The row as written: a labelled arm for non-Claude providers with its own pinned job list, no fallback, no repair through the local path, neutral failure codes. (C) Defer until a second family is used for the merged call. If B: does it need a pre-registered job list and a per-run call cap as the Haiku arm has? *Recommendation: C, then A.*
4. **Vocabulary, naming and requalification.** (A) Keep `qwen`/`claude-api` and kinds `vlm`/`claude`; the registry adds `gemini-api` and `openai-compatible` (route A's `vlm-role` stays an alias of `openai-compatible`); the 412/429/439 overlays are not edited; existing reports stay valid. (B) The row as written: a new `count_verification.provider_id`, duplicating `route`. (C) Rename everything to the three registry ids: every committed profile, overlay, stored qualification report, `route_sha256` and run digest changes, and the count routes are requalified (>= 60 images each). Is any requalification, or an edit of the three pinned overlay files, acceptable? *Recommendation: A.*
5. **Evidence label of a non-Claude arm result.** (A) Always `experimental_local_*` / a per-family experimental label, never R-261 Qwen 2B evidence, even when the model is Qwen 2B (as route A decided). (B) When the model is the 8 GB default Qwen 2B it is ordinary default-route evidence and counts for R-261. *Recommendation: A.*
6. **Scope of the two newly in-scope families (decision 454).** (a) *Local identity.* Today only the registered Qwen3.5-2B GGUF is served and vLLM/SGLang are refused. For any OpenAI-compatible model: (A) the admin declares model id, runtime and a pinned expectation (repository/revision or a digest) per model in the profile and the reply `model` must equal the alias, no central registry; (B) every model needs a registry entry first (a separate artifact task per model); (C) alias equality only. (b) *Gemini as a production VLM provider.* Today it is an evaluation-only diagnostic plus a planner fallback. Which stages may call Gemini; which cap unit (calls, USD, both) and where the per-day/per-job caps live; may a Gemini result attest (Q2); is the third-party data boundary accepted for source/candidate images in production? (c) *OCR.* Keep the OCR VLM reader `openai-compatible`-only (own service) or add Claude/Gemini? *Recommendation: (a) A, (b) split into its own task after R0-R2 with calls+USD caps and no attestation, (c) keep OCR openai-compatible-only.*

### 9. Pre-mortem (decision 130)

Fail-closed allowlist invariant: **a verifier or counter attests only if its exact (provider id, model, role/connection) triple is in an explicit allowlist AND a bound qualification report names that triple; everything else is unverifiable.**

| # | Class | Concrete failure to test |
|---|---|---|
| 1 | Deny-list fails open | A new provider id reaches `provider_id != "claude-api"` (`generation_pipeline_runtime.py:1572`) or `_unescalated_claude`: it attests by default. |
| 2 | Identity/lineage | `openai-compatible` or `gemini-api` mapped onto lineage `qwen`/`claude` mislabels the model and its independence relation; unmapped raises mid-run. Provenance derives from the adapter descriptor. |
| 3 | Reply identity | `ProviderReply.identity_verified` is `owned.model_identity is not None` (`route_a_provider.py:388`), i.e. any identity; the reply `model` must equal the configured one. |
| 4 | Authorization / data boundary | An external role endpoint or Gemini sends source/candidate images to a third party: `allow_cloud`, HTTPS + service-key rules (CLAUDE.md section 8), per-run go; "local" is never assumed from the family name. |
| 5 | Ledger/window bleed | A non-Claude provider books into the 412/429/439/451 ledger, or Gemini calls bypass `GeminiCallLedger`; a `claude_haiku` attribution accepted for another provider's row (`vlm_arm.py:37, 159-167`); blind page or unblinder pools arms. |
| 6 | Silent fallback | One family fails and another answers (local to cloud, Gemini to Claude), or the reverse. No fallback in any direction except the labelled decision-236 escalation. |
| 7 | Spelling/Unicode | `Claude-API`, `claude_api`, `gemini`, `openai_compatible`, trailing space, homoglyphs: exact-match closed set + Hypothesis property over the vocabulary. |
| 8 | Concurrency/lifecycle | One managed VLM server leased by several stages (`verification_client_context` starts/stops a pool per count call); Gemini/Claude clients not closed on cancel; `_CLIENT` contextvar crossing jobs; sync `count()` calling async clients inside a running loop (`_run_coroutine`). |
| 9 | Missing registration | A non-Claude arm "needs no manifest": unregistered jobs run unchecked (Q3). |
| 10 | Report binding | `reader_admits` ignores role/connection: a `qwen` + `verification` report admits another provider/role with the same model id. |
| 11 | Counts / negation | A small or new model's count of "no X"/"3 X": false attestation; 308b gate on the new identity; `reusable` must not reuse across identities. |
| 12 | Secrets / failure text | `claude_*` codes on a non-Claude provider; credential-shaped text in a reply (`ReplyCapture`, `credential_shaped`); a Gemini key leaking in provider errors (`vlm_diagnostic.py:991-1003` redacts; the neutral adapter must too); key read outside project Python. |
| 13 | Ignored setting | A window/ceiling/manifest/repair/cap field accepted and ignored on a provider that does not use it; an absent provider silently defaulting. |
| 14 | Budget semantics | Gemini cap counts calls, Claude counts USD+calls: a profile with both sums the wrong unit; retries counted differently (`transport_retries` vs `sdk_max_retries`); a USD-less ledger approving unbounded spend. |
| 15 | Platform | Manifest/profile paths, digests and ledger paths with CRLF/Windows separators; overlay snapshot digests differ by OS. |
| 16 | Dependencies | `google-genai`/`anthropic` missing from the service's dependency profile: import error at first call instead of a setup refusal. |

### 10. Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which stage uses which family and client? | files and lines in sections 2-3 (worktree @ `f10494ca`) | raw | as tabled | source-verified |
| Is the local client OpenAI-compatible and model-agnostic? | `qwen_client.py:231, 1393-1413, 1513`, `vlm_runtime.py:28-40, 360`, `vlm_selection.py:66-185`, `config.py:10224-10282`, `requirements.txt:18` | raw | wire yes, identity registry-bound (finding a) | source-verified |
| Can the existing Gemini code do VLM calls? | `gemini_flash_lite_planner.py:227-232`, `vlm_diagnostic.py:1027-1031`, `config.py:5005-5115`, `gemini_call_ledger.py:42-52`, `gemini_models.py:44-60`, `requirements-editor.txt:12` | raw | yes at request level; gaps listed in section 3 | source-verified |
| What did decisions 309/316/412/423/439 grant? | `tasks/archive/DECISIONS_INDEX-291-310.md:23`, `-311-330.md:12`, `DECISIONS_INDEX.md:70, 77, 87`, `docs/note/R3-haiku-primary-arm.md` | raw | 60-image gate; Claude never attests alone; windows 412 (60), 439 (300) | documented |
| R3-D453 overlap | `git diff --stat` and `-U0` in `.tmp/worktrees/r3-routea-context`; `tasks/R3_D453_TASK.md` (read lines 1-40) | raw (head only) | section 7 | source-verified, partial |
| Decisions 450 and 454 | the briefs only | summary | no row in this branch's index | assumption (quoted) |
| google-genai 2.23.0 and anthropic 1.12.1 request surface for a neutral adapter; vLLM 0.30.0 and SGLang 0.5.20 chat/schema behaviour | not read for this plan (existing notes: `docs/note/N070-claude-provider-implementation.md`, N030 runtime pins) | n/a | needed before R2/R3 code | not_run |
| Not yet read | `route_a_reply_capture.py`, `visual_verifier.py:760-1130`, `claude_visual_transport.py`, `hidden_arm_identity.py`, `scripts/r3_e2e/preflight_check.py` verifier block, `observation_prompt`, `ocr_contracts.py`, the stage tests | n/a | n/a | not_run |

Recall: `recall.py build`/`search "provider-neutral vlm verifier count attest local"` returned no hits (revision 1).

### 11. Configuration impact (completed per step when the questions are answered; no runtime edit before)

| Value | Schema and profile source | Step |
|---|---|---|
| `provider_id` per stage over `claude-api|gemini-api|openai-compatible` (required for non-Claude, refused beside the legacy Claude switch of the same stage) | neutral stage block; every committed profile names today's route | R1, S1-S5 |
| attestation allowlist (provider -> may attest, evidence source, lineage) | source table, `safety-bound`; each profile also names its triple; Q2 decides list vs profile | R0 |
| openai-compatible: model id, runtime, pinned expectation, alias, endpoint, credential file, device/GPU/slots | existing `vision`/`vlm.connections` blocks; identity rule per Q6a | R2 |
| Gemini: model (approved + reviewed), key file, caps (calls, USD, retries, per-job), timeout, max image bytes, thinking level, ledger path, third-party boundary flag | new block modelled on `VlmDiagnosticSettings` (`config.py:5038-5115`), no source ceiling beyond storage bound | R3 |
| Claude: unchanged (`claude.*`, arm windows) | `claude_settings.py` | — |
| retained literals | `claude-api`/`gemini-api`/`openai-compatible`/`qwen`: `protocol-bound`; ledger call-id prefixes: `protocol-bound`; `observation_first_v1`: `protocol-bound`; reviewed Gemini model table: `artifact-bound` | all |

Configuration audit rows (validated path, validation, example, non-default override test, refusal test, literal class) are filled at completion.

### 12. Finish line (checkable, after approval)

1. Q2-Q6 answered by the user and recorded in `tasks/STATUS.md` by the PM.
2. **R0 merged first**: a test per pre-mortem item 1-2 and a Hypothesis property over provider ids and the allowlist; `git diff` of behaviour for `qwen` and `claude-api` is empty (snapshot of verifier provenance and gate).
3. Per later step: override and refusal tests pass through the slot limiter (`pytest -n 2` at most); `ruff format --check`, `ruff check`, `mypy` clean once.
4. Pinned runs: resolved settings of the 412, 429, 439 overlays byte-identical to `f10494ca` (committed snapshot test); `git diff f10494ca -- configs/evaluation/haiku-arm-jobs-20261017.json configs/evaluation/haiku-arm-jobs-439-20261021.json configs/overlays/claude-haiku-primary-arm.example.yaml configs/overlays/claude-haiku-primary-verifier.example.yaml` is empty (unless Q4 allows an edit).
5. R0: no stored count qualification report changes `route_sha256` (test loading each stored report's profile). R1 (decision 456): the rename changes them on purpose; each stored report is refused with the requalification code (section 4b) and the routes are requalified in the GPU/Vast round, not here.
6. Every changed configuration value has a row, an override test and a refusal test (config-audit); every retained literal classified.
7. Docs updated once at acceptance (section 5); CLAUDE.md and AGENTS.md identical.
8. No model call, key read, GPU or paid step ran (all `not_run`); any agreement run or Gemini/Claude live check is a later PM task with the user's per-run go.

### 13. R0 (implemented; the only code of this task so far)

See `## Steps`. Scope: the attestation allowlist and its siblings, current ids, no rename.

## Steps

R0 (progress note at ~300K context; decision 456 answers already folded in above):

1. New `src/image_correction/verifier_attestation.py`: closed table `VERIFIER_PROVIDER_RULES` (`qwen`: may_attest, local, `qwen_live`; `claude-api`: no attest, cloud, `claude_live`), `verifier_provider_rule` (exact `str` match only), `require_verifier_provider`, `verifier_may_attest` (unknown/non-str/None = no). Literal class: `safety-bound` (decision 309(3)); moving "which known provider attests" into a profile field is R1.
2. Deny-lists swept and converted: `generation_pipeline_runtime.py` (verifier dispatch: unknown provider -> `StageFailureError("verifier_provider_unsupported")`; `verifier_may_attest` from the table), `openai_images_correction_route.py` (cloud check; unknown refused), `generation_acceptance.py` (`_count_row_attested` also requires the report's own provider to attest; both binding sites refuse an unnamed provider), `visual_verifier.py` (3x `evidence_source` ternaries -> `_evidence_source()`; `verify_live` refuses an unnamed provider). Still to do: `config.py` `validate_verification_selection` (explicit refusal instead of falling into the Claude branch), then tests (`tests/unit/test_verifier_attestation.py`), ruff/mypy, focused run, 3-6 mutants.
2b. Done: `config.py` `validate_verification_selection` refuses a provider that is neither `qwen` nor `claude-api` (was: fell into the Claude branch). Tests `tests/unit/test_verifier_attestation.py` (72 tests: table pins, 20 unnamed spellings incl. homoglyphs, 8 non-text values, a `str` subclass, Hypothesis over text/None/int/bytes, production gate and `build_production_stages` with a drifted provider, `_count_row_attested` and `judge_candidate` with a matching route but a non-attesting/unnamed provider, `VisualVerifier._evidence_source`). Checks (each once, through `test_slot.py`, `-n 2`): new file 72 passed; 15 related files 1634 passed; final re-run of 4 files 312 passed; `ruff format --check` 7 files formatted; `ruff check` clean after one import-order and test-literal fix pass (two runs, the first found 10 findings); `mypy --follow-imports=silent` on the 7 files: no issues (a first run without that flag reported only pre-existing errors in `test_generation_verifier_select.py` plus my test's own, which I fixed). Mutants on a scratch copy, 6/6 killed: M1 claude-api may attest, M2 unknown may attest, M3 deny-list restored in the gate, M4 guard removed from `_count_row_attested`, M5 unnamed provider composes the local verifier, M6 unnamed report bound at `judge_candidate`. Scratch deleted. `not_run`: the full suite (CI is canonical), `test_claude_arm_*`, `test_pcr2_measure.py` (no changed line is read by them; pinned overlay files untouched).
3. Named siblings NOT changed (non-attesting, reasons): `planner_attribution.attempt_scope` (`claude` else `local`: a Gemini planner attempt is labelled local today; it only picks a failure-reason class, changing it moves reason codes and needs its own test set; goes to R1 with the rename), route-A `if/elif` on `PROVIDER_CLAUDE` (guarded by `provider_id not in PROVIDERS` at `config.py:8093`), `b3_cluster_smoke.py:1138` (deadline arithmetic).

## Handoff

- **Current status:** Step 0 revision 2 written; no code. **Already done:** stage and client inventory, Gemini inventory, registry plan, D453 overlap check (code: none; `claude_settings.py` comments and four docs only). **Next agent must do:** get Q2-Q6 answered (the PM relays), then R0. **Must not be repeated:** re-reading the cited ranges; any live or paid run.
