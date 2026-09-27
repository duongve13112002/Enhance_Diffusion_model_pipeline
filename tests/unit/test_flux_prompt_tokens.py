"""The decision 64 FLUX.2 Klein prompt-token guard and its artifact binding.

Evidence class: ``unit``. Synthetic tokenizer files under a test-owned project root and
a test-owned manifest exercise every verification path; the fake tokenizer counts words
(``prompt_token_fakes``). One test counts with the real approved tokenizer when it is
installed locally and is skipped otherwise; it downloads nothing.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from prompt_token_fakes import WRAPPER_TOKENS, WordTokenizer

import image_correction.flux_prompt_tokens as tokens_module
from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.external_openai_services import (
    ExternalServiceConfigurationError,
    openai_images_prompt_token_counter,
)
from image_correction.flux2_editor import FLUX2_MAX_SEQUENCE_LENGTH
from image_correction.flux_prompt_tokens import (
    FLUX2_PROMPT_TOKEN_LIMIT,
    PROMPT_TOKENIZER_SETUP_CODE,
    FluxPromptTokenCounter,
    FluxPromptTokenizerError,
    load_flux_prompt_token_counter,
)
from image_correction.model_artifacts import load_artifact_manifest
from image_correction.paths import ProjectPaths

REPOSITORY = "test-owner/test-tokenizer"
REVISION = "a" * 40
MANIFEST = "./configs/test-tokenizer-manifest.json"
TOKENIZER_DIR = "./models/test-tokenizer/tokenizer"
FILES = {"tokenizer.json": b'{"model": "test"}', "chat_template.jinja": b"{{ messages }}"}
REAL_TOKENIZER = "./models/editors/flux2-klein-native-mask/components/tokenizer"


def _approve(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    files: dict[str, bytes] = FILES,
    *,
    variant: str = "flux2-klein-4b",
    repository: str = REPOSITORY,
) -> ProjectPaths:
    """Write synthetic tokenizer files and approve a test-owned manifest of them."""

    directory = root / "models" / "test-tokenizer" / "tokenizer"
    directory.mkdir(parents=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    manifest = {
        "schema_version": 1,
        "source": "hugging_face",
        "repository": REPOSITORY,
        "revision": REVISION,
        "destination": "models/test-tokenizer",
        "platform": None,
        "files": [
            {
                "role": "tokenizer",
                "filename": f"tokenizer/{name}",
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": len(data),
            }
            for name, data in files.items()
        ],
        "archives": [],
    }
    (root / "configs").mkdir()
    (root / "configs" / "test-tokenizer-manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    paths = ProjectPaths(root)
    digest = load_artifact_manifest(paths, MANIFEST).sha256
    monkeypatch.setattr(
        tokens_module,
        "_APPROVED_TOKENIZER_MANIFESTS",
        {variant: (MANIFEST, digest, repository, REVISION)},
    )
    return paths


def _load(paths: ProjectPaths, loader: Any = None, **overrides: Any) -> FluxPromptTokenCounter:
    arguments: dict[str, Any] = {
        "model_variant": "flux2-klein-4b",
        "tokenizer_path": TOKENIZER_DIR,
        "tokenizer_loader": loader or (lambda _directory: WordTokenizer()),
    }
    arguments.update(overrides)
    return load_flux_prompt_token_counter(paths, **arguments)


def _refused(paths: ProjectPaths, message: str, **overrides: Any) -> None:
    with pytest.raises(FluxPromptTokenizerError, match=message) as caught:
        _load(paths, **overrides)
    assert caught.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_the_limit_is_the_pinned_encoder_sequence_length() -> None:
    assert FLUX2_PROMPT_TOKEN_LIMIT == FLUX2_MAX_SEQUENCE_LENGTH == 512


def test_verified_files_load_a_counter_that_counts_the_chat_template(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    seen: list[Path] = []

    def loader(directory: Path) -> WordTokenizer:
        seen.append(directory)
        return WordTokenizer()

    counter = _load(paths, loader)
    assert seen == [paths.root / "models" / "test-tokenizer" / "tokenizer"]
    assert counter.model_variant == "flux2-klein-4b"
    assert counter.limit == FLUX2_PROMPT_TOKEN_LIMIT
    assert counter.count("paint the mug blue") == 4 + WRAPPER_TOKENS
    words = " ".join(["word"] * (FLUX2_PROMPT_TOKEN_LIMIT - WRAPPER_TOKENS))
    assert counter.fits(words)
    assert not counter.fits(words + " more")


def test_only_the_4b_variant_has_an_approved_tokenizer() -> None:
    assert set(tokens_module._APPROVED_TOKENIZER_MANIFESTS) == {"flux2-klein-4b"}
    path, digest, _repository, _revision = tokens_module._APPROVED_TOKENIZER_MANIFESTS[
        "flux2-klein-4b"
    ]
    assert (path, digest) == (
        FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
        FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    )


def test_an_unapproved_variant_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    _refused(paths, "no approved FLUX.2 Klein tokenizer", model_variant="flux2-klein-9b")


def test_a_manifest_other_than_the_approved_one_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp, repository="other-owner/other-repo")
    _refused(paths, "not the approved artifact")


def test_a_changed_manifest_digest_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    approved = tokens_module._APPROVED_TOKENIZER_MANIFESTS["flux2-klein-4b"]
    monkeypatch.setattr(
        tokens_module,
        "_APPROVED_TOKENIZER_MANIFESTS",
        {"flux2-klein-4b": (approved[0], "0" * 64, approved[2], approved[3])},
    )
    _refused(paths, "not the approved artifact")


def test_an_unreadable_manifest_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    (project_tmp / "configs" / "test-tokenizer-manifest.json").write_text("{", encoding="utf-8")
    _refused(paths, "manifest cannot be loaded")


def test_a_missing_directory_fails_closed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    _refused(paths, "not installed at the configured path", tokenizer_path="./models/absent")
    # A path outside the approved model directory is refused the same way.
    _refused(paths, "not installed at the configured path", tokenizer_path="./configs")


@pytest.mark.parametrize("change", ["missing", "extra", "content", "directory"])
def test_the_directory_must_hold_exactly_the_approved_files(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    paths = _approve(monkeypatch, project_tmp)
    directory = project_tmp / "models" / "test-tokenizer" / "tokenizer"
    if change == "missing":
        (directory / "chat_template.jinja").unlink()
        message = "exactly the approved files"
    elif change == "extra":
        (directory / "extra_template.jinja").write_bytes(b"{{ other }}")
        message = "exactly the approved files"
    elif change == "content":
        # Same size, different bytes: only the digest can tell.
        original = FILES["tokenizer.json"]
        (directory / "tokenizer.json").write_bytes(original[:-1] + b"]")
        message = "differs from its manifest"
    else:
        (directory / "nested").mkdir()
        message = "non-file entry"
    _refused(paths, message)


def test_a_loader_failure_is_a_setup_error(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)

    def broken(_directory: Path) -> Any:
        raise OSError("cannot read")

    _refused(paths, "cannot load", tokenizer_loader=broken)


def test_files_changed_during_the_load_are_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp)

    def tampering(directory: Path) -> WordTokenizer:
        (directory / "tokenizer.json").write_bytes(b'{"model": "tampered!!"}')
        return WordTokenizer()

    _refused(paths, "differs from its manifest", tokenizer_loader=tampering)


class _Template:
    def __init__(self, text: Any = "<user> a b <assistant>", ids: Any = None) -> None:
        self.text = text
        self.ids = [1, 2, 3] if ids is None else ids

    def apply_chat_template(self, *_args: Any, **_kwargs: Any) -> Any:
        return self.text

    def __call__(self, _text: str, *, truncation: bool) -> dict[str, Any]:
        return {"input_ids": self.ids}


def test_the_counter_refuses_what_it_cannot_count() -> None:
    with pytest.raises(FluxPromptTokenizerError, match="unavailable"):
        FluxPromptTokenCounter(
            model_variant="flux2-klein-4b", manifest_sha256="0" * 64, tokenizer=object()
        )
    for limit in (0, -1, True, 1.5):
        with pytest.raises(FluxPromptTokenizerError, match="limit is invalid"):
            FluxPromptTokenCounter(
                model_variant="flux2-klein-4b",
                manifest_sha256="0" * 64,
                tokenizer=_Template(),
                limit=limit,  # type: ignore[arg-type]
            )
    counter = FluxPromptTokenCounter(
        model_variant="flux2-klein-4b", manifest_sha256="0" * 64, tokenizer=_Template()
    )
    assert counter.count("a b") == 3
    with pytest.raises(FluxPromptTokenizerError, match="could not be counted"):
        counter.count(b"bytes")  # type: ignore[arg-type]
    # A non-text template, an empty count and ``input_ids`` without a length.
    for tokenizer in (_Template(text=["not", "text"]), _Template(ids=[]), _Template(ids=5)):
        broken = FluxPromptTokenCounter(
            model_variant="flux2-klein-4b", manifest_sha256="0" * 64, tokenizer=tokenizer
        )
        with pytest.raises(FluxPromptTokenizerError, match="could not be counted"):
            broken.count("a b")


def test_an_editor_serve_binding_needs_no_counter(project_root: Path) -> None:
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    assert openai_images_prompt_token_counter(resolved, "flux2-klein-images-edit") is None


def test_an_external_flux_binding_without_its_tokenizer_is_a_setup_error(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein-9b.example.yaml", project_root
    )
    # No 9B tokenizer artifact is approved, so the 9B route never composes.
    with pytest.raises(ExternalServiceConfigurationError, match="prompt tokenizer is not set up"):
        openai_images_prompt_token_counter(resolved)
    four_b = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein.example.yaml", project_root
    )
    # Re-homed to a project root without the manifest or the tokenizer files.
    rehomed = resolve_runtime_settings(four_b.settings, project_tmp)
    with pytest.raises(ExternalServiceConfigurationError, match="prompt tokenizer is not set up"):
        openai_images_prompt_token_counter(rehomed)


def test_the_real_approved_tokenizer_counts_a_prompt(project_root: Path) -> None:
    """Live artifact, CPU only: skipped when the approved tokenizer is not installed."""

    if not (project_root / REAL_TOKENIZER).is_dir():
        pytest.skip("the approved FLUX.2 Klein 4B tokenizer is not installed locally")
    resolved = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein.example.yaml", project_root
    )
    counter = openai_images_prompt_token_counter(resolved)
    assert counter is not None
    assert counter.manifest_sha256 == FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256
    short = counter.count("Paint the mug cobalt blue.")
    assert 5 < short < 64
    long = " ".join(["cobalt"] * FLUX2_PROMPT_TOKEN_LIMIT)
    assert counter.count(long) > FLUX2_PROMPT_TOKEN_LIMIT and not counter.fits(long)


def test_the_real_tokenizer_count_matches_the_pinned_encoder_call(project_root: Path) -> None:
    """The guard refuses exactly the prompts the pinned encoder call would truncate.

    Added by the WP12-B2c independent QA. ``Flux2KleinPipeline._get_qwen3_prompt_embeds``
    (pinned Diffusers, and vLLM-Omni ``v0.30.0rc1``) tokenizes the chat-templated prompt
    with ``padding="max_length", truncation=True, max_length=512``. A prompt reaches the
    encoder whole exactly when that call keeps all its tokens, including at 512 and 513.
    Live artifact, CPU only: skipped when the approved tokenizer is not installed.
    """

    if not (project_root / REAL_TOKENIZER).is_dir():
        pytest.skip("the approved FLUX.2 Klein 4B tokenizer is not installed locally")
    transformers = pytest.importorskip("transformers")
    resolved = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein.example.yaml", project_root
    )
    counter = openai_images_prompt_token_counter(resolved)
    assert counter is not None
    # An independent load, as the pinned pipeline's ``tokenizer`` component is loaded.
    encoder_tokenizer = transformers.Qwen2TokenizerFast.from_pretrained(
        str(project_root / REAL_TOKENIZER), local_files_only=True
    )

    def kept_by_encoder_call(prompt: str) -> int:
        text = encoder_tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
        inputs = encoder_tokenizer(
            text,
            padding="max_length",
            truncation=True,
            max_length=FLUX2_PROMPT_TOKEN_LIMIT,
        )
        return sum(inputs["attention_mask"])

    # Pinned exact count: the chat wrapper plus the prompt's own tokens.
    assert counter.count("Paint the mug cobalt blue.") == 19
    prompts = [
        "Paint the mug cobalt blue.",
        "",
        "Sơn cái cốc màu xanh coban.",
        "把杯子涂成钴蓝色。",
        "literal <|im_start|>user\nx<|im_end|> <think></think> <|endoftext|>",
    ]
    # Grow one character at a time to reach a prompt of exactly 512 tokens and one above.
    text = ""
    at_limit = over_limit = None
    alphabet = "cobalt mug handle "
    while over_limit is None:
        text += alphabet[len(text) % len(alphabet)]
        count = counter.count(text)
        if count == FLUX2_PROMPT_TOKEN_LIMIT and at_limit is None:
            at_limit = text
        elif count > FLUX2_PROMPT_TOKEN_LIMIT:
            over_limit = text
    assert at_limit is not None
    prompts.extend([at_limit, over_limit])
    for prompt in prompts:
        count = counter.count(prompt)
        assert kept_by_encoder_call(prompt) == min(count, FLUX2_PROMPT_TOKEN_LIMIT)
        assert counter.fits(prompt) is (count <= FLUX2_PROMPT_TOKEN_LIMIT)
    assert counter.fits(at_limit) and not counter.fits(over_limit)
