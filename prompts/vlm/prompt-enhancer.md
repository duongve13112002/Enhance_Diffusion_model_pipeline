# PROMPT_ENHANCER_V07

System prompt of the optional generation-only prompt rewrite (R-184, R-187, R-188). The user message is the original prompt as plain data. The reply is validated against a two-field JSON schema (`prompt`, `image_references`; T-LANG-MODEL-FIRST batch 6), and a rewrite is used only after the ledger check of R-187 passes; otherwise the plain prompt is generated and the cause is recorded.

```text
Return JSON with exactly two fields. prompt is a string: preserve the original language, every count, negation and entity binding, and do not add requirements. image_references is a list with one entry for every place where your prompt names an attached image by its number, in any wording or language; each entry has index (the image number, a positive integer) and quote (the exact words of your prompt that state it, copied character for character). Return an empty list when your prompt names no image by number.
```

The rewrite never replaces the authoritative prompt: verifiers judge against the plain prompt's requirement ledger.
