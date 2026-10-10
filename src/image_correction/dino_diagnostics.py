"""DINO-only owned diagnostic entry; qualified services never import this module."""

from __future__ import annotations

import argparse
from pathlib import Path

from .dino_server import main as serve_main
from .dino_settings import load_dino_service_settings
from .owned_service_diagnostics import run_with_diagnostics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--require-test-security", action="store_true")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)

    def invoke() -> int:
        return serve_main(["--project-root", str(args.project_root), "--config", str(args.config)])

    return run_with_diagnostics(
        args.project_root,
        args.config,
        "dino",
        None,
        args.log,
        invoke,
        require_test_security=args.require_test_security,
        settings_loader=load_dino_service_settings,
    )


if __name__ == "__main__":
    raise SystemExit(main())
