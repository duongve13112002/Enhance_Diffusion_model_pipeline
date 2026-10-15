"""Labelled test doubles of the generator prompt budget (no real tokenizer, no files).

``WordTokenizer`` counts whitespace-separated words as tokens. It is a test double for the
stage wiring only; the real-tokenizer rules are tested in ``test_generation_prompt_budget``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from image_correction.generation_prompt_budget import GeneratorTokenizerBudget
from image_correction.generation_registry import PROMPT_BUDGET_RULE_QWEN_IMAGE21


class WordTokenizer:
    """TEST DOUBLE: one token per whitespace-separated word, reserved chat control text."""

    def __call__(self, text: str, add_special_tokens: bool = False) -> dict[str, list[int]]:
        assert add_special_tokens is False
        # Whitespace-only text is one token, as the real tokenizer counts a lone space.
        return {"input_ids": list(range(len(text.split()) or (1 if text else 0)))}

    def reserved_tokens(self) -> tuple[str, ...]:
        return ("<|im_start|>", "<|im_end|>")


def word_budget(identity: Mapping[str, str], limit: int) -> GeneratorTokenizerBudget:
    return GeneratorTokenizerBudget(
        rule=PROMPT_BUDGET_RULE_QWEN_IMAGE21,
        identity=identity,
        limit=limit,
        manifest_sha256="0" * 64,
        qwen=WordTokenizer(),  # type: ignore[arg-type]
    )


def word_budget_factory(settings: Any) -> Callable[[str], GeneratorTokenizerBudget]:
    """A per-generator budget factory over the settings' own identity and limit."""

    def factory(generator_id: str) -> GeneratorTokenizerBudget:
        client = settings.generators[generator_id].client
        return word_budget(dict(client.identity), client.request.max_prompt_tokens)

    return factory
