"""Load and validate tools/agent-workflow/guard_config.json, the configuration of the guard hooks.

Every field is required and unknown keys are refused: a value missing from the file is an error, never a source
default. Standard library only (the hooks run with `python -B -I`).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

# Hooks run with `python -I` (the hook directory is not on sys.path). Bound unconditionally (no try/finally) so the
# ratchet's binding scan proves the `agent_names` owner of SCHEMA; a failed import ends the hook anyway.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_names

sys.path.pop(0)

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PATH = ROOT / "tools" / "agent-workflow" / "guard_config.json"
SCHEMA_VERSION = 1  # protocol-bound: the layout this module reads
MODES = ("block", "warn", "off")
WARN_MODES = ("warn", "off")
# Hook names Claude Code passes in `tool_name` (protocol-bound).
TOOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class ConfigError(ValueError):
    """The guard configuration is missing or invalid; the message names the file and the field."""


Check = Callable[[Any, str], Any]


def is_unc(value: str) -> bool:
    """Safety invariant: either separator in both leading positions is UNC."""
    text = unicodedata.normalize("NFKC", value)
    return len(text) >= 2 and all(char in "/\\" for char in text[:2])


# Well-known broad identities may never be trusted as installation writers.
BROAD_SIDS = frozenset(
    {"S-1-1-0", "S-1-5-11", "S-1-5-32-545", "S-1-5-4", "S-1-5-7", "S-1-15-2-1", "S-1-15-2-2"}
)
# Win32 protocol identity; this service is already a builtin writer, never an extra.
TRUSTED_INSTALLER_SID = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"


def _sid(value: Any, where: str) -> str:
    """One canonical Win32 SID grammar for policy and effective descriptor identities."""
    if not isinstance(value, str) or not re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+){1,15}", value):
        raise ConfigError(f"{where}: exact SID required")
    numbers = value.split("-")[2:]
    if (
        any(str(int(v)) != v for v in numbers)
        or int(numbers[0]) >= 2**48
        or any(int(v) >= 2**32 for v in numbers[1:])
    ):
        raise ConfigError(f"{where}: noncanonical/out-of-range SID")
    return value


def _extra_principal(value: Any, where: str) -> str:
    error = (
        f"{where}: trusted extra {value!r} refused; allowed SID shapes: "
        "domain/machine S-1-5-21-a-b-c-RID, service S-1-5-80-..., capability S-1-15-3-...; "
        "builtin writers are not configurable extras"
    )
    try:
        sid = _sid(value, where)
    except ValueError:
        raise ConfigError(error) from None
    # Safety-bound positive shapes; the canonical parser above enforces wire ranges.
    if (
        not re.fullmatch(
            r"(?:S-1-5-21(?:-[0-9]+){4}|S-1-5-80(?:-[0-9]+)+|S-1-15-3(?:-[0-9]+)+)", sid
        )
        or sid in BROAD_SIDS
        or sid == TRUSTED_INSTALLER_SID
    ):
        raise ConfigError(error)
    return sid


def _worker_principal(value: Any, where: str) -> str | int:
    if type(value) is int and value >= 0:
        return value
    return _sid(value, where)


def native_principals(value: Any) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or not {"trusted_extra_principals", "worker_principals"} <= value.keys()
    ):
        raise ConfigError(
            "native authority requires trusted_extra_principals and worker_principals"
        )
    extra = _list(_extra_principal, allow_empty=True)(
        value["trusted_extra_principals"], "trusted_extra_principals"
    )
    workers = _list(_worker_principal, allow_empty=True)(
        value["worker_principals"], "worker_principals"
    )
    overlap = set(extra) & set(workers)
    if overlap:
        raise ConfigError(f"worker principal cannot be a trusted extra writer: {sorted(overlap)}")
    return {"trusted_extra_principals": extra, "worker_principals": workers}


def _mode(choices: tuple[str, ...]) -> Check:
    def check(value: Any, where: str) -> str:
        if value not in choices:
            raise ConfigError(f"{where} must be one of {', '.join(choices)}, got {value!r}")
        return str(value)

    return check


def _positive_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{where} must be a positive integer, got {value!r}")
    return value


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} must be a non-empty string, got {value!r}")
    return value


def _regex(value: Any, where: str) -> str:
    _text(value, where)
    try:
        re.compile(value)
    except re.error as exc:
        raise ConfigError(f"{where} is not a valid regular expression: {exc}") from None
    return str(value)


def _group_regex(value: Any, where: str) -> str:
    """A regular expression with exactly one capture group (the id the hook extracts)."""
    _regex(value, where)
    if re.compile(value).groups != 1:
        raise ConfigError(f"{where} must have exactly one capture group")
    return str(value)


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false, got {value!r}")
    return value


def _relative_dir(value: Any, where: str) -> str:
    """A project-relative directory: forward slashes, no `..`, no absolute or drive form."""
    _text(value, where)
    parts = value.split("/")
    if (
        is_unc(value)
        or "\\" in value
        or value.startswith("/")
        or re.match(r"^[A-Za-z]:", value)
        or any(p in ("", ".", "..") for p in parts)
    ):
        raise ConfigError(
            f"{where} must be a relative directory with forward slashes, no `.`/`..`: {value!r}"
        )
    return str(value)


def _list(item: Check, *, unique: bool = True, allow_empty: bool = False) -> Check:
    def check(value: Any, where: str) -> list[Any]:
        if not isinstance(value, list) or (not value and not allow_empty):
            raise ConfigError(f"{where} must be a non-empty list, got {value!r}")
        out = [item(v, f"{where}[{i}]") for i, v in enumerate(value)]
        if unique and len(set(map(str, out))) != len(out):
            raise ConfigError(f"{where} has duplicate entries")
        return out

    return check


def _command(value: Any, where: str) -> list[str]:
    out: list[str] = _list(_text, unique=False)(value, where)
    return out


ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _env_name(value: Any, where: str) -> str:
    if not isinstance(value, str) or not ENV_NAME.match(value):
        raise ConfigError(f"{where} must be an environment variable name, got {value!r}")
    return value


def _abs_path(pattern: str, form: str) -> Check:
    def check(value: Any, where: str) -> str:
        _text(value, where)
        if not re.match(pattern, value) or "\\" in value or "/../" in f"{value}/":
            raise ConfigError(
                f"{where} must be {form} with forward slashes and no `..`, got {value!r}"
            )
        return str(value)

    return check


def _windows_shell_path(value: Any, where: str) -> Any:
    if isinstance(value, dict):
        return _windows_installation_path(value, where)
    return _abs_path(r"^[A-Za-z]:/", "an absolute drive path")(value, where)


def _tool_map(value: Any, where: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be an object, got {value!r}")
    for k, v in value.items():
        if not TOOL_NAME.match(str(k)) or not isinstance(v, str) or not TOOL_NAME.match(v):
            raise ConfigError(f"{where} maps tool names to tool names, got {k!r}: {v!r}")
    return dict(value)


def _flag_map(value: Any, where: str) -> dict[str, list[str]]:
    if not isinstance(value, dict) or not value:
        raise ConfigError(f"{where} must be a non-empty object, got {value!r}")
    out: dict[str, list[str]] = {}
    for k, v in value.items():
        flags = _list(_text)(v, f"{where}.{k}")
        if any(not f.startswith("-") for f in flags):
            raise ConfigError(f"{where}.{k} entries must be options starting with '-'")
        out[_text(k, f"{where} key")] = flags
    return out


def _section(spec: dict[str, Check]) -> Check:
    def check(value: Any, where: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ConfigError(f"{where} must be an object, got {value!r}")
        unknown = sorted(set(value) - set(spec))
        if unknown:
            raise ConfigError(f"{where} has unknown keys: {', '.join(unknown)}")
        missing = sorted(set(spec) - set(value))
        if missing:
            raise ConfigError(f"{where} is missing required keys: {', '.join(missing)}")
        return {k: spec[k](value[k], f"{where}.{k}") for k in spec}

    return check


def _heading(value: Any, where: str) -> str:
    """A level-2 Markdown heading on one line: the progress section runs to the next `## ` heading."""
    _text(value, where)
    if not value.startswith("## ") or len(value.splitlines()) != 1 or not value[3:].strip():
        raise ConfigError(f"{where} must be one line starting with '## ', got {value!r}")
    return str(value)


def _version(value: Any, where: str) -> int:
    if value != SCHEMA_VERSION or isinstance(value, bool):
        raise ConfigError(f"{where} must be {SCHEMA_VERSION}, got {value!r}")
    return SCHEMA_VERSION


def _native_path(value: Any, where: str) -> str:
    text = _text(value, where)
    path = PureWindowsPath(text) if re.match(r"^[A-Za-z]:", text) else PurePosixPath(text)
    if (
        not path.is_absolute()
        or is_unc(text)
        or any(c in text for c in "\x00\r\n<>|&;%$~*?[]")
        or unicodedata.normalize("NFKC", text) != text
        or any(p in {".", ".."} or p.rstrip(" .") != p for p in re.split(r"[\\/]", text) if p)
        or ":" in text[2:]
        or path.suffix.lower() in {".cmd", ".bat", ".ps1", ".py", ".sh"}
    ):
        raise ConfigError(f"{where} requires an absolute native executable")
    return text


def _windows_installation_path(value: Any, where: str) -> Any:
    if not isinstance(value, dict):
        path = _native_path(value, where)
        if not PureWindowsPath(path).drive:
            raise ConfigError(f"{where} requires a Windows drive or an installation-relative path")
        return path
    entry = _section(
        {"installation": _mode(("system_root", "program_files")), "path": _relative_dir}
    )(value, where)
    # Drive prefix for native path grammar validation only; runtime uses the OS installation root.
    _native_path("C:/" + entry["path"], where)
    return entry


def _native_state(value: Any, where: str) -> str:
    text = _relative_dir(value, where)
    parts = text.split("/")
    if (
        parts[:2] != ["tools", "agent-workflow"]
        or len(parts) < 3
        or any(
            unicodedata.normalize("NFKC", p) != p
            or p.rstrip(" .") != p
            or p.casefold()
            in {".secrets", ".git", ".agents", ".claude", ".codex", ".gemini", ".venv"}
            for p in parts
        )
    ):
        raise ConfigError(f"{where} requires a literal directory under root-owned tooling")
    return text


def _deny_name(value: Any, where: str) -> str:
    """One path component denied anywhere (`.secrets`): no separator, no wildcard, NFKC form."""
    text = _text(value, where)
    if (
        any(c in text for c in "/\\*?[:")
        or text in (".", "..")
        or unicodedata.normalize("NFKC", text) != text
        or text.rstrip(" .") != text
    ):
        raise ConfigError(f"{where} must be one literal path component, got {value!r}")
    return text


def _deny_path(value: Any, where: str) -> str:
    """An extra deny path: absolute, `~`-relative or project-relative; never a drive or filesystem root."""
    text = _text(value, where)
    parts = [p for p in re.split(r"[\\/]", text) if p]
    if is_unc(text) or any(p in (".", "..") for p in parts) or len(parts) < 1:
        raise ConfigError(f"{where} must name a concrete path without `.`/`..`, got {value!r}")
    if re.fullmatch(r"[A-Za-z]:[\\/]?", text) or text in ("/", "~", "~/"):
        raise ConfigError(f"{where} may not be a drive or filesystem root, got {value!r}")
    return text


def _content_key(value: Any, where: str) -> str:
    text = _text(value, where)
    if not re.fullmatch(r"(?:[A-Za-z][A-Za-z0-9_]*\.)?[A-Za-z_][A-Za-z0-9_]*", text):
        raise ConfigError(f"{where} must be `key` or `Tool.key`, got {value!r}")
    return text


SCHEMA = _section(
    {
        "schema_version": _version,
        "deny_guard": _section(
            {
                "mode": _mode(MODES),
                "deny_names": _list(_deny_name),
                "home_dirs": _list(_deny_name),
                "root_paths": _list(_relative_dir),
                "extra_deny_paths": _list(_deny_path, allow_empty=True),
                "checkout_container": _relative_dir,
                "content_keys": _list(_content_key),
                "automatic_variables": _list(_text),
                "pipe_filters": _list(_text),
                "stdin_interpreters": _list(_text, allow_empty=True),
                "max_tokens": _positive_int,
                "max_depth": _positive_int,
            }
        ),
        "max_command_chars": _positive_int,
        "git_timeout_seconds": _positive_int,
        "native_git": _section({"windows": _windows_installation_path, "posix": _native_path}),
        "native_state_dir": _native_state,
        "trusted_extra_principals": _list(_extra_principal, allow_empty=True),
        "worker_principals": _list(_worker_principal, allow_empty=True),
        "native_taskkill": _section(
            {"command": _windows_installation_path, "timeout_seconds": _positive_int}
        ),
        "tool_broken": _section(
            {
                "mode": _mode(MODES),
                "streak_length": _positive_int,
                "harness_error_patterns": _list(_regex),
                "ordinary_exit_pattern": _regex,
                "reset_dir": _relative_dir,
                "dependent_tools": _tool_map,
                "probe_shell": _section(
                    {
                        "windows": _section(
                            {"env": _env_name, "paths": _list(_windows_shell_path)}
                        ),
                        "posix": _section(
                            {"env": _env_name, "paths": _list(_abs_path(r"^/", "an absolute path"))}
                        ),
                    }
                ),
                "probe_args": _command,
                "probe_expect": _text,
                "probe_timeout_seconds": _positive_int,
                "max_path_chars": _positive_int,
            }
        ),
        "write_guard": _section({"mode": _mode(MODES), "allowed_dirs": _list(_relative_dir)}),
        "git_guard": _section(
            {
                "mode": _mode(MODES),
                "readonly_subcommands": _list(_text),
                "merge_subcommands": _list(_text),
                "allowed_config_keys": _list(_text),
                "worktrees_dir": _relative_dir,
            }
        ),
        "inline_interp": _section(
            {
                "mode": _mode(MODES),
                "max_inline_chars": _positive_int,
                "code_flags": _flag_map,
            }
        ),
        "pytest_slot": _section(
            {
                "mode": _mode(MODES),
                "launchers": _list(_text),
                "exempt_flags": _list(_text),
            }
        ),
        "read_router": _section({"mode": _mode(MODES)}),
        "push_guard": _section(
            {"mode": _mode(MODES), "marker_dir": _relative_dir, "lint_command": _text}
        ),
        "question_guard": _section(
            {
                "mode": _mode(MODES),
                "collection": _text,
                "verified_field": _text,
                "checked_against_field": _text,
                "decision_files": _list(_relative_dir),
                "decision_row_pattern": _group_regex,
                "rules_file": _relative_dir,
                "rule_row_pattern": _group_regex,
                "answered_dir": _relative_dir,
                "status_field": _text,
                "answered_status": _text,
                "reopens_field": _text,
                "user_evidence_file": _relative_dir,
                "min_option_chars": _positive_int,
            }
        ),
        "ps_error": _section({"mode": _mode(WARN_MODES), "patterns": _list(_regex)}),
        "eol": _section({"mode": _mode(WARN_MODES), "check_after_shell": _bool}),
        "worker_progress": _section(
            {
                "heading": _heading,
                "max_files": _positive_int,
                "max_excerpt_chars": _positive_int,
                "git_status_lines": _positive_int,
                "transcript_tail_bytes": _positive_int,
            }
        ),
        "worker_runtime": _section(
            {
                "project_busy_cap": _positive_int,
                "hook_timeout_seconds": _positive_int,
                "claude_projects": _text,
                "nested_agent_programs": _list(_text),
                "match_scope": _mode((agent_names.LAUNCH, agent_names.MENTIONS)),
                "nested_agent_exemptions": _list(_text, allow_empty=True),
                "nested_agent_max_operators": _positive_int,
            }
        ),
    }
)


def resolve_path(text: str | None) -> Path:
    """The config path from `--config` (relative to the project root), contained in the root."""
    if not text:
        return DEFAULT_PATH
    if is_unc(text):
        raise ConfigError("UNC config refused before resolution")
    path = Path(text)
    path = (path if path.is_absolute() else ROOT / path).resolve()
    try:
        path.relative_to(ROOT.resolve())
    except ValueError:
        raise ConfigError(f"--config {text!r} is outside the project root {ROOT}") from None
    return path


def validate(data: Any, where: str = "guard_config") -> dict[str, Any]:
    cfg: dict[str, Any] = SCHEMA(data, where)
    native_principals(cfg)
    try:
        cfg["worker_runtime"].update(agent_names.policy(cfg["worker_runtime"]))
    except ValueError as exc:
        raise ConfigError(f"{where}.worker_runtime: {exc}") from exc
    return cfg


def parse_json(raw: str) -> Any:
    """Read a structured record without allowing later keys to replace earlier ones."""

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate field {key!r}")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=unique)


def load(path: Path | None = None) -> dict[str, Any]:
    path = path or DEFAULT_PATH
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from None
    try:
        data = parse_json(raw)
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from None
    return validate(data, path.name)
