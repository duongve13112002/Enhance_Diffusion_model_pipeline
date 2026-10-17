# R3-WINDOW-D7D8: 8 GB window blockers (FLUX global-edit planning, external knowledge embedding)

Requirements: R-254, R-255, R-258, R-261. Decisions 336, 364(3), 419, 424, 299c. Step 0 only (read-only, no test run, no GPU, `.secrets/` untouched). The only file written is this one.

## Brief header (decision 336)

- **Goal:** unblock the two 8 GB window items: (D7) `plan_global_edit_qualification` plans on the shared FLUX listener; (D8) `knowledge-serve` starts, the index builds and activates, and retrieval works during the arms, with a producer for the embedding capability evidence.
- **Done check:** see "Finish line".
- **Scope (proposed):** D7: `src/image_correction/images_edit_qualification.py`, `tests/unit/test_flux2_global_edit_qualification.py`, `tests/unit/test_images_edit_qualification.py`. D8: new `src/image_correction/external_embedding_probe.py`, `src/image_correction/cli.py` (one subcommand), a new unit-test file, `docs/knowledge-platform.md`, `scripts/README.md`, `configs/README.md`, `docs/note/` index entry; window-only ignored profiles under `configs/evaluation/*.local.yaml` (window worker). One owner per file.
- **Run limit:** CPU only for the implementation; the live re-run needs the 8 GB GPU and is a separate window step.
- **Trivial:** no.

## Step 0

### 1. Findings

**D7 root cause (source-verified).**

- Rule: the FLUX global projection never accepts `strength`. Four places agree: the binding validator removes it (`config.py:4591-4595`, `set(served.extension_fields) - {"strength"}` when `global_projection`); the docstring of `binds_flux_global_projection` (`config.py:4083-4090`) says "no `strength`"; the shared plan's own served-fields check discards it (`images_edit_qualification.py:617-619`); the endpoint builds the global request with `extension_fields - {"strength"}` (`editor_service.py:2362`).
- Defect: the same shared plan then recomputes `accepts_strength = "strength" in local.images_edit.extension_fields` from the **listener** (`images_edit_qualification.py:693`) without the global exclusion. The listener lists `[seed, strength]` (needed by the passing native route 07), so the check at 694-704 demands a float strength, and `plan_global_edit_qualification` passes `strength=None` (`flux2_global_edit_qualification.py:146`). Result: `ImagesEditQualificationError: strength must be a float in (0, 1)...` at plan time for every FLUX listener that serves the native route. A listener that does not list `strength` would pass, but that would break route 07.
- Why tests missed it: `tests/unit/test_flux2_global_edit_qualification.py:405-413` (`fake_plan`) monkeypatches `plan_images_edit_qualification`, so the real strength branch never ran with a `[seed, strength]` listener. `require_fresh_service` (`images_edit_qualification.py:2778`) is not on the global path (the driver uses its own `_require_global_service`, which only requires `seed`, line 189-195), so no second site is affected.
- Siblings checked:
  - Capacity-one planner (`images_edit_capacity_one_qualification.py:123-131`) also passes `strength=None`, but a capacity-one binding targets an instruction-only listener; Qwen-Image-2.1 is barred from `strength` by `config.py:3398-3399`, and a `mask_encoding: none` binding to SDXL/FLUX is either not bound to the listener or is the global projection. So no other planner has the defect.
  - `b3_cluster_smoke.py:1628` and the CLI at `images_edit_qualification.py:4209` pass a real strength to native bindings; unchanged.
  - Qwen global edit: not a projection (Qwen is natively instruction-only), so not affected.
- Minimal fix: in `plan_images_edit_qualification`, compute `global_projection = binds_flux_global_projection(binding, local)` (already computed inside `select_served_binding`, line 616; recompute or return it) and set `accepts_strength = "strength" in local.images_edit.extension_fields and not global_projection`. A global binding then passes `strength=None`; a caller passing a strength to a global binding gets the existing `the managed endpoint does not accept strength` refusal (line 705-706). `probe.strength` stays `None` (line 832), consistent with the global exercise. No profile change and no change to the 07 evidence.

**D8 root cause (source-verified).**

- `serve_curator_service` refuses a `managed_local` knowledge embedding when index, retrieval and bundles are all enabled (`knowledge_server.py:502-512`, text at 79-84, decision 364(3)); `cli.py:1726-1728` maps that to `knowledge_service_setup`. The window arm profile still has `knowledge.embedding.provider: managed_local` and `knowledge.embedding_service.enabled: true` (`configs/evaluation/r3-gen-8gb-w4-qwen.local.yaml:1480,1549-1552`). `configs/dev.yaml` and `configs/linux-h200.yaml:855` also still say `managed_local` (same break at the tracked H200 profile; flagged in Q3).
- The target shape is the `external-knowledge.example.yaml` embedding block (lines 136-194). Schema rules (`config.py:5264-5302`): all 13 external fields non-null (`protocol_revision`, `backend_revision`, `endpoint_route`, `endpoints`, `dispatch`, `service_api_key_file`, `capability_evidence_path/sha256`, `encoding_format`, `max_response_bytes`, `transport_retries`, `backend_extension_policy`, `prompt_owner`); every managed field null (`revision`, `snapshot_path`, `dtype`, `attention_implementation`, `max_length_tokens`, `backend_close_timeout_seconds`, `batch_window_seconds`, `idle_ram_tolerance_bytes`, `resource_probe_timeout_seconds`, `cache_path`, `temp_path`, `resources`, `gpu_lease`); `allow_remote_endpoint: true` (loopback `http://127.0.0.1:8093/v1` passes `validate_base_url`, `qwen_client.py:1952-1956`); `service_api_key_file` required; `knowledge.embedding_service.enabled` must be `false` (`config.py:6266-6270`) with the null block of the example (lines 195-213). The credential file is resolved at `config.py:12131-12139` (must exist under `.secrets/`).
- Evidence file: schema `EmbeddingProbeEvidence` (`openai_embeddings.py:170`, `EMBEDDING_PROBE_REVISION = "openai_embeddings_probe_v2"`, line 43), built by `_embedding_probe_evidence` (1329-1347) from a real response; role policy uses `EmbeddingRoleProbeEvidence` (1407-1449). It is loaded hash-bound by `load_external_embedding_capability_evidence` (`knowledge_runtime.py:365-404`) and must equal the configured protocol, revision, route, base URL, model, `backend_revision`, dimensions, encoding format (`verify_...`, 407-442). The evidence path must resolve under `configs/` or `runs/` (`config.py:11825-11829`).
- Producer search (`src/`, `tools/`, `scripts/`, `docs/`, runbooks): the only code that calls `OpenAIEmbeddingClient.probe` is the B3 cluster launcher (`b3_cluster_smoke.py:1771-1819`), which needs its owned scratch, temporary TLS credentials and writes into a generated knowledge overlay; it cannot be pointed at the window profile (the window worker found the same limit for S6, D4). `embedding_live_smoke.py` / `embedding-live-smoke` exercise the managed in-process engine, not this schema. `scripts/README.md:95-97` and the docs list `embedding-serve`, `embedding-bootstrap`, `embedding-live-smoke` only. `tests/unit/test_knowledge_external_qualification.py:181` builds the evidence inline. Round 3 built the index before decision 364(3) with the in-process engine (`R3_GPU_ROUND3_TASK.md:128`). **There is no standalone command to produce the evidence: a new CLI is needed.**
- `embedding-serve` reads a standalone `embedding:` section (`cli.py:1732-1740`, `load_service_settings(..., "embedding")`), not the full arm profile (which only has `knowledge.embedding*`). The tracked 8 GB service profile `configs/services/embedding-b3-single-gpu.example.yaml` is keyed and TLS (port 8093); the window worker's keyless loopback derivative `configs/evaluation/r3-w4-s6-embedding.local.yaml` listens on 18093 with TLS `none`. The window therefore needs an embedding service profile at the port the knowledge client names.
- Index identity: the external runtime's retrieval revision is `backend_revision` (`knowledge_runtime.py:323`), not the model snapshot revision, so an index built through the service is bound to that string and retrieval must use the same profile value. The previous round-3 index is gone (F4), so no compatibility is lost.

### 2. Unknowns and failure modes

1. **Prompt ownership (highest risk).** The tracked example uses `prompt_owner: client`, `backend_extension_policy: forbid`; then the client prefixes the Qwen instruction on queries and sends no role header, so `embedding_server.py:553-555` applies `default_input_kind` (the window listener says `query`) to every text. If the managed engine also applies the instruction for a `query` kind, documents are embedded as queries and query text is double-wrapped, which silently degrades retrieval. Not yet read in the engine path. The alternative `prompt_owner: server` + `input_kind_header_v1` (role evidence via `probe_roles`, `knowledge_production.py:297-309`) is the designed R3-E2 path, but needs `instruction: null` in `ExternalEmbeddingRuntime` (`knowledge_runtime.py:86-94`) and I did not verify that `KnowledgeEmbeddingSettings` allows a null instruction for qwen3 with `provider: openai_embeddings`. Step 1 reads these two places before any code.
2. A keyless loopback embedding listener with a client that always sends `Authorization: Bearer <key>` (`openai_embeddings.py:485,553`): expected to be ignored by a listener with `inbound_api_key_file: null`; unverified. The key file must still exist in `.secrets/` (an owned dummy, created by the PM or user; agents never touch `.secrets/`).
3. `assemble_knowledge_runtime_settings` needs the evidence path and sha at assembly time (chicken and egg for the probe). Proposed: the profile carries a hex placeholder sha (64 zeros, as `flux-global-images-edit` does at line 377 of the arm profile) and a not-yet-existing path under `runs/`; the probe CLI must not require the file to exist. Whether `project_paths.resolve` accepts a missing file is unverified (Step 1).
4. VRAM on 8 GB while an arm runs: the embedding service (peak 1.3-1.7 GB, loads on request, unloads on drain) shares GPU 0 with the FLUX listener (6.1 GB measured) and the VLM. The profile's `gpu_lease` is the only coordination; arm jobs may stall or fail a lease. Needs the window worker's `ram_budgets.py` and a measured arm start.
5. The sync probe uses the plain client; for `forbid` it sends no role header. A probe that passes proves only the transport/shape, not retrieval quality.
6. Hooks/CI: `config_effect_allowlist.py` and the config-effect tests read new CLI/profile fields; a new CLI subcommand needs a docs/README entry and the allowlist where it reads profile keys.

### 3. Questions (ranked, with proposed answers)

1. **Prompt owner for the window: `client`+`forbid` (tracked example) or `server`+`input_kind_header_v1`?** Proposed: decide after Step 1 reads the engine's role handling; if the engine applies the instruction to default-kind `query` documents, use `server`+`input_kind_header_v1` (no client instruction), else `client`+`forbid`. The probe CLI selects `probe` or `probe_roles` from the profile's policy, so both are covered either way.
2. **Probe text:** a required CLI option `--probe-text` (no hidden default) versus a protocol constant. Proposed: required option, one short ASCII sentence; the text is not part of the evidence schema.
3. **Scope of the profile fix:** window-only ignored profiles now (generated by the window worker's profile script), or also the tracked `configs/dev.yaml`, `configs/linux-h200.yaml` and the 8 GB example (they still fail `knowledge-serve`)? Proposed: this task fixes only the window profiles and records the tracked ones as a separate task (the PM decides; touching tracked profiles needs the digest rebinds, decision 280). A tracked fix is one of the "D8-tracked" follow-ups.
4. **Embedding service profile for the window:** reuse the keyless loopback derivative with `port: 8093` (a new ignored `configs/evaluation/r3-w4-embedding-8093.local.yaml`), or the keyed/TLS tracked B3 profile with generated materials? Proposed: the keyless loopback derivative (consistent with S6, no secrets inspected), the client key file an owned dummy under `.secrets/` created by the PM or the user.
5. **Evidence ownership:** the probe CLI writes the evidence under `runs/r3-gpu4/20261017-w4/knowledge-embedding/` (new directory, refused when it exists) and prints its path and sha256; the window worker then rebinds the profile. Proposed: yes, the CLI never edits profiles (no hidden writes); a rebind uses the existing `scripts/r3_e2e/rebind_evidence.py` only if it supports this key, else the window worker's profile script.

### 4. Plan

| Step | Work | Finish check |
| --- | --- | --- |
| 1 | Read-only: engine/role handling (`embedding_server.py`, `embedding_families.py`), `KnowledgeEmbeddingSettings.instruction` rule, `project_paths.resolve` on a missing file, `SecretLoader` surface; answer Q1 and unknown 3. | Findings in `Research evidence`; Q1 answered. |
| 2 | D7: one-line semantic fix at `images_edit_qualification.py:693`, comment on the rule. | Fix diff is that line plus a comment. |
| 3 | D7 tests (below). | New tests pass; mutants die. |
| 4 | D8: `external_embedding_probe.py` (assemble runtime from the profile, load the credential through the project secret loader, call `probe`/`probe_roles`, write the evidence JSON with the existing `model_dump(mode="json")` path used by `b3_cluster_smoke.py:1812-1814`, print `{status, evidence_path, sha256}`), `embedding-probe` subcommand in `cli.py` with `--project-root --config --output-dir --probe-text --confirm-live`. | CLI `--help` and unit tests. |
| 5 | D8 tests (below). | Pass. |
| 6 | Docs once at acceptance: `docs/knowledge-platform.md`, `scripts/README.md`, `configs/README.md`, `docs/note/` entry and index, `implementation-notes.md` (runbook text for the window steps). | Docs agree with the code. |
| 7 | Self-review, Ruff/mypy once, targeted mutants, cleanup of `.tmp/<task>/`. | Reports below. |

Changes need an explicit implementation go; none were made.

### 5. Configuration impact

- **D7:** no new value. Existing settings only: `editor.local_services.<id>.images_edit.extension_fields`, `…strength`, route `extension_fields`, `flux_global_edit.mode`. The change makes the code follow the already-documented rule (decision 299c); no hidden default, no new literal.
- **D8 code:** the probe CLI reads `knowledge.embedding.*` (model, dimensions, endpoints, route, protocol/backend revisions, encoding, response limit, retries, extension policy, prompt owner, key file, TLS CA). New operator inputs are CLI options (`--probe-text`, `--output-dir`, `--confirm-live`); no source default for any of them. Timeouts come from the profile (`request_timeout_seconds`).
- **D8 window profile (ignored, no source change):** `knowledge.embedding` switched to the external block: `provider: openai_embeddings`, `endpoints: [http://127.0.0.1:8093/v1]`, `endpoint_route: /embeddings`, `protocol_revision: openai-3.13.0`, `backend_revision: <window pin>`, `dispatch` (single endpoint), `allow_remote_endpoint: true` (loopback), `service_api_key_file: ./.secrets/embedding-service.api-key` (owned dummy), `capability_evidence_path/sha256` (probe output), `encoding_format: float`, `max_response_bytes`, `transport_retries`, `backend_extension_policy` and `prompt_owner` (Q1), managed fields null, `resources`/`gpu_lease` null, `embedding_service.enabled: false`. A standalone embedding service profile (port 8093, GPU 0, 6 GiB budget per round-4 plan line 66, `unload: on_drain`) is the second profile.
- **Retained literals in the changed paths:** `"strength"` field name and `(0, 1)` strength bounds (protocol-bound, existing); `EMBEDDING_PROBE_REVISION` (artifact/protocol-bound); the probe response `encoding_format` follows the profile (configurable).

### 6. Tests proposed (CPU, bounded; targeted mutants only)

D7 (`test_images_edit_qualification.py` real-plan class, `test_flux2_global_edit_qualification.py`):
1. A real, unmocked `plan_global_edit_qualification` on the real dev FLUX profile with the listener listing `[seed, strength]` and the global route listing `[seed]`: plans, `plan.probe.strength is None`, `plan.probe.mask_encoding == "none"`.
2. Same listener, native route (`flux2-klein-images-edit`): still requires a float strength not equal to the profile default (regression for the native branch); `strength=None` refused.
3. Global route with a caller strength: refused with `the managed endpoint does not accept strength`.
4. Listener listing only `[seed]` plus the global route: still plans (non-default override of the extension list).
5. Remove the monkeypatch dependency: keep the existing mocked tests, add a short comment that the real-plan test covers the strength branch.
Mutants (changed line only): drop `and not global_projection`; invert it; compute `global_projection` from the wrong object; each must fail 1-3.

D8:
1. Loopback HTTP double (labelled, like `test_knowledge_external_qualification.py:59-110`) + the CLI end-to-end: `forbid` policy writes `EmbeddingProbeEvidence`, printed sha256 equals the file's digest, and `load_external_embedding_capability_evidence` accepts it once the profile carries that sha (integration of the producer with the consumer).
2. Role policy writes `EmbeddingRoleProbeEvidence` (`probe_roles`), consumer accepts it.
3. Refusals: `managed_local` profile; existing output directory; output outside `runs/`; missing `--confirm-live`; missing probe text; missing credential file; a server returning the wrong model/dimension (no file written, nothing partial left); a credential value never present in output, evidence or errors.
4. Property test (Hypothesis, `ci` profile) for the evidence file: any accepted file hashes to the printed digest and verifies against the same config; any one-field change in the config (model, base URL, route, revision, dimensions, format) is refused by `verify_external_embedding_capability_evidence`.
5. A profile-validation test: the window-style external block (loopback URL, `allow_remote_endpoint: true`, `embedding_service.enabled: false`) loads; `embedding_service.enabled: true` with `openai_embeddings` is refused (already `config.py:6267`; add if absent).
6. Config-effect allowlist entries for any newly read keys.
Mutants (about 6): skip the sha print; write before validating; accept an existing output directory; ignore the policy and always call `probe`; drop the credential redaction check; wrong evidence class for the policy.

### 7. Window re-run steps (after the PM merges the fix and the window worker rebases)

D7, step `07g` (gate 16,000 MB, as before):
1. Hand edit in the arm profile: `flux_global_edit.mode: qualification` (the window worker did this before and reverted it).
2. `07g-flux-global`: the global-edit qualifier through `tools/chain-flux5.ps1` (same command as the failed run).
3. On pass: rebind `flux2-klein-global-images-edit` evidence (path/sha) in the three arm profiles with `rebind_evidence.py`; set the listener `flux_global_edit.mode` to the qualified value the doc prescribes (read from the 07g report; not guessed here).
4. Composition check: the global route must no longer be FAILED (placeholder evidence gone).

D8, in order:
1. PM or user: create the owned dummy `.secrets/embedding-service.api-key` (agents do not touch `.secrets/`).
2. Window worker: write the external `knowledge.embedding` block (placeholder sha) into the arm profiles (`make_arm_profiles.py` style) and the standalone embedding profile (8093).
3. Start `embedding-serve --project-root . --config <8093 profile>` (RAM gate 10,240 MB), record its PID.
4. `embedding-probe --project-root . --config <arm profile> --output-dir runs/r3-gpu4/20261017-w4/knowledge-embedding --probe-text "<one sentence>" --confirm-live`; record the printed sha256.
5. Rebind `knowledge.embedding.capability_evidence_path/sha256` in every arm profile.
6. Start `knowledge-serve` (8092); `POST /knowledge-v1/index/builds` (Idempotency-Key), poll ready, expect `indexedRecords 70`; `GET /index/status` etag; `POST …/activate` with `If-Match`. Curator calls carry no service key; no `set-pin`, no approval (round-3 procedure, `R3_GPU_ROUND3_TASK.md:128`).
7. Stop `knowledge-serve`; keep `embedding-serve` running only for the arms (it holds no weights when idle); each arm start runs `embedding-serve` + `knowledge-serve` + the FLUX listener + VLM; teardown stops every PID, ports 8092/8093 free, VRAM 0.

### 8. Risks

- Q1 outcome may change the prompt policy and force a second evidence class; the probe covers both, but retrieval quality is still not proven by the probe (the arm is the evidence).
- GPU lease contention during arms (unknown 4).
- The tracked profiles (`dev.yaml`, `linux-h200.yaml`, 8 GB example) remain broken for `knowledge-serve` until a separate task fixes them (Q3).
- A real run is needed to prove a keyless listener ignores the client key (unknown 2).
- The digest-rebind chain (decision 280) touches every arm profile again; the window worker's script must be reused, not hand edits.

## Finish line (checkable)

1. `plan_global_edit_qualification` on the real dev profile with a `[seed, strength]` listener returns a plan (new unmocked test), and the native route keeps requiring a strength; the new tests fail on each D7 mutant.
2. `embedding-probe --help` exists; the CLI end-to-end test writes evidence that `load_external_embedding_capability_evidence` accepts, with the printed sha256 equal to the file's digest; refusal tests pass.
3. The window re-run list above is in the final runbook text (docs/note entry) with the settled prompt owner (Q1).
4. Ruff format/check and mypy run once on the changed files; focused tests pass through the test-slot limiter, at most 2 workers; no full suite (CI does it).
5. Configuration audit rows for D7 (none new) and the probe CLI (options, profile keys, refusal tests) present in the completion report; docs updated once at acceptance; scratch removed.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| Does the global projection accept `strength`? | `config.py:4083-4095` docstring, `4591-4595`; `images_edit_qualification.py:614-619`; `editor_service.py:2360-2363` | raw | No, in four places; only the plan's `accepts_strength` (line 693) ignores it. | source-verified |
| Which planners pass `strength=None` to the shared plan? | grep `plan_images_edit_qualification(`; `images_edit_capacity_one_qualification.py:123-131`; `flux2_global_edit_qualification.py:138-152` | raw | Capacity-one (instruction-only listener, `config.py:3398`) and global; only the global one meets a listener with `strength`. | source-verified |
| Why did tests not catch D7? | `tests/unit/test_flux2_global_edit_qualification.py:405-413` | raw | `fake_plan` replaces the shared plan. | source-verified |
| Why does `knowledge-serve` exit? | `knowledge_server.py:79-84,502-512`; `cli.py:1716-1729` | raw | Managed in-process embedding refused with index+retrieval+bundles on; mapped to `knowledge_service_setup`. | source-verified |
| Required external embedding profile keys | `config.py:5219-5302`, `6253-6272`; `external-knowledge.example.yaml:136-213`; `qwen_client.py:1928-1964` | raw | 13 external fields non-null, managed null, `allow_remote_endpoint` true, `embedding_service.enabled` false; loopback http accepted. | source-verified |
| Evidence schema and consumer | `openai_embeddings.py:43,170,1329-1347,1407-1449`; `knowledge_runtime.py:365-442`; `config.py:11824-11829,12131-12139` | raw | Hash-bound, per-policy class, path under `configs/` or `runs/`, credential under `.secrets/`. | source-verified |
| Any existing producer? | grep `probe(`/`EmbeddingProbeEvidence` over `src/`, `tools/`, `scripts/`, docs; `b3_cluster_smoke.py:1771-1819`; `scripts/README.md:95-97` | grep plus raw | Only the B3 launcher (scratch-bound); no standalone CLI. | source-verified (negative search) |
| Where does `embedding-serve` read its profile? | `cli.py:1732-1740`; `r3-w4-s6-embedding.local.yaml` header; `embedding-b3-single-gpu.example.yaml` | raw | Standalone `embedding:` section; tracked 8093 profile is keyed + TLS; window derivative is keyless on 18093. | source-verified |
| Prompt ownership and default input kind | `knowledge_runtime.py:55-96`; `knowledge_production.py:286-309`; `embedding_server.py:546-561` | raw | Server applies `default_input_kind` when no header; double-application under `client`+`forbid` not yet ruled out. | assumption (to verify in Step 1) |
| Does a keyless listener ignore a client key; does resolving a missing evidence path work? | not read | n/a | Unknown. | assumption |
| Round-3 index procedure | `tasks/R3_GPU_ROUND3_TASK.md:128`; round-4 task lines 138-146, 247 | summary | Build via `POST /index/builds`, activate with `If-Match`; expected 70 indexed records. | documented (task log) |
| Live behaviour of 07g and 11 | `tasks/R3_GPU_ROUND4_TASK.md` D7/D8 sections | summary | Reproduced by the window worker; D7 cause confirmed from code here. | documented |

## Steps

(none yet; waiting for approval)

## not_run

No tests, mutants, linters or probes were run (decision 424, Step 0 only). No `.secrets/` access. Nothing was started.
