> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 bounded Gemini planner failure diagnostics

## Task brief

- **Task name:** R1-GEMINI-PLANNER-SANITIZED-DIAGNOSTICS.
- **Responsible role:** PM direct bounded observability fix; independent QA afterward.
- **Task difficulty and assigned model:** Small local fix after a live unknown provider failure; PM direct to save delegation overhead.
- **Reasoning effort and reason:** High; logs must identify failure class without exposing a paid API response, key, prompt or image.
- **Objective:** Distinguish sanitized HTTP status, network failure and local unexpected failure for the next supervised Gemini Flash-Lite planner attempt.
- **Current status:** `TESTING`; sanitized diagnostic logging and focused tests are complete. One new user-authorized planner logical call was spent earlier and failed with the existing generic `provider_failure` outcome. No automatic retry occurred.
- **What was already done:** Full Windows suite passed 2,442/17 skip/85.14% after request-level cloud-consent repair; independent QA found no P0-P2 in that gate. A real matched-image job ran Qwen normal plus repair and then one Gemini planner fallback, stopped `needs_review`; ledger planner 3→4 failed, image 4 unchanged. The service and Qwen child stopped, port freed and GPU returned to zero. Official model metadata `models.get` succeeded with the configured key/model; this non-inference metadata read did not reserve a planner/image call. Offline SDK schema conversion succeeds. Neither proves the `generateContent` request was accepted.
- **Scope and affected files:** `gemini_flash_lite_planner.py`, its focused tests, this task. No provider/model/endpoint, credential, retry, timeout or ledger changes.
- **Expected output:** Logs include only fixed event category plus numeric HTTP status when available; no exception body/text, secret, prompt, image, request ID or model response. Existing fail-closed planner outcome remains unchanged.
- **Acceptance criteria:** Dummy-key error tests for representative HTTP, network and unexpected local failures prove the category and absence of raw error text; focused static/test gates pass. No real provider call in this task.
- **Constraints and security cautions:** Never inspect secret contents or log exception objects; no automatic paid retry. Logs and test artifacts remain project-local.
- **What must not be repeated:** Do not modify the cumulative call limit, launch another provider call under this implementation task or claim the previous failure's exact HTTP status retroactively.

### Configuration impact

None: this adds redacted observability to existing failure branches only. Existing configured provider/model/path/deadline/retry/accounting/lifecycle values remain unchanged and must remain consumed. Event names are fixed safety-bound diagnostic codes; numeric HTTP status comes from the provider response and is not a deployment choice. Standard logger configuration remains unchanged.

## Completion report

- **Work completed:** Added fixed warning categories for Gemini API HTTP status, network failure and unexpected local failure without logging exception objects, request data, model output or credential material.
- **Result and evidence:** 26 focused CPU tests passed, including dummy-key assertions that secret/error text never enters the log; Ruff check/format, Flake8 and strict mypy on the changed module passed. No provider call in this implementation task.
- **Important changes and reasons:** The prior durable outcome could only say `provider_failure`, which covered HTTP 400/401/403/404/500, network and local setup errors. Numeric HTTP status and fixed categories are the minimum safe next-run diagnostic without changing the public ledger contract or retry behavior.
- **Problems, risks and remaining work:** The previous call's exact category cannot be recovered retroactively. A separately labelled supervised evaluation may consume one more of the two remaining authorized planner slots, after preflight, to obtain its current category. Do not claim status from the offline metadata or schema checks.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Provider, timeout, retry and paid budget | Existing `requirement_planner.gemini_fallback`, `request_timeout_seconds`, `correction.cloud_budget`, `gemini_planner_logical_call_limit` | Existing strict schema and runtime/ledger gates; unchanged | `configs/r1-gemini-planner-e2e.example.yaml` | Existing one-attempt profile and ledger tests; no override in this code slice | Configurable, unchanged |
| Redacted failure event/status | No new config; existing logging path | Fixed category; integer status only; no exception text | Existing service log | Dummy-key HTTP/network/local tests assert no leaked marker | Safety-bound diagnostic |

## Handoff

- **Current status:** Safe provider-failure categories are implemented/tested; previous failure remains generic, one authorized new planner slot was consumed.
- **What was already done:** Key/model metadata and local schema serializer work; no exact previous HTTP status survives.
- **What the next agent must do:** PM may run one explicitly labelled supervised diagnostic under the remaining approved budget, capture only the fixed category/status, preserve the ledger and fully stop resources.
- **What must not be repeated:** No blind retries, no secret/raw-provider logging, no retroactive failure-code claim.
