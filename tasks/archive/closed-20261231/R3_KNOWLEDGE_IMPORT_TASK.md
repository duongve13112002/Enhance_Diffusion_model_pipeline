> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-IMPORT, attempt 1: curator import path for reference images (final report)

Role: `sonnet-kimport`, Developer (`sonnet-implementer-high`), Claude Sonnet 5.5, effort high (set by the brief).
Branch `r3-kimport-20261011`, worktree `.tmp/worktrees/r3-kimport`. Requirements: R-055, R-219, R-187, R-230, R-240;
decisions 155, 207, 223, 257, 226, 240. Nothing committed or pushed (PM stages). No evidence-hashed file edited
(`cli.py`, `config.py`, `knowledge_*`, `references.py` untouched), so there are no stale reports.

## Result

- `python -m image_correction.knowledge_curator_cli` with `import-folder`, `reimport`, `pending`, `decide`.
- Every imported record is a draft in `pending_review`; an input `approved` state is ignored and reported.
- Review, index build, wait and activate use the existing knowledge-v1 routes (SPA or API); steps below.
- 285-record set re-imported on a scratch store (copy deleted): 285 drafts, 39 image groups pending, approvals ignored
  278 (`claude-haiku-5-5-agent-review`) + 7 (`user-decision-238a`), 0 issues, second run 0 created / 285 unchanged.

## Research evidence

| Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|
| `knowledge_api.py` `JsonlContentValidator` (worktree HEAD) | raw | `POST /imports` takes draft + draft review only and refuses every `AssetPayload` | code inspection |
| `knowledge_import.py` `KnowledgeImportValidator.validate(jsonl, zip)` | raw | Bytes-detected PNG/JPEG/WebP vs declared type, single frame, decode, size/pixel limits, sha256, dedup, ZIP safety | code inspection |
| `knowledge_store.py` `import_validated(batch, actor_id, idempotency_key, expected_heads)` | raw | Materializes blobs, writes CREATE audit per record + IMPORT event, honours `max_records_per_transaction` | code inspection |
| `knowledge_api.py` review routes | raw | `GET /records/{id}` gives ETag; `POST /reviews/{version_id}/decisions` needs `If-Match`, body `{state, reason}`, current state `pending_review`; approval writes lifecycle `active`, `reviewed_by` = principal; refuses unresolved links | code inspection |
| `knowledge_index.py` admission | raw | Only active + approved records enter an index; assertion status `unverified` is refused | code inspection |
| `data/private/r3-e2e/knowledge-import/` (main checkout, read-only) | raw | 1 publisher + 11 concepts + 39 images x 7 records; all active/approved by agents; rights grant `index_text`, `use_as_editor_input` only | experiment |
| `tests/unit/test_json_depth.py::test_closed_capability_inventory` | raw | Any new `yaml.load`/`json.loads`/`response.json()` in `src/image_correction` fails it | experiment (it failed once, fixed) |
| `tests/unit/test_knowledge_index.py` | raw | Pattern for `ConcreteKnowledgeProductionService` with a labelled embedding double | code inspection |
| Code-level licence allowlist | - | None exists in this tree (collector lives outside); the profile implements R-230/R-240 | code inspection |

## Design choice

- **Import is store-direct, not API.** The API refuses assets, and a second validator would drift. The CLI stages a
  JSONL + ZIP, runs the same `KnowledgeImportValidator`, reconciles against store heads (identical record skipped,
  differing record at the same id fails), then calls `KnowledgeStore.import_validated`. Chunks follow image groups
  under `max_records_per_transaction`. Audit trail equals the API's (CREATE per record + IMPORT event).
- **Review reuses the real ASGI app in process.** `decide` calls `GET /records/{id}` and
  `POST /reviews/{version_id}/decisions` with `If-Match`, so ETag, link resolution, audit and state machine are the
  API's. Reason: the SPA shows one card per record (7+ per image); the CLI adds bulk-by-image only.
- **Identity gate** (`check_curator_identity`): id must be in profile `curator_ids`, not the importer, not an author of
  the target records, not agent-looking (token + substring lists, profile regexes); `decide` needs a TTY plus a typed
  confirmation of the id. It is a technical guard; it cannot prove a human typed the id.
- **Re-import** neutralizes records: lifecycle draft, review pending, `created_by/at` = importer, assertion
  `reviewed_by/at` cleared, provenance rewritten (`curator_reimport`, no agent attestation; text cites the original
  activity, agent and payload sha for audit), rights/transfer rebuilt from the profile (cloud grant replaced by an
  explicit `send_to_cloud: denied`). Record and version ids are kept from the source records; only `payload_sha256` is recomputed through `knowledge_payload_sha256` (corrected in attempt 2).
- New standalone modules; `cli.py` subcommand wiring is an optional PM follow-up. No parser calls in my modules
  (YAML via `wp8_contracts.load_strict_yaml`), keeping the closed inventory unchanged.

## Configuration impact

Profile `configs/knowledge-curator-import.example.yaml` (section `knowledge_curator_import`), loaded with
`--profile`. Existing `knowledge.import_limits`, store limits (`max_records_per_transaction` 1000, `max_read_records`
10000, `record_scan_limit` 10000) and `knowledge.api` are reused; no new limit literal. (Attempt 1 used a `.yml` extension to dodge the runtime-profile globs; attempt 2 F4 renamed it to `.yaml` and
registers it in `tests/support/tracked_profiles.py`.)

## Configuration audit

| Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `schema_version` | exact match | example profile | profile validation test | protocol-bound |
| `importer_id` | registry id; never a curator | example | gate refuses importer; profile test | configurable |
| `curator_ids` | non-empty allowlist, registry ids | example | unlisted/agent-id matrix | configurable |
| `refused_identity_patterns` | compiled regexes | example (`[]`) | pattern test | configurable |
| `domain`, `concept_kind`, `asset_roles` | enums | example | profile override test | configurable |
| `assertion_status` | enum, `unverified` refused | example | drafts-only property, profile test | configurable |
| `selector`, `applicability_facet` | enum/registry | example | record-set build test | configurable |
| `source_title_template` | placeholder allowlist | example | template test | configurable |
| `transfer_allowed_properties` | enum set; standard prohibitions always added | example | record-set build test | configurable |
| `aliases_separator`, `catalogue_filename` | single char / safe name | example | alias + traversal tests | configurable |
| `max_catalogue_bytes`, `max_rows` | positive ints | example | bounds tests | configurable |
| `staging_dir` | contained in project root | example | outside-root refusal test | configurable |
| `licenses.<id>` | fail-closed; actions never include `send_to_cloud` | example (CC0, CC-BY, CC-BY-SA) | unknown licence, per-licence mapping | configurable |
| `publishers.<host>`, `default_publisher` | host match; unknown host refused | example | publisher tests | configurable |
| Import/store limits | existing `knowledge.import_limits`, store limits | `configs/dev.yaml` | image failure tests (oversize, animated, non-image) | configurable (reused) |
| `4_096` path length in `_safe_relative_file` | parser bound | source | traversal matrix | protocol-bound |
| `_AGENT_TOKENS`, `_AGENT_SUBSTRINGS` | refuse agent ids | source | gate matrix, M6 | safety-bound |
| `_IN_PROCESS_BASE_URL` (`http://curator.invalid`) | syntactic base URL for ASGI transport | source | decide tests | protocol-bound |
| ZIP overhead and id digest lengths | derive from the format | source | chunk planner tests | protocol-bound / artifact-bound |
| `send_to_cloud: DENIED` | always written | source | M1 | safety-bound |
| Test fixtures (sizes, colours, ids) | - | tests | - | test-only |

No literal is classed `defect`.

## Tests (CPU, tiny synthetic images)

- `tests/unit/test_knowledge_curator_import.py`: 60 passed, 1 skipped.
- `tests/unit/test_knowledge_curator_review.py`: 31 passed.
- Coverage: CSV (missing/unknown/duplicate columns, duplicate file, unknown licence, traversal, malformed, empty,
  control chars, bounds); images (non-image bytes, oversize, animated); licence mapping; idempotent re-import;
  dry-run; conflicts; chunking; 285-style re-import on a fixture subset (approvals stripped and reported,
  provenance rewritten, cloud grant replaced); Hypothesis drafts-only property (no imported record is approved or
  active; `max_examples` 40/25); identity gate matrix; CLI import/pending/decide/reject; `decide_records` API refusal;
  async E2E import -> approve (curator) -> build -> wait -> activate -> retrieval returns only
  `<corgi asset id>:illustration`, binding ACCEPTED.
- Delta + guard run: `test_json_depth` etc. 239 passed, 1 skipped; config-scan and inventory guards
  (`test_images_edit_mock_isolation`, `test_missing_object_placement`, `test_vlm_diagnostic_config`,
  `test_json_depth`) 3813 passed; scope scans (`test_auto_reference_reader_inventory`, `test_evidence_hash_scopes`,
  `test_powershell_path_transport`, `test_r3_precision_a2_fix1`, `test_sqlite_driver`, `test_weellm_runtime_pin`,
  `test_wp12_outbound_tls`) 522 passed, 9 skipped.

Static checks on the six changed Python files:

```
ruff check src tests            -> All checks passed!
ruff format --check <6 files>   -> 6 files already formatted
flake8 <6 files>                -> (no output, exit 0)
mypy --platform win32           -> Success: no issues found in 256 source files
mypy --platform linux           -> Success: no issues found in 256 source files
```

## Mutants (9, copied allowlisted tree, focused tests, `-n 2`)

| Mutant | Result | Killed by |
|---|---|---|
| M1 cloud denial removed | killed | `test_example_profile_loads_and_never_grants_cloud` |
| M2 reimport keeps review state | killed | `test_reimport_strips_every_approval_and_reports_them`, drafts-only property |
| M3 assertion reviewer kept | killed | `test_reimport_strips_every_approval_and_reports_them` |
| M4 `..` allowed in file path | killed | `test_path_traversal_and_unsafe_names_are_refused[../x.png]` |
| M5 curator allowlist dropped | killed | identity gate matrix |
| M6 agent tokens ignored | killed | `...refuses_listed_but_agent_looking_ids[curator-gpt]` |
| M7 duplicate-file check case-sensitive | killed | `test_duplicate_file_is_refused_ignoring_case_and_dot_forms` |
| M8 dry-run commits | killed | `test_dry_run_validates_everything_and_writes_nothing` |
| M9 self-review allowed | killed | `test_identity_gate_refuses_record_authors_and_profile_patterns` |

## User step-by-step

Paths are project-relative; use your knowledge profile (here `configs/dev.yaml`) as `--config`. Define
`CLI="python -m image_correction.knowledge_curator_cli --config configs/dev.yaml --profile configs/knowledge-curator-import.example.yaml"`.
Copy the example profile first and edit licences, publishers and `curator_ids` (your human id, e.g. `local-curator`,
the dev `development_actor_id`).

1. **Prepare input.** One folder with the images (sub-folders per concept allowed) and `catalogue.csv` with columns
   exactly `file, concept, aliases, source_url, author, license` (aliases separated by `|`). `file` is relative to the
   folder; `..`, absolute paths and duplicates are refused. The licence must be in the profile.
2. **Dry run.** `$CLI import-folder --source <folder> --dry-run --report .tmp/import-report.json`. Fix every issue
   listed. Nothing is written.
3. **Import.** Same command without `--dry-run`. Records are stored as draft / pending review. Re-running is idempotent.
   To re-import the 285 set: `$CLI reimport --jsonl data/private/r3-e2e/knowledge-import/knowledge-import.jsonl
   --archive data/private/r3-e2e/knowledge-import/knowledge-assets.zip` (dry run first). Earlier agent approvals are
   discarded and listed in the report.
4. **List pending.** `$CLI pending` (or `--json`): one line per image with concept, licence, source URL, record count.
5. **Review.** Either:
   - CLI (bulk by image): `$CLI decide --curator local-curator --group <asset id> --approve` (or `--reject --reason
     "..."`). Needs a terminal; type your curator id to confirm. Approving also approves the shared concept and
     publisher the image needs; rejecting never rejects shared records. Agent-looking ids and the importer are refused.
   - SPA (`/reviews`): one card per record; approve each record of the image.
6. **Index (SPA `/index`, or API).** With `knowledge.api.enable_index: true`: `GET /knowledge-v1/index/status`;
   `POST /knowledge-v1/index/builds` with `Idempotency-Key`; poll status until `state` is `ready`; then
   `POST /knowledge-v1/index/builds/{buildId}/activate` with `If-Match: <status etag>`. Only active + approved
   records are indexed, so unreviewed drafts are never retrievable.
7. **Check.** `POST /knowledge-v1/retrieval` returns only approved assets (candidate id `<asset id>:illustration`).

## PM decisions pending user review

- Assertion `status` defaults to `user_approved` with `reviewed_by/at` cleared (the index refuses `unverified`;
  approval keeps the payload unchanged). Alternative: add a status transition on approval (needs a `knowledge_*` edit).
- No code-level licence allowlist existed; the profile implements R-230/R-240 and must be reviewed by the user.
- Dev loopback authorizer: `decide` uses a fixed principal from `--curator`; the real identity guarantee comes from
  the TTY + typed confirmation and the allowlist, not authentication. A gateway-authenticated flow is the SPA path.
- `GET /reviews` lists only the first page, so `pending` reads the store directly.
- `_require_project_environment` was not reused (CLI is project-root scoped through `resolve_project_root`).
- (Superseded by attempt 2 F4: the profile is now `.yaml` and explicitly registered.)
- Re-import provenance text names the original agent for audit; it is not an attestation.
- Optional follow-up: wire the commands into `cli.py` (evidence-hashed; stale reports must be listed first).

## not_run

- Symlink escape test: skipped on this Windows host (`symbolic links are not available`); the containment check is
  covered by the traversal and outside-root tests only.
- Full test suite (Ubuntu CI is canonical); Linux execution of the new tests; GPU/live VLM/embedding services.
- Real embedding model retrieval (E2E uses a labelled test-double embedding client).
- Real-set `decide`/index build on the 285 records (needs the user's terminal and approval).

## Handoff

- **Current status:** implementation, tests, lint, mypy (win32 + linux) and 9 mutants done; uncommitted in the worktree.
  `tools/agent-workflow/TASK_WFTOOLS3.md` shows modified in `git status`; it is not mine.
- **What was already done:** three modules, one profile, two test files plus helpers, scratch removed, no processes left.
- **What the next agent must do:** review the diff once (single pass); PM stages and commits, decides the pending items
  above, optionally wires `cli.py`, and does the docs update at acceptance (README/`docs/knowledge-platform.md`).
- **What must not be repeated:** the parser-inventory and `*.yaml` config-glob failures (already fixed); re-running the
  mutant set unless the changed lines move; copying the 285 set into the repo.

# Attempt 2: terminal decision gate, licence allowlist, `.yaml` profile (final report)

Role `sonnet-kimport2` (Developer, Claude Sonnet 5.5, effort high). Requirements R-029, R-230, R-240; decisions 238, 240, 257, 267.
Uncommitted in the worktree. No git writes, no GPU, no network, no model calls, `.secrets/` never opened (tests use a temp secrets root).

## Findings

| Id | Sev | Outcome | Evidence |
| --- | --- | --- | --- |
| F1 | P1 | Fixed | `decide` runs only in a development-mode knowledge profile (`trusted_gateway_required` false, `development_actor_id` set) and only for `--curator == development_actor_id`. New `knowledge_curator_pin.py` (scrypt PIN vault); new `set-pin`; `decide` reads the PIN with `getpass` from a real console, constant-time compare, bounded attempts, then locked. The TTY/confirm injection moved from public `main()` to private `_main(argv, *, console, pin_cost)`. Every CLI decision carries the reason marker `CLI_DECISION_MARKER` and `reviewed_by = curator id`. Tests: `test_knowledge_curator_pin.py`, gate tests in `test_knowledge_curator_review.py`. |
| F2 | P2 | Patch delivered, **not applied** | The approval route is in `knowledge_api.py`, which is in four hash scopes (`flux2_private_http.py:334`, `gemini_reference_smoke.py:273`, `images_edit_served_evidence.py:334`, `qwen21_qualification.py:447`). Editing it would stale those qualification reports, so per the brief I stopped. The verified delta is `tasks/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff` (`git apply --check` ok; tested in scratch: importer writes `unverified`, approval stamps `user_approved` + `reviewed_by/at` with a new nested `version_id`/`revision_of`, re-import after approval stays idempotent, index still refuses unverified). Until applied, the worktree keeps `assertion_status: user_approved`. Applying only the API half is safe; applying only the import half would break retrieval. |
| F3 | P2 | Fixed | `knowledge_curator_import._check_license_family`: ids restricted to CC0-1.0 and CC BY / CC BY-SA 2.0, 2.5, 3.0, 4.0 (ports only for 2.0, 2.5, 3.0); public-domain marks, NC and ND refused. Example profile updated. Hypothesis property test on the id grammar plus explicit refusal tests. |
| F4 | P2 | Fixed | Profile renamed to `configs/knowledge-curator-import.example.yaml`. Registered with a reason in `tests/support/tracked_profiles.py` (`NON_RUNTIME_TRACKED_PROFILES`, `is_non_runtime`), used by five config-scan sites in four test files, and in the skip set of `test_vlm_diagnostic_config.py`. |
| F5 | P3 | Fixed | `duplicate_of_existing_asset` test; Windows junction fallback in the containment test; `_require_drafts_only` called in `execute_import` (+ test); attempt-1 claim corrected: the code **keeps** the source `record_id`/`version_id`; only `payload_sha256` is recomputed. |

Sibling bypasses probed (bug class: "an agent obtains an approval"): PIN via argv (`--pin` is an unknown argument), environment variables, stdin pipe (not a console), injection through public `main` (signature is `["argv"]`), gateway profile, profile listing extra curator ids, agent-looking id written into both the profile and the config, missing PIN file, wrong-PIN lockout then right PIN, reject without a reason (refused before any prompt), `set-pin` by an agent id / unlisted id / non-interactive, replacing the PIN without the current one. All refuse with no store change.

## User step-by-step (changes to attempt 1)

- Step 0 (new, **you only**, in your own terminal; agents never run it): `$CLI set-pin --curator local-curator`. It asks for a PIN twice (at least `pin_min_length` characters, typed hidden) and stores a salted scrypt hash in `.secrets/curator-pin`. Changing it requires the current PIN.
- Step 5, CLI review: `$CLI decide --curator local-curator --group <asset id> --approve` (or `--reject --reason "..."`). It works only with the dev knowledge profile and `--curator` equal to its `development_actor_id`, needs a real terminal, and asks for the PIN.
- After `pin_max_attempts` wrong PINs it locks. To unlock, delete `.secrets/curator-pin.attempt-*` yourself.
- The profile is now `configs/knowledge-curator-import.example.yaml` (copy it before editing). The SPA `/reviews` path is unchanged.

## Configuration impact and audit (attempt-2 rows; attempt-1 rows stay valid)

| Value | Config path | Validation | Example | Override / failure test | Class |
| --- | --- | --- | --- | --- | --- |
| PIN file | `knowledge_curator_import.pin_file` | `.secrets/<name>` only, no sub-dir, no `..`, no absolute path; `SecretLoader` containment | `.secrets/curator-pin` | `test_pin_attempt_limit_min_length_and_file_come_from_the_profile`; bad paths in `test_invalid_pin_profile_settings_are_refused` | configurable |
| Attempts | `...pin_max_attempts` | int 1..10, bool refused | 5 | same override test (limit 1); 0, 11, `True` refused | configurable |
| Min PIN length | `...pin_min_length` | int 6..64 | 8 | override 6; 5 and 65 refused | configurable |
| Missing `pin_*` | same | required, no default | n/a | `test_pin_profile_settings_have_no_hidden_default` | configurable |
| Licence ids / flags | `...licenses` | R-230 families only (`_check_license_family`) | CC0-1.0, CC BY/BY-SA 2.0-4.0 | licence tests (accepted families, refused NC/ND/PD, Hypothesis grammar) | configurable |
| Dev-mode gate | `knowledge.api.trusted_gateway_required`, `development_actor_id` | existing config validator + `_require_development_profile` | dev config | gateway / actor / agent-written-id tests | safety-bound |
| scrypt N=2**17, r=8, p=1 | `knowledge_curator_pin.py` constants | n/a | n/a | default-cost `set-pin` test checks `$131072$8$1$`; the `pin_cost` seam exists only in `_main`, for tests | safety-bound |
| dklen 32, salt 16 bytes, parser bounds, `_SLOT_SUFFIX`, `PIN_FILE_PATTERN` | constants | parser tests | n/a | pin tests | protocol-bound |
| `PIN_FORMAT` | constant | format parse tests | n/a | pin tests | artifact-bound |
| `pin_*` floors and ceilings (1..10, 6..64) | constants in the profile model | boundary tests | n/a | as above | safety-bound |
| `CLI_DECISION_MARKER`, `_REASON_MAX_CHARS=4096` | `knowledge_curator_review.py` | `test_reject_needs_the_curators_own_reason_before_any_pin_prompt` | n/a | same | protocol-bound |
| `NON_RUNTIME_TRACKED_PROFILES` | `tests/support/tracked_profiles.py` | registry-load test | n/a | scan tests | test-only |
| `assertion_status` | `...assertion_status` | refuses `unverified` | `user_approved` | unchanged until the F2 patch (the patch makes it `unverified`) | configurable |
| `CHEAP_PIN_COST`, `TEST_PIN` | `tests/knowledge_curator_support.py` | n/a | n/a | n/a | test-only |

No `defect` literals remain.

## Tests

| File | Collected | Result |
| --- | --- | --- |
| `test_knowledge_curator_pin.py` (vault, slots, lockout, permissions, Hypothesis on PIN/attempt logic) | 52 | 50 passed, 2 skipped (POSIX mode bits; symlinks) |
| `test_knowledge_curator_import.py` (+ licence, Hypothesis, junction, duplicate, drafts-only, registry) | 108 | pass, 1 skipped (symlinks) |
| `test_knowledge_curator_review.py` (+ gate/PIN/audit tests) | 57 | pass |
| Config-scan neighbours (`test_config`, `test_vlm_diagnostic_config`, `test_editor_route_profiles`, `test_images_edit_mock_isolation`, `test_missing_object_placement`) | n/a | pass |

Combined focused run (`test_slot.py`, `-n 2`): **4101 passed, 3 skipped** in 121.8 s.
Lint, run once on the changed files:
- `ruff check` -> `All checks passed!`
- `ruff format --check` -> `14 files already formatted`
- `flake8` -> no output
- `mypy` (strict, `src/image_correction`) -> `Success: no issues found in 257 source files` (the linux platform setting was also clean earlier in the session)

## Mutants (10, copied allowlisted tree, focused tests, `-n 2`, serial)

| Mutant | Result | Killed by |
| --- | --- | --- |
| M1 gateway clause removed (`trusted_gateway_required or ...`) | survived, **equivalent** | Config validation already rejects `trusted_gateway_required` together with a `development_actor_id`, so the clause is unreachable with a valid profile. The gateway test asserts the refusal for both shapes; the clause stays as defence in depth. |
| M2 `--curator == development_actor_id` check off | killed | dev-actor-only test |
| M3 PIN always accepted | killed | wrong-PIN lockout test |
| M4 attempt budget `range(n)` -> `range(n + 1)` | killed | attempt-limit tests |
| M5 attempt slot not reserved before compare | killed | pin crash/lock tests |
| M6 licence family check off | killed | licence tests |
| M7 drafts-only call removed | killed | drafts-only test |
| M8 audit marker dropped | killed | audit marker / reject tests |
| M9 PIN file permissions not restricted | killed | pin permission test |
| M10 blank reject reason allowed | killed | reject-reason test |

An earlier M4 variant (`failed > max`) was equivalent because the slot reservation enforces the budget; it was replaced as above.

## Residual risks

- An agent running as the **same OS account** can create a PIN file before the user does, delete attempt slots, or edit its own profile and curator ids. The mitigation is process, not code: agents never run `set-pin` (PM rule); the user sets the PIN first.
- Library calls (`build_review_app`, `decide_records`) bypass the CLI; the dev loopback authorizer lets any loopback process act as `development_actor_id`. The CLI gate is not an authentication boundary against code running as the user.
- Anyone who can read the hash file can brute-force it offline; scrypt slows this, a short PIN does not stop it.
- A PTY/ConPTY passes `isatty` but still needs the PIN.
- Unlock is manual, and a crash during a comparison counts as a failed attempt.

## PM decisions pending user review

- F2 patch: apply `tasks/R3_KNOWLEDGE_IMPORT_F2_PATCH.diff` (the 4 hash-scoped files go stale; regenerate their reports) or keep the `user_approved` labels.
- The port list for CC BY 2.0/2.5/3.0 jurisdictions is an assumption (flagged in the profile); confirm with the user.
- PIN residuals above; the rule "agents never run `set-pin`" belongs in the PM policy.
- `GET /reviews` lists only the first page (unchanged from attempt 1).

## not_run

- Full suite (Ubuntu CI is canonical); Linux execution of the PIN tests (POSIX mode bits, symlink, real PTY); mypy on the tests; Hypothesis `explore` profile; live `set-pin` / `decide` on a real console; real-set approval of the 285 records.

## Handoff

- **Current status:** F1, F3, F4, F5 done; F2 delivered as a verified patch, not applied. All checks above are green; uncommitted in the worktree (`tools/agent-workflow/TASK_WFTOOLS3.md` shows modified and is not mine). Scratch `.tmp/kimport2/` removed.
- **What was already done:** new `knowledge_curator_pin.py`; changes to `knowledge_curator_cli.py`, `knowledge_curator_review.py`, `knowledge_curator_import.py`; renamed `.yaml` profile; tracked-profile registry; new and updated tests; this report; the F2 patch file.
- **What the next agent must do:** one single-pass review of the delta; PM stages and commits, decides the F2 patch and the profile port list, adds the "agents never run `set-pin`" rule to the PM policy, and does the docs update once at acceptance; the user runs `set-pin` and the review.
- **What must not be repeated:** the config-scan registration (done); mutant replays unless the changed lines move; any edit to `knowledge_api.py` without listing the four hash-scoped files; running `set-pin` or opening `.secrets/` from an agent session.
