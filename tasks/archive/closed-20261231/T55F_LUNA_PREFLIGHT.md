> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T55f mixed-arm settings and offline preflight | Dec 30 ICT

R-242, R-261, R-267. Owner Codex PM. Skills config-audit and gpu-live-run. No runtime code edits. Decisions 1125, 1151, 1162, 1175 and 1184. Scope is one synthetic X01. Existing Haiku roles and window #3 except the reviewed second reader and audit go to GPT-6 Luna. Retain both Haiku verifiers. No automatic fallback. No callbacks to the caption session.
## Step 0
Risk is an unregistered parent, changed verifier, wrong reference order or grant, a repeated send or stale evidence. Only the original X01 pair, second reader on both legs and audit with generated SOURCE then the single labelled synthetic reference can qualify. Compare delivered prompts and source hashes to Haiku before attributing a difference. If settings cannot preserve this, stop the arm before spending. No architecture change. Check config, manifest, exact diff, dry driver, named bindings, budget, review and live approval. A configuration refusal is a pipeline result, not a provider response.
### Research required before code
Can the provider accept this image pair and role type? Can the two legs have a grant and still keep the named verifiers? How does the private kit enforce the existing budget?
### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Model | [OpenAI](https://developers.openai.com/api/docs/models/gpt-6-luna) Dec 30 | model card | Image input, Responses, low reasoning. 1,050,000 context and 128,000 output. Prices match example overlay. | documented |
| Image payload | [Vision guide](https://developers.openai.com/api/docs/guides/images-vision) Dec 30 | guide | 512 MB and 1,500 pictures. Use materially smaller PNG limits. | documented |
| Grants | 8b2a6f59 openai_vlm_settings.py:349-390,704-747, audit_provider_clients.py:864-925, config.py:15003-15124 | raw | Parent needs a role. Reader limit covers both legs. Model text reader incompatible with retained Haiku reader window. Use reviewed second reader. | source-verified |
| Ordered image receipt | 8b2a6f59 openai_vlm_provider.py:335, user_supplied_references.py:105, X01/edit/summary.json | raw | Use project transfer_receipt at index 1 and exact PNG, runtime source at index 0. | source-verified |
| Adapter | [OAIPLAN-1227](../docs/note/OAIPLAN-1227.md) and project example | raw | Existing SDK 3.13.0 and Responses binding. No new external API. | source-verified |

### Configuration impact
Private fullon-luna1175.local.yaml from fullon-edit.local.yaml, luna1175-jobs.local.json and separate ignored ledger under runs. RuntimeSettings, RequirementPlannerSettings, OpenAIVlmSettings and JobGrant. Validate effective bindings and providers, vision sizes, endpoint, request, price and timeout, no retry, maximum five Luna attempts within 500 overall, no other job. No new profile key, deployment, local GPU topology, precision, concurrency, inference, geometry, service lifecycle or Haiku limit change. Original input media unchanged. The original fullon approval stays untouched. Audit below follows after checks.

### Configuration audit

PM ran `.venv/Scripts/python.exe -B .tmp/pm-scripts/luna1175-prep.py --write` then `.venv/Scripts/python.exe -B .tmp/pm-scripts/luna1175-check.py`. Profile hash 74f02baa… and manifest f358b11e… . Ten changed paths versus the baseline, 19 invalid settings refused. A text role and a picture role need separate named bindings for the same model. The first proposed mixed binding was refused by vlm_backends.py:639. The first audit script could not render integer path keys. Corrected the audit script and verified the whole delta. No product changes.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Model, authority and reader | vlm_backends, vlm_role_backends, requirement_planner, claude.roles.audit, verification.attesting_providers | RuntimeSettings with named verifier unchanged | private mixed profile | test_overrides swaps aliases, re-enables Claude audit and checks provider mismatch | configurable |
| Endpoint, deadline and response sizes | openai_vlm.base_url, timeout_seconds, max_request_bytes, max_response_bytes | HTTPS, credential required, positive limits | same | test_overrides refuses HTTP, zero and undersized bounds | configurable |
| Roles and costs | openai_vlm.window, max_retries, ledger.path | Linked legs 2 reader + 3 audit, 0 retries, one earlier attempt per read-only count | same | test_overrides refuses insufficient caps, retries, outside ledger and zero spend | configurable |
| Transfer | openai_vlm.capability.vision, job_manifest_path, job_manifest_sha256 | Runtime SOURCE then exact synthetic PNG receipt, no text role images | private grant | test_grant checks ordered slots, altered index and reversed receipts. test_overrides refuses zero images and invalid digest | artifact-bound |
| Service topology, timing and lifetime | fullon-edit inherited | No change to production or local GPU settings | baseline | Exact ten-path delta and named verifier equality | test-only |

The PM set a local USD 1 ceiling in addition to the five-attempt limit. The worst case for one reservation is USD 0.242788, so unusually expensive responses may end the experiment early. No top-up. Fresh outputs only. This comparison changes the second reader and audit together. It cannot isolate model effects unless stage inputs are identical.

## Handoff

Dec 30, 05:58 ICT. To isolate startup recovery from prior jobs, the PM moved only the generation and correction database and artifact paths into a dedicated local store. These four configurable path overrides matched the approved delta (2,808 keys, zero unexplained differences). The previous ten role changes still match. No spend ledger moved. Fresh dry run passed with the same evidence, and 19 refusals passed. Total earlier Luna use now 6/500. Aggregate budgets need a final check immediately before launch.

- **Current status** — Mixed X01 ran. Generation met by eye, edit missed, neither passed automatically. Offline profile passes. QA1 found stale witness, unsuitable corrected source and partial-call accounting faults. All three fixed, 38 focused tests passed and QA2 accepted the delta. PM dry at 03:31 ICT reported evidence binds, free ports, Haiku 60 plus reserve 28 within 267 and DRY OK. Decision-scoped profile 2808/2808 keys matched. Doctor and editor-bootstrap exited 0. The single live attempt is recorded below.
- **What was already done** — Checked the active settings and grant. Private launcher unit checks passed with 40 dummy tests.
- **What the next agent must do** — Keep the one-shot evidence and follow the separate admission diagnosis.
- **What must not be repeated** — Never replace the baseline, historical ledger, prior evidence or an attempted mixed job.

## Live result, Dec 30 06:41–06:47 ICT

The PM launched `.tmp/lunakit1230/kit.py --live` with the approved profile digest above and X01 via `.tmp/pm-state/1011-resume/step.ps1`. Dry and approval passed with a 28-call Haiku reserve and a five-attempt Luna ceiling. No retry. The project ports were initially free. The RTX 5070 Laptop GPU started and ended at 0 MiB. Embedding, knowledge, editor, SAM and correction reported ready in 65.64, 34.14, 16.92, 9.81 and 10.30 seconds respectively, then all five stopped and released their ports. Kit peak 5,303 MiB, outer sampler 5,087 MiB, peak tree RSS 3,908,136,960 bytes and minimum free RAM 15,629 MiB. The outer command exited 0 after 361.3 seconds. The edit did not meet the request.

The original photo in `runs/fluxref1019/1035/fixtures/pho.png` was inspected before the run. Its 512×512 (1:1) transfer plan retained SHA-256 `93156b688893ed8dcedadd92086ad3cfc4f8f991c5dab686d31c3e298a1f8fde`. The source at `runs/fluxref1019/luna1175/X01/generation/deliverable.png` was generated within this job. The source and returned edit measured 1024×1024 (1:1), identical by SHA-256. No image was dispatched to a Luna audit or FLUX edit. [Observations and cause](../docs/note/R3-r18-observations.md#mixed-x01-1175). No live attempt remains for this case in this arm.
