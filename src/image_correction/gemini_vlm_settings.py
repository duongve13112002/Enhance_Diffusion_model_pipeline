"""Explicit configuration of the Gemini VLM provider (decisions 450, 454, 456, 457, 458, 475).

``gemini_vlm`` is a metered, third-party VLM provider next to the Claude Haiku arm. Every choice in
it is a profile value (decisions 315, 457): the model, the credential file, which stages may call
it, whether images leave the host, each call cap (an integer or an explicit ``null``), the rolling
day length, the pre-registered job list that opens the window, the monthly USD credit and the
price rows. An absent field is refused; nothing here reads a file, a credential or the network.

The block is optional on the runtime settings and absent from every committed profile, so Gemini is
off wherever a profile does not declare it. The legacy ``GeminiSettings`` block, the planner and
the diagnostic arm are unrelated to it and keep their own ledgers.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Annotated, ClassVar, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from image_correction.call_limits import CallLimit, fits_within
from image_correction.claude_settings import ArmLimits, normalized_ledger_path
from image_correction.concept_selection_schema import GEMINI_EDIT_CONCEPT_STAGE
from image_correction.image_transfer import ImageTransferSettings
from image_correction.sqlite_driver import SqlitePolicy

# Protocol-bound: stage names the ledger records and the manifest binds (``granted_roles`` of the
# shared ``ArmLimits``). Each adopting step (S1 to S6, decision 475) extends the tuple.
GeminiVlmStage = Literal[
    "concept_select",
    "edit_planner",
    "edit_verifier",
    "audit",
    "count",
    "prompt_enhancement",
    "reference_judge",
    "reference_verify",
    "model_memory",
    "sam_concept",
    "reader",
    "edit_concept_select",
    "generation_verifier",
    "mark_inventory",
]
GEMINI_VLM_STAGES: Final[tuple[GeminiVlmStage, ...]] = (
    "concept_select",
    "edit_planner",
    "edit_verifier",
    "audit",
    "count",
    "prompt_enhancement",
    "reference_judge",
    "reference_verify",
    "model_memory",
    "sam_concept",
    "reader",
    GEMINI_EDIT_CONCEPT_STAGE,
    "generation_verifier",
    "mark_inventory",
)
# Protocol-bound: the manifest job mode a stage's jobs are registered under (route A runs on
# generation jobs; the edit planner and the post-edit verifier run on edit jobs, decision 526).
# A stage that adopts the provider names its mode here.
GEMINI_EDIT_PLANNER_STAGE: Final = "edit_planner"
GEMINI_EDIT_VERIFIER_STAGE: Final = "edit_verifier"
# Decision 555: the observation-first audit of an edit job; it authors the plan, never attests.
GEMINI_AUDIT_STAGE: Final = "audit"
# Decision 555 (1A). The count readers are called only by the correction (edit) production and the
# prompt enhancer only by the generation pipeline, so each admits that one mode (a mode no caller
# uses would only widen the allowlist). The auto-reference planning judges run only in an edit job
# (the correction stage); generation retrieval freezes local bundles, so no generation judge
# exists. The pinned manifest still has to register the exact ``(mode, original prompt)`` pair.
GEMINI_COUNT_STAGE: Final = "count"
GEMINI_ENHANCEMENT_STAGE: Final = "prompt_enhancement"
GEMINI_REFERENCE_JUDGE_STAGE: Final = "reference_judge"
# Decision 555 (1B). The generation reference verifier and the model-memory confirmers run only in
# the generation pipeline (mode ``generate``); the sam count route's English-concept call runs in
# the correction production (mode ``edit``). Each is its own stage, so its calls, limit and receipts
# are never mixed with the count reader's or another stage's.
GEMINI_REFERENCE_VERIFY_STAGE: Final = "reference_verify"
GEMINI_MODEL_MEMORY_STAGE: Final = "model_memory"
GEMINI_SAM_CONCEPT_STAGE: Final = "sam_concept"
# Decision 589: the independent language reader of ``language_fields`` on Gemini. Its own stage
# (calls, limit and receipts apart from the audit's); it reads the planner's checked items in a
# generation job (the trusted judge) and in an edit job, so it admits both manifest modes and each
# call is admitted under the mode the pinned manifest registers its prompt for.
GEMINI_READER_STAGE: Final = "reader"
# Decision 1214: the verifier of a generated candidate. It runs on generation jobs only and is not
# the edit verifier's stage: an edit window (decision 526) never admits or pays for its calls.
GEMINI_GENERATION_VERIFIER_STAGE: Final = "generation_verifier"
# Decision 1214: the non-text source-mark inventory and its compare call, in an edit job only.
GEMINI_MARK_INVENTORY_STAGE: Final = "mark_inventory"
GEMINI_VLM_STAGE_MODE_SETS: Final[Mapping[str, frozenset[str]]] = {
    "concept_select": frozenset({"generate"}),
    GEMINI_EDIT_CONCEPT_STAGE: frozenset({"edit"}),
    GEMINI_EDIT_PLANNER_STAGE: frozenset({"edit"}),
    GEMINI_EDIT_VERIFIER_STAGE: frozenset({"edit"}),
    GEMINI_AUDIT_STAGE: frozenset({"edit"}),
    GEMINI_COUNT_STAGE: frozenset({"edit"}),
    GEMINI_ENHANCEMENT_STAGE: frozenset({"generate"}),
    GEMINI_REFERENCE_JUDGE_STAGE: frozenset({"edit"}),
    GEMINI_REFERENCE_VERIFY_STAGE: frozenset({"generate"}),
    GEMINI_MODEL_MEMORY_STAGE: frozenset({"generate"}),
    GEMINI_SAM_CONCEPT_STAGE: frozenset({"edit"}),
    GEMINI_READER_STAGE: frozenset({"generate", "edit"}),
    GEMINI_GENERATION_VERIFIER_STAGE: frozenset({"generate"}),
    GEMINI_MARK_INVENTORY_STAGE: frozenset({"edit"}),
}
# The mode of a single-mode stage (the stages that predate mode sets); a stage with two modes has
# no entry, so a caller that never states a mode for it is refused rather than guessed.
GEMINI_VLM_STAGE_MODES: Final[Mapping[str, str]] = {
    stage: next(iter(modes))
    for stage, modes in GEMINI_VLM_STAGE_MODE_SETS.items()
    if len(modes) == 1
}
# Protocol-bound shapes: a window label, the decision number, a calendar month and a model id.
GEMINI_VLM_ARM_ID: Final = re.compile(r"[a-z0-9_-]{3,64}")
GEMINI_VLM_DECISION: Final = re.compile(r"[0-9]{1,6}")
GEMINI_VLM_MONTH: Final = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
GEMINI_VLM_MODEL_ID: Final = re.compile(r"gemini-[a-z0-9.-]{3,64}")
# Safety-bound (data boundary): the block states that prompts and images go to a third party, and
# no other value exists, so a profile cannot describe a Gemini call as local.
GEMINI_VLM_DATA_BOUNDARY: Final = "third_party"
# Artifact-bound: the SDK revision the adapter was verified against, held here (SDK-free) so a
# route identity can name it without importing the SDK; the provider re-exports both.
GEMINI_VLM_SDK_VERSION: Final = "2.23.0"
GEMINI_VLM_RUNTIME_REVISION: Final = f"google-genai-{GEMINI_VLM_SDK_VERSION}"
# Artifact-bound: the rolling day cutoff ``now - day_window_seconds`` is a float compared with the
# REAL ``reserved_at`` column, so the integer is converted to a double and an int above 2**1023
# would raise OverflowError at the call. The bound only keeps that conversion in range; it is not
# the SQLite INTEGER limit and clamps no deployment value (2**62 s is unreachable).
_DAY_WINDOW_BOUND: Final = 2**62


class GeminiVlmError(ValueError):
    """A Gemini VLM profile value or call bound is unusable; the call fails closed."""


class GeminiVlmModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )
    # Settings that may be absent because they belong to one stage only (the block says when).
    stage_only_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        required = set(cls.model_fields) - cls.stage_only_fields
        if isinstance(value, Mapping) and required.difference(value):
            raise ValueError("gemini_vlm must declare every setting explicitly")
        return value


def _child_of(value: str, directory: str, *, depth: int | None = None) -> None:
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] != directory
        or ":" in value
        or (depth is not None and len(path.parts) != depth)
    ):
        raise ValueError(f"gemini_vlm path must be a relative child of {directory}")


def _usd_amount(value: object, *, positive: bool = False) -> float:
    """A finite USD number, not negative (and above zero when ``positive``); bools and strings
    are refused."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("gemini_vlm USD amounts must be numbers")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("gemini_vlm USD amounts must be finite and not negative") from None
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise ValueError(
            "gemini_vlm USD prices must be finite and above zero"
            if positive
            else "gemini_vlm USD amounts must be finite and not negative"
        )
    return number


class GeminiUsdTier(GeminiVlmModel):
    """USD per million tokens of one prompt-length tier; thinking tokens bill as ``output``."""

    input: float
    # Cached input tokens; they never cost more than fresh ones, so the bound prices every input
    # token at ``input`` and this row is used only to settle a call whose usage reports a cache.
    cached_input: float
    output: float

    @field_validator("input", "output", mode="before")
    @classmethod
    def price(cls, value: object) -> float:
        # A zero price would make a call free in the guard, so a row must name a real price.
        return _usd_amount(value, positive=True)

    @field_validator("cached_input", mode="before")
    @classmethod
    def cached_price(cls, value: object) -> float:
        return _usd_amount(value)

    @model_validator(mode="after")
    def cache_not_dearer(self) -> Self:
        if self.cached_input > self.input:
            raise ValueError("gemini_vlm cached_input cannot cost more than input")
        return self


class GeminiUsdLongPromptTier(GeminiUsdTier):
    # Prompts over this many tokens pay these prices.
    over_prompt_tokens: StrictInt = Field(ge=1)


class GeminiUsdModelPrice(GeminiVlmModel):
    standard: GeminiUsdTier
    long_prompt: GeminiUsdLongPromptTier | None


class GeminiUsdBudget(GeminiVlmModel):
    """Monthly USD guard of every Gemini VLM call (shares ``evaluate_usd`` with Claude)."""

    # IANA zone whose calendar fixes the month and day boundaries.
    time_zone: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$")
    # ``even_daily`` caps each day at an even share of the credit left; ``off`` keeps the hard cap.
    pacing: Literal["off", "even_daily"]
    # Calendar month ``YYYY-MM`` -> credit in USD, or an explicit ``null`` for no USD cap that
    # month (decisions 315, 457; spend is still counted); a month that is absent refuses every call.
    monthly_credit_usd: dict[str, float | None]
    # Model id -> price row; an enabled model without a row is a setup error. The prices are the
    # administrator's: nothing here fetches or invents one.
    prices_usd_per_mtok: dict[str, GeminiUsdModelPrice]

    @field_validator("monthly_credit_usd", mode="before")
    @classmethod
    def credit(cls, value: object) -> dict[str, float | None]:
        if not isinstance(value, Mapping):
            raise ValueError("gemini_vlm monthly credit must be a mapping")
        result: dict[str, float | None] = {}
        for month, amount in value.items():
            if not isinstance(month, str) or not GEMINI_VLM_MONTH.fullmatch(month):
                raise ValueError("gemini_vlm monthly credit keys must be YYYY-MM")
            result[month] = None if amount is None else _usd_amount(amount)
        return result

    @field_validator("prices_usd_per_mtok")
    @classmethod
    def price_model_ids(
        cls, value: dict[str, GeminiUsdModelPrice]
    ) -> dict[str, GeminiUsdModelPrice]:
        if any(not GEMINI_VLM_MODEL_ID.fullmatch(model) for model in value):
            raise ValueError("gemini_vlm price table keys must be Gemini model ids")
        return value


class GeminiVlmImages(GeminiVlmModel):
    """Image transfer of the provider; present exactly when ``send_images`` is on."""

    # The bound every image is fitted to before it leaves the host (image_transfer module).
    image_transfer: ImageTransferSettings
    # Images one call may carry; also bounded by the reviewed model's request capacity.
    max_images_per_call: StrictInt = Field(ge=1)
    # Conservative per-image input-token bound the USD worst case charges for every image.
    image_tokens_upper: StrictInt = Field(ge=1)


class GeminiVlmTransport(GeminiVlmModel):
    """How the SDK client reaches Google (decision 479).

    ``trust_env`` true lets the client honour the standard proxy and CA environment variables
    (``HTTPS_PROXY``, ``SSL_CERT_FILE``, ...); a proxy or custom CA can then see the traffic, so it
    is for a proxy the administrator trusts. False keeps the environment out and pins the certifi
    CA bundle. The Google origin pin and the redirect refusal hold either way.

    ``max_retries`` is how often one call may be sent again after an explicit rate-limit reply
    (HTTP 429); 0 sends each call once. Every attempt is reserved before the first send and weighs
    one call in every cap. ``max_retry_after_seconds`` is the longest wait the provider may ask
    for: longer advice ends the call instead of being cut short.
    """

    trust_env: StrictBool
    max_retries: StrictInt = Field(ge=0)
    max_retry_after_seconds: StrictFloat = Field(gt=0.0)


class GeminiVlmWindow(GeminiVlmModel):
    """The authorized window: only pre-registered jobs may call (decisions 412, 456).

    ``authorizing_decision`` names the user decision that granted the calls; the ledger keys the
    window on it. ``max_window_calls`` is the call limit of the whole window (an integer or an
    explicit ``null``). The manifest and its digest bind the registered jobs and the limits in
    force, so raising a limit needs a new manifest and a new pinned digest, not a profile edit.
    """

    authorizing_decision: StrictStr
    arm_id: StrictStr
    max_window_calls: CallLimit
    job_manifest_path: StrictStr
    job_manifest_sha256: StrictStr

    @model_validator(mode="after")
    def shapes(self) -> Self:
        if not GEMINI_VLM_DECISION.fullmatch(self.authorizing_decision):
            raise ValueError("gemini_vlm.window.authorizing_decision is not a decision number")
        if not GEMINI_VLM_ARM_ID.fullmatch(self.arm_id):
            raise ValueError("gemini_vlm.window.arm_id is not a valid window id")
        _child_of(self.job_manifest_path, "configs")
        if not re.fullmatch(r"[0-9a-f]{64}", self.job_manifest_sha256):
            raise ValueError("gemini_vlm.window.job_manifest_sha256 is invalid")
        return self


class GeminiVlmLedgerSettings(GeminiVlmModel):
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: str
    sqlite_accepted_risk: str | None
    path: str = Field(min_length=1)
    busy_timeout_ms: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def valid_ledger(self) -> Self:
        self.sqlite_policy()
        # The ledger is runtime state: ``runs`` or ``.tmp``, never ``configs`` or the tree.
        parts = PurePosixPath(self.path.replace("\\", "/")).parts
        if not parts or parts[0] not in {"runs", ".tmp"}:
            raise ValueError("gemini_vlm.ledger.path must be under runs or .tmp")
        _child_of(self.path, parts[0])
        return self

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )


class GeminiEditPlannerSettings(GeminiVlmModel):
    """The choices of the ``edit_planner`` stage (decision 526), declared when it is listed."""

    # Protocol-bound: the merged service repairs a reply at most once. A repair is a separate
    # call: it reserves its own place in the window before dispatch.
    repair_attempts: StrictInt

    @field_validator("repair_attempts")
    @classmethod
    def at_most_one_repair(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("gemini_vlm.edit_planner.repair_attempts is 0 or 1")
        return value


class GeminiVlmSettings(GeminiVlmModel):
    """The Gemini VLM provider block; every value is the administrator's (decisions 315, 457)."""

    stage_only_fields: ClassVar[frozenset[str]] = frozenset({"edit_planner"})

    enabled: StrictBool
    # Valid iff approved (``gemini.approved_models``), reviewed as a text model and priced; the
    # runtime settings check all three.
    model: StrictStr = Field(pattern=r"^gemini-[a-z0-9.-]{3,64}$")
    api_key_file: str = Field(min_length=1, repr=False)
    data_boundary: Literal["third_party"]
    # The stages that may call this provider; each needs its own step to adopt it.
    stages: Annotated[tuple[GeminiVlmStage, ...], Field(min_length=1)]
    # Images leave the host only when this is true (decision 458), and then ``images`` is declared.
    send_images: StrictBool
    images: GeminiVlmImages | None
    # Wire request (A2). Seconds one call may wait (the stage's deadline can shorten it), the
    # largest reply accepted, the output-token cap, the thinking effort (``null``: the model's
    # default), the bound on thinking tokens the USD guard prices beside ``max_output_tokens`` (the
    # API bills thinking as output) and the sampling temperature (``null``: the API default).
    timeout_seconds: StrictFloat = Field(gt=0.0)
    max_response_bytes: StrictInt = Field(ge=1)
    max_output_tokens: StrictInt = Field(ge=1)
    thinking_level: Literal["minimal", "low", "medium", "high"] | None
    thinking_tokens_upper: StrictInt = Field(ge=0)
    # The API accepts 0 to 2 (the planner's bound for the same request field).
    sampling_temperature: StrictFloat | None = Field(ge=0.0, le=2.0)
    max_calls_per_job: CallLimit
    max_calls_per_day: CallLimit
    max_calls_per_key_per_day: CallLimit
    # Call limit per stage in the rolling day window; ``null`` is unlimited (every call is still
    # counted). Like ``role_limits`` it is a call-limit mapping, so an empty YAML value is refused.
    stage_limits: dict[GeminiVlmStage, CallLimit]
    # The stop after this many recorded API errors in the day window.
    max_api_errors: StrictInt = Field(ge=1)
    # Length of the rolling "per day" window (seconds); the upper bound is the float-conversion
    # range of ``_DAY_WINDOW_BOUND`` above, not a policy ceiling.
    day_window_seconds: StrictInt = Field(ge=1, le=_DAY_WINDOW_BOUND)
    transport: GeminiVlmTransport
    window: GeminiVlmWindow
    usd: GeminiUsdBudget
    ledger: GeminiVlmLedgerSettings
    # Declared exactly when the stage ``edit_planner`` is listed (the key would otherwise be
    # silently inert); absent from a route-A-only block.
    edit_planner: GeminiEditPlannerSettings | None = None

    @field_validator("api_key_file")
    @classmethod
    def direct_secret(cls, value: str) -> str:
        _child_of(value, ".secrets", depth=2)
        return value

    @field_validator("stages")
    @classmethod
    def stage_list(cls, value: tuple[GeminiVlmStage, ...]) -> tuple[GeminiVlmStage, ...]:
        if len(set(value)) != len(value):
            raise ValueError("gemini_vlm.stages must not repeat a stage")
        return value

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (self.images is not None) != self.send_images:
            raise ValueError("gemini_vlm.images is declared exactly when send_images is on")
        if not fits_within(self.max_calls_per_day, self.max_calls_per_key_per_day):
            raise ValueError("gemini_vlm per-day share cannot exceed the per-key day ceiling")
        if not fits_within(self.max_calls_per_job, self.max_calls_per_day):
            raise ValueError("gemini_vlm per-job cap cannot exceed the per-day cap")
        if set(self.stage_limits) != set(self.stages):
            # Every listed stage states its own limit (an explicit null is unlimited); a limit for
            # a stage the window does not grant would be silently inert.
            raise ValueError("gemini_vlm.stage_limits names exactly the listed stages")
        for stage in self.stages:
            if not fits_within(self.stage_limits[stage], self.max_calls_per_day):
                raise ValueError("gemini_vlm stage limit cannot exceed the per-day cap")
        # A call reserves all its attempts at once, so a cap below them would refuse every call.
        # The day caps hold them too: the per-job cap fits inside them.
        attempts = self.attempts_per_call
        caps = (self.max_calls_per_job, self.window.max_window_calls, self.max_api_errors)
        if any(not fits_within(attempts, cap) for cap in (*caps, *self.stage_limits.values())):
            raise ValueError(
                "gemini_vlm.transport.max_retries needs room for one call and its retries in "
                "max_calls_per_job, window.max_window_calls, every stage limit and max_api_errors"
            )
        if self.model not in self.usd.prices_usd_per_mtok:
            raise ValueError("gemini_vlm model has no USD price row")
        if (self.edit_planner is not None) != (GEMINI_EDIT_PLANNER_STAGE in self.stages):
            raise ValueError(
                "gemini_vlm.edit_planner is declared exactly when the stage edit_planner is listed"
            )
        if self.edit_planner is not None:
            # One planning call, its repair and (when listed) the verification of the same job.
            needed = 1 + self.edit_planner.repair_attempts
            needed += 1 if GEMINI_EDIT_VERIFIER_STAGE in self.stages else 0
            if not fits_within(needed * attempts, self.max_calls_per_job):
                raise ValueError(
                    "gemini_vlm.max_calls_per_job cannot hold the edit planning call, its repair "
                    "and the verification"
                )
        return self

    @property
    def attempts_per_call(self) -> int:
        """The ledger rows one call reserves: its first attempt and its possible retries."""

        return 1 + self.transport.max_retries

    def stage_limit(self, stage: str) -> int | None:
        """The day-window limit of ``stage``; an unknown stage is refused."""

        if stage not in GEMINI_VLM_STAGES or stage not in self.stages:
            raise GeminiVlmError("gemini_vlm stage is not enabled")
        return self.stage_limits[stage]

    def arm_limits(self) -> ArmLimits:
        """The call-limit table the pre-registered manifest must bind (shared ``ArmLimits``)."""

        return ArmLimits(
            window_calls=self.window.max_window_calls,
            calls_per_job=self.max_calls_per_job,
            calls_per_day=self.max_calls_per_day,
            calls_per_key_per_day=self.max_calls_per_key_per_day,
            ledger_path=normalized_ledger_path(self.ledger.path),
            granted_roles=tuple(sorted(self.stages)),
        )


__all__ = [
    "GEMINI_AUDIT_STAGE",
    "GEMINI_COUNT_STAGE",
    "GEMINI_EDIT_PLANNER_STAGE",
    "GEMINI_EDIT_VERIFIER_STAGE",
    "GEMINI_ENHANCEMENT_STAGE",
    "GEMINI_GENERATION_VERIFIER_STAGE",
    "GEMINI_MARK_INVENTORY_STAGE",
    "GEMINI_MODEL_MEMORY_STAGE",
    "GEMINI_READER_STAGE",
    "GEMINI_REFERENCE_JUDGE_STAGE",
    "GEMINI_REFERENCE_VERIFY_STAGE",
    "GEMINI_SAM_CONCEPT_STAGE",
    "GEMINI_VLM_DATA_BOUNDARY",
    "GEMINI_VLM_RUNTIME_REVISION",
    "GEMINI_VLM_SDK_VERSION",
    "GEMINI_VLM_STAGES",
    "GEMINI_VLM_STAGE_MODES",
    "GEMINI_VLM_STAGE_MODE_SETS",
    "GeminiEditPlannerSettings",
    "GeminiUsdBudget",
    "GeminiUsdLongPromptTier",
    "GeminiUsdModelPrice",
    "GeminiUsdTier",
    "GeminiVlmError",
    "GeminiVlmImages",
    "GeminiVlmLedgerSettings",
    "GeminiVlmSettings",
    "GeminiVlmStage",
    "GeminiVlmWindow",
]
