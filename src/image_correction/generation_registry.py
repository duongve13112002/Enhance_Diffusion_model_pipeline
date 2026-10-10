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
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Annotated, Literal, Self

from pydantic import (
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from .gemini_call_ledger import GEMINI_GENERATION_CALL_SAFETY_MAXIMUM
from .image_generation import (
    FluxGenerationSettings,
    GenerationError,
    GenerationModel,
    GenerationSettings,
)
from .image_generation_client import GenerationClientSettings

# Protocol-bound identifier grammar of a generator id (lowercase ASCII, bounded length);
# the same grammar validates configuration keys and the id a request names.
GENERATOR_ID_PATTERN = r"[a-z0-9][a-z0-9.-]{0,63}"
# Protocol-bound parser sanity bound of ``n.default`` and ``n.max``. It is not a product
# maximum: each profile sets its own limit below it.
PRODUCT_N_SANITY_BOUND = 64
# Protocol-bound registry size bound (parser sanity, not a product limit).
MAX_GENERATORS = 16
# Protocol-bound refusal code: the job pipeline drives only ``openai_images`` generators. The
# Gemini adapter needs a cloud-destination retrieval, per-job call reservation and a Gemini
# prompt-enhancement family first (follow-up task R3-GEN-GEMINI-PIPELINE-WIRING).
GEMINI_PIPELINE_UNSUPPORTED = "generation_pipeline_gemini_unsupported"
# Protocol-bound prompt-budget rule ids (R-245): each names one encoder template and one
# approved tokenizer artifact, so the rule is the model identity, never a filename guess.
PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B = "flux2_klein_4b_chat"
PROMPT_BUDGET_RULE_QWEN_IMAGE21 = "qwen_image21_raw"
# Protocol-bound refusal code of a route whose prompt template and truncation are untraced.
PROMPT_BUDGET_UNSUPPORTED = "generator_prompt_budget_unsupported"
# Artifact-bound allowlist of the ``(rule, runtime)`` pairs whose prompt template and
# truncation are traced (N080 findings 1, 3, 9, 10; N041, N079). Any other pair, including
# a runtime added later, has no budget: an untraced route is refused, never estimated.
TRACED_PROMPT_BUDGET_ROUTES: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B: frozenset({"managed_weellm", "vllm_omni"}),
        PROMPT_BUDGET_RULE_QWEN_IMAGE21: frozenset({"managed_weellm", "sglang_diffusion"}),
    }
)


def prompt_budget_route_refusal(rule: str, runtime: str) -> str | None:
    """Why ``(rule, runtime)`` has no prompt budget, or ``None`` when its route is traced."""

    traced = TRACED_PROMPT_BUDGET_ROUTES.get(rule)
    if traced is None:
        return f"the prompt rule {rule!r} is not an approved rule"
    if runtime not in traced:
        return (
            f"the {runtime!r} runtime's prompt template and truncation are not traced for the "
            f"{rule!r} rule (traced: {', '.join(sorted(traced))})"
        )
    return None


# Protocol-bound: Google documents at most 14 input images for gemini-3.1-flash-lite-image
# (https://ai.google.dev/gemini-api/docs/image-generation, checked 2026-10-01). The edited
# SOURCE always takes one slot, and an optional soft guide takes another at request time
# (editor); a generator prompt takes no slot, so all 13 extra slots can hold references.
# Moved here from ``config`` (which re-exports them) so the registry can bound its settings.
GEMINI_FLASH_LITE_MAX_INPUT_IMAGES = 14
GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES = GEMINI_FLASH_LITE_MAX_INPUT_IMAGES - 1
# Artifact-bound: the hosted Gemini image model the project's adapters are approved for.
GEMINI_GENERATOR_MODEL = "gemini-3.1-flash-lite-image"
# Protocol-bound parser sanity bound of the Gemini call budgets (not a product limit).
GEMINI_CALL_BUDGET_SANITY_BOUND = GEMINI_GENERATION_CALL_SAFETY_MAXIMUM
# Wire values of ``response_format.image_size`` and ``.aspect_ratio`` in google-genai 2.23.0
# (``ImageResponseFormatImageSize``, ``ImageResponseFormatAspectRatio``).
GeminiImageSize = Literal["512", "1K", "2K", "4K"]
GeminiAspectRatio = Literal[
    "1:1",
    "2:3",
    "3:2",
    "3:4",
    "4:3",
    "4:5",
    "5:4",
    "9:16",
    "16:9",
    "21:9",
    "1:8",
    "8:1",
    "1:4",
    "4:1",
]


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


class GeneratorPromptBudgetSettings(GenerationModel):
    """The generator's own tokenizer binding for the prompt budget (R-245).

    ``rule`` names the encoder template and the approved tokenizer artifact:
    ``flux2_klein_4b_chat`` counts the Qwen3 chat-templated prompt against the 512-token
    FLUX.2 Klein ceiling (the pipeline truncates silently above it); ``qwen_image21_raw``
    counts the bare prompt against ``request.max_prompt_tokens`` and the raw-template
    position against the 8192-position RoPE table. ``tokenizer_path`` is a project-local
    directory under ``models/`` (containment is checked when the profile resolves and again
    when the counter is built); ``tokenizer_manifest_sha256`` pins the approved manifest
    whose exact file set, sizes and digests the directory must match. The limit itself
    stays ``client.request.max_prompt_tokens``.
    """

    rule: Literal["flux2_klein_4b_chat", "qwen_image21_raw"]
    tokenizer_path: StrictStr = Field(min_length=1, max_length=512)
    tokenizer_manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("tokenizer_path")
    @classmethod
    def under_models(cls, value: str) -> str:
        parts = PurePosixPath(value.replace("\\", "/")).parts
        if parts[:1] == (".",):
            parts = parts[1:]
        if len(parts) < 2 or parts[0] != "models" or ".." in parts or "." in parts:
            raise ValueError("the prompt tokenizer path must be a directory below models/")
        return value


def approved_prompt_budget(rule: str) -> tuple[str, str]:
    """``(manifest sha256, model revision)`` approved for one rule (artifact-bound)."""

    from .config import (
        FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
        FLUX2_KLEIN_REVISION,
        QWEN21_METADATA_MANIFEST_SHA256,
        QWEN21_REVISION,
    )

    if rule == PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B:
        return FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256, FLUX2_KLEIN_REVISION
    return QWEN21_METADATA_MANIFEST_SHA256, QWEN21_REVISION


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
    # Required by an enabled generator. ``null`` is written out in a profile that has no
    # approved tokenizer for the route; such a generator cannot be enabled.
    prompt_budget: GeneratorPromptBudgetSettings | None = None

    @property
    def enabled(self) -> bool:
        """Usable only with a defined client whose generation policy is not ``disabled``."""

        return self.client is not None and self.client.request.mode != "disabled"

    @model_validator(mode="after")
    def prompt_budget_binds_the_route(self) -> Self:
        """An enabled generator has a verifiable prompt budget; no route is estimated."""

        client, budget = self.client, self.prompt_budget
        if budget is None:
            if self.enabled:
                assert client is not None
                family_rule = (
                    PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B
                    if isinstance(client.request, FluxGenerationSettings)
                    else PROMPT_BUDGET_RULE_QWEN_IMAGE21
                )
                refusal = prompt_budget_route_refusal(family_rule, client.runtime)
                if refusal is not None:
                    raise ValueError(
                        f"{PROMPT_BUDGET_UNSUPPORTED}: {refusal}, so the route has no prompt "
                        "budget and cannot be enabled"
                    )
                raise ValueError(
                    "an enabled generator requires prompt_budget (rule, tokenizer_path, "
                    "tokenizer_manifest_sha256); the prompt is never estimated"
                )
            return self
        if client is None:
            raise ValueError("prompt_budget needs a defined client")
        flux = isinstance(client.request, FluxGenerationSettings)
        if flux != (budget.rule == PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B):
            raise ValueError("prompt_budget.rule does not match the generator's model family")
        refusal = prompt_budget_route_refusal(budget.rule, client.runtime)
        if refusal is not None:
            raise ValueError(f"{PROMPT_BUDGET_UNSUPPORTED}: {refusal}")
        manifest_sha256, _ = approved_prompt_budget(budget.rule)
        if budget.tokenizer_manifest_sha256 != manifest_sha256:
            raise ValueError("prompt_budget.tokenizer_manifest_sha256 is not the approved manifest")
        if flux:
            from .flux_prompt_tokens import FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS

            if client.request.max_prompt_tokens > FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS:
                raise ValueError(
                    "a FLUX.2 Klein generator's max_prompt_tokens cannot exceed the "
                    f"qualified {FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS}-token ceiling"
                )
        return self


class GeminiGeneratorSettings(GenerationModel):
    """The optional hosted Gemini text-to-image generator (R-223, Q-5).

    It is a cloud generator: enabling it needs ``policy.allow_cloud`` (checked on the
    runtime settings), every call is reserved in its own durable ledger against
    ``max_calls_total`` and one job may use at most ``max_calls_per_job`` calls, and an
    exhausted budget fails the job without any fallback. Retrieved references are never
    sent unless ``cloud_references`` is ``rights_checked``, and then only those whose
    frozen rights grant cloud transfer. Every field is explicit in a profile.
    """

    kind: Literal["gemini"]
    enabled: StrictBool
    model: Literal["gemini-3.1-flash-lite-image"]
    api_key_file: StrictStr
    image_size: GeminiImageSize
    # ``null`` sends no aspect ratio, so the provider chooses it.
    aspect_ratio: GeminiAspectRatio | None
    thinking_level: Literal["minimal", "high"]
    max_calls_per_job: StrictInt = Field(ge=1, le=GEMINI_CALL_BUDGET_SANITY_BOUND)
    max_calls_total: StrictInt = Field(ge=1, le=GEMINI_CALL_BUDGET_SANITY_BOUND)
    call_ledger_path: StrictStr = Field(min_length=1, max_length=512)
    # Explicit safe retries of a rate-limited call (HTTP 429 only); 1 means no retry.
    max_transport_attempts: StrictInt = Field(ge=1, le=3)
    max_concurrent_requests: StrictInt = Field(ge=1, le=6)
    request_timeout_seconds: StrictFloat = Field(gt=0, le=600)
    max_candidate_bytes: StrictInt = Field(ge=1, le=67_108_864)
    max_output_pixels: StrictInt = Field(ge=1, le=268_435_456)
    cloud_references: Literal["forbidden", "rights_checked"]
    # With ``rights_checked``: a reference also needs a retention grant when this is true.
    require_cloud_retention: StrictBool
    max_reference_images: StrictInt = Field(ge=0, le=GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES)
    max_reference_image_bytes: StrictInt = Field(ge=1, le=134_217_728)
    max_total_reference_bytes: StrictInt = Field(ge=1, le=536_870_912)
    # The model's documented input limit in tokens (65,536 for gemini-3.1-flash-lite-image,
    # https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image, 2026-10-10).
    # Gemini publishes no local tokenizer, so the prompt is gated by characters. The gate is a
    # sound upper bound only under ``max_tokens_per_character``, an ASSUMPTION about Gemini's
    # unpublished tokenizer (a SentencePiece-style byte fallback emits at most 4 tokens per
    # code point; the Qwen BPE measures 4.00 for U+17000, the worst case probed in the
    # R3-GEN-TOKENIZER a1 review). It is not a token count; reference images and the
    # response budget are not in it.
    max_input_tokens: StrictInt = Field(ge=1, le=1_048_576)
    max_tokens_per_character: StrictInt = Field(ge=1, le=16)
    max_prompt_characters: StrictInt = Field(ge=1, le=1_048_576)

    @field_validator("api_key_file")
    @classmethod
    def direct_secret_child(cls, value: str) -> str:
        parts = PurePosixPath(value.replace("\\", "/")).parts
        if parts[:1] == (".",):
            parts = parts[1:]
        if len(parts) != 2 or parts[0] != ".secrets" or parts[1] in {".", ".."}:
            raise ValueError("the Gemini generator credential must be a direct .secrets child")
        return value

    @model_validator(mode="after")
    def budgets_and_reference_limits_fit(self) -> Self:
        if self.max_calls_per_job > self.max_calls_total:
            raise ValueError("gemini max_calls_per_job cannot exceed max_calls_total")
        if self.max_total_reference_bytes < self.max_reference_image_bytes:
            raise ValueError("gemini total reference bytes cannot be below one reference")
        if self.max_prompt_characters * self.max_tokens_per_character > self.max_input_tokens:
            raise ValueError(
                "gemini max_prompt_characters times max_tokens_per_character cannot exceed "
                "max_input_tokens"
            )
        return self


AnyGeneratorSettings = Annotated[
    GeneratorSettings | GeminiGeneratorSettings, Field(discriminator="kind")
]


class GenerationPipelineSettings(GenerationModel):
    """The ``generation_pipeline`` block: switch, generator registry and product ``n``."""

    enabled: StrictBool
    # Which host class this profile is; only a ``vast`` profile may enable a vast slot.
    host_class: Literal["local", "vast"]
    default_generator: StrictStr
    generators: dict[StrictStr, AnyGeneratorSettings] = Field(
        min_length=1, max_length=MAX_GENERATORS
    )
    n: ProductCountSettings

    @field_validator("default_generator")
    @classmethod
    def default_generator_id(cls, value: str) -> str:
        if not _valid_generator_id(value):
            raise ValueError("generation_pipeline.default_generator is not a valid generator id")
        return value

    @field_validator("generators")
    @classmethod
    def generator_ids(
        cls, value: dict[str, GeneratorSettings | GeminiGeneratorSettings]
    ) -> dict[str, GeneratorSettings | GeminiGeneratorSettings]:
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
            if (
                isinstance(generator, GeneratorSettings)
                and generator.enabled
                and generator.host_scope == "vast"
                and self.host_class != "vast"
            ):
                raise ValueError(
                    f"generator {name} is Vast-only and this profile is not a Vast host"
                )
            if (
                self.enabled
                and isinstance(generator, GeminiGeneratorSettings)
                and generator.enabled
            ):
                raise ValueError(
                    f"{GEMINI_PIPELINE_UNSUPPORTED}: generator {name} is an enabled Gemini "
                    "generator and the job pipeline cannot drive it yet "
                    "(follow-up R3-GEN-GEMINI-PIPELINE-WIRING); disable it or the pipeline"
                )
        return self

    def select_generator(
        self, generator_id: object = None
    ) -> tuple[str, GeneratorSettings | GeminiGeneratorSettings]:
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
