> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RETRIEVAL a1: single-pass review (Claude, opus-qa-high)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), effort as set by the PM brief (high). Fresh reviewer; did not write the change.
- **Scope:** commit `2fd87ee` against `432b11b` (34 files). Read-only on source; probes and mutants ran on a copied allowlist tree (`src tests configs prompts contracts scripts tasks` + `pyproject.toml`) under `.tmp/gr-review-opus/`. That scratch tree has since been deleted.
- **Verdict: FAIL.** There are four proven P2 findings (F1-F4): one negation leak, one configuration gap that lets two clients share a credential, and two fail-closed gaps at the bundle and ledger boundary. Each fix is small and local. Isolation at the service, HTTP and composition levels, allocation, the failure split, the roster, the profile migration and the digest pins are clean.

## Findings

| ID | Sev | file:line | Bug class | Probe | Observed vs expected | Minimal fix | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F1 | P2 | `src/image_correction/generation_retrieval.py:391-396` (used at :296, :324) | Negation and quantity: the overlap test reads only ENTITY texts, so a NEGATIVE-kind requirement escapes it (ATK-RET-NEG-01 sibling) | Original `entity:table, negative:dog`, caller-enhanced `entity:table, entity:dog, entity:bird`, `keyword_source: original_plus_caller_enhanced` | **Observed:** the keywords are `['table', 'dog', 'bird']`; `dog` is requested and its references would condition the generator. The ledger holds `dog` as kind NEGATIVE. `reviewed_negative_scope` puts its id in scope, but `_negated_entity_texts` keeps only `kind is ENTITY`. **Expected:** `dog` is excluded as `negated_in_original`. The existing tests cover only `entity:no dog` and `entity:zero dogs`, where the ENTITY itself is in scope. | Take the text of every requirement in `scope` (at least ENTITY and NEGATIVE; over-excluding an optional keyword is allowed). Add a `negative:<x>` row and a NEGATIVE-without-dependency row to the NEG-01 table. Sibling sweep: an ENTITY in scope through a NEGATIVE `depends_on` is caught; a zero-count ENTITY is caught; a bare NEGATIVE (TAGS `negative:` or a planner NEGATIVE with no ENTITY dependency) is missed. | reproduced |
| F2 | P2 | `src/image_correction/config.py:6758-6789` | Identity and binding: credential-role ownership keys each client by listener, not by principal | `_with_references(_references())` (correction client at `http://127.0.0.1:8095`, which is not the profile's own listener), plus `generation_pipeline.retrieval` in `auto` mode with its client at the same URL and the same `api_key_file` `.secrets/correction-retrieval.key` | **Observed:** `RuntimeSettings.model_validate` accepts it, because both clients get owner role `("outbound", http, 127.0.0.1, 8095)`. At run time the generation process authenticates as `correction_retrieval`. The service freezes and stores the generation job's bundle under the correction principal, and that process holds a key that reads correction bundles. Every generation retrieval then fails `bundle_binding_mismatch` and is always capped. **Expected:** refused, because the brief requires the keys to differ "by value and by file". Only the combined-profile (own listener) case is refused today (`test_the_generation_client_cannot_send_the_correction_principal_key`). | Bind the principal into both knowledge-client owner roles whatever the listener, e.g. `("outbound", *listener, "correction_retrieval")` and `(..., "generation_retrieval")`. Alternatively refuse equal normalized `api_key_file` values for the two clients. Add the remote and separate-loopback refusal test. | reproduced |
| F3 | P2 | `src/image_correction/generation_references.py:231-274` | Evidence binding: the frozen bundle checks each field alone but never cross-checks the keyword-to-requirement binding or the cap for a failure | Take a real `references` bundle, edit the body, then call `build_generation_bundle` (the same validators run on the `GenerationReferenceBundle.model_validate_json` reload path, and the sha256 is unkeyed) | **Observed:** all of these are accepted. (a) `references[0].keyword_ids == ('G1',)` with `requirement_ids == (<G2's requirement>,)`: the cat image is bound to the hat requirement. (b) `allocations[0].keyword_id 'G1'` with `requirement_id` of G2. (c) `retrieval_failure` set with `cap_reasons == ()`: a text-only bundle that claims unavailability carries no cap, against R-229. (d) References with no matching `sent` allocation. **Expected:** the brief says the binding "cannot be swapped" and no path is uncapped after a failure. Today's producer emits only consistent bodies, so the wrong result appears only in a stored or replayed bundle, or after a future producer change. GEN-PIPELINE and GEN-CORRECT consume this object without re-retrieving. | In `validate_body`: for each reference, require `requirement_ids == tuple(req_of[k] for k in keyword_ids)`. For each allocation, require `requirement_id == req_of[keyword_id]`. Require `retrieval_failure is not None` ⇒ `'retrieval_unavailable' in cap_reasons` and `status == 'text_only'`. Require each `(keyword_id, record_id)` of a reference to have a `sent` allocation. Add rows to `test_the_bundle_refuses_inconsistent_fields`. | reproduced |
| F4 | P2 | `src/image_correction/generation_retrieval.py:242-258` (allowlist `generation_references.py:103-110`) | Fail-closed boundary: the trust check runs on the optional enhanced ledger (`:202`) but not on the mandatory original ledger | `ledger.model_copy(update={"coverage_verdict": NEEDS_REVIEW})` of `entity:cat, entity:hat`, then `build_generation_keyword_set` and `retrieve_generation_references`. The same state comes from a real planner reply (`test_generation_planner.py::test_inexact_excerpts_never_become_trusted`: COMPLETE plus NEEDS_REVIEW). | **Observed:** `status == 'references'` with `cap_reasons == ()`, so an untrusted ledger yields an uncapped, self-hashed retrieval bundle. **Expected:** N078 section 5 row 1 says an untrusted ledger gets no retrieval and is capped `ledger_untrusted`; the function's docstring promises "a TRUSTED original ledger". `ledger_untrusted` is not even in `CAP_REASONS`, so the bundle cannot record it. | At the top of `build_generation_keyword_set`, refuse when `not is_trusted_generation_ledger(ledger)` (raise `GenerationReferenceError("ledger_untrusted")`). Alternatively return an empty set with failure `ledger_untrusted` and add it to `CAP_REASONS`. Add a test. | reproduced |
| F5 | P3 (claim) | `tasks/R3_GEN_RETRIEVAL_TASK.md:148-154` | Evidence scope list incomplete | Recomputed every `implementation_*` digest at base (`git archive 432b11b`) and at head with the real functions | The handoff names five scopes plus placement. My sweep found these changed too. `embedding_live_smoke._IMPLEMENTATION_FILES` (`:35-46`, contains `config.py`): the embedding-live-smoke v3 evidence goes stale. `gemini_smoke._implementation_sha256` (`:836`, `config.py`). `image_generation.implementation_files()` (`:544`): its closure holds `config.py` and the five edited knowledge and auto-reference modules. `wp8_evaluation.implementation_closure` (`:1208`): a whole-package closure that also holds both new modules, so "new modules stale nothing" is untrue for it as for placement. These were unchanged: editor smoke, editor and FLUX concurrency service scopes, `flux2_smoke`, qwen21 BASE and SERVICE. Changed and correctly listed: capacity-one, served micro-batch, flux-http, qwen21 HTTP, gemini-reference, placement. | PM corrects the list at integration and includes these four in the requalification decision. | reproduced |
| F6 | P3 (doc) | `knowledge_service_identity.py:1-16`, `knowledge_auto_bundles.py:1`, `tests/unit/test_auto_reference_off_golden.py:31-35`, `test_generation_retrieval_config.py:349`, `docs/note/N067-feature-configuration-matrix.md` | Stale wording | Read | Two module docstrings still describe a single correction principal. The off-golden note says all eight profiles carry a disabled `generation_retrieval` entry, but only `dev.yaml` and `linux-h200.yaml` do; the six examples carry `correction_retrieval` only, which I checked from the dumps. A test is named "declares both principals" but asserts a subset. N067 still says `service_principal`. | Fix at acceptance (docs once). | reproduced |

Product finding for the PM (not a defect; the code matches N078 section 5 row 2). The shared extractor admits only the 192-word `POSITIVE_CONTENT_WORDS` vocabulary, and any clause outside it is excluded with `negation_scope_unproven`, which caps the job. Results through the real `build_generation_keyword_set`:

- `entity:cat, entity:hat`: both requested, not capped.
- `entity:golden retriever, scene:park`: no keyword, capped.
- `entity:red sports car`: no keyword, capped.
- `entity:Hoan Kiem Lake`: no keyword, capped.
- `entity:astronaut, entity:horse`: only `horse` requested, capped.
- `entity:woman, entity:umbrella`: only `woman` requested, capped.
- `entity:police officer, entity:motorbike`: only `police officer` requested, capped.

Typical generation prompts therefore mostly end capped and text-only, or partly retrieved, until a reviewed vocabulary task lands. This confirms the implementer's finding.

## PM decisions pending (soundness)

| Decision | Assessment |
| --- | --- |
| Cloud route: every reference dropped, cap reason `cloud_references_forbidden` | Sound and matches R-232 / N078 3.6. Note: the cap is added only when a mandatory (original) keyword matched, so a job where only caller-enhanced keywords matched is not capped. I think that is consistent with "optional extras never cap", but the PM should confirm it against R-232's wording "a job with matched keywords is capped". |
| `enhanced_keyword_budget_calls` 0..2; `original` requires 0, enhanced requires at least 1 | Sound (no ignored setting, bounded cost). It deviates from N078's 0..1 by allowing one retry after busy or provider errors; the property test bounds the calls. Record it as a design amendment. |
| `linux-h200.yaml` budget 0 instead of the design's 1 | Sound. It is forced by the consistency rule with source `original`. |
| No `cloud_send_allowed` flag | Sound. The rights-checked mode is a GEN-GEMINI concern (Q3). |

## Coverage

| Dimension | Result |
| --- | --- |
| Principal isolation: config ids and keys | Allowlist, correction required, legacy key refused, file uniqueness inside `principals`: clean. Client-side key sharing across principals: **F2**. |
| Principal isolation: service, HTTP, composition | Clean. The store scopes reads and blobs to `owner_principal`, and the operation key binds the principal (`knowledge_production.py:1061-1110,1634-1638`). The chained identity layers each pop the markers before falling through, so no marker can be smuggled. Composition compares keys by value against the curator and each other. Both directions are tested. My mutant MA killed this. |
| Request digest and bundle owner | Clean: the client binds `self._principal_id` and `_verify_binding` compares the owner. Replay in both directions is tested at client and material level; my mutant MB killed this. |
| Keywords | Default source is the original ledger: clean. Enhanced keywords rank after originals within k: clean. Q1 lineage: clean. Negated objects: **F1**. "A VLM-written prompt is never a source" is enforced only by naming (`caller_enhanced_prompt: str`); provenance belongs to the orchestrator and is not a defect here. Untrusted original ledger: **F4**. |
| Allocation | Clean. The order key matches correction (property test passes), tops come before extras, the cap counts distinct assets, `dropped_by_cap` is not a cap reason, a generator limit below the total is capped, a cloud route drops every reference, and an unresolved subject is refused (`dropped_subject_unresolved`, capped when mandatory). |
| Failure classes | No keyword or no match: text-only, not capped. Setup, transport, auth, binding and expiry failures: text-only, capped. Cancellation: capped. Service statuses are only `matched` and `no_match_above_threshold` (`knowledge_auto_bundles.py:366`), so nothing unknown maps to an uncapped result. The bundle model's own failure-implies-cap rule is missing: **F3(c)**. |
| Bundle | Frozen and self-hashed: clean. Roster 1..N in send order, equal to the multipart order (`images` keyed by `bundle.references`): clean. Cross-field binding: **F3**. |
| Configuration audit | Rows complete. Every field has override and refusal tests; profiles keep retrieval off. The migration covers all 15 tracked profiles, and no `service_principal` remains in `configs/`, `deploy/` or `examples/`. The ignored `*.local.yaml` files remain the PM item. Pins are legitimate: for all 9 pinned profiles the base dump with `service_principal` mapped to `principals.correction_retrieval` (plus the keyless generation entry in dev and h200) equals the head dump exactly. |
| Evidence scopes | **F5**. |
| Security and secrets | Clean. Only `.secrets/` path names and test-owned dummy values appear; nothing logs or persists a key. |
| Lifecycle and cleanup | Clean. The client opens one `httpx.Client` context per retrieve; the module holds no GPU lease (CYC-01 rejection accepted). |
| Tests | 502 passed, 1 skipped (symlink unavailable on host). Implementer mutants M1-M12 sampled by reading: the targets match the code. |
| Docs | **F6**. Docs are deferred to acceptance by design. |

## Mutants (copied tree, focused tests only, slot limiter, `-n 2`)

| Mutant | Target | Focused tests | Result |
| --- | --- | --- | --- |
| MA | `knowledge_server.py:249` chain `curator_app=served_app` changed to `curator_app=curator_app` (the outer layer skips the inner principal) | `test_generation_retrieval_service.py` | killed (1 failed) |
| MB | `generation_references.py:307` material owner check made `if False:` | `test_generation_references.py`, `test_generation_retrieval.py` | killed (`test_a_bundle_of_another_principal_is_refused_both_ways`) |
| MC | `generation_retrieval.py:495` client principal check made `if False:` | `test_generation_retrieval.py` | killed (`test_a_client_of_another_principal_is_never_used_to_retrieve`) |

All three files were restored and byte-compared before the next run.

## Commands (environment: project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the copied `src`, `ANTHROPIC_*` unset, TEMP/TMP and `--basetemp` under the scratch dir)

- The import origin check printed `...\.tmp\gr-review-opus\copy\src\image_correction\__init__.py`.
- Delta suite through `test_slot.py`, `-n 2`, covering `test_generation_references.py`, `test_generation_retrieval.py`, `test_generation_retrieval_config.py`, `test_generation_retrieval_service.py`, `test_auto_reference_off_golden.py`, `test_auto_reference_config.py`, `test_knowledge_auto_bundle_inputs.py`, `test_knowledge_auto_bundle_service.py` and `test_evidence_hash_scopes.py`: `502 passed, 1 skipped, 2 warnings in 132.79s`.
- Probe file `test_zz_opus_probes.py` (8 probes; P1-P4 assert the gaps above): `8 passed in 3.64s`. A vocabulary probe gave the cases quoted in the product finding.
- Scope digests: a standalone script imported each digest function from the base tree (`git archive 432b11b src configs`) and from the head tree, and compared the results.
- Profile dumps: base and head `load_runtime_settings(...).model_dump(mode="json")` for the 9 pinned profiles, compared after the rename mapping.

## not_run

- `ruff format --check`, `ruff check`, `mypy`: not run, because the brief says the PM already ran them (clean).
- Full suite and heavy auto-reference suites: not run; CI owns them, and they cover unchanged code (decision 111/124).
- Implementer mutants M1-M12: not replayed; sampled by reading, per decision 110.
- `--hypothesis-profile=explore` hunt: not run. The properties are allocation and roster rules, and the binding gaps were found deterministically.
- Live, GPU, cloud and network work: not run; none is in scope.
