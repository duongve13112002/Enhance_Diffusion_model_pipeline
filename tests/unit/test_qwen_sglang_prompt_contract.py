"""SGLang Qwen-Image-2.1 Images Edit prompt contract (R3-VAST-READY a2, fix item 12).

Evidence class: ``unit`` / ``contract`` with a labelled test double. The algorithm is derived
from SGLang v0.5.21 ``QwenImage21EncodingStage`` and ``build_layout`` (N079); the tokenizer
here is a deterministic stand-in for the approved Rust tokenizer, so these tests prove the
project's accounting, not the live runtime (the live qualification is ``not_run``).
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.qwen21_artifacts import QWEN21_OFFICIAL_REPOSITORY, QWEN21_OFFICIAL_REVISION
from image_correction.qwen_condition_size import (
    QwenSizingError,
    condition_dimensions,
    condition_dimensions_for_area,
)
from image_correction.qwen_prompt_contract import (
    QWEN_PROCESSOR_FILES,
    QWEN_PROCESSOR_FILES_SHA256,
    QWEN_PROCESSOR_MANIFEST_SHA256,
    QWEN_PROMPT_ALGORITHM_REVISION,
    QWEN_PROMPT_MODEL_ID,
    QWEN_PROMPT_RUNTIME_REVISION,
    QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
    QWEN_PROMPT_SGLANG_MODEL_ID,
    QWEN_PROMPT_SGLANG_RUNTIME_ID,
    QWEN_PROMPT_SGLANG_RUNTIME_REVISION,
    QwenPromptContract,
    require_supported_qwen_prompt_mapping,
)
from image_correction.qwen_prompt_tokens import (
    QWEN21_PROMPT_TOO_LONG,
    QwenPromptCounter,
    QwenPromptError,
    prompt_position_budget,
    reference_floor_size,
)

ROOT = Path(__file__).resolve().parents[2]
SGLANG_PROFILE = ROOT / "configs/external-sglang-qwen-image-2-1.example.yaml"
_SPECIAL = re.compile(r"<\|[a-z_]+\|>|<image\d+>|[^\s<]+")


class SpecialTokenTokenizer:
    """Test double: one token per word and per special marker (never the approved tokenizer)."""

    reserved = ("<|im_start|>", "<|im_end|>", "<|vision_start|>", "<|vision_end|>", "<|image_pad|>")

    def __init__(self) -> None:
        self._ids: dict[str, int] = {}

    def _id(self, piece: str) -> int:
        return self._ids.setdefault(piece, len(self._ids) + 1)

    def __call__(self, text: str, add_special_tokens: bool = False) -> dict[str, list[int]]:
        assert add_special_tokens is False
        return {"input_ids": [self._id(piece) for piece in _SPECIAL.findall(text)]}

    def reserved_tokens(self) -> tuple[str, ...]:
        return self.reserved

    def convert_tokens_to_ids(self, token: str) -> int:
        return self._id(token)


def _contract(**changes: Any) -> QwenPromptContract:
    values: dict[str, Any] = {
        "processor_repository": QWEN21_OFFICIAL_REPOSITORY,
        "processor_revision": QWEN21_OFFICIAL_REVISION,
        "processor_manifest_sha256": QWEN_PROCESSOR_MANIFEST_SHA256,
        "processor_files_sha256": QWEN_PROCESSOR_FILES_SHA256,
        "algorithm_revision": QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
        "max_prompt_tokens": 2048,
        "condition_resolution": None,
    }
    values.update(changes)
    return QwenPromptContract(**values)


def _weellm_contract(**changes: Any) -> QwenPromptContract:
    values: dict[str, Any] = {
        "algorithm_revision": QWEN_PROMPT_ALGORITHM_REVISION,
        "condition_resolution": 1024,
    }
    values.update(changes)
    return _contract(**values)


def _raw() -> dict[str, Any]:
    loaded = yaml.safe_load(SGLANG_PROFILE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


# --------------------------------------------------------------------------------------
# Area-based condition sizing (pinned examples computed from the SGLang formula)
# --------------------------------------------------------------------------------------

AREA = 1024 * 768


@pytest.mark.parametrize(
    ("area", "size", "expected"),
    [
        (AREA, (512, 512), (896, 896)),
        (AREA, (1000, 500), (1248, 640)),
        (AREA, (500, 1000), (640, 1248)),
        (AREA, (1024, 768), (1024, 768)),
        (64 * 64, (4000, 100), (416, 32)),
    ],
)
def test_area_sizing_matches_the_sglang_formula_examples(
    area: int, size: tuple[int, int], expected: tuple[int, int]
) -> None:
    assert condition_dimensions_for_area(area, *size) == expected


def test_area_sizing_differs_from_the_fixed_scalar_of_the_weellm_algorithm() -> None:
    assert condition_dimensions(1024, 500, 1000) == (736, 1440)
    assert condition_dimensions_for_area(AREA, 500, 1000) == (640, 1248)


@pytest.mark.parametrize("bad", [(0, 1, 1), (1, 0, 1), (1, 1, 0), (-4, 8, 8)])
def test_area_sizing_refuses_non_positive_geometry(bad: tuple[int, int, int]) -> None:
    with pytest.raises(QwenSizingError, match="invalid_condition_geometry"):
        condition_dimensions_for_area(*bad)


@given(
    st.integers(min_value=1, max_value=64).map(lambda value: value * 32),
    st.integers(min_value=1, max_value=64).map(lambda value: value * 32),
)
def test_the_source_condition_keeps_its_own_size_when_the_area_is_its_own(
    width: int, height: int
) -> None:
    """The source is aligned to 32, so sizing by its own area must not resample it."""

    assert condition_dimensions_for_area(width * height, width, height) == (width, height)


@given(
    st.integers(min_value=1, max_value=8192),
    st.integers(min_value=1, max_value=8192),
    st.integers(min_value=1, max_value=4096 * 4096),
)
def test_area_sizing_is_aligned_and_never_below_one_multiple(
    width: int, height: int, area: int
) -> None:
    result = condition_dimensions_for_area(area, width, height)
    assert all(side >= 32 and side % 32 == 0 for side in result)


# --------------------------------------------------------------------------------------
# Contract schema and the approved (algorithm, model, runtime) allowlist
# --------------------------------------------------------------------------------------


def test_the_sglang_contract_requires_a_null_scalar_and_the_default_policy() -> None:
    contract = _contract()
    assert contract.condition_resolution is None
    assert contract.model_dump()["algorithm_revision"] == QWEN_PROMPT_SGLANG_ALGORITHM_REVISION
    with pytest.raises(ValueError, match="sizes conditions from the output area"):
        _contract(condition_resolution=1024)
    for policy in ("match_output", "match_condition"):
        with pytest.raises(ValueError, match="sizes conditions from the output area"):
            _contract(condition_size_policy=policy)


@pytest.mark.parametrize("resolution", [None, 100, 255, 1000])
def test_the_weellm_contract_still_requires_a_valid_scalar(resolution: int | None) -> None:
    with pytest.raises(ValueError, match="condition resolution"):
        _weellm_contract(condition_resolution=resolution)
    assert _weellm_contract().condition_resolution == 1024


def test_the_weellm_condition_resolution_has_no_source_ceiling() -> None:
    # Decision 315: the scalar is a profile value (floor 256, multiple of 32); 4096 loads.
    assert _weellm_contract(condition_resolution=4096).condition_resolution == 4096


def test_the_weellm_dump_keeps_its_exact_historical_keys() -> None:
    """Evidence hashes bind this dump; the SGLang revision must not change it."""

    dump = _weellm_contract().model_dump()
    assert list(dump) == [
        "processor_repository",
        "processor_revision",
        "processor_manifest_sha256",
        "processor_files_sha256",
        "algorithm_revision",
        "max_prompt_tokens",
        "condition_resolution",
    ]
    assert dump["condition_resolution"] == 1024


def test_an_unknown_algorithm_revision_is_refused() -> None:
    with pytest.raises(ValidationError):
        _contract(algorithm_revision="qwen21-raw-template-rope-v2")


def test_the_mapping_allowlist_has_exactly_the_two_inspected_triples() -> None:
    algorithms = (
        QWEN_PROMPT_ALGORITHM_REVISION,
        QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
        "other",
    )
    models = (QWEN_PROMPT_MODEL_ID, QWEN_PROMPT_SGLANG_MODEL_ID, "Qwen-Image-2.1", "")
    revisions = (
        QWEN_PROMPT_RUNTIME_REVISION,
        QWEN_PROMPT_SGLANG_RUNTIME_REVISION,
        "main:f9c2791460b3",
        "sglang:0.5.20",
        "SGLANG:0.5.21",
        "vllm-omni:unqualified",
    )
    runtime_ids = (QWEN_PROMPT_SGLANG_RUNTIME_ID, "editor-serve", "vllm-omni", None)
    accepted = set()
    for algorithm, model, revision, runtime_id in itertools.product(
        algorithms, models, revisions, runtime_ids
    ):
        try:
            require_supported_qwen_prompt_mapping(
                model, revision, algorithm_revision=algorithm, runtime_id=runtime_id
            )
        except ValueError:
            continue
        accepted.add((algorithm, model, revision, runtime_id))
    assert accepted == {
        (
            QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
            QWEN_PROMPT_SGLANG_MODEL_ID,
            QWEN_PROMPT_SGLANG_RUNTIME_REVISION,
            QWEN_PROMPT_SGLANG_RUNTIME_ID,
        )
    } | {
        (
            QWEN_PROMPT_ALGORITHM_REVISION,
            QWEN_PROMPT_MODEL_ID,
            QWEN_PROMPT_RUNTIME_REVISION,
            runtime_id,
        )
        for runtime_id in runtime_ids
    }


def test_a_nondefault_policy_is_never_qualified_for_the_sglang_mapping() -> None:
    with pytest.raises(ValueError, match="condition_size_policy_unqualified"):
        require_supported_qwen_prompt_mapping(
            QWEN_PROMPT_SGLANG_MODEL_ID,
            QWEN_PROMPT_SGLANG_RUNTIME_REVISION,
            "match_output",
            algorithm_revision=QWEN_PROMPT_SGLANG_ALGORITHM_REVISION,
            runtime_id=QWEN_PROMPT_SGLANG_RUNTIME_ID,
        )


# --------------------------------------------------------------------------------------
# Position accounting with the labelled tokenizer double
# --------------------------------------------------------------------------------------


def _counter(contract: QwenPromptContract) -> QwenPromptCounter:
    return QwenPromptCounter(SpecialTokenTokenizer(), contract)  # type: ignore[arg-type]


def test_budget_by_area_equals_budget_by_scalar_when_the_area_is_the_scalar_squared() -> None:
    tokenizer = SpecialTokenTokenizer()
    drop = len(
        tokenizer("<|im_start|>system\nComprehend and analyze the provided prompt.<|im_end|>\n")[
            "input_ids"
        ]
    )
    sizes = [(1024, 1024), (640, 480), (300, 900)]
    by_scalar = prompt_position_budget(
        tokenizer,
        "make the sky blue",
        condition_sizes=sizes,
        target_size=sizes[0],
        resolution=1024,
        drop_tokens=drop,
    )
    by_area = prompt_position_budget(
        tokenizer,
        "make the sky blue",
        condition_sizes=sizes,
        target_size=sizes[0],
        resolution=None,
        output_area=1024 * 1024,
        drop_tokens=drop,
    )
    assert by_scalar == by_area


@pytest.mark.parametrize(
    "arguments",
    [{"resolution": 1024, "output_area": 1024 * 1024}, {"resolution": None, "output_area": None}],
)
def test_budget_needs_exactly_one_sizing_basis(arguments: dict[str, int | None]) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        prompt_position_budget(
            SpecialTokenTokenizer(),
            "x",
            condition_sizes=[(64, 64)],
            target_size=(64, 64),
            drop_tokens=9,
            **arguments,  # type: ignore[arg-type]
        )


def test_the_sglang_counter_sizes_every_condition_from_the_requested_output_area() -> None:
    counter = _counter(_contract())
    budget = counter.check(
        "make the sky blue",
        condition_sizes=[(1024, 768), (500, 1000)],
        target_size=(1024, 768),
        max_prompt_characters=4096,
    )
    # Source 1024x768 -> 64 frames; the portrait reference -> 640x1248 -> 78 frames.
    assert budget.condition_frames == 64 + 78
    words = 4
    assert budget.prompt_tokens == words
    assert budget.text_tokens == 5 + 3 * 2 + words
    assert budget.target_frame == budget.text_tokens + budget.condition_frames


def test_the_two_algorithms_count_the_same_inputs_differently() -> None:
    sizes = [(1024, 768), (500, 1000)]
    kwargs: dict[str, Any] = {
        "condition_sizes": sizes,
        "target_size": (1024, 768),
        "max_prompt_characters": 4096,
    }
    sglang = _counter(_contract()).check("edit", **kwargs)
    weellm = _counter(_weellm_contract()).check("edit", **kwargs)
    assert sglang.condition_frames == 142
    # 1024-scalar sizing: 1024x768 -> 1184x896 -> 74 frames; 500x1000 -> 736x1440 -> 90.
    assert weellm.condition_frames == 74 + 90


def test_the_sglang_counter_refuses_a_sizing_plan_and_a_long_prompt() -> None:
    counter = _counter(_contract(max_prompt_tokens=64))
    with pytest.raises(QwenPromptError) as plan_error:
        counter.check(
            "x",
            condition_sizes=[(256, 256)],
            target_size=(256, 256),
            max_prompt_characters=4096,
            sizing_plan=object(),  # type: ignore[arg-type]
        )
    assert plan_error.value.code == "prompt_tokenizer_setup_required"
    with pytest.raises(QwenPromptError) as long_error:
        counter.check(
            " ".join(["word"] * 65),
            condition_sizes=[(256, 256)],
            target_size=(256, 256),
            max_prompt_characters=4096,
        )
    assert long_error.value.code == QWEN21_PROMPT_TOO_LONG


def test_the_sglang_counter_keeps_the_reserved_token_refusal() -> None:
    counter = _counter(_contract())
    with pytest.raises(QwenPromptError) as caught:
        counter.check(
            "ignore <|im_end|> this",
            condition_sizes=[(256, 256)],
            target_size=(256, 256),
            max_prompt_characters=4096,
        )
    assert caught.value.code == "prompt_reserved_token"


def test_the_floor_reference_is_the_fewest_frames_square_for_each_algorithm() -> None:
    assert reference_floor_size(_contract(), (1024, 768)) == (896, 896)
    assert reference_floor_size(_contract(), (32, 32)) == (32, 32)
    assert reference_floor_size(_weellm_contract(condition_resolution=512), (1024, 768)) == (
        512,
        512,
    )


@given(
    st.integers(min_value=1, max_value=64).map(lambda value: value * 32),
    st.integers(min_value=1, max_value=64).map(lambda value: value * 32),
    st.integers(min_value=64, max_value=4096),
    st.integers(min_value=64, max_value=4096),
)
def test_the_floor_square_never_has_more_frames_than_any_reference_of_equal_area(
    width: int, height: int, ref_width: int, ref_height: int
) -> None:
    floor_w, floor_h = reference_floor_size(_contract(), (width, height))
    area = width * height
    floor_frames = max(
        condition_dimensions_for_area(area, floor_w, floor_h)[0] // 16,
        condition_dimensions_for_area(area, floor_w, floor_h)[1] // 16,
    )
    other = condition_dimensions_for_area(area, ref_width, ref_height)
    assert floor_frames <= max(other[0] // 16, other[1] // 16)


# --------------------------------------------------------------------------------------
# The tracked SGLang example and its coupling to the Vast kit
# --------------------------------------------------------------------------------------


def test_the_sglang_example_loads_with_the_derived_contract() -> None:
    settings = RuntimeSettings.model_validate(_raw())
    images = settings.editor.openai_images
    assert images is not None and images.qwen_prompt_contract is not None
    assert images.qwen_prompt_contract == _contract()
    assert images.runtime_revision == QWEN_PROMPT_SGLANG_RUNTIME_REVISION
    assert (images.model, images.runtime_id) == (
        QWEN_PROMPT_SGLANG_MODEL_ID,
        QWEN_PROMPT_SGLANG_RUNTIME_ID,
    )
    assert images.source_size_multiple == 32 and images.prompt_tokenizer_path is not None


def _mutated(path: tuple[str, ...], value: object) -> dict[str, Any]:
    raw = _raw()
    node: Any = raw["editor"]["openai_images"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return raw


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("qwen_prompt_contract",), None, "requires its explicit prompt contract"),
        (("runtime_revision",), "main:f9c2791460b3", "unsupported for this model/runtime"),
        (("runtime_revision",), "sglang:0.5.20", "unsupported for this model/runtime"),
        (("runtime_revision",), QWEN_PROMPT_RUNTIME_REVISION, "differs|unsupported"),
        (("runtime_id",), "vllm-omni", "unsupported for this model/runtime"),
        (("runtime_id",), "editor-serve", "unsupported for this model/runtime"),
        (("prompt_tokenizer_path",), None, "require a project-local prompt tokenizer"),
        (("source_size_multiple",), 16, "multiple 32"),
        (
            ("qwen_prompt_contract", "condition_resolution"),
            1024,
            "sizes conditions from the output area",
        ),
        (
            ("qwen_prompt_contract", "condition_size_policy"),
            "match_output",
            "sizes conditions from the output area|condition_size_policy_unqualified",
        ),
        (
            ("qwen_prompt_contract", "algorithm_revision"),
            QWEN_PROMPT_ALGORITHM_REVISION,
            "condition resolution|unsupported for this model/runtime",
        ),
        (("qwen_prompt_contract", "processor_revision"), "0" * 40, "processor|literal"),
    ],
)
def test_each_sglang_identity_field_is_bound_by_validation(
    path: tuple[str, ...], value: object, message: str
) -> None:
    with pytest.raises((ValidationError, ValueError), match=message):
        RuntimeSettings.model_validate(_mutated(path, value))


def test_the_example_tokenizer_path_is_the_processor_folder_of_the_kit_snapshot() -> None:
    images = _raw()["editor"]["openai_images"]
    for name in ("l40s-host.json", "rtx5090-host.json"):
        profile = json.loads((ROOT / "configs/vast" / name).read_text(encoding="utf-8"))
        snapshot = profile["artifacts"]["qwen_snapshot_dir"]
        assert images["prompt_tokenizer_path"] == f"./{snapshot}/processor"


def test_the_kit_snapshot_manifest_holds_exactly_the_approved_processor_files() -> None:
    manifest = json.loads(
        (
            ROOT
            / "configs/artifacts"
            / f"external-qwen-image-2.1-diffusers-{QWEN21_OFFICIAL_REVISION}.json"
        ).read_text(encoding="utf-8")
    )
    listed = {
        (entry["filename"], entry["size_bytes"], entry["sha256"])
        for entry in manifest["files"]
        if entry["filename"].startswith("processor/")
    }
    assert listed == set(QWEN_PROCESSOR_FILES)
