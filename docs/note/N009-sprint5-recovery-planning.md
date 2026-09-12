# N009: Sprint 5 Planner and Editor Recovery

Status: planning evidence; implementation and cloud requalification require user approval. Owner: project PM. Created and accessed: 2026-09-13. Supersedes the Sprint 4 Gemini error-classification and zero-retry evidence in N008; it does not supersede the delivered editor contracts or SDXL runtime evidence. N010 extends this plan with the user-approved Qwen-first fallback direction and WeeLLM/FLUX.2 research.

## Question and purpose

Why did the paid Gemini qualification collapse both provider failures into `gemini_request_failed`, can the existing no-retry claim be trusted, and what bounded work is required before the correction flow can demonstrate a real quality-qualified edit rather than only safe stopping and technical plumbing?

This note supports Sprint 5 planning for `gemini_editor.py`, the requirement-planning boundary, editor capability qualification, correction orchestration and live acceptance. It records diagnosis only. No credential content was read and no Gemini request was made during this inspection.

## Sources and evidence

- Project source at commit `150470b50aa7bb1c3f44761ef612a4125564cb32`, especially `src/image_correction/gemini_editor.py`, `src/image_correction/gemini_smoke.py`, `runs/sprint4-gemini-live/qualification-minimal-v2/gemini-flash-lite-live-qualification.json` and `tests/SPRINT4_TEST_REPORT.md`. Evidence type: code and retained live-report inspection.
- Installed project environment `google-genai==2.23.0`, especially `google/genai/errors.py`, `google/genai/_gaos/lib/compat_errors.py`, `google/genai/_gaos/google_genai.py` and the generated Interactions request types. Evidence type: exact installed-source inspection and offline runtime identity checks.
- Google's [Gemini 3.1 Flash Lite Image model page](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image) and [image generation/editing guide](https://ai.google.dev/gemini-api/docs/image-generation), inspected on 2026-09-13. Evidence type: current official documentation, not account or live-provider evidence.
- User clarification on 2026-09-13 that the supplied Gemini key is attached to paid usage. This rules out the earlier free-key assumption but does not reveal provider status, project permissions or quota.

The offline probe used the project interpreter with bytecode directed to project-local cache storage. It reported that the public `google.genai.errors.APIError` and the NextGen Interactions compatibility `APIError` are distinct classes, that the latter is not a subclass of the former, and that the SDK bridge translates configured `attempts=1` to `max_retries=1`. The probe made no network call.

## Findings

1. The Sprint 4 adapter catches the legacy/public `google.genai.errors.APIError`, while the installed Interactions bridge raises `google.genai._gaos.lib.compat_errors.APIError` subclasses. The classes are distinct. Provider HTTP errors therefore fall through to the generic exception handler and lose their bounded status classification.
2. The generic live result does not prove that the key, billing or model was rejected. It proves only that both SDK calls failed before a candidate was parsed. The historical provider status cannot be reconstructed from the redacted report.
3. The adapter passes `HttpRetryOptions(attempts=1)` to express one total attempt. The installed NextGen bridge treats that value as `max_retries=1`. The application report counts two logical edit calls but does not observe internal HTTP attempts, so the existing zero-retry claim is not established.
4. The installed request types accept the current text/image content blocks, `response_format` image object, inline JPEG delivery, `image_size="1K"` and minimal thinking. Current official documentation also supports the selected model and high-level Interactions shape. No separate payload-shape defect was found offline.
5. Correcting exception classification explains the observability failure; it does not by itself guarantee a successful image. A new live call must stop after a bounded status failure and must never retain provider messages, response bodies, credential data or image inputs outside the owning run.
6. SDXL's Sprint 4 output passed runtime/mask/batch/lifecycle gates but not the product-quality gate. A large synthetic rectangular mask, generic texture prompt and strength `0.99` made visible identity changes unsurprising. Sprint 5 must use operation-specific, tightly grounded support and truthful capability limits.
7. Qwen3.5-2B remains useful as an image observer but failed to enumerate the complete trusted C01-C14 requirement ledger. Autonomous planning cannot be recovered by schema repair alone. The architecture needs a trusted requirement-ledger boundary before Qwen observations are allowed to authorize edits.

## Decision impact and tradeoffs

- Replace the Gemini error boundary with a version-verified classifier that recognizes the actual Interactions exception family and extracts only a bounded numeric status/category. Never persist exception text, body, headers or request URLs.
- Configure and test zero provider retries against the actual NextGen bridge. Add transport-level attempt accounting rather than relying only on application call counts.
- Make the paid-call ceiling durable and concurrency-safe for one qualification run so a crash or restart cannot silently reset the budget.
- Introduce a provider-neutral requirement-ledger service boundary. Qwen remains the preferred VLM observer and must bind observations/proposals to pre-existing trusted requirement IDs rather than inventing or omitting the obligation set.
- Deterministic parsing can author trusted requirements only where the source representation is explicit enough. Natural-language completeness requires an explicitly configured stronger planner service or a review result; Luna Codex artifacts remain evaluation-only unless the user separately authorizes and specifies a production provider.
- Keep SDXL as a narrow native-mask backend. If bounded operation-specific tests still fail naturalness or preservation, remove that capability claim instead of masking leakage, copying source pixels back or silently substituting a model.
- Semantic/reference-heavy edits remain candidates for Gemini or another explicitly configured compatible editor. The user subsequently expanded Sprint 5 planning to a WeeLLM/FLUX.2 Klein adapter; its separate capability, artifact and lifecycle findings are recorded in N010.

## Validation still required

- CPU tests that inject both public and NextGen error families and prove stable redacted classifications for 400, 401, 403, 404, 408, 409, 422, 429, 5xx, timeout, connection and malformed-response paths.
- An offline transport test proving one logical reservation produces at most one HTTP attempt and that concurrent callers cannot exceed the durable budget.
- Contract tests for requirement-ledger provenance, multi-format input, mandatory coverage, Qwen binding, omission detection, disagreement, stale replay and explicit review.
- Windows live quality cases with tight SAM-derived masks, operation-specific editor profiles, raw-candidate retention, human-visible comparison, leakage metrics and full teardown.
- The user approved a five-call Gemini image-edit ceiling. The exact sequence still starts with one diagnostic/known-good call and stops on failure; the remaining calls are spent only on predeclared quality/concurrency cases after that success. N010 records the separately approved three-call planner-fallback ceiling.
- Fresh Windows/Ubuntu CPU CI after implementation. Linux/H200 and physical multi-GPU remain later production-certification gates.

## Index update

The active note register links this note to Sprint 5 planning, Gemini recovery, trusted requirement-ledger work and editor quality qualification.
