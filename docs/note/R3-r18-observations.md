# Laptop r18 image and observation comparison

## G09 rewrite comparison (1108)

The historical request passed 15/15 with two store images. The Dec 30 run under the opt-in reference rewrite profile reached FLUX with text only. Both used the same Spanish request, generator identity and seed 42. The two outputs differed in size (848×1200 and 1024×1024). The second retained the older woman and jar, but the hat had a raised crown and the garment no longer clearly showed the requested form. The verifier reported 9 met and 3 unknown. Its two floor-related concerns describe the same visual feature.

All five candidate phrases were marked `not_plain_noun_phrase` at the planner step. Concept selection had zero calls and the send roster was empty. The accepted rewrite added afternoon light. The run did not measure a paired rewrite with the same references. It cannot isolate the rewrite's effect. See the private `runs/fluxref1019/enhance1108.html` and job `gen-0c4bfae0de6c4012b9454cef`. No images are published.

## Mixed X01 (1175)

One synthetic comparison on Dec 30. Generation met the visual request but was labelled `not_met`. The edit missed. The original 30-case baseline remains unchanged. The local report `runs/fluxref1019/r18.html#luna1175` shows both deliveries. [Timing and inputs](../../tasks/archive/closed-20261231/T55F_LUNA_PREFLIGHT.md#live-result-dec-30-06410647-ict).

- Generation took 80.1 seconds. Both arms used the identical FLUX prompt, seed 42 and image SHA-256 `115f82832fbf2d5f130a0fb868d0000e0f0fabedf7b939b65bc33e322bf0273d`. Haiku correctly observed the empty right half twice. It marked the same negative row satisfied in r18 and violated in the mixed run, interpreting emptiness itself as forbidden. The planning ledgers differ (four versus five requirements), so this does not isolate a model change. The mixed rewrite was unavailable after `model_text_reader_unbound`. The original reached diffusion.
- The edit request took 72.5 seconds. The Haiku planner succeeded on repair. One Luna second-reader attempt occurred. The OpenAI audit never started. In the stored child planning evidence `062a291aab5e0de763abf0f32e3a6e555a41a401e09a95cb7c0e3942b9efbd0f`, a COUNT with `change_kind=count` depends solely on an entity with `change_kind=object_add`. In db5148b5, `audit_service.py:781–811` requires the COUNT row itself to carry `object_add`. This is sufficient for `openai-audit-operation-unsupported`. The source was returned unchanged. Neither Luna audit performance nor FLUX editing quality was measured.
- The comparison consumed 12 Haiku attempts (308/500 cumulative) and one Luna attempt (7/500 cumulative). The Image API count remains 5/80.

## X01 output verification boundary

The r18 child saved a complete, trusted seven-row planning ledger with the original prompt digest. Its artifact SHA-256 is `68e0ae8fb3703311718a5240c7cb31ee2409a1c34405cbe1597ea348eb09e31b`. The planner succeeded. The audit still had open questions about placing the bowl. The unplanned dispatch record allowed one edit. At db5148b5, `CandidateCoordinator._unplanned_exit` routes a reviewable output to G40, which only permits unverified delivery.

One required row counts the bowl. This laptop profile selects `count_verification.use: qualify_only`. A visual check of the final candidate could locate the bowl, compare it to the reference and check preservation of the glass. It cannot by itself establish the separate count qualification or clear the parent query cap. The generation count experiment cannot qualify this edit.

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

## Why a good generated image can remain unverified

PM checked the candidate digest, input prompt, actual prompt, stored bundle, ledger ID, image transfers and row verdicts against the generation job. G02 is the Dec 28 control, outside the two r18 jobs.

| Case | Observed result | Cause and limit |
|---|---|---|
| X01 | 4/4. Enhancement accepted the original prompt unchanged. | Haiku's keyword judge excluded “Một chiếc bàn gỗ”. For “ly nước” the only hit was “Hủ tiếu nước” with no assets. The selector picked none. One unsupported query capped verification. The unbound text reader belonged to an older attempt. |
| G02 | 7/8. One woman at the front, small figures behind. The ordinary visual reader marked the count satisfied. | No generation qualification was bound. Eight judged rows and one reference also exclude inline count attestation. |
| X03 | 12/13. The ordinary visual reader counted both cabins. | No generation qualification was bound. Thirteen judged rows exclude inline count attestation even without a reference. |

The laptop profile allows the verifier to attest but requires a qualified count route. Its unconfigured generation block builds a gate with no qualification. The existing [count scope check](../../src/image_correction/generation_acceptance.py) also requires a single entity and count, with no comparison references. A passing report alone cannot turn those historical rich jobs green. Decision 1187 approves a separate blind count trial after qualification. The ordinary verification must still hold.

The PM-labelled [set format](GENCOUNT-1226.md) was validated on 20 distinct decoded pictures (10 FLUX and 10 prior Image Generation controls), 10 per scope. The set has 52 claims across English, Vietnamese and Spanish. The trials reuse images, so there are only 20 independent image identities. Registration digest `c963744f7aacc00be88aef123d219d57e5148b0efcf5eb9347dbae4ea6faad61`. No live count qualification or deployment claim.

## First replies after the negative target fix

Decisions 1149, 1155 and 1162. Three matched original prompts, identical logical renders and schema digests per pair, one normal response per model, no repairs. Each returned text digest matched the first planner attempt. All six ledgers were trusted by the parser.

| Prompt | Haiku 5.5 | GPT-6 Luna |
|---|---|---|
| G07, Chinese | Both motorcycles and pedestrians excluded | Both excluded |
| X09, Spanish | People excluded | People excluded |
| English double negation, diagnostic only | Correct predicate bound to the lid, both `Avoid` and `not` | Correct predicate bound to the lid, only `not` |

Both providers previously failed the target binding on their first replies. This time both bound the state to the lid. Luna declared a complete inventory while omitting the outer instruction. The omission is present in the response itself. The parser cannot establish completeness merely by checking the quoted spans. Generation asks a predicate question only for one checked cue inside its row. These text-only observations establish neither rendering nor a general model ranking. The diagnostic does not decide the two ordinary cases. Cumulative VLM attempts after this probe were Haiku 296/500 and Luna 6/500.

## Fixed API controls on Dec 30

Decision 1185 authorized a separate comparison with the original source bytes. Three of three requests returned images. Each fulfilled the main visible change in the PM's inspection. These mask-free requests bypassed planning by design. They do not supply an automatic pass, end-to-end time or pixel preservation guarantee. The [Images API guide](https://developers.openai.com/api/docs/guides/image-generation) describes image inputs. The [published rates](https://developers.openai.com/api/docs/pricing) matched for the two approved variants on Dec 30. The experiment used the previous smoke variant, `gpt-image-2.6-flare`, with low quality and complexity, no seed and no retry.

| Case | API time | Observed comparison |
|---|---:|---|
| X01 | 7.92 s | Both returned a bowl on the right and kept the glass on the left. The API bowl was larger. Neither preserved every pixel in the glass area. |
| G02 | 8.33 s | Both showed a prominent woman and smaller distant figures. The reference already contained the woman, dress and hat. FLUX saw one reference. The API used the exact 1248×832 transferred picture as its sole edit source and received the same composed text. This tests conditioning and cannot isolate generation ability. |
| X03 | 9.47 s | The API changed the left roof to red tile. Some right-cabin and sky pixels changed. The pipeline had returned the untouched input before dispatching to FLUX. This demonstrates that the requested edit was feasible in another system, leaving the FLUX editor unmeasured. |

Both X controls used the original user instruction, prior source and ordered sample. The observations compare one draw each. Pixel measurements use post-selected rectangles. Mean absolute differences across 8-bit RGB channels were 6.21 (FLUX) and 7.75 (API) around the glass. The API roof, other cabin and sky regions measured 41.01, 11.26 and 3.75 respectively. These are descriptive differences. No automatic score was derived.

Local-only report `runs/fluxref1019/fixed1185/index.html` includes each receipt and the exact comparison rectangles. G02 is restricted to non-commercial R&D, source unknown, rights version `rights-10904da78425b480-ref-v1` under decision 346(2). All three calls requested `store: false`. The model ID, original and wire prompt hashes, ordered image digests and returned image hash matched. The ledger closed all three attempts. Total Images use was 5/80 including two prior smokes. No image from this arm was committed.

## Timing and setup

| Case | Service and catalogue readiness | Generation | Edit stage | Total, kit | Peak kit VRAM |
|---|---:|---:|---:|---:|---:|
| X01 | 773.8 s | 437.1 s | 332.2 s | 1570.6 s | 5150 MiB |
| X03 | 847.7 s | 513.2 s | 69.6 s | 1457.4 s | 5150 MiB |

The times include shared-host contention. X03 edit time ended before dispatch. The four local FLUX qualification steps (base, service, HTTP, edit) passed technically. A reference mug had an extra handle artifact and the partial two-reference cabin edit retained a bright sky outside the mask. Technical qualification does not measure quality.

Both alternative profiles were private and limited to the two approved jobs. [OpenAI model](https://developers.openai.com/api/docs/models/gpt-6-luna), [Google model](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite), [Google prices](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite), checked Dec 30. SDKs OpenAI 3.13.0 and google-genai 2.23.0. Generation-store authority and input hashes were checked for Luna. No production defaults changed. The separate [mixed X01 run](../../tasks/archive/closed-20261231/T55F_LUNA_PREFLIGHT.md) remains a different experiment.
