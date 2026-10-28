"""Keyword-folder import (R3-KB-IMPORT): ``<folder>/infor.txt`` plus images become curator drafts.

Each direct sub-folder of the source holds one ``infor.txt`` and the images that depict its
concept. The first line of ``infor.txt`` is the concept keyword; the remaining lines are the
concept description, kept verbatim. The only changes are a stripped UTF-8 BOM, CRLF/CR to LF,
NFC normalization and trimmed blank edges. Nothing is translated, aliased or inferred from the
folder, and any character that could hide text (controls, format and default-ignorable
characters) refuses the folder instead of being removed. The one exception is the profile's
pinned, user-approved label table (``knowledge_concept_labels``): a keyword it names rebuilds the
concept with the approved id, label and aliases, so a re-import after ``set-concept-labels``
finds the stored concept instead of creating a duplicate or conflicting.

Every image carries the user-declared rights class named on the command line (decision
346(2)); a class the import profile does not declare is refused. The records are the same linked
draft set as the CSV import and go through the same ``execute_import`` path (real validator,
store preflight, drafts only). Nothing here approves, activates or indexes a record.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from image_correction.knowledge_concept_labels import (
    ConceptLabelEntry,
    fold,
    keyword_bindings,
    load_label_inputs,
)
from image_correction.knowledge_contracts import (
    AssetPayload,
    ConceptPayload,
    KnowledgePayload,
    KnowledgeRecord,
    PublisherPayload,
)
from image_correction.knowledge_curator_import import (
    AssetSource,
    CuratorImportError,
    CuratorImportProfile,
    ImageInfo,
    ImportIssue,
    InforImportRule,
    PlannedImport,
    RightsClassRule,
    RightsGrant,
    cloud_retention_for,
    concept_id_for,
    describe_validation_error,
    draft_record,
    file_reader,
    inspect_image_file,
    linked_asset_payloads,
    rights_permissions,
)
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_unicode import is_default_ignorable, letter_script_family
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.references import MAX_CONCEPT_LABEL_CHARACTERS, ReferenceConcept
from image_correction.rights_classes import rights_class_license_id
from image_correction.safe_artifact_io import read_at_most
from image_correction.wait_limits import bounded_ssize

_UTF8_BOM = b"\xef\xbb\xbf"
# Safety-bound: categories never stored in curator text (controls, format, surrogates, private
# use, unassigned, line and paragraph separators). "\n" is the only line break kept.
_REFUSED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
# Protocol-bound: the concept contract's preferred-label bound.
_MAX_KEYWORD_CHARACTERS = MAX_CONCEPT_LABEL_CHARACTERS
_MESSAGE_VALUE_CHARS = 64


class InforParseError(ValueError):
    """``infor.txt`` cannot become a keyword and description; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class InforText:
    keyword: str
    description: str


def parse_infor(data: bytes, *, max_bytes: int, max_description_characters: int) -> InforText:
    """Split ``infor.txt`` bytes into the keyword (first line) and the verbatim description."""

    if len(data) > max_bytes:
        raise InforParseError("infor_too_large", "infor.txt exceeds the configured byte bound")
    if data.startswith(_UTF8_BOM):
        data = data[len(_UTF8_BOM) :]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InforParseError("infor_encoding", "infor.txt must be UTF-8") from None
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    # Checked before trimming: str.strip() would silently drop edge controls such as U+0085.
    _refuse_hidden_characters(text)
    first, _, rest = text.partition("\n")
    keyword = first.strip()
    description = rest.strip()
    if not keyword:
        raise InforParseError("keyword_missing", "the first line of infor.txt must be the keyword")
    _check_keyword(keyword)
    if not description:
        raise InforParseError(
            "description_missing", "infor.txt needs a description after the keyword line"
        )
    if len(description) > max_description_characters:
        raise InforParseError(
            "description_too_large",
            f"the description has {len(description)} characters; the profile allows "
            f"{max_description_characters}",
        )
    return InforText(keyword=keyword, description=description)


def _refuse_hidden_characters(value: str) -> None:
    for character in value:
        if character == "\n":
            continue
        if unicodedata.category(character) in _REFUSED_CATEGORIES or is_default_ignorable(
            character
        ):
            raise InforParseError(
                "control_character",
                f"infor.txt holds a control, format or invisible character "
                f"(U+{ord(character):04X})",
            )


def _check_keyword(keyword: str) -> None:
    if len(keyword) > _MAX_KEYWORD_CHARACTERS:
        raise InforParseError("keyword_too_long", "the keyword line exceeds the concept bound")
    if unicodedata.normalize("NFKC", keyword) != keyword:
        raise InforParseError(
            "keyword_compatibility_form",
            "the keyword holds full-width or other compatibility characters",
        )
    families = {
        family for character in keyword if (family := letter_script_family(character)) is not None
    }
    if len(families) > 1:
        raise InforParseError(
            "keyword_mixed_script",
            f"the keyword mixes letters of several scripts ({', '.join(sorted(families))})",
        )


# ------------------------------------------------------------------------------ folders


@dataclass(frozen=True, slots=True)
class InforFolder:
    name: str
    infor_sha256: str
    text: InforText
    images: tuple[ImageInfo, ...]


def plan_infor_import(
    profile: CuratorImportProfile,
    *,
    project_root: str | Path,
    source_dir: str | Path,
    rights_class: str,
    limits: KnowledgeImportLimits,
    now: datetime,
) -> PlannedImport:
    """Read every keyword folder of ``source_dir`` and build the linked draft record set."""

    rule = profile.infor_import
    if rule is None:
        raise CuratorImportError("the import profile has no infor_import section")
    class_rule = profile.rights_classes.get(rights_class)
    if class_rule is None:
        raise CuratorImportError(
            f"rights class {_short(rights_class)!r} is not declared in the import profile"
        )
    root = resolve_project_root(project_root)
    try:
        source_root = resolve_project_path(
            root, source_dir, approved_directories=None, require_exists=True
        )
    except ProjectPathError as error:
        raise CuratorImportError("the source folder must be inside the project") from error
    if not source_root.is_dir():
        raise CuratorImportError("the source must be a folder")
    bindings: Mapping[str, ConceptLabelEntry] = (
        {}
        if profile.concept_labels is None
        else keyword_bindings(load_label_inputs(profile.concept_labels, root).entries)
    )

    def concept_id_of(keyword: str) -> str:
        bound = bindings.get(fold(keyword))
        return concept_id_for(keyword) if bound is None else bound.concept_id

    folders, issues = scan_infor_folders(source_root, rule, limits, concept_id_of=concept_id_of)
    origin: dict[str, Any] = {
        "mode": "infor_folders",
        "rights_class": rights_class,
        "folders": len(folders),
        "drafts": [_draft_summary(folder, rights_class, concept_id_of) for folder in folders],
    }
    if issues:
        return PlannedImport((), {}, tuple(issues), (), origin)
    records, sources, build_issues = _build_records(
        folders, profile, class_rule, bindings, rights_class=rights_class, now=now
    )
    return PlannedImport(
        records=tuple(records) if not build_issues else (),
        sources=sources if not build_issues else {},
        issues=tuple(build_issues),
        notes=(),
        origin=origin,
    )


def _draft_summary(
    folder: InforFolder, rights_class: str, concept_id_of: Callable[[str], str]
) -> dict[str, Any]:
    """One dry-run row: what the curator will be asked to review for this folder."""

    return {
        "folder": folder.name,
        "keyword": folder.text.keyword,
        "concept_id": concept_id_of(folder.text.keyword),
        "image_count": len(folder.images),
        "image_sha256": [image.sha256 for image in folder.images],
        "rights_class": rights_class,
        "description_characters": len(folder.text.description),
        "infor_sha256": folder.infor_sha256,
    }


def scan_infor_folders(
    source_root: Path,
    rule: InforImportRule,
    limits: KnowledgeImportLimits,
    *,
    concept_id_of: Callable[[str], str] = concept_id_for,
) -> tuple[list[InforFolder], list[ImportIssue]]:
    """Every direct child must be a real keyword folder; anything else refuses the import."""

    try:
        entries = sorted(
            islice(source_root.iterdir(), bounded_ssize(rule.max_folders + 1)), key=_name
        )
    except OSError as error:
        raise CuratorImportError("the source folder could not be listed") from error
    if not entries:
        return [], [ImportIssue("no_folders", "the source holds no keyword folder")]
    if len(entries) > rule.max_folders:
        return [], [ImportIssue("too_many_folders", "the source exceeds max_folders")]
    issues: list[ImportIssue] = []
    folders: list[InforFolder] = []
    for entry in entries:
        if not _is_plain_child(entry, source_root):
            issues.append(_issue("link_refused", "links and junctions are never followed", entry))
        elif not entry.is_dir():
            issues.append(
                _issue("unexpected_entry", "the source may hold only keyword folders", entry)
            )
        else:
            folder = _scan_folder(entry, rule, limits, issues)
            if folder is not None:
                folders.append(folder)
    issues.extend(_duplicate_issues(folders, concept_id_of))
    return folders, issues


def _name(path: Path) -> str:
    return path.name


def _is_plain_child(path: Path, parent: Path) -> bool:
    """Not a link or junction, and resolving to a direct child of the resolved ``parent``."""

    if path.is_symlink() or path.is_junction():
        return False
    try:
        return path.resolve(strict=True).parent == parent
    except (OSError, RuntimeError):
        return False


def _scan_folder(
    folder: Path,
    rule: InforImportRule,
    limits: KnowledgeImportLimits,
    issues: list[ImportIssue],
) -> InforFolder | None:
    before = len(issues)
    resolved = folder.resolve(strict=True)
    try:
        children = sorted(
            islice(folder.iterdir(), bounded_ssize(rule.max_images_per_folder + 2)), key=_name
        )
    except OSError:
        issues.append(_issue("folder_unreadable", "the folder could not be listed", folder))
        return None
    if len(children) > rule.max_images_per_folder + 1:
        issues.append(
            _issue(
                "too_many_files",
                "the folder holds more than infor.txt plus max_images_per_folder files",
                folder,
            )
        )
        return None
    infor: Path | None = None
    images: list[ImageInfo] = []
    for child in children:
        label = f"{folder.name}/{child.name}"
        if not _is_plain_child(child, resolved):
            issues.append(ImportIssue("link_refused", "links are never followed", file=label))
        elif not child.is_file():
            issues.append(
                ImportIssue("unexpected_entry", "a keyword folder holds only files", file=label)
            )
        elif child.name == rule.infor_filename:
            infor = child
        else:
            info, refusal = inspect_image_file(child, limits)
            if refusal is not None:
                issues.append(ImportIssue(refusal[0], refusal[1], file=label))
            elif info is not None:
                images.append(info)
    if infor is None:
        issues.append(_issue("infor_missing", f"the folder has no {rule.infor_filename}", folder))
        return None
    try:
        with infor.open("rb") as handle:
            data = read_at_most(handle, rule.max_infor_bytes + 1)
        text = parse_infor(
            data,
            max_bytes=rule.max_infor_bytes,
            max_description_characters=rule.max_description_characters,
        )
    except OSError:
        issues.append(_issue("infor_unreadable", "infor.txt could not be read", folder))
        return None
    except InforParseError as error:
        issues.append(_issue(error.code, error.message, folder))
        return None
    if not images and len(issues) == before:
        issues.append(_issue("no_images", "the folder holds no image", folder))
    if len(issues) != before:
        return None
    return InforFolder(
        name=folder.name,
        infor_sha256=hashlib.sha256(data).hexdigest(),
        text=text,
        images=tuple(sorted(images, key=lambda image: image.sha256)),
    )


def _duplicate_issues(
    folders: Sequence[InforFolder], concept_id_of: Callable[[str], str]
) -> list[ImportIssue]:
    """Two folders with one keyword, or one image twice, would merge or split evidence."""

    issues: list[ImportIssue] = []
    keywords: dict[str, str] = {}
    images: dict[str, str] = {}
    for folder in folders:
        concept_id = concept_id_of(folder.text.keyword)
        if concept_id in keywords:
            issues.append(
                ImportIssue(
                    "duplicate_keyword",
                    f"the keyword repeats the one of folder {keywords[concept_id]!r}",
                    file=folder.name,
                )
            )
        keywords.setdefault(concept_id, folder.name)
        for image in folder.images:
            if image.sha256 in images:
                issues.append(
                    ImportIssue(
                        "duplicate_image_bytes",
                        f"identical image bytes already appear in folder {images[image.sha256]!r}",
                        file=folder.name,
                    )
                )
            images.setdefault(image.sha256, folder.name)
    return issues


def _issue(code: str, message: str, path: Path) -> ImportIssue:
    return ImportIssue(code, message, file=path.name)


def _short(value: str) -> str:
    return value if len(value) <= _MESSAGE_VALUE_CHARS else value[:_MESSAGE_VALUE_CHARS] + "..."


# ------------------------------------------------------------------------------ records


def _build_records(
    folders: Sequence[InforFolder],
    profile: CuratorImportProfile,
    class_rule: RightsClassRule,
    bindings: Mapping[str, ConceptLabelEntry],
    *,
    rights_class: str,
    now: datetime,
) -> tuple[list[KnowledgeRecord], dict[str, AssetSource], list[ImportIssue]]:
    shared: dict[str, KnowledgePayload] = {}
    per_asset: list[KnowledgePayload] = []
    sources: dict[str, AssetSource] = {}
    issues: list[ImportIssue] = []
    publisher = class_rule.publisher
    grant = RightsGrant(
        permissions=rights_permissions(class_rule, profile.cloud_use),
        license_id=rights_class_license_id(rights_class),
        rights_holder=None,
        attribution_duties=(class_rule.duty,),
        commercial_use_allowed=class_rule.commercial_use_allowed,
        cloud_retention_allowed=cloud_retention_for(profile.cloud_use),
    )
    for folder in folders:
        keyword = folder.text.keyword
        # A keyword the pinned label table names rebuilds the stored concept exactly (same id,
        # label, aliases and version); the image records keep the infor keyword as imported.
        bound = bindings.get(fold(keyword))
        concept_id = concept_id_for(keyword) if bound is None else bound.concept_id
        # Folder names are only provenance; percent-encoding keeps the URN inert ASCII.
        folder_ref = quote(folder.name, safe="")
        try:
            shared[concept_id] = ConceptPayload(
                concept=ReferenceConcept(
                    concept_id=concept_id,
                    version_id=f"{concept_id}-ref-v1" if bound is None else bound.version_id,
                    kind=profile.concept_kind,
                    preferred_label=keyword if bound is None else bound.preferred_label,
                    labels={} if bound is None else bound.labels,
                    description=folder.text.description,
                )
            )
            for image in folder.images:
                payloads = linked_asset_payloads(
                    image.sha256,
                    image.content_type,
                    concepts=[(concept_id, keyword)],
                    rights=grant,
                    publisher=publisher,
                    profile=profile,
                    source_title=profile.source_title_template.format(concept=keyword),
                    source_locator=(
                        f"urn:x-infor-folder:{folder_ref}:sha256:{folder.infor_sha256}"
                    ),
                    method=(
                        f"infor folder import; folder {folder_ref}; infor sha256 "
                        f"{folder.infor_sha256}; rights class {rights_class} declared by the "
                        "user; unreviewed, pending curator review"
                    ),
                )
                per_asset.extend(payloads)
                asset = next(item for item in payloads if isinstance(item, AssetPayload))
                sources[asset.bundle_path] = _source(asset.bundle_path, image)
        except ValidationError as error:
            issues.append(
                ImportIssue("invalid_record", describe_validation_error(error), file=folder.name)
            )
    if issues:
        return [], {}, issues
    shared[publisher.publisher_id] = PublisherPayload(
        publisher_id=publisher.publisher_id,
        name=publisher.name,
        authority_tier=publisher.authority_tier,
        jurisdiction=publisher.jurisdiction,
    )
    records = [
        draft_record(payload, domain=profile.domain, importer_id=profile.importer_id, now=now)
        for payload in (*(shared[key] for key in sorted(shared)), *per_asset)
    ]
    return records, sources, []


def _source(bundle_path: str, image: ImageInfo) -> AssetSource:
    return AssetSource(
        bundle_path=bundle_path,
        sha256=image.sha256,
        content_type=image.content_type,
        size=image.size,
        read=file_reader(image),
    )


__all__ = [
    "InforFolder",
    "InforParseError",
    "InforText",
    "parse_infor",
    "plan_infor_import",
    "scan_infor_folders",
]
