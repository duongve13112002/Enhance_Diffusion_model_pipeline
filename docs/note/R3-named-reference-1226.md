# Reference names, prompt choice and repair coverage (R-261, R-267)

## Bound name (1101)

The G09 ledger binds IDENTITY [33,55) to ENTITY [33,41). The old query matched
the shorter span. Both retrieval paths now merge directly bound affirmative names
and attributes in prompt order, checking the original offsets and normalizing to NFC.
Only attributes supply stated facets. Overlap contributes its characters once.
The reference sentence and the enhancer label use the named noun alone. A negative
identity stays outside the name. The sent entity ID still supplies the acceptance link.

Correction binds the subject when projecting the checked ledger to the audit plan.
An identity needs a direct entity dependency and affirmative evidence at its own
span. Missing, conflicting or denied evidence leaves that identity out. A separate
negative row has no bearing on this decision. The application stores a changed
label on the owning entity as `reference_subject`. The auditor cannot supply it.
Synthesis, allocation, support assembly and FLUX preflight read that label. Older
plans use the entity text because their offsets alone cannot establish polarity.

## Prompt sent with images (1102)

Set `generation_pipeline.enhancement.with_references: original` to retain the typed
text before the application appends its reference roster. The final budget still
applies. FLUX.2, Qwen Image and Gemini use the same choice, independent of how many
images fit in the enhancer context. The merged planning call may already have produced
a candidate. Its rewrite is discarded. An absent or rejected candidate adds no
`enhancement_unavailable` cap when the original prompt and references are sent.
With `enhance`, the existing rewrite and
validation apply. A prompt without references keeps the configured mode.
The original policy also bypasses glossary substitutions and caller rewrites
for a sent roster. Prompt indexes in the typed text still block that roster.
The V04 input still gives the enhancer only names for referenced objects (1090).

## Repair (1103)

In G02 the first reply marked a global item [39,52) non-atomic. Its repair kept the
lighting and style as two global requirements at [39,48) and [49,52). The space
between them can be omitted. The shared repair check requires explicit false on
the original, atomic same-kind fragments inside its span and complete coverage
except for whitespace. The children must bind to the same prompt digest.
An exact obligation keeps its span and declared tag. In edit mode every split
child must match the parent's change tag, including an absent tag. Standalone and
merged repairs enforce this even for overlapping children. Generation permits
different tags on the fragments.
The negative scope, text, selector and edit checks still run. Review still blocks
verification when trust fails.

## Evidence

The saved jobs supplied offsets and bindings for [offline regressions](../../tests/unit/test_named_reference_1226.py).
The [edit and merged regressions](../../tests/unit/test_reference_and_repair_review_1226.py)
check tag inheritance, ledger-to-instruction naming and unavailable rewrites.
The [rewrite tests](../../tests/unit/test_generation_enhancement.py) use a scripted
client. The lead checks visible hands, garment and hat identity and subject count
after FLUX requalification. These outcomes are unmeasured on this revision.
