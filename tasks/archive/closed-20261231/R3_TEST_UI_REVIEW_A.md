> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3_TEST_UI review A: service, authorization, evidence (R-267, R-261; decisions 542, 567, 568)

Reviewer: Sonnet 5.5, single pass (decision 112), read-only. Diff `20d1f568..cca0c299` in `.tmp/worktrees/r3-test-ui`. Service side only; the UI package and flows are review B's.

## Verdict: FAIL (1 x P1 evidence claim and pin, 2 x P2, 5 x P3)

Nothing wrong with authorization or the hold logic itself. The failure is the evidence statement: the author reports "the four qualified manifests did not move", and that is false at this head. The edit client's identity binding is also too weak to detect a substituted backend.

## Findings index

### F1 (P1) The qualified-manifest digests moved; the author's "did not move" is wrong, and nothing in the diff says which evidence must be redone
- Where: `src/image_correction/config.py` (+9 lines, `GenerationAdmissionSettings`) and `src/image_correction/correction_jobs_api.py` (+196 lines). Both are byte-hashed by the `IMPLEMENTATION_FILES` lists:
  - `flux2_private_http.py:168` (config.py) and `:400` (correction_jobs_api.py), digest function `:844`;
  - `gemini_reference_smoke.py:307` and `:313`;
  - `images_edit_served_evidence.py:236` and `:422` (the micro-batch, capacity-one and global-edit scopes);
  - `qwen21_qualification.py:296` and `:513`;
  - `config.py` alone also feeds `embedding_live_smoke._implementation_sha256` (`:56`, `:587`) and `gemini_smoke._implementation_sha256` (`:853`).
- Probe: `implementation_sha256()` of `flux2_private_http` at this head, with the language data root configured, is `ec393fd190e7...967624`. The newest recorded `runs/r2-wp5-flux-http-eval-v3/flux2-http-qualification.json` holds `866321d8ad36...c0d87`. Consumers refuse a mismatching report: `flux2_private_http.py:969`, `flux2_smoke.py:763`, `gemini_smoke.py:635`, `embedding_live_smoke.py:602`. I did not compute the base digest, so whether that record was already stale before this task is not established.
- Observed vs expected: the task file says in Attempt 1 that the `correction_jobs_api.py` change moves four `implementation_sha256` values (accepted by the PM), then says in the Option A section "The four qualified manifests did not move (`test_evidence_hash_scopes` passed)". `test_evidence_hash_scopes` (96 passed here too) checks the import closure of the scopes, not bytes, so it cannot show non-movement. Option A added a second moving file, `config.py`, which the PM's earlier acceptance did not name, and which also reaches the embedding and Gemini smoke digests.
- Impact: any qualification record or smoke report made before this head is refused by its consumer. The requalification list must be derived from the two files, not from the closure test.
- Minimal fix: replace the claim by the list above; the PM requalifies at the final head. Add to the same list the config digests below.
- Config digests (the three required leaves are in the admission digest): `dev` `c6a8cefd...` -> `0051bbf9...`; `linux-h200` `117d33e4...` -> `d75e61b9...`. Pinned in `tests/unit/test_auto_reference_off_golden.py`, `test_object_fit_config.py`, `test_vlm_provider_neutral.py` (8 merged pins); the pre-change values are recorded in `tasks/R3_VL_EMBED_TASK.md:487-503`. The four other committed generation profiles moved too and are not pinned. A job waiting for selection across the upgrade fails the `job.config_sha256 != self._config_sha256` check (`generation_pipeline.py:5738`, `config_changed`) and becomes a review item. Other open branches that carry these two pins will conflict. A search of all of `runs/` for the old digests timed out (tool limit), so recorded run evidence carrying them is not enumerated.
- Root cause: the claim was derived from a closure test that does not measure bytes. Sibling sites probed: every `IMPLEMENTATION_FILES` / `_IMPLEMENTATION_FILES` / `SERVICE_IMPLEMENTATION_FILES` list under `src` and `scripts` for `config.py`, `correction_jobs_api.py`, `generation_pipeline.py`, `generation_jobs_api.py`, `judging_report.py`, `generation_http_client.py`, `contracts.py`. Only `config.py` and `correction_jobs_api.py` appear (plus `contracts.py`, unchanged). `generation_pipeline.py`, `generation_jobs_api.py` and `judging_report.py` are in none of them.

### F2 (P2) The HTTP edit client binds identity by the string `"correction"` only, once, and cannot see a substituted backend or model
- Where: `correction_http_client.py:337-352` (`start`) against `correction_jobs_api.py:1182` (`{"service": "correction", "signals": ...}`).
- Observed: the reply carries no profile, config digest, editor route or model, and the value is the same for every `correction-serve`. A server on the same URL started from another runtime profile (different editor, cloud-enabled provider, other model) passes `start`. The check runs once per client, not per request. The generation path differs: the driver compares the server profile digest (`run_generation_e2e.py:1822`, `server_profile_mismatch`), and the edit path has no such comparison. The edit evidence then records the client-side profile digest only.
- Impact: an edit run, a label on it, and an export to R-261 can be attributed to a model that did not serve it. CLAUDE.md s2/s10 (never guess model identity; never substitute models).
- Minimal fix: serve the runtime config digest (and the edit route id) in `/v1/service-info`, compare it in the client at `start` and record the served value in the run evidence; or label every edit-UI run `server_profile: unverified` in `environment.json` and keep it out of R-261 until then. The first option touches `correction_jobs_api.py` again, so do it inside the requalification already needed by F1.
- Root cause: the service exposes an identity string, not a profile binding. Siblings probed: `service-info` of the generation router (carries `config_sha256`, `generation_http_client.py:113-126, 485-535`), the embedding and knowledge clients (use the same generic URL validator, not identity), `JobsClient` in `wp8_live_io.py` (receipt only).

### F3 (P2) A lone surrogate in the held text is handled by the service, then crashes the UI copy
- Where: service `generation_pipeline.py:937-941` (`surrogatepass`, deliberately), `generation_jobs_api.py:345` (`ensure_ascii` default, so `\ud800` is valid JSON); client `generation_http_client.py:404-411` (accepts it); UI `test_ui/prompt_texts.py:55` (`ensure_ascii=False ... .encode("utf-8")`), caller `scripts/r3_e2e/test_ui_serve.py:337-346` (catches `OSError` only).
- Probe (`.tmp/r3-test-ui-review-a/probe_sur.py`): `parse_prompt_view` on `"generator_prompt":"a \ud800 b"` returns the text; `PromptTextStore.write` then raises `UnicodeEncodeError`, which is a `ValueError`, not `OSError`.
- Impact: `DriverBackend.generate` raises after `run_plan` already wrote the run evidence, so a model reply that the service explicitly supports fails a stage that otherwise passed, for a "convenience copy" the code comment says must never fail the run.
- Minimal fix: encode with `surrogatepass` or `ensure_ascii=True` in the store (and read back with the same), and catch `ValueError` next to `OSError` at the call site; add a test with a lone surrogate.
- Root cause: the text crosses a service -> client -> disk boundary and only the first hop was tested for lone surrogates. Siblings probed: `runs.py:132` has the same `ensure_ascii=False ... encode` for UI documents (a label note or prompt carrying a JSON `\ud800` would reach it; review B should confirm), `labels.py` not read, `runs.py:274` `prompt.encode("utf-8")` (same class for a user prompt). Server-side siblings are clean: `_json_response` uses `ensure_ascii`, `byte_size` uses `surrogatepass`.

### F4 (P3) `superseded` / `already_terminal` outcomes are not mutation- or test-covered
- Mutant R2 (`generation_pipeline.py` `_finalize`: allow `("written", "failed", "superseded", "already_terminal")`) survived 72 tests (`test_generation_prompt_text_hold.py`, `test_generation_jobs_api.py`). Behaviour as coded is correct (a superseded or already-ended writer holds nothing, and the run is popped), so this is a test gap, not a defect. Add one test per outcome.

### F5 (P3) Concurrency of the hold is correct by construction but untested
- `_finalize` pops the run and calls `_hold_prompt_texts` with no `await` between them, and `prompt_text_view` reads `_runs` then `_held_texts` with no `await` between; asyncio makes both atomic, so two finishes and a read during eviction cannot interleave. No test names that. Add one test with two `_finalize` calls via `gather` and a view between them.

### F6 (P3) Text stays reachable on a resume-policy shutdown
- `generation_pipeline.py:3440-3453`: with policy `resume` and `run.shutdown`, the run returns without `_finalize`, so it stays in `_runs` with `prompt_texts`. `aclose` (`:2185-2220`) clears `_held_texts` but not `run.prompt_texts`; `prompt_text_view` would still serve it while the app answers reads during the drain. The mutant M10 only covers the hold map. Memory only, same actor only; clear `prompt_texts` for every run in `aclose`.

### F7 (P3) Default `repr` of `PromptTexts`, `_HeldTexts` and `_Run` includes the text
- `generation_pipeline.py:924-949, 1919-1945`. No `%r`/`!r` or `logger` call formats them (grep), so nothing leaks today. The same pattern already exists for `PromptOutcome` and `GenerationSubmission.prompt`. Use `field(repr=False)` on the new fields so a later log of the object cannot leak. Nonblocking.

### F8 (P3) No test shows the removed ceilings stay removed
- `max_attempts` (edit client) and `paid.calls_per_run` have only `ge=1`; the override tests use 5 and 60. The three hold keys have 10**9 to 10**15 override rows. Add one large-value row each so a re-added `le=` fails (decision 315).

## Answers to the six checks

1. Authorization: PASS. `/v1/correction/jobs/{id}/details` uses the same `_authorize` + `_owned_job` as `GET /jobs/{id}` (`correction_jobs_api.py:1277-1309`); mutant R3 (owner check dropped) is killed by `test_edit_job_is_owned_by_its_actor_on_every_read_route`. `/v1/generation/jobs/{id}/details` goes through `prompt_text_view`, whose first step is `get` (a foreign job gives 404 like an unknown one); two-actor and foreign tests exist. No route on either service lists jobs; job ids are `gen-` + 96 random bits (`generation_jobs.py:303`) for generation; the UI `/api/runs` lists UI runs, not service jobs. The `edit_entry=True` route widens nothing: the `edit-v1` marker is read only by the planner's edit-fragment fold (`requirement_ledger.py:2489-2507`, `requirement_planner.py:239`), `dispatcher.submit` refuses a marker/route mismatch in both directions (`:443`), the policy and provider profile stay request-validated as on the generic route. Pre-existing, not from this diff (P3 note): correction routes answer 403 for a foreign job and 404 for an unknown one, and correction job ids are client-chosen request ids, so a key holder can probe them; the generation router deliberately answers 404 for both.
2. Hold (decision 567): code correct. Memory only: the text sits in `_Run.prompt_texts` and `_held_texts`; not in `record`, logs (only `type(error).__name__` is logged), errors or digests (`test_the_text_is_in_no_record_no_store_file_and_no_error`, `test_the_job_record_is_the_same_with_and_without_the_hold`). Bounds: entries and bytes evict oldest first; the new text can never be evicted by its own insertion (it is at most the byte bound and entries >= 1); a text above the byte bound is not kept and evicts nothing; expiry is `expires_at <= now`, purged on insert and on read (mutant R1, no purge on read, killed); a zero in any key keeps nothing; a read does not refresh age. Unicode, astral and maximum-length rows exist. After a restart there is no run and no hold, so the route answers `{"available": false}` (test exists). Gaps: F4, F5, F6.
3. Evidence: record and digest bytes are identical with the hold on or off (test above, plus `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` all pass). The manifests DID move: see F1.
4. HTTP edit client identity: F2.
5. Configuration: both ceilings are gone (only `ge=1`; `port le=65_535` is the TCP range, protocol-bound). Three keys: required, `StrictInt/StrictFloat`, no default, no `le`; missing, negative, bool, float, string, NaN and inf are refused; override rows from 0 to 10**15; value 32 / 4194304 / 3600.0 in the six committed profiles and the factory. Classification of new literals: `generation-job-details/1` and `correction-job-details/1` schema ids, route paths, `Cache-Control: no-store`: protocol-bound; the `edit-v1` marker: protocol-bound; `_DETAILS_KEYS`/`rewritten_prompt` shapes: protocol-bound; `max_receipt_bytes ge=4096`, `max_image_bytes ge=1024` floors: safety-bound lower bounds, not ceilings; flows `generation|edit|generate_edit`: protocol-bound; no `defect`. Local `*.local.yaml` profiles need the three keys (the author noted it). `configs/vast/flow-profiles.json` has no generation admission payload, so it needs no key.
6. Decision 568: root cause and sibling sweep are given under each finding.

## Tests run (all through `test_slot.py`, absolute venv interpreter, `-n 2`, private basetemp, `ANTHROPIC_BASE_URL` unset)
| Set | Result |
|---|---|
| `test_generation_prompt_text_hold`, `test_generation_jobs_api`, `test_correction_edit_route`, `test_generation_http_client`, `test_correction_http_client`, `test_generation_pipeline_config` | 465 passed, 34 s |
| `test_config_key_effect`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral` | 1053 passed, 1 warning (anyio alias deprecation), 95 s |
| `test_evidence_hash_scopes` (96 collected) | 96 passed, 145 s |
| Mutants on a scratch copy (3 of 3 allowed): R1 no purge on read; R2 hold on superseded/already_terminal; R3 details route without owner check | R1 killed (`test_the_text_expires_by_the_injected_clock`); R3 killed; R2 SURVIVED (F4) |

`not_run`: the imports-changed-module sweep and the configs sweep (no concrete suspicion; the author ran 136 files and the sweep), Ruff and mypy (not rerun by instruction), any live service, GPU, paid or network call; mutant R4 (eviction by count only) written but not run (cap of 3).

## Coverage table
| Dimension | Result |
|---|---|
| Authorization, ownership, listing, id leaks | clean (pre-existing 403/404 note) |
| Edit-entry flag vs permissions | clean |
| Hold: memory only, bounds, expiry, restart, Unicode, size | clean in code; F4, F5, F6, F7 are test or hygiene gaps |
| Record/digest identity with the hold on or off | clean |
| Qualified-manifest and config-digest movement | F1 |
| Edit client identity | F2 |
| Cross-boundary Unicode | F3 |
| Configuration, ceilings, literals | clean; F8 test gap |
| Lifecycle (shutdown) | F6 |
| Docs | the task file's "did not move" statement is wrong (F1) |

## Handoff labels
Current status: review A complete, verdict FAIL on F1 (evidence statement and requalification list) with F2 and F3 as P2. What was already done: the test sets above, three mutants, a digest probe, a surrogate probe. What the next agent must do: correct the claim and requalify the F1 list at the final head; decide F2 (digest in `service-info` or labelled unverified); fix F3 with a test; optional F4-F8. What must not be repeated: the three test sets and the three mutants unless the code changes.
