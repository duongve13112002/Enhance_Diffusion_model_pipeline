> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿Reviewed `7cbafdd..98edf970` on `r3-embedding-gemma2-20261007`. **One blocking P2 and one non-blocking P3 remain.** No tracked files changed.

**1. P2 — Mutable inputs can falsely qualify role processing — reproduced**

Locations: [openai_embeddings.py:689](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/openai_embeddings.py:689), synchronous sibling at [line 866](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/openai_embeddings.py:866).

**Bug class/root cause:** qualification observations are not bound to one immutable input batch. Each role request independently reads the caller’s sequence.

**Reproduction:**

1. Pass `inputs = ["lake"]` to `probe_roles()`.
2. Use a labelled endpoint double that echoes the requested role but embeds only the text: `lake` yields `[1, 0, …]`; `river` yields `[0, 1, …]`.
3. Change `inputs[0]` to `"river"` between the two requests.
4. Save the returned evidence and its SHA-256, then load it through `load_external_embedding_capability_evidence()` and construct the production adapter.

**Observed:** requests contained `["lake"]` then `["river"]`. Distinct vectors qualified the endpoint, and the adapter admitted server-owned prompting despite the endpoint ignoring roles.

**Expected:** both observations must use identical text; this endpoint must fail qualification.

**Why it matters:** differences caused by changing text are accepted as proof that the endpoint applied role prompts.

**Minimal fix:** take one bounded, validated immutable input snapshot before either request and reuse it for both. Add a regression covering mutation between requests.

**Sibling sweep:** reproduced with synchronous and asynchronous clients, for Qwen/768 and Gemma/512. The async mutation came from a separate task. All four false qualifications passed the evidence loader and adapter. Probe: `mutable_probes()` in the retained [reviewer script](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/.tmp/sol-review2/probes.py).

**2. P3 — Direct builder still accepts prompt metadata unrelated to its service — reproduced, non-blocking**

Location: [embedding_server.py:271](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/embedding_server.py:271).

**Bug class/root cause:** caller-supplied metadata remains unbound to runtime behavior. The supplied `identity` was removed, but the replacement `prompts` record can independently determine advertised hashes.

**Reproduction:**

1. Compose a Gemma service whose worker factory captures the original prompt record.
2. Build another app around that same service, passing `dataclasses.replace(prompts, query="unrelated prompt record: ")`.
3. GET `/v1/service-info`; repeat with the document prompt changed.

**Observed:** HTTP 200 advertised the substituted prompt hash while the worker factory remained bound to the original record.

**Expected:** derive hashes from the service’s bound prompt record or reject a different supplied record.

**Minimal fix:** make the verified prompt record service-owned and have the builder read it.

**Sibling sweep:** reproduced independently for query and document hashes. Other identity fields now derive from settings; the normal composition binds its worker correctly. Probe: [builder_probe.py](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/.tmp/sol-review2/builder_probe.py). No model loaded.

| Coverage dimension | Result |
|---|---|
| Original P2 reproduction | Plain evidence now refused under the role policy |
| Evidence schema and identity | Policy allowlist, identity mismatches and malformed roles covered; mutable-input gap above |
| Sync/async protocol | Exact echo checks pass; real OpenAI 3.13.0 SDK passed with mocked HTTP |
| Builder and worker binding | Normal composition corrected; direct-builder P3 remains |
| Attempt 1 regression | Focused legacy wire, server, client and knowledge tests passed |
| Failure paths and lifecycle | Refusals and cleanup covered; no Python process remains |
| Security and secrets | Dummy credentials only; real `.secrets/` untouched |
| Configuration audit | Both changed-behavior rows and failure tests present |
| Research evidence | Table present; installed SDK raw-response behavior checked |
| Platform and live evidence | Windows CPU/contract checks only; Linux, GPU, model inference, quality and performance `not_run` |

Validation used the canonical read-only `.venv`, worktree import-origin assertions, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, and unset `CUDA_VISIBLE_DEVICES`.

- Focused pytest run: **407 passed, 3 skipped**, `-n 2`, `--hypothesis-profile=explore`, basetemp `.tmp/sol-review2/pytest`.
- Modules: role header, Gemma server, OpenAI embeddings, knowledge runtime/index/external qualification, embedding server/legacy wire, external OpenAI services and evidence hash scopes.
- **Three reviewer mutants killed:** removed role/header correspondence, omitted endpoint binding, and returned the raw SDK wrapper without parsing. Each used copied-source import assertions and focused tests.
- Full suite and unchanged attempt 1 live checks were not rerun.

The documented residuals remain: no CLI writes role evidence, and `probe()` removed `input_kind`. No additional in-tree caller regression was found. Git status is clean at `98edf970`; no commit or push occurred.

Automatic approval review rejected cleanup, including the verified literal worktree-local deletion, with “blocked by policy.” Scratch and 154 owned fixture trees remain in `.tmp/sol-review2` and `.tmp/tests`, totaling **27,648,791 bytes**. No space was reclaimed.

VERDICT: FAIL

Codex session ID: 01a116c9-09ff-73a2-98cd-375f24eeff9e
Resume in Codex: codex resume 01a116c9-09ff-73a2-98cd-375f24eeff9e

