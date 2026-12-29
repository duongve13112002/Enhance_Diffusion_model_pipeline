# Laptop r18 image and observation comparison

Dec 30 ICT. R-242, R-261, R-267. Decisions 1124, 1151, 1162, 1175, 1183, 1184. PM visual inspection of two registered synthetic cases. Both generated images meet the requested layout by eye. One edit reached the editor. Neither flow passed automatic verification. No L40S measurement or model ranking.

## What happened

| Case | Generation | Edit | Explanation |
|---|---|---|---|
| X01 | Glass on left, right empty. 4/4 mandatory, unverified due to a capped query. | Pho bowl on right, glass still left. Visually meets. | The editor ran. Three missing requirements on the earlier panel concern the input picture. The plan had open questions, and the resulting image lacks final visual and global verification. |
| X03 | Two wooden cabins with gray roofs. 12/13 mandatory. The verifier counted two correctly, but the count route lacks qualification. | No editor call. The delivered picture is byte-identical to the input. Label `not_met`. | Haiku selected the ambiguity answer for at least one row. The audit stopped proposals, and the dispatcher did not authorize this reason. |

Local report `runs/fluxref1019/r18.html`. Click any image for its original. Check the input and returned digests against the panel before assigning a visual failure. The X03 r17 and r18 source digests differ, so their edited images are not a controlled regression test.

## Matched first observation

The PM reconstructed the first call using the original requirement ledger, original prompt, ordered SOURCE then user image, reference subject and renderer. Both Haiku prompt and projected schema digests match their receipts. Neither image changed size or bytes. The X03 extracted attribute refers to the left cabin without an explicit roof entity. The full request and reference subject `roof` were still present.

| Case | Haiku 5.5, original | GPT-6 Luna | Gemini 3.1 Flash-Lite |
|---|---|---|---|
| X03 | Ambiguity flag. The separate verifier had recognized the gray roof and requested red tiles. | Verified model, no ambiguous rows. Four satisfied rows and one violation, the red tiles. | Setup refused. Zero reservations. |
| X01 | Advanced to edit proposals. | Verified model, response validation failed. No accepted rows. | Setup refused. Zero reservations. |

The X03 stop depends on the observer's answer. A different provider could interpret the same requirement with the same pictures. The system then deterministically blocks a proposal on any ambiguity flag ([parser and disposition](../../src/image_correction/observation_audit.py)). The comparison does not distinguish provider-specific formatting, variance and model behavior. It measures no FLUX editing failure in X03. Keep authorization boundaries intact.

The test allowed only one initial observation per cell. Different providers project their own schemas. The two Gemini requests passed an offline fit and schema check and a test using a fake SDK, isolated ledger and dummy credential. The live adapter returned `audit_setup_refused` without a narrower cause. No Gemini answer or verified wire dispatch. No credential inspection. The Luna X01 refusal does not establish which row failed. Hashes are insufficient to reconstruct an unretained response.

Evidence under `runs/fluxref1019/` (private):

- `fullon/{X01,X03}/{generation,edit}/` contains stage summaries, inputs, deliverables, panels and correction details. Both stages used 15 Haiku reservations per case in total. Cumulative Haiku use 293/500.
- `obs1162/{openai,gemini}/{X03,X01}/result.json` contains the matched job and receipt fingerprints. Luna had one earlier attempt plus two in this comparison, 3/500. Gemini had 0/15 reservations. No retries.
- X03 has an auxiliary in-app Image Generation control using the same two inputs and original request. The left roof is red tile. Water reflections differ. The control was produced under the earlier instruction before reconciling decision 1158 and is excluded from the OpenAI Images API count and comparison.

## Timing and setup

| Case | Service and catalogue readiness | Generation | Edit stage | Total, kit | Peak kit VRAM |
|---|---:|---:|---:|---:|---:|
| X01 | 773.8 s | 437.1 s | 332.2 s | 1570.6 s | 5150 MiB |
| X03 | 847.7 s | 513.2 s | 69.6 s | 1457.4 s | 5150 MiB |

The times include shared-host contention. X03 edit time ended before dispatch. The four local FLUX qualification steps (base, service, HTTP, edit) passed technically. A reference mug had an extra handle artifact and the partial two-reference cabin edit retained a bright sky outside the mask. Technical qualification does not measure quality.

Both alternative profiles were private and limited to the two approved jobs. [OpenAI model](https://developers.openai.com/api/docs/models/gpt-6-luna), [Google model](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite), [Google prices](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite), checked Dec 30. SDKs OpenAI 3.13.0 and google-genai 2.23.0. Generation-store authority and input hashes were checked for Luna. No production defaults changed. The separate [mixed X01 run](../../tasks/T55F_LUNA_PREFLIGHT.md) remains a different experiment.
