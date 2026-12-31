"""R3-VLM-NEUTRAL R1: the provider vocabulary of every VLM stage (decisions 454, 456, 457).

Four provider families, chosen by configuration: ``local`` (OpenAI-compatible deployments),
``claude``, ``gemini`` and ``openai``. A model is a
*name* in configuration (``model_id``), never part of a provider id.

The ids replace the earlier spellings (``qwen``, ``claude-api``, ``vlm-role``,
``qwen-requirement-planner``, ``gemini_flash_lite``). Two different questions follow, and this
module answers them separately so a retired spelling can never slip into a new profile:

* a **profile** (configuration a deployment writes now) accepts only the new ids; a retired
  spelling is refused with the stable code ``vlm_provider_legacy_id`` and is never mapped;
* a **stored record** (a job, an evidence file or a ledger written before the rename) may still
  carry a retired spelling; ``stored_provider_id`` reads it through one alias table and the record
  itself is never rewritten, so its digest stays what it was.

The only legacy spelling a profile may still carry is the one inside a pinned run window
(``PINNED_LEGACY_WINDOWS``): the 412, 429 and 439 overlays are byte-frozen evidence files, so the
loader resolves their ``claude-api`` through ``resolve_pinned_window_ids`` and nothing else.

This module imports only the standard library, so the Claude stack and the settings can use it
without a cycle.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final, Literal

PROVIDER_LOCAL: Final = "local"
PROVIDER_CLAUDE: Final = "claude"
PROVIDER_GEMINI: Final = "gemini"
PROVIDER_OPENAI: Final = "openai"
DESCRIBE_ROLE: Final[Literal["store_description"]] = "store_description"
# Protocol-bound closed vocabulary (the registry keys); exact match, no normalisation.
PROVIDER_IDS: Final = (PROVIDER_LOCAL, PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI)
# Artifact-bound stored label of a call made inside a primary VLM window, whatever the provider
# (decisions 412, 526): ledger rows, receipts and run evidence already carry it byte for byte.
PRIMARY_VLM_ROUTE_TRIGGER: Final = "primary_vlm_route"

# Protocol-bound read-side alias table: a retired spelling in a *stored* record means the id on the
# right. ``openai-compatible`` was the registry family name of the plan and never shipped.
LEGACY_PROVIDER_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "qwen": PROVIDER_LOCAL,
        "vlm-role": PROVIDER_LOCAL,
        "qwen-requirement-planner": PROVIDER_LOCAL,
        "claude-api": PROVIDER_CLAUDE,
        "gemini_flash_lite": PROVIDER_GEMINI,
    }
)

# Artifact-bound: the authorizing decisions of the byte-frozen run overlays (412, 429, 439) and of
# the 451 measurement overlay, which stacks on the frozen route-A and verifier overlays unchanged.
# Those overlays still spell ``claude-api``; only ``resolve_pinned_window_ids`` resolves it.
PINNED_LEGACY_WINDOWS: Final = frozenset({"412", "429", "439", "451"})
PINNED_LEGACY_PROVIDER_ID: Final = "claude-api"

# Protocol-bound refusal codes (the text before the colon of a configuration error).
LEGACY_ID_CODE: Final = "vlm_provider_legacy_id"
UNKNOWN_ID_CODE: Final = "vlm_provider_unknown"
UNKNOWN_ATTESTER_CODE: Final = "vlm_attester_unknown"


class ProviderIdError(ValueError):
    """A provider id the vocabulary refuses; ``code`` is the stable part of the message."""

    code = UNKNOWN_ID_CODE


class LegacyProviderIdError(ProviderIdError):
    """A retired provider spelling in a new profile (never mapped, always named)."""

    code = LEGACY_ID_CODE


def is_provider_id(value: object) -> bool:
    """Whether ``value`` is an exact current id (excluding ``str`` subclasses)."""

    return type(value) is str and value in PROVIDER_IDS


def profile_provider_id(value: object, *, field: str) -> str:
    """The current id of a *profile* value; a retired spelling or anything else is refused."""

    if is_provider_id(value):
        return str(value)
    if type(value) is str and value in LEGACY_PROVIDER_ALIASES:
        raise LegacyProviderIdError(
            f"{LEGACY_ID_CODE}: {field} uses the retired provider id {value!r}; "
            f"write {LEGACY_PROVIDER_ALIASES[value]!r}"
        )
    raise ProviderIdError(f"{UNKNOWN_ID_CODE}: {field} must be one of {PROVIDER_IDS}")


def stored_provider_id(value: object) -> str | None:
    """The current id of a *stored* provider spelling (new or retired), else ``None``."""

    if type(value) is not str:
        return None
    if value in PROVIDER_IDS:
        return value
    return LEGACY_PROVIDER_ALIASES.get(value)


def same_provider(left: object, right: object) -> bool:
    """Whether two stored spellings name the same known provider (an unknown one never equals)."""

    first = stored_provider_id(left)
    return first is not None and first == stored_provider_id(right)


def same_stored_identity(left: object, right: object) -> bool:
    """Identity equality of two stored ids that may be free-form: equal, or the same known provider.

    Unlike ``same_provider`` an equal unknown id matches itself (planner evidence also carries
    free-form diagnostic ids); a retired spelling matches its current id and nothing else.
    """

    return (type(left) is str and left == right) or same_provider(left, right)


def role_provider_id(value: object, *, field: str) -> str:
    """Read a provider for roles without an OpenAI adapter."""
    provider = profile_provider_id(value, field=field)
    if provider == PROVIDER_OPENAI:
        raise ProviderIdError(f"OpenAI has no adapter for {field}")
    return provider


def attesting_provider_ids(value: object, *, field: str) -> tuple[str, ...]:
    """The validated ``attesting_providers`` profile list: current ids only, each once.

    Fail closed: an unknown or retired id, a repeated id and a non-list are refused, so the list
    can only ever name a provider of the vocabulary and nothing unknown can attest by being listed.
    """

    if type(value) is not tuple and type(value) is not list:
        raise ProviderIdError(f"{UNKNOWN_ATTESTER_CODE}: {field} must be a list of provider ids")
    names = tuple(profile_provider_id(item, field=field) for item in value)
    if len(set(names)) != len(names):
        raise ProviderIdError(f"{UNKNOWN_ATTESTER_CODE}: {field} lists a provider twice")
    return names


def may_attest(provider_id: object, attesting_providers: object) -> bool:
    """Whether a provider the profile lists may attest; unknown, unlisted or malformed is no.

    ``provider_id`` may be a stored (retired) spelling; ``attesting_providers`` is the validated
    profile list. Listing a provider only lifts the block on its *non-COUNT* rows: a COUNT row
    still attests only through a bound qualification report (decisions 309, 316, 456).
    """

    current = stored_provider_id(provider_id)
    if current is None or type(attesting_providers) not in (tuple, list, frozenset):
        return False
    return any(
        is_provider_id(item) and item == current
        for item in attesting_providers  # type: ignore[attr-defined]
    )


def resolve_pinned_window_ids(raw: Mapping[str, object]) -> dict[str, object]:
    """Resolve the retired ``claude-api`` of a pinned run overlay stack; refuse it anywhere else.

    ``raw`` is a whole profile mapping before validation. The retired spelling is accepted only on
    the two fields the byte-frozen 412/429/439 overlays write (``verification.provider_id`` and
    ``generation_pipeline.retrieval.concept_selection.provider_id``) and only when the profile's
    own arm window (``claude.escalation.primary_vlm_arm.authorizing_decision``) is one of the
    pinned decisions. Every other retired spelling stays in the profile and is refused by the
    field validators with ``vlm_provider_legacy_id``.
    """

    arm = _walk(raw, ("claude", "escalation", "primary_vlm_arm", "authorizing_decision"))
    pinned = type(arm) is str and arm in PINNED_LEGACY_WINDOWS
    if not pinned:
        return dict(raw)
    result = dict(raw)
    for path in (
        ("verification", "provider_id"),
        ("generation_pipeline", "retrieval", "concept_selection", "provider_id"),
    ):
        if _walk(raw, path) == PINNED_LEGACY_PROVIDER_ID:
            _assign(result, path, PROVIDER_CLAUDE)
    return result


def _walk(node: object, path: tuple[str, ...]) -> object:
    for key in path:
        if not isinstance(node, Mapping) or key not in node:
            return None
        node = node[key]
    return node


def _assign(root: dict[str, object], path: tuple[str, ...], value: object) -> None:
    node = root
    for key in path[:-1]:
        child = node[key]
        assert isinstance(child, Mapping)
        copied = dict(child)
        node[key] = copied
        node = copied
    node[path[-1]] = value


__all__ = [
    "LEGACY_ID_CODE",
    "LEGACY_PROVIDER_ALIASES",
    "PINNED_LEGACY_PROVIDER_ID",
    "PINNED_LEGACY_WINDOWS",
    "PROVIDER_CLAUDE",
    "PROVIDER_GEMINI",
    "PROVIDER_IDS",
    "PROVIDER_LOCAL",
    "PROVIDER_OPENAI",
    "UNKNOWN_ATTESTER_CODE",
    "UNKNOWN_ID_CODE",
    "LegacyProviderIdError",
    "ProviderIdError",
    "attesting_provider_ids",
    "is_provider_id",
    "may_attest",
    "profile_provider_id",
    "resolve_pinned_window_ids",
    "role_provider_id",
    "same_provider",
    "stored_provider_id",
]
