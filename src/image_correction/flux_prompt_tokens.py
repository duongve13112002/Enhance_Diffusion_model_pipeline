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
tokenizer is approved; a 9B route has no approved tokenizer artifact and fails closed.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import stat
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
)
from .model_artifacts import (
    ArtifactManifestError,
    ArtifactRole,
    ArtifactSource,
    load_artifact_manifest,
)
from .paths import ProjectPathError, ProjectPaths
from .safe_artifact_io import read_bounded_project_file, require_safe_project_artifact_path

# Artifact-bound: the pinned FLUX.2 Klein pipelines (Diffusers and vLLM-Omni v0.30.0rc1)
# encode at most this many Qwen3 tokens (``max_sequence_length`` default). It equals
# ``flux2_editor.FLUX2_MAX_SEQUENCE_LENGTH``, which a test keeps in step.
FLUX2_PROMPT_TOKEN_LIMIT: Final = 512
# Stable refusal and setup codes (protocol-bound).
PROMPT_TOO_LONG_CODE: Final = "prompt_too_long"
PROMPT_TOKENIZER_SETUP_CODE: Final = "prompt_tokenizer_setup_required"
# Protocol-bound parser limit of one approved tokenizer file (the largest, tokenizer.json,
# is 11.4 MB); the manifest's exact size is enforced as well.
_MAX_TOKENIZER_FILE_BYTES: Final = 64 * 1024 * 1024
# Artifact-bound: the manifest directory prefix of the tokenizer files.
_TOKENIZER_PREFIX: Final = "tokenizer/"


class FluxPromptTokenizerError(RuntimeError):
    """The approved FLUX.2 Klein tokenizer is missing, changed or cannot count a prompt."""

    code = PROMPT_TOKENIZER_SETUP_CODE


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
        limit: int = FLUX2_PROMPT_TOKEN_LIMIT,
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

    def fits(self, prompt: str) -> bool:
        """Return whether ``prompt`` reaches the text encoder without truncation."""

        return self.count(prompt) <= self.limit


def _load_tokenizer(directory: Path) -> Any:
    """Load the verified directory with the tokenizer class the pinned pipelines use.

    The component manifest's ``model_index.json`` names ``Qwen2TokenizerFast``; the pinned
    transformers exports it lazily, so it is looked up at run time.
    """

    transformers = importlib.import_module("transformers")
    tokenizer_class = transformers.Qwen2TokenizerFast
    return tokenizer_class.from_pretrained(str(directory), local_files_only=True)


def load_flux_prompt_token_counter(
    paths: ProjectPaths,
    *,
    model_variant: str,
    tokenizer_path: str | Path,
    tokenizer_loader: Callable[[Path], Any] | None = None,
) -> FluxPromptTokenCounter:
    """Verify the approved tokenizer files in ``tokenizer_path`` and load a counter.

    ``tokenizer_loader`` replaces only the final library load (test seam); every file is
    verified against the approved manifest before and after it runs.
    """

    approved = _APPROVED_TOKENIZER_MANIFESTS.get(model_variant)
    if approved is None:
        raise FluxPromptTokenizerError(
            "no approved FLUX.2 Klein tokenizer artifact exists for this model variant"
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
    _verify_tokenizer_files(paths.root, directory, expected)
    loader = _load_tokenizer if tokenizer_loader is None else tokenizer_loader
    try:
        tokenizer = loader(directory)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError) as error:
        raise FluxPromptTokenizerError("the approved FLUX.2 Klein tokenizer cannot load") from error
    # The library read the files after the first check; re-verify that they are unchanged.
    _verify_tokenizer_files(paths.root, directory, expected)
    return FluxPromptTokenCounter(
        model_variant=model_variant,
        manifest_sha256=manifest_sha256,
        tokenizer=tokenizer,
    )


def _verify_tokenizer_files(
    project_root: Path, directory: Path, expected: Mapping[str, tuple[int, str]]
) -> None:
    """Require exactly the approved files, as regular files with their size and digest."""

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


__all__ = [
    "FLUX2_PROMPT_TOKEN_LIMIT",
    "PROMPT_TOKENIZER_SETUP_CODE",
    "PROMPT_TOO_LONG_CODE",
    "FluxPromptTokenCounter",
    "FluxPromptTokenizerError",
    "load_flux_prompt_token_counter",
]
