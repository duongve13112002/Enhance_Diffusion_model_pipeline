"""The generator's own tokenizer behind the generation pipeline's prompt budget (R-245).

A :class:`GeneratorTokenizerBudget` implements the ``GeneratorPromptBudget`` protocol of
``prompt_enhancement`` with the real tokenizer of the selected generator, built torch-free
from the verified local snapshot files (exact file set, sizes and SHA-256 of the approved
manifest). There is no byte or character estimate: a tokenizer that is missing, changed or
unapproved is a precise setup error, never a smaller guess.

Two rules, one per encoder template (the tokenizer bytes are identical, the templates are
not, so artifacts and rules stay per route):

* ``flux2_klein_4b_chat``: the Qwen3 chat-templated prompt (the template alone is 12 tokens)
  must fit the explicit ``request.max_prompt_tokens`` sent to the route. Over-limit
  prompts are refused. Prompt text holding a control string of
  the tokenizer (``<|im_end|>``, ``<|im_start|>``, every added token) is refused, as on the
  Qwen route: prompt text must not alter the template.
* ``qwen_image21_raw``: the bare prompt must fit ``request.max_prompt_tokens`` (the listener
  limit), and the raw template minus the dropped system block must stay below the 8192
  RoPE positions. Reserved chat-template control text is refused, as the listener does.

Gemini has no local tokenizer (its tokenizer is unpublished), so :class:`GeminiCharacterBudget`
is a documented-limit gate, never a token count: ``count`` is the prompt's code points times
the configured ``max_tokens_per_character`` assumption, and the limit is the configured
character ceiling times the same factor. It states what it is in its evidence.

This module is imported only by ``generation_pipeline_runtime``; no evidence-hash scope
closure may import it.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Final

from .flux_prompt_tokens import (
    PROMPT_TOKENIZER_SETUP_CODE,
    PROMPT_TOO_LONG_CODE,
    FluxPromptTokenCounter,
    FluxPromptTokenizerError,
    load_flux_prompt_token_counter,
)
from .gemini_generator import gemini_generator_revision
from .generation_registry import (
    PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B,
    PROMPT_BUDGET_RULE_QWEN_IMAGE21,
    PROMPT_BUDGET_UNSUPPORTED,
    GeminiGeneratorSettings,
    GeneratorSettings,
    approved_prompt_budget,
    prompt_budget_route_refusal,
)
from .paths import ProjectPaths
from .qwen_prompt_tokens import (
    QWEN21_PROMPT_RESERVED_TOKEN,
    PinnedQwenTokenizer,
    QwenPromptError,
    load_verified_qwen_tokenizer,
    reserved_tokens,
    system_drop_tokens,
)

# Protocol-bound code of a prompt that holds chat-template control text (same on both routes).
PROMPT_RESERVED_TOKEN_CODE: Final = QWEN21_PROMPT_RESERVED_TOKEN
# Protocol-bound refusal code of a prompt that no tokenizer can encode (a lone surrogate).
PROMPT_NOT_ENCODABLE_CODE: Final = "prompt_not_encodable"
# Pinned QwenImage21Rope positive frame table (N052): positions at or above it do not exist.
_QWEN_ROPE_POSITIONS: Final = 8192
# Artifact-bound template ids recorded in the pipeline evidence.
_FLUX_TEMPLATE_ID: Final = "qwen3_chat_add_generation_prompt_no_thinking"
_QWEN_TEMPLATE_ID: Final = "qwen_image21_raw_system_user_assistant"
# Artifact-bound: the Qwen-Image-2.1 raw template pieces (``pipeline_qwenimage21.py``).
_QWEN_TEMPLATE_PREFIX: Final = (
    "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n<|im_start|>user\n"
)
_QWEN_TEMPLATE_SUFFIX: Final = "<|im_end|>\n<|im_start|>assistant\n"


class PromptBudgetError(RuntimeError):
    """A prompt budget refusal or setup failure with a fixed, payload-free ``code``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class GeneratorTokenizerBudget:
    """``GeneratorPromptBudget`` over one verified generator tokenizer.

    ``identity`` equals the generator client's identity (the protocol requires it) and
    ``limit`` is ``request.max_prompt_tokens``. ``count`` returns the rule's token count;
    when the Qwen position rule is violated it returns more than ``limit`` so the generic
    overflow check refuses it. ``check`` raises the precise typed refusal. Counting is
    serialized because a tokenizer backend is not safe to reconfigure from two threads.
    """

    def __init__(
        self,
        *,
        rule: str,
        identity: Mapping[str, str],
        limit: int,
        manifest_sha256: str,
        flux: FluxPromptTokenCounter | None = None,
        qwen: PinnedQwenTokenizer | None = None,
    ) -> None:
        if type(limit) is not int or limit < 1:
            raise PromptBudgetError(
                PROMPT_TOKENIZER_SETUP_CODE, "the prompt token limit is invalid"
            )
        if (rule == PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B) != (flux is not None) or (
            (rule == PROMPT_BUDGET_RULE_QWEN_IMAGE21) != (qwen is not None)
        ):
            raise PromptBudgetError(PROMPT_TOKENIZER_SETUP_CODE, "the prompt rule has no tokenizer")
        self._rule = rule
        self._identity = dict(identity)
        self._limit = limit
        self._manifest_sha256 = manifest_sha256
        self._flux = flux
        self._qwen = qwen
        self._lock = threading.Lock()
        self._drop = 0
        self._reserved: tuple[str, ...] = ()
        if flux is not None:
            try:
                self._reserved = flux.reserved_tokens()
            except FluxPromptTokenizerError as error:
                raise PromptBudgetError(
                    PROMPT_TOKENIZER_SETUP_CODE, "the FLUX tokenizer control tokens are unreadable"
                ) from error
        if qwen is not None:
            try:
                self._drop = system_drop_tokens(qwen)
                self._reserved = reserved_tokens(qwen)
            except QwenPromptError as error:
                raise PromptBudgetError(error.code, "the Qwen tokenizer cannot be read") from error

    @property
    def identity(self) -> dict[str, str]:
        return dict(self._identity)

    @property
    def limit(self) -> int:
        return self._limit

    def evidence(self) -> dict[str, str | int]:
        """Which tokenizer, rule and limit measured a prompt (recorded in the lineage)."""

        return {
            "rule": self._rule,
            "template": _FLUX_TEMPLATE_ID if self._flux is not None else _QWEN_TEMPLATE_ID,
            "tokenizer_manifest_sha256": self._manifest_sha256,
            "limit": self._limit,
        }

    def count(self, prompt: str) -> int:
        """The rule's token count of ``prompt``; see the class docstring for Qwen."""

        bare, frame = self._measure(prompt)
        if frame is not None and frame >= _QWEN_ROPE_POSITIONS:
            return max(bare, self._limit + 1)
        return bare

    def check(self, prompt: str) -> int:
        """Return the token count, or raise the precise refusal for an unfit prompt."""

        bare, frame = self._measure(prompt)
        if bare > self._limit or (frame is not None and frame >= _QWEN_ROPE_POSITIONS):
            raise PromptBudgetError(
                PROMPT_TOO_LONG_CODE,
                f"the prompt exceeds the generator budget: {bare} tokens counted, "
                f"limit {self._limit}, {_QWEN_ROPE_POSITIONS} positions",
            )
        return bare

    def _measure(self, prompt: str) -> tuple[int, int | None]:
        """``(counted tokens, Qwen template frame or None)``."""

        if type(prompt) is not str:
            raise PromptBudgetError(PROMPT_TOKENIZER_SETUP_CODE, "the prompt is not text")
        try:
            prompt.encode("utf-8")
        except UnicodeEncodeError as error:
            raise PromptBudgetError(
                PROMPT_NOT_ENCODABLE_CODE, "the prompt is not valid Unicode text"
            ) from error
        # Control text would alter the chat template (FLUX) or the raw template (Qwen).
        if any(token in prompt for token in self._reserved):
            raise PromptBudgetError(
                PROMPT_RESERVED_TOKEN_CODE,
                "the prompt contains a reserved chat-template control token",
            )
        if self._flux is not None:
            try:
                return self._flux.count(prompt), None
            except FluxPromptTokenizerError as error:
                raise PromptBudgetError(
                    PROMPT_TOKENIZER_SETUP_CODE, "the FLUX prompt tokens could not be counted"
                ) from error
        assert self._qwen is not None
        # The listener counts a blank prompt as one space (the template needs user text).
        text = prompt if prompt else " "
        try:
            with self._lock:
                bare = len(self._qwen(text, add_special_tokens=False)["input_ids"])
                templated = len(
                    self._qwen(
                        f"{_QWEN_TEMPLATE_PREFIX}{text}{_QWEN_TEMPLATE_SUFFIX}",
                        add_special_tokens=False,
                    )["input_ids"]
                )
        except (TypeError, ValueError, KeyError) as error:
            raise PromptBudgetError(
                PROMPT_TOKENIZER_SETUP_CODE, "the Qwen prompt tokens could not be counted"
            ) from error
        frame = templated - self._drop
        if bare < 1 or frame < 1:
            raise PromptBudgetError(
                PROMPT_TOKENIZER_SETUP_CODE, "the Qwen prompt tokens could not be counted"
            )
        return bare, frame


# Protocol-bound rule id recorded in the evidence of a Gemini character gate.
PROMPT_BUDGET_RULE_GEMINI_CHARACTERS: Final = "gemini_character_gate"
PROMPT_BUDGET_RULE_OPENAI_IMAGE_CHARACTERS: Final = "openai_image_character_gate"


def gemini_prompt_limit(settings: GeminiGeneratorSettings) -> int:
    """The assumed-token ceiling of a Gemini prompt: effective character ceiling x factor."""

    return settings.max_prompt_characters * settings.max_tokens_per_character


class GeminiCharacterBudget:
    """``GeneratorPromptBudget`` of a hosted Gemini generator: a character gate, not tokens.

    ``count`` is ``len(prompt) * max_tokens_per_character`` (an assumed upper bound that the
    configuration validator keeps within ``max_input_tokens``) and ``limit`` is the effective
    character ceiling times the same factor, so ``count <= limit`` iff the prompt is within
    the configured character ceiling. Text no provider request can carry (a
    NUL or a lone surrogate) is refused, never replaced.
    """

    def __init__(self, settings: GeminiGeneratorSettings, identity: Mapping[str, str]) -> None:
        try:
            expected = gemini_generator_revision(settings)
        except ValueError:
            # A model the reviewed table lacks, or one that is not an image model.
            expected = None
        if expected is None or identity.get("model_revision") != expected:
            raise PromptBudgetError(
                PROMPT_TOKENIZER_SETUP_CODE, "the Gemini prompt gate is approved for another model"
            )
        self._identity = dict(identity)
        self._limit = gemini_prompt_limit(settings)
        self._factor = settings.max_tokens_per_character

    @property
    def identity(self) -> dict[str, str]:
        return dict(self._identity)

    @property
    def limit(self) -> int:
        return self._limit

    def evidence(self) -> dict[str, str | int]:
        return {
            "rule": PROMPT_BUDGET_RULE_GEMINI_CHARACTERS,
            "unit": "code_points_times_assumed_tokens_per_character",
            "tokens_per_character": self._factor,
            "limit": self.limit,
        }

    def count(self, prompt: str) -> int:
        return self._validated(prompt) * self._factor

    def check(self, prompt: str) -> int:
        counted = self.count(prompt)
        if counted > self.limit:
            raise PromptBudgetError(
                PROMPT_TOO_LONG_CODE,
                f"the prompt exceeds the generator budget: {counted} counted, limit {self.limit}",
            )
        return counted

    @staticmethod
    def _validated(prompt: str) -> int:
        if type(prompt) is not str:
            raise PromptBudgetError(PROMPT_TOKENIZER_SETUP_CODE, "the prompt is not text")
        try:
            prompt.encode("utf-8")
        except UnicodeEncodeError as error:
            raise PromptBudgetError(
                PROMPT_NOT_ENCODABLE_CODE, "the prompt is not valid Unicode text"
            ) from error
        if "\x00" in prompt:
            raise PromptBudgetError(PROMPT_NOT_ENCODABLE_CODE, "the prompt holds a NUL character")
        return len(prompt)


class OpenAIImageCharacterBudget(GeminiCharacterBudget):
    """The same character gate for the OpenAI Images service, whose documented limit already
    counts characters (``openai_image.max_prompt_chars``)."""

    def __init__(self, max_prompt_characters: int, identity: Mapping[str, str]) -> None:
        self._identity = dict(identity)
        self._limit = max_prompt_characters
        # Protocol-bound: the provider's limit is stated in characters, so one counts as one.
        self._factor = 1

    def evidence(self) -> dict[str, str | int]:
        return {
            "rule": PROMPT_BUDGET_RULE_OPENAI_IMAGE_CHARACTERS,
            "unit": "code_points",
            "limit": self.limit,
        }


def build_generator_budget(
    paths: ProjectPaths, generator: GeneratorSettings
) -> GeneratorTokenizerBudget:
    """Verify the generator's pinned tokenizer files and build its budget.

    Refuses (never estimates) a generator without ``prompt_budget``, a ``(rule, runtime)``
    route outside the traced allowlist and a tokenizer directory that is absent or differs
    from the approved manifest.
    """

    client, binding = generator.client, generator.prompt_budget
    if client is None or binding is None:
        raise PromptBudgetError(PROMPT_TOKENIZER_SETUP_CODE, "the generator has no prompt_budget")
    # Allowlist: only a traced (rule, runtime) pair gets a budget; every other route is refused.
    refusal = prompt_budget_route_refusal(binding.rule, client.runtime)
    if refusal is not None:
        raise PromptBudgetError(PROMPT_BUDGET_UNSUPPORTED, refusal)
    manifest_sha256, revision = approved_prompt_budget(binding.rule)
    if binding.tokenizer_manifest_sha256 != manifest_sha256:
        raise PromptBudgetError(
            PROMPT_TOKENIZER_SETUP_CODE, "the tokenizer manifest is not the approved artifact"
        )
    # The tokenizer is approved for one model revision; another revision may template differently.
    if client.identity["model_revision"] != revision:
        raise PromptBudgetError(
            PROMPT_TOKENIZER_SETUP_CODE, "the prompt rule is approved for another model revision"
        )
    limit = client.request.max_prompt_tokens
    if binding.rule == PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B:
        try:
            counter = load_flux_prompt_token_counter(
                paths,
                model_variant="flux2-klein-4b",
                tokenizer_path=binding.tokenizer_path,
                limit=limit,
            )
        except FluxPromptTokenizerError as error:
            raise PromptBudgetError(
                PROMPT_TOKENIZER_SETUP_CODE, "the approved FLUX.2 Klein tokenizer is unavailable"
            ) from error
        return GeneratorTokenizerBudget(
            rule=binding.rule,
            identity=client.identity,
            limit=limit,
            manifest_sha256=manifest_sha256,
            flux=counter,
        )
    try:
        tokenizer = load_verified_qwen_tokenizer(paths, tokenizer_path=binding.tokenizer_path)
    except QwenPromptError as error:
        raise PromptBudgetError(error.code, "the approved Qwen processor is unavailable") from error
    return GeneratorTokenizerBudget(
        rule=binding.rule,
        identity=client.identity,
        limit=limit,
        manifest_sha256=manifest_sha256,
        qwen=tokenizer,
    )


__all__ = [
    "PROMPT_NOT_ENCODABLE_CODE",
    "PROMPT_RESERVED_TOKEN_CODE",
    "GeminiCharacterBudget",
    "GeneratorTokenizerBudget",
    "OpenAIImageCharacterBudget",
    "PromptBudgetError",
    "build_generator_budget",
    "gemini_prompt_limit",
]
