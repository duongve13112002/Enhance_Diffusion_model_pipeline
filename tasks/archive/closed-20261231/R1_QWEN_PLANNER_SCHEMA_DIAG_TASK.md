> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Qwen planner schema-failure diagnosis

## Task brief

- **Task name:** R1-QWEN-PLANNER-SCHEMA-DIAG.
- **Responsible role:** AI Engineer, GPT-6 Sol/high.
- **Objective:** Diagnose why the actual Qwen3.5-2B 2-bit planner normal and bounded repair attempts fail schema on the registered C06 case, without using Gemini or changing production semantics. Preserve Qwen as first provider and identify the first evidence-backed local repair candidate.
- **Current status:** Sprint 5/6 `TESTING`; Gemini planner ledger 9/9 exhausted, image-edit 4/5. The final C06 rerun stopped `planning_requires_review`; its immutable evidence records Qwen normal+repair `schema_failure` and Gemini HTTP 400. No editor candidate exists. Project-owned compute is stopped.
- **What was already done:** The source/registered prompt, profile and request metadata are in `runs/sprint5-c06-closure/source.png`, `configs/evaluation/sprint4-cases.yaml`, and ignored `runs/r1-c06-gemini9/request-metadata.json`. The last job's planning evidence safely records only outcomes and hashes. Existing Qwen client/provider and planner tests pass; raw Qwen content may not have been retained after validation failure.
- **Scope:** Read actual Qwen planner provider/client/prompt rendering/response validation source and relevant tests. First determine whether the raw failed Qwen response is durably available; if not, propose a bounded project-local opt-in capture with privacy, retention and no-silent-fallback safeguards. A live local Qwen-only diagnostic is allowed if it uses existing verified project-local artifacts, the current one-GPU resource profile, no download/cloud, exact registered prompt/source and full process/GPU teardown. Do not edit runtime code or run a live model until the PM reviews the proposed diagnostic boundary.
- **Expected output:** Distinguish transport error, finish/truncation, JSON syntax, Pydantic schema mismatch and semantic-ledger incompleteness; identify where raw evidence is lost and an evidence-backed path to inspect it safely. Give a concise concrete follow-up plan, not an assumed root cause.
- **Acceptance criteria:** No Gemini call, no secret access, no new model download, no public endpoint, no process left resident, no fabricated successful plan. If no raw response evidence exists, report that limitation rather than infer content from hashes. Any future code change must have its own configuration impact/audit, override/failure tests and privacy review.
- **Security:** Keep private image/prompt/raw model output inside ignored project storage; report only hashes/categories. Respect Windows/Linux paths and resource ownership. Do not stage these artifacts.

### Configuration impact

None for this read-only diagnosis. If a later opt-in capture/run is proposed, it must use the existing validated Qwen model/path/device/VRAM/RAM/token/deadline/lifecycle settings and an explicit project-local output path; no hidden transport or sampling default. Record a separate pre-edit task brief before runtime code changes.

## Required handoff

- Work completed, result/evidence, changes (none expected), decision reasons, risks, remaining work and next-agent context.
- Current status; what was already done; what the next agent must do; what must not be repeated.
