"""Explicit, profile-owned admission and pricing for the OpenAI-compatible adapter."""

from __future__ import annotations

import hashlib
import json
from pathlib import PurePosixPath
from typing import Annotated, Any, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .job_manifest import MAX_MANIFEST_BYTES, ManifestRules, parse_job_manifest
from .openai_transport_safety import validate_openai_model_identifier
from .outbound_tls import is_loopback_ip_literal
from .paths import ProjectPaths
from .sqlite_driver import SqlitePolicy

# Protocol-bound role, SDK artifact and manifest vocabulary.
STAGE: Final = "concept_select"
SDK_VERSION: Final = "3.13.0"  # Artifact-bound to requirements.txt.
MANIFEST_SCHEMA: Final = "openai-vlm-jobs-v1"
Positive = Annotated[StrictInt, Field(gt=0)]
Money = Annotated[StrictFloat, Field(gt=0, allow_inf_nan=False)]
Rate = Annotated[StrictFloat, Field(ge=0, allow_inf_nan=False)]


class _Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Capability(_Profile):
    """The reviewed row is explicit even for an arm that transfers no images."""

    model_id: StrictStr
    max_input_tokens: Positive
    max_output_tokens: Positive
    image_token_multiplier: Money


class Prices(_Profile):
    """Standard service, dollars per million. Cache writes can exceed fresh input."""

    input: Rate
    cached_input: Rate
    cache_write: Rate
    output: Rate
    long_context_threshold: Positive
    long_input_factor: Money
    long_output_factor: Money

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if not self.cached_input <= self.input <= self.cache_write:
            raise ValueError("invalid cache price order")
        if min(self.long_input_factor, self.long_output_factor) < 1:
            raise ValueError("long context multipliers cannot discount the reservation")
        return self


def _path(value: str, roots: set[str]) -> None:
    parts = PurePosixPath(value).parts
    if (
        len(parts) < 2
        or parts[0] not in roots
        or ".." in parts
        or value != "/".join(parts)
        or ":" in value
        or "\\" in value
        or any(part.endswith((" ", ".")) for part in parts)
    ):
        raise ValueError("openai_vlm needs a normalized project path")


class Ledger(_Profile):
    path: StrictStr
    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: StrictStr
    sqlite_accepted_risk: StrictStr | None
    busy_timeout_ms: Positive

    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )

    @model_validator(mode="after")
    def check(self) -> Self:
        _path(self.path, {"runs", ".tmp"})
        self.sqlite_policy()
        return self


class Window(_Profile):
    authorizing_decision: StrictStr = Field(pattern=r"^[1-9][0-9]{0,5}$")
    arm_id: StrictStr = Field(pattern=r"^[a-z0-9_-]{3,64}$")
    max_window_calls: StrictInt = Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)
    max_calls_per_job: StrictInt = Field(ge=1, le=CALL_LIMIT_STORAGE_BOUND)
    max_window_usd: Rate
    job_manifest_path: StrictStr
    job_manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check(self) -> Self:
        _path(self.job_manifest_path, {"configs"})
        if self.max_calls_per_job > self.max_window_calls:
            raise ValueError("OpenAI job limit exceeds its window")
        return self


def _endpoint(value: str) -> None:
    """Accept an unambiguous origin and optional API prefix, without URL credentials."""
    if not value.isascii() or not value.isprintable() or any(c in value for c in " \\?#%@"):
        raise ValueError("invalid API URL")
    url = urlsplit(value)
    host = url.hostname
    if (
        not host
        or url.scheme not in {"https", "http"}
        or any(not (c.isalnum() or c in ".-_:") for c in host)
    ):
        raise ValueError("expected an HTTPS or loopback HTTP endpoint")
    authority = f"[{host}]" if ":" in host else host
    if url.port is not None:
        if url.port == 0:
            raise ValueError("invalid API port")
        authority += f":{url.port}"
    if (
        value != f"{url.scheme}://{authority}{url.path}"
        or any(part in {"", ".", ".."} for part in url.path.split("/")[1:])
        or any(not (c.isalnum() or c in "-._~/") for c in url.path)
    ):
        raise ValueError("API endpoint must have a canonical authority and path")
    if url.scheme == "http" and host != "localhost" and not is_loopback_ip_literal(host):
        raise ValueError("cleartext transport requires loopback")


class OpenAIVlmSettings(_Profile):
    model: StrictStr
    capability: Capability
    base_url: StrictStr
    wire_api: Literal["responses", "chat_completions"]
    credential_required: StrictBool
    api_key_file: StrictStr | None = Field(repr=False)
    require_metadata: StrictBool
    require_service_tier: StrictBool
    require_store: StrictBool
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_retries: StrictInt = Field(ge=0)
    max_request_bytes: Positive
    max_response_bytes: Positive
    max_output_tokens: Positive
    reasoning_effort: Literal["none", "low", "medium", "high", "xhigh", "max"]
    prices_usd_per_mtok: Prices
    window: Window
    ledger: Ledger

    @model_validator(mode="after")
    def coherent(self) -> Self:
        _endpoint(self.base_url)
        if self.credential_required != (self.api_key_file is not None):
            raise ValueError("OpenAI credential requirement and key path disagree")
        if self.api_key_file is not None:
            _path(self.api_key_file, {".secrets"})
            if len(PurePosixPath(self.api_key_file).parts) != 2:
                raise ValueError("OpenAI needs a direct credential child")
        validate_openai_model_identifier(self.model)
        if self.window.max_window_usd == 0 and (
            self.prices_usd_per_mtok.cache_write or self.prices_usd_per_mtok.output
        ):
            raise ValueError("positive OpenAI prices require a positive window")
        if self.model != self.capability.model_id:
            raise ValueError("OpenAI model identity conflicts with the reviewed capability")
        if self.max_output_tokens > self.capability.max_output_tokens:
            raise ValueError("OpenAI output cap exceeds model capability")
        if self.max_retries >= self.window.max_calls_per_job:
            raise ValueError("OpenAI job cap cannot hold the configured attempts")
        if self.max_request_bytes > self.capability.max_input_tokens:
            raise ValueError("OpenAI text byte budget exceeds reviewed input capacity")
        return self

    def grant(self) -> dict[str, Any]:
        """A manifest pins the spend rules and destination, including the ledger path."""
        return self.model_dump(
            mode="json",
            exclude={"window": {"job_manifest_path", "job_manifest_sha256"}, "api_key_file": True},
        )

    @property
    def grant_sha256(self) -> str:
        data = json.dumps(self.grant(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()

    def registered(self, paths: ProjectPaths) -> frozenset[str]:
        window = self.window
        path = paths.resolve(
            window.job_manifest_path, approved_directories={"configs"}, require_exists=True
        )
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_MANIFEST_BYTES + 1)
        except OSError:
            raise ValueError("OpenAI manifest unavailable") from None
        parsed = parse_job_manifest(
            data,
            rules=ManifestRules(
                schema=MANIFEST_SCHEMA,
                legacy_schema=None,
                legacy_decisions=frozenset(),
                modes=("generate",),
            ),
            pinned_sha256=window.job_manifest_sha256,
            decision=window.authorizing_decision,
            window_calls=window.max_window_calls,
            parse_limits=lambda value: value if isinstance(value, str) else None,
            expected_limits=self.grant_sha256,
            fail=ValueError,
        )
        return frozenset(digest for _, digest in parsed.jobs)


def strict_format(schema: Any) -> dict[str, Any]:
    """Identity projection of the closed route-A subset. Reject every unknown constraint.

    Protocol limits below are conservative admission checks from the lead's structured
    outputs guide summary. Route A has at most two objects and a single layer of arrays.
    """
    properties = 0
    enum_count = 0
    characters = 0

    def check(node: Any, depth: int) -> None:
        nonlocal properties, enum_count, characters
        if type(node) is not dict or depth > 10:
            raise ValueError("OpenAI schema nesting or node unsupported")
        kind = node.get("type")
        if kind == "object" and set(node) == {
            "type",
            "properties",
            "required",
            "additionalProperties",
        }:
            fields = node["properties"]
            if (
                node["additionalProperties"] is not False
                or type(fields) is not dict
                or not fields
                or node["required"] != list(fields)
                or any(type(name) is not str or not name for name in fields)
            ):
                raise ValueError("OpenAI requires closed objects and every property required")
            properties += len(fields)
            characters += sum(map(len, fields))
            for child in fields.values():
                check(child, depth + 1)
            return
        if kind == "array" and set(node) == {"type", "items", "maxItems"}:
            if type(node["maxItems"]) is not int or node["maxItems"] <= 0:
                raise ValueError("OpenAI schema has invalid array bounds")
            check(node["items"], depth + 1)
            return
        if kind == "string" and set(node) == {"type", "minLength", "maxLength"}:
            if (
                type(node["minLength"]) is not int
                or type(node["maxLength"]) is not int
                or not 0 < node["minLength"] <= node["maxLength"]
            ):
                raise ValueError("OpenAI schema has invalid string bounds")
            return
        if kind == "string" and set(node) == {"type", "enum"}:
            choices = node["enum"]
            if (
                type(choices) is not list
                or not choices
                or any(type(value) is not str or not value for value in choices)
                or len(set(choices)) != len(choices)
            ):
                raise ValueError("OpenAI schema needs distinct string choices")
            size = sum(map(len, choices))
            if len(choices) > 250 and size > 15_000:
                raise ValueError("OpenAI schema enum too large")
            enum_count += len(choices)
            characters += size
            return
        raise ValueError("unsupported OpenAI strict schema keyword or shape")

    check(schema, 1)
    if (
        schema["type"] != "object"
        or properties > 5_000
        or enum_count > 1_000
        or characters > 120_000
    ):
        raise ValueError("unsupported OpenAI strict schema root or size")
    return {"type": "json_schema", "strict": True, "name": STAGE, "schema": schema}


def check_selection_schema(selection: Any) -> None:
    from .concept_selection_prompts import resolve_prompt, wire_ids

    prompt, _ = resolve_prompt(
        selection.prompt_id, selection.prompt_sha256, selection.pick_relations
    )
    # Each smaller pool removes object properties or enum entries only.
    strict_format(
        prompt.schema(wire_ids(selection.max_pool_candidates), selection.max_reason_characters)
    )
