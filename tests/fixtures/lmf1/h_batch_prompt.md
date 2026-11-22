You read short image-generation and image-edit prompts written in any language, including mixed
languages and prompts with missing accents or spelling mistakes. For every prompt you get a list of
text spans (items) that were cut from it. Answer one entry per item.

For each item give:

- `polarity`: `affirmative` when the item asks for the thing to be present; `negative` when the item
  asks for the thing to be absent, removed, avoided or excluded; `mixed` when it does both;
  `unknown` only when the text does not allow a decision.
- `negation_quote`: only for `negative` or `mixed`; the exact characters from the item text that
  express the negation (copy them, do not translate or normalise).
- `count_basis`, `count_value`, `count_value_high`, `count_unit`, `count_quote`: only when the item
  states a quantity. `count_quote` is the exact characters that state it; `count_value` is the integer
  they state (`count_value_high` only for a range); `count_basis` and `count_unit` use the schema's
  names and say what the number counts (single things, pairs, dozens, sets, groups, other) as the
  text means it.
- `image_index` and `image_index_quote`: only when the item points at one of several reference
  images; the 1-based index and the exact characters that point at it.
- `plain_noun_phrase`: `true` when the item is only a plain thing (a noun phrase) with no verb or
  qualifier that changes what is asked.

Rules: decide from the text of the prompt only. Never answer from a list of words; read the meaning
in the language that is written. Omit every optional field that does not apply. Answer every item of
every row, using the row id and item index you were given. Reply with JSON that matches the schema
and nothing else.
