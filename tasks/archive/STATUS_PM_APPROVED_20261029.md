# PM decisions approved by the user on 2026-10-29 (decision 512)

Verbatim from `tasks/STATUS.md` "PM decisions pending user review" before approval. User reply: "OK cả 5 nha".

- **Provenance R-238 (T-PROV):** a licence entry is recorded only for attribution or ShareAlike duties; CC0 and `rights-class:*` assets add nothing. An `enhancer_only` reference counts as used (the safe legal error). "Used" in an edit means sent in the delivered chain, deduplicated by `rights_version_id` and merged with the generation list. An edit-only job gets a top-level `licence` list. There is no schema bump.
- **R-259 change kinds (T-R259), PM decision pending user review.**
  - The ceiling is required and has no default.
  - Committed profiles translate today's 3 flags into kinds. Identity, age or gender, expression, viewpoint and text stay off until a measured round.
  - The kind is a closed enum in the existing planner schema, bound to a verbatim prompt excerpt, with no keyword table. `EditOperation.change_kind` is required and must equal its ledger kind.
  - The flags stay real fields, kept consistent with the ceiling. Planner digests are regenerated once; `policy_sha256` is unchanged.
  - Every requirement bound to an operation must share its kind.
  - `structure_verified` (R-028) needs a named calibration record.
  - Ceiling entries are `{kind, scope}`.
- **Auto gaps (T-AUTO-GAPS), PM decision pending user review.**
  - **R-262 source marks:** the VLM lists the source's marks. An uncovered mark is a mandatory preservation goal. Loss outside the permitted change blocks the pass; loss inside the edit, in a background change or in a global edit is advisory; "keep" in the prompt makes it binding.
  - **R-028 structural metrics:** built dark. Thresholds are required profile values, calibrated on the laptop 504 edits and proposed to the user before the L40S.
  - **R-074:** "terminal with a reason" counts as a defined automatic outcome.
  - **R-260:** automatic mode never stops to clarify. It returns the question next to the labelled image.
- **T-PLACE-NA (decision 502 follow-up), PM decision pending user review.**
  - A verifier `not_applicable` counts only on placer-NA rows whose ledger kind is in the required profile list `post_edit_verification.not_applicable_kinds` (today `[global]`).
  - It also needs non-blank evidence and a different-provider verifier outside the placer set, whatever `independence_scope` says.
  - The verifier is blind: the NA option is shown uniformly by kind, never by the placer flag.
  - The prompt moves to V07.
- **E2 text checks (346-348), PM decision pending user review.**
  - The expected text is a TEXT requirement taken verbatim from the prompt; no request field is added.
  - A pass needs at least `min_agreeing_readers` complete readers that match (348).
  - An incomplete or failed read is `unverified`.
  - An empty complete read is a mismatch for a positive text requirement, and a match for "no text".
  - Planner-bypassed jobs label text "not checked".
  - Lenient mode follows the 347 words: NFKD, strip marks, case, spacing, punctuation and format characters; `đ` maps to `d`, as in Vietnamese written without diacritics.
  - Strict mode is NFC, then an exact match.
