"""One prompt-budget counter protocol for every tokenizer-bound editor (R-259, decision 994).

A route counts the prompt it sends with the counter of its ``prompt_contract.model_family``. The
counter is a *registered adapter* (``register_counter_adapter``), chosen by that id: this module
holds the shared types and the registry, the per-family counting stays in the family's own
counter module (``flux_prompt_tokens``, ``qwen_prompt_tokens``). Correction composition, the
Images Edit transport and the correction route share one :class:`PromptBudgetRoute` map and one
:class:`PromptBudgetCounter` protocol; none of them branches on a family.

A finding is a plain value: the caller wraps it into its own evidence or refusal, so this module
imports only the standard library and ``prompt_contract``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Protocol

from .prompt_contract import PromptContract

if TYPE_CHECKING:
    from .audit_plan import AuditPlan
    from .csv_glossary import CompiledGlossary
    from .editor_contracts import MaskTransport, RewrittenIntent
    from .editor_projection import EditorTextPlan
    from .paths import ProjectPaths
    from .reference_pipeline import BoundReferenceContext
    from .support_assembly import SupportAssemblyRequest

# Stable wire refusal and setup codes (protocol-bound), shared with the managed listener.
PROMPT_TOO_LONG_CODE: Final = "prompt_too_long"
PROMPT_RESERVED_TOKEN_CODE: Final = "prompt_reserved_token"
PROMPT_TOKENIZER_SETUP_CODE: Final = "prompt_tokenizer_setup_required"
# Protocol-bound outcome names of a prompt that does not fit a route's budget.
PromptBudgetOutcome = Literal[
    "characters_exceeded", "tokens_exceeded", "compile_failed", "budget_unsupported"
]


class PromptCounterSetupError(RuntimeError):
    """The approved tokenizer artifact of a family is missing, changed or unapproved.

    The message is the operator-facing setup instruction a family adapter supplies.
    """


@dataclass(frozen=True, slots=True)
class PromptBudgetFinding:
    """Why a prompt does not fit: the outcome plus the measured values a refusal replays.

    ``code`` is the wire refusal suffix a send-time caller reports; ``namespaced`` says whether
    the caller prefixes its own namespace to it. ``reason`` is the operator-facing sentence of a
    plan-time refusal (never an error text of a provider).
    """

    outcome: PromptBudgetOutcome
    code: str = ""
    namespaced: bool = True
    prompt_characters: int | None = None
    prompt_tokens: int | None = None
    error_class: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class SentEnvelope:
    """The input bounds a sent condition geometry is planned against (``None``: unbounded)."""

    max_side: int | None = None
    max_pixels: int | None = None
    max_reference_pixels: int | None = None


@dataclass(frozen=True, slots=True)
class PromptBudgetRoute:
    """One guarded route's budget parameters: the single map every caller shares."""

    route_id: str
    model_family: str
    counter: PromptBudgetCounter
    projection: str
    mask_transport: MaskTransport
    max_prompt_characters: int
    max_reference_images: int
    size_multiple: int
    max_resolution: int | None
    reference_tag_style: str | None


class PromptBudgetCounter(Protocol):
    """What every family's counter offers; its tokenizer, template and sizing stay private."""

    model_family: str

    @property
    def max_prompt_tokens(self) -> int: ...

    def matches(self, contract: PromptContract, model_variant: str) -> bool:
        """Whether this counter is exactly the one ``contract`` approves for the variant."""

    def check_sent(
        self,
        prompt: str,
        *,
        sizes: Sequence[tuple[int, int]],
        max_prompt_characters: int,
        envelope: SentEnvelope,
    ) -> PromptBudgetFinding | None:
        """Send-time check of the exact sent prompt and condition sizes; ``None`` means it fits."""

    def preflight(
        self,
        route: PromptBudgetRoute,
        plan: AuditPlan,
        *,
        source_size: tuple[int, int],
        references: BoundReferenceContext | None,
        support_request: SupportAssemblyRequest | None,
        rewritten_intent: RewrittenIntent | None,
        glossary: CompiledGlossary | None,
        editor_text: EditorTextPlan | None = None,
    ) -> PromptBudgetFinding | None:
        """Plan-time check before authority; ``None`` means the compiled prompt fits.

        ``editor_text`` selects the counted form (decision 1064); ``None`` is the plain checklist.
        """


@dataclass(frozen=True, slots=True)
class CounterAdapter:
    """One family's registered counter row."""

    model_family: str
    # Label the merged VLM call names its edit target with (artifact-bound identifier).
    target_label: str
    load: Callable[..., PromptBudgetCounter]


_ADAPTERS: dict[str, CounterAdapter] = {}
_loaded = False


def register_counter_adapter(adapter: CounterAdapter) -> None:
    _ADAPTERS[adapter.model_family] = adapter


def _ensure_loaded() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    # Each adapter module registers its counter on import; imported here, not at module level,
    # so this registry has no import cycle with them. A new tokenizer family adds one line.
    from . import flux_prompt_tokens, qwen_prompt_tokens

    del flux_prompt_tokens, qwen_prompt_tokens


def counter_adapter(model_family: str) -> CounterAdapter:
    _ensure_loaded()
    adapter = _ADAPTERS.get(model_family)
    if adapter is None:
        raise ValueError(f"no prompt counter is registered for model_family {model_family!r}")
    return adapter


def load_prompt_counter(
    paths: ProjectPaths,
    *,
    contract: PromptContract,
    model_variant: str,
    tokenizer_path: str | Path,
) -> PromptBudgetCounter:
    """Load the verified counter of the contract's family from its pinned tokenizer files."""

    return counter_adapter(contract.model_family).load(
        paths, contract=contract, model_variant=model_variant, tokenizer_path=tokenizer_path
    )


def counter_matches(counter: object, contract: PromptContract | None, model_variant: str) -> bool:
    """Whether ``counter`` is the approved counter of this route's contract and variant."""

    return (
        contract is not None
        and getattr(counter, "model_family", None) == contract.model_family
        and bool(getattr(counter, "matches", lambda *_: False)(contract, model_variant))
    )


__all__ = [
    "PROMPT_RESERVED_TOKEN_CODE",
    "PROMPT_TOKENIZER_SETUP_CODE",
    "PROMPT_TOO_LONG_CODE",
    "CounterAdapter",
    "PromptBudgetCounter",
    "PromptBudgetFinding",
    "PromptBudgetOutcome",
    "PromptBudgetRoute",
    "PromptCounterSetupError",
    "SentEnvelope",
    "counter_adapter",
    "counter_matches",
    "load_prompt_counter",
    "register_counter_adapter",
]
