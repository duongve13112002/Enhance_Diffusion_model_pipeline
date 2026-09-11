# SAM_QUERY_RULES_V06

SAM receives concept/visual prompts through Transformers, not a long LLM system prompt or an entire EditPlan. Compile only validated region proposals.

| Situation | Appropriate current-content query | Avoid |
|---|---|---|
| Blue shirt must become red | `shirt`, with the actual target selector | Querying `red shirt` before it exists. |
| Missing detail on a cap | `cap` or `hat` for the host | Trying to segment the absent detail. |
| Building facade needs changes | `building` plus reviewed instance/ROI | Passing an entire balcony-addition instruction as the SAM query. |
| Group activity must change | `person` plus group filtering | Asking SAM to certify a playful event. |
| Lake needs a reflection | `water` or `lake` | Querying an absent mountain reflection. |
| Entire person is missing | Ground visible floor/ground if useful | Asking SAM to detect a nonexistent person. |

Short English noun phrases are an initial segmentation-prompt choice to evaluate; the user's original prompt can be in another language. This is not an exact-keyword database engine. Query content must reflect visible source content and semantic intent, not a fixed domain-slot table.

Use text and positive/negative boxes only where the pinned Transformers path supports them. Convert normalized application boxes to the processor's verified units; do not confuse raw-model and processor coordinate formats. Candidate confidence is not evidence that an insignia is correct or that the intended person was selected.

Reuse image features across queries when the tested backend supports it. Resolve each query's instance assignment before unioning masks. Do not union every returned mask indiscriminately. Keep the host, placement and global-support rules in [masking](../../docs/masking.md).
