"""CPU-only exact Qwen raw-template token and image-position preflight."""

from __future__ import annotations

import importlib
import math
import os
import stat
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import QWEN21_METADATA_MANIFEST_PATH, QWEN21_METADATA_MANIFEST_SHA256
from .model_artifacts import ArtifactManifestError, load_artifact_manifest
from .paths import ProjectPathError, ProjectPaths
from .prompt_budget import (
    CounterAdapter,
    PromptBudgetFinding,
    PromptBudgetRoute,
    PromptCounterSetupError,
    SentEnvelope,
    register_counter_adapter,
)
from .prompt_contract import PromptContract
from .qwen_condition_size import (
    QwenSizingError,
    QwenSizingPlan,
    build_sizing_plan,
    condition_dimensions_for_area,
)
from .qwen_condition_size import condition_dimensions as condition_dimensions
from .qwen_prompt_contract import (
    QWEN_MODEL_FAMILY,
    QWEN_PROCESSOR_FILES,
    QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
)
from .safe_artifact_io import read_bounded_project_file, require_safe_project_artifact_path

QWEN21_PROMPT_TOO_LONG = "prompt_too_long"
QWEN21_PROMPT_RESERVED_TOKEN = "prompt_reserved_token"
QWEN21_PROMPT_SETUP_REQUIRED = "prompt_tokenizer_setup_required"
_ROPE_POSITION_LIMIT = 8192  # Pinned QwenImage21Rope positive frame table.
_VAE_SCALE = 16  # Pinned QwenImage21 VAE latent scale.
_GEOMETRY_MULTIPLE = 32  # Pinned calculate_dimensions rounding multiple.
_MAX_PROCESSOR_FILE_BYTES = 64 * 1024 * 1024  # Bounded parser input.


def prompt_sizing_plan(
    contract: PromptContract,
    *,
    condition_sizes: Sequence[tuple[int, int]],
    target_size: tuple[int, int],
    max_side: int | None,
    max_pixels: int | None,
    max_reference_pixels: int | None,
) -> QwenSizingPlan | None:
    """Bind every non-default recount to the same production sizing contract."""
    if contract.condition_size_policy == "runtime_default":
        return None
    if contract.condition_resolution is None:
        # Only the output-area (SGLang) algorithm has no scalar, and it forbids these policies.
        raise QwenSizingError("sizing_plan_mismatch")
    plan = build_sizing_plan(
        contract.condition_size_policy,
        contract.condition_resolution,
        condition_sizes,
        max_side=max_side,
        max_pixels=max_pixels,
        max_reference_pixels=max_reference_pixels,
    )
    if plan.requested_output_size != target_size:
        raise QwenSizingError("sizing_plan_mismatch")
    return plan


def reference_floor_size(contract: PromptContract, sent: tuple[int, int]) -> tuple[int, int]:
    """Square stand-in for an unseen reference: the fewest RoPE frames any aspect ratio yields."""

    if contract.template_revision == QWEN_PROMPT_SGLANG_ALGORITHM_REVISION:
        side = max(
            _GEOMETRY_MULTIPLE,
            round(math.sqrt(sent[0] * sent[1]) / _GEOMETRY_MULTIPLE) * _GEOMETRY_MULTIPLE,
        )
    else:
        if contract.condition_resolution is None:
            raise QwenSizingError("invalid_condition_resolution")
        side = contract.condition_resolution
    return (side, side)


class QwenPromptError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class QwenPositionBudget:
    prompt_tokens: int
    text_tokens: int
    condition_frames: int
    target_frame: int

    @property
    def within_limit(self) -> bool:
        return self.target_frame < _ROPE_POSITION_LIMIT


class PinnedQwenTokenizer:
    """Minimal Rust tokenizer interface used by the pinned raw Qwen template."""

    def __init__(self, tokenizer: Any) -> None:
        self._tokenizer = tokenizer

    def __call__(self, text: str, add_special_tokens: bool = False) -> dict[str, list[int]]:
        if add_special_tokens:
            raise ValueError("Qwen admission never adds special tokens")
        return {"input_ids": list(self._tokenizer.encode(text, add_special_tokens=False).ids)}

    def reserved_tokens(self) -> tuple[str, ...]:
        decoder = self._tokenizer.get_added_tokens_decoder()
        return tuple(str(decoder[token_id].content) for token_id in sorted(decoder))

    def convert_tokens_to_ids(self, token: str) -> int:
        token_id = self._tokenizer.token_to_id(token)
        if type(token_id) is not int:
            raise KeyError("Qwen tokenizer lacks a required special token")
        return token_id


def prompt_position_budget(
    tokenizer: Any,
    prompt: str,
    *,
    condition_sizes: Sequence[tuple[int, int]],
    target_size: tuple[int, int],
    resolution: int | None,
    drop_tokens: int,
    output_area: int | None = None,
) -> QwenPositionBudget:
    """Count the raw template and RoPE frames; exactly one sizing basis is given.

    ``resolution`` is the fixed scalar of the WeeLLM algorithm; ``output_area`` is the
    requested output area of the SGLang algorithm.
    """

    if not condition_sizes:
        raise ValueError("Qwen editing requires a source condition image")
    if (resolution is None) == (output_area is None):
        raise ValueError("Qwen sizing needs exactly one of resolution and output area")
    placeholder = "<|vision_start|><|image_pad|><|vision_end|>"
    images = "".join(
        ("" if index == 1 else " ") + f"<image{index}>{placeholder}"
        for index in range(1, len(condition_sizes) + 1)
    )
    text = prompt if prompt else " "
    template = (
        "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"
        f"<|im_start|>user\n{images}{text}<|im_end|>\n<|im_start|>assistant\n"
    )
    token_ids = list(tokenizer(template, add_special_tokens=False)["input_ids"])
    pad_id = tokenizer.convert_tokens_to_ids("<|image_pad|>")
    pads = sum(token == pad_id for token in token_ids)
    if pads != len(condition_sizes) or drop_tokens < 0 or len(token_ids) <= drop_tokens:
        raise ValueError("Qwen prompt template tokenization is unexpected")
    prompt_tokens = len(tokenizer(text, add_special_tokens=False)["input_ids"])
    text_tokens = len(token_ids) - drop_tokens - pads
    frames = 0
    for width, height in condition_sizes:
        if output_area is not None:
            condition_width, condition_height = condition_dimensions_for_area(
                output_area, width, height
            )
        else:
            assert resolution is not None
            condition_width, condition_height = condition_dimensions(resolution, width, height)
        frames += max(condition_width // _VAE_SCALE, condition_height // _VAE_SCALE)
    del target_size  # The target block does not advance past its frame.
    return QwenPositionBudget(prompt_tokens, text_tokens, frames, text_tokens + frames)


class QwenPromptCounter:
    """One immutable verified processor with serialized tokenizer calls."""

    def __init__(self, tokenizer: PinnedQwenTokenizer, contract: PromptContract) -> None:
        self._tokenizer = tokenizer
        self.contract = contract
        self._drop_tokens = system_drop_tokens(tokenizer)
        self._reserved = reserved_tokens(tokenizer)
        self._lock = threading.Lock()

    def check(
        self,
        prompt: str,
        *,
        condition_sizes: Sequence[tuple[int, int]],
        target_size: tuple[int, int],
        max_prompt_characters: int,
        sizing_plan: QwenSizingPlan | None = None,
    ) -> QwenPositionBudget:
        if type(prompt) is not str or type(max_prompt_characters) is not int:
            raise QwenPromptError(QWEN21_PROMPT_SETUP_REQUIRED, "Qwen prompt inputs are invalid")
        if len(prompt) > max_prompt_characters:
            raise QwenPromptError(QWEN21_PROMPT_TOO_LONG, "Qwen prompt exceeds the character limit")
        if any(token in prompt for token in self._reserved):
            raise QwenPromptError(
                QWEN21_PROMPT_RESERVED_TOKEN,
                "Qwen instruction contains a reserved chat-template control token",
            )
        resolution = self.contract.condition_resolution
        output_area: int | None = None
        if self.contract.template_revision == QWEN_PROMPT_SGLANG_ALGORITHM_REVISION:
            if sizing_plan is not None:
                raise QwenPromptError(QWEN21_PROMPT_SETUP_REQUIRED, "Qwen sizing plan differs")
            output_area = target_size[0] * target_size[1]
        elif sizing_plan is not None:
            if (
                sizing_plan.condition_size_policy != self.contract.condition_size_policy
                or sizing_plan.configured_condition_resolution != resolution
                or sizing_plan.condition_input_sizes != tuple(condition_sizes)
                or sizing_plan.requested_output_size != target_size
            ):
                raise QwenPromptError(QWEN21_PROMPT_SETUP_REQUIRED, "Qwen sizing plan differs")
            resolution = sizing_plan.effective_condition_resolution
        elif self.contract.condition_size_policy != "runtime_default":
            raise QwenPromptError(QWEN21_PROMPT_SETUP_REQUIRED, "Qwen sizing plan is required")
        try:
            with self._lock:
                budget = prompt_position_budget(
                    self._tokenizer,
                    prompt,
                    condition_sizes=condition_sizes,
                    target_size=target_size,
                    resolution=resolution,
                    drop_tokens=self._drop_tokens,
                    output_area=output_area,
                )
        except (TypeError, ValueError, KeyError, ZeroDivisionError) as error:
            raise QwenPromptError(
                QWEN21_PROMPT_SETUP_REQUIRED, "Qwen prompt budget could not be computed"
            ) from error
        if budget.prompt_tokens > self.contract.max_prompt_tokens or not budget.within_limit:
            raise QwenPromptError(
                QWEN21_PROMPT_TOO_LONG,
                "Qwen instruction and condition images exceed the position budget",
            )
        return budget

    # ``PromptBudgetCounter`` protocol (``prompt_budget``): this class is the Qwen adapter.
    model_family = QWEN_MODEL_FAMILY

    @property
    def max_prompt_tokens(self) -> int:
        return self.contract.max_prompt_tokens

    def matches(self, contract: PromptContract, model_variant: str) -> bool:
        del model_variant  # One approved processor serves every Qwen variant.
        return self.contract == contract

    def check_sent(
        self,
        prompt: str,
        *,
        sizes: Sequence[tuple[int, int]],
        max_prompt_characters: int,
        envelope: SentEnvelope,
    ) -> PromptBudgetFinding | None:
        try:
            self.check(
                prompt,
                condition_sizes=sizes,
                target_size=sizes[0],
                max_prompt_characters=max_prompt_characters,
                sizing_plan=prompt_sizing_plan(
                    self.contract,
                    condition_sizes=sizes,
                    target_size=sizes[0],
                    max_side=envelope.max_side,
                    max_pixels=envelope.max_pixels,
                    max_reference_pixels=envelope.max_reference_pixels,
                ),
            )
        except QwenPromptError as error:
            if error.code == QWEN21_PROMPT_TOO_LONG:
                return PromptBudgetFinding("tokens_exceeded", error.code)
            return PromptBudgetFinding("budget_unsupported", error.code)
        except QwenSizingError as error:
            return PromptBudgetFinding("budget_unsupported", error.code, namespaced=False)
        return None

    def preflight(
        self,
        route: PromptBudgetRoute,
        plan: Any,
        *,
        source_size: tuple[int, int],
        references: Any,
        support_request: Any,
        rewritten_intent: Any,
        glossary: Any,
        editor_text: Any = None,
    ) -> PromptBudgetFinding | None:
        """Check the final indexed text and the sent condition geometry before authority.

        The pinned Qwen RoPE counts the sent source plus every ordered reference. With
        ``support_request`` (registration and import) each reference is counted at its exact
        hash-bound header size, which a Qwen route sends unchanged because it forbids a reference
        pixel cap. Pre-review has no reference bytes yet, so it counts each reference as a square
        condition, the fewest frames any aspect ratio yields: a plan refused there can never fit,
        and registration rechecks the exact sizes.
        """

        from .deterministic_composite import sent_geometry
        from .editor_contracts import MaskTransport
        from .flux_prompt_preflight import compile_flux_plan_prompt
        from .reference_prompt_compiler import ReferencePromptError

        ordered = tuple(
            dict.fromkeys(
                reference_id for edit in plan.edits for reference_id in edit.reference_ids
            )
        )
        if len(ordered) > route.max_reference_images:
            return PromptBudgetFinding(
                "budget_unsupported",
                reason=(
                    "Prompt budget is unsupported before authorization: "
                    f"{len(ordered)} reference images requested, the route allows "
                    f"{route.max_reference_images}"
                ),
            )
        unsupported = PromptBudgetFinding(
            "budget_unsupported", reason="Prompt budget is unsupported before authorization"
        )
        try:
            sent = sent_geometry(
                source_size[0], source_size[1], route.max_resolution, route.size_multiple
            )
            if sent[0] % route.size_multiple or sent[1] % route.size_multiple:
                return unsupported
            if support_request is None:
                reference_sizes: tuple[tuple[int, int], ...] = (
                    reference_floor_size(self.contract, sent),
                ) * len(ordered)
            else:
                reference_sizes = _exact_reference_sizes(ordered, references, support_request)
            prompt = compile_flux_plan_prompt(
                plan,
                projection=route.projection,
                mask_transport=MaskTransport.NONE,
                references=references,
                reference_tag_style=route.reference_tag_style,
                rewritten_intent=rewritten_intent,
                glossary=glossary,
                editor_text=editor_text,
                max_reference_images=route.max_reference_images,
            )
            # Route input limits are enforced again by the adapter and managed admission; the
            # plan here carries no geometry bound of its own (no source constant stands in for a
            # profile value).
            finding = self.check_sent(
                prompt,
                sizes=(sent, *reference_sizes),
                max_prompt_characters=route.max_prompt_characters,
                envelope=SentEnvelope(),
            )
        except ReferencePromptError:
            raise
        except (TypeError, ValueError):
            return unsupported
        return None if finding is None else unsupported


def _exact_reference_sizes(
    ordered: tuple[str, ...], references: Any, support_request: Any
) -> tuple[tuple[int, int], ...]:
    """Read each ordered reference's header size from its frozen-hash-bound bytes."""

    import hashlib

    from .image_headers import read_encoded_image_header
    from .support_assembly import ReferenceImageEvidence

    if not ordered:
        # A reference-free plan needs no reference evidence; its support request may
        # legitimately carry none.
        return ()
    evidence = support_request.evidence
    if references is None or evidence is None:
        raise ValueError("Qwen reference evidence is absent")
    digests: dict[str, set[str]] = {}
    for entry in references.editor_references:
        digests.setdefault(entry.reference_asset_id, set()).add(entry.reference_sha256)
    sizes: list[tuple[int, int]] = []
    for asset_id in ordered:
        image = evidence.reference_images.get(asset_id)
        if not isinstance(image, ReferenceImageEvidence) or digests.get(asset_id) != {
            hashlib.sha256(image.data).hexdigest()
        }:
            raise ValueError("Qwen reference bytes differ from the destination reference")
        header = read_encoded_image_header(
            image.data, max_image_pixels=support_request.max_image_pixels
        )
        sizes.append((header.width, header.height))
    return tuple(sizes)


def reserved_tokens(tokenizer: Any) -> tuple[str, ...]:
    try:
        tokens = tokenizer.reserved_tokens()
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise QwenPromptError(
            QWEN21_PROMPT_SETUP_REQUIRED, "Qwen reserved tokens are unreadable"
        ) from error
    if (
        type(tokens) is not tuple
        or not tokens
        or any(type(token) is not str or not token for token in tokens)
    ):
        raise QwenPromptError(QWEN21_PROMPT_SETUP_REQUIRED, "Qwen reserved tokens are unavailable")
    return tokens


def system_drop_tokens(tokenizer: Any) -> int:
    system = "<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n"
    return len(tokenizer(system, add_special_tokens=False)["input_ids"])


def load_verified_qwen_tokenizer(
    paths: ProjectPaths, *, tokenizer_path: str | Path
) -> PinnedQwenTokenizer:
    """Verify all approved processor files and build the tokenizer from verified bytes."""

    try:
        manifest = load_artifact_manifest(paths, QWEN21_METADATA_MANIFEST_PATH)
        if manifest.sha256 != QWEN21_METADATA_MANIFEST_SHA256:
            raise ValueError("Qwen processor manifest differs")
        directory = paths.resolve(
            tokenizer_path, approved_directories={"models"}, require_exists=True
        )
        require_safe_project_artifact_path(
            directory, project_root=paths.root, must_exist=True, require_file=False
        )
        expected = {
            name.removeprefix("processor/"): (size, digest)
            for name, size, digest in QWEN_PROCESSOR_FILES
        }
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        with os.scandir(directory) as entries:
            actual = set()
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if (
                    entry.is_symlink()
                    or not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & reparse
                ):
                    raise ValueError("Qwen processor contains a non-file entry")
                actual.add(entry.name)
        if actual != set(expected):
            raise ValueError("Qwen processor lacks exactly the approved files")
        verified: dict[str, bytes] = {}
        for name, (size, digest) in expected.items():
            verified[name] = read_bounded_project_file(
                directory / name,
                max_bytes=_MAX_PROCESSOR_FILE_BYTES,
                project_root=paths.root,
                expected_bytes=size,
                expected_sha256=digest,
            )
        tokenizers = importlib.import_module("tokenizers")
        try:
            parsed = tokenizers.Tokenizer.from_str(verified["tokenizer.json"].decode("utf-8"))
        except Exception as error:
            raise ValueError("Qwen tokenizer metadata cannot be parsed") from error
        return PinnedQwenTokenizer(parsed)
    except (ArtifactManifestError, ProjectPathError, OSError, ValueError, ImportError) as error:
        raise QwenPromptError(
            QWEN21_PROMPT_SETUP_REQUIRED, "the approved Qwen processor is unavailable or changed"
        ) from error


def load_qwen_prompt_counter(
    paths: ProjectPaths, *, tokenizer_path: str | Path, contract: PromptContract
) -> QwenPromptCounter:
    """Verify all approved processor files and build from verified tokenizer bytes."""

    return QwenPromptCounter(
        load_verified_qwen_tokenizer(paths, tokenizer_path=tokenizer_path), contract
    )


def _load_qwen_counter(
    paths: ProjectPaths,
    *,
    contract: PromptContract,
    model_variant: str,
    tokenizer_path: str | Path,
) -> QwenPromptCounter:
    del model_variant
    try:
        return load_qwen_prompt_counter(paths, tokenizer_path=tokenizer_path, contract=contract)
    except QwenPromptError as error:
        raise PromptCounterSetupError(
            "the approved Qwen prompt processor is not set up at prompt_tokenizer_path"
        ) from error


# The merged VLM call names its edit target with this artifact-bound label.
register_counter_adapter(
    CounterAdapter(
        model_family=QWEN_MODEL_FAMILY, target_label="qwen_image", load=_load_qwen_counter
    )
)
