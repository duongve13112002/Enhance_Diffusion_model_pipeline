"""Read-only command line entrypoints for the Sprint 1 foundation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .config import ConfigurationError, load_runtime_settings
from .service_contracts import unconfigured_service_info


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="image-correction")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="Validate the foundation environment and paths")
    doctor.add_argument("--project-root", type=Path, default=Path.cwd())
    doctor.add_argument("--config", type=Path, default=Path("configs/dev.yaml"))

    subparsers.add_parser("service-info", help="Print the truthful unconfigured service contract")
    return parser


def _doctor(project_root: Path, config_path: Path) -> int:
    try:
        resolved = load_runtime_settings(config_path, project_root)
        environment = Path(sys.prefix).resolve()
        expected_environment = resolved.project_paths.resolve(
            ".venv", approved_directories={".venv"}, require_exists=True
        )
        if environment != expected_environment:
            raise ConfigurationError("doctor must run from the project virtual environment")
    except ConfigurationError:
        print(json.dumps({"status": "failed", "reason": "configuration_or_environment"}))
        return 2

    print(
        json.dumps(
            {
                "status": "ok",
                "profile": resolved.settings.profile,
                "schema_version": resolved.settings.schema_version,
                "environment_is_project_local": True,
                "managed_paths_valid": True,
                "credential_values_checked": False,
                "models_loaded": False,
            },
            sort_keys=True,
        )
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run one bounded command without starting a long-lived service."""

    args = _build_parser().parse_args(argv)
    if args.command == "doctor":
        return _doctor(args.project_root, args.config)
    if args.command == "service-info":
        print(unconfigured_service_info().model_dump_json())
        return 0
    raise AssertionError("argparse accepted an unknown command")
