"""Command line for the curator import and bulk review of reference images.

Run as ``python -m image_correction.knowledge_curator_cli <command>``. Commands never approve
what they import: ``import-folder``, ``import-infor`` and ``reimport`` store drafts awaiting
review, ``pending`` lists them with any concept description, and ``decide`` records a human
curator's approval or rejection through the knowledge-v1 API routes. Index build, wait and
activate stay on the API or the curator SPA.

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
import asyncio
import json
import sys
from collections.abc import Mapping, Sequence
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
from image_correction.knowledge_contracts import KnowledgeRecord
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    execute_import,
    load_import_profile,
    plan_folder_import,
    plan_reimport,
    utc_now,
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
    build_review_app,
    check_curator_identity,
    cli_decision_reason,
    decide_records,
    pending_groups,
)
from image_correction.knowledge_infor_import import plan_infor_import
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreError
from image_correction.knowledge_store_backup import backup_store, verify_label_change
from image_correction.paths import (
    ProjectPathError,
    ProjectPaths,
    resolve_project_path,
    resolve_project_root,
)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 2
_SETUP_ERRORS = (
    CuratorImportError,
    CuratorPinError,
    ConfigurationError,
    KnowledgeRuntimeConfigurationError,
    KnowledgeStoreError,
    ProjectPathError,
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
        "import-infor", help="import keyword folders (infor.txt plus images) as drafts"
    )
    infor.add_argument("--source", required=True, help="folder holding one folder per keyword")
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
    outcome = decide.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--approve", action="store_true")
    outcome.add_argument("--reject", action="store_true")
    decide.add_argument("--reason", help="required for --reject, optional note for --approve")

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
    return parser


def _settings(project_root: Path, config: str) -> KnowledgeRuntimeSettings:
    return assemble_knowledge_runtime_settings(
        load_service_settings(config, project_root, "knowledge")
    )


def _runtime(project_root: Path, config: str) -> tuple[KnowledgeRuntimeSettings, KnowledgeStore]:
    resolved = load_service_settings(config, project_root, "knowledge")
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
        max_read_records=runtime.store_limits.max_read_records,
        commit=not args.dry_run,
        command=args.command,
    )
    _emit(report, root, args.report)
    return _import_exit(report)


def _run_pending(args: argparse.Namespace, root: Path) -> int:
    runtime, store = _runtime(root, args.config)
    groups = pending_groups(store, runtime.store_limits.max_read_records)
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
    for group_id in args.group:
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
    runtime, store = _runtime(root, args.config)
    _require_development_profile(runtime, args.curator)
    groups = pending_groups(store, runtime.store_limits.max_read_records)
    targets = _targets(groups, args)
    check_curator_identity(
        args.curator, profile, record_authors={record.created_by for record in targets}
    )
    reason = cli_decision_reason(args.reject, args.reason)
    _require_console(console)
    action = f"{'approve' if args.approve else 'reject'} {len(targets)} record(s) as {args.curator}"
    _vault(root, profile, cost).verify(console, curator_id=args.curator, action=action)
    state = "approved" if args.approve else "rejected"
    app = build_review_app(
        store,
        curator_id=args.curator,
        import_limits=runtime.import_limits,
        api_settings=runtime.api,
    )
    results = asyncio.run(decide_records(app, targets, state=state, reason=reason))
    print(json.dumps({"state": state, "curator": args.curator, "results": results}, indent=2))
    return EXIT_OK if all(item["status"] == "ok" for item in results) else EXIT_FAILED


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
    heads = store.list_current(limits.max_read_records, require_complete=True)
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
        return _run_decide(args, root, profile, console, pin_cost)
    except _SETUP_ERRORS as error:
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_REFUSED


def main(argv: Sequence[str] | None = None) -> int:
    return _main(argv, console=SystemConsole())


if __name__ == "__main__":
    raise SystemExit(main())
