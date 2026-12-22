## Codex 0.179.0 tool and Stop inputs

`hook-inputs.codex-0.179.0.json` lists the required and declared fields of the `PreToolUse`, `PostToolUse` and `Stop` input schemas embedded in the installed 0.179.0 binary. It is a hand transcription, not a captured payload. No `model-request` input schema is embedded there, so `PostModelRequest` stays on the 0.171.0 schema below.

## Codex model-request schema

The `.json.b64` fixture encodes the upstream bytes verbatim. Base64 preserves the absence of a trailing newline through editors that insert one.

| Tag | Commit | Upstream path | SHA-256 of decoded bytes |
|---|---|---|---|
| `rust-v0.171.0` | `295eca93394bb83a6ec8e0841033f3997f97fcbd` | `codex-rs/hooks/schema/generated/model-request.command.input.schema.json` in `openai/codex` | `5182c45dad9a6f6ece6ded590052323ccd80aaa9ae3649e04a107936fc7a13b0` |
