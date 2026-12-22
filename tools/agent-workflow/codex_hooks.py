"""Host-owned Codex hook declarations, policy envelopes and receipts (rust-v0.167.0).

No imports or configuration are selected by worker stdin. See README.md, Codex hooks.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import stat
import sys
import unicodedata
import uuid
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent / "hooks"))
try:
    import agent_names
finally:
    sys.path.pop(0)

nested_agent_policy = agent_names.policy


def shared_file_module() -> ModuleType:
    source = Path(__file__).resolve().with_name("shared_file.py")
    spec = importlib.util.spec_from_file_location("codex_shared_file", source)
    if spec is None or spec.loader is None:
        raise ValueError("missing host shared-file implementation")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shared_file = shared_file_module()


def native_module() -> Any:
    source = Path(__file__).resolve().with_name("native_authority.py")
    existing = sys.modules.get("native_authority")
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        if not isinstance(origin, str) or Path(origin).resolve() != source:
            raise ValueError("native authority imported from an untrusted source")
        return existing
    spec = importlib.util.spec_from_file_location("native_authority", source)
    if spec is None or spec.loader is None:
        raise ValueError("missing host native authority resolver")
    module = importlib.util.module_from_spec(spec)
    sys.modules["native_authority"] = module
    spec.loader.exec_module(module)
    return module


native = native_module()

# Protocol names, not deployment defaults. Unknown names never broaden admission.
DISABLED_FEATURES = frozenset(
    (
        "apps",
        "computer_use",
        "multi_agent",
        "plugins",
        "remote_plugin",
        "skill_mcp_dependency_install",
        "memories",
    )
)
IMAGE_TOOL = "image_genimagegen"
# Measured on 0.167.0: `web__run` reaches PreToolUse under this flattened name.
WEB_TOOL = "webrun"
TOOLS = frozenset(("Bash", "apply_patch", "view_image", IMAGE_TOOL, WEB_TOOL))
EVENTS = {
    "PreToolUse": "pre_tool_use",
    "Stop": "stop",
    "PostModelRequest": "post_model_request",
    "PostToolUse": "post_tool_use",
}
NO_RECEIPT = "no hook receipt: the host hooks did not run in this turn"
MODEL_REQUEST_KINDS = ("sampling", "foreground_compaction", "background_compaction")
HOOK_FAILURE_MESSAGES = {
    "PreToolUse": "host hook failed (PreToolUse)",
    "PostToolUse": "host hook failed (PostToolUse)",
    "PostModelRequest": "host hook failed (PostModelRequest)",
    "Stop": "host hook failed (Stop)",
}
OPTION_KEYS = (
    "policy_dir",
    "guard_config",
    "timeout_seconds",
    "max_input_bytes",
    "max_patch_bytes",
    "max_patch_targets",
    "max_task_bytes",
    "stop_section",
    "stop_labels",
    "image_output_dir",
)
TRUST_FILES = (
    "codex_backend.py",
    "cli_binary.py",
    "codex_hook_probe.py",
    "worktree_acl.py",
    "native_authority.py",
    "owned_process_tree.py",
    "spawn_flags.py",
    "codex_hooks.py",
    "shared_file.py",
    "memory_hooks_config.py",
    "memory_hooks.json",
    "guard_config.json",
    "hooks/codex_guard.py",
    "hooks/tool_guard.py",
    "hooks/process_guard.py",
    "hooks/shell_targets.py",
    "hooks/guard_config.py",
    "hooks/agent_names.py",
    "hooks/nested_agent.py",
    "hooks/tool_health.py",
    "hooks/deny_paths.py",
    "hooks/deny_options.py",
    "hooks/ctx_nudge.py",
)


def names(
    value: object, allowed: frozenset[str], field: str, required: str | None = None
) -> list[str]:
    if (
        not isinstance(value, list)
        or any(type(x) is not str or x not in allowed for x in value)
        or len(value) != len(set(value))
        or (required is not None and required not in value)
    ):
        raise ValueError(
            f"{field}: expected unique exact names; required={required}, allowed={sorted(allowed)}"
        )
    return list(value)


def relative(value: object, field: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(ord(c) < 32 or c in '<>:"|?*' for c in value)
        or value.startswith(("/", "\\"))
    ):
        raise ValueError(f"{field}: expected a project-relative path")
    parts = value.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or p.rstrip(" .") != p for p in parts):
        raise ValueError(f"{field}: ambiguous relative path")
    if any(unicodedata.normalize("NFKC", p).casefold() in (".secrets", ".git") for p in parts):
        raise ValueError(f"{field}: protected path refused")
    return str(Path(*parts))


def options(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(OPTION_KEYS):
        raise ValueError(f"runtime.hooks: required keys {OPTION_KEYS}")
    out = dict(value)
    for field in ("policy_dir", "guard_config", "image_output_dir"):
        out[field] = relative(value[field], field)
    for field in (
        "timeout_seconds",
        "max_input_bytes",
        "max_patch_bytes",
        "max_patch_targets",
        "max_task_bytes",
    ):
        if type(value[field]) is not int or value[field] <= 0:
            raise ValueError(f"runtime.hooks.{field}: expected positive integer")
    section, labels = value["stop_section"], value["stop_labels"]
    if not isinstance(section, str) or not section.startswith("## ") or "\n" in section:
        raise ValueError("runtime.hooks.stop_section: expected one level-two Markdown heading")
    if (
        not isinstance(labels, list)
        or not labels
        or any(
            not isinstance(x, str) or not x.strip() or any(c in x for c in "\r\n:") for x in labels
        )
        or len(set(labels)) != len(labels)
    ):
        raise ValueError("runtime.hooks.stop_labels: expected unique checklist labels")
    return out


def inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if resolved == root.resolve() or not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"path must be strictly inside {root}: {path}")
    return resolved


def no_links(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError(f"linked host policy/artifact path refused: {part}")


def trusted_paths(root: Path, cwd: Path, writes: list[str], opts: Mapping[str, Any]) -> list[Path]:
    if (root / ".git").is_file():
        raise ValueError(
            "run cli_worker.py from the canonical root checkout, not its worktree copy"
        )
    paths = [root / "tools" / "agent-workflow" / x for x in TRUST_FILES]
    paths += [root / opts["guard_config"], root / opts["policy_dir"]]
    for path in paths:
        inside(root, path)
        no_links(path)
        for area in [cwd, *(Path(x) for x in writes)]:
            if path.resolve().is_relative_to(area.resolve()):
                raise ValueError(f"host hook code/config/state is writable by worker: {path}")
    return paths


def image_destination(cx: Mapping[str, Any], thread: str, filename: str) -> Path:
    root = Path(cx["project_root"])
    output = inside(root, root / relative(cx["hooks"]["image_output_dir"], "image_output_dir"))
    no_links(output)
    for protected in (root / ".venv", Path(cx["venv_dir"]), root / "tools" / "agent-workflow"):
        if output.is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(output):
            raise ValueError(f"image output overlaps a protected runtime: {output}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", thread):
        raise ValueError("invalid image thread identity")
    return inside(root, output / thread / filename)


def fingerprint(root: Path, opts: Mapping[str, Any], nested_agent: Mapping[str, Any]) -> str:
    base = root / "tools" / "agent-workflow"
    paths = [base / x for x in TRUST_FILES] + [root / opts["guard_config"]]
    digest = hashlib.sha256()
    for path in paths:
        no_links(path)
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    digest.update(b"\0nested-agent-policy\0")
    digest.update(json.dumps(nested_agent_policy(nested_agent), sort_keys=True).encode("utf-8"))
    return digest.hexdigest()


def command_line(argv: list[str], windows: bool) -> str:
    # cmd expands percent/bang even inside quotes. Only host paths and protocol
    # switches enter here; worker text is confined to stdin and the policy JSON.
    if any(not arg or any(c in arg for c in '%!&|<>^"\r\n\0') for arg in argv):
        raise ValueError("unsafe metacharacter in trusted hook command path")
    if windows:
        # Measured on 0.167.0: a hook command with double quotes never runs and
        # Codex reports nothing, so the guard fails open. Unquoted paths only.
        if any(any(c.isspace() for c in arg) for arg in argv):
            raise ValueError("Windows hook command path contains whitespace")
        return " ".join(argv)
    return shlex.join(argv)


def hook_table(command: str, timeout: int, windows: bool) -> dict[str, Any]:
    source = "C:\\<session-flags>\\config.toml" if windows else "/<session-flags>/config.toml"
    table: dict[str, Any] = {"state": {}}
    for event, key in EVENTS.items():
        handler = {
            "type": "command",
            "command": command + " --event " + event,
            "timeout": timeout,
            "async": False,
        }
        identity = {"event_name": key, "hooks": [handler]}
        digest = hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        table[event] = [{"hooks": [handler]}]
        table["state"][f"{source}:{key}:0:0"] = {
            "enabled": True,
            "trusted_hash": "sha256:" + digest,
        }
    return table


def valid_table(table: object) -> bool:
    if not isinstance(table, dict) or set(table) != {*EVENTS, "state"}:
        return False
    state = table["state"]
    if (
        not isinstance(state, dict)
        or len(state) != len(EVENTS)
        or any(not isinstance(k, str) for k in state)
    ):
        return False
    for event, key in EVENTS.items():
        groups = table[event]
        if (
            not isinstance(groups, list)
            or len(groups) != 1
            or not isinstance(groups[0], dict)
            or set(groups[0]) != {"hooks"}
        ):
            return False
        handlers = groups[0]["hooks"]
        if (
            not isinstance(handlers, list)
            or len(handlers) != 1
            or not isinstance(handlers[0], dict)
        ):
            return False
        handler = handlers[0]
        if (
            set(handler) != {"type", "command", "timeout", "async"}
            or handler["type"] != "command"
            or not isinstance(handler["command"], str)
            or not handler["command"]
            or handler["async"] is not False
            or type(handler["timeout"]) is not int
            or handler["timeout"] <= 0
        ):
            return False
        identity_value = {"event_name": key, "hooks": [handler]}
        digest = (
            "sha256:"
            + hashlib.sha256(
                json.dumps(
                    identity_value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()
        )
        found = [value for name, value in state.items() if name.endswith(":" + key + ":0:0")]
        if found != [{"enabled": True, "trusted_hash": digest}]:
            return False
    return True


def declaration(cx: Mapping[str, Any], cwd: Path, interpreter: Path) -> dict[str, Any]:
    root, opts = Path(cx["project_root"]), cx["hooks"]
    trusted_paths(root, cwd, cx["write"], opts)
    policy = inside(root, root / opts["policy_dir"] / (cx["hook_id"] + ".json"))
    digest = fingerprint(root, opts, cx["nested_agent"])
    command = command_line(
        [
            str(interpreter),
            "-B",
            "-I",
            str(root / "tools" / "agent-workflow" / "hooks" / "codex_guard.py"),
            "--policy",
            str(policy),
            "--digest",
            digest,
        ],
        sys.platform == "win32",
    )
    return hook_table(command, opts["timeout_seconds"], sys.platform == "win32")


def toml(value: object) -> str:
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(
                json.dumps(str(k), ensure_ascii=False) + "=" + toml(v) for k, v in value.items()
            )
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(toml(x) for x in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def interactive_fields(worker: Mapping[str, Any], root: Path) -> dict[str, Any]:
    """Policy fields of an interactive worker (task cliint): the stored deny list enforced by the hook (decision 911,
    no sandbox), the chat mailbox the Stop hook delivers, and idle receipts. Print-mode workers get none of them."""
    spec = worker.get("interactive")
    if spec is None:
        return {}
    if not isinstance(spec, Mapping) or set(spec) != {"mailbox"}:
        raise ValueError("interactive worker spec must hold exactly `mailbox`")
    mailbox = spec["mailbox"]
    if mailbox is not None:
        inside(root, Path(mailbox))
        no_links(Path(mailbox))
    deny = worker["codex"]["deny"]
    if not isinstance(deny, list) or not deny or any(not Path(p).is_absolute() for p in deny):
        raise ValueError("interactive Codex worker needs the absolute stored deny list")
    return {"interactive": True, "deny_guard": True, "deny": list(deny), "mailbox": mailbox}


def prepare(worker: Mapping[str, Any]) -> Path:
    cx = worker["codex"]
    root, cwd, opts = Path(cx["project_root"]), Path(worker["cwd"]), cx["hooks"]
    trusted_paths(root, cwd, cx["write"], opts)
    directory = root / opts["policy_dir"]
    directory.mkdir(parents=True, exist_ok=True)
    policy: Path = directory / (cx["hook_id"] + ".json")
    # A fresh launch id also isolates Stop counters and receipts between sends.
    body = {
        "root": str(root),
        "cwd": str(cwd),
        "options": opts,
        "nested_agent": nested_agent_policy(cx["nested_agent"]),
        "allowed_tools": cx["hook_allowed_tools"],
        "launch_id": uuid.uuid4().hex,
        "task_file": worker.get("hooks", {}).get("task_file"),
        "home": cx["home"],
        "thread_id": worker.get("thread_id"),
        "digest": fingerprint(root, opts, cx["nested_agent"]),
        **interactive_fields(worker, root),
    }
    no_links(policy)
    policy.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return policy


def append_receipt(
    receipt: Path, record: Mapping[str, Any], *, deadline: float | None = None
) -> None:
    no_links(receipt)
    data = (json.dumps(record) + "\n").encode("utf-8")
    shared_file.append_bytes(receipt, data, deadline=deadline)


def receipt_records(receipt: Path, thread: str | None) -> Iterator[dict[str, Any]]:
    """Read launch-bound receipts without performing image custody."""
    no_links(receipt)
    with shared_file.locked(receipt):
        yield from _receipt_records(receipt, thread)


def _receipt_records(receipt: Path, thread: str | None) -> Iterator[dict[str, Any]]:
    try:
        fd = shared_file.open_file(receipt, os.O_RDONLY)
    except FileNotFoundError:
        raise ValueError(NO_RECEIPT) from None
    refused = receipts = 0
    with os.fdopen(fd, "rb") as stream:
        for index, line in enumerate(stream):
            try:
                if not line.endswith(b"\n"):
                    raise ValueError("unterminated record")
                item = json.loads(line.decode("utf-8-sig" if index == 0 else "utf-8"))
            except ValueError:
                raise ValueError("invalid host hook receipt") from None
            if not isinstance(item, dict) or "agent_id" in item or "agent_type" in item:
                raise ValueError("invalid host hook receipt")
            category = item.get("type")
            if category == "refusal":
                # A note for the host about a denied call, which is an ordinary outcome: the receipts stay valid.
                refused += 1
                continue
            receipts += 1
            if category == "hook_failure":
                event = item.get("event")
                reason = (
                    HOOK_FAILURE_MESSAGES.get(event, "host hook failed")
                    if isinstance(event, str)
                    else "host hook failed"
                )
                raise ValueError(reason)
            if not isinstance(item.get("session_id"), str) or item["session_id"] != thread:
                raise ValueError("hook receipt belongs to another thread")
            if category == "context":
                if not isinstance(item.get("thread_id"), str) or item["thread_id"] != thread:
                    raise ValueError("model request receipt belongs to another thread")
                if item.get("kind") != "sampling":
                    raise ValueError("invalid model request receipt kind")
                count = item.get("input_tokens")
                if "input_tokens" not in item or (
                    count is not None and (type(count) is not int or count < 0)
                ):
                    raise ValueError("invalid context receipt")
            elif category not in ("image_expected", "image"):
                raise ValueError("invalid host hook receipt type")
            yield item
    if refused and not receipts:
        # Before refusals were logged, such a turn left no file. It still lacks the evidence a turn needs.
        raise ValueError(NO_RECEIPT)


def read_receipts(
    worker: Mapping[str, Any], policy: Path, thread: str | None
) -> tuple[int | None, list[str]]:
    body = json.loads(policy.read_text(encoding="utf-8-sig"))
    directory = policy.parent
    context: int | None = None
    moved: list[str] = []
    expected: set[str] = set()
    received: set[str] = set()
    transfers: list[tuple[Path, Path]] = []
    receipt = directory / (body["launch_id"] + ".jsonl")
    for item in receipt_records(receipt, thread):
        if item["type"] == "context":
            context = item["input_tokens"]
        elif item["type"] == "image_expected":
            expected.add(item["call_id"])
        elif item["type"] == "image":
            cx = worker["codex"]
            if IMAGE_TOOL not in cx["hook_allowed_tools"]:
                raise ValueError("image receipt for non-image role")
            source = Path(item["path"])
            expected_path = image_path(Path(cx["home"]), thread or "", item["call_id"])
            if (
                source != expected_path
                or item["call_id"] not in expected
                or item["call_id"] in received
            ):
                raise ValueError("image receipt path does not match its call/thread")
            transfers.append((source, image_destination(cx, thread or "", source.name)))
            received.add(item["call_id"])
    if expected - received:
        raise ValueError(
            "image admission has no successful custody receipt: "
            + ", ".join(sorted(expected - received))
        )
    # Every receipt is valid before the first irreversible move.
    for source, destination in transfers:
        try:
            move_image(source, destination)
        except (OSError, ValueError) as exc:
            done = ", ".join(moved) or "none"
            raise CustodyError(f"{exc}; completed transfers: {done}", moved) from exc
        moved.append(str(destination))
    return context, moved


class CustodyError(ValueError):
    """A transfer failed after earlier ones completed; `moved` names their destinations."""

    def __init__(self, message: str, moved: list[str]) -> None:
        super().__init__(message)
        self.moved = list(moved)


def image_path(home: Path, session: str, call: str) -> Path:
    def sanitize(value: str) -> str:
        return (
            "".join(c if c.isascii() and (c.isalnum() or c in "-_") else "_" for c in value)
            or "generated_image"
        )

    return home / "generated_images" / sanitize(session) / (sanitize(call) + ".png")


def file_digest(path: Path) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def publish(temp: Path, destination: Path) -> None:
    if sys.platform == "win32":
        os.rename(temp, destination)  # Windows rename refuses an existing destination.
    else:
        # Same-directory link/unlink is an atomic no-replace name publication;
        # unlike POSIX rename it cannot overwrite an unrelated existing file.
        os.link(temp, destination)


def move_image(source: Path, destination: Path) -> None:
    no_links(source)
    no_links(destination)
    original = source.stat()
    if not stat.S_ISREG(original.st_mode) or original.st_nlink != 1:
        raise ValueError(f"image source must be a regular unshared file: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    no_links(destination)
    temporary = destination.with_name("." + uuid.uuid4().hex + ".moving")
    committed = False
    try:
        with source.open("rb") as src, temporary.open("xb") as dst:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        if file_digest(source) != file_digest(temporary) or identity(source.stat()) != identity(
            original
        ):
            raise ValueError(f"image changed during custody transfer: {source}")
        publish(temporary, destination)
        committed = True
        if temporary.exists():
            temporary.unlink()
        if identity(source.stat()) != identity(original) or file_digest(source) != file_digest(
            destination
        ):
            raise ValueError("source identity/content changed before deletion")
        source.unlink()
    except BaseException as exc:
        if not committed and temporary.exists():
            try:
                temporary.unlink()
            except OSError as cleanup_error:
                raise ValueError(
                    f"image staging cleanup refused: {temporary}; source {source}; {cleanup_error}"
                ) from cleanup_error
        if committed:
            raise ValueError(
                f"image NOT moved; source {source}; destination {destination}; staging {temporary}; {exc}"
            ) from exc
        raise


def identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode, info.st_nlink
