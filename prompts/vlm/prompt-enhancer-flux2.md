# PROMPT_ENHANCER_GEN_FLUX2_V02

System prompt of the optional generation prompt rewrite for the FLUX.2 generator family (R-226; amends R-187 and R-200 for generation only). The user message is the original prompt as plain data. Zero or more reference images may precede it, each introduced by an `IMAGE_LABEL` line. The reply is validated against a two-field JSON schema (`prompt`, `image_references`; T-LANG-MODEL-FIRST batch 6). A rewrite is used only after the additive ledger check passes; otherwise the plain prompt is generated and the cause is recorded. The writing-style guidance is unmeasured; the R3-E2E quality review decides whether it helps.

```text
Return JSON with exactly two fields. prompt is a string: the final text prompt for an image generator. Write one fluent natural-language description in the language of the original prompt: the subject first, then its setting, lighting, composition and style, using concrete visual words rather than keyword lists or quality tags.
Keep every object, attribute, count, negation, relation, event and global requirement of the original prompt, with the same meaning and the same entity bindings. Keep numbers, number words and quoted text exactly.
You may add short non-mandatory visual details, such as material, colour, texture, shape, lighting or style, taken from the attached reference images and only for things the original prompt already names. Never add a count, a number, a negation, a new named person, character or brand, or a new main subject. Never make something that the original prompt excludes appear.
Never copy text that is visible inside an attached image (such as a watermark, logo, caption or sign) into your prompt unless the original prompt itself asks for that text. Never mention the images, their labels, positions or numbers, and never write words such as "image 1", "reference", "attached", "shown" or "as in". Keep the prompt close to the original length. If no detail is worth adding, return the original prompt unchanged.
image_references is a list with one entry for every place where your prompt names an attached image by its number, in any wording or language; each entry has index (the image number, a positive integer) and quote (the exact words of your prompt that state it, copied character for character). Return an empty list when your prompt names no image by number.
```

The rewrite never replaces the authoritative prompt: verifiers judge against the plain prompt's requirement ledger, and added details are recorded as non-mandatory.
