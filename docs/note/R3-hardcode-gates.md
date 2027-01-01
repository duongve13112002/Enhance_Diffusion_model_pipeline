# Hardcode gate class sweep (R-261, R-255)

Purpose: close single-letter, small-set, numeric-clamp and operator-script blind spots under S27. Use for scanner, Unicode fold and profile migrations. Actual verification status: [task report](../../tasks/archive/closed-20261231/R3_LMF_HARDCODE_GATES_TASK.md). CPU contracts and labelled doubles provide no model quality or latency evidence.

## Source evidence

Project CPython 3.12.10 exposes `unicodedata` 15.0.0: NFKD does not decompose every stroke letter. Removing a character name's ` WITH ...` suffix and resolving that name through `lookup` supplies a generic base where the database defines one. Otherwise the letter remains unchanged. Undecomposed ligatures, eth, thorn, eng and dotless i remain distinct; casefold still supplies database-defined expansions. Composed-letter folding retains independently encoded combining marks. Text-check leniency applies the same composed-mark rule to every script.

Installed `regex` 2026.9.10 supplies Script/Script_Extensions aliases and Line_Break properties. Generated artifacts cover the database rather than selected languages. Keyword scripts remain profile-selected with database alias validation. Mixed-script and unsupported rights-marker forms refuse conservatively; they do not infer meaning.

## Compatibility and operation

- `entity_copy_v3` changes SAM copy identity: requalify old route reports. Profile language tags and copy distance have no English fallback or short-word clamp.
- `exact_folded_unicode_v2` requires rebuilding affected lexical indexes. The retired form id refuses; two folded-form evaluation profiles migrate.
- Managed editor blocks require positive finite `worker_memory_poll_seconds`; external blocks require null. Committed profiles preserve the former 0.2-second cadence explicitly. Ignored local profiles need this key too.
- Existing artifact-lock poll settings own acquisition and heartbeat cadence; poll must be positive and shorter than stale age.
- Evaluation profiles require `confidence_alpha` and `add_review.false_pass_target_rate`; reports show their actual confidence level and target.
- Operator concurrency, timing, root/profile/route/arm and call budgets are explicit inputs. Unsupported providers/measurement adapters refuse before calls. Concurrent recorder reservations enforce a shared call cap. No paid calls were made.

## Literal ownership

The language, ceiling, default and provider-table inventories classify discovered sites individually: generated Unicode data is artifact-bound; metadata/wire vocabularies protocol-bound; malformed-input/custody bounds safety-bound; offline fixtures test-only; deployment choices configurable. No handwritten linguistic table is moved into configuration. Syntactic gates cannot prove the absence of every possible future semantic hardcode.
