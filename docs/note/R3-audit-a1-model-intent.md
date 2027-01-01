# A1 model intent migration (R-261; decisions 628–631)

Status: implementation in progress; this note records source inspection and labelled CPU
fixtures, not live model accuracy or an accepted handoff. Validation progress and
commands are in [the task file](../../tasks/archive/closed-20261231/R3_AUDIT_FIX_A1_TASK.md).

The configured model reads intent before retrieval. Code binds its quotations using NFC
only and executes typed polarity, identity, variant and integer-count fields. Missing or
conflicting fields remain unverified/review. No language, script, digit, spelling-distance,
token-overlap or configured-name fallback may fill a missing reading.

| Contract | Change and migration |
|---|---|
| `merged-vlm-v4`, templates `merged_vlm_v09` / `merged_vlm_v10` | Required intent: complete, identities, variants. Planner V27/wire-v13 contributes full original prompt, coverage_complete, atomic, depends_on and covered_by without lossy projection. Missing/unknown fields cannot authorize trust or references. Existing provider, repair budget and merged call are reused. Template hashes include shared planner guidance; historical evidence is immutable. |
| Reference transform provenance | Required nullable composite_source_resample is registered and privately re-derived. Composite source requires its configured filter; standalone named algorithms explicitly carry null. C3/C4 codec/caller integration is pending; labelled codec doubles prove forwarding and forgery refusal, not pixel qualification. |
| FLUX prompt budget | Counter/helper limits are explicit positive configured values; source-pinned 512/default is removed. Tokenizer identity stays artifact-bound. Backend/registry integration is C3/C4-owned; CPU doubles above 512 do not qualify live tokenizer/model capacity. |
| `concept-retrieval-v3` | Request includes `model_quotes`; its digest covers them. Missing, unbound, repeated or over-limit quotations refuse retrieval before opening a client/model. A peer cannot substitute another prompt span. Model-selected quotes feed lexical/dense candidate ranking; ranking alone does not attest intent. |
| SAM concept template `SAM_CONCEPT_EN_V02` | Valid, bound model conversion is executed without a spelling veto. Numeric names/mixed scripts and clean zero counts survive. Old qualification copy-guard metadata requires explicit requalification. |
| Text obligations | Polarity and exact NFC literal form identify obligations. OCR's configured lenient comparison remains separate and never merges obligations or binds prompt evidence. |
| Compiler | Exact emitted `<imageN>`, `Picture N`, `Image N`/`image N` and `IMAGE N OF T:` tags remain reserved. Other prose image-index statements require model fields. Subjects retain NFC spelling/spacing; ambiguous ownership remains unresolved. |

Retired settings are refused, not ignored: SAM `concept_copy_max_distance`, likeness
`named_person_names`, retrieval `keyword_scripts`, place `landmark_names`, window
`max_words`, `max_unspaced_characters`, `include_whole_prompt`, and channel `lexical_input`.
The merged-only `merged_vlm.concepts` client is retired, including its seven endpoint/transport/
deadline fields and its old addition to the planning-stage budget. Standalone explicitly quoted
concept retrieval retains its own configured client. No later unseen catalogue is attested by
the earlier merged call; its existing post-plan image verifier remains authoritative.
`max_windows` remains a configured quote-count resource limit. Runtime budgets, providers,
devices and routes keep their existing configuration. The obsolete Unicode word-break table
and generator have no remaining caller and were removed from all four source manifests.

Evaluation scripts also require explicit model quotations. `--model-mentions` reads JSONL
records with exactly `prompt_sha256` (SHA-256 of original UTF-8 prompt bytes) and `quotes`
(strings). Missing/mismatched records refuse evaluation. Reports bind the consumed input
snapshot's SHA-256; changing the file later cannot relabel previously consumed readings.
Scripted fixtures are labelled test data: complete prompt/document pairs, field IDs and
structured gold IDs determine their supplied answers. No word-based mock stands in for
model evidence. Stored catalogue/shadow-column serialization remains compatible with its
index artifact; the query uses the intact NFC model quotation without word expansion or
prompt-side accent folding. Its configured column weights remain material to ranking.

Research evidence: installed project Python 3.12.10 NFC probes and source-origin assertion;
caller/contract inspection of planner language fields, `model_text_reader`, merged VLM,
generation admission/retrieval and SAM qualification; 588 concept/caller CPU tests passed
(`.tmp/audit-a1/concept-3.log`). Configuration audit, commands and integration checks are
in the task file. No provider, GPU or live-model run was made. Round-3 baseline regression:
15 failed, 7 passed, 1 integration skip; three new mutants were assertion-killed. Final
delta: 5 passed, including the parser inventory correction. Ruff: `166 files already
formatted`; `All checks passed!`. Mypy retains 25 errors against uninstalled A2/C3-C4 APIs;
no integrated green claim. The mandatory set recorded 11 failed, 150 passed, 22 errors;
the owned parser-inventory failure was fixed and rechecked. Import-dependent checks need
PM integration. Historical H200 failures and declared evidence pins remain unchanged.
Frozen V27 projections are labelled source-contract evidence, never provider qualification.
