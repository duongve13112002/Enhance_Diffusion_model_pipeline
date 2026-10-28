"""R3-VLMN-R3 A1: the USD arithmetic of the Gemini VLM guard (decisions 456, 457).

Pure and exact: prices come from the test profile (1.0 / 0.5 / 2.0 USD per million tokens, never
a real quote), money is ``Fraction``, no ledger, key or network is involved.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.gemini_vlm_settings import (
    GeminiUsdModelPrice,
    GeminiVlmError,
    GeminiVlmSettings,
)
from image_correction.gemini_vlm_usd import (
    GeminiUsage,
    GeminiUsdCall,
    attempt_worst_case,
    input_tokens_bound,
    price_for,
    resolve_time_zone,
    retry_reserve_cost,
    settled_cost,
    worst_case_cost,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.gemini_vlm_fixtures import MODEL, with_changes

pytestmark = pytest.mark.usefixtures("no_network")

MTOK = 1_000_000
LONG_THRESHOLD = 1000


def price(*, long_prompt: bool = False) -> GeminiUsdModelPrice:
    row: dict[str, Any] = {
        "standard": {"input": 1.0, "cached_input": 0.5, "output": 2.0},
        "long_prompt": None,
    }
    if long_prompt:
        row["long_prompt"] = {
            "input": 4.0,
            "cached_input": 2.0,
            "output": 8.0,
            "over_prompt_tokens": LONG_THRESHOLD,
        }
    return GeminiUsdModelPrice.model_validate(row)


def call(
    *, input_tokens: int = 1000, output: int = 500, thinking: int = 500, attempts: int = 1
) -> GeminiUsdCall:
    return GeminiUsdCall(MODEL, input_tokens, output, thinking, attempts)


def usage(
    prompt: int | None = 800,
    cached: int | None = 200,
    candidates: int | None = 100,
    thoughts: int | None = 50,
    tool_use: int | None = None,
    total: int | None = None,
) -> GeminiUsage:
    return GeminiUsage(prompt, cached, candidates, thoughts, tool_use, total)


# ----------------------------------------------------------------------------- the call bound


@pytest.mark.parametrize(
    "bad",
    [
        {"input_tokens_upper": 0},
        {"input_tokens_upper": -1},
        {"input_tokens_upper": True},
        {"input_tokens_upper": 1.5},
        {"max_output_tokens": 0},
        {"max_output_tokens": "5"},
        {"thinking_tokens_upper": -1},
        {"thinking_tokens_upper": None},
        {"attempts": 0},
        {"attempts": False},
        {"model_id": 7},
    ],
)
def test_an_invalid_call_bound_is_refused(bad: dict[str, Any]) -> None:
    fields: dict[str, Any] = {
        "model_id": MODEL,
        "input_tokens_upper": 10,
        "max_output_tokens": 10,
        "thinking_tokens_upper": 0,
        "attempts": 1,
        **bad,
    }
    with pytest.raises(GeminiVlmError):
        GeminiUsdCall(**fields)


def test_zero_thinking_tokens_is_a_valid_call_bound() -> None:
    assert call(thinking=0).thinking_tokens_upper == 0


# ----------------------------------------------------------------------------- the worst case


def test_the_worst_case_prices_input_and_output_plus_thinking_exactly() -> None:
    # 1000 * 1.0 + (500 + 500) * 2.0 = 3000 micro-dollars.
    assert worst_case_cost(price(), call()) == Fraction(3000, MTOK)
    assert worst_case_cost(price(), call(thinking=0)) == Fraction(2000, MTOK)


def test_every_attempt_is_priced_at_its_worst_case() -> None:
    assert worst_case_cost(price(), call(attempts=3)) == 3 * attempt_worst_case(price(), call())
    assert retry_reserve_cost(price(), call(attempts=3)) == 2 * attempt_worst_case(price(), call())
    assert retry_reserve_cost(price(), call(attempts=1)) == 0


def test_the_long_prompt_tier_starts_strictly_above_its_threshold() -> None:
    dear = price(long_prompt=True)

    at = worst_case_cost(dear, call(input_tokens=LONG_THRESHOLD))
    over = worst_case_cost(dear, call(input_tokens=LONG_THRESHOLD + 1))

    assert at == Fraction(LONG_THRESHOLD * 1 + 1000 * 2, MTOK)
    assert over == Fraction((LONG_THRESHOLD + 1) * 4 + 1000 * 8, MTOK)


def test_a_price_without_a_long_tier_never_switches() -> None:
    assert worst_case_cost(price(), call(input_tokens=10 * LONG_THRESHOLD)) == Fraction(
        10 * LONG_THRESHOLD + 2000, MTOK
    )


def test_a_model_without_a_price_row_is_a_setup_error() -> None:
    settings = GeminiVlmSettings.model_validate(with_changes({}))

    assert price_for(settings.usd, MODEL) is settings.usd.prices_usd_per_mtok[MODEL]
    for missing in ("gemini-3.1-flash-lite-image", "", "claude-haiku-5-5"):
        with pytest.raises(GeminiVlmError, match="no USD price row"):
            price_for(settings.usd, missing)


# ----------------------------------------------------------------------------- the settled charge


def test_a_settled_call_costs_its_reported_usage_split_by_cache_and_thinking_as_output() -> None:
    # uncached 600 * 1.0 + cached 200 * 0.5 + (100 + 50) * 2.0 = 1000 micro-dollars.
    assert settled_cost(price(), call(), usage()) == Fraction(1000, MTOK)


def test_a_cache_free_response_pays_every_prompt_token_at_the_input_price() -> None:
    assert settled_cost(price(), call(), usage(cached=None, thoughts=None)) == Fraction(
        800 + 200, MTOK
    )


def test_tool_use_prompt_tokens_are_input_the_model_read() -> None:
    reported = usage(prompt=100, cached=0, candidates=10, thoughts=0, tool_use=50)

    assert settled_cost(price(), call(), reported) == Fraction(150 * 1 + 10 * 2, MTOK)


def test_a_settled_call_keeps_the_retry_reserve_of_its_invisible_attempts() -> None:
    twice = call(attempts=2)

    assert settled_cost(price(), twice, usage()) == Fraction(1000, MTOK) + attempt_worst_case(
        price(), twice
    )


def test_usage_above_the_reserved_bound_is_charged_as_reported_never_clamped() -> None:
    small = call(input_tokens=10, output=5, thinking=0)
    big = usage(prompt=5000, cached=0, candidates=3000, thoughts=0)

    charged = settled_cost(price(), small, big)

    assert charged == Fraction(5000 * 1 + 3000 * 2, MTOK)
    assert charged > worst_case_cost(price(), small)


def test_the_settled_tier_follows_the_reported_prompt_not_the_bound() -> None:
    dear = price(long_prompt=True)
    small = call(input_tokens=10)

    short = settled_cost(
        dear, small, usage(prompt=LONG_THRESHOLD, cached=0, candidates=1, thoughts=0)
    )
    long = settled_cost(
        dear, small, usage(prompt=LONG_THRESHOLD + 1, cached=0, candidates=1, thoughts=0)
    )

    assert short == Fraction(LONG_THRESHOLD * 1 + 2, MTOK)
    assert long == Fraction((LONG_THRESHOLD + 1) * 4 + 8, MTOK)


INCONSISTENT = [
    ("prompt-missing", usage(prompt=None)),
    ("candidates-missing", usage(candidates=None)),
    ("negative-prompt", usage(prompt=-1, cached=0)),
    ("negative-candidates", usage(candidates=-1)),
    ("negative-cache", usage(cached=-1)),
    ("negative-thoughts", usage(thoughts=-1)),
    ("bool-prompt", usage(prompt=True, cached=0)),  # type: ignore[arg-type]
    ("float-prompt", usage(prompt=1.5, cached=0)),  # type: ignore[arg-type]
    ("string-candidates", usage(candidates="9")),  # type: ignore[arg-type]
    ("cache-above-prompt", usage(prompt=100, cached=101)),
    ("total-below-parts", usage(total=800 + 100 + 50 - 1)),
    ("total-below-parts-with-tool-use", usage(tool_use=10, total=800 + 100 + 50 + 9)),
]


@pytest.mark.parametrize(("name", "reported"), INCONSISTENT, ids=[row[0] for row in INCONSISTENT])
def test_missing_or_inconsistent_usage_settles_at_the_worst_case(
    name: str, reported: GeminiUsage
) -> None:
    del name
    assert reported.settled() is None
    assert settled_cost(price(), call(), reported) == worst_case_cost(price(), call())
    assert settled_cost(price(), call(attempts=2), reported) == worst_case_cost(
        price(), call(attempts=2)
    )


def test_no_usage_at_all_settles_at_the_worst_case() -> None:
    assert settled_cost(price(), call(), None) == worst_case_cost(price(), call())


def test_a_total_that_equals_or_exceeds_its_parts_is_consistent() -> None:
    parts = 800 + 100 + 50
    assert usage(total=parts).settled() == (600, 200, 150)
    assert usage(total=parts + 7).settled() == (600, 200, 150)
    assert usage(cached=800).settled() == (0, 800, 150)


# ----------------------------------------------------------------------------- the input bound


def test_the_input_bound_counts_one_token_per_byte_plus_the_per_image_bound() -> None:
    text_only = GeminiVlmSettings.model_validate(with_changes({}))
    assert input_tokens_bound(text_only, text_bytes=100, images=0) == 100

    imaged = GeminiVlmSettings.model_validate(
        with_changes(
            {
                "send_images": True,
                "images": {
                    "image_transfer": {
                        "max_transfer_bytes": 1000,
                        "max_edge_px": 512,
                        "min_edge_px": 64,
                        "max_aspect_error": 0.01,
                    },
                    "max_images_per_call": 2,
                    "image_tokens_upper": 300,
                },
            }
        )
    )
    assert input_tokens_bound(imaged, text_bytes=100, images=2) == 700
    assert input_tokens_bound(imaged, text_bytes=0, images=1) == 300
    with pytest.raises(GeminiVlmError, match="more images"):
        input_tokens_bound(imaged, text_bytes=100, images=3)


def test_a_profile_that_sends_no_images_prices_none_and_refuses_any() -> None:
    text_only = GeminiVlmSettings.model_validate(with_changes({}))

    with pytest.raises(GeminiVlmError, match="more images"):
        input_tokens_bound(text_only, text_bytes=100, images=1)


@pytest.mark.parametrize(
    ("text_bytes", "images"), [(-1, 0), (0, -1), (0, 0), (True, 0), (1, False), (1.0, 0), ("1", 0)]
)
def test_an_empty_or_malformed_request_size_is_refused(text_bytes: Any, images: Any) -> None:
    settings = GeminiVlmSettings.model_validate(with_changes({}))

    with pytest.raises(GeminiVlmError):
        input_tokens_bound(settings, text_bytes=text_bytes, images=images)


# ----------------------------------------------------------------------------- time zones


def test_utc_needs_no_database_and_a_named_zone_resolves() -> None:
    assert resolve_time_zone("UTC").utcoffset(None) is not None
    assert str(resolve_time_zone("Europe/Berlin")) == "Europe/Berlin"


@pytest.mark.parametrize("name", ["Not/AZone", "Europe/Atlantis", "../etc/passwd", "UTC+25"])
def test_an_unknown_zone_is_a_setup_error_not_a_fallback_to_utc(name: str) -> None:
    with pytest.raises(GeminiVlmError, match="time zone"):
        resolve_time_zone(name)


# ----------------------------------------------------------------------------- properties


tokens = st.integers(min_value=0, max_value=3_000_000)


@given(
    input_tokens=st.integers(1, 3_000_000),
    output=st.integers(1, 100_000),
    thinking=st.integers(0, 100_000),
    attempts=st.integers(1, 5),
)
def test_property_the_worst_case_is_exact_monotone_and_scales_with_attempts(
    input_tokens: int, output: int, thinking: int, attempts: int
) -> None:
    row = price(long_prompt=True)
    base = call(input_tokens=input_tokens, output=output, thinking=thinking, attempts=1)
    many = call(input_tokens=input_tokens, output=output, thinking=thinking, attempts=attempts)

    tier_in, tier_out = (4, 8) if input_tokens > LONG_THRESHOLD else (1, 2)
    expected = Fraction(input_tokens * tier_in + (output + thinking) * tier_out, MTOK)
    assert worst_case_cost(row, base) == expected
    assert worst_case_cost(row, many) == attempts * expected
    more_output = call(input_tokens=input_tokens, output=output + 1, thinking=thinking)
    assert worst_case_cost(row, more_output) > worst_case_cost(row, base)


@given(
    prompt=st.integers(0, 2000),
    cached_share=st.integers(0, 100),
    candidates=st.integers(0, 500),
    thoughts=st.integers(0, 500),
    attempts=st.integers(1, 4),
)
def test_property_usage_within_the_bound_never_costs_more_than_the_reservation(
    prompt: int, cached_share: int, candidates: int, thoughts: int, attempts: int
) -> None:
    row = price(long_prompt=True)
    cached = prompt * cached_share // 100
    # The reservation bound covers the reported usage, as the request limits make it do.
    bound = call(
        input_tokens=max(prompt, 1), output=max(candidates, 1), thinking=thoughts, attempts=attempts
    )
    reported = usage(prompt=prompt, cached=cached, candidates=candidates, thoughts=thoughts)

    assert reported.settled() is not None
    assert settled_cost(row, bound, reported) <= worst_case_cost(row, bound)


@given(
    prompt=tokens,
    cached=tokens,
    candidates=tokens,
    thoughts=tokens,
    total=st.one_of(st.none(), tokens),
)
def test_property_settled_usage_is_all_or_nothing_and_never_negative(
    prompt: int, cached: int, candidates: int, thoughts: int, total: int | None
) -> None:
    reported = usage(
        prompt=prompt, cached=cached, candidates=candidates, thoughts=thoughts, total=total
    )
    split = reported.settled()
    consistent = cached <= prompt and (total is None or total >= prompt + candidates + thoughts)

    assert (split is not None) is consistent
    if split is not None:
        assert min(split) >= 0
        assert split == (prompt - cached, cached, candidates + thoughts)
        assert settled_cost(price(), call(), reported) >= 0
    else:
        assert settled_cost(price(), call(), reported) == worst_case_cost(price(), call())
