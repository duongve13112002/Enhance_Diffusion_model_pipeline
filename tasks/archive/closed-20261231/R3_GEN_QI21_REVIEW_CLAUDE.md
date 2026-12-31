> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-QI21 attempt 1: independent review (Claude Opus 5.5)

This is an agent review done under user delegation. It is a first review: every dimension was checked in one pass. Gemini reviewed the same delta statically in parallel. Delta: `415b9b7..b4c18d1` (30 files) in worktree `.tmp/worktrees/r3-gen-qi21`.

## Verdict

**FAIL.** There is one P1 finding and two P2 findings. Four P3 findings and the notes do not block.

## Findings

### F1 (P1): qualified generation cannot be configured; the Edit and generation evidence hashes depend on each other (reproduced)

- **Bug class:** identity and binding. Evidence scopes bind each other in a cycle. Configuration for one operation leaks into the evidence of the other.
- **Code path:**
  - `editor_service.py:1108-1110` copies the whole `images_generations` block (mode, `evidence_path`, `evidence_sha256` and every setting) into `Qwen21BackendConfig.generation_settings_json`.
  - `qwen21_qualification.py:2526-2539` (`_base_config_sha256` = `asdict(backend)`) puts that block into the Qwen Edit base report's `config_sha256`.
  - The serve path checks that hash: `managed_service_server.py` calls `qwen21_service_from_settings`, which calls `load_qwen21_route_binding`, which calls `validate_qwen21_qualification_report:1349-1352` ("Qwen base report is stale"). `_verified_evidence` binds the profile's `service.capability_evidence_sha256` to the bytes of that base report.
  - In the other direction, `managed_service_server.py:285-295` builds the generation `deployment.listener_sha256` from `local.model_dump(exclude={"images_generations"})`. That dump still contains `service.capability_evidence_sha256` and `service.concurrency_evidence_sha256`. `image_generation.py:557` requires the report's deployment to equal it.
- **Result:** the Edit report E contains a hash of sha(G), and the generation report G contains a hash of sha(E). That needs a hash fixed point, so the two reports can never both be valid on one listener.
- **Steps:** run `.tmp/rv-claude/probe3.py` (deleted at handoff; the code is quoted in the handoff). It loads `configs/dev.yaml`, listener `qwen-image`:
  - A: changing `service.capability_evidence_sha256` changes `listener_sha256`. Observed: `True`.
  - B: Edit base `config_sha256` was computed with the real `_base_config_sha256` and the real `Qwen21BackendConfig` for the generation block in five states: absent, disabled, qualification, qualified with sha a, qualified with sha b. Observed: all five digests differ.
- **Observed vs expected:**
  - Observed: moving `images_generations.mode` from `disabled` to `qualification` makes the existing Qwen Edit base report stale, so the managed Qwen listener refuses to start. Generation qualification probes therefore first need a GPU re-qualification of Edit. Moving to `qualified` invalidates Edit again, and no consistent pair of reports exists.
  - Expected: Edit evidence does not depend on generation-only settings, and generation evidence does not bind Edit evidence hashes.
- **Concrete wrong outcome:** the qualified end state of this feature cannot be reached. Generation-only configuration changes also take a qualified Edit route offline.
- **Minimal fix:**
  - Do not carry the generation policy in `Qwen21BackendConfig`. Send it in the `run_generation` envelope instead, or exclude `generation_settings_json` from `_base_config_sha256`.
  - Bind the generation deployment to the Edit-independent listener fields. Exclude the `service.*_evidence_*` references from `listener_sha256`.
  - Add a test asserting that the Edit base digest is unchanged across generation modes.
- **Sibling sweep:**
  - capacity_one listener (`qwen-image-2048`): uses the same backend builder, so the same exposure.
  - Disabled block: it already changes the Edit digest relative to an absent block (probe B, "absent" vs "disabled").
  - dtype relaxation: see F4.
  - Client deployment: binds only client fields, so it is clean.

### F2 (P2): in qualified mode, every request blocks the event loop for about 3 s by re-hashing 179 source files (reproduced)

- **Bug class:** concurrency and lifecycle. Synchronous CPU and IO work runs on the asyncio loop.
- **Code path:** `editor_service.py`, `images_generation_route` and `generation_capabilities`, call `require_generation_evidence` with `bound_generation_deployment()` directly in the `async def`. `image_generation.py:556` then calls `implementation_digest()`, which calls `implementation_files()`. That function AST-parses and hashes 179 modules. It also calls `served_runtime_identity()`. The client does the same: `image_generation_client.py:219-224` re-reads the evidence on every `generate()` call.
- **Steps:**
  - `probe1.py`: average `implementation_digest()` time is 3654 ms over 179 files.
  - `probe2.py`: qualified app built as in `test_qualified_generation_binds_current_runtime_before_advertisement_and_compute`, with a labelled runtime-identity double. Two concurrent POSTs plus a 10 ms heartbeat task gave a maximum event-loop stall of **5.59 s**. The two requests took 5.63 s and 2.80 s, so they serialized before admission.
- **Observed vs expected:**
  - Observed: while the check runs, the shared Edit and Generation listener answers nothing: Edit, health, service-info and 401 refusals all wait. `asyncio.timeout_at(deadline)` cannot interrupt the check. N queued requests stall the loop for about N x 3 s.
  - Expected: compute the implementation digest and served runtime identity once at app or client construction and cache them. Hashing disk files again does not prove the code that is already loaded. If a per-request re-check is kept, run it off the event loop.
- **Concrete wrong outcome:** this violates CLAUDE.md section 8, which requires concurrent admission and non-sequential execution. It also uses up request deadlines.
- **Minimal fix:** cache `implementation_digest()` and the runtime identity when `create_editor_app` and `AsyncImageGenerationClient.__init__` run. Per request, re-check only the evidence file bytes and sha in `run_in_threadpool`.
- **Sibling sweep:**
  - Capabilities GET: affected.
  - Client `generate()`: affected, same code.
  - Startup check: a single call, acceptable.
  - Edit served evidence: not changed by this delta.

### F3 (P2): the qualified-field allowlist and the managed receipt binding have no tests (reproduced by mutants)

- **Bug class:** test adequacy for evidence binding.
- **Steps:** `.tmp/rv-claude/mutate.py` ran on a copied tree, with origin asserted, through the slot limiter, `-n 2`, focused on `tests/unit/test_image_generation.py`:
  - R1: `editor_service.py`, in `images_generation_route`, replaced `if evidence is not None and set(raw) - set(evidence["supported_fields"]):` with `if False:`. **SURVIVED** (165 passed).
  - R2: `image_generation_client.py:323`, replaced the managed `result.validate_for(server_request, ...)` with a no-op. **SURVIVED** (165 passed).
  - R3: `editor_process.py:645-650`, replaced the parent `_decode_generation_result` `validate_for` with a no-op. **SURVIVED**. This one is equivalent, because `_process_batch:720-727` validates again. `probe6.py` confirmed that the parent framing round-trips and that a swapped result order is refused.
- **Observed vs expected:**
  - Observed: R1 and R2 are the only enforcement points for "advertise and serve only qualified fields" (ATK-PRO-03) and for "exact request, identity and image binding on the managed client" (ATK-EVI-01). The handoff maps both attacks to tests that do not exercise them.
  - Expected: a tracked test kills each of these mutants.
- **Concrete wrong outcome:** if either guard is removed, unqualified fields are served, or a mismatched receipt (wrong steps, seed, policy or identity) is accepted, and CI stays green.
- **Minimal fix:**
  - Add a qualified-server test whose `supported_fields` omits one field the request sends. Expect `runtime_field_unsupported` naming that field.
  - Add a managed client test whose transport double returns a receipt with a changed `request_sha256`, `identity` or `size`. Expect `generation_binding_mismatch`.
  - Add a qualified-client test, because no client test currently uses evidence.

### F4 (P3): a disabled generation block allows float32 for Qwen Edit (reproduced)

- **Code:** `config.py:2456-2462` and `qwen21_editor.py:226-231`.
- **Steps:** in `probe1.py`, set `dtype: float32` on dev `qwen-image` with the generation block left `disabled`. The profile is accepted. With the block removed, it is refused.
- **Outcome:** an Edit-only listener's precision gate now depends on whether an unrelated disabled block exists. That contradicts N072, which says "Disabled blocks do not constrain Edit". At serve time it fails closed, because the base report binds dtype. A new Edit qualification would nevertheless certify float32 Edit through this side door.
- **Fix:** gate Edit precision on its own setting. Allow float32 only when the generation mode is active, or make Edit precision explicitly configurable.

### F5 (P3): smoke script accuracy

`scripts/qwen21_generation_smoke.py`:

- Lines 65-69: seeds are `seed + sample`, so with n > 1 consecutive samples reuse seeds and write duplicate images as distinct samples. Step the seed by `n`.
- Line 42: it records the `httpx` version, but OpenAI 3.13.0 sends through `httpx2`. Record `httpx2`.
- Lines 76-81: a non-`GenerationError` failure, for example a `ConfigurationError`, still writes `environment-and-results.json` without a failure marker.
- The receipt and effective server fields are not stored, so external "sent vs effective" evidence must come from elsewhere. N072 says so.

### F6 (P3): configuration audit wording

- `test_client_nondefault_transport_overrides` only asserts stored values. Nothing observes the effect of client `max_concurrent_requests` (the 429 `overloaded` response) or of `max_candidate_bytes` on the client. `max_concurrent_requests=0` refusal exists, so the gate is met for that row by "invalid value fails"; `max_candidate_bytes` has neither.
- Unclassified retained literals:
  - `"loopback-generation-placeholder"` (`image_generation_client.py:196`)
  - the SDK pin `"3.13.0"` (`:147`)
  - the schema ceilings on configurable bounds: steps <= 100, cfg <= 30, n <= 8, side <= 8192, pixels <= 2^26, timeout <= 3600, concurrency <= 1024
  - the smoke `--count` 1..8

### F7 (P3): documentation contradictions (PM fixes at integration)

- N072 "Disabled blocks do not constrain Edit" is false (F1-B, F4).
- README "independently qualified" overstates the current state (F1).
- `config.py:1891-1895` places the `images_edit` comment above `images_generations`.

## Non-blocking notes

- The worker generation branch (`editor_worker.py:349-393`) does not redact the prompt or negative prompt in `failure_diagnostic`, because `request_text` stays `()`. I did not find an exception that carries prompt text, so this is a suspicion only.
- The qualification report is an operator-written 8-key attestation (`passed: true`, `evidence_type: gpu_live`) and binds no smoke artifacts or run hashes.
- The client `finally` re-acquires the condition. A second cancellation during that wait could leave `_active` incremented, and `close()` would then wait forever. This is reasoned only.
- The worker generation branch ignores the `qwen_diagnostic` launch flag.

## Coverage table

| Dimension | Result | How checked |
|---|---|---|
| Research table / protocol fidelity | clean | Read Diffusers `pipeline_qwenimage21.py:205-729`: T2I template equals the guard template; explicit h/w bypass `output_resolution`; list negative prompts; per-image generators. Read OpenAI 3.13.0 `images.py:2003-2065` fields. A real SDK client to the real managed route ASGI round trip (`probe5.py`) covered enhanced + n=2, micro-batch [1,2], refusals and a server refusal mapped through the boundary. |
| Request validation / grammar | clean | Read `normalize_generation`; Hypothesis size and seed properties pass with `--hypothesis-profile=explore`. |
| Identity / evidence binding | **F1, F3** | probe3, mutants R1-R3, probe6 |
| Configuration audit | F4, F6 | Read audit rows and tests; probe1 dtype; profile pins via golden test |
| Concurrency | **F2** | probe2 heartbeat; read scheduler keys (generation key namespaced, n>1 unique) |
| Lifecycle / cleanup | clean (CPU) | Read `_process_batch` unload/lease finally, worker `finally unload`, client close shielding. Real child reap scenarios are not_run (worktree `.venv`). |
| Security / secrets | clean | Client remote HTTPS + key + no credentials in URL; listener `authorize`; error boundary codes and params allowlisted; no secret access. |
| Shared Edit regression | clean except F1 coupling | 9 shared-file modules: 224 passed, 4 skipped, 15 failed. All 15 are `test_editor_process.py` child cases on the author's recorded worktree-`.venv` residual list. |
| Hash scopes | clean | `test_evidence_hash_scopes.py` and `test_auto_reference_off_golden.py` passed. |
| GPU smoke script | F5 | Read script, test double; not run on GPU. |
| Tests vs pre-mortem | F3 | Mapped ATK rows; ATK-PRO-03 and ATK-EVI-01 server/client guards are untested. |
| Docs | F7 | Read N072, README, configs/README, editors.md, implementation-notes. |

## Commands (canonical interpreter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<wt>/src`, origin asserted, `ANTHROPIC_BASE_URL` removed)

| Check | Result | Class |
|---|---|---|
| `test_slot.py -- python -B -m pytest tests/unit/test_image_generation.py -n 2` | 165 passed | unit / mock_contract |
| Explore Hypothesis (2 properties) | 2 passed | unit |
| Shared editor modules (9 files, `-n 2`) | 224 passed, 4 skipped, 15 failed (inherited worktree-`.venv`) | unit |
| probe1 to probe6 (CPU doubles) | as cited above | mock_contract |
| Reviewer mutants R1-R3 | 3 survived (R3 equivalent) | mutation |

## not_run

- GPU, model load, external runtimes, network.
- Ruff and mypy (no concrete suspicion).
- Real child-process generation lifecycle (the worktree has no `.venv` launcher).
- Author's full mutant replay.
- Full suite.

## Handoff

- **Current status:** REVIEWING. Attempt 1 fails on F1 (P1), F2 (P2) and F3 (P2).
- **What was already done:** the probes and mutants above. Scratch `.tmp/rv-claude` was deleted. The temporary `configs/evaluation/rv-claude-genqi21-probe.local.yaml` was deleted, and `git status` was clean afterwards.
- **What the next agent must do:**
  - PM: merge this review with the Gemini review.
  - Implementer: fix F1 by breaking both directions of the cycle, F2 by caching the digest and runtime identity off the event loop, and F3 by adding tests that kill R1 and R2. Address the P3 items in the same attempt.
- **What must not be repeated:** do not rerun the importer-wide selection. The 15 `test_editor_process.py` failures are the recorded worktree-`.venv` residual.
