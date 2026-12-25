"""Deterministic rendering for the approved V06 local-VLM prompts."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from image_correction.immutables import deep_freeze, deep_thaw
from image_correction.paths import resolve_project_root

PROMPT_REVISION = "V06"
# Artifact-bound registry of the generation prompt enhancers (R-226). Each generator
# family has its own versioned template; a configured ID must be listed here, so a new
# version is added to the tuple together with its file and never inferred from a name.
GENERATION_ENHANCER_PROMPT_IDS: Mapping[str, tuple[str, ...]] = {
    "flux2": (
        "PROMPT_ENHANCER_GEN_FLUX2_V02",
        "PROMPT_ENHANCER_GEN_FLUX2_V03",
        "PROMPT_ENHANCER_GEN_FLUX2_V04",
    ),
    "qwen_image": (
        "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V02",
        "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V03",
        "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V04",
    ),
    "gemini": (
        "PROMPT_ENHANCER_GEN_GEMINI_V02",
        "PROMPT_ENHANCER_GEN_GEMINI_V03",
        "PROMPT_ENHANCER_GEN_GEMINI_V04",
    ),
}
# Artifact-bound input contract: these templates define the ``referenced_names`` field of the
# user message (decision 1090). Any other template receives its request without it.
REFERENCED_NAMES_PROMPT_IDS: frozenset[str] = frozenset(
    {
        "PROMPT_ENHANCER_GEN_FLUX2_V04",
        "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V04",
        "PROMPT_ENHANCER_GEN_GEMINI_V04",
    }
)
_VARIABLE_PATTERN = re.compile(r"{{([A-Z][A-Z0-9_]*)}}")
_PROMPT_VERSION_SUFFIX = re.compile(r"_(V\d{2})$")
_FENCE_PATTERN = re.compile(r"```text\r?\n(.*?)\r?\n```", re.DOTALL)
_IMAGE_LABEL_PATTERN = re.compile(
    r"^(?:SOURCE|CANDIDATE|REFERENCE:[A-Za-z0-9][A-Za-z0-9._:-]*|"
    r"REGION_PREVIEW:[A-Za-z0-9][A-Za-z0-9._:-]*)$"
)
_REGISTRY_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class VlmPromptError(ValueError):
    """Raised when an approved prompt cannot be loaded or rendered safely."""


@dataclass(frozen=True, slots=True)
class PromptBudget:
    """Finite UTF-8 bounds for one rendered prompt."""

    max_system_bytes: int = 32_768
    max_user_bytes: int = 262_144
    max_total_bytes: int = 294_912

    def __post_init__(self) -> None:
        values = (self.max_system_bytes, self.max_user_bytes, self.max_total_bytes)
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in values
        ):
            raise VlmPromptError("prompt byte budgets must be positive integers")
        if self.max_total_bytes < max(self.max_system_bytes, self.max_user_bytes):
            raise VlmPromptError("total prompt budget cannot be smaller than a component budget")


@dataclass(frozen=True, slots=True)
class PromptTemplateProvenance:
    """Identity and content hash for one approved prompt source file."""

    prompt_id: str
    revision: str
    sha256: str


@dataclass(frozen=True, slots=True)
class ImageManifestEntry:
    """Registry-owned image metadata, excluding filesystem locations."""

    label: str
    image_id: str
    sha256: str
    width: int
    height: int
    crop_mapping: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if not _IMAGE_LABEL_PATTERN.fullmatch(self.label):
            raise VlmPromptError("image label is not permitted by the V06 registry")
        if not _REGISTRY_ID_PATTERN.fullmatch(self.image_id):
            raise VlmPromptError("image identifier is invalid")
        if not _SHA256_PATTERN.fullmatch(self.sha256):
            raise VlmPromptError("image sha256 must be a lowercase hexadecimal digest")
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
            for value in (self.width, self.height)
        ):
            raise VlmPromptError("image dimensions must be positive integers")
        if self.crop_mapping is not None:
            _canonical_json(self.crop_mapping)
            object.__setattr__(self, "crop_mapping", deep_freeze(self.crop_mapping))

    def as_json_value(self, order: int) -> dict[str, Any]:
        """Return the deterministic public manifest representation."""

        return {
            "order": order,
            "label": self.label,
            "image_id": self.image_id,
            "sha256": self.sha256,
            "dimensions": {"width": self.width, "height": self.height},
            "crop_mapping": deep_thaw(self.crop_mapping),
        }


@dataclass(frozen=True, slots=True)
class RenderedVlmPrompt:
    """A bounded prompt plus its ordered image and template provenance."""

    stage: str
    system_text: str
    user_text: str
    images: tuple[ImageManifestEntry, ...]
    templates: tuple[PromptTemplateProvenance, ...]
    system_utf8_bytes: int
    user_utf8_bytes: int

    @property
    def total_utf8_bytes(self) -> int:
        return self.system_utf8_bytes + self.user_utf8_bytes


@dataclass(frozen=True, slots=True)
class _LoadedTemplate:
    provenance: PromptTemplateProvenance
    blocks: tuple[str, ...]


# A sample may explain a requested appearance. It never establishes a fact about SOURCE.
USER_REFERENCE_COMPARISON_TEXT = (
    " SOURCE is the canvas to inspect or correct. The user_reference_comparisons images are "
    "distinct user samples in request order. Use a sample only to compare a visual property "
    "the original request explicitly relates to that sample. Each subject label is data and "
    "confers no change grant. Ground object presence, before-state counts, positions, relations, "
    "source selectors, preservation and all observations of the current image exclusively in "
    "SOURCE. For a comparison inspect the requested property in each image separately; a "
    "sample never proves that a thing is present, absent or already correct in SOURCE. Never "
    "import unrelated sample objects, layout, text, marks, branding or backgrounds. Resolve "
    "the sample identity and intended role from the original request and ordered labels. If "
    "the role, target or requested transfer is ambiguous or conflicts with another requirement, "
    "record uncertainty and require review."
)


class VlmPromptRenderer:
    """Load only repository-approved V06 templates and render them canonically."""

    _APPROVED_FILES: ClassVar[dict[str, tuple[str, Path, int]]] = {
        "base": ("VLM_BASE_V06", Path("prompts/vlm/base.md"), 1),
        "audit_plan": ("AUDIT_PLAN_V06", Path("prompts/vlm/audit-plan.md"), 2),
        "schema_repair": ("SCHEMA_REPAIR_V06", Path("prompts/vlm/schema-repair.md"), 1),
        "prompt_enhancer": ("PROMPT_ENHANCER_V07", Path("prompts/vlm/prompt-enhancer.md"), 1),
        "rewrite_same_intent": (
            "PROMPT_REWRITE_SAME_INTENT_V02",
            Path("prompts/vlm/rewrite-same-intent.md"),
            1,
        ),
        "prompt_enhancer_flux2": (
            "PROMPT_ENHANCER_GEN_FLUX2_V02",
            Path("prompts/vlm/prompt-enhancer-flux2.md"),
            1,
        ),
        "prompt_enhancer_flux2_v03": (
            "PROMPT_ENHANCER_GEN_FLUX2_V03",
            Path("prompts/vlm/prompt-enhancer-flux2-v03.md"),
            1,
        ),
        "prompt_enhancer_flux2_v04": (
            "PROMPT_ENHANCER_GEN_FLUX2_V04",
            Path("prompts/vlm/prompt-enhancer-flux2-v04.md"),
            1,
        ),
        "prompt_enhancer_qwen_image": (
            "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V02",
            Path("prompts/vlm/prompt-enhancer-qwen-image.md"),
            1,
        ),
        "prompt_enhancer_qwen_image_v03": (
            "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V03",
            Path("prompts/vlm/prompt-enhancer-qwen-image-v03.md"),
            1,
        ),
        "prompt_enhancer_qwen_image_v04": (
            "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V04",
            Path("prompts/vlm/prompt-enhancer-qwen-image-v04.md"),
            1,
        ),
        "prompt_enhancer_gemini": (
            "PROMPT_ENHANCER_GEN_GEMINI_V02",
            Path("prompts/vlm/prompt-enhancer-gemini.md"),
            1,
        ),
        "prompt_enhancer_gemini_v03": (
            "PROMPT_ENHANCER_GEN_GEMINI_V03",
            Path("prompts/vlm/prompt-enhancer-gemini-v03.md"),
            1,
        ),
        "prompt_enhancer_gemini_v04": (
            "PROMPT_ENHANCER_GEN_GEMINI_V04",
            Path("prompts/vlm/prompt-enhancer-gemini-v04.md"),
            1,
        ),
    }

    def __init__(self, project_root: str | Path, *, budget: PromptBudget | None = None) -> None:
        self._root = resolve_project_root(project_root)
        self._budget = budget or PromptBudget()
        self._templates = {
            name: self._load_approved(name)
            for name in self._APPROVED_FILES
            if name != "rewrite_same_intent"
        }

    def render_audit(
        self,
        *,
        original_prompt: str,
        source_metadata: Mapping[str, Any],
        user_selections: Mapping[str, Any],
        knowledge_candidates: Sequence[Mapping[str, Any]],
        images: Sequence[ImageManifestEntry],
        policy_summary: Mapping[str, Any],
        audit_plan_json_schema: Mapping[str, Any],
        enhanced_prompt: str | None = None,
        reference_requirement_scope: Mapping[str, Any] | None = None,
        trusted_requirement_ledger: Mapping[str, Any] | None = None,
        user_reference_comparisons: Sequence[Mapping[str, Any]] = (),
    ) -> RenderedVlmPrompt:
        """Render the audit stage without normalizing the authoritative prompt."""

        if not original_prompt or not original_prompt.strip():
            raise VlmPromptError("the authoritative original prompt is required")
        ordered_images = self._validate_image_order(images, require_source=True)
        if any(not entry.label.startswith("REFERENCE:") for entry in ordered_images[1:]):
            raise VlmPromptError("audit images after SOURCE must be approved references")
        manifest = [entry.as_json_value(index) for index, entry in enumerate(ordered_images)]
        audit = self._templates["audit_plan"]
        user_text = _render(
            audit.blocks[1],
            {
                "ORIGINAL_PROMPT": _canonical_json(original_prompt),
                "ENHANCED_PROMPT_CONTEXT_JSON": _canonical_json(enhanced_prompt),
                "SOURCE_METADATA_JSON": _canonical_json(source_metadata),
                "USER_SELECTIONS_JSON": _canonical_json(user_selections),
                "KNOWLEDGE_CANDIDATES_JSON": _canonical_json(knowledge_candidates),
                "REFERENCE_IMAGE_MANIFEST_JSON": _canonical_json(manifest),
                "REFERENCE_REQUIREMENT_SCOPE_JSON": _canonical_json(
                    reference_requirement_scope or {}
                ),
                "POLICY_SUMMARY_JSON": _canonical_json(policy_summary),
                "AUDIT_PLAN_JSON_SCHEMA": _canonical_json(audit_plan_json_schema),
            },
        )
        if trusted_requirement_ledger is not None:
            user_text = (
                f"{user_text}\n\nTRUSTED_REQUIREMENT_LEDGER_JSON:\n"
                f"{_canonical_json(trusted_requirement_ledger)}\n"
                "Bind every requirement exactly once to the supplied ID, kind, text, source, "
                "and dependencies. Do not add, delete, merge, rename, or reinterpret ledger "
                "requirements. Supply only image observations, evidence, geometry, and edit "
                "proposals for those immutable requirements."
            )
        base = self._templates["base"]
        system_text = f"{base.blocks[0]}\n\n{audit.blocks[0]}"
        if user_reference_comparisons:
            user_text += "\n\nUSER_REFERENCE_COMPARISONS_JSON:\n" + _canonical_json(
                user_reference_comparisons
            )
            system_text += USER_REFERENCE_COMPARISON_TEXT + (
                " User samples are job-scoped. They do not supply knowledge or requirement "
                "bindings; do not emit their IDs in reference_ids or retrieval_requests. Name "
                "only the requested sampled properties in the normal edit instructions."
            )
        return self._bounded(
            stage="audit_plan",
            system_text=system_text,
            user_text=user_text,
            images=ordered_images,
            templates=(base.provenance, audit.provenance),
        )

    def render_schema_repair(
        self,
        *,
        stage_name: str,
        expected_schema: Mapping[str, Any],
        validation_errors: Sequence[Mapping[str, Any]],
        previous_output: str,
    ) -> RenderedVlmPrompt:
        """Render one structure-only repair request with the old output as JSON data."""

        if not stage_name or not _REGISTRY_ID_PATTERN.fullmatch(stage_name):
            raise VlmPromptError("repair stage name is invalid")
        repair = self._templates["schema_repair"]
        user_text = _render(
            repair.blocks[0],
            {
                "STAGE_NAME": _canonical_json(stage_name),
                "EXPECTED_SCHEMA_JSON": _canonical_json(expected_schema),
                "VALIDATION_ERRORS_JSON": _canonical_json(validation_errors),
                "PREVIOUS_OUTPUT_JSON_STRING": _canonical_json(previous_output),
            },
        )
        base = self._templates["base"]
        return self._bounded(
            stage="schema_repair",
            system_text=base.blocks[0],
            user_text=user_text,
            images=(),
            templates=(base.provenance, repair.provenance),
        )

    def prompt_enhancer_system(self) -> tuple[str, PromptTemplateProvenance]:
        """Return the approved enhancer system prompt with its revision and file hash."""

        template = self._templates["prompt_enhancer"]
        return template.blocks[0], template.provenance

    def generation_enhancer_system(self, prompt_id: str) -> tuple[str, PromptTemplateProvenance]:
        """Return a generation enhancer system prompt chosen by its registered ID (R-226)."""

        if prompt_id not in {
            item for ids in GENERATION_ENHANCER_PROMPT_IDS.values() for item in ids
        }:
            raise VlmPromptError("generation enhancer prompt ID is not approved")
        for name, (approved_id, _path, _blocks) in self._APPROVED_FILES.items():
            if approved_id == prompt_id:
                template = self._templates[name]
                return template.blocks[0], template.provenance
        raise VlmPromptError("generation enhancer prompt ID has no approved template")

    def rewrite_same_intent_system(self) -> tuple[str, PromptTemplateProvenance]:
        template = self._load_approved("rewrite_same_intent")
        return template.blocks[0], template.provenance

    def _load_approved(self, name: str) -> _LoadedTemplate:
        try:
            prompt_id, relative_path, expected_blocks = self._APPROVED_FILES[name]
        except KeyError as error:
            raise VlmPromptError("prompt template is not approved") from error
        path = (self._root / relative_path).resolve(strict=True)
        approved_parent = (self._root / "prompts" / "vlm").resolve(strict=True)
        if path.parent != approved_parent or path.name != relative_path.name:
            raise VlmPromptError("approved prompt path does not resolve to its registry location")
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise VlmPromptError("approved prompt template is not UTF-8") from error
        if not text.startswith(f"# {prompt_id}"):
            raise VlmPromptError("approved prompt identifier does not match its file")
        blocks = tuple(block.replace("\r\n", "\n") for block in _FENCE_PATTERN.findall(text))
        if len(blocks) != expected_blocks:
            raise VlmPromptError("approved prompt template has an unexpected structure")
        # The V06 suite shares one revision; a later template carries its own version suffix.
        suffix = _PROMPT_VERSION_SUFFIX.search(prompt_id)
        return _LoadedTemplate(
            provenance=PromptTemplateProvenance(
                prompt_id=prompt_id,
                revision=PROMPT_REVISION if suffix is None else suffix.group(1),
                sha256=hashlib.sha256(raw).hexdigest(),
            ),
            blocks=blocks,
        )

    @staticmethod
    def _validate_image_order(
        images: Sequence[ImageManifestEntry], *, require_source: bool
    ) -> tuple[ImageManifestEntry, ...]:
        ordered = tuple(images)
        if require_source and (not ordered or ordered[0].label != "SOURCE"):
            raise VlmPromptError("SOURCE must be the first image in the manifest")
        labels = [entry.label for entry in ordered]
        image_ids = [entry.image_id for entry in ordered]
        if len(labels) != len(set(labels)) or len(image_ids) != len(set(image_ids)):
            raise VlmPromptError("image manifest labels and identifiers must be unique")
        if any(entry.label == "SOURCE" for entry in ordered[1:]):
            raise VlmPromptError("image manifest may contain only one SOURCE")
        return ordered

    def _bounded(
        self,
        *,
        stage: str,
        system_text: str,
        user_text: str,
        images: tuple[ImageManifestEntry, ...],
        templates: tuple[PromptTemplateProvenance, ...],
    ) -> RenderedVlmPrompt:
        system_bytes = len(system_text.encode("utf-8"))
        user_bytes = len(user_text.encode("utf-8"))
        if system_bytes > self._budget.max_system_bytes:
            raise VlmPromptError("rendered system prompt exceeds its UTF-8 budget")
        if user_bytes > self._budget.max_user_bytes:
            raise VlmPromptError("rendered user prompt exceeds its UTF-8 budget")
        if system_bytes + user_bytes > self._budget.max_total_bytes:
            raise VlmPromptError("rendered prompt exceeds its total UTF-8 budget")
        return RenderedVlmPrompt(
            stage=stage,
            system_text=system_text,
            user_text=user_text,
            images=images,
            templates=templates,
            system_utf8_bytes=system_bytes,
            user_utf8_bytes=user_bytes,
        )


def _render(template: str, values: Mapping[str, str]) -> str:
    expected = set(_VARIABLE_PATTERN.findall(template))
    supplied = set(values)
    if expected != supplied:
        raise VlmPromptError("prompt variables do not match the approved template")
    return _VARIABLE_PATTERN.sub(lambda match: values[match.group(1)], template)


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            deep_thaw(value),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError, OverflowError) as error:
        raise VlmPromptError("prompt input is not finite canonical JSON data") from error


def is_finite_json(value: Any) -> bool:
    """Return whether nested JSON-like data contains only finite numbers."""

    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and is_finite_json(item) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return all(is_finite_json(item) for item in value)
    return value is None or isinstance(value, (str, int, bool))
