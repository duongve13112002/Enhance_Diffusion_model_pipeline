"""Folder inventory capture, human grant binding and resumable approved imports."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path, PureWindowsPath
from typing import Any, Literal, cast
from urllib.parse import unquote

from image_correction.config import MAX_CONFIG_BYTES
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    SourceDocumentPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
)
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    CuratorPreviewError,
    ImportChunk,
    PlannedImport,
    _is_approval_of,
    approval_refusal,
    effective_rights,
    payload_links,
    plan_chunks,
    utc_now,
)
from image_correction.knowledge_import import ValidatedAsset, ValidatedKnowledgeImport
from image_correction.knowledge_infor_import import declared_source_scope, plan_infor_import
from image_correction.knowledge_runtime import KnowledgeRuntimeSettings
from image_correction.knowledge_store import (
    FolderManifestApproval,
    KnowledgeStore,
    _CuratorAuthorization,
)
from image_correction.references import AssertionStatus
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.wait_limits import bounded_ssize

MANIFEST_SCHEMA = "knowledge-curator-folder-manifest-v2"
DECLARED_MANIFEST_SCHEMA = "knowledge-curator-folder-manifest-v3"
_MANIFEST_ID = re.compile(r"manifest-[0-9a-f]{64}")
type _Difference = dict[str, list[dict[str, str]]]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _name_key(name: str) -> str:
    if (
        not name
        or name in {".", ".."}
        or name.endswith((".", " "))
        or any(char in '\\/:*?"<>|' or unicodedata.category(char).startswith("C") for char in name)
        or PureWindowsPath(name).is_reserved()
    ):
        raise CuratorImportError("folder manifest entry has an unsafe or ambiguous name")
    return unicodedata.normalize("NFC", name).casefold()


def _entries(path: Path, limit: int) -> list[Path]:
    entries = sorted(islice(path.iterdir(), bounded_ssize(limit + 1)), key=lambda entry: entry.name)
    keys = [_name_key(entry.name) for entry in entries]
    if len(entries) > limit or len(keys) != len(set(keys)):
        raise CuratorImportError("folder manifest exceeds the entry bound or contains name aliases")
    return entries


def _inventory(root: Path, source: Path, profile: CuratorImportProfile) -> tuple[Path, ...]:
    rule = profile.infor_import
    if rule is None:
        raise CuratorImportError("folder manifests require infor_import settings")
    files: list[Path] = []
    folders = _entries(source, rule.max_folders)
    if not folders and rule.declared_names is None:
        raise CuratorImportError("folder manifest has no keyword folders")
    for folder in folders:
        require_safe_project_artifact_path(
            folder, project_root=root, must_exist=True, require_file=False
        )
        if not folder.is_dir():
            raise CuratorImportError("folder manifest source may contain only keyword folders")
        remaining = profile.manifest_max_files - len(files)
        # The required infor file and optional variants sidecar are the only metadata entries.
        try:
            members = _entries(folder, min(remaining, rule.max_images_per_folder + 2))
        except CuratorImportError as error:
            if rule.declared_names is None:
                raise
            raise CuratorImportError(f"folder {folder.name!r}: {error}") from error
        if not members:
            raise CuratorImportError("folder manifest contains an empty keyword folder")
        files.extend(members)
    return tuple(files)


def canonical_folder_manifest(content: Mapping[str, Any]) -> tuple[str, bytes]:
    """Canonicalize exact paths, independent of enumeration order, without merging aliases."""
    files = sorted(content["files"], key=lambda row: row["path"])
    keys: set[tuple[str, ...]] = set()
    folder_spellings: dict[str, str] = {}
    for file in files:
        parts = file["path"].split("/")
        if len(parts) != 2:
            raise CuratorImportError("folder manifest file must be inside one keyword folder")
        key = tuple(map(_name_key, parts))
        if folder_spellings.setdefault(key[0], parts[0]) != parts[0]:
            raise CuratorImportError("folder manifest contains aliases for a keyword folder")
        if key in keys:
            raise CuratorImportError("folder manifest contains duplicate file identities")
        keys.add(key)
    document = canonical_json_bytes({**content, "files": files})
    return f"manifest-{_sha256(document)}", document


@dataclass(frozen=True, slots=True)
class PreparedFolderManifest:
    manifest_id: str
    document: bytes
    content: Mapping[str, Any]
    plan: PlannedImport
    chunks: tuple[ImportChunk, ...]
    guard_heads: Mapping[str, str]
    difference: _Difference | None
    _authorization: _CuratorAuthorization
    verify_input: Callable[[], None]
    verify_screen_profile: Callable[[], None]
    description_schedule: Mapping[str, Any] | None = None


def _manifest_schema(profile: CuratorImportProfile) -> str:
    if profile.infor_import is not None and profile.infor_import.declared_names is not None:
        return DECLARED_MANIFEST_SCHEMA
    return MANIFEST_SCHEMA


def _stored_heads(
    approval: FolderManifestApproval, store: KnowledgeStore, *, schema: str
) -> dict[str, str]:
    try:
        content = loads_bounded(approval.document, max_depth=MAX_STORED_JSON_DEPTH)
        if (
            not isinstance(content, dict)
            or content.get("schema_version") != schema
            or content.get("store_binding") != store.manifest_store_binding
            or not isinstance(content.get("guard_heads"), dict)
            or canonical_json_bytes(content) != approval.document
            or approval.manifest_id != f"manifest-{_sha256(approval.document)}"
        ):
            raise ValueError
        guards = content["guard_heads"]
        if not all(
            isinstance(key, str) and isinstance(value, str) for key, value in guards.items()
        ):
            raise ValueError
        return cast(dict[str, str], guards)
    except (ValueError, TypeError, KeyError):
        raise CuratorImportError("manifest approval is invalid for this store") from None


def read_folder_approval(
    store: KnowledgeStore, manifest_id: str, profile: CuratorImportProfile
) -> FolderManifestApproval:
    if _MANIFEST_ID.fullmatch(manifest_id) is None:
        raise CuratorImportError("manifest id must be a folder manifest content identity")
    approval = store.manifest_approval(manifest_id, max_bytes=profile.manifest_max_bytes)
    if approval is None:
        raise CuratorImportError("no human approval exists for this folder manifest")
    _stored_heads(approval, store, schema=_manifest_schema(profile))
    return approval


def read_curator_config(root: Path, path: str) -> bytes:
    """Read the bounded profile bytes used for both parsing and authorization."""
    supplied = root / path
    if not supplied.is_relative_to(root / "configs") or ".." in supplied.parts:
        raise CuratorImportError("curator configuration must be under configs")
    safe = require_safe_project_artifact_path(supplied, project_root=root, must_exist=True)
    if not safe.is_relative_to(root / "configs"):
        raise CuratorImportError("curator configuration must be under configs")
    return read_bounded_project_file(safe, project_root=root, max_bytes=MAX_CONFIG_BYTES)


def prescreen_profile_digest(root: Path, profile: CuratorImportProfile) -> str | None:
    path = profile.vlm_prescreen_profile
    return None if path is None else _sha256(read_curator_config(root, path))


def _directory_identities(
    root: Path, source: Path, entries: tuple[Path, ...]
) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    for path in sorted({source, *(entry.parent for entry in entries)}):
        require_safe_project_artifact_path(
            path, project_root=root, must_exist=True, require_file=False
        )
        if not path.is_dir():
            raise CuratorPreviewError("folder manifest input directory changed")
        info = path.lstat()
        result[path.relative_to(source).as_posix()] = (info.st_dev, info.st_ino)
    return result


def _file_stamp(path: Path) -> tuple[int, int, int, int, int]:
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def prepare_folder_manifest(
    root: Path,
    source: str,
    rights_class: str,
    attachments: Mapping[str, str],
    profile: CuratorImportProfile,
    runtime: KnowledgeRuntimeSettings,
    store: KnowledgeStore,
    *,
    approval: FolderManifestApproval | None = None,
    profile_bindings: Mapping[str, str] | None = None,
    description_plan_only: bool = False,
    approved_description_sha256: str | None = None,
    verify_description_profiles: Callable[[], None] | None = None,
    fill_description_vectors: Callable[[PlannedImport, Callable[[], None]], dict[str, Any]]
    | None = None,
) -> Iterator[PreparedFolderManifest]:
    """Seal the source bytes in owned staging and derive the exact planned import."""
    rule = profile.infor_import
    class_rule = profile.rights_classes.get(rights_class)
    if rule is None or class_rule is None:
        raise CuratorImportError("folder manifests need infor settings and a declared rights class")
    declared = rule.declared_names is not None
    description = None if rule.declared_names is None else rule.declared_names.description
    if description is None and (
        description_plan_only
        or approved_description_sha256 is not None
        or fill_description_vectors is not None
    ):
        raise CuratorImportError("description commands require model_describe")
    if declared and attachments:
        raise CuratorImportError("folder attachments are not implemented yet for declared names")
    schema = _manifest_schema(profile)
    prior_guards = None if approval is None else _stored_heads(approval, store, schema=schema)
    supplied = Path(source)
    if any(part.casefold() == ".secrets" for part in supplied.parts) or ".." in supplied.parts:
        raise CuratorImportError("folder manifest source is outside the permitted project paths")
    source_dir = require_safe_project_artifact_path(
        root / supplied, project_root=root, must_exist=True, require_file=False
    )
    if source_dir == root or not source_dir.is_dir():
        raise CuratorImportError("folder manifest source must be a project subdirectory")
    entries = _inventory(root, source_dir, profile)
    directories = _directory_identities(root, source_dir, entries)
    screen_digest = prescreen_profile_digest(root, profile)
    with store._authorization_scope() as authorization:
        files: list[dict[str, Any]] = []
        fingerprints: dict[Path, tuple[int, str]] = {}
        contents: dict[Path, bytes] = {}
        stamps: dict[Path, tuple[int, int, int, int, int]] = {}
        read_paths: set[Path] = set()
        captured = 0
        metadata_names = {rule.infor_filename, rule.variants_filename}
        for path in entries:
            relative = path.relative_to(source_dir)
            per_file = (
                rule.max_infor_bytes
                if path.name in metadata_names
                else runtime.import_limits.max_asset_bytes
            )
            ceiling = min(per_file, profile.manifest_max_snapshot_bytes - captured)
            stamp = _file_stamp(path)
            data = read_bounded_project_file(path, project_root=root, max_bytes=ceiling)
            if _file_stamp(path) != stamp:
                raise CuratorPreviewError("folder manifest source changed during capture")
            captured += len(data)
            digest = _sha256(data)
            files.append({"path": relative.as_posix(), "sha256": digest, "bytes": len(data)})
            contents[path] = data
            stamps[path] = stamp
            fingerprints[path] = (len(data), digest)

        def verify_layout() -> None:
            if entries != _inventory(
                root, source_dir, profile
            ) or directories != _directory_identities(root, source_dir, entries):
                raise CuratorPreviewError("folder manifest inventory or directory changed")

        def verify_screen_profile() -> None:
            try:
                current = prescreen_profile_digest(root, profile)
            except (OSError, ValueError) as error:
                raise CuratorPreviewError("VLM pre-screen profile changed") from error
            if current != screen_digest:
                raise CuratorPreviewError("VLM pre-screen profile changed")

        def verify_input() -> None:
            try:
                verify_layout()
                live_stamps = {path: _file_stamp(path) for path in entries}
                for path, (size, digest) in fingerprints.items():
                    read_bounded_project_file(
                        path,
                        project_root=root,
                        max_bytes=size,
                        expected_bytes=size,
                        expected_sha256=digest,
                    )
                verify_layout()
                if any(_file_stamp(path) != stamp for path, stamp in live_stamps.items()):
                    raise CuratorPreviewError("folder manifest source changed during verification")
                verify_screen_profile()
                if (
                    description is not None
                    and description_profile_digest is not None
                    and description_profile_digest
                    != _sha256(read_curator_config(root, description.vlm_profile))
                ):
                    raise CuratorPreviewError("description VLM profile changed after preview")
                if verify_description_profiles is not None:
                    verify_description_profiles()
            except (OSError, ValueError) as error:
                raise CuratorPreviewError(
                    "folder manifest source or profile changed after preview"
                ) from error

        verify_layout()

        def read_snapshot(path: Path, max_bytes: int) -> bytes:
            if path not in fingerprints:
                raise CuratorImportError("unrecognized file in the folder manifest snapshot")
            if len(contents[path]) > max_bytes or _file_stamp(path) != stamps[path]:
                raise CuratorPreviewError(
                    "project artifact identity changed during manifest planning"
                )
            read_paths.add(path)
            return contents[path]

        heads, _, _ = authorization.read_heads()
        attached, target_info = _attachment_targets(attachments, heads, profile)
        planned = plan_infor_import(
            profile,
            project_root=root,
            source_dir=source_dir,
            rights_class=rights_class,
            limits=runtime.import_limits,
            now=approval.approved_at if approval else utc_now(),
            attachments=attached,
            verified_read=read_snapshot,
        )
        if declared and not entries and all(issue.code == "no_folders" for issue in planned.issues):
            planned = replace(
                planned,
                issues=(),
                origin={**planned.origin, "concepts": [], "pictures": []},
            )
        if planned.issues or (not declared and not planned.records):
            if declared:
                refused = ", ".join(
                    f"{issue.file or '.'}: {issue.code}"
                    + (f" ({issue.message})" if issue.code == "duplicate_image_bytes" else "")
                    for issue in planned.issues
                )
                scope = declared_source_scope(source_dir.relative_to(root))
                prior_paths = set(_source_record_paths(heads, scope, profile).values())
                present_paths = {item["path"] for item in files}
                if missing_paths := sorted(prior_paths - present_paths):
                    refused += f"; missing prior pictures: {', '.join(missing_paths)}"
                raise CuratorImportError(f"folder manifest input was refused ({refused})")
            codes = ", ".join(sorted({issue.code for issue in planned.issues}))
            raise CuratorImportError(f"folder manifest input was refused ({codes or 'empty_plan'})")
        if read_paths != fingerprints.keys():
            raise CuratorImportError("folder manifest snapshot inventory changed before planning")
        by_sha: dict[str, Path] = {}
        for path, (_, digest) in fingerprints.items():
            if path.name not in metadata_names:
                by_sha.setdefault(digest, path)

        def asset_reader(path: Path) -> Callable[[], bytes]:
            return lambda: contents[path]

        planned = replace(
            planned,
            sources={
                bundle: replace(asset, read=asset_reader(by_sha[asset.sha256]))
                for bundle, asset in planned.sources.items()
            },
        )
        description_profile_digest = None
        description_schedule = None
        difference = None
        if declared:
            difference, unchanged = _declared_difference(
                planned, heads, declared_source_scope(source_dir.relative_to(root)), profile
            )
            guards = (
                unchanged
                if prior_guards is None
                else {
                    record_id: version
                    for record_id, version in unchanged.items()
                    if record_id in prior_guards
                }
            )
            if (
                description is None
                and prior_guards is not None
                and (guards != prior_guards or difference["changed"] or difference["missing"])
            ):
                raise CuratorImportError("folder manifest dependency head changed or went missing")
        else:
            guards = _guard_heads(planned, heads, target_info, prior_guards)
        chunks = tuple(
            plan_chunks(
                planned.records,
                planned.sources,
                limits=runtime.import_limits,
                max_records_per_transaction=runtime.store_limits.max_records_per_transaction,
            )
        )
        count, chunk_digests = _chunk_inventory(chunks, guards)
        if count == 0 and not declared:
            raise CuratorImportError("folder manifest has no new records")
        drafts = []
        for draft in planned.origin["drafts"]:
            attached_info = target_info.get(draft["folder"])
            drafts.append({**draft, "attachment": attached_info})
        if not declared and len({draft["concept_id"] for draft in drafts}) != len(drafts):
            raise CuratorImportError("multiple keyword folders resolve to the same concept")
        content = {
            "schema_version": schema,
            "store_binding": store.manifest_store_binding,
            "source": source_dir.relative_to(root).as_posix(),
            "source_directories": directories,
            "files": files,
            "topics": drafts,
            "rights_class": rights_class,
            "effective_rights": effective_rights(planned.records),
            "profile_sha256": _sha256(canonical_json_bytes(profile)),
            "profile_inputs": dict(profile_bindings or {}),
            "attachment_image_limit": profile.attachment_image_limit,
            "rights_policy_sha256": _sha256(
                canonical_json_bytes(
                    {"class": class_rule.model_dump(mode="python"), "cloud_use": profile.cloud_use}
                )
            ),
            "importer_id": profile.importer_id,
            "guard_heads": guards,
            "record_count": count,
            "chunk_digests": chunk_digests,
            "vlm_prescreen_enabled": profile.vlm_prescreen_enabled,
            "vlm_prescreen_profile_sha256": screen_digest,
            "vlm_prescreen_stage": profile.vlm_prescreen_stage,
            "vlm_prescreen_max_images": profile.vlm_prescreen_max_images,
        }
        if declared:
            content.update(
                {
                    key: planned.origin[key]
                    for key in ("visibility_mode", "description_source", "concepts", "pictures")
                }
            )
            if "skipped_duplicates" in planned.origin:
                content["skipped_duplicates"] = planned.origin["skipped_duplicates"]
        if fill_description_vectors is not None:
            description_schedule = fill_description_vectors(planned, verify_input)
        elif description is not None:
            from image_correction.knowledge_store_description_stage import describe_folder_snapshot

            def check_manifest(upper: PlannedImport, full_sha256: str) -> int:
                # Description text cannot change record IDs, links, rights, asset bytes or chunks.
                # Any matching prior head may become a guard depending on the text returned.
                possible_guards = {
                    record.record_id: heads[record.record_id].version_id
                    for record in upper.records
                    if record.record_id in heads
                }
                worst = {
                    **content,
                    "topics": [{**draft, "attachment": None} for draft in upper.origin["drafts"]],
                    "concepts": upper.origin["concepts"],
                    "guard_heads": possible_guards,
                    "record_count": len(upper.records),
                    "description_schedule_sha256": full_sha256,
                    "description_state": "complete",
                    "description_evidence": upper.origin["description_evidence"],
                }
                complete_bytes = canonical_folder_manifest(worst)[1]
                _check_manifest_size(complete_bytes, profile)
                _check_manifest_size(
                    canonical_folder_manifest(
                        {
                            **content,
                            "description_schedule_sha256": full_sha256,
                            "description_state": "planned",
                        }
                    )[1],
                    profile,
                )
                return len(complete_bytes)

            description_profile_digest = _sha256(read_curator_config(root, description.vlm_profile))
            planned, description_schedule = describe_folder_snapshot(
                root,
                profile,
                runtime,
                planned,
                files,
                source=source_dir.relative_to(root).as_posix(),
                rights_class=rights_class,
                store_binding=store.manifest_store_binding,
                profile_bindings=profile_bindings or {},
                read_config=read_curator_config,
                verify_input=verify_input,
                plan_only=description_plan_only,
                approved_sha256=approved_description_sha256,
                check_manifest=check_manifest,
            )
            content["description_schedule_sha256"] = description_schedule["full_schedule_sha256"]
            content["description_state"] = "planned" if description_plan_only else "complete"
            if not description_plan_only:
                difference, unchanged = _declared_difference(
                    planned, heads, declared_source_scope(source_dir.relative_to(root)), profile
                )
                guards = (
                    unchanged
                    if prior_guards is None
                    else {key: value for key, value in unchanged.items() if key in prior_guards}
                )
                if prior_guards is not None and (
                    guards != prior_guards or difference["changed"] or difference["missing"]
                ):
                    raise CuratorImportError(
                        "folder manifest dependency head changed or went missing"
                    )
                updated = {record.record_id: record for record in planned.records}
                chunks = tuple(
                    replace(chunk, records=tuple(updated[row.record_id] for row in chunk.records))
                    for chunk in chunks
                )
                count, chunk_digests = _chunk_inventory(chunks, guards)
                content.update(
                    topics=[{**draft, "attachment": None} for draft in planned.origin["drafts"]],
                    concepts=planned.origin["concepts"],
                    guard_heads=guards,
                    record_count=count,
                    chunk_digests=chunk_digests,
                    description_evidence=planned.origin["description_evidence"],
                )
        manifest_id, encoded = canonical_folder_manifest(content)
        _check_manifest_size(encoded, profile)
        if approval is not None and (
            manifest_id != approval.manifest_id or encoded != approval.document
        ):
            raise CuratorImportError(
                "folder inventory, import plan or rights differ from the approved manifest"
            )
        for draft_record in planned.records:
            head = heads.get(draft_record.record_id)
            if (
                head is not None
                and draft_record.record_id not in guards
                and (not declared or approval is not None)
                and (approval is None or head.etag != _approved_record(draft_record, approval).etag)
            ):
                raise CuratorImportError("folder manifest conflicts with an existing record")
        verify_layout()
        yield PreparedFolderManifest(
            manifest_id,
            encoded,
            content,
            planned,
            chunks,
            guards,
            difference,
            authorization,
            verify_input,
            verify_screen_profile,
            description_schedule,
        )


def _check_manifest_size(encoded: bytes, profile: CuratorImportProfile) -> None:
    if len(encoded) > profile.manifest_max_bytes:
        raise CuratorImportError(
            f"manifest_max_bytes={profile.manifest_max_bytes} needs {len(encoded)} document bytes "
            "(configured document byte bound)"
        )


def _chunk_inventory(
    chunks: Sequence[ImportChunk],
    guards: Mapping[str, str],
) -> tuple[int, list[str]]:
    known = set(guards)
    digests = []
    count = 0
    for chunk in chunks:
        fresh = [
            (record.record_id, record.payload_sha256)
            for record in chunk.records
            if record.record_id not in known
        ]
        count += len(fresh)
        known.update(record_id for record_id, _ in fresh)
        digests.append(_sha256(canonical_json_bytes(fresh)))
    return count, digests


def _attachment_targets(
    attachments: Mapping[str, str],
    heads: Mapping[str, KnowledgeRecord],
    profile: CuratorImportProfile,
) -> tuple[dict[str, ConceptPayload], dict[str, dict[str, str | None]]]:
    payloads: dict[str, ConceptPayload] = {}
    info: dict[str, dict[str, str | None]] = {}
    for folder, record_id in attachments.items():
        _name_key(folder)
        head = heads.get(record_id)
        if (
            head is None
            or not isinstance(head.payload, ConceptPayload)
            or head.domain != profile.domain
            or head.review.state is not ReviewState.APPROVED
            or head.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
        ):
            raise CuratorImportError(
                "attachment requires an exact active approved concept in this domain"
            )
        payloads[folder] = head.payload
        description = head.payload.concept.description
        info[folder] = {
            "record_id": head.record_id,
            "version_id": head.version_id,
            "stored_description_sha256": None
            if description is None
            else _sha256(description.encode("utf-8")),
        }
    return payloads, info


def _guard_heads(
    planned: PlannedImport,
    heads: Mapping[str, KnowledgeRecord],
    target_info: Mapping[str, Mapping[str, str | None]],
    prior: Mapping[str, str] | None,
) -> dict[str, str]:
    explicit = {item["record_id"] for item in target_info.values()}
    guards: dict[str, str] = {}
    for record in planned.records:
        head = heads.get(record.record_id)
        if prior is not None and record.record_id not in prior:
            continue
        if (
            head is not None
            and isinstance(record.payload, (ConceptPayload, PublisherPayload))
            and head.payload_sha256 == record.payload_sha256
            and head.lifecycle_state is KnowledgeLifecycleState.ACTIVE
            and head.review.state is ReviewState.APPROVED
        ):
            guards[record.record_id] = head.version_id
    if not explicit <= guards.keys() or (prior is not None and guards != prior):
        raise CuratorImportError("folder manifest dependency head changed")
    return guards


def _declared_difference(
    planned: PlannedImport,
    heads: Mapping[str, KnowledgeRecord],
    source_scope: str,
    profile: CuratorImportProfile,
) -> tuple[_Difference, dict[str, str]]:
    """Compare the exact incoming graph and the prior graph owned by this source."""
    prior = _source_record_paths(heads, source_scope, profile)
    incoming = {record.record_id: record for record in planned.records}
    paths = _source_record_paths(incoming, source_scope, profile)
    picture_heads = {
        head.payload.asset.sha256: head
        for head in heads.values()
        if isinstance(head.payload, AssetPayload)
    }
    difference: _Difference = {key: [] for key in ("new", "unchanged", "changed", "missing")}
    unchanged: dict[str, str] = {}
    for record_id, record in sorted(incoming.items()):
        head = heads.get(record_id)
        same_bytes = (
            picture_heads.get(record.payload.asset.sha256)
            if isinstance(record.payload, AssetPayload)
            else None
        )
        status: Literal["new", "unchanged", "changed", "missing"]
        if head is None:
            status = "new" if same_bytes is None else "changed"
        elif (
            head.domain == record.domain
            and head.lifecycle_state is KnowledgeLifecycleState.ACTIVE
            and head.review.state is ReviewState.APPROVED
            and (head.payload_sha256 == record.payload_sha256 or _is_approval_of(head, record))
        ):
            status = "unchanged"
            unchanged[record_id] = head.version_id
        else:
            status = "changed"
        row = _difference_row(record, paths.get(record_id))
        if head is None and same_bytes is not None:
            row["existing_record_id"] = same_bytes.record_id
        difference[status].append(row)
    for record_id in sorted(prior.keys() - incoming.keys()):
        difference["missing"].append(_difference_row(heads[record_id], prior[record_id]))
    return difference, unchanged


def _source_record_paths(
    records: Mapping[str, KnowledgeRecord], source_scope: str, profile: CuratorImportProfile
) -> dict[str, str]:
    paths: dict[str, str] = {}
    for record in records.values():
        if (
            record.domain != profile.domain
            or not isinstance(record.payload, SourceDocumentPayload)
            or not record.payload.source_locator.startswith(source_scope)
        ):
            continue
        relative, _, _ = record.payload.source_locator[len(source_scope) :].partition(":sha256:")
        path = unquote(relative)
        pending = [record.record_id]
        while pending:
            record_id = pending.pop()
            if record_id in paths or record_id not in records:
                continue
            paths[record_id] = path
            pending.extend(payload_links(records[record_id].payload))
    return paths


def _difference_row(record: KnowledgeRecord, path: str | None) -> dict[str, str]:
    row = {"record_id": record.record_id, "kind": record.payload.kind.value}
    if isinstance(record.payload, ConceptPayload):
        row["label"] = record.payload.concept.preferred_label
    elif path is not None:
        row["path"] = path
    return row


def _approved_record(record: KnowledgeRecord, approval: FolderManifestApproval) -> KnowledgeRecord:
    payload = record.payload
    if isinstance(payload, AssertionPayload):
        assertion = payload.assertion
        payload = AssertionPayload(
            assertion=type(assertion).model_validate(
                {
                    **assertion.model_dump(mode="python"),
                    "status": AssertionStatus.USER_APPROVED,
                    "reviewed_by": approval.curator_id,
                    "reviewed_at": approval.approved_at,
                }
            )
        )
    decision = ReviewDecision(
        state=ReviewState.APPROVED,
        reviewed_by=approval.curator_id,
        reviewed_at=approval.approved_at,
        reason=f"approved folder manifest {approval.manifest_id}",
    )
    return KnowledgeRecord.model_validate(
        {
            **record.model_dump(mode="python"),
            "lifecycle_state": KnowledgeLifecycleState.ACTIVE,
            "review": decision,
            "payload_sha256": knowledge_payload_sha256(payload),
            "payload": payload,
        }
    )


def execute_folder_manifest(
    store: KnowledgeStore,
    prepared: PreparedFolderManifest,
    approval: FolderManifestApproval,
    *,
    verify_profiles: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Import only sealed records and bytes, once per approved chunk."""
    if prepared.content.get("description_state") == "planned":
        raise CuratorImportError("an incomplete description plan cannot be imported")
    if approval.manifest_id != prepared.manifest_id or approval.document != prepared.document:
        raise CuratorImportError("folder import does not match its human approval")
    if prepared.difference is not None and (
        prepared.difference["changed"] or prepared.difference["missing"]
    ):
        raise CuratorImportError("folder import contains changed or missing prior records")
    prepared.verify_input()
    report: dict[str, Any] = {
        "manifest_id": approval.manifest_id,
        "status": "imported",
        "records_created": 0,
        "records_unchanged": 0,
        "chunks_committed": 0,
        "chunks_replayed": 0,
        "results": [],
    }

    def verify() -> None:
        prepared.verify_screen_profile()
        if verify_profiles is not None:
            verify_profiles()

    known = set(prepared.guard_heads)
    actor = prepared.content["importer_id"]
    pending_refusal: BaseException | None = None
    completed: list[tuple[bool, tuple[KnowledgeRecord, ...]]] = []
    for index, chunk in enumerate(prepared.chunks):
        draft = tuple(record for record in chunk.records if record.record_id not in known)
        if not draft:
            continue
        try:
            if pending_refusal is not None:
                raise pending_refusal
            digest = _sha256(canonical_json_bytes([(r.record_id, r.payload_sha256) for r in draft]))
            if digest != prepared.content["chunk_digests"][index]:
                raise CuratorImportError("folder manifest chunk does not match its approved plan")
            records = tuple(_approved_record(record, approval) for record in draft)
            bundle_paths = {
                record.payload.bundle_path
                for record in draft
                if isinstance(record.payload, AssetPayload)
            }
            assets = {
                asset.bundle_path: ValidatedAsset(
                    asset.bundle_path, asset.sha256, asset.content_type, asset.read(), asset.raster
                )
                for asset in chunk.sources
                if asset.bundle_path in bundle_paths
            }
            key = f"{approval.manifest_id}-{index}"
            graph = prepared._authorization.graph
            replaying = graph is not None and all(
                record.record_id in graph.heads for record in records
            )
            prior_count = len(completed)
            try:
                result = store.import_validated(
                    ValidatedKnowledgeImport(records, assets, digest, None),
                    actor_id=actor,
                    idempotency_key=key,
                    expected_heads={record.record_id: None for record in records},
                    guard_heads=prepared.guard_heads,
                    manifest_id=approval.manifest_id,
                    _authorization=prepared._authorization,
                    _verify_input=verify,
                )
                completed.append((result.created, result.records))
            except (Exception, KeyboardInterrupt) as error:
                if len(completed) == prior_count:
                    if replaying:
                        # An older receipt cannot tell whether this replay passed its checks.
                        raise
                    receipt = store._curator_write_receipt(
                        prepared._authorization,
                        key,
                        records,
                        actor_id=actor,
                        guard_heads=prepared.guard_heads,
                        manifest_id=approval.manifest_id,
                    )
                    if receipt is None:
                        raise
                    completed.append((True, receipt.records))
                pending_refusal = error
        except (Exception, KeyboardInterrupt) as error:
            refusal = approval_refusal(error, index)
            report.update(failed_chunk=index, error=refusal["message"], refusal=refusal)
            break
        known.update(record.record_id for record in draft)
    for created, committed in completed:
        if created:
            report["results"].extend(
                {"record_id": record.record_id, "version_id": record.version_id, "status": "ok"}
                for record in committed
            )
            report["records_created"] += len(committed)
            report["chunks_committed"] += 1
        else:
            report["records_unchanged"] += len(committed)
            report["chunks_replayed"] += 1
    if "refusal" in report:
        report["status"] = "partial" if report["results"] else "failed"
    return report
