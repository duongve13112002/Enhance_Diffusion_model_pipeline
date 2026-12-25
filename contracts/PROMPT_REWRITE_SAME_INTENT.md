# Prompt rewrite same-intent verdict

Decision 787 sends one text-only comparison through the configured direct enhancer route. The
request contains the original, the exact candidate, a digest of the pair and prompt template, and
the profile's `max_reason_characters` (outside the digest).
The response has exactly `request_sha256`, `verdict` (`same`, `different` or `uncertain`) and
`reason` (revision V02: one sentence naming what decided the verdict). The application checks
reply identity, digest, and the provider's attestation permission. Only a bound `same` verdict
can promote a changed rewrite under this policy; `reason` never gates anything.
Image-reference reading, token limits, and reference-text checks still apply;
`vlm.enhancement.rewrite_check_order` sets whether that reading or this verdict comes first.

Lineage record (`lineage.same_intent`): provider, model, `request_sha256`, `response_sha256`,
the raw `response_json`, `verdict`, and `reason` cut to `same_intent.max_reason_characters`
(`reason_truncated` says whether it was cut). The refused rewrite's text is rewritten prompt
text, so decision 567 applies: it is recorded only when the profile sets
`generation_pipeline.prompt_text_record.enabled: true` (committed profiles carry `false`; then
only `candidate_prompt_sha256`, the verdict and the reason are kept). With the opt-in on, a
non-`same` verdict keeps the refused rewrite as `rejected_candidate`, cut to
`same_intent.max_rejected_candidate_characters` (`rejected_candidate_truncated`), so a wrong
rewrite and a wrong judgement can be told apart. A text whose UTF-8 size is above
`prompt_text_record.max_bytes` is never cut: the record names it
`rejected_candidate_omitted: "too_large"` instead. Both limits are required profile values while
`same_intent.enabled` is true and are absent when it is false. A refusal before a valid reply
(timeout, invalid reply, binding mismatch) records no rejected text. The `reason` is the judge's
own bounded sentence, not prompt text, and stays recorded whatever the opt-in says.

Decision 790 gives candidate reading a child job scope. It shares the job's reader budget and
deadline. A failed read drops the candidate and records the first code and any bounded detail.
Image and reference reads still revoke the job-wide scope on failure.
