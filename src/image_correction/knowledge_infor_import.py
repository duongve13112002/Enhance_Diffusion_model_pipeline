"""Keyword-folder import (R3-KB-IMPORT): ``<folder>/infor.txt`` plus images become curator drafts.

Each direct sub-folder of the source holds one ``infor.txt`` and its images. The first line
holds a keyword or, with declared names enabled, a separated list. The remaining lines are the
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
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
    AssertionPayload,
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
    inspect_image_bytes,
    inspect_image_file,
    linked_asset_payloads,
    rights_permissions,
)
from image_correction.knowledge_declared_names_settings import DeclaredNamesSettings
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_unicode import has_allowed_scripts, is_default_ignorable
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
    declared_names: tuple[str, ...] = ()


def parse_infor(
    data: bytes,
    *,
    max_bytes: int,
    max_description_characters: int,
    declared_names: DeclaredNamesSettings | None = None,
) -> InforText:
    """Split ``infor.txt`` bytes into the keyword (first line) and the verbatim description."""

    if len(data) > max_bytes:
        raise InforParseError("infor_too_large", "infor.txt exceeds the configured byte bound")
    if data.startswith(_UTF8_BOM):
        data = data[len(_UTF8_BOM) :]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InforParseError("infor_encoding", "infor.txt must be UTF-8") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if declared_names is None:
        text = unicodedata.normalize("NFC", text)
    # Checked before trimming: str.strip() would silently drop edge controls such as U+0085.
    _refuse_hidden_characters(text)
    first, _, rest = text.partition("\n")
    keyword = first.strip()
    description = unicodedata.normalize("NFC", rest).strip() if declared_names else rest.strip()
    if not keyword:
        raise InforParseError("keyword_missing", "the first line of infor.txt must be the keyword")
    names: tuple[str, ...] = ()
    if declared_names is None:
        _check_keyword(keyword)
    else:
        names = _split_declared_names(keyword, declared_names.separator)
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
    return InforText(keyword=keyword, description=description, declared_names=names)


def _split_declared_names(line: str, separator: str) -> tuple[str, ...]:
    names = tuple(unicodedata.normalize("NFC", part.strip()) for part in line.split(separator))
    seen: set[str] = set()
    for name in names:
        if not name:
            raise InforParseError("declared_name_empty", "the declared name list has an empty part")
        if separator in name:
            raise InforParseError(
                "declared_separator_form", "use the configured Unicode form of the separator"
            )
        _check_keyword(name)
        identity = fold(name)
        if identity in seen:
            raise InforParseError(
                "declared_name_duplicate", "the declared name list repeats a name"
            )
        seen.add(identity)
    return names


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
    if not has_allowed_scripts(keyword):
        raise InforParseError(
            "keyword_mixed_script",
            "the keyword has an incompatible script combination",
        )


# ------------------------------------------------------------------------------ folders


@dataclass(frozen=True, slots=True)
class InforFolder:
    name: str
    infor_sha256: str
    text: InforText
    images: tuple[ImageInfo, ...]
    # Decision 357: the sidecar's variant tag per image sha256 (empty without a sidecar) and the
    # sidecar's own digest, kept in the provenance of the records it tags.
    variants: Mapping[str, str] = field(default_factory=dict)
    variants_sha256: str | None = None
    skipped_duplicates: tuple[tuple[ImageInfo, ImageInfo], ...] = ()


def parse_variants(
    data: bytes,
    *,
    max_bytes: int,
    description: str,
    image_names: Mapping[str, str],
) -> dict[str, str]:
    """Split a ``variants.txt`` sidecar into a variant tag per image.

    Each non-blank line is ``<image file name><TAB><tag>``. The file is strict UTF-8 (a leading
    BOM is dropped), LF or CRLF, NFC. A tag is copied verbatim: it must be a substring of the
    folder's description, single-spaced and free of hidden characters; an image is named at most
    once and must exist in the folder. ``image_names`` maps each NFC image file name to its
    sha256; the result maps sha256 to the tag. Anything else refuses the folder."""

    if len(data) > max_bytes:
        raise InforParseError("variants_too_large", "the variants file exceeds the byte bound")
    if data.startswith(_UTF8_BOM):
        data = data[len(_UTF8_BOM) :]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InforParseError("variants_encoding", "the variants file must be UTF-8") from None
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    tags: dict[str, str] = {}
    for line in text.split("\n"):
        if not line.strip():
            continue
        name, separator, tag = line.partition("\t")
        if not separator or "\t" in tag:
            raise InforParseError(
                "variants_line_malformed",
                "a variants line is '<image file name><TAB><tag>' with exactly one tab",
            )
        _refuse_hidden_characters(name + tag)
        sha256 = image_names.get(name)
        if sha256 is None:
            raise InforParseError(
                "variants_unknown_image", "a variants line names an image the folder does not hold"
            )
        if sha256 in tags:
            raise InforParseError("variants_duplicate_image", "an image has two variant tags")
        if not tag or " ".join(tag.split()) != tag or tag not in description:
            raise InforParseError(
                "variants_tag_not_in_description",
                "a variant tag must be a single-spaced, verbatim part of the description",
            )
        tags[sha256] = tag
    return tags


def plan_infor_import(
    profile: CuratorImportProfile,
    *,
    project_root: str | Path,
    source_dir: str | Path,
    rights_class: str,
    limits: KnowledgeImportLimits,
    now: datetime,
    attachments: Mapping[str, ConceptPayload] | None = None,
    verified_read: Callable[[Path, int], bytes] | None = None,
) -> PlannedImport:
    """Read every keyword folder of ``source_dir`` and build the linked draft record set."""

    rule = profile.infor_import
    if rule is None:
        raise CuratorImportError("the import profile has no infor_import section")
    declared = rule.declared_names
    if declared is not None and declared.description is not None and verified_read is None:
        raise CuratorImportError("model_describe requires the sealed folder manifest workflow")
    if declared is not None and attachments:
        raise CuratorImportError("folder attachments are not implemented yet for declared names")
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
    entries = (
        ()
        if profile.concept_labels is None
        else load_label_inputs(profile.concept_labels, root).entries
    )
    bindings = dict(keyword_bindings(entries))
    if declared is not None:
        bindings.update((fold(alias), entry) for entry in entries for alias in entry.aliases)

    def concept_id_of(keyword: str) -> str:
        bound = bindings.get(fold(keyword))
        return concept_id_for(keyword) if bound is None else bound.concept_id

    folders, issues = scan_infor_folders(
        source_root, rule, limits, concept_id_of=concept_id_of, verified_read=verified_read
    )
    attached = dict(attachments or {})
    if attached.keys() - {folder.name for folder in folders}:
        raise CuratorImportError("attachment must name an exact keyword folder")
    for index, folder in enumerate(folders):
        if folder.name in attached:
            images = tuple(sorted(folder.images, key=lambda image: image.path.name))[
                : profile.attachment_image_limit
            ]
            folders[index] = replace(
                folder,
                images=images,
                variants={
                    image.sha256: folder.variants[image.sha256]
                    for image in images
                    if image.sha256 in folder.variants
                },
            )
    origin: dict[str, Any] = {
        "mode": "infor_folders",
        "rights_class": rights_class,
        "folders": len(folders),
    }
    declared_topics = None
    if declared is None:
        origin["drafts"] = [
            _draft_summary(folder, rights_class, concept_id_of, attached.get(folder.name))
            for folder in folders
        ]
    else:
        declared_topics = {
            folder.name: tuple((concept_id_of(name), name) for name in folder.text.declared_names)
            for folder in folders
        }
        origin.update(
            visibility_mode=declared.visibility_mode,
            description_source=declared.description_mode,
            drafts=[
                {
                    **_draft_summary(folder, rights_class, concept_id_of, keyword=name),
                    "description": folder.text.description,
                }
                for folder in folders
                for _, name in declared_topics[folder.name]
            ],
        )
    if issues:
        return PlannedImport((), {}, tuple(issues), (), origin)
    records, sources, build_issues = _build_records(
        folders,
        profile,
        class_rule,
        bindings,
        rights_class=rights_class,
        now=now,
        attachments=attached,
        declared_topics=declared_topics,
        source_scope=declared_source_scope(source_root.relative_to(root)) if declared else None,
    )
    if declared is not None and not build_issues:
        _add_declared_review(origin, folders, records)
    return PlannedImport(
        records=tuple(records) if not build_issues else (),
        sources=sources if not build_issues else {},
        issues=tuple(build_issues),
        notes=(),
        origin=origin,
    )


def declared_source_scope(relative_source: Path) -> str:
    """Protocol-bound prefix for provenance records of one project-local v3 source tree."""
    return f"urn:x-infor-declared:{quote(relative_source.as_posix(), safe='')}:"


def _add_declared_review(
    origin: dict[str, Any], folders: Sequence[InforFolder], records: Sequence[KnowledgeRecord]
) -> None:
    links: dict[str, list[dict[str, Any]]] = {}
    concepts = []
    for record in records:
        payload = record.payload
        if isinstance(payload, ConceptPayload):
            concepts.append(
                {
                    "concept_id": record.record_id,
                    "preferred_label": payload.concept.preferred_label,
                    "description": payload.concept.description,
                    "payload_sha256": record.payload_sha256,
                }
            )
        elif isinstance(payload, AssertionPayload):
            item = payload.assertion
            links.setdefault(item.sha256, []).append(
                {
                    "assertion_id": item.assertion_id,
                    "concept_id": item.subject_id,
                    "keyword": item.object_or_value,
                    "visibility": item.qualifiers["visibility"],
                }
            )
    origin["concepts"] = concepts
    origin["pictures"] = [
        {
            "path": f"{folder.name}/{image.path.name}",
            "sha256": image.sha256,
            "links": links[image.sha256],
        }
        for folder in folders
        for image in folder.images
    ]
    duplicates = [
        {
            "path": f"{folder.name}/{skipped.path.name}",
            "retained_path": f"{folder.name}/{retained.path.name}",
            "sha256": skipped.sha256,
        }
        for folder in folders
        for skipped, retained in folder.skipped_duplicates
    ]
    if duplicates:
        origin["skipped_duplicates"] = duplicates


def _draft_summary(
    folder: InforFolder,
    rights_class: str,
    concept_id_of: Callable[[str], str],
    attachment: ConceptPayload | None = None,
    *,
    keyword: str | None = None,
) -> dict[str, Any]:
    """One dry-run row: what the curator will be asked to review for this folder."""

    keyword = folder.text.keyword if keyword is None else keyword
    row: dict[str, Any] = {
        "folder": folder.name,
        "keyword": keyword,
        "concept_id": (
            concept_id_of(keyword) if attachment is None else attachment.concept.concept_id
        ),
        "image_count": len(folder.images),
        "image_sha256": [image.sha256 for image in folder.images],
        "rights_class": rights_class,
        "description_characters": len(folder.text.description),
        "description_sha256": hashlib.sha256(folder.text.description.encode("utf-8")).hexdigest(),
        "infor_sha256": folder.infor_sha256,
    }
    if folder.variants:
        # Decision 357: the curator reviews the tags with the draft (the key is absent otherwise).
        row["variant_tags"] = {sha: folder.variants[sha] for sha in sorted(folder.variants)}
    if attachment is not None:
        row["selected_images"] = [f"{folder.name}/{image.path.name}" for image in folder.images]
    return row


def scan_infor_folders(
    source_root: Path,
    rule: InforImportRule,
    limits: KnowledgeImportLimits,
    *,
    concept_id_of: Callable[[str], str] = concept_id_for,
    verified_read: Callable[[Path, int], bytes] | None = None,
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
            folder = _scan_folder(entry, rule, limits, issues, verified_read)
            if folder is not None:
                folders.append(folder)
    issues.extend(
        _duplicate_issues(folders, concept_id_of, declared=rule.declared_names is not None)
    )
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
    verified_read: Callable[[Path, int], bytes] | None,
) -> InforFolder | None:
    before = len(issues)
    resolved = folder.resolve(strict=True)
    # The text file and, when the profile names one, the variants sidecar are not images.
    side_files = 1 if rule.variants_filename is None else 2
    try:
        children = sorted(
            islice(folder.iterdir(), bounded_ssize(rule.max_images_per_folder + side_files + 1)),
            key=_name,
        )
    except OSError:
        issues.append(_issue("folder_unreadable", "the folder could not be listed", folder))
        return None
    if len(children) > rule.max_images_per_folder + side_files:
        issues.append(
            _issue(
                "too_many_files",
                "the folder holds more than infor.txt plus max_images_per_folder files",
                folder,
            )
        )
        return None
    infor: Path | None = None
    sidecar: Path | None = None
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
        elif rule.variants_filename is not None and child.name == rule.variants_filename:
            sidecar = child
        else:
            info, refusal = (
                inspect_image_file(child, limits)
                if verified_read is None
                else inspect_image_bytes(
                    child, verified_read(child, limits.max_asset_bytes), limits
                )
            )
            if refusal is not None:
                issues.append(ImportIssue(refusal[0], refusal[1], file=label))
            elif info is not None:
                images.append(info)
    if infor is None:
        issues.append(_issue("infor_missing", f"the folder has no {rule.infor_filename}", folder))
        return None
    try:
        data = _read_infor_file(infor, rule.max_infor_bytes, verified_read)
        text = parse_infor(
            data,
            max_bytes=rule.max_infor_bytes,
            max_description_characters=rule.max_description_characters,
            declared_names=rule.declared_names,
        )
    except OSError:
        issues.append(_issue("infor_unreadable", "infor.txt could not be read", folder))
        return None
    except InforParseError as error:
        issues.append(_issue(error.code, error.message, folder))
        return None
    if not images and len(issues) == before:
        issues.append(_issue("no_images", "the folder holds no image", folder))
    if rule.declared_names is not None and len(images) > rule.max_images_per_folder:
        issues.append(_issue("too_many_images", "the folder exceeds max_images_per_folder", folder))
    variants: dict[str, str] = {}
    variants_sha256: str | None = None
    if sidecar is not None and len(issues) == before:
        try:
            side_data = _read_infor_file(sidecar, rule.max_infor_bytes, verified_read)
            variants = parse_variants(
                side_data,
                max_bytes=rule.max_infor_bytes,
                description=text.description,
                image_names={
                    unicodedata.normalize("NFC", image.path.name): image.sha256 for image in images
                },
            )
            variants_sha256 = hashlib.sha256(side_data).hexdigest()
        except OSError:
            issues.append(
                _issue("variants_unreadable", "the variants file could not be read", folder)
            )
        except InforParseError as error:
            issues.append(_issue(error.code, error.message, folder))
    if len(issues) != before:
        return None
    skipped: list[tuple[ImageInfo, ImageInfo]] = []
    if rule.declared_names is not None:
        # All files and the sidecar have been validated. The scan is in filename order.
        retained: dict[str, ImageInfo] = {}
        for image in images:
            first = retained.setdefault(image.sha256, image)
            if first is not image:
                skipped.append((image, first))
        images = list(retained.values())
    return InforFolder(
        name=folder.name,
        infor_sha256=hashlib.sha256(data).hexdigest(),
        text=text,
        images=tuple(sorted(images, key=lambda image: image.sha256)),
        variants=variants,
        variants_sha256=variants_sha256,
        skipped_duplicates=tuple(skipped),
    )


def _read_infor_file(
    path: Path, max_bytes: int, verified_read: Callable[[Path, int], bytes] | None
) -> bytes:
    if verified_read is not None:
        return verified_read(path, max_bytes)
    with path.open("rb") as handle:
        return read_at_most(handle, max_bytes + 1)


def _duplicate_issues(
    folders: Sequence[InforFolder], concept_id_of: Callable[[str], str], *, declared: bool
) -> list[ImportIssue]:
    """Refuse ambiguous concepts and any repeated image still present after the folder scan."""

    issues: list[ImportIssue] = []
    keywords: dict[str, str] = {}
    images: dict[str, Path] = {}
    for folder in folders:
        if declared:
            concept_ids = {concept_id_of(name) for name in folder.text.declared_names}
            if len(concept_ids) != len(folder.text.declared_names):
                issues.append(
                    ImportIssue(
                        "duplicate_declared_concept",
                        "several names in this folder resolve to the same concept",
                        file=folder.name,
                    )
                )
        else:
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
            previous = images.get(image.sha256)
            if previous is not None:
                if declared:
                    previous_name = f"{previous.parent.name}/{previous.name}"
                    current_name = f"{folder.name}/{image.path.name}"
                    message = (
                        f"identical image bytes appear in {previous_name!r} and {current_name!r}"
                    )
                else:
                    message = (
                        f"identical image bytes already appear in folder {previous.parent.name!r}"
                    )
                issues.append(
                    ImportIssue(
                        "duplicate_image_bytes",
                        message,
                        file=folder.name,
                    )
                )
            images.setdefault(image.sha256, image.path)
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
    attachments: Mapping[str, ConceptPayload] | None = None,
    declared_topics: Mapping[str, tuple[tuple[str, str], ...]] | None = None,
    source_scope: str | None = None,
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
    if declared_topics is not None:
        rule = profile.infor_import
        assert rule is not None and rule.declared_names is not None
        shared, issues = _merge_declared_concepts(folders, declared_topics, bindings, profile, rule)
        if issues:
            return [], {}, issues
    for folder in folders:
        # Folder names are only provenance; percent-encoding keeps the URN inert ASCII.
        folder_ref = quote(folder.name, safe="")
        concepts: tuple[tuple[str, str], ...]
        try:
            if declared_topics is None:
                keyword = folder.text.keyword
                bound = bindings.get(fold(keyword))
                attachment = None if attachments is None else attachments.get(folder.name)
                concept_id = (
                    attachment.concept.concept_id
                    if attachment is not None
                    else concept_id_for(keyword)
                    if bound is None
                    else bound.concept_id
                )
                shared[concept_id] = attachment or _concept(
                    concept_id, keyword, bound, folder.text.description, profile
                )
                concepts = ((concept_id, keyword),)
            else:
                concepts = declared_topics[folder.name]
                keyword = concepts[0][1]
            for image in folder.images:
                locator = f"urn:x-infor-folder:{folder_ref}:sha256:{folder.infor_sha256}"
                if source_scope is not None:
                    path_ref = quote(f"{folder.name}/{image.path.name}", safe="")
                    locator = f"{source_scope}{path_ref}:sha256:{folder.infor_sha256}"
                payloads = linked_asset_payloads(
                    image.sha256,
                    image.content_type,
                    concepts=concepts,
                    rights=grant,
                    publisher=publisher,
                    profile=profile,
                    source_title=profile.source_title_template.format(concept=keyword),
                    source_locator=locator,
                    method=(
                        f"infor folder import; folder {folder_ref}; infor sha256 "
                        f"{folder.infor_sha256}; "
                        + (
                            ""
                            if folder.variants_sha256 is None
                            else f"variants sha256 {folder.variants_sha256}; "
                        )
                        + f"rights class {rights_class} declared by the "
                        "user; unreviewed, pending curator review"
                    ),
                    variant_tag=folder.variants.get(image.sha256),
                    visibility=None if declared_topics is None else "declared",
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
    if declared_topics is not None and len({record.record_id for record in records}) != len(
        records
    ):
        return [], {}, [ImportIssue("duplicate_record_id", "declared records share a record id")]
    return records, sources, []


def _merge_declared_concepts(
    folders: Sequence[InforFolder],
    topics: Mapping[str, tuple[tuple[str, str], ...]],
    bindings: Mapping[str, ConceptLabelEntry],
    profile: CuratorImportProfile,
    rule: InforImportRule,
) -> tuple[dict[str, KnowledgePayload], list[ImportIssue]]:
    settings = rule.declared_names
    assert settings is not None
    groups: dict[str, list[tuple[InforFolder, str]]] = defaultdict(list)
    for folder in sorted(folders, key=lambda item: item.name):
        for concept_id, keyword in topics[folder.name]:
            groups[concept_id].append((folder, keyword))
    shared: dict[str, KnowledgePayload] = {}
    issues: list[ImportIssue] = []
    for concept_id, group in groups.items():
        first, label = group[0]
        bound = bindings.get(fold(label))
        identities = {
            (binding.concept_id, True)
            if (binding := bindings.get(fold(name)))
            else (fold(name), False)
            for _, name in group
        }
        if len(identities) != 1:
            issues.append(
                ImportIssue(
                    "declared_concept_collision",
                    "distinct identities share a concept id",
                    file=first.name,
                )
            )
            continue
        if settings.description_order == "single_name_folder_first":
            group = sorted(group, key=lambda item: len(item[0].text.declared_names) != 1)
        descriptions = (
            folder.text.description
            for folder, _ in group
            if settings.description is None or len(folder.text.declared_names) == 1
        )
        description = "\n\n".join(dict.fromkeys(descriptions)) or None
        if description is not None and len(description) > rule.max_description_characters:
            issues.append(
                ImportIssue(
                    "description_too_large",
                    f"merged description for {concept_id} has {len(description)} characters; "
                    f"the profile allows {rule.max_description_characters}",
                    file=first.name,
                )
            )
            continue
        try:
            shared[concept_id] = _concept(concept_id, label, bound, description, profile)
        except ValidationError as error:
            issues.append(
                ImportIssue("invalid_record", describe_validation_error(error), file=first.name)
            )
    return shared, issues


def _concept(
    concept_id: str,
    keyword: str,
    bound: ConceptLabelEntry | None,
    description: str | None,
    profile: CuratorImportProfile,
) -> ConceptPayload:
    return ConceptPayload(
        concept=ReferenceConcept(
            concept_id=concept_id,
            version_id=f"{concept_id}-ref-v1" if bound is None else bound.version_id,
            kind=profile.concept_kind,
            preferred_label=keyword if bound is None else bound.preferred_label,
            labels={} if bound is None else bound.labels,
            description=description,
        )
    )


def _source(bundle_path: str, image: ImageInfo) -> AssetSource:
    return AssetSource(
        bundle_path=bundle_path,
        sha256=image.sha256,
        content_type=image.content_type,
        size=image.size,
        read=file_reader(image),
        raster=image.raster,
    )


__all__ = [
    "InforFolder",
    "InforParseError",
    "InforText",
    "parse_infor",
    "plan_infor_import",
    "scan_infor_folders",
]
