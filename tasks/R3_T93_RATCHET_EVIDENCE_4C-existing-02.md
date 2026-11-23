# T93-RATCHET evidence, slice 4C-existing-02 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured by the row-dump script this turn). Assigned 100, completed (one class) 100, pending 0. Every row: prior status `unchanged`, ordinal 1, a prior class (reason IDs 11, 15, 23, 24, 54). Keys drop the `src/image_correction/` prefix; the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change. The assignment's "Root cause" line names C13; the manifest says this slice is cluster C25 (language tables of existing equal-count keys), so the C13 cap rulings apply only to the `Unregistered sites` section below.

## PM rulings (2026-11-24, pending user review), recorded in the 4C-existing-04 turn

- **R-U3:** a model-written free-text width that refuses a whole legal reply is `defect` under R-W. R-X1 covers only counts whose excess becomes unverifiable, not the refusal of a reply. Applied: U3.
- **R-U7:** a compare-and-set retry count is a retry count, a profile value, so a source constant for it is `defect` (CLAUDE.md section 5). Applied: U7.
- **R-U13:** bounds on an operator-authored probe file are `defect` (P-1 extension); the geometry comes from the probed service's profile. Applied: U13.
- **R-U18:** a diagnostic ring that silently drops evidence is `defect`: retention is a profile value, and drops must be counted and reported. Applied: U18.
- **Census effect on the `Unregistered sites` table (counted by script from it, 18 sites):** before 4 defect, 5 safety-bound, 1 artifact-bound, 8 pending; after 6 defect (U3, U4, U7, U9, U13, U18; U4 and U9 provisional), 6 safety-bound (U6 added), 1 artifact-bound, 5 pending (U8, U11, U14, U15, U17). The 100 manifest rows are unchanged (none is a cap).

## PM rulings applied (all from the assignment or the top of earlier evidence files)

- P-1, P-2, R-K1, R-95, R-K4, E5/G1, H5/H7, R-W, R-TLS, R-X1, R-T, R-S, R-M1, R-SW, R-195, R-PIN, R-LOC, R-M, R-W1: all concern widths, caps and profile values. **None of the 100 rows is a width or a cap** (every row is a vocabulary, key set, export list, slot list or `Literal`), so none of them changes a row class. They were applied to the cap-like constants found in the same 44 files that have no manifest row (section `Unregistered sites`, R-GAP).
- R-PINLEN (floor = `safety-bound`, ceiling = `defect`): applied to `TOKEN_BYTES` (U11). R-CW (count widths follow R-X1): applied to U1-U3. R-HD (hidden source defaults of a limits object): `call_limits.py` rows 44 and 45 hold a word set and an export list, not defaults; none found in these rows. R-GAP: section below.

## Method and measured results (scratch under `.tmp/t93-4c02/`, stdlib `ast` only, no `image_correction` import, deleted at handoff)

- **Line and key check:** a script printed the AST statement that starts at each manifest line: 100 of 100 are the named table (read by eye). A second script parsed the table below and compared key, line and digest prefix with the manifest: 100 of 100 equal, 0 mismatches. The digest itself was not recomputed: the table witness is `not_run` (`tests/support/` is being edited by another worker; the e855bceb gate verified the manifest; Git is forbidden this turn, so "source unchanged since" is not re-checked here).
- **`__all__` check (33 of the 100 rows, counted by script):** every `__all__` name is defined or imported at module level in the 44 files of the slice: 0 missing, 0 duplicates. Sorting is irregular in 14 modules (no effect).
- **Vocabulary agreement (AST):** 29 pairwise comparisons, all as intended (`OK` 29, `DIFF` 0): rows 1/2, 4/6, 9/16 equal; 8 and 10 and 23 and 29 are subsets of their wider evidence type (`not_audited`, `count_unproven` added only on the evidence side); 25/26 keys equal and values of 26 subset of 23; 35/43, 37/38, 41/80, 67/70, 68/71, 78/79 equal; 53-56 subsets of 52; 66, 70, 71, 72 subsets of 69; 39 keys subset of 42 (13 of 24) and values subset of 40.
- **Consumer counts (grep over `src/image_correction/*.py`):** every row's table is referenced by a consumer except three unreferenced aliases (N1 below).
- **External citation checked:** `_STOP_REASONS` (row 59) equals the 7 members of `anthropic/types/stop_reason.py` of the installed `anthropic-1.12.1`. Claude schema keywords (rows 64, 65): `docs/note/N069-claude-api-provider.md:45-46` documents the supported and rejected keywords; `title`, `discriminator` and `prefixItems` are not mentioned in N069 (grep count 0 each).
- **Focused tests** (`config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`): `not_run`. This is a read-only classification, no source changed, and the earlier readers recorded 271 passed at the same source (`..._4B-runtime-03.md`). Cap witness: `not_run` as instructed (superseded by the e855bceb gate).

Shared reasons: **Z1** closed vocabulary of machine identifiers; the producer (grammar, constructor or writer) and the consumer (parser, closed-set check, typed field) are in this repository and agree (vocabulary check above); the model or profile selects values and the table interprets no user-language word. **Z2** `__all__` export list: interface only, all names defined (check above).

## Census (counted from the table by script; Σ = 100)

| Final class | Rows |
| --- | ---: |
| protocol-bound | 98 |
| safety-bound | 2 |
| artifact-bound, configurable, test-only, defect | 0 |
| pending | 0 |

Against the registry: 99 protocol-bound + 1 safety-bound before; row 30 moves `protocol-bound` to `safety-bound` (the only change). By status: 100 unchanged.

## Rows

| # key | Line, digest | Prior | Consumer and contract | Class | Reason / next action |
| --- | --- | --- | --- | --- | --- |
| 1. auto_reference_access::WireEncoding | 52, 597dfba1 | unchanged [protocol-bound] | typed `encoding` of the wire image holder (`auto_reference_access.py:145-158`); equals row 2 | protocol-bound | Z1 |
| 2. auto_reference_access::_ENCODINGS | 53, 424b8557 | unchanged [protocol-bound] | `:148` `encoding not in _ENCODINGS` refuses | protocol-bound | Z1 |
| 3. auto_reference_access::_Release.__slots__ | 359, b0c3ed2e | unchanged [protocol-bound] | 8 slot names of `_Release` (object layout) | protocol-bound | Python interface, no decision |
| 4. auto_reference_artifacts::ReplyStage | 58, bfd150be | unchanged [protocol-bound] | stored-reply `stage`; equals row 6 (5 stages) | protocol-bound | Z1 |
| 5. auto_reference_artifacts::_REPLY_KEYS | 64, 82c090cf | unchanged [protocol-bound] | `:141` `set(payload) != _REPLY_KEYS`: closed 4-key stored-reply schema (`editor_placed_exterior.py:63` has a different, same-named constant) | protocol-bound | Z1 |
| 6. auto_reference_artifacts::_REPLY_STAGES | 61, f4e8dc63 | unchanged [protocol-bound] | `:81`, `:191` `stage not in _REPLY_STAGES` refuses | protocol-bound | Z1 |
| 7. auto_reference_artifacts::__all__ | 356, 881ea684 | unchanged [protocol-bound] | 15 exports | protocol-bound | Z2 |
| 8. auto_reference_audit::AuditCallVerdict | 103, 85da6826 | unchanged [protocol-bound] | vocabulary consumed as inline literals `auto_reference_audit.py:279-280` (3 allowed + fallback `unsupported`), grammar enum `:439`, parser `:497`; the alias itself has 0 references in src, tests, scripts, tools | protocol-bound | Z1; N1 (alias unreferenced) |
| 9. auto_reference_audit::IdentityCallVerdict | 104, 4d8ee871 | unchanged [protocol-bound] | `:308` allowed set; equals row 16; alias unreferenced | protocol-bound | Z1; N1 |
| 10. auto_reference_audit::_CONSISTENCY_VALUES | 105, 7542c071 | unchanged [protocol-bound] | grammar enum `:437`, parser `:499`; subset of row 18 | protocol-bound | Z1 |
| 11. auto_reference_audit::__all__ | 506, d2e0ba41 | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 12. auto_reference_client::__all__ | 585, 08dce208 | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 13. auto_reference_evidence::AllocationOutcome | 92, e83f30e5 | unchanged [protocol-bound] | 9 allocation outcomes recorded in the evidence; read by `generation_references.py` (11 uses) | protocol-bound | Z1 |
| 14. auto_reference_evidence::AuditVerdict | 52, f77adc91 | unchanged [protocol-bound] | row 8 plus `not_audited`; evidence fields (`auto_references.py`, `auto_reference_stage.py`, `auto_reference_synthesis.py`) | protocol-bound | Z1 |
| 15. auto_reference_evidence::ExclusionReason | 87, 30ed70ab | unchanged [protocol-bound] | row 23 plus `count_unproven`; read in `generation_keywords.py` | protocol-bound | Z1 |
| 16. auto_reference_evidence::IdentityVerdict | 103, 76fe6b03 | unchanged [protocol-bound] | `:737` evidence field; equals row 9 | protocol-bound | Z1 |
| 17. auto_reference_evidence::KeywordResolution | 51, a3fc471f | unchanged [protocol-bound] | `:201` `resolution` field | protocol-bound | Z1 |
| 18. auto_reference_evidence::ReferenceConsistency | 55, 9e84019f | unchanged [protocol-bound] | row 10 plus `not_audited`; evidence fields | protocol-bound | Z1 |
| 19. auto_reference_evidence::SynthesizedOperation | 91, d8dd77d7 | unchanged [protocol-bound] | `:299` `operation` field (replace, attribute, add) | protocol-bound | Z1 |
| 20. auto_reference_evidence::__all__ | 834, 73d5e485 | unchanged [protocol-bound] | 30 exports incl. `MAX_*` names (their C13 rows belong to other slices) | protocol-bound | Z2 |
| 21. auto_reference_judge_receipt::JudgeOutcome | 50, 836fd26d | unchanged [protocol-bound] | `:74` receipt field; a different class of the same name exists in `generation_untrusted_keywords.py:110` | protocol-bound | Z1; N2 |
| 22. auto_reference_judge_receipt::__all__ | 250, af191b85 | unchanged [protocol-bound] | 12 exports | protocol-bound | Z2 |
| 23. auto_reference_keywords::Exclusion | 30, 7f35426c | unchanged [protocol-bound] | 6 uses in file; subset of row 15 | protocol-bound | Z1 |
| 24. auto_reference_keywords::KeywordStatus | 29, f6814a49 | unchanged [protocol-bound] | `:47`, `:178`; the same 3-member Literal is declared again at `generation_references.py:80` | protocol-bound | Z1; N3 |
| 25. auto_reference_keywords::NEGATION_VERDICTS | 32, 8ea27335 | unchanged [protocol-bound] | negation judge grammar and parser (`auto_reference_negation_judge.py:327`); only `affirmed` proves | protocol-bound | Z1 |
| 26. auto_reference_keywords::_VERDICT_EXCLUSION | 33, 678be137 | unchanged [protocol-bound] | keys equal row 25; values subset of row 23; `unknown` maps to `negation_scope_unproven`, never a pass | protocol-bound | Z1 |
| 27. auto_reference_negation_judge::__all__ | 378, 96758edf | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 28. auto_reference_stage::__all__ | 982, dccf62b5 | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |
| 29. auto_reference_synthesis::SynthesisKind | 153, 4a26df88 | unchanged [protocol-bound] | `:313`, `:562`; subset of row 8 | protocol-bound | Z1 |
| 30. auto_reference_synthesis::_SYNTHESIS_BASES | 140, c80c2005 | unchanged [protocol-bound] | `:386` `plan.recommendation.value not in _SYNTHESIS_BASES` refuses every `synthesized_edit` and `covered_edit` keyword (`_PLAN_NOT_EDITABLE`); `Recommendation` has `edit`, `unchanged`, `review` (`audit_plan.py:196-199`); the source comment at `:139` says "Safety-bound: only an audited EDIT or no-op plan may gain or change an edit" | safety-bound | **Changed from the registry.** It is a fail-closed allowlist that excludes `review`, not a wire vocabulary. Registry slice: update the class |
| 31. auto_reference_synthesis::__all__ | 1510, 04b39430 | unchanged [protocol-bound] | 20 exports | protocol-bound | Z2 |
| 32. auto_references::__all__ | 819, 36f7c385 | unchanged [protocol-bound] | 17 exports | protocol-bound | Z2 |
| 33. automatic_review::_INVISIBLE_CATEGORIES | 264, f331db64 | unchanged [safety-bound] | `:282` in `_reserved_skeleton` (`:268`): Unicode General_Category codes Cf Cc Cs Co Cn Mn Me are dropped after NFKC/NFKD so lookalike identities fold to one skeleton; `is_reserved_reviewer_id` refuses a non-ASCII or colliding human id (fail closed) | safety-bound | Unicode standard property values (structure, no word list); protects the reserved automatic-reviewer namespace |
| 34. automatic_review::__all__ | 1190, 29835a88 | unchanged [protocol-bound] | 45 exports | protocol-bound | Z2 |
| 35. b3_cluster_smoke::B3ServiceKind | 105, 07aba1dc | unchanged [protocol-bound] | equals `SERVICES` (row 43, 6 kinds) | protocol-bound | Z1 |
| 36. b3_cluster_smoke::BEARER_ROUTES | 138, e94b546d | unchanged [protocol-bound] | `:1397` a raw-key service may use a bearer only on `(editor, IMAGES_EDIT_PATH)` | protocol-bound | Z1 |
| 37. b3_cluster_smoke::GPU_SERVICES | 114, 93ca05d2 | unchanged [protocol-bound] | 34 uses in file; equals row 38, subset of row 43 | protocol-bound | Z1 |
| 38. b3_cluster_smoke::GpuService | 273, 4a13f7ec | unchanged [protocol-bound] | equals row 37 | protocol-bound | Z1 |
| 39. b3_cluster_smoke::LAUNCHER_PROBE_REASONS | 209, a67b58d0 | unchanged [protocol-bound] | `:250` `.get(error.code, "unexpected_failure")`: keys 13 of the 24 `Reason` members, values subset of `ProbeReason`; an unmapped code falls to a failure reason, never a success | protocol-bound | Z1 |
| 40. b3_cluster_smoke::ProbeReason | 195, b04cf5b6 | unchanged [protocol-bound] | 10 failure reasons, 7 uses | protocol-bound | Z1 |
| 41. b3_cluster_smoke::RAW_KEY_SERVICES | 137, 4289d457 | unchanged [protocol-bound] | `:1397`; equals `cold_start_harness._RAW_KEY_KINDS` (row 80) | protocol-bound | Z1 |
| 42. b3_cluster_smoke::Reason | 146, 28468b42 | unchanged [protocol-bound] | 24 launcher reasons, 6 uses | protocol-bound | Z1 |
| 43. b3_cluster_smoke::SERVICES | 106, e11e8441 | unchanged [protocol-bound] | 16 uses | protocol-bound | Z1 |
| 44. call_limits::UNLIMITED_WORDS | 33, ad7bdb0d | unchanged [protocol-bound] | `config.py:612,622` profile loader: YAML null spellings and an unquoted `none` mean "no limit" under the call-limit keys; a quoted string is unaffected (`style is None`) | protocol-bound | Profile-syntax token set, not a user-language rule (decision 576 not engaged: no model or user text is matched) |
| 45. call_limits::__all__ | 113, d6773603 | unchanged [protocol-bound] | 14 exports | protocol-bound | Z2 |
| 46. candidate_coordinator::__all__ | 4671, fd4fcf84 | unchanged [protocol-bound] | 25 exports | protocol-bound | Z2 |
| 47. capture_directory_guard::__all__ | 157, 33343549 | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 48. change_kinds::NEGATIVE_LIFT_OPERATIONS | 207, dd9138c2 | unchanged [protocol-bound] | `change_kinds.py:266` `operation not in NEGATIVE_LIFT_OPERATIONS` (remove, replace) | protocol-bound | Z1 (the operation enum itself was not re-read) |
| 49. claude_arm_manifest::ARM_JOB_MODES | 58, a3905e91 | unchanged [protocol-bound] | manifest `modes=` (`:63`); `claude_reference_verifier.py:130` `job_mode not in ARM_JOB_MODES` refuses | protocol-bound | Z1 |
| 50. claude_arm_manifest::__all__ | 235, 74c32155 | unchanged [protocol-bound] | 9 exports | protocol-bound | Z2 |
| 51. claude_call_ledger::ClaudeCallPurpose | 74, a6095415 | unchanged [protocol-bound] | `:1832`, `:1873` typed `purpose`; stored in the v2 column (row 57) | protocol-bound | Z1 |
| 52. claude_call_ledger::ClaudeCallState | 65, 79f98301 | unchanged [protocol-bound] | 7 ledger states; rows 53-56 are subsets; also typed in `claude_client.py` | protocol-bound | Z1 |
| 53. claude_call_ledger::_ERROR_HELD_STATES | 77, 6118a74e | unchanged [protocol-bound] | subset of row 52; 6 uses in file, 5 in `gemini_vlm_ledger.py` | protocol-bound | Z1 |
| 54. claude_call_ledger::_EVALUATION_STATES | 80, 2c13bca3 | unchanged [protocol-bound] | `{*_SPEND_STATES, api_error, cancelled}`; subset of row 52 | protocol-bound | Z1 |
| 55. claude_call_ledger::_SPEND_STATES | 76, 3fad55a1 | unchanged [protocol-bound] | 14 uses in file: the states that count as spend | protocol-bound | Z1 |
| 56. claude_call_ledger::_TERMINAL_STATES | 78, ac6e24aa | unchanged [protocol-bound] | subset of row 52 (excludes `reserved`, `dispatch_started`) | protocol-bound | Z1 |
| 57. claude_call_ledger::_V2_COLUMNS | 104, 1be86590 | unchanged [protocol-bound] | `:491` migration loop adds the four columns to the persisted SQLite ledger | protocol-bound | Persisted schema, in this repository |
| 58. claude_client::_MEDIA_FORMATS | 92, 6857adce | unchanged [protocol-bound] | `:371` refuses another media type, `:478` the decoded PIL format must equal the declared one; provider accepts more (N069 names `image/gif`), the pipeline sends only these three | protocol-bound | Provider-accepted subset the pipeline produces; citation of the subset choice is N069 only (not re-fetched) |
| 59. claude_client::_STOP_REASONS | 93, be395ea7 | unchanged [protocol-bound] | `:1163` an unknown stop reason is omitted from recorded metadata (no refusal); equals the 7 members of `anthropic-1.12.1` `types/stop_reason.py` | protocol-bound | Provider wire vocabulary at the pinned SDK |
| 60. claude_count_route::__all__ | 334, b2d0775f | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 61. claude_merged_escalation::__all__ | 250, 4c48447c | unchanged [protocol-bound] | 1 export | protocol-bound | Z2 |
| 62. claude_merged_primary::__all__ | 64, c8b8ac14 | unchanged [protocol-bound] | 1 export | protocol-bound | Z2 |
| 63. claude_reference_verifier::__all__ | 413, 918108ca | unchanged [protocol-bound] | 4 exports | protocol-bound | Z2 |
| 64. claude_schema::_ALLOWED | 29, decc8f2d | unchanged [protocol-bound] | `project_claude_response_schema`: a key outside `_ALLOWED` and `_LOCAL_ONLY` refuses ("unsupported construct"); N069:45-46 documents the supported set | protocol-bound | Z1; N4 (`prefixItems` converted to `items`, not in N069: citation owed (4E)) |
| 65. claude_schema::_LOCAL_ONLY | 13, 383bee87 | unchanged [protocol-bound] | keywords the API rejects (`minimum`, `maximum`, `maxLength`, `maxItems`, ...) are dropped from the wire schema and kept by the local validators; `maxItems` is "unconfirmed" in N069:46 | protocol-bound | N069:46 rejects 6 of the 12 (`minimum`, `maximum`, `multipleOf`, `minLength`, `maxLength`, `maxItems` unconfirmed); `pattern` and `default` are listed as supported at N069:45, so dropping them is more conservative than the doc (local validators keep them, no wrong result); N4 (`exclusiveMinimum`, `exclusiveMaximum`, `title`, `discriminator` not in N069: citation owed (4E)) |
| 66. claude_settings::CLAUDE_ESCALATION_CALL_ROLES | 104, cc33f34f | unchanged [protocol-bound] | 12 roles, subset of row 69; 7 uses in `claude_call_ledger.py` | protocol-bound | Z1 |
| 67. claude_settings::CLAUDE_ESCALATION_ROLES | 72, 2143bef0 | unchanged [protocol-bound] | equals row 70 (8) | protocol-bound | Z1 |
| 68. claude_settings::CLAUDE_ROLES | 50, 6f5e3602 | unchanged [protocol-bound] | equals row 71 (4) | protocol-bound | Z1 |
| 69. claude_settings::ClaudeCallRole | 85, e8438942 | unchanged [protocol-bound] | 14 call roles, 40 uses in 9 modules | protocol-bound | Z1 |
| 70. claude_settings::ClaudeEscalationRole | 62, 9cbd029d | unchanged [protocol-bound] | subset of row 69 | protocol-bound | Z1 |
| 71. claude_settings::ClaudeRole | 49, 642a3208 | unchanged [protocol-bound] | subset of row 69 | protocol-bound | Z1 |
| 72. claude_visual_transport::_ESCALATION_CALL_PREFIXES | 55, adfc3260 | unchanged [protocol-bound] | `:114` `_ESCALATION_CALL_PREFIXES[escalation.role]`; `ClaudeVisualEscalationBinding.role` is the same three-member Literal (`:67-70`, type-level only; the client refuses other role and trigger pairings per the docstring) | protocol-bound | Z1 |
| 73. client_dispatch::ProbeKind | 48, b4333a90 | unchanged [protocol-bound] | `:130`, `:423`, `:550` | protocol-bound | Z1 |
| 74. client_dispatch::ReadingsMode | 46, 64f30a25 | unchanged [protocol-bound] | `:187`; `endpoint_settings.py:65` profile field typed with it | protocol-bound | Z1 |
| 75. client_dispatch::StepKind | 47, e336afd3 | unchanged [protocol-bound] | `:128` | protocol-bound | Z1 |
| 76. client_dispatch::StopReason | 49, 6a88cd1b | unchanged [protocol-bound] | `:133`, `:304`, `:330` dispatcher stop reasons | protocol-bound | Z1 |
| 77. cold_start_harness::Reason | 80, d9850dcf | unchanged [protocol-bound] | harness failure reasons, 4 uses | protocol-bound | Z1 |
| 78. cold_start_harness::SERVICE_KINDS | 67, 4634fa01 | unchanged [protocol-bound] | 6 kinds; equals row 79; `b3_cluster_smoke.GPU_SERVICES` is a subset | protocol-bound | Z1 |
| 79. cold_start_harness::ServiceKind | 66, 924fad92 | unchanged [protocol-bound] | equals row 78; the alias has 0 other references | protocol-bound | Z1; N1 |
| 80. cold_start_harness::_RAW_KEY_KINDS | 69, 5089f568 | unchanged [protocol-bound] | equals row 41 | protocol-bound | Z1 |
| 81. cold_start_harness::__all__ | 1028, 66fe1b9a | unchanged [protocol-bound] | 20 exports | protocol-bound | Z2 |
| 82. cold_start_probe::__all__ | 250, 9fa77dad | unchanged [protocol-bound] | 9 exports incl. 4 `MAX_*` names (U13) | protocol-bound | Z2 |
| 83. commit_identity::__all__ | 157, 875c92b1 | unchanged [protocol-bound] | 8 exports | protocol-bound | Z2 |
| 84. composite_transport::__all__ | 324, ebaf2b2e | unchanged [protocol-bound] | 2 exports | protocol-bound | Z2 |
| 85. concept_authority::__all__ | 123, 22bfa233 | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 86. concept_cards::CardStatus | 80, e77f8418 | unchanged [protocol-bound] | `:582` | protocol-bound | Z1 |
| 87. concept_cards::CloudRoute | 78, 98bcd74d | unchanged [protocol-bound] | `:147` | protocol-bound | Z1 |
| 88. concept_cards::_RECORD_KEYS | 630, d7630382 | unchanged [protocol-bound] | `:656` `set(record) != _RECORD_KEYS`: closed stored-card schema (`generation_reference_send.py:81` has its own constant) | protocol-bound | Z1 |
| 89. concept_catalog::__all__ | 402, 681cbcdd | unchanged [protocol-bound] | 8 exports | protocol-bound | Z2 |
| 90. concept_decision::__all__ | 376, 74abac13 | unchanged [protocol-bound] | 21 exports | protocol-bound | Z2 |
| 91. concept_mentions::WindowKind | 10, 06ae764d | unchanged [protocol-bound] | `:30` | protocol-bound | Z1 |
| 92. concept_mentions::__all__ | 94, c3f20026 | unchanged [protocol-bound] | 11 exports | protocol-bound | Z2 |
| 93. concept_model_pool::MEMBERS | 81, c17e56df | unchanged [protocol-bound] | restorer, reranker, embedder; 11 uses; `_member_caps` dispatches on the three names | protocol-bound | Z1 |
| 94. concept_model_pool::__all__ | 929, 537c30e9 | unchanged [protocol-bound] | 10 exports | protocol-bound | Z2 |
| 95. concept_pool_binding::__all__ | 102, 9d7496ff | unchanged [protocol-bound] | 3 exports | protocol-bound | Z2 |
| 96. concept_pool_client::__all__ | 217, 3b6feca1 | unchanged [protocol-bound] | 3 exports | protocol-bound | Z2 |
| 97. concept_pool_contracts::__all__ | 277, def40c15 | unchanged [protocol-bound] | 17 exports | protocol-bound | Z2 |
| 98. concept_pool_loaders::__all__ | 217, af967b5f | unchanged [protocol-bound] | 10 exports | protocol-bound | Z2 |
| 99. concept_pool_scoring::__all__ | 122, f18399e9 | unchanged [protocol-bound] | 9 exports | protocol-bound | Z2 |
| 100. concept_pool_service::__all__ | 400, f63072a8 | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |

## Findings (no `defect` among the 100 rows)

| ID | Finding | Rows | Class sweep (same owner) |
| --- | --- | --- | --- |
| N1 | Three type aliases have no reference anywhere (grep over src, tests, scripts, tools): `AuditCallVerdict`, `IdentityCallVerdict`, `ServiceKind`. The vocabulary is enforced by inline literals (`auto_reference_audit.py:279,308`) and by `SERVICE_KINDS`, so no wrong result today, but the alias cannot catch drift. 4E hygiene: use the alias in the call or delete it. | 8, 9, 79 | none looked up |
| N2 | `JudgeOutcome` is a `Literal` in `auto_reference_judge_receipt.py:50` and a dataclass in `generation_untrusted_keywords.py:110` (name collision, no import clash found). | 21 | none |
| N3 | `KeywordStatus` is declared twice with the same members (`auto_reference_keywords.py:29`, `generation_references.py:80`). Drift risk only. | 24 | none |
| N4 | Claude schema keywords `title`, `discriminator`, `prefixItems` (grep count 0 in N069) and `exclusiveMinimum`, `exclusiveMaximum` (not in the N069:45-46 lists) have no primary-source citation: `citation owed (4E)`; class kept (as R-T). `pattern` and `default` are dropped although N069:45 lists them as supported (conservative). | 64, 65 | none |
| N5 | Source comment and registry disagree on row 30 (see row). | 30 | none |

## Unregistered sites (R-GAP): cap-like constants of these 44 files that have no manifest row

Found by a name scan of module-level constants (`MAX`, `LIMIT`, `BOUND`, `FLOOR`, `CAP`, `BYTES`, `CHARACTERS`, `ATTEMPTS`, ...) whose name appears in no C13 key of the same file, then reading each consumer. **The scan is by name: inline literal floors and caps are not enumerated (`unmeasured`).** These are not manifest rows and are not admitted; the class is the reader's proposal for the registry slice or 4E. Constants that appear as a `max_length=` bound have C13 rows in other slices and are left to them.

| ID | Site and consumer | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| U1 | `auto_reference_audit.py:101` `_MAX_RESPONSE_CHARACTERS` 65,536; `:452` a longer VLM judge reply returns `None` (never parsed) | safety-bound | R-CW: untrusted model reply, named refusal (the keywords stay unverified, no pass). Sibling copy `generation_reference_verification.py:161` (slice not looked up) |
| U2 | `auto_reference_negation_judge.py:64` 65,536; `:284` same refusal | safety-bound | as U1 |
| U3 | `auto_reference_negation_judge.py:66` `MAX_NEGATION_REASON_CHARACTERS` 512: grammar `maxLength` (`:270`) and parser (`:330`) reject the whole reply when one `reason` is longer; the reason text is then discarded (`:333` keeps only the verdict) | defect | **R-U3 (ruled 2026-11-24):** R-W applies, not R-X1: the cap refuses the whole reply, it does not make an excess count unverifiable. Wrong result: a legal judge reply with a 600-character reason is refused and its verdicts unverifiable (`:333` keeps only the verdict, so the reason has no consumer need). Repair: drop the reason cap, or make it a profile value with a refusal test |
| U4 | `auto_reference_client.py:88` `_CONTRACT_MAX_KEYWORDS` 256 (request cap sent to the server's `normalize_auto_bundle_request`, `knowledge_auto_bundles.py:616-621` applies the `max_keywords` it is given) | defect (provisional) | R-SW: a capacity count. **Measured this turn:** the server passes its profile value, `knowledge_production.py:1245-1249` `max_keywords=settings.max_keywords`; the profile field is `max_keywords: StrictInt = Field(ge=1)` with no ceiling (`config.py:6688`), coupled only to `embedding.max_batch_inputs` (`config.py:7182`). The client copy is a second, fixed cap (`auto_reference_client.py:88,172`): with a profile value above 256 the client raises `request_invalid` for a request the server would accept. The evidence record caps at the same 256 (`MAX_AUTO_KEYWORDS`, C13 rows `auto_reference_evidence.py:332-756`), so the 256 is a family of three. Reachability (any profile above 256) `unmeasured`. Repair: the client takes `max_keywords` from the same profile |
| U5 | `auto_reference_client.py:90` `_MAX_ERROR_BYTES` 16,384: peer error body read bounded, only `error.code` kept | safety-bound | bounded read of a peer reply, refusal = generic error code. Same value in `concept_pool_client.py:39`, `concept_retrieval_client.py:39`, `dino_identity_client.py:75`, `ocr_client.py:71` (slices not looked up) |
| U6 | `automatic_review.py:99` `_MAX_CLARIFICATION_BYTES` 32 KiB; `:830` a larger stored clarification reads as "no question" | safety-bound | **Measured by arithmetic this turn.** The writer is `write_clarification` (`automatic_review.py:787-812`, one caller `correction_runtime.py:1359`); the question is the planner field `Field(min_length=1, max_length=MAX_LEDGER_TEXT)` with `MAX_LEDGER_TEXT` = 4,096 characters (`requirement_ledger.py:52,796`), written by `_canonical` with `ensure_ascii=False` (`:632-635`), so at most 4 bytes per character: 16,384 bytes plus a record envelope of well under 1 KiB. The cap is 32,768, about 1.9 times the largest legal record: it never refuses a legal record, and its refusal is "no question" for an advisory field. Condition: it holds while the planner width stays below about 8,000 characters (a second coupling, to the C13 width). R-X1-style: stored-record read bound |
| U7 | `automatic_review.py:104` `_MAX_SETTLE_ATTEMPTS` 3: compare-and-set retry in `settle` (`:891-916`) | defect | **R-U7 (ruled 2026-11-24):** a compare-and-set retry count is a retry count, a profile value (CLAUDE.md section 5); there is no profile field. Wrong result: a third consecutive ETag conflict raises (`:914` `attempt == _MAX_SETTLE_ATTEMPTS - 1`) instead of retrying. Repair: a required profile field for the settle retry count, with a non-default override test and a refusal test |
| U8 | `automatic_review.py:107` `_MAX_REPORT_BYTES` 8 MiB; `read_ranking` `:517` refuses a larger stored candidate report | pending | R-M: no measured report size (`runs/` not touched). **Narrowed this turn:** the writer is `_summary_bytes` (`candidate_coordinator.py:4501-4510`, stored as `FINAL_REPORT` at `:3290-3294`) and applies no byte cap, so the size is whatever the summary content is; the reader refuses above 8 MiB with `AutomaticReviewError` (`:517-520`). Next check: the schema bounds of `candidate_summary`, to compute a worst case by arithmetic |
| U9 | `b3_cluster_smoke.py:131` `MAX_RESPONSE_BYTES` 16,777,216 (comment "Bounded wire/parser limit"); `:1562`, `:1995`, `:2370` response body, source file and `b64_json` length | defect (provisional) | R-W1 sibling: a base64 image of a 33,554,432-byte `max_image_bytes` (largest tracked value, from `..._4B-runtime-10.md:7`, not re-measured) is 44,739,244 characters, above the cap, so the smoke harness would report `response_invalid` for a legal editor reply. Reachability needs an image above about 12.6 MB: unmeasured |
| U10 | `b3_cluster_smoke.py:132` `TOKEN_BYTES` 48: size of a generated disposable credential (`secrets.token_urlsafe`, `:866`) | safety-bound | R-PINLEN: a floor on generated entropy, not a ceiling |
| U11 | `claude_call_ledger.py:85` `_MAX_RESUME_REPLACEMENTS` 16: `.rN` replacement ids of a resumed escalation call (`:1445`); the 17th raises `ClaudeLedgerError` | pending (R-U7 analogy, PM to confirm) | a count of re-reservations of one paid call. **Measured this turn:** the loop (`:1445-1455`) walks `call_id.r1 ... .r16` to the first id not yet resumed and raises `ClaudeLedgerError` at the 17th; there is no profile field; a grep of `tasks/DECISIONS_INDEX.md` for `246` returned 0 lines, so no decision names 16; the tests exercise up to `.r2` only (`tests/unit/test_planner_resume_call_ids.py:77`). If the PM treats a resume as a retry (R-U7) this is `defect`; if it is only a bound on an id scan under the window budget it is `safety-bound`. Wrong result if a defect: the 17th resume of one call fails closed (no overspend) |
| U12 | `claude_settings.py:204` `LEGACY_ARM_GRANTS_MAX_BYTES` 4,096 read before the pinned SHA-256 check (`:221-224`) | artifact-bound | the file is digest-pinned and measured at 466 bytes (`src/image_correction/legacy_arm_grants.json`); the cap is 8.8 times the pinned file |
| U13 | `cold_start_probe.py:37-40` `MAX_PROBE_DOCUMENT_BYTES` 262,144 (`:212`), `MAX_GENERATED_SIDE` 8,192 (`:81`), `MAX_GENERATED_PIXELS` 16,777,216 (`:95`), `MAX_PARTS` 16 (`:244`) and a text length 1 to 64 (`:101`) | defect | **R-U13 (ruled 2026-11-24):** P-1 extension and R-SW: all are bounds on an operator-authored probe file for a service whose own profile may admit larger images or more parts (`16,777,216` is 4,096 squared). Wrong result: an operator cannot probe a service at its configured geometry. Repair: take the geometry from the probed service's profile or an explicit probe-profile field. The document byte cap is unmeasured against the tracked probe files |
| U14 | `client_dispatch.py:60` `PROBE_BODY_MAX_BYTES` 65,536 (`:65`; also `sam3_client.py:455`, `sdk_dispatch.py:223,327`, `ocr_client.py:303`, `dino_identity_client.py:400`): a larger `/ready` or service-info body is an unknown reading | pending | comment says safety-bound; R-M needs a measured real size. Next check: size of the largest real service-info document (`unmeasured`) |
| U15 | `cold_start_harness.py:78` `_MAX_INFO_BYTES` 262,144 (`:798`) | pending | as U14 |
| U16 | `commit_identity.py:29` `COMMIT_TOKEN_BYTES` 16: exact 32-hex token length (`:30`, DDL length check `:50`) | safety-bound | persisted token format and a 128-bit entropy floor; changing it invalidates stored rows. Not a credential; R-K1 would apply if the PM treats it as a width stated only by this source |
| U17 | `concept_model_pool.py:83` `_MAX_PROFILE_BYTES` 65,536 (`:322`, `:370`): a larger embedder profile file is refused; same constant in `diacritics_restoration.py:108` and 262,144 in `reranker.py:64` | pending | R-95 treats the bootstrap config parser bound as protocol-bound because it precedes any profile; this guard is on a member profile. Measured: the tracked `configs/external-embeddings.example.yaml` is 7,127 bytes (9.2 times smaller); no tracked file has a top-level `embedding:` key and `concept_pool` is null in `configs/dev.yaml:1845`, so reachability is `unmeasured`. Next check: the real embedder profile size |
| U18 | `concept_model_pool.py:87` `_EVENT_LOG_LIMIT` 256 `deque(maxlen=...)` (`:467`): the oldest eviction and load-failure events are dropped silently | defect | **R-U18 (ruled 2026-11-24):** a diagnostic ring that silently drops evidence. Wrong result: after 256 events the oldest eviction and load-failure events are gone with no count and no report (docstring `:796`). Repair: retention becomes a profile value; each drop is counted and reported with the diagnostics, with a non-default override test and a refusal test |

## Handoff

- **Current status:** slice 4C-existing-02 classified: 100 of 100 rows with one class, 0 pending; census 98 protocol-bound, 2 safety-bound, 0 defect (= 100, counted from the table by script). One class change against the registry (row 30). 18 cap-like sites without a manifest row recorded as `Unregistered sites` (first pass: 4 provisional defects U3, U7, U9, U13; 5 safety-bound; 1 artifact-bound; 8 pending. After the 2026-11-24 rulings and measurements, counted by script from the table: 6 defect, 6 safety-bound, 1 artifact-bound, 5 pending); none is admitted. Evidence in this file only; no source, test or registry change; scratch `.tmp/t93-4c02/` deleted.
- **What was already done:** every row's statement read at its manifest line; 33 vocabulary comparisons and the `__all__` check by AST; consumers read or counted per table; the installed `anthropic-1.12.1` stop reasons compared; N069 keywords checked; cap-like constants of the 44 files scanned and their consumers read.
- **What the next agent must do:** the registry slice updates row 30 to `safety-bound` and its reason; 4E repairs U3, U7, U13, U18 (ruled `defect`) and U4, U9 (provisional); the PM confirms U11 (R-U7 analogy); a reader measures U8 (summary schema worst case), U14, U15, U17 as listed; 4E handles N1-N4 hygiene. (Update 2026-11-24, 4C-existing-04 turn: the four rulings and the U4, U6, U8, U11 measurements are recorded above.)
- **What must not be repeated:** the AST vocabulary comparison, the `__all__` definition check and the consumer reads of the 100 rows (unchanged source); the cap witness and the focused test sets stay `not_run` until `tests/support/` is stable.
