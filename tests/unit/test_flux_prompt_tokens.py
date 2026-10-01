"""The decision 64 FLUX.2 Klein prompt-token guard and its artifact binding.

Evidence class: ``unit``. Synthetic tokenizer files under a test-owned project root and
a test-owned manifest exercise every verification path; the fake tokenizer counts words
(``prompt_token_fakes``). One test counts with the real approved tokenizer when it is
installed locally and is skipped otherwise; it downloads nothing.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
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
from image_correction.flux2_editor import (
    FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS as LISTENER_QUALIFIED_PROMPT_CEILING_TOKENS,
)
from image_correction.flux_prompt_tokens import (
    FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS,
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
    destination: str = "models/test-tokenizer",
) -> ProjectPaths:
    """Write synthetic tokenizer files and approve a test-owned manifest of them."""

    directory = root.joinpath(*destination.split("/"), "tokenizer")
    directory.mkdir(parents=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    manifest = {
        "schema_version": 1,
        "source": "hugging_face",
        "repository": REPOSITORY,
        "revision": REVISION,
        "destination": destination,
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
    assert FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS == LISTENER_QUALIFIED_PROMPT_CEILING_TOKENS == 512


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
    assert counter.limit == FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS
    assert counter.count("paint the mug blue") == 4 + WRAPPER_TOKENS
    words = " ".join(["word"] * (FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS - WRAPPER_TOKENS))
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


# R2 WP12-B2d: a tiny synthetic tokenizer for the torch-free default counter. The template
# exercises every rendering setting the pinned transformers uses: trim_blocks (no newline
# after a block tag), lstrip_blocks (the indented ``if``), the loop-control extension
# (``break``), the non-escaping ``tojson``, ``raise_exception`` and a named special token.
TINY_TEMPLATE = (
    "{{ bos_token }}\n"
    "{% for message in messages %}\n"
    "{% if loop.index > 1 %}{% break %}{% endif %}\n"
    "{% if message.content == 'boom' %}{{ raise_exception('refused') }}{% endif %}\n"
    "  USER {{ message.content }} {{ message.content | tojson }}\n"
    "{% endfor %}\n"
    "   {% if add_generation_prompt %} ASSISTANT{% endif %}\n"
    "{% if not enable_thinking %} NOTHINK{% endif %}"
)
TINY_RENDERED = 'BOS\n  USER paint <b>& "paint <b>&"\n ASSISTANT NOTHINK'
TINY_CONFIG = {"bos_token": "BOS", "eos_token": None, "model_max_length": 8}


def _tiny_files(**replacements: bytes | None) -> dict[str, bytes]:
    """The three files the default counter reads; ``None`` drops one."""

    from tokenizers import Tokenizer, models, pre_tokenizers, processors

    vocabulary = {"[UNK]": 0, "[CLS]": 1, "BOS": 2, "USER": 3, "ASSISTANT": 4, "NOTHINK": 5}
    tiny = Tokenizer(models.WordLevel(vocabulary, unk_token="[UNK]"))
    tiny.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    # A post-processor token: the count includes it only with add_special_tokens=True,
    # which is the pinned ``Qwen2TokenizerFast.__call__`` default.
    tiny.post_processor = processors.TemplateProcessing(
        single="[CLS] $A", special_tokens=[("[CLS]", 1)]
    )
    files = {
        "tokenizer.json": tiny.to_str().encode("utf-8"),
        "chat_template.jinja": TINY_TEMPLATE.encode("utf-8"),
        "tokenizer_config.json": json.dumps(TINY_CONFIG).encode("utf-8"),
    }
    for name, data in replacements.items():
        file_name = {"tokenizer": "tokenizer.json", "template": "chat_template.jinja"}.get(
            name, "tokenizer_config.json"
        )
        if data is None:
            del files[file_name]
        else:
            files[file_name] = data
    return files


def _render(tokenizer: Any, prompt: str) -> str:
    return str(
        tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}, {"role": "user", "content": "second"}],
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=False,
        )
    )


def test_the_default_counter_renders_and_encodes_the_verified_bytes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _approve(monkeypatch, project_tmp, _tiny_files())
    verifications: list[Path] = []
    original = tokens_module._verify_tokenizer_files

    def counted(root: Path, directory: Path, expected: Any) -> dict[str, bytes]:
        verifications.append(directory)
        return original(root, directory, expected)

    monkeypatch.setattr(tokens_module, "_verify_tokenizer_files", counted)
    counter = _load(paths, tokenizer_loader=None)
    # The default counter is built from the verified bytes: one verification, no re-read.
    assert len(verifications) == 1
    assert _render(counter._tokenizer, "paint <b>&") == TINY_RENDERED
    # [CLS] BOS USER paint <b>& "paint <b>&" ASSISTANT NOTHINK
    assert counter.count("paint <b>&") == 9
    assert counter.count("x") == 7
    with pytest.raises(FluxPromptTokenizerError, match="could not be counted"):
        counter.count("boom")
    # The test seam verifies again after its own load.
    _load(paths)
    assert len(verifications) == 3


@pytest.mark.parametrize(
    ("replacements", "message"),
    [
        ({"config": None}, "lacks a required file"),
        ({"template": None}, "lacks a required file"),
        ({"template": b"{% if %}"}, "cannot load"),
        ({"template": b"\xff"}, "cannot load"),
        ({"tokenizer": b"{not json"}, "cannot load"),
        ({"config": b"{"}, "cannot load"),
        ({"config": b"[]"}, "cannot load"),
        ({"config": json.dumps({"bos_token": {"content": "BOS"}}).encode()}, "cannot load"),
        ({"config": json.dumps({"bos_token": ""}).encode()}, "cannot load"),
        # WP12-B2e QA P3-3: the mirrored environment has no AssistantTracker extension.
        ({"template": b"{% generation %}x{% endgeneration %}"}, "cannot load"),
    ],
    ids=[
        "no-config",
        "no-template",
        "template-syntax",
        "template-encoding",
        "tokenizer-json",
        "config-json",
        "config-array",
        "special-object",
        "special-empty",
        "generation-tag",
    ],
)
def test_the_default_counter_refuses_an_unusable_approved_file_set(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    replacements: dict[str, bytes | None],
    message: str,
) -> None:
    paths = _approve(monkeypatch, project_tmp, _tiny_files(**replacements))
    _refused(paths, message, tokenizer_loader=None)


def test_the_pinned_chat_tokenizer_refuses_other_call_shapes() -> None:
    tokenizer = tokens_module._load_pinned_chat_tokenizer(_tiny_files())
    with pytest.raises(ValueError, match="renders text only"):
        tokenizer.apply_chat_template(
            [{"role": "user", "content": "x"}],
            tokenize=True,
            add_generation_prompt=True,
            enable_thinking=False,
        )
    with pytest.raises(ValueError, match="never truncates"):
        tokenizer(TINY_RENDERED, truncation=True)
    # Defensive: a template that yields anything but text is refused, never counted.
    tokenizer._template = SimpleNamespace(render=lambda **_values: ["not", "text"])
    with pytest.raises(TypeError, match="did not return text"):
        _render(tokenizer, "x")


def test_an_undefined_strftime_now_call_is_uncountable_never_counted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP12-B2e QA P3-3: the mirrored environment has no ``strftime_now`` global."""

    template = b"{{ strftime_now('%Y') }} {{ messages[0].content }}"
    paths = _approve(monkeypatch, project_tmp, _tiny_files(template=template))
    counter = _load(paths, tokenizer_loader=None)
    with pytest.raises(FluxPromptTokenizerError, match="could not be counted") as caught:
        counter.count("paint")
    assert caught.value.code == PROMPT_TOKENIZER_SETUP_CODE


def test_the_approved_template_needs_nothing_the_mirror_leaves_out(project_root: Path) -> None:
    """WP12-B2e QA P3-3: the approved 4B template compiles without AssistantTracker.

    It calls no ``strftime_now`` and uses only built-in Jinja globals, filters the
    mirror defines and the variables the counter passes. Live artifact, CPU only:
    skipped when the approved tokenizer is not installed.
    """

    template_path = project_root / REAL_TOKENIZER / "chat_template.jinja"
    if not template_path.is_file():
        pytest.skip("the approved FLUX.2 Klein 4B tokenizer is not installed locally")
    import jinja2.ext
    import jinja2.meta
    from jinja2 import nodes
    from jinja2.sandbox import ImmutableSandboxedEnvironment

    environment = ImmutableSandboxedEnvironment(
        trim_blocks=True, lstrip_blocks=True, extensions=[jinja2.ext.loopcontrols]
    )
    # Parsing succeeds only when the template has no ``{% generation %}`` tag.
    tree = environment.parse(template_path.read_text(encoding="utf-8"))
    called = {
        node.node.name for node in tree.find_all(nodes.Call) if isinstance(node.node, nodes.Name)
    }
    assert called <= {"namespace", "raise_exception"}
    assert {node.name for node in tree.find_all(nodes.Filter)} <= {"length", "tojson"}
    passed = {
        "messages",
        "tools",
        "documents",
        "add_generation_prompt",
        "enable_thinking",
        *tokens_module._SPECIAL_TOKEN_NAMES,
    }
    # ``content`` and ``reasoning_content`` are set inside the template's own branches.
    undeclared = jinja2.meta.find_undeclared_variables(tree)
    assert "strftime_now" not in undeclared
    assert undeclared - {"content", "reasoning_content"} <= passed


def test_the_guard_never_imports_torch_or_transformers(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA P2-1, WP12-B2e QA P3-4: correction's own factory loads and counts without torch.

    The probe goes through ``openai_images_prompt_token_counter``, the function
    correction calls, with the external 4B profile re-homed to a test-owned root that
    holds the tiny tokenizer at the profile's ``prompt_tokenizer_path``.
    """

    _approve(
        monkeypatch,
        project_tmp,
        _tiny_files(),
        destination="models/editors/flux2-klein-native-mask/components",
    )
    approved = list(tokens_module._APPROVED_TOKENIZER_MANIFESTS["flux2-klein-4b"])
    probe = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from image_correction import config, external_openai_services, flux_prompt_tokens\n"
        "source, root = Path(sys.argv[1]), Path(sys.argv[2])\n"
        "flux_prompt_tokens._APPROVED_TOKENIZER_MANIFESTS = {\n"
        "    'flux2-klein-4b': tuple(json.loads(sys.argv[3]))\n"
        "}\n"
        "four_b = config.load_runtime_settings(\n"
        "    'configs/external-vllm-omni-flux2-klein.example.yaml', source\n"
        ")\n"
        "resolved = config.resolve_runtime_settings(four_b.settings, root)\n"
        "counter = external_openai_services.openai_images_prompt_token_counter(resolved)\n"
        "loaded = ('torch' in sys.modules, 'transformers' in sys.modules)\n"
        "print(type(counter._tokenizer).__name__, counter.count('paint <b>&'), *loaded)\n"
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            probe,
            str(project_root),
            str(project_tmp),
            json.dumps(approved),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert completed.stdout.split() == ["_PinnedChatTokenizer", "9", "False", "False"]


def test_an_editor_serve_binding_counts_before_transport(project_root: Path) -> None:
    if not (project_root / REAL_TOKENIZER).is_dir():
        pytest.skip("the approved FLUX.2 Klein 4B tokenizer is not installed locally")
    resolved = load_runtime_settings(
        "configs/r1-private-flux-evaluation.example.yaml", project_root
    )
    counter = openai_images_prompt_token_counter(resolved, "flux2-klein-images-edit")
    assert counter is not None
    assert (
        counter.limit
        == resolved.settings.editor.openai_images_routes[
            "flux2-klein-images-edit"
        ].flux_prompt_contract.max_tokens
    )


def test_an_external_flux_binding_without_its_tokenizer_is_a_setup_error(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = load_runtime_settings(
        "configs/external-vllm-omni-flux2-klein-9b.example.yaml", project_root
    )
    # No 9B tokenizer artifact is approved, so the 9B route never composes, and the error
    # says so instead of asking for an install that cannot help (WP12-B2d).
    with pytest.raises(
        ExternalServiceConfigurationError,
        match="cannot be set up: no approved tokenizer manifest exists for model variant "
        "flux2-klein-9b",
    ):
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
    long = " ".join(["cobalt"] * FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS)
    assert counter.count(long) > FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS and not counter.fits(long)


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
            max_length=FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS,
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
        if count == FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS and at_limit is None:
            at_limit = text
        elif count > FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS:
            over_limit = text
    assert at_limit is not None
    prompts.extend([at_limit, over_limit])
    for prompt in prompts:
        count = counter.count(prompt)
        assert kept_by_encoder_call(prompt) == min(count, FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS)
        assert counter.fits(prompt) is (count <= FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS)
    assert counter.fits(at_limit) and not counter.fits(over_limit)
    # R2 WP12-B2d: the torch-free counter renders the same text and encodes the same IDs
    # as the pinned Qwen2TokenizerFast, not merely the same count.
    torch_free = counter._tokenizer
    for prompt in prompts:
        conversation = [{"role": "user", "content": prompt}]
        options = {"tokenize": False, "add_generation_prompt": True, "enable_thinking": False}
        text = torch_free.apply_chat_template(conversation, **options)
        assert text == encoder_tokenizer.apply_chat_template(conversation, **options)
        assert torch_free(text, truncation=False)["input_ids"] == list(
            encoder_tokenizer(text, truncation=False)["input_ids"]
        )
