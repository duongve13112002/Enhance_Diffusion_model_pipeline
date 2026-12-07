"""Provider-neutral VLM request settings and their exact per-runtime wire mapping.

Every field name, alias and bound below comes from the pinned-source research in
``docs/note/N030-openai-compatible-runtime-protocols.md`` Part A and its WP10 addendum.
Nothing is guessed: a neutral setting that a runtime does not document is rejected
before any request is sent, because all three runtimes accept unknown JSON fields
without an error (N030 A.5) and would otherwise drop it silently.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from image_correction.wait_limits import INT32_MAX

from .model_artifacts import APPROVED_LLAMA_CPP_RELEASE_TAG, APPROVED_LLAMA_CPP_REVISION

VlmRuntime = Literal["llama_cpp", "vllm", "sglang"]
# ``concept_cards`` builds offline knowledge concept cards (R3-CONCEPT-RETRIEVAL F2).
VlmStageRole = Literal[
    "base", "planner", "audit", "verification", "prompt_enhancer", "concept_cards"
]
ReasoningTokenSource = Literal[
    "runtime_usage", "not_reported_by_runtime", "runtime_usage_inconsistent"
]

VLM_RUNTIMES: tuple[VlmRuntime, ...] = ("llama_cpp", "vllm", "sglang")
VLM_STAGE_ROLES: tuple[VlmStageRole, ...] = (
    "base",
    "planner",
    "audit",
    "verification",
    "prompt_enhancer",
    "concept_cards",
)

# Artifact-bound: the only runtime versions whose chat-completions protocol N030 pinned.
# A different release or revision may rename or drop fields, so it is refused instead
# of being assumed compatible. SGLang ``d158602f...`` in N030 is the annotated tag
# object of ``v0.5.20``; the tagged commit below is what the source was read at.
SUPPORTED_RUNTIME_PINS: Mapping[VlmRuntime, tuple[tuple[str, str], ...]] = {
    "llama_cpp": ((APPROVED_LLAMA_CPP_RELEASE_TAG, APPROVED_LLAMA_CPP_REVISION),),
    "vllm": (("v0.30.0", "ced6857afa0ea7b2e3f0846a62e1394e90f15607"),),
    "sglang": (("v0.5.20", "94602c9c2b7cbdb8efd5c52802dac6a1c180089e"),),
}

# Protocol-bound limits shared by every supported runtime.
# llama.cpp holds ``top_k`` as a C ``int32_t`` (vLLM and SGLang take larger Python ints, so
# the narrowest runtime sets the shared bound). The token budgets have no ceiling.
MAX_TOP_K = INT32_MAX
# llama.cpp stores the seed as uint32 and treats 0xFFFFFFFF as "random" (N030 addendum);
# the signed 31-bit range is valid and deterministic on all three runtimes.
MAX_SEED = 2_147_483_647
# The OpenAI chat-completions contract accepts at most four stop sequences.
MAX_STOP_SEQUENCES = 4
MAX_STOP_SEQUENCE_CHARACTERS = 64


class UnsupportedRuntimeSettingError(ValueError):
    """A configured request setting the selected runtime does not document."""

    def __init__(self, runtime: VlmRuntime, setting: str, reason: str) -> None:
        super().__init__(f"{runtime} does not support {setting}: {reason}")
        self.runtime = runtime
        self.setting = setting


@dataclass(frozen=True, slots=True)
class VlmRequestParameters:
    """Effective per-request settings for one stage, before runtime mapping.

    ``None`` for an optional field means the field is not sent and the runtime's own
    documented default applies; the profile states that choice explicitly.
    """

    thinking: bool
    thinking_budget_tokens: int | None
    max_output_tokens: int
    temperature: float
    top_p: float
    top_k: int | None
    min_p: float | None
    presence_penalty: float
    frequency_penalty: float
    repetition_penalty: float | None
    seed: int | None
    stop: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.thinking) is not bool:
            raise ValueError("thinking must be a boolean")
        _require_int("max_output_tokens", self.max_output_tokens, 1)
        if self.thinking_budget_tokens is not None:
            _require_int("thinking_budget_tokens", self.thinking_budget_tokens, 1)
            if not self.thinking:
                raise ValueError("a thinking budget requires thinking to be enabled")
            # Reasoning tokens count against the same completion budget on every
            # supported runtime (N030 A.1-A.2), so the answer must keep room.
            if self.thinking_budget_tokens >= self.max_output_tokens:
                raise ValueError("thinking budget must stay below max_output_tokens")
        _require_float("temperature", self.temperature, 0.0, math.inf, minimum_inclusive=True)
        _require_float("top_p", self.top_p, 0.0, 1.0, minimum_inclusive=False)
        if self.top_k is not None:
            _require_int("top_k", self.top_k, 0, MAX_TOP_K)
        if self.min_p is not None:
            _require_float("min_p", self.min_p, 0.0, 1.0, minimum_inclusive=True)
        _require_float("presence_penalty", self.presence_penalty, -2.0, 2.0, minimum_inclusive=True)
        _require_float(
            "frequency_penalty", self.frequency_penalty, -2.0, 2.0, minimum_inclusive=True
        )
        if self.repetition_penalty is not None:
            _require_float(
                "repetition_penalty",
                self.repetition_penalty,
                0.0,
                2.0,
                minimum_inclusive=False,
            )
        if self.seed is not None:
            _require_int("seed", self.seed, 0, MAX_SEED)
        validate_stop_sequences(self.stop)


def validate_stop_sequences(stop: object) -> tuple[str, ...]:
    """Return a valid stop tuple or raise without echoing its content."""

    if not isinstance(stop, tuple):
        raise ValueError("stop sequences must be a tuple")
    if len(stop) > MAX_STOP_SEQUENCES:
        raise ValueError("too many stop sequences")
    if len(set(stop)) != len(stop):
        raise ValueError("stop sequences must be unique")
    for item in stop:
        if (
            not isinstance(item, str)
            or not 1 <= len(item) <= MAX_STOP_SEQUENCE_CHARACTERS
            or "\x00" in item
        ):
            raise ValueError("stop sequence is invalid")
    return stop


def _require_int(name: str, value: object, minimum: int, maximum: int | None = None) -> None:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} is outside its supported range")


def _require_float(
    name: str,
    value: object,
    minimum: float,
    maximum: float,
    *,
    minimum_inclusive: bool,
) -> None:
    if (
        type(value) is not float
        or not math.isfinite(value)
        or value > maximum
        or (value < minimum if minimum_inclusive else value <= minimum)
    ):
        raise ValueError(f"{name} is outside its supported range")


@dataclass(frozen=True, slots=True)
class RuntimeRequestFields:
    """Wire fields for one request: OpenAI SDK keyword arguments plus ``extra_body``."""

    sdk_arguments: Mapping[str, Any]
    extra_body: Mapping[str, Any]

    def wire_payload(self) -> dict[str, Any]:
        """Return the merged JSON fields exactly as the SDK sends them."""

        payload = dict(self.sdk_arguments)
        payload.update(self.extra_body)
        return payload


@dataclass(frozen=True, slots=True)
class VlmRuntimeAdapter:
    """Map neutral settings to one runtime's documented chat-completions fields."""

    runtime: VlmRuntime
    max_tokens_field: str
    repetition_penalty_field: str
    thinking_budget_field: str | None
    top_k_zero_allowed: bool
    reasoning_output_field: str
    foreign_reasoning_output_fields: tuple[str, ...]
    reasoning_usage_path: tuple[str, ...] | None

    def validate_pin(self, release: str, revision: str) -> None:
        """Refuse any version whose request protocol was not pinned by research."""

        if (release, revision) not in SUPPORTED_RUNTIME_PINS[self.runtime]:
            raise UnsupportedRuntimeSettingError(
                self.runtime,
                "runtime_release",
                "the release and revision are not a researched pin",
            )

    def validate(self, parameters: VlmRequestParameters) -> None:
        """Fail closed for any neutral setting this runtime cannot receive."""

        if parameters.thinking_budget_tokens is not None and self.thinking_budget_field is None:
            raise UnsupportedRuntimeSettingError(
                self.runtime,
                "thinking_budget_tokens",
                "no per-request thinking budget field is documented",
            )
        if (
            parameters.thinking
            and self.thinking_budget_field is not None
            and parameters.thinking_budget_tokens is None
        ):
            raise ValueError("thinking on this runtime requires an explicit bounded budget")
        if parameters.top_k == 0 and not self.top_k_zero_allowed:
            raise UnsupportedRuntimeSettingError(
                self.runtime,
                "top_k",
                "zero is rejected; use null to leave top-k disabled",
            )

    def request_fields(self, parameters: VlmRequestParameters) -> RuntimeRequestFields:
        """Return the exact documented request fields for these parameters."""

        self.validate(parameters)
        sdk_arguments: dict[str, Any] = {
            self.max_tokens_field: parameters.max_output_tokens,
            "temperature": parameters.temperature,
            "top_p": parameters.top_p,
            "presence_penalty": parameters.presence_penalty,
            "frequency_penalty": parameters.frequency_penalty,
        }
        if parameters.seed is not None:
            sdk_arguments["seed"] = parameters.seed
        if parameters.stop:
            sdk_arguments["stop"] = list(parameters.stop)
        extra_body: dict[str, Any] = {
            # Sent on every request so a server launch default can never decide it.
            "chat_template_kwargs": {"enable_thinking": parameters.thinking},
        }
        if parameters.top_k is not None:
            extra_body["top_k"] = parameters.top_k
        if parameters.min_p is not None:
            extra_body["min_p"] = parameters.min_p
        if parameters.repetition_penalty is not None:
            extra_body[self.repetition_penalty_field] = parameters.repetition_penalty
        if parameters.thinking_budget_tokens is not None:
            assert self.thinking_budget_field is not None
            extra_body[self.thinking_budget_field] = parameters.thinking_budget_tokens
        fields = RuntimeRequestFields(sdk_arguments=sdk_arguments, extra_body=extra_body)
        self.require_documented_fields(fields.wire_payload())
        return fields

    def documented_wire_fields(self) -> frozenset[str]:
        """Return every request field this adapter may emit for this runtime."""

        fields = {
            self.max_tokens_field,
            "temperature",
            "top_p",
            "presence_penalty",
            "frequency_penalty",
            "seed",
            "stop",
            "chat_template_kwargs",
            "top_k",
            "min_p",
            self.repetition_penalty_field,
        }
        if self.thinking_budget_field is not None:
            fields.add(self.thinking_budget_field)
        return frozenset(fields)

    def require_documented_fields(self, payload: Mapping[str, Any]) -> None:
        """Refuse a payload with a field this runtime would silently ignore."""

        undocumented = set(payload) - self.documented_wire_fields()
        if undocumented:
            raise UnsupportedRuntimeSettingError(
                self.runtime,
                ",".join(sorted(undocumented)),
                "the field is not documented for this runtime",
            )
        template_kwargs = payload.get("chat_template_kwargs")
        if template_kwargs is not None and (
            not isinstance(template_kwargs, Mapping)
            or set(template_kwargs) != {"enable_thinking"}
            or type(template_kwargs["enable_thinking"]) is not bool
        ):
            raise UnsupportedRuntimeSettingError(
                self.runtime,
                "chat_template_kwargs",
                "only a boolean enable_thinking key is supported",
            )

    def reasoning_tokens(self, usage: object) -> tuple[int | None, ReasoningTokenSource]:
        """Read the documented reasoning-token counter, or report that none exists."""

        if self.reasoning_usage_path is None:
            return None, "not_reported_by_runtime"
        value: object = usage
        for name in self.reasoning_usage_path:
            value = _field(value, name)
        if value is None:
            return None, "not_reported_by_runtime"
        if type(value) is not int or value < 0:
            raise ValueError("runtime reported an invalid reasoning token count")
        return value, "runtime_usage"


def _field(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


# Field names, one per runtime, exactly as N030 A.1-A.3 and its addendum record them.
RUNTIME_ADAPTERS: Mapping[VlmRuntime, VlmRuntimeAdapter] = {
    "llama_cpp": VlmRuntimeAdapter(
        runtime="llama_cpp",
        max_tokens_field="max_tokens",
        repetition_penalty_field="repeat_penalty",
        thinking_budget_field="reasoning_budget_tokens",
        top_k_zero_allowed=True,
        reasoning_output_field="reasoning_content",
        foreign_reasoning_output_fields=("reasoning",),
        reasoning_usage_path=None,
    ),
    "vllm": VlmRuntimeAdapter(
        runtime="vllm",
        max_tokens_field="max_completion_tokens",
        repetition_penalty_field="repetition_penalty",
        thinking_budget_field="thinking_token_budget",
        top_k_zero_allowed=True,
        reasoning_output_field="reasoning",
        foreign_reasoning_output_fields=("reasoning_content",),
        reasoning_usage_path=("completion_tokens_details", "reasoning_tokens"),
    ),
    "sglang": VlmRuntimeAdapter(
        runtime="sglang",
        max_tokens_field="max_completion_tokens",
        repetition_penalty_field="repetition_penalty",
        thinking_budget_field=None,
        top_k_zero_allowed=False,
        reasoning_output_field="reasoning_content",
        foreign_reasoning_output_fields=("reasoning",),
        reasoning_usage_path=("reasoning_tokens",),
    ),
}


def runtime_adapter(runtime: str) -> VlmRuntimeAdapter:
    """Return the adapter for an exact runtime identity or fail closed."""

    if runtime not in VLM_RUNTIMES:
        raise ValueError("VLM runtime is not supported")
    return RUNTIME_ADAPTERS[runtime]


# Protocol-bound: probes issued one after another by one attached-backend poll (health, models,
# version, metrics); it scales the profile's probe timeout into the reading's freshness window.
ATTACHED_PROBES_PER_CYCLE = 4


def attached_freshness_seconds(poll_interval_seconds: float, probe_timeout_seconds: float) -> float:
    """How long an attached-backend reading is trusted, counted from the start of its poll cycle.

    The next reading is stamped one cycle plus one poll gap later and is stored only after its own
    cycle ends, so a healthy backend needs the poll gap plus two full cycles (each probe is
    bounded by the probe timeout in total) to keep a fresh reading without a gap. Both inputs are
    profile values with no source ceiling (decision 315), so the profile validator refuses a pair
    whose window is not finite (an infinite window would trust a dead backend's last reading
    forever); the poller reads the same function.
    """

    return poll_interval_seconds + 2 * ATTACHED_PROBES_PER_CYCLE * probe_timeout_seconds
