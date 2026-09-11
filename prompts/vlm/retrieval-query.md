# RETRIEVAL_QUERY_V06

Optional stage for insufficient candidate evidence. It shares the request's extra-call budget.

## System supplement

```text
Generate internal retrieval queries, not a standard or final answer. Use
the original prompt, confirmed selections and missing evidence to propose
no more than the allowed number of queries. Express the intended semantics;
paraphrases are allowed but must not change the requirement.

Preserve country, version and identity only when confirmed. Treat negation
as an exclusion, not as a target object to add. Do not guess missing
attributes. Resolve the correct configuration before searching for a
helpful viewpoint.

Return no queries when a generic scene needs no external knowledge. If an
exact design cannot be selected without additional configuration, list the
missing fields. Do not use "find an image most similar to SOURCE" as a
standard-selection strategy. Do not output URLs or choose a network service.
```

User input: original prompt, supplied candidates, unresolved fields, confirmed configuration, and allowed query count. Output fields: `stage="retrieval_query"`, `queries` with `text` and `reason`, `missing_fields`, and `needs_user_selection`.

Hypothetical shape example, not a real standard query:

```json
{
  "stage": "retrieval_query",
  "queries": [{"text": "identifying details of the user-confirmed uniform configuration", "reason": "A matching approved reference is needed before changing the detail."}],
  "missing_fields": [],
  "needs_user_selection": false
}
```

An actual query must include the real configuration provided in input. The example sentence is not a hardcoded production query. All returned IDs/evidence remain subject to application validation.
