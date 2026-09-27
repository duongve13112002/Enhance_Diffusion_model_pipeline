"""Test-only stand-ins for the decision 64 FLUX.2 Klein prompt-token guard.

``WordTokenizer`` is not the approved tokenizer: it counts one token per whitespace-
separated word of a fixed chat wrapper, so tests can place a prompt exactly at or over a
limit. Real-artifact counting is covered by ``test_flux_prompt_tokens``.
"""

from __future__ import annotations

from typing import Any

from image_correction.flux_prompt_tokens import FluxPromptTokenCounter

# The fixed wrapper adds exactly two tokens around the user's words.
WRAPPER_TOKENS = 2


class WordTokenizer:
    """Deterministic fake with the two calls the counter makes."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def apply_chat_template(
        self,
        messages: list[dict[str, str]],
        *,
        tokenize: bool,
        add_generation_prompt: bool,
        enable_thinking: bool,
    ) -> str:
        assert tokenize is False and add_generation_prompt is True and enable_thinking is False
        assert [message["role"] for message in messages] == ["user"]
        self.calls.append(messages[0]["content"])
        return "<user> " + messages[0]["content"] + " <assistant>"

    def __call__(self, text: str, *, truncation: bool) -> dict[str, Any]:
        assert truncation is False
        return {"input_ids": list(range(len(text.split())))}


def fake_counter(
    model_variant: str = "flux2-klein-4b", *, limit: int = 512
) -> FluxPromptTokenCounter:
    """Return a counter over ``WordTokenizer`` (never the approved artifact)."""

    return FluxPromptTokenCounter(
        model_variant=model_variant,
        manifest_sha256="0" * 64,
        tokenizer=WordTokenizer(),
        limit=limit,
    )


def counter_for(config: Any) -> FluxPromptTokenCounter | None:
    """Return the fake counter a config's route needs, or None when it needs none."""

    if not config.requires_prompt_token_guard:
        return None
    return fake_counter(config.model_variant)
