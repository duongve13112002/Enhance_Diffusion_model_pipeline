> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-LEGACY-GRANTS-DATA: legacy arm grants leave the source

## Brief header (decision 336)

- **Goal:** `LEGACY_ARM_GRANTS` (four windows 412/429/439/451) is read from a sha256-pinned data file at load, not written in source (decisions 529, 530 option A). Behaviour byte-identical for the four windows.
- **Done check:** (a) the loaded table equals the old literal table (golden copy in a test); (b) missing, unreadable, tampered or malformed file is refused, never an empty table; (c) a source scan finds no window-grant literal in `src/`; (d) the named test sets pass; (e) `ruff format --check`, ruff, mypy clean on changed files.
- **Scope:** `src/image_correction/claude_settings.py`, the new data file, `pyproject.toml` (package data), the tests named below, `configs/README.md` and `docs/note/R3-haiku-primary-arm.md` (one line each), this task file. Not `claude_arm_manifest.py` (byte-pinned, see unknown 1).
- **Run limit:** CPU only, no GPU, no network, no paid calls, no Git writes; `ANTHROPIC_BASE_URL` is unset (verified).
- **Trivial:** no.
- **R-IDs:** R-263, R-028.

## Task brief

- **Task name:** T-LEGACY-GRANTS-DATA
- **Responsible role:** implementer (Step 0 only so far)
- **Current status:** Step 0 written, waiting for plan approval. No source edits.
- **What was already done:** research below (read-only).
- **What must not be repeated:** the research table; do not edit `claude_arm_manifest.py`.
- **Ignored evidence paths:** None (no local-only file is needed for this plan).

### Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| Readers of `LEGACY_ARM_GRANTS` | Grep of the worktree at `af5c72c7` | Source: `claude_settings.py` (definition; `ClaudePrimaryVlmArm.legacy_grants` l.509-511, `legacy_window` l.532) and `claude_arm_manifest.py` l.29/60 (`legacy_decisions=frozenset(LEGACY_ARM_GRANTS)` at import). Tests: `test_call_limit_null.py` (l.338, 1139-1212, 1411), `test_claude_arm_config.py` l.105, `test_claude_arm_manifest.py` l.322, `test_model_memory_config.py` l.419-448. | source-verified |
| Readers of `legacy_window` / `grants_explicitly` | same | `config.py` l.11564 (`grants_explicitly("verification_primary")`) and l.11901 (`not arm.legacy_window`, the load-time placement rule, 529); `edit_arm_verifier.py` l.91; `provider_windows.py` l.114. Tests: `test_edit_window_profiles.py` l.70/91/196, `test_provider_windows.py`. They call the properties, so they need no change. | source-verified |
| How are frozen overlays/manifests pinned? | `tests/unit/test_vlm_provider_neutral.py` l.402-435 (`PINNED_OVERLAY_SHA256`, test `test_a_pinned_overlay_file_is_byte_identical_to_the_one_the_run_used`); `job_manifest.py::parse_job_manifest` (profile-held `job_manifest_sha256`, refuses a mismatch, uses `loads_bounded`); `BASE_LEDGER_STACK` in `test_edit_arm_verifier.py` l.558-575 | Two patterns: profile-held pin (manifests) and test-held pin list (overlays). Neither fits: the grants have no profile to hold a pin and must be verified at load. Sibling-file precedent: `Path(__file__).with_name(...).read_bytes()` in `editor_smoke.py`, `flux2_private_http.py` l.821. | source-verified |
| Do digest pins or evidence hashes move? | `test_edit_arm_verifier.py` l.569; `IMPLEMENTATION_FILES` lists in `flux2_private_http.py` l.508/519, `gemini_reference_smoke.py` l.524/535, `images_edit_served_evidence.py` l.530/541, `qwen21_qualification.py` l.621/632; `tests/unit/test_evidence_hash_scopes.py` | `claude_arm_manifest.py` is byte-pinned (`a5e99189...`): editing it fails `test_the_ledger_code_is_the_base_code_byte_for_byte`. `claude_settings.py` is in four evidence module lists, so its edit moves those four scope hashes. A new module would also have to join each list (closure test). | source-verified |
| Does a committed profile or report name the constant? | Grep of `configs/ scripts/ tools/ docs/ .github/ contracts/ prompts/` | No hit for `LEGACY_ARM_GRANTS` or `legacy_window` outside `src/`, `tests/` and `tasks/`. `tasks/R3_CONFIG_CLEANUP_TASK.md` (l.247-331) quotes it as history; not edited. | source-verified |

## Step 0 (decision 336)

### 1. Unknowns and failure modes

1. **Byte-pinned `claude_arm_manifest.py`.** It reads `frozenset(LEGACY_ARM_GRANTS)` at import. Keeping the module-level name `LEGACY_ARM_GRANTS` in `claude_settings.py` (now a mapping built from the file at import) leaves that module and its base-ledger pin untouched. Failure mode otherwise: a moved byte pin.
2. **Evidence hashes.** `claude_settings.py` is hashed into four evidence scopes (above). The edit moves those hashes; no stored scope-hash literal was found by grep, but the `test_evidence_hash_scopes` closure and any stored `*_implementation_sha256` fixtures must be run to find out. If a stored hash moves, it gets the three-way proof (old bytes, new bytes, diff limited to this change) before it is re-pinned. No new module is planned, so no scope list gains a member.
3. **Import-time load.** A bad file now fails `import image_correction.claude_settings` (and everything importing it). That is the intended fail-closed outcome, but the error must name the file and the reason, and must never fall back to an empty table. Risk: a wheel without the data file; handled by package data plus a test that reads the packaged path.
4. **Circular import.** The loader uses `json_depth.loads_bounded` (as `job_manifest.py` does); check that `json_depth` does not import `claude_settings`.
5. **Sweeps.** The data file sits beside the module, not under `configs/`, so `test_tracked_config_sweep` and the `configs/` test sweep should not see it; confirm by running them. The shared-JSON-guard test (`test_evidence_hash_scopes::test_shared_json_guard_is_scoped_with_every_static_caller`) lists static `loads_bounded` callers; `claude_settings.py` may need to join that list.
6. **Order and type drift.** The old table holds ordered tuples of `ClaudeArmRole`; the file must load to the same tuples in the same order, each role validated against `ClaudeArmRole`, keys against `CLAUDE_ARM_DECISION`, no duplicates, no extra keys, no empty role list.

### 2. Questions (none truly the user's)

None. Two judgement calls are mine, listed for the PM: (a) file location `src/image_correction/legacy_arm_grants.json` with `[tool.setuptools.package-data]`, because the loader runs inside a pydantic validator with no `ProjectPaths` and the repository precedent reads sibling files; the alternative is `configs/evaluation/`, rejected for the sweep and root-discovery cost; (b) the sha constant lives in `claude_settings.py` as an artifact-bound literal and is mirrored independently in a test, like `PINNED_OVERLAY_SHA256`.

### 3. Plan

1. Create `src/image_correction/legacy_arm_grants.json` (schema string `r3-legacy-arm-grants-v1`, `grants` object of decision to role list) with exactly the old table; LF endings, sorted keys, trailing newline.
2. In `claude_settings.py` add `LEGACY_ARM_GRANTS_SHA256` (artifact-bound) and `load_legacy_arm_grants(data: bytes, pinned_sha256: str)`: refuse a digest mismatch first, then parse with `loads_bounded`, then validate schema, keys, roles, order, uniqueness; raise `ValueError` naming the file. A reader wrapper reads the sibling file (`OSError` is a refusal). `LEGACY_ARM_GRANTS` becomes `MappingProxyType(load(...))` at import. Delete the literal table; rewrite the comment above it. `legacy_grants`, `legacy_window`, `grants_explicitly` keep their logic.
3. `pyproject.toml`: package-data entry for the JSON file.
4. Tests (new `tests/unit/test_legacy_arm_grants_data.py`): see Tests. Update the existing five test files only if an import breaks (none expected).
5. Docs once at acceptance: `configs/README.md` and `docs/note/R3-haiku-primary-arm.md` one line each (where the grants live and how to change them: a new window writes `granted_roles`, never edits this file); `AGENTS.md`/`CLAUDE.md` unchanged (no rule changes).
6. Self-review; targeted mutants (3-10) on the new loader lines; remove `.tmp/r3-legacy-grants/`.

**Finish line (checkable):** golden-table equality test green; each refusal test green; source-scan test green; `test_call_limit_null`, `test_claude_arm_config`, `test_claude_arm_manifest`, `test_model_memory_config`, `test_edit_window_profiles`, `test_provider_windows`, `test_edit_arm_verifier` (base-ledger pin unchanged), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_bound_scope_ratchet`, `test_bound_scope_ties`, `test_le_cap_ratchet`, `test_le_cap_scan`, `test_knowledge_digest_v2`, `test_vlm_provider_neutral` (overlay pins), `test_tracked_config_sweep` and the `rg -l "configs/" tests` sweep (360 files; run through the 2-worker limiter in batches, no full suite in the worktree) pass; every changed evidence hash has its three-way proof or the report says none moved.

### 4. Fail-closed invariant

The only way a window holds a role is a verified entry in the pinned file. No code path builds a grant from source, a default or a partial file. A file that is missing, unreadable, not the pinned bytes, not valid bounded JSON, or not exactly the schema refuses at import. The edit verifier role (`verification_primary` placement rule, 527/529) and `model_memory_confirm` are not granted to any legacy window; the file validation does not widen `ClaudeArmRole`, and `legacy_window` stays true exactly for the file's keys (412, 429, 439, 451).

### 5. Tests

- Equivalence: loaded table equals a golden copy held in the test (the old literal, tuple order included), and `sorted(LEGACY_ARM_GRANTS) == ["412","429","439","451"]` (existing assertion kept).
- Pin: the file's sha256 equals `LEGACY_ARM_GRANTS_SHA256` and an independent test-held copy; no `\r`.
- Refusal: missing file, unreadable path, one flipped byte, a re-encoded but semantically equal file (pin mismatch), invalid JSON, depth bomb, wrong schema, extra key, unknown role, duplicate role, empty list, role outside `ClaudeArmRole`, decision not matching `CLAUDE_ARM_DECISION`; each asserts a refusal (the pin check is bypassed in the loader unit test by passing the matching digest of the bad bytes, so schema errors are reached) and never an empty mapping.
- Behaviour: `legacy_grants` fills and refuses as before; `legacy_window` true only for the four; `grants_explicitly` false for them; `edit` verifier never granted by any legacy entry (existing `test_a_legacy_window_never_becomes_an_edit_verification_window` kept).
- Source scan: AST scan of `src/` that no assignment or dict literal maps a legacy decision string ("412", "429", "439", "451") to a role string, and no `LEGACY_ARM_GRANTS` definition holds a literal.
- Import check in a subprocess (`-X faulthandler`, `-I`) with the file temporarily replaced under `.tmp/` copy: import raises, not an empty table.
- Packaging: the JSON is listed in package-data and resolves from the installed module path.

## Configuration impact

- **Changed:** the four legacy windows' `granted_roles` move from a source tuple table to a sha-pinned data file; the loader has no profile key, because these windows are byte-frozen overlays that cannot carry `granted_roles` (decision 530).
- **Unchanged:** every profile key, `primary_vlm_arm.granted_roles` for new windows (validated, required), call limits, models, devices, paths, timeouts, lifecycle. No new profile key, so no `config_effect_allowlist` row is expected.
- **Not configurable by design:** the four windows' grants are artifact-bound identity of closed, pre-registered runs; changing one means a new window with its own `granted_roles`, never an edit of the file (the pin test fails on any edit).

## Configuration audit (planned at Step 0; the final rows are in the Completion report)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Grants of windows 412/429/439/451 | pinned file `legacy_arm_grants.json` via `load_legacy_arm_grants` | sha256 pin, bounded JSON, closed schema, role and decision patterns | the four committed overlays (unchanged bytes) | override: a new window writes its own `granted_roles` (existing test); refusal: tamper, missing, schema cases (new) | artifact-bound |
| `LEGACY_ARM_GRANTS_SHA256` | none (identity of the approved file) | compared with the file bytes at import | n/a | pin test and flipped-byte refusal | artifact-bound |
| Schema string `r3-legacy-arm-grants-v1`, file name | none | exact match | n/a | wrong-schema refusal | protocol-bound |

## Steps (plan accepted by the PM as written; both judgement calls accepted)

1. Data file and loader: `legacy_arm_grants.json` (LF, sorted keys, sha `5a8d2966...6f6a`); `claude_settings.py` gets `LEGACY_ARM_GRANTS_{FILE,SCHEMA,SHA256,MAX_BYTES}`, `LegacyArmGrantsError`, `parse_legacy_arm_grants` (size, digest, bounded JSON, closed schema) and `read_legacy_arm_grants`; the literal table is deleted and `LEGACY_ARM_GRANTS` is `MappingProxyType(read_legacy_arm_grants())`.
   Parser helpers come from `job_manifest.py`, which is already in all four scope lists beside `json_depth.py`, so no list changes.
2. `pyproject.toml` package-data entry and `tests/unit/test_legacy_arm_grants_data.py` (57 tests). One reviewed row added to `tests/fixtures/r3_depth_inventory.json`: `test_closed_capability_inventory` demands a row for every `loads_bounded` call site and failed until then.
3. Checks, scope hashes, mutants, docs (below).

## Completion report

- **Work completed:** the four legacy windows' grants are read from the sha-pinned `src/image_correction/legacy_arm_grants.json` when `claude_settings` is imported. Roles, order, `legacy_window`, `grants_explicitly`, the placement-rule exemption (529) and the absence of the edit verifier are unchanged. `claude_arm_manifest.py` is untouched.
- **Result and evidence:**
  - New tests: 57 passed. Focused batch (28 files: the importers, `test_edit_arm_verifier.py` with the base-ledger pin, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the bound-scope and `le`-cap ratchets, digest pins, the four evidence-scope suites): 3461 passed, 4 skipped (Linux procfs, no project `.venv` in a worktree, ignored diagnostics, one documented bound), 1 failed (`test_closed_capability_inventory`; fixed by the depth-inventory row, then `test_json_depth.py` + `test_r3_depth_attempt2.py`: 195 passed).
  - Sweep: the full `rg -l "configs/" tests -g "test_*.py"` set (341 files, about 100k tests) was started and stopped at about 2% (hours of run time; processes stopped by PID, verified none left). Replaced by the subset that can reach the change: of those 341 files, the 49 that name `primary_vlm_arm`, `granted_roles`, `authorizing_decision`, `claude_settings`, `ClaudeSettings` or `overlays/`, minus the 28 files of the focused batch, plus six importers of the arm modules (42 + 6 = 48 files): 7817 passed, 0 failed. The other ~290 files of the configs set never touch a window or the Claude settings module: `not_run`, the Ubuntu CI of the push is the canonical full run.
  - `ruff check src tests scripts`: `All checks passed!`. `ruff format --check src tests scripts`: `1531 files already formatted`. `flake8 src tests`: exit 0, no output. `mypy --platform win32`: `Success: no issues found in 447 source files`. `mypy --platform linux`: `Success: no issues found in 447 source files`.
  - Mutants (scratch copy, unmutated baseline green): M1 digest check removed, M2 size bound flipped, M3 empty table on an unreadable file, M4 duplicate roles allowed, M5 a non-arm role accepted, M6 extra document keys allowed, M7 empty window table allowed: 7 of 7 killed.
- **Evidence scope hashes that moved (three-way proof):** old = scope hash over the base tree (current `src` with `claude_settings.py` restored by `git show af5c72c7:...` and no data file); new = scope hash over the worktree; diff = per-member SHA-256 comparison of every member of each scope: the member lists are equal and exactly one member differs, `claude_settings.py`. Computed with the modules' own functions (`.tmp/r3-legacy-grants/scope_hashes.py`; language data root = this worktree on both sides). No stored literal of these hashes exists in `src`, `tests` or `configs`: they are recomputed at run time, so any earlier report over these scopes is stale (the FLUX requalification needs a fresh run).

| Scope (function) | Members | Old | New |
|---|---|---|---|
| `flux2_private_http.IMPLEMENTATION_FILES` (`implementation_sha256()`) | 332 | `dc5dddea...a607` | `aded8b07...ff32` |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` (`_implementation_hash()`) | 332 | `f67c3ae3...4823` | `ea73440e...80b6` |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` | 332 | `43306e6d...295c` | `77f566f9...f9bf` |
| `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` | 333 | `97bd7734...1161` | `3edb0563...9e35` |
| `images_edit_served_evidence.GLOBAL_EDIT_IMPLEMENTATION_FILES` | 334 | `298cd7bf...80fa` | `1c823867...cd3f` |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (`_files_sha256`) | 332 | `613a2c0e...df29` | `8091384e...ae27` |

The data file is in no scope list; it is bound transitively because its digest is a literal in `claude_settings.py`. The scratch JSON with the full values is removed at cleanup; the PM can regenerate it with the script above.
- **Important changes and reasons:** see Steps. The 4096-byte limit is a parser bound; the file is under 1 KiB.
- **Problems, risks and remaining work:** (1) a bad file now fails `import image_correction.claude_settings` (intended; tested in a subprocess). (2) Wheel content is `not_run` (no build, no installs); the package-data entry is checked by a parse test only. (3) Evidence reports written before this change are stale for the six scopes above.
- **`not_run`:** wheel build; full suite (worktree rule); Windows+Ubuntu CI dispatch (PM).

### Research evidence

See the table at the top of this file (all source-verified at `af5c72c7`).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Grants of windows 412/429/439/451 | `legacy_arm_grants.json` via `read_legacy_arm_grants` | sha256 pin, 4096-byte bound, bounded JSON with duplicate-key and constant rejection, closed schema, `CLAUDE_ARM_DECISION` keys, distinct `ClaudeArmRole` values | the four committed overlays (bytes unchanged; they carry no `granted_roles`) | override: a new window writes `granted_roles` (`test_a_window_outside_the_file_keeps_the_roles_its_profile_wrote`, existing `test_a_legacy_windows_grants_are_fixed...`); refusal: tamper at 4 byte positions, re-encoded equal table, extra window, missing file, directory, oversize, 21 malformed documents, subprocess import with a tampered and a missing file | artifact-bound |
| `LEGACY_ARM_GRANTS_SHA256` | none (identity of the approved file) | compared with the bytes at import; independent test-held copy | n/a | `test_the_data_file_is_byte_identical_to_the_pinned_artifact`; flipped-byte refusal | artifact-bound |
| `LEGACY_ARM_GRANTS_SCHEMA`, `LEGACY_ARM_GRANTS_FILE` | none | exact match | n/a | wrong-schema and missing-schema refusals | protocol-bound |
| `LEGACY_ARM_GRANTS_MAX_BYTES` (4096) | none | size refused before hashing | n/a | `test_an_oversized_file_is_refused` | protocol-bound (parser bound, no deployment value) |
| Source table of window grants | removed | AST scan of all of `src/` finds no legacy decision mapped to a role; the module table is built by a call | n/a | `test_no_source_file_maps_a_legacy_window_to_a_role`, `test_the_scan_finds_a_planted_window_grant`, `test_the_module_table_is_built_by_a_call_not_a_literal` | n/a (literal deleted) |

No new profile key, so no `config_effect_allowlist` or `le`-cap row is needed (the ratchets pass).

## Handoff

- **Current status:** implemented, checked, docs updated; uncommitted in the worktree for the PM.
- **What was already done:** steps 1-3; changed files: `src/image_correction/claude_settings.py`, `src/image_correction/legacy_arm_grants.json` (new), `pyproject.toml`, `tests/unit/test_legacy_arm_grants_data.py` (new), `tests/fixtures/r3_depth_inventory.json`, `implementation-notes.md`, `docs/note/R3-haiku-primary-arm.md`, `configs/README.md`, this file.
- **What the next agent must do:** commit (PM); rerun the six evidence scopes' reports (FLUX requalification); batch the Ubuntu CI.
- **What must not be repeated:** the research, the focused batch, lint and mutants (each run once on these bytes); do not edit `claude_arm_manifest.py` or `legacy_arm_grants.json`.
