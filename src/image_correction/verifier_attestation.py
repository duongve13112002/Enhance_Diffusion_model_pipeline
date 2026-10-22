"""R3-VLM-NEUTRAL R0: which verifier provider may attest, as a closed allowlist.

Attestation used to be a deny-list (``provider_id != "claude-api"``): any value other than the
one named provider attested. That is safe only while the provider field has two values. This
table inverts it: a provider attests only when it is named here with ``may_attest``, and every
other value, spelling, type or ``None`` has no rule and attests nothing (fail closed).

The table is the decision-309(3) state, not a deployment choice: the labelled primary Claude
verifier never attests a COUNT row by itself, while the local ``qwen`` verifier follows the
bound count-route qualification (R-256, R-073). Which *known* provider may attest is expected to
become a validated profile value with the provider registry (decision 456, R1); an *unknown*
provider stays unable to attest whatever a profile says.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

VerifierEvidenceSource = Literal["qwen_live", "claude_live"]


@dataclass(frozen=True, slots=True)
class VerifierProviderRule:
    """What the application may trust of one verifier provider id."""

    may_attest: bool
    cloud: bool
    evidence_source: VerifierEvidenceSource


class UnknownVerifierProviderError(ValueError):
    """A verifier provider id the allowlist does not name."""


# Safety-bound (decision 309(3)): the ids are the ones ``VerificationSettings.provider_id`` and
# ``VisualVerifierSettings.verifier_provider_id`` allow today; ``claude-api`` equals
# ``claude_settings.CLAUDE_PROVIDER_ID`` (a test pins the equality; no import here keeps this
# module free of the Claude stack).
VERIFIER_PROVIDER_RULES: Final[Mapping[str, VerifierProviderRule]] = MappingProxyType(
    {
        "qwen": VerifierProviderRule(may_attest=True, cloud=False, evidence_source="qwen_live"),
        "claude-api": VerifierProviderRule(
            may_attest=False, cloud=True, evidence_source="claude_live"
        ),
    }
)


def verifier_provider_rule(provider_id: object) -> VerifierProviderRule | None:
    """The rule of an exactly matching ``str`` id, else ``None`` (no normalisation, no subclass)."""

    if type(provider_id) is not str:
        return None
    return VERIFIER_PROVIDER_RULES.get(provider_id)


def require_verifier_provider(provider_id: object) -> VerifierProviderRule:
    """The rule of a known provider; an unknown one is refused by name."""

    rule = verifier_provider_rule(provider_id)
    if rule is None:
        raise UnknownVerifierProviderError("verification provider is not allowlisted")
    return rule


def verifier_may_attest(provider_id: object) -> bool:
    """Whether a verifier of this provider may attest; unknown means no."""

    rule = verifier_provider_rule(provider_id)
    return rule is not None and rule.may_attest


__all__ = [
    "VERIFIER_PROVIDER_RULES",
    "UnknownVerifierProviderError",
    "VerifierEvidenceSource",
    "VerifierProviderRule",
    "require_verifier_provider",
    "verifier_may_attest",
    "verifier_provider_rule",
]
