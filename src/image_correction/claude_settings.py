"""Explicit Claude cloud configuration; no credentials or SDK imports."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.sqlite_driver import SqlitePolicy

# Safety-bound: decision 189 and the PM error-stop policy.
CLAUDE_SUCCESS_CEILING = 60
CLAUDE_ERROR_CEILING = 20
# Artifact-bound SDK identity verified before every dispatch.
CLAUDE_SDK_VERSION = "1.12.1"
CLAUDE_RUNTIME_REVISION = "anthropic-1.12.1"
# Protocol-bound canonical provider lineage, shared by every Claude role/model.
CLAUDE_PROVIDER_ID = "claude-api"
ClaudeRole = Literal["planner", "audit", "verification"]
CLAUDE_ROLES: tuple[ClaudeRole, ...] = ("planner", "audit", "verification")


class ClaudeConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @model_validator(mode="before")
    @classmethod
    def explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("Claude profile must declare every setting explicitly")
        return value


class ClaudeRoleSwitch(ClaudeConfigModel):
    enabled: StrictBool


class ClaudeRoleSettings(ClaudeConfigModel):
    planner_primary: ClaudeRoleSwitch
    planner_fallback: ClaudeRoleSwitch
    audit: ClaudeRoleSwitch
    verification: ClaudeRoleSwitch

    @model_validator(mode="after")
    def one_planner_position(self) -> Self:
        if self.planner_primary.enabled and self.planner_fallback.enabled:
            raise ValueError("Claude planner cannot be both primary and fallback")
        return self

    def allows(self, role: ClaudeRole) -> bool:
        if role == "planner":
            return self.planner_primary.enabled or self.planner_fallback.enabled
        if role not in CLAUDE_ROLES:
            raise ValueError("unknown Claude role")
        return bool(getattr(self, role).enabled)


class ClaudeRoleLimits(ClaudeConfigModel):
    planner: StrictInt = Field(ge=1, le=CLAUDE_SUCCESS_CEILING)
    audit: StrictInt = Field(ge=1, le=CLAUDE_SUCCESS_CEILING)
    verification: StrictInt = Field(ge=1, le=CLAUDE_SUCCESS_CEILING)


class ClaudeLedgerSettings(ClaudeConfigModel):
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: str
    sqlite_accepted_risk: str | None
    path: str = Field(min_length=1, max_length=512)
    busy_timeout_ms: StrictInt = Field(ge=1, le=60_000)
    max_successful_calls: StrictInt = Field(ge=1, le=CLAUDE_SUCCESS_CEILING)
    max_api_errors: StrictInt = Field(ge=1, le=CLAUDE_ERROR_CEILING)
    role_limits: ClaudeRoleLimits

    @model_validator(mode="after")
    def limits_fit(self) -> Self:
        self.sqlite_policy()
        if any(
            getattr(self.role_limits, role) > self.max_successful_calls for role in CLAUDE_ROLES
        ):
            raise ValueError("Claude role limits must fit the global ceiling")
        _under(self.path, "runs")
        return self

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )


def _under(value: str, directory: str) -> None:
    path = PurePosixPath(value.replace("\\", "/"))
    if (
        path.is_absolute()
        or ".." in path.parts
        or len(path.parts) < 2
        or path.parts[0] != directory
        or ":" in value
    ):
        raise ValueError("Claude path must be a relative child of its project directory")


class ClaudeSettings(ClaudeConfigModel):
    enabled: StrictBool = False
    model_id: str = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    api_key_file: str = Field(min_length=1, max_length=512, repr=False)
    base_url: str | None
    request_timeout_seconds: StrictFloat = Field(gt=0, le=600)
    sdk_max_retries: Literal[0]
    max_attempts_per_call: Literal[1]
    max_response_bytes: StrictInt = Field(ge=1, le=1_048_576)
    max_prompt_bytes: StrictInt = Field(ge=1, le=1_048_576)
    max_output_tokens: StrictInt = Field(ge=1)
    thinking_mode: Literal["default", "adaptive", "disabled", "enabled"]
    thinking_budget_tokens: StrictInt | None = Field(ge=1024)
    thinking_display: Literal["omitted", "summarized"] | None
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None
    sampling_temperature: StrictFloat | None = Field(ge=0, le=1)
    response_format_mode: Literal["json_schema", "prompt_only"]
    max_images: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1)
    inference_geo: Literal["us", "global"] | None
    prompt_cache: Literal["off", "system"]
    prompt_cache_ttl: Literal["5m", "1h"] | None
    capability_snapshot_path: str = Field(min_length=1, max_length=512)
    capability_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger: ClaudeLedgerSettings
    roles: ClaudeRoleSettings
    evidence_directory: str = Field(min_length=1, max_length=512)

    @field_validator("sdk_max_retries", "max_attempts_per_call", mode="before")
    @classmethod
    def integer_protocol_values(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("Claude attempt limits must be integers")
        return value

    @field_validator("api_key_file")
    @classmethod
    def direct_secret(cls, value: str) -> str:
        _under(value, ".secrets")
        if len(PurePosixPath(value.replace("\\", "/")).parts) != 2:
            raise ValueError("Claude credential must be a direct project secret child")
        return value

    @field_validator("base_url")
    @classmethod
    def https_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("Claude base_url must be an HTTPS origin without credentials")
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError("Claude base_url port is invalid")
        return value.rstrip("/")

    @model_validator(mode="after")
    def coherent_profile(self) -> Self:
        _under(self.capability_snapshot_path, "configs")
        _under(self.evidence_directory, "runs")
        if (self.prompt_cache == "system") != (self.prompt_cache_ttl is not None):
            raise ValueError("Claude cache TTL must be explicit exactly when system caching is on")
        if self.thinking_mode == "enabled":
            if (
                self.thinking_budget_tokens is None
                or self.thinking_budget_tokens >= self.max_output_tokens
            ):
                raise ValueError("enabled thinking needs a budget below max_output_tokens")
        elif self.thinking_budget_tokens is not None:
            raise ValueError("thinking budget applies only to enabled thinking")
        if self.thinking_mode in {"default", "disabled"} and self.thinking_display is not None:
            raise ValueError("thinking_display requires explicit adaptive or enabled thinking")
        if self.roles.verification.enabled and self.max_images < 2:
            raise ValueError("Claude verification requires room for SOURCE and CANDIDATE")
        active = any(self.roles.allows(role) for role in CLAUDE_ROLES)
        if active and not self.enabled:
            raise ValueError("Claude roles require claude.enabled")
        if self.enabled and not active:
            raise ValueError("enabled Claude requires an explicit role")
        return self
