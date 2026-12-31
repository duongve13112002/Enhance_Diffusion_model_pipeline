"""Command line for the curator import and bulk review of reference images.

Run as ``python -m image_correction.knowledge_curator_cli <command>``. Ordinary imports
store pending drafts, and ``decide`` reviews them in bounded transactions. A separate
PIN-checked folder manifest decision authorizes later import of its exact inventory.
Index build, wait and activate stay on the API or the curator SPA.

``set-concept-labels`` gives approved concepts the user-approved labels and aliases of a pinned
table (``knowledge_concept_labels``) behind the same terminal and PIN gate; ``backup-store`` and
``verify-concept-labels`` bracket it with a verified copy and a read-only before/after check.

``decide`` is a development-profile convenience, not a second approval authority: it refuses under
a trusted-gateway profile, accepts only the profile's ``development_actor_id``, needs a real
terminal and the curator PIN that the user stores with ``set-pin``. An agent never runs
``set-pin`` and never learns the PIN (see ``knowledge_curator_pin`` for the residual risk).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

from image_correction.config import ConfigurationError, load_service_settings
from image_correction.knowledge_concept_labels import (
    ConceptLabelError,
    LabelInputs,
    approval_reason,
    change_report,
    load_label_inputs,
    plan_changes,
    revised_records,
)
from image_correction.knowledge_concept_labels import utc_now as label_utc_now
from image_correction.knowledge_contracts import AssetPayload, KnowledgeRecord, canonical_json_bytes
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    CuratorPreviewError,
    PlannedImport,
    approval_refusal,
    effective_rights,
    execute_import,
    load_import_profile,
    plan_folder_import,
    plan_reimport,
    utc_now,
)
from image_correction.knowledge_curator_manifest import (
    PreparedFolderManifest,
    execute_folder_manifest,
    prepare_folder_manifest,
    read_curator_config,
    read_folder_approval,
)
from image_correction.knowledge_curator_pin import (
    CuratorConsole,
    CuratorPinError,
    PinVault,
    ScryptCost,
    SystemConsole,
)
from image_correction.knowledge_curator_review import (
    CuratorIdentityError,
    PendingGroup,
    check_curator_identity,
    cli_decision_reason,
    decide_records_batched,
    pending_groups,
)
from image_correction.knowledge_infor_import import plan_infor_import
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import (
    KnowledgeAuthorizationChangedError,
    KnowledgeStore,
    KnowledgeStoreError,
)
from image_correction.knowledge_store_backup import backup_store, verify_label_change
from image_correction.local_filesystem import LocalFilesystemError
from image_correction.paths import (
    ProjectPathError,
    ProjectPaths,
    resolve_project_path,
    resolve_project_root,
)
from image_correction.secrets import SecretLoadError

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 2
# Protocol-bound: the command committed a prefix and reports a refusal.
EXIT_PARTIAL = 3
_SETUP_ERRORS = (
    CuratorImportError,
    CuratorPinError,
    ConfigurationError,
    KnowledgeRuntimeConfigurationError,
    KnowledgeStoreError,
    LocalFilesystemError,
    ProjectPathError,
    SecretLoadError,
    OSError,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m image_correction.knowledge_curator_cli",
        description="Import reference images as pending-review drafts; review as a curator.",
    )
    parser.add_argument("--project-root", default=".", help="project root (default: current dir)")
    parser.add_argument("--config", required=True, help="knowledge service profile (YAML)")
    parser.add_argument("--profile", required=True, help="curator import profile under configs/")
    commands = parser.add_subparsers(dest="command", required=True)

    folder = commands.add_parser("import-folder", help="import a folder of images plus a CSV")
    folder.add_argument("--source", required=True, help="folder holding the images")
    folder.add_argument("--catalogue", help="catalogue CSV (default: <source>/<profile name>)")
    reimport = commands.add_parser("reimport", help="re-import an approved set as drafts")
    reimport.add_argument("--jsonl", required=True, help="knowledge-import JSONL file")
    reimport.add_argument("--archive", help="knowledge-assets ZIP bundle")
    infor = commands.add_parser(
        "import-infor", help="import folders with infor.txt and pictures as drafts"
    )
    infor.add_argument("--source", required=True, help="source directory holding the named folders")
    infor.add_argument(
        "--rights-class",
        required=True,
        help="user-declared rights class of every image (must be in the profile rights_classes)",
    )
    for sub in (folder, reimport, infor):
        sub.add_argument(
            "--dry-run", action="store_true", help="validate everything, write nothing"
        )
        sub.add_argument("--report", help="write the JSON report to this project-local path")

    pending = commands.add_parser("pending", help="list images waiting for curator review")
    pending.add_argument("--json", action="store_true", dest="as_json", help="machine-readable")

    set_pin = commands.add_parser(
        "set-pin", help="store the curator PIN that decide needs (run it yourself, in a terminal)"
    )
    set_pin.add_argument("--curator", required=True, help="human curator id from the profile")

    decide = commands.add_parser(
        "decide", help="approve or reject pending records (development profile, terminal, PIN)"
    )
    decide.add_argument("--curator", required=True, help="the profile's development_actor_id")
    decide.add_argument("--group", action="append", default=[], help="image group id (asset id)")
    decide.add_argument("--record", action="append", default=[], help="single record id")
    decide.add_argument("--all-pending", action="store_true", help="select every pending group")
    outcome = decide.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--approve", action="store_true")
    outcome.add_argument("--reject", action="store_true")
    decide.add_argument("--reason", help="required for --reject, optional note for --approve")
    preview = decide.add_mutually_exclusive_group()
    preview.add_argument("--preview", action="store_true", help="show the exact decision scope")
    preview.add_argument("--expect-preview-id", help="use the exact owner-reviewed scope")

    for name, help_text in (
        (
            "fill-folder-description-vectors",
            "embed the sealed draft pictures locally before planning",
        ),
        (
            "plan-folder-descriptions",
            "plan the exact pre-PIN description calls without sending any",
        ),
        ("run-folder-descriptions", "run an approved pre-PIN description schedule"),
        ("plan-folder-manifest", "show the exact folder manifest for human review"),
        ("approve-folder-manifest", "approve one exact folder manifest in a PIN-checked terminal"),
        ("import-approved-folder", "import the exact bytes bound to a human-approved manifest"),
    ):
        manifest = commands.add_parser(name, help=help_text)
        manifest.add_argument("--source", required=True, help="project-local keyword folder tree")
        manifest.add_argument("--rights-class", required=True, help="declared rights class")
        manifest.add_argument("--attach", action="append", default=[], metavar="FOLDER=CONCEPT_ID")
        manifest.add_argument("--report", help="write the report to a project-local path")
        if name == "fill-folder-description-vectors":
            manifest.add_argument("--embedding-profile", required=True)
        if name == "approve-folder-manifest":
            manifest.add_argument("--curator", required=True, help="the development curator id")
            manifest.add_argument("--expect-manifest-id", required=True)
            manifest.add_argument("--acknowledge-flags", action="store_true")
        elif name == "import-approved-folder":
            manifest.add_argument("--manifest-id", required=True)
        elif name == "run-folder-descriptions":
            manifest.add_argument("--approved-schedule-sha256", required=True)

    backup = commands.add_parser(
        "backup-store", help="copy the knowledge database and blobs to a new project-local folder"
    )
    backup.add_argument("--dest", required=True, help="new folder under the project root")
    labels = commands.add_parser(
        "set-concept-labels",
        help="apply the user-approved labels and aliases (development profile, terminal, PIN)",
    )
    labels.add_argument("--curator", required=True, help="the profile's development_actor_id")
    labels.add_argument(
        "--expect-sha256", required=True, help="sha256 of the label table the user approved"
    )
    labels.add_argument(
        "--dry-run", action="store_true", help="plan and report, no PIN prompt, no write"
    )
    labels.add_argument("--report", help="write the JSON report to this project-local path")
    verify = commands.add_parser(
        "verify-concept-labels", help="compare the live store with a backup (read-only)"
    )
    verify.add_argument("--backup", required=True, help="folder made by backup-store")
    verify.add_argument(
        "--expect",
        required=True,
        choices=("changed", "unchanged"),
        help="changed: only the approved concepts moved; unchanged: identical to the backup",
    )
    resolve = commands.add_parser(
        "resolve-folder-description",
        help="release or skip one held description call without sending",
    )
    resolve.add_argument("--claim-id", required=True)
    resolve.add_argument("--action", choices=("release", "skip"), required=True)
    return parser


def _settings(project_root: Path, config: str) -> KnowledgeRuntimeSettings:
    return assemble_knowledge_runtime_settings(
        load_service_settings(config, project_root, "knowledge")
    )


def _runtime(
    project_root: Path, config: str, *, encoded: bytes | None = None
) -> tuple[KnowledgeRuntimeSettings, KnowledgeStore]:
    resolved = load_service_settings(config, project_root, "knowledge", encoded=encoded)
    runtime = assemble_knowledge_runtime_settings(resolved)
    store = KnowledgeStore(
        resolved.project_paths.root,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    return runtime, store


def _print_json(payload: Mapping[str, Any]) -> None:
    """Print readable JSON (labels are Vietnamese); a console that cannot encode it gets escapes."""

    try:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    except UnicodeEncodeError:
        print(json.dumps(payload, indent=2, sort_keys=True))


def _emit(report: dict[str, Any], project_root: Path, destination: str | None) -> None:
    if destination is None:
        _print_json(report)
        return
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    target = resolve_project_path(project_root, destination, approved_directories=None)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text + "\n", encoding="utf-8")
    print(f"report written: {target}")


def _import_exit(report: dict[str, Any]) -> int:
    if report["status"] in {"imported", "dry_run"}:
        return EXIT_OK
    return EXIT_FAILED if report["status"] == "failed" else EXIT_REFUSED


def _run_import(args: argparse.Namespace, root: Path, profile: CuratorImportProfile) -> int:
    runtime, store = _runtime(root, args.config)
    now = utc_now()
    if args.command == "import-folder":
        planned = plan_folder_import(
            profile,
            project_root=root,
            source_dir=args.source,
            catalogue=args.catalogue,
            limits=runtime.import_limits,
            now=now,
        )
    elif args.command == "import-infor":
        planned = plan_infor_import(
            profile,
            project_root=root,
            source_dir=args.source,
            rights_class=args.rights_class,
            limits=runtime.import_limits,
            now=now,
        )
    else:
        planned = plan_reimport(
            profile,
            project_root=root,
            jsonl=args.jsonl,
            assets=args.archive,
            limits=runtime.import_limits,
            now=now,
        )
    report = execute_import(
        store,
        planned,
        profile,
        project_root=root,
        limits=runtime.import_limits,
        max_records_per_transaction=runtime.store_limits.max_records_per_transaction,
        commit=not args.dry_run,
        command=args.command,
    )
    _emit(report, root, args.report)
    return _import_exit(report)


def _run_pending(args: argparse.Namespace, root: Path) -> int:
    _, store = _runtime(root, args.config)
    groups = pending_groups(store)
    if args.as_json:
        print(json.dumps([group.as_json() for group in groups], indent=2, sort_keys=True))
    else:
        for group in groups:
            print(
                f"{group.group_id}\t{', '.join(group.labels)}\t"
                f"{', '.join(group.license_ids)}\t{', '.join(group.source_locators)}\t"
                f"{len(group.records)} records"
            )
            for label, description in group.descriptions:
                print(f"  description of {label} ({len(description)} characters):")
                for line in description.split("\n"):
                    print(f"    {line}")
        print(f"{len(groups)} image group(s) pending review")
    return EXIT_OK


def _targets(groups: Sequence[PendingGroup], args: argparse.Namespace) -> list[KnowledgeRecord]:
    by_group = {group.group_id: group for group in groups}
    pending_ids = {r.record_id: r for group in groups for r in (*group.records, *group.shared)}
    chosen: list[KnowledgeRecord] = []
    if args.all_pending and (args.group or args.record):
        raise CuratorImportError("--all-pending cannot be combined with explicit targets")
    for group_id in by_group if args.all_pending else args.group:
        group = by_group.get(group_id)
        if group is None:
            raise CuratorImportError(f"no pending image group {group_id!r}")
        # Shared concepts and publishers are approved with the image that needs them; a
        # rejection never rejects a record other images may still use.
        wanted = (*group.shared, *group.records) if args.approve else group.records
        chosen.extend(wanted)
    for record_id in args.record:
        record = pending_ids.get(record_id)
        if record is None:
            raise CuratorImportError(f"record {record_id!r} is not pending review")
        chosen.append(record)
    if not chosen:
        raise CuratorImportError("name at least one --group or --record to decide")
    return list({record.record_id: record for record in chosen}.values())


def _require_development_profile(runtime: KnowledgeRuntimeSettings, curator: str) -> None:
    """Terminal decisions mint no identity: only the development loopback actor, never a gateway."""

    api = runtime.api
    if api.trusted_gateway_required or api.development_actor_id is None:
        raise CuratorIdentityError(
            "terminal decisions are refused under a trusted-gateway profile; "
            "approve in the curator SPA behind the gateway"
        )
    if curator != api.development_actor_id:
        raise CuratorIdentityError(
            "--curator must equal the knowledge profile's development_actor_id"
        )


def _vault(root: Path, profile: CuratorImportProfile, cost: ScryptCost | None) -> PinVault:
    return PinVault(
        ProjectPaths(root),
        profile.pin_file,
        max_attempts=profile.pin_max_attempts,
        min_length=profile.pin_min_length,
        cost=cost,
    )


def _require_console(console: CuratorConsole) -> None:
    if not console.is_interactive():
        raise CuratorIdentityError("this command needs an interactive terminal; none is attached")


def _run_set_pin(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    console: CuratorConsole,
    cost: ScryptCost | None,
) -> int:
    _require_development_profile(_settings(root, args.config), args.curator)
    check_curator_identity(args.curator, profile)
    _require_console(console)
    _vault(root, profile, cost).set_pin(console, curator_id=args.curator)
    print(f"curator PIN stored for {args.curator}")
    return EXIT_OK


def _run_decide(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    console: CuratorConsole,
    cost: ScryptCost | None,
) -> int:
    runtime, store = _approval_runtime(args, root)
    _require_development_profile(runtime, args.curator)
    if profile.decision_batch_size > runtime.store_limits.max_records_per_transaction:
        raise CuratorImportError(
            "decision_batch_size exceeds the configured store transaction limit"
        )
    if not args.preview and not args.expect_preview_id:
        raise CuratorPreviewError("decide requires the reviewed preview ID")
    reason = cli_decision_reason(args.reject, args.reason)
    state = "approved" if args.approve else "rejected"
    results: list[dict[str, Any]] | None = None
    refusal = None
    try:
        with store._authorization_scope() as authorization:
            heads, _, head_digest = authorization.read_heads()
            groups = pending_groups(store, heads=heads.values())
            try:
                targets = _targets(groups, args)
            except CuratorImportError as error:
                if args.preview:
                    raise
                raise CuratorPreviewError("decision preview selection changed") from error
            check_curator_identity(
                args.curator, profile, record_authors={record.created_by for record in targets}
            )
            rights = {
                record.payload.asset.rights_policy_id
                for record in targets
                if isinstance(record.payload, AssetPayload)
            }
            if rights - heads.keys():
                raise CuratorPreviewError("decision preview contains an unresolved rights policy")
            selected = {record.record_id for record in targets}
            shown_groups = []
            for group in groups:
                members = [
                    record.record_id for record in group.records if record.record_id in selected
                ]
                shared = [
                    record.record_id for record in group.shared if record.record_id in selected
                ]
                if members or shared:
                    shown_groups.append(
                        {**group.as_json(), "records": members, "shared_records": shared}
                    )
            document = {
                "schema_version": "knowledge-curator-decision-preview-v1",
                "store_binding": store.manifest_store_binding,
                "heads_sha256": head_digest,
                "profile_sha256": sha256(canonical_json_bytes(profile)).hexdigest(),
                "profile_inputs": getattr(args, "_profile_inputs", {}),
                "selectors": {
                    "groups": args.group,
                    "records": args.record,
                    "all_pending": args.all_pending,
                },
                "state": state,
                "curator": args.curator,
                "reason": reason,
                "groups": shown_groups,
                "records": [
                    {
                        "record_id": row.record_id,
                        "version_id": row.version_id,
                        "kind": row.kind.value,
                        "payload_sha256": row.payload_sha256,
                        "etag": row.etag,
                    }
                    for row in targets
                ],
                "effective_rights": effective_rights(
                    [*targets, *(heads[key] for key in sorted(rights))]
                ),
            }
            preview_id = f"decision-{sha256(canonical_json_bytes(document)).hexdigest()}"
            _verify_bound_profiles(args, root)
            if args.preview:
                _print_json({"preview_id": preview_id, **document})
                return EXIT_OK
            if args.expect_preview_id != preview_id:
                raise CuratorPreviewError("decision preview changed; review the current selection")
            _require_console(console)
            action = f"{state} {len(targets)} record(s) as {args.curator} under {preview_id}"
            _vault(root, profile, cost).verify(console, curator_id=args.curator, action=action)
            _verify_bound_profiles(args, root)
            results = decide_records_batched(
                store,
                targets,
                curator_id=args.curator,
                approve=args.approve,
                reason=reason,
                batch_size=profile.decision_batch_size,
                api_settings=runtime.api,
                _authorization=authorization,
                _verify_input=lambda: _verify_bound_profiles(args, root),
            )
    except (Exception, KeyboardInterrupt) as error:
        if results is None:
            if isinstance(error, KnowledgeAuthorizationChangedError):
                raise CuratorPreviewError("decision preview changed before the write") from error
            raise
        refusal = approval_refusal(error, None)
    if results and results[-1]["status"] == "error":
        refusal = results.pop()
    report = {"state": state, "curator": args.curator, "results": results, "status": "complete"}
    if refusal is None:
        _print_json(report)
        return EXIT_OK
    report.update(status="partial" if results else "refused", refusal=refusal)
    _print_json(report)
    return EXIT_PARTIAL if results else EXIT_REFUSED


def _manifest_attachments(items: Sequence[str]) -> dict[str, str]:
    attachments: dict[str, str] = {}
    for item in items:
        folder, separator, record_id = item.rpartition("=")
        if not separator or not folder or not record_id or folder in attachments:
            raise CuratorImportError("--attach needs a distinct FOLDER=CONCEPT_ID")
        attachments[folder] = record_id
    return attachments


def _approval_runtime(
    args: argparse.Namespace, root: Path
) -> tuple[KnowledgeRuntimeSettings, KnowledgeStore]:
    encoded = getattr(args, "_config_bytes", None)
    return (
        _runtime(root, args.config)
        if encoded is None
        else _runtime(root, args.config, encoded=encoded)
    )


def _verify_bound_profiles(args: argparse.Namespace, root: Path) -> None:
    expected: Mapping[str, str] = getattr(args, "_profile_inputs", {})
    try:
        for name, digest in expected.items():
            if sha256(read_curator_config(root, getattr(args, name))).hexdigest() != digest:
                raise CuratorPreviewError("curator approval profile changed after preview")
    except (OSError, ValueError) as error:
        raise CuratorPreviewError("curator approval profile changed after preview") from error


def _run_folder_manifest(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    console: CuratorConsole,
    cost: ScryptCost | None,
) -> int:
    runtime, store = _approval_runtime(args, root)
    approving = args.command == "approve-folder-manifest"
    if approving:
        _require_development_profile(runtime, args.curator)
        check_curator_identity(args.curator, profile, record_authors={profile.importer_id})
        _require_console(console)
    approval = (
        read_folder_approval(store, args.manifest_id, profile)
        if args.command == "import-approved-folder"
        else None
    )
    report: dict[str, Any] | None = None
    filling = args.command == "fill-folder-description-vectors"

    def fill(planned: PlannedImport, verify: Callable[[], None]) -> dict[str, Any]:
        from image_correction.knowledge_store_description_vectors import fill_description_vectors

        return fill_description_vectors(
            root, args.embedding_profile, runtime, args.rights_class, planned, verify
        )

    try:
        with prepare_folder_manifest(
            root,
            args.source,
            args.rights_class,
            _manifest_attachments(args.attach),
            profile,
            runtime,
            store,
            approval=approval,
            profile_bindings=getattr(args, "_profile_inputs", None),
            description_plan_only=args.command == "plan-folder-descriptions",
            approved_description_sha256=getattr(args, "approved_schedule_sha256", None),
            verify_description_profiles=lambda: _verify_bound_profiles(args, root),
            fill_description_vectors=fill if filling else None,
        ) as prepared:
            _verify_bound_profiles(args, root)
            if filling:
                assert prepared.description_schedule is not None
                report = {
                    "status": "description_vectors_ready",
                    **prepared.description_schedule,
                    "results": [],
                }
                code = EXIT_OK
            elif args.command == "plan-folder-descriptions":
                report = {
                    "status": "description_planned",
                    "description_schedule": prepared.description_schedule,
                    "results": [],
                }
                code = EXIT_OK
            elif approval is not None:
                report = execute_folder_manifest(
                    store,
                    prepared,
                    approval,
                    verify_profiles=lambda: _verify_bound_profiles(args, root),
                )
                code = {"imported": EXIT_OK, "partial": EXIT_PARTIAL, "failed": EXIT_FAILED}[
                    report["status"]
                ]
            else:
                report, code = _review_folder(
                    args, root, profile, console, cost, runtime, store, prepared
                )
    except (Exception, KeyboardInterrupt) as error:
        if report is not None and (report["results"] or report["status"] == "approved"):
            if "refusal" not in report:
                report.update(status="partial", refusal=approval_refusal(error, None))
            code = EXIT_PARTIAL
        elif isinstance(error, ValueError) and not isinstance(
            error, (CuratorImportError, CuratorPinError)
        ):
            raise CuratorImportError(str(error)) from None
        else:
            raise
    assert report is not None
    try:
        _emit(report, root, args.report)
    except (OSError, ProjectPathError, KeyboardInterrupt) as error:
        if args.report is None:
            raise
        print(f"report destination unavailable: {error}", file=sys.stderr)
        _print_json(report)
    return code


def _review_folder(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    console: CuratorConsole,
    cost: ScryptCost | None,
    runtime: KnowledgeRuntimeSettings,
    store: KnowledgeStore,
    prepared: PreparedFolderManifest,
) -> tuple[dict[str, Any], int]:
    approving = args.command == "approve-folder-manifest"
    if prepared.content.get("description_state") == "planned":
        raise CuratorPreviewError("complete the approved description schedule before review")
    if approving and args.expect_manifest_id != prepared.manifest_id:
        raise CuratorPreviewError("reviewed manifest id does not match the current inventory")
    report = {
        "manifest_id": prepared.manifest_id,
        "manifest": prepared.content,
        "status": "planned",
        "results": [],
    }
    if prepared.description_schedule is not None:
        report["description_schedule"] = prepared.description_schedule
    if prepared.difference is not None:
        report["difference"] = prepared.difference
        reason = None
        if prepared.difference["changed"] or prepared.difference["missing"]:
            reason = "the folder manifest contains changed or missing prior records"
        elif approving and prepared.content["record_count"] == 0:
            reason = "the folder manifest has no new records"
        if reason is not None:
            report.update(
                status="held", refusal=approval_refusal(CuratorPreviewError(reason), None)
            )
            return report, EXIT_REFUSED
    if profile.vlm_prescreen_enabled:
        from image_correction.knowledge_curator_prescreen import screen_prepared_folder

        screen = screen_prepared_folder(
            root, profile, prepared, max_pixels=runtime.import_limits.max_image_pixels
        )
        report["prescreen"] = screen
        if screen["status"] not in {"clear", "flagged"} or (
            approving and screen["status"] == "flagged" and not args.acknowledge_flags
        ):
            report["status"] = "held"
            report["refusal"] = approval_refusal(
                CuratorPreviewError(f"pre-screen {screen['status']}"), None
            )
            return report, EXIT_REFUSED
        if approving and screen["status"] == "flagged":
            print(
                json.dumps({"manifest_id": prepared.manifest_id, "prescreen": screen}),
                file=sys.stderr,
            )
    if approving:
        action = f"approve {prepared.content['record_count']} records in {prepared.manifest_id}"
        _vault(root, profile, cost).verify(console, curator_id=args.curator, action=action)

        def verify() -> None:
            prepared.verify_input()
            _verify_bound_profiles(args, root)

        grant = store.record_manifest_approval(
            prepared.document,
            curator_id=args.curator,
            expected_heads=prepared.guard_heads,
            _authorization=prepared._authorization,
            _verify_input=verify,
        )
        report.update(
            status="approved",
            curator=grant.curator_id,
            approved_at=grant.approved_at.isoformat(),
        )
    return report, EXIT_OK


def _label_inputs(root: Path, profile: CuratorImportProfile) -> LabelInputs:
    if profile.concept_labels is None:
        raise ConceptLabelError(
            "labels_not_configured", "the profile has no concept_labels section"
        )
    return load_label_inputs(profile.concept_labels, root)


def _run_backup(args: argparse.Namespace, root: Path) -> int:
    runtime, _ = _runtime(root, args.config)
    manifest = backup_store(
        runtime.store_limits.sqlite_policy,
        project_root=root,
        database=runtime.database_path,
        blob_root=runtime.blob_root,
        destination=args.dest,
    )
    _print_json(manifest)
    return EXIT_OK


def _run_verify_labels(args: argparse.Namespace, root: Path, profile: CuratorImportProfile) -> int:
    runtime, _ = _runtime(root, args.config)
    result = verify_label_change(
        runtime.store_limits.sqlite_policy,
        project_root=root,
        backup=args.backup,
        live_database=runtime.database_path,
        expect=args.expect,
        inputs=_label_inputs(root, profile) if args.expect == "changed" else None,
    )
    _print_json(result)
    return EXIT_OK if result["status"] == "verified" else EXIT_FAILED


def _run_set_labels(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    console: CuratorConsole,
    cost: ScryptCost | None,
) -> int:
    inputs = _label_inputs(root, profile)
    if args.expect_sha256 != inputs.table_sha256:
        raise ConceptLabelError(
            "expect_mismatch", "--expect-sha256 does not equal the profile table_sha256"
        )
    runtime, store = _runtime(root, args.config)
    _require_development_profile(runtime, args.curator)
    # The new revision is authored by the curator, who is also its approver: the content is the
    # user's own table, so the importer-versus-reviewer separation of `decide` does not apply.
    check_curator_identity(args.curator, profile)
    limits = runtime.store_limits
    heads = store.list_current()
    changes = plan_changes(
        inputs.entries, heads, max_records_per_transaction=limits.max_records_per_transaction
    )
    pending = [change for change in changes if change.action == "apply"]
    report: dict[str, Any] = {
        "curator": args.curator,
        "table_sha256": inputs.table_sha256,
        "approval_sha256": inputs.approval_sha256,
        "concepts": change_report(changes),
        "pending": len(pending),
    }
    if not pending:
        report["status"] = "unchanged"
        _emit(report, root, args.report)
        return EXIT_OK
    if args.dry_run:
        report["status"] = "dry_run"
        _emit(report, root, args.report)
        return EXIT_OK
    _require_console(console)
    action = (
        f"relabel {len(pending)} concept(s) as {args.curator} (table {inputs.table_sha256[:12]})"
    )
    # The PIN gate precedes every store write; nothing above this line changed the store.
    _vault(root, profile, cost).verify(console, curator_id=args.curator, action=action)
    records = revised_records(
        changes,
        curator_id=args.curator,
        reason=approval_reason(inputs),
        now=label_utc_now(),
    )
    result = store.create_versions(
        records,
        actor_id=args.curator,
        idempotency_key=f"concept-labels-{inputs.table_sha256[:32]}-{inputs.approval_sha256[:16]}",
        expected_heads={change.head.record_id: change.head.version_id for change in pending},
    )
    report["status"] = "applied"
    report["written"] = len(records)
    report["version_ids"] = [record.version_id for record in result.records]
    _emit(report, root, args.report)
    return EXIT_OK


def _main(
    argv: Sequence[str] | None, *, console: CuratorConsole, pin_cost: ScryptCost | None = None
) -> int:
    """Entry point with injectable console and PIN cost; tests only. ``main`` uses the real ones."""

    args = _parser().parse_args(argv)
    try:
        root = resolve_project_root(args.project_root)
        if args.command in {
            "decide",
            "fill-folder-description-vectors",
            "plan-folder-descriptions",
            "run-folder-descriptions",
            "plan-folder-manifest",
            "approve-folder-manifest",
            "import-approved-folder",
        }:
            profile_bytes = read_curator_config(root, args.profile)
            args._config_bytes = read_curator_config(root, args.config)
            args._profile_inputs = {
                "profile": sha256(profile_bytes).hexdigest(),
                "config": sha256(args._config_bytes).hexdigest(),
            }
            profile = load_import_profile(args.profile, root, encoded=profile_bytes)
        else:
            profile = load_import_profile(args.profile, root)
        if args.command in {"import-folder", "reimport", "import-infor"}:
            return _run_import(args, root, profile)
        if args.command == "pending":
            return _run_pending(args, root)
        if args.command == "set-pin":
            return _run_set_pin(args, root, profile, console, pin_cost)
        if args.command == "backup-store":
            return _run_backup(args, root)
        if args.command == "verify-concept-labels":
            return _run_verify_labels(args, root, profile)
        if args.command == "set-concept-labels":
            return _run_set_labels(args, root, profile, console, pin_cost)
        if args.command == "resolve-folder-description":
            from image_correction.knowledge_store_description_run import resolve_description_call

            infor = profile.infor_import
            declared = None if infor is None else infor.declared_names
            if declared is None or declared.description is None:
                raise CuratorImportError("description resolution requires model_describe")
            resolve_description_call(root, declared.description, args.claim_id, args.action)
            _print_json({"status": args.action, "claim_id": args.claim_id})
            return EXIT_OK
        if args.command in {
            "fill-folder-description-vectors",
            "plan-folder-descriptions",
            "run-folder-descriptions",
            "plan-folder-manifest",
            "approve-folder-manifest",
            "import-approved-folder",
        }:
            return _run_folder_manifest(args, root, profile, console, pin_cost)
        return _run_decide(args, root, profile, console, pin_cost)
    except (*_SETUP_ERRORS, KeyboardInterrupt) as error:
        if args.command in {"decide", "approve-folder-manifest", "import-approved-folder"}:
            _print_json(
                {"status": "refused", "results": [], "refusal": approval_refusal(error, None)}
            )
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_REFUSED


def main(argv: Sequence[str] | None = None) -> int:
    return _main(argv, console=SystemConsole())


if __name__ == "__main__":
    raise SystemExit(main())
