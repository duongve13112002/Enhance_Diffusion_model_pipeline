> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-IMPORT a1 review (single pass, decision 112)

Reviewer `opus-review-kimport`, QA (`opus-qa-high`), Claude Opus 5.5, effort high. Diff `fc8e4e59..f25501eb`.
No git writes, GPU, network or provider calls; `.secrets/` and `data/private/` not opened.

## Verdict

**Returned: one P1 blocks (F1), plus one P2 (F2).** The import side holds up: drafts only, containment,
fail-closed licences, hash binding, idempotency. The `decide` command is the problem: it adds an approval path
that skips the gateway authentication the knowledge API requires.

## Findings

### F1 (P1, reproduced): `decide` approves without authentication under a trusted-gateway profile

- Where: `knowledge_curator_review.py:223-255` (`build_review_app` forces `trusted_gateway_required: False`
  and installs `_FixedPrincipal(curator_id)`). `knowledge_curator_cli.py:232-249` (public `main()` accepts
  `is_interactive` and `confirm` callables). `knowledge_curator_import.py:255-275` (any profile under `configs/`
  supplies `curator_ids`).
- Probe 1: run `_import_two`, then rewrite the knowledge profile to `trusted_gateway_required: true`,
  `development_actor_id: null` (this validates; it is the mode of `configs/services/knowledge.example.yaml`). Then
  `main([... "decide", "--curator", "local-curator", "--group", <corgi>, "--approve"], is_interactive=lambda: True,
  confirm=lambda p: "local-curator")`.
  Observed: exit 0. 9 records are `active/approved` with `reviewed_by = local-curator`. No TTY and no human were
  involved.
- Probe 2: an agent writes `configs/agent-own.yml` (a copy of the example with `curator_ids: [mary]`) and runs
  `decide --curator mary` with the same injection. Observed: exit 0, the records are approved.
- Expected: an agent process cannot record a human approval through a supported tool. In particular, a profile that
  requires the trusted gateway cannot be approved without it. The user rule is "the agent never approves; the user
  approves in the curator SPA" (decisions 238, 240, 257).
- Impact: the audit shows a human `reviewed_by` with no human decision behind it. The next index build that the user
  activates (`knowledge_index.py:803-807` admits exactly these records) makes them retrievable. That is a path to
  retrieval without a human decision. On Linux a pseudo-terminal (`script -qc ... /dev/null`) also passes the
  `isatty` check; that was reasoned, not run on Windows.
- Baseline: the existing dev path (`knowledge_server.py:96-110`, `DevelopmentLoopbackAuthorizer`) already lets any
  loopback process act as `development_actor_id`. In dev mode the CLI therefore adds little. It adds new reach in two
  ways: it works in gateway mode, and it mints any id listed in any `configs/` profile instead of the one configured
  `development_actor_id`.
- Minimal fix. Recommendation: **restrict, else remove**.
  1. `decide` refuses unless the knowledge profile is in development mode: `api.trusted_gateway_required is False`
     and `api.development_actor_id is not None`. It also requires `--curator == api.development_actor_id`, which gives
     parity with the loopback authorizer and mints no new identity.
  2. Move the `is_interactive`/`confirm` injection out of the public `main()` into a private, test-only seam.
  3. Add refusal tests for a gateway profile and for a curator id that differs from `development_actor_id`.
  - Alternative: drop `decide` and document the SPA steps only, which is the user's stated venue. Any production
    approval needs the gateway-authenticated SPA. User decision; record it in STATUS.

### F2 (P2, reproduced): the example licence allowlist does not implement R-230

- Where: `configs/knowledge-curator-import.example.yml:39-81`.
- Probe: `parse_catalogue` gives `unknown_license` for `CC-BY-2.5` and `CC-BY-SA-2.5`. It does the same for the
  jurisdiction port `CC-BY-SA-3.0-DE`, and correctly for `PDM-1.0`.
- Expected: R-230 (`tasks/REQUIREMENTS.md:306`) requires CC0-1.0 and CC BY / BY-SA 2.0, **2.5**, 3.0 and 4.0, with
  allowlisted jurisdiction ports. Public domain is excluded and NC/ND are never allowed.
- Impact: a correctly licensed CC BY-SA 2.5 Commons image is refused. This fails closed (no over-grant), but it
  contradicts the user's allowlist, and the task file presents the profile as the R-230 implementation.
- Minimal fix: add the 2.5 rows. Add the approved port rows, or list ports as an open user question. Extend
  `test_every_allowlisted_licence_maps_without_cloud_grant` to assert the R-230 set.

### Nonblocking (P3 / residual, PM decision)

- **P3 assertion label.** Imported assertions carry `status: user_approved` with no `reviewed_by`
  (`knowledge_curator_import.py:874`, `:1024`) before any human decision.
  - There is no retrieval or display path to "approved": the index admits only `active + approved` records and joins
    only within them (`knowledge_index.py:380-384, 803-807`). The SPA shows the record `review` state; no frontend
    code reads assertion status values.
  - The label is still misleading at rest, and it stays without a reviewer after approval. Options: keep it as the
    logged PM decision; or (cleaner, needs a `knowledge_*` edit) the approval route sets the assertion
    status/reviewer, or the index requires `reviewed_by` on `user_approved` assertions.
- **P3 `.yml` exception.** This is legitimate for a non-runtime file (the scans assert runtime keys, e.g.
  `tests/unit/test_config.py:1845`), and it is stated in the profile header. Gap: nothing stops a *runtime*
  profile saved as `.yml` from escaping all `configs/**/*.yaml` scans, because the loader does not check the suffix.
  Suggest a guard test: every `configs/**/*.yml` must appear in a registered non-runtime list (today, only this file).
- **P3 defence in depth.** `execute_import` (`knowledge_curator_import.py:1280`) is public and does not assert that
  each planned record is `draft/pending_review` with `created_by == importer_id`. The invariant holds by
  construction today; one assert makes it structural.
- **P3 NC/ND not refused in code.** R-230 says "NC/ND never", but a user profile can add `CC-BY-NC-4.0`. Suggest a
  safety-bound refusal of NC/ND/PDM ids in `LicenseRule`/`validate_licenses`.
- **Doc nit (PM at integration).** The task file says re-import ids are "recomputed through `payload_identity`".
  The code keeps the source `record_id`/`version_id` (`:994-997`); only `payload_sha256` is recomputed.

## Coverage

| Dimension | Result |
|---|---|
| Drafts-only / no agent approval on import | Clean. `draft_record` and `neutralize_records` force draft/pending, `created_by = importer`. Store heads equal to the plan are skipped, differing ones refused (`:1377-1426`). Approved records survive re-import (`test_reimport_after_curator_approval...`). |
| Approval / identity (`decide`) | **F1.** String gate itself is sound: exact allowlist match refuses case, NFKC and fullwidth variants, U+2010 and zero-width variants (probe). Agent tokens and record authors are refused. |
| Retrieval before a human decision | Only via F1. Index admission is `active + approved` only. |
| Import validation, paths | Clean. `_safe_relative_file` refuses `..`, absolute, drive, UNC, backslash and empty segments. `resolve(strict=True)` plus `is_relative_to(source_root)` catches symlink and junction escapes. Source, catalogue and staging dirs are project-contained (`paths.py:61-104`). Duplicate files are caught ignoring case. Windows trailing-dot aliases fall into the same-bytes grouping (fail-closed). |
| CSV columns | Clean. Exact set; missing, unknown and duplicate columns are refused. Header whitespace is stripped, case-sensitive. |
| Licence allowlist | Fail-closed (empty `licenses` is refused, `min_length=1`; an unknown licence is an issue; `send_to_cloud` can never be granted and is always written as denied). **F2** for content. |
| Hash binding | Clean. Bytes are re-hashed at staging (`:566`, `:1267`); the real `KnowledgeImportValidator` re-validates the staged ZIP against the record sha. |
| Idempotency / partial failure | Clean. Identical heads are skipped. A failed later chunk leaves committed drafts that the next run skips. |
| Configuration audit | Rows present and validated. Literals are classified. Profile overrides are tested. `.yml` is P3. |
| Lifecycle / cleanup | Clean. The staging tempdir is removed in `finally`; the ASGI client is closed by `async with`; no servers. |
| Security / secrets | No credential use. The report path is user-chosen and project-contained (no finding). |
| Tests / mutants | Adequate for import. They miss gateway-mode and own-profile refusal (F1) and the R-230 set (F2). |
| Docs | Deferred to acceptance per decision 113; one nit above. |

## Probes and tests run

All runs used a copied allowlisted tree (`src tests prompts configs contracts scripts` plus `pyproject.toml`) with
`PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted to be the copied `src`. Every
command went through `test_slot.py`.

- Delta tests (once, `-n 2`): `test_knowledge_curator_import.py` and `test_knowledge_curator_review.py` gave
  **91 passed, 1 skipped** (the symlink test; Windows host). This matches the author.
- Reviewer probes (`tests/unit/test_review_kimport_probes.py`, scratch only, deleted): 11 passed, with the outcomes
  quoted under F1 and F2 and the identity variants listed in Coverage.

## Mutants

| Mutant | Target | Result |
|---|---|---|
| M2 (author's, sampled) | re-import keeps the source lifecycle/review | killed (`-k "reimport or property"`, 1 failed) |
| R1 | `execute_import` ignores preflight conflicts (`:1306`) | killed (`-k "conflict or idempotent"`) |
| R2 | `decide --reject` also rejects shared records (`cli.py:186`) | killed (`-k reject`) |
| R3 | `decide` TTY check removed (`cli.py:212`) | killed (`-k decide`) |

The source was restored after each mutant, and the copied tree was confirmed byte-identical before deletion.

## not_run

- `ruff`/`mypy`/`flake8`/`ruff format --check`: superseded by the author's runs (decision 111); no suspicion.
- The author's other 8 mutants: sampled 1, per decision 110.
- The Linux pseudo-terminal bypass (`script`): reasoned only; no Linux host.
- Hypothesis `explore` profile: not run. The planner properties are construction-bound, and the risk is in F1, which
  is not a parser.
- Full suite, GPU, live services: out of scope.

## Cleanup

`.tmp/review-kimport/` (24 MB, no reparse points) was deleted. No processes were left running. The only file I
created is this one. `tools/agent-workflow/TASK_WFTOOLS3.md` shows as modified in `git status`; that was already the
case and is not mine.

## Handoff

- **Current status:** review done; returned on F1 (P1) and F2 (P2).
- **What was already done:** single-pass review of all dimensions, 2 bypass probes, licence and identity probes,
  delta tests, 4 mutants.
- **What the next agent must do:** fix F1 (restrict to dev-mode parity and move the injection to a test-only seam,
  or remove `decide`; the user decides) and F2 (R-230 rows and test) in one attempt. The PM logs the P3 items or
  folds them in.
- **What must not be repeated:** the full delta test run and these probes. Re-review covers only the F1/F2 delta
  and gateway-mode refusal tests.
