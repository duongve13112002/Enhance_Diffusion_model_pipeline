"""Generator registry and product ``n`` of the generation pipeline (R3 GEN-CONFIG).

``generation_pipeline.generators`` replaces the old single root ``generation`` block. A
request names one generator id or takes ``default_generator``; an unknown or disabled id
is refused and never rerouted to another generator (R-220). The product ``n`` has a
profile default and a profile limit (R-221): ``n.default`` and ``n.max`` are user-owned
configuration, while the per-call ``max_n`` of one generator stays a worker batch limit
that only decides how a product ``n`` is split into calls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator

from .image_generation import GenerationError, GenerationModel, GenerationSettings
from .image_generation_client import GenerationClientSettings

# Protocol-bound identifier grammar of a generator id (lowercase ASCII, bounded length);
# the same grammar validates configuration keys and the id a request names.
GENERATOR_ID_PATTERN = r"[a-z0-9][a-z0-9.-]{0,63}"
# Protocol-bound parser sanity bound of ``n.default`` and ``n.max``. It is not a product
# maximum: each profile sets its own limit below it.
PRODUCT_N_SANITY_BOUND = 64
# Protocol-bound registry size bound (parser sanity, not a product limit).
MAX_GENERATORS = 16


LEGACY_GENERATION_MESSAGE = (
    "legacy root generation is refused; migrate the client to "
    "generation_pipeline.generators.<id> (kind, host_scope, client), name "
    "generation_pipeline.default_generator and set generation_pipeline.enabled, "
    "host_class, n.default and n.max"
)


def _valid_generator_id(value: object) -> bool:
    return (
        isinstance(value, str) and re.fullmatch(GENERATOR_ID_PATTERN, value, re.ASCII) is not None
    )


class ProductCountError(GenerationError):
    """A product ``n`` above the profile limit; carries the limit for the precise reason."""

    def __init__(self, requested: int, limit: int) -> None:
        super().__init__("n_exceeds_profile_limit", 400)
        self.requested, self.limit = requested, limit


class ProductCountSettings(GenerationModel):
    """Profile default and profile limit of images per generation request."""

    default: StrictInt = Field(ge=1, le=PRODUCT_N_SANITY_BOUND)
    max: StrictInt = Field(ge=1, le=PRODUCT_N_SANITY_BOUND)

    @model_validator(mode="after")
    def default_within_limit(self) -> Self:
        if self.default > self.max:
            raise ValueError(
                "generation_pipeline.n.default cannot exceed generation_pipeline.n.max"
            )
        return self


class GeneratorSettings(GenerationModel):
    """One registry entry: its kind, where it is reached and its per-call limits.

    ``client`` is the endpoint, identity and per-call limits of an ``openai_images``
    generator. ``null`` reserves the slot without defining an endpoint (the Turbo slot,
    whose artifact is not yet pinned, R-217); a reserved slot is always disabled.
    """

    kind: Literal["openai_images"]
    # ``vast`` marks a slot that only a Vast host profile may enable (R-217).
    host_scope: Literal["any", "vast"]
    client: GenerationClientSettings | None

    @property
    def enabled(self) -> bool:
        """Usable only with a defined client whose generation policy is not ``disabled``."""

        return self.client is not None and self.client.request.mode != "disabled"


class GenerationPipelineSettings(GenerationModel):
    """The ``generation_pipeline`` block: switch, generator registry and product ``n``."""

    enabled: StrictBool
    # Which host class this profile is; only a ``vast`` profile may enable a vast slot.
    host_class: Literal["local", "vast"]
    default_generator: StrictStr
    generators: dict[StrictStr, GeneratorSettings] = Field(min_length=1, max_length=MAX_GENERATORS)
    n: ProductCountSettings

    @field_validator("default_generator")
    @classmethod
    def default_generator_id(cls, value: str) -> str:
        if not _valid_generator_id(value):
            raise ValueError("generation_pipeline.default_generator is not a valid generator id")
        return value

    @field_validator("generators")
    @classmethod
    def generator_ids(cls, value: dict[str, GeneratorSettings]) -> dict[str, GeneratorSettings]:
        if not all(_valid_generator_id(key) for key in value):
            raise ValueError("generation_pipeline.generators holds an invalid generator id")
        return value

    @model_validator(mode="after")
    def registry_is_consistent(self) -> Self:
        default = self.generators.get(self.default_generator)
        if default is None:
            raise ValueError("generation_pipeline.default_generator is not a registered generator")
        if self.enabled and not default.enabled:
            raise ValueError("an enabled generation_pipeline requires an enabled default_generator")
        for name, generator in self.generators.items():
            if generator.enabled and generator.host_scope == "vast" and self.host_class != "vast":
                raise ValueError(
                    f"generator {name} is Vast-only and this profile is not a Vast host"
                )
        return self

    def select_generator(self, generator_id: object = None) -> tuple[str, GeneratorSettings]:
        """Return the requested (or default) generator; unknown or disabled is refused.

        There is no fallback chain: a refusal is final and never picks another generator.
        """

        name = self.default_generator if generator_id is None else generator_id
        if not _valid_generator_id(name) or name not in self.generators:
            raise GenerationError("generator_unknown", 400)
        assert isinstance(name, str)
        generator = self.generators[name]
        if not generator.enabled:
            raise GenerationError("generator_disabled", 503)
        return name, generator

    def resolve_count(self, n: object = None) -> int:
        """Return the product ``n`` (the profile default when absent) or refuse it."""

        if n is None:
            return self.n.default
        if type(n) is not int or n < 1:
            raise GenerationError("inference_setting_out_of_bounds", 400)
        if n > self.n.max:
            raise ProductCountError(n, self.n.max)
        return n


@dataclass(frozen=True, slots=True)
class GenerationCall:
    """One generator call of a split product request."""

    seed: int
    n: int


def plan_generation_calls(
    settings: GenerationSettings, n: int, seed: int | None = None
) -> tuple[GenerationCall, ...]:
    """Split a product ``n`` into calls of at most the generator's per-call ``max_n``.

    Seeds are consecutive across the calls in order (call i starts where call i-1 ended),
    so no seed repeats and the result matches ``effective_seeds = seed + i`` of a single
    larger call. The whole range must stay inside the generator's seed bounds.
    """

    first = settings.seed if seed is None else seed
    if (
        type(n) is not int
        or type(first) is not int
        or n < 1
        or first < settings.seed_minimum()
        or first + n - 1 > settings.max_seed
    ):
        raise GenerationError("inference_setting_out_of_bounds", 400)
    calls: list[GenerationCall] = []
    offset = 0
    while offset < n:
        size = min(settings.max_n, n - offset)
        calls.append(GenerationCall(first + offset, size))
        offset += size
    return tuple(calls)
