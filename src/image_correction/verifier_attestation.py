"""The verifier providers the application can run, and who may attest (R3-VLM-NEUTRAL R0, R1).

R0 turned the old deny-list (``provider_id != "claude-api"``) into a closed table: a verifier
attests only when it is named, and every other value, spelling, type or ``None`` attests nothing.

R1 (decision 457) splits the table in two, because two different facts live here:

* what the *application* can run and how to label it (``VERIFIER_PROVIDER_RULES``: cloud or not,
  the evidence source of its calls). This is a vocabulary of *known* providers and stays in source;
  a provider without a row here has no verifier adapter in this build and runs nothing.
* whether a known provider *may attest* is a validated profile value
  (``verification.attesting_providers``). The admin decides (decision 456 Q2 = A: a wrong model is
  the admin's wrong choice); a provider the profile does not list attests nothing, and a provider
  the table does not know can never attest whatever a profile lists. Listing a provider lifts the
  block only on its non-COUNT rows: a COUNT row still attests only through a bound qualification
  report (60 images, at most one false attestation; decisions 309, 316).

The committed profiles list ``local`` only, so the labelled primary Claude verifier of the
412/429/439 arm keeps today's decision-309(3) behaviour: its report never attests a COUNT row.
A listed cloud provider (``claude``, ``gemini``) attests an ordinary edit under the profile's
``independence_scope`` (decisions 526, 528) and a COUNT row only through a bound qualification
report of that same provider; a provider with none attests no COUNT row.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    is_provider_id,
    may_attest,
    stored_provider_id,
)

VerifierEvidenceSource = Literal["local_live", "claude_live", "gemini_live", "openai_live"]


@dataclass(frozen=True, slots=True)
class VerifierProviderRule:
    """What the application knows of one verifier provider id (not whether it may attest)."""

    cloud: bool
    evidence_source: VerifierEvidenceSource


class UnknownVerifierProviderError(ValueError):
    """A verifier provider id the application has no verifier adapter for."""


class UnlistedVerifierProviderError(ValueError):
    """A known verifier provider the profile's ``attesting_providers`` does not list."""


# Protocol-bound: the providers of this build that can run a visual verifier. ``gemini`` verifies
# an edit (decision 526, stage ``edit_verifier``) or a generated candidate (decision 1214, stage
# ``generation_verifier``) inside its own ``gemini_vlm`` window; route-A concept selection
# (decisions 454, 456, 475) is a different surface of the same provider and never attests.
# ``openai`` serves only the roles registered in ``openai_vlm_settings`` (decision 1151). A
# provider without a row verifies nothing and attests nothing.
VERIFIER_PROVIDER_RULES: Final[Mapping[str, VerifierProviderRule]] = MappingProxyType(
    {
        PROVIDER_LOCAL: VerifierProviderRule(cloud=False, evidence_source="local_live"),
        PROVIDER_CLAUDE: VerifierProviderRule(cloud=True, evidence_source="claude_live"),
        PROVIDER_GEMINI: VerifierProviderRule(cloud=True, evidence_source="gemini_live"),
        PROVIDER_OPENAI: VerifierProviderRule(cloud=True, evidence_source="openai_live"),
    }
)


def verifier_provider_rule(provider_id: object) -> VerifierProviderRule | None:
    """The rule of a known verifier provider (current id or a stored retired spelling), else
    ``None``. Exact ``str`` match only: no case folding, trimming or subclass."""

    current = stored_provider_id(provider_id)
    return None if current is None else VERIFIER_PROVIDER_RULES.get(current)


def configured_verifier_rule(provider_id: object) -> VerifierProviderRule | None:
    """The rule of a *profile's* verifier provider: a current id only.

    Dispatch (which verifier to compose or run) reads the profile, never a stored record, so a
    retired spelling that drifted into settings composes nothing instead of resolving.
    """

    if type(provider_id) is not str or not is_provider_id(provider_id):
        return None
    return VERIFIER_PROVIDER_RULES.get(provider_id)


def require_verifier_provider(provider_id: object) -> VerifierProviderRule:
    """The rule of a known verifier provider; an unknown one is refused by name."""

    rule = verifier_provider_rule(provider_id)
    if rule is None:
        raise UnknownVerifierProviderError("verification provider is not allowlisted")
    return rule


def verifier_may_attest(provider_id: object, attesting_providers: object) -> bool:
    """Whether a verifier of this provider may attest under the profile's ``attesting_providers``.

    Both conditions are required: the provider has a verifier rule (it is known to this build) and
    the profile lists it. Unknown, unlisted or malformed input means no.
    """

    return verifier_provider_rule(provider_id) is not None and may_attest(
        provider_id, attesting_providers
    )


def require_listed_verifier(provider_id: object, attesting_providers: object) -> None:
    """Refuse a known profile verifier that ``verifier_may_attest`` rejects (decisions 457, 537).

    The load-time form of the check for a verifier that only ever verifies edits (``gemini``): no
    run spends calls whose verdict could never be trusted. An id with no rule is left to the older
    allowlist refusals.
    """

    if configured_verifier_rule(provider_id) is not None and not verifier_may_attest(
        provider_id, attesting_providers
    ):
        raise UnlistedVerifierProviderError(
            f"verification.provider_id {provider_id} must be listed in "
            "verification.attesting_providers"
        )


# Protocol-bound closed reason a pipeline verifier records when the profile does not list its
# provider (decision 537): the edit stays unverified, nothing is sent, no other verifier answers.
VERIFIER_NOT_LISTED_REASON: Final = "verifier_not_listed"


__all__ = [
    "VERIFIER_NOT_LISTED_REASON",
    "VERIFIER_PROVIDER_RULES",
    "UnknownVerifierProviderError",
    "UnlistedVerifierProviderError",
    "VerifierEvidenceSource",
    "VerifierProviderRule",
    "configured_verifier_rule",
    "require_listed_verifier",
    "require_verifier_provider",
    "verifier_may_attest",
    "verifier_provider_rule",
]
