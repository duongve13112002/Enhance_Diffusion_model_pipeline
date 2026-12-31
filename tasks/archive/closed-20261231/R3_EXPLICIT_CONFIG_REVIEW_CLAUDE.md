> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EXPLICIT-CONFIG attempt 1 review (Claude)

- Reviewer: `opus-explicit-config-rev` (Claude Opus 5.5, effort high), fresh, single pass (decision 112).
- Scope: `git diff d75f3929 124a67e2` (153 files) in worktree `.tmp/worktrees/r3-explicit-config`.
- Inputs read: the handoff `tasks/R3_EXPLICIT_CONFIG_TASK.md`, decision 314 (worktree index), decision 315 and the section 5 rule (main checkout; not yet in this branch), R-255, N088 G3/G4.
- **Verdict: RETURN.** Two P2 findings in the new language-table path (F1, F2) are blocking. Everything else in G3/G4 is correct at today's values.

## Findings

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F1 | P2 | `generation_keyword_gate.py:985,1005` (`_index_vocabulary` / `_preposition_vocabulary` iterate `tables.enabled_languages`); `count_numerals.py:1375-1377,1472-1475`; claim in `configs/README.md` (R-255 section) and in the R-255 row | Copy of `keyword_gate.json` with `de` and `vi` removed from `enabled_languages`. Then `number_in_name_position` on "Zeichne Kapitel Zwei." / "Vẽ Tầng Hai.". Also `NumeralLanguages(enabled_languages=all minus "de")`, then `count_observation.application_count("3 Katzen und zwei Hunde")` | **Gate:** returns `[False, False]` with every language enabled (vetoed) and `[True, True]` with `de`/`vi` disabled (number waived as a name). **Numerals:** `text_numerals` gives `(3, 2)` → count `None` with all enabled, but `(3,)` with `complete=True` → count **3** when `de` is disabled. Expected per R-255 and the brief: a disabled language makes the gate stricter, or leaves its text unread *visibly* (incomplete → untyped). It must never pass a text or type a number it refused before. | Bug class: an allowlist used as a filter on veto data, so disabling fails open. Disabling a gate language removes its index-head and compound vetoes (index-reference text then passes R-239). Disabling a numeral language silently drops its numerals while the reading still claims `complete`, so a mixed text gets a typed count. The README says "stays fail-closed: its index-head vetoes are not loaded" — that sentence describes the defect. Not reachable at today's values (all languages enabled). | (a) Build the index-head, pair and compound vetoes from **every** table language. Let `enabled_languages` remove only preposition stops (the stricter direction), or drop the gate `enabled_languages`. (b) A disabled numeral reader still scans. Any value it finds sets `complete=False` and its values are dropped, so the text stays untyped. (c) Two tracked tests currently assert the fail-open behaviour: `test_language_tables.py:171` (`"kapitel" not in gate._INDEX_HEADS`) and `:205` (`"zwei Katzen"` → `values == ()`, with `complete` left unchecked). Rewrite them to assert the vetoes are kept and the reading is incomplete. Then fix the README/R-255 wording. Sibling forms to sweep: `_head_scope`, the `_EXACT_*` sets, `phrase_value` / `numeral_prefix` in `count_claims._spaced_value` / `_char_numeral` (a disabled code returns `None`; check that caller fails closed). | reproduced (`.tmp/rev/probe_lang.py`, output quoted above) |
| F2 | P2 | `language_tables.py` (`KeywordGateTables.digest`, `NumeralLanguages.digest` computed, never read); `flux2_private_http.py:155,259,283,679` `IMPLEMENTATION_FILES` / `implementation_sha256`; `gemini_reference_smoke.py:195,219,1221` | Scratch copy: edit `configs/languages/numerals.json` (drop `de`) and `keyword_gate.json` (`reference_safety.window` 2→1), then recompute `flux2_private_http.implementation_sha256()` | The digest stays `afe1cd82eaaf8d7a` before and after. Meanwhile `application_count("3 Katzen und zwei Hunde")` goes `None` → `3` and `_raw_refuses("trang của trái")` goes `True` → `False`. `runtime_config_sha256` does not cover these files either (they are not settings). Expected: the evidence identity changes whenever the behaviour of the bound modules changes, as it did when these values lived in the hashed `count_numerals.py`, `auto_reference_safety.py` and `generation_*` sources. | Evidence-binding regression. A FLUX private / Gemini reference qualification report recorded under one count-reading and reference-safety behaviour still validates after the language data changes. Moving the values out of hashed source dropped them from every identity. | Bind the active tables' `digest` values (or the two file byte digests) into `runtime_settings_identity_payload`, or add `configs/languages/*.json` to every implementation hash that lists a consumer module. The files are `eol=lf` (checked), so the digest is the same on Windows and Linux. Add a test that a table edit changes the identity. | reproduced (`.tmp/rev/bind.py`) |
| F3 | P3 | `language_tables.py:31` `LANGUAGES_DIR = Path(__file__).resolve().parents[2] / "configs" / "languages"` | Non-editable `pip install .`, the step every `deploy/docker/*.Dockerfile` runs (docs/deployment-containers.md) | The module then lives in `<prefix>/lib/python3.x/site-packages/image_correction/`, so `parents[2]` is `<prefix>/lib/python3.x`. The files are not there and not package data, so importing `generation_entry` raises `LanguageTablesError`. The path also ignores `--project-root`. Expected: the language data resolves under the configured project root, or ships as package data. | Fail-closed, but every container entry point breaks at import. Not blocking: container build and start are `not_run`, and the Dockerfile `CMD` names (`correction-serve`, …) are already not console scripts. | Resolve from `ProjectPaths` / `--project-root` with containment, or declare package data and read it via `importlib.resources`. | reasoned (path arithmetic; no install allowed) |
| F4 | P3 | tests | Mutants MR1 and MR3 (below) | MR1: with `restrict_standalone_sections` no longer refusing a full profile that lacks `execution`, every focused test passes. The placeholder (`max_edit_rounds=1`, GPU 0) would then be a hidden default. MR3: `verify_composite_outcome` hard-coded to `"bicubic"` survives, because no test verifies a non-bicubic composite outcome. | Acceptance asks for a missing-key refusal test per item; the block-level omission and the verify-side filter are untested. The code is correct today. | Add a test that a dict profile without `service_profile` and without `execution` is refused (in `test_explicit_config_r255.py`). Add a test that a `bilinear`/`lanczos` route composite verifies, and fails when its provenance names another filter. | reproduced (mutants) |
| F5 | P3 | `wp8_grounding.py:231-232` comment | n/a | The comment says `anchor_host_min_iou` is "the configured `placement_planning.host_match_min_iou` the reviewer recorded". Nothing compares it with the profile: the annotation's value is used as is (same pattern as the other annotation thresholds). | Misleading comment only. No stored annotation exists: both `runs/r2-editor-comparison/wp8-final-{e,q}` ground phases have `annotation_sha256: null`. | Reword to "the annotation's anchor-host IoU" or add the comparison. | reasoned |
| F6 | P3 | `cli.py` `llama-build` `--build-jobs` (2), `--build-timeout-seconds` (1800) | n/a | Resource/deadline choices still default in source (now visible in `--help`). | Tension with decision 315 ("no source default for a user choice"). CLI-only, not profile-driven. | PM: accept as documented CLI defaults, or make the flags required. | reasoned |

### Open PM questions (not findings)

- **Decision 35** says "BICUBIC (never Lanczos, as requested)" (N039:60). The allowlist now admits `lanczos`. Every profile states `bicubic` (verified), so behaviour is unchanged. Classification: `configurable`. The user asked for "never Lanczos" in decision 35, so either get user confirmation or drop `lanczos` from the allowlist until then.
- `host_match_min_iou` (0,1] and `relation_envelope_fraction_ceiling` (0,1] no longer have a floor or ceiling. Before, they were safety-bound constants (decision 126; decision 148 "profiles may configure a lower value"). A profile can now loosen kept-object protection or widen a relation envelope. This matches decision 314 G4 ("configurable with today's values"); recorded here so the PM knows these are now permission-widening knobs.

## Stored artifacts that no longer validate (check 2)

| Artifact | Why | Behaviour |
| --- | --- | --- |
| `AutomaticPlacementRecord.limits` (correction store) | Records written before this change omit the four ADD keys, and canonical bytes now include them | `decode_record` raises `ValueError("automatic placement record is invalid")`: fail-closed, generic message |
| `PlacementProposal.placement_settings` (reviewed placement) | `host_match_min_iou` is missing | Pydantic `ValidationError` (a `ValueError`) from `decode_proposal`. The proposal `config_sha256` check (`reviewed_placement.py:623`) refuses it anyway |
| Reviewed authorizations, paused correction jobs, WP8 live profiles | All nine profile digests changed | Refused by the existing `config_sha256` comparisons (`reviewed_authorizations.py:587`, `correction_review_operator.py:2492`, `wp8_live.py:1188`). This is the project convention; no recorded run is rewritten |
| WP8 annotations | `anchor_host_min_iou` is now required | None stored (see F5) |
| `CompositeProvenance` | Field widened, still optional | Old records (`bicubic` / null) still validate |
| Count-verifier qualification (`route_identity`) | Covers only vision/verification fields | Unaffected |

No already-approved evidence the project currently relies on was found broken beyond the digest convention above (reasoned; I did not enumerate every `runs/` consumer).

## Coverage

| Dimension | Result |
| --- | --- |
| Behaviour unchanged at today's values | Clean. Every one of the 41 loadable profiles was loaded and fully dumped with old code + old profiles and with new code + new profiles: 0 removed, 0 changed values. The only additions are `restore_resample` (bicubic ×5, null ×18), ADD keys at `primary_only`/`boxes`/`unverified`, `relation_envelope_fraction_ceiling` 0.4 ×12, `host_match_min_iou` 0.9 ×6, `flux_reference_ceiling` 3 / null. The 9 non-loading files fail identically at baseline. Language JSON equals the old `INDEX_CONCEPTS`/`SUBJECT_PREPOSITIONS`/`COVERED_LANGUAGES` exactly, including order |
| Silent fallbacks in G3/G4 | Clean. Segmentation/execution gates leave only the single-value invariants optional. No `.get(..., default)` on the new keys (`placement_mode_by_route.get(id, placement_mode)` is the documented semantics). Builders (`qwen_service`, `sam3_client`, `correction_production`, `candidate_coordinator`) read validated settings |
| Golden re-pins | Clean. Old and new digests recomputed independently and equal to the handoff table. The identity-payload diff for each of the nine profiles is additions only, at the old defaults |
| Evidence binding | **F2** |
| Language tables: validation, duplicates, size, schema, ranges | Clean (44 tests plus reading the code) |
| Language tables: path containment, Windows/Linux | Fixed path, not profile-configurable. LF-pinned via `.gitattributes`. Packaging issue in **F3** |
| Language tables: Unicode | Clean. File is NFC with no Cf/Mn/Cc characters. Consumers NFC-normalize and casefold (`_form_keys`, `_pair_keys`). The ISO code regex is ASCII-only |
| Disabled language | **F1** |
| Decision 35 / `restore_resample` | Values unchanged. Sent-source downscale stays bicubic (`SENT_SOURCE_RESAMPLE`, protocol-bound, correct). Verification uses the recorded provenance filter (correct, untested: F4). PM question above |
| Decision 315 literals | Clean. No new single-value `Literal` on a user choice. `output_resolution Literal[1024]` is truthful as model-bound, because `model` is pinned to `gemini-3.1-flash-lite-image` (artifact-bound). The doc quote ("only supports 1K") was not re-fetched (no network): `not_run`. If the model becomes selectable, resolution must become a per-model allowlist |
| Config audit / literal classes | Complete. `defect: none` is wrong only through F1/F2. `_standalone_execution_placeholder` (protocol-bound) and the `primary_only`-without-ADD case (safety-bound) are correctly classed. F6 is a PM call |
| Tests / mutants | Focused run once: 563 passed (`test_explicit_config_r255`, `test_language_tables`, `test_generation_index_heads`, `test_auto_reference_off_golden`, `test_composite_transforms`, `test_flux_reference_ceiling`; `-n 2`, `--hypothesis-profile=explore`). Mutants below |
| Docs | `configs/README.md` and R-255 state fail-closed (wrong, F1). Otherwise accurate |
| Security / secrets | Clean. No `.secrets` access. `secret_path` is now required with no default |
| Lifecycle / processes | n/a (no process code changed) |

## Mutants (scratch copy `.tmp/rev/mut`, focused tests)

| # | Mutant | Result |
| --- | --- | --- |
| MR1 | `restrict_standalone_sections`: `if kind is None and "execution" not in value` → `if False` | **Survived.** The only failure was `test_b3_acl_all_tracked_runtime_profiles_still_load`, a scratch-layout artifact: it uses `git ls-files` and fails unmutated in the copy too |
| MR2 | `CorrectionPreservationSettings`: `restore_resample` dropped from the native_only null check | Killed |
| MR3 | `verify_composite_outcome`: `provenance.restore_resample` → `"bicubic"` | **Survived** |

## Not run

Full suite (worktree rule; Ubuntu CI is canonical). Ruff/mypy (no concrete suspicion). GPU, network, container build. Re-fetching the Gemini resolution doc.

## Handoff

- **Current status:** review complete, verdict RETURN (F1, F2).
- **What was already done:** see the coverage and mutant tables. Scratch `.tmp/rev` removed.
- **What the next agent must do:** fix F1 (fail-closed disabling, tests, README/R-255 wording) and F2 (bind the language data into the identity, with a test). Optionally fix F3–F6. Answer the PM questions.
- **What must not be repeated:** the profile value and digest comparisons (clean on these bytes); MR2.
