"""Client-side FLUX.2 Klein prompt-token guard for external Images Edit routes.

R2 WP12-B2c decision 64 (research N041): the pinned vLLM-Omni FLUX.2 Klein pipeline
tokenizes the chat-templated prompt with ``truncation=True`` at 512 tokens, so an
over-long prompt is silently cut rather than refused. Before correction calls an
external FLUX.2 Klein route it therefore counts the exact prompt it will send, with the
project's approved FLUX.2 Klein tokenizer, and refuses a prompt over the limit. The
count uses the same chat template and arguments as the managed listener
(``flux2_editor.require_prompts_within_encoder_limit``) and the pinned vLLM-Omni pipeline
(``_get_qwen3_prompt_embeds``: ``add_generation_prompt=True``, ``enable_thinking=False``).

The tokenizer is artifact-bound: its files must be exactly the ``tokenizer`` files of
the approved component manifest, each with the manifest's size and SHA-256, in one
project-local directory with no other entry. A missing, extra or changed file is a
precise setup error; there is no estimate and no skipped check. Only the FLUX.2 Klein 4B
tokenizer is approved; a 9B route has no approved tokenizer manifest and fails closed.

R2 WP12-B2d (QA P2-1): the counter is built from the verified file bytes with the Rust
``tokenizers`` library and the Jinja chat template. It never imports torch or
transformers into the correction process; token-for-token parity with the pinned
``Qwen2TokenizerFast`` is a checked test.

R2 WP12-B2e (QA P3-3): the Jinja environment mirrors only the part of the pinned
transformers 5.17.0 ``_compile_jinja_template`` environment that the approved template
uses: an ``ImmutableSandboxedEnvironment`` with ``trim_blocks``, ``lstrip_blocks`` and the
``loopcontrols`` extension, transformers' non-escaping ``tojson`` filter and the
``raise_exception`` global. It leaves out the ``AssistantTracker`` extension (the
``{% generation %}`` tag) and the ``strftime_now`` global, because the approved 4B
template uses neither (a test reads it). A template that used either would fail closed
as a setup error and never count differently: an unknown tag does not compile at load,
and a call of the undefined ``strftime_now`` raises at render, which the counter reports
as an uncountable prompt.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import stat
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
)
from .flux_prompt_contract import FLUX_MODEL_FAMILY
from .model_artifacts import (
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    load_artifact_manifest,
)
from .paths import ProjectPathError, ProjectPaths
from .prompt_budget import (
    PROMPT_RESERVED_TOKEN_CODE,
    PROMPT_TOKENIZER_SETUP_CODE,
    PROMPT_TOO_LONG_CODE,
    CounterAdapter,
    PromptBudgetFinding,
    PromptBudgetRoute,
    PromptCounterSetupError,
    SentEnvelope,
    register_counter_adapter,
)
from .prompt_contract import PromptContract
from .safe_artifact_io import read_bounded_project_file, require_safe_project_artifact_path

# Protocol-bound parser limit of one approved tokenizer file (the largest, tokenizer.json,
# is 11.4 MB); the manifest's exact size is enforced as well.
_MAX_TOKENIZER_FILE_BYTES: Final = 64 * 1024 * 1024
# Artifact-bound: the manifest directory prefix of the tokenizer files.
_TOKENIZER_PREFIX: Final = "tokenizer/"
# Artifact-bound: the approved tokenizer files the torch-free counter reads (all of them
# must also be in the manifest); the other approved files are verified but unused.
_TOKENIZER_JSON: Final = "tokenizer.json"
_CHAT_TEMPLATE: Final = "chat_template.jinja"
_TOKENIZER_CONFIG: Final = "tokenizer_config.json"
# Artifact-bound: the named special tokens the pinned transformers 5.17.0 passes to a chat
# template (``SpecialTokensMixin.SPECIAL_TOKENS_ATTRIBUTES``); WP12-B2d QA P3-3 aligned
# this label with the configuration audit.
_SPECIAL_TOKEN_NAMES: Final = (
    "bos_token",
    "eos_token",
    "unk_token",
    "sep_token",
    "pad_token",
    "cls_token",
    "mask_token",
)


class FluxPromptTokenizerError(PromptCounterSetupError):
    """The approved FLUX.2 Klein tokenizer is missing, changed or cannot count a prompt."""

    code = PROMPT_TOKENIZER_SETUP_CODE


class FluxPromptTokenizerUnapprovedError(FluxPromptTokenizerError):
    """The FLUX.2 Klein variant has no approved tokenizer manifest (no install can fix it)."""


# Artifact-bound: the approved tokenizer manifest of each FLUX.2 Klein variant, as
# ``(manifest path, manifest SHA-256, repository, revision)``. Only the 4B components
# manifest is approved; it is the tokenizer the managed listener loads.
_APPROVED_TOKENIZER_MANIFESTS: Mapping[str, tuple[str, str, str, str]] = MappingProxyType(
    {
        "flux2-klein-4b": (
            FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
            FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
            FLUX2_KLEIN_REPOSITORY,
            FLUX2_KLEIN_REVISION,
        ),
    }
)


class FluxPromptTokenCounter:
    """Count one prompt's chat-templated tokens with a verified FLUX.2 Klein tokenizer.

    Instances come from ``load_flux_prompt_token_counter``. Counting is serialized,
    because a fast tokenizer's backend is not safe to reconfigure from two threads.
    """

    def __init__(
        self,
        *,
        model_variant: str,
        manifest_sha256: str,
        tokenizer: Any,
        limit: int,
    ) -> None:
        template = getattr(tokenizer, "apply_chat_template", None)
        if not callable(tokenizer) or not callable(template):
            raise FluxPromptTokenizerError("FLUX prompt tokenizer is unavailable")
        if type(limit) is not int or limit < 1:
            raise FluxPromptTokenizerError("FLUX prompt token limit is invalid")
        self.model_variant = model_variant
        self.manifest_sha256 = manifest_sha256
        self.limit = limit
        self._tokenizer = tokenizer
        self._lock = threading.Lock()

    def count(self, prompt: str) -> int:
        """Return the number of tokens the FLUX.2 Klein text encoder would read."""

        if type(prompt) is not str:
            raise FluxPromptTokenizerError("FLUX prompt tokens could not be counted")
        with self._lock:
            try:
                text = self._tokenizer.apply_chat_template(
                    [{"role": "user", "content": prompt}],
                    tokenize=False,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
                if type(text) is not str:
                    raise TypeError("chat template did not return text")
                count = len(self._tokenizer(text, truncation=False)["input_ids"])
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise FluxPromptTokenizerError("FLUX prompt tokens could not be counted") from error
        if count < 1:
            raise FluxPromptTokenizerError("FLUX prompt tokens could not be counted")
        return count

    def reserved_tokens(self) -> tuple[str, ...]:
        """The control strings of the verified tokenizer files (never a hand-written list)."""

        try:
            tokens = self._tokenizer.reserved_tokens()
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise FluxPromptTokenizerError("FLUX reserved tokens are unreadable") from error
        if (
            type(tokens) is not tuple
            or not tokens
            or any(type(token) is not str or not token for token in tokens)
        ):
            raise FluxPromptTokenizerError("FLUX reserved tokens are unavailable")
        return tokens

    def has_reserved_token(self, prompt: str) -> bool:
        """Whether the encoder would read part of ``prompt`` as a chat control token."""

        return any(token in prompt for token in self.reserved_tokens())

    def fits(self, prompt: str) -> bool:
        """Return whether ``prompt`` reaches the text encoder without truncation."""

        return self.count(prompt) <= self.limit

    # ``PromptBudgetCounter`` protocol (``prompt_budget``): this class is the FLUX adapter.
    model_family = FLUX_MODEL_FAMILY

    @property
    def max_prompt_tokens(self) -> int:
        return self.limit

    def matches(self, contract: PromptContract, model_variant: str) -> bool:
        return (
            self.model_variant == model_variant
            and self.limit == contract.max_prompt_tokens
            and self.manifest_sha256 == contract.tokenizer.manifest_sha256
        )

    def check_sent(
        self,
        prompt: str,
        *,
        sizes: Sequence[tuple[int, int]],
        max_prompt_characters: int,
        envelope: SentEnvelope,
    ) -> PromptBudgetFinding | None:
        del sizes, envelope  # The FLUX encoder reads text only.
        if len(prompt) > max_prompt_characters:
            return PromptBudgetFinding("characters_exceeded", PROMPT_TOO_LONG_CODE)
        try:
            if self.has_reserved_token(prompt):
                return PromptBudgetFinding("budget_unsupported", PROMPT_RESERVED_TOKEN_CODE)
            if self.fits(prompt):
                return None
        except FluxPromptTokenizerError:
            return PromptBudgetFinding("compile_failed", PROMPT_TOKENIZER_SETUP_CODE)
        return PromptBudgetFinding("tokens_exceeded", PROMPT_TOO_LONG_CODE)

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
        """Measure the compiled prompt against the route's limits (``None``: it fits).

        The finding names which failure happened (too many characters, too many tokens, a
        compiler or tokenizer error) with the measured values, so a refusal can be replayed
        without the plan. A chat control token in the text is refused by its code alone.
        """

        del source_size, support_request
        from .flux_prompt_preflight import compile_flux_plan_prompt
        from .reference_prompt_compiler import ReferencePromptError
        from .requirement_planner import provider_failure_detail

        characters: int | None = None
        try:
            prompt = compile_flux_plan_prompt(
                plan,
                projection=route.projection,
                mask_transport=route.mask_transport,
                references=references,
                rewritten_intent=rewritten_intent,
                glossary=glossary,
                editor_text=editor_text,
                max_reference_images=route.max_reference_images,
            )
            characters = len(prompt)
            if characters > route.max_prompt_characters:
                return PromptBudgetFinding(
                    "characters_exceeded",
                    PROMPT_TOO_LONG_CODE,
                    prompt_characters=characters,
                )
            if self.has_reserved_token(prompt):
                return PromptBudgetFinding("budget_unsupported", PROMPT_RESERVED_TOKEN_CODE)
            if self.fits(prompt):
                return None
            # ``fits`` decides; the count only measures the refusal for its evidence.
            return PromptBudgetFinding(
                "tokens_exceeded",
                PROMPT_TOO_LONG_CODE,
                prompt_characters=characters,
                prompt_tokens=self.count(prompt),
            )
        except ReferencePromptError:
            raise
        except (TypeError, ValueError, FluxPromptTokenizerError) as error:
            return PromptBudgetFinding(
                "compile_failed",
                PROMPT_TOKENIZER_SETUP_CODE,
                prompt_characters=characters,
                error_class=provider_failure_detail(error).partition(":")[0],
            )


class _PinnedChatTokenizer:
    """The two calls the counter makes, over verified tokenizer bytes, without torch.

    ``apply_chat_template`` renders the verified ``chat_template.jinja`` as the pinned
    transformers ``render_jinja_template`` does for one conversation, in the mirrored
    environment subset the module docstring lists; ``__call__``
    encodes with the verified ``tokenizer.json`` and its own post-processor, as the pinned
    ``Qwen2TokenizerFast.__call__`` does with ``add_special_tokens=True``.
    """

    __slots__ = ("_special_tokens", "_template", "_template_error", "_tokenizer")

    def __init__(
        self,
        *,
        tokenizer: Any,
        template: Any,
        template_error: type[Exception],
        special_tokens: Mapping[str, str],
    ) -> None:
        self._tokenizer = tokenizer
        self._template = template
        self._template_error = template_error
        self._special_tokens = dict(special_tokens)

    def apply_chat_template(
        self,
        conversation: Sequence[Mapping[str, str]],
        *,
        tokenize: bool,
        add_generation_prompt: bool,
        enable_thinking: bool,
    ) -> str:
        if tokenize is not False:
            raise ValueError("the FLUX prompt counter renders text only")
        try:
            # transformers passes its named special tokens, then the call's keywords.
            rendered = self._template.render(
                **self._special_tokens,
                messages=[dict(message) for message in conversation],
                tools=None,
                documents=None,
                add_generation_prompt=add_generation_prompt,
                enable_thinking=enable_thinking,
            )
        except self._template_error as error:
            raise ValueError("the FLUX chat template cannot render the prompt") from error
        if type(rendered) is not str:
            raise TypeError("the FLUX chat template did not return text")
        return rendered

    def reserved_tokens(self) -> tuple[str, ...]:
        """The control strings of the verified files: added tokens plus named special tokens.

        Prompt text containing one is parsed by the encoder's tokenizer as control text
        (it can open or close a chat turn), so it is not an ordinary prompt.
        """

        decoder = self._tokenizer.get_added_tokens_decoder()
        added = [str(decoder[token_id].content) for token_id in sorted(decoder)]
        named = [self._special_tokens[name] for name in sorted(self._special_tokens)]
        return tuple(dict.fromkeys([*added, *named]))

    def __call__(self, text: str, *, truncation: bool) -> dict[str, list[int]]:
        if truncation is not False:
            raise ValueError("the FLUX prompt counter never truncates")
        encoding = self._tokenizer.encode(text, add_special_tokens=True)
        return {"input_ids": [int(token) for token in encoding.ids]}


def _special_tokens(config_bytes: bytes) -> dict[str, str]:
    """Return the named special tokens of the verified ``tokenizer_config.json``."""

    config = loads_bounded(config_bytes.decode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
    if type(config) is not dict:
        raise ValueError("FLUX tokenizer configuration is not an object")
    tokens: dict[str, str] = {}
    for name in _SPECIAL_TOKEN_NAMES:
        value = config.get(name)
        if value is None:
            continue
        if type(value) is not str or not value:
            # The approved file names each token as a plain string; any other form is a
            # different artifact, not something to reinterpret.
            raise ValueError("FLUX tokenizer special token is not a plain string")
        tokens[name] = value
    return tokens


def _load_pinned_chat_tokenizer(files: Mapping[str, bytes]) -> _PinnedChatTokenizer:
    """Build the torch-free counter from the verified file bytes; nothing is re-read."""

    missing = {_TOKENIZER_JSON, _CHAT_TEMPLATE, _TOKENIZER_CONFIG} - set(files)
    if missing:
        raise FluxPromptTokenizerError("FLUX tokenizer manifest lacks a required file")
    tokenizers = importlib.import_module("tokenizers")
    jinja_sandbox = importlib.import_module("jinja2.sandbox")
    jinja_ext = importlib.import_module("jinja2.ext")
    jinja_exceptions = importlib.import_module("jinja2.exceptions")
    template_error: type[Exception] = jinja_exceptions.TemplateError

    def raise_exception(message: str) -> None:
        raise template_error(message)

    def tojson(
        value: Any,
        ensure_ascii: bool = False,
        indent: int | None = None,
        separators: tuple[str, str] | None = None,
        sort_keys: bool = False,
    ) -> str:
        # The pinned transformers overrides Jinja's HTML-escaping ``tojson`` this way.
        return json.dumps(
            value,
            ensure_ascii=ensure_ascii,
            indent=indent,
            separators=separators,
            sort_keys=sort_keys,
        )

    try:
        special_tokens = _special_tokens(files[_TOKENIZER_CONFIG])
        environment = jinja_sandbox.ImmutableSandboxedEnvironment(
            trim_blocks=True, lstrip_blocks=True, extensions=[jinja_ext.loopcontrols]
        )
        environment.filters["tojson"] = tojson
        environment.globals["raise_exception"] = raise_exception
        template = environment.from_string(files[_CHAT_TEMPLATE].decode("utf-8"))
    except template_error as error:
        raise ValueError("FLUX chat template does not compile") from error
    try:
        tokenizer = tokenizers.Tokenizer.from_str(files[_TOKENIZER_JSON].decode("utf-8"))
    except Exception as error:
        # The Rust binding reports a malformed file as a bare ``Exception``.
        raise ValueError("FLUX tokenizer.json cannot load") from error
    return _PinnedChatTokenizer(
        tokenizer=tokenizer,
        template=template,
        template_error=template_error,
        special_tokens=special_tokens,
    )


def load_flux_prompt_token_counter(
    paths: ProjectPaths,
    *,
    model_variant: str,
    tokenizer_path: str | Path,
    limit: int,
    tokenizer_loader: Callable[[Path], Any] | None = None,
) -> FluxPromptTokenCounter:
    """Verify the approved tokenizer files in ``tokenizer_path`` and load a counter.

    The default counter is built from the verified bytes themselves, so no file is read
    twice. ``tokenizer_loader`` replaces that build with a load from the directory (test
    seam); the files are then verified again after it runs.
    """

    approved = _APPROVED_TOKENIZER_MANIFESTS.get(model_variant)
    if approved is None:
        raise FluxPromptTokenizerUnapprovedError(
            "no approved FLUX.2 Klein tokenizer manifest exists for this model variant"
        )
    manifest_path, manifest_sha256, repository, revision = approved
    try:
        manifest = load_artifact_manifest(paths, manifest_path)
    except ArtifactManifestError as error:
        raise FluxPromptTokenizerError("FLUX tokenizer manifest cannot be loaded") from error
    if (
        manifest.sha256 != manifest_sha256
        or manifest.source is not ArtifactSource.HUGGING_FACE
        or manifest.repository != repository
        or manifest.revision != revision
        or manifest.archives
    ):
        raise FluxPromptTokenizerError("FLUX tokenizer manifest is not the approved artifact")
    expected: dict[str, tuple[int, str]] = {}
    for item in manifest.files:
        if item.role is not ArtifactRole.TOKENIZER:
            continue
        name = item.filename.removeprefix(_TOKENIZER_PREFIX)
        if (
            not item.filename.startswith(_TOKENIZER_PREFIX)
            or "/" in name
            or item.size_bytes is None
            or item.size_bytes > _MAX_TOKENIZER_FILE_BYTES
        ):
            raise FluxPromptTokenizerError("FLUX tokenizer manifest is not the approved artifact")
        expected[name] = (item.size_bytes, item.sha256)
    if not expected:
        raise FluxPromptTokenizerError("FLUX tokenizer manifest names no tokenizer file")
    try:
        directory = paths.resolve(
            tokenizer_path, approved_directories={"models"}, require_exists=True
        )
        require_safe_project_artifact_path(
            directory, project_root=paths.root, must_exist=True, require_file=False
        )
    except (ProjectPathError, OSError, ValueError) as error:
        raise FluxPromptTokenizerError(
            "the approved FLUX.2 Klein tokenizer is not installed at the configured path"
        ) from error
    files = _verify_tokenizer_files(paths.root, directory, expected)
    try:
        if tokenizer_loader is None:
            tokenizer: Any = _load_pinned_chat_tokenizer(files)
        else:
            tokenizer = tokenizer_loader(directory)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError) as error:
        raise FluxPromptTokenizerError("the approved FLUX.2 Klein tokenizer cannot load") from error
    if tokenizer_loader is not None:
        # The seam read the files after the first check; re-verify that they are unchanged.
        _verify_tokenizer_files(paths.root, directory, expected)
    return FluxPromptTokenCounter(
        model_variant=model_variant,
        manifest_sha256=manifest_sha256,
        tokenizer=tokenizer,
        limit=limit,
    )


def _verify_tokenizer_files(
    project_root: Path, directory: Path, expected: Mapping[str, tuple[int, str]]
) -> dict[str, bytes]:
    """Require exactly the approved files, as regular files with their size and digest.

    Returns the verified bytes of every file, keyed by file name.
    """

    reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    names = set()
    try:
        with os.scandir(directory) as iterator:
            for entry in iterator:
                info = entry.stat(follow_symlinks=False)
                if (
                    entry.is_symlink()
                    or not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & reparse_point
                ):
                    raise FluxPromptTokenizerError(
                        "FLUX tokenizer directory holds a non-file entry"
                    )
                names.add(entry.name)
    except OSError as error:
        raise FluxPromptTokenizerError(
            "the approved FLUX.2 Klein tokenizer is not installed at the configured path"
        ) from error
    if names != set(expected):
        # A missing file breaks the load; an extra one (a second chat template, say) could
        # change what the library reads, so neither is admitted.
        raise FluxPromptTokenizerError(
            "FLUX tokenizer directory does not hold exactly the approved files"
        )
    verified: dict[str, bytes] = {}
    for name, (size, digest) in sorted(expected.items()):
        try:
            data = read_bounded_project_file(
                directory / name,
                max_bytes=_MAX_TOKENIZER_FILE_BYTES,
                project_root=project_root,
                expected_bytes=size,
                expected_sha256=digest,
            )
        except (OSError, ValueError) as error:
            raise FluxPromptTokenizerError(
                "FLUX tokenizer file differs from its manifest"
            ) from error
        if hashlib.sha256(data).hexdigest() != digest:
            raise FluxPromptTokenizerError("FLUX tokenizer file differs from its manifest")
        verified[name] = data
    return verified


def _load_flux_counter(
    paths: ProjectPaths,
    *,
    contract: PromptContract,
    model_variant: str,
    tokenizer_path: str | Path,
) -> FluxPromptTokenCounter:
    try:
        return load_flux_prompt_token_counter(
            paths,
            model_variant=model_variant,
            tokenizer_path=tokenizer_path,
            limit=contract.max_prompt_tokens,
        )
    except FluxPromptTokenizerUnapprovedError as error:
        # QA P3-3: no file the operator installs can fix this, so none is suggested.
        raise PromptCounterSetupError(
            "the FLUX.2 Klein prompt tokenizer cannot be set up: no approved tokenizer "
            f"manifest exists for model variant {model_variant}"
        ) from error
    except FluxPromptTokenizerError as error:
        raise PromptCounterSetupError(
            "the FLUX.2 Klein prompt tokenizer is not set up: install the approved "
            "tokenizer files at the configured prompt_tokenizer_path"
        ) from error


# The merged VLM call names its edit target with this artifact-bound label.
register_counter_adapter(
    CounterAdapter(model_family=FLUX_MODEL_FAMILY, target_label="flux2", load=_load_flux_counter)
)

__all__ = [
    "PROMPT_TOKENIZER_SETUP_CODE",
    "PROMPT_TOO_LONG_CODE",
    "FluxPromptTokenCounter",
    "FluxPromptTokenizerError",
    "FluxPromptTokenizerUnapprovedError",
    "load_flux_prompt_token_counter",
]
