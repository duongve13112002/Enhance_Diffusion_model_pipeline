> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC attempt 2 follow-up (R1-R5): delta review (Claude Opus 5.5)

- **Reviewer:** Claude Opus 5.5, high effort, fresh session. Agent review under user delegation, not a human review. I did not write this change.
- **Scope:** `git diff b57092f 8884c2c` (17 files) on branch `r3-prec-20261008`, HEAD `8884c2c`. Worktree clean before and after. Inputs: brief `.tmp/codex-prompts/r3-prec-a2-followup-sol.md`, `tasks/R3_PREC_A2_FIX1_REVIEW_CLAUDE.md`, follow-up section of `tasks/R3_PREC_A2_TASK.md`.
- **Environment:** canonical `.venv` Python 3.12.10, CPU only; `-B -s -X faulthandler`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_BASE_URL` removed by name, TEMP/TMP/basetemp under my scratch; import origin asserted in every tree; every test, probe and mutant command went through `test_slot.py`. No GPU, model load, network or `.secrets/` access.

## Verdict: PASS

R1-R5 are fixed. The invariant holds on the changed lines: startup ownership precedes every adapter/backend, one policy per owned process, uncapturable state refused before mutation. No assertion was weakened and no check bypassed. Two new P3 findings and four notes are non-blocking.

## Per-item status

| ID | Status | Evidence |
|---|---|---|
| R1 (P2) | **FIXED** (reproduced) | Reviewer `r1_probe.py`, fresh process, real entrypoint -> real adapter/backend -> real `require_owned_torch_precision` (an observer calls the real gate, records it, then stops before Transformers/WeeLLM). `sam3_parity.main` -> `run_sam3_parity` -> real `Sam3Adapter` + `TransformersSam3RuntimeLoader`: gate `passed`, marker entrypoint `sam3_parity`, cuDNN `ieee/ieee` (false) and `tf32/tf32` (true). `flux2_reference_smoke._child` -> real `Flux2KleinNativeMaskBackend.infer_raw_batch` -> `_load_pinned_weellm_pipeline:856`: gate `passed`, entrypoint `flux2_reference_smoke`, both policies. Control with the new `initialize_owned_torch_precision` call disabled (old code): gate `unsupported_precision_baseline` for all four cases, matching the original R1. Startup order: `sam3_parity.py:103` precedes path resolution and adapter construction (`:136`); `flux2_reference_smoke.py:141` follows validated config and precedes `:152`. Re-sweep: the delta adds no other entrypoint; `main` has no `src` change since merge-base `74d534a`. |
| R2 (P2) | **FIXED** (reproduced, guard-doubled) | All five defects fixed: (a) `ROOT` on `sys.path` (`precision_entrypoint_probe.py:28`); (b) complete `backend_config` helper (`:208`, `:408`); (c) `1 << 30` RSS (`:238`); (d) `local.EditorBackendRegistry` patched, double receives work items and unloads (`:251-265`, `:280`); (e) real tiny FLUX fixture files and valid config (`:438-470`). Independent run in my exported copy with a different labelled guard double (env-gated `sitecustomize.py` presenting `sys.prefix=<copy>/.venv` and returning the canonical interpreter from `project_python`/`project_editor_python`; nothing else doubled): **8 passed in one run** (17 s). The author's labelling (guard double, model stops, "harness evidence, not live") is honest. **Unguarded at integration:** expected to pass on Windows; the remaining real guards are satisfied by the canonical root (`.venv/pyvenv.cfg` has `include-system-site-packages = false`, `Scripts/python.exe` exists, `editor_worker` source-origin check holds). What remains: the PM's unguarded run on integrated main; Linux behaviour of the four nodes is `not_run`. |
| R3 (P2) | **FIXED** | `validate_inprocess_embedding_precision` (`resources.py:428-434`) is enforced in `KnowledgeEmbeddingSettings` (`config.py:3837-3839`), `ManagedEmbeddingSettings.model_post_init`, the `ManagedEmbeddingService` constructor, and before ownership in `serve_managed_embedding_service` and `serve_curator_service`. Error code and message name `unsupported_precision_topology`. Tracked tests passed (profile, internal, constructor bypass via `model_copy`, both startup bypasses, Hypothesis 1-64 workers). No committed profile sets `allow_tf32: true` or `worker_count >= 2`. **Sweep is complete:** a single embedding worker drains a timed-out or cancelled encode before its next batch (`managed_embeddings.py:661-670`), so one worker never overlaps scopes; SAM and editor services build per-slot process adapters (`sam3_service.py:615`, `editor_service.py:1212`); SAM batches run under `_inference_lock`; qualification parents use `EditorProcessAdapter` children, and `qwen21_qualification.py:3219` builds an admission object only. Audit rows and `configs/README.md` rows are present. |
| R4 (P3) | **FIXED** | Reviewer mutant MB (drop `or _TF32_POISONED`, `resources.py:472`) killed by `test_restoration_failure_refuses_next_scope_and_startup` ("poisoned scope entered"). |
| R5 (P3) | **FIXED** (wording note N4) | `configs/README.md:366-378` no longer claims same-policy overlap under `true`; N065 lists `sam3_parity` and `flux2_reference_smoke` children; the index row is updated. |

## New findings (non-blocking, P3)

### P1-new (P3, reproduced): `sam3_parity.main` lets a startup precision refusal escape as an uncaught exception

- **Location:** `src/image_correction/sam3_parity.py:475` catches `(OSError, ValueError, Sam3ParityError)`. `TorchPrecisionError` (a `RuntimeError`, `resources.py:419`), raised by the new call at `:103`, is not caught.
- **Steps:** `parity_exit_probe.py`: fresh process, set `torch.backends.fp32_precision = "tf32"` (labelled non-neutral parent), run `parity.main(...)` with the `managed_segmentation_settings()` profile.
- **Observed:** `TorchPrecisionError` (`unsupported_precision_baseline`) propagates out of `main`. Under `__main__` (`:492`) that becomes a traceback with exit 1, which `main` documents as "parity not passed". No evidence file is written.
- **Expected:** the documented error exit 2 with a short message, like every other setup refusal.
- **Impact:** fail-closed, but an operator script would misclassify a setup refusal as a parity failure. The FLUX reference child handles the same case correctly, because its startup is inside `try`.
- **Fix:** add `TorchPrecisionError` to the `except` tuple at `:475`, or wrap it into `Sam3ParityError`.

### P2-new (P3, reproduced): the tracked FLUX reference-child test leaks a project tree into `TEMP`

- **Location:** `tests/fixtures/precision_followup_probe.py:87`. `_backend(Path(os.environ["TEMP"]) / ("reference-" + pid))` creates `root/models/...` and `root/runs/probe/...`, and nothing removes them.
- **Observed:** after one run of the follow-up file, `<TEMP>/reference-43176/` and `<TEMP>/reference-67060/` remained (fixture GGUF stubs, `launch.json`, `source.png`, `child-a-failure.json`).
- **Impact:** on Windows CI or a developer shell, `TEMP` is the OS temp directory. Every run leaves files outside the project root, against CLAUDE.md section 6 and decision 109.
- **Fix:** remove the tree in a `try/finally` with a link-refusing remover (as `remove_owned_tree` does), or place it under the pytest basetemp passed by the parent.

## Non-blocking notes

- **N1:** `test_sam3_parity.py` now performs real owned startup inside the pytest process: it writes real cuDNN conv/rnn selectors and sets the process `_TF32_OWNER` (`sam3_parity`, false). The file is not in the conftest `labelled_precision_unit_ownership` set. This matches existing in-process entry tests (embedding server, CLI, etc.), all of which use false, so no ordering conflict was found. The integration full suite is the check.
- **N2:** `editor_smoke`/`flux2_smoke` native nodes now use `device="cuda"`, `gpu_id=0` in config only. Both children stop at `_initialize_qualification_backend` / `_runtime_identity`, before any CUDA query (`editor_smoke.py:1150`, `flux2_smoke.py:1235`), so no GPU is touched.
- **N3:** other accepted but unintegrated branches (for example GEN-QI21 and DINO) must be swept for new Torch-hosting entrypoints when they merge with this branch. This review covered only this delta and `main`.
- **N4:** `configs/README.md:367` says that under `true` "each process runs one scope at a time". The behaviour is a refusal of an overlapping scope, not queueing (N065 says "no silent serialization"). Suggested wording: "admits one scope at a time; an overlapping scope is refused with `unsupported_precision_baseline`." The PM can fix this at integration.

## Coverage table

| Dimension | How checked | Result |
|---|---|---|
| R1 ownership, both policies, fresh process | `r1_probe.py`: 8 fresh processes (2 entrypoints x 2 policies x new/old-code control); tracked follow-up tests | Fixed |
| Entrypoint re-sweep (delta only) | Diff review; `git diff --name-status 74d534a main -- src` (empty) | Nothing new (N3) |
| R2 harness defects and honesty | Fixture diff read line by line; 8 native nodes rerun with an independent guard double; real guard conditions checked against the canonical venv | Fixed; integration run pending |
| R3 config, startup and sibling sweep | Diff of 5 enforcement sites; tracked tests; scan of profiles; embedding timeout/cancel drain; SAM/editor/qualification adapter construction; every `torch_tf32_scope` caller listed | Fixed; sweep complete |
| Correctness and failure paths | Startup ordering; error mapping in `main` and `_child` | P1-new (P3) |
| Lifecycle and cleanup | Fixture atexit removal of `models/precision-probe-*` (verified empty after run); `runs/` cleanup; temp trees | P2-new (P3) |
| Evidence binding | Closed `PRECISION_ENTRYPOINTS` gains exactly two names; markers validated by the existing schema | Clean |
| Configuration audit | Task-file rows against code, profiles and named tests; literal classes | Complete; no hidden default |
| Security and secrets | Diff scan; no credential paths; `.secrets/` untouched | Clean |
| Tests and mutation | Delta tests (`--hypothesis-profile=explore`); 3 reviewer mutants | All pass; 3/3 killed |
| Docs | `configs/README.md`, N065, note index, `implementation-notes.md`, `LESSONS_LEARNED.md` | Fixed (N4 wording) |
| Platform | Windows CPU | Linux `not_run` |

## Tests, probes and mutants run

| Check | Result | Class |
|---|---|---|
| `pytest tests/unit/test_r3_precision_a2_followup.py tests/unit/test_sam3_parity.py -n 2 --hypothesis-profile=explore` (worktree) | 22 passed, 11 s | unit, property, fresh-process CPU |
| `pytest tests/unit/test_r3_precision_a2_fix1.py -k "real_entrypoint and (sam3_worker or editor_worker or editor_smoke or flux2_smoke)" -n 2` (exported copy, reviewer guard double) | 8 passed, 17 s | mock_contract (guard double, model stops) |
| `r1_probe.py` via `drive.py`: 12 fresh processes | SAM and FLUX gates pass for both policies (new); refuse for both (old-code control). The first four FLUX runs failed `invalid_image` because I left `max_total_reference_pixels` at its default; I corrected it and reran them. Those four runs are not evidence. | mock_contract (labelled observer, artifact-policy doubles) |
| `parity_exit_probe.py` (1 fresh process) | `TorchPrecisionError` escapes `main` | mock_contract |
| Mutant MB: drop `or _TF32_POISONED` (`resources.py:472`) | Killed (1 failed) | mutation |
| Mutant MK: remove the `knowledge_server` startup topology check | Killed (`baseline written`) | mutation |
| Mutant MC: remove the `ManagedEmbeddingService` constructor check | Killed (`DID NOT RAISE`) | mutation |

My first mutant loop, which used a PowerShell variable-name collision, ran no tests. It is not counted.

## not_run

- Ruff, format and mypy: no concrete suspicion.
- Full suite and CI: outside reviewer scope.
- The author's mutants M1-M4: sampled through the named tests; their behaviour is covered by my R1 old-code control and mutants MK/MC.
- Unguarded native nodes on integrated main: the PM runs them.
- Linux native and reference-child behaviour: unavailable.
- GPU, cuBLAS/cuBLASLt/SDPA under `true` (N065 gate), live models, numerics, performance: unavailable or unauthorized.
- Unchanged fix1-round tests and probes: same bytes, already reviewed.

## Cleanup

My scratch directory `.tmp/rev-claude-followup/` was deleted after this file was written. It held the exported copy with its `sitecustomize` guard double, three mutant trees, probes, logs, basetemps and the two leaked `reference-*` trees. No links or junctions were created or traversed. No source or test file was edited and nothing was committed.
