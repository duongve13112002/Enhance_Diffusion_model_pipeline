> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUDIT-GEN (read-only audit of the generation pipeline)

Agent `opus-audit-gen` (Claude Opus 5.5, effort high). Worktree `r3-audit-gen`, detached at `4965b2a3`. Checked against the code and the committed profiles, not STATUS or REQUIREMENTS "met" marks. Decaudit D1-D8 are not re-reported.

## Findings

| ID | Sev | Where | Rule (quote / decision) | Observed vs expected | User-facing example | Evidence | Minimal fix |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/generation_keyword_gate.py:624` (`_PRIVATIVE_SUFFIXES`, `_NEGATION_STEMS` `:127-140`, removal verbs `:118-120`), via `generation_keywords.py:330-333` and `generation_retrieval.py:148-152` | CLAUDE.md s10: "Do not build the core around ... exact keyword matching"; quality target (185/191): reach leading-product quality and minimize false passes. | Observed: any token ending in `less`/`free`, or starting with `remov`/`except`/`lack`/..., or `drop`/`skip`, is treated as a negation. The entity is excluded as `negation_scope_unproven`, which caps the job, and a capped job can never end `completed`. This holds even when the trusted VLM ledger says the entity is affirmative. Expected: the trusted ledger owns the negation sense, and a plain product word does not veto the job. The over-refusal was judged "Acceptable" by an agent (`R3_VOCAB_WIDEN_TASK.md:114`), not by the user. | With retrieval `auto`, "a stainless steel kettle", "wireless headphones", "a sleeveless dress", "gluten-free cake", "removable lid", "timeless clock" and "drop earrings" never reach a verified pass. | reproduced: probe of `denial_refusal` returned `negation_cue` for all 7 phrases; "red apple" and "Henry VIII statue" returned `None`. The cap-to-terminal path is reasoned (the `_terminal_for_verdict` caps-empty check). | Lift a suffix or stem cue when the token sits inside an affirmative ENTITY/ATTRIBUTE span of the trusted ledger with no NEGATIVE overlap. Alternatively, keep the cue as a cross-check that sends the job to verification instead of excluding it. Add tracked cases for these phrases. |
| F2 | P3 | `config.py:5739` (`keyword_scripts: Literal["latin","han"]`), `generation_keyword_gate.py:705-724` | s10 semantics; R-240/242: the number-word sense comes from the trusted ledger "every language". | A keyword in any other script (Cyrillic, kana, Hangul, Thai, Arabic, Devanagari) is `script_unsupported`, which leads to `query_unsupported` and a cap, so retrieval prompts in those languages never pass. Fail-closed and documented as a capability limit, but not a user decision. Both profiles set `[latin]` only, so Han is off too. | With retrieval `auto`, the Japanese prompt "赤いりんご" (kana mixed with Han) or the Russian "красное яблоко" is capped `query_unsupported`. | reasoned (code path) | Ask the user (Q2). If wanted: add per-script cue lists, or let the trusted ledger's negative scope replace the closed lists. |
| F3 | P3 | `generation_run.py:118-121`, `scripts/r3_e2e/run_generation_e2e.py:7-9,987` | R-165 / 202f: generate-then-correct is one request. | The service path supports it (`generation_entry._corrector`), but the one-shot run and the R3-E2E driver refuse `correction.mode: after_generation`. The 8 GB e2e therefore cannot measure generate-then-correct. It refuses loudly and never runs generation alone silently. | A user evaluating "generate, then fix" with the e2e driver gets `correction_not_wired`. | reasoned | Add an HTTP-driven e2e mode, or mount an in-process correction dispatcher in the driver. Until then, record R-165 e2e as `not_run`. |
| F4 | P3 | `tasks/REQUIREMENTS.md:17` (parity matrix "Served endpoints") | R-002/R-003 (188a, 200b, 202g): FLUX.2 has the same endpoints and capabilities as Qwen-Image-2.1. | The row says FLUX is "Images Edit only", but the FLUX listener implements `/v1/images/generations` (`editor_service.py:1923`, `Flux2ImageBackend.validate_generation`), reference generation and global edit. Every one is `mode: disabled` / `enabled: false` pending qualification (`configs/dev.yaml:611-639`), exactly as for Qwen (`dev.yaml:1796-1797`). Code parity holds. The document misstates it, and live parity is unqualified for both models. | Someone reading the matrix would conclude FLUX lacks text-to-image. | reasoned | Fix the row to "Images Edit + Images Generations (code); both unqualified". |
| F5 | P3 | `config.py:6617-6626`, `configs/linux-h200.yaml:1158-1384` | s5: "never silently fall back when a field is absent"; material defaults live in config. | `generation_pipeline.correction` is the only section that may be absent, and absent means off. The H200 profile omits it. This is the conservative choice and is commented, but it is the one undeclared material choice in the block. | H200 operators cannot see in the profile that generate-then-correct is off. | reasoned | Declare `correction: {mode: "off", ...}` in `linux-h200.yaml`, or require the block. |

No P0 or P1 found. Section 8 heavy-slot serialization (candidate C1) is not a finding (see coverage row 6).

## Coverage

| # | Row (source) | Result | Evidence |
|---|---|---|---|
| 1 | Model per machine (202e, 280; R-001) | clean, with notes | dev default `flux2-klein` (`dev.yaml:1646`); H200 default `qwen-image-2.1` via SGLang (`linux-h200.yaml:1161,1204`; decision 271). Decision 280 will touch the dev Qwen generator slot (`dev.yaml:1775-1847`), which stays enabled and selectable per request (224), and the dev Qwen listeners. |
| 2 | No silent substitution or fallback (s10, 224) | clean | `select_generator`: `generator_unknown` 400, `generator_disabled` 503, no chain (`generation_registry.py:392`); `reference_generation_unavailable` fails (`generation_pipeline_runtime.py:733`). |
| 3 | No cloud fallback; Gemini gating, budget and ledger (227b, 245, 257; 236) | clean | Gemini needs both `policy.allow_cloud` and request `allow_cloud` (`gemini_generator.py:201,252`; `generation_pipeline.py:1323`; runtime `:756`). Durable ledger with a record before dispatch (`runtime:768-784`). `cloud_references` forbidden by default. The Claude escalation runs only with `allow_cloud`, a trusted ledger and the decision-236 controller (`generation_acceptance.py:1500`; `generation_verification_escalation.py:238-259`). |
| 4 | Fail-closed, no false pass (191) | clean (F1 and F2 are over-refusals, not false passes) | `_terminal_for_verdict` is the single writer of `completed` and checks the binding and empty caps. Untrusted ledger, retrieval unavailable, enhancement overrun, `n_incomplete` and verification overrun all cap or end unverified. A failed or blocked escalation is never a pass (`generation_acceptance.py:1345-1412`). |
| 5 | Configurability, no hidden material defaults, literals (s5) | clean except F5 | Every section is required (`require_explicit_profile`). `PRODUCT_N_SANITY_BOUND = 64` and `_MAX_CANDIDATES = 64` are protocol bounds above every profile's `n.max`. The cue lists are classed safety-bound (but see F1). |
| 6 | Concurrency and batching (s8; 247; 281) | clean, superseded | A job holds one heavy slot across its calls, and dev/8 GB use `max_concurrent_heavy_stages: 1` (decision 247 supersedes s8 there; H200 uses 4). Concurrent admission plus a queue returns 429 when full. The listener micro-batches compatible requests (`editor_process.py:_validate_batch`, `batch_window_milliseconds`). Native n-batching per call (`max_n`), with the rest as sequential calls (`plan_generation_calls`). Decision 281 ("never refused") will touch D1 and possibly the Gemini `n > max_calls_per_job` refusal (`runtime plan_calls`). |
| 7 | Lifecycle and unload (s8) | clean | Stages connect per call. `release` drops the job's cloud material and closes the enhancer lease after each job (`runtime:908-917`); `aclose` closes clients (`:919-924`). The managed listener owns `unload_when_idle` (`dev.yaml:572-574`). The one-shot run and the driver close the service on every path. |
| 8 | Storage under the root (s6) | clean | Store at `./data/generation`, artifacts under `./runs/generation`. Prompt files are resolved within approved directories, with exclusive-create outputs (`generation_run.py:60-89`). Correction output must sit below `runs` (`config.py:6582-6599`). |
| 9 | Secrets (s6) | clean | Key files must be direct `.secrets` children and are loaded through `project_service_secret_loader`. API errors log the type only. `.secrets/` was not opened in this audit. |
| 10 | Evidence binding (203a, 211, 245) | clean | Bundle, ledger, prompt, reference and candidate hashes are checked at the terminal gate. The correction pass is bound by source, ledger, bundle and result digest. Generation qualification evidence is checked by hash (`config.py:8240-8260`). |
| 11 | Enhancement per 186, modes 212/227a, deadline and telemetry 250b/254 | clean | `candidate = enhanced if enhanced is not None else submission.prompt`. An enhanced prompt in the wrong mode is refused (`enhanced_prompt_refused_mode_*`). An overrun uses `fallback_prompt`, keeps the references and caps `enhancement_timeout`. Telemetry records lease wait, VLM load, rewrite and ledger call seconds and the timer fired (`prompt_enhancement.py:1112-1131`). 300 s + 30 s margin in both profiles. |
| 12 | Retrieval: principal, keywords, overflow, unavailable (279; R-225/227/229) | clean except F1, F2 | `GENERATION_PRINCIPAL_ID` client. Keywords come from the original ledger by default. Unavailable means text-only plus `retrieval_unavailable`; no match means text-only and uncapped. Thresholds are owned by the knowledge service and bound by digest. Both profiles use `retrieval.mode: off` with `knowledge: null`; decision 279 (key plus index) activates F1 and F2. |
| 13 | Semantics: no exact-keyword or English-only core (s10; 234, 242) | finding F1, F2 | The core authority is the trusted VLM ledger, but the closed-cue veto caps valid prompts (F1), and scripts are limited to Latin and Han (F2). The number sense comes from the ledger (R-239 waiver). |
| 14 | Verification and escalation (R-243, 248) | clean | Local verification first; one Claude call for the top-ranked liftable candidate; the stricter verdict wins; automatic references block cloud release (248.4). |
| 15 | Generate-then-correct (R-165, 202f, 253) | clean in the service; F3 for the one-shot run and driver | `correct_when` honoured (`generation_pipeline.py:2954`); a restart during `correcting` ends `correction_interrupted`. Dev `correction.max_edit_rounds: 1`; decision 281 (default 2) will touch it. |
| 16 | Images Generations endpoints and listener qualification (R-002, R-004) | clean | The route refuses when `mode: disabled`, rechecks evidence per request and refuses unsupported fields (`editor_service.py:1923-1981`). The client side enables `enhancement` only with qualified evidence listing `enhanced_prompt` (`config.py:8225`). |
| 17 | Parity FLUX vs Qwen (188a, 202g, 200b) | code parity clean; F4 for the document | Both have generations, reference generation and global edit paths, all disabled pending qualification. With decision 280 (dev runs only FLUX), the FLUX generation, reference and global qualification becomes the dev blocker. |
| 18 | Job store, idempotency, interruption (245, 246) | clean | Idempotency-Key required. `interruption_policy: fail` in both profiles; the resume hook exists only with the Claude escalation enabled. |
| 19 | Pixel integrity (s10) | clean | Generation pastes nothing. References go to the generator only as conditioning; no reinsertion path exists in the generation stages. |
| 20 | Quality-gate honesty (185, 191) | clean | Exit 0 only for `completed`. The driver writes `quality.judged: false, judge: user` (`run_generation_e2e.py:830-831`). |

## Questions for the user

- Q1: Should ordinary words like "wireless", "stainless", "sleeveless" or "gluten-free" stop a generated image from ever passing, or should the VLM's reading decide?
- Q2: Which prompt languages and scripts must automatic reference retrieval support, beyond Latin script (English, Vietnamese) and Chinese?
- Q3: Should the 8 GB e2e also measure generate-then-correct, or only generation for now (dev keeps `correction.mode: off`)?

## not_run

- No pytest suite was run: the audit is code and config reading. One focused CPU probe ran through `test_slot.py` on a scratch `src` copy, with the import origin asserted (F1). The scratch copy is deleted.
- No GPU, model, network, provider or paid call. Live qualification of the generation endpoints was not run (both models are unqualified).
- Not traced line by line: `gemini_generator.py` internals beyond the gating, `generation_jobs.py` SQL, `generation_references.py` overflow arithmetic (R-225), and the DINO client.

## Handoff

- **Current status:** audit complete. No P0 or P1. One P2 (F1, reproduced) and four P3 (F2-F5). Three user questions.
- **What was already done:**
  - Traced the API, run, driver, registry, pipeline, runtime, keyword gate, retrieval, acceptance and escalation, enhancement telemetry, correction boundary and listener route.
  - Checked the dev and H200 generation blocks and the FLUX and Qwen listener blocks.
  - Ran one probe.
- **What the next agent must do:**
  - The PM asks Q1-Q3.
  - Fix F1 (ledger-bound lift plus tracked cases) before decision 279 turns retrieval on.
  - Fix F4 and F5 in the docs and profile, and record the R-165 e2e as `not_run` (F3).
  - Plan the dev changes for decisions 280 and 281: remove or disable the dev Qwen slot, change edit rounds to 2, replace the D1 refusal with queuing.
- **What must not be repeated:**
  - Do not re-audit C1 (decision 247 decides it) or code parity (present; only qualification is missing).
  - Do not rerun the gate probe; its results are in F1.
