"""USD pricing of a Gemini VLM call (decisions 456, 457, R-094): pure accounting.

Prices come from the validated profile (``GeminiUsdBudget``); nothing here reads a file, a
credential or the network, and no price is built in. All money is exact ``Fraction`` arithmetic.
The monthly credit, the pacing and the calendar are the shared ``evaluate_usd``; this module only
prices one call.

The guard can only over-count. A call is reserved at its worst case (every input token at the
input price of the dearest tier it can reach, ``max_output_tokens`` plus the thinking bound at the
output price, for each of its attempts) and, once it settled with usage the response reported, is
charged what that usage costs. Thinking tokens bill as output, so they are always priced at the
output price. A call whose usage is missing or inconsistent stays at its worst case; usage above
the reserved bound is charged as reported, never clamped down to the reservation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, tzinfo
from fractions import Fraction
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from image_correction.claude_usd_budget import usd_fraction
from image_correction.gemini_vlm_settings import (
    GeminiUsdBudget,
    GeminiUsdModelPrice,
    GeminiUsdTier,
    GeminiVlmError,
    GeminiVlmSettings,
)

# Protocol-bound: prices are quoted per million tokens (Gemini API pricing page).
_MTOK: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class GeminiUsdCall:
    """What the reservation knows about one call before it is sent."""

    model_id: str
    # Conservative local bound on the request's input tokens (text bytes plus image bound).
    input_tokens_upper: int
    max_output_tokens: int
    # Bound on thinking tokens, which the API bills as output beside ``max_output_tokens``.
    thinking_tokens_upper: int
    # HTTP attempts one logical call may make: 1 + transport retries (decision 321(2)).
    attempts: int = 1

    def __post_init__(self) -> None:
        if (
            not isinstance(self.model_id, str)
            or any(
                type(value) is not int
                for value in (
                    self.input_tokens_upper,
                    self.max_output_tokens,
                    self.thinking_tokens_upper,
                    self.attempts,
                )
            )
            or self.attempts < 1
            or self.input_tokens_upper < 1
            or self.max_output_tokens < 1
            or self.thinking_tokens_upper < 0
        ):
            raise GeminiVlmError("Gemini USD call bound is invalid")


@dataclass(frozen=True, slots=True)
class GeminiUsage:
    """Token usage a response reported (``usage_metadata``); ``None`` fields were absent."""

    prompt_tokens: int | None
    cached_tokens: int | None
    candidate_tokens: int | None
    thought_tokens: int | None
    tool_use_tokens: int | None
    total_tokens: int | None

    def settled(self) -> tuple[int, int, int] | None:
        """``(uncached input, cached input, output)`` tokens, or ``None`` when the usage cannot be
        trusted: a field of the wrong type or negative, a cache above the prompt, or a total
        below the sum of its parts (an under-reporting response)."""

        values = (
            self.prompt_tokens,
            self.cached_tokens,
            self.candidate_tokens,
            self.thought_tokens,
            self.tool_use_tokens,
            self.total_tokens,
        )
        if any(value is not None and (type(value) is not int or value < 0) for value in values):
            return None
        if self.prompt_tokens is None or self.candidate_tokens is None:
            return None
        cached = self.cached_tokens or 0
        thoughts = self.thought_tokens or 0
        tool_use = self.tool_use_tokens or 0
        if cached > self.prompt_tokens:
            return None
        if (
            self.total_tokens is not None
            and self.total_tokens < self.prompt_tokens + self.candidate_tokens + thoughts + tool_use
        ):
            return None
        # Tool-use prompt tokens are input the model read; thinking tokens bill as output.
        return (
            self.prompt_tokens - cached + tool_use,
            cached,
            self.candidate_tokens + thoughts,
        )


def input_tokens_bound(settings: GeminiVlmSettings, *, text_bytes: int, images: int) -> int:
    """Conservative bound on a request's input tokens: one token per UTF-8 byte of text (a token
    never covers less than a byte) plus the profile's per-image bound for every image.

    Images beyond the profile's ``max_images_per_call``, or any image while the profile sends
    none, are refused here, so the USD reservation can never price fewer images than are sent.
    """

    if type(text_bytes) is not int or type(images) is not int or text_bytes < 0 or images < 0:
        raise GeminiVlmError("Gemini request size is invalid")
    block = settings.images
    if images and (block is None or images > block.max_images_per_call):
        raise GeminiVlmError("Gemini request carries more images than the profile allows")
    per_image = 0 if block is None else block.image_tokens_upper
    bound = text_bytes + images * per_image
    if bound < 1:
        raise GeminiVlmError("Gemini request is empty")
    return bound


def price_for(usd: GeminiUsdBudget, model_id: str) -> GeminiUsdModelPrice:
    """The price row of ``model_id``; a model without one fails closed."""

    row = usd.prices_usd_per_mtok.get(model_id)
    if row is None:
        raise GeminiVlmError("Gemini model has no USD price row")
    return row


def _pick_tier(price: GeminiUsdModelPrice, prompt_tokens: int) -> GeminiUsdTier:
    long_tier = price.long_prompt
    if long_tier is not None and prompt_tokens > long_tier.over_prompt_tokens:
        return long_tier
    return price.standard


def attempt_worst_case(price: GeminiUsdModelPrice, call: GeminiUsdCall) -> Fraction:
    """The worst case of one HTTP attempt of ``call``."""

    tier = _pick_tier(price, call.input_tokens_upper)
    return (
        call.input_tokens_upper * usd_fraction(tier.input)
        + (call.max_output_tokens + call.thinking_tokens_upper) * usd_fraction(tier.output)
    ) / _MTOK


def worst_case_cost(price: GeminiUsdModelPrice, call: GeminiUsdCall) -> Fraction:
    """Dearest cost the call can reach, for each of its ``attempts`` (decision 321(2))."""

    return attempt_worst_case(price, call) * call.attempts


def retry_reserve_cost(price: GeminiUsdModelPrice, call: GeminiUsdCall) -> Fraction:
    """What a settled call still holds for its possible invisible transport retries.

    The reported usage is the final attempt's only; an earlier attempt that was retried may have
    been billed too, so each stays at its worst case. Zero when the profile allows no retries.
    """

    return attempt_worst_case(price, call) * (call.attempts - 1)


def settled_cost(
    price: GeminiUsdModelPrice,
    call: GeminiUsdCall,
    usage: GeminiUsage | None,
) -> Fraction:
    """The charge of a call after it ended: reported usage costs what it costs, plus the retry
    reserve; no usable usage stays at the worst case."""

    split = None if usage is None else usage.settled()
    if split is None:
        return worst_case_cost(price, call)
    uncached, cached, output = split
    tier = _pick_tier(price, uncached + cached)
    cost = (
        uncached * usd_fraction(tier.input)
        + cached * usd_fraction(tier.cached_input)
        + output * usd_fraction(tier.output)
    ) / _MTOK
    return cost + retry_reserve_cost(price, call)


def resolve_time_zone(name: str) -> tzinfo:
    """The IANA zone ``name``; ``UTC`` needs no database, any other name needs tz data."""

    if name == "UTC":
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise GeminiVlmError(
            "Gemini USD time zone is unavailable; install the tzdata package"
        ) from None


__all__ = [
    "GeminiUsage",
    "GeminiUsdCall",
    "attempt_worst_case",
    "input_tokens_bound",
    "price_for",
    "resolve_time_zone",
    "retry_reserve_cost",
    "settled_cost",
    "worst_case_cost",
]
