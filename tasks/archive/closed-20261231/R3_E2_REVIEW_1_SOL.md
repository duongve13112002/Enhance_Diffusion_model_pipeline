> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿One blocking **P2** and one non-blocking **P3** finding. The **Research evidence** and **Configuration audit** tables are present.

Reviewed branch `r3-embedding-gemma2-20261007`, range `c66c165..339e4a7`, including brief `e538fb6`.

**1. P2 — Role-header capability is not bound to external probe evidence — reproduced**

Locations: [openai_embeddings.py:544](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/openai_embeddings.py:544), [knowledge_runtime.py:327](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/knowledge_runtime.py:327), [knowledge_production.py:211](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/knowledge_production.py:211).

**Bug class and root cause:** incomplete evidence binding when extending a protocol. The new `input_kind_header_v1` policy changes prompt ownership and request semantics, but `openai_embeddings_probe_v2` records neither the extension policy nor the exercised role. Its admission gate does not require evidence that the endpoint supports the role header.

**Exact reproduction:**

1. Using a labelled transport double that accepts but ignores `extra_headers`, generate a probe under `backend_extension_policy="forbid"`.
2. Save the returned v2 evidence and its exact SHA-256.
3. Create an external runtime with the same endpoint, model, dimensions and backend revision, but set `prompt_owner="server"`, `instruction=None` and `backend_extension_policy="input_kind_header_v1"`.
4. Call `load_external_embedding_capability_evidence(runtime)`.
5. Send raw `"lake"` with the query and document roles through `OpenAIEmbeddingClient.probe()`.

**Observed:** the unchanged plain-wire evidence was accepted. Both role requests succeeded against the header-ignoring double, and their serialized probe evidence was identical. The client sent raw text and delegated prompting to a server whose role capability had never been established.

**Expected:** plain-wire evidence must not qualify the new role-header contract. The server-owned path must refuse until the endpoint’s role support is explicitly qualified.

**Why it matters:** a previously qualified plain endpoint can silently receive unprefixed queries or use its default query prompt for documents. The new configuration admits a prompt-owner contract that the existing evidence does not prove.

**Sibling sweep:** reproduced for Qwen at 768 dimensions and Gemma at 512 dimensions, using both query and document headers. The asynchronous path uses the same evidence projection and admission gate; that sibling is source-reasoned. The existing client-owned `forbid` path remains compatible.

**Minimal fix:** retain v2 for `forbid`; require versioned evidence for `input_kind_header_v1` that binds the policy and exercised roles and demonstrates endpoint acknowledgement/processing of those roles. Reject old v2 evidence for the new policy. This is external protocol qualification, separate from the deferred A2 threshold digest.

**2. P3 — The direct app builder incompletely validates supplied service identity — reproduced**

Location: [embedding_server.py:275](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-embedding-gemma2/src/image_correction/embedding_server.py:275).

**Bug class and root cause:** partial identity comparison. `create_managed_embedding_app()` checks family, model, dimensions and modalities, but accepts mismatched revision, dtype, token limit, template ID and prompt hashes.

**Exact reproduction:** derive a valid identity, replace one field using `dataclasses.replace()`, pass it through the builder’s supported `identity=` argument, then GET `/v1/service-info`.

**Observed:** HTTP 200 advertised each substituted value, including revision `"0"*40`, the wrong dtype/token limit, `"wrong-template"` and zero prompt hashes.

**Expected:** supplied metadata must agree with the service settings and verified prompt identity, or construction must fail.

**Why it matters:** a direct caller can accidentally advertise stale calibration metadata. This is **non-blocking** because the normal composition path derives the correct identity; the probe requires supplying an inconsistent in-process descriptor.

**Sibling sweep:** all six omitted fields were reproduced for both families. Existing tests cover rejection of family/model/dimension/modality mismatches.

**Minimal fix:** compare all settings-derived identity fields; derive Qwen’s complete identity internally. For Gemma, bind the supplied prompt identity to the verified prompt record used by the composition.

| Coverage dimension | Result |
|---|---|
| Correctness | Pooling, slicing, float32 normalisation, dtype and token limits checked. P2 affects external role qualification. |
| Edge and failure paths | Malformed messages, unsupported modalities, mixed input, malformed/oversized images and invalid vectors covered. |
| Security and secrets | Data-URI-only parsing and image bounds covered. No real credentials inspected or loaded. |
| Evidence binding | Artifact pin checks covered; external role evidence has P2; direct builder has P3. |
| Configuration audit | Table present; profile propagation, overrides and rejection tests passed. |
| Lifecycle and cleanup | Partial-load and executor cleanup tests passed; reviewer processes finished and scratch removed. |
| Concurrency | Separate image/text batch keys and micro-batching tests passed with doubles. |
| Platform neutrality | Windows CPU checks completed; symlink test skipped. Linux/GPU execution `not_run`. |
| Tests | Focused selection, wider properties and three reviewer mutants completed. |
| Docs | Research and handoff reviewed. Acceptance/deployment documentation remains explicitly PM-owned. |

Validation used the canonical interpreter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash worktree `PYTHONPATH`, and an asserted `image_correction` import origin. CUDA was hidden with `CUDA_VISIBLE_DEVICES=-1`.

- Focused pytest selection, `-n 2`: **516 passed, 1 skipped**. Covered the nine new delta test modules plus managed embeddings, embedding server, OpenAI embeddings, evidence hash scopes and requirement pins.
- `--hypothesis-profile=explore`: **3 passed**, covering message parsing, bounded data URIs and MRL properties.
- Three copied-source mutants, each with an import-origin assertion: **all killed**—removed pixel dtype casting, removed the audio-config guard, and swapped query/document prompts.
- Legacy Qwen wire golden cases passed. No regression was reproduced in the unchanged Qwen inference path.

No model was loaded. GPU, live HTTP inference, quality/performance measurements, Linux execution and the full suite were `not_run`. No tracked files changed; no commit or push occurred. Removed 207 owned fixture trees and review scratch, reclaiming **17,790,425 bytes**; no owned targets remain. Git status is clean at `339e4a759352445c25b95ed024beca1ed57c2345`.

**VERDICT: FAIL**

Codex session ID: 01a1162a-5be2-7930-ac84-825e26667b64
Resume in Codex: codex resume 01a1162a-5be2-7930-ac84-825e26667b64
