> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# S5-15 Agent Task: Independent Adversarial QA

> [!IMPORTANT]
> This task is read-only against runtime code. QA may add isolated regression tests only after reporting a reproducible finding to the PM. Any runtime repair requires a separate configuration-impact update and audit.

## Task brief

- **Task name:** S5-15 independent adversarial QA for resource and OpenAI protocol additions
- **Responsible role:** Independent QA / security and concurrency reviewer
- **Objective:** Inspect the integrated S5-13/S5-14 implementation independently, discover cases beyond developer-authored examples and determine whether it is production-ready under malformed input, pressure, concurrency and lifecycle failure.
- **Current status:** `DONE_WITH_LIVE_LIMIT`; independent read-only review and every reproduced repair recheck are complete, with live provider/hardware claims retained as `not_run`.
- **What was already done:** User requirements, official protocol research, resource policy and developer task scopes are recorded in N012 and S5-13/S5-14 task files.
- **Scope and affected files:** Review every changed runtime/config/profile/factory/test path. Run CPU-only adversarial tests with doubles and injected probes. Do not access network, secrets, models or GPU.
- **Expected output:** Risk inventory, reproducible findings with severity and exact code path, independent concurrency evidence, coverage-gap analysis, residual risks and the four-part handoff.
- **Acceptance criteria:** Every changed branch/contract/state transition is mapped to at least one positive, boundary or failure argument; concurrency proves overlap and bounds; lifecycle proves cleanup under success/error/timeout/cancellation; untestable claims remain `not_run`.
- **Constraints and security cautions:** Treat provider bodies, credentials, paths and private images as sensitive. Never weaken validation to make a test pass. Do not infer live vLLM/vLLM-Omni/SGLang, Linux/H200 or physical multi-GPU behavior from doubles.
- **What must not be repeated:** Do not merely rerun developer tests, use their fixture list as a ceiling, or call queue admission proof of non-sequential execution.

### Configuration impact

None for read-only QA and test-only additions: S5-15 must not change runtime settings or operational defaults. A discovered runtime fix reopens the relevant S5-13/S5-14 configuration audit before implementation.

## Required risk exploration

- Schema/type boundaries: strict booleans versus numbers, finite values, Unicode/control characters, lengths, empty/duplicate fields, exact bounds, cross-field contradictions and omitted explicit settings.
- Resource arithmetic/discovery: byte/GiB conversion, exact and one-unit boundaries, fractions below/equal/above one, ceiling-below-minimum conflicts, stale free capacity, asymmetric devices, duplicate/missing IDs, malformed/partial/huge probe output, nonzero/timeout/launch failures and Windows/Linux adapter differences.
- Provider responses: missing/duplicate/reordered indexes, type confusion, non-finite values, dimension/model mismatch, oversized content, multiple/empty candidates, URL-only output, malformed base64, image header/geometry/media mismatch and unsupported extensions.
- Capability/security: configured profile versus evidence mismatch, stale/wrong endpoint or model identity, HTTP-success-with-ignored-parameter risk, credential redaction, no shared paths, redirect/proxy/environment isolation and no payload leakage in exceptions or repr.
- Concurrency/state/lifecycle: below/at/above capacity, actual overlap, semaphore release after every failure, cancellation and timeout, close during/after work, repeated close, thread/task completion, no retry/fallback and no project-owned process/resource residue.
- Integration/platform: managed versus external separation, CPU versus CUDA behavior, single/asymmetric multi-GPU policy, configuration mapping into effective runtime values and unchanged prior provider-native behavior.

This matrix is a discovery framework, not a finite claim that every imaginable input is proven. QA must expand it from code inspection and report residual unknowns.

## Completion report

- **Work completed:** Mapped and adversarially reviewed the integrated resource arithmetic/probes, configuration, OpenAI protocol boundaries, hostile inputs, provider responses, concurrency, cancellation/timeout/close races, redaction, managed/external separation and Windows/Linux branches. Rechecked every reproduced defect after correction, including acquisition and post-launch cleanup failures.
- **Result and evidence:** No P0-P2 runtime defect remains in the reviewed surface. The focused resource/OpenAI safety suite passes 138 cases. The final full CPU suite passes 1,530 tests with four expected Windows platform skips at 85.09% branch-aware coverage; Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. No network, credential, model or GPU was used.
- **Important changes and reasons:** QA was not limited to the initial example list. Code inspection expanded the matrix to malicious or infinite collection behavior, ambient SDK configuration, response accessor failures, cancellation suppression, validation-worker ownership, aggregate worker RAM, physical/logical GPU identity and every subprocess acquisition/cleanup boundary. Runtime repairs remain documented in S5-13/S5-14; S5-15 itself changed no operational configuration.
- **Problems, risks and remaining work:** External provider compatibility, Linux/H200, physical GPU capacity and multi-GPU execution, production load/security/SLA and edited-image quality remain `not_run`. A finite suite cannot prove every imaginable input; the accepted claim is systematic coverage of the changed contracts and state transitions plus explicit residual unknowns.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| QA-only scope | None | Runtime configuration is unchanged | None | Test-only evidence | Test-only |

## Handoff

- **Current status:** `DONE_WITH_LIVE_LIMIT`; independent QA found no remaining P0-P2 runtime defect after all reproduced findings were repaired.
- **What was already done:** The complete changed CPU surface was reviewed beyond developer fixtures, the configuration audit was reconciled and final local release gates passed.
- **What the next agent must do:** Preserve these invariants and qualify real external providers, Linux/H200 and physical multi-GPU behavior only with separate live evidence.
- **What must not be repeated:** Do not reopen resolved findings without a new reproduction, infer live capability from doubles, or describe the OpenAI transport timeout as a total wall-clock deadline.
