"""R-245: the generator's own tokenizer is the prompt budget (no byte or character estimate).

Evidence classes, labelled per test:

* ``unit``: the config contract (rule, tokenizer path, manifest hash, FLUX ceiling, enabled
  generator needs a budget) and the Qwen position rule over a labelled word-count double.
* ``cpu live`` (real tokenizer files, CPU only, torch-free): golden token counts of the FLUX.2
  Klein chat template and the Qwen-Image-2.1 raw template, the 512 boundary, tamper refusals,
  and parity with the pinned encoder tokenizers. They skip cleanly when the approved local
  tokenizer snapshots are absent and download nothing.

Invariant: ``check`` accepts exactly the prompts whose ``count`` is within the limit; it never
truncates, and an unverifiable tokenizer is a precise setup refusal, never a smaller guess.
"""

from __future__ import annotations

import functools
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    QWEN21_METADATA_MANIFEST_PATH,
    QWEN21_METADATA_MANIFEST_SHA256,
    GenerationPipelineSettings,
)
from image_correction.flux_prompt_tokens import PROMPT_TOKENIZER_SETUP_CODE, PROMPT_TOO_LONG_CODE
from image_correction.generation_prompt_budget import (
    PROMPT_NOT_ENCODABLE_CODE,
    GeneratorTokenizerBudget,
    PromptBudgetError,
    build_generator_budget,
)
from image_correction.generation_registry import (
    PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B,
    PROMPT_BUDGET_RULE_QWEN_IMAGE21,
    PROMPT_BUDGET_UNSUPPORTED,
    GeneratorSettings,
)
from image_correction.paths import ProjectPaths
from tests.unit.generation_budget_doubles import word_budget

FLUX_TOKENIZER = "models/editors/flux2-klein-native-mask/components/tokenizer"
QWEN_PROCESSOR = "models/editors/qwen-image-2.1/official/processor"
RESERVED_CODE = "prompt_reserved_token"
FLUX_TEMPLATE_TOKENS = 12  # The Qwen3 chat template around an empty prompt (N080 finding 2).

# A self-built Vietnamese prompt of exactly 1,590 UTF-8 bytes. The original N080 text was not
# recorded; this fixture reproduces its size class (374 tokens in N080, 372 FLUX / 360 Qwen here).
_VI_SENTENCE = (
    "Một cô gái trẻ mặc chiếc áo dài màu đỏ thẫm đứng bên cạnh cây anh đào đang nở rộ trong "
    "buổi chiều tà, phía sau là ngôi chùa cổ rêu phong và con đường lát đá dẫn lên đồi, "
    "ánh nắng vàng dịu chiếu qua tán lá. "
)
_VI_TAIL = (
    "Một cô gái trẻ mặc chiếc áo dài màu đỏ thẫm đứng bên cạnh cây anh đào đang nở rộ trong "
    "buổi chiều tà, phía sau là ngôi chùa cổ rêu phong và con đường lát đá dẫn lên."
)
VIETNAMESE = _VI_SENTENCE * 5 + _VI_TAIL


def real_root(project_root: Path) -> Path | None:
    """The project root that holds the approved tokenizer snapshots, or ``None``.

    A task worktree (``<root>/.tmp/worktrees/<name>``) has no ``models/``; the canonical
    root owns the artifacts. Read-only: nothing is written to or downloaded into it.
    """

    candidates = [project_root]
    if project_root.parent.name == "worktrees" and project_root.parents[1].name == ".tmp":
        candidates.append(project_root.parents[2])
    for candidate in candidates:
        if (candidate / FLUX_TOKENIZER).is_dir() and (candidate / QWEN_PROCESSOR).is_dir():
            return candidate
    return None


@pytest.fixture
def real_paths(project_root: Path) -> ProjectPaths:
    root = real_root(project_root)
    if root is None:
        pytest.skip("the approved FLUX.2 Klein and Qwen-Image-2.1 tokenizers are not installed")
    return ProjectPaths(root)


def dev_generators(project_root: Path) -> dict[str, Any]:
    raw = yaml.safe_load((project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    generators: dict[str, Any] = raw["generation_pipeline"]["generators"]
    return generators


def enabled_generator(project_root: Path, name: str) -> GeneratorSettings:
    entry = deepcopy(dev_generators(project_root)[name])
    entry["client"]["request"]["mode"] = "qualification"
    return GeneratorSettings.model_validate(entry)


@pytest.fixture
def flux_budget(real_paths: ProjectPaths, project_root: Path) -> GeneratorTokenizerBudget:
    return build_generator_budget(real_paths, enabled_generator(project_root, "flux2-klein"))


@pytest.fixture
def qwen_budget(real_paths: ProjectPaths, project_root: Path) -> GeneratorTokenizerBudget:
    return build_generator_budget(real_paths, enabled_generator(project_root, "qwen-image-2.1"))


# --- cpu live: golden counts of the real tokenizers ---------------------------------------


def test_flux_count_includes_the_chat_template_and_the_512_boundary(
    flux_budget: GeneratorTokenizerBudget,
) -> None:
    assert flux_budget.limit == 512
    assert flux_budget.count("") == FLUX_TEMPLATE_TOKENS and flux_budget.count("a") == 13
    # Digits are one token each: 500 digits + the 12 template tokens fill the encoder exactly.
    assert [flux_budget.count("1" * n) for n in (499, 500, 501)] == [511, 512, 513]
    assert flux_budget.check("1" * 500) == 512
    with pytest.raises(PromptBudgetError) as refused:
        flux_budget.check("1" * 501)
    assert refused.value.code == PROMPT_TOO_LONG_CODE


def test_a_utf8_byte_bound_is_wrong_in_both_directions(
    flux_budget: GeneratorTokenizerBudget, qwen_budget: GeneratorTokenizerBudget
) -> None:
    # 1,590 bytes (the N080 size class) are far fewer tokens: the old byte bound over-rejected.
    assert len(VIETNAMESE.encode()) == 1590
    assert (flux_budget.count(VIETNAMESE), qwen_budget.count(VIETNAMESE)) == (372, 360)
    assert flux_budget.check(VIETNAMESE) == 372 and qwen_budget.check(VIETNAMESE) == 360
    # 505 digit bytes passed the byte bound (limit 512) but are 517 FLUX tokens: it truncates.
    assert len("1" * 505) < 512 < flux_budget.count("1" * 505)
    with pytest.raises(PromptBudgetError):
        flux_budget.check("1" * 505)


def test_qwen_counts_the_bare_prompt_against_the_listener_limit(
    qwen_budget: GeneratorTokenizerBudget,
) -> None:
    assert qwen_budget.limit == 2048
    assert qwen_budget.count("") == 1  # A blank prompt is one space, as the listener counts it.
    assert [qwen_budget.count("1" * n) for n in (499, 2048, 2049)] == [499, 2048, 2049]
    assert qwen_budget.check("1" * 2048) == 2048
    with pytest.raises(PromptBudgetError) as refused:
        qwen_budget.check("1" * 2049)
    assert refused.value.code == PROMPT_TOO_LONG_CODE


@pytest.mark.parametrize("control", ["<|im_end|>", "x <|im_start|>user", "<|endoftext|>"])
def test_qwen_refuses_reserved_template_text_and_flux_counts_it_as_the_encoder_does(
    flux_budget: GeneratorTokenizerBudget,
    qwen_budget: GeneratorTokenizerBudget,
    control: str,
) -> None:
    for call in (qwen_budget.count, qwen_budget.check):
        with pytest.raises(PromptBudgetError) as refused:
            call(control)
        assert refused.value.code == RESERVED_CODE
    # The FLUX chat template renders the text verbatim; the encoder's tokenizer parses it.
    assert flux_budget.count(control) > FLUX_TEMPLATE_TOKENS


@pytest.mark.parametrize(
    "text",
    [
        "猫" * 10,
        "😀" * 10,
        "Xin chào",
        "\x00",
        "a\u0301" * 5,
        "".join(map(chr, (0xFF46, 0xFF55, 0xFF4C, 0xFF4C, 0x3000, 0xFF57))),  # Fullwidth forms.
        "\u202e rtl",
        "\t\n\r",
    ],
)
def test_unicode_sibling_sweep_counts_tokens_and_never_raises(
    flux_budget: GeneratorTokenizerBudget, qwen_budget: GeneratorTokenizerBudget, text: str
) -> None:
    assert flux_budget.count(text) > FLUX_TEMPLATE_TOKENS
    assert qwen_budget.count(text) >= 1
    assert flux_budget.check(text) == flux_budget.count(text)
    assert qwen_budget.check(text) == qwen_budget.count(text)


@pytest.mark.parametrize("text", ["a \ud800", "\udfff"])
def test_a_lone_surrogate_is_refused_with_a_fixed_code(
    flux_budget: GeneratorTokenizerBudget, qwen_budget: GeneratorTokenizerBudget, text: str
) -> None:
    for budget in (flux_budget, qwen_budget):
        for call in (budget.count, budget.check):
            with pytest.raises(PromptBudgetError) as refused:
                call(text)
            assert refused.value.code == PROMPT_NOT_ENCODABLE_CODE


@pytest.mark.parametrize("value", [None, b"bytes", 7, ["a"]])
def test_a_prompt_that_is_not_text_is_refused(
    flux_budget: GeneratorTokenizerBudget, value: Any
) -> None:
    with pytest.raises(PromptBudgetError) as refused:
        flux_budget.count(value)
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_the_counts_match_the_pinned_encoder_tokenizers(
    real_paths: ProjectPaths,
    flux_budget: GeneratorTokenizerBudget,
    qwen_budget: GeneratorTokenizerBudget,
) -> None:
    """Parity with ``Qwen2TokenizerFast`` as the pinned pipelines call it (CPU, local files)."""

    transformers = pytest.importorskip("transformers")
    flux_tokenizer = transformers.Qwen2TokenizerFast.from_pretrained(
        str(real_paths.root / FLUX_TOKENIZER), local_files_only=True
    )
    qwen_tokenizer = transformers.Qwen2TokenizerFast.from_pretrained(
        str(real_paths.root / QWEN_PROCESSOR), local_files_only=True
    )
    corpus = ["", "a", "Paint the mug cobalt blue.", VIETNAMESE, "猫" * 40, "😀 mix 1234 \n tabs\t"]
    for text in corpus:
        chat = flux_tokenizer.apply_chat_template(
            [{"role": "user", "content": text}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        assert flux_budget.count(text) == len(flux_tokenizer(chat)["input_ids"])
        assert qwen_budget.count(text) == len(
            qwen_tokenizer(text if text else " ", add_special_tokens=False)["input_ids"]
        )


# --- cpu live: artifact verification and refusals -------------------------------------------


def tampered_project(project_tmp: Path, real_paths: ProjectPaths, *, flux: bool) -> ProjectPaths:
    """A test-owned project root with a copy of one approved snapshot and the real manifest."""

    manifest = FLUX2_KLEIN_COMPONENT_MANIFEST_PATH if flux else QWEN21_METADATA_MANIFEST_PATH
    source = real_paths.resolve(manifest, approved_directories={"configs"})
    target = project_tmp / source.relative_to(real_paths.root.resolve())
    target.parent.mkdir(parents=True)
    shutil.copyfile(source, target)
    relative = FLUX_TOKENIZER if flux else QWEN_PROCESSOR
    shutil.copytree(real_paths.root / relative, project_tmp / relative)
    return ProjectPaths(project_tmp)


def test_a_changed_tokenizer_file_is_a_setup_refusal_not_a_guess(
    project_tmp: Path, real_paths: ProjectPaths, project_root: Path
) -> None:
    paths = tampered_project(project_tmp, real_paths, flux=True)
    generator = enabled_generator(project_root, "flux2-klein")
    assert build_generator_budget(paths, generator).count("") == FLUX_TEMPLATE_TOKENS
    with (project_tmp / FLUX_TOKENIZER / "tokenizer.json").open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(PromptBudgetError) as refused:
        build_generator_budget(paths, generator)
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_a_qwen_processor_with_a_missing_or_extra_file_is_refused(
    project_tmp: Path, real_paths: ProjectPaths, project_root: Path, change: str
) -> None:
    paths = tampered_project(project_tmp, real_paths, flux=False)
    directory = project_tmp / QWEN_PROCESSOR
    if change == "missing":
        (directory / "merges.txt").unlink()
    else:
        (directory / "extra.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PromptBudgetError) as refused:
        build_generator_budget(paths, enabled_generator(project_root, "qwen-image-2.1"))
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_an_absent_tokenizer_directory_is_a_setup_refusal(
    project_tmp: Path, project_root: Path
) -> None:
    for name in ("flux2-klein", "qwen-image-2.1"):
        with pytest.raises(PromptBudgetError) as refused:
            build_generator_budget(ProjectPaths(project_tmp), enabled_generator(project_root, name))
        assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


# --- unit: the build refusals that need no tokenizer files -----------------------------------


def test_a_generator_without_a_prompt_budget_cannot_build(
    project_tmp: Path, project_root: Path
) -> None:
    generator = enabled_generator(project_root, "flux2-klein").model_copy(
        update={"prompt_budget": None}
    )
    with pytest.raises(PromptBudgetError) as refused:
        build_generator_budget(ProjectPaths(project_tmp), generator)
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_the_untraced_vllm_omni_qwen_route_is_refused_at_build(
    project_tmp: Path, project_root: Path
) -> None:
    omni = yaml.safe_load((project_root / "configs" / "linux-h200.yaml").read_text("utf-8"))
    raw = omni["generation_pipeline"]["generators"]["qwen-image-2.1"]
    assert raw["client"]["runtime"] == "vllm_omni" and "prompt_budget" not in raw
    forced = GeneratorSettings.model_validate(raw).model_copy(
        update={"prompt_budget": enabled_generator(project_root, "qwen-image-2.1").prompt_budget}
    )
    with pytest.raises(PromptBudgetError) as refused:
        build_generator_budget(ProjectPaths(project_tmp), forced)
    assert refused.value.code == PROMPT_BUDGET_UNSUPPORTED


def test_a_model_revision_the_tokenizer_is_not_approved_for_is_refused_at_build(
    project_tmp: Path, project_root: Path
) -> None:
    generator = enabled_generator(project_root, "flux2-klein")
    client = generator.client
    assert client is not None
    other = client.model_copy(update={"identity": {**client.identity, "model_revision": "other"}})
    with pytest.raises(PromptBudgetError) as refused:
        build_generator_budget(
            ProjectPaths(project_tmp), generator.model_copy(update={"client": other})
        )
    assert refused.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_a_budget_with_a_mismatched_rule_or_an_invalid_limit_is_refused() -> None:
    with pytest.raises(PromptBudgetError):
        GeneratorTokenizerBudget(
            rule=PROMPT_BUDGET_RULE_QWEN_IMAGE21,
            identity={},
            limit=10,
            manifest_sha256="0" * 64,
        )
    for limit in (0, -1, True, 1.5):
        with pytest.raises(PromptBudgetError):
            word_budget({}, limit)  # type: ignore[arg-type]


# --- unit: the Qwen position rule over a labelled word-count double ---------------------------
# ``WordTokenizer`` is a TEST DOUBLE (one token per word): the frame is words + 2 here.


def test_qwen_position_rule_refuses_a_frame_at_the_8192_rope_table() -> None:
    budget = word_budget({"model": "m"}, 20_000)
    at_edge = " ".join(["w"] * 8189)  # frame 8191: the last position that exists
    over = " ".join(["w"] * 8190)  # frame 8192: no RoPE position
    assert budget.count(at_edge) == budget.check(at_edge) == 8189
    assert budget.count(over) == 20_001  # more than the limit, so the generic overflow refuses
    with pytest.raises(PromptBudgetError) as refused:
        budget.check(over)
    assert refused.value.code == PROMPT_TOO_LONG_CODE


def test_the_budget_reports_its_identity_limit_and_evidence() -> None:
    budget = word_budget({"model": "m", "model_revision": "r"}, 7)
    assert budget.identity == {"model": "m", "model_revision": "r"} and budget.limit == 7
    budget.identity["model"] = "changed"  # The identity is a copy.
    assert budget.identity["model"] == "m"
    assert budget.evidence() == {
        "rule": PROMPT_BUDGET_RULE_QWEN_IMAGE21,
        "template": "qwen_image21_raw_system_user_assistant",
        "tokenizer_manifest_sha256": "0" * 64,
        "limit": 7,
    }


@settings(max_examples=60, deadline=None)
@given(words=st.lists(st.sampled_from(["a", "bb", "cc dd", "ee"]), max_size=40), extra=st.text())
def test_property_count_is_monotone_under_append(words: list[str], extra: str) -> None:
    budget = word_budget({}, 10_000)
    prompt = " ".join(words)
    safe = extra.replace("<|", "").replace("|>", "").encode("utf-8", "ignore").decode()
    assert budget.count(prompt + " " + safe) >= budget.count(prompt)


@settings(max_examples=80, deadline=None)
@given(size=st.integers(1, 30), limit=st.integers(1, 30))
def test_property_check_refuses_exactly_when_the_count_exceeds_the_limit(
    size: int, limit: int
) -> None:
    budget = word_budget({}, limit)
    prompt = " ".join(["w"] * size)
    if budget.count(prompt) > limit:
        with pytest.raises(PromptBudgetError) as refused:
            budget.check(prompt)
        assert refused.value.code == PROMPT_TOO_LONG_CODE
    else:
        assert budget.check(prompt) == budget.count(prompt)


@settings(max_examples=40, deadline=None)
@given(digits=st.integers(0, 700))
def test_property_the_real_flux_check_refuses_exactly_above_the_ceiling(digits: int) -> None:
    budget = _real_flux_budget()
    prompt = "1" * digits
    if budget.count(prompt) > 512:
        with pytest.raises(PromptBudgetError):
            budget.check(prompt)
    else:
        assert budget.check(prompt) == digits + FLUX_TEMPLATE_TOKENS


@functools.cache
def _real_flux_budget() -> GeneratorTokenizerBudget:
    here = Path(__file__).resolve().parents[2]
    root = real_root(here)
    if root is None:
        pytest.skip("the approved FLUX.2 Klein tokenizer is not installed")
    return build_generator_budget(ProjectPaths(root), enabled_generator(here, "flux2-klein"))


# --- unit: config contract (every new setting: validation, override, refusal) -----------------


def generation_block(project_root: Path) -> dict[str, Any]:
    raw = yaml.safe_load((project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    block: dict[str, Any] = deepcopy(raw["generation_pipeline"])
    return block


def with_budget(block: dict[str, Any], name: str = "flux2-klein", **changes: Any) -> dict[str, Any]:
    block["generators"][name]["prompt_budget"].update(changes)
    return block


def test_the_dev_profile_binds_each_generator_to_its_approved_tokenizer(
    project_root: Path,
) -> None:
    parsed = GenerationPipelineSettings.model_validate(generation_block(project_root))
    flux_entry = parsed.generators["flux2-klein"]
    qwen_entry = parsed.generators["qwen-image-2.1"]
    assert isinstance(flux_entry, GeneratorSettings) and isinstance(qwen_entry, GeneratorSettings)
    flux, qwen = flux_entry.prompt_budget, qwen_entry.prompt_budget
    assert flux is not None and qwen is not None
    assert (flux.rule, flux.tokenizer_manifest_sha256) == (
        PROMPT_BUDGET_RULE_FLUX2_KLEIN_4B,
        FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    )
    assert (qwen.rule, qwen.tokenizer_manifest_sha256) == (
        PROMPT_BUDGET_RULE_QWEN_IMAGE21,
        QWEN21_METADATA_MANIFEST_SHA256,
    )
    assert flux.tokenizer_path == "./" + FLUX_TOKENIZER
    assert qwen.tokenizer_path == "./" + QWEN_PROCESSOR


def test_the_tokenizer_path_is_overridable_inside_models_only(project_root: Path) -> None:
    block = with_budget(generation_block(project_root), tokenizer_path="./models/other/tokenizer")
    parsed = GenerationPipelineSettings.model_validate(block)
    entry = parsed.generators["flux2-klein"]
    assert isinstance(entry, GeneratorSettings)
    budget = entry.prompt_budget
    assert budget is not None and budget.tokenizer_path == "./models/other/tokenizer"
    for bad in (
        "./configs/tokenizer",
        "./models/../configs/tokenizer",
        "C:/elsewhere/models/tokenizer",
        "/etc/models/tokenizer",
        "",
        "./models/" + "x" * 600,
    ):
        refused = with_budget(generation_block(project_root), tokenizer_path=bad)
        with pytest.raises(ValueError):
            GenerationPipelineSettings.model_validate(refused)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("rule", "utf8_upper_bound"),
        ("rule", PROMPT_BUDGET_RULE_QWEN_IMAGE21),  # A Qwen rule on a FLUX generator.
        ("rule", 7),
        ("tokenizer_manifest_sha256", "0" * 64),  # Not the approved manifest.
        ("tokenizer_manifest_sha256", FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256.upper()),
        ("tokenizer_manifest_sha256", FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256[:63]),
        ("tokenizer_manifest_sha256", None),
        ("tokenizer_path", None),
        ("unknown_field", 1),
    ],
)
def test_every_prompt_budget_field_refuses_an_unapproved_value(
    project_root: Path, field: str, bad: Any
) -> None:
    block = with_budget(generation_block(project_root), **{field: bad})
    with pytest.raises(ValueError):
        GenerationPipelineSettings.model_validate(block)


def test_a_qwen_budget_on_a_qwen_generator_needs_the_qwen_manifest(project_root: Path) -> None:
    block = with_budget(
        generation_block(project_root),
        "qwen-image-2.1",
        tokenizer_manifest_sha256=FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    )
    with pytest.raises(ValueError, match="approved manifest"):
        GenerationPipelineSettings.model_validate(block)


def test_an_enabled_generator_without_a_budget_is_refused_not_estimated(
    project_root: Path,
) -> None:
    block = generation_block(project_root)
    del block["generators"]["flux2-klein"]["prompt_budget"]
    block["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    with pytest.raises(ValueError, match="requires prompt_budget"):
        GenerationPipelineSettings.model_validate(block)
    # Disabled, the same entry is only a reserved slot.
    block["generators"]["flux2-klein"]["client"]["request"]["mode"] = "disabled"
    GenerationPipelineSettings.model_validate(block)


def test_the_vllm_omni_qwen_route_cannot_be_enabled_or_given_a_budget(project_root: Path) -> None:
    raw = yaml.safe_load((project_root / "configs" / "linux-h200.yaml").read_text("utf-8"))
    block = raw["generation_pipeline"]
    entry = block["generators"]["qwen-image-2.1"]
    entry["client"]["request"]["mode"] = "qualification"
    with pytest.raises(ValueError, match=PROMPT_BUDGET_UNSUPPORTED):
        GenerationPipelineSettings.model_validate(block)
    entry["client"]["request"]["mode"] = "disabled"
    qwen_budget = dev_generators(project_root)["qwen-image-2.1"]["prompt_budget"]
    entry["prompt_budget"] = deepcopy(qwen_budget)
    with pytest.raises(ValueError, match=PROMPT_BUDGET_UNSUPPORTED):
        GenerationPipelineSettings.model_validate(block)


def test_a_flux_prompt_limit_above_the_encoder_ceiling_is_refused_and_a_lower_one_accepted(
    project_root: Path,
) -> None:
    block = generation_block(project_root)
    request = block["generators"]["flux2-klein"]["client"]["request"]
    request["max_prompt_tokens"] = 256
    parsed = GenerationPipelineSettings.model_validate(block)
    entry = parsed.generators["flux2-klein"]
    client = entry.client if isinstance(entry, GeneratorSettings) else None
    assert client is not None and client.request.max_prompt_tokens == 256
    request["max_prompt_tokens"] = 513
    with pytest.raises(ValueError):
        GenerationPipelineSettings.model_validate(block)


def test_every_shipped_profile_generator_carries_its_budget_or_is_a_disabled_reserved_slot(
    project_root: Path,
) -> None:
    checked = 0
    for profile in sorted((project_root / "configs").rglob("*.yaml")):
        raw = yaml.safe_load(profile.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            continue
        generators = (raw.get("generation_pipeline") or {}).get("generators") or {}
        for name, entry in generators.items():
            client = entry.get("client") if entry.get("kind") == "openai_images" else None
            if not isinstance(client, dict):
                continue
            checked += 1
            untraced = client["runtime"] == "vllm_omni" and "guidance_mode" not in client["request"]
            if untraced:
                assert "prompt_budget" not in entry, (profile, name)
                assert client["request"]["mode"] == "disabled", (profile, name)
            else:
                assert "prompt_budget" in entry, (profile, name)
    assert checked >= 6
