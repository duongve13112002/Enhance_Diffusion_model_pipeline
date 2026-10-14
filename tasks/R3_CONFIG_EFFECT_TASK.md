# R3-CONFIG-EFFECT: ignored-setting detector (decision 337(1); CLAUDE.md section 5; R-255)

Role `sonnet-config-effect` (implementer, Claude Sonnet 5.5, effort high). Worktree `.tmp/worktrees/r3-config-effect`, branch `r3-config-effect-20261015`, base `e2e4edad`. Run limit 3 h; no GPU, network, paid calls, `.secrets/`.

## Step 0: analysis (no code written; waiting for PM answers)

### Facts checked in the tree (source-verified, `e2e4edad`)

- `config.py` is 10115 lines; `RuntimeSettings` (`config.py:7539`) is the root. Walking the module gives **90 Pydantic classes and 1092 fields**, 0 aliases, 176 fields whose annotation is a union (mostly `X | None`; true model unions still to be counted). All models derive from `FrozenConfigModel` (`extra="forbid"`, `config.py:474`).
- Some validated models live outside `config.py` (for example `gemini_editor.GeminiEditorSettings`, imported by `tests/unit/test_explicit_config_r255.py`), so enumeration must follow the `RuntimeSettings` type tree, not `vars(config)`.
- Settings reach runtime in two ways: `resolved.settings.<section>.<field>` (`correction_runtime.py:2120-2126`) and a copy into a request-contract object, then a second read on the contract (`request.policy.allow_pose_change`, `audit_plan.py:765`). `PolicySettings` (settings) and `CorrectionPolicy` (`contracts.py`) share field names, so a name-only match gives false "read" results.
- Bulk reads exist and prove no single key: `settings.model_dump(mode="json")` for identity or profile round trip (`config.py:9262`, `9285`); 458 `model_dump`/`model_fields` uses and 627 `getattr(` uses in `src/`.
- **The brief's mutation example does not exist at this base:** `allow_partial_result` is not a field of `PolicySettings`; it is `Literal[False]` on the request contract `CorrectionPolicy` (`contracts.py:118`). The R3-POLICY-CHOICES work that makes it a profile key is not merged (`tasks/STATUS.md:20`). Likewise `ExecutionSettings.allow_warm_pool` (`config.py:5156-5170`) is a single-value `Literal[False]`. A name grep finds it outside `config.py` only as constructor parameters of the residency classes (`resources.py:124,270`), a literal key in `managed_service_server.py:601` and a dict entry from another settings class in `editor_concurrency_smoke.py:1010`. I did not trace whether any call passes `execution.allow_warm_pool` into them; it is the live example of why a name-only match gives a false "read" (U3).

### Unknowns and failure modes

| # | Unknown or failure mode | Handling in the plan |
|---|---|---|
| U1 | **Enumeration.** Nested models, `X \| None`, `tuple[Model, ...]`, `dict[str, Model]` (e.g. `technical_verification.<route>`), `Annotated`/discriminated unions, inherited fields (`SqliteSettings` subclasses), models defined outside `config.py`. | Walk `RuntimeSettings.model_fields` recursively through `typing.get_args`, keyed by `Class.field` with the list of profile paths that reach it; fail the test if a model class reachable from the tree is not visited (self-check against `FrozenConfigModel.__subclasses__()` in `config.py`). |
| U2 | **What counts as a read.** Attribute load, `getattr(x, "lit")`, `x["lit"]`/`.get("lit")` on dumped dicts, keyword pass-through, `model_copy(update=...)`, `model_dump` of a whole model. | AST visitor over `src/**/*.py`: only `Load` contexts count; literal `getattr`/subscript/`get` count; whole-model dumps and non-literal `getattr` are recorded as `unresolved` sites, never as a read of one key. |
| U3 | **Name collisions** (`policy.allow_cloud` on settings vs contract; `enabled`, `mode`, `timeout_seconds` appear in dozens of classes). A name-only match hides ignored keys (false negative); the opposite error blocks CI (false positive). | Receiver-aware match: the read must be reached through a receiver chain whose last segment is the section name the field's class is mounted under (`.policy.`, `.execution.`), or through a local alias bound from such a chain, or through a parameter annotated with the class. Fields whose class is mounted under several names, or whose receiver cannot be resolved, are reported as `ambiguous` and need a precise row. Precision is measured by the mutation proof and a negative fixture, not assumed. |
| U4 | **Read but inert.** A value read only for evidence hashing, serialization, validation, or copied into a contract that nobody reads. | Classify each read site: `runtime` (outside `config.py`, identity/evidence/profile-payload helpers and validators), `evidence`, `validator`, `copy-to-contract`. A key needs at least one `runtime` site; `copy-to-contract` is followed one hop (the destination contract field must itself have a `runtime` read). Remaining cases (dead local, value compared then ignored) are a documented limit; a static scan cannot prove behaviour change. |
| U5 | **Consumers outside `src/`:** `scripts/`, `tools/`, `frontend/`, `deploy/`. | Scan `src/` only, as briefed; a key read only elsewhere takes `consumed-by-tool:<path>`; the note lists which keys that touches. |
| U6 | **Single-value `Literal` invariants** (`allow_warm_pool`, `idle_grace_seconds`, `reference_asset_paste`) are validated yet unread by design. | Reported as findings. Final rule (PM): a single-value `Literal` is a known defect unless it is `schema-pinned` (cited decision) or artifact-bound identity. |
| U7 | **Dynamic access and reflection** (`model_fields`, `__dict__`, `getattr` with variable names, `**dump` expansion, YAML loaded dicts read by string). | `unresolved` list in the report (file:line); not counted as reads; no silent pass. |
| U8 | **CI cost.** 294 modules, 247k lines to parse. | Parse once per session (module-level cache); I will measure and record the wall time (expectation: a few seconds; target under 15 s on CPU, one test module). |
| U9 | **Stale or hollow exemptions.** An allowlist can rot or be used to silence a defect. | Each row needs a category from the four brief values, a reason of at least a sentence, and (for the decision category) a decision number found in `tasks/DECISIONS_INDEX.md`; the test fails on an exemption for a key that is now read at runtime (stale) and on an unknown key. |
| U10 | **Windows paths and encodings** in the scan and the findings note. | `pathlib`, UTF-8 reads, POSIX-style relative paths in output. |

### Questions for the PM (ranked by impact; at most 5)

1. **How does the test pass today when real ignored keys exist?** The brief wants `pytest` green with only the four exemption categories, but the findings note must list keys found ignored now and fixing is out of scope. A real defect has no fitting category. Proposal: a fifth category `known-defect:<task-id>` in the same allowlist file as a ratchet baseline (the test fails on any new ignored key and on a baseline entry that is now fixed), with the PM scheduling the fix tasks. Alternative: leave the test red until fixes land, which breaks the "passes on the batch" done check. Which one?
2. **What is "the batch"?** I read it as the full `RuntimeSettings` tree at `e2e4edad` (1092 fields). If you meant a subset (for example only R3-POLICY-CHOICES or recently changed sections), name it; a subset changes the allowlist size and the mutation target.
3. **Mutation target.** `policy.allow_partial_result` is not a profile key at this base (see facts). Proposal: prove the detector on `policy.allow_pose_change` (single runtime read `correction_runtime.py:2122`, consumed through the contract at `audit_plan.py:765`), plus one execution key (`execution.max_extra_vlm_calls`). Confirm, or tell me to wait for the R3-POLICY-CHOICES merge.
4. **Transitive depth.** Settings are often copied into a request/contract object first. Proposal: follow exactly one hop (the contract field must also have a `runtime` read) and nothing deeper; deeper chains are a documented limit. Acceptable, or do you want the first hop alone (simpler, more false passes)?
5. **Reads inside `config.py` itself** (derivation helpers such as path resolution in `resolve_runtime_settings`, credential selection). Proposal: they count as `runtime` only when the function is listed in a small explicit table in the support file (each row justified); validators, `model_dump` projections and identity payload builders never count. Alternative: count every non-validator function in `config.py`. Which?

### Plan

**Exists already (reuse patterns, not code):** AST call-site inventories (`tests/unit/test_auto_reference_reader_inventory.py`, exact `(file, owner, name)` Counter), import-closure inventory (`tests/unit/test_evidence_hash_scopes.py`), JSON parser inventory support (`tests/support/json_parser_inventory.py`), registry-with-proof pattern (`tests/support/tracked_profiles.py`), explicit-declaration tests (`tests/unit/test_explicit_config_r255.py`: key required, refused when missing, non-default reaches the object). **Missing:** any test relating a validated profile key to a runtime read. Nothing similar found by `tests/` grep or `recall.py search`.

**Files (new only):** `tests/support/config_effect_scan.py` (enumerator, AST read-site scanner, classifier), `tests/support/config_effect_allowlist.py` (exemptions: key, category, reason, decision or tool path), `tests/unit/test_config_key_effect.py`, `docs/note/R3-config-effect-findings.md`, index row in `docs/note/README.md`, this task file. No runtime code changes.

**Steps (two-line summary per step is added here after each):**
1. Enumerator: `Class.field` inventory from the `RuntimeSettings` tree with profile paths; unit tests with synthetic models (union, tuple, dict, inherited, optional).
2. Scanner: AST read-site extraction over `src/`, receiver resolution (U3), site classification (U4), `unresolved` list; unit tests on small source strings including collision, evidence-only and copy-to-contract cases.
3. Detector test: `test_config_key_effect.py` joins steps 1-2, applies the allowlist, names every failing key; allowlist integrity tests (category, reason, stale entry, unknown key).
4. First run on the batch: fill the allowlist per the answer to Q1; write the findings note with file:line evidence and the `unresolved` and `not done` lists; update `docs/note/README.md`.
5. Mutation proof on a scratch copy (only `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks`) under `.tmp/r3-config-effect/`: remove the single read of the agreed keys, run only the new test, expect a failure naming the key; record the commands.
6. Checks once each: `ruff check`, `ruff format --check` (exact output quoted), `flake8`, `mypy` on the new files; focused test through `test_slot.py` with `-n` at most 2 and basetemp under `.tmp/r3-config-effect/`.

**Finish check:** the new test passes with every exemption justified; mutation fails with the key named; the findings note lists each ignored key with file:line; scratch removed; no runtime file in `git status`; reply of at most 10 lines with `not_run` and open questions.

### Configuration impact

None to profiles or runtime: the task adds a test, test support and a note, and changes no runtime setting. No new deployment value, default or literal in `src/`. Test-only literals (category names, scan root) are classified `test-only`.

### Config audit

See `## Configuration audit` below (`None`, with the reason above).

## PM answers (approved plan)

Q1 ratchet `known-defect:<task-id>` (default `R3-CONFIG-EFFECT-FOLLOWUP`); fails on a new ignored key and on a fixed baseline entry; each listed in the note with file:line. Q2 full `RuntimeSettings` tree plus other loader roots; list skipped roots. Q3 mutation on `policy.allow_pose_change` + `execution.max_extra_vlm_calls`. Q4 one hop; deeper chains via reviewed mapping file; name-only never counts. Q5 validators/normalisers never count; only reviewed derivation functions whose output runtime reads.

## Step log

1. **Enumerator + scanner** (`tests/support/config_effect_scan.py`): `enumerate_keys` walks the model tree (1302 keys, 124 classes at `e2e4edad`); `ProjectIndex`/`Scanner` is an AST type tracker (annotations, constructors, return types, self-field inference, isinstance narrowing, call-site parameter inference, tuple unpacking) classifying each read as runtime/evidence/validator/config-internal/dead/hop. Full scan about 15 s CPU.
2. **Verdicts** (`evaluate`): effective via runtime, one hop (destination read at runtime), reviewed derivation (function called from another file), or reviewed mapping row. First data: 216 of 1302 keys ignored before triage. Tracker misses are closed by improving inference, not by exemptions.

3. **Triage** (165 of 1302 keys still ignored after tracker work): tracker gaps closed by inference (getattr-wrapper calls such as `_required_attr(x, "f")`, `Dest.model_validate(src.model_dump())` as per-field hops, constructor-keyword field typing, base-class dispatch, transitive derivations, property reads). Remaining keys classified by `.tmp/r3-config-effect/gen_allow.py` into groups; the allowlist was generated from them (Step 4).
4. **Allowlist, test, note.** `config_effect_allowlist.py` holds PARAMETER_HINTS, 18 DERIVATIONS, 40 CONSUMER_MAPPINGS, 11 TOOL_MODULES, 5 EXTRA_ROOTS, 2 SKIPPED_ROOTS, 134 EXEMPTIONS (66 known-defect, 47 evidence-identity, 17 validation-gate, 2 schema-pinned, 2 consumed-by-tool) and 42 PINS (16 schema-pinned, 26 known-defect). `tests/unit/test_config_key_effect.py` (16 tests) fails on an unexplained ignored key, a stale row, a malformed row, a schema-pinned row without a decision in the index or a function using the marker, a single-value `Literal` key with no reviewed row, a validation gate whose validator or refusal test is not real, a missing tool consumer, an unverifiable evidence target, a mapping row that is not needed or does not read the name, a derivation nothing depends on, and a known-defect key (also a PINS row) missing from the note (file:line checked).
5. **Scanner unit tests and note.** `tests/unit/test_config_effect_scan.py` (20 cases) covers collision, validator, evidence, dead, hop, bulk copy, unresolved, parameter hint, derivation, base-class dispatch, getattr wrapper (literal and dynamic), enumerate loop, tool module and single-literal detection. Findings note `docs/note/R3-config-effect-findings.md` plus README index row written; PM questions recorded there.
6. **Mutation proof** (scratch `.tmp/r3-config-effect/mut`, command `.tmp/r3-config-effect/mutate.sh <label> "<file>|<line>|<old>|<new>"`, test `-k "explained or stale"`). Baseline 3 passed. `allow_pose_change`: `correction_runtime.py:2121` -> `False` fails and names `config.PolicySettings.allow_pose_change [ignored:tool] qwen_smoke.py:544`; `max_extra_vlm_calls`: `correction_runtime.py:2118` -> `1` fails and names `config.ExecutionSettings.max_extra_vlm_calls [ignored:tool] qwen_smoke.py:553`. **Finding during the proof:** both keys are also read in `qwen_smoke.py`; with that module counted as runtime the same mutants stayed green (M1a, M2a), so smoke scripts are now `TOOL_MODULES` (reads there never count). That moved 4 keys: 2 to `evidence-identity`, 1 to `wire-schema`, 1 to `known-defect`.
7. **Checks** (final run, see step 8): `ruff check`, `ruff format --check`, `flake8` and `mypy` on the 4 files; focused tests via `test_slot.py`: 36 passed (about 23 s).
8. **PM decisions applied** (two answers after the first handoff). Pins: `wire-schema` retired; its 30 rows became known defects (28) or `schema-pinned` (2: `OpenAIImagesEditorSettings.endpoint_route`, `protocol_revision`); new `PINS` table for the 26 effective pinned choices plus 16 effective markers; marker rows cite decision 315 (wire constants stay in source) or 329 (`RequirementPlannerSettings.enabled`) and name a function that uses the field; `LocalEditorSettings.local_files_only` and `offline_only_startup` moved from evidence-identity to known-defect (offline load is a choice). New test `test_every_single_value_literal_is_pinned_for_a_reason` covers all 82 single-value keys. Gates: 17 keys (`allow_remote_bind` x5, `proxy_headers_enabled` x5, `allow_remote_endpoint` x7) are `validation-gate`; evidence `file|validator|test`; the test checks the validator is a method of the key's class, reads the key and is a scan validator site, and that the named test runs `pytest.raises` with the key in its source. Other validator-only keys stay known-defect. Mutants (3, scratch copy, all killed): a new `Literal["a"]` pin fails the pin test naming `ManagedServiceApiSettings.new_choice`; `allow_remote_bind=False` in `DinoApiSettings.validate_boundary` fails the gate test; a gate test reference pointing at a non-refusal test fails.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| None: test, test support and a note only; no profile key, default or runtime literal added or changed | n/a | n/a | n/a | n/a (the detector's own failure tests: stale row, unexplained key, unexplained pin, bad gate, malformed row) | test-only: category names, `MIN_TREE_KEYS` guard (1000), `MIN_REASON_LENGTH` (20), scan root `image_correction`, `TOOL_MODULES` list |

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Do `ast`, `inspect.get_annotations`, `typing.get_origin`, Pydantic v2 `model_fields` behave as used? | project `.venv` (Python 3.12, installed Pydantic) exercised by the 36 tests | raw (run) | Used APIs exist and the tests pass | experiment |
| Which `src` modules read the mutation keys? | `correction_runtime.py:2118,2121`, `qwen_smoke.py:544,553`, `audit_plan.py:765` | raw | Two reads each; smoke module must not count | source-verified |

## Handoff

- **Current status:** implementation complete and checked; PM commits. Nothing running; scratch `.tmp/r3-config-effect/` is removed before handoff.
- **What was already done:** all steps 1-7 above; detector, allowlist, tests, note, index row, mutation proof.
- **What the next agent must do:** (PM) confirm that the wire constants citing decision 315 (`protocol_revision`, `endpoint_route`, `encoding_format`, `schema_version`, `contract`, `kind`) are the markers meant, and name a decision for any of `VlmDiagnosticSettings.purpose`/`data_boundary`, `HostServiceSet.schema_version`, `mask_white_means_edit`, `reference_asset_paste`, `generated_region_reinsert`, `VisionSettings.protocol` to turn them into markers; schedule `R3-CONFIG-EFFECT-FOLLOWUP` for the 92 known defects (66 ignored or never-read, 26 effective pins; each fix removes its row and its note line); add `allow_partial_result` and warm-pool mutants once those keys exist; decide whether `knowledge_curator_import.CuratorImportProfile` needs a reviewed mapping so it can become a root.
- **What must not be repeated:** re-deriving the classification of the 134 ignored keys (each was checked against its receiver class) or the 82 pins, re-running the mutants on the unchanged scanner, or counting reads in smoke scripts as effects.

## not_run

Full test suite (worktree rule; Ubuntu CI is canonical), Windows/Linux CI timing of the scan, Hypothesis property tests (the scanner is not a grammar or parser), mutants for `allow_partial_result` and the warm pool (PM adds later), a separate review pass.
