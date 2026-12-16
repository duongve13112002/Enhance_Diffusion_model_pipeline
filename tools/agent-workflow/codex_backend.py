"""Codex CLI backend of the PM worker launcher (decision 596). Documentation: README.md, "Codex workers".

Pure helpers used by cli_worker.py (and usage_snapshot.py): config loading and refusals, the `codex exec` command
line, the child environment, the fail-closed secrets check, `--json` event parsing, per-turn usage deltas and the
exact-session purge. Nothing here starts a model call by itself; `startup_check` runs `codex sandbox` (no model).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "codex_profiles.json"
# Only reader selection uses this seam; tests never mutate the shared sys module.
READER_PLATFORM = sys.platform
VENV_READ_GRANT_HELP = (
    "The base interpreter needs a read-only grant for CodexSandboxOffline and CodexSandboxOnline; "
    "the user must set this up, never an agent. See README.md, Codex workers."
)

TOP_KEYS = ("runtime", "roles", "usage")
RUNTIME_KEYS = (
    "codex_command",
    "install_dirs",
    "codex_home",
    "windows_sandbox",
    "permission_profile",
    "extra_deny_paths",
    "extra_write_paths",
    "scratch_dir",
    "venv_dir",
    "check_timeout_seconds",
    "owned_exit_settle_milliseconds",
    "env_allow",
    "disabled_features",
    "codex_version",
    "binary_change",
    "hook_probe_record",
    "nested_agent_programs",
    "match_scope",
    "nested_agent_exemptions",
    "hooks",
    "acl",
    "purge",
)
# `codex_home` value that leaves the home to Codex itself (its own default under the user profile); any other value is
# an explicit path. A relative path named exactly like this is written `./default` (protocol-bound spelling).
DEFAULT_HOME = "default"
# `codex_version` value that accepts whatever version is installed (its identity is recorded and verified per turn).
INSTALLED_VERSION = "installed"
VERSION_PREFIX = "codex-cli "
PROBE_COMMAND = "tools/agent-workflow/codex_hook_probe.py --config <config> --cwd <worktree> --role <role> --report <file>"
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
        ),
    }
)
CREDENTIAL_NAME = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|ANTHROPIC|OPENAI", re.IGNORECASE
)
# wait_idle_minutes (n7idle): the `interactive_worker.py wait` idle threshold, validated by wait_idle.py.
ROLE_KEYS = (
    "model",
    "effort",
    "web_search",
    "timeout_minutes",
    "wait_idle_minutes",
    "hook_allowed_tools",
)
USAGE_KEYS = (
    "stale_minutes",
    "session_file_limit",
    "cache_warn_ratio",
    "antigravity_command",
    "command_timeout_seconds",
)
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
# Pins that switch the fast service tier off on every call, so an ambient `service_tier` or `features.fast_mode`
# of ~/.codex/config.toml cannot apply (safety-bound, decision 596). `features.fast_mode=false` is verified offline
# (`codex features list -c features.fast_mode=false` shows it false); `service_tier="default"` is the documented
# name of Standard (config reference, `memories.consolidation_service_tier`) and awaits the PM's live check.
SERVICE_TIER_PIN = 'service_tier="default"'
FAST_MODE_PIN = "features.fast_mode=false"
# Platform mechanics of the read probe, not deployment choices (protocol-bound). The reader exits with a code that
# names the exception class, so the check never matches message text (it varies with locale and shell).
CONTROL_TOKEN = "codex-startup-check-control"
READER_DENIED, READER_MISSING, READER_OTHER = 77, 66, 74
READER_SOURCE = (
    "import sys\n"
    "try:\n"
    "    with open(sys.argv[1], 'rb') as handle:\n"
    "        data = handle.read(256)\n"
    "except PermissionError:\n"
    f"    sys.exit({READER_DENIED})\n"
    "except FileNotFoundError:\n"
    f"    sys.exit({READER_MISSING})\n"
    "except OSError:\n"
    f"    sys.exit({READER_OTHER})\n"
    "if sys.argv[2:] == ['echo']:\n"
    "    sys.stdout.write(data.decode('utf-8', 'replace'))\n"
)
# Markers of directories this launcher created (ownership proof before any deletion; tool-specific, never a
# generic file name).
SCRATCH_ROOT_MARKER = ".codex-scratch-root"
SCRATCH_WORKER_MARKER = ".codex-worker-scratch"
THREAD_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ROLLOUT = re.compile(r"^rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-(?P<id>[0-9a-f-]{36})\.jsonl$")
USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
PROFILE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
EFFORT_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")


def acl_module() -> Any:
    """Load only the host-owned shared ACL helper."""
    name = "worktree_acl"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "worktree_acl.py")
        if spec is None or spec.loader is None:
            raise ValueError("missing worktree ACL helper")
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[name] = loaded
        spec.loader.exec_module(loaded)
    return sys.modules[name]


def acl_check(worker: Mapping[str, Any]) -> None:
    cx = worker["codex"]
    acl_module().check(Path(cx["project_root"]), Path(worker["cwd"]), cx["acl"])


def refuse(message: str) -> NoReturn:
    raise SystemExit(message)


def _sibling(name: str) -> Any:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def purge_module() -> Any:
    return _sibling("codex_purge")


def hook_module() -> Any:
    return _sibling("codex_hooks")


def binary_module() -> Any:
    return _sibling("cli_binary")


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


def validate_command(owner: str, field: str, value: object, shim_ok: bool = False) -> list[str]:
    """One executable path and nothing else: arguments never come from configuration, so no value in it can carry a
    forbidden flag. A command line, a list, a `-`-leading word or (unless `shim_ok`) a shim (`.cmd`/`.bat`/`.ps1`,
    which breaks `-c` quoting) is refused."""
    if isinstance(value, list):
        refuse(
            f"{owner}, field {field!r}: expected one executable path (a string), not a command line or a list"
        )
    path = _text(owner, field, value, spaces=True)
    if path.startswith("-"):
        refuse(f"{owner}, field {field!r}: an executable path cannot start with '-'")
    if not shim_ok and Path(path).suffix.lower() in (".cmd", ".bat", ".ps1"):
        refuse(f"{owner}, field {field!r}: a shim breaks -c quoting; name the native executable")
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", path):
        # A bare command name (decision 647): `cli_binary` resolves it only inside `install_dirs` and the native
        # write-boundary identity is then taken on the resolved absolute executable (`binary_gate`).
        return [path]
    try:
        acl_module().native.absolute(path, allow_scripts=shim_ok)
    except ValueError as exc:
        refuse(f"{owner}, field {field!r}: {exc}")
    return [path]


def validate_usage(owner: str, entry: object) -> dict[str, Any]:
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, USAGE_KEYS)
    ratio = entry["cache_warn_ratio"]
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not 0 < ratio <= 1:
        refuse(f"{owner}, field 'cache_warn_ratio': expected a number above 0 and at most 1")
    agy = entry["antigravity_command"]
    return {
        "stale_minutes": _positive_int(owner, "stale_minutes", entry["stale_minutes"]),
        "session_file_limit": _positive_int(
            owner, "session_file_limit", entry["session_file_limit"]
        ),
        "cache_warn_ratio": float(ratio),
        "antigravity_command": None
        if agy is None
        else validate_command(owner, "antigravity_command", agy, shim_ok=True)[0],
        "command_timeout_seconds": _positive_int(
            owner, "command_timeout_seconds", entry["command_timeout_seconds"]
        ),
    }


def validate_codex_home(owner: str, value: object) -> str:
    """`"default"` (Codex's own home under the user profile; decisions 647, 650) or an explicit project-local state
    path (resolved by `effective_home`; credential provisioning is user-owned). `null` is refused: the choice is
    written down, and an ambient CODEX_HOME never decides it."""
    if value is None:
        refuse(f"{owner}, field 'codex_home': null is refused; write \"{DEFAULT_HOME}\" or a path")
    return _text(owner, "codex_home", value, spaces=True)


def validate_codex_version(owner: str, value: object) -> str:
    """`"installed"` (any version; its identity is recorded) or an exact x.y.z (a deliberate pin)."""
    version = _text(owner, "codex_version", value)
    if version != INSTALLED_VERSION and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is None:
        refuse(
            f"{owner}, field 'codex_version': \"{INSTALLED_VERSION}\" or an exact x.y.z: {value!r}"
        )
    return version


def validate_install_dirs(owner: str, value: object) -> list[str]:
    """Directories the Codex executable may live in (decision 647 fold 2.1): a bare command found anywhere else on the
    PATH, and an absolute command outside them, are refused."""
    module = binary_module()
    try:
        return list(module.validate_install_dirs(owner, value))
    except module.BinaryError as exc:
        refuse(str(exc))


def validate_binary_change(owner: str, value: object) -> str:
    choices = binary_module().BINARY_CHANGE
    if value not in choices:
        refuse(f"{owner}, field 'binary_change': one of {', '.join(choices)}: {value!r}")
    return str(value)


def validate_probe_record(owner: str, value: object) -> str:
    """A file name inside `runtime.hooks.policy_dir`, the host-owned directory the worker can never write."""
    name = _text(owner, "hook_probe_record", value)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.json", name) is None or ".." in name:
        refuse(
            f"{owner}, field 'hook_probe_record': a plain *.json file name (no directories): {name!r}"
        )
    return name


def validate_runtime(entry: object) -> dict[str, Any]:
    owner = "codex runtime"
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, RUNTIME_KEYS)
    acl_policy = acl_module().validate(entry["acl"])
    hooks = hook_module()
    try:
        disabled = hooks.names(
            entry["disabled_features"], hooks.DISABLED_FEATURES, "runtime.disabled_features", "apps"
        )
        hook_options = hooks.options(entry["hooks"])
        nested = hooks.nested_agent_policy(entry)
        purge = purge_module().validate(entry["purge"])
    except ValueError as exc:
        refuse(str(exc))
    version = validate_codex_version(owner, entry["codex_version"])
    binary_change = validate_binary_change(owner, entry["binary_change"])
    probe_record = validate_probe_record(owner, entry["hook_probe_record"])
    items = validate_command(owner, "codex_command", entry["codex_command"])
    install_dirs = validate_install_dirs(owner, entry["install_dirs"])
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
    writes = entry["extra_write_paths"]
    if not isinstance(writes, list):
        refuse(f"{owner}, field 'extra_write_paths': expected a list")
    venv_dir = _relative_dir(owner, "venv_dir", entry["venv_dir"])
    if any(
        ":" in part or (part != "." and part.rstrip(" .") != part)
        for part in re.split(r"[\\/]", venv_dir)
    ):
        refuse(f"{owner}, field 'venv_dir': expected an unambiguous project-relative path")
    allow = entry["env_allow"]
    if not isinstance(allow, list):
        refuse(f"{owner}, field 'env_allow': expected a list of variable names")
    allowed = [_text(owner, "env_allow", n) for n in allow]
    credential_like = [n for n in allowed if CREDENTIAL_NAME.search(n)]
    if credential_like:
        refuse(
            f"{owner}, field 'env_allow': credential-like names are never passed: {', '.join(credential_like)}"
        )
    if any(n.upper() == "CODEX_HOME" for n in allowed):
        refuse(f"{owner}, field 'env_allow': CODEX_HOME is set only through runtime.codex_home")
    return {
        **nested,
        "env_allow": allowed,
        "acl": acl_policy,
        "purge": purge,
        "disabled_features": disabled,
        "codex_version": version,
        "binary_change": binary_change,
        "hook_probe_record": probe_record,
        "hooks": hook_options,
        "codex_command": items,
        "install_dirs": install_dirs,
        "codex_home": validate_codex_home(owner, entry["codex_home"]),
        "windows_sandbox": sandbox,
        "permission_profile": profile,
        "extra_deny_paths": [_text(owner, "extra_deny_paths", p, spaces=True) for p in extras],
        "extra_write_paths": [_write_relative(owner, p) for p in writes],
        "scratch_dir": _relative_dir(owner, "scratch_dir", entry["scratch_dir"]),
        "venv_dir": venv_dir,
        "check_timeout_seconds": _positive_int(
            owner, "check_timeout_seconds", entry["check_timeout_seconds"]
        ),
        "owned_exit_settle_milliseconds": _positive_int(
            owner, "owned_exit_settle_milliseconds", entry["owned_exit_settle_milliseconds"]
        ),
    }


def validate_model(owner: str, value: object) -> str:
    """A model id is one word that cannot be read as a flag (it follows `-m`)."""
    model = _text(owner, "model", value)
    if model.startswith("-"):
        refuse(f"{owner}, field 'model': {model!r} cannot start with '-'")
    return model


def validate_role(role: str, entry: object) -> dict[str, Any]:
    owner = f"codex role {role!r}"
    if not isinstance(entry, dict):
        refuse(f"{owner}: expected an object")
    _closed(owner, entry, ROLE_KEYS)
    hooks = hook_module()
    try:
        allowed_tools = hooks.names(entry["hook_allowed_tools"], hooks.TOOLS, "hook_allowed_tools")
        if hooks.IMAGE_TOOL in allowed_tools and role != "codex-image":
            raise ValueError("image tool requires the codex-image role")
    except ValueError as exc:
        refuse(str(exc))
    web = entry["web_search"]
    if web not in WEB_SEARCH:
        refuse(f"{owner}, field 'web_search': one of {', '.join(WEB_SEARCH)}: {web!r}")
    if hooks.WEB_TOOL in allowed_tools and web == "disabled":
        refuse(f"{owner}: the web tool needs web_search other than disabled")
    return {
        "model": validate_model(owner, entry["model"]),
        "hook_allowed_tools": allowed_tools,
        "effort": validate_effort(owner, entry["effort"]),
        "web_search": web,
        "timeout_minutes": _positive_int(owner, "timeout_minutes", entry["timeout_minutes"]),
        "wait_idle_minutes": wait_idle_minutes(owner, entry["wait_idle_minutes"]),
    }


def wait_idle_minutes(owner: str, value: object) -> float:
    """`wait_idle_minutes` of a role, checked by wait_idle.py (the validator worker_profiles.json and agy roles use)."""
    try:
        return float(_sibling("wait_idle").minutes(value))
    except ValueError as exc:
        refuse(f"{owner}, field 'wait_idle_minutes': {exc}")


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
    try:
        runtime = validate_runtime(raw["runtime"])
    except ValueError as exc:
        refuse(f"codex runtime placeholder or invalid ACL profile: {exc}")
    return {
        "runtime": runtime,
        "roles": {str(r): validate_role(str(r), e) for r, e in roles.items()},
        "usage": validate_usage("codex usage", raw["usage"]),
    }


def load_usage_settings(path: Path | None = None) -> dict[str, Any]:
    """Only the `usage` block, for the ledger and the snapshot (they must work before the runtime is filled in)."""
    return validate_usage("codex usage", read_config(path)["usage"])


def load_home_setting(path: Path | None = None) -> str:
    runtime = read_config(path)["runtime"]
    if not isinstance(runtime, dict) or "codex_home" not in runtime:
        refuse("codex runtime: missing field 'codex_home'")
    return validate_codex_home("codex runtime", runtime["codex_home"])


def effective_home(configured: str | None, root: Path) -> Path:
    """The Codex home as a path (never opened here): `default` is Codex's own `~/.codex` (decisions 647, 650); any
    other value is an explicit state directory resolved strictly inside the project, never `.secrets`, `.git` or
    `.venv` (r3-batch containment). The ambient CODEX_HOME plays no part."""
    text = validate_codex_home("codex runtime", configured)
    if text == DEFAULT_HOME:
        return Path.home() / ".codex"
    base = root.resolve()
    # 647 fold: a link component is refused before resolving, so containment never silently follows one.
    module = binary_module()
    try:
        module.refuse_link_components(
            Path(os.path.expanduser(text)) if Path(text).is_absolute() else base / text
        )
    except module.BinaryError as exc:
        refuse(str(exc))
    try:
        path = (base / text).resolve()
        relative = path.relative_to(base)
    except (OSError, RuntimeError, ValueError):
        refuse("codex_home is outside the project root or cannot be resolved")
    if not relative.parts or any(
        part.casefold() in {".secrets", ".git", ".venv"} for part in relative.parts
    ):
        refuse("codex_home must name a project-local state directory")
    return path


def refuse_home_unsafe(home: Path, needed: Mapping[str, Path]) -> None:
    """The home is denied as a whole to the sandboxed tools: it must not hold (or equal) a path they need, and no
    component of its path may be a link (the deny and the CLI could then name different directories). Metadata only:
    nothing inside the home is opened. Codex's own session, receipt and generated-image files live in it and are
    reached by Codex itself and by the host hook, never by a sandboxed tool."""
    module = binary_module()
    try:
        module.refuse_link_components(home)
        for label, path in needed.items():
            if module.inside(path, home):
                raise module.BinaryError(
                    f"codex_home {home} holds the {label} ({path}), which the worker tools need; "
                    "the whole home is denied: choose a home outside it"
                )
    except module.BinaryError as exc:
        refuse(str(exc))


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


def _write_relative(owner: str, value: object) -> str:
    text = _relative_dir(owner, "extra_write_paths", value)
    parts = re.split(r"[\\/]", text)
    # Ambiguous Windows aliases/streams must not bypass a denied path on either supported host.
    if any(":" in part or (part != "." and part.rstrip(" .") != part) for part in parts):
        refuse(f"{owner}, extra_write_paths: ambiguous path component: {text!r}")
    return str(Path(*parts))


def refuse_link_components(path: Path) -> None:
    """Inspect metadata only; never follow a private leaf or an unproved reparse point."""
    if acl_module().native.is_unc(str(path)):
        refuse("UNC path refused before metadata")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            refuse(f"cannot inspect path metadata {part}: {type(exc).__name__}")
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            refuse(f"linked path cannot authorize extra_write_paths: {part}")


def write_paths(
    root: Path, denied: Sequence[str], entries: Sequence[str], *, relative: bool
) -> list[str]:
    """Resolve grants without granting a denied path or an ancestor that would contain it.

    Check lexical overlap first so a direct private-path request is refused without resolving that path.
    Reject linked deny/grant components using metadata, without opening private leaves.
    """
    root = root.resolve()
    denies = [Path(os.path.abspath(path)) for path in denied]
    # Denies are admission requirements even when there are no extra grants.
    for path in denies:
        refuse_link_components(path)
    grants: list[str] = []
    for entry in entries:
        requested = root / _write_relative("codex runtime", entry) if relative else Path(entry)
        if not requested.is_absolute():
            refuse("stored extra write path must be absolute; retire and restart the worker")
        lexical = Path(os.path.abspath(requested))
        if any(lexical.is_relative_to(d) or d.is_relative_to(lexical) for d in denies):
            refuse(f"extra_write_paths overlaps a denied path: {entry!r}")
        refuse_link_components(lexical)
        try:
            resolved = requested.resolve()
        except (OSError, RuntimeError) as exc:
            refuse(f"extra_write_paths cannot resolve {entry!r}: {type(exc).__name__}")
        if not resolved.is_relative_to(root):
            refuse(f"extra_write_paths leaves the project root: {entry!r}")
        # A more-specific deny under an already denied directory is redundant; don't resolve inside it.
        try:
            canonical_denies = [
                path.parent.resolve() / path.name
                if path.name.casefold() in (".secrets", "auth.json")
                else path.resolve()
                for path in denies
                if not any(path != other and path.is_relative_to(other) for other in denies)
            ]
        except (OSError, RuntimeError) as exc:
            refuse(f"extra_write_paths cannot bind deny paths: {type(exc).__name__}")
        if any(resolved.is_relative_to(d) or d.is_relative_to(resolved) for d in canonical_denies):
            refuse(f"extra_write_paths overlaps a denied path after resolving links: {entry!r}")
        grants.append(str(resolved))
    return list(dict.fromkeys(grants))


def refuse_venv_writes(venv_dir: str | Path, areas: Sequence[str | Path], root: Path) -> None:
    """Protect both configured and canonical project environments from every writable area."""
    try:
        root = root.resolve()
        environments = {Path(venv_dir).resolve(), (root / ".venv").resolve()}
        if any(env == root or not env.is_relative_to(root) for env in environments):
            refuse("venv_dir must be strictly inside the project root after resolving links")
        for area in areas:
            writable = Path(area).resolve()
            if any(
                writable.is_relative_to(env) or env.is_relative_to(writable) for env in environments
            ):
                refuse(
                    f"writable workspace or extra_write_paths overlaps venv_dir: {area}; "
                    "use a separate worktree to keep the project venv read-only"
                )
    except (OSError, RuntimeError) as exc:
        refuse(f"cannot bind venv/write separation: {type(exc).__name__}")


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
        settings["model"] = validate_model("--model", given["model"])
    if "timeout_minutes" in given:
        settings["timeout_minutes"] = _positive_int(
            "--timeout-minutes", "timeout_minutes", given["timeout_minutes"]
        )
    home = effective_home(runtime["codex_home"], root)
    checkout = cwd.resolve()
    scratch_root = (cwd / runtime["scratch_dir"]).resolve()
    if scratch_root == checkout or not scratch_root.is_relative_to(checkout):
        refuse(
            f"runtime.scratch_dir {runtime['scratch_dir']!r} must name a directory strictly inside the "
            f"worker's checkout {cwd} (never the checkout itself or an ancestor of its files)"
        )
    # A sanitized name alone could collide (`a b` / `a_b`): the digest of the raw name keeps directories apart.
    slug = (
        re.sub(r"[^A-Za-z0-9_-]", "_", name)[:40]
        + "-"
        + hashlib.sha256(name.encode()).hexdigest()[:10]
    )
    scratch = scratch_root / slug
    try:
        venv_dir = (root / Path(*re.split(r"[\\/]", runtime["venv_dir"]))).resolve()
    except (OSError, RuntimeError) as exc:
        refuse(f"cannot resolve venv_dir: {type(exc).__name__}")
    # The whole derived home is denied (fold 3.3): a newer CLI may keep credentials under another name. First: no path
    # the worker tools need may live inside it, and its path has no link component.
    refuse_home_unsafe(
        home,
        {
            "worker checkout": cwd,
            "project root": root,
            "scratch directory": scratch_root,
            "project venv": venv_dir,
            "hook policy directory": root / runtime["hooks"]["policy_dir"],
            "image output directory": root / runtime["hooks"]["image_output_dir"],
        },
    )
    # The whole home (a superset of its auth.json) and the worktree lease directory (r3-batch) are denied.
    deny = [str(home), str(root / runtime["acl"]["lease_dir"])]
    for checkout in protected_roots(root, cwd):
        deny.append(str(checkout / ".secrets"))
    for extra in runtime["extra_deny_paths"]:
        path = Path(os.path.expanduser(extra))
        deny.append(str(path if path.is_absolute() else root / path))
    grants = write_paths(root, deny, runtime["extra_write_paths"], relative=True)
    refuse_venv_writes(venv_dir, [cwd, *grants], root)
    # The native write-boundary identity (decisions 612, 614) is taken by `binary_gate` on the executable that
    # `cli_binary` resolved (decision 647: a bare command is located only inside install_dirs), never here.
    cx: dict[str, Any] = {
        "role": role,
        "config_path": str(CONFIG if config_path is None else config_path),
        "command": list(runtime["codex_command"]),
        "install_dirs": binary_module().expand_install_dirs(runtime["install_dirs"]),
        "home": str(home),
        "export_home": runtime["codex_home"] != DEFAULT_HOME,
        "permission_profile": runtime["permission_profile"],
        "windows_sandbox": runtime["windows_sandbox"],
        "deny": list(dict.fromkeys(deny)),
        "write": grants,
        "project_root": str(root.resolve()),
        "web_search": settings["web_search"],
        "scratch": str(scratch),
        "scratch_root": str(scratch_root),
        "scratch_owner": name,
        "venv_dir": str(venv_dir),
        "check_timeout_seconds": runtime["check_timeout_seconds"],
        "owned_exit_settle_milliseconds": runtime["owned_exit_settle_milliseconds"],
        "env_allow": list(runtime["env_allow"]),
        "timeout_minutes": settings["timeout_minutes"],
        "disabled_features": runtime["disabled_features"],
        "codex_version": runtime["codex_version"],
        "binary_change": runtime["binary_change"],
        "probe_record": str(root / runtime["hooks"]["policy_dir"] / runtime["hook_probe_record"]),
        "binary": None,
        "hooks": runtime["hooks"],
        "nested_agent": hook_module().nested_agent_policy(runtime),
        "hook_allowed_tools": settings["hook_allowed_tools"],
        "hook_id": uuid.uuid4().hex,
        "acl": runtime["acl"],
        # Optional in stored rows (older rows stay loadable); purge_unreadable refuses a row without it.
        "purge": runtime["purge"],
        "executable": None,
    }
    try:
        hook_module().image_destination(cx, "validation", "validation.png")
        cx["hook_table"] = hook_module().declaration(cx, cwd, venv_layout(venv_dir)[1])
    except (ValueError, OSError) as exc:
        refuse(f"Codex host hooks: {exc}")
    return (
        cx,
        settings["model"],
        settings["effort"],
    )


class StaleWorkerError(SystemExit):
    """The stored resolved configuration cannot be used by this version of the launcher."""


class ReaderUnavailableError(SystemExit):
    """A usable project interpreter is required for typed denial evidence."""


def stored_codex_problem(cx: object) -> str | None:
    """Inspect the current resolved-row contract without filling or rewriting any stored value."""
    if not isinstance(cx, dict):
        return "codex must be an object"
    if "executable" not in cx:
        return "codex.executable is missing"
    try:
        acl_module().validate(cx.get("acl"))
    except (TypeError, ValueError):
        return "codex.acl is missing or incompatible"
    if "python_dir" in cx:
        return "codex.python_dir is obsolete"
    if not hook_module().valid_table(cx.get("hook_table")):
        return "codex.hook_table is missing or incompatible"
    try:
        hooks = hook_module()
        hooks.options(cx.get("hooks"))
        hooks.nested_agent_policy(cx.get("nested_agent", {}))
        hooks.names(
            cx.get("disabled_features"), hooks.DISABLED_FEATURES, "disabled_features", "apps"
        )
        hooks.names(cx.get("hook_allowed_tools"), hooks.TOOLS, "hook_allowed_tools")
        if hooks.IMAGE_TOOL in cx["hook_allowed_tools"] and cx.get("role") != "codex-image":
            return "image tool requires the codex-image role"
        if hooks.WEB_TOOL in cx["hook_allowed_tools"] and cx.get("web_search") == "disabled":
            return "the web tool needs web_search other than disabled"
        if re.fullmatch(r"[0-9a-f]{32}", cx.get("hook_id", "")) is None:
            return "invalid hook_id"
        policy = cx.get("codex_version")
        if not isinstance(policy, str) or (
            policy != INSTALLED_VERSION and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", policy) is None
        ):
            return "invalid codex_version"
        if cx.get("binary_change") not in binary_module().BINARY_CHANGE:
            return "invalid binary_change"
        if "binary" not in cx:
            return "codex.binary is missing"
        if cx["binary"] is not None:
            problem = binary_module().recorded_binary_problem(cx["binary"])
            if problem:
                return f"codex.{problem}"
    except (TypeError, ValueError):
        return "incompatible hook/feature settings"
    if "tested_codex_version" in cx:
        return "codex.tested_codex_version is obsolete"
    text_keys = (
        "role",
        "config_path",
        "home",
        "probe_record",
        "permission_profile",
        "web_search",
        "scratch",
        "scratch_root",
        "scratch_owner",
        "project_root",
        "venv_dir",
    )
    for key in text_keys:
        if not isinstance(cx.get(key), str) or not cx[key].strip():
            return f"codex.{key} must be nonempty text"
    if not Path(cx["venv_dir"]).is_absolute():
        return "codex.venv_dir must be absolute"
    for key in ("windows_sandbox",):
        if key not in cx or (
            cx[key] is not None and (not isinstance(cx[key], str) or not cx[key].strip())
        ):
            return f"codex.{key} must be null or nonempty text"
    for key in ("command", "deny", "env_allow", "write", "install_dirs"):
        value = cx.get(key)
        if (
            not isinstance(value, list)
            or (key in ("command", "deny", "install_dirs") and not value)
            or any(not isinstance(item, str) or not item.strip() for item in value)
        ):
            return f"codex.{key} must be a list of text"
    if type(cx.get("export_home")) is not bool:
        return "codex.export_home must be boolean"
    if cx["export_home"]:
        # An explicit home: the project-local state directory, canonical (r3-batch containment).
        try:
            home = effective_home(cx["home"], Path(cx["project_root"]))
        except SystemExit:
            return "codex.home is outside the allowed project state directories"
        if Path(cx["home"]) != home:
            return "codex.home must be canonical"
    else:
        # `default` (decisions 647, 650): Codex's own home of the launcher's user profile, never exported.
        home = effective_home(DEFAULT_HOME, Path(cx["project_root"]))
        if Path(cx["home"]) != home:
            return "codex.home of a default-home row must be the launcher's ~/.codex"
    if str(home) not in cx["deny"]:
        return "the Codex profile does not deny the configured home"
    executable: Any = cx.get("executable")
    if cx.get("binary") is None:
        if executable is not None:
            return "codex.executable is recorded without a binary identity"
    elif not acl_module().native.valid_identity(executable):
        return "codex.executable identity is missing or incompatible"
    elif executable["sha256"] != cx["binary"].get("sha256"):
        return "codex.executable and codex.binary name different files"
    for key in ("check_timeout_seconds", "owned_exit_settle_milliseconds", "timeout_minutes"):
        if type(cx.get(key)) is not int or cx[key] <= 0:
            return f"codex.{key} must be a positive integer"
    return None


def require_stored_codex(cx: object) -> None:
    problem = stored_codex_problem(cx)
    if problem:
        raise StaleWorkerError(
            f"incompatible Codex registry row: {problem}; retire and restart the worker"
        )


def require_worker(worker: Mapping[str, Any]) -> None:
    require_stored_codex(worker.get("codex"))
    cx = worker["codex"]
    if str(Path(cx["project_root"]) / cx["acl"]["lease_dir"]) not in cx["deny"]:
        raise StaleWorkerError("worktree lease is not protected; retire and restart")
    refuse_venv_writes(cx["venv_dir"], [worker["cwd"]], Path(cx["project_root"]))


def toml_string(text: str) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        refuse("a control character cannot go into a -c override")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def filesystem_table(cx: Mapping[str, Any]) -> str:
    """Inline TOML table of the permission profile: `.secrets` in every workspace root plus every absolute deny path.
    An inline table is required: a dotted key with ":workspace_roots" fails (PM message 2026-11-07)."""
    require_stored_codex(cx)
    grants = write_paths(Path(cx["project_root"]), cx["deny"], cx["write"], relative=False)
    refuse_venv_writes(cx["venv_dir"], grants, Path(cx["project_root"]))
    if grants != cx["write"]:
        raise StaleWorkerError(
            "stored write paths changed after resolving links; retire and restart the worker"
        )
    entries = [f'{toml_string(":workspace_roots")}={{{toml_string(".secrets")}="deny"}}']
    entries += [f'{toml_string(path)}="deny"' for path in cx["deny"]]
    entries += [f'{toml_string(path)}="write"' for path in grants]
    return "{" + ",".join(entries) + "}"


def permission_overrides(cx: Mapping[str, Any]) -> list[str]:
    """`-c` values that define the effective permission profile (never `--sandbox`: it replaces the profile)."""
    require_stored_codex(cx)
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


def check_prefix(prefix: Sequence[str]) -> None:
    """The executable part of an argv is exactly one path: every flag comes from this module's grammar."""
    if (
        len(prefix) != 1
        or not isinstance(prefix[0], str)
        or not prefix[0]
        or prefix[0].startswith("-")
    ):
        refuse(f"refused command prefix {list(prefix)!r}: exactly one executable path is allowed")


EXEC_FLAGS = ("-C", "-m", "-c", "-o")
RESUME_FLAGS = ("-m", "-c", "-o")  # a resumed thread keeps its directory: no -C
SANDBOX_FLAGS = ("-C", "-c", "-P")
OVERRIDE = re.compile(r"^(?P<key>[A-Za-z0-9_.-]+)=(?P<value>.*)$", re.DOTALL)
PERMISSION_KEY = re.compile(
    r"^permissions\.(?P<name>[A-Za-z][A-Za-z0-9_-]*)\.(?P<field>extends|filesystem)$"
)
QUOTED_WORD = re.compile(r'^"(?P<word>[A-Za-z][A-Za-z0-9_-]*)"$')


def _deny_only(value: object) -> bool:
    if isinstance(value, dict):
        return bool(value) and all(_deny_only(v) for v in value.values())
    return value == "deny"


def check_override(
    item: str, write_grants: Sequence[str] = (), hooks_table: str | None = None
) -> tuple[str, str]:
    """One `-c key=value` of the allowlist: the key must be known and the value must have its exact safe shape.
    Returns (key, value). Anything else is refused, so no equivalent spelling of a forbidden setting gets through."""
    match = OVERRIDE.match(item)
    if match is None:
        refuse(f"refused -c value {item!r}: expected key=value")
    key, value = match["key"], match["value"]
    word = QUOTED_WORD.match(value)
    permission = PERMISSION_KEY.match(key)
    ok = False
    if key == "service_tier":
        ok = item == SERVICE_TIER_PIN
    elif key == "features.fast_mode":
        ok = item == FAST_MODE_PIN
    elif key == "features.hooks":
        ok = value == "true"
    elif key.startswith("features.") and key[9:] in hook_module().DISABLED_FEATURES:
        ok = value == "false"
    elif key == "hooks":
        ok = hooks_table is not None and value == hooks_table
    elif key == "default_permissions":
        ok = word is not None
    elif key == "windows.sandbox":
        ok = word is not None and word["word"] in WINDOWS_SANDBOX
    elif key == "model_reasoning_effort":
        ok = word is not None and word["word"] not in REFUSED_EFFORTS
    elif key == "web_search":
        ok = word is not None and word["word"] in WEB_SEARCH
    elif permission is not None and permission["field"] == "extends":
        ok = value == '":workspace"'
    elif permission is not None:
        try:
            table = tomllib.loads("v = " + value)["v"]
        except tomllib.TOMLDecodeError:
            table = None
        ok = (
            isinstance(table, dict)
            and bool(table)
            and all(
                _deny_only(access) or (path in write_grants and access == "write")
                for path, access in table.items()
            )
        )
    if not ok:
        refuse(
            f"refused -c override {item[:120]!r}: only the host's permission profile, effort, web mode and the "
            "service-tier pins are allowed (no sandbox override, no fast tier, no effort ultra)"
        )
    return key, value


def check_argv(
    args: Sequence[str], mode: str, write_grants: Sequence[str] = (), hooks_table: str | None = None
) -> int:
    """Fail-closed grammar of the arguments after the executable. `mode` is `exec`, `resume` or `sandbox`.

    Only the flags below are allowed (`-s`, `--sandbox`, `--dangerously-*`, `--full-auto`, `--add-dir`, `--oss`,
    `-p`, attached forms such as `-sread-only` or `--config=...` are all unknown flags), every `-c` passes
    `check_override`, no key repeats, and the pins that switch the fast tier off must be present. For `sandbox` the
    index where the sandboxed command starts is returned."""
    head = {"exec": ["exec"], "resume": ["exec", "resume"], "sandbox": ["sandbox"]}[mode]
    if list(args[: len(head)]) != head:
        refuse(f"refused arguments: expected {' '.join(head)} first, got {list(args[:2])!r}")
    flags = {"sandbox": SANDBOX_FLAGS, "exec": EXEC_FLAGS, "resume": RESUME_FLAGS}[mode]
    keys: dict[str, str] = {}
    values: dict[str, str] = {}
    index = len(head)
    while index < len(args) and args[index].startswith("-") and args[index] != "-":
        flag = args[index]
        if flag == "--json" and mode != "sandbox":
            index += 1
            keys["--json"] = ""
            continue
        if flag not in flags or index + 1 >= len(args) or args[index + 1].startswith("-"):
            refuse(
                f"refused argument {flag!r}: sandbox overrides, --dangerously-*, the fast tier, effort ultra and "
                "every flag outside the launcher's grammar are not allowed"
            )
        value = args[index + 1]
        if flag == "-c":
            key, _ = check_override(value, write_grants, hooks_table)
            if key in keys:
                refuse(f"refused arguments: -c {key} is given twice")
            keys[key] = value
        else:
            if flag in values:
                refuse(f"refused arguments: {flag} is given twice")
            values[flag] = value
        index += 2
    rest = list(args[index:])
    if mode == "exec" and rest != ["-"]:
        refuse(f"refused arguments: expected `-` (the prompt on stdin) last, got {rest!r}")
    if mode == "resume" and not (
        len(rest) == 2 and THREAD_ID.fullmatch(rest[0]) and rest[1] == "-"
    ):
        refuse(f"refused arguments: expected `<thread id> -` last, got {rest!r}")
    if mode == "sandbox" and not rest:
        refuse("refused arguments: no command to run in the sandbox")
    profile = QUOTED_WORD.match(keys.get("default_permissions", "")[len("default_permissions=") :])
    needed = {"default_permissions"}
    if profile is not None:
        needed |= {
            f"permissions.{profile['word']}.extends",
            f"permissions.{profile['word']}.filesystem",
        }
    if mode != "sandbox":
        needed |= {
            "service_tier",
            "features.fast_mode",
            "features.apps",
            "features.hooks",
            "hooks",
            "model_reasoning_effort",
            "web_search",
            "--json",
        }
        if "-m" not in values or "-o" not in values:
            refuse("refused arguments: -m and -o are required")
    missing = sorted(needed - set(keys))
    if missing:
        refuse(f"refused arguments: missing required setting(s) {', '.join(missing)}")
    permission_names = {m["name"] for k in keys if (m := PERMISSION_KEY.match(k))}
    if profile is None or permission_names != {profile["word"]}:
        refuse("refused arguments: the permission profile keys do not match default_permissions")
    if mode == "sandbox" and values.get("-P") != profile["word"]:
        refuse("refused arguments: -P must name the job's permission profile")
    return index


def build_command(worker: Mapping[str, Any], resume: bool, result_file: Path) -> list[str]:
    """`codex exec` (or `exec resume <thread>`) for one turn; the prompt comes on stdin (`-`)."""
    require_worker(worker)
    cx = worker["codex"]
    hooks = hook_module()
    try:
        table = hooks.declaration(cx, Path(worker["cwd"]), venv_layout(Path(cx["venv_dir"]))[1])
    except (ValueError, OSError) as exc:
        refuse(f"Codex host hooks: {exc}")
    hook_value = hooks.toml(table)
    prefix = list(cx["command"])
    check_prefix(prefix)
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
        SERVICE_TIER_PIN,
        FAST_MODE_PIN,
        *(f"features.{feature}=false" for feature in cx["disabled_features"]),
        "features.hooks=true",
        "hooks=" + hook_value,
    ]:
        args += ["-c", item]
    args += ["-o", str(result_file)]
    args += [thread, "-"] if resume else ["-"]
    check_argv(args, "resume" if resume else "exec", cx["write"], hook_value)
    return [*prefix, *args]


def _marker_owner(marker: Path) -> str | None:
    try:
        data = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else None
    except (OSError, ValueError):
        return None
    return str(data.get("owner")) if isinstance(data, dict) else None


def scratch_problem(cx: Mapping[str, Any], cwd: Path) -> str | None:
    """Why the worker's scratch directory must not be used or deleted, or None when this launcher owns it.

    The directory is created and marked by `prepare_scratch` (a marker in the root and one in the worker directory
    naming the worker); an existing unmarked directory, a link, the checkout itself or anything outside it is
    never touched, so a misconfigured `scratch_dir` cannot make the host delete project files."""
    if any(
        not isinstance(cx.get(key), str) or not cx[key]
        for key in ("scratch", "scratch_root", "scratch_owner")
    ):
        return f"{cx.get('scratch')}: the registry entry predates scratch ownership markers; nothing is deleted"
    checkout = cwd.resolve()
    root, worker = Path(cx["scratch_root"]), Path(cx["scratch"])
    if root == checkout or not root.is_relative_to(checkout) or worker.parent != root:
        return f"{worker}: not strictly inside the checkout {cwd}"
    if root.resolve() != root or worker.resolve() != worker:
        return f"{worker}: the path contains a link"
    if not root.is_dir() or _marker_owner(root / SCRATCH_ROOT_MARKER) != "root":
        return f"{root}: exists but was not created by this launcher (no {SCRATCH_ROOT_MARKER})"
    if worker.exists() and (
        not worker.is_dir() or _marker_owner(worker / SCRATCH_WORKER_MARKER) != cx["scratch_owner"]
    ):
        return f"{worker}: exists but is not this worker's scratch directory (marker missing or other owner)"
    return None


def _marked_directory(path: Path, marker_name: str, owner: str, *, parents: bool = False) -> None:
    """Roll back only the directory just created here if writing its ownership marker fails."""
    path.mkdir(parents=parents)
    identity = path.stat()
    marker = path / marker_name
    try:
        marker.write_text(json.dumps({"owner": owner}), encoding="utf-8")
    except BaseException as exc:
        try:
            current = path.stat()
            if (
                path.resolve() != path
                or path.is_symlink()
                or os.path.isjunction(path)
                or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino)
            ):
                raise OSError("scratch directory identity changed; rollback deletes nothing")
            marker.unlink(missing_ok=True)
            path.rmdir()
        except OSError as cleanup:
            exc.add_note(f"scratch preparation rollback failed: {cleanup}")
        raise


def prepare_scratch(cx: Mapping[str, Any], cwd: Path) -> Path:
    """Create the root and the worker's scratch directory with their ownership markers (or validate existing ones)."""
    require_stored_codex(cx)
    checkout = cwd.resolve()
    root, worker = Path(cx["scratch_root"]), Path(cx["scratch"])
    if root == checkout or not root.is_relative_to(checkout) or worker.parent != root:
        refuse(f"scratch directory {worker} is not strictly inside the worker's checkout {cwd}")
    # A link is refused before anything is created or written through it.
    for existing in (root, worker):
        if (
            existing.is_symlink()
            or os.path.isjunction(existing)
            or (existing.exists() and existing.resolve() != existing)
        ):
            refuse(f"scratch directory {existing} is or contains a link; it is never used")
    if root.exists():
        if _marker_owner(root / SCRATCH_ROOT_MARKER) != "root":
            refuse(
                f"scratch_dir {root} already exists and was not created by this launcher "
                f"(no {SCRATCH_ROOT_MARKER}); name a new directory in runtime.scratch_dir"
            )
    else:
        _marked_directory(root, SCRATCH_ROOT_MARKER, "root", parents=True)
    if not worker.exists():
        _marked_directory(worker, SCRATCH_WORKER_MARKER, cx["scratch_owner"])
    problem = scratch_problem(cx, cwd)
    if problem:
        refuse(f"scratch directory refused: {problem}")
    return worker


def child_env(worker: Mapping[str, Any], base: Mapping[str, str], root: Path) -> dict[str, str]:
    """Build the allowlisted environment with configured home and checkout-local storage."""
    env = sandbox_env(worker, base)
    cx = worker["codex"]
    scratch = prepare_scratch(cx, Path(worker["cwd"]))
    env.update(child_storage(scratch, scratch / "tmp"))
    scripts, _ = venv_layout(Path(cx["venv_dir"]))
    env["PATH"] = str(scripts) + os.pathsep + env.get("PATH", "")
    env["PYTHONPATH"] = (Path(worker["cwd"]) / "src").as_posix()
    return env


def sandbox_env(worker: Mapping[str, Any], base: Mapping[str, str]) -> dict[str, str]:
    """The allowlisted environment and configured home, without scratch storage (host-launched sandbox runs)."""
    require_worker(worker)
    cx = worker["codex"]
    allowed = ENV_ALLOWLIST | {n.upper() for n in cx["env_allow"]}
    env = {k: v for k, v in base.items() if k.upper() in allowed}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if cx["export_home"]:
        env["CODEX_HOME"] = cx["home"]
    else:
        # `default`: the ambient CODEX_HOME was never copied (not in the allowlist, refused in env_allow), and the
        # child must see the profile the launcher derived `~/.codex` from, or the home deny would miss its home.
        module = binary_module()
        try:
            module.refuse_home_divergence(env, Path.home())
        except module.BinaryError as exc:
            refuse(f"Codex home refused: {exc}")
    return env


def child_storage(scratch: Path, temp: Path) -> dict[str, str]:
    """Bind the shared temp/cache environment contract to validated scratch paths."""
    cache = scratch / "cache"
    result = dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(temp))
    for key in (
        "XDG_CACHE_HOME",
        "HF_HOME",
        "TORCH_HOME",
        "PIP_CACHE_DIR",
        "UV_CACHE_DIR",
        "HUGGINGFACE_HUB_CACHE",
        "TRANSFORMERS_CACHE",
    ):
        result[key] = str(cache / key.lower())
    for path in {Path(value) for value in result.values()}:
        if not path.resolve().is_relative_to(scratch) or path.resolve() != path:
            raise ValueError("child storage path contains a link or leaves owned scratch")
    if temp != scratch:
        temp.mkdir(exist_ok=True)
    return result


def venv_layout(venv: Path) -> tuple[Path, Path]:
    """Platform adapter for CPython venv artifact names; shared callers join no native suffixes."""
    scripts_name, executable = (
        ("Scripts", "python.exe") if READER_PLATFORM == "win32" else ("bin", "python")
    )
    scripts = venv / scripts_name
    return scripts, scripts / executable


def preflight(cx: Mapping[str, Any], root: Path) -> None:
    """Files the turn needs, refused before the registry marks the worker busy."""
    require_stored_codex(cx)
    reader_interpreter(cx, root)
    if cx["executable"] is None:
        # A fresh start: `binary_gate` resolves the command (a bare name only inside install_dirs) and records
        # both identities before any turn; `executable_identity` refuses every use before that.
        return
    first = cx["command"][0]
    if cx["binary_change"] == "refuse":
        # `reverify` (decision 647) accepts a replaced binary after the full gate; `binary_gate` takes the native
        # identity of the NEW bytes before they run, so binding the stored identity here would refuse every upgrade.
        try:
            executable_identity(cx)
        except ValueError as exc:
            refuse(f"codex executable not found or untrusted installation: {exc}")
    if not Path(first).is_file():
        refuse(f"codex executable not found: {first!r} (runtime.codex_command)")


def identify_installed(
    cx: Mapping[str, Any],
    env: Mapping[str, str],
    cwd: Path,
    search_path: str | None,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """The Codex that would run now: resolved, outside the worker's writable areas, its version read (under the
    owned native runner unless a test passes one) and checked against `codex_version` (an exact pin or `installed`).
    The native write-boundary identity (4f1e4c32, 0bf45c94) of the exact executable is taken BEFORE it runs for
    `--version`, bound to the recorded one under `binary_change=refuse`, and to the hashed bytes afterwards; it is
    returned as `current['executable']`. Raises ValueError with the reason."""
    run = acl_module().native.controlled_run if runner is None else runner
    recorded = cx.get("executable") if cx["binary_change"] == "refuse" else None
    trusted: list[dict[str, Any]] = []

    def trusted_run(argv: list[str], **kwargs: Any) -> Any:
        trusted.append(native_identity(cx, {"path": argv[0], "sha256": None}, recorded))
        return run(argv, **kwargs)

    current: dict[str, Any] = binary_module().identify(
        cx["command"],
        protected=[
            cwd,
            *(Path(cx[key]) for key in ("project_root", "scratch_root", "venv_dir")),
            *(Path(p) for p in cx["write"]),
        ],
        install_dirs=cx["install_dirs"],
        search_path=search_path,
        env=env,
        timeout=cx["check_timeout_seconds"],
        version_prefix=VERSION_PREFIX,
        runner=trusted_run,
        cwd=Path(cx["project_root"]),
    )
    if len(trusted) != 1 or trusted[0]["sha256"] != current["sha256"]:
        raise ValueError("the executable changed between its native identity and the version read")
    current["executable"] = trusted[0]
    policy = cx["codex_version"]
    if policy != INSTALLED_VERSION and current["version"] != policy:
        raise ValueError(
            f"codex_version pins {policy} but the installed codex is {current['version']}; "
            f'update the profile or set "{INSTALLED_VERSION}"'
        )
    return current


def native_identity(
    cx: Mapping[str, Any], current: Mapping[str, Any], expected: object = None
) -> dict[str, Any]:
    """The native write-boundary identity (decisions 612, 614) of the executable `cli_binary` resolved, bound to the
    bytes whose version was read; `expected` (the recorded identity) must match when given. Raises ValueError."""
    executable = dict(
        acl_module().native.cli_identity(
            Path(cx["project_root"]), current["path"], expected, policy=cx["acl"]
        )
    )
    if current["sha256"] is not None and executable["sha256"] != current["sha256"]:
        raise ValueError("the executable changed between the version read and its identity")
    return executable


def binary_gate(
    cx: dict[str, Any],
    env: Mapping[str, str],
    cwd: Path,
    search_path: str | None,
    runner: Callable[..., Any] | None = None,
) -> bool:
    """Per-turn gate on the Codex binary (decisions 614, 647). The installed codex must be identified, match
    `codex_version`, be the binary recorded at start (a change is refused, or re-verified in full and recorded, per
    `binary_change`; `identify` always re-runs every location, link, shim, disjointness and stability check), pass the
    native write-boundary identity of the resolved executable (decisions 612, 614: trusted installation, file id,
    size, SHA-256; bound to the recorded one unless `binary_change=reverify` accepted a change) and its (version,
    SHA-256) must have a passing hook-probe record: no turn runs before we know hooks fire on that binary. The
    version read runs under the owned native runner (the job owns it before its first instruction). On success
    `cx['binary']`, `cx['executable']` and `cx['command']` hold the identity; returns True when the stored identity
    changed (the caller persists the row). On refusal `cx` is untouched."""
    module = binary_module()
    try:
        current = identify_installed(cx, env, cwd, search_path, runner)
        recorded = cx["binary"]
        changed = recorded is None or not module.same_binary(recorded, current)
        if recorded is not None and changed and cx["binary_change"] == "refuse":
            raise ValueError(
                f"the codex binary changed since the worker started ({recorded['version']} "
                f"{recorded['sha256'][:12]} -> {current['version']} {current['sha256'][:12]}); "
                "retire and restart the worker (binary_change=refuse)"
            )
        executable = current["executable"]  # taken before the version read (identify_installed)
        fingerprint = hook_module().fingerprint(
            Path(cx["project_root"]), cx["hooks"], cx["nested_agent"]
        )
        if not module.probe_passed(
            Path(cx["probe_record"]), current["version"], current["sha256"], fingerprint
        ):
            raise ValueError(
                f"hook_probe_required {current['version']}: no passing hook-probe record for this binary "
                f"(sha256 {current['sha256'][:12]}); run {PROBE_COMMAND} on the host"
            )
    except ValueError as exc:
        refuse(f"Codex binary refused: {exc}")
    changed = changed or executable != cx["executable"]
    cx["binary"] = {k: current[k] for k in ("path", "version", "sha256")}
    cx["executable"] = executable
    cx["command"] = current["command"]
    return changed


def require_resolved(cx: Mapping[str, Any]) -> None:
    """A turn needs the identity the start gate recorded."""
    require_stored_codex(cx)
    if cx["binary"] is None:
        raise StaleWorkerError(
            "the codex binary was never identified for this worker; retire and restart it"
        )


def executable_identity(cx: Mapping[str, Any]) -> dict[str, Any]:
    native = acl_module().native
    if not native.valid_identity(cx.get("executable")):
        raise ValueError("missing Codex executable identity; retire/restart")
    return dict(
        native.cli_identity(
            Path(cx["project_root"]), cx["command"][0], cx["executable"], policy=cx["acl"]
        )
    )


def reader_interpreter(cx: Mapping[str, Any], root: Path) -> Path:
    """Use the configured project venv on either platform, never an ambient PATH interpreter."""
    require_stored_codex(cx)
    refuse_venv_writes(cx["venv_dir"], [], root)
    _, interpreter = venv_layout(Path(cx["venv_dir"]))
    if not interpreter.is_file():
        raise ReaderUnavailableError(
            f"typed reader interpreter missing: {interpreter}; create the configured project venv. "
            + VENV_READ_GRANT_HELP
        )
    acl_module().native.bootstrap_identity(root, interpreter, policy=cx["acl"])
    return interpreter


def reader_argv(interpreter: Path, script: Path, path: Path, echo: bool = False) -> list[str]:
    return [str(interpreter), "-I", "-S", str(script), str(path), *(["echo"] if echo else [])]


def startup_check(
    worker: Mapping[str, Any],
    root: Path,
    env: Mapping[str, str],
    runner: Callable[..., Any] | None = None,
) -> None:
    """Fail closed: the effective profile must deny `.secrets` before a job starts.

    Through `codex sandbox` with the exact permission overrides of the job: (1) a control read of a project file
    must succeed (the sandbox and the reader work), (2) a read of each existing tracked `.secrets/README.md` must
    end with a typed denial code and empty stdout while the host sees the file. The reader uses the configured
    project venv interpreter on either platform. Its exit code must name the exception
    (permission denied, or not found for a file the host sees). Error text is never matched. Anything else
    refuses. No other path under `.secrets/` and never anything in the Codex home is read; the whole-home deny is part of the same
    profile (`cx['deny']`) and cannot be probed without reading it.
    """
    runner = acl_module().native.controlled_run if runner is None else runner
    require_worker(worker)
    cx = worker["codex"]
    interpreter = reader_interpreter(cx, root)
    cwd = Path(worker["cwd"])
    home_deny = str(Path(cx["home"]))
    secrets = [str(c / ".secrets") for c in protected_roots(root, cwd)]
    missing = [p for p in [home_deny, *secrets] if p not in cx["deny"]]
    if missing:
        refuse(f"codex startup check: the profile does not deny {', '.join(missing)}")
    targets = [c / ".secrets" / "README.md" for c in protected_roots(root, cwd)]
    targets = [t for t in targets if t.is_file()]
    if not targets:
        refuse(
            "codex startup check: no tracked .secrets/README.md to probe; the check cannot prove the deny"
        )
    check_prefix(cx["command"])
    try:
        # Before the first acl_check: one unreadable sandbox-owned entry would refuse it (task r3-cxpurge).
        purge_unreadable(worker, root, env, runner)
    except purge_module().PurgeRefusedError as exc:
        refuse(f"codex startup check: unreadable scratch not purged: {exc}")
    check_dir = prepare_scratch(cx, cwd) / "check"
    # The worker may write its scratch: a planted link at `check` would redirect the host writes below.
    if check_dir.is_symlink() or os.path.isjunction(check_dir):
        refuse(f"codex startup check: {check_dir} is a link; nothing is written through it")
    check_dir.mkdir(exist_ok=True)
    if check_dir.resolve() != check_dir or not check_dir.is_dir():
        refuse(f"codex startup check: {check_dir} is not a plain directory of the scratch")
    control = check_dir / "control.txt"
    _fresh_write(control, CONTROL_TOKEN)
    reader_script = check_dir / "reader.py"
    _fresh_write(reader_script, READER_SOURCE)
    prefix = sandbox_prefix(cx, cwd)

    def read(path: Path, echo: bool = False) -> tuple[int, str, str]:
        argv = [*prefix, *reader_argv(interpreter, reader_script, path, echo)]
        check_argv(argv[len(cx["command"]) :], "sandbox", cx["write"])
        acl_check(worker)
        try:
            executable_identity(cx)
            done = runner(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=cx["check_timeout_seconds"],
                env=dict(env),
                cwd=str(root),
                stdin=subprocess.DEVNULL,
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            refuse(
                f"codex startup check could not run `codex sandbox`: {type(exc).__name__}: {exc}. "
                + VENV_READ_GRANT_HELP
            )
        return int(done.returncode), str(done.stdout or ""), str(done.stderr or "")

    code, out, err = read(control, echo=True)
    if code != 0 or CONTROL_TOKEN not in out:
        refuse(
            f"codex startup check inconclusive: the control read failed (rc={code}, stderr {err.strip()[:120]!r}); "
            "the job is not started. " + VENV_READ_GRANT_HELP
        )
    for target in targets:
        label = f"{target.parent.name}/{target.name}"
        code, out, err = read(target)
        if code == 0 or out.strip():
            refuse(
                f"codex startup check FAILED: {label} was readable in the sandbox (rc={code}); "
                "the profile does not deny .secrets, the job is not started"
            )
        # Evidence, never message text (it varies with locale and shell): the host saw the file exist, the control
        # read through the identical reader worked, and the read failed with empty stdout. The typed reader's
        # exit code must also name the exception class (permission denied, or not found while the
        # host still sees the file: hidden by the deny); any other code is a reader or sandbox failure.
        conclusive = code in (READER_DENIED, READER_MISSING)
        if not conclusive or not target.is_file():
            refuse(
                f"codex startup check inconclusive: the read of {label} ended with rc={code} "
                f"(stderr {err.strip()[:120]!r}), which does not prove a permission denial; the job is not started"
            )


def _fresh_write(path: Path, text: str) -> None:
    """Write a host file in worker-writable scratch: an old plain single-linked file is removed first; a link, a
    reparse point, a hard-linked or special file is refused (a write through it would land outside the scratch)."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        info = None
    if info is not None:
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            refuse(f"codex startup check: {path} is a link or not a plain file; nothing is written")
        path.unlink()
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def sandbox_prefix(cx: Mapping[str, Any], cwd: Path) -> list[str]:
    """`codex sandbox` with exactly the job's permission overrides and profile (no extra write root)."""
    prefix = [*cx["command"], "sandbox", "-C", str(cwd)]
    for item in permission_overrides(cx):
        prefix += ["-c", item]
    return [*prefix, "-P", cx["permission_profile"]]


def purge_unreadable(
    worker: Mapping[str, Any],
    root: Path,
    env: Mapping[str, str] | None = None,
    runner: Callable[..., Any] | None = None,
    *,
    owner_pid: int | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    """Delete the host-unreadable entries below `<cwd>/.tmp/` as their owner, the job's sandbox user (codex_purge).

    Windows only (the protected 0o700 DACL is Windows behaviour). A disabled profile does nothing, so a poisoned
    worktree stays refused by acl_check. Runs only while the worktree lease names `owner_pid` (default: this
    process; recovery passes the recorded, verified-gone launcher) and no owned process tree is pending. Raises
    codex_purge.PurgeRefusedError and nothing else: every failure (git, timeout, parse, identity, ownership, stale
    row, OS) becomes that refusal with its reason, so no caller is left with a half-finished turn or a busy row.
    Success is a host re-scan that finds nothing unreadable."""
    module = purge_module()
    if (READER_PLATFORM if platform is None else platform) != "win32":
        return {"candidates": 0, "skipped": "platform"}
    try:
        return _purge_unreadable(module, worker, root, env, runner, owner_pid)
    except module.PurgeRefusedError:
        raise
    except (Exception, SystemExit) as exc:
        raise module.PurgeRefusedError(f"{type(exc).__name__}: {exc}") from exc


def _purge_unreadable(
    module: Any,
    worker: Mapping[str, Any],
    root: Path,
    env: Mapping[str, str] | None,
    runner: Callable[..., Any] | None,
    owner_pid: int | None,
) -> dict[str, Any]:
    cx = worker["codex"]
    if isinstance(cx, dict) and "purge" not in cx:
        # A row stored before the purge existed keeps the old behaviour: nothing is deleted and acl_check still
        # refuses a poisoned worktree; retire and restart the worker to get the setting.
        return {"candidates": 0, "skipped": "row predates runtime.purge"}
    require_worker(worker)
    try:
        settings = module.validate(cx.get("purge"))
    except ValueError as exc:
        raise module.PurgeRefusedError(
            f"worker row has no valid purge settings ({exc}); retire and restart"
        ) from exc
    if not settings["enabled"]:
        return {"candidates": 0, "skipped": "disabled"}
    cwd = Path(worker["cwd"])
    run = acl_module().native.controlled_run if runner is None else runner
    acl = acl_module()
    pid = os.getpid() if owner_pid is None else owner_pid

    def lease_check() -> str | None:
        if _sibling("owned_process_tree").pending_for(cwd):
            return "an owned process tree of this worktree is still pending"
        problem: str | None = module.lease_problem(
            cwd, acl, Path(cx["project_root"]), cx["acl"], pid
        )
        return problem

    def tracked() -> list[str]:
        done = run(
            [cx["acl"]["git_command"], "-C", str(cwd), "ls-files", "-z", "--", module.SCAN_DIR],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=cx["acl"]["timeout_seconds"],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
        )
        if int(done.returncode) != 0:
            raise module.PurgeRefusedError(
                f"tracked-file listing failed (rc={done.returncode}); nothing purged"
            )
        return [p for p in str(done.stdout or "").split("\0") if p]

    def guarded(argv: list[str], **kwargs: Any) -> Any:
        check_argv(argv[len(cx["command"]) :], "sandbox", cx["write"])
        executable_identity(cx)
        return run(argv, **kwargs)

    result: dict[str, Any] = module.run_purge(
        cwd=cwd,
        root=root,
        scratch_root=Path(cx["scratch_root"]),
        settings=settings,
        prefix=sandbox_prefix(cx, cwd),
        interpreter=lambda: reader_interpreter(cx, root),
        tracked=tracked,
        runner=guarded,
        # The turn's own environment (TEMP/TMP and caches inside the worker scratch, CLAUDE.md section 6), built only
        # when there is something to purge.
        env=(lambda: child_env(worker, os.environ, root)) if env is None else (lambda: env),
        lease_check=lease_check,
        stem=f"{re.sub(r'[^A-Za-z0-9_-]', '_', cx['scratch_owner'])[:40]}-{uuid.uuid4().hex[:12]}",
    )
    return result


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


def attribute_usage(
    current: Mapping[str, int | None] | None,
    previous: Mapping[str, int | None] | None,
    unreported_turns: int,
) -> tuple[dict[str, int | None] | None, str, int]:
    """`usage_delta` plus the gap rule: turns that ended without a usage object (a failed turn) left their tokens in the
    next cumulative total, so a row that follows `unreported_turns` such turns holds all of them and is labelled
    `aggregate` instead of `delta`/`first-turn`; the third value is the number of turns folded into it."""
    delta, basis = usage_delta(current, previous)
    if delta is None or unreported_turns <= 0 or basis == "reported-not-cumulative":
        return delta, basis, 0
    return delta, "aggregate", unreported_turns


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
