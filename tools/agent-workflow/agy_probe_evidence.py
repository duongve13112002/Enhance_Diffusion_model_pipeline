"""PM-only assembler of an `agy-probe-evidence/7` manifest from live probe reports (decisions 757, 758).

Input: the local profile, a project-local JSON map `{REQUIRED cell: project-relative report path}` (explicit,
never "latest" globbing) and a project-local output path. Each cell is judged from its `agy-probe-report/1`
report by the binding table of `agy_hook_probe.py` (the same `judge_cell` the evaluator reruns). A cell with no
report, or any refusal, is listed and nothing is written: an absent cell is never filled, a unit test never
stands for a live cell. The tool never runs a probe or agy, never edits a profile and never writes the
qualification record (that stays `agy_hook_probe.py`).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


class RefusedError(ValueError):
    """Every problem found, one per line; nothing was written."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


def load_backend() -> Any:
    """The host backend (registered once, by file location); the evaluator comes through its `module()` so
    a foreign `agy_hook_probe` in `sys.modules` is refused."""
    existing = sys.modules.get("agy_backend")
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location("agy_backend", HERE / "agy_backend.py")
    if spec is None or spec.loader is None:
        raise ValueError("missing backend")
    backend = importlib.util.module_from_spec(spec)
    sys.modules["agy_backend"] = backend
    spec.loader.exec_module(backend)
    return backend


def read_report(
    backend: Any, cfg: Mapping[str, Any], root: Path, relative: object
) -> tuple[str, bytes, Any]:
    """One report, hashed and parsed from the same bytes (no read race between the two)."""
    rt = cfg["runtime"]
    rel = backend.relative(relative, "report path")
    path = backend.contained(root, rel)
    data = path.read_bytes()
    return rel, data, backend.strict_json(data, rt["max_output_bytes"], rt["hooks"]["max_depth"])


def assemble(
    backend: Any,
    probe: Any,
    cfg: Mapping[str, Any],
    root: Path,
    bound: Mapping[str, Any],
    mapping: object,
    roles: list[str],
) -> dict[str, Any]:
    """The manifest for `roles` (from `probe.requested_roles`), verified in process by `probe.verify_evidence`;
    raises `RefusedError` with every problem. A map cell the roles do not need is refused, never carried."""
    if not isinstance(mapping, dict) or not all(isinstance(k, str) for k in mapping):
        raise RefusedError(["map: a JSON object {cell: report path} is required"])
    need = probe.role_cells(roles)
    problems = [
        f"unknown cell in map: {name}" for name in sorted(set(mapping) - probe.REQUIRED_CELLS)
    ]
    problems += [
        f"not needed by {', '.join(roles)}: {name} (remove it from the map)"
        for name in sorted((set(mapping) & probe.REQUIRED_CELLS) - need)
    ]
    rt = cfg["runtime"]
    residual = backend.applicable_residuals(rt, bound["expected"]["build"]["sha256"])
    cells: dict[str, Any] = {}
    artifacts: dict[str, str] = {}
    for name in sorted(need):
        if name not in mapping:
            problems.append(f"absent: {name}")
            continue
        try:
            rel, data, report = read_report(backend, cfg, root, mapping[name])
            judged = probe.judge_cell(name, report, bound["current"], residual)
        except (ValueError, OSError) as exc:
            problems.append(f"refused: {name}: {exc}")
            continue
        checksum = hashlib.sha256(data).hexdigest()
        if artifacts.get(rel, checksum) != checksum:
            problems.append(f"refused: {name}: report changed while assembling")
            continue
        artifacts[rel] = checksum
        cells[name] = {**judged, "evidence_sha256": checksum}
    if problems:
        raise RefusedError(problems)
    schemas = rt["tool_schemas"]
    manifest = {
        "schema": probe.EVIDENCE_SCHEMA,
        **bound["expected"],
        "qualified_roles": roles,
        "cells": cells,
        "tools": sorted(t for t in backend.TOOLS if not backend.is_record_only(schemas.get(t))),
        "artifacts": artifacts,
    }
    try:
        probe.verify_evidence(backend, cfg, root, manifest, bound, roles)
    except ValueError as exc:
        raise RefusedError([f"evaluator refused the manifest: {exc}"]) from exc
    return manifest


def write_new(backend: Any, root: Path, relative: str, text: str, forbidden: Path) -> Path:
    """Write once into a new project-local file (temporary sibling, then rename); never overwrite."""
    destination = backend.contained(root, backend.relative(relative, "output path"))
    if destination == forbidden:
        raise RefusedError(
            ["output: the qualification record is written by agy_hook_probe.py only"]
        )
    if destination.exists():
        raise RefusedError([f"output exists, not overwritten: {relative}"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    if temporary.exists():
        raise RefusedError([f"stale partial output: {temporary.name}"])
    try:
        temporary.write_text(text, encoding="utf8", newline="\n")
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return Path(destination)


def resolved_config(backend: Any, root: Path, given: Path) -> Path:
    """The profile path, resolved BEFORE the containment check (an absolute path with `..` segments is judged by
    where it lands, review F4); a link anywhere on the given path refuses, as for every other project path."""
    resolved = (root / given).resolve()
    try:
        relative = resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError("config must be an absolute project-local path") from exc
    backend.module("worktree_acl").no_links(root / given)
    return Path(backend.contained(root, relative.as_posix()))


def run(args: argparse.Namespace, root: Path) -> Path:
    backend = load_backend()
    probe = backend.module("agy_hook_probe")
    unc = backend.module("native_authority").is_unc
    if any(unc(str(p)) for p in (args.config, args.map, args.out)):
        raise RefusedError(["UNC input refused before resolution"])
    config_path = resolved_config(backend, root, args.config)
    cfg = backend.load_config(config_path, root=root)
    rt = cfg["runtime"]
    mapping = backend.read_json(
        backend.contained(root, backend.relative(args.map.as_posix(), "map path")),
        rt["max_output_bytes"],
        rt["hooks"]["max_depth"],
    )
    roles = probe.requested_roles(args.roles)
    bound = probe.expected_bindings(backend, cfg, config_path, root)
    manifest = assemble(backend, probe, cfg, root, bound, mapping, roles)
    import json

    return write_new(
        backend,
        root,
        args.out.as_posix(),
        json.dumps(manifest, indent=2),
        backend.contained(root, rt["qualification_file"]),
    )


def main(argv: list[str] | None = None, root: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="local agy profile")
    parser.add_argument(
        "--map", type=Path, required=True, help="project-relative JSON {cell: report}"
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="project-relative new manifest path"
    )
    parser.add_argument(
        "--roles", nargs="+", required=True, help="agy roles to qualify (decision 763)"
    )
    args = parser.parse_args(argv)
    base = HERE.parents[1] if root is None else root
    if root is None and (base / ".git").is_file():
        parser.error("PM evidence assembly runs from the canonical checkout only")
    try:
        path = run(args, base)
    except ValueError as exc:
        problems = exc.problems if isinstance(exc, RefusedError) else [str(exc)]
        print("evidence REFUSED, nothing written:", file=sys.stderr)
        for line in problems:
            print(f"  {line}", file=sys.stderr)
        return 2
    print(f"evidence manifest written: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
