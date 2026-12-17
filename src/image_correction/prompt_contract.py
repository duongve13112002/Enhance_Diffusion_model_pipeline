"""One model-neutral prompt contract for every tokenizer-bound editor (R-259, decision 994).

A listener, an Images Edit route and the capability evidence each carry the same
``PromptContract`` block: the configured ``max_prompt_tokens`` (a per-model profile value)
plus the pinned tokenizer and template identity. A model family is a *registry row*
(:class:`PromptFamily`), registered by the module that owns its approved artifact
(``flux_prompt_contract``, ``qwen_prompt_contract``); adding a tokenizer-based model is a
profile entry plus one such module, never a new configuration key, schema class, refusal code
or ``if family`` branch. The prompt projections an editor may send are a second registry
(:class:`ProjectionSpec`): ``projection_id -> (family, reference rule)``.

The refusal codes are one family too. The older per-family spellings (``flux_prompt_*``,
``qwen_prompt_budget_unsupported``) may still sit in stored jobs and evidence; they are read
through ``stored_prompt_budget_code`` and are never rewritten (the ``vlm_provider_ids``
pattern). This module imports only pydantic and the standard library.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    SerializerFunctionWrapHandler,
    StrictInt,
    model_serializer,
    model_validator,
)

# Protocol-bound refusal codes of a prompt that does not fit a route's budget.
PROMPT_BUDGET_UNSUPPORTED: Final = "prompt_budget_unsupported"
PROMPT_CHARACTERS_EXCEEDED: Final = "prompt_characters_exceeded"
PROMPT_TOKENS_EXCEEDED: Final = "prompt_tokens_exceeded"
PROMPT_COMPILE_FAILED: Final = "prompt_compile_failed"
PROMPT_BUDGET_CODES: Final = (
    PROMPT_BUDGET_UNSUPPORTED,
    PROMPT_CHARACTERS_EXCEEDED,
    PROMPT_TOKENS_EXCEEDED,
    PROMPT_COMPILE_FAILED,
)
# Protocol-bound read-side alias table: a per-family spelling in a *stored* record means the
# code on the right. New records always carry the generic code and name the family in evidence.
LEGACY_PROMPT_BUDGET_CODE_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "flux_prompt_budget_unsupported": PROMPT_BUDGET_UNSUPPORTED,
        "qwen_prompt_budget_unsupported": PROMPT_BUDGET_UNSUPPORTED,
        "flux_prompt_characters_exceeded": PROMPT_CHARACTERS_EXCEEDED,
        "flux_prompt_tokens_exceeded": PROMPT_TOKENS_EXCEEDED,
        "flux_prompt_compile_failed": PROMPT_COMPILE_FAILED,
    }
)

# Protocol-bound retired spelling of the listener projection list; the retired contract keys are
# each family's ``legacy_contract_key``.
LEGACY_PROJECTIONS_KEY: Final = "flux_prompt_projections"

ConditionSizePolicy = Literal["runtime_default", "match_output", "match_condition"]
ReferenceRule = Literal["required", "forbidden", "optional"]


def stored_prompt_budget_code(value: object) -> str | None:
    """The current code of a *stored* budget refusal spelling (new or retired), else ``None``."""

    if type(value) is not str:
        return None
    if value in PROMPT_BUDGET_CODES:
        return value
    return LEGACY_PROMPT_BUDGET_CODE_ALIASES.get(value)


def legacy_contract_keys() -> Mapping[str, str]:
    """Every retired key and the generic key that replaces it."""

    _ensure_loaded()
    keys = {family.legacy_contract_key: "prompt_contract" for family in _FAMILIES.values()}
    keys[LEGACY_PROJECTIONS_KEY] = "prompt_projections"
    return keys


def refuse_legacy_contract_keys(value: object, *, label: str) -> None:
    """Refuse a profile mapping that still spells a retired per-family key (never mapped)."""

    if isinstance(value, Mapping):
        for old, new in legacy_contract_keys().items():
            if old in value:
                raise ValueError(f"prompt_contract_legacy_key: {label} key {old!r}; write {new!r}")


class TokenizerPin(BaseModel):
    """The approved tokenizer artifact a prompt is counted with."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    repository: str
    revision: str
    manifest_sha256: str
    files: dict[str, str]


@dataclass(frozen=True, slots=True)
class ProjectionSpec:
    """A prompt projection id with the family that owns it and its reference rule."""

    projection_id: str
    model_family: str | None
    references: ReferenceRule
    # False for a projection only a listener may advertise (old evidence binds it; no route
    # can select it any more).
    route_selectable: bool = True


@dataclass(frozen=True, slots=True)
class EvidenceRevisionRule:
    """What one Images Edit capability-evidence revision claims for a family.

    ``projection`` is the one prompt projection the revision requires (``None``: any registered
    projection); ``tag_style`` says the revision records the reference tag style.
    """

    projection: str | None = None
    tag_style: bool = False


@dataclass(frozen=True, slots=True)
class PromptFamily:
    """One model family's approved prompt artifact and contract rules (an adapter row).

    ``check_contract`` refuses a contract outside the family's limits; ``check_runtime`` (when
    present) refuses a runtime identity the family's algorithm was not inspected for;
    ``check_listener`` cross-checks the contract with the listener's own backend block.
    """

    model_family: str
    listener_backends: frozenset[str]
    model_variants: frozenset[str]
    tokenizer: TokenizerPin
    template_revisions: frozenset[str]
    check_contract: Callable[[PromptContract], None]
    # The retired per-family key a stored record may still carry, and how to read its value.
    legacy_contract_key: str
    upgrade_legacy_contract: Callable[[Mapping[str, Any]], dict[str, Any]]
    check_runtime: Callable[[PromptContract, str, str, str, str], None] | None = None
    check_listener: Callable[[PromptContract, object], None] | None = None
    # The route must say how its prompt names input images, and the canvas geometry is pinned.
    reference_tags: bool = False
    source_size_multiple: int | None = None
    # Whether a route must carry the listener's own ``max_prompt_characters`` (the listener
    # sizes its condition geometry from it) instead of a stricter route-local cap.
    route_characters_match_listener: bool = False
    # Whether capabilities carrying this family's contract must name the listener backend
    # (an external FLUX endpoint advertises its own backend id and still carries one).
    contract_needs_listener_backend: bool = False
    # The evidence revisions a route of this family may carry and the one a new qualification
    # records (artifact-bound schema revision names).
    evidence_revisions: Mapping[str, EvidenceRevisionRule] = MappingProxyType({})
    # Recorded evidence of this family that predates the prompt contract and carries none
    # (readable history; a route never binds it, see ``current_evidence_revision``).
    contractless_evidence_revisions: frozenset[str] = frozenset()
    current_evidence_revision: str = ""


_FAMILIES: dict[str, PromptFamily] = {}
_PROJECTIONS: dict[str, ProjectionSpec] = {}
_loaded = False


def register_prompt_family(family: PromptFamily, projections: tuple[ProjectionSpec, ...]) -> None:
    """Register one family row and the projections it owns."""

    _FAMILIES[family.model_family] = family
    for spec in projections:
        if spec.model_family != family.model_family:
            raise ValueError("a registered projection belongs to its own family")
        _PROJECTIONS[spec.projection_id] = spec


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    # Each artifact module registers its family row on import; imported here, not at module
    # level, so this registry has no import cycle with them. A new family adds one line.
    from . import flux_prompt_contract, qwen_prompt_contract

    del flux_prompt_contract, qwen_prompt_contract


# Family-less projections (protocol-bound): the compiled V06 instruction and the short
# SDXL CLIP projection. Neither carries references.
_PROJECTIONS["edit_instruction_v06"] = ProjectionSpec("edit_instruction_v06", None, "forbidden")
_PROJECTIONS["sdxl_clip_v1"] = ProjectionSpec("sdxl_clip_v1", None, "forbidden")


def prompt_family(model_family: str) -> PromptFamily:
    """The registered family row, or a refusal naming the unknown id."""

    _ensure_loaded()
    family = _FAMILIES.get(model_family)
    if family is None:
        raise ValueError(f"prompt contract model_family {model_family!r} is not registered")
    return family


def registered_prompt_families() -> tuple[PromptFamily, ...]:
    _ensure_loaded()
    return tuple(_FAMILIES.values())


def family_for_backend(backend: object) -> PromptFamily | None:
    """The family a managed listener backend serves, ``None`` for a backend without a tokenizer."""

    _ensure_loaded()
    for family in _FAMILIES.values():
        if backend in family.listener_backends:
            return family
    return None


def family_for_variant(model_variant: object) -> PromptFamily | None:
    """The family an Images Edit model variant belongs to, ``None`` for one without a tokenizer."""

    _ensure_loaded()
    for family in _FAMILIES.values():
        if model_variant in family.model_variants:
            return family
    return None


def projection_spec(projection_id: str) -> ProjectionSpec:
    _ensure_loaded()
    spec = _PROJECTIONS.get(projection_id)
    if spec is None:
        raise ValueError(f"prompt projection {projection_id!r} is not registered")
    return spec


def registered_projection_ids() -> tuple[str, ...]:
    _ensure_loaded()
    return tuple(_PROJECTIONS)


def validate_route_prompt_binding(
    *,
    model_variant: str,
    model: str,
    provider_id: str,
    runtime_id: str,
    runtime_revision: str,
    source_size_multiple: int,
    max_reference_images: int,
    prompt_contract: PromptContract | None,
    prompt_projection: str,
    reference_tag_style: str | None,
) -> PromptFamily | None:
    """Refuse an Images Edit route whose prompt identity does not fit its model family.

    One rule set for every family, driven by the registry rows; returns the route's family
    (``None`` for a model without a tokenizer).
    """

    family = family_for_variant(model_variant)
    if (family is not None) != (prompt_contract is not None):
        raise ValueError("a tokenizer-bound Images Edit route requires its prompt contract")
    if family is not None and prompt_contract is not None:
        if prompt_contract.model_family != family.model_family:
            raise ValueError("the prompt contract belongs to another model family")
        if family.check_runtime is not None:
            family.check_runtime(prompt_contract, model, runtime_revision, runtime_id, provider_id)
        if (
            family.source_size_multiple is not None
            and source_size_multiple != family.source_size_multiple
        ):
            raise ValueError(
                f"{family.model_family} Images Edit source geometry requires multiple "
                f"{family.source_size_multiple}"
            )
    if (family is not None and family.reference_tags) != (reference_tag_style is not None):
        raise ValueError(
            "a reference tag style is required by, and only valid for, a family that "
            "indexes its references"
        )
    spec = projection_spec(prompt_projection)
    if not spec.route_selectable:
        raise ValueError("this prompt projection is valid only on a listener")
    if spec.model_family != (None if family is None else family.model_family):
        # A family route sends only its own projections; a model without a tokenizer sends only
        # the family-less ones.
        raise ValueError("Images Edit prompt projection does not fit the model family")
    has_references = max_reference_images >= 1
    if spec.references == "required" and not has_references:
        # Decision 54: the V06 text with FLUX references exceeds the 512-token encoder and a FLUX
        # runtime would truncate it; the compact reference text fits nothing else.
        raise ValueError("this prompt projection is valid only on a route that sends references")
    if spec.references == "forbidden" and has_references:
        # R3-A1: an editor that receives references must be told which input image is which;
        # only the position-indexed projections can say so.
        raise ValueError("a reference route requires a position-indexed prompt projection")
    return family


class PromptContract(BaseModel):
    """Explicit limit bound to the family's pinned tokenizer and template identity."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    model_family: str
    # The profile's per-model limit; a family adapter may refuse values outside its range.
    max_prompt_tokens: StrictInt
    tokenizer: TokenizerPin
    template_revision: str
    # Fixed scalar a family sizes condition images from (null when it sizes them otherwise).
    condition_resolution: StrictInt | None = None
    condition_size_policy: ConditionSizePolicy = "runtime_default"

    @model_serializer(mode="wrap")
    def compatibility_dump(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        payload: dict[str, object] = handler(self)
        if self.condition_size_policy == "runtime_default":
            payload.pop("condition_size_policy", None)
        if self.condition_resolution is None:
            payload.pop("condition_resolution", None)
        return payload

    @model_validator(mode="after")
    def validate_family_contract(self) -> Self:
        if type(self.max_prompt_tokens) is not int or self.max_prompt_tokens < 1:
            raise ValueError("prompt token limit must be a positive integer")
        family = prompt_family(self.model_family)
        if (
            self.tokenizer != family.tokenizer
            or self.template_revision not in family.template_revisions
        ):
            raise ValueError(
                f"{self.model_family} tokenizer or template differs from the approved artifact"
            )
        family.check_contract(self)
        return self


def upgrade_legacy_prompt_contract_keys(payload: object) -> object:
    """Read a *stored* record that spells the retired per-family keys as the generic ones.

    Only recorded evidence goes through this; a profile that still carries a retired key is
    refused by ``refuse_legacy_contract_keys``. The recorded bytes are never rewritten.
    """

    keys = legacy_contract_keys()
    if not isinstance(payload, Mapping) or not any(key in payload for key in keys):
        return payload
    upgraded = {key: value for key, value in payload.items() if key not in keys}
    for old, new in keys.items():
        value = payload.get(old)
        if value is None:
            continue
        if old != LEGACY_PROJECTIONS_KEY:
            owner = next(f for f in _FAMILIES.values() if f.legacy_contract_key == old)
            value = owner.upgrade_legacy_contract(value) if isinstance(value, Mapping) else value
        if upgraded.get(new) not in (None, (), []):
            raise ValueError("a stored record names both the legacy and the generic prompt key")
        upgraded[new] = value
    return upgraded
