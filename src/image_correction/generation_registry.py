"""Generator registry and product ``n`` of the generation pipeline (R3 GEN-CONFIG).

``generation_pipeline.generators`` replaces the old single root ``generation`` block. A
request names one generator id or takes ``default_generator``; an unknown or disabled id
is refused and never rerouted to another generator (R-220). The product ``n`` has a
profile default and no product maximum (R-221, decision 278): it is refused only by a
named limit (the request parser bound, a measured deadline feasibility or the job queue).
The per-call ``max_n`` of one generator is the backend batch size that splits a product
``n`` into calls; the remaining calls are queued (decision 282a).
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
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

from .call_limits import CallLimit, fits_within
from .gemini_call_ledger import GEMINI_CALL_LIMIT_STORAGE_BOUND
from .gemini_models import GEMINI_REVIEWED_MODELS, GeminiModelKind, require_reviewed_gemini_model
from .image_generation import (
    MAX_CANDIDATES_PER_JOB,
    FluxGenerationSettings,
    GenerationCall,
    GenerationError,
    GenerationModel,
    json_digest,
    limit_detail,
    normalize_generation,
    parse_size,
    plan_generation_calls,
)
from .image_generation_client import GenerationClientSettings

# The pipeline, its runtime and the tests import both names from this module: the only
# re-exports here (this list is not a star-import surface).
__all__ = ["GenerationCall", "plan_generation_calls"]

# Protocol-bound identifier grammar of a generator id (lowercase ASCII, bounded length);
# the same grammar validates configuration keys and the id a request names.
GENERATOR_ID_PATTERN = r"[a-z0-9][a-z0-9.-]{0,63}"
# ``MAX_CANDIDATES_PER_JOB`` (protocol-bound, ``image_generation``): the request parser bound
# of a job's ``n``, every index the candidate route can name; the job record bound grows with it.
# A larger ``n`` is refused by name (``RequestParserBoundError``), never truncated. It is not a
# product maximum (decision 278).
# Protocol-bound parser bound of ``n.default`` (the same parser bound).
PRODUCT_N_SANITY_BOUND = MAX_CANDIDATES_PER_JOB
# Protocol-bound record codes of why a job runs with its n (decision 929).
CANDIDATE_COUNT_EXPLICIT = "explicit_n"
CANDIDATE_COUNT_DEFAULT = "profile_default"
CANDIDATE_COUNT_REQUIREMENT = "count_requirement"
# Protocol-bound parser bound of a generator's dispatch window (``batch.parallel_calls``),
# the same bound as the client's ``max_concurrent_requests``.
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
# Storage-bound: the generator budgets are Gemini ledger role limits (not a product limit).
GEMINI_CALL_BUDGET_STORAGE_BOUND = GEMINI_CALL_LIMIT_STORAGE_BOUND
# Artifact-bound documented floor: Gemini 3 image input at the default (unspecified) media
# resolution, https://ai.google.dev/gemini-api/docs/media-resolution (fetched 2026-10-15).
GEMINI_DOCUMENTED_DEFAULT_IMAGE_TOKENS = 1120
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
# Protocol-bound grammars of a requested aspect ratio ``W:H`` and size ``WxH`` (four-digit
# terms, like ``image_generation.parse_size``); a generator's own bounds decide what is served.
ASPECT_RATIO_PATTERN = r"[1-9][0-9]{0,3}:[1-9][0-9]{0,3}"
SIZE_PATTERN = r"[1-9][0-9]{0,3}x[1-9][0-9]{0,3}"


LEGACY_GENERATION_MESSAGE = (
    "legacy root generation is refused; migrate the client to "
    "generation_pipeline.generators.<id> (kind, host_scope, client), name "
    "generation_pipeline.default_generator and set generation_pipeline.enabled, "
    "host_class and n.default"
)
# Migration message of the removed profile limit (decision 278).
REMOVED_N_MAX_MESSAGE = (
    "generation_pipeline.n.max is removed (decision 278: no product limit on images per "
    "request); delete it. A request is refused only by a named limit: the request parser bound, "
    "a measured deadline (generators.<id>.batch.seconds_per_call) or the job queue"
)


def _valid_generator_id(value: object) -> bool:
    return (
        isinstance(value, str) and re.fullmatch(GENERATOR_ID_PATTERN, value, re.ASCII) is not None
    )


class RequestParserBoundError(GenerationError):
    """A product ``n`` above the request parser bound of a job; carries both numbers."""

    def __init__(self, requested: int, limit: int) -> None:
        super().__init__(
            "n_exceeds_request_parser_bound",
            400,
            detail=limit_detail("n", requested, limit, what="request parser bound"),
        )
        self.requested, self.limit = requested, limit


class DeadlineInfeasibleError(GenerationError):
    """The measured call time cannot fit ``n`` inside the generation stage deadline."""

    def __init__(self, n: int, estimate_seconds: int, limit_seconds: int) -> None:
        super().__init__(
            "generation_deadline_infeasible",
            400,
            detail=(
                f"n: {n} requested needs about {estimate_seconds} s at the measured call time; "
                f"generation stage limit {limit_seconds} s"
            ),
        )
        self.n, self.estimate_seconds, self.limit_seconds = n, estimate_seconds, limit_seconds


class ProductCountSettings(GenerationModel):
    """Profile default of images per generation request; there is no product maximum."""

    default: StrictInt = Field(ge=1, le=PRODUCT_N_SANITY_BOUND)
    # Decision 929: the n of a job that left n unset and whose trusted ledger has a COUNT
    # requirement; it only raises (the effective n is ``max(default, this)``). Required.
    when_count_requirement: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def refuse_removed_limit(cls, value: object) -> object:
        if isinstance(value, Mapping) and "max" in value:
            raise ValueError(REMOVED_N_MAX_MESSAGE)
        return value

    @model_validator(mode="after")
    def refuse_an_unservable_count_n(self) -> ProductCountSettings:
        # Protocol-bound, not a product cap: the request parser serves at most
        # PRODUCT_N_SANITY_BOUND candidates (the bound ``default`` carries), so a larger count n
        # could never run and is refused at load instead of failing every count job.
        if self.when_count_requirement > PRODUCT_N_SANITY_BOUND:
            raise ValueError("n.when_count_requirement exceeds the request parser bound")
        return self

    def upper_bound(self) -> int:
        """The largest n a job that left n unset can receive (admission checks this one)."""

        return max(self.default, self.when_count_requirement)


# Protocol-bound schema id of the measurement binding digest.
BATCH_MEASUREMENT_BINDING_SCHEMA = "generation_batch_binding_v1"


def batch_measurement_binding(client: GenerationClientSettings) -> str:
    """Digest of what a call time depends on: runtime, endpoint, identity and request.

    The request block holds the per-call ``max_n``, the steps, the size and the guidance.
    Transport limits (timeouts, byte bounds, concurrency) are left out: they bound a call
    without changing how long the backend takes.
    """

    return json_digest(
        {
            "schema": BATCH_MEASUREMENT_BINDING_SCHEMA,
            "runtime": client.runtime,
            "base_url": client.base_url,
            "identity": dict(client.identity),
            "request": client.request.evidence_values(),
        }
    )


class GeneratorBatchSettings(GenerationModel):
    """How one local generator serves a product ``n`` (decisions 281a, 282a).

    The per-call batch size is the client's ``request.max_n`` (qualification-bound);
    ``status`` says whether it and ``seconds_per_call`` come from a live measurement
    (``scripts/generation_batch_measure.py``), whose record digest is
    ``measurement_sha256``; the record's ``measured_binding_sha256``
    (``batch_measurement_binding``) must equal the generator's current runtime, endpoint,
    identity and request, so a measurement goes stale with the backend it timed (review
    P3-e) and the profile is refused until it is measured again. ``parallel_calls`` is
    how many calls of one job are in flight at once (1 on one GPU, where the calls wait
    for the same lease; more when the endpoint serves calls on several GPUs or
    micro-batches them). ``seconds_per_call`` is the
    measured time of one full call; only a measured value may refuse a request
    (``generation_deadline_infeasible``), so a provisional profile never refuses by guess.
    """

    status: Literal["provisional", "measured"]
    measurement_sha256: StrictStr | None = Field(pattern=r"^[0-9a-f]{64}$")
    measured_binding_sha256: StrictStr | None = Field(pattern=r"^[0-9a-f]{64}$")
    parallel_calls: StrictInt = Field(ge=1)
    seconds_per_call: StrictFloat | None = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generator batch must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def measurement_binds_the_values(self) -> Self:
        if (self.status == "measured") != (self.measurement_sha256 is not None):
            raise ValueError("batch.measurement_sha256 is required exactly when status is measured")
        if (self.status == "measured") != (self.measured_binding_sha256 is not None):
            raise ValueError(
                "batch.measured_binding_sha256 is required exactly when status is measured"
            )
        if self.seconds_per_call is not None and self.status != "measured":
            raise ValueError("batch.seconds_per_call needs status measured (never a guess)")
        return self


class GeneratorOutputGeometrySettings(GenerationModel):
    """The output geometry one local generator serves per request (R3-REQUEST-V2, Q3).

    ``aspect_sizes`` maps each aspect ratio a request may name (``W:H`` in lowest terms) to
    the ``WxH`` size sent for it, which must have exactly that ratio (no rounding tolerance);
    ``default_aspect_ratio`` (one of its keys) is served when a request names neither an
    aspect ratio nor a size. The generator checks every size against its own request bounds
    and the measured capacity (``size_exceeds_measured_capacity``).
    """

    default_aspect_ratio: Annotated[StrictStr, Field(pattern=f"^{ASPECT_RATIO_PATTERN}$")]
    aspect_sizes: dict[
        Annotated[StrictStr, Field(pattern=f"^{ASPECT_RATIO_PATTERN}$")],
        Annotated[StrictStr, Field(pattern=f"^{SIZE_PATTERN}$")],
    ] = Field(min_length=1)

    @model_validator(mode="after")
    def sizes_have_their_exact_ratio(self) -> Self:
        for ratio, size in self.aspect_sizes.items():
            ratio_width, ratio_height = (int(term) for term in ratio.split(":"))
            if math.gcd(ratio_width, ratio_height) != 1:
                raise ValueError(f"output_geometry aspect ratio {ratio} is not in lowest terms")
            width, height = parse_size(size)
            if width * ratio_height != height * ratio_width:
                raise ValueError(f"output_geometry size {size} is not exactly {ratio}")
        if self.default_aspect_ratio not in self.aspect_sizes:
            raise ValueError("output_geometry.default_aspect_ratio must be a key of aspect_sizes")
        return self

    def default_size(self) -> str:
        return self.aspect_sizes[self.default_aspect_ratio]


def size_exceeds_measured_capacity(generator: GeneratorSettings, size: str) -> bool:
    """Whether ``size`` has more pixels than the measured ``request.size``.

    A measured ``seconds_per_call`` was timed at ``client.request.size``; it bounds the call
    time of a size with at most as many pixels, so the deadline feasibility check stays an
    upper bound. A provisional batch has no measured time to protect.
    """

    client, batch = generator.client, generator.batch
    if client is None or batch is None or batch.status != "measured":
        return False
    width, height = parse_size(size)
    measured_width, measured_height = parse_size(client.request.size)
    return width * height > measured_width * measured_height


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
    tokenizer_path: StrictStr = Field(min_length=1)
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
    # Required exactly when ``client`` is defined (a reserved slot has no endpoint to batch).
    batch: GeneratorBatchSettings | None = None
    # Required exactly when ``client`` is defined: what a request's geometry is served as.
    output_geometry: GeneratorOutputGeometrySettings | None = None

    @property
    def enabled(self) -> bool:
        """Usable only with a defined client whose generation policy is not ``disabled``."""

        return self.client is not None and self.client.request.mode != "disabled"

    @model_validator(mode="after")
    def batch_binds_the_client(self) -> Self:
        if (self.client is None) != (self.batch is None):
            raise ValueError("generator batch is required exactly when client is defined")
        if (
            self.client is not None
            and self.batch is not None
            and self.batch.parallel_calls > self.client.max_concurrent_requests
        ):
            raise ValueError("batch.parallel_calls cannot exceed client.max_concurrent_requests")
        if (
            self.client is not None
            and self.batch is not None
            and self.batch.measured_binding_sha256 is not None
            and self.batch.measured_binding_sha256 != batch_measurement_binding(self.client)
        ):
            raise ValueError(
                "batch.measured_binding_sha256 does not bind this generator's runtime, endpoint, "
                "identity and request; measure it again (scripts/generation_batch_measure.py)"
            )
        return self

    @model_validator(mode="after")
    def output_geometry_fits_the_client(self) -> Self:
        """Every served size passes the client's request bounds and the measured capacity."""

        client, geometry = self.client, self.output_geometry
        if (client is None) != (geometry is None):
            raise ValueError("generator output_geometry is required exactly when client is defined")
        if client is None or geometry is None:
            return self
        for ratio, size in geometry.aspect_sizes.items():
            try:
                normalize_generation({"prompt": "geometry-check", "size": size}, client.request)
            except GenerationError as error:
                raise ValueError(
                    f"output_geometry {ratio} size {size} is outside the generator's request "
                    f"bounds ({error.code}{': ' + error.detail if error.detail else ''})"
                ) from None
            if size_exceeds_measured_capacity(self, size):
                raise ValueError(
                    f"output_geometry {ratio} size {size} has more pixels than the measured "
                    f"request.size {client.request.size}"
                )
        return self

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
    # Valid iff approved AND reviewed as an image model (checked on the runtime settings).
    model: StrictStr
    api_key_file: StrictStr
    image_size: GeminiImageSize
    # The default when a request names no aspect ratio; ``null`` sends none, so the provider
    # chooses it. A non-null default must be one of ``allowed_aspect_ratios``.
    aspect_ratio: GeminiAspectRatio | None
    # The aspect ratios a request may name (wire values, no duplicates); empty refuses all.
    allowed_aspect_ratios: tuple[GeminiAspectRatio, ...]
    thinking_level: Literal["minimal", "high"]
    # Paid-call limits are the administrator's values (decisions 315, 457): an integer, or an
    # explicit ``null`` for no limit (the ledger still counts every call; absent is refused).
    max_calls_per_job: CallLimit
    max_calls_total: CallLimit
    call_ledger_path: StrictStr = Field(min_length=1)
    # Explicit safe retries of a rate-limited call (HTTP 429 only); 1 means no retry.
    max_transport_attempts: StrictInt = Field(ge=1, le=GEMINI_CALL_BUDGET_STORAGE_BOUND)
    max_concurrent_requests: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Decision 479: whether the SDK client honours HTTP(S)_PROXY, SSL_CERT_FILE and similar. False
    # ignores them and pins the certifi CA bundle; true applies them (a proxy or custom CA can see
    # the traffic). Required, no default; the origin pin and the redirect refusal hold for both.
    trust_env: StrictBool
    max_candidate_bytes: StrictInt = Field(ge=1)
    max_output_pixels: StrictInt = Field(ge=1)
    cloud_references: Literal["forbidden", "rights_checked"]
    # With ``rights_checked``: a reference also needs a retention grant when this is true.
    require_cloud_retention: StrictBool
    max_reference_images: StrictInt = Field(ge=0, le=GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES)
    max_reference_image_bytes: StrictInt = Field(ge=1)
    max_total_reference_bytes: StrictInt = Field(ge=1)
    # The model's documented input limit in tokens (65,536 for gemini-3.1-flash-lite-image,
    # https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite-image, 2026-10-10).
    # Gemini publishes no local tokenizer, so the prompt is gated by characters. The gate is a
    # sound upper bound only under ``max_tokens_per_character``, an ASSUMPTION about Gemini's
    # unpublished tokenizer (a SentencePiece-style byte fallback emits at most 4 tokens per
    # code point; the Qwen BPE measures 4.00 for U+17000, the worst case probed in the
    # R3-GEN-TOKENIZER a1 review). It is not a token count. Admission adds the sent reference
    # images (``max_tokens_per_reference_image``); the response budget is not in it. No source
    # ceiling (decision 315): the window belongs to the chosen model, and a model with a larger
    # one is a different profile value, not a source edit.
    max_input_tokens: StrictInt = Field(ge=1)
    max_tokens_per_character: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    # Tokens one sent reference image may cost at admission, an ASSUMPTION (PM decision under
    # decision 369): no exact rule is published for this model. Gemini 3 images are
    # "approximate" 1120 tokens at the default media resolution and 2240 at ultra_high
    # (https://ai.google.dev/gemini-api/docs/media-resolution); the generic rule is 258 tokens
    # per 768x768 tile (https://ai.google.dev/gemini-api/docs/tokens); both fetched 2026-10-15.
    # Admission refuses, never trims, when the prompt bound plus the references exceed
    # max_input_tokens; a value below the documented default is refused.
    max_tokens_per_reference_image: StrictInt = Field(ge=1)

    @field_validator("api_key_file")
    @classmethod
    def direct_secret_child(cls, value: str) -> str:
        parts = PurePosixPath(value.replace("\\", "/")).parts
        if parts[:1] == (".",):
            parts = parts[1:]
        if len(parts) != 2 or parts[0] != ".secrets" or parts[1] in {".", ".."}:
            raise ValueError("the Gemini generator credential must be a direct .secrets child")
        return value

    @field_validator("model")
    @classmethod
    def require_reviewed_image_model(cls, value: str) -> str:
        require_reviewed_gemini_model(
            value,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.IMAGE,
            what="Gemini generator model",
        )
        return value

    @model_validator(mode="after")
    def budgets_and_reference_limits_fit(self) -> Self:
        if len(set(self.allowed_aspect_ratios)) != len(self.allowed_aspect_ratios):
            raise ValueError("gemini allowed_aspect_ratios has a duplicate")
        if self.aspect_ratio is not None and self.aspect_ratio not in self.allowed_aspect_ratios:
            raise ValueError("gemini aspect_ratio must be one of allowed_aspect_ratios")
        if not fits_within(self.max_calls_per_job, self.max_calls_total):
            raise ValueError("gemini max_calls_per_job cannot exceed max_calls_total")
        if self.max_total_reference_bytes < self.max_reference_image_bytes:
            raise ValueError("gemini total reference bytes cannot be below one reference")
        if self.max_prompt_characters * self.max_tokens_per_character > self.max_input_tokens:
            raise ValueError(
                "gemini max_prompt_characters times max_tokens_per_character cannot exceed "
                "max_input_tokens"
            )
        if self.max_tokens_per_reference_image < GEMINI_DOCUMENTED_DEFAULT_IMAGE_TOKENS:
            raise ValueError(
                "gemini max_tokens_per_reference_image cannot be below the documented default "
                f"of {GEMINI_DOCUMENTED_DEFAULT_IMAGE_TOKENS} tokens per image"
            )
        return self


class OpenAIImageGeneratorSettings(GenerationModel):
    """The optional hosted OpenAI generator. Its service is the profile's ``openai_image`` block.

    The block owns the model, the paid window, the limits and the credential, and an editor route
    of the same profile shares them. No reference is sent, because the endpoint documents none for
    text-to-image, and a request seed is refused, because the endpoint takes none.
    """

    kind: Literal["openai_image"]
    enabled: StrictBool
    # Which reviewed prompt-writing template serves this generator.
    enhancer_family: Literal["flux2", "qwen_image", "gemini"]
    # The sizes a request may ask for. The default one is ``openai_image.size``.
    output_geometry: GeneratorOutputGeometrySettings


# The generators that run at a provider: no local GPU slot, no request seed, cloud consent.
HostedGeneratorSettings = GeminiGeneratorSettings | OpenAIImageGeneratorSettings
AnyGeneratorSettings = Annotated[
    GeneratorSettings | HostedGeneratorSettings, Field(discriminator="kind")
]


class GenerationPipelineSettings(GenerationModel):
    """The ``generation_pipeline`` block: switch, generator registry and product ``n``."""

    enabled: StrictBool
    # Which host class this profile is; only a ``vast`` profile may enable a vast slot.
    host_class: Literal["local", "vast"]
    default_generator: StrictStr
    generators: dict[StrictStr, AnyGeneratorSettings] = Field(min_length=1)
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
        cls, value: dict[str, GeneratorSettings | HostedGeneratorSettings]
    ) -> dict[str, GeneratorSettings | HostedGeneratorSettings]:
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
        return self

    def select_generator(
        self, generator_id: object = None
    ) -> tuple[str, GeneratorSettings | HostedGeneratorSettings]:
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
        """Return the product ``n`` (the profile default when absent) or refuse it.

        Only named limits refuse: a malformed value and the request parser bound. There is no
        profile maximum (decision 278).
        """

        if n is None:
            return self.n.default
        if type(n) is not int or n < 1:
            raise GenerationError("inference_setting_out_of_bounds", 400)
        if n > MAX_CANDIDATES_PER_JOB:
            raise RequestParserBoundError(n, MAX_CANDIDATES_PER_JOB)
        return n

    def resolve_count_bound(self, n: object = None) -> int:
        """The largest n the job may run with: an explicit n as sent, else the profile's
        count-conditional upper bound (decision 929). Refusals as :meth:`resolve_count`."""

        if n is not None:
            return self.resolve_count(n)
        return self.resolve_count(self.n.upper_bound())

    def candidate_count(self, n: object, *, count_requirement: bool) -> tuple[int, str]:
        """The effective n after the trusted ledger and its reason (decision 929).

        An explicit n is never raised; an unset n takes ``when_count_requirement`` only when it
        is larger than the default and the ledger has a COUNT requirement.
        """

        if n is not None:
            return self.resolve_count(n), CANDIDATE_COUNT_EXPLICIT
        if count_requirement and self.n.when_count_requirement > self.n.default:
            return self.resolve_count(self.n.when_count_requirement), CANDIDATE_COUNT_REQUIREMENT
        return self.resolve_count(None), CANDIDATE_COUNT_DEFAULT


def check_deadline_feasible(
    generator: GeneratorSettings | HostedGeneratorSettings,
    n: int,
    calls: int,
    generation_seconds: int,
) -> None:
    """Refuse ``n`` whose measured time cannot fit the generation stage (feasibility).

    Only a measured ``seconds_per_call`` refuses: ``ceil(calls / parallel_calls)`` waves of
    one call each must fit inside ``generation_seconds``. Without a measurement nothing is
    refused here; a run that overruns ends ``n_incomplete`` and never passes.
    """

    if not isinstance(generator, GeneratorSettings) or generator.batch is None:
        return
    seconds = generator.batch.seconds_per_call
    if seconds is None:
        return
    waves = -(-calls // generator.batch.parallel_calls)
    estimate = waves * seconds
    if estimate > generation_seconds:
        raise DeadlineInfeasibleError(n, math.ceil(estimate), generation_seconds)
