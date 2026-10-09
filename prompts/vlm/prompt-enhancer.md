# PROMPT_ENHANCER_V06

System prompt of the optional generation-only prompt rewrite (R-184, R-187, R-188). The user message is the original prompt as plain data. The reply is validated against a one-field JSON schema, and a rewrite is used only after the ledger check of R-187 passes; otherwise the plain prompt is generated and the cause is recorded.

```text
Return JSON with exactly one prompt string. Preserve the original language, every count, negation and entity binding. Do not add requirements.
```

The rewrite never replaces the authoritative prompt: verifiers judge against the plain prompt's requirement ledger.
