> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WINDOW-D7D8 review (Sonnet, single pass; decisions 112, 130, 364, 424, 425)

Delta `718408cd..c96c73f2`. Read-only except this file. Verdict: **READY** (no P0-P2; two P3 nonblocking).

## Checks run (once, same bytes)

- `test_slot` + `-n 2`, worktree `src` on `PYTHONPATH`, `ANTHROPIC_*` cleared: `tests/unit/test_external_embedding_probe.py`, `test_flux2_global_edit_qualification.py`, `test_images_edit_qualification.py` -> **166 passed in 84.86s**.
- No real `step.ps1` process ran (the three `claude.exe` hits are agent sessions whose prompts mention the name).
- Mutants (scratch copy, focused tests):
  - M1 `accepts_strength = "strength" in ...extension_fields` (D7 fix removed): **killed** (`test_the_real_plan_refuses_a_strength_for_the_global_projection`, `test_the_real_plan_never_demands_a_strength_for_the_global_projection[fields0]`). Tests fail without the change.
  - M2 drop `os.path.lexists(unresolved)` in `_new_output_directory`: **survived** (see P3-2).
- `ruff`/`mypy` not run by the reviewer (no concrete suspicion; author/PM own them).

## Findings

None at P0-P2.

**P3-1 (nonblocking, reasoned).** `external_embedding_probe.py:_persist` / `_remove_new_tree`: if `output.mkdir(parents=True)` or `os.open(..., O_EXCL)` fails with `FileExistsError` because another process created the same directory/file after the existence check, the `except OSError` path runs `path.unlink(missing_ok=True)` on a file this run did not create. Two concurrent probes to one `--output-dir` could make the loser delete the winner's `embedding-probe.json`. Needs two operators racing on the same new path; minimal fix: unlink only after a successful `os.open`.

**P3-2 (nonblocking, test gap).** The dangling-link branch (`os.path.lexists(unresolved)`, comment "also catches a dangling link") has no test; M2 survives. Tests cover `configs/`, `..`, `runs` root and an existing directory, not absolute/outside-root, drive/UNC or link/junction outputs; those rely on the shared `resolve_project_path` (rejects `..`, foreign drive, post-resolve escape, non-approved first component), which is sound by reading (`paths.py:61-104`) but not exercised through this command.

Observation (not a defect): `backend_revision` in the evidence is the profile's declared value, not something the response proves (the existing client design, same as the B3 launcher). The doc says "transport, identity and shape only"; it could say the revision is operator-declared.

## Coverage table

| Dimension | Result |
| --- | --- |
| D7 native route unchanged | Clean: `accepts_strength` only flips for `binds_flux_global_projection` (`mask_encoding none` + managed FLUX listener + `flux_global_edit`); native FLUX still demands a non-default float (`test_the_native_flux_route_keeps_demanding_a_non_default_strength`); caller strength on global still refused (`does not accept strength`, tested) |
| D7 tests fail without change | Clean (M1 killed); real plan, not the `_Plan` double |
| Evidence honesty | Clean: evidence built only from a real response (`_embedding_probe_evidence` / role variant: observed model, dimensions, batch, response digests; endpoint/protocol from the validated config); `verify_...` against the profile and the consumer reload of the persisted bytes must pass before success; role policy proves echo and distinct vectors; `probe_policy_unsupported` for other policies |
| Output-path containment | Clean by reading and tests: `paths.resolve(approved={"runs"})` after resolve; `..` / foreign drive / outside root / non-`runs` refused; existing dir, `runs` root and dangling link refused (`lexists`); `O_EXCL|O_NOFOLLOW`, mode 0600; `managed_local` -> `probe_not_external`. Gaps: P3-2 |
| Fail-closed on malformed responses | Clean: wrong model/dimension, un-echoed role, identical role vectors -> no file, no directory (parametrized test); size cap; `ValueError` -> `probe_evidence_invalid` |
| Credential exposure | Clean: key read via the secret loader only; error vocabulary is fixed codes (`OpenAIEmbeddingError.code` are static strings); `credential in model_dump_json()` guard tested with a key-spelling `backend_revision`; output has no key; I never opened `.secrets/` |
| Decision-315 literals | Clean: `EVIDENCE_FILENAME` protocol-bound, `EVIDENCE_PROJECT_DIRECTORY` safety-bound; probe text, endpoint, model, retries, limits all from the profile or CLI; no default `--probe-text`; no cap added |
| Failure cleanup | Clean except P3-1 |
| CLI | Clean: `--confirm-live` required; all `ValueError`/`OSError` families mapped to fixed JSON; `_require_project_environment` first |
| Docs match code | Clean: `knowledge-platform.md`, `scripts/README.md`, `configs/README.md`, note and `implementation-notes.md` agree with the code (policy to evidence revision, `runs/` only, new directory, no profile edit, placeholder digest accepted before the probe); live steps honestly `not_run` / unverified |
| Lifecycle | Clean: `with client:` closes the client; no process started by the command; reviewer started none |

READY
