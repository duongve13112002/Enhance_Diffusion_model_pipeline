# R3 text check: judge, OCR reader client and profile block (E2a-E2c)

Task R3-FEATURES-E2 (decisions 346, 347, 348, 458, 512). Evidence class: **code inspection and CPU tests with labelled doubles; no live OCR was run** (no OCR server was available). Status: the judge, the reader client and the profile block are built; nothing on the generation path calls them yet (see "Not built").

## What is built

| Part | File | Contract |
|---|---|---|
| Judge | `src/image_correction/text_check.py` | `judge_text` (pure) and `verify_text` (asks every reader at once in a thread pool, then judges). Never raises on bad data. Statuses `matched`, `mismatch`, `unverified`, `not_checked`; expectation kinds `present`, `absent`, `none`. |
| Reader client | `src/image_correction/ocr_client.py` | One bounded `POST /v1/ocr` (`ocr-v1`) per read; `OcrTextReader` is the blocking adapter `verify_text` calls; `text_readers_from_settings` builds the readers of a profile. |
| Profile block | `config.py` `text_verification` | Optional top-level block; absent = text checking not configured and no serialized profile or digest changes. Example: `configs/overlays/text-verification.example.yaml`. |
| Identity | `endpoint_identity.py` `ocr_identity_of` | Digest of `identity_sha256`, `model` and `reader` from a reader's service-info, for replica agreement. |

## Matching

- **Strict:** NFC, then exact.
- **Lenient:** NFKD, case-fold, drop `Mn` marks only after a Latin base letter (decision 512: Thai, Devanagari and other non-Latin marks are kept, so lenient is never looser than intended there), drop `Z*`, `P*` and `Cf` characters, `đ` reads as `d`; no homoglyph folding. The fold runs to a fixed point (at most 8 rounds).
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

## Not built (E2d-E2f)

The expected-text carrier (a TEXT requirement kind in the planner, bound to the `text` change kind of T-R259), the coordinator stage that calls `verify_text` on the final candidate and writes the disposition, the admission change that lifts `text_check_unsupported` for profiles with readers, and `model_memory_pass`. Until they land a request that names `text_check` is refused as `text_check_unsupported`, so the field is never accepted and ignored. The five `text_verification` keys are `known-defect:R3-FEATURES-E2E` rows in the config-effect detector until the stage reads them.
