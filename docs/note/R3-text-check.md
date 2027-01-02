# R3 text check: judge, OCR reader client and profile block (E2a-E2c)

Task R3-FEATURES-E2 (decisions 346, 347, 348, 458, 512). Evidence class: **code inspection and CPU tests with labelled doubles; no live OCR was run** (no OCR server was available). Status: the judge, the reader client, the profile block and the expected-text carrier (E2d, below) are built; nothing on the generation path calls the judge yet (see "Not built").

## What is built

| Part | File | Contract |
|---|---|---|
| Judge | `src/image_correction/text_check.py` | `judge_text` (pure) and `verify_text` (asks every reader at once in a thread pool, then judges). Never raises on bad data. Statuses `matched`, `mismatch`, `unverified`, `not_checked`; expectation kinds `present`, `absent`, `none`. |
| Reader client | `src/image_correction/ocr_client.py` | One bounded `POST /v1/ocr` (`ocr-v1`) per read; `OcrTextReader` is the blocking adapter `verify_text` calls; `text_readers_from_settings` builds the readers of a profile. |
| Profile block | `config.py` `text_verification` | Optional top-level block; absent = text checking not configured and no serialized profile or digest changes. Example: `configs/overlays/text-verification.example.yaml`. |
| Identity | `endpoint_identity.py` `ocr_identity_of` | Digest of `identity_sha256`, `model` and `reader` from a reader's service-info, for replica agreement. |

## Matching

- **Strict:** NFC, then exact.
- **Lenient:** NFKC, then `fold_composed_letters` (the code, checked 2026-12-12 by probe; it replaces the earlier "NFKD, marks dropped only after a Latin base" text of decision 512): case-fold and reduce each letter to its Unicode base, in every script. A canonical decomposition loses its marks (`é`, `й`→`и`, `ά`→`α`); a letter named `<BASE> WITH <modifier>` reads as that base (`đ`→`d`, and by the same Unicode rule `ø`→`o`, `ł`→`l`, `ħ`→`h`); independent marks (Thai, Devanagari) are kept; `ð`, `þ`, `æ` and cross-script homoglyphs stay different letters. Drop `Z*`, `P*` and `Cf` characters. No per-letter or per-script table. The fold runs to a fixed point (at most 8 rounds). Tests: `tests/unit/test_text_check.py` (letter table by Unicode name and Hypothesis fold invariants).
- **Unit:** a contiguous run of whole OCR lines. The expected text inside a longer line does not match (decision 512, D1).
- **Expected text:** a verbatim excerpt of the user prompt (`extract_prompt_excerpt`); one surrounding quote pair is stripped and recorded; anything not found in the prompt is `text_invalid_expected`. The carrier that hands it to the checker is E2d (not built).

## Quorum and fail-closed rules

- A pass needs `min_agreeing_readers` **complete, distinct** readers that match. A failed, refused, forged or incomplete reader (truncated, malformed rows, wrong model, reader or identity) is excluded and never votes.
- Fewer complete readers than the quorum is `unverified` (`text_quorum_not_met`), never a pass. Two readers with the same id or the same `identity_sha256` make the call `unverified` (`text_duplicate_reader`).
- An empty complete read is `text_missing` for a present text and a match for an absent one.
- A reader that cannot be reached, that answers a refusal (including a GPU-lease conflict 503) or that answers anything other than a strict `ocr-v1` reply for exactly this request is an excluded reader; its error text is not kept.
- `off` calls no reader and reports the label `text not checked` (decision 348).

## Reader client

- Request: `{"model", "images": [data URI]}` with the model from the reader's profile; PNG, JPEG and WebP signatures only.
- Accepted reply: HTTP 200, `X-Ocr-Protocol: ocr-v1`, `X-Ocr-Identity` (64 hex), a body whose `model` and `reader` equal the profile's, whose `identity_sha256` equals the header and that has exactly one result at index 0. The body is parsed after a bounded pass (depth limit, duplicate keys and NaN refused) and validated from the JSON text, because `OcrResponse` is a strict model.
- Transport: Bearer key from a `.secrets` file (never in an error, log or `repr`), no environment proxies, no redirects, one wall-clock deadline, retries and endpoint choice from the reader's `dispatch` block (an OCR read is idempotent pure compute), fixed error codes. HTTPS and the explicit remote approval for any non-loopback host.

## Profile block

`text_verification` (all fields required): `default_mode` (`lenient`, `strict`, `off`), `min_agreeing_readers` (integer from 1 to the reader count, or `null`), `readers` (list). A profile without readers must say `off`, `null` and `[]`. A reader declares `reader_id`, `model`, `endpoints`, `dispatch`, `allow_remote_endpoint`, `api_key_file`, `tls_ca_bundle_file`, the three timeouts, `retry_backoff_seconds` and `max_response_bytes` (the DINO client rules). Readers differ by id and share no endpoint; each reader's key file is a credential role of its listener and may not be another role's key.

## Verification

- `tests/unit/test_text_check.py` (112), `test_ocr_client.py` (contract against the real `create_ocr_app` behind the real Bearer wrapper over a labelled fake backend; request, retry, deadline, forgery and size rows; `verify_text` end to end), `test_text_verification_config.py` (override and refusal per field, the quorum property, digests unchanged while absent), `test_endpoint_identity.py` row.
- 13 targeted mutants on the client and config lines, all killed; on the judge, the survivors are equivalent mutants (double NFKD, fixed-point loop; see the task file).
- Not run: any live OCR or GPU reader, cloud readers (they wait for VLMN S6, decision 458), Windows/Ubuntu CI.

## Expected-text carrier (E2d; decisions 514, 515, 524; R-262, R-261, R-259)

Evidence class: code inspection and CPU tests with labelled doubles (a scripted planner provider and the merged-VLM `RouteDouble`); the live planner effect of the V18 sentence and any live OCR are `not_run`.

| Part | File | Contract |
|---|---|---|
| Carrier roles | `text_carriers.py` | `carrier_role`: identity + `text` = present, flagged negative (`requested_edit`) + `text` = absent, any other `text` tag = invalid. `occurs_on_unit_boundary` (a cut inside a word is refused unless both sides are wide-script characters), `quoted_spans`, `join_carriers` (adjacent pieces of one text joined over whitespace or a punctuation-only gap; never across a segment or polarity). |
| Binding | `requirement_ledger.py` | A carrier binds to one place or is counted (`unbound_text_items`, issue `text_unbound`); ambiguity ruling below; the repair may not add, move or drop a carrier. |
| Plan | `text_expectations.py` | `plan_text_expectations(ledger, prompt, request_texts, max_expected_texts, max_expected_text_characters)` returns `none`, `expectations`, `problems` or `planner_unavailable`; each expectation carries its requirement ids, `target` scope for planner texts, provenance `planner`, `request` or `both`. A plan with `planner == "untrusted"` holds request texts only: E2e must treat it as a cap, never a full text pass. |
| Judge changes | `text_check.py` | An absent text is a violation unless it lies inside a whole-line run of a present text of the same call (`OPEN NOW` does not violate absent `OPEN`); strict mode reads an OCR line break between whole lines as one whitespace run; bidi controls and a quote that is not one whole pair are refused. |

- **Ambiguity ruling (PM).** An excerpt found in several places is placed by, in order: the occurrences inside another uniquely placed carrier, the one exact-case occurrence, the one occurrence inside a quoted span. Still ambiguous: a present text is skipped (only that text `unverified`, other requirements keep their trust); an absent text keeps the whole ledger untrusted (`binding_ambiguous`), so an edit is never widened.
- **Attempt detail.** A skipped or unbound text appears in the planner attempt detail as an unlocated item (length and sha256, no span, no text) and a non-blocking `text_unbound` issue naming the item ([contract](../../contracts/REQUIREMENT_PLANNER.md#text-carriers-t-e2d-r-262-decisions-514-515-524-v18); test `tests/unit/test_planner_obs_text_paths.py`).
- **`expected_text` request field.** Each entry must be a verbatim excerpt of the original prompt on a unit boundary (`expected_text_invalid` otherwise). A missing key stays absent from the request hash. The job record stores counts, hashes and verdict codes.
- **`text_verification` limits.** `max_expected_texts` and `max_expected_text_characters` are required positive integers. `text_expectation_limit` refuses an over-bound request or plan. Both values come from the profile.
- **Known limits.** A text piece repeated verbatim in the prompt stays ambiguous; a bound `text`-tagged conflict item counts one unbound text (a small over-refusal); Thai unspaced compounds can over-refuse; a first reply that did not parse gives a repair no baseline (residual shared with R-259).

## Candidate verdicts and text-mark shadow (R-261, R-262)

Generation advertises the text fields when the profile has a quorum of receipt-capable readers. `expected_text_requires_text_check` refuses explicit text under an effective `off` mode. The frozen plan binds the requested and trusted planner text to the ledger. A request-only whole-image check is supported for source-free generation without accepted references. A target check requires a reviewed requirement-to-region binding. Where the runtime has no such binding, including the standalone generation plan for a source edit, it records `text_scope_unverified`.

`candidate-text/1` binds the exact candidate digest, obligation digest, observed reader identities and outcome. Each contributing reply needs clean, complete, full-frame geometry and a matched `ocr-v2` observation for the submitted bytes. Native v1 readers cannot contribute. Strict comparison preserves accents and script. Control characters in reader lines cause uncertainty. Empty output alone cannot attest absence. A split vote is unverified and the quorum never shrinks. A corrected offer needs its own receipt. Stored manual verdicts with text evidence use `generation_verdict_record_v3` and recheck the selected bytes and receipt before passing.

For generate-then-correct, support assembly joins admitted requirement IDs to the application's rendered support before dispatch. The candidate final report carries the bound rectangle only in the same stored-pixel frame. A verified multipass chain carries the compatible rectangles from each pass. Resize, irregular or conflicting support, and editor-placed regions without geometry give uncertainty. Generation accepts the scope only from the selected correction report and rechecks the delivered bytes before reading text there.

The candidate absence check uses NFC and collapses whitespace. A whole or partial occurrence in an in-scope box makes absence unverified. The check also tries space and empty breaks between adjacent boxed runs in either direction along either image axis. A split occurrence adds uncertainty only. A separate old-text occurrence still gives uncertainty when an exact reviewed replacement in the same region contains the old text.

The presence check matches whole marks in reading order, using the existing strict or lenient normalization. Strict preserves spelling and spacing within a mark and reads a break between marks as expected whitespace. Extra text inside the checked scope yields `text_extra_content` and requires review. An explicit enabled check without a plan yields `text_not_checked`. Candidate OCR starts its verification window after visual verification and any reseed, bounded by the remaining job deadline. Synthetic CPU regression evidence is recorded in the v1g8fix task handoff. Live OCR quality and latency are unmeasured.

`correction.source_marks.mode` is required. Base correction profiles use `off`, which leaves candidate coordination free of shadow work. The [shadow overlay](../../configs/overlays/source-marks-shadow.example.yaml) supplies a local VLM OCR reader, configured mark bound and the `shadow` mode. Shadow starts a read of the exact editor source bytes before dispatch. The job-owned observer awaits that read, freezes inventory against the rendered support, then reads the candidate. Missing support, unsupported frame transforms, split quorum and absent source receipts give uncertainty. Shadow logs mark counts, scope classes, box and frame quality, digests, advisory count and cause codes.

Shadow uses the existing OCR reader deadlines independently of the editor. On normal completion the coordinator publishes the durable decision before waiting for observations. That wait is limited to one configured shadow read budget, the longest configured OCR reader deadline. Cancellation and expiry cancel and drain outstanding work. Measure latency, unavailable readings, geometry refusals and the unverified share in the laptop round. Scene-layer classification and reference correspondence grant no attestation here.

**Non-text marks and `enforce` (decision 840).** `correction.source_marks.mark_inventory` is a required block; committed profiles state `enabled: false`. Enabled, it needs `provider_id` (`local`, `openai`, `claude` or `gemini`), `model_id` (the vision connection's approved id, or the model of the cloud lane), `timeout_seconds` (at most the lane's own call timeout and the candidate deadline), `max_calls_per_job` (null means counted but uncapped), `max_marks`, `authority` and `max_response_bytes`. `attest` also needs the provider in `verification.attesting_providers` (537); `block_only` needs no listing. The inventory call (`mark_inventory_v02`) lists the source's non-text marks with free-form kinds from the model, no word list; its prompt states the 64-character kind limit, because the OpenAI and Claude wire schemas drop `maxLength`, and a reply over a limit is refused as `mark_inventory_kind_over_limit:<observed>:<limit>` or `mark_inventory_marks_over_limit:<observed>:<limit>`; the compare call (`mark_compare_v01`) labels each mark `unchanged`, `changed`, `missing` or `unreadable` on SOURCE and CANDIDATE. Strict JSON, request-digest echo, exact index coverage, response byte cap and call cap apply; any gap is unverified, never a pass. In shadow the non-text verdict is only logged. `enforce` loads only with an enabled inventory and a text reader quorum ([overlay](../../configs/overlays/source-marks-enforce.example.yaml)). It gates the delivered candidate with a `source-marks/1` record (both halves, digests, call count): an outside mark changed or missing gives `NOT_COMPLETED`; unverified, missing or misbound evidence gives `NEEDS_REVIEW`; a pass needs both halves passed. `block_only` never passes the non-text half; under `attest` an empty complete inventory attests absence. In-scope changes are counted, never blocking. Limits: a source without text never passes the text half (empty OCR is not absence); multipass, transformed-frame and coordinator replay paths stay unverified; VLM box precision and latency are unmeasured (labelled doubles only).

**Cloud lanes of the inventory (decision 1214, `cloud_mark_judge.py`).** Each cloud lane accepts `block_only`. Profile load refuses `attest` while the cloud qualification rule is undecided. Local `attest` still requires its provider listing. The lanes use the same templates and coordinate rules:

| Lane | Grant, required exactly when the block names the lane | Pinned job |
|---|---|---|
| `openai` | `openai_vlm.window.role_limits.mark_inventory`; `require_metadata` on | edit grant with SOURCE (digest or `{runtime: source}`) then `{runtime: candidate}` |
| `claude` | `mark_inventory` in `claude.escalation.primary_vlm_arm.granted_roles` and a `claude.role_inference.mark_inventory` row; `sdk_max_retries: 0` | edit job of the arm manifest |
| `gemini` | `mark_inventory` in `gemini_vlm.stages` and `stage_limits` | edit job of the window manifest |

Load refuses a missing or unused grant with `mark_inventory_cloud_grant_required`, and a cap, timeout, reply size or model that the lane cannot hold. A call needs cloud consent for the invoking job, a finite job deadline and the bound pictures in order. Its digest includes a fresh challenge tied to that job. An inventory or compare reply from another call is unverified, including an empty inventory. A prepared transfer that changes the displayed dimensions is refused before credential access because boxes use the source coordinate frame. A possibly sent call consumes the durable role cap after timeout. Each edit round makes at most two calls on its selected lane. Cloud paid roles remain inactive in the committed profiles. Evidence comes from labelled doubles with zero live calls.

Cloud records in `source-marks/1` carry a job digest and, after a valid compare reply, a digest binding the frozen inventory, compare request and compare reply. The result gate checks the recorded job against the invoking job before accepting the record.
