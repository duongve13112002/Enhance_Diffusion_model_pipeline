> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-PREEXIST a1 review (Claude)

Reviewer `opus-review-preexist`, QA, Claude Opus 5.5, effort high. Diff `ac07c7cb..fd0f1282`, branch `r3-int-preexist-20261010`. Single pass (decision 112).

## Verdict: PASS

No P0-P2 finding. Three P3 test gaps and two notes, all non-blocking. Each P3 can be fixed in one small test-only change.

## Projection context (`EDIT_EVIDENCE_PROJECTION_CONTEXT`): claims (a)-(e)

| Claim | Result | Evidence |
|---|---|---|
| (a) no leak outside the parse site | **Proven** | Pydantic 2.13.5 `BaseModel.model_validate_json` passes `context=` straight to `__pydantic_validator__.validate_json` for that call. The context is per call, with no contextvar or global. The only production passer is `images_edit_served_evidence.py:762` (grep over `src`, `scripts`, `tests`). No nested model of `LocalEditorSettings` reads `info.context`; the only other reader is `RuntimeSettings` (`config.py:6610`, which uses a dict context). A dict context never equals the string, which probe P7 checks. Probe P7 also ran a context parse loop in one thread against 8 normal parses in others, ran async interleaving, and ran after a refused context parse: every normal parse still refused the projection. |
| (b) the projection never builds an editor or advertises a capability | **Proven (reasoned plus grep)** | The parsed `listener` is used only for the `deployment_mode` check, `managed_listener_budget` (reads `backend` and `weellm_*` only, `openai_images_editor.py:234`) and `validate_served_report`. There it is projected again and compared, and only `service`, `base_url`, `images_edit`, `gpu_*` and `concurrency_mode` are read. `validate_served_report` never reads a policy (grep). `validate_loopback_external_served_report`'s return value is discarded at `external_openai_services.py:279`, and the config is built from the consumer `settings` binding. It is the only caller. |
| (c) every other field still required and validated | **Proven** | The context branch subtracts only `EDIT_EVIDENCE_EXCLUDED_POLICIES`. Of those, `images_generations` and `reference_generation` were already optional, so the only new exemption is `flux_global_edit` and the "FLUX must declare images_generations" check. Probe P1 deleted each of the more than 50 required projection keys one at a time; each was refused with "declare every setting". Probe P2: bad values for `dtype`, `allow_warm_pool` and `idle_grace_seconds` are refused. Probe P9: `deployment_mode=external` on the FLUX projection is refused by its own validator ("external editor requires HTTPS approval and credential"). The skipped after-validator branch, with both policies `None`, removes only the managed-FLUX "requires both objects" check; every other branch there needs a non-`None` policy. |
| (d) a present policy is still validated | **Proven by probe, not by a tracked test** (F1) | Probe P3: only `images_generations`, or only `flux_global_edit`, on the managed-FLUX projection is refused with "managed FLUX requires". A malformed `images_generations` is refused. `validate_reference_generation_listener` is not gated. |
| (e) no bytes reinterpreted; missing policies `None` | **Proven** | It parses the same `json.dumps(report["listener"])` as before. Probe P6: `images_generations`, `flux_global_edit` and `reference_generation` are all `None` and absent from `model_dump` (`exclude_if None`). Probe P5: a full dump parses the same with or without the context. Probe P8: the Qwen profile projection round-trips under the context. |

**Sibling sweep:** I searched for every other site that parses a recorded listener as `LocalEditorSettings` (`model_validate`, `validate_json_bounded(LocalEditorSettings` and `TypeAdapter` in `src` and `scripts`). There is none; the managed path in `external_openai_services.py` passes the configured full settings. No other settings model has an evidence projection (`normalize_listener_evidence_projection` serves only `LocalEditorSettings`).

## Findings

| # | Sev | File:line | Exact input | Observed vs expected | Minimal fix | Status | Bug class, sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P3 | `src/image_correction/config.py:2211`; `tests/unit/test_config.py:2026-2051` | Reviewer mutant R1: `gen is None and global_edit is None` changed to `gen is None or global_edit is None`, then the focused tracked tests `test_config.py` and `test_images_edit_served_evidence.py -k "projection or listener or served"` | **76 passed: the mutant survives.** Under that mutant a projection carrying only one policy skips every cross-check. Current code is correct (probe P3 kills R1: "DID NOT RAISE"). Expected: claim (d) has a tracked test. | Add to `test_config.py` a case where each single policy, and a both-present precision mismatch, are refused under the context. | reproduced (mutant) | Validation bypass under a context gate. Sweep: the before-branch sibling is covered by `still_requires_every_other_setting` and author mutants M5 and M6. |
| F2 | P3 | `src/image_correction/wp8_live_io.py:361`; `tests/unit/test_wp8_live_io.py` drift cases | Reviewer mutant R2 drops `not isinstance(value[name], str) or`; tracked `test_wp8_live_io.py` | **106 passed: the mutant survives.** The tracked type case uses `3`, which is hashable and already refused by `in`. Under R2 a list value raises a bare `TypeError` (unhashable) instead of `WP8LiveError` (probe P10). Current code is correct. | Add an unhashable case such as `_receipt(candidate_review_mode=["automatic"])` to the drift list. | reproduced (mutant) | Type-guard coverage. Sweep: probe P10 sends `null`, `true`, wrong case, a trailing space, `""`, an unknown key, an extra key beside a valid optional key, and a duplicate key; all are refused with `WP8LiveError`. |
| F3 | P3 | `src/image_correction/wp8_live_io.py:328-332`; `tests/unit/test_wp8_live_io.py:76-78` | The server adds a value to a receipt `Literal`, for example in `correction_jobs_api.py:97-106` | The parity test compares only key names, so value drift goes unnoticed. The client would then refuse every real receipt carrying the new value (fail-closed, but the live harness breaks). This is the same class as the group-4 root cause. Today the sets match (probe P11). | In the parity test, compare `typing.get_args` of each server `Literal` with `_RECEIPT_OPTIONAL_VALUES` (probe P11 is the test). | reasoned | Protocol parity drift. Sweep: `_JOB_STATES` already has a value-parity check; `_WORKER_KEYS` checks keys only (pre-existing, out of scope). |

**Non-blocking notes**

- N1 (test strength): `test_qwen_condition_size.py:1084-1087` now builds the expected values from `provenance.model_dump(mode="json")`, so a value-level serializer change is no longer caught. Omitting the keys and their order is still asserted, and that is the test's purpose. Acceptable.
- N2 (claim wording, PM fix at integration): the task file lists the hash scopes of `images_edit_served_evidence.py` (`flux2_private_http`, `gemini_reference_smoke`, `qwen21_qualification`). `config.py` is also in `embedding_live_smoke.py:44`, `gemini_smoke.py:847` and `images_edit_served_evidence.py:204`. The requalification note should name the `config.py` scopes too. No committed served report is tracked in Git (`git ls-files`), so CI is unaffected.
- `_RECEIPT_OPTIONAL_VALUES` is a mutable `dict`; the required set is a `frozenset`. Style only.

## Other review items

| Item | Result |
|---|---|
| wp8 optional fields | Required keys still exact (`keys >= _RECEIPT_KEYS`). Unknown keys refused. Values allowlisted and type-checked. Sets equal the server `Literal`s (probe P11). `null` refused, which is consistent with the server's `exclude_if None`. |
| Stale doubles | `conftest.py`: one test module added to the labelled precision-owner list, the same pattern as 22 others. `ProcessDouble.close` resets `_TF32_OWNER` and `_TF32_STARTED` only on a labelled virtual-process double. `run` asserts the arms run one after another (`all(previous.closed ...)`). The real arms are separate worker processes. `monkeypatch` restores both globals at teardown. Production behaviour is not hidden. The `test_r3_semantic_attestation.py` change asserts the production refusal (`placement acceptance refused`, cause `automatic_reviewed_fork_unavailable`, child `FAILED/placement_fork_failed`) and does not relax it. |
| B3 refusal tests | `enforces_b3_report`: each of the 8 changes asserts its own `REFUSAL_CAUSES` text on `__cause__`. `invalid_listener` (an extra key in `service`) still refuses under the context. `rehashed_listener_tampering`: each tamper asserts its own regex. `external_flag_only` refuses through a non-policy validator (probe P9). |
| `test_evidence_hash_scopes.py` | Unchanged (`git diff --quiet ac07c7cb fd0f1282 -- tests/unit/test_evidence_hash_scopes.py`). |
| Author mutants M1-M10 | Sampled by reasoning: M7 and M9 must be killed by the "refused without context" assertion and by the B3 ok-case. Reviewer mutants R1 and R2 found the F1 and F2 gaps. |
| Configuration audit | One row: `EDIT_EVIDENCE_PROJECTION_CONTEXT`, protocol-bound (a Pydantic context key, not a setting). Correct. `_RECEIPT_OPTIONAL_VALUES` is also protocol-bound (mirrors the server wire `Literal`s), but the audit omits it. Add the row at integration (wording). |

## Coverage

| Dimension | Findings |
|---|---|
| Correctness | none blocking; (a)-(e) proven |
| Edge and failure paths | F2 |
| Security and secrets | none (no secret path touched; `.secrets` not read) |
| Evidence binding | none; N2 (scope wording) |
| Configuration audit | missing `_RECEIPT_OPTIONAL_VALUES` row (wording) |
| Lifecycle and cleanup | none (test-only precision reset, restored by `monkeypatch`) |
| Tests | F1, F2, F3, N1 |
| Docs | the docs-once rule applies at acceptance; nothing here contradicts the code |
| Concurrency (context leak) | none (probe P7) |

## Commands (all through `test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` on the copied tree's `src`)

- Probes: copied allowlist (`src configs contracts prompts tests`, `pyproject.toml`, requirements files) to `.tmp/opus-review-preexist/tree`. Ran `pytest -q .tmp/opus-review-preexist/probe/test_probe_projection.py`: 18 passed, then 19 with P9. The origin assertion passed.
- R1: focused `test_config.py test_images_edit_served_evidence.py -k "projection or listener or served"`: 76 passed (survived). Probe `-k present_policies`: 1 failed (killed).
- R2: `test_wp8_live_io.py`: 106 passed (survived). Probe `-k receipt`: 1 failed with `TypeError` (killed).
- `not_run`: ruff and mypy (author ran them; no concrete suspicion, decision 111); full `test_b3_tls_qualifier.py` (author ran it 3×; the delta is covered by probes); full suite, GPU, live (out of scope).

The probe file `.tmp/opus-review-preexist/probe/test_probe_projection.py` is kept as the cited report. The copied tree and basetemps were removed.

## Delta re-review (a2): PASS

Scope `41160d80..7c6ffb26`, delta only (decision 112, step 5).

| Check | Result | Evidence |
|---|---|---|
| No production change | **Confirmed** | `git diff --quiet 41160d80 7c6ffb26 -- src` exits 0; only `tests/unit/test_config.py`, `tests/unit/test_wp8_live_io.py` and `tasks/` changed. |
| F1 (Opus) and Gemini F2 (present policy under the context; M8) | **Closed** | `test_projection_context_refuses_one_present_flux_policy[images_generations\|flux_global_edit]` asserts the exact coupling message. `..._enabled_reference_generation_alone` asserts its own cause. The Hypothesis coupling test also checks that with all three policies the result equals full validation. Mutants re-run on a copied tree against `test_config.py -k projection`: **R1 killed, M8 killed**. |
| F2 (Opus, `isinstance` guard) | **Closed** | `test_job_receipt_parser_refuses_a_non_string_optional_mode` covers 3 fields × {list, dict, int, `None`, bool, `""`} and asserts `WP8LiveError` naming the field. Mutant **R2 killed** (`test_wp8_live_io.py`). |
| F3 (Opus, value parity) | **Closed** | The parity test now compares each `_RECEIPT_OPTIONAL_VALUES` set with the server field's `Literal` arguments. This is the same check as my a1 probe P11. |
| PM audit row `_RECEIPT_OPTIONAL_VALUES` | **Accurate** | The values, the `isinstance(str)` and membership validation, the tests named and the class `protocol-bound` all match `wp8_live_io.py:328-332,360-362` and the new tests. |
| Requalification note | **Accurate** | The five `TOP_SCOPES` in `test_evidence_hash_scopes.py:217` (gemini-reference, flux-http, qwen-http, served, capacity-one) hash both changed files. `embedding_live_smoke._IMPLEMENTATION_FILES` and `gemini_smoke` hash `config.py` only. No base or service scope contains either file (checked with AST over the scope constants). |
| Corrected mutant ledger | **Accurate** | M8 now recorded as surviving the attempt-1 tests and killed by attempt 2, matching my re-run. |
| Regression in changed lines | none | Clean copy: `test_config.py test_wp8_live_io.py -k "projection or receipt or parity"`: 46 passed, the same as the author's count. |

Non-blocking note: the coupling property draws `st.sets` over 3 policies with `max_examples=40` (derandomized). That very likely, but not provably, reaches all 8 subsets. The explicit parametrized tests already pin the critical single-policy cases. A `@pytest.mark.parametrize` over the 8 subsets would make full coverage certain.

Commands (via `test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the copied tree's `src`, copy allowlist `src tests configs contracts prompts` plus pyproject and requirements):

- R1 and M8: `pytest -q -x tests/unit/test_config.py -k projection`, each `1 failed, 2 passed` (killed).
- R2: `pytest -q -x tests/unit/test_wp8_live_io.py`: `1 failed, 62 passed` (killed).
- Baseline: 46 passed (above). After each run, the copied `src` was restored byte-identical (`diff -rq` empty).
- `not_run`: ruff and mypy (no suspicion; the author ran ruff), the B3 file (unchanged), the full suite, GPU and live runs.

Scratch removed; only the a1 probe file is kept.
