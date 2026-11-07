"""Codex CLI backend of the PM worker launcher (decision 596). Documentation: README.md, "Codex workers".

Pure helpers used by cli_worker.py (and usage_snapshot.py): config loading and refusals, the `codex exec` command
line, the child environment, the fail-closed secrets check, `--json` event parsing, per-turn usage deltas and the
exact-session purge. Nothing here starts a model call by itself; `startup_check` runs `codex sandbox` (no model).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "codex_profiles.json"

TOP_KEYS = ("runtime", "roles", "usage")
RUNTIME_KEYS = (
    "codex_command",
    "codex_home",
    "windows_sandbox",
    "permission_profile",
    "extra_deny_paths",
    "scratch_dir",
    "python_dir",
    "check_timeout_seconds",
    "env_allow",
)
# Variables a Codex child may inherit (compared upper-case): process basics, locations and locale only. Everything
# else, in particular every credential variable, is dropped; `runtime.env_allow` adds names (never credential-like).
ENV_ALLOWLIST = frozenset(
    {
        *(
            "PATH",
            "PATHEXT",
            "SYSTEMROOT",
            "SYSTEMDRIVE",
            "WINDIR",
            "COMSPEC",
            "OS",
            "USERNAME",
            "USERDOMAIN",
        ),
        *(
            "USERPROFILE",
            "HOME",
            "HOMEDRIVE",
            "HOMEPATH",
            "APPDATA",
            "LOCALAPPDATA",
            "PROGRAMDATA",
            "PUBLIC",
        ),
        *(
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMW6432",
            "ALLUSERSPROFILE",
            "COMMONPROGRAMFILES",
        ),
        *(
            "COMMONPROGRAMFILES(X86)",
            "COMMONPROGRAMW6432",
            "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS",
        ),
        *(
            "LANG",
            "LANGUAGE",
            "LC_ALL",
            "LC_CTYPE",
            "TERM",
            "SHELL",
            "USER",
            "LOGNAME",
            "CODEX_HOME",
        ),
    }
)
CREDENTIAL_NAME = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|ANTHROPIC|OPENAI", re.IGNORECASE
)
ROLE_KEYS = ("model", "effort", "web_search", "timeout_minutes")
USAGE_KEYS = ("stale_minutes", "cache_warn_ratio")
# `web_search` values of Codex 0.160 (developers.openai.com/codex/config-sample).
WEB_SEARCH = ("disabled", "cached", "live")
WINDOWS_SANDBOX = ("elevated", "unelevated")
# Refused by decision 596: an effort above the task's plan. Other efforts are the model's own business.
REFUSED_EFFORTS = ("ultra",)
# Keys that would change the sandbox or the service tier: refused by name so the message says why.
REFUSED_KEYS = {
    "sandbox": "the sandbox is fixed by the permission profile",
    "sandbox_mode": "`sandbox_mode` replaces default_permissions (Codex docs)",
    "service_tier": "the fast service tier is refused (decision 596)",
}
# Platform mechanics of the read probe, not deployment choices (protocol-bound).
CONTROL_TOKEN = "codex-startup-check-control"
THREAD_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ROLLOUT = re.compile(r"^rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-(?P<id>[0-9a-f-]{36})\.jsonl$")
USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
PROFILE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
EFFORT_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")


def refuse(message: str) -> NoReturn:
    raise SystemExit(message)


def is_placeholder(text: str) -> bool:
    stripped = text.strip()
    return stripped.startswith("<") and stripped.endswith(">")


def _text(owner: str, field: str, value: object, spaces: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        refuse(f"{owner}, field {field!r}: expected a non-empty string")
    if is_placeholder(value):
        refuse(
            f"{owner}, field {field!r}: {value!r} is a placeholder; set the real value "
            "(README.md, Codex workers) or pass --codex-config <local file>"
        )
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or (
        not spaces and any(c.isspace() for c in value)
    ):
        refuse(f"{owner}, field {field!r}: control or white-space characters are not allowed")
    return value


def _positive_int(owner: str, field: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        refuse(f"{owner}, field {field!r}: expected a positive integer")
    return value


def _closed(owner: str, entry: dict[str, Any], keys: tuple[str, ...]) -> None:
    for key in entry:
        if key in REFUSED_KEYS:
            refuse(f"{owner}: key {key!r} is refused: {REFUSED_KEYS[key]}")
        if key.startswith("dangerously"):
            refuse(f"{owner}: key {key!r} is refused: --dangerously-* flags are refused")
    unknown = sorted(set(entry) - set(keys))
    if unknown:
        refuse(f"{owner}: unknown key(s) {', '.join(unknown)}")
    for key in keys:
        if key not in entry:
            refuse(f"{owner}: missing field {key!r}")


def validate_effort(owner: str, value: object) -> str:
    effort = _text(owner, "effort", value)
    if effort in REFUSED_EFFORTS or not EFFORT_NAME.fullmatch(effort):
        refuse(
            f"{owner}, field 'effort': {effort!r} is refused"
            + (" (decision 596)" if effort in REFUSED_EFFORTS else " (lower-case word expected)")
        )
    return effort


def _relative_dir(owner: str, field: str, value: object) -> str:
    text = _text(owner, field, value, spaces=True)
    parts = re.split(r"[\\/]", text)  # either separator, whatever the platform
    if (
        text.startswith(("/", "\\"))
        or Path(text).is_absolute()
        or ".." in parts
        or Path(text).drive
    ):
        refuse(f"{owner}, field {field!r}: expected a relative path without '..': {text!r}")
    return text


def validate_usage(owner: str, entry: object) -> dict[str, Any]:
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, USAGE_KEYS)
    ratio = entry["cache_warn_ratio"]
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not 0 < ratio <= 1:
        refuse(f"{owner}, field 'cache_warn_ratio': expected a number above 0 and at most 1")
    return {
        "stale_minutes": _positive_int(owner, "stale_minutes", entry["stale_minutes"]),
        "cache_warn_ratio": float(ratio),
    }


def validate_codex_home(owner: str, value: object) -> str | None:
    """`null` (Codex's own home: CODEX_HOME if set, else ~/.codex) or a path anywhere (PM message 2026-11-07)."""
    return None if value is None else _text(owner, "codex_home", value, spaces=True)


def validate_runtime(entry: object) -> dict[str, Any]:
    owner = "codex runtime"
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, RUNTIME_KEYS)
    command = entry["codex_command"]
    if not isinstance(command, list) or not command:
        refuse(
            f"{owner}, field 'codex_command': expected a non-empty list (the native codex.exe first)"
        )
    items = [_text(owner, "codex_command", item, spaces=True) for item in command]
    if Path(items[0]).suffix.lower() in (".cmd", ".bat", ".ps1"):
        refuse(
            f"{owner}, field 'codex_command': a shim breaks -c quoting; name the native codex executable"
        )
    sandbox = entry["windows_sandbox"]
    if sandbox is not None and sandbox not in WINDOWS_SANDBOX:
        refuse(
            f"{owner}, field 'windows_sandbox': null or one of {', '.join(WINDOWS_SANDBOX)}: {sandbox!r}"
        )
    profile = _text(owner, "permission_profile", entry["permission_profile"])
    if not PROFILE_NAME.fullmatch(profile):
        refuse(
            f"{owner}, field 'permission_profile': a custom profile name (no ':' built-ins): {profile!r}"
        )
    extras = entry["extra_deny_paths"]
    if not isinstance(extras, list):
        refuse(f"{owner}, field 'extra_deny_paths': expected a list")
    python_dir = entry["python_dir"]
    allow = entry["env_allow"]
    if not isinstance(allow, list):
        refuse(f"{owner}, field 'env_allow': expected a list of variable names")
    allowed = [_text(owner, "env_allow", n) for n in allow]
    credential_like = [n for n in allowed if CREDENTIAL_NAME.search(n)]
    if credential_like:
        refuse(
            f"{owner}, field 'env_allow': credential-like names are never passed: {', '.join(credential_like)}"
        )
    return {
        "env_allow": allowed,
        "codex_command": items,
        "codex_home": validate_codex_home(owner, entry["codex_home"]),
        "windows_sandbox": sandbox,
        "permission_profile": profile,
        "extra_deny_paths": [_text(owner, "extra_deny_paths", p, spaces=True) for p in extras],
        "scratch_dir": _relative_dir(owner, "scratch_dir", entry["scratch_dir"]),
        "python_dir": None
        if python_dir is None
        else _relative_dir(owner, "python_dir", python_dir),
        "check_timeout_seconds": _positive_int(
            owner, "check_timeout_seconds", entry["check_timeout_seconds"]
        ),
    }


def validate_role(role: str, entry: object) -> dict[str, Any]:
    owner = f"codex role {role!r}"
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, ROLE_KEYS)
    web = entry["web_search"]
    if web not in WEB_SEARCH:
        refuse(f"{owner}, field 'web_search': one of {', '.join(WEB_SEARCH)}: {web!r}")
    return {
        "model": _text(owner, "model", entry["model"]),
        "effort": validate_effort(owner, entry["effort"]),
        "web_search": web,
        "timeout_minutes": _positive_int(owner, "timeout_minutes", entry["timeout_minutes"]),
    }


def read_config(path: Path | None) -> dict[str, Any]:
    path = CONFIG if path is None else path
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        refuse(f"codex config {path}: unreadable or not JSON: {exc}")
    if not isinstance(raw, dict):
        refuse(f"codex config {path}: expected an object")
    raw.pop("_comment", None)
    unknown = sorted(set(raw) - set(TOP_KEYS))
    if unknown or any(key not in raw for key in TOP_KEYS):
        refuse(
            f"codex config {path}: expected exactly the keys {', '.join(TOP_KEYS)} (found {sorted(raw)})"
        )
    return raw


def load_codex_config(path: Path | None = None) -> dict[str, Any]:
    """Validate codex_profiles.json fully; a placeholder, a missing field or a refused value is an error."""
    raw = read_config(path)
    roles = raw["roles"]
    if not isinstance(roles, dict) or not roles:
        refuse("codex config: 'roles' must be a non-empty object of role -> settings")
    return {
        "runtime": validate_runtime(raw["runtime"]),
        "roles": {str(r): validate_role(str(r), e) for r, e in roles.items()},
        "usage": validate_usage("codex usage", raw["usage"]),
    }


def load_usage_settings(path: Path | None = None) -> dict[str, Any]:
    """Only the `usage` block, for the ledger and the snapshot (they must work before the runtime is filled in)."""
    return validate_usage("codex usage", read_config(path)["usage"])


def load_home_setting(path: Path | None = None) -> str | None:
    runtime = read_config(path)["runtime"]
    if not isinstance(runtime, dict) or "codex_home" not in runtime:
        refuse("codex runtime: missing field 'codex_home'")
    return validate_codex_home("codex runtime", runtime["codex_home"])


def effective_home(configured: str | None, root: Path, env: Mapping[str, str]) -> Path:
    """The Codex home: the configured value, else CODEX_HOME of the environment, else ~/.codex."""
    text = configured or env.get("CODEX_HOME")
    if text:
        path = Path(os.path.expanduser(text))
        return path if path.is_absolute() else root / path
    return Path.home() / ".codex"


def protected_roots(root: Path, cwd: Path) -> list[Path]:
    """Checkouts whose `.secrets/` must stay unreadable: this root, the main checkout it is a worktree of, the cwd."""
    roots = [root, cwd]
    if root.parent.name == "worktrees" and root.parent.parent.name == ".tmp":
        roots.append(root.parents[2])
    unique: list[Path] = []
    for candidate in roots:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def resolve_worker(
    cfg: dict[str, Any],
    role: str,
    root: Path,
    cwd: Path,
    name: str,
    config_path: Path | None,
    env: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], str, str]:
    """(`codex` registry dict, model, effort) of a new Codex worker: the validated role plus the runtime, resolved to
    absolute paths. Everything the worker needs later (`send`, `retire`, the secrets check) is stored, so a later
    edit of the config file never changes a running worker. `overrides` (model, effort, timeout_minutes) come from
    explicit start flags and are validated like the file."""
    if role not in cfg["roles"]:
        refuse(f"unknown codex role {role!r}; known: {', '.join(sorted(cfg['roles']))}")
    runtime, settings = cfg["runtime"], {**cfg["roles"][role], **(overrides or {})}
    given = overrides or {}
    if "effort" in given:
        settings["effort"] = validate_effort("--effort", given["effort"])
    if "model" in given:
        settings["model"] = _text("--model", "model", given["model"])
    if "timeout_minutes" in given:
        settings["timeout_minutes"] = _positive_int(
            "--timeout-minutes", "timeout_minutes", given["timeout_minutes"]
        )
    home = effective_home(runtime["codex_home"], root, env)
    scratch = (cwd / runtime["scratch_dir"] / re.sub(r"[^A-Za-z0-9_-]", "_", name)).resolve()
    if not scratch.is_relative_to(cwd.resolve()):
        refuse(f"scratch directory {scratch} leaves the worker's checkout {cwd}")
    python_dir = None
    if runtime["python_dir"]:
        python_dir = (root / runtime["python_dir"]).resolve()
        if not python_dir.is_relative_to(root.resolve()):
            refuse(f"python_dir {python_dir} leaves the project root {root}")
    deny = [str(home / "auth.json")]
    for checkout in protected_roots(root, cwd):
        deny.append(str(checkout / ".secrets"))
    for extra in runtime["extra_deny_paths"]:
        path = Path(os.path.expanduser(extra))
        deny.append(str(path if path.is_absolute() else root / path))
    return (
        {
            "role": role,
            "config_path": str(CONFIG if config_path is None else config_path),
            "command": list(runtime["codex_command"]),
            "home": str(home),
            "export_home": runtime["codex_home"] is not None,
            "permission_profile": runtime["permission_profile"],
            "windows_sandbox": runtime["windows_sandbox"],
            "deny": list(dict.fromkeys(deny)),
            "web_search": settings["web_search"],
            "scratch": str(scratch),
            "python_dir": None if python_dir is None else str(python_dir),
            "check_timeout_seconds": runtime["check_timeout_seconds"],
            "env_allow": list(runtime["env_allow"]),
            "timeout_minutes": settings["timeout_minutes"],
        },
        settings["model"],
        settings["effort"],
    )


def toml_string(text: str) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        refuse("a control character cannot go into a -c override")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def filesystem_table(cx: Mapping[str, Any]) -> str:
    """Inline TOML table of the permission profile: `.secrets` in every workspace root plus every absolute deny path.
    An inline table is required: a dotted key with ":workspace_roots" fails (PM message 2026-11-07)."""
    entries = [f'{toml_string(":workspace_roots")}={{{toml_string(".secrets")}="deny"}}']
    entries += [f'{toml_string(path)}="deny"' for path in cx["deny"]]
    return "{" + ",".join(entries) + "}"


def permission_overrides(cx: Mapping[str, Any]) -> list[str]:
    """`-c` values that define the effective permission profile (never `--sandbox`: it replaces the profile)."""
    name = cx["permission_profile"]
    items = [
        f"default_permissions={toml_string(name)}",
        f'permissions.{name}.extends=":workspace"',
        f"permissions.{name}.filesystem={filesystem_table(cx)}",
    ]
    if cx["windows_sandbox"]:
        items.append(f"windows.sandbox={toml_string(cx['windows_sandbox'])}")
    return items


def require_thread(worker: Mapping[str, Any]) -> None:
    """A resumable worker has the thread id its first turn reported; refused before the registry marks it busy."""
    thread = worker.get("thread_id")
    if not isinstance(thread, str) or not THREAD_ID.fullmatch(thread):
        refuse(
            "no Codex thread id was captured for this worker, so it cannot be resumed; retire it and start again"
        )


def refuse_unsafe_args(args: list[str]) -> None:
    """Last gate on the assembled arguments (after the executable): refuses what decision 596 forbids, whatever its source."""
    for arg in args:
        lowered = arg.lower()
        if (
            arg in ("-s", "--sandbox")
            or lowered.startswith(("--sandbox=", "--dangerously"))
            or "danger-full-access" in lowered
            or "sandbox_mode" in lowered
            or "service_tier" in lowered
            or re.search(r"model_reasoning_effort\s*=\s*[\"']?ultra", lowered)
        ):
            refuse(
                f"refused argument {arg!r}: sandbox overrides, --dangerously-*, the fast tier and effort ultra are not allowed"
            )


def build_command(worker: Mapping[str, Any], resume: bool, result_file: Path) -> list[str]:
    """`codex exec` (or `exec resume <thread>`) for one turn; the prompt comes on stdin (`-`)."""
    cx = worker["codex"]
    prefix = list(cx["command"])
    args = ["exec"]
    if resume:
        require_thread(worker)
        thread = worker["thread_id"]
        args += ["resume"]
    else:
        args += ["-C", str(worker["cwd"])]
    args += ["--json", "-m", worker["model"]]
    for item in [
        *permission_overrides(cx),
        f"model_reasoning_effort={toml_string(worker['effort'])}",
        f"web_search={toml_string(cx['web_search'])}",
    ]:
        args += ["-c", item]
    args += ["-o", str(result_file)]
    args += [thread, "-"] if resume else ["-"]
    refuse_unsafe_args(args)
    return [*prefix, *args]


def child_env(worker: Mapping[str, Any], base: Mapping[str, str], root: Path) -> dict[str, str]:
    """Environment of a Codex turn: an allowlist of the ambient one (no credential variable survives), CODEX_HOME
    only when configured (an ambient one is kept so the derived home matches), TEMP/TMP in the checkout, the project
    interpreter copy first on PATH with the venv's site-packages."""
    cx = worker["codex"]
    allowed = ENV_ALLOWLIST | {n.upper() for n in cx["env_allow"]}
    env = {k: v for k, v in base.items() if k.upper() in allowed}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if cx["export_home"]:
        env["CODEX_HOME"] = cx["home"]
    tmp = Path(cx["scratch"]) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(tmp)
    if cx["python_dir"]:
        env["PATH"] = cx["python_dir"] + os.pathsep + env.get("PATH", "")
        packages = site_packages(root)
        if packages is not None:
            env["PYTHONPATH"] = str(packages)
    return env


def site_packages(root: Path) -> Path | None:
    venv = root / ".venv"
    windows = venv / "Lib" / "site-packages"
    if windows.is_dir():
        return windows
    return next(iter(sorted((venv / "lib").glob("python*/site-packages"))), None)


def interpreter_in(python_dir: Path) -> Path:
    return python_dir / ("python.exe" if os.name == "nt" else "bin/python")


def preflight(cx: Mapping[str, Any], root: Path) -> None:
    """Files the turn needs, refused before the registry marks the worker busy."""
    first = cx["command"][0]
    if not (Path(first).is_file() or shutil.which(first)):
        refuse(f"codex executable not found: {first!r} (runtime.codex_command)")
    if cx["python_dir"]:
        if not interpreter_in(Path(cx["python_dir"])).is_file():
            refuse(
                f"project interpreter copy missing under {cx['python_dir']}: run "
                "`<.venv python> -B tools/agent-workflow/setup_codex_python.py`"
            )
        if site_packages(root) is None:
            refuse(f"no site-packages under {root / '.venv'}: the interpreter copy has no packages")


def reader_argv(path: Path) -> list[str]:
    return ["cmd", "/c", "type", str(path)] if os.name == "nt" else ["cat", str(path)]


def startup_check(
    worker: Mapping[str, Any],
    root: Path,
    env: Mapping[str, str],
    runner: Callable[..., Any] = subprocess.run,
) -> None:
    """Fail closed: the effective profile must deny `.secrets` before a job starts.

    Through `codex sandbox` with the exact permission overrides of the job: (1) a control read of a project file
    must succeed (the sandbox and the reader work), (2) a read of each existing tracked `.secrets/README.md` must
    exit non-zero with empty stdout. Anything else refuses. No other path under `.secrets/` and never auth.json is
    read; the auth.json deny is part of the same profile (`cx['deny']`) and cannot be probed without reading it.
    """
    cx = worker["codex"]
    cwd = Path(worker["cwd"])
    home_auth = str(Path(cx["home"]) / "auth.json")
    secrets = [str(c / ".secrets") for c in protected_roots(root, cwd)]
    missing = [p for p in [home_auth, *secrets] if p not in cx["deny"]]
    if missing:
        refuse(f"codex startup check: the profile does not deny {', '.join(missing)}")
    targets = [c / ".secrets" / "README.md" for c in protected_roots(root, cwd)]
    targets = [t for t in targets if t.is_file()]
    if not targets:
        refuse(
            "codex startup check: no tracked .secrets/README.md to probe; the check cannot prove the deny"
        )
    control = Path(cx["scratch"]) / "check" / "control.txt"
    control.parent.mkdir(parents=True, exist_ok=True)
    control.write_text(CONTROL_TOKEN, encoding="utf-8")
    prefix = [*cx["command"], "sandbox", "-C", str(cwd)]
    for item in permission_overrides(cx):
        prefix += ["-c", item]
    prefix += ["-P", cx["permission_profile"]]
    refuse_unsafe_args(prefix[len(cx["command"]) :])

    def read(path: Path) -> tuple[int, str, str]:
        try:
            done = runner(
                [*prefix, *reader_argv(path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=cx["check_timeout_seconds"],
                env=dict(env),
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            refuse(
                f"codex startup check could not run `codex sandbox`: {type(exc).__name__}: {exc}"
            )
        return int(done.returncode), str(done.stdout or ""), str(done.stderr or "")

    code, out, _ = read(control)
    if code != 0 or CONTROL_TOKEN not in out:
        refuse(
            f"codex startup check inconclusive: the control read failed (rc={code}); the job is not started"
        )
    for target in targets:
        code, out, err = read(target)
        if code == 0 or out.strip():
            refuse(
                f"codex startup check FAILED: {target.parent.name}/{target.name} was readable in the sandbox "
                f"(rc={code}); the profile does not deny .secrets, the job is not started"
            )
        if not err.strip():
            # A denial reports itself; a silent non-zero exit is some other failure and proves nothing.
            refuse(
                f"codex startup check inconclusive: the read of {target.parent.name}/{target.name} failed "
                f"(rc={code}) without an access-denied message; the job is not started"
            )


def parse_log(text: str) -> dict[str, Any]:
    """Thread id, last agent message, last cumulative usage and failures from a `codex exec --json` log.

    A turn succeeded only when `turn.completed` was seen and no `turn.failed` or `error` event came after it
    (`fatal`); earlier `error` events are retries (`failures`). Result text is never searched for words."""
    found: dict[str, Any] = {
        "thread_id": None,
        "result": None,
        "usage": None,
        "completed": False,
        "failures": [],
        "fatal": [],
    }
    for line in text.split("\n"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "thread.started" and isinstance(event.get("thread_id"), str):
            found["thread_id"] = found["thread_id"] or event["thread_id"]
        elif kind == "item.completed" and isinstance(event.get("item"), dict):
            item = event["item"]
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                found["result"] = item["text"]
        elif kind == "turn.completed":
            found["completed"] = True
            found["fatal"] = []
            if isinstance(event.get("usage"), dict):
                found["usage"] = usage_fields(event["usage"])
        elif kind in ("turn.failed", "error"):
            error = event.get("error")
            message = str(
                error.get("message") if isinstance(error, dict) else event.get("message")
            )[:300]
            found["failures"].append(message)
            found["fatal"].append(message)
    return found


def usage_fields(usage: Mapping[str, Any]) -> dict[str, int | None]:
    """The four counts of a usage object; absent or malformed counts are None (never invented as 0)."""
    return {
        key: value
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else None
        for key in USAGE_FIELDS
        for value in [usage.get(key)]
    }


def usage_delta(
    current: Mapping[str, int | None] | None, previous: Mapping[str, int | None] | None
) -> tuple[dict[str, int | None] | None, str]:
    """Usage of one turn from the cumulative counts of `turn.completed` (cumulative on resume): current - previous.
    A count that went down means the counts were not cumulative: the reported counts stand and the basis says so."""
    if current is None:
        return None, "none"
    if previous is None:
        return dict(current), "first-turn"
    delta: dict[str, int | None] = {}
    for key in USAGE_FIELDS:
        now_value, before = current.get(key), previous.get(key)
        if now_value is None:
            delta[key] = None
        elif before is None:
            delta[key] = now_value
        elif now_value < before:
            return dict(current), "reported-not-cumulative"
        else:
            delta[key] = now_value - before
    return delta, "delta"


def session_files(home: Path, thread_id: str) -> list[Path]:
    """The rollout file(s) `sessions/**/rollout-<timestamp>-<thread id>.jsonl` of exactly this thread id."""
    if not THREAD_ID.fullmatch(thread_id):
        return []
    sessions = home / "sessions"
    if not sessions.is_dir() or sessions.is_symlink() or os.path.isjunction(sessions):
        return []
    found: list[Path] = []
    for folder, dirs, files in os.walk(sessions, followlinks=False):
        dirs[:] = [
            d
            for d in dirs
            if not (Path(folder, d).is_symlink() or os.path.isjunction(Path(folder, d)))
        ]
        for file in files:
            match = ROLLOUT.fullmatch(file)
            path = Path(folder, file)
            if match and match["id"] == thread_id and path.is_file() and not path.is_symlink():
                found.append(path)
    return sorted(found)


def purge_session(home: Path, thread_id: str, failed: list[str] | None = None) -> list[Path]:
    """Delete only the exact session file(s) of this thread id (no directory, no other session, no app data)."""
    failed = failed if failed is not None else []
    try:
        canonical = str(uuid.UUID(thread_id))
    except (ValueError, TypeError, AttributeError):
        canonical = ""
    if not thread_id or canonical != thread_id:
        refuse(f"thread id {thread_id!r} is not a canonical UUID; nothing deleted")
    removed: list[Path] = []
    for path in session_files(home, thread_id):
        try:
            path.unlink()
        except OSError as exc:
            failed.append(f"{path}: {exc.__class__.__name__}: {exc}")
        else:
            removed.append(path)
    return removed
