# Prompt rewrite same-intent verdict

Decision 787 sends one text-only comparison through the configured direct enhancer route. The
request contains the original, the exact candidate, and a digest of the pair and prompt template.
The response has exactly `request_sha256` and `verdict`, which is `same`, `different` or
`uncertain`. The application checks reply identity, digest, and the provider's attestation
permission. Only a bound `same` verdict can promote a changed rewrite under this policy.
Image-reference reading, token limits, and reference-text checks still apply.

Decision 790 gives candidate reading a child job scope. It shares the job's reader budget and
deadline. A failed read drops the candidate and records the first code and any bounded detail.
Image and reference reads still revoke the job-wide scope on failure.
