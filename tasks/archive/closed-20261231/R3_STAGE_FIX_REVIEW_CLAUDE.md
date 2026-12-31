> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 staging fix round: independent review (Claude Opus 5.5, opus-qa-high)

Scope: `8225cce` (fix round) against `bcbd25a` (WIP merge), worktree `.tmp/worktrees/r3-stage`, branch `r3-stage-20261009`. This is agent review under user delegation, single pass (CLAUDE.md s13), read-only. I made no source edits and no Git writes. I made no GPU, model, provider or network calls. Inputs: the fix brief, `tasks/R3_STAGE_MERGE.md` ("Blocking findings", "Fix round"), `tasks/reports/r3-stage-fix/`, and the Gemini evidence audit named by the brief. I did not read any Gemini review of this round.

## Verdict: PASS

No P0-P2 finding. F1-F7, R-1 and R-2 are fixed as classes, and the three PM dispositions are implemented exactly. Four non-blocking notes follow (one P3 test-adequacy note, one doc note, two residual records).

## Findings

None blocking.

### Non-blocking notes

| ID | Class | Evidence | Recommendation |
|---|---|---|---|
| N1 (P3, test adequacy, reproduced) | F3 helper selects a mode that production cannot select | `tests/unit/test_reference_pass_execution.py:345` sets `outside_support_mode="gate"` for every route. `CorrectionTechnicalVerificationSettings` refuses `gate` for every profile (`config.py:4964-4968`, "gate requires calibration"). Probe: on a copied tree I changed only that literal to the reachable `"report"` and ran the file. `test_original_preservation_detects_or_reconstitutes_raw_background_drift[False]` then reaches `PASSED_AUTOMATED_CHECKS` (log `p1-report.log`). The other two failures in that run are environmental: my basetemp was outside the copied root (`ProjectPathError`). | Wrong outcome: none at runtime. With the semantic default (R-034, decision 208), drift in the native-only route is left to the semantic verifier, and the test's visual double passes everything. The cost is the test claim: the native-only branch "detects" drift only under a mode no deployment can select. A production-reachable `report` case is untested. Fix: keep `gate`, labelled as legacy-parent coverage, and add a `report` case. That case should assert two things: the drift appears as a report-only diagnostic, and a visual double that flags preservation keeps the result from passing. |
| N2 (doc) | Stale documentation after F6 | `docs/note/N065-explicit-model-precision.md:29` and `docs/note/N011-multi-format-editor-model-loading.md:76` still describe a joint RAM plus usable-VRAM bound. CPU now uses RAM only (`editor_safetensors.py:966-981`). | PM updates at integration (docs once, at acceptance). |
| N3 (residual) | Precision provenance missing from FLUX generation results | `GenerationResult` (`image_generation.py`) has no precision field, so FLUX generation is in the same position as the Qwen generation the PM placed out of scope. It fails closed. Unowned precision refuses before inference (`test_regular_operation_without_owned_precision_refuses_before_inference[generation]`). `_regular_call` maps `TorchPrecisionError` to its code (`flux2_image_backend.py:282-283`). The deployment digest now binds `allow_tf32`. | Extend the PM's separate Qwen generation provenance task to FLUX generation. |
| N4 (residual invariant) | Qwen safetensors generation digest | The sweep probe shows that `generation_listener_digest` omits every `safetensors_package` leaf for a Qwen safetensors listener (`managed_service_server.py:607-609` binds it only for FLUX). Unreachable today: an enabled generation policy with a safetensors package on a non-FLUX backend is refused (`config.py:2136-2140`). | If that refusal is ever lifted, bind `safetensors_package` for every backend in the same change. |

Checked and justified: the generation digest still omits `qwen_image.condition_resolution` and `condition_size_policy`. Qwen text-to-image passes explicit `height` and `width` with `image=None`. In the installed `diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py:621-627`, `output_resolution` only applies to condition images or a missing height and width. Other omitted fields are edit-only (Images Edit, reference, native guidance, steps and strength, prompt projections) or SDXL-only (`negative_prompt`, `config.py:2392-2395`).

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| F1 scope and provenance | Read `flux2_image_backend.py:236-298` against native `flux2_editor.py:446-468`, and `resources.py:780-886` (scope) plus `:739-776` (restore). Ran `test_r3_stage_fix.py`: in-scope selector and lease under both policies; restore after `RuntimeError` and `CancelledError`; unowned refusal. Reviewer mutants M-R2 (catch `BaseException`) and M-R3 (scope policy hard-coded to `False`) were both killed. | Clean. The scope wraps only the pipeline call; provenance is captured inside it, before compute, so a returned global-edit result always carries it. |
| TF32 save/restore citation | Installed torch `2.14.0+cu130`: `torch/backends/cuda/__init__.py:185-186,212-213`. The `fp32_precision` getter and setter are process-global, with no automatic restore. Restore is project code, `_finish_precision_lease` (`resources.py:739-776`), as N065 records. | Clean. The author reused N065 (it cites the same lines). |
| Worker and lifecycle | `editor_worker.py:280-282,391` initialize ownership on every device before load. The F4 test drives the real `initialize_owned_torch_precision`. The single-use core is consumed before entering the scope. | Clean. |
| F2/F4 doubles and conftest | `tests/conftest.py:66-67` adds two FLUX generation files to the labelled auto-owner. Neither file asserts unowned refusal (grep). The unowned refusal lives in the non-listed `test_r3_stage_fix.py`, which runs against the real scope. The doubles are labelled. Sharing one torch double matches the production rule of one owner per process. | Clean. No production guard weakened. |
| Ownership-first order | `editor_safetensors.py:902-921`: environment, owned torch, JSON, preflight, budget, Diffusers import. | Matches the PM disposition. |
| F6 arithmetic | `_materialization_budget_bytes` (`editor_safetensors.py:966-981`) is used by both callers. CPU uses `ram_budget_gb`, CUDA keeps `min(RAM, VRAM - reserve)` byte for byte, and anything else refuses. I checked the exact float boundaries of the test rows. Reviewer mutant M-R1 (CUDA reserve dropped) was killed by 8 nodes. | Clean. |
| F7 and every listener digest | Sweep probe across every `LocalEditorSettings` leaf for dev, H200 and four safetensors listeners (`digest-sweep.json`). Old/new value probe (`bcbd25a` vs `8225cce`, `values-old.json` / `values-new.json`). | Precision and package leaves are bound by every reachable digest (apart from N4). See the change list below. |
| F3 / F5 | F3 probe (N1). F5: settings hash of both example profiles is identical old vs new; `test_comment_examples_validate` passes. | N1 only. |
| R-1 / R-2 | Read both tests. They passed in my delta run. | Clean. |
| Configuration audit | Author rows checked. No new setting. `"cpu"`/`"cuda"` are protocol-bound, refusal codes protocol-bound, `_BYTES_PER_GIB` is a unit. | Complete. |
| Security, secrets, paths | No secret, path or permission code in the delta. | Clean. |
| Docs | N2. | P3 doc only. |
| Reported failure | `test_global_record_rechecked_per_request_native_discovery_survives[replace]` passed in my run, together with the rest of `test_flux2_generation_a2.py`. Its first assertion compares an in-test `implementation_digest()` against the app's. That fits the author's explanation: source files were edited mid-run. | Environmental, confirmed once. |

### Digests changed by this round, and why

| Digest | Changed? | Reason |
|---|---|---|
| `generation_listener_digest` (`listener_sha256`), every listener in dev, H200 and both example profiles, SDXL included | Yes | Four fields added to the inventory (`managed_service_server.py:556-559`). No committed `runs/` or `configs/` value pins it (`git grep listener_sha256`). |
| `global_edit_listener_projection`, every listener | No | Unchanged code; values identical. |
| `edit_evidence_projection` (native and reference), every listener | No | Values identical. |
| Validated settings of dev, H200, `flux2-klein-native-mask.example`, `qwen-image-2-1.example` | No | The YAML move is semantically null. |
| `image_generation.implementation_digest` and the FLUX/Qwen leaf, service and qualification source-hash scopes | Yes | Bytes changed in `flux2_image_backend.py`, `editor_safetensors.py` and `managed_service_server.py`. The author lists these as needing requalification. |
| 11 golden BASE identities | No | Golden passed (author). Not rerun, because the configuration is unchanged. |

## Commands

Environment for every run: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the target `src`. `TEMP`/`TMP` point under `.tmp/review-claude-stagefix/`. `ANTHROPIC_*` is stripped. All runs go through `test_slot.py` with `-X faulthandler` and no timers. The runner is `.tmp/review-claude-stagefix/run.ps1`.

| Command | Result / class |
|---|---|
| `pytest tests/unit/test_r3_stage_fix.py tests/unit/test_flux2_generation_a2.py tests/unit/test_editor_safetensors.py::test_comment_examples_validate tests/unit/test_editor_safetensors.py::test_independent_materialized_budgets_before_loader_or_device -n 2` | **115 passed in 69.24s**; unit/mock_contract |
| Digest sweep probe (`probes/test_review_probe_digest_sweep.py`, worktree src) | 1 passed; serialization only |
| Digest value probe, `bcbd25a` and `8225cce` sources (`git archive` exports) | 2 passed; serialization only |
| M-R1: CUDA bound without `- vram_reserve_gb` (6 focused node groups) | **killed**: 8 failed, 51 passed |
| M-R2: `_regular_call` catches `BaseException` (`test_r3_stage_fix.py -k regular`) | **killed**: 2 failed (cancellation cases) |
| M-R3: regular scope policy hard-coded `False` (`test_r3_stage_fix.py -k regular`) | **killed**: 2 failed (policy True) |
| F3 probe: helper mode `report` (`test_reference_pass_execution.py`, copied tree) | 1 behavioural failure (N1), 2 environmental; probe only |

## not_run

- Ruff, Ruff format check, mypy: no concrete suspicion; the author ran them (s13, no redundant verification).
- Full suite, CI, native-root editor nodes, native precision nodes, Qwen CLI capacity-one node: excluded by the brief.
- The author's affected selection and mutants M1-M8: the bytes are unchanged since the author ran them. I sampled their logs; no replay.
- Golden tests: configuration unchanged (settings hashes identical).
- GPU, model, provider, network, live HTTP, quality and performance: out of scope. Every result above uses labelled doubles, not live evidence.
- Hypothesis explore profile: no parser or grammar in the delta.

## Handoff

- **Current status:** REVIEWING. Claude review PASS. The independent Gemini review is still pending.
- **What was already done:** a full single-pass review with the probes and 3 reviewer mutants above. The reported failing node was rerun once and passed.
- **What the next agent must do:** the PM merges this with the Gemini review. Decide N1 (add a `report` case) and assign N3 alongside the Qwen provenance task. Fix N2 at integration. Requalify the generation and global evidence listed under "Evidence impact" before any qualified claim.
- **What must not be repeated:** the sweep and value probes and M-R1 to M-R3 on these bytes. Reports kept: `.tmp/review-claude-stagefix/{digest-sweep.json,values-old.json,values-new.json,p1-report.log,m1.log,m2.log,m3.log,delta.log}`.
