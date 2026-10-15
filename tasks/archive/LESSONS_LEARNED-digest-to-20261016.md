# LESSONS_LEARNED digest bullets, archived verbatim 2026-10-16

- When appending a numbered decision item, anchor on the end of the last item, then grep the numbers for ascending order.
- Bounded scans prove completeness with a sentinel and refuse overflow; a refusal limit is an explicit pre-parse bound with its own error class, not stack exhaustion; strict JSON version guards stay in the strict byte codec (`model_validate_json(..., strict=True)`); pair each store generation with a random per-commit identity read in the same SQL statement; uncertain creates keep the complete immutable request tuple.
- A child writes one bounded redacted diagnostic line before a collapsed error; deterministic request validation runs in the parent before spawning.
