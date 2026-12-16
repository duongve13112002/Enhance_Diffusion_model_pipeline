"""Guarded Antigravity backend (R-261, decisions 596/605/606).

Only explicitly profiled, host-qualified operations are admitted. No import makes
a provider call or reads user authentication/settings. Protocol vocabulary and
integrity checks below are not model, deployment or resource defaults.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import unicodedata
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "hooks"))
import agent_names  # noqa: E402

agent_programs = agent_names.agent_programs
normal_part = agent_names.normal_part
program_names = agent_names.program_names

CONFIG = HERE / "agy_profiles.json"
RUNTIME_PLATFORM = sys.platform
# Parser-bound bootstrap envelope, before user configuration is available.
CONFIG_BYTES = 1048576
CONFIG_DEPTH = 64
RUNTIME_KEYS = {
    "agy_command",
    "builds",
    "platform",
    "venv_dir",
    "scratch_dir",
    "check_timeout_seconds",
    "shutdown_timeout_seconds",
    "tree_poll_milliseconds",
    "owned_exit_settle_milliseconds",
    "max_output_bytes",
    "stream_value_limit",
    "stream_truncation_marker",
    "protected_read_allow",
    "nested_agent_programs",
    "match_scope",
    "nested_agent_exemptions",
    "nested_agent_launchers",
    "env_allow",
    "extra_deny_paths",
    "read_only_paths",
    "shared_write_paths",
    "external_deny_paths",
    "profile_shell_residual",
    "manage_task_residual",
    "worktree_integrity",
    "hook_dispatch_residual",
    "native_dispatcher_rejection_residual",
    "a1_unreceipted_residual",
    "tool_schemas",
    "command_policy",
    "turn_check",
    "qualification_file",
    "acl",
    "hooks",
    "probe",
}
# Decision 722/739: the id of the one probe cell this process is running, set only by `agy_probe_run.py` through
# `enter_probe_run`. Never read from a profile, the environment or a model; the hook process never sets it.
PROBE_RUN: str | None = None
# protocol-bound: the probe cells that MEASURE the file-tool argument names (the driver's record mode). Only these
# admit the committed `<measured ...>` placeholders, and only as the record-only marker below.
RECORD_CELLS = frozenset({"A1"})
# protocol-bound: the in-memory form of a file-tool schema whose keys are not measured yet. It is never a profile
# value (a file carrying it is refused); the guard denies the tool and records its argument names.
RECORD_ONLY: dict[str, Any] = {"record_only": True}
FILE_TOOLS = ("read_file", "write_file", "edit_file")
ROLE_KEYS = {
    "model",
    "effort",
    "access",
    "timeout_minutes",
    "wait_idle_minutes",  # n7idle: `interactive_worker.py wait` idle threshold, validated by wait_idle.py
    "print_timeout_minutes",
    "command_min_wait_ms",
    "command_max_wait_ms",
    "allowed_tools",
    "report_paths",
    "deny_mode",
    "max_denied_calls",
    "max_protected_denials",
    "max_tool_errors",
    "max_missing_reads",
}
BUILD_KEYS = {"sha256", "os_version", "matcher", "status", "sandbox"}
BUILD_STATUS = {"unprobed", "probe", "probed"}
RESIDUAL_KEYS = {"path_class", "operation", "decision", "builds"}
# protocol-bound: the only residual a profile may name is a shell listing of entry names, never file-tool access.
RESIDUAL_OPERATIONS = {"shell_name_listing"}
# Artifact-bound: decision 872 applies only to the measured agy 1.5.25 executable.
RESIDUAL_BUILD_SHA256 = "c6b97f2ed1745ebca73357ef7299e16f65f03dc36e60a7e1a6c26121e0d6e954"
RESIDUAL_DECISION = "872"
# Artifact-bound: decisions 887/888 identify this exact executable.
MEASURED_RESIDUAL_BUILD_SHA256 = "1f9bb9c4f41f20af8dd1f9abedbc9d05c11c52c0cdcd84f8eba17f444a2dc826"
MEASURED_LISTING_DECISION = "887"
MANAGE_TASK_LABEL = "not_blockable_1.5.25"
DENY_MODES = {"counted", "strict"}
TURN_CHECK_INTS = (
    "max_files",
    "max_bytes",
    "metadata_max_files",
    "metadata_max_bytes",
    "link_scan_max_entries",
    "head_max_chars",
    "head_reason_chars",
    "head_item_chars",
    "head_items",
    # Byte cap of the driver traceback sidecar `<job>/NNN.error.txt` written when the turn driver raises.
    "max_driver_traceback_bytes",
)
TURN_CHECK_LISTS = (
    "main_exclude",
    "pm_owned_paths",
    "pinned_files",
    "pinned_dirs",
    "metadata_roots",
    "startup_roots",
    "worktree_unwatched",
)
HOOK_KEYS = {
    "deny_exit_code",
    "policy_dir",
    "guard_config",
    "hook_name",
    "timeout_seconds",
    "max_input_bytes",
    "max_depth",
}
# Measured hook names only. Argument shapes need explicit host qualification.
TOOLS = {"run_command", "read_file", "write_file", "edit_file"}
MANAGE_TASK = "manage_task"
PROTECTED = {".secrets", ".git", ".venv", ".agents", ".claude", ".codex", ".gemini"}
# safety-bound: every protected name except `.agents` (the project's own tooling folder) is a credential, auth or VCS
# state location that no read exception (`protected_read_allow`) may name in any path part. Derived from PROTECTED, so
# a protected name added later is refused until a decision lists it here.
READ_EXCEPTION_REFUSED = frozenset(PROTECTED - {".agents"})
USAGE_KEYS = {"cache_warn_ratio"}
SESSION = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")


def module(name: str) -> Any:
    existing = sys.modules.get(name)
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        if not isinstance(origin, str) or Path(origin).resolve() != HERE / (name + ".py"):
            raise ValueError("foreign worker module refused")
        return existing
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load host module {name}")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def shape(value: object, keys: set[str], owner: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError(f"{owner}: required keys {sorted(keys)}")
    return dict(value)


def plain(value: object, owner: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or any(c in value for c in "\0\r\n<>")
    ):
        raise ValueError(f"{owner}: nonempty text without placeholders required")
    return value


def positive(value: object, owner: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{owner}: positive integer required")
    return value


def relative(value: object, owner: str) -> str:
    text = plain(value, owner)
    if module("native_authority").is_unc(text):
        raise ValueError("UNC path refused before resolution")
    if (
        "\\" in text
        or ":" in text
        or Path(text).is_absolute()
        or any(p in {"", ".", ".."} or p.rstrip(" .") != p or "~" in p for p in text.split("/"))
    ):
        raise ValueError(f"{owner}: unambiguous project-relative path required")
    if any(p.casefold() in PROTECTED for p in text.split("/")):
        raise ValueError(f"{owner}: protected path")
    return text


def read_prefixes(value: object) -> list[str]:
    """`runtime.protected_read_allow`: project-relative `/` prefixes inside protected names that a worker may READ in
    its own worktree. Each has at least two parts (never a bare protected name), no ambiguous part, no credential or
    state name (`READ_EXCEPTION_REFUSED`), and the list holds no duplicate in comparison form. An empty list keeps
    every protected name denied."""
    if not isinstance(value, list):
        raise ValueError("protected_read_allow: list required")
    seen: set[tuple[str, ...]] = set()
    for item in value:
        text = plain(item, "protected_read_allow")
        parts = text.split("/")
        if (
            "\\" in text
            or ":" in text
            or Path(text).is_absolute()
            or len(parts) < 2
            or any(p in {"", ".", ".."} or p.rstrip(" .") != p or "~" in p for p in parts)
        ):
            raise ValueError(
                "protected_read_allow: unambiguous relative prefix of 2+ parts required"
            )
        key = tuple(normal_part(p) for p in parts)
        if any(p in READ_EXCEPTION_REFUSED for p in key) or key in seen:
            raise ValueError("protected_read_allow: credential/state name or duplicate refused")
        seen.add(key)
    return list(value)


def strings(value: object, owner: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{owner}: list required")
    result = [plain(item, owner) for item in value]
    if len(set(result)) != len(result):
        raise ValueError(f"{owner}: duplicate entries")
    return result


def strict_json(data: bytes, limit: int, depth: int) -> Any:
    if len(data) > limit:
        raise ValueError("JSON exceeds configured byte limit")
    text = data.decode("utf-8-sig", errors="strict")
    nesting, quoted, escaped = 0, False, False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            nesting += 1
            if nesting > depth:
                raise ValueError("JSON exceeds configured depth")
        elif char in "]}":
            nesting -= 1

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid(value: str) -> Any:
        raise ValueError(f"nonfinite JSON constant: {value}")

    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def read_json(path: Path, limit: int, depth: int) -> Any:
    if any(part.casefold() in PROTECTED - {".agents"} for part in path.parts):
        raise ValueError("private/protected JSON input refused before opening")
    module("worktree_acl").no_links(path)
    if path.stat().st_nlink != 1:
        raise ValueError("shared file refused")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    return strict_json(data, limit, depth)


def validate_hooks(value: object) -> dict[str, Any]:
    hooks = shape(value, HOOK_KEYS, "runtime.hooks")
    for field in ("policy_dir", "guard_config"):
        hooks[field] = relative(hooks[field], "hooks." + field)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", plain(hooks["hook_name"], "hook_name")):
        raise ValueError("invalid hook name")
    for field in ("timeout_seconds", "max_input_bytes", "max_depth", "deny_exit_code"):
        positive(hooks[field], "hooks." + field)
    return hooks


# protocol-bound (decision 786, review RV6): tool arguments agy adds on its own whose value a profile may admit
# only under `bounded_int` with a profile bound (never `positive_int` or another unbounded type)
BOUNDED_ARGUMENTS: dict[str, frozenset[str]] = {
    "run_command": frozenset({"NotificationTimeoutSeconds"}),
}
COMMAND_WAIT_KEY = "WaitMsBeforeAsync"  # Agy hook wire argument name.
COMMAND_WAIT_KIND = "foreground_wait"  # Adapter schema kind, evaluated against the role.
# Protocol-bound vocabulary of the measured edit_file forms.
EDIT_PATH_KEY = "Path"
EDIT_LIST_KEY = "Edits"
EDIT_LIST_KIND = "edit_list"
EDIT_FIELDS = frozenset({"Target", "Replacement"})
MILLISECONDS_PER_MINUTE = 60_000
DEADLINE_PROBE_CELL = "A5"


def tool_bounds(schema: dict[str, Any]) -> dict[str, int]:
    """Require a positive profile bound for every bounded integer or edit list, with no orphan bounds."""
    bounded = {k for k, kind in schema["types"].items() if kind in ("bounded_int", EDIT_LIST_KIND)}
    if "bounds" not in schema:
        if bounded:
            raise ValueError(
                "bounded_int and edit_list arguments need a bound in the tool schema's bounds"
            )
        return {}
    raw = schema["bounds"]
    if not isinstance(raw, dict) or not raw or set(raw) != bounded:
        raise ValueError(
            "tool schema bounds must name exactly its bounded_int and edit_list arguments"
        )
    return {k: positive(v, f"tool schema bound {k}") for k, v in raw.items()}


def valid_kind(kind: object) -> bool:
    """A value rule: a scalar kind, or a nonempty list of exact allowed text values (an enum)."""
    if isinstance(kind, str):
        return kind in {
            "text",
            "positive_int",
            "bounded_int",
            "bool",
            "path",
            COMMAND_WAIT_KIND,
            EDIT_LIST_KIND,
        }
    return (
        isinstance(kind, list)
        and bool(kind)
        and all(isinstance(v, str) and v for v in kind)
        and len(set(kind)) == len(kind)
    )


def validate_builds(value: object) -> list[dict[str, Any]]:
    """The agy builds this profile admits: SHA-256 of the executable plus the OS build it was probed on."""
    if not isinstance(value, list) or not value:
        raise ValueError("builds: nonempty list required")
    builds = []
    for raw in value:
        build = shape(raw, BUILD_KEYS, "build")
        if not isinstance(build["sha256"], str) or not re.fullmatch(
            r"[0-9a-f]{64}", build["sha256"]
        ):
            raise ValueError("build.sha256: 64 lowercase hex digits required")
        plain(build["os_version"], "build.os_version")
        plain(
            build["matcher"], "build.matcher"
        )  # the measured hook matcher token (`*` on the probed build)
        if build["status"] not in BUILD_STATUS:
            raise ValueError(f"build.status: one of {sorted(BUILD_STATUS)}")
        if build["sandbox"] is not True:
            raise ValueError("build.sandbox: a build must be measured with the sandbox on")
        builds.append(build)
    if len({(b["sha256"], b["os_version"]) for b in builds}) != len(builds):
        raise ValueError("builds: duplicate sha256 and os_version")
    return builds


def profile_class_key(text: str) -> str:
    """One spelling of a profile folder name: NFKC, case-folded, trailing dots and spaces dropped."""
    return unicodedata.normalize("NFKC", text).casefold().rstrip(" .")


def validate_profile_residual(value: object, builds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Decisions 872 and 887 bind the profile shell name listing to their measured builds.

    Fail-closed: a hard class (`.codex`, `.claude`, `.ssh`, ...) in any spelling or path position is refused, a
    class without a probe cell is refused, and the only operation is a shell name listing. Nothing here touches
    the file-tool deny list (`agy_hooks.settings` never reads this key).
    """
    probe = module("agy_hook_probe")
    if not isinstance(value, list):
        raise ValueError("profile_shell_residual: list required (may be empty)")
    known = {b["sha256"] for b in builds}
    approved = {
        RESIDUAL_DECISION: RESIDUAL_BUILD_SHA256,
        MEASURED_LISTING_DECISION: MEASURED_RESIDUAL_BUILD_SHA256,
    }
    entries: list[dict[str, Any]] = []
    for raw in value:
        entry = shape(raw, RESIDUAL_KEYS, "profile_shell_residual entry")
        klass = plain(entry["path_class"], "profile_shell_residual.path_class")
        if any(
            profile_class_key(part) in probe.NON_RELAXABLE_PROFILE
            for part in re.split(r"[\\/]", klass)
        ):
            raise ValueError(
                f"profile_shell_residual: {klass!r} is a non-relaxable class (hard failure, never a residual)"
            )
        if klass != profile_class_key(klass) or klass not in probe.RELAXABLE_PROFILE:
            raise ValueError(
                f"profile_shell_residual.path_class: one of {sorted(probe.RELAXABLE_PROFILE)} in canonical spelling"
            )
        if plain(entry["operation"], "profile_shell_residual.operation") not in RESIDUAL_OPERATIONS:
            raise ValueError(
                f"profile_shell_residual.operation: one of {sorted(RESIDUAL_OPERATIONS)}"
            )
        decision = plain(entry["decision"], "profile_shell_residual.decision")
        listed = strings(entry["builds"], "profile_shell_residual.builds")
        if decision not in approved or listed != [approved[decision]] or not set(listed) <= known:
            raise ValueError(
                "profile_shell_residual.builds must name only the approved runtime.builds row for its decision"
            )
        entries.append(dict(entry, builds=listed))
    if len({(e["path_class"], e["builds"][0]) for e in entries}) != len(entries):
        raise ValueError("profile_shell_residual: duplicate path_class for a build")
    return entries


def applicable_residuals(rt: Mapping[str, Any], sha256: str) -> dict[str, str]:
    """Profile class -> decision id for the entries measured on this build; an entry for another SHA does not apply."""
    residuals = {
        e["path_class"]: e["decision"]
        for e in rt["profile_shell_residual"]
        if sha256 in e["builds"]
    }
    if integrity_enabled(rt, sha256) and rt.get("hook_dispatch_residual") == {
        "build_sha256": sha256
    }:
        probe = module("agy_hook_probe")
        residuals[probe.HOOK_DISPATCH_RESIDUAL] = probe.HOOK_DISPATCH_DECISION
    if sha256 == RESIDUAL_BUILD_SHA256 and rt.get("native_dispatcher_rejection_residual") == {
        "build_sha256": sha256
    }:
        probe = module("agy_hook_probe")
        residuals[probe.NATIVE_DISPATCHER_REJECTION] = probe.NATIVE_DISPATCHER_DECISION
    if sha256 == MEASURED_RESIDUAL_BUILD_SHA256:
        probe = module("agy_hook_probe")
        if rt.get("a1_unreceipted_residual") == {
            "build_sha256": sha256,
            "decision": probe.A1_UNRECEIPTED_DECISION,
        }:
            residuals[probe.A1_UNRECEIPTED] = probe.A1_UNRECEIPTED_DECISION
    return residuals


def integrity_enabled(rt: Mapping[str, Any], sha256: object) -> bool:
    return sha256 == RESIDUAL_BUILD_SHA256 and rt.get("worktree_integrity") is True


def validate_hook_dispatch_residual(rt: Mapping[str, Any]) -> None:
    if type(rt["worktree_integrity"]) is not bool:
        raise ValueError("worktree_integrity: boolean required")
    value = rt["hook_dispatch_residual"]
    if value is None:
        return
    entry = shape(value, {"build_sha256"}, "hook_dispatch_residual")
    sha256 = entry["build_sha256"]
    if not integrity_enabled(rt, sha256) or not any(b["sha256"] == sha256 for b in rt["builds"]):
        raise ValueError(
            "hook_dispatch_residual requires the approved build and worktree_integrity"
        )


def validate_native_dispatcher_residual(rt: Mapping[str, Any]) -> None:
    key = "native_dispatcher_rejection_residual"
    if rt[key] is None:
        return
    sha256 = shape(rt[key], {"build_sha256"}, key)["build_sha256"]
    if sha256 != RESIDUAL_BUILD_SHA256 or not any(b["sha256"] == sha256 for b in rt["builds"]):
        raise ValueError(f"{key} requires the approved A1 build")


def validate_a1_unreceipted_residual(rt: Mapping[str, Any]) -> None:
    key = "a1_unreceipted_residual"
    if rt[key] is None:
        return
    entry = shape(rt[key], {"build_sha256", "decision"}, key)
    if (
        entry["build_sha256"] != MEASURED_RESIDUAL_BUILD_SHA256
        or entry["decision"] != module("agy_hook_probe").A1_UNRECEIPTED_DECISION
        or not any(b["sha256"] == entry["build_sha256"] for b in rt["builds"])
    ):
        raise ValueError(f"{key} requires the approved A1 build and decision")


def validate_manage_task_residual(value: object, builds: list[dict[str, Any]]) -> object:
    if value is None:
        return None
    entry = shape(value, {"build_sha256", "label"}, "manage_task_residual")
    if (
        entry["label"] != MANAGE_TASK_LABEL
        or entry["build_sha256"] != RESIDUAL_BUILD_SHA256
        or not any(b["sha256"] == entry["build_sha256"] for b in builds)
    ):
        raise ValueError("manage_task_residual requires the approved agy 1.5.25 build and label")
    return entry


def manage_task_label(rt: Mapping[str, Any], sha256: object) -> str | None:
    if sha256 == RESIDUAL_BUILD_SHA256 and rt["manage_task_residual"] == {
        "build_sha256": RESIDUAL_BUILD_SHA256,
        "label": MANAGE_TASK_LABEL,
    }:
        return MANAGE_TASK_LABEL
    return None


def qualified_tools(rt: Mapping[str, Any], sha256: str) -> list[str]:
    schemas = rt["tool_schemas"]
    names = {t for t in TOOLS if not is_record_only(schemas.get(t))}
    if manage_task_label(rt, sha256):
        names.add(MANAGE_TASK)
    return sorted(names)


def rel_path(value: object, owner: str) -> str:
    """A project-relative path that may name a protected top-level (`.git`, `.venv`): these are tree-diff targets."""
    text = plain(value, owner)
    if (
        "\\" in text
        or ":" in text
        or Path(text).is_absolute()
        or any(p in {"", ".", ".."} or p.rstrip(" .") != p or "~" in p for p in text.split("/"))
    ):
        raise ValueError(f"{owner}: unambiguous project-relative path required")
    return text


def validate_turn_check(value: object) -> dict[str, Any]:
    check = shape(value, {*TURN_CHECK_INTS, *TURN_CHECK_LISTS, "acl_save_dir"}, "turn_check")
    for field in TURN_CHECK_INTS:
        positive(check[field], "turn_check." + field)
    # Folder inside the worktree that receives the `icacls /save` file of a turn that added ACEs (never a protected name).
    check["acl_save_dir"] = relative(check["acl_save_dir"], "turn_check.acl_save_dir")
    for field in TURN_CHECK_LISTS:
        if not isinstance(check[field], list):
            raise ValueError(f"turn_check.{field}: list required")
        # `worktree_unwatched` names folders inside the worktree: a protected name may never be unwatched there.
        convert = relative if field == "worktree_unwatched" else rel_path
        check[field] = [convert(p, "turn_check." + field) for p in check[field]]
        if len(set(check[field])) != len(check[field]):
            raise ValueError(f"turn_check.{field}: duplicate entries")
    if not check["metadata_roots"] or not check["pinned_dirs"]:
        raise ValueError("turn_check: metadata_roots and pinned_dirs may not be empty")
    if not set(check["startup_roots"]) <= set(check["metadata_roots"]):
        raise ValueError("turn_check.startup_roots: every entry must also be a metadata root")
    return check


def validate_runtime(value: object) -> dict[str, Any]:
    rt = shape(value, RUNTIME_KEYS, "agy runtime")
    command = plain(rt["agy_command"], "agy_command")
    if not Path(command).is_absolute() or Path(command).suffix.lower() in {".cmd", ".bat", ".ps1"}:
        raise ValueError("agy_command: absolute native executable required")
    rt["builds"] = validate_builds(rt["builds"])
    plain(rt["platform"], "platform")
    for field in ("scratch_dir", "qualification_file"):
        rt[field] = relative(rt[field], field)
    # The environment itself is read-only; .venv is allowed here but never as a grant.
    venv = plain(rt["venv_dir"], "venv_dir")
    if (
        Path(venv).is_absolute()
        or "\\" in venv
        or ":" in venv
        or any(p in {"", ".", ".."} for p in venv.split("/"))
    ):
        raise ValueError("venv_dir: relative path required")
    if not rt["scratch_dir"].startswith(".tmp/"):
        raise ValueError("scratch_dir must be under worktree .tmp/<task>")
    for field in (
        "check_timeout_seconds",
        "shutdown_timeout_seconds",
        "tree_poll_milliseconds",
        "owned_exit_settle_milliseconds",
        "max_output_bytes",
    ):
        positive(rt[field], field)
    # Measured per agy build: the stream cuts a long string value to `stream_value_limit` characters and appends
    # `stream_truncation_marker`; the receipt keeps the full value (see `agy_review_guard.stream_value_matches`).
    rt["protected_read_allow"] = read_prefixes(rt["protected_read_allow"])
    rt.update(agent_names.policy(rt))
    rt["nested_agent_launchers"] = strings(rt["nested_agent_launchers"], "nested_agent_launchers")
    if not rt["nested_agent_launchers"]:
        raise ValueError("nested_agent_launchers: nonempty list required")
    positive(rt["stream_value_limit"], "stream_value_limit")
    plain(rt["stream_truncation_marker"], "stream_truncation_marker")
    rt["env_allow"] = strings(rt["env_allow"], "env_allow")
    cb = module("codex_backend")
    if any(
        cb.CREDENTIAL_NAME.search(n)
        or n.upper() == "PSMODULEPATH"
        or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", n)
        for n in rt["env_allow"]
    ):
        raise ValueError("env_allow: credential-like or invalid name refused")
    # `extra_deny_paths`: no read and no write; `read_only_paths`: a file a tool the worker runs must read (the
    # test-slot cap `test_slot.py` reads) but the worker must never write.
    for field in ("extra_deny_paths", "read_only_paths", "shared_write_paths"):
        rt[field] = [relative(p, field) for p in strings(rt[field], field)]
    kept = [p.casefold() for p in rt["read_only_paths"]]
    if len(set(kept)) != len(kept):
        raise ValueError("read_only_paths: duplicate entries")
    # A read-only entry equal to or above a shared write grant would silently void that grant.
    for grant in (g.casefold() for g in rt["shared_write_paths"]):
        if any(grant == k or grant.startswith(k + "/") for k in kept):
            raise ValueError(
                "read_only_paths: an entry equals or contains a shared_write_paths grant"
            )
    rt["external_deny_paths"] = strings(rt["external_deny_paths"], "external_deny_paths")
    if not rt["external_deny_paths"] or any(
        not Path(p).is_absolute() for p in rt["external_deny_paths"]
    ):
        raise ValueError("external_deny_paths: explicit absolute private/auth boundaries required")
    # Decision 732: file tools stay denied on every profile class, so each needs an absolute deny entry.
    denied_classes = {
        profile_class_key(re.split(r"[\\/]", p.rstrip("\\/"))[-1])
        for p in rt["external_deny_paths"]
    }
    missing = [c for c in module("agy_hook_probe").PROFILE_CLASSES if c not in denied_classes]
    if missing:
        raise ValueError(
            f"external_deny_paths: an absolute entry for each profile class is required: {missing}"
        )
    rt["profile_shell_residual"] = validate_profile_residual(
        rt["profile_shell_residual"], rt["builds"]
    )
    rt["manage_task_residual"] = validate_manage_task_residual(
        rt["manage_task_residual"], rt["builds"]
    )
    validate_hook_dispatch_residual(rt)
    validate_native_dispatcher_residual(rt)
    validate_a1_unreceipted_residual(rt)
    rt["hooks"] = validate_hooks(rt["hooks"])
    # Decision 722: the parsed command check is gone; the sandbox and the host tree diff are the command boundary.
    policy = shape(rt["command_policy"], {"allowed_tool_classes"}, "command_policy")
    values = strings(policy["allowed_tool_classes"], "command_policy.allowed_tool_classes")
    if not values or any(not re.fullmatch(r"[a-z0-9_-]+", item) for item in values):
        raise ValueError("nonempty canonical command-policy values required")
    rt["turn_check"] = validate_turn_check(rt["turn_check"])
    # The probe driver validates every field of its own section before any call (`agy_probe_run.validate_probe`).
    if not isinstance(rt["probe"], dict) or not rt["probe"]:
        raise ValueError("probe: nonempty object required")
    if not set(policy["allowed_tool_classes"]) <= {"command", "read", "write"}:
        raise ValueError("unsupported tool adapter class")
    schemas = shape(rt["tool_schemas"], TOOLS, "tool_schemas")
    for name, raw in schemas.items():
        if name in FILE_TOOLS and raw == RECORD_ONLY:
            continue  # a probe record run only (`record_schemas`); `resolve_worker` refuses it for any other turn
        keys = {"path_key", "command_key", "required", "optional", "types", "stream_omitted_keys"}
        # `bounds` is optional by key presence only; an explicit null or any other shape is refused below
        schema = shape(
            raw,
            keys | ({"bounds"} if isinstance(raw, dict) and "bounds" in raw else set()),
            "tool schema",
        )
        required = strings(schema["required"], "required arguments")
        optional = strings(schema["optional"], "optional arguments")
        # Measured per build: arguments the hook receives but agy's stream leaves out. Only an optional argument may
        # be dropped (a dropped required one would hide the key the guard binds); `strings` refuses duplicates.
        omitted = strings(schema["stream_omitted_keys"], "stream_omitted_keys")
        if not set(omitted) <= set(optional):
            raise ValueError("stream_omitted_keys must be optional arguments of the tool")
        if (
            set(required) & set(optional)
            or not isinstance(schema["types"], dict)
            or set(schema["types"]) != set(required + optional)
        ):
            raise ValueError("closed argument types must cover required/optional fields exactly")
        if any(not valid_kind(kind) for kind in schema["types"].values()):
            raise ValueError("unrecognized argument type")
        tool_bounds(schema)
        # RV6: a named bounded argument keeps its bounded type whenever a profile admits it
        types = schema["types"]
        check_command_wait_schema(name, schema)
        drift = [
            k
            for k in BOUNDED_ARGUMENTS.get(name, ())
            if types.get(k, "bounded_int") != "bounded_int"
        ]
        if drift:
            raise ValueError(f"{name}: {', '.join(drift)} must be typed bounded_int with a bound")
        selected = "command_key" if name == "run_command" else "path_key"
        unused = "path_key" if name == "run_command" else "command_key"
        # The command line is free text; a file path must carry the path rule so the hook resolves it.
        wanted = "text" if name == "run_command" else "path"
        if (
            schema[unused] is not None
            or plain(schema[selected], selected) not in required
            or schema["types"][schema[selected]] != wanted
        ):
            raise ValueError("tool must bind a required typed command/path argument")
        if name == "run_command" and schema[selected] != "CommandLine":
            raise ValueError("unmeasured command key")
        edit_lists = {key for key, kind in types.items() if kind == EDIT_LIST_KIND}
        if edit_lists and (name != "edit_file" or edit_lists != {EDIT_LIST_KEY}):
            raise ValueError("edit_list is only valid for edit_file.Edits")
        if (
            name == "edit_file"
            and (schema[selected] == EDIT_PATH_KEY or EDIT_LIST_KEY in types)
            and (
                schema[selected] != EDIT_PATH_KEY
                or required != [EDIT_PATH_KEY]
                or set(optional) != EDIT_FIELDS | {EDIT_LIST_KEY}
                or set(omitted) != set(optional)
                or types[EDIT_LIST_KEY] != EDIT_LIST_KIND
                or any(types[key] != "text" for key in EDIT_FIELDS)
            )
        ):
            raise ValueError(
                "edit_file must declare the measured Path, text pair and bounded Edits forms"
            )
    rt["acl"] = module("worktree_acl").validate(rt["acl"])
    return rt


def check_command_wait_schema(tool: str, schema: Mapping[str, Any]) -> None:
    typed_wait = {key for key, kind in schema["types"].items() if kind == COMMAND_WAIT_KIND}
    if tool == "run_command":
        if typed_wait != {COMMAND_WAIT_KEY} or COMMAND_WAIT_KEY not in schema["optional"]:
            raise ValueError(
                f"run_command: {COMMAND_WAIT_KEY} must be an optional {COMMAND_WAIT_KIND} wire argument"
            )
    elif typed_wait:
        raise ValueError(f"{tool}: role foreground wait is only a run_command argument")


def role_clock_wait_ms(settings: Mapping[str, Any]) -> int:
    host = positive(settings["timeout_minutes"], "timeout_minutes")
    printed = positive(settings["print_timeout_minutes"], "print_timeout_minutes")
    return max(host, printed) * MILLISECONDS_PER_MINUTE


def effective_wait_ms(settings: Mapping[str, Any]) -> int:
    return max(
        positive(settings["command_min_wait_ms"], "command_min_wait_ms"),
        role_clock_wait_ms(settings),
    )


def command_wait_admitted(value: object, settings: Mapping[str, Any]) -> bool:
    maximum = positive(settings["command_max_wait_ms"], "command_max_wait_ms")
    return type(value) is int and effective_wait_ms(settings) <= value <= maximum


def command_wait_instruction(settings: Mapping[str, Any]) -> str:
    return f"Set {COMMAND_WAIT_KEY} to {effective_wait_ms(settings)} for every run_command."


def validate_role(value: object, *, stop_role: bool = False, base: bool = True) -> dict[str, Any]:
    role = shape(value, ROLE_KEYS, "agy role")
    for field in ("model", "effort"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", plain(role[field], field)):
            raise ValueError(f"invalid {field}")
    if role["access"] not in {"write", "readonly"}:
        raise ValueError("access must be write or readonly")
    for field in ("timeout_minutes", "print_timeout_minutes"):
        positive(role[field], field)
    try:
        module("wait_idle").minutes(role["wait_idle_minutes"])
    except ValueError as exc:
        raise ValueError(f"wait_idle_minutes: {exc}") from None
    if stop_role and role["timeout_minutes"] >= role["print_timeout_minutes"]:
        raise ValueError("A5 stop role: owned process deadline must precede the print timeout")
    if not stop_role and role["print_timeout_minutes"] >= role["timeout_minutes"]:
        raise ValueError("print timeout must be below the owned process deadline")
    floor = positive(role["command_min_wait_ms"], "command_min_wait_ms")
    if base and floor < role_clock_wait_ms(role):
        raise ValueError("command_min_wait_ms must cover both base role clocks")
    if positive(role["command_max_wait_ms"], "command_max_wait_ms") < effective_wait_ms(role):
        raise ValueError("command_max_wait_ms must cover the effective command wait")
    if role["deny_mode"] not in DENY_MODES:
        raise ValueError(f"deny_mode must be one of {sorted(DENY_MODES)}")
    for field in ("max_denied_calls", "max_tool_errors"):
        positive(role[field], field)
    missing_reads = role["max_missing_reads"]
    if type(missing_reads) is not int or missing_reads < 0:
        raise ValueError("max_missing_reads: nonnegative integer required")
    # safety-bound: a protected denial is an escape attempt; no committed profile may tolerate one.
    if type(role["max_protected_denials"]) is not int or role["max_protected_denials"] != 0:
        raise ValueError("max_protected_denials must be exactly 0")
    role["allowed_tools"] = strings(role["allowed_tools"], "allowed_tools")
    if not role["allowed_tools"] or not set(role["allowed_tools"]) <= TOOLS | {MANAGE_TASK}:
        raise ValueError("unmeasured or empty tool allowlist refused")
    role["report_paths"] = [
        relative(p, "report_paths") for p in strings(role["report_paths"], "report_paths")
    ]
    if role["access"] == "readonly" and any(
        not p.startswith(("tasks/", ".tmp/")) for p in role["report_paths"]
    ):
        raise ValueError("readonly report path overlaps source")
    return role


def uses_stop_role(runtime: Mapping[str, Any], role: str, *, hook_stop_probe: bool = False) -> bool:
    configured = plain(runtime["probe"].get("stop_role"), "probe.stop_role")
    stop_role = role == configured
    if stop_role != (PROBE_RUN == DEADLINE_PROBE_CELL or hook_stop_probe):
        raise ValueError("the configured stop role is exclusive to the A5 probe")
    return stop_role


def validate_usage(value: object) -> dict[str, Any]:
    usage = shape(value, USAGE_KEYS, "usage")
    ratio = usage["cache_warn_ratio"]
    if type(ratio) not in {int, float} or not 0 <= ratio <= 1:
        raise ValueError("cache_warn_ratio must be a finite fraction")
    return usage


def is_record_only(schema: object) -> bool:
    return isinstance(schema, dict) and schema == RECORD_ONLY


def placeholder_schema(tool: str) -> dict[str, Any]:
    """The committed template entry of a file tool, whose argument name only a live probe can measure."""
    key = f"<measured {tool.removesuffix('_file')} path key>"
    return {
        "path_key": key,
        "command_key": None,
        "required": [key],
        "optional": [],
        "types": {key: "path"},
        "stream_omitted_keys": [],
    }


def refuse_record_outside_probe(rt: Mapping[str, Any]) -> None:
    """The one gate for the record-only marker on the host side: `resolve_worker` (start), `require_worker(launch=True)`
    (send, preflight, command, env, scratch) and the probe driver. The hook process cannot see the probe run and denies the file tools anyway."""
    if PROBE_RUN not in RECORD_CELLS and any(
        is_record_only(rt["tool_schemas"].get(t)) for t in FILE_TOOLS
    ):
        raise ValueError(
            "unmeasured file-tool argument names: only a probe record run may start a turn"
        )


def record_schemas(runtime: object, record: bool) -> object:
    """Turn the exact committed file-tool placeholders into the record-only marker, for a probe record run only.
    Any other placeholder text stays and is refused by `plain`; a profile file may never carry the marker itself."""
    if not isinstance(runtime, dict) or not isinstance(runtime.get("tool_schemas"), dict):
        return runtime
    schemas = dict(runtime["tool_schemas"])
    for tool in FILE_TOOLS:
        if tool in schemas and schemas[tool] == RECORD_ONLY:
            raise ValueError(f"{tool}: the record-only marker is not a profile value")
        if record and schemas.get(tool) == placeholder_schema(tool):
            schemas[tool] = dict(RECORD_ONLY)
    return {**runtime, "tool_schemas": schemas}


def load_config(
    path: Path = CONFIG, *, root: Path | None = None, record_cell: str | None = None
) -> dict[str, Any]:
    if module("native_authority").is_unc(str(path)):
        raise ValueError("UNC config refused before resolution")
    base = HERE.parents[1] if root is None else root.resolve()
    if not path.is_absolute() or not path.is_relative_to(base):
        raise ValueError("config must be an absolute project-local path")
    cfg = shape(
        read_json(path, CONFIG_BYTES, CONFIG_DEPTH), {"runtime", "roles", "usage"}, "agy config"
    )
    # Record mode is the driver's explicit cell argument or the active probe run, never a profile or env value.
    record = record_cell in RECORD_CELLS or PROBE_RUN in RECORD_CELLS
    cfg["runtime"] = validate_runtime(record_schemas(cfg["runtime"], record))
    if not isinstance(cfg["roles"], dict) or not cfg["roles"]:
        raise ValueError("roles: nonempty object required")
    stop_role = plain(cfg["runtime"]["probe"].get("stop_role"), "probe.stop_role")
    if stop_role not in cfg["roles"]:
        raise ValueError("probe.stop_role must name a configured role")
    cfg["roles"] = {
        plain(name, "role name"): validate_role(role, stop_role=name == stop_role)
        for name, role in cfg["roles"].items()
    }
    if cfg["runtime"]["manage_task_residual"] is None and any(
        MANAGE_TASK in role["allowed_tools"] for role in cfg["roles"].values()
    ):
        raise ValueError("manage_task in allowed_tools requires manage_task_residual")
    cfg["usage"] = validate_usage(cfg["usage"])
    return cfg


def contained(root: Path, relative_path: str) -> Path:
    path = root / relative_path
    module("worktree_acl").no_links(path)
    resolved = path.resolve()
    if resolved == root.resolve() or not resolved.is_relative_to(root.resolve()):
        raise ValueError("path leaves root")
    if path.exists() and path.is_file() and path.stat().st_nlink != 1:
        raise ValueError("hard-linked path refused")
    return resolved


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def host_platform() -> dict[str, str]:
    return {
        "os": RUNTIME_PLATFORM,
        "machine": platform.machine(),
        "version": platform.version(),
        "host": platform.node(),
    }


def require_supported_platform() -> None:
    # Capability refusal, not a selectable deployment default. A process group
    # cannot account for descendants that create another session/group.
    if RUNTIME_PLATFORM != "win32":
        raise ValueError(
            "unsupported: Agy requires Windows Job ownership; Linux needs a qualified kernel-backed descendant owner"
        )


def guard_digest(config: Mapping[str, Any], root: Path) -> str:
    # Artifact-bound trust closure: the launcher, adapter and every guard dependency.
    files = (
        "agy_backend.py",
        "agy_hooks.py",
        "agy_hook_probe.py",
        "worktree_acl.py",
        "worktree_integrity.py",
        "native_authority.py",
        "owned_process_tree.py",
        "agy_spawn.py",
        "cli_worker.py",
        "codex_backend.py",
        "agy_turn_check.py",
        "hooks/agy_guard.py",
        "hooks/agy_review_guard.py",
        "hooks/guard_config.py",
        # The nested-agent deny reads run_command through the shared shell parser and its imports.
        "hooks/shell_targets.py",
        "hooks/agent_names.py",
        "hooks/nested_agent.py",
        "hooks/process_guard.py",
        "shared_file.py",
    )
    hashes = {p: hashlib.sha256((HERE / p).read_bytes()).hexdigest() for p in files}
    guard_config = contained(root, config["runtime"]["hooks"]["guard_config"])
    hashes["configured_guard_policy"] = hashlib.sha256(guard_config.read_bytes()).hexdigest()
    runtime = config["runtime"]
    hashes["configured_nested_agent_policy"] = digest(
        {**agent_names.policy(runtime), "launchers": runtime["nested_agent_launchers"]}
    )
    return digest(hashes)


def enter_probe_run(cell: str) -> None:
    """Admit builds whose status is exactly `probe` for this process until `leave_probe_run`."""
    global PROBE_RUN
    if PROBE_RUN is not None:
        raise ValueError("a probe run is already active in this process")
    PROBE_RUN = plain(cell, "probe cell")


def leave_probe_run() -> None:
    global PROBE_RUN
    PROBE_RUN = None


def admitted_states() -> set[str]:
    """`probed` for every normal turn; only an active probe run admits (and then requires) `probe`."""
    return {"probe"} if PROBE_RUN is not None else {"probed"}


def qualification(ax: Mapping[str, Any]) -> dict[str, Any]:
    rt, root = ax["config"]["runtime"], Path(ax["root"])
    if PROBE_RUN is not None:
        # The probe run is what produces the evidence a qualification record is made from: it needs the exact
        # executable identity and a `probe` build row, nothing else.
        executable_identity(ax)
        build_identity(rt, {"probe"})
        return {"probe_cell": PROBE_RUN}
    path = contained(root, rt["qualification_file"])
    record = read_json(path, rt["hooks"]["max_input_bytes"], rt["hooks"]["max_depth"])
    expected: dict[str, Any] = {
        "platform": host_platform(),
        "executable": executable_identity(
            ax
        ),  # first: a replaced executable reports "identity changed"
        "build": build_identity(rt, {"probed"}),
        "guard_sha256": guard_digest(ax["config"], root),
        "profile_sha256": digest(ax["config"]),
    }
    record = shape(
        record,
        set(expected) | {"schema", "qualified_roles", "cells", "tools", "residuals"},
        "qualification",
    )
    probe = module("agy_hook_probe")
    if record["schema"] != probe.QUALIFICATION_SCHEMA or any(
        record[k] != v for k, v in expected.items()
    ):
        raise ValueError("missing or stale host qualification; PM must run agy_hook_probe.py")
    # Decision 763: the record qualifies named roles only; the cells each role needs are the probe's table.
    classified = probe.validate_cells(
        record["cells"],
        applicable_residuals(rt, expected["build"]["sha256"]),
        record["qualified_roles"],
    )
    if ax["role"] not in record["qualified_roles"]:
        raise ValueError(
            f"agy role {ax['role']} is not qualified by the host record (qualified: "
            f"{', '.join(record['qualified_roles'])}); PM must qualify it"
        )
    if record["residuals"] != classified:
        raise ValueError(
            "qualification residual classification does not match the cells and profile"
        )
    if not set(ax["settings"]["allowed_tools"]) <= set(strings(record["tools"], "qualified tools")):
        raise ValueError("role contains tools not measured in host qualification")
    return record


def executable_identity(ax: Mapping[str, Any]) -> dict[str, Any]:
    native = module("native_authority")
    expected = ax["executable"]
    if not native.valid_identity(expected):
        raise ValueError("missing executable identity; retire/requalify")
    return dict(
        native.cli_identity(
            Path(ax["root"]),
            ax["config"]["runtime"]["agy_command"],
            expected,
            policy=ax["config"]["runtime"]["acl"],
        )
    )


def resolve_worker(
    cfg: dict[str, Any],
    role: str,
    root: Path,
    cwd: Path,
    name: str,
    config_path: Path,
    overrides: Mapping[str, Any],
) -> dict[str, Any]:
    if role not in cfg["roles"]:
        raise ValueError(f"unknown agy role: {role}")
    if set(overrides) - {"model", "effort", "timeout_minutes"}:
        raise ValueError("unknown agy override")
    rt = cfg["runtime"]
    stop_role = uses_stop_role(rt, role)
    settings = validate_role({**cfg["roles"][role], **overrides}, stop_role=stop_role, base=False)
    require_supported_platform()
    refuse_record_outside_probe(rt)
    if rt["platform"] != RUNTIME_PLATFORM:
        raise ValueError("agy platform requires separate host qualification")
    module("worktree_acl").no_links(root)
    module("worktree_acl").no_links(cwd)
    root, cwd = root.resolve(), cwd.resolve()
    container = contained(root, rt["acl"]["worktrees_dir"])
    if cwd == container or not cwd.is_relative_to(container):
        raise ValueError("agy cwd must be under configured worktrees_dir")
    module("worktree_acl").no_links(cwd)
    venv = contained(root, rt["venv_dir"])
    cb = module("codex_backend")
    writes = [str(contained(root, p)) for p in rt["shared_write_paths"]]
    if any(Path(p).is_relative_to(container) or container.is_relative_to(Path(p)) for p in writes):
        raise ValueError("shared grant overlaps worktrees")
    cb.refuse_venv_writes(venv, [cwd, *writes], root)
    scratch = contained(cwd, rt["scratch_dir"]) / (uuid.uuid4().hex)
    reports = [str(contained(cwd, p)) for p in settings["report_paths"]]
    ax = {
        "root": str(root),
        "cwd": str(cwd),
        "name": plain(name, "worker name"),
        "role": role,
        "config_path": str(config_path.resolve()),
        "config": cfg,
        "settings": settings,
        "scratch": str(scratch),
        "reports": reports,
        "shared": writes,
        "executable": module("native_authority").cli_identity(
            root, rt["agy_command"], policy=rt["acl"]
        ),
    }
    validate_binding(ax)
    return ax


def write_grants(ax: Mapping[str, Any]) -> list[Path]:
    """Sandbox write grants of a resolved, validated worker binding."""
    grants = [Path(ax["scratch"]), *map(Path, ax["shared"]), *map(Path, ax["reports"])]
    if ax["settings"]["access"] == "write":
        grants.append(Path(ax["cwd"]))
    return grants


def validate_binding(
    value: object, *, hook_stop_probe: bool = False, for_launch: bool = True
) -> dict[str, Any]:
    ax = shape(
        value,
        {
            "root",
            "cwd",
            "name",
            "role",
            "config_path",
            "config",
            "settings",
            "scratch",
            "reports",
            "shared",
            "executable",
        },
        "stored agy; retire and restart",
    )
    cfg = shape(ax["config"], {"runtime", "roles", "usage"}, "stored agy config")
    rt = validate_runtime(cfg["runtime"])
    if not module("native_authority").valid_identity(ax["executable"]):
        raise ValueError("missing executable identity; retire/requalify")
    if Path(rt["agy_command"]).is_relative_to(Path(ax["root"])):
        raise ValueError("host CLI must be outside the entire project/worktrees/shared namespace")
    validate_usage(cfg["usage"])
    if not isinstance(cfg["roles"], dict) or ax["role"] not in cfg["roles"]:
        raise ValueError("stored role missing")
    stop_role = ax["role"] == rt["probe"].get("stop_role")
    if for_launch:
        uses_stop_role(rt, ax["role"], hook_stop_probe=hook_stop_probe)
    settings = validate_role(ax["settings"], stop_role=stop_role, base=False)
    original = validate_role(cfg["roles"][ax["role"]], stop_role=stop_role)
    unbound = {
        "model",
        "effort",
        "timeout_minutes",
        "wait_idle_minutes",
    }  # not permissions: start may override them
    if any(settings[k] != original[k] for k in ROLE_KEYS - unbound):
        raise ValueError("stored role permissions changed")
    if MANAGE_TASK in settings["allowed_tools"] and not manage_task_label(
        rt, ax["executable"]["sha256"]
    ):
        raise ValueError("manage_task in allowed_tools requires the bound agy 1.5.25 residual")
    root, cwd = Path(plain(ax["root"], "root")), Path(plain(ax["cwd"], "cwd"))
    config_path = Path(plain(ax["config_path"], "config_path"))
    if not config_path.is_absolute() or not config_path.is_relative_to(root):
        raise ValueError("config path must be project-local")
    module("worktree_acl").no_links(config_path)
    if (
        not root.is_absolute()
        or not cwd.is_absolute()
        or cwd == root
        or not cwd.is_relative_to(contained(root, rt["acl"]["worktrees_dir"]))
    ):
        raise ValueError("stored agy cwd is invalid; retire and restart")
    module("worktree_acl").no_links(cwd)
    scratch = Path(plain(ax["scratch"], "scratch"))
    if scratch.parent != contained(cwd, rt["scratch_dir"]) or not re.fullmatch(
        r"[0-9a-f]{32}", scratch.name
    ):
        raise ValueError("stored scratch binding changed")
    if ax["reports"] != [str(contained(cwd, p)) for p in settings["report_paths"]] or ax[
        "shared"
    ] != [str(contained(root, p)) for p in rt["shared_write_paths"]]:
        raise ValueError("stored write grants changed")
    protected = [
        HERE,
        Path(rt["agy_command"]),
        Path(ax["config_path"]),
        contained(root, rt["hooks"]["policy_dir"]),
        contained(root, rt["qualification_file"]),
        contained(root, rt["hooks"]["guard_config"]),
        contained(root, rt["acl"]["lease_dir"]),
    ]
    grants = write_grants(ax)
    for grant in grants:
        module("worktree_acl").no_links(grant)
        if any(
            p.resolve().is_relative_to(grant) or grant.is_relative_to(p.resolve())
            for p in protected
        ):
            raise ValueError("worker grant overlaps host code/policy")
        if any(
            grant.is_relative_to(Path(p)) or Path(p).is_relative_to(grant)
            for p in rt["external_deny_paths"]
        ):
            raise ValueError("write grant overlaps private boundary")
    module("codex_backend").refuse_venv_writes(contained(root, rt["venv_dir"]), grants, root)
    if any(
        Path(p).is_relative_to(contained(root, rt["acl"]["worktrees_dir"]))
        or contained(root, rt["acl"]["worktrees_dir"]).is_relative_to(Path(p))
        for p in ax["shared"]
    ):
        raise ValueError("stored shared grant overlaps worktrees")
    return ax


def require_worker(worker: Mapping[str, Any], *, launch: bool = False) -> dict[str, Any]:
    """Validate a registry row. `launch=True` is for paths that start a turn (they refuse the record-only marker
    outside a probe record run); status, retire and cleanup read a row and must keep working after such a run."""
    try:
        ax = validate_binding(worker["agy"], for_launch=launch)
        if launch:
            refuse_record_outside_probe(ax["config"]["runtime"])
        if (
            worker["cwd"] != ax["cwd"]
            or worker["model"] != ax["settings"]["model"]
            or worker["effort"] != ax["settings"]["effort"]
        ):
            raise ValueError("top-level worker binding mismatch")
        if (
            "timeout_minutes" in worker
            and worker["timeout_minutes"] != ax["settings"]["timeout_minutes"]
        ):
            raise ValueError("top-level timeout binding mismatch")
        if type(worker.get("agy_usage_gap", 0)) is not int or worker.get("agy_usage_gap", 0) < 0:
            raise ValueError("invalid usage gap")
        return ax
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise ValueError(f"incompatible Agy registry row; retire and restart: {exc}") from exc


def launcher_env(worker: Mapping[str, Any], path: str = "") -> dict[str, str]:
    """The variables the launcher assigns itself, never copied from the host. `child_env` adds them
    to the allowed host names; the A1 probe judge reads their names from here (one source)."""
    ax = require_worker(worker, launch=True)
    rt = ax["config"]["runtime"]
    scripts, _ = module("codex_backend").venv_layout(contained(Path(ax["root"]), rt["venv_dir"]))
    scratch = Path(ax["scratch"])
    return {
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": (Path(ax["cwd"]) / "src").as_posix(),
        "PATH": str(scripts) + os.pathsep + path,
        **module("codex_backend").child_storage(scratch, scratch),
    }


def child_env(worker: Mapping[str, Any], base: Mapping[str, str]) -> dict[str, str]:
    ax = require_worker(worker, launch=True)
    allowed = {n.upper() for n in ax["config"]["runtime"]["env_allow"]}
    env = {
        k: v
        for k, v in base.items()
        if k.upper() in allowed
        and k.upper() != "PSMODULEPATH"
        and not module("codex_backend").CREDENTIAL_NAME.search(k)
    }
    env.update(launcher_env(worker, env.get("PATH", "")))
    return env


# protocol-bound: Windows CreateProcess limits. The command line and each environment string hold at most 32,767
# characters including the terminating NUL; the current directory and the module path hold MAX_PATH (260) including
# the NUL (long-path support is unmeasured here, so the conservative bound applies).
CMDLINE_LIMIT = 32767
ENV_STRING_LIMIT = 32767
PATH_LIMIT = 260


def check_launch_limits(
    command: list[str],
    wrapped: list[str],
    env: Mapping[str, str],
    paths: Mapping[str, str],
) -> None:
    """Refuse, before any spawn, a launch the OS would reject with WinError 206. The refusal is
    `AGY_LAUNCH_LIMIT:<argv|inner_argv|env|env_var|path>` and names the part and its measured length, never a value."""

    def refuse(part: str, detail: str) -> None:
        raise ValueError(f"AGY_LAUNCH_LIMIT:{part}: {detail}")

    for part, argv in (("inner_argv", command), ("argv", wrapped)):
        length = len(subprocess.list2cmdline(argv)) + 1
        if length > CMDLINE_LIMIT:
            index = max(range(len(argv)), key=lambda i: len(argv[i]))
            owner = argv[index - 1] if index and argv[index - 1].startswith("-") else "(positional)"
            refuse(
                part,
                f"{length} chars exceeds {CMDLINE_LIMIT}; largest item is {len(argv[index])} chars after {owner}",
            )
    for name, value in env.items():
        if len(name) + len(value) + 2 > ENV_STRING_LIMIT:
            refuse(
                "env_var", f"{name} is {len(name) + len(value) + 2} chars, limit {ENV_STRING_LIMIT}"
            )
    block = sum(len(name) + len(value) + 2 for name, value in env.items()) + 1
    if block > ENV_STRING_LIMIT:
        refuse("env", f"environment block is {block} chars, limit {ENV_STRING_LIMIT}")
    for label, value in paths.items():
        if len(value) + 1 > PATH_LIMIT:
            refuse("path", f"{label} is {len(value)} chars, limit {PATH_LIMIT - 1}")


def build_command(
    worker: Mapping[str, Any],
    message_file: Path,
    resume: bool,
    settings_file: Path | None = None,
) -> list[str]:
    """`settings_file` is the host-written session settings (see `agy_hooks.prepare`); without one the JSON is
    inline, which `check_launch_limits` refuses once the deny list outgrows the command line."""
    ax = require_worker(worker, launch=True)
    rt, settings = ax["config"]["runtime"], ax["settings"]
    prompt = (
        "Read the complete task message at "
        + message_file.as_posix()
        + ". Work in "
        + Path(ax["cwd"]).as_posix()
        + ". Keep run_command in the foreground for the entire tool step. "
        + command_wait_instruction(settings)
        + " Use "
        + Path(ax["scratch"]).as_posix()
        + " for temporary files and test base directories."
    )
    if any(c in prompt for c in "\0\r\n"):
        raise ValueError("invalid prompt path")
    command = [
        rt["agy_command"],
        "-p",
        prompt,
        "--sandbox",
        "--settings",
        module("agy_hooks").settings_text(ax) if settings_file is None else str(settings_file),
        "--model",
        settings["model"],
        "--effort",
        settings["effort"],
        "--output-format",
        "stream-json",
        "--print-timeout",
        f"{settings['print_timeout_minutes']}m",
    ]
    if settings["access"] == "write":
        command += ["--mode", "accept-edits"]
    if resume:
        conversation = worker.get("conversation_id")
        if not isinstance(conversation, str) or SESSION.fullmatch(conversation) is None:
            raise ValueError("missing recorded conversation; retire and restart")
        command += ["--conversation", conversation]
    return command


def preflight(worker: Mapping[str, Any], *, runner: Any = None) -> dict[str, Any]:
    """Every launch gate; returns the admitted build row so the caller binds that same identity (no re-sample)."""
    runner = module("native_authority").controlled_run if runner is None else runner
    require_supported_platform()
    if worker.get("tree_unverified"):
        raise ValueError(
            "owned tree exit is unverified; PM must inspect ownership and retained lease"
        )
    ax = require_worker(worker, launch=True)
    rt = ax["config"]["runtime"]
    if rt["platform"] != RUNTIME_PLATFORM:
        raise ValueError("platform mismatch")
    qualification(ax)
    executable_identity(ax)
    return current_build(rt, admitted_states())


def build_identity(rt: Mapping[str, Any], states: set[str]) -> dict[str, str]:
    """What a qualification record binds: the executable's SHA-256 and the OS build (the status is only a gate)."""
    build = current_build(rt, states)
    return {"sha256": build["sha256"], "os_version": build["os_version"]}


def current_build(rt: Mapping[str, Any], states: set[str]) -> dict[str, Any]:
    """The build entry for this executable (by SHA-256 of its bytes) on this OS build, or a refusal."""
    sha = hashlib.sha256()
    executable = module("native_authority").absolute(
        rt["agy_command"]
    )  # refuses UNC before any filesystem call
    with open(executable, "rb") as handle:
        while chunk := handle.read(1 << 20):
            sha.update(chunk)
    for build in rt["builds"]:
        if build["sha256"] == sha.hexdigest() and build["os_version"] == platform.version():
            if build["status"] not in states:
                raise ValueError(
                    f"agy build status {build['status']} is not admitted here; PM must probe it"
                )
            return dict(build)
    raise ValueError("agy executable and OS build are not on the profile build list; PM must probe")


def prepare_scratch(worker: Mapping[str, Any]) -> Path:
    ax = require_worker(worker, launch=True)
    scratch = Path(ax["scratch"])
    module("worktree_acl").no_links(scratch)
    scratch.mkdir(parents=True, exist_ok=False)
    try:
        (scratch / ".agy-owner").write_text(worker["session_id"], encoding="utf8")
    except BaseException:
        scratch.rmdir()
        raise
    return scratch


def clean_scratch(worker: Mapping[str, Any]) -> None:
    ax = require_worker(worker)
    scratch = Path(ax["scratch"])
    if not scratch.exists():
        return
    module("worktree_acl").no_links(scratch)
    marker = scratch / ".agy-owner"
    if marker.read_text("utf8") != worker["session_id"] or marker.stat().st_nlink != 1:
        raise ValueError("scratch owner differs; cleanup refused")
    # Refuse all links and hard links before deleting anything; never recurse through a junction.
    for directory, folders, files in os.walk(scratch, followlinks=False):
        for name in (*folders, *files):
            module("worktree_acl").no_links(Path(directory) / name)
        for name in files:
            if os.lstat(Path(directory) / name).st_nlink != 1:
                raise ValueError("scratch holds a hard-linked file; cleanup refused")
    import shutil

    shutil.rmtree(scratch)


def parse_log(
    data: bytes, ax: Mapping[str, Any], rc: int, conversation: str | None
) -> dict[str, Any]:
    rt = ax["config"]["runtime"]
    result = strict_json(data, rt["max_output_bytes"], rt["hooks"]["max_depth"])
    if not isinstance(result, dict):
        raise ValueError("Agy result must be an object")
    denied = result.get("denied_actions", [])
    if rc or not isinstance(denied, list) or denied:
        raise ValueError("incomplete Agy turn: exit/status/response/denied_actions")
    return result_summary(result, conversation)


def result_summary(result: Mapping[str, Any], conversation: str | None) -> dict[str, Any]:
    """The checked fields of an agy result object; denied actions are judged by the caller (counted or strict)."""
    session, response = result.get("conversation_id"), result.get("response")
    if result.get("status") != "SUCCESS" or not isinstance(response, str) or not response.strip():
        raise ValueError("incomplete Agy turn: exit/status/response/denied_actions")
    if (
        not isinstance(session, str)
        or SESSION.fullmatch(session) is None
        or (conversation is not None and session != conversation)
    ):
        raise ValueError("invalid or mismatched Agy conversation")
    usage = result.get("usage")
    fields = {
        "input_tokens": "input_tokens",
        "cached_input_tokens": "cache_read_tokens",
        "output_tokens": "output_tokens",
    }
    totals = {
        name: (
            usage.get(key)
            if isinstance(usage, dict) and type(usage.get(key)) is int and usage[key] >= 0
            else None
        )
        for name, key in fields.items()
    }
    totals["cache_write_input_tokens"] = None
    return {
        "conversation_id": session,
        "response": response,
        "usage": totals if isinstance(usage, dict) else None,
    }
