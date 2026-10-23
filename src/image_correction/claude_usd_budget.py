"""Monthly USD guard of every Claude call (decisions 297c, 301b, R-094): pure accounting.

Prices come from the validated profile (``ClaudeUsdBudget``); nothing here reads a file, a
credential or the network. All money is exact ``Fraction`` arithmetic. A call is charged what
its settled token usage costs; a call that never settled (crash, ambiguity, no response) is
charged at its worst case, so the guard can only over-count and never admit a call that the
credit cannot cover. The ledger runs ``evaluate_usd`` inside the reservation transaction, for
the evaluation and the escalation purpose alike.
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from fractions import Fraction
from typing import Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from image_correction.call_limits import UNLIMITED_LABEL
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ClaudeUsdBudget, ClaudeUsdModelPrice, ClaudeUsdTier
from image_correction.gemini_vlm_settings import GeminiUsdBudget

# Protocol-bound: prices are quoted per million tokens (Anthropic pricing page).
_MTOK: Final = 1_000_000
UsdRefusal = Literal["usd_no_credit_for_month", "usd_hard_cap", "usd_daily_pacing"]
USD_REFUSALS: Final[tuple[UsdRefusal, ...]] = (
    "usd_no_credit_for_month",
    "usd_hard_cap",
    "usd_daily_pacing",
)


class ClaudeUsdSetupError(ClaudeSetupError):
    """A price row or time zone the guard needs is missing; the call fails closed."""


@dataclass(frozen=True, slots=True)
class ClaudeUsdCall:
    """What the reservation knows about one call before it is sent."""

    model_id: str
    # Conservative local bound on the request's input tokens (UTF-8 bytes plus image patches).
    input_tokens_upper: int
    max_output_tokens: int
    us_inference: bool
    # HTTP attempts one logical call may make: 1 + ``claude.sdk_max_retries`` (decision
    # 321(2)); invisible SDK retries are reserved, as calls and USD, before the first one.
    attempts: int = 1

    def __post_init__(self) -> None:
        if (
            not isinstance(self.model_id, str)
            or type(self.attempts) is not int
            or self.attempts < 1
            or type(self.input_tokens_upper) is not int
            or type(self.max_output_tokens) is not int
            or type(self.us_inference) is not bool
            or self.input_tokens_upper < 0
            or self.max_output_tokens < 0
            # Zero output tokens is the tokenless metadata request only (``models_request``).
            or (self.max_output_tokens == 0 and self.input_tokens_upper != 0)
        ):
            raise ClaudeUsdSetupError("Claude USD call bound is invalid")

    @classmethod
    def models_request(cls, model_id: str) -> ClaudeUsdCall:
        """A Models API metadata request: no tokens, so USD 0, but still gated by the credit.

        Its billing is unconfirmed by the documentation; no cost is invented for it.
        """

        return cls(model_id, 0, 0, False)


@dataclass(frozen=True, slots=True)
class UsdSpend:
    """One priced ledger row; ``reserved_at`` is ``None`` for a row without a timestamp."""

    reserved_at: float | None
    cost: Fraction


@dataclass(frozen=True, slots=True)
class UsdStatus:
    """One evaluation of the month's credit.

    ``refusal`` is the verdict for a zero-cost call (the read-out has no request to price); a
    real call is refused earlier when its worst case exceeds the remainder or the allowance.
    """

    month: str
    # ``None`` with ``unlimited`` is an explicit ``null`` credit (no USD cap, spend still
    # counted); ``None`` without it is a month the profile does not name (every call refused).
    credit: Fraction | None
    month_spend: Fraction
    spend_before_today: Fraction
    today_spend: Fraction
    days_left: int
    allowance: Fraction | None
    worst_case: Fraction
    refusal: UsdRefusal | None
    # Evaluation rows written before the guard priced them whose cost the ledger cannot know
    # (no admission bound, no usable usage): counted at USD 0 and reported, never invented.
    unpriced_history_rows: int = 0
    unlimited: bool = False

    @property
    def remaining(self) -> Fraction | None:
        return None if self.credit is None else self.credit - self.month_spend

    @property
    def credit_label(self) -> str:
        """The credit in force: decimal USD, ``unlimited`` or ``none`` (month not configured)."""

        if self.unlimited:
            return UNLIMITED_LABEL
        return "none" if self.credit is None else f"{float(self.credit):.6f}"

    def as_record(self) -> dict[str, object]:
        """Content-free read-out; amounts are decimal USD strings."""

        def usd(value: Fraction | None) -> str | None:
            return None if value is None else f"{float(value):.6f}"

        return {
            "month": self.month,
            "credit_usd": usd(self.credit),
            "credit_limit": self.credit_label,
            "month_to_date_usd": usd(self.month_spend),
            "remaining_usd": usd(self.remaining),
            "todays_spend_usd": usd(self.today_spend),
            "todays_allowance_usd": usd(self.allowance),
            "days_left_in_month": self.days_left,
            "refusal": self.refusal,
            "unpriced_history_rows": self.unpriced_history_rows,
        }


def usd_fraction(value: float) -> Fraction:
    if not math.isfinite(value):
        raise ClaudeUsdSetupError("Claude USD amounts must be finite")
    return Fraction(repr(float(value)))


def price_for(usd: ClaudeUsdBudget, model_id: str) -> ClaudeUsdModelPrice:
    """The price row of ``model_id``; a model without one fails closed."""

    row = usd.prices_usd_per_mtok.get(model_id)
    if row is None:
        raise ClaudeUsdSetupError("Claude model has no USD price row")
    return row


def _tier_cost(
    tier: ClaudeUsdTier, *, uncached: int, writes: int, reads: int, out: int
) -> Fraction:
    # Cache writes are charged at the dearer of the 5m and 1h prices: the receipt does not
    # say which TTL billed them, so the bound can only over-count.
    write_price = max(usd_fraction(tier.cache_write_5m), usd_fraction(tier.cache_write_1h))
    return (
        uncached * usd_fraction(tier.input)
        + writes * write_price
        + reads * usd_fraction(tier.cache_read)
        + out * usd_fraction(tier.output)
    ) / _MTOK


def _pick_tier(price: ClaudeUsdModelPrice, prompt_tokens: int) -> ClaudeUsdTier:
    long_tier = price.long_prompt
    if long_tier is not None and prompt_tokens > long_tier.over_prompt_tokens:
        return long_tier
    return price.standard


def settled_cost(
    price: ClaudeUsdModelPrice,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_write_tokens: int,
    cache_read_tokens: int,
    us_inference: bool,
) -> Fraction:
    """Cost of a call from its reported usage; thinking tokens are inside ``output_tokens``."""

    prompt = input_tokens + cache_write_tokens + cache_read_tokens
    cost = _tier_cost(
        _pick_tier(price, prompt),
        uncached=input_tokens,
        writes=cache_write_tokens,
        reads=cache_read_tokens,
        out=output_tokens,
    )
    return cost * usd_fraction(price.us_inference_multiplier) if us_inference else cost


def worst_case_cost(price: ClaudeUsdModelPrice, call: ClaudeUsdCall) -> Fraction:
    """Dearest cost the call can reach: every input token at the dearest input-side price
    of its tier plus ``max_output_tokens`` (thinking included) at the output price, for each
    of its ``attempts`` (decision 321(2))."""

    return attempt_worst_case(price, call) * call.attempts


def retry_reserve_cost(price: ClaudeUsdModelPrice, call: ClaudeUsdCall) -> Fraction:
    """What a settled call still holds for its possible invisible SDK retries.

    The receipt's usage is the final attempt's only; an earlier attempt the SDK retried may
    have been billed too (a timeout after the server accepted it), so each one stays at its
    worst case (decision 321(2)). Zero when the profile allows no retries.
    """

    return attempt_worst_case(price, call) * (call.attempts - 1)


def attempt_worst_case(price: ClaudeUsdModelPrice, call: ClaudeUsdCall) -> Fraction:
    """The worst case of one HTTP attempt of ``call``."""

    tier = _pick_tier(price, call.input_tokens_upper)
    dearest_input = max(
        usd_fraction(tier.input),
        usd_fraction(tier.cache_write_5m),
        usd_fraction(tier.cache_write_1h),
    )
    cost = (
        call.input_tokens_upper * dearest_input + call.max_output_tokens * usd_fraction(tier.output)
    ) / _MTOK
    return cost * usd_fraction(price.us_inference_multiplier) if call.us_inference else cost


def resolve_time_zone(name: str) -> tzinfo:
    """The IANA zone ``name``; ``UTC`` needs no database, any other name needs tz data."""

    if name == "UTC":
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ClaudeUsdSetupError(
            "Claude USD time zone is unavailable; install the tzdata package"
        ) from None


def evaluate_usd(
    usd: ClaudeUsdBudget | GeminiUsdBudget,
    zone: tzinfo,
    now: float,
    spends: Iterable[UsdSpend],
    worst_case: Fraction,
    unpriced_history_rows: int = 0,
) -> UsdStatus:
    """Month-to-date spend, today's allowance and whether a call of ``worst_case`` fits.

    Provider-neutral since decision 456: the credit and the pacing are the only fields read, and
    the Claude and the Gemini VLM budgets both carry them (prices stay the caller's).

    Hard cap: month-to-date plus the call must not exceed the month's credit. Pacing
    (``even_daily``): today's allowance is the credit left before today divided by the days
    left in the month including today; today's spend plus the call must stay inside it.
    A row without a timestamp, or stamped after the month began, counts toward the month
    and toward today, so a stepped-back clock cannot hide spend.
    """

    local = datetime.fromtimestamp(now, zone)
    month = f"{local.year:04d}-{local.month:02d}"
    month_start = datetime(local.year, local.month, 1, tzinfo=zone).timestamp()
    today_start = datetime(local.year, local.month, local.day, tzinfo=zone).timestamp()
    days_left = calendar.monthrange(local.year, local.month)[1] - local.day + 1
    month_spend = Fraction(0)
    today_spend = Fraction(0)
    for row in spends:
        if row.reserved_at is None or row.reserved_at >= month_start:
            month_spend += row.cost
            if row.reserved_at is None or row.reserved_at >= today_start:
                today_spend += row.cost
    before = month_spend - today_spend
    # An absent month refuses every call; an explicit ``null`` month is unlimited (decisions
    # 315, 457): no hard cap and no pacing allowance, the spend above is still summed.
    named = month in usd.monthly_credit_usd
    configured = usd.monthly_credit_usd.get(month)
    credit = None if configured is None else usd_fraction(configured)
    unlimited = named and configured is None
    allowance = None
    refusal: UsdRefusal | None = None
    if not named:
        refusal = "usd_no_credit_for_month"
    elif credit is not None:
        if usd.pacing == "even_daily":
            allowance = (credit - before) / days_left
        if month_spend + worst_case > credit:
            refusal = "usd_hard_cap"
        elif allowance is not None and today_spend + worst_case > allowance:
            refusal = "usd_daily_pacing"
    return UsdStatus(
        month,
        credit,
        month_spend,
        before,
        today_spend,
        days_left,
        allowance,
        worst_case,
        refusal,
        unpriced_history_rows,
        unlimited,
    )
