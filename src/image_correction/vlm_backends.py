"""Decision 1011: named VLM/LLM backends and one backend per role (T2 of the 1011 plan).

A profile declares ``vlm_backends`` (named definitions) and ``vlm_role_backends`` (every role the
profile uses names exactly one backend). There is no default backend, no fallback key and no
chain: a role whose backend fails ends in that role's error, never in another model. Several roles
may name one backend; that is allowed and logged once per process (``warn_shared_backends``).

This layer compiles into the existing validated settings: ``compile_role_leaves`` fills the legacy
role leaves (``verification.provider_id`` and the like) from the bindings while they are absent, and
``validate_role_bindings`` refuses a binding that disagrees with a leaf the profile wrote itself, so
every existing validator keeps running on the same fields until T4-T6 retire them. T3 made the
planner a single backend (``requirement_planner.planner_provider_id`` is compiled from
``edit_planner``; the planner chain, its Gemini fallback and the Claude planner escalation are
gone), so a profile with a requirement planner declares both blocks together; a lone block or an
unbound used role is refused at load.

Attestation is unchanged: it stays keyed on the provider family through
``verification.attesting_providers`` (decisions 457, 537). A backend name is never an attester and
a backend never opens a budget; the family's ledger window and role grants decide.
"""

from __future__ import annotations

import copy
import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Final, Literal, Self

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from .claude_settings import CLAUDE_CALL_ROLES, CLAUDE_EDIT_PLANNING_ROLES
from .openai_vlm_settings import ROLE_CONTRACTS, load_codec, registered_role
from .verifier_attestation import verifier_may_attest
from .vlm_provider_ids import (
    DESCRIBE_ROLE,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    profile_provider_id,
)
from .vlm_selection import SelectionModel

# Protocol-bound stable refusal codes (the text before the colon of a configuration error).
CODE_UNKNOWN: Final = "vlm_backend_unknown"
CODE_ROLE_MISSING: Final = "vlm_role_backend_missing"
CODE_UNKNOWN_ROLE: Final = "vlm_role_backend_unknown_role"
CODE_CAPABILITY: Final = "vlm_backend_capability_missing"
CODE_OVERDECLARED: Final = "vlm_backend_capability_overdeclared"
CODE_FAMILY: Final = "vlm_backend_family_mismatch"
CODE_BUDGET: Final = "vlm_backend_budget_missing"
CODE_ATTEST: Final = "vlm_backend_attest_unlisted"
CODE_FALLBACK: Final = "vlm_backend_fallback_refused"
CODE_DUPLICATE: Final = "vlm_backend_duplicate_in_agreement"
CODE_TOPOLOGY: Final = "vlm_backend_local_topology"
CODE_BINDING: Final = "vlm_backend_binding_mismatch"
CODE_PAIRING: Final = "vlm_backend_blocks_must_pair"

# Protocol-bound role vocabulary (the keys of ``vlm_role_backends``); exact ASCII match.
ROLE_EDIT_PLANNER: Final = "edit_planner"
VLM_ROLES: Final[tuple[str, ...]] = (
    "edit_planner",
    "audit",
    "edit_verifier",
    "generation_verifier",
    "generation_count",
    "reference_verifier",
    "identity_judge",
    "count",
    "count_source",
    "merged_vlm",
    "prompt_enhancement",
    "concept_select",
    "edit_concept_select",
    "reference_judge",
    "reviewed_second_reader",
    "image_reader",
    "model_text_reader",
    "mark_inventory",
    "sam_concept",
    "model_memory",
    DESCRIBE_ROLE,
)
# Roles whose verdict may attest; the family must be listed in ``verification.attesting_providers``
# (decision 537). Every provider of the two verifier roles, only a cloud provider of the others
# (their legacy validators already refuse an unlisted cloud provider, so this stays as strict).
VERIFIER_ROLES: Final = frozenset({"edit_verifier", "generation_verifier"})
OTHER_ATTESTING_ROLES: Final = frozenset(
    {"reference_verifier", "identity_judge", "model_memory", "mark_inventory"}
)
# Roles that may name a list: model memory is a unanimity gate (decision 347), count an agreement
# of independent counters (decisions 316, 318). A duplicate inside the list is refused.
LIST_ROLES: Final = frozenset({"model_memory", "count"})
# Protocol-bound keys a role block must never accept (a retired fallback spelling): named in the
# refusal so a migrated profile learns why, never mapped.
RETIRED_ROLE_KEYS: Final = frozenset(
    {
        "default",
        "all",
        "fallback",
        "fallbacks",
        "chain",
        "escalation",
        "gemini_fallback",
        "planner_fallback",
        "planner_primary",
        "failure_rate_window",
        "per_request",
    }
)
StructuredOutput = Literal["json_schema", "json_object", "prompt_only"]
# Protocol-bound: the weakest structured-output level each role can run on. Every role accepts
# ``prompt_only`` today (the existing role configurations allow it; the single-backend planner
# adapters for local, Claude and Gemini all run on it), so a stricter need is a reviewed row
# here, never a profile choice.
ROLE_MIN_STRUCTURED: Final[dict[str, str]] = dict.fromkeys(VLM_ROLES, "prompt_only")
# Protocol-bound strictness order of the structured-output capability.
STRUCTURED_RANK: Final[Mapping[str, int]] = {"prompt_only": 0, "json_object": 1, "json_schema": 2}
BACKEND_NAME_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
BackendName = Annotated[StrictStr, Field(pattern=BACKEND_NAME_PATTERN)]
VLM_BACKENDS_LOGGER: Final = "image_correction.vlm_backends"
# Protocol-bound: the Gemini planner adapter sends at most the one SOURCE image per call
# (``gemini_flash_lite_planner`` reads a single ``require_prompt_source_image``).
GEMINI_PLANNER_MAX_IMAGES: Final = 1


class VlmBackendError(ValueError):
    """A backend or role-binding refusal; ``code`` is the stable part of the message."""

    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(f"{code}: {detail}")


class VlmBackendCapabilities(SelectionModel):
    """What the backend declares it can do: less than the adapter is fine, more is refused."""

    image_input: StrictBool
    structured_output: StructuredOutput
    # Images one call may carry; 0 exactly when the backend takes no image.
    max_images: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def images_agree(self) -> Self:
        if self.image_input != (self.max_images >= 1):
            raise ValueError("max_images must be at least 1 exactly when image_input is true")
        return self


# Protocol grammar for model IDs in named backends and durable reader identity declarations.
VLM_BACKEND_MODEL_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,255}$"


class VlmBackendDefinition(SelectionModel):
    """One named backend: a provider family, the exact model it serves and its connection."""

    provider: StrictStr
    model_id: StrictStr = Field(pattern=VLM_BACKEND_MODEL_ID_PATTERN)
    # The ``vision`` connection or a ``vlm.connections`` entry; required for ``local``, ``null``
    # for the cloud families (stated explicitly, never defaulted).
    connection: StrictStr | None
    capabilities: VlmBackendCapabilities

    @field_validator("provider", mode="before")
    @classmethod
    def current_provider(cls, value: object) -> str:
        return profile_provider_id(value, field="vlm_backends.provider")

    @model_validator(mode="after")
    def connection_matches_provider(self) -> Self:
        if (self.provider == PROVIDER_LOCAL) != (self.connection is not None):
            raise ValueError("connection is required for a local backend and null for a cloud one")
        return self

    @property
    def identity(self) -> tuple[str, str, str | None]:
        return (self.provider, self.model_id, self.connection)


class VlmRoleBackendsSettings(SelectionModel):
    """Every role names one backend (a list only for the unanimity and agreement roles)."""

    edit_planner: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    audit: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    edit_verifier: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    generation_verifier: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    generation_count: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reference_verifier: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    identity_judge: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    count: BackendName | tuple[BackendName, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    count_source: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    merged_vlm: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    prompt_enhancement: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    concept_select: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    edit_concept_select: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reference_judge: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reviewed_second_reader: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    image_reader: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    model_text_reader: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    mark_inventory: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    sam_concept: BackendName | None = Field(default=None, exclude_if=lambda value: value is None)
    model_memory: tuple[BackendName, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    store_description: BackendName | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def closed_role_block(cls, value: Any) -> Any:
        """Fail-closed allowlist: a retired fallback key, an unknown role or a list is refused."""

        if not isinstance(value, Mapping):
            return value
        for key, item in value.items():
            if key in RETIRED_ROLE_KEYS:
                raise VlmBackendError(
                    CODE_FALLBACK,
                    f"vlm_role_backends.{key} is a retired fallback or default key; every role "
                    "names exactly one backend and no role falls back to another",
                )
            if key not in VLM_ROLES:
                raise VlmBackendError(
                    CODE_UNKNOWN_ROLE, f"vlm_role_backends has no role {str(key)!r}"
                )
            if isinstance(item, (list, tuple)) and key not in LIST_ROLES:
                raise VlmBackendError(
                    CODE_FALLBACK,
                    f"vlm_role_backends.{key} names a list of backends; a list is a chain and "
                    "only model_memory and count (agreement) take one",
                )
            if isinstance(item, Mapping):
                raise VlmBackendError(
                    CODE_FALLBACK, f"vlm_role_backends.{key} must name one backend, not a mapping"
                )
        return value


def role_bound(bindings: VlmRoleBackendsSettings, role: str) -> tuple[str, ...] | None:
    """The backend names a role binds (``None``: unbound), read key by key."""

    value = {
        "edit_planner": bindings.edit_planner,
        "audit": bindings.audit,
        "edit_verifier": bindings.edit_verifier,
        "generation_verifier": bindings.generation_verifier,
        "generation_count": bindings.generation_count,
        "reference_verifier": bindings.reference_verifier,
        "identity_judge": bindings.identity_judge,
        "count": bindings.count,
        "count_source": bindings.count_source,
        "merged_vlm": bindings.merged_vlm,
        "prompt_enhancement": bindings.prompt_enhancement,
        "concept_select": bindings.concept_select,
        "edit_concept_select": bindings.edit_concept_select,
        "reference_judge": bindings.reference_judge,
        "reviewed_second_reader": bindings.reviewed_second_reader,
        "image_reader": bindings.image_reader,
        "model_text_reader": bindings.model_text_reader,
        "mark_inventory": bindings.mark_inventory,
        "sam_concept": bindings.sam_concept,
        "model_memory": bindings.model_memory,
        DESCRIBE_ROLE: bindings.store_description,
    }[role]
    if value is None:
        return None
    return (value,) if isinstance(value, str) else tuple(value)


def bound_backend(
    settings: Any, role: str, *, member_index: int | None = None
) -> VlmBackendDefinition | None:
    """Read the selected backend of a role or of one ordered agreement member."""

    bindings = getattr(settings, "vlm_role_backends", None)
    backends = getattr(settings, "vlm_backends", None)
    if bindings is None or backends is None:
        return None
    names = role_bound(bindings, role)
    if names is None:
        return None
    if member_index is None:
        return backends.get(names[0]) if len(names) == 1 else None
    return backends.get(names[member_index]) if 0 <= member_index < len(names) else None


def backend_image_refusal(backend: VlmBackendDefinition | None, image_count: int) -> str | None:
    """Check the final roster, including anchors, before charging or leasing a role.

    A standalone callable may have no registry. RuntimeSettings requires a binding for
    every active role. A text-only backend has a validated capacity of zero.
    """
    if backend is not None and image_count > backend.capabilities.max_images:
        return CODE_CAPABILITY
    return None


def planner_writer_role(settings: Any) -> str:
    """The actual intent-ledger author in the standalone or merged path."""
    merged = getattr(settings, "merged_vlm", None)
    return "merged_vlm" if merged is not None and merged.mode == "on" else "edit_planner"


def count_candidate_verifier_role(settings: Any) -> Literal["edit_verifier", "generation_verifier"]:
    """The local verdict route that qualifies candidate VLM counts for this profile."""
    pipeline = settings.generation_pipeline
    if (
        settings.correction is None
        and pipeline is not None
        and pipeline.enabled
        and settings.generation_verification.provider_id == PROVIDER_LOCAL
    ):
        return "generation_verifier"
    return "edit_verifier"


def local_backend_override(
    settings: Any, role: str, stage: str, *, member_index: int | None = None
) -> str | None:
    """A local binding with a different transport from the legacy prompt stage."""
    backend = bound_backend(settings, role, member_index=member_index)
    if backend is None or backend.provider != PROVIDER_LOCAL:
        return None
    if (backend.connection, backend.model_id) == (
        _stage_connection(settings, stage),
        _stage_model(settings, stage),
    ):
        return None
    return role


@dataclass(frozen=True)
class LegacyMember:
    """What the existing role fields say one call of a role uses (``model`` None: not stated)."""

    provider: str
    model: str | None = None
    # Connection the existing runtime actually leases for a local call.
    connection: str | None = None
    # A candidate count inside the verdict call uses the verdict's grant.
    via_verifier: bool = False


@dataclass(frozen=True)
class RoleReading:
    """A role the profile uses, read from the existing validated settings."""

    role: str
    members: tuple[LegacyMember, ...]
    # Images one call must carry; 0 is a text-only role (a text-only backend may serve it).
    min_images: int
    # True: one binding serves every member (a reader trio); False: one binding per member.
    shared: bool = True
    # A generation-only verifier can declare its own policy in the named window.
    attesting_providers: tuple[str, ...] | None = None
    # False: this use can only lower a result (a ``block_only`` mark inventory), so its provider
    # needs no listing in ``verification.attesting_providers`` (decision 537).
    attests: bool = True

    @property
    def min_structured(self) -> str:
        """The structured-output level the role needs at least (``ROLE_MIN_STRUCTURED``)."""

        return ROLE_MIN_STRUCTURED[self.role]


@dataclass(frozen=True)
class FamilyFacts:
    """The profile's facts about each provider family (what a backend is checked against)."""

    claude_enabled: bool
    claude_model: str | None
    claude_max_images: int
    claude_structured: str
    claude_grants: frozenset[str]
    gemini_enabled: bool
    gemini_model: str | None
    gemini_max_images: int
    gemini_stages: frozenset[str]
    # (connection, model) pairs the profile's local descriptors serve, with each connection's
    # structured-output level and deployment mode.
    local_pairs: frozenset[tuple[str, str]]
    local_structured: Mapping[str, str]
    local_managed: frozenset[str]
    attesting_providers: tuple[str, ...]
    # Retired fallback switches that are on, as readable keys; any entry refuses the profile.
    fallbacks_on: tuple[str, ...] = ()
    # The model of ``requirement_planner.gemini_planner`` (the Gemini planner adapter), else None.
    gemini_planner_model: str | None = None
    gemini_planner_structured: str = "prompt_only"
    # Most images one call of a local connection may carry, where the profile declares a limit
    # (the vision gateway or the attached server); a connection absent here has no declared limit.
    local_max_images: Mapping[str, int] = field(default_factory=dict)
    openai_model: str | None = None
    openai_max_images: int | None = None


# Protocol-bound: which family grant a role needs (a Claude call role or a Gemini stage). ``None``
# means the family has no grant for that role in this build, so a backend of it is refused.
CLAUDE_ROLE_GRANTS: Final[Mapping[str, str | None]] = {
    "edit_planner": "planner",
    "audit": "audit",
    "edit_verifier": "verification",
    "generation_verifier": "verification",
    "generation_count": None,
    "reference_verifier": "reference_verify_primary",
    "identity_judge": "reference_verify_primary",
    "count": "count",
    "count_source": "count",
    "merged_vlm": "merged_vlm_primary",
    "prompt_enhancement": "prompt_enhancement_primary",
    "concept_select": "concept_select_primary",
    "edit_concept_select": "edit_concept_select",
    "reference_judge": "reference_judge",
    "reviewed_second_reader": "reader",
    "image_reader": "reader",
    "model_text_reader": "reader",
    DESCRIBE_ROLE: "reader",
    "mark_inventory": "mark_inventory",
    "sam_concept": "sam_concept",
    "model_memory": "model_memory_confirm",
}
GEMINI_ROLE_STAGES: Final[Mapping[str, str | None]] = {
    "edit_planner": "edit_planner",
    "audit": "audit",
    "edit_verifier": "edit_verifier",
    "generation_verifier": "generation_verifier",
    "generation_count": None,
    "reference_verifier": "reference_verify",
    "identity_judge": "reference_verify",
    "count": "count",
    "count_source": "count",
    "merged_vlm": "edit_planner",
    "prompt_enhancement": "prompt_enhancement",
    "concept_select": "concept_select",
    "edit_concept_select": "edit_concept_select",
    "reference_judge": "reference_judge",
    "reviewed_second_reader": "reader",
    "image_reader": "reader",
    "model_text_reader": "reader",
    DESCRIBE_ROLE: None,
    "mark_inventory": "mark_inventory",
    "sam_concept": "sam_concept",
    "model_memory": "model_memory",
}


def _refuse(code: str, detail: str) -> VlmBackendError:
    return VlmBackendError(code, detail)


def _family_model(facts: FamilyFacts, provider: str) -> str | None:
    if provider == PROVIDER_CLAUDE:
        return facts.claude_model
    if provider == PROVIDER_GEMINI:
        return facts.gemini_model
    if provider == PROVIDER_OPENAI:
        return facts.openai_model
    return None


def _check_backend(name: str, backend: VlmBackendDefinition, facts: FamilyFacts) -> None:
    """Family identity and over-declaration of one backend (checked once, role-independent)."""

    caps = backend.capabilities
    if backend.provider == PROVIDER_OPENAI:
        if backend.model_id != facts.openai_model:
            raise _refuse(CODE_FAMILY, "OpenAI backend needs matching openai_vlm.model")
        if (
            (caps.image_input and facts.openai_max_images is None)
            or (facts.openai_max_images is not None and caps.max_images > facts.openai_max_images)
            or caps.structured_output != "json_schema"
        ):
            raise _refuse(CODE_OVERDECLARED, "OpenAI needs reviewed image capacity and json_schema")
        return
    rank = STRUCTURED_RANK[caps.structured_output]
    if backend.provider == PROVIDER_LOCAL:
        assert backend.connection is not None
        if (backend.connection, backend.model_id) not in facts.local_pairs:
            raise _refuse(
                CODE_FAMILY,
                f"backend {name!r} (local {backend.model_id!r} on connection "
                f"{backend.connection!r}) matches no vlm.providers descriptor",
            )
        actual = STRUCTURED_RANK[facts.local_structured[backend.connection]]
        if rank > actual:
            raise _refuse(
                CODE_OVERDECLARED, f"backend {name!r} declares a stricter structured_output"
            )
        limit = facts.local_max_images.get(backend.connection)
        if limit is not None and caps.max_images > limit:
            raise _refuse(
                CODE_OVERDECLARED,
                f"backend {name!r} declares {caps.max_images} images per call but connection "
                f"{backend.connection!r} admits {limit}",
            )
        return
    if backend.provider == PROVIDER_CLAUDE:
        if facts.claude_model is None or backend.model_id != facts.claude_model:
            raise _refuse(CODE_FAMILY, f"backend {name!r} model_id must equal claude.model_id")
        if caps.max_images > facts.claude_max_images:
            raise _refuse(
                CODE_OVERDECLARED, f"backend {name!r} declares more images than claude.max_images"
            )
        if rank > STRUCTURED_RANK[facts.claude_structured]:
            raise _refuse(
                CODE_OVERDECLARED, f"backend {name!r} declares a stricter structured_output"
            )
        return
    is_vlm_model = facts.gemini_model is not None and backend.model_id == facts.gemini_model
    is_planner_model = (
        facts.gemini_planner_model is not None and backend.model_id == facts.gemini_planner_model
    )
    if not (is_vlm_model or is_planner_model):
        raise _refuse(
            CODE_FAMILY,
            f"backend {name!r} model_id must equal gemini_vlm.model or "
            "requirement_planner.gemini_planner.model",
        )
    limit = max(
        facts.gemini_max_images if is_vlm_model else 0,
        GEMINI_PLANNER_MAX_IMAGES if is_planner_model else 0,
    )
    if caps.max_images > limit:
        raise _refuse(
            CODE_OVERDECLARED, f"backend {name!r} declares more images than the Gemini adapter"
        )
    if not is_vlm_model and rank > STRUCTURED_RANK[facts.gemini_planner_structured]:
        raise _refuse(
            CODE_OVERDECLARED, f"backend {name!r} declares a stricter Gemini structured_output"
        )


def _check_gemini_role_capabilities(
    role: str, name: str, backend: VlmBackendDefinition, facts: FamilyFacts
) -> None:
    # Direct planning and the metered Gemini VLM use different request adapters, even when
    # configured with the same model. A shared declaration must fit every role it serves.
    direct = role == ROLE_EDIT_PLANNER
    structured = facts.gemini_planner_structured if direct else "json_schema"
    limit = GEMINI_PLANNER_MAX_IMAGES if direct else facts.gemini_max_images
    if STRUCTURED_RANK[backend.capabilities.structured_output] > STRUCTURED_RANK[structured]:
        raise _refuse(
            CODE_OVERDECLARED,
            f"role {role} backend {name!r} declares a stricter Gemini structured_output",
        )
    if backend.capabilities.max_images > limit:
        raise _refuse(
            CODE_OVERDECLARED,
            f"role {role} backend {name!r} declares more images than its Gemini adapter",
        )


def _has_grant(
    role: str, backend: VlmBackendDefinition, facts: FamilyFacts, *, via_verifier: bool = False
) -> bool:
    if backend.provider == PROVIDER_LOCAL:
        return True
    if backend.provider == PROVIDER_OPENAI:
        return (
            facts.openai_model is not None
            and registered_role(role) is not None
            and not via_verifier
        )
    if backend.provider == PROVIDER_CLAUDE:
        grant = CLAUDE_ROLE_GRANTS["edit_verifier" if via_verifier else role]
        return facts.claude_enabled and grant is not None and grant in facts.claude_grants
    if role == ROLE_EDIT_PLANNER:
        # The Gemini planner adapter is granted by its own block and ledger, not a vlm stage.
        return facts.gemini_planner_model == backend.model_id
    stage = GEMINI_ROLE_STAGES["edit_verifier" if via_verifier else role]
    return facts.gemini_enabled and stage is not None and stage in facts.gemini_stages


def _attest_ok(reading: RoleReading, backend: VlmBackendDefinition, facts: FamilyFacts) -> bool:
    role = reading.role
    if not reading.attests:
        return True
    if role in VERIFIER_ROLES or (
        role in OTHER_ATTESTING_ROLES and backend.provider != PROVIDER_LOCAL
    ):
        listing = (
            facts.attesting_providers
            if reading.attesting_providers is None
            else reading.attesting_providers
        )
        # A listed OpenAI backend still attests only for a role with a reviewed adapter.
        return (
            backend.provider != PROVIDER_OPENAI or registered_role(role) is not None
        ) and verifier_may_attest(backend.provider, listing)
    return True


def _members_for(reading: RoleReading, names: tuple[str, ...]) -> list[tuple[str, LegacyMember]]:
    if reading.shared:
        return [(names[0], member) for member in reading.members]
    return list(zip(names, reading.members, strict=True))


def validate_role_bindings(
    backends: Mapping[str, VlmBackendDefinition],
    bindings: VlmRoleBackendsSettings,
    readings: Mapping[str, RoleReading],
    facts: FamilyFacts,
) -> None:
    """Refuse the profile unless every rule of the 1011 plan holds (pure; raises on the first)."""

    if facts.fallbacks_on:
        raise _refuse(
            CODE_FALLBACK,
            "retired fallback switches are on: " + ", ".join(sorted(facts.fallbacks_on)),
        )
    for name, backend in backends.items():
        _check_backend(name, backend, facts)
    managed = {
        backend.connection
        for backend in _used_backends(backends, bindings, readings)
        if backend.provider == PROVIDER_LOCAL and backend.connection in facts.local_managed
    }
    if len(managed) > 1:
        raise _refuse(CODE_TOPOLOGY, "two managed local backends on different connections")
    for role in VLM_ROLES:
        reading = readings.get(role)
        names = role_bound(bindings, role)
        for name in names or ():
            if name not in backends:
                raise _refuse(
                    CODE_UNKNOWN, f"role {role} names backend {name!r}, which is not defined"
                )
            if backends[name].provider == PROVIDER_OPENAI:
                active_role = registered_role(role)
                if active_role is None or reading is None:
                    raise _refuse(
                        CODE_BUDGET, f"OpenAI needs an active registered role, got {role}"
                    )
                capabilities = backends[name].capabilities
                spec = ROLE_CONTRACTS[active_role]
                if capabilities.max_images < spec.minimum_images or (
                    spec.maximum_images == 0 and capabilities.image_input
                ):
                    raise _refuse(CODE_CAPABILITY, "OpenAI stage image contract mismatch")
        if reading is None:
            continue
        if names is None:
            raise _refuse(
                CODE_ROLE_MISSING, f"role {role} is used but has no vlm_role_backends entry"
            )
        expected = 1 if reading.shared else len(reading.members)
        if role not in LIST_ROLES and len(names) != 1:
            raise _refuse(CODE_FALLBACK, f"role {role} must name exactly one backend")
        if role in LIST_ROLES and len(names) != expected:
            raise _refuse(
                CODE_BINDING if role == "count" else CODE_FALLBACK,
                f"role {role} must name {expected} backend(s), one per member",
            )
        if len(set(names)) != len(names):
            raise _refuse(CODE_DUPLICATE, f"role {role} names one backend twice")
        if len({backends[name].identity for name in names}) != len(names):
            raise _refuse(CODE_DUPLICATE, f"role {role} repeats one backend identity")
        for name, member in _members_for(reading, names):
            backend = backends[name]
            caps = backend.capabilities
            if reading.min_images and (
                not caps.image_input or caps.max_images < reading.min_images
            ):
                raise _refuse(
                    CODE_CAPABILITY,
                    f"role {role} needs {reading.min_images} image(s) per call; backend {name!r} "
                    f"declares max_images {caps.max_images}",
                )
            if STRUCTURED_RANK[caps.structured_output] < STRUCTURED_RANK[reading.min_structured]:
                raise _refuse(
                    CODE_CAPABILITY,
                    f"role {role} needs structured_output {reading.min_structured}; backend "
                    f"{name!r} declares {caps.structured_output}",
                )
            if not _has_grant(role, backend, facts, via_verifier=member.via_verifier):
                raise _refuse(
                    CODE_BUDGET,
                    f"role {role} on backend {name!r} ({backend.provider}) has no family grant "
                    "or window for this role",
                )
            if backend.provider == PROVIDER_GEMINI:
                _check_gemini_role_capabilities(role, name, backend, facts)
            if not _attest_ok(reading, backend, facts):
                raise _refuse(
                    CODE_ATTEST,
                    f"role {role} on backend {name!r}: provider {backend.provider} is not listed "
                    "in verification.attesting_providers",
                )
            if backend.provider != member.provider:
                raise _refuse(
                    CODE_BINDING,
                    f"role {role} binds backend {name!r} ({backend.provider}) but the role "
                    f"fields say {member.provider}",
                )
            expected_model = member.model or _family_model(facts, member.provider)
            if expected_model is not None and backend.model_id != expected_model:
                raise _refuse(
                    CODE_BINDING,
                    f"role {role} binds backend {name!r} ({backend.model_id}) but the role "
                    f"fields say {expected_model}",
                )
            if member.connection is not None and backend.connection != member.connection:
                raise _refuse(
                    CODE_BINDING,
                    f"role {role} binds backend {name!r} on connection {backend.connection!r} "
                    f"but the runtime leases {member.connection!r}",
                )


def _used_backends(
    backends: Mapping[str, VlmBackendDefinition],
    bindings: VlmRoleBackendsSettings,
    readings: Mapping[str, RoleReading],
) -> list[VlmBackendDefinition]:
    found: list[VlmBackendDefinition] = []
    for role in readings:
        for name in role_bound(bindings, role) or ():
            if name in backends:
                found.append(backends[name])
    return found


@dataclass(frozen=True)
class SharingRecord:
    """One backend identity that serves two or more used roles (the run-record entry)."""

    backend: str
    provider: str
    model_id: str
    roles: tuple[str, ...]

    def as_json(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "provider": self.provider,
            "model_id": self.model_id,
            "roles": list(self.roles),
        }


def sharing_records(
    backends: Mapping[str, VlmBackendDefinition],
    bindings: VlmRoleBackendsSettings,
    readings: Mapping[str, RoleReading],
) -> tuple[SharingRecord, ...]:
    """Backends (by resolved identity) serving at least two used, enabled roles."""

    by_identity: dict[tuple[str, str, str | None], tuple[list[str], list[str]]] = {}
    for role in VLM_ROLES:
        if role not in readings:
            continue
        for name in dict.fromkeys(role_bound(bindings, role) or ()):
            backend = backends.get(name)
            if backend is None:
                continue
            names, roles = by_identity.setdefault(backend.identity, ([], []))
            if name not in names:
                names.append(name)
            roles.append(role)
    records = [
        SharingRecord(", ".join(sorted(names)), identity[0], identity[1], tuple(roles))
        for identity, (names, roles) in by_identity.items()
        if len(roles) >= 2
    ]
    return tuple(sorted(records, key=lambda item: item.backend))


SHARED_WARNING: Final = (
    'vlm_backend_shared: backend "{name}" ({provider}/{model_id}) serves roles {roles}; '
    "sharing is allowed, so one failure or one call budget affects every one of these roles"
)
_WARNED: set[SharingRecord] = set()
_WARNED_LOCK = threading.Lock()


def warn_shared_backends(
    records: Sequence[SharingRecord], *, logger: logging.Logger | None = None
) -> tuple[SharingRecord, ...]:
    """Log one WARNING per newly seen shared backend; return the records it logged.

    Once per process (a service start or a one-shot run): a record already logged here is silent,
    so composing two jobs from one profile warns once. The same list is what a job record carries.
    """

    target = logger if logger is not None else logging.getLogger(VLM_BACKENDS_LOGGER)
    logged: list[SharingRecord] = []
    with _WARNED_LOCK:
        for record in records:
            if record in _WARNED:
                continue
            _WARNED.add(record)
            logged.append(record)
    for record in logged:
        target.warning(
            SHARED_WARNING.format(
                name=record.backend,
                provider=record.provider,
                model_id=record.model_id,
                roles=", ".join(record.roles),
            )
        )
    return tuple(logged)


def reset_shared_warning_memory() -> None:
    """Forget what was logged (a new process start, and the tests)."""

    with _WARNED_LOCK:
        _WARNED.clear()


# Legacy role leaves a binding fills while absent. ``provider`` always, ``model`` only where the
# legacy leaf states the model; ``cloud_model`` where a local role stays null (the stage names it).
_LEAVES: Final[Mapping[str, tuple[tuple[tuple[str, ...], str], ...]]] = {
    "edit_planner": ((("requirement_planner", "planner_provider_id"), "provider"),),
    "audit": ((("requirement_planner", "audit_provider_id"), "provider"),),
    "edit_verifier": (
        (("verification", "provider_id"), "provider"),
        (("verification", "model_id"), "model"),
    ),
    "reference_verifier": (
        (("generation_pipeline", "retrieval", "reference_verification", "provider_id"), "provider"),
    ),
    "identity_judge": (
        (("generation_pipeline", "acceptance", "identity_judge", "provider_id"), "provider"),
        (("generation_pipeline", "acceptance", "identity_judge", "model_id"), "cloud_model"),
    ),
    "concept_select": (
        (("generation_pipeline", "retrieval", "concept_selection", "provider_id"), "provider"),
        (("generation_pipeline", "retrieval", "concept_selection", "model_id"), "model"),
    ),
    "edit_concept_select": (
        (("correction", "references", "catalogue", "selection", "provider_id"), "provider"),
        (("correction", "references", "catalogue", "selection", "model_id"), "model"),
    ),
    "reference_judge": ((("correction", "references", "judge_provider_id"), "provider"),),
    "prompt_enhancement": ((("vlm", "enhancement", "provider_id"), "provider"),),
    "mark_inventory": (
        (("correction", "source_marks", "mark_inventory", "provider_id"), "provider"),
        (("correction", "source_marks", "mark_inventory", "model_id"), "model"),
    ),
    "reviewed_second_reader": (
        (
            ("requirement_planner", "language_fields", "reviewed_second_reader", "provider_id"),
            "provider",
        ),
    ),
    "image_reader": (
        (("requirement_planner", "language_fields", "image_reader", "provider_id"), "provider"),
    ),
    "model_text_reader": (
        (
            ("requirement_planner", "language_fields", "model_text_reader", "provider_id"),
            "provider",
        ),
    ),
}


def _dig(raw: Mapping[str, Any], path: tuple[str, ...]) -> Mapping[str, Any] | None:
    node: Any = raw
    for key in path:
        if not isinstance(node, Mapping):
            return None
        node = node.get(key)
    return node if isinstance(node, Mapping) else None


def _fill(target: dict[str, Any], path: tuple[str, ...], value: str) -> None:
    node = target
    for key in path[:-1]:
        child = node[key]
        copied = dict(child)
        node[key] = copied
        node = copied
    node[path[-1]] = value


# The legacy policy block whose identity leaves a binding may fill. ``generation_verifier`` is not
# legacy: it states its whole policy, so an absent identity stays absent and is refused at load.
_NAMED_CLAUDE_POLICY: Final = ("generation_pipeline", "named_claude_verification")


def _generation_policy_path(raw: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The generation verifier's own policy block, when the profile declares one."""

    for path in (_NAMED_CLAUDE_POLICY, ("generation_pipeline", "generation_verifier")):
        if _dig(raw, path) is not None:
            return path
    return None


def compile_role_leaves(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    """Fill the legacy role leaves a binding determines, only where the profile left them out.

    Raw-mapping step before validation. It never overrides a leaf the profile wrote (a mismatch is
    refused later by ``validate_role_bindings``) and never creates a block the profile lacks. A
    malformed pair of blocks is left untouched for the typed validation to refuse.
    """

    backends = raw.get("vlm_backends")
    bindings = raw.get("vlm_role_backends")
    if (backends is None) != (bindings is None):
        # Refused here, before the field validators: a lone block would otherwise surface as a
        # missing planner binding, which hides the real mistake.
        raise _refuse(CODE_PAIRING, "vlm_backends and vlm_role_backends are declared together")
    if not isinstance(backends, Mapping) or not isinstance(bindings, Mapping):
        return raw
    result: dict[str, Any] = copy.copy(dict(raw))

    def definition(role: str) -> Mapping[str, Any] | None:
        name = bindings.get(role)
        item = backends.get(name) if isinstance(name, str) else None
        return item if isinstance(item, Mapping) else None

    def apply(path: tuple[str, ...], value: object) -> None:
        parent = _dig(result, path[:-1])
        if parent is not None and path[-1] not in parent and isinstance(value, str):
            _fill(result, path, value)

    for role, leaves in _LEAVES.items():
        if (
            role == "edit_verifier"
            and raw.get("correction") is None
            and definition("generation_verifier") is not None
            and _generation_policy_path(result) is None
        ):
            continue
        backend = definition(role)
        if backend is None:
            continue
        # These hosted edit grants pin the provider fields as well as the registry binding.
        if role in {"edit_concept_select", "reference_judge"} and backend.get("provider") in {
            "claude",
            "openai",
        }:
            continue
        for path, kind in leaves:
            if path[-2:] == ("mark_inventory", "provider_id") or path[-1] == "model_id":
                block = _dig(result, path[:-1])
                if (
                    block is not None
                    and path[-2] == "mark_inventory"
                    and block.get("enabled") is not True
                ):
                    continue
            if kind == "provider":
                apply(path, backend.get("provider"))
            elif kind == "model" or (kind == "cloud_model" and backend.get("provider") != "local"):
                apply(path, backend.get("model_id"))
    generation = definition("generation_verifier")
    if generation is not None:
        policy_path = _generation_policy_path(result)
        if policy_path == _NAMED_CLAUDE_POLICY:
            apply((*policy_path, "provider_id"), generation.get("provider"))
            apply((*policy_path, "model_id"), generation.get("model_id"))
        elif policy_path is None and (
            raw.get("correction") is None or definition("edit_verifier") is None
        ):
            apply(("verification", "provider_id"), generation.get("provider"))
            apply(("verification", "model_id"), generation.get("model_id"))
    members = bindings.get("model_memory")
    confirmers = _dig(result, ("generation_pipeline", "model_memory_pass"))
    if isinstance(members, list) and confirmers is not None:
        entries = confirmers.get("confirmers")
        if isinstance(entries, list) and len(entries) == len(members):
            patched: list[Any] = []
            for entry, name in zip(entries, members, strict=True):
                item = backends.get(name) if isinstance(name, str) else None
                if isinstance(entry, Mapping) and isinstance(item, Mapping):
                    entry = dict(entry)
                    entry.setdefault("provider_id", item.get("provider"))
                    entry.setdefault("model_id", item.get("model_id"))
                patched.append(entry)
            pipeline = dict(result["generation_pipeline"])
            memory = dict(pipeline["model_memory_pass"])
            memory["confirmers"] = patched
            pipeline["model_memory_pass"] = memory
            result["generation_pipeline"] = pipeline
    return result


def _stage_model(settings: Any, stage: str | None) -> str | None:
    """The local model a VLM stage name resolves to today (``verification`` or a role)."""

    if stage == "verification":
        selection = settings.vlm
        if selection is not None:
            models = {
                item.model_id
                for item in selection.providers.values()
                if item.connection == "vision"
            }
            if len(models) == 1:
                return str(next(iter(models)))
        vision = settings.vision
        return None if vision is None else str(vision.model_alias)
    selection = settings.vlm
    if selection is None:
        # A correction service profile has the external ``vision`` connection and no role table.
        vision = settings.vision
        return None if vision is None or stage is None else str(vision.model_alias)
    if stage is None:
        return None
    try:
        return str(selection.descriptor(stage).model_id)
    except ValueError:
        return None


def _cloud_or_stage(settings: Any, provider: str, stage: str | None) -> LegacyMember:
    if provider == PROVIDER_LOCAL:
        return LegacyMember(
            provider, _stage_model(settings, stage), _stage_connection(settings, stage)
        )
    return LegacyMember(provider, None)


def _cloud_or_bound_stage(
    settings: Any, role: str, provider: str, stage: str | None
) -> LegacyMember:
    backend = bound_backend(settings, role)
    if provider == PROVIDER_LOCAL and backend is not None and backend.provider == PROVIDER_LOCAL:
        return LegacyMember(provider, backend.model_id, backend.connection)
    return _cloud_or_stage(settings, provider, stage)


def _stage_connection(settings: Any, stage: str | None) -> str | None:
    if stage == "verification" or (stage is not None and settings.vlm is None):
        return "vision"
    if stage is None:
        return None
    try:
        return str(settings.vlm.descriptor(stage).connection)
    except ValueError:
        return None


def _selection_member(
    settings: Any, selection: Any, role: str | None = None, *, member_index: int | None = None
) -> LegacyMember:
    backend = None if role is None else bound_backend(settings, role, member_index=member_index)
    connection = None
    if selection.provider_id == PROVIDER_LOCAL:
        connection = (
            backend.connection
            if backend is not None and backend.provider == PROVIDER_LOCAL
            else _stage_connection(settings, selection.vlm_stage)
        )
    return LegacyMember(
        selection.provider_id,
        selection.model_id,
        connection,
    )


def _verifier_member(settings: Any, role: str, selection: Any) -> LegacyMember:
    backend = bound_backend(settings, role)
    connection = None
    if selection.provider_id == PROVIDER_LOCAL:
        connection = "vision" if backend is None else backend.connection
    return LegacyMember(selection.provider_id, selection.model_id, connection)


def local_count_member(settings: Any, role: str) -> LegacyMember:
    """The local counter or translator with the model it actually leases.

    The legacy count block supplies the deadline for both roles and projects the source
    counter's model when that counter is local; otherwise it projects the SAM translator.
    """
    count = settings.count_verification
    local = count.local_vlm
    if local is None:
        raise ValueError("count_verification.local_vlm is not configured")
    backend = bound_backend(settings, role)
    if backend is None or backend.provider != PROVIDER_LOCAL:
        return LegacyMember(PROVIDER_LOCAL, local.model_id, "vision")
    model_id = (
        backend.model_id
        if role == "sam_concept" and count.source_counter() == "vlm"
        else local.model_id
    )
    return LegacyMember(PROVIDER_LOCAL, model_id, backend.connection)


def _gen_enabled(settings: Any) -> Any:
    pipeline = settings.generation_pipeline
    return pipeline if pipeline is not None and pipeline.enabled else None


def role_readings(settings: Any) -> dict[str, RoleReading]:
    """Every role the profile uses, with what the existing validated fields say it runs on."""

    found: dict[str, RoleReading] = {}
    description = bound_backend(settings, DESCRIBE_ROLE)
    if description is not None:
        if description.provider not in {PROVIDER_LOCAL, PROVIDER_CLAUDE, PROVIDER_OPENAI}:
            raise _refuse(CODE_FAMILY, "store description requires a supported vision lane")
        found[DESCRIBE_ROLE] = RoleReading(
            DESCRIBE_ROLE,
            (LegacyMember(description.provider, description.model_id, description.connection),),
            min_images=1,
        )
    planner = settings.requirement_planner
    edits = settings.correction is not None
    if planner is not None:
        provider = planner.planner_provider_id
        if provider == PROVIDER_LOCAL:
            member = _cloud_or_bound_stage(settings, "edit_planner", provider, "planner")
        elif provider == PROVIDER_GEMINI and planner.gemini_planner is not None:
            member = LegacyMember(provider, planner.gemini_planner.model)
        elif provider == PROVIDER_OPENAI and settings.openai_vlm is not None:
            member = LegacyMember(provider, settings.openai_vlm.model)
        else:
            member = LegacyMember(provider, None)
        found["edit_planner"] = RoleReading(
            "edit_planner", (member,), 1 if planner.include_source_image else 0
        )
        found["audit"] = RoleReading(
            "audit",
            (_cloud_or_bound_stage(settings, "audit", planner.audit_provider_id, "audit"),),
            1,
        )
        fields = planner.language_fields
        if fields.mode == "required":
            for role, reader in (
                ("reviewed_second_reader", fields.reviewed_second_reader),
                ("image_reader", fields.image_reader),
                ("model_text_reader", fields.model_text_reader),
            ):
                if reader.mode == "judge":
                    found[role] = RoleReading(
                        role,
                        (_cloud_or_bound_stage(settings, role, reader.provider_id, reader.role),),
                        0,  # Negation judgment consumes text; the reader names its subject.
                    )
    verification = settings.verification
    verifier = _verifier_member(settings, "edit_verifier", verification)
    if edits:
        found["edit_verifier"] = RoleReading("edit_verifier", (verifier,), 2)
    pipeline = _gen_enabled(settings)
    if pipeline is not None:
        generation = settings.generation_verification
        found["generation_verifier"] = RoleReading(
            "generation_verifier",
            (_verifier_member(settings, "generation_verifier", generation),),
            1,
            attesting_providers=tuple(generation.attesting_providers),
        )
        count_block = settings.count_verification
        generation_count = None if count_block is None else count_block.generation
        projection = None if generation_count is None else generation_count.projection
        if (
            projection is not None
            and projection.enabled
            and projection.provider_id == PROVIDER_OPENAI
        ):
            found["generation_count"] = RoleReading(
                "generation_count",
                (_verifier_member(settings, "generation_verifier", generation),),
                1,
                attesting_providers=tuple(generation.attesting_providers),
            )
        reference = pipeline.retrieval.reference_verification
        if reference.mode == "on" and (
            pipeline.retrieval.mode == "auto"
            or pipeline.retrieval.catalogue_required
            or reference.second_look.mode == "on"
        ):
            found["reference_verifier"] = RoleReading(
                "reference_verifier",
                (
                    _cloud_or_bound_stage(
                        settings, "reference_verifier", reference.provider_id, reference.vlm_stage
                    ),
                ),
                2 if reference.second_look.mode == "on" else 1,
            )
        # The VLM identity judge reads candidate/reference pairs even when the optional
        # DINO cosine is off. An enabled generation pipeline always composes this role.
        judge = pipeline.acceptance.identity_judge
        found["identity_judge"] = RoleReading(
            "identity_judge",
            (
                _selection_member(settings, judge, "identity_judge")
                if judge.model_id is not None
                else _cloud_or_bound_stage(
                    settings, "identity_judge", judge.provider_id, judge.vlm_stage
                ),
            ),
            2,
        )
        selection = pipeline.retrieval.concept_selection
        if selection is not None:
            found["concept_select"] = RoleReading(
                "concept_select", (_selection_member(settings, selection, "concept_select"),), 0
            )
        memory = pipeline.model_memory_pass
        if memory.mode == "on":
            found["model_memory"] = RoleReading(
                "model_memory",
                tuple(
                    _selection_member(settings, item, "model_memory", member_index=index)
                    for index, item in enumerate(memory.confirmers)
                ),
                1,
                shared=False,
            )
    count = settings.count_verification
    if count is not None and count.route not in ("none", "sam"):
        count_verifier_role = count_candidate_verifier_role(settings)
        count_verification = (
            settings.generation_verification
            if count_verifier_role == "generation_verifier"
            else verification
        )
        count_verifier = _verifier_member(settings, count_verifier_role, count_verification)
        members: list[LegacyMember] = []
        # A ``vlm`` counter with no local block of its own reads through the verdict verifier.
        for kind in count.counters():
            if kind == "vlm":
                provider = (
                    count_verification.provider_id
                    if count_verification.provider_id in {PROVIDER_CLAUDE, PROVIDER_GEMINI}
                    else PROVIDER_LOCAL
                )
                # A candidate vlm count is read inside the verdict call. The local_vlm block
                # belongs solely to the independent source count or SAM concept translator.
                model_id = count_verification.model_id
                members.append(
                    LegacyMember(provider, model_id, count_verifier.connection, via_verifier=True)
                )
            elif kind == "claude":
                members.append(LegacyMember(PROVIDER_CLAUDE, None))
            elif kind == "gemini":
                members.append(LegacyMember(PROVIDER_GEMINI, None))
            elif kind == "openai":
                members.append(LegacyMember(PROVIDER_OPENAI, None))
        if members:
            found["count"] = RoleReading("count", tuple(members), 2, shared=len(members) == 1)
    if count is not None:
        source = count.source_counter()
        if source == "vlm" and count.local_vlm is not None:
            found["count_source"] = RoleReading(
                "count_source",
                (local_count_member(settings, "count_source"),),
                1,
            )
        elif source is not None and source in {
            PROVIDER_CLAUDE,
            PROVIDER_GEMINI,
            PROVIDER_OPENAI,
        }:
            found["count_source"] = RoleReading("count_source", (LegacyMember(source),), 1)
    if count is not None and count.sam is not None and count.sam.concept_provider_id is not None:
        found["sam_concept"] = RoleReading(
            "sam_concept",
            (
                local_count_member(settings, "sam_concept")
                if count.sam.concept_provider_id == PROVIDER_LOCAL and count.local_vlm is not None
                else LegacyMember(count.sam.concept_provider_id),
            ),
            0,
        )
    merged = settings.merged_vlm
    if merged is not None and merged.mode == "on":
        claude = settings.claude
        gemini = settings.gemini_vlm
        backend = bound_backend(settings, "merged_vlm")
        bound = PROVIDER_LOCAL if backend is None else backend.provider
        arms: list[str] = []
        if claude is not None and claude.enabled and claude.escalation.allows("merged_vlm_primary"):
            arms.append(PROVIDER_CLAUDE)
        if gemini is not None and gemini.enabled and "edit_planner" in gemini.stages:
            arms.append(PROVIDER_GEMINI)
        # The binding selects the lane. A granted arm that it does not name is a conflict, and the
        # reading reports that arm so the binding check refuses the profile.
        unbound = [arm for arm in arms if arm != bound]
        if unbound:
            member = LegacyMember(unbound[0], None)
        elif arms or bound == PROVIDER_OPENAI:
            member = LegacyMember(bound, None)
        else:
            member = _cloud_or_bound_stage(settings, "merged_vlm", PROVIDER_LOCAL, "planner")
        found["merged_vlm"] = RoleReading("merged_vlm", (member,), 1 if edits else 0)
    enhancement = settings.vlm.enhancement if settings.vlm is not None else None
    generation_enhancement = None if pipeline is None else pipeline.enhancement
    generation_direct = generation_enhancement is not None and (
        generation_enhancement.verify_caller_supplied
        or (
            generation_enhancement.mode in {"vlm", "caller_or_vlm"}
            and (merged is None or merged.mode != "on")
        )
    )
    if enhancement is not None and (
        enhancement.mode == "vlm" or enhancement.verify_caller_supplied or generation_direct
    ):
        found["prompt_enhancement"] = RoleReading(
            "prompt_enhancement",
            (
                _cloud_or_bound_stage(
                    settings, "prompt_enhancement", enhancement.provider_id, "prompt_enhancer"
                ),
            ),
            generation_enhancement.max_reference_images
            if generation_direct and generation_enhancement is not None
            else 0,
        )
    references = settings.correction.references if edits else None
    if references is not None and references.mode == "auto":
        found["reference_judge"] = RoleReading(
            "reference_judge",
            (
                _cloud_or_bound_stage(
                    settings, "reference_judge", references.judge_provider_id, "audit"
                ),
            ),
            2,
        )
        if references.catalogue is not None:
            found["edit_concept_select"] = RoleReading(
                "edit_concept_select",
                (
                    _selection_member(
                        settings, references.catalogue.selection, "edit_concept_select"
                    ),
                ),
                0,
            )
    marks = settings.correction.source_marks.mark_inventory if edits else None
    if marks is not None and marks.enabled:
        found["mark_inventory"] = RoleReading(
            "mark_inventory",
            (_verifier_member(settings, "mark_inventory", marks),),
            2,
            attests=marks.authority == "attest",
        )
    return found


def claude_structured_level(claude: Any) -> str:
    """The structured-output level every Claude call role guarantees (the weakest one).

    A backend check is role-independent, so it may declare ``json_schema`` only when the per-role
    resolver (base mode plus overrides) gives that mode to every Claude call role.
    """

    if claude is None:
        return "prompt_only"
    modes = {claude.effective_response_format_mode(role) for role in CLAUDE_CALL_ROLES}
    return "json_schema" if modes == {"json_schema"} else "prompt_only"


def family_facts(settings: Any) -> FamilyFacts:
    """The adapter truth of each family, read from the validated profile."""

    claude = settings.claude
    gemini = settings.gemini_vlm
    fallbacks: list[str] = []
    planner = settings.requirement_planner
    grants: set[str] = set()
    claude_enabled = claude is not None and claude.enabled
    if claude is not None and claude_enabled:
        if claude.roles.planner_primary.enabled:
            grants.add("planner")
        for role in ("audit", "verification", "reader"):
            if getattr(claude.roles, role).enabled:
                grants.add(role)
        for role in (
            "verification_primary",
            "reference_verify_primary",
            "concept_select_primary",
            "model_memory_confirm",
            "sam_concept",
            "mark_inventory",
            "prompt_enhancement_primary",
            "merged_vlm_primary",
            *CLAUDE_EDIT_PLANNING_ROLES,
            "count",
        ):
            if claude.escalation.allows(role):
                grants.add(role)
        # The decision-236 fallback switches no longer exist (the claude_settings model layer
        # refuses them with ``vlm_backend_fallback_refused``), so none can be listed here.
        if "verification" in grants or "verification_primary" in grants:
            grants.update({"verification", "verification_primary"})
    gemini_enabled = gemini is not None and gemini.enabled
    local_pairs: set[tuple[str, str]] = set()
    structured: dict[str, str] = {}
    managed: set[str] = set()
    selection = settings.vlm
    vision = settings.vision
    if selection is None and vision is not None:
        local_pairs.add(("vision", str(vision.model_alias)))
        structured["vision"] = str(vision.structured_output)
        if vision.deployment_mode == "managed_local":
            managed.add("vision")
    if selection is not None:
        for descriptor in selection.providers.values():
            local_pairs.add((descriptor.connection, descriptor.model_id))
        if vision is not None:
            structured["vision"] = str(vision.structured_output)
            if vision.deployment_mode == "managed_local":
                managed.add("vision")
        for name, connection in selection.connections.items():
            structured[name] = str(connection.get("structured_output", "json_object"))
            if connection.get("deployment_mode") == "managed_local":
                managed.add(name)
    image_limits: dict[str, int] = {}

    def add_image_limits(name: str, connection: Any) -> None:
        declared = [
            int(limit)
            for limit in (
                None if connection.service is None else connection.service.max_images_per_request,
                None if connection.backend is None else connection.backend.image_limit_per_prompt,
            )
            if limit is not None
        ]
        if declared:
            image_limits[name] = min(declared)

    if vision is not None:
        add_image_limits("vision", vision)
    if selection is not None:
        from .config import VisionSettings

        for name, connection_data in selection.connections.items():
            add_image_limits(name, VisionSettings.model_validate(connection_data))
    return FamilyFacts(
        openai_model=settings.openai_vlm.model if getattr(settings, "openai_vlm", None) else None,
        openai_max_images=(
            settings.openai_vlm.capability.vision.max_images
            if getattr(settings, "openai_vlm", None) and settings.openai_vlm.capability.vision
            else None
        ),
        claude_enabled=claude_enabled,
        gemini_planner_model=(
            None
            if planner is None or planner.gemini_planner is None
            else str(planner.gemini_planner.model)
        ),
        gemini_planner_structured=(
            "json_schema"
            if planner is not None
            and planner.gemini_planner is not None
            and planner.gemini_planner.response_format_mode == "provider_json_schema"
            else "prompt_only"
        ),
        local_max_images=image_limits,
        claude_model=None if claude is None else str(claude.model_id),
        claude_max_images=0 if claude is None else int(claude.max_images),
        claude_structured=claude_structured_level(claude),
        claude_grants=frozenset(grants),
        gemini_enabled=gemini_enabled,
        gemini_model=None if gemini is None else str(gemini.model),
        gemini_max_images=(
            0 if gemini is None or gemini.images is None else int(gemini.images.max_images_per_call)
        ),
        gemini_stages=frozenset() if gemini is None else frozenset(gemini.stages),
        local_pairs=frozenset(local_pairs),
        local_structured=structured,
        local_managed=frozenset(managed),
        attesting_providers=tuple(settings.verification.attesting_providers),
        fallbacks_on=tuple(fallbacks),
    )


def bind_settings(settings: Any) -> tuple[SharingRecord, ...]:
    """Validate a profile's two blocks against its settings; return its sharing list.

    Neither block is valid only when the profile uses no VLM role.
    """

    backends = settings.vlm_backends
    bindings = settings.vlm_role_backends
    if backends is None and bindings is None:
        readings = role_readings(settings)
        if readings:
            raise _refuse(
                CODE_ROLE_MISSING,
                f"role {next(iter(readings))} is used but has no vlm_role_backends entry",
            )
        return ()
    if backends is None or bindings is None:
        raise _refuse(CODE_PAIRING, "vlm_backends and vlm_role_backends are declared together")
    readings = role_readings(settings)
    validate_role_bindings(backends, bindings, readings, family_facts(settings))
    block = getattr(settings, "openai_vlm", None)
    if block is not None:
        active = {
            role
            for role in readings
            if any(
                backends[name].provider == PROVIDER_OPENAI
                for name in role_bound(bindings, role) or ()
            )
        }
        if active != set(block.window.role_limits):
            raise _refuse(CODE_BUDGET, "OpenAI limits must match the bound roles")
        for role in block.window.role_limits:
            load_codec(role, settings)
    return sharing_records(backends, bindings, readings)
