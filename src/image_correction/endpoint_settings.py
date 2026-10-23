"""Shared ``endpoints`` and ``dispatch`` profile blocks of a client section (decisions 371, 413).

A client section names the endpoints it may reach (``endpoints``: one entry per replica of one
service; a load-balanced URL is a one-entry list) and how it chooses and retries between them
(``dispatch``). Credentials, CA bundle and remote approval stay section-level and apply to every
entry (PM answer Q4). ``base_url`` survives only as an input alias for a single URL and is
refused beside ``endpoints``.

The retry class of a route is fixed in code per section (safety-bound): a profile can only mark
a ``pure_compute`` section ``idempotent``. Like ``resource_settings`` this module imports nothing
from ``config``, so the settings module can embed it.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from .client_dispatch import EndpointPool, IdentityOf, ReadingsMode
from .service_demand import DemandService
from .service_dispatch import DispatchPolicy, RetryClass

# The migration alias for a single URL (refused beside ``endpoints``).
BASE_URL_ALIAS = "base_url"
# Protocol-bound parser bound of one endpoint URL, as the section keys it replaces.
MAX_ENDPOINT_URL_CHARS = 2_048


class _EndpointModel(BaseModel):
    # Same strictness as ``config.FrozenConfigModel``, restated because ``config`` embeds this.
    model_config = ConfigDict(
        extra="forbid", frozen=True, str_strip_whitespace=True, allow_inf_nan=False
    )


class EndpointEntry(_EndpointModel):
    """One replica of the service; the section's validators check the URL itself."""

    url: str = Field(min_length=1, max_length=MAX_ENDPOINT_URL_CHARS)


class DispatchSettings(_EndpointModel):
    """How a client chooses among its endpoints and bounds its attempts (all values required).

    ``capacity_poll_seconds`` is the interval at which a ``/ready`` reading is renewed (and the
    timeout of that probe); ``capacity_ttl_seconds`` is how long a reading stays usable;
    ``cooldown_seconds`` is the wait after a refusal without ``Retry-After`` or a connect failure;
    ``max_endpoint_attempts`` is the total number of attempts of one call across all endpoints.
    No value has a source ceiling (decision 315).
    """

    policy: DispatchPolicy
    readings: ReadingsMode
    idempotent: StrictBool
    capacity_poll_seconds: StrictFloat = Field(gt=0.0)
    capacity_ttl_seconds: StrictFloat = Field(gt=0.0)
    cooldown_seconds: StrictFloat = Field(gt=0.0)
    max_endpoint_attempts: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_timing(self) -> DispatchSettings:
        values = (self.capacity_poll_seconds, self.capacity_ttl_seconds, self.cooldown_seconds)
        if any(not math.isfinite(value) for value in values):
            raise ValueError("dispatch seconds must be finite")
        if self.capacity_poll_seconds > self.capacity_ttl_seconds:
            raise ValueError("dispatch.capacity_poll_seconds cannot exceed capacity_ttl_seconds")
        return self


def endpoint_alias_input(value: object, *, label: str) -> object:
    """Map the ``base_url`` alias to ``endpoints``; refuse both at once (a ``before`` validator).

    ``base_url: null`` means "no endpoint" (a hosted route) and becomes an empty list.
    """
    if not isinstance(value, Mapping) or BASE_URL_ALIAS not in value:
        return value
    if "endpoints" in value:
        raise ValueError(f"{label}: base_url is a migration alias; set endpoints only")
    data = dict(value)
    url = data.pop(BASE_URL_ALIAS)
    data["endpoints"] = [] if url is None else [{"url": url}]
    return data


def set_section_url(section: dict[str, Any], url: str) -> None:
    """Point a profile document's client section at one URL, in the shape it already uses.

    Tools that derive a profile (cluster smoke, remote session) write a document dict, not a
    model: a section that carries ``endpoints`` gets a one-entry list (its ``dispatch`` block is
    kept), every other section keeps ``base_url``.
    """
    if "endpoints" in section:
        section["endpoints"] = [{"url": url}]
        section.pop(BASE_URL_ALIAS, None)
    else:
        section[BASE_URL_ALIAS] = url


def build_pool(
    endpoints: Sequence[EndpointEntry],
    dispatch: DispatchSettings,
    *,
    retry_class: RetryClass,
    identity_of: IdentityOf | None = None,
    clock: Callable[[], float] = time.monotonic,
    service: DemandService | None = None,
) -> EndpointPool:
    """The runtime pool of a client section; every value comes from the validated profile.

    ``service`` names the pool in the ``service_demand_waiting`` gauge (S6); ``None`` keeps it out.
    """
    return EndpointPool(
        endpoint_urls(endpoints),
        retry_class=retry_class,
        idempotent=dispatch.idempotent,
        policy=dispatch.policy,
        readings=dispatch.readings,
        capacity_poll_seconds=dispatch.capacity_poll_seconds,
        capacity_ttl_seconds=dispatch.capacity_ttl_seconds,
        cooldown_seconds=dispatch.cooldown_seconds,
        max_endpoint_attempts=dispatch.max_endpoint_attempts,
        identity_of=identity_of,
        clock=clock,
        service=service,
    )


def refuse_endpoint_list(value: object, *, label: str) -> object:
    """Named refusal for a section whose URL is bound into evidence (PM answer Q1).

    The editor routes and the Images Generations client keep ``base_url``: their URL is part of
    hashed capability and listener evidence, so a second replica needs an evidence re-binding
    task first. Such a section also has no ``dispatch`` block; its client makes one attempt.
    """
    if isinstance(value, Mapping) and ("endpoints" in value or "dispatch" in value):
        raise ValueError(
            f"{label}: this section is bound to one URL by evidence and takes base_url only; "
            "an endpoints list or dispatch block needs an evidence re-binding task"
        )
    return value


def refuse_removed_max_attempts(value: object, *, label: str) -> object:
    """``max_attempts`` is gone: ``dispatch.max_endpoint_attempts`` is the single total."""
    if isinstance(value, Mapping) and "max_attempts" in value:
        raise ValueError(
            f"{label}: max_attempts was removed; state dispatch.max_endpoint_attempts instead"
        )
    return value


def endpoint_urls(endpoints: Sequence[EndpointEntry]) -> tuple[str, ...]:
    return tuple(entry.url for entry in endpoints)


def single_endpoint_url(endpoints: Sequence[EndpointEntry], *, label: str) -> str | None:
    """The one URL of a section that has at most one endpoint (the old ``base_url`` reading)."""
    if len(endpoints) > 1:
        raise ValueError(f"{label} has several endpoints; read endpoints, not base_url")
    return endpoints[0].url if endpoints else None


def check_dispatch_block(
    endpoints: Sequence[EndpointEntry],
    dispatch: DispatchSettings | None,
    *,
    label: str,
    retry_class: RetryClass,
    max_endpoints: int | None,
    transport_retries: int | None,
    canonical: Any,
) -> None:
    """Cross rules of ``endpoints`` and ``dispatch``; ``canonical(url)`` is the identity key.

    ``max_endpoints`` is 1 for a section whose URL is bound into evidence or a listener
    (PM answer Q1) and ``None`` where several replicas are allowed.
    """
    if not endpoints:
        if dispatch is not None:
            raise ValueError(f"{label}: dispatch needs endpoints")
        return
    if dispatch is None:
        raise ValueError(f"{label}: endpoints need a dispatch block")
    keys = [canonical(entry.url) for entry in endpoints]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{label}: endpoints must name different servers")
    if max_endpoints is not None and len(endpoints) > max_endpoints:
        raise ValueError(
            f"{label}: this section accepts {max_endpoints} endpoint because its URL is bound "
            "into evidence or a listener; multi-endpoint needs an evidence re-binding task"
        )
    if len(endpoints) > 1:
        if dispatch.readings != "service_signals":
            raise ValueError(f"{label}: several endpoints need dispatch.readings service_signals")
        if transport_retries:
            raise ValueError(
                f"{label}: several endpoints need transport_retries 0 (dispatch owns the retries)"
            )
    if dispatch.idempotent and retry_class != "pure_compute":
        raise ValueError(f"{label}: only a pure_compute call can be marked idempotent")
