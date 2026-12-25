"""Validated settings of the R3 test UI (R-267): the page, its guards and its run profiles.

Every field is required and has no source default. Retained literals are classified:
the contract id, the id grammars and the image media types (the formats the header reader and
the request images know) are protocol-bound; the flow names are the three flows of decision 542
and the edit routes the two services an edit can go to (protocol-bound, they name code paths);
everything else is a profile value.
A profile that may spend (``paid`` set) names the provider window its calls are booked in; a
``null`` window decision means no window is granted and the paid gate refuses the profile.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, ClassVar, Final, Literal, Self

import yaml
from pydantic import (
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.config import (
    MAX_CONFIG_BYTES,
    ConfigurationError,
    FrozenConfigModel,
    UniqueKeySafeLoader,
)
from image_correction.contracts import RegistryId
from image_correction.generation_registry import (
    ASPECT_RATIO_PATTERN,
    GENERATOR_ID_PATTERN,
    SIZE_PATTERN,
)
from image_correction.outbound_tls import is_loopback_ip_literal
from image_correction.paths import ProjectPathError, ProjectPaths

CONTRACT: Final = "r3-test-ui/1"
type Flow = Literal["generation", "edit", "generate_edit"]
FLOWS: Final = ("generation", "edit", "generate_edit")
EDIT_FLOWS: Final = frozenset({"edit", "generate_edit"})
ROUTE_PIPELINE: Final = "pipeline"
ROUTE_CORRECTION: Final = "correction"
# Protocol-bound: the request permissions of ``CorrectionPolicy`` an edit plan states in full.
EDIT_POLICY_KEYS: Final = frozenset(
    {
        "allow_cloud",
        "allow_pose_change",
        "allow_layout_change",
        "allow_global_edit",
        "placement_approval",
        "preservation_mode",
        "require_same_size",
        "max_edit_rounds",
        "max_reference_images",
        "max_extra_vlm_calls",
    }
)
# Protocol-bound id grammars. Run ids double as directory names and driver idempotency keys, so
# they are lowercase ASCII with no dot and no leading separator.
PROFILE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
RUN_ID: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CASE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_RUNS_SUBDIR: Final = re.compile(
    r"^runs/[a-z0-9][a-z0-9._-]{0,63}(/[a-z0-9][a-z0-9._-]{0,63}){0,3}$"
)
_PROVIDER: Final = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_DECISION: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HOST_PORT: Final = re.compile(r"^(localhost|\[[0-9a-f:]+\]|[0-9.]+):([0-9]{1,5})$")
_PROFILE_PATH: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,255}\.ya?ml$")


class PaidSettings(FrozenConfigModel):
    """The paid-call allowance of a profile: provider, window decision and calls per run."""

    provider: str = Field(pattern=_PROVIDER.pattern)
    # ``null``: no window is granted for this profile; the paid gate always refuses it.
    window_decision: str | None = Field(pattern=_DECISION.pattern)
    # The most calls one run of each flow may be quoted; the paid gate refuses a run whose own quote
    # is above it. Exactly the flows of the profile are named (checked by ``ProfileSettings``).
    calls_per_run: dict[Flow, Annotated[StrictInt, Field(ge=1)]]


class ProfileSettings(FrozenConfigModel):
    """One run profile: which flows it offers, the service it targets and the plan numbers."""

    profile_id: str = Field(pattern=PROFILE_ID.pattern)
    label: str = Field(min_length=1)
    flows: tuple[Flow, ...] = Field(min_length=1)
    # Where an edit (and the edit stage of ``generate_edit``) goes. ``correction``: the correction
    # service of ``edit_runtime_profile``. ``pipeline``: the generation service, with the source and
    # the references as request images, which is how the measured rounds send an edit.
    edit_route: Literal["pipeline", "correction"]
    # The runtime profile each service runs (the driver binds its runs to it): the generation
    # listener has generation_pipeline.enabled, the correction one has the pipeline disabled. The
    # ``pipeline`` route has one service, so there both pairs name the same files.
    generation_runtime_profile: str = Field(pattern=_PROFILE_PATH.pattern)
    edit_runtime_profile: str = Field(pattern=_PROFILE_PATH.pattern)
    generation_client_config: str = Field(pattern=_PROFILE_PATH.pattern)
    edit_client_config: str = Field(pattern=_PROFILE_PATH.pattern)
    job_deadline_seconds: StrictFloat = Field(gt=0.0)
    run_deadline_seconds: StrictFloat = Field(gt=0.0)
    cancel_grace_seconds: StrictFloat = Field(ge=0.0)
    poll_interval_seconds: StrictFloat = Field(gt=0.0)
    inter_job_cooldown_seconds: StrictFloat = Field(ge=0.0)
    success_budget: StrictInt = Field(ge=0)
    images: StrictInt = Field(ge=1)
    generator_id: RegistryId | None = Field(min_length=1, max_length=128)
    seed: StrictInt | None = Field(ge=0)
    allow_cloud: StrictBool
    aspect_ratio: str | None = Field(min_length=1, max_length=32)
    size: str | None = Field(min_length=1, max_length=32)
    # The editor and the request permissions of an edit sent to the correction service: every
    # permission is stated in full (the driver's plan parser validates the values; a missing or
    # extra key is refused here and there). Both are ``null`` with the ``pipeline`` route, where
    # ``generation_pipeline.correction`` of the runtime profile decides them.
    edit_provider_profile_id: RegistryId | None = Field(min_length=1, max_length=128)
    edit_policy: dict[str, bool | int | str | None] | None
    paid: PaidSettings | None
    # User reference pictures an edit of this profile may carry (0: the profile takes none).
    max_reference_images: StrictInt = Field(ge=0)
    # Whether an uploaded reference may also be sent to the cloud judge for comparison.
    reference_cloud_comparison: StrictBool
    # The profile of the Claude OCR service this entry's runtime profile reads text with, else
    # ``null``. That service books its calls through its own ``owner_profile``, which no runtime
    # profile states, so a runtime profile with a window share needs this file to be checked.
    ocr_service_profile: str | None = Field(pattern=_PROFILE_PATH.pattern)

    _label: ClassVar[str] = "test UI profile"

    @field_validator("generator_id", "aspect_ratio", "size", mode="before")
    @classmethod
    def require_plan_grammar(cls, value: object, info: ValidationInfo) -> str | None:
        # Protocol-bound: use the same grammars as registry selection and the plan reader.
        patterns = {
            "generator_id": GENERATOR_ID_PATTERN,
            "aspect_ratio": ASPECT_RATIO_PATTERN,
            "size": SIZE_PATTERN,
        }
        # Fail closed: a validator bound to an unnamed or unlisted field has no grammar to apply.
        pattern = None if info.field_name is None else patterns.get(info.field_name)
        if pattern is None:
            raise ValueError("profile value has no plan grammar for its field")
        if value is None:
            return None
        if not isinstance(value, str) or re.fullmatch(pattern, value) is None:
            raise ValueError("profile value does not match its plan grammar")
        return value

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if len(set(self.flows)) != len(self.flows):
            raise ValueError("a profile lists each flow once")
        if self.edit_route == ROUTE_PIPELINE:
            self._check_pipeline_route()
        elif self.edit_provider_profile_id is None or self.edit_policy is None:
            raise ValueError("edit_route correction needs edit_provider_profile_id and edit_policy")
        elif set(self.edit_policy) != EDIT_POLICY_KEYS:
            raise ValueError("edit_policy must state every policy permission")
        if self.paid is not None and set(self.paid.calls_per_run) != set(self.flows):
            raise ValueError("calls_per_run must state one value for each flow of the profile")
        if self.aspect_ratio is not None and self.size is not None:
            raise ValueError("a profile sets at most one of aspect_ratio and size")
        if self.run_deadline_seconds < self.job_deadline_seconds:
            raise ValueError("run_deadline_seconds cannot be below job_deadline_seconds")
        if (self.allow_cloud or self.edit_allows_cloud) and self.paid is None:
            # A plan that asks for cloud may spend: it needs the paid block (and so the gate).
            # What the runtime profile can spend through is derived at run time (paid_surfaces).
            raise ValueError("a profile that requests cloud calls must declare its paid block")
        if self.max_reference_images and not EDIT_FLOWS & set(self.flows):
            raise ValueError("references need a flow with an edit stage")
        if self.reference_cloud_comparison and not (self.allow_cloud or self.edit_allows_cloud):
            raise ValueError("reference_cloud_comparison needs a profile that requests cloud calls")
        return self

    def _check_pipeline_route(self) -> None:
        """Refuse every value the ``pipeline`` route would ignore."""

        if not EDIT_FLOWS & set(self.flows):
            raise ValueError("edit_route pipeline needs a flow with an edit stage")
        if self.edit_provider_profile_id is not None or self.edit_policy is not None:
            raise ValueError(
                "edit_route pipeline needs edit_provider_profile_id and edit_policy null: "
                "generation_pipeline.correction of the runtime profile decides them"
            )
        if (self.edit_runtime_profile, self.edit_client_config) != (
            self.generation_runtime_profile,
            self.generation_client_config,
        ):
            raise ValueError(
                "edit_route pipeline has one service: edit_runtime_profile and edit_client_config "
                "must equal the generation ones"
            )

    @property
    def edit_allows_cloud(self) -> bool:
        """Whether an edit of this profile asks for cloud calls."""

        if self.edit_policy is None:
            return self.allow_cloud
        return self.edit_policy.get("allow_cloud") is True


class UiSettings(FrozenConfigModel):
    """The page itself: where it listens, who may talk to it, its bounds and its profiles."""

    contract: Literal["r3-test-ui/1"]
    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allowed_hosts: tuple[str, ...] = Field(min_length=1)
    allowed_origins: tuple[str, ...] = Field(min_length=1)
    max_concurrent_runs: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    max_upload_bytes: StrictInt = Field(ge=1)
    max_upload_pixels: StrictInt = Field(ge=1)
    max_reference_bytes: StrictInt = Field(ge=1)
    max_reference_pixels: StrictInt = Field(ge=1)
    max_reference_label_characters: StrictInt = Field(ge=1)
    # The image types an upload (source or reference) may decode to.
    accepted_image_media_types: tuple[Literal["image/png", "image/jpeg", "image/webp"], ...] = (
        Field(min_length=1)
    )
    max_note_characters: StrictInt = Field(ge=0)
    max_request_bytes: StrictInt = Field(ge=1)
    confirm_token_lifetime_seconds: StrictFloat = Field(gt=0.0)
    shutdown_grace_seconds: StrictFloat = Field(ge=0.0)
    runs_subdir: str = Field(pattern=_RUNS_SUBDIR.pattern)
    profiles: tuple[ProfileSettings, ...] = Field(min_length=1)

    _label: ClassVar[str] = "test UI"

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_ui(self) -> Self:
        if not is_loopback_ip_literal(self.bind_host):
            raise ValueError("bind_host must be a loopback IP literal")
        for host in self.allowed_hosts:
            match = _HOST_PORT.fullmatch(host)
            if match is None or int(match.group(2)) != self.port:
                raise ValueError("allowed_hosts entries must be <loopback host>:<port>")
            hostname = match.group(1)
            if hostname != "localhost" and not is_loopback_ip_literal(hostname.strip("[]")):
                raise ValueError("allowed_hosts entries must be loopback hosts")
        if len(set(self.allowed_hosts)) != len(self.allowed_hosts):
            raise ValueError("allowed_hosts lists each host once")
        if len(set(self.accepted_image_media_types)) != len(self.accepted_image_media_types):
            raise ValueError("accepted_image_media_types lists each type once")
        for origin in self.allowed_origins:
            if (
                not origin.startswith("http://")
                or origin[len("http://") :] not in self.allowed_hosts
            ):
                raise ValueError("allowed_origins must be http:// plus an allowed host")
        ids = [profile.profile_id for profile in self.profiles]
        if len(set(ids)) != len(ids):
            raise ValueError("profile ids must be unique")
        return self

    def profile(self, profile_id: str) -> ProfileSettings | None:
        return next((item for item in self.profiles if item.profile_id == profile_id), None)


def load_ui_settings(paths: ProjectPaths, config_path: str | Path) -> UiSettings:
    """Load the UI configuration under ``configs/``; no credential is read here."""

    try:
        resolved = paths.resolve(config_path, approved_directories={"configs"}, require_exists=True)
        with resolved.open("rb") as handle:
            encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise ConfigurationError("test UI configuration is too large")
        raw = yaml.load(encoded.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigurationError("test UI configuration is unreadable") from error
    if not isinstance(raw, dict):
        raise ConfigurationError("test UI configuration must be a mapping")
    try:
        return UiSettings.model_validate(raw)
    except ValueError as error:
        raise ConfigurationError(f"test UI configuration: {error}") from error
