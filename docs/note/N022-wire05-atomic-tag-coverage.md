# N022: Wire 0.5 atomic tag inference and source coverage

Status: implemented locally; independent QA and live planner re-evaluation pending. Owner: AI Engineer. Updated: 2026-09-24.

## Question and purpose

The registered C06 prompt is a comma-delimited atomic tag list without a wire 0.5 format field. Why did local coverage reject the retained four source spans and five requirement bindings, and what narrow parser rule permits review without treating arbitrary prose as tags?

## Sources and evidence

- Source inspection on 2026-09-24: `production_prompt_formats.py` previously routed only recognized typed tags to `TAGS`; `requirement_ledger.py` and `requirement_planner.py` used prose cue matching for all provider-authored requirements. The prose event suffix rule read `twilight_lighting` as an event.
- The immutable slot-eleven C06 task records four exact tag spans and a fifth relation binding on the first tag. Its raw Gemini response was not retained, so this note does not reconstruct the provider's original coverage claim.
- CPU synthetic/contract tests in `test_production_prompt_formats.py`, `test_prompts.py`, `test_requirement_ledger.py` and `test_requirement_planner.py` exercise the revised local gate. They are not live VLM, image-edit or image-quality evidence.

## Findings and decision

Wire 0.5 now infers `TAGS` only for at least two comma, semicolon or newline delimited segments that are each Unicode alphanumeric identifiers with optional internal underscores and no empty segment. JSON/XML opening syntax retains priority. Recognized typed tags retain their existing route. Mixed prose, typed/untyped syntax, punctuation and empty segments cannot acquire automatic atomic-tag coverage.

The tag parser retains exact original character offsets and rejects empty segments in declared tags. Tag evidence uses `prompt-envelope-tags-v2`; other prompt formats retain `prompt-envelope-v1`. Reparse of stored 0.6 tag evidence with the earlier revision fails identity validation. New wire 0.5 C06 envelopes also differ in detected format and prompt rendering from older attempts. No old job or approved plan is upgraded in place.

For provider-authored tag plans, every untyped tag must have at least one exact-span source binding; typed tags bind the exact value span with their declared kind. No binding may cross a delimiter or cover part of an untyped tag. A tag may support distinct kinds where its syntax supports them: a spatial `side` compound can support both an entity and a relation; an unrelated compound cannot claim a relation. Duplicate same-kind bindings and two unsupported primary kinds on one tag fail. Initial `no`/`not`/`never`/`without` or count operators require their corresponding kind, and mixed or internal operators fail closed. This is a syntactic source-coverage gate: it does not establish that the provider's interpretation matches the image or that a candidate edit is acceptable.

There is no user-controlled threshold or deployment setting in this parser rule. The identifier grammar, delimiter set, parser revision and operator checks are protocol/safety rules. The alternative of keeping all untyped lists on the prose path cannot accept the C06 tag spans; the alternative of accepting any binding touching a tag would let catch-all and duplicate facts pass.

## Validation still required

Independent hard-negative QA, the stable full Windows CPU/coverage gate and Linux CI remain separate. The authorized single new planner call may occur only after QA and read-only ledger preflight. SAM, editor output, preservation and human naturalness are still untested for this C06 continuation.
