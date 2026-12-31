> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-CONFIG attempt 1: first-pass review (Claude)

- **Reviewer:** QA, Claude Code CLI, Opus 5.5, effort high (single-pass rule, decision 112). Independent of the Gemini review.
- **Target:** `git diff 63b8040 4a802fc` on `r3-gen-config-20261010`; handoff `tasks/R3_GEN_CONFIG_TASK.md`.
- **Verdict:** **PASS**. No P0-P2 finding with a named wrong result. One P3 test gap (reproduced by a surviving mutant), one docs residual, three notes for the PM.

## Findings

| ID | Sev | File:line | Bug class | Probe | Observed vs expected | Minimal fix | Status |
|---|---|---|---|---|---|---|---|
| C-01 | P3 | `src/image_correction/config.py:7116-7118` (test gap in `tests/unit/test_generation_registry.py:537`) | Loop early exit across registry entries (identity and binding) | Mutant: `continue` changed to `return` for a non-managed generator; focused tests `-k "enhancement or evidence"` over `test_generation_registry.py`, `test_vlm_selection_a2.py`, `test_vlm_selection.py` | Mutant **survives** (18 passed). The real code is correct (`continue`), but no test registers a non-managed generator before an enabled managed one. That is the h200 order (`qwen-image-2.1` vllm_omni first, `flux2-klein` managed second): a regression would skip the FLUX `enhanced_prompt` evidence gate. Expected: a test kills this. | In `test_enhancement_evidence_is_required_for_every_enabled_managed_generator`, add a case with an enabled external (`vllm_omni`/`sglang_diffusion`) generator registered first, then an enabled managed generator without evidence, and assert the `ConfigurationError`. | reproduced (mutant survivor) |
| C-02 | docs | `configs/README.md:366` | Stale document | grep for root `generation` in docs, README, configs/README, contracts, prompts | Still says settings are under "root `generation`" and names `generation.server_fixed_fields`. Expected: describes `generation_pipeline.generators.<id>.client`. No other doc hit. | PM updates it at integration with the other docs (lean delivery). | reproduced |
| N-01 | note | `src/image_correction/generation_registry.py:82-86, 118` | Readiness semantics | Probe: dev with `enabled: true` and `flux2-klein` in `mode: qualification` | Accepted. A derived `enabled` counts `qualification` as usable, so a pipeline can be switched on with an unqualified default. N078 s4 says the default must be "enabled" without defining it. No wrong result today: every profile is off and there is no orchestrator yet. | PM decides before GEN-PIPELINE: require `qualified` for `generation_pipeline.enabled: true`, or keep `qualification` and label those results as unqualified. | reasoned |
| N-02 | note | `generation_registry.py:127-140`, `image_generation_client.py:235-242` | Switch not enforced at selection | Probe: `select_generator()` with `enabled: false` and an enabled generator | Returns the generator. This is documented as intentional, since qualification comes before enabling. | GEN-PIPELINE must gate on `generation_pipeline.enabled` itself and test that. Carry this into its brief's Configuration impact. | reasoned |
| N-03 | note | `configs/dev.yaml:2029-2034` | Profile deviation | Compared with the N078 s4 table | The Turbo slot is also in dev; N078 lists it only for h200. It is harmless here (`client: null`, `host_scope: vast`, dev `host_class: local`, so always disabled). No Vast host profile exists, so `host_class: vast` is only exercised by tests. | Record the deviation or drop the dev slot. A PM call, not a fix in this attempt. | reasoned |

The Gemini P3s agree with my findings: F-01 (separate unknown and disabled codes) is fine. For F-02, my loader probe shows the sglang example fails with an identical error at base and head (pre-existing).

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| Unknown or disabled generator never rerouted | clean | Probe: `select("nope")` gives `generator_unknown` 400. A disabled default gives `generator_disabled` 503, even when another generator is enabled. Mutant MC (`""` rerouted to the default) was killed by the property test. `from_resolved` propagates the same refusal. |
| `default_generator` missing, disabled or malformed | clean | Missing: ValidationError. Disabled with `enabled: true`: ValidationError. Disabled with `enabled: false`: selection refuses with 503 and no reroute. |
| Product `n` bounds | clean | `None` gives 2. `0`, `-1`, `True`, `False`, `2.0` and `"2"` give `inference_setting_out_of_bounds`. `4` is accepted. `5` and `2**70` give `ProductCountError` (code `n_exceeds_profile_limit`, status 400, requested 5, limit 4). Schema: `n.default: True`, `max: "4"`, `max: 65` and `default > max` are refused. |
| Chunking and seeds | clean | `(5, 100, max_n 2)` gives seeds 100/102/104 with sizes 2/2/1. `seed=None` uses the profile seed 42. `(2, 2^31-2)` is accepted and `(3, 2^31-2)` is refused. `seed=-1`, `True` and bool `n` are refused. Mutant MD (seed bound off by one) was killed (9 failed). |
| Root `generation` refused | clean | Loader: `ConfigurationError(LEGACY_GENERATION_MESSAGE)`, which names `generation_pipeline.generators.<id>`. The model before-validator also refuses `generation: null`. WP8's own `generation` section (`configs/evaluation/wp8.example.yaml`) is not a runtime profile: at base it already failed `load_runtime_settings`, and WP8 tests pass (below). |
| Old single-client callers | clean | grep over `src`, `scripts` and `tests` finds no remaining `settings.generation` client use; the remaining hits are WP8 and worker `generation` counters. Migrated: `from_resolved`, `create_async_openai_images_generation_client`, the smoke script, the managed binding, the loopback inventory and the enhancement gate. `ReferenceGenerationClient` takes `GenerationClientSettings` directly, so it is unaffected. |
| Every profile under `configs/` loads | clean | Loaded all 44 YAMLs at base (`git archive` export) and head. The only difference is `wp8.example.yaml`, which fails at both and is not a runtime profile. All 6 head failures are identical to base (`preservation_mode` in eval/host files; sglang example validation). |
| Copied FLUX client blocks are bindable | clean | Probe: enabling `flux2-klein` on h200, `qwen-image-2.1` on h200, and the dev pipeline with flux all validate against the listener identity and policy. |
| Vast scope | clean | An enabled Turbo slot on `host_class: local` is refused; on `vast` it is selectable. |
| Configuration audit, literals, hidden defaults | clean | Every row has a path, a validation and an override or refusal test. No source default for any `generation_pipeline` field. Literals are classed correctly: `GENERATOR_ID_PATTERN`, 64 and 16 are protocol-bound; scope names are artifact-bound. 64 is the N078-approved sanity bound, not a product maximum ("Không có tối đa"). |
| User words and decision 237 | clean | `n.default` 2 everywhere; `n.max` dev 4, h200 8 (provisional); dev default `flux2-klein`. |
| Hash scopes and stale evidence | clean | `generation_registry.py` is in every list that holds `config.py` (`test_evidence_hash_scopes.py` passes). The two pins changed and the other 7 are unchanged (`test_auto_reference_off_golden.py` passes). The old pins appear nowhere else in tracked files. The stale-evidence list is in the handoff. |
| Error vocabulary | clean | The new codes are client-side; they are correctly kept out of `SERVER_ERROR_CODES`. Nothing depended on `generation_disabled` from `from_resolved`. |
| Security and secrets | clean | No new secret path. `service_api_key_file` keeps the existing client validation. `.secrets` was not opened. |
| Lifecycle | clean | No process or service code changed. |
| Tests | P3 gap | C-01. Otherwise the tests are thorough (properties, refusals, overrides). |
| Docs | residual | C-02. Code comments match the code. |
| PM-pending choices | judged | `host_class`/`host_scope: vast`: fail-closed and an allowlist; it is a configuration assertion, not host detection. Recommend accepting it, since a docs-only slot would enforce nothing. Derived `enabled`: one source of truth, accept with the N-01 decision. |
| 85 pre-existing failures | confirmed (sample) | Ran `test_loopback_composition_security`, `test_vlm_diagnostic_config` and `test_wp12_service_boundary` at head (worktree) and on the base export: an identical set of 38 failures (36+1+1). Sample cause: `policy.preservation_mode is required explicitly` in test fixtures. They also fail in the worktree, not only in a sandboxed copy. Flag for the PM: red at `63b8040` before the R3 batch push. |

## Commands and results

- Delta and neighbour tests (slot limiter, `-n 2`, `ANTHROPIC_*` unset, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`): `test_generation_registry`, `test_gen_wire_residuals`, `test_evidence_hash_scopes`, `test_wp8_contracts`, `test_wp8_evaluation`, `test_auto_reference_off_golden`, `test_vlm_selection_a2`. Result: **439 passed**.
- Pre-existing sample: head 38 failed / 310 passed / 3 skipped; base export: the same 38.
- Probe scripts (loader over every config, base vs head; registry, count, chunk, scope and binding probes): results above. Import origin was asserted to be the worktree `src` and the mutant tree respectively.
- Mutants (copied tree of src, tests, configs and pyproject; focused tests only):

| Mutant | Target | Result |
|---|---|---|
| MH | `config.py:7118` `continue` changed to `return` | **survived** (C-01) |
| MD | `generation_registry.py:178` `first + n - 1` changed to `first + n` | killed |
| MC | `generation_registry.py:133` `is None` changed to falsy | killed |

## not_run

- ruff and mypy: no concrete suspicion (the author ran both clean).
- Full suite: worktrees never run it (decision 124).
- The other 47 of the 85 claimed pre-existing failures (`test_editor_process`, `test_images_edit_served_evidence`, `test_cli`, `test_flux2_private_http`): sampled 38 instead.
- The author's 10 mutants were not replayed; their targets are unchanged.
- Live, GPU and cloud runs: out of scope for a CPU review.
- Hypothesis `explore` profile hunt: not run. The property tests passed in the `ci` profile, and the probes covered the boundaries.

## Handoff

- **Current status:** first review done; PASS.
- **What was already done:** a full single-pass review with probes, a base-vs-head loader comparison, a pre-existing failure sample and 3 mutants.
- **What the next agent must do:** PM triage. C-01 is an optional P3, fixed with one fresh reviewer if taken. Fix C-02 at integration. Decide N-01, N-02 (carry into the GEN-PIPELINE brief) and N-03. Schedule the pre-existing red tests.
- **What must not be repeated:** the base-vs-head profile load comparison, the 38-failure sample and mutants MD and MC.
- Scratch (`.tmp/genconfig-review/`) was deleted; nothing is left running.
