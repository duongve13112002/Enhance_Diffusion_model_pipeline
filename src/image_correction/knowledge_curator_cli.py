"""Command line for the curator import and bulk review of reference images.

Run as ``python -m image_correction.knowledge_curator_cli <command>``. Commands never approve
what they import: ``import-folder`` and ``reimport`` store drafts awaiting review, ``pending``
lists them, and ``decide`` records a human curator's approval or rejection through the
knowledge-v1 API routes. Index build, wait and activate stay on the API or the curator SPA.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from image_correction.config import ConfigurationError, load_service_settings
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
from image_correction.knowledge_curator_review import (
    CuratorIdentityError,
    PendingGroup,
    build_review_app,
    check_curator_identity,
    decide_records,
    pending_groups,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreError
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 2
_SETUP_ERRORS = (
    CuratorImportError,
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
    for sub in (folder, reimport):
        sub.add_argument(
            "--dry-run", action="store_true", help="validate everything, write nothing"
        )
        sub.add_argument("--report", help="write the JSON report to this project-local path")

    pending = commands.add_parser("pending", help="list images waiting for curator review")
    pending.add_argument("--json", action="store_true", dest="as_json", help="machine-readable")

    decide = commands.add_parser("decide", help="approve or reject pending records")
    decide.add_argument("--curator", required=True, help="human curator id from the profile")
    decide.add_argument("--group", action="append", default=[], help="image group id (asset id)")
    decide.add_argument("--record", action="append", default=[], help="single record id")
    outcome = decide.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--approve", action="store_true")
    outcome.add_argument("--reject", action="store_true")
    decide.add_argument("--reason", help="required for --reject, optional note for --approve")
    return parser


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


def _emit(report: dict[str, Any], project_root: Path, destination: str | None) -> None:
    text = json.dumps(report, indent=2, sort_keys=True)
    if destination is None:
        print(text)
        return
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


def _run_decide(
    args: argparse.Namespace,
    root: Path,
    profile: CuratorImportProfile,
    *,
    is_interactive: Callable[[], bool],
    confirm: Callable[[str], str],
) -> int:
    runtime, store = _runtime(root, args.config)
    groups = pending_groups(store, runtime.store_limits.max_read_records)
    targets = _targets(groups, args)
    check_curator_identity(
        args.curator, profile, record_authors={record.created_by for record in targets}
    )
    if not is_interactive():
        raise CuratorIdentityError("a decision needs an interactive terminal; none is attached")
    answer = confirm(
        f"Type your curator id ({args.curator}) to {'approve' if args.approve else 'reject'} "
        f"{len(targets)} record(s): "
    )
    if answer.strip() != args.curator:
        raise CuratorIdentityError("the typed confirmation does not match the curator id")
    state = "approved" if args.approve else "rejected"
    app = build_review_app(
        store,
        curator_id=args.curator,
        import_limits=runtime.import_limits,
        api_settings=runtime.api,
    )
    results = asyncio.run(decide_records(app, targets, state=state, reason=args.reason))
    print(json.dumps({"state": state, "curator": args.curator, "results": results}, indent=2))
    return EXIT_OK if all(item["status"] == "ok" for item in results) else EXIT_FAILED


def main(
    argv: Sequence[str] | None = None,
    *,
    is_interactive: Callable[[], bool] | None = None,
    confirm: Callable[[str], str] | None = None,
) -> int:
    args = _parser().parse_args(argv)
    interactive = is_interactive or (lambda: sys.stdin.isatty() and sys.stdout.isatty())
    try:
        root = resolve_project_root(args.project_root)
        profile = load_import_profile(args.profile, root)
        if args.command in {"import-folder", "reimport"}:
            return _run_import(args, root, profile)
        if args.command == "pending":
            return _run_pending(args, root)
        return _run_decide(
            args, root, profile, is_interactive=interactive, confirm=confirm or input
        )
    except _SETUP_ERRORS as error:
        print(f"refused: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
