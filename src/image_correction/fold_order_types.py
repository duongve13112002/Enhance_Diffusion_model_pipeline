"""Verdict types of the fold order check (T-FOLD-RISKS, decision 562).

The edit-fragment fold (``requirement_ledger.fold_edit_fragments``) drops a verb-only event the
planner flagged as the edit order. A planner can flag a depicted action by mistake, so a second,
independent model reading (``fold_order_check``) may confirm each flagged event. These plain
types carry that reading into the fold; they hold spans and fixed labels, never prompt text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

OrderRole = Literal["order", "depiction", "unsure"]
# Protocol-bound: the closed role vocabulary of the checker reply.
ORDER_ROLES: Final[tuple[OrderRole, ...]] = ("order", "depiction", "unsure")

Span = tuple[int, int]


@dataclass(frozen=True, slots=True)
class OrderVerdict:
    """The checker's reading of one flagged event: its role and the entities it takes away."""

    role: OrderRole
    # Source spans of the model-declared entity items the order removes or replaces.
    taken: tuple[Span, ...]


@dataclass(frozen=True, slots=True)
class OrderCheckVerdicts:
    """The verdicts of one checker reply, keyed by the checked event's source span.

    An empty mapping is a check that ran and confirmed nothing (or failed); the fold then keeps
    every event. ``response_sha256`` binds a fold to the reply that confirmed it.
    """

    verdicts: Mapping[Span, OrderVerdict]
    response_sha256: str | None
