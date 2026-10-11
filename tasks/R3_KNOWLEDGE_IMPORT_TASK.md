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
  explicit `send_to_cloud: denied`). Ids are recomputed through `payload_identity`/`knowledge_payload_sha256`.
- New standalone modules; `cli.py` subcommand wiring is an optional PM follow-up. No parser calls in my modules
  (YAML via `wp8_contracts.load_strict_yaml`), keeping the closed inventory unchanged.

## Configuration impact

Profile `configs/knowledge-curator-import.example.yml` (section `knowledge_curator_import`), loaded with
`--profile`. Existing `knowledge.import_limits`, store limits (`max_records_per_transaction` 1000, `max_read_records`
10000, `record_scan_limit` 10000) and `knowledge.api` are reused; no new limit literal. The `.yml` extension keeps the
non-runtime file out of tests that glob `configs/**/*.yaml` for runtime keys.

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
`CLI="python -m image_correction.knowledge_curator_cli --config configs/dev.yaml --profile configs/knowledge-curator-import.example.yml"`.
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
- Profile uses `.yml` so config-glob tests (`*.yaml` runtime profiles) and the parser inventory stay unchanged.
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
